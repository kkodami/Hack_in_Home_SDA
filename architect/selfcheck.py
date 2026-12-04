"""Живая самопроверка: публичные тесты P01–P16 (data/TESTS_PUBLIC.md) на реальных функциях движка.

Каждая проверка заново читает файлы data/, вызывает валидацию, расчёт и анализ и сравнивает
фактические значения с ожидаемыми. Сбой одной проверки не влияет на остальные. Результат
детерминирован: никаких случайных чисел, времени и сети.
"""
import json
from copy import deepcopy

from . import __version__, analysis, calc
from .catalog import DATA_DIR, NON_AUTOMATION_TECHNOLOGIES
from .validation import build_graph, short, summarize, validate_process, validate_scenario, validate_settings

TOL = 0.01
TIME_KEYS = ("active_minutes", "waiting_minutes", "cycle_minutes")


def _load(relpath):
    """Чтение файла организаторов из data/ (relpath — из фиксированного списка ниже, не из запроса)."""
    return json.loads((DATA_DIR / relpath).read_text(encoding="utf-8"))


def _process(pid):
    return _load(f"processes/{pid}.json")


def _scenario():
    return _load("scenario_P001_to_be.json")


def _expected():
    return _load("tests/expected_public_metrics.json")


def _num(value):
    return calc.ru(calc.D(value), 2) if value is not None else "null"


def _times(k):
    return " / ".join(_num(k[key]) for key in TIME_KEYS) + " мин"


def _close(actual, reference):
    """Сверка KPI с эталоном с допуском 0.01 → список расхождений."""
    return [f"{key}: {_num(actual.get(key))} вместо {_num(value)}" for key, value in reference.items()
            if actual.get(key) is None or abs(actual[key] - value) > TOL]


def _codes(errors):
    return [e["code"] for e in errors]


def _settings():
    return validate_settings(None)[1]


def _analyze(process):
    errors, _ = validate_process(process)
    if errors:
        raise ValueError(f"процесс {process.get('process_id')} не прошёл валидацию: {errors[0]['code']}")
    return analysis.analyze(deepcopy(process), _settings())


def _compute(process, scenario=None):
    errors, _ = validate_process(process)
    if not errors and scenario is not None:
        errors, _ = validate_scenario(process, scenario)
    if errors:
        raise ValueError(f"вход не прошёл валидацию: {errors[0]['code']} ({errors[0]['path']})")
    return calc.compute(process, scenario)


# ------------------------------------------------------------------ проверки (каждая → (passed, actual))

def p01():
    p = _process("P001")
    errors, _ = validate_process(p)
    summary, graph = summarize(p), build_graph(p)
    nodes_ok = [n["id"] for n in graph["nodes"]] == [s["step_id"] for s in p["steps"]]
    edges_ok = graph["edges"] == [{"source": s["step_id"], "target": t} for s in p["steps"] for t in s["next_steps"]]
    passed = not errors and summary["steps_count"] == 6 and summary["edges_count"] == 5 and nodes_ok and edges_ok
    return passed, (f"{summary['steps_count']} этапов, {summary['edges_count']} связей, ошибок валидации: {len(errors)}; "
                    f"граф {'построен из входных данных' if nodes_ok and edges_ok else 'не совпадает с входными данными'}")


def p02():
    r = _compute(_process("P001"))
    diff = _close(r["as_is"], _expected()["P001_as_is"])
    return not diff, (f"{_times(r['as_is'])}; {_num(r['as_is']['monthly_labor_hours'])} ч/мес; "
                      f"{_num(r['as_is']['monthly_labor_cost_rub'])} ₽/мес" + (f"; расхождения: {'; '.join(diff)}" if diff else ""))


def p03():
    p, s = _process("P001"), _scenario()
    p_copy, s_copy = deepcopy(p), deepcopy(s)
    r = _compute(p, s)
    exp = _expected()
    diff = _close(r["to_be"], exp["P001_to_be"]) + _close(r["as_is"], exp["P001_as_is"]) + _close(r["delta"], exp["P001_delta"])
    same_steps = [x["step_id"] for x in r["steps"]] == [x["step_id"] for x in p["steps"]] and r["graph_unchanged"]
    untouched = p == p_copy and s == s_copy
    passed = not diff and same_steps and untouched
    return passed, (f"To-Be {_times(r['to_be'])}; этапы и связи {'те же' if same_steps else 'ИЗМЕНЕНЫ'}; "
                    f"As-Is {'не изменён' if untouched else 'ИЗМЕНЁН'}" + (f"; расхождения: {'; '.join(diff)}" if diff else ""))


def p04():
    p, s = _process("P001"), _scenario()
    base = _compute(p, s)
    changed_s = deepcopy(s)
    changed_s["comparison_context"] = {"monthly_volume": 2000}
    changed = _compute(p, changed_s)
    problems = []
    for side in ("as_is", "to_be"):
        for key in ("monthly_labor_hours", "monthly_labor_cost_rub"):
            if abs(changed[side][key] - 2 * base[side][key]) > TOL:
                problems.append(f"{side}.{key} не удвоился")
        if any(changed[side][k] != base[side][k] for k in TIME_KEYS):
            problems.append(f"{side}: минуты на экземпляр изменились")
    restored = _compute(p, s)
    if restored != base or restored["context"]["overridden"]:
        problems.append("исходный контекст не восстановился")
    return not problems, (f"часы As-Is {_num(base['as_is']['monthly_labor_hours'])} → {_num(changed['as_is']['monthly_labor_hours'])}, "
                          f"To-Be {_num(base['to_be']['monthly_labor_hours'])} → {_num(changed['to_be']['monthly_labor_hours'])}; "
                          f"минуты {_times(changed['to_be'])}" + (f"; проблемы: {'; '.join(problems)}" if problems else
                                                                   "; исходный контекст восстановлен"))


def p05():
    p, s = _process("P001"), _scenario()
    base = _compute(p, s)
    changed_s = deepcopy(s)
    changed_s["comparison_context"] = {"hourly_cost_rub": 1500}
    changed = _compute(p, changed_s)
    problems = []
    for side in ("as_is", "to_be"):
        if abs(changed[side]["monthly_labor_cost_rub"] - 1.25 * base[side]["monthly_labor_cost_rub"]) > TOL:
            problems.append(f"{side}: стоимость выросла не на 25%")
        if any(changed[side][k] != base[side][k] for k in TIME_KEYS + ("monthly_labor_hours",)):
            problems.append(f"{side}: длительности или часы изменились")
    return not problems, (f"стоимость As-Is {_num(base['as_is']['monthly_labor_cost_rub'])} → "
                          f"{_num(changed['as_is']['monthly_labor_cost_rub'])} ₽, To-Be {_num(base['to_be']['monthly_labor_cost_rub'])} → "
                          f"{_num(changed['to_be']['monthly_labor_cost_rub'])} ₽" + (f"; проблемы: {'; '.join(problems)}" if problems else ""))


def p06():
    p = _process("P001")
    p["steps"][1]["processing_min"] = -1
    errors, _ = validate_process(p)
    hit = next((e for e in errors if e["code"] == "schema.minimum" and e["path"] == "steps[1].processing_min"), None)
    passed = hit is not None and "-1" in hit["message"] and bool(hit["hint"])
    return passed, (f"{hit['code']} в {hit['path']}: «{short(hit['message'], 110)}»" if hit else
                    "ошибка схемы не получена: " + (", ".join(_codes(errors)) or "ошибок нет"))


def p07():
    p = _process("P001")
    p["steps"][0]["next_steps"] = ["missing"]
    errors, _ = validate_process(p)
    hit = next((e for e in errors if e["code"] == "logic.unknown_next_step"), None)
    return hit is not None, (f"{hit['code']} в {hit['path']}: «{short(hit['message'], 110)}»" if hit else
                             "ссылка не отклонена: " + (", ".join(_codes(errors)) or "ошибок нет"))


def p08():
    exp = _expected()
    p2, p3 = _process("P002"), _process("P003")
    r2, r3 = _compute(p2), _compute(p3)
    a2 = _analyze(p2)
    diff = _close(r2["as_is"], exp["P002_as_is"]) + _close(r3["as_is"], exp["P003_as_is"]) + \
        _close(a2["as_is"], exp["P002_as_is"])
    return not diff, (f"P002: {_times(r2['as_is'])}, {len(p2['steps'])} этапов; P003: {_times(r3['as_is'])}"
                      + (f"; расхождения: {'; '.join(diff)}" if diff else ""))


def p09():
    result = _analyze(_process("P003"))
    verdict = result["verdict"]
    signals = sum(len(s["signals"]) for s in result["steps"])
    keep = all(s["recommendation"]["kind"] == "keep" for s in result["steps"])
    passed = verdict["status"] == "no_changes_needed" and signals == 0 and keep and bool(verdict["reasons"])
    return passed, (f"вердикт «{verdict['title']}» ({verdict['status']}); сигналов: {signals}; "
                    f"обоснований: {len(verdict['reasons'])}")


def p10():
    checked, problems = 0, []
    for pid in ("P001", "P002", "P003"):
        p = _process(pid)
        result = _analyze(p)
        effect = _compute(p, result["suggested_scenario"])
        for step, src, calc_step in zip(result["steps"], p["steps"], effect["steps"]):
            if src["automation_policy"] != "manual_only":
                continue
            checked += 1
            rec = step["recommendation"]
            if rec["technology"] not in NON_AUTOMATION_TECHNOLOGIES:
                problems.append(f"{pid}/{src['step_id']}: технология {rec['technology']}")
            if calc_step["to_be"]["processing_min"] < calc_step["as_is"]["processing_min"]:
                problems.append(f"{pid}/{src['step_id']}: активное время уменьшено")
            if rec["effect_hypothesis"]["waiting_factor"] is not None and not rec["effect_hypothesis"]["waiting_assumption"]:
                problems.append(f"{pid}/{src['step_id']}: ожидание изменено без допущения")
    p, s = _process("P001"), _scenario()
    effect = _compute(p, s)
    for src, calc_step in zip(p["steps"], effect["steps"]):
        if src["automation_policy"] == "manual_only":
            checked += 1
            if calc_step["technology"] not in NON_AUTOMATION_TECHNOLOGIES or \
                    calc_step["to_be"]["processing_min"] < calc_step["as_is"]["processing_min"]:
                problems.append(f"сценарий S001/{src['step_id']}: автоматизация ручного этапа")
    bad = deepcopy(s)
    target = next(i for i, o in enumerate(bad["step_overrides"])
                  if next(x for x in p["steps"] if x["step_id"] == o["step_id"])["automation_policy"] == "manual_only")
    bad["step_overrides"][target]["technology"] = "llm_assistant"
    if "policy.manual_only_technology" not in _codes(validate_scenario(p, bad)[0]):
        problems.append("сценарий с автоматизацией manual_only не отклонён")
    passed = checked > 0 and not problems
    return passed, (f"проверено manual_only этапов: {checked}; технология manual/none, активное время не уменьшено; "
                    "автоматизация в сценарии отклоняется" if passed else
                    f"проверено: {checked}; проблемы: {'; '.join(problems) or 'нет этапов manual_only'}")


def p11():
    s = _scenario()
    s["step_overrides"][1]["processing_factor"] = 0.5
    errors, _ = validate_scenario(_process("P001"), s)
    hit = next((e for e in errors if e["code"] == "scenario.both_value_and_factor"), None)
    passed = hit is not None and "либо прямое значение, либо множитель" in hit["message"]
    return passed, (f"{hit['code']} в {hit['path']}" if hit else
                    "сценарий не отклонён: " + (", ".join(_codes(errors)) or "ошибок нет"))


def p12():
    p, s = _process("P001"), _scenario()
    del s["step_overrides"][1]["processing_min"]
    s["step_overrides"][1]["processing_factor"] = 0.5
    first, second = _compute(p, s), _compute(p, s)
    v1, v2 = first["steps"][1]["to_be"]["processing_min"], second["steps"][1]["to_be"]["processing_min"]
    orig = first["steps"][1]["as_is"]["processing_min"]
    passed = v1 == 9 and v2 == 9 and first == second
    return passed, f"{_num(orig)} × 0,5 = {_num(v1)} мин; повторно — {_num(v2)} мин"


def p13():
    p = _process("P001")
    cases = (
        ("scenario.unknown_step", lambda s: s["step_overrides"][0].update(step_id="ghost")),
        ("scenario.duplicate_step", lambda s: s["step_overrides"].append(deepcopy(s["step_overrides"][0]))),
        ("scenario.process_mismatch", lambda s: s.update(process_id="P999")),
    )
    found = []
    for code, mutate in cases:
        s = _scenario()
        mutate(s)
        found.append((code, code in _codes(validate_scenario(p, s)[0])))
    return all(ok for _, ok in found), "; ".join(f"{code}: {'отклонён' if ok else 'НЕ отклонён'}" for code, ok in found)


def p14():
    checked, problems = 0, []
    for pid in ("P001", "P002", "P003"):
        p = _process(pid)
        result = _analyze(p)
        for override, src in zip(result["suggested_scenario"]["step_overrides"], p["steps"]):
            if src["automation_policy"] == "human_review" and override["technology"] not in NON_AUTOMATION_TECHNOLOGIES:
                checked += 1
                if not (override.get("human_control") or "").strip():
                    problems.append(f"{pid}/{src['step_id']}: нет human_control")
    p, s = _process("P001"), _scenario()
    policies = {x["step_id"]: x["automation_policy"] for x in p["steps"]}
    for o in s["step_overrides"]:
        if policies[o["step_id"]] == "human_review" and o["technology"] not in NON_AUTOMATION_TECHNOLOGIES:
            checked += 1
            if not (o.get("human_control") or "").strip():
                problems.append(f"сценарий S001/{o['step_id']}: нет human_control")
            bad = deepcopy(s)
            next(x for x in bad["step_overrides"] if x["step_id"] == o["step_id"]).pop("human_control", None)
            if "policy.human_control_required" not in _codes(validate_scenario(p, bad)[0]):
                problems.append(f"сценарий без human_control для {o['step_id']} не отклонён")
    passed = checked > 0 and not problems
    return passed, (f"автоматизированных этапов human_review: {checked}, у всех указан контроль человеком; "
                    "без контроля сценарий отклоняется" if passed else
                    f"проверено: {checked}; проблемы: {'; '.join(problems) or 'нет таких этапов'}")


def p15():
    checked, problems = 0, []
    p1, s1 = _process("P001"), _scenario()
    pairs = [("S001", p1, s1)] + [(f"предложение {pid}", _process(pid), None) for pid in ("P001", "P002", "P003")]
    for label, p, s in pairs:
        if s is None:
            s = _analyze(p)["suggested_scenario"]
        effect = _compute(p, s)
        overrides = {o["step_id"]: o for o in s["step_overrides"]}
        for step in effect["steps"]:
            if step["to_be"]["waiting_min"] < step["as_is"]["waiting_min"]:
                checked += 1
                if not (overrides[step["step_id"]].get("waiting_assumption") or "").strip():
                    problems.append(f"{label}/{step['step_id']}: нет waiting_assumption")
    bad = deepcopy(s1)
    bad["step_overrides"][0].pop("waiting_assumption", None)
    if "scenario.missing_assumption" not in _codes(validate_scenario(p1, bad)[0]):
        problems.append("сценарий без waiting_assumption не отклонён")
    passed = checked > 0 and not problems
    return passed, (f"уменьшений ожидания: {checked}, у каждого отдельное допущение; без допущения сценарий отклоняется"
                    if passed else f"проверено: {checked}; проблемы: {'; '.join(problems) or 'нет уменьшений ожидания'}")


def p16():
    p = _process("P001")
    raw = json.dumps(p, ensure_ascii=False, sort_keys=True)
    s = _scenario()
    s["comparison_context"] = {"monthly_volume": 5000, "hourly_cost_rub": 2000}
    s["step_overrides"][0]["processing_min"] = 1
    _compute(p, s)
    reset = _compute(p)
    diff = _close(reset["as_is"], _expected()["P001_as_is"])
    untouched = json.dumps(p, ensure_ascii=False, sort_keys=True) == raw and p == _process("P001")
    passed = not diff and reset["as_is"] == reset["to_be"] and not reset["context"]["overridden"] and untouched
    return passed, (f"после сброса As-Is = To-Be = {_times(reset['as_is'])}; исходный JSON "
                    f"{'не изменён' if untouched else 'ИЗМЕНЁН'}" + (f"; расхождения: {'; '.join(diff)}" if diff else ""))


CHECKS = (
    ("P01", "Загрузка P001", "Пример P001 проходит схему и логику, граф строится из входных данных.",
     "6 этапов, 5 связей, ошибок нет", "technical", p01),
    ("P02", "As-Is для P001", "Расчёт текущего процесса по опубликованным формулам.",
     "68 / 245 / 313 мин; 1 133,33 ч/мес; 1 360 000 ₽/мес", "technical", p02),
    ("P03", "Применение сценария To-Be", "Опубликованный сценарий даёт эталонный To-Be, граф и исходные данные не меняются.",
     "To-Be 42 / 206 / 248 мин; этапы и связи те же; As-Is не изменён", "technical", p03),
    ("P04", "Объём 1000 → 2000", "Условия сравнения применяются к обоим состояниям: часы и деньги удваиваются, минуты нет.",
     "часы и стоимость обоих состояний ×2; минуты прежние; контекст восстанавливается", "technical", p04),
    ("P05", "Ставка 1200 → 1500", "Новая ставка повышает стоимость обоих состояний на 25%, длительности не меняются.",
     "стоимость обоих состояний ×1,25; длительности прежние", "technical", p05),
    ("P06", "Отрицательное время", "processing_min = -1 отклоняется понятной ошибкой схемы.",
     "schema.minimum в steps[1].processing_min с понятным сообщением", "technical", p06),
    ("P07", "Ссылка на несуществующий этап", "Логическая валидация отклоняет next_steps на несуществующий этап.",
     "logic.unknown_next_step", "technical", p07),
    ("P08", "Универсальный расчёт P002", "Другой процесс считается теми же формулами, без значений P001.",
     "P002: 155 / 525 / 680 мин; P003 по эталону", "technical", p08),
    ("P09", "P003: «не менять»", "Для процесса без существенных проблем движок обоснованно не предлагает изменений.",
     "вердикт no_changes_needed, сигналов 0", "expert", p09),
    ("P10", "Этапы manual_only", "Ручные этапы не автоматизируются, их активное время не уменьшается.",
     "технология manual/none; активное время не уменьшено; автоматизация отклоняется", "expert", p10),
    ("P11", "Значение и множитель вместе", "Одновременное прямое значение и множитель для одного показателя — ошибка.",
     "scenario.both_value_and_factor", "technical", p11),
    ("P12", "Множитель от исходного времени", "Множитель 0,5 применяется к исходным 18 мин и не накапливается.",
     "18 × 0,5 = 9 мин; повторно 9 мин", "technical", p12),
    ("P13", "Чужие и повторные этапы в сценарии", "Неизвестный step_id, дубль и чужой process_id отклоняются.",
     "все три случая отклонены", "technical", p13),
    ("P14", "human_review и автоматизация", "У автоматизированного этапа human_review указан человек или механизм контроля.",
     "human_control указан; без него сценарий отклоняется", "expert", p14),
    ("P15", "Уменьшение ожидания", "Каждое сокращение ожидания сопровождается отдельным допущением.",
     "у каждого уменьшения есть waiting_assumption; без него сценарий отклоняется", "expert", p15),
    ("P16", "Сброс сценария", "После изменений и сброса As-Is полностью восстановим, исходный JSON не переписан.",
     "As-Is = To-Be = 68 / 245 / 313 мин; исходный JSON не изменён", "technical", p16),
)


def run():
    checks = []
    for cid, title, what, expected, kind, func in CHECKS:
        try:
            passed, actual = func()
            passed = bool(passed)
        except Exception as exc:  # одна сломанная проверка не роняет остальные
            passed, actual = False, f"сбой проверки: {type(exc).__name__}: {short(str(exc) or 'без описания', 160)}"
        checks.append({"id": cid, "title": title, "what": what, "expected": expected, "actual": actual,
                       "passed": passed, "kind": kind})
    passed_count = sum(1 for c in checks if c["passed"])
    return {"ok": passed_count == len(checks), "passed": passed_count, "total": len(checks),
            "engine_version": __version__, "checks": checks}
