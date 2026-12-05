"""Валидация процесса и сценария To-Be: JSON Schema + логика + лимиты.

Каждая ошибка — {code, path, message, hint}: стабильный код, человекочитаемый путь,
сообщение по-русски с именем этапа и фактическим значением. Возвращаются все ошибки.
"""
import difflib
import json
import math
import re
from collections import deque

from jsonschema import Draft202012Validator

from .catalog import (ACTION_NAME, ACTION_TYPES, DATA_DIR, LIMITS, NON_AUTOMATION_TECHNOLOGIES, POLICIES,
                      POLICY_NAME, SETTINGS, SETTINGS_BY_KEY, TECHNOLOGIES, policy_ru, tech_ru)
from .calc import CTX, D

PROCESS_SCHEMA = json.loads((DATA_DIR / "process.schema.json").read_text(encoding="utf-8"))
SCENARIO_SCHEMA = json.loads((DATA_DIR / "to_be.schema.json").read_text(encoding="utf-8"))
PROCESS_VALIDATOR = Draft202012Validator(PROCESS_SCHEMA)
SCENARIO_VALIDATOR = Draft202012Validator(SCENARIO_SCHEMA)

FIELD_LABELS = {
    "process_id": "идентификатор процесса",
    "name": "название",
    "description": "описание",
    "monthly_volume": "месячный объём, экземпляров",
    "hourly_cost_rub": "стоимость часа, ₽",
    "steps": "этапы",
    "step_id": "идентификатор этапа",
    "role": "роль исполнителя",
    "action_type": "тип действия",
    "processing_min": "активное время, мин",
    "waiting_min": "ожидание, мин",
    "error_rate": "доля ошибок",
    "automation_policy": "политика автоматизации",
    "next_steps": "следующие этапы",
    "scenario_id": "идентификатор сценария",
    "note": "примечание",
    "comparison_context": "условия сравнения",
    "step_overrides": "изменения этапов",
    "technology": "технология",
    "rationale": "обоснование",
    "processing_factor": "множитель активного времени",
    "waiting_factor": "множитель ожидания",
    "processing_assumption": "обоснование изменения активного времени",
    "waiting_assumption": "обоснование изменения ожидания",
    "human_control": "контроль человеком",
}

FIELD_HINTS = {
    "process_id": "Строка, например \"P001\".",
    "name": "Непустая строка с названием.",
    "monthly_volume": "Целое число ≥ 1 — сколько раз процесс выполняется в месяц.",
    "hourly_cost_rub": "Число ≥ 0 — условная стоимость часа работы, ₽.",
    "steps": "Массив от 1 до 30 этапов в порядке выполнения.",
    "step_id": "Уникальная строка внутри процесса, например \"s1\".",
    "role": "Строка с ролью исполнителя, например \"Оператор\" или \"Сервис\".",
    "action_type": "Одно из значений: " + ", ".join(a["id"] for a in ACTION_TYPES) + ".",
    "processing_min": "Число минут ≥ 0 на один экземпляр процесса.",
    "waiting_min": "Число минут ≥ 0 на один экземпляр процесса.",
    "error_rate": "Доля от 0 до 1, например 0.08 = 8%. Поле можно не указывать.",
    "automation_policy": "Одно из значений: " + ", ".join(f"{p['id']} ({p['name'].lower()})" for p in POLICIES) + ".",
    "next_steps": "Массив id следующего этапа, у последнего этапа — [].",
    "scenario_id": "Строка, например \"S001\".",
    "technology": "Одно из значений: " + ", ".join(f"{t['id']} ({t['name']})" for t in TECHNOLOGIES) + ".",
    "rationale": "Кратко объясните выбор технологии для этапа.",
    "processing_factor": "Число ≥ 0; новое время = исходное × множитель.",
    "waiting_factor": "Число ≥ 0; новое ожидание = исходное × множитель.",
    "processing_assumption": "Объясните, за счёт чего меняется активное время.",
    "waiting_assumption": "Объясните, за счёт чего меняется ожидание (организационная гипотеза).",
    "human_control": "Укажите, кто и как проверяет результат, например «Специалист подтверждает данные до передачи дальше».",
    "step_overrides": "Массив изменений этапов (может быть пустым).",
}

TYPE_NAMES = {"string": "строка", "number": "число", "integer": "целое число", "array": "массив",
              "object": "объект", "boolean": "логическое значение", "null": "null"}

ENUM_NAMES = {
    "action_type": ACTION_NAME,
    "automation_policy": POLICY_NAME,
    "technology": {t["id"]: t["name"] for t in TECHNOLOGIES},
}

SHORT_STRING_KEYS = {"process_id", "name", "step_id", "role", "scenario_id", "technology",
                     "action_type", "automation_policy"}


# ---------------------------------------------------------------- helpers

def make_error(code, path, message, hint=None):
    """Ошибка единого формата {code, path, message, hint}."""
    return {"code": code, "path": path, "message": message, "hint": hint}


def make_warning(code, path, message):
    """Предупреждение: не мешает расчёту, но показывается пользователю."""
    return {"code": code, "path": path, "message": message}


def path_str(elems):
    """['steps', 2, 'name'] → 'steps[2].name'; пустой путь → '$'."""
    out = ""
    for e in elems:
        if isinstance(e, int):
            out += f"[{e}]"
        else:
            out += ("." if out else "") + str(e)
    return out or "$"


def _path_key(path):
    """Ключ сортировки пути: steps[10] идёт после steps[9]."""
    parts = re.split(r"(\d+)", path)
    return [(0, int(p)) if p.isdigit() else (1, p) for p in parts]


def finalize(errors):
    """Сортировка по пути (числа — как числа), ограничение 50."""
    errors = sorted(errors, key=lambda e: _path_key(e["path"]))
    return errors[:LIMITS["max_errors"]]


def short(text, limit=60):
    """Обрезка пользовательского текста для сообщений об ошибках."""
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def show(value):
    """Фактическое значение для сообщения."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return f"«{short(value, 60)}»"
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (int, float)):
        text = json.dumps(value)
        return short(text, 40)
    if isinstance(value, list):
        return "пустой массив []" if not value else short(json.dumps(value, ensure_ascii=False), 60)
    if isinstance(value, dict):
        return "объект {…}"
    return short(repr(value), 40)


def json_type(value):
    """Имя типа JSON для значения Python (bool проверяется раньше int)."""
    if isinstance(value, bool):
        return "boolean"
    if value is None:
        return "null"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _get(obj, elems):
    for e in elems:
        if isinstance(e, int):
            if not isinstance(obj, list) or e >= len(obj):
                return None
        elif not isinstance(obj, dict) or e not in obj:
            return None
        obj = obj[e]
    return obj


def _field_label(field):
    base = field.split("[")[0]
    label = FIELD_LABELS.get(base)
    return f"{field} ({label})" if label else field


class _Describer:
    """Как назвать место ошибки: «Этап «Название» (s2)», «Процесс», «Сценарий, этап …»."""

    def __init__(self, root, kind, process=None):
        self.root, self.kind = root, kind
        self.names = {}
        if isinstance(process, dict) and isinstance(process.get("steps"), list):
            for i, s in enumerate(process["steps"]):
                if isinstance(s, dict) and isinstance(s.get("step_id"), str):
                    self.names.setdefault(s["step_id"], (i, s.get("name")))

    def where(self, elems):
        """(описание места, хвост пути относительно объекта)."""
        elems = list(elems)
        if self.kind == "process":
            if len(elems) >= 2 and elems[0] == "steps" and isinstance(elems[1], int):
                return self.step(elems[1]), elems[2:]
            return "Процесс", elems
        if self.kind == "settings":
            return "Настройки анализа", elems
        if len(elems) >= 2 and elems[0] == "step_overrides" and isinstance(elems[1], int):
            o = _get(self.root, elems[:2])
            sid = o.get("step_id") if isinstance(o, dict) else None
            if isinstance(sid, str) and sid in self.names:
                _, name = self.names[sid]
                label = f"Сценарий, этап «{short(name, 50)}» ({short(sid, 30)})" if isinstance(name, str) \
                    else f"Сценарий, этап {short(sid, 30)}"
            elif isinstance(sid, str):
                label = f"Сценарий, изменение №{elems[1] + 1} (step_id {show(sid)})"
            else:
                label = f"Сценарий, изменение №{elems[1] + 1}"
            return label, elems[2:]
        if elems and elems[0] == "comparison_context":
            return "Сценарий, условия сравнения", elems[1:]
        return "Сценарий", elems

    def step(self, index):
        step = _get(self.root, ["steps", index])
        name = step.get("name") if isinstance(step, dict) else None
        sid = step.get("step_id") if isinstance(step, dict) else None
        name = name if isinstance(name, str) and name.strip() else None
        sid = sid if isinstance(sid, str) and sid.strip() else None
        if name and sid:
            return f"Этап «{short(name, 50)}» ({short(sid, 30)})"
        if sid:
            return f"Этап №{index + 1} ({short(sid, 30)})"
        if name:
            return f"Этап №{index + 1} «{short(name, 50)}»"
        return f"Этап №{index + 1}"


def _tail_name(tail):
    return path_str(tail) if tail else ""


def _hint_for(tail):
    field = next((e for e in reversed(tail) if isinstance(e, str)), None)
    return FIELD_HINTS.get(field)


# ---------------------------------------------------------------- schema → русский

def _schema_errors(validator, instance, describer):
    errors = []
    seen_required = set()
    for err in validator.iter_errors(instance):
        elems = list(err.absolute_path)
        where, tail = describer.where(elems)
        schema_path = list(err.schema_path)
        v = err.validator
        field = _tail_name(tail)
        value = err.instance

        if v == "required":
            key = (tuple(elems), tuple(schema_path))
            if key in seen_required:
                continue
            seen_required.add(key)
            missing = [p for p in err.validator_value if isinstance(value, dict) and p not in value]
            for prop in missing:
                full = path_str(elems + [prop])
                if "then" in schema_path:
                    kind = prop.split("_")[0]
                    vkey, fkey = kind + "_min", kind + "_factor"
                    given = vkey if vkey in value else fkey
                    errors.append(make_error(
                        "scenario.missing_assumption", full,
                        f"{where}: изменено {'активное время' if kind == 'processing' else 'ожидание'} "
                        f"({given} = {show(value.get(given))}), но нет обоснования {prop}. "
                        "Любое изменение времени — гипотеза, её нужно объяснить.",
                        FIELD_HINTS.get(prop)))
                else:
                    errors.append(make_error(
                        "schema.required", full,
                        f"{where}: отсутствует обязательное поле {_field_label(prop)}.",
                        FIELD_HINTS.get(prop)))
            continue

        if v == "additionalProperties":
            allowed = sorted((err.schema.get("properties") or {}).keys())
            extras = [k for k in value if k not in allowed] if isinstance(value, dict) else []
            for extra in extras:
                guess = difflib.get_close_matches(extra, allowed, n=1, cutoff=0.75)
                hint = (f"Возможно, имелось в виду «{guess[0]}». " if guess else "") + \
                    "Допустимые поля: " + ", ".join(allowed) + "."
                errors.append(make_error(
                    "schema.additionalProperties", path_str(elems + [extra]),
                    f"{where}: лишнее поле «{short(extra, 40)}» — схема его не допускает.", hint))
            continue

        if v == "not" and "step_overrides" in schema_path:
            if not isinstance(value, dict):
                continue  # для не-объекта «not required» срабатывает формально; тип уже отмечен отдельно
            idx = schema_path[schema_path.index("allOf") + 1] if "allOf" in schema_path else 0
            kind = "processing" if idx == 0 else "waiting"
            what = "активного времени" if kind == "processing" else "ожидания"
            errors.append(make_error(
                "scenario.both_value_and_factor", path_str(elems + [kind + "_factor"]),
                f"{where}: для {what} одновременно заданы {kind}_min = {show(value.get(kind + '_min'))} "
                f"и {kind}_factor = {show(value.get(kind + '_factor'))}. Для одного показателя укажите "
                "либо прямое значение, либо множитель — оба сразу не применяются.",
                f"Удалите {kind}_min или {kind}_factor."))
            continue

        label = f"поле {_field_label(field)}" if field else "значение"
        if v == "type":
            expected = err.validator_value if isinstance(err.validator_value, list) else [err.validator_value]
            exp = " или ".join(TYPE_NAMES.get(t, t) for t in expected)
            actual = json_type(value)
            extra = ""
            if actual == "boolean" and ("number" in expected or "integer" in expected):
                extra = " (true/false не являются числами)"
            elif actual == "number" and "integer" in expected:
                extra = " (дробное число вместо целого)"
            elif actual == "string" and ("number" in expected or "integer" in expected):
                extra = " (число записано в кавычках как текст)"
            msg = f"{where}: {label} = {show(value)} — ожидается {exp}, получено: {TYPE_NAMES.get(actual, actual)}{extra}."
            errors.append(make_error("schema.type", path_str(elems), msg, _hint_for(tail)))
        elif v == "minimum":
            lim = err.validator_value
            last = tail[-1] if tail else ""
            if lim == 0 and last in ("processing_min", "waiting_min"):
                problem = "время не может быть отрицательным"
                hint = "Укажите число минут ≥ 0."
            elif lim == 0:
                problem = "значение не может быть отрицательным"
                hint = "Укажите число ≥ 0."
            else:
                problem = f"значение должно быть не меньше {lim}"
                hint = f"Укажите число ≥ {lim}."
            errors.append(make_error("schema.minimum", path_str(elems), f"{where}: {label} = {show(value)} — {problem}.", hint))
        elif v == "maximum":
            lim = err.validator_value
            if tail and tail[-1] == "error_rate":
                msg = (f"{where}: {label} = {show(value)} — доля ошибок задаётся числом от 0 до 1 "
                       f"(например, 0.08 = 8%), а не в процентах.")
            else:
                msg = f"{where}: {label} = {show(value)} — значение должно быть не больше {lim}."
            errors.append(make_error("schema.maximum", path_str(elems), msg, _hint_for(tail)))
        elif v == "enum":
            allowed = err.validator_value
            names = ENUM_NAMES.get(tail[-1] if tail else "", {})
            variants = ", ".join(f"{a} ({names[a]})" if a in names else str(a) for a in allowed)
            errors.append(make_error(
                "schema.enum", path_str(elems),
                f"{where}: {label} = {show(value)} — недопустимое значение. Допустимые: {variants}.",
                "Выберите одно из допустимых значений (регистр и подчёркивания важны)."))
        elif v == "minItems":
            if tail == ["steps"]:
                msg = f"{where}: массив steps пуст — в процессе должен быть хотя бы один этап."
            else:
                msg = f"{where}: {label} должно содержать не меньше {err.validator_value} элементов."
            errors.append(make_error("schema.minItems", path_str(elems), msg, _hint_for(tail)))
        elif v == "maxItems":
            n = len(value) if isinstance(value, list) else "?"
            if tail == ["steps"]:
                msg = f"{where}: этапов {n}, допускается не более {err.validator_value}."
                hint = "Разбейте процесс на части или объедините мелкие этапы."
            else:
                msg = f"{where}: {label} содержит {n} элементов, допускается не более {err.validator_value}."
                hint = None
            errors.append(make_error("schema.maxItems", path_str(elems), msg, hint))
        elif v == "minLength":
            errors.append(make_error("schema.minLength", path_str(elems),
                                     f"{where}: {label} — пустая строка недопустима.", _hint_for(tail)))
        elif v == "uniqueItems":
            errors.append(make_error("schema.uniqueItems", path_str(elems),
                                     f"{where}: {label} = {show(value)} — элементы повторяются.",
                                     "Уберите повторяющиеся значения."))
        else:
            errors.append(make_error(f"schema.{v}", path_str(elems),
                                     f"{where}: {label} = {show(value)} — нарушено правило схемы ({v}).",
                                     _hint_for(tail)))
    return errors


# ---------------------------------------------------------------- лимиты

def _limit_errors(instance, describer):
    """Итеративный обход: конечные числа ≤ 1e9, длины строк."""
    errors = []
    max_abs = LIMITS["max_abs_number"]
    stack = deque([((), instance, None)])
    while stack:
        elems, value, key = stack.pop()
        if isinstance(value, dict):
            for k in sorted(value.keys(), reverse=True):
                stack.append((elems + (k,), value[k], k))
        elif isinstance(value, list):
            for i in range(len(value) - 1, -1, -1):
                stack.append((elems + (i,), value[i], key))
        elif isinstance(value, bool) or value is None:
            continue
        elif isinstance(value, (int, float)):
            where, tail = describer.where(elems)
            field = _tail_name(tail) or "значение"
            if isinstance(value, float) and not math.isfinite(value):
                errors.append(make_error("limits.non_finite", path_str(elems),
                                         f"{where}: {field} = {value} — требуется конечное число (NaN и Infinity недопустимы).",
                                         "Укажите обычное число."))
            elif value != 0 and abs(value) < LIMITS["min_abs_nonzero"]:
                errors.append(make_error("limits.number_too_small", path_str(elems),
                                         f"{where}: {field} = {show(value)} — слишком малое ненулевое значение.",
                                         "Укажите 0 или число не меньше 0.000000001."))
            elif abs(value) > max_abs:
                errors.append(make_error("limits.number_too_large", path_str(elems),
                                         f"{where}: {field} = {show(value)} — по модулю больше {max_abs:,}".replace(",", " ") + ".",
                                         "Проверьте единицы измерения: значения ограничены 1 000 000 000."))
        elif isinstance(value, str):
            limit = LIMITS["max_short_string"] if (key in SHORT_STRING_KEYS or key == "next_steps") else LIMITS["max_long_string"]
            if len(value) > limit:
                where, tail = describer.where(elems)
                errors.append(make_error("limits.string_too_long", path_str(elems),
                                         f"{where}: {_tail_name(tail) or 'строка'} — {len(value)} символов, допускается не более {limit}.",
                                         "Сократите текст."))
    return errors


# ---------------------------------------------------------------- процесс

def _logic_errors(process, describer):
    errors = []
    steps = process["steps"]
    ids = [s["step_id"] for s in steps]
    first_index = {}
    for i, sid in enumerate(ids):
        if sid in first_index:
            j = first_index[sid]
            errors.append(make_error(
                "logic.duplicate_step_id", f"steps[{i}].step_id",
                f"{describer.step(i)}, позиция {i + 1}: step_id «{short(sid, 30)}» уже используется этапом "
                f"«{short(steps[j]['name'], 50)}» (позиция {j + 1}). Идентификаторы этапов должны быть уникальны.",
                "Присвойте этапу другой step_id и обновите ссылки next_steps."))
        else:
            first_index[sid] = i
    known = set(ids)
    unique_ids = list(dict.fromkeys(ids))
    listing = ", ".join(short(x, 20) for x in unique_ids[:10]) + (" …" if len(unique_ids) > 10 else "")
    last = len(steps) - 1
    for i, step in enumerate(steps):
        where = describer.step(i)
        nxt = step["next_steps"]
        bad_ref = False
        for k, ref in enumerate(nxt):
            if ref == step["step_id"]:
                bad_ref = True
                errors.append(make_error(
                    "logic.self_reference", f"steps[{i}].next_steps[{k}]",
                    f"{where}: next_steps[{k}] ссылается на сам этап («{short(ref, 30)}») — циклы не допускаются.",
                    "Укажите id следующего этапа по порядку или [] для последнего."))
            elif ref not in known:
                bad_ref = True
                errors.append(make_error(
                    "logic.unknown_next_step", f"steps[{i}].next_steps[{k}]",
                    f"{where}: next_steps[{k}] ссылается на «{short(ref, 30)}», но этапа с таким step_id нет. "
                    f"Существующие этапы: {listing}.",
                    "Исправьте опечатку или добавьте недостающий этап."))
        if i == last:
            if nxt:
                errors.append(make_error(
                    "logic.last_step_has_next", f"steps[{i}].next_steps",
                    f"{where}: последний этап не должен иметь продолжения, а next_steps = {show(nxt)}.",
                    "У последнего этапа укажите next_steps: []."))
            continue
        expected = ids[i + 1]
        if len(nxt) != 1:
            if not nxt:
                msg = (f"{where}: next_steps пуст, но этап не последний — процесс обрывается. "
                       f"По порядку массива ожидается [«{short(expected, 30)}»].")
            else:
                msg = (f"{where}: указано {len(nxt)} следующих этапа ({show(nxt)}); базовый процесс линейный — "
                       f"ровно один следующий этап, ожидается [«{short(expected, 30)}»].")
            errors.append(make_error("logic.not_linear", f"steps[{i}].next_steps", msg,
                                     "Ветвления и параллельные ветки не поддерживаются: оставьте один id."))
        elif not bad_ref and nxt[0] != expected:
            errors.append(make_error(
                "logic.order_mismatch", f"steps[{i}].next_steps[0]",
                f"{where}: next_steps ссылается на «{short(nxt[0], 30)}», а следующий по порядку массива этап — "
                f"«{short(expected, 30)}». Порядок в steps должен совпадать с последовательностью выполнения.",
                f"Укажите next_steps: [\"{short(expected, 30)}\"] или переставьте этапы в массиве."))
    return errors


def _process_warnings(process):
    warnings = []
    steps = process["steps"]
    if D(process["hourly_cost_rub"]) == 0:
        warnings.append(make_warning("warn.zero_hourly_cost", "hourly_cost_rub",
                                     "Ставка hourly_cost_rub = 0: стоимость трудозатрат и экономия в рублях будут равны 0."))
    total_p = sum((D(s["processing_min"]) for s in steps), D(0))
    total_w = sum((D(s["waiting_min"]) for s in steps), D(0))
    if total_p == 0 and total_w == 0:
        warnings.append(make_warning("warn.all_times_zero", "steps",
                                     "Все времена равны 0: проценты сокращения и доли этапов не определены (null)."))
    elif total_p == 0:
        warnings.append(make_warning("warn.no_active_time", "steps",
                                     "Суммарное активное время равно 0: процент сокращения активного времени не определён (null)."))
    describer = _Describer(process, "process")
    for i, s in enumerate(steps):
        if D(s["processing_min"]) == 0 and not (total_p == 0 and total_w == 0):
            warnings.append(make_warning("warn.zero_processing", f"steps[{i}].processing_min",
                                         f"{describer.step(i)}: processing_min = 0 — активной работы нет, этап не влияет на трудозатраты."))
        for key in ("name", "role", "step_id"):
            if not s[key].strip():
                warnings.append(make_warning("warn.blank_text", f"steps[{i}].{key}",
                                             f"{describer.step(i)}: поле {key} состоит только из пробелов."))
    missing = [s["step_id"] for s in steps if "error_rate" not in s]
    if missing:
        warnings.append(make_warning("warn.missing_error_rate", "steps",
                                     f"Доля ошибок (error_rate) не указана у этапов: {', '.join(short(m, 20) for m in missing[:10])}"
                                     f"{' …' if len(missing) > 10 else ''}. Это не ошибка: сигнал по ошибкам для них не оценивается (нет данных)."))
    return warnings


def validate_process(process):
    """→ (errors, warnings). Логика проверяется, только если схема пройдена."""
    describer = _Describer(process, "process")
    errors = _schema_errors(PROCESS_VALIDATOR, process, describer)
    errors += _limit_errors(process, describer)
    schema_ok = not any(e["code"].startswith("schema.") for e in errors)
    finite_ok = not any(e["code"] == "limits.non_finite" for e in errors)
    if schema_ok and finite_ok:
        errors += _logic_errors(process, describer)
    warnings = _process_warnings(process) if not errors else []
    return finalize(errors), warnings


def build_graph(process):
    """Узлы и рёбра линейного процесса для схемы на фронте."""
    steps = process["steps"]
    nodes = [{"id": s["step_id"], "index": i} for i, s in enumerate(steps)]
    edges = [{"source": s["step_id"], "target": t} for s in steps for t in s["next_steps"]]
    return {"nodes": nodes, "edges": edges}


def summarize(process):
    """Короткая сводка процесса: число этапов и связей, роли, заполненность error_rate."""
    steps = process["steps"]
    roles = []
    for s in steps:
        if s["role"] not in roles:
            roles.append(s["role"])
    return {
        "steps_count": len(steps),
        "edges_count": sum(len(s["next_steps"]) for s in steps),
        "roles": roles,
        "has_error_rates": any("error_rate" in s for s in steps),
        "error_rates_complete": all("error_rate" in s for s in steps),
    }


# ---------------------------------------------------------------- сценарий

_OVERRIDE_PATH = re.compile(r"step_overrides\[(\d+)\](?:$|[.\[])")


def _has_error_under(errors, prefix):
    """Есть ли ошибка по пути prefix или внутри него (step_overrides[1] не задевает step_overrides[10])."""
    return any(e["path"] == prefix or e["path"].startswith(prefix + ".") or e["path"].startswith(prefix + "[")
               for e in errors)


def validate_scenario(process, scenario, process_ok=True):
    """→ (errors, warnings). Проверки, зависящие от процесса, — только при валидном процессе.

    Ошибки схемы не скрывают нарушений политик: логические проверки выполняются для тех изменений
    этапов (step_overrides[i]), в которых нет ошибок схемы и лимитов; изменения с такими ошибками пропускаются.
    """
    describer = _Describer(scenario, "scenario", process if process_ok else None)
    errors = _schema_errors(SCENARIO_VALIDATOR, scenario, describer)
    errors += _limit_errors(scenario, describer)
    warnings = []
    if not process_ok or not isinstance(scenario, dict):
        return finalize(errors), warnings
    overrides = scenario.get("step_overrides")
    if not isinstance(overrides, list) or any(e["path"] == "step_overrides" for e in errors):
        overrides = []  # ошибка у массива целиком — по отдельным изменениям ничего не проверяем
    shape_errors = list(errors)
    # Номера изменений с ошибками схемы и лимитов собираются за один проход по ошибкам: поиск по всем ошибкам
    # для каждого изменения давал квадратичное время на тысячах записей.
    broken = set()
    for e in shape_errors:
        m = _OVERRIDE_PATH.match(e["path"])
        if m:
            broken.add(int(m.group(1)))
    clean = [(i, o) for i, o in enumerate(overrides) if isinstance(o, dict) and i not in broken]

    for i, o in clean:
        where, _ = describer.where(["step_overrides", i])
        if not o["rationale"].strip():
            errors.append(make_error("scenario.blank_rationale", f"step_overrides[{i}].rationale",
                                     f"{where}: обоснование rationale состоит только из пробелов.",
                                     FIELD_HINTS["rationale"]))
        for kind in ("processing", "waiting"):
            key = kind + "_assumption"
            if key in o and not o[key].strip() and (kind + "_min" in o or kind + "_factor" in o):
                errors.append(make_error("scenario.missing_assumption", f"step_overrides[{i}].{key}",
                                         f"{where}: обоснование {key} состоит только из пробелов — "
                                         "изменение времени должно быть объяснено.", FIELD_HINTS[key]))

    pid = scenario.get("process_id")
    if isinstance(pid, str) and not _has_error_under(shape_errors, "process_id") and pid != process["process_id"]:
        errors.append(make_error(
            "scenario.process_mismatch", "process_id",
            f"Сценарий: process_id = {show(pid)} не совпадает с загруженным процессом "
            f"{show(process['process_id'])}. Сценарий относится к другому процессу.",
            "Загрузите сценарий для этого процесса или исправьте process_id."))

    steps = {s["step_id"]: s for s in process["steps"]}
    seen = {}
    for i, o in clean:
        sid = o["step_id"]
        where, _ = describer.where(["step_overrides", i])
        if sid not in steps:
            listing = ", ".join(short(x, 20) for x in list(steps)[:10])
            errors.append(make_error(
                "scenario.unknown_step", f"step_overrides[{i}].step_id",
                f"{where}: этапа с step_id {show(sid)} нет в процессе. Существующие этапы: {listing}.",
                "Сценарий может менять только существующие этапы."))
            continue
        if sid in seen:
            errors.append(make_error(
                "scenario.duplicate_step", f"step_overrides[{i}].step_id",
                f"{where}: этап {show(sid)} уже изменён в step_overrides[{seen[sid]}]; "
                "каждый этап может встречаться в сценарии не более одного раза.",
                "Объедините изменения в одну запись."))
            continue
        seen[sid] = i
        o_errors, o_warnings = _override_checks(i, o, steps[sid], where)
        errors += o_errors
        warnings += o_warnings
    return finalize(errors), warnings


_MIN_ASSUMPTION_WORDS = 3


def _norm_text(text):
    """Текст для сравнения: нижний регистр, ё→е, только буквы и цифры через один пробел."""
    return " ".join(re.findall(r"\w+", (text or "").lower().replace("ё", "е")))


def _separate_assumption(o):
    """Допущение об ожидании отдельное и содержательное: ≥ 3 слов и не копия rationale/processing_assumption."""
    own = _norm_text(o.get("waiting_assumption"))
    if len([w for w in own.split() if not w.isdigit()]) < _MIN_ASSUMPTION_WORDS:
        return False
    return own not in {_norm_text(o.get("rationale")), _norm_text(o.get("processing_assumption"))}


def _override_checks(i, o, step, where):
    """Политики и предупреждения для одного изменения этапа, прошедшего схему."""
    errors, warnings = [], []
    tech = o["technology"]
    policy = step["automation_policy"]
    automated = tech not in NON_AUTOMATION_TECHNOLOGIES
    new_values = {}
    for kind in ("processing", "waiting"):
        original = D(step[kind + "_min"])
        if kind + "_min" in o:
            new = D(o[kind + "_min"])
        elif kind + "_factor" in o:
            new = CTX.multiply(original, D(o[kind + "_factor"]))
        else:
            new = original
        new_values[kind] = (original, new)
        if new > LIMITS["max_abs_number"]:
            errors.append(make_error("limits.number_too_large", f"step_overrides[{i}].{kind}_factor",
                                     f"{where}: расчётное время {kind} = {new} мин превышает 1 000 000 000.",
                                     "Уменьшите множитель."))
    if policy == "manual_only" and automated:
        errors.append(make_error(
            "policy.manual_only_technology", f"step_overrides[{i}].technology",
            f"{where}: политика этапа {policy_ru('manual_only')}, а выбрана технология {tech_ru(tech)}. "
            f"Для такого этапа допустимы только {tech_ru('manual')} или {tech_ru('none')}: автоматизация выполнения "
            "запрещена.",
            f"Выберите технологию {tech_ru('manual')} (manual); ожидание можно изменить отдельной организационной "
            "гипотезой."))
    p_orig, p_new = new_values["processing"]
    if policy == "manual_only" and p_new < p_orig:
        errors.append(make_error(
            "policy.manual_only_processing_reduced", f"step_overrides[{i}].processing_" +
            ("min" if "processing_min" in o else "factor"),
            f"{where}: политика {policy_ru('manual_only')}, активное время уменьшено с {p_orig.normalize():f} до "
            f"{p_new.normalize():f} мин. Сокращать активное время ручного этапа нельзя; менять можно только ожидание "
            "с отдельным организационным обоснованием.",
            "Оставьте активное время без изменений (или не меньше исходного)."))
    needs_control = (policy == "human_review" and automated) or tech == "ocr_llm_human_review"
    if needs_control and not o.get("human_control", "").strip():
        reason = (f"политика этапа {policy_ru('human_review')} требует подтверждения человеком"
                  if policy == "human_review"
                  else f"технология {tech_ru('ocr_llm_human_review')} по определению включает проверку человеком")
        errors.append(make_error(
            "policy.human_control_required", f"step_overrides[{i}].human_control",
            f"{where}: выбрана технология {tech_ru(tech)}, {reason}, но поле human_control (контроль человеком) "
            "не заполнено. Автоматическое финальное решение без проверки недопустимо.",
            FIELD_HINTS["human_control"]))

    # Предупреждения
    if tech == "llm_assistant" and policy == "allow" and not o.get("human_control", "").strip():
        # Правила организаторов требуют human_control только для human_review; отказ здесь отклонил бы корректный по
        # их схеме сценарий. Но помощник на языковой модели по справочнику не принимает автономных решений —
        # поэтому предупреждение, а не ошибка.
        warnings.append(make_warning(
            "warn.llm_assistant_without_human_control", f"step_overrides[{i}].human_control",
            f"{where}: выбрана технология {tech_ru('llm_assistant')} без описания контроля человеком. Помощник на "
            "языковой модели готовит черновик, а проверяет и утверждает результат человек; опишите, кто и как это "
            "делает (поле human_control)."))
    for kind, title in (("processing", "активное время"), ("waiting", "ожидание")):
        orig, new = new_values[kind]
        if new > orig:
            warnings.append(make_warning(
                "warn.time_increased", f"step_overrides[{i}].{kind}_" + ("min" if kind + "_min" in o else "factor"),
                f"{where}: {title} увеличено с {orig.normalize():f} до {new.normalize():f} мин — это ухудшение, проверьте допущение."))
        factor = o.get(kind + "_factor")
        if factor is not None and factor > 1:
            warnings.append(make_warning(
                "warn.factor_above_one", f"step_overrides[{i}].{kind}_factor",
                f"{where}: {kind}_factor = {show(factor)} > 1 — время увеличится."))
    w_orig, w_new = new_values["waiting"]
    # Сокращение ожидания на ручном этапе по отдельному организационному допущению — ровно то, что требуют правила
    # организаторов (TO_BE_RULES п. 7, P10, P15), поэтому само по себе это не предупреждение. Предупреждаем только
    # когда допущение об ожидании не является отдельным и содержательным: скопировано из rationale или
    # processing_assumption либо состоит из одного-двух слов. Смысл текста система не оценивает — его проверяет человек.
    if w_new < w_orig and not automated and not _separate_assumption(o):
        warnings.append(make_warning(
            "warn.waiting_reduced_without_technology", f"step_overrides[{i}].waiting_assumption",
            f"{where}: ожидание уменьшено ({w_orig.normalize():f} → {w_new.normalize():f} мин) без технологии, но "
            "обоснование waiting_assumption не выглядит отдельным допущением (повторяет другое обоснование или слишком "
            "короткое). Опишите организационную меру: очередь, SLA, приоритизация — и как её проверить."))
    if automated and p_new == p_orig:
        warnings.append(make_warning(
            "warn.technology_without_effect", f"step_overrides[{i}].technology",
            f"{where}: назначена технология {tech_ru(tech)}, но активное время не изменено — эффект в расчёте не учтён."))
    return errors, warnings


# ---------------------------------------------------------------- настройки анализа

def validate_settings(settings):
    """→ (errors, applied). settings — None или объект с подмножеством порогов."""
    applied = {s["key"]: s["default"] for s in SETTINGS}
    errors = []
    if settings is None:
        return errors, applied
    if not isinstance(settings, dict):
        return [make_error("settings.type", "settings",
                           f"Настройки анализа: ожидается объект, получено {show(settings)}.",
                           "Передайте объект вида {\"min_waiting_min\": 30} или не передавайте settings.")], applied
    for key in sorted(settings):
        value = settings[key]
        meta = SETTINGS_BY_KEY.get(key)
        if meta is None:
            guess = difflib.get_close_matches(key, list(SETTINGS_BY_KEY), n=1, cutoff=0.7)
            errors.append(make_error("settings.unknown_key", f"settings.{key}",
                                     f"Настройки анализа: неизвестный порог «{short(key, 40)}».",
                                     (f"Возможно, имелось в виду «{guess[0]}». " if guess else "") +
                                     "Допустимые: " + ", ".join(SETTINGS_BY_KEY) + "."))
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or \
                (isinstance(value, float) and not math.isfinite(value)):
            errors.append(make_error("settings.type", f"settings.{key}",
                                     f"Настройки анализа: {key} = {show(value)} — ожидается число.",
                                     f"Диапазон: {meta['min']}…{meta['max']} {meta['unit']}."))
            continue
        if value < meta["min"] or value > meta["max"]:
            errors.append(make_error("settings.out_of_range", f"settings.{key}",
                                     f"Настройки анализа: {key} = {show(value)} — вне допустимого диапазона "
                                     f"{meta['min']}…{meta['max']} {meta['unit']}.",
                                     meta["description"]))
            continue
        applied[key] = value
    if not errors and applied["error_rate_medium"] > applied["error_rate_high"]:
        errors.append(make_error("settings.inconsistent", "settings.error_rate_medium",
                                 f"Настройки анализа: error_rate_medium = {show(applied['error_rate_medium'])} больше "
                                 f"error_rate_high = {show(applied['error_rate_high'])}.",
                                 "Порог средней важности должен быть не больше порога высокой."))
    return finalize(errors), applied


__all__ = ["validate_process", "validate_scenario", "validate_settings", "build_graph", "summarize",
           "make_error", "make_warning", "finalize", "show", "short", "POLICIES"]
