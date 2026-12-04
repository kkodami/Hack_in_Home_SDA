"""Валидация: читаемые ошибки по-русски, единый формат, все ошибки списком."""
import unittest

from architect.validation import validate_process, validate_scenario, validate_settings
from helpers import deepcopy, process, scenario, synthetic


def by_code(errors, code):
    return [e for e in errors if e["code"] == code]


class ProcessValidationTests(unittest.TestCase):
    def setUp(self):
        self.p = process("P001")

    def check(self, mutate):
        p = deepcopy(self.p)
        mutate(p)
        errors, _ = validate_process(p)
        self.assertTrue(errors)
        for e in errors:
            self.assertEqual(set(e), {"code", "path", "message", "hint"})
        return errors

    def test_examples_are_valid(self):
        for pid in ("P001", "P002", "P003"):
            self.assertEqual(validate_process(process(pid))[0], [])

    def test_missing_required_field(self):
        errors = self.check(lambda p: p["steps"][2].pop("waiting_min"))
        e = by_code(errors, "schema.required")[0]
        self.assertEqual(e["path"], "steps[2].waiting_min")
        self.assertIn("Сверка реквизитов", e["message"])
        self.assertIn("waiting_min", e["message"])

    def test_extra_field_with_suggestion(self):
        errors = self.check(lambda p: p["steps"][0].update(procesing_min=1))
        e = by_code(errors, "schema.additionalProperties")[0]
        self.assertEqual(e["path"], "steps[0].procesing_min")
        self.assertIn("processing_min", e["hint"])

    def test_enum_lists_allowed_values(self):
        errors = self.check(lambda p: p["steps"][0].update(automation_policy="auto"))
        e = by_code(errors, "schema.enum")[0]
        for value in ("allow", "human_review", "manual_only", "«auto»"):
            self.assertIn(value, e["message"])

    def test_wrong_type_boolean_is_not_number(self):
        errors = self.check(lambda p: p.update(monthly_volume=True))
        e = by_code(errors, "schema.type")[0]
        self.assertIn("true", e["message"])
        self.assertIn("целое число", e["message"])

    def test_string_number(self):
        e = by_code(self.check(lambda p: p["steps"][0].update(processing_min="8")), "schema.type")[0]
        self.assertIn("в кавычках", e["message"])

    def test_empty_steps(self):
        e = by_code(self.check(lambda p: p.update(steps=[])), "schema.minItems")[0]
        self.assertIn("хотя бы один", e["message"])

    def test_more_than_30_steps(self):
        p = synthetic(31)
        errors, _ = validate_process(p)
        e = by_code(errors, "schema.maxItems")[0]
        self.assertIn("31", e["message"])
        self.assertIn("30", e["message"])

    def test_error_rate_in_percent(self):
        e = by_code(self.check(lambda p: p["steps"][0].update(error_rate=8)), "schema.maximum")[0]
        self.assertIn("от 0 до 1", e["message"])

    def test_all_errors_returned_and_sorted(self):
        def mutate(p):
            p["steps"][10 % 6]["processing_min"] = -5
            p["steps"][0]["waiting_min"] = -1
            p["hourly_cost_rub"] = -1
        errors = self.check(mutate)
        self.assertEqual(len(errors), 3)
        self.assertEqual([e["path"] for e in errors], ["hourly_cost_rub", "steps[0].waiting_min", "steps[4].processing_min"])

    def test_natural_sort_of_indices(self):
        p = synthetic(12)
        p["steps"][10]["processing_min"] = -1
        p["steps"][2]["processing_min"] = -1
        paths = [e["path"] for e in validate_process(p)[0]]
        self.assertEqual(paths, ["steps[2].processing_min", "steps[10].processing_min"])

    def test_error_cap_50(self):
        p = synthetic(30)
        for s in p["steps"]:
            s["processing_min"] = -1
            s["waiting_min"] = -1
        self.assertEqual(len(validate_process(p)[0]), 50)

    def test_logic_codes(self):
        cases = {
            "logic.duplicate_step_id": lambda p: p["steps"][3].update(step_id="s1"),
            "logic.self_reference": lambda p: p["steps"][1].update(next_steps=["s2"]),
            "logic.not_linear": lambda p: p["steps"][1].update(next_steps=["s3", "s4"]),
            "logic.order_mismatch": lambda p: p["steps"][1].update(next_steps=["s4"]),
            "logic.last_step_has_next": lambda p: p["steps"][5].update(next_steps=["s1"]),
            "logic.unknown_next_step": lambda p: p["steps"][2].update(next_steps=["zzz"]),
        }
        for code, mutate in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, [e["code"] for e in self.check(mutate)])

    def test_missing_next_for_middle_step(self):
        e = by_code(self.check(lambda p: p["steps"][2].update(next_steps=[])), "logic.not_linear")[0]
        self.assertIn("s4", e["message"])

    def test_limits(self):
        e = by_code(self.check(lambda p: p.update(monthly_volume=10 ** 12)), "limits.number_too_large")[0]
        self.assertEqual(e["path"], "monthly_volume")
        e = by_code(self.check(lambda p: p["steps"][0].update(name="я" * 201)), "limits.string_too_long")[0]
        self.assertIn("201", e["message"])
        e = by_code(self.check(lambda p: p["steps"][0].update(processing_min=float("nan"))), "limits.non_finite")[0]
        self.assertIn("NaN", e["message"])

    def test_tiny_nonzero_rejected(self):
        e = by_code(self.check(lambda p: p["steps"][0].update(processing_min=1e-300)), "limits.number_too_small")[0]
        self.assertEqual(e["path"], "steps[0].processing_min")

    def test_warnings(self):
        p = deepcopy(self.p)
        p["hourly_cost_rub"] = 0
        for s in p["steps"]:
            s.pop("error_rate")
        _, warnings = validate_process(p)
        codes = {w["code"] for w in warnings}
        self.assertIn("warn.zero_hourly_cost", codes)
        self.assertIn("warn.missing_error_rate", codes)
        p = deepcopy(self.p)
        for s in p["steps"]:
            s["processing_min"] = s["waiting_min"] = 0
        self.assertIn("warn.all_times_zero", {w["code"] for w in validate_process(p)[1]})

    def test_non_object_inputs(self):
        for value in (None, [], "text", 5):
            errors, _ = validate_process(value)
            self.assertEqual(errors[0]["code"], "schema.type")
            self.assertEqual(errors[0]["path"], "$")


class ScenarioValidationTests(unittest.TestCase):
    def setUp(self):
        self.p = process("P001")
        self.s = scenario()

    def errors(self, mutate):
        s = deepcopy(self.s)
        mutate(s)
        return [e["code"] for e in validate_scenario(self.p, s)[0]]

    def test_published_scenario_valid(self):
        errors, warnings = validate_scenario(self.p, self.s)
        self.assertEqual(errors, [])
        # s5 (ручной этап): ожидание уменьшено отдельным организационным допущением — так требуют правила, не предупреждение
        self.assertNotIn("warn.waiting_reduced_without_technology", {w["code"] for w in warnings})

    def waiting_warnings(self, mutate):
        s = deepcopy(self.s)
        mutate(s["step_overrides"][4])  # s5, manual, ожидание 120 → 110
        errors, warnings = validate_scenario(self.p, s)
        self.assertEqual(errors, [])
        return [w for w in warnings if w["code"] == "warn.waiting_reduced_without_technology"]

    def test_waiting_assumption_copied_from_rationale_warns(self):
        found = self.waiting_warnings(lambda o: o.update(waiting_assumption=o["rationale"].upper() + "  "))
        self.assertEqual([w["path"] for w in found], ["step_overrides[4].waiting_assumption"])

    def test_waiting_assumption_copied_from_processing_assumption_warns(self):
        self.assertTrue(self.waiting_warnings(lambda o: o.update(waiting_assumption=o["processing_assumption"])))

    def test_waiting_assumption_too_short_warns(self):
        for text in ("очередь", "SLA 30 мин", "-", "10 → 5"):
            with self.subTest(text=text):
                self.assertTrue(self.waiting_warnings(lambda o: o.update(waiting_assumption=text)))

    def test_separate_waiting_assumption_no_warning(self):
        self.assertFalse(self.waiting_warnings(
            lambda o: o.update(waiting_assumption="Приоритизация очереди согласований и SLA 2 часа")))

    def test_waiting_not_reduced_no_warning(self):
        self.assertFalse(self.waiting_warnings(lambda o: o.update(waiting_min=120, waiting_assumption="-")))

    def test_missing_assumption(self):
        self.assertIn("scenario.missing_assumption", self.errors(lambda s: s["step_overrides"][2].pop("processing_assumption")))
        self.assertIn("scenario.missing_assumption", self.errors(lambda s: s["step_overrides"][2].update(processing_assumption="  ")))

    def test_both_value_and_factor_waiting(self):
        self.assertIn("scenario.both_value_and_factor", self.errors(lambda s: s["step_overrides"][0].update(waiting_factor=0.5)))

    def test_ocr_requires_human_control_even_with_allow(self):
        def mutate(s):
            s["step_overrides"][0]["technology"] = "ocr_llm_human_review"
        self.assertIn("policy.human_control_required", self.errors(mutate))

    def test_manual_only_equal_or_higher_time_allowed(self):
        def mutate(s):
            s["step_overrides"][3]["processing_min"] = 20
        s = deepcopy(self.s)
        mutate(s)
        errors, warnings = validate_scenario(self.p, s)
        self.assertEqual(errors, [])
        self.assertIn("warn.time_increased", {w["code"] for w in warnings})

    def test_factor_above_one_warning(self):
        s = deepcopy(self.s)
        o = s["step_overrides"][0]
        del o["processing_min"]
        o["processing_factor"] = 1.5
        self.assertIn("warn.factor_above_one", {w["code"] for w in validate_scenario(self.p, s)[1]})

    def test_empty_overrides_is_valid(self):
        s = deepcopy(self.s)
        s["step_overrides"] = []
        self.assertEqual(validate_scenario(self.p, s)[0], [])

    def test_non_object_override(self):
        s = deepcopy(self.s)
        s["step_overrides"][0] = None
        errors = validate_scenario(self.p, s)[0]
        self.assertEqual([e["code"] for e in errors], ["schema.type"])

    def test_extra_field_in_override(self):
        self.assertIn("schema.additionalProperties", self.errors(lambda s: s["step_overrides"][0].update(next_steps=[])))


class SettingsValidationTests(unittest.TestCase):
    def test_defaults(self):
        errors, applied = validate_settings(None)
        self.assertEqual(errors, [])
        self.assertEqual(applied["min_waiting_min"], 30)

    def test_bad_values(self):
        errors, _ = validate_settings({"min_waiting_min": -1, "x": 1, "error_rate_high": True})
        self.assertEqual({e["code"] for e in errors}, {"settings.out_of_range", "settings.unknown_key", "settings.type"})
        errors, _ = validate_settings({"error_rate_medium": 0.2, "error_rate_high": 0.1})
        self.assertEqual(errors[0]["code"], "settings.inconsistent")


if __name__ == "__main__":
    unittest.main()
