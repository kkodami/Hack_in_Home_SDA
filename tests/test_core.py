import re
import json
import unittest
from copy import deepcopy
from fastapi.testclient import TestClient
from architect.api import app
from architect.core import DATA, InputError, analyze, apply_scenario, compare, metrics, validate_process


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.p = load("processes/P001.json")
        self.s = load("scenario_P001_to_be.json")

    def test_published_metrics_all_processes(self):
        expected = load("tests/expected_public_metrics.json")
        comparison = compare(self.p, self.s)
        actual = {"P001_as_is": comparison["as_is"], "P001_to_be": comparison["to_be"],
                  "P001_delta": comparison["delta"],
                  **{f"{pid}_as_is": metrics(load(f"processes/{pid}.json")) for pid in ("P002", "P003")}}
        for group, values in expected.items():
            for key, value in values.items():
                with self.subTest(group=group, key=key):
                    self.assertAlmostEqual(actual[group][key], value, delta=0.01)

    def test_graph_snapshot_and_repeatability(self):
        original, scenario = deepcopy(self.p), deepcopy(self.s)
        self.s["step_overrides"][1].pop("processing_min")
        self.s["step_overrides"][1]["processing_factor"] = 0.5
        first = apply_scenario(self.p, self.s)
        self.assertEqual(first["steps"][1]["processing_min"], 9)
        self.assertEqual(first, apply_scenario(self.p, self.s))
        self.assertEqual(self.p, original)
        for before, after in zip(self.p["steps"], first["steps"]):
            for key in ("step_id", "next_steps", "role", "action_type", "automation_policy", "name"):
                self.assertEqual(before[key], after[key])
        apply_scenario(self.p, scenario)
        self.assertEqual(scenario, load("scenario_P001_to_be.json"))

    def test_context_changes_both_states(self):
        base = compare(self.p, self.s)
        for context, multiplier in [({"monthly_volume": 2000}, 2), ({"hourly_cost_rub": 1500}, 1.25)]:
            self.s["comparison_context"] = context
            changed = compare(self.p, self.s)
            for side in ("as_is", "to_be"):
                self.assertEqual(changed[side]["cycle_minutes"], base[side]["cycle_minutes"])
                self.assertAlmostEqual(changed[side]["monthly_labor_cost_rub"], base[side]["monthly_labor_cost_rub"] * multiplier)

    def test_invalid_processes(self):
        for mutate in [lambda p: p["steps"][0].update(processing_min=-1),
                       lambda p: p["steps"][0].update(next_steps=["unknown"]),
                       lambda p: p["steps"][1].update(step_id="s1"),
                       lambda p: p["steps"][-1].update(next_steps=["s1"]),
                       lambda p: p["steps"][0].update(processing_min=float("nan")),
                       lambda p: p.update(monthly_volume=True),
                       lambda p: p["steps"][0].update(processing_min=float("inf"))]:
            p = deepcopy(self.p); mutate(p)
            with self.assertRaises(InputError):
                validate_process(p)

    def test_invalid_scenarios(self):
        for mutate in [lambda s: s.update(process_id="foreign"),
                       lambda s: s["step_overrides"][0].update(step_id="unknown"),
                       lambda s: s["step_overrides"].append(deepcopy(s["step_overrides"][0])),
                       lambda s: s["step_overrides"][0].update(processing_factor=0.5),
                       lambda s: s["step_overrides"][0].update(waiting_factor=0.5),
                       lambda s: s["step_overrides"][0].pop("waiting_assumption"),
                       lambda s: s["step_overrides"][0].update(processing_assumption=" "),
                       lambda s: s["step_overrides"][1].pop("human_control"),
                       lambda s: s["step_overrides"][3].update(technology="llm_assistant"),
                       lambda s: s["step_overrides"][3].update(processing_min=1),
                       lambda s: s["step_overrides"][0].update(next_steps=[]),
                       lambda s: s["step_overrides"][0].update(waiting_min=-1)]:
            scenario = deepcopy(self.s); mutate(scenario)
            with self.assertRaises(InputError):
                apply_scenario(self.p, scenario)

    def test_waiting_and_errors_do_not_change_labor(self):
        baseline = metrics(self.p)
        for s in self.p["steps"]:
            s["waiting_min"] *= 10
            s["error_rate"] = 1
        self.assertEqual(metrics(self.p)["monthly_labor_cost_rub"], baseline["monthly_labor_cost_rub"])

    def test_zero_denominators_and_negative_savings(self):
        for s in self.p["steps"]:
            s["processing_min"] = s["waiting_min"] = 0
        scenario = analyze(self.p)["scenario"]
        self.assertIsNone(compare(self.p, scenario)["delta"]["cycle_reduction_percent"])
        scenario["step_overrides"][0].update(processing_min=10, processing_assumption="Ухудшение")
        result = compare(self.p, scenario)
        self.assertLess(result["delta"]["gross_labor_saving_rub_per_month"], 0)
        self.assertIsNone(result["delta"]["active_reduction_percent"])

    def test_no_forced_improvements_and_generalization(self):
        p = load("processes/P003.json")
        p["process_id"] = "unseen-id"
        for i, step in enumerate(p["steps"]):
            step["step_id"] = f"new-{i}"
            step["next_steps"] = [f"new-{i+1}"] if i < len(p["steps"])-1 else []
        analysis = analyze(p)
        self.assertTrue(all(not r["signals"] for r in analysis["recommendations"]))
        self.assertTrue(all(r["technology"] in ("manual", "none") for r in analysis["recommendations"]))
        self.assertEqual(apply_scenario(p, analysis["scenario"]), p)

    def test_recommendations_have_evidence_and_controls(self):
        analysis = analyze(self.p)
        self.assertEqual(analysis["recommendations"][2]["technology"], "rules_api")
        self.assertTrue(analysis["recommendations"][1]["human_control"])
        self.assertEqual(compare(self.p, analysis["scenario"])["delta"]["gross_labor_saving_rub_per_month"], 0)
        self.assertEqual(analysis, analyze(self.p))
        for r in analysis["recommendations"]:
            self.assertTrue(r["rationale"] and r["limitation"] and r["effect_hypothesis"])

    def test_missing_optional_error_rate(self):
        for step in self.p["steps"]:
            step.pop("error_rate")
        self.assertEqual(metrics(self.p)["active_minutes"], 68)
        analyze(self.p)

    def test_overflow_rejected(self):
        self.p["monthly_volume"] = 10 ** 400
        with self.assertRaises(InputError):
            metrics(self.p)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_interface_examples_and_evaluation(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        # Интерфейс собирается Vite: имена ассетов берём из самой страницы.
        assets = re.findall(r'(?:src|href)="(/static/assets/[^"]+)"', page.text)
        self.assertTrue(assets)
        for asset in assets:
            self.assertEqual(self.client.get(asset).status_code, 200)
        for pid in ("P001", "P002", "P003"):
            p = self.client.get("/api/examples/" + pid).json()
            response = self.client.post("/api/evaluate", json={"process": p})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["comparison"]["as_is"], metrics(p))

    def test_malformed_requests(self):
        for payload in ("{", "[]", '{"process": null}', '{"process": {}}', '{"process": NaN}'):
            response = self.client.post("/api/evaluate", content=payload)
            self.assertEqual(response.status_code, 422)
            self.assertIn("error", response.json())
        self.assertEqual(self.client.get("/api/examples/unknown").status_code, 422)


if __name__ == "__main__":
    unittest.main()
