"""Формулы KPI строго по data/CALCULATION_RULES.md, десятичная арифметика.

Функции ожидают уже провалидированные процесс и сценарий (см. validation.py).
Исходные объекты не изменяются.
"""
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation

CTX = Context(prec=60, rounding=ROUND_HALF_UP)
ZERO = Decimal(0)
SIXTY = Decimal(60)
HUNDRED = Decimal(100)
KPI_KEYS = ("active_minutes", "waiting_minutes", "cycle_minutes", "monthly_labor_hours", "monthly_labor_cost_rub")


def D(value):
    """Число из JSON → Decimal через str(), чтобы 0.1 оставалось 0.1."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        return Decimal(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("ожидается число")
    return Decimal(str(value))


def out(value, places=6):
    """Decimal → JSON-число, округление ROUND_HALF_UP до places знаков."""
    if value is None:
        return None
    try:
        q = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP, context=CTX)
    except InvalidOperation:  # значение вне точности контекста — отдаём как есть
        return float(value)
    if q == q.to_integral_value(context=CTX):
        return int(q)
    return float(q)


def plain(value, places=6):
    """Decimal → строка без экспоненты (для подстановок в формулы)."""
    try:
        q = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP, context=CTX)
    except InvalidOperation:
        q = value
    text = format(q, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def ru(value, places=2):
    """Число для русского текста: пробел-разделитель тысяч, запятая, без лишних нулей."""
    d = D(value) if not isinstance(value, Decimal) else value
    text = plain(d, places)
    sign = ""
    if text.startswith("-"):
        sign, text = "-", text[1:]
    whole, _, frac = text.partition(".")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    result = " ".join(groups)
    if frac:
        result += "," + frac
    return sign + result


def pct_ru(fraction, places=2):
    """Доля 0.08 → «8%»."""
    return ru(D(fraction) * HUNDRED, places) + "%"


def dsum(values):
    """Сумма Decimal в контексте CTX (точность 60 знаков), без промежуточного округления."""
    total = ZERO
    for value in values:
        total = CTX.add(total, value)
    return total


def kpi(processing, waiting, volume, rate):
    """processing, waiting — списки Decimal по шагам."""
    active = dsum(processing)
    wait = dsum(waiting)
    cycle = CTX.add(active, wait)
    vol, cost_rate = D(volume), D(rate)
    hours = CTX.divide(CTX.multiply(vol, active), SIXTY)
    cost = CTX.divide(CTX.multiply(CTX.multiply(vol, active), cost_rate), SIXTY)
    return {"active_minutes": active, "waiting_minutes": wait, "cycle_minutes": cycle,
            "monthly_labor_hours": hours, "monthly_labor_cost_rub": cost}


def kpi_out(values):
    """KPI в Decimal → JSON-числа, округлённые до 6 знаков."""
    return {key: out(values[key]) for key in KPI_KEYS}


def reduction_percent(before, after):
    """(before − after) / before × 100; при before = 0 показатель не определён → None."""
    if before == ZERO:
        return None
    return CTX.multiply(CTX.divide(CTX.subtract(before, after), before), HUNDRED)


def resolve_context(process, scenario):
    """Общие объём и ставка для ОБОИХ состояний → (действующие, исходные, список изменённых полей)."""
    original = {"monthly_volume": process["monthly_volume"], "hourly_cost_rub": process["hourly_cost_rub"]}
    ctx = (scenario or {}).get("comparison_context") or {}
    effective = {key: ctx.get(key, original[key]) for key in original}
    changed = [key for key in ("monthly_volume", "hourly_cost_rub")
               if key in ctx and D(ctx[key]) != D(original[key])]
    return effective, original, changed


def resolve_steps(process, scenario):
    """To-Be время каждого шага; множитель всегда от исходного As-Is."""
    overrides = {o["step_id"]: o for o in (scenario or {}).get("step_overrides", [])}
    result = []
    for step in process["steps"]:
        o = overrides.get(step["step_id"])
        item = {"step": step, "override": o}
        for kind in ("processing", "waiting"):
            original = D(step[kind + "_min"])
            value_key, factor_key = kind + "_min", kind + "_factor"
            if o is not None and value_key in o:
                item[kind] = (original, D(o[value_key]), "value", None)
            elif o is not None and factor_key in o:
                factor = D(o[factor_key])
                item[kind] = (original, CTX.multiply(original, factor), "factor", factor)
            else:
                item[kind] = (original, original, "unchanged", None)
        result.append(item)
    return result


def _sum_expr(values):
    """Подстановка для Σ: «8 + 18 + 12»."""
    return " + ".join(plain(v) for v in values) if values else "0"


def _formulas(state, values, steps_values, volume, rate):
    """Пять формул KPI одного состояния (as_is / to_be) с подстановкой чисел — для раскрытия расчёта."""
    p_vals, w_vals = steps_values
    v, r = plain(D(volume)), plain(D(rate))
    a = plain(values["active_minutes"])
    return [
        {"id": "active_minutes", "state": state, "expression": "Σ processing_min",
         "substitution": _sum_expr(p_vals), "result": out(values["active_minutes"])},
        {"id": "waiting_minutes", "state": state, "expression": "Σ waiting_min",
         "substitution": _sum_expr(w_vals), "result": out(values["waiting_minutes"])},
        {"id": "cycle_minutes", "state": state, "expression": "active_minutes + waiting_minutes",
         "substitution": f"{a} + {plain(values['waiting_minutes'])}", "result": out(values["cycle_minutes"])},
        {"id": "monthly_labor_hours", "state": state, "expression": "monthly_volume × active_minutes / 60",
         "substitution": f"{v} × {a} / 60", "result": out(values["monthly_labor_hours"])},
        {"id": "monthly_labor_cost_rub", "state": state, "expression": "monthly_labor_hours × hourly_cost_rub",
         "substitution": f"{plain(values['monthly_labor_hours'])} × {r}", "result": out(values["monthly_labor_cost_rub"])},
    ]


def compute(process, scenario):
    """Полный ответ /calculate (без поля ok). scenario может быть None: To-Be = As-Is."""
    context, original, changed = resolve_context(process, scenario)
    volume, rate = context["monthly_volume"], context["hourly_cost_rub"]
    resolved = resolve_steps(process, scenario)

    as_is_p = [item["processing"][0] for item in resolved]
    as_is_w = [item["waiting"][0] for item in resolved]
    to_be_p = [item["processing"][1] for item in resolved]
    to_be_w = [item["waiting"][1] for item in resolved]
    before = kpi(as_is_p, as_is_w, volume, rate)
    after = kpi(to_be_p, to_be_w, volume, rate)

    delta_values = {
        "active_saved_per_case_min": CTX.subtract(before["active_minutes"], after["active_minutes"]),
        "waiting_saved_per_case_min": CTX.subtract(before["waiting_minutes"], after["waiting_minutes"]),
        "cycle_saved_per_case_min": CTX.subtract(before["cycle_minutes"], after["cycle_minutes"]),
        "monthly_labor_hours_saved": CTX.subtract(before["monthly_labor_hours"], after["monthly_labor_hours"]),
        "gross_labor_saving_rub_per_month": CTX.subtract(before["monthly_labor_cost_rub"], after["monthly_labor_cost_rub"]),
    }
    delta = {key: out(value) for key, value in delta_values.items()}
    active_pct = reduction_percent(before["active_minutes"], after["active_minutes"])
    cycle_pct = reduction_percent(before["cycle_minutes"], after["cycle_minutes"])
    waiting_pct = reduction_percent(before["waiting_minutes"], after["waiting_minutes"])
    delta["active_reduction_percent"] = out(active_pct)
    delta["cycle_reduction_percent"] = out(cycle_pct)
    delta["waiting_reduction_percent"] = out(waiting_pct)

    steps = []
    for item in resolved:
        step, o = item["step"], item["override"]
        p_orig, p_new, p_src, p_fac = item["processing"]
        w_orig, w_new, w_src, w_fac = item["waiting"]
        steps.append({
            "step_id": step["step_id"],
            "name": step["name"],
            "technology": o["technology"] if o else None,
            "as_is": {"processing_min": out(p_orig), "waiting_min": out(w_orig)},
            "to_be": {"processing_min": out(p_new), "waiting_min": out(w_new)},
            "processing_source": p_src,
            "waiting_source": w_src,
            "processing_factor": out(p_fac),
            "waiting_factor": out(w_fac),
            "changed": p_new != p_orig or w_new != w_orig,
            "rationale": o.get("rationale") if o else None,
            "processing_assumption": o.get("processing_assumption") if o else None,
            "waiting_assumption": o.get("waiting_assumption") if o else None,
            "human_control": o.get("human_control") if o else None,
        })

    formulas = (_formulas("as_is", before, (as_is_p, as_is_w), volume, rate)
                + _formulas("to_be", after, (to_be_p, to_be_w), volume, rate))
    formulas += [
        {"id": "monthly_labor_hours_saved", "state": "delta", "expression": "hours_as_is − hours_to_be",
         "substitution": f"{plain(before['monthly_labor_hours'])} - {plain(after['monthly_labor_hours'])}",
         "result": delta["monthly_labor_hours_saved"]},
        {"id": "gross_labor_saving_rub_per_month", "state": "delta", "expression": "cost_as_is − cost_to_be",
         "substitution": f"{plain(before['monthly_labor_cost_rub'])} - {plain(after['monthly_labor_cost_rub'])}",
         "result": delta["gross_labor_saving_rub_per_month"]},
        {"id": "active_reduction_percent", "state": "delta",
         "expression": "(active_as_is − active_to_be) / active_as_is × 100",
         "substitution": (f"({plain(before['active_minutes'])} - {plain(after['active_minutes'])}) / "
                          f"{plain(before['active_minutes'])} × 100") if active_pct is not None
         else "active_as_is = 0, показатель не определён",
         "result": delta["active_reduction_percent"]},
        {"id": "cycle_reduction_percent", "state": "delta",
         "expression": "(cycle_as_is − cycle_to_be) / cycle_as_is × 100",
         "substitution": (f"({plain(before['cycle_minutes'])} - {plain(after['cycle_minutes'])}) / "
                          f"{plain(before['cycle_minutes'])} × 100") if cycle_pct is not None
         else "cycle_as_is = 0, показатель не определён",
         "result": delta["cycle_reduction_percent"]},
    ]

    graph_unchanged = all(a["step"]["step_id"] == s["step_id"] and a["step"]["next_steps"] == s["next_steps"]
                          for a, s in zip(resolved, process["steps"]))
    return {
        "context": {"monthly_volume": volume, "hourly_cost_rub": rate, "original": original,
                    "overridden": bool(changed), "overridden_fields": changed},
        "as_is": kpi_out(before),
        "to_be": kpi_out(after),
        "delta": delta,
        "steps": steps,
        "graph_unchanged": graph_unchanged,
        "formulas": formulas,
    }


def as_is_values(process):
    """KPI As-Is в Decimal при исходных объёме и ставке."""
    return kpi([D(s["processing_min"]) for s in process["steps"]],
               [D(s["waiting_min"]) for s in process["steps"]],
               process["monthly_volume"], process["hourly_cost_rub"])
