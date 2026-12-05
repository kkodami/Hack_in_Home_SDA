"""Дополнительная модель «для руководителя»: чистый эффект с затратами, которые вводит пользователь.

Базовый калькулятор (calc.py) даёт только условную валовую экономию трудозатрат. Здесь она
сопоставляется с разовыми и ежемесячными затратами, которые задал пользователь. Затраты по
умолчанию не придумываются: если они не заданы, показатели чистого эффекта равны null.

Функции ожидают провалидированные процесс и сценарий; вход не изменяется.
"""
import math

from .calc import CTX, HUNDRED, SIXTY, ZERO, D, dsum, kpi, kpi_out, out, plain, resolve_context, resolve_steps, ru
from .catalog import LIMITS
from .validation import make_error, show, short

DEFAULT_HORIZON = 12
MAX_HORIZON = 60
DEFAULT_LEVELS = (0.25, 0.5, 0.75, 1)
MAX_LEVELS = 21
COST_KEYS = ("one_time_rub", "monthly_rub")
COSTS_FIELDS = ("one_time_rub", "monthly_rub", "per_step")
STEP_COST_FIELDS = ("step_id",) + COST_KEYS
NOT_PROVIDED = "Затраты не заданы: чистый эффект не рассчитывается, чтобы не подставлять выдуманные значения."
ONE = D(1)


# ------------------------------------------------------------------ валидация входа

def _is_number(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and (not isinstance(value, float) or math.isfinite(value)))


def _money_errors(value, path, label):
    if not _is_number(value):
        return [make_error("economics.type", path, f"{label}: ожидается число, получено {show(value)}.",
                           "Укажите сумму в рублях числом ≥ 0, например 120000.")]
    if value < 0:
        return [make_error("economics.negative", path, f"{label} = {show(value)}: затраты не могут быть отрицательными.",
                           "Укажите сумму ≥ 0.")]
    if value > LIMITS["max_abs_number"]:
        return [make_error("economics.too_large", path, f"{label} = {show(value)} превышает 1 000 000 000 ₽.",
                           "Укажите сумму не больше 1 000 000 000.")]
    return []


def _unknown_fields(obj, allowed, prefix, where):
    return [make_error("economics.unknown_field", f"{prefix}.{key}" if prefix else key,
                       f"{where}: лишнее поле «{short(key, 40)}».", "Допустимые поля: " + ", ".join(allowed) + ".")
            for key in sorted(obj) if key not in allowed]


def validate_costs(costs, process):
    """→ список ошибок. process — уже провалидированный процесс или None (тогда step_id не сверяются)."""
    if costs is None:
        return []
    if not isinstance(costs, dict):
        return [make_error("economics.type", "costs", f"Затраты: ожидается объект, получено {show(costs)}.",
                           "Пример: {\"one_time_rub\": 1200000, \"monthly_rub\": 120000}.")]
    errors = _unknown_fields(costs, COSTS_FIELDS, "costs", "Затраты")
    labels = {"one_time_rub": "Разовые затраты", "monthly_rub": "Ежемесячные затраты"}
    for key in COST_KEYS:
        if key in costs:
            errors += _money_errors(costs[key], f"costs.{key}", labels[key])
    if "per_step" not in costs:
        return errors
    items = costs["per_step"]
    if not isinstance(items, list):
        return errors + [make_error("economics.type", "costs.per_step",
                                    f"Затраты по этапам: ожидается массив, получено {show(items)}.",
                                    "Пример: [{\"step_id\": \"s2\", \"one_time_rub\": 500000}].")]
    if len(items) > LIMITS["max_steps"]:
        return errors + [make_error("economics.too_many_items", "costs.per_step",
                                    f"Затраты по этапам: {len(items)} записей, допускается не больше {LIMITS['max_steps']}.",
                                    "Оставьте по одной записи на этап.")]
    steps = {s["step_id"]: s for s in process["steps"]} if process is not None else None
    seen = {}
    for i, item in enumerate(items):
        base = f"costs.per_step[{i}]"
        if not isinstance(item, dict):
            errors.append(make_error("economics.type", base, f"Затраты по этапам, запись {i + 1}: ожидается объект, "
                                     f"получено {show(item)}.", "Пример: {\"step_id\": \"s2\", \"monthly_rub\": 20000}."))
            continue
        where = f"Затраты по этапам, запись {i + 1}"
        errors += _unknown_fields(item, STEP_COST_FIELDS, base, where)
        sid = item.get("step_id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(make_error("economics.missing_step_id", f"{base}.step_id",
                                     f"{where}: не указан step_id этапа.", "Укажите id существующего этапа, например \"s2\"."))
        elif steps is not None and sid not in steps:
            listing = ", ".join(short(x, 20) for x in list(steps)[:10])
            errors.append(make_error("economics.unknown_step", f"{base}.step_id",
                                     f"{where}: этапа с step_id {show(sid)} нет в процессе. Существующие этапы: {listing}.",
                                     "Затраты можно привязать только к существующему этапу."))
        elif sid in seen:
            errors.append(make_error("economics.duplicate_step", f"{base}.step_id",
                                     f"{where}: затраты этапа {show(sid)} уже заданы в записи {seen[sid] + 1}.",
                                     "Объедините затраты этапа в одну запись."))
        else:
            seen[sid] = i
            if steps is not None:
                where = f"Затраты этапа «{short(steps[sid]['name'], 60)}» ({short(sid, 20)})"
        if not any(key in item for key in COST_KEYS):
            errors.append(make_error("economics.empty_step_costs", base,
                                     f"{where}: не указаны ни one_time_rub, ни monthly_rub.",
                                     "Укажите хотя бы одну сумму или удалите запись."))
        for key in COST_KEYS:
            if key in item:
                errors += _money_errors(item[key], f"{base}.{key}", f"{where}: {key}")
    return errors


def validate_horizon(value):
    """→ (ошибки, горизонт в месяцах)."""
    if value is None:
        return [], DEFAULT_HORIZON
    integral = _is_number(value) and float(value) == math.floor(value)
    if not integral:
        return [make_error("economics.horizon_type", "horizon_months",
                           f"Горизонт расчёта: ожидается целое число месяцев, получено {show(value)}.",
                           f"Укажите целое число от 1 до {MAX_HORIZON}.")], DEFAULT_HORIZON
    if not 1 <= value <= MAX_HORIZON:
        return [make_error("economics.horizon_range", "horizon_months",
                           f"Горизонт расчёта = {show(value)} мес вне диапазона 1…{MAX_HORIZON}.",
                           f"Укажите целое число от 1 до {MAX_HORIZON}.")], DEFAULT_HORIZON
    return [], int(value)


def validate_levels(value):
    """→ (ошибки, уровни реализации как исходные числа)."""
    if value is None:
        return [], list(DEFAULT_LEVELS)
    hint = "Массив долей от 0 до 1, например [0.25, 0.5, 0.75, 1]."
    if not isinstance(value, list):
        return [make_error("economics.type", "realization_levels",
                           f"Уровни реализации: ожидается массив, получено {show(value)}.", hint)], list(DEFAULT_LEVELS)
    if not value or len(value) > MAX_LEVELS:
        return [make_error("economics.levels_count", "realization_levels",
                           f"Уровни реализации: {len(value)} значений, допускается от 1 до {MAX_LEVELS}.", hint)], []
    errors, seen = [], {}
    for i, level in enumerate(value):
        path = f"realization_levels[{i}]"
        if not _is_number(level):
            errors.append(make_error("economics.type", path,
                                     f"Уровень реализации {i + 1}: ожидается число, получено {show(level)}.", hint))
        elif not 0 <= level <= 1:
            errors.append(make_error("economics.level_range", path,
                                     f"Уровень реализации {i + 1} = {show(level)} вне диапазона 0…1 "
                                     "(0 — гипотеза не сбылась, 1 — сбылась полностью).", hint))
        elif D(level) in seen:
            errors.append(make_error("economics.duplicate_level", path,
                                     f"Уровень реализации {show(level)} уже указан (позиция {seen[D(level)] + 1}).",
                                     "Оставьте каждое значение один раз."))
        else:
            seen[D(level)] = i
    return errors, list(value)


# ------------------------------------------------------------------ расчёт

def _ceil_int(value):
    return int(value.to_integral_value(rounding="ROUND_CEILING"))


def _totals(costs, process):
    """Итог затрат в Decimal: (разовые, ежемесячные, provided, по этапам {step_id: (разовые, ежемесячные)})."""
    costs = costs or {}
    per_step = {item["step_id"]: (D(item.get("one_time_rub", 0)), D(item.get("monthly_rub", 0)))
                for item in costs.get("per_step") or []}
    provided = any(key in costs for key in COST_KEYS) or bool(per_step)
    one_time = dsum([D(costs.get("one_time_rub", 0))] + [v[0] for v in per_step.values()])
    monthly = dsum([D(costs.get("monthly_rub", 0))] + [v[1] for v in per_step.values()])
    one_time_given = "one_time_rub" in costs or any("one_time_rub" in i for i in costs.get("per_step") or [])
    monthly_given = "monthly_rub" in costs or any("monthly_rub" in i for i in costs.get("per_step") or [])
    order = [s["step_id"] for s in process["steps"]]
    per_step = {sid: per_step[sid] for sid in order if sid in per_step}
    return one_time, monthly, provided, per_step, one_time_given, monthly_given


def _payback(one_time, net, provided):
    if not provided or net <= ZERO:
        return None
    if one_time == ZERO:
        return ZERO
    return CTX.divide(one_time, net)


def _state(resolved, level, volume, rate):
    """KPI состояния, в котором гипотеза сценария реализована на долю level (1 — полностью)."""
    processing, waiting = [], []
    for item in resolved:
        for kind, bucket in (("processing", processing), ("waiting", waiting)):
            original, target = item[kind][0], item[kind][1]
            bucket.append(CTX.subtract(original, CTX.multiply(level, CTX.subtract(original, target))))
    return kpi(processing, waiting, volume, rate)


def _min_volume(per_case, condition, start):
    """Минимальный целый объём v ≥ 0, для которого condition(v) истинно; per_case > 0, start — оценка."""
    v = max(0, start)
    while v > 0 and condition(v - 1):
        v -= 1
    while not condition(v):
        v += 1
    return v


def compute(process, scenario, costs=None, horizon=DEFAULT_HORIZON, levels=DEFAULT_LEVELS):
    """Полный ответ POST /economics (без ok и warnings)."""
    context, original, changed = resolve_context(process, scenario)
    volume, rate = D(context["monthly_volume"]), D(context["hourly_cost_rub"])
    resolved = resolve_steps(process, scenario)
    before = _state(resolved, ZERO, volume, rate)
    after = _state(resolved, ONE, volume, rate)
    gross = CTX.subtract(before["monthly_labor_cost_rub"], after["monthly_labor_cost_rub"])
    hours_saved = CTX.subtract(before["monthly_labor_hours"], after["monthly_labor_hours"])
    active_saved = CTX.subtract(before["active_minutes"], after["active_minutes"])
    per_case = CTX.divide(CTX.multiply(active_saved, rate), SIXTY)

    one_time, monthly, provided, per_step, one_time_given, monthly_given = _totals(costs, process)
    h = D(horizon)
    net = CTX.subtract(gross, monthly) if provided else None
    payback = _payback(one_time, net, provided)
    note = None if provided else NOT_PROVIDED

    if provided:
        cumulative = [{"month": m, "cumulative_net_rub": out(CTX.subtract(CTX.multiply(D(m), net), one_time))}
                      for m in range(horizon + 1)]
        net_h = CTX.subtract(CTX.multiply(h, net), one_time)
        spent = CTX.add(one_time, CTX.multiply(h, monthly))
        roi = None if spent == ZERO else CTX.multiply(CTX.divide(net_h, spent), HUNDRED)
    else:
        cumulative, net_h, spent, roi = None, None, None, None

    # Точка безубыточности по объёму: валовая экономия линейна по объёму (per_case ₽ на экземпляр).
    if not provided:
        be_volume, be_note = None, NOT_PROVIDED
    elif per_case < ZERO:
        be_volume, be_note = None, ("To-Be увеличивает трудозатраты на один экземпляр: чистая месячная экономия "
                                    "отрицательна при любом положительном объёме, точки безубыточности нет.")
    elif monthly == ZERO:
        be_volume, be_note = 0, "Ежемесячных затрат нет: чистая месячная экономия не отрицательна при любом объёме."
    elif per_case <= ZERO:
        be_volume, be_note = None, "Экономии на один экземпляр нет: ежемесячные затраты не окупаются ни при каком объёме."
    else:
        be_volume = _min_volume(per_case, lambda v: CTX.multiply(D(v), per_case) >= monthly,
                                _ceil_int(CTX.divide(monthly, per_case)))
        be_note = f"При объёме от {ru(D(be_volume), 0)} экземпляров в месяц валовая экономия покрывает ежемесячные затраты."
    if not provided:
        pb_volume, pb_note = None, NOT_PROVIDED
    elif per_case <= ZERO:
        pb_volume = None
        pb_note = "Экономии на один экземпляр нет: затраты не окупаются ни при каком объёме."
    else:
        def pays_back(v):
            net_v = CTX.subtract(CTX.multiply(D(v), per_case), monthly)
            return net_v > ZERO and one_time <= CTX.multiply(h, net_v)
        target = CTX.add(monthly, CTX.divide(one_time, h))
        pb_volume = _min_volume(per_case, pays_back, _ceil_int(CTX.divide(target, per_case)))
        pb_note = (f"При объёме от {ru(D(pb_volume), 0)} экземпляров в месяц затраты окупаются "
                   f"не дольше чем за {horizon} мес.")

    sensitivity = []
    for level in levels:
        r = D(level)
        state = _state(resolved, r, volume, rate)
        g = CTX.subtract(before["monthly_labor_cost_rub"], state["monthly_labor_cost_rub"])
        n = CTX.subtract(g, monthly) if provided else None
        sensitivity.append({
            "level": out(r),
            "level_pct": out(CTX.multiply(r, HUNDRED), 2),
            "to_be": kpi_out(state),
            "monthly_labor_hours_saved": out(CTX.subtract(before["monthly_labor_hours"], state["monthly_labor_hours"])),
            "gross_labor_saving_rub_per_month": out(g),
            "net_monthly_saving_rub": out(n),
            "payback_months": out(_payback(one_time, n, provided)) if provided else None,
            "net_over_horizon_rub": out(CTX.subtract(CTX.multiply(h, n), one_time)) if provided else None,
        })

    contributions = []
    for index, item in enumerate(resolved):
        step = item["step"]
        p_orig, p_new = item["processing"][0], item["processing"][1]
        saved = CTX.subtract(p_orig, p_new)
        rub = CTX.divide(CTX.multiply(CTX.multiply(volume, saved), rate), SIXTY)
        hours = CTX.divide(CTX.multiply(volume, saved), SIXTY)
        step_costs = per_step.get(step["step_id"], (ZERO, ZERO))
        contributions.append((rub, index, {
            "step_id": step["step_id"], "index": index, "name": step["name"],
            "technology": item["override"]["technology"] if item["override"] else None,
            "processing_as_is_min": out(p_orig), "processing_to_be_min": out(p_new),
            "active_saved_per_case_min": out(saved),
            "monthly_labor_hours_saved": out(hours),
            "saving_rub_per_month": out(rub),
            "share_pct": out(CTX.multiply(CTX.divide(rub, gross), HUNDRED), 2) if gross != ZERO else None,
            "one_time_cost_rub": out(step_costs[0]) if provided else None,
            "monthly_cost_rub": out(step_costs[1]) if provided else None,
        }))
    contributions.sort(key=lambda c: (-c[0], c[1]))

    return {
        "model": {
            "id": "economics",
            "title": "Дополнительная модель для руководителя: чистый эффект с учётом затрат",
            "status": "hypothesis",
            "separate_from_base": True,
            "note": ("Отдельная модель поверх обязательного расчёта. Базовый калькулятор даёт условную валовую "
                     "экономию трудозатрат; здесь она сопоставляется с затратами, которые ввёл пользователь."),
        },
        "horizon_months": horizon,
        "context": {"monthly_volume": context["monthly_volume"], "hourly_cost_rub": context["hourly_cost_rub"],
                    "original": original, "overridden": bool(changed), "overridden_fields": changed},
        "gross": {
            "gross_labor_saving_rub_per_month": out(gross),
            "monthly_labor_hours_saved": out(hours_saved),
            "active_saved_per_case_min": out(active_saved),
            "saving_per_case_rub": out(per_case),
            "as_is_monthly_labor_cost_rub": out(before["monthly_labor_cost_rub"]),
            "to_be_monthly_labor_cost_rub": out(after["monthly_labor_cost_rub"]),
        },
        "costs": {
            "provided": provided,
            "one_time_rub": out(one_time) if provided else None,
            "monthly_rub": out(monthly) if provided else None,
            "general": {key: out(D((costs or {}).get(key, 0))) for key in COST_KEYS} if provided else None,
            "per_step": [{"step_id": sid, "one_time_rub": out(v[0]), "monthly_rub": out(v[1])}
                         for sid, v in per_step.items()],
            "note": note,
        },
        "net": {
            "net_monthly_saving_rub": out(net),
            "payback_months": out(payback),
            "payback_note": _payback_note(provided, net, one_time, payback),
            "cumulative": cumulative,
            "net_over_horizon_rub": out(net_h),
            "total_costs_over_horizon_rub": out(spent),
            "roi_over_horizon_pct": out(roi, 2),
            "roi_note": None if roi is not None else (NOT_PROVIDED if not provided else
                                                      "Затраты за горизонт равны 0 — ROI не определён."),
            "note": note,
        },
        "break_even": {
            "saving_per_case_rub": out(per_case),
            "current_monthly_volume": context["monthly_volume"],
            "monthly_volume_break_even": be_volume,
            "monthly_volume_break_even_note": be_note,
            "volume_for_payback_within_horizon": pb_volume,
            "volume_for_payback_within_horizon_note": pb_note,
        },
        "sensitivity": sensitivity,
        "step_contribution": [c[2] for c in contributions],
        "assumptions": _assumptions(provided, one_time_given, monthly_given, changed, horizon),
        "formulas": _formulas(before, after, gross, one_time, monthly, net, payback, horizon, net_h, spent, roi,
                              volume, rate, active_saved, per_case, provided, be_volume),
    }


def _payback_note(provided, net, one_time, payback):
    if not provided:
        return NOT_PROVIDED
    if payback is None:
        return "Чистая месячная экономия не положительна — затраты не окупаются."
    if payback == ZERO:
        return "Разовых затрат нет — окупаемость с первого месяца."
    return f"Разовые затраты {ru(one_time)} ₽ окупаются примерно за {ru(payback)} мес."


def _assumptions(provided, one_time_given, monthly_given, changed, horizon):
    items = [
        "Это дополнительная модель, отдельная от обязательного расчёта: базовые KPI и валовая экономия считаются "
        "строго по CALCULATION_RULES.md и здесь не меняются.",
        "Валовая экономия — гипотеза сценария To-Be до пилота, а не измеренный результат.",
        "Деньги считаются по одной ставке часа для всех ролей и этапов, включая этапы роли «Сервис».",
        "В экономию входит только сокращение активного времени; сокращение ожидания ускоряет цикл, "
        "но не меняет трудозатраты.",
        "error_rate не переводится в деньги: стоимость ошибок и переделок не учтена.",
        f"Горизонт {horizon} мес; объём, ставка и затраты считаются постоянными по месяцам, без дисконтирования и налогов.",
        "Валовая экономия линейна по объёму: экономия на экземпляр × месячный объём.",
        "Уровень реализации r: время каждого этапа = As-Is − r × (As-Is − To-Be); r = 1 — сценарий полностью, "
        "r = 0 — без изменений.",
        "Высвобожденные часы становятся деньгами, только если их реально перераспределить или сократить.",
    ]
    if provided:
        items.insert(1, "Затраты введены пользователем и не проверяются моделью.")
        if not one_time_given:
            items.insert(2, "Разовые затраты не указаны — приняты равными 0.")
        if not monthly_given:
            items.insert(2, "Ежемесячные затраты не указаны — приняты равными 0.")
    else:
        items.insert(1, "Затраты не заданы: чистая экономия, окупаемость, ROI и пороги объёма не рассчитываются.")
    if changed:
        items.append("Включены сценарные условия сравнения (comparison_context): они применены и к As-Is, и к To-Be.")
    return items


def _formulas(before, after, gross, one_time, monthly, net, payback, horizon, net_h, spent, roi,
              volume, rate, active_saved, per_case, provided, be_volume):
    na = "затраты не заданы"
    p = plain
    items = [
        {"id": "gross_labor_saving_rub_per_month", "expression": "cost_as_is − cost_to_be",
         "substitution": f"{p(before['monthly_labor_cost_rub'])} - {p(after['monthly_labor_cost_rub'])}",
         "result": out(gross)},
        {"id": "saving_per_case_rub", "expression": "(active_as_is − active_to_be) × hourly_cost_rub / 60",
         "substitution": f"{p(active_saved)} × {p(rate)} / 60", "result": out(per_case)},
        {"id": "net_monthly_saving_rub", "expression": "gross_saving − monthly_costs",
         "substitution": f"{p(gross)} - {p(monthly)}" if provided else na, "result": out(net)},
    ]
    if not provided:
        pb_sub = na
    elif payback is None:
        pb_sub = f"чистая месячная экономия {p(net)} ≤ 0 — не окупается"
    else:
        pb_sub = f"{p(one_time)} / {p(net)}"
    items += [
        {"id": "payback_months", "expression": "one_time_costs / net_monthly_saving (если чистая > 0)",
         "substitution": pb_sub, "result": out(payback)},
        {"id": "net_over_horizon_rub", "expression": "horizon × net_monthly_saving − one_time_costs",
         "substitution": f"{horizon} × {p(net)} - {p(one_time)}" if provided else na, "result": out(net_h)},
        {"id": "roi_over_horizon_pct",
         "expression": "net_over_horizon / (one_time_costs + horizon × monthly_costs) × 100",
         "substitution": (f"{p(net_h)} / ({p(one_time)} + {horizon} × {p(monthly)}) × 100"
                          if roi is not None else (na if not provided else "затраты за горизонт = 0, не определён")),
         "result": out(roi, 2)},
        {"id": "monthly_volume_break_even", "expression": "⌈monthly_costs / saving_per_case⌉",
         "substitution": f"⌈{p(monthly)} / {p(per_case)}⌉" if provided and per_case > ZERO else
         (na if not provided else "экономии на экземпляр нет"), "result": be_volume},
        {"id": "sensitivity", "expression": "t(r) = t_as_is − r × (t_as_is − t_to_be) по каждому этапу",
         "substitution": f"объём {p(volume)}, ставка {p(rate)}", "result": None},
    ]
    return items
