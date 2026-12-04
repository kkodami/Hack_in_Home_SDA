"""Публичные тесты приёмки P01–P16 (data/TESTS_PUBLIC.md) через HTTP API /api/v1."""
import json
import unittest

from helpers import TOL, client, codes, deepcopy, expected, process, scenario

MANUAL_TECH = ("manual", "none")


class PublicAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.c = client()
        self.p1 = process("P001")
        self.s1 = scenario()
        self.exp = expected()

    def calc(self, proc, scen=None):
        body = {"process": proc} if scen is None else {"process": proc, "scenario": scen}
        return self.c.post("/api/v1/calculate", json=body)

    def assertKpi(self, actual, reference):
        for key, value in reference.items():
            with self.subTest(key=key):
                self.assertAlmostEqual(actual[key], value, delta=TOL)

    def test_P01_load_P001_schema_and_graph(self):
        r = self.c.post("/api/v1/process/validate", json={"process": self.p1})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["summary"]["steps_count"], 6)
        self.assertEqual(body["summary"]["edges_count"], 5)
        self.assertEqual([n["id"] for n in body["graph"]["nodes"]], [s["step_id"] for s in self.p1["steps"]])
        expected_edges = [{"source": s["step_id"], "target": t} for s in self.p1["steps"] for t in s["next_steps"]]
        self.assertEqual(body["graph"]["edges"], expected_edges)
        self.assertEqual(body["process"], self.p1)

    def test_P02_as_is_P001(self):
        r = self.calc(self.p1)
        self.assertEqual(r.status_code, 200)
        self.assertKpi(r.json()["as_is"], self.exp["P001_as_is"])
        self.assertEqual(r.json()["as_is"], r.json()["to_be"])

    def test_P03_apply_published_scenario(self):
        original_p, original_s = deepcopy(self.p1), deepcopy(self.s1)
        r = self.calc(self.p1, self.s1)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertKpi(body["as_is"], self.exp["P001_as_is"])
        self.assertKpi(body["to_be"], self.exp["P001_to_be"])
        self.assertKpi(body["delta"], self.exp["P001_delta"])
        self.assertEqual([s["step_id"] for s in body["steps"]], [s["step_id"] for s in self.p1["steps"]])
        self.assertTrue(body["graph_unchanged"])
        self.assertEqual(self.p1, original_p)
        self.assertEqual(self.s1, original_s)

    def test_P04_context_volume_doubles_both_states(self):
        base = self.calc(self.p1, self.s1).json()
        s = deepcopy(self.s1)
        s["comparison_context"] = {"monthly_volume": 2000}
        changed = self.calc(self.p1, s).json()
        for side in ("as_is", "to_be"):
            self.assertAlmostEqual(changed[side]["monthly_labor_hours"], 2 * base[side]["monthly_labor_hours"], delta=TOL)
            self.assertAlmostEqual(changed[side]["monthly_labor_cost_rub"], 2 * base[side]["monthly_labor_cost_rub"], delta=TOL)
            for key in ("active_minutes", "waiting_minutes", "cycle_minutes"):
                self.assertEqual(changed[side][key], base[side][key])
        self.assertTrue(changed["context"]["overridden"])
        self.assertEqual(changed["context"]["original"], {"monthly_volume": 1000, "hourly_cost_rub": 1200})
        restored = self.calc(self.p1, self.s1).json()
        self.assertEqual(restored, base)
        self.assertFalse(restored["context"]["overridden"])

    def test_P05_context_rate_raises_cost_25_percent(self):
        base = self.calc(self.p1, self.s1).json()
        s = deepcopy(self.s1)
        s["comparison_context"] = {"hourly_cost_rub": 1500}
        changed = self.calc(self.p1, s).json()
        for side in ("as_is", "to_be"):
            self.assertAlmostEqual(changed[side]["monthly_labor_cost_rub"], 1.25 * base[side]["monthly_labor_cost_rub"], delta=TOL)
            self.assertEqual(changed[side]["monthly_labor_hours"], base[side]["monthly_labor_hours"])
            self.assertEqual(changed[side]["cycle_minutes"], base[side]["cycle_minutes"])

    def test_P06_negative_processing_rejected_with_clear_message(self):
        p = deepcopy(self.p1)
        p["steps"][1]["processing_min"] = -1
        r = self.c.post("/api/v1/process/validate", json={"process": p})
        self.assertEqual(r.status_code, 422)
        err = r.json()["errors"][0]
        self.assertEqual(err["code"], "schema.minimum")
        self.assertEqual(err["path"], "steps[1].processing_min")
        for fragment in ("Проверка комплекта документов", "s2", "-1", "отрицательн"):
            self.assertIn(fragment, err["message"])
        self.assertTrue(err["hint"])

    def test_P07_unknown_next_step_rejected(self):
        p = deepcopy(self.p1)
        p["steps"][0]["next_steps"] = ["missing"]
        r = self.c.post("/api/v1/process/validate", json={"process": p})
        self.assertEqual(r.status_code, 422)
        self.assertIn("logic.unknown_next_step", codes(r))
        err = next(e for e in r.json()["errors"] if e["code"] == "logic.unknown_next_step")
        self.assertEqual(err["path"], "steps[0].next_steps[0]")
        self.assertIn("missing", err["message"])

    def test_P08_P002_universal_import_and_metrics(self):
        p2 = process("P002")
        self.assertEqual(self.c.post("/api/v1/process/validate", json={"process": p2}).status_code, 200)
        self.assertKpi(self.calc(p2).json()["as_is"], self.exp["P002_as_is"])
        self.assertKpi(self.calc(process("P003")).json()["as_is"], self.exp["P003_as_is"])
        analysis = self.c.post("/api/v1/analyze", json={"process": p2}).json()
        self.assertKpi(analysis["as_is"], self.exp["P002_as_is"])

    def test_P09_P003_no_changes_needed(self):
        r = self.c.post("/api/v1/analyze", json={"process": process("P003")})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["verdict"]["status"], "no_changes_needed")
        self.assertTrue(body["verdict"]["reasons"])
        self.assertIn("2,9", body["verdict"]["summary"])
        for step in body["steps"]:
            self.assertEqual(step["signals"], [])
            self.assertEqual(step["recommendation"]["kind"], "keep")
            self.assertIn(step["recommendation"]["technology"], MANUAL_TECH)
        calc = self.calc(process("P003"), body["suggested_scenario"]).json()
        self.assertEqual(calc["delta"]["gross_labor_saving_rub_per_month"], 0)
        self.assertEqual(calc["delta"]["cycle_saved_per_case_min"], 0)

    def test_P10_manual_only_never_automated(self):
        for pid in ("P001", "P002", "P003"):
            p = process(pid)
            body = self.c.post("/api/v1/analyze", json={"process": p}).json()
            for step, src in zip(body["steps"], p["steps"]):
                if src["automation_policy"] != "manual_only":
                    continue
                with self.subTest(pid=pid, step=src["step_id"]):
                    rec = step["recommendation"]
                    self.assertEqual(rec["technology"], "manual")
                    self.assertIn(rec["kind"], ("keep", "organizational"))
                    self.assertIsNone(rec["effect_hypothesis"]["processing_factor"])
                    if rec["effect_hypothesis"]["waiting_factor"] is not None:
                        self.assertEqual(rec["kind"], "organizational")
                        self.assertIn("не автоматизация", rec["effect_hypothesis"]["waiting_assumption"])
        # Сценарий с автоматизацией manual_only отвергается
        s = deepcopy(self.s1)
        s["step_overrides"][3]["technology"] = "llm_assistant"
        self.assertIn("policy.manual_only_technology", codes(self.calc(self.p1, s)))
        s = deepcopy(self.s1)
        s["step_overrides"][4]["processing_min"] = 5
        self.assertIn("policy.manual_only_processing_reduced", codes(self.calc(self.p1, s)))
        # Организационное снижение ожидания с обоснованием — допустимо (как в опубликованном сценарии, s5)
        self.assertEqual(self.calc(self.p1, self.s1).status_code, 200)

    def test_P11_value_and_factor_together_rejected(self):
        s = deepcopy(self.s1)
        s["step_overrides"][1]["processing_factor"] = 0.5
        r = self.calc(self.p1, s)
        self.assertEqual(r.status_code, 422)
        err = next(e for e in r.json()["errors"] if e["code"] == "scenario.both_value_and_factor")
        self.assertIn("либо прямое значение, либо множитель", err["message"])
        self.assertIn("s2", err["message"])

    def test_P12_factor_from_original_not_compounded(self):
        s = deepcopy(self.s1)
        del s["step_overrides"][1]["processing_min"]
        s["step_overrides"][1]["processing_factor"] = 0.5
        first = self.calc(self.p1, s).json()
        second = self.calc(self.p1, s).json()
        self.assertEqual(first["steps"][1]["to_be"]["processing_min"], 9)
        self.assertEqual(first["steps"][1]["processing_source"], "factor")
        self.assertEqual(second["steps"][1]["to_be"]["processing_min"], 9)
        self.assertEqual(first, second)

    def test_P13_unknown_duplicate_foreign_rejected(self):
        cases = {
            "scenario.unknown_step": lambda s: s["step_overrides"][0].update(step_id="ghost"),
            "scenario.duplicate_step": lambda s: s["step_overrides"].append(deepcopy(s["step_overrides"][0])),
            "scenario.process_mismatch": lambda s: s.update(process_id="P999"),
        }
        for code, mutate in cases.items():
            with self.subTest(code=code):
                s = deepcopy(self.s1)
                mutate(s)
                r = self.c.post("/api/v1/scenario/validate", json={"process": self.p1, "scenario": s})
                self.assertEqual(r.status_code, 422)
                self.assertIn(code, codes(r))

    def test_P14_human_review_requires_concrete_control(self):
        s = deepcopy(self.s1)
        del s["step_overrides"][1]["human_control"]
        r = self.calc(self.p1, s)
        self.assertIn("policy.human_control_required", codes(r))
        s["step_overrides"][1]["human_control"] = "   "
        self.assertIn("policy.human_control_required", codes(self.calc(self.p1, s)))
        for pid in ("P001", "P002"):
            p = process(pid)
            body = self.c.post("/api/v1/analyze", json={"process": p}).json()
            for step, src in zip(body["steps"], p["steps"]):
                rec = step["recommendation"]
                if src["automation_policy"] == "human_review" and rec["technology"] not in MANUAL_TECH:
                    with self.subTest(pid=pid, step=src["step_id"]):
                        self.assertEqual(rec["kind"], "assist")
                        self.assertIn(src["role"], rec["human_control"])

    def test_P15_waiting_reduction_is_separate_assumption(self):
        s = deepcopy(self.s1)
        del s["step_overrides"][0]["waiting_assumption"]
        r = self.calc(self.p1, s)
        self.assertIn("scenario.missing_assumption", codes(r))
        for pid in ("P001", "P002", "P003"):
            body = self.c.post("/api/v1/analyze", json={"process": process(pid)}).json()
            for step in body["steps"]:
                eh = step["recommendation"]["effect_hypothesis"]
                has_wait_signal = any(sg["code"] == "waiting_bottleneck" for sg in step["signals"])
                with self.subTest(pid=pid, step=step["step_id"]):
                    if eh["waiting_factor"] is None:
                        self.assertIsNone(eh["waiting_assumption"])
                    else:
                        self.assertTrue(has_wait_signal)
                        self.assertIn("не следует из сокращения активной работы", eh["waiting_assumption"])
                    if eh["processing_factor"] is not None and not has_wait_signal:
                        self.assertIsNone(eh["waiting_factor"])

    def test_P16_reset_restores_as_is_and_input_untouched(self):
        raw = json.dumps(self.p1, ensure_ascii=False)
        changed = deepcopy(self.s1)
        changed["comparison_context"] = {"monthly_volume": 5000, "hourly_cost_rub": 2000}
        self.calc(self.p1, changed)
        reset = self.calc(self.p1).json()
        self.assertKpi(reset["as_is"], self.exp["P001_as_is"])
        self.assertEqual(reset["as_is"], reset["to_be"])
        self.assertFalse(reset["context"]["overridden"])
        self.assertEqual(json.dumps(self.p1, ensure_ascii=False), raw)
        self.assertEqual(process("P001"), self.p1)


if __name__ == "__main__":
    unittest.main()
