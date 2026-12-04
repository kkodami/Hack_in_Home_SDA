"""Прежний фасад (совместимость): чистые функции, входные объекты не меняются, внешних вызовов нет."""
from copy import deepcopy
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator

DATA = Path(__file__).resolve().parents[1] / "data"
SCHEMAS = {name: Draft202012Validator(json.loads((DATA / name).read_text(encoding="utf-8")))
           for name in ("process.schema.json", "to_be.schema.json")}


class InputError(ValueError):
    """Ошибка входных данных прежнего API (core.py, /api/evaluate)."""


def finite(value, path="$"):
    """Рекурсивно проверяет, что все числа конечны; иначе InputError с путём."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            valid = math.isfinite(value)
        except OverflowError:
            valid = False
        if not valid:
            raise InputError(f"{path}: требуется конечное число (не NaN/Infinity)")
    elif isinstance(value, dict):
        for key, item in value.items():
            finite(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            finite(item, f"{path}[{index}]")


def validate_schema(value, name):
    """Проверка по JSON Schema из data/; первая ошибка → InputError."""
    finite(value)
    errors = list(SCHEMAS[name].iter_errors(value))
    if errors:
        error = errors[0]
        path = ".".join(str(p) for p in error.absolute_path) or "$"
        raise InputError(f"Ошибка структуры JSON, {path}: {error.message}")


def _raise_first(errors):
    if errors:
        raise InputError("; ".join(e["message"] for e in errors[:5]))


def validate_process(process):
    """Полная проверка процесса (схема, лимиты, линейность) через validation.py; первые ошибки → InputError."""
    from .validation import validate_process as _validate
    _raise_first(_validate(process)[0])


def metrics(process, context=None):
    """KPI процесса во float (прежний интерфейс); context может подменить объём и ставку."""
    validate_process(process)
    context = context or {}
    validate_schema({"scenario_id": "context", "process_id": process["process_id"],
                     "name": "context", "step_overrides": [], "comparison_context": context},
                    "to_be.schema.json")
    active = sum(step["processing_min"] for step in process["steps"])
    waiting = sum(step["waiting_min"] for step in process["steps"])
    volume = context.get("monthly_volume", process["monthly_volume"])
    rate = context.get("hourly_cost_rub", process["hourly_cost_rub"])
    try:
        hours = volume * active / 60
        result = dict(active_minutes=active, waiting_minutes=waiting,
                      cycle_minutes=active + waiting, monthly_labor_hours=hours,
                      monthly_labor_cost_rub=hours * rate)
    except OverflowError as exc:
        raise InputError("Числа слишком велики для расчёта") from exc
    finite(result)
    return result


def apply_scenario(process, scenario):
    """Новый процесс To-Be: копия As-Is с применёнными изменениями сценария; исходный не меняется.

    Все правила (схема, process_id, повторы этапов, политики, обоснования) проверяет validation.py;
    здесь только применение. Множитель всегда берётся от исходного As-Is.
    """
    validate_process(process)
    from .validation import validate_scenario as _validate_scenario
    _raise_first(_validate_scenario(process, scenario)[0])
    result = deepcopy(process)
    by_id = {s["step_id"]: s for s in result["steps"]}
    for override in scenario["step_overrides"]:
        step = by_id[override["step_id"]]
        for kind in ("processing", "waiting"):
            key, factor = kind + "_min", kind + "_factor"
            if key in override:
                step[key] = override[key]
            elif factor in override:
                step[key] = step[key] * override[factor]
    validate_process(result)
    return result


def compare(process, scenario):
    """As-Is против To-Be при общем comparison_context для обоих состояний."""
    to_be = apply_scenario(process, scenario)
    context = scenario.get("comparison_context", {})
    before, after = metrics(process, context), metrics(to_be, context)
    active_saved = before["active_minutes"] - after["active_minutes"]
    cycle_saved = before["cycle_minutes"] - after["cycle_minutes"]
    delta = dict(active_saved_per_case_min=active_saved, cycle_saved_per_case_min=cycle_saved,
                 monthly_labor_hours_saved=before["monthly_labor_hours"] - after["monthly_labor_hours"],
                 gross_labor_saving_rub_per_month=before["monthly_labor_cost_rub"] - after["monthly_labor_cost_rub"],
                 active_reduction_percent=100 * active_saved / before["active_minutes"] if before["active_minutes"] else None,
                 cycle_reduction_percent=100 * cycle_saved / before["cycle_minutes"] if before["cycle_minutes"] else None)
    finite(delta)
    return dict(as_is=before, to_be=after, delta=delta, to_be_process=to_be,
                comparison_context={key: context.get(key, process[key])
                                    for key in ("monthly_volume", "hourly_cost_rub")})


# Heuristics are disclosed thresholds, not statistical findings or learned models.
THRESHOLDS = dict(active_minutes=5, waiting_minutes=30, error_rate=0.03)
CHOICES = {
    "data_entry": ("rules_api", "Структурированный ввод: проверить возможность валидации полей и интеграции.",
                   "Нужны стабильный формат и доступный API; наличие интеграции не подтверждено."),
    "rule_check": ("rules_api", "Проверку по фиксированным правилам можно выразить детерминированной логикой.",
                   "Нужны полные согласованные правила и обработка исключений."),
    "data_lookup": ("rules_api", "Поиск данных можно поддержать интеграцией с источником.",
                    "Нужно проверить доступность, права доступа и качество источника."),
    "document_analysis": ("ocr_llm_human_review", "Извлечение и предварительный анализ документов могут уменьшить ручную работу.",
                          "Возможны ошибки извлечения и выдуманные выводы; OCR нужен только для сканов. Нужен пилот на документах."),
    "notification": ("template_automation", "Уведомления можно формировать по проверенному шаблону.",
                     "Нужно подтвердить типовой формат и контроль доставки."),
    "reporting": ("template_automation", "Для повторяемой отчётности проверить шаблоны и автоматическую сборку.",
                  "Нужны стабильные источники, сверка итогов и подтверждение структуры отчёта."),
}


def analyze(process):
    """Прежний упрощённый анализ по раскрытым порогам; численных эффектов не придумывает."""
    validate_process(process)
    baseline = metrics(process)
    recommendations, overrides = [], []
    for step in process["steps"]:
        signals = []
        if step["processing_min"] >= THRESHOLDS["active_minutes"]:
            signals.append(f"Активное время {step['processing_min']} мин ≥ 5 мин")
        if step["waiting_min"] >= THRESHOLDS["waiting_minutes"]:
            signals.append(f"Ожидание {step['waiting_min']} мин ≥ 30 мин; причина задержки требует проверки")
        if step.get("error_rate", 0) >= THRESHOLDS["error_rate"]:
            signals.append(f"Доля ошибок {step['error_rate']:.1%} ≥ 3%; объём наблюдений неизвестен")
        tech = "none"
        reason = "По раскрытым порогам существенные сигналы не выявлены; время оставлено без изменений."
        limitation = "Пороговый анализ не доказывает оптимальность; нужны наблюдения и контекст владельца процесса."
        useful_work_signal = (step["processing_min"] >= THRESHOLDS["active_minutes"]
                              or step.get("error_rate", 0) >= THRESHOLDS["error_rate"])
        if signals:
            reason = "Есть сигнал для исследования, но данных недостаточно для выбора автоматизации."
        if useful_work_signal and step["role"].strip().casefold() != "сервис" and step["action_type"] in CHOICES:
            tech, reason, limitation = CHOICES[step["action_type"]]
        elif signals and step["role"].strip().casefold() == "сервис":
            reason = "Этап уже выполняется сервисом; исследовать качество и задержки существующего решения."
        if step["automation_policy"] == "manual_only":
            tech, reason = "manual", "Выполнение остаётся за человеком согласно политике «только вручную»."
            limitation = "Сокращение очереди возможно только как отдельная организационная гипотеза."
        control = None
        if tech not in ("manual", "none") and (step["automation_policy"] == "human_review" or tech == "ocr_llm_human_review"):
            control = f"{step['role']}: сверяет результат с источником и подтверждает его до перехода к следующему этапу."
        override = dict(step_id=step["step_id"], technology=tech, rationale=reason)
        if control:
            override["human_control"] = control
        overrides.append(override)
        recommendations.append(dict(**override, signals=signals, limitation=limitation,
                                    effect_hypothesis="Численный эффект не установлен. Задайте время после пилота или явное сценарное допущение; ожидание оценивается отдельно.",
                                    facts={key: step[key] for key in ("processing_min", "waiting_min", "automation_policy", "action_type")},
                                    active_share_percent=100 * step["processing_min"] / baseline["active_minutes"] if baseline["active_minutes"] else None))
    scenario = dict(scenario_id="recommended", process_id=process["process_id"],
                    name="Рекомендации без неподтверждённых численных эффектов", step_overrides=overrides)
    return dict(method="Прозрачные детерминированные правила, без LLM и обучения на примерах",
                thresholds=THRESHOLDS.copy(), recommendations=recommendations, scenario=scenario,
                summary="Найдены сигналы для проверки" if any(r["signals"] for r in recommendations)
                        else "Существенных проблем по выбранным порогам не обнаружено; изменения не требуются")
