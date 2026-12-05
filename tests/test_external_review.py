"""Исправления по внешней проверке кода: ложная экономия при объединении, потеря запрета автоматизации
при переименовании этапа моделью, точка безубыточности при ухудшающем To-Be."""
import unittest
from copy import deepcopy

from architect import llm
from helpers import client, process, scenario

TEXT = ("Процесс: Выдача справки\n300 заявок в месяц\nСтавка 900 ₽/час\n"
        "1. Регистрация заявки — оператор, 6 мин работа, только вручную\n"
        "2. Рассылка ответа — сервис, 15 мин работа, ожидание 1 ч")


def model_answer(names):
    return {"process": {"name": "Выдача справки", "monthly_volume": 300, "hourly_cost_rub": 900, "steps": [
        {"name": n, "role": "Оператор", "action_type": "data_entry", "processing_min": 6, "waiting_min": 0,
         "automation_policy": "allow"} for n in names]}}


class MergeTinyTimesTests(unittest.TestCase):
    """Сумма очень малых времён округлялась до 0 — объединение ручных этапов выглядело как экономия."""

    def merge(self, value, volume):
        p = process("P001")
        p["monthly_volume"] = volume
        for s in p["steps"][:2]:
            s["processing_min"] = value
            s["automation_policy"] = "manual_only"
        op = {"op": "merge", "step_ids": ["s1", "s2"], "justification": "проверка",
              "new_step": {"step_id": "m", "name": "Объединённый", "role": "Оператор", "action_type": "data_entry"}}
        r = client().post("/api/v1/restructure", json={"process": p, "operations": [op]})
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r.json()

    def test_no_false_saving(self):
        for value in (1e-7, 3e-9, 0.1234567, 0.0000004):
            with self.subTest(value=value):
                body = self.merge(value, 1_000_000_000)
                self.assertEqual(body["delta"]["gross_labor_saving_rub_per_month"], 0)
                self.assertEqual(body["delta"]["active_saved_per_case_min"], 0)
                merged = next(s for s in body["process"]["steps"] if s["step_id"] == "m")
                self.assertGreaterEqual(merged["processing_min"], 2 * value * (1 - 1e-12))

    def test_ordinary_sum_unchanged(self):
        p = process("P001")
        op = {"op": "merge", "step_ids": ["s1", "s2"], "justification": "проверка",
              "new_step": {"step_id": "m", "name": "Объединённый", "role": "Оператор", "action_type": "data_entry"}}
        body = client().post("/api/v1/restructure", json={"process": p, "operations": [op]}).json()
        merged = next(s for s in body["process"]["steps"] if s["step_id"] == "m")
        self.assertEqual(merged["processing_min"], 26)
        self.assertEqual(merged["waiting_min"], 52)


class DraftPolicyTests(unittest.TestCase):
    """Модель переименовала этап — запрет «только вручную» из текста человека не должен исчезнуть."""

    def policies(self, names):
        draft, unresolved, notes = llm.sanitize_draft(model_answer(names), TEXT, {})
        return [s["automation_policy"] for s in draft["steps"]], unresolved, notes

    def test_renamed_step_keeps_ban(self):
        policies, _, notes = self.policies(["Ввод заявки", "Отправка"])
        self.assertEqual(policies[0], "manual_only")
        self.assertEqual(policies[1], "allow")
        self.assertTrue(any("Ввод заявки" in n for n in notes))

    def test_ambiguous_mapping_asks_human(self):
        policies, unresolved, _ = self.policies(["Ввод заявки", "Ещё этап", "Отправка"])
        self.assertEqual(policies, ["manual_only"] * 3)
        asked = [u["path"] for u in unresolved if u["path"].endswith(".automation_policy")]
        self.assertEqual(len(asked), 3)

    def test_exact_names_unchanged(self):
        policies, unresolved, _ = self.policies(["Регистрация заявки", "Рассылка ответа"])
        self.assertEqual(policies, ["manual_only", "allow"])
        self.assertFalse([u for u in unresolved if u["path"].endswith(".automation_policy")])


class BreakEvenWorseningTests(unittest.TestCase):
    """To-Be увеличивает трудозатраты, ежемесячных затрат нет — точки безубыточности нет, а не «0»."""

    def test_no_break_even_when_to_be_is_worse(self):
        s = deepcopy(scenario())
        o = s["step_overrides"][0]
        for key in ("processing_factor", "processing_min"):
            o.pop(key, None)
        o["processing_min"] = 500
        o.setdefault("processing_assumption", "Проверка: этап стал дольше.")
        r = client().post("/api/v1/economics", json={"process": process("P001"), "scenario": s,
                                                    "costs": {"one_time_rub": 1000, "monthly_rub": 0}})
        self.assertEqual(r.status_code, 200, r.text[:300])
        be = r.json()["break_even"]
        self.assertIsNone(be["monthly_volume_break_even"])
        self.assertNotIn("при любом объёме", str(be))


if __name__ == "__main__":
    unittest.main()
