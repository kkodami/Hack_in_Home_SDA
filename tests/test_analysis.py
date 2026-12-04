"""Движок анализа и калькулятор: детерминизм, неизменность входа, полнота рекомендаций, обобщение."""
import json
import unittest

from architect import analysis, calc
from architect.validation import validate_process, validate_scenario, validate_settings
from helpers import deepcopy, process, scenario, synthetic

DEFAULTS = validate_settings(None)[1]
REQUIRED_REC_KEYS = {"kind", "technology", "problem", "rationale", "arguments", "alternatives_rejected",
                     "limitations", "risks", "human_control", "policy_note", "effect_hypothesis"}


def run(p, settings=None):
    return analysis.analyze(p, settings or DEFAULTS)


def techs(result):
    return {s["step_id"]: (s["recommendation"]["kind"], s["recommendation"]["technology"]) for s in result["steps"]}


class AnalysisTests(unittest.TestCase):
    def test_P001_expected_choices(self):
        r = run(process("P001"))
        self.assertEqual(r["verdict"]["status"], "improvements_suggested")
        t = techs(r)
        self.assertEqual(t["s1"], ("automate", "rules_api"))
        self.assertEqual(t["s2"], ("assist", "ocr_llm_human_review"))
        self.assertEqual(t["s3"], ("automate", "rules_api"))
        self.assertEqual(t["s4"][1], "manual")
        self.assertEqual(t["s5"], ("organizational", "manual"))
        self.assertEqual(t["s6"], ("automate", "template_automation"))
        s5 = r["steps"][4]["recommendation"]
        self.assertIsNone(s5["effect_hypothesis"]["processing_factor"])
        self.assertEqual(s5["effect_hypothesis"]["waiting_factor"], 0.9)
        self.assertEqual(r["verdict"]["main_bottleneck_step_id"], "s5")

    def test_P002_main_bottleneck_is_organizational(self):
        r = run(process("P002"))
        t = techs(r)
        self.assertEqual(t["s4"], ("organizational", "manual"))
        self.assertEqual(r["verdict"]["main_bottleneck_step_id"], "s4")
        self.assertTrue(r["steps"][3]["main_bottleneck"])
        self.assertEqual(t["s3"], ("assist", "llm_assistant"))
        self.assertEqual(t["s5"], ("keep", "manual"))
        self.assertIn("480", r["verdict"]["summary"])

    def test_P003_no_changes(self):
        r = run(process("P003"))
        self.assertEqual(r["verdict"]["status"], "no_changes_needed")
        self.assertTrue(all(k == "keep" for k, _ in techs(r).values()))

    def test_recommendations_complete(self):
        for pid in ("P001", "P002", "P003"):
            for step in run(process(pid))["steps"]:
                rec = step["recommendation"]
                with self.subTest(pid=pid, step=step["step_id"]):
                    self.assertEqual(set(rec) & REQUIRED_REC_KEYS, REQUIRED_REC_KEYS)
                    self.assertTrue(rec["problem"] and rec["rationale"] and rec["policy_note"])
                    self.assertTrue(rec["arguments"])
                    self.assertTrue(rec["alternatives_rejected"])
                    self.assertTrue(rec["limitations"])
                    self.assertTrue(rec["risks"])
                    for risk in rec["risks"]:
                        self.assertIn(risk["level"], ("low", "medium", "high"))
                        self.assertTrue(risk["mitigation"])
                    self.assertEqual(rec["effect_hypothesis"]["status"], "hypothesis")
                    for sig in step["signals"]:
                        self.assertIsNotNone(sig["threshold"])
                        self.assertTrue(sig["evidence"])
                    if rec["kind"] in ("automate", "assist"):
                        self.assertIsNotNone(rec["effect_hypothesis"]["processing_factor"])
                        rejected = {a["technology"] for a in rec["alternatives_rejected"]}
                        if rec["technology"] in ("llm_assistant", "ocr_llm_human_review"):
                            self.assertTrue(rejected & {"rules_api", "template_automation"})
                        else:
                            self.assertTrue(rejected & {"llm_assistant", "ocr_llm_human_review"})
                    if rec["kind"] == "assist":
                        self.assertTrue(rec["human_control"])

    def test_texts_use_actual_numbers(self):
        r = run(process("P002"))
        s4 = r["steps"][3]["recommendation"]
        self.assertIn("480", s4["rationale"])
        self.assertIn("91,43", s4["rationale"])
        self.assertIn("480 → 432", s4["effect_hypothesis"]["waiting_assumption"])

    def test_suggested_scenarios_validate(self):
        for p in [process("P001"), process("P002"), process("P003"), synthetic(30), synthetic(1)]:
            r = run(p)
            sc = r["suggested_scenario"]
            with self.subTest(pid=p["process_id"]):
                self.assertEqual(validate_scenario(p, sc)[0], [])
                self.assertEqual(sc["scenario_id"], "SUGGESTED-" + p["process_id"])
                self.assertEqual([o["step_id"] for o in sc["step_overrides"]], [s["step_id"] for s in p["steps"]])
                for o, s in zip(sc["step_overrides"], p["steps"]):
                    self.assertNotIn("processing_min", o)
                    self.assertNotIn("waiting_min", o)
                    if s["automation_policy"] == "manual_only":
                        self.assertIn(o["technology"], ("manual", "none"))
                        self.assertNotIn("processing_factor", o)

    def test_deterministic_and_input_unchanged(self):
        for p in [process("P001"), process("P002"), synthetic(30)]:
            snapshot = json.dumps(p, sort_keys=True)
            a = json.dumps(run(p), ensure_ascii=False)
            b = json.dumps(run(p), ensure_ascii=False)
            self.assertEqual(a, b)
            self.assertEqual(json.dumps(p, sort_keys=True), snapshot)

    def test_no_hardcoding_by_ids_or_names(self):
        original = run(process("P001"))
        p = process("P001")
        p["process_id"] = "UNSEEN"
        p["name"] = "Другой процесс"
        for i, s in enumerate(p["steps"]):
            s["step_id"] = f"node-{i}"
            s["name"] = f"Шаг {i}"
            s["next_steps"] = [f"node-{i + 1}"] if i + 1 < len(p["steps"]) else []
        self.assertEqual(validate_process(p)[0], [])
        renamed = run(p)
        self.assertEqual(list(techs(original).values()), list(techs(renamed).values()))

    def test_settings_change_results(self):
        p = process("P002")
        lenient = dict(DEFAULTS, min_waiting_min=1000)
        r = run(p, lenient)
        self.assertFalse(any(sg["code"] == "waiting_bottleneck" for s in r["steps"] for sg in s["signals"]))
        self.assertEqual(r["settings"]["min_waiting_min"], 1000)

    def test_missing_error_rate_is_no_data(self):
        p = process("P001")
        for s in p["steps"]:
            s.pop("error_rate")
        r = run(p)
        for step in r["steps"]:
            self.assertIsNone(step["facts"]["error_rate"])
            self.assertEqual(step["facts"]["error_rate_display"], "нет данных")
            self.assertFalse(any(sg["code"] == "high_error_rate" for sg in step["signals"]))

    def test_synthetic_30_and_1_steps(self):
        for n in (30, 1):
            p = synthetic(n)
            self.assertEqual(validate_process(p)[0], [])
            r = run(p)
            self.assertEqual(len(r["steps"]), n)
            self.assertIn(r["verdict"]["status"], ("no_changes_needed", "improvements_suggested"))

    def test_zero_times(self):
        p = process("P001")
        for s in p["steps"]:
            s["processing_min"] = s["waiting_min"] = 0
        r = run(p)
        self.assertEqual(r["verdict"]["status"], "no_changes_needed")
        for step in r["steps"]:
            self.assertIsNone(step["facts"]["active_share_pct"])
            self.assertIsNone(step["facts"]["waiting_share_pct"])
            self.assertIsNone(step["facts"]["wait_to_work_ratio"])
        c = calc.compute(p, None)
        self.assertIsNone(c["delta"]["active_reduction_percent"])
        self.assertIsNone(c["delta"]["cycle_reduction_percent"])

    def test_description_keywords_refine_choice(self):
        p = synthetic(1)
        p["steps"][0].update(action_type="data_entry", automation_policy="allow", role="Оператор",
                             processing_min=10, description="Ввод данных из бумажных сканов анкет")
        self.assertEqual(run(p)["steps"][0]["recommendation"]["technology"], "ocr_llm_human_review")
        p["steps"][0]["description"] = "Перенос в унаследованную систему без API"
        self.assertEqual(run(p)["steps"][0]["recommendation"]["technology"], "rpa")
        p["steps"][0]["description"] = "Стандартная форма"
        self.assertEqual(run(p)["steps"][0]["recommendation"]["technology"], "rules_api")

    def test_service_role_with_errors_not_automated_again(self):
        p = synthetic(1)
        p["steps"][0].update(role="Сервис", action_type="rule_check", processing_min=5, error_rate=0.1)
        rec = run(p)["steps"][0]["recommendation"]
        self.assertEqual(rec["technology"], "none")
        self.assertEqual(rec["kind"], "organizational")


class CalcTests(unittest.TestCase):
    def test_decimal_exactness(self):
        p = synthetic(3)
        for s, v in zip(p["steps"], (0.1, 0.2, 0.0)):
            s["processing_min"] = v
        p["monthly_volume"], p["hourly_cost_rub"] = 60, 1
        c = calc.compute(p, None)
        self.assertEqual(c["as_is"]["active_minutes"], 0.3)
        self.assertEqual(c["as_is"]["monthly_labor_hours"], 0.3)

    def test_negative_saving_allowed(self):
        p, s = process("P001"), scenario()
        s["step_overrides"][0]["processing_min"] = 30
        c = calc.compute(p, s)
        self.assertLess(c["delta"]["gross_labor_saving_rub_per_month"], 0)
        self.assertLess(c["delta"]["active_reduction_percent"], 0)

    def test_errors_and_waiting_not_in_cost(self):
        p = process("P001")
        base = calc.compute(p, None)["as_is"]["monthly_labor_cost_rub"]
        for s in p["steps"]:
            s["waiting_min"] *= 10
            s["error_rate"] = 1
        self.assertEqual(calc.compute(p, None)["as_is"]["monthly_labor_cost_rub"], base)

    def test_formulas_substitution(self):
        c = calc.compute(process("P001"), scenario())
        f = {(x["state"], x["id"]): x for x in c["formulas"]}
        self.assertEqual(f[("as_is", "active_minutes")]["substitution"], "8 + 18 + 12 + 15 + 10 + 5")
        self.assertEqual(f[("to_be", "active_minutes")]["result"], 42)
        self.assertEqual(f[("as_is", "monthly_labor_hours")]["substitution"], "1000 × 68 / 60")


if __name__ == "__main__":
    unittest.main()
