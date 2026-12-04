"""Движок анализа и калькулятор: детерминизм, неизменность входа, полнота рекомендаций, обобщение."""
import json
import unittest

from architect import analysis, calc
from architect.validation import validate_process, validate_scenario, validate_settings
from helpers import DATA, deepcopy, process, scenario, synthetic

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
        self.assertIn("существующей автоматизации", rec["rationale"])
        self.assertNotIn("четырёх глаз", rec["rationale"])


EXAMPLES = DATA.parent / "examples" / "valid"


def example(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def all_processes():
    return [process(p) for p in ("P001", "P002", "P003")] + [example(f"V{i:02d}") for i in range(1, 11)]


def step(result, step_id):
    return next(s for s in result["steps"] if s["step_id"] == step_id)


def codes_of(st):
    return {sg["code"] for sg in st["signals"]}


class ExpertReviewTests(unittest.TestCase):
    """Поведение движка на опубликованных примерах глазами эксперта: без ложных сигналов и пропусков."""

    def test_waiting_signal_needs_contribution_to_process_waiting(self):
        r = run(process("P001"))
        s4 = step(r, "s4")
        # s4: 60 мин ожидания при 15 мин работы, вклад 24,49% ≥ 20% — второе по величине узкое место, сигнал остаётся
        self.assertIn("waiting_bottleneck", codes_of(s4))
        self.assertIn("вклад в суммарное ожидание процесса 24,49%", s4["signals"][0]["evidence"])
        # порог раскрыт и редактируется: при минимальном вкладе 25% у s4 сигнала нет, у s5 (48,98%) — есть
        strict = run(process("P001"), dict(DEFAULTS, min_waiting_share_pct=25))
        self.assertNotIn("waiting_bottleneck", codes_of(step(strict, "s4")))
        self.assertEqual(step(strict, "s4")["recommendation"]["kind"], "keep")
        self.assertIn("waiting_bottleneck", codes_of(step(strict, "s5")))

    def test_V05_all_manual_only_only_main_queues_flagged(self):
        r = run(example("V05"))
        waiting = {s["step_id"] for s in r["steps"] if "waiting_bottleneck" in codes_of(s)}
        self.assertEqual(waiting, {"s3", "s6"})
        self.assertEqual(r["verdict"]["main_bottleneck_step_id"], "s6")
        for s in r["steps"]:
            rec = s["recommendation"]
            self.assertEqual(rec["technology"], "manual")
            self.assertIsNone(rec["effect_hypothesis"]["processing_factor"])
        s1 = step(r, "s1")["recommendation"]
        self.assertEqual(s1["kind"], "keep")
        self.assertIn("минимального вклада 20%", s1["rationale"])
        self.assertIn("1\u00a0440 мин", s1["rationale"])
        self.assertIn("Активное время не меняется", r["verdict"]["summary"])
        self.assertTrue(any("выполняются только вручную" in o for o in r["verdict"]["observations"]))
        self.assertFalse(any("manual_only" in o for o in r["verdict"]["observations"]))
        self.assertEqual(r["suggested_effect"]["delta"]["gross_labor_saving_rub_per_month"], 0)

    def test_V06_fully_automated_no_changes(self):
        r = run(example("V06"))
        self.assertEqual(r["verdict"]["status"], "no_changes_needed")
        self.assertEqual(r["verdict"]["flagged_steps"], [])
        for s in r["steps"]:
            self.assertEqual((s["recommendation"]["kind"], s["recommendation"]["technology"]), ("keep", "none"))
            self.assertFalse(s["facts"]["material"])
        self.assertTrue(any("машинное время" in x for x in r["verdict"]["reasons"]))
        self.assertIn("все этапы выполняет сервис", r["verdict"]["summary"])

    def test_V07_single_human_step_with_errors(self):
        r = run(example("V07"))
        self.assertEqual(r["verdict"]["flagged_steps"], ["s4", "s5"])
        s4 = step(r, "s4")["recommendation"]
        self.assertEqual((s4["kind"], s4["technology"]), ("assist", "classic_ml"))
        self.assertIn("Специалист по документам принимает решение самостоятельно", s4["human_control"])
        self.assertTrue(any("разметку нужно очистить" in x for x in s4["limitations"]))
        self.assertEqual(s4["effect_hypothesis"]["waiting_factor"], 0.9)  # исполнитель остаётся человеком
        self.assertEqual(step(r, "s5")["recommendation"]["kind"], "organizational")
        for sid in ("s1", "s2", "s3", "s6", "s7", "s8"):
            self.assertEqual(step(r, sid)["recommendation"]["technology"], "none")

    def test_V08_zero_times(self):
        r = run(example("V08"))
        self.assertEqual(r["verdict"]["status"], "no_changes_needed")
        self.assertIn("нулевые времена", r["verdict"]["summary"])
        for s in r["steps"]:
            self.assertEqual(s["signals"], [])
            self.assertIn("нулевые времена", s["recommendation"]["rationale"])

    def test_V03_single_step_no_share_signal_and_small_effect_caveat(self):
        r = run(example("V03"))
        s1 = r["steps"][0]
        self.assertNotIn("high_active_share", codes_of(s1))
        self.assertEqual(s1["recommendation"]["technology"], "template_automation")
        self.assertTrue(any(x.startswith("Эффект невелик") for x in s1["recommendation"]["limitations"]))
        self.assertIn("из 1 этапа", r["verdict"]["title"])
        self.assertNotIn("1 из 1 этапов", r["verdict"]["title"] + r["verdict"]["summary"])

    def test_V10_expert_judgment_low_volume_and_other(self):
        p = example("V10")
        r = run(p)
        for sid in ("step-A.2", "шаг-Б.1"):
            rec = step(r, sid)["recommendation"]
            self.assertEqual(rec["technology"], "manual")
            ml = next(a for a in rec["alternatives_rejected"] if a["technology"] == "classic_ml")
            self.assertIn("120 экземпляров в месяц < порога 500", ml["reason"])
        for sid in ("step-A.1", "шаг-Б.2"):
            rec = step(r, sid)["recommendation"]
            self.assertEqual(rec["technology"], "manual")
            self.assertIn("декомпозиция", rec["rationale"])
        p["monthly_volume"] = 600
        rec = step(run(p), "step-A.2")["recommendation"]
        self.assertEqual((rec["kind"], rec["technology"]), ("assist", "classic_ml"))
        self.assertIn("Эксперт по продуктам принимает решение самостоятельно", rec["human_control"])

    def test_V09_short_steps_at_high_volume_are_material(self):
        r = run(example("V09"))
        s2 = step(r, "s2")
        self.assertIsNone(s2["facts"]["automated_reason"])
        self.assertEqual(s2["recommendation"]["technology"], "rules_api")
        self.assertIn("порога крупного этапа 160 ч/мес", s2["signals"][0]["evidence"])
        lenient = run(example("V09"), dict(DEFAULTS, high_monthly_hours=10 ** 6))
        self.assertEqual(step(lenient, "s2")["recommendation"]["technology"], "none")

    def test_human_check_floor(self):
        r = run(example("V02"))
        eh = step(r, "s2")["recommendation"]["effect_hypothesis"]
        self.assertEqual(eh["processing_factor"], 0.67)
        self.assertEqual(eh["processing_floor_min"], 2)
        self.assertIn("не короче 2 мин", eh["processing_assumption"])
        floor = DEFAULTS["min_human_check_min"]
        for p in all_processes():
            for s, src in zip(run(p)["steps"], p["steps"]):
                rec = s["recommendation"]
                if rec["kind"] == "assist":
                    with self.subTest(pid=p["process_id"], step=src["step_id"]):
                        self.assertGreaterEqual(rec["effect_hypothesis"]["processing_min_after"] + 1e-9,
                                                min(floor, src["processing_min"]))
        p = synthetic(1)
        p["steps"][0].update(action_type="document_analysis", automation_policy="human_review", role="Специалист",
                             processing_min=2, waiting_min=0, error_rate=0)
        p["steps"][0].pop("description", None)
        p["monthly_volume"] = 100000
        rec = run(p)["steps"][0]["recommendation"]
        self.assertNotEqual(rec["kind"], "assist")  # этап 2 мин, проверка не короче 2 мин → экономии не остаётся
        self.assertTrue(any("экономии не остаётся" in a["reason"] for a in rec["alternatives_rejected"]))

    def test_reporting_template_cue_beats_llm(self):
        rec = step(run(example("V01")), "s7")["recommendation"]
        self.assertEqual((rec["kind"], rec["technology"]), ("assist", "template_automation"))
        self.assertIn("Юрист", rec["human_control"])

    def test_keywords_match_word_start_only(self):
        self.assertNotIn("free_text", analysis._cues("Учёт контекста клиента"))
        self.assertNotIn("structured", analysis._cues("Предложения по формулировкам"))
        self.assertNotIn("structured", analysis._cues("Нестандартный случай"))
        self.assertNotIn("no_api", analysis._cues("Проверка переноса строк в интерфейсе"))
        self.assertEqual(analysis._cues("Неструктурированный скан")["scan"], ["скан", "неструктур"])
        self.assertIn("structured", analysis._cues("Проверка по фиксированным формулам"))

    def test_service_waiting_gets_service_measures(self):
        p = synthetic(2)
        p["steps"][0].update(role="Сервис", action_type="data_lookup", processing_min=0.5, waiting_min=120, error_rate=0)
        p["steps"][1].update(role="Оператор", action_type="data_entry", processing_min=5, waiting_min=5, error_rate=0)
        rec = run(p)["steps"][0]["recommendation"]
        self.assertEqual((rec["kind"], rec["technology"]), ("organizational", "none"))
        self.assertIn("по событию", rec["rationale"])
        self.assertNotIn("SLA", rec["rationale"] + rec["effect_hypothesis"]["waiting_assumption"])

    def test_waiting_factor_does_not_depend_on_technology(self):
        """P15: сокращение ожидания — отдельное организационное допущение; автоматизация его не увеличивает."""
        p = synthetic(2)
        p["steps"][0].update(role="Оператор", action_type="data_entry", automation_policy="allow", processing_min=10,
                             waiting_min=200, error_rate=0)
        p["steps"][0].pop("description", None)
        p["steps"][1].update(waiting_min=0, processing_min=1, error_rate=0)
        automated = run(p)["steps"][0]["recommendation"]
        self.assertEqual(automated["kind"], "automate")
        q = deepcopy(p)
        q["steps"][0]["automation_policy"] = "manual_only"
        manual = run(q)["steps"][0]["recommendation"]
        self.assertEqual(manual["kind"], "organizational")
        for rec in (automated, manual):
            eh = rec["effect_hypothesis"]
            self.assertEqual(eh["waiting_factor"], 0.9)
            self.assertIn("не следствие технологии", eh["waiting_assumption"])
            self.assertIn("регламент срока взятия в работу", eh["waiting_assumption"])
            self.assertIn("очередь по приоритету", eh["waiting_assumption"])
            self.assertNotIn("без очереди к сотруднику", eh["waiting_assumption"])
        self.assertIn("на ожидание она в этой гипотезе не влияет", automated["effect_hypothesis"]["waiting_assumption"])

    def test_distributed_waiting_observation(self):
        v04 = run(example("V04"))
        self.assertFalse(any("waiting_bottleneck" in codes_of(s) for s in v04["steps"]))
        self.assertTrue(any("распределено по этапам" in o for o in v04["verdict"]["observations"]))
        self.assertEqual(run(process("P003"))["verdict"]["observations"], [])

    def test_assumptions_explain_basis(self):
        for p in all_processes():
            for s in run(p)["steps"]:
                eh = s["recommendation"]["effect_hypothesis"]
                with self.subTest(pid=p["process_id"], step=s["step_id"]):
                    if eh["processing_factor"] is not None:
                        self.assertIn("Основание:", eh["processing_assumption"])
                        self.assertIn("не прогноз", eh["processing_assumption"])
                    if eh["waiting_factor"] is not None:
                        self.assertIn("Основание:", eh["waiting_assumption"])

    def test_verdict_summary_does_not_repeat_reasons(self):
        for p in all_processes():
            v = run(p)["verdict"]
            sentences = [x.strip() for x in v["summary"].split(". ") if len(x.strip()) > 20]
            with self.subTest(pid=p["process_id"]):
                for reason in v["reasons"]:
                    for sentence in sentences:
                        self.assertNotIn(sentence.rstrip("."), reason)

    def test_texts_grammar_and_no_artifacts(self):
        bad = ("None", "  ", "..", ": :", "этапов этапов", " 1 из 1 этапов")
        for p in all_processes():
            r = run(p)
            texts = [r["verdict"]["title"], r["verdict"]["summary"], *r["verdict"]["reasons"]]
            for s in r["steps"]:
                rec = s["recommendation"]
                texts += [rec["problem"], rec["rationale"], rec["policy_note"], *rec["arguments"], *rec["limitations"],
                          *(a["reason"] for a in rec["alternatives_rejected"]), *(x["mitigation"] for x in rec["risks"])]
                for k in ("processing_assumption", "waiting_assumption"):
                    if rec["effect_hypothesis"][k]:
                        texts.append(rec["effect_hypothesis"][k])
            for t in texts:
                with self.subTest(pid=p["process_id"], text=t[:60]):
                    self.assertTrue(t.strip())
                    for b in bad:
                        self.assertNotIn(b, t)

    def test_no_hardcoding_on_examples(self):
        for name in ("V05", "V07", "V10"):
            p = example(name)
            original = techs(run(p))
            p["process_id"], p["name"] = "X", "Неизвестный процесс"
            for i, s in enumerate(p["steps"]):
                s["step_id"], s["name"] = f"n{i}", f"Этап {i}"
                s["next_steps"] = [f"n{i + 1}"] if i + 1 < len(p["steps"]) else []
            self.assertEqual(validate_process(p)[0], [])
            self.assertEqual(list(original.values()), list(techs(run(p)).values()))

    def test_examples_suggested_scenarios_validate(self):
        for p in all_processes():
            with self.subTest(pid=p["process_id"]):
                self.assertEqual(validate_scenario(p, run(p)["suggested_scenario"])[0], [])

    def test_error_argument_names_triggered_threshold(self):
        # В аргументе рекомендации тот же порог, что в сигнале: 8% — «≥ порога 5%», 3% — «≥ порога 3%».
        r = run(process("P001"))
        for sid, thr in (("s2", "5%"), ("s1", "3%")):
            st = step(r, sid)
            sig = next(x for x in st["signals"] if x["code"] == "high_error_rate")
            self.assertTrue(sig["evidence"].endswith(f"≥ порога {thr}"))
            args = [a for a in st["recommendation"]["arguments"] if a.startswith("Доля ошибок")]
            self.assertEqual(len(args), 1)
            self.assertIn(f"≥ порога {thr}:", args[0])

    def test_suggested_scenarios_do_not_warn_about_own_waiting_assumptions(self):
        # Движок сокращает ожидание отдельным организационным допущением — на своих же сценариях не предупреждает.
        for p in all_processes():
            with self.subTest(pid=p["process_id"]):
                warnings = validate_scenario(p, run(p)["suggested_scenario"])[1]
                self.assertNotIn("warn.waiting_reduced_without_technology", {w["code"] for w in warnings})

    def test_new_settings_are_disclosed_and_validated(self):
        for key in ("min_waiting_share_pct", "high_monthly_hours", "min_volume_for_ml", "min_human_check_min"):
            self.assertIn(key, DEFAULTS)
        errors, _ = validate_settings({"min_waiting_share_pct": 101})
        self.assertTrue(errors)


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
