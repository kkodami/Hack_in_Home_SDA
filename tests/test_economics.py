"""POST /economics: дополнительная модель чистого эффекта с затратами пользователя."""
import json
import math
import unittest
from copy import deepcopy

from fastapi import FastAPI
from fastapi.testclient import TestClient

from architect.routes_extra import router
from architect.v1 import ApiError
from helpers import TOL, process, scenario

app = FastAPI()
app.include_router(router, prefix="/api/v1")


@app.exception_handler(ApiError)
async def _api_error(request, exc):
    return exc.response()


class EconomicsTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app)
        self.p1 = process("P001")
        self.s1 = scenario()

    def post(self, **body):
        body.setdefault("process", self.p1)
        return self.c.post("/api/v1/economics", json=body)

    def ok(self, **body):
        r = self.post(**body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        return r.json()

    def codes(self, r):
        self.assertEqual(r.status_code, 422, r.text)
        self.assertFalse(r.json()["ok"])
        for e in r.json()["errors"]:
            self.assertEqual(set(e), {"code", "path", "message", "hint"})
        return [e["code"] for e in r.json()["errors"]]

    # ---------------------------------------------------------------- формулы на P001

    def test_p001_formulas_with_costs(self):
        # Ручной расчёт: As-Is 68 мин, To-Be 42 мин, N = 1000, C = 1200.
        active_saved = 68 - 42
        gross = 1000 * active_saved / 60 * 1200
        self.assertEqual(gross, 520000)
        one_time, monthly = 1_200_000, 120_000
        net = gross - monthly
        payback = one_time / net
        body = self.ok(scenario=self.s1, costs={"one_time_rub": one_time, "monthly_rub": monthly})
        self.assertAlmostEqual(body["gross"]["gross_labor_saving_rub_per_month"], gross, delta=TOL)
        self.assertAlmostEqual(body["gross"]["monthly_labor_hours_saved"], 433.333333, delta=TOL)
        self.assertEqual(body["gross"]["saving_per_case_rub"], 520)
        self.assertTrue(body["costs"]["provided"])
        self.assertEqual(body["costs"]["one_time_rub"], one_time)
        self.assertEqual(body["costs"]["monthly_rub"], monthly)
        self.assertEqual(body["net"]["net_monthly_saving_rub"], 400000)
        self.assertEqual(body["net"]["payback_months"], 3)
        self.assertEqual(payback, 3)
        # Накопленный эффект: месяц 0 = −разовые, затем + чистая за каждый месяц
        cumulative = body["net"]["cumulative"]
        self.assertEqual(body["horizon_months"], 12)
        self.assertEqual([m["month"] for m in cumulative], list(range(13)))
        self.assertEqual(cumulative[0]["cumulative_net_rub"], -one_time)
        self.assertEqual(cumulative[3]["cumulative_net_rub"], 0)
        self.assertEqual(cumulative[12]["cumulative_net_rub"], 12 * net - one_time)
        self.assertEqual(body["net"]["net_over_horizon_rub"], 3_600_000)
        spent = one_time + 12 * monthly
        self.assertAlmostEqual(body["net"]["roi_over_horizon_pct"], (12 * net - one_time) / spent * 100, delta=TOL)
        # Порог объёма: 520 ₽ на экземпляр
        self.assertEqual(body["break_even"]["monthly_volume_break_even"], math.ceil(monthly / 520))  # 231
        self.assertEqual(body["break_even"]["volume_for_payback_within_horizon"], 424)
        self.assertTrue(body["assumptions"])
        ids = [f["id"] for f in body["formulas"]]
        self.assertIn("net_monthly_saving_rub", ids)
        payback_formula = next(f for f in body["formulas"] if f["id"] == "payback_months")
        self.assertEqual(payback_formula["substitution"], "1200000 / 400000")

    def test_sensitivity_interpolates_between_as_is_and_to_be(self):
        body = self.ok(scenario=self.s1, costs={"one_time_rub": 1_200_000, "monthly_rub": 120_000})
        levels = {row["level"]: row for row in body["sensitivity"]}
        self.assertEqual(sorted(levels), [0.25, 0.5, 0.75, 1])
        half = levels[0.5]
        self.assertEqual(half["gross_labor_saving_rub_per_month"], 260000)
        self.assertEqual(half["to_be"]["active_minutes"], 55)          # 68 − 0.5 × 26
        self.assertEqual(half["to_be"]["waiting_minutes"], 225.5)      # 245 − 0.5 × 39
        self.assertEqual(half["net_monthly_saving_rub"], 140000)
        self.assertAlmostEqual(half["payback_months"], 1_200_000 / 140_000, delta=TOL)
        self.assertEqual(levels[1]["gross_labor_saving_rub_per_month"], 520000)
        self.assertEqual(levels[0.25]["net_monthly_saving_rub"], 10000)
        custom = self.ok(scenario=self.s1, realization_levels=[0, 1], costs={"monthly_rub": 600_000})
        zero = custom["sensitivity"][0]
        self.assertEqual(zero["gross_labor_saving_rub_per_month"], 0)
        self.assertEqual(zero["to_be"]["active_minutes"], 68)
        self.assertIsNone(zero["payback_months"])
        self.assertEqual(custom["sensitivity"][1]["net_monthly_saving_rub"], -80000)

    def test_step_contribution_sums_to_gross_sorted(self):
        body = self.ok(scenario=self.s1)
        rows = body["step_contribution"]
        self.assertEqual(len(rows), 6)
        total = sum(r["saving_rub_per_month"] for r in rows)
        self.assertAlmostEqual(total, body["gross"]["gross_labor_saving_rub_per_month"], delta=TOL)
        self.assertAlmostEqual(sum(r["share_pct"] for r in rows), 100, delta=0.05)
        values = [r["saving_rub_per_month"] for r in rows]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(rows[0]["step_id"], "s2")  # 18 → 8 мин: 200 000 ₽
        self.assertEqual(rows[0]["saving_rub_per_month"], 200000)
        zero_ids = [r["step_id"] for r in rows if r["saving_rub_per_month"] == 0]
        self.assertEqual(zero_ids, ["s4", "s5"])  # стабильная сортировка: порядок этапов сохранён

    def test_per_step_costs_are_summed(self):
        costs = {"one_time_rub": 200_000, "monthly_rub": 20_000,
                 "per_step": [{"step_id": "s2", "one_time_rub": 1_000_000, "monthly_rub": 100_000},
                              {"step_id": "s1", "monthly_rub": 5_000}]}
        body = self.ok(scenario=self.s1, costs=costs)
        self.assertEqual(body["costs"]["one_time_rub"], 1_200_000)
        self.assertEqual(body["costs"]["monthly_rub"], 125_000)
        self.assertEqual([x["step_id"] for x in body["costs"]["per_step"]], ["s1", "s2"])
        s2 = next(r for r in body["step_contribution"] if r["step_id"] == "s2")
        self.assertEqual(s2["one_time_cost_rub"], 1_000_000)
        self.assertEqual(body["net"]["net_monthly_saving_rub"], 395_000)

    # ---------------------------------------------------------------- отсутствие затрат

    def test_costs_not_provided_gives_nulls_not_invented_values(self):
        for extra in ({}, {"costs": None}, {"costs": {}}, {"costs": {"per_step": []}}):
            with self.subTest(extra=extra):
                body = self.ok(scenario=self.s1, **extra)
                self.assertEqual(body["gross"]["gross_labor_saving_rub_per_month"], 520000)
                self.assertFalse(body["costs"]["provided"])
                self.assertIsNone(body["costs"]["one_time_rub"])
                for key in ("net_monthly_saving_rub", "payback_months", "cumulative", "net_over_horizon_rub",
                            "roi_over_horizon_pct"):
                    self.assertIsNone(body["net"][key], key)
                self.assertIn("затраты не заданы", body["net"]["note"].lower())
                self.assertIsNone(body["break_even"]["monthly_volume_break_even"])
                self.assertIsNone(body["break_even"]["volume_for_payback_within_horizon"])
                self.assertIsNone(body["sensitivity"][0]["net_monthly_saving_rub"])
                self.assertEqual(body["sensitivity"][1]["gross_labor_saving_rub_per_month"], 260000)

    def test_zero_costs(self):
        body = self.ok(scenario=self.s1, costs={"one_time_rub": 0, "monthly_rub": 0})
        self.assertTrue(body["costs"]["provided"])
        self.assertEqual(body["net"]["net_monthly_saving_rub"], 520000)
        self.assertEqual(body["net"]["payback_months"], 0)
        self.assertIsNone(body["net"]["roi_over_horizon_pct"])
        self.assertEqual(body["break_even"]["monthly_volume_break_even"], 0)
        self.assertEqual(body["break_even"]["volume_for_payback_within_horizon"], 1)

    def test_only_one_time_cost_monthly_treated_as_zero_and_disclosed(self):
        body = self.ok(scenario=self.s1, costs={"one_time_rub": 1_040_000})
        self.assertEqual(body["net"]["payback_months"], 2)
        self.assertTrue(any("Ежемесячные затраты не указаны" in a for a in body["assumptions"]))

    def test_negative_net_saving(self):
        body = self.ok(scenario=self.s1, costs={"one_time_rub": 500_000, "monthly_rub": 600_000})
        self.assertEqual(body["net"]["net_monthly_saving_rub"], -80000)
        self.assertIsNone(body["net"]["payback_months"])
        self.assertEqual(body["net"]["cumulative"][12]["cumulative_net_rub"], -500_000 - 12 * 80_000)
        self.assertLess(body["net"]["roi_over_horizon_pct"], 0)
        # 600 000 / 520 = 1153.8 → 1154
        self.assertEqual(body["break_even"]["monthly_volume_break_even"], 1154)
        self.assertIn("не окупаются", body["net"]["payback_note"])

    def test_no_scenario_no_per_case_saving(self):
        body = self.ok(costs={"one_time_rub": 100, "monthly_rub": 10})
        self.assertEqual(body["gross"]["gross_labor_saving_rub_per_month"], 0)
        self.assertIsNone(body["break_even"]["monthly_volume_break_even"])
        self.assertIsNone(body["break_even"]["volume_for_payback_within_horizon"])
        self.assertTrue(all(r["share_pct"] is None for r in body["step_contribution"]))

    def test_comparison_context_applies(self):
        s = deepcopy(self.s1)
        s["comparison_context"] = {"monthly_volume": 2000}
        body = self.ok(scenario=s, costs={"monthly_rub": 120_000})
        self.assertEqual(body["gross"]["gross_labor_saving_rub_per_month"], 1_040_000)
        self.assertTrue(body["context"]["overridden"])
        self.assertEqual(body["break_even"]["current_monthly_volume"], 2000)

    def test_deterministic_and_input_untouched(self):
        raw_p, raw_s = json.dumps(self.p1), json.dumps(self.s1)
        a = self.post(scenario=self.s1, costs={"one_time_rub": 1, "monthly_rub": 2}).content
        b = self.post(scenario=self.s1, costs={"one_time_rub": 1, "monthly_rub": 2}).content
        self.assertEqual(a, b)
        self.assertEqual(json.dumps(self.p1), raw_p)
        self.assertEqual(json.dumps(self.s1), raw_s)

    # ---------------------------------------------------------------- неверный вход

    def test_invalid_input(self):
        cases = [
            ({"costs": {"one_time_rub": -1}}, "economics.negative"),
            ({"costs": {"monthly_rub": "сто"}}, "economics.type"),
            ({"costs": {"monthly_rub": True}}, "economics.type"),
            ({"costs": {"monthly_rub": 2e9}}, "economics.too_large"),
            ({"costs": {"one_time": 5}}, "economics.unknown_field"),
            ({"costs": [1]}, "economics.type"),
            ({"costs": {"per_step": [{"step_id": "ghost", "monthly_rub": 1}]}}, "economics.unknown_step"),
            ({"costs": {"per_step": [{"step_id": "s1", "monthly_rub": 1}, {"step_id": "s1", "one_time_rub": 1}]}},
             "economics.duplicate_step"),
            ({"costs": {"per_step": [{"step_id": "s1"}]}}, "economics.empty_step_costs"),
            ({"costs": {"per_step": [{"monthly_rub": 1}]}}, "economics.missing_step_id"),
            ({"horizon_months": 0}, "economics.horizon_range"),
            ({"horizon_months": 61}, "economics.horizon_range"),
            ({"horizon_months": 1.5}, "economics.horizon_type"),
            ({"realization_levels": [0.5, 1.2]}, "economics.level_range"),
            ({"realization_levels": [0.5, 0.5]}, "economics.duplicate_level"),
            ({"realization_levels": []}, "economics.levels_count"),
            ({"realization_levels": "half"}, "economics.type"),
            ({"bogus": 1}, "request.unknown_field"),
        ]
        for extra, code in cases:
            with self.subTest(code=code, extra=extra):
                self.assertIn(code, self.codes(self.post(scenario=self.s1, **extra)))

    def test_process_and_scenario_validated_with_policies(self):
        bad_p = deepcopy(self.p1)
        bad_p["steps"][1]["processing_min"] = -1
        self.assertIn("schema.minimum", self.codes(self.post(process=bad_p)))
        s = deepcopy(self.s1)
        s["step_overrides"][3]["technology"] = "llm_assistant"
        self.assertIn("policy.manual_only_technology", self.codes(self.post(scenario=s)))
        s = deepcopy(self.s1)
        s["comparison_context"] = {"monthly_volume": -5}
        self.assertTrue(self.codes(self.post(scenario=s)))
        # Ошибки процесса и затрат возвращаются вместе
        both = self.codes(self.post(process=bad_p, costs={"one_time_rub": -1}))
        self.assertIn("schema.minimum", both)
        self.assertIn("economics.negative", both)
        self.assertIn("request.missing_process", self.codes(self.post(process=None)))

    def test_horizon_float_integral_accepted(self):
        body = self.ok(scenario=self.s1, horizon_months=24.0, costs={"one_time_rub": 0})
        self.assertEqual(body["horizon_months"], 24)
        self.assertEqual(len(body["net"]["cumulative"]), 25)


if __name__ == "__main__":
    unittest.main()
