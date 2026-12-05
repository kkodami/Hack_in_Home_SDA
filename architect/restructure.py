"""Дополнительная модель «Перестройка графа»: удаление, объединение, добавление, перенос и правка этапов.

Базовый To-Be по правилам организаторов граф не меняет; этот модуль — отдельный вариант с изменённой
структурой. Операции применяются по порядку к копии процесса, исходный As-Is не меняется.
Правила безопасности: политика automation_policy не ослабляется, этапы manual_only и human_review не удаляются,
этапы manual_only не растворяются в объединении с этапами другой политики, исполнителя этапа manual_only/human_review
нельзя заменить машинной ролью (is_machine_role), у каждой операции есть обоснование.
Всё детерминировано: никаких random, времени и сети.
"""
import math
from copy import deepcopy

from . import calc
from .calc import CTX, D, ZERO
from .catalog import (ACTION_NAME, LIMITS, ROUTINE_ACTIONS, TINY_PROCESSING_MIN,
                      is_machine_role, policy_ru)
from .validation import build_graph, finalize, make_error, make_warning, short, show, validate_process

LABEL = "Вариант с изменённой структурой — дополнительная модель, отдельно от базового To-Be"
MAX_OPERATIONS = 50
OPS = ("remove", "merge", "add", "move", "update")
POLICY_RANK = {"allow": 0, "human_review": 1, "manual_only": 2}
OP_FIELDS = {
    "remove": ({"op", "step_id", "justification"}, set()),
    "merge": ({"op", "step_ids", "new_step", "justification"}, {"time_assumption"}),
    "add": ({"op", "after_step_id", "step", "justification"}, set()),
    "move": ({"op", "step_id", "after_step_id", "justification"}, set()),
    "update": ({"op", "step_id", "fields", "justification"}, set()),
}
NEW_STEP_REQUIRED = ("step_id", "name", "role", "action_type")
NEW_STEP_OPTIONAL = ("automation_policy", "processing_min", "waiting_min", "description", "error_rate")
UPDATE_ALLOWED = ("name", "role", "action_type", "description")
UPDATE_FORBIDDEN = ("automation_policy", "processing_min", "waiting_min", "step_id", "error_rate", "next_steps")
CHECK_ACTIONS = ("rule_check", "data_lookup")
PROTECTED_POLICIES = ("manual_only", "human_review")
_TIME_RU = {"processing_min": "активное время", "waiting_min": "ожидание"}


class RestructureError(Exception):
    """Ошибки перестройки: список в едином формате {code, path, message, hint}."""

    def __init__(self, errors):
        super().__init__("restructure")
        self.errors = finalize(errors)


# ------------------------------------------------------------------ помощники

def _err(code, path, message, hint=None):
    return make_error(code, path, message, hint)


def _label(step):
    return f"«{short(step['name'], 50)}» ({short(step['step_id'], 30)})"


def _is_str(value):
    return isinstance(value, str)


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def _automated(step):
    return is_machine_role(step["role"]) or D(step["processing_min"]) < TINY_PROCESSING_MIN


def _check_step_object(step, path, what):
    """Проверка одного этапа штатной валидацией процесса (через мини-процесс из одного этапа)."""
    probe = {"process_id": "probe", "name": "probe", "monthly_volume": 1, "hourly_cost_rub": 0,
             "steps": [dict(step, next_steps=[])]}
    errors, _ = validate_process(probe)
    result = []
    for e in errors:
        sub = e["path"]
        if sub.startswith("steps[0]"):
            sub = sub[len("steps[0]"):]
            sub = sub[1:] if sub.startswith(".") else sub
        tail = f".{sub}" if sub and sub != "steps" else ""
        message = e["message"].replace("Этап №1", what)
        result.append(_err(e["code"], path + tail, message, e.get("hint")))
    return result


def _context_errors(ctx):
    if ctx is None:
        return []
    if not isinstance(ctx, dict):
        return [_err("restructure.context_type", "comparison_context",
                     f"Условия сравнения должны быть объектом, получено {show(ctx)}.",
                     "Пример: {\"monthly_volume\": 1000, \"hourly_cost_rub\": 1200}.")]
    errors = []
    for key in sorted(ctx):
        if key not in ("monthly_volume", "hourly_cost_rub"):
            errors.append(_err("restructure.context_unknown_field", f"comparison_context.{key}",
                               f"Условия сравнения: лишнее поле «{short(key, 40)}».",
                               "Допустимые поля: monthly_volume, hourly_cost_rub."))
    max_abs = LIMITS["max_abs_number"]
    if "monthly_volume" in ctx:
        v = ctx["monthly_volume"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > max_abs:
            errors.append(_err("restructure.context_value", "comparison_context.monthly_volume",
                               f"Условия сравнения: monthly_volume = {show(v)} — требуется целое число от 1 до 1 000 000 000.",
                               "Укажите количество экземпляров процесса в месяц."))
    if "hourly_cost_rub" in ctx:
        v = ctx["hourly_cost_rub"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= max_abs):
            errors.append(_err("restructure.context_value", "comparison_context.hourly_cost_rub",
                               f"Условия сравнения: hourly_cost_rub = {show(v)} — требуется число от 0 до 1 000 000 000.",
                               "Укажите стоимость часа труда в рублях."))
    return errors


# ------------------------------------------------------------------ проверка формы операций

def _shape_errors(operations):
    if not isinstance(operations, list):
        return [_err("restructure.operations_type", "operations",
                     f"operations должен быть массивом операций, получено {show(operations)}.",
                     "Пример: [{\"op\": \"remove\", \"step_id\": \"s6\", \"justification\": \"…\"}].")]
    if not operations:
        return [_err("restructure.no_operations", "operations", "Список операций пуст — перестраивать нечего.",
                     "Добавьте хотя бы одну операцию: remove, merge, add, move или update.")]
    if len(operations) > MAX_OPERATIONS:
        return [_err("restructure.too_many_operations", "operations",
                     f"Передано {len(operations)} операций, допускается не более {MAX_OPERATIONS}.",
                     "Разбейте перестройку на несколько запросов или сократите список.")]
    errors = []
    for i, op in enumerate(operations):
        p = f"operations[{i}]"
        if not isinstance(op, dict):
            errors.append(_err("restructure.operation_type", p, f"Операция №{i + 1} должна быть объектом, получено {show(op)}."))
            continue
        kind = op.get("op")
        if kind not in OPS:
            errors.append(_err("restructure.unknown_op", f"{p}.op",
                               f"Операция №{i + 1}: неизвестный тип op = {show(kind)}.",
                               "Допустимые значения: " + ", ".join(OPS) + "."))
            continue
        required, optional = OP_FIELDS[kind]
        for key in sorted(op):
            if key not in required and key not in optional:
                errors.append(_err("restructure.unknown_field", f"{p}.{key}",
                                   f"Операция №{i + 1} ({kind}): лишнее поле «{short(key, 40)}».",
                                   "Допустимые поля: " + ", ".join(sorted(required | optional)) + "."))
        for key in sorted(required):
            if key not in op:
                errors.append(_err("restructure.missing_field", f"{p}.{key}",
                                   f"Операция №{i + 1} ({kind}): отсутствует обязательное поле «{key}».",
                                   "Допустимые поля: " + ", ".join(sorted(required | optional)) + "."))
        if "justification" in op:
            j = op["justification"]
            if not _nonblank(j):
                errors.append(_err("restructure.missing_justification", f"{p}.justification",
                                   f"Операция №{i + 1} ({kind}): обоснование пустое — каждое изменение структуры должно быть объяснено.",
                                   "Опишите, почему этап убирается, объединяется, добавляется или переносится."))
            elif len(j) > LIMITS["max_long_string"]:
                errors.append(_err("limits.string_too_long", f"{p}.justification",
                                   f"Операция №{i + 1}: обоснование — {len(j)} символов, допускается не более {LIMITS['max_long_string']}.",
                                   "Сократите текст."))
        for key in ("step_id",):
            if key in op and not _nonblank(op[key]):
                errors.append(_err("restructure.bad_step_ref", f"{p}.{key}",
                                   f"Операция №{i + 1} ({kind}): {key} = {show(op[key])} — нужен непустой идентификатор этапа."))
        if "after_step_id" in op and op["after_step_id"] is not None and not _nonblank(op["after_step_id"]):
            errors.append(_err("restructure.bad_step_ref", f"{p}.after_step_id",
                               f"Операция №{i + 1} ({kind}): after_step_id = {show(op['after_step_id'])} — нужен id этапа или null (в начало)."))
        if "time_assumption" in op and not _nonblank(op["time_assumption"]):
            errors.append(_err("restructure.missing_assumption", f"{p}.time_assumption",
                               f"Операция №{i + 1}: time_assumption пустое.", "Опишите допущение или уберите поле."))
        elif "time_assumption" in op and len(op["time_assumption"]) > LIMITS["max_long_string"]:
            errors.append(_err("limits.string_too_long", f"{p}.time_assumption",
                               f"Операция №{i + 1}: time_assumption длиннее {LIMITS['max_long_string']} символов.", "Сократите текст."))
        if kind == "merge" and "step_ids" in op:
            ids = op["step_ids"]
            if not isinstance(ids, list) or len(ids) < 2 or not all(_nonblank(x) for x in ids):
                errors.append(_err("restructure.merge_ids", f"{p}.step_ids",
                                   f"Операция №{i + 1} (merge): step_ids = {show(ids)} — нужен массив минимум из двух id этапов.",
                                   "Пример: [\"s1\", \"s2\"]."))
            elif len(set(ids)) != len(ids):
                errors.append(_err("restructure.duplicate_ref", f"{p}.step_ids",
                                   f"Операция №{i + 1} (merge): в step_ids есть повторяющиеся id ({show(ids)}).",
                                   "Перечислите каждый этап один раз."))
        if kind == "merge" and "new_step" in op:
            ns = op["new_step"]
            if not isinstance(ns, dict):
                errors.append(_err("restructure.new_step_type", f"{p}.new_step",
                                   f"Операция №{i + 1} (merge): new_step должен быть объектом этапа."))
            else:
                for key in sorted(ns):
                    if key not in NEW_STEP_REQUIRED and key not in NEW_STEP_OPTIONAL:
                        errors.append(_err("restructure.unknown_field", f"{p}.new_step.{key}",
                                           f"Операция №{i + 1} (merge): лишнее поле new_step.{short(key, 40)}.",
                                           "Допустимые поля: " + ", ".join(NEW_STEP_REQUIRED + NEW_STEP_OPTIONAL) + "."))
                for key in NEW_STEP_REQUIRED:
                    if key not in ns:
                        errors.append(_err("restructure.missing_field", f"{p}.new_step.{key}",
                                           f"Операция №{i + 1} (merge): в new_step нет обязательного поля «{key}»."))
        if kind == "add" and "step" in op:
            st = op["step"]
            if not isinstance(st, dict):
                errors.append(_err("restructure.step_type", f"{p}.step",
                                   f"Операция №{i + 1} (add): step должен быть объектом этапа по схеме процесса."))
            elif "next_steps" in st:
                errors.append(_err("restructure.next_steps_not_allowed", f"{p}.step.next_steps",
                                   f"Операция №{i + 1} (add): next_steps задавать не нужно — связи пересобираются автоматически.",
                                   "Уберите next_steps и укажите место через after_step_id."))
        if kind == "update" and "fields" in op:
            fields = op["fields"]
            if not isinstance(fields, dict) or not fields:
                errors.append(_err("restructure.update_fields", f"{p}.fields",
                                   f"Операция №{i + 1} (update): fields должен быть непустым объектом.",
                                   "Можно менять: " + ", ".join(UPDATE_ALLOWED) + "."))
            else:
                for key in sorted(fields):
                    if key in UPDATE_FORBIDDEN:
                        errors.append(_err("restructure.update_forbidden_field", f"{p}.fields.{key}",
                                           f"Операция №{i + 1} (update): поле {key} менять нельзя — политика, времена и "
                                           "идентификатор этапа сохраняются.",
                                           "update меняет только name, role, action_type, description."))
                    elif key not in UPDATE_ALLOWED:
                        errors.append(_err("restructure.unknown_field", f"{p}.fields.{short(key, 40)}",
                                           f"Операция №{i + 1} (update): неизвестное поле {short(key, 40)}.",
                                           "Можно менять: " + ", ".join(UPDATE_ALLOWED) + "."))
    return errors


# ------------------------------------------------------------------ применение операций

class _State:
    def __init__(self, process):
        self.original = process
        self.steps = []  # [{"step": dict без next_steps, "origin": ..., ...}]
        for i, s in enumerate(process["steps"]):
            step = {k: deepcopy(v) for k, v in s.items() if k != "next_steps"}
            self.steps.append({"step": step, "origin": "original", "original_index": i,
                               "leaves": [s["step_id"]], "moved": False, "updated": []})
        self.used_ids = {s["step_id"] for s in process["steps"]}
        self.original_ids = set(self.used_ids)
        self.warnings, self.assumptions, self.applied = [], [], []

    def index(self, sid):
        for i, item in enumerate(self.steps):
            if item["step"]["step_id"] == sid:
                return i
        return None

    def listing(self):
        ids = [item["step"]["step_id"] for item in self.steps]
        return ", ".join(short(x, 20) for x in ids[:12]) + (" …" if len(ids) > 12 else "")


def _unknown(i, field, sid, state, kind):
    hint = ("Этап мог быть удалён или объединён предыдущей операцией. " if sid in state.used_ids else "") + \
        f"Текущие этапы: {state.listing()}."
    return _err("restructure.unknown_step", f"operations[{i}].{field}",
                f"Операция №{i + 1} ({kind}): этапа «{short(sid, 30)}» нет в текущей версии процесса.", hint)


def _check_new_id(i, field, sid, state, allowed=()):
    if sid in allowed:
        return []
    if state.index(sid) is not None:
        return [_err("restructure.duplicate_step_id", f"operations[{i}].{field}",
                     f"Операция №{i + 1}: step_id «{short(sid, 30)}» уже занят другим этапом процесса.",
                     "Придумайте новый уникальный step_id.")]
    if sid in state.used_ids:
        return [_err("restructure.reused_step_id", f"operations[{i}].{field}",
                     f"Операция №{i + 1}: step_id «{short(sid, 30)}» принадлежал этапу, который убран или объединён ранее — "
                     "повторное использование запутает сравнение «было/стало».",
                     "Придумайте новый уникальный step_id.")]
    return []


def _op_remove(i, op, state):
    sid = op["step_id"]
    idx = state.index(sid)
    if idx is None:
        raise RestructureError([_unknown(i, "step_id", sid, state, "remove")])
    step = state.steps[idx]["step"]
    policy = step["automation_policy"]
    if policy == "manual_only":
        raise RestructureError([_err(
            "restructure.manual_only_remove", f"operations[{i}].step_id",
            f"Операция №{i + 1} (remove): этап {_label(step)} имеет политику {policy_ru('manual_only')} — выполнение "
            "остаётся за человеком, удалить его нельзя.",
            "Этап, который выполняется только вручную, можно сохранить, перенести или объединить с другими этапами "
            "той же политики.")])
    if policy == "human_review":
        raise RestructureError([_err(
            "restructure.human_review_remove", f"operations[{i}].step_id",
            f"Операция №{i + 1} (remove): этап {_label(step)} имеет политику {policy_ru('human_review')} — это "
            "контрольная точка: проверку человеком нельзя убрать перестройкой, а её время нельзя показывать как экономию.",
            "Этап с проверкой человеком можно сохранить, перенести или объединить с соседним этапом — тогда проверка "
            "распространится на всю объединённую работу.")])
    if len(state.steps) == 1:
        raise RestructureError([_err(
            "restructure.empty_result", f"operations[{i}]",
            f"Операция №{i + 1} (remove): после удаления {_label(step)} в процессе не останется ни одного этапа.",
            "В процессе должен остаться хотя бы один этап.")])
    del state.steps[idx]
    state.assumptions.append({
        "code": "restructure.removed_work", "path": f"operations[{i}]",
        "message": f"Работа этапа {_label(step)} ({calc.ru(step['processing_min'])} мин активно, "
                   f"{calc.ru(step['waiting_min'])} мин ожидания) больше не выполняется — это допущение пользователя: "
                   f"{short(op['justification'], 300)}"})
    return f"Удалён этап {_label(step)}; соседние этапы связаны напрямую."



def _sum_out(total):
    """Сумма времён объединяемых этапов → JSON-число, не меньше точной суммы.

    Округление до 6 знаков превращало сумму очень малых времён в 0 — объединение выглядело как сокращение
    работы и давало ложную экономию. Здесь число выдаётся без округления вниз: если ближайшее представимое
    значение меньше суммы, берётся следующее вверх."""
    value = calc.out(total)
    if calc.D(value) == total:
        return value
    value = float(total)
    while calc.D(value) < total:
        value = math.nextafter(value, math.inf)
    return value


def _op_merge(i, op, state):
    ids, ns = op["step_ids"], op["new_step"]
    p = f"operations[{i}]"
    errors = [_unknown(i, f"step_ids[{k}]", sid, state, "merge") for k, sid in enumerate(ids) if state.index(sid) is None]
    if errors:
        raise RestructureError(errors)
    positions = sorted(state.index(sid) for sid in ids)
    if positions[-1] - positions[0] != len(positions) - 1:
        gap = [state.steps[k]["step"] for k in range(positions[0], positions[-1] + 1) if k not in positions]
        raise RestructureError([_err(
            "restructure.merge_not_adjacent", f"{p}.step_ids",
            f"Операция №{i + 1} (merge): этапы {', '.join(short(x, 20) for x in ids)} не стоят подряд — между ними "
            f"{', '.join(_label(s) for s in gap)}. Объединять можно только соседние этапы.",
            "Объедините соседние этапы или сначала перенесите этап операцией move.")])
    items = [state.steps[k] for k in positions]
    steps = [it["step"] for it in items]
    policies = [s["automation_policy"] for s in steps]
    errors = []
    if "manual_only" in policies and any(pol != "manual_only" for pol in policies):
        manual = [s for s in steps if s["automation_policy"] == "manual_only"]
        other = [s for s in steps if s["automation_policy"] != "manual_only"]
        errors.append(_err(
            "restructure.manual_only_merge", f"{p}.step_ids",
            f"Операция №{i + 1} (merge): этап {', '.join(_label(s) for s in manual)} с политикой "
            f"{policy_ru('manual_only')} нельзя растворить в объединении с этапами другой политики "
            f"({', '.join(_label(s) for s in other)}).",
            "Этапы, которые выполняются только вручную, объединяются только между собой; результат остаётся "
            f"с политикой {policy_ru('manual_only')}."))
    strict = max(policies, key=lambda x: POLICY_RANK[x])
    policy = ns.get("automation_policy", strict)
    if policy in POLICY_RANK and POLICY_RANK[policy] < POLICY_RANK[strict]:
        errors.append(_err(
            "restructure.policy_weakened", f"{p}.new_step.automation_policy",
            f"Операция №{i + 1} (merge): политика объединённого этапа {policy_ru(policy)} мягче самой строгой из "
            f"объединяемых ({policy_ru(strict)}). Ослаблять ограничения нельзя.",
            f"Не задавайте политику нового этапа (будет {policy_ru(strict)}) или укажите не мягче {policy_ru(strict)}."))
    if (policy in PROTECTED_POLICIES and _is_str(ns.get("role")) and is_machine_role(ns["role"])
            and not all(is_machine_role(s["role"]) for s in steps)):
        errors.append(_err(
            "restructure.protected_role_to_machine", f"{p}.new_step.role",
            f"Операция №{i + 1} (merge): объединённый этап с политикой {policy_ru(policy)} нельзя отдать машинной роли "
            f"«{short(ns['role'], 40)}» — работу, которую выполняет или проверяет человек, перестройка не автоматизирует.",
            "Укажите исполнителя-человека; автоматизация с проверкой человеком оформляется в сценарии To-Be."))
    if _is_str(ns["step_id"]):
        errors += _check_new_id(i, "new_step.step_id", ns["step_id"], state)
    sum_p = calc.dsum(D(s["processing_min"]) for s in steps)
    sum_w = calc.dsum(D(s["waiting_min"]) for s in steps)
    new = {"step_id": ns["step_id"], "name": ns["name"], "role": ns["role"], "action_type": ns["action_type"],
           "processing_min": ns.get("processing_min", _sum_out(sum_p)),
           "waiting_min": ns.get("waiting_min", _sum_out(sum_w)),
           "automation_policy": policy}
    if "error_rate" in ns:
        new["error_rate"] = ns["error_rate"]
    if "description" in ns:
        new["description"] = ns["description"]
    else:
        text = "Объединены этапы: " + ", ".join(_label(s) for s in steps) + "."
        new["description"] = short(text, LIMITS["max_long_string"])
    shape = _check_step_object(new, f"{p}.new_step", f"Операция №{i + 1} (merge), новый этап")
    errors += shape
    if shape or errors:
        raise RestructureError(errors)
    reduced = []
    for key, total in (("processing_min", sum_p), ("waiting_min", sum_w)):
        if key not in ns:
            continue
        given = D(ns[key])
        if given < total:
            reduced.append((key, total, given))
        elif given > total:
            state.warnings.append(make_warning(
                "restructure.merge_time_increased", f"{p}.new_step.{key}",
                f"Объединённый этап {_label(new)}: {_TIME_RU[key]} {calc.ru(given)} мин больше суммы исходных "
                f"({calc.ru(total)} мин)."))
    if policy == "manual_only" and any(k == "processing_min" for k, _, _ in reduced):
        raise RestructureError([_err(
            "restructure.manual_only_processing_reduced", f"{p}.new_step.processing_min",
            f"Операция №{i + 1} (merge): у объединённого этапа с политикой {policy_ru('manual_only')} активное время "
            f"{calc.ru(D(ns['processing_min']))} мин меньше суммы исходных ({calc.ru(sum_p)} мин). Сокращать активное "
            "время этапов, которые выполняются только вручную, нельзя.",
            "Оставьте активное время равным сумме исходных; ожидание можно сократить, если объяснить допущение.")])
    if reduced and not _nonblank(op.get("time_assumption")):
        raise RestructureError([_err(
            "restructure.missing_assumption", f"{p}.time_assumption",
            f"Операция №{i + 1} (merge): заданное время меньше суммы объединяемых этапов ("
            + "; ".join(f"{_TIME_RU[k]}: {calc.ru(g)} < {calc.ru(t)} мин" for k, t, g in reduced)
            + ") — сокращение без объяснения допущения не принимается.",
            "Объясните, за счёт чего сократится время объединённого этапа (поле time_assumption), или не задавайте "
            "времена — тогда будут суммы исходных.")])
    for key, total, given in reduced:
        state.assumptions.append({
            "code": "restructure.merge_time_reduced", "path": f"{p}.new_step.{key}",
            "message": f"Объединённый этап {_label(new)}: {_TIME_RU[key]} {calc.ru(total)} → {calc.ru(given)} мин — "
                       "гипотеза пользователя: "
                       f"{short(op['time_assumption'], 300)}"})
    if not reduced:
        state.assumptions.append({
            "code": "restructure.merge_time_summed", "path": f"{p}.new_step",
            "message": f"Объединённый этап {_label(new)}: активное время и ожидание равны суммам исходных "
                       f"({calc.ru(sum_p)} и {calc.ru(sum_w)} мин) — экономия от объединения не закладывается."})
    if "error_rate" not in ns:
        state.warnings.append(make_warning(
            "restructure.merge_no_error_rate", f"{p}.new_step",
            f"Объединённый этап {_label(new)}: доля ошибок не задана — она не выводится из исходных этапов."))
    roles = sorted({s["role"] for s in steps})
    if len(roles) > 1:
        state.warnings.append(make_warning(
            "restructure.merge_roles_differ", f"{p}.step_ids",
            f"Объединяются этапы разных исполнителей ({', '.join(short(r, 30) for r in roles)}); "
            f"исполнитель нового этапа — «{short(new['role'], 30)}»."))
    if policy == "human_review" and any(pol != "human_review" for pol in policies):
        state.warnings.append(make_warning(
            "restructure.merge_review_extended", f"{p}.new_step.automation_policy",
            f"Объединённый этап {_label(new)} получает политику {policy_ru('human_review')}: проверка человеком "
            "распространяется на всю "
            "объединённую работу."))
    leaves = [leaf for it in items for leaf in it["leaves"]]
    state.steps[positions[0]:positions[-1] + 1] = [
        {"step": new, "origin": "merged", "leaves": leaves, "moved": False, "updated": []}]
    state.used_ids.add(new["step_id"])
    return (f"Объединены этапы {', '.join(_label(s) for s in steps)} в этап {_label(new)}; "
            f"политика {policy_ru(policy)}.")


def _op_add(i, op, state):
    p = f"operations[{i}]"
    after, step = op["after_step_id"], op["step"]
    errors = []
    if after is not None and state.index(after) is None:
        errors.append(_unknown(i, "after_step_id", after, state, "add"))
    shape = _check_step_object(step, f"{p}.step", f"Операция №{i + 1} (add), новый этап")
    errors += shape
    if not shape:
        errors += _check_new_id(i, "step.step_id", step["step_id"], state)
    if errors:
        raise RestructureError(errors)
    if len(state.steps) >= LIMITS["max_steps"]:
        raise RestructureError([_err(
            "restructure.too_many_steps", p,
            f"Операция №{i + 1} (add): в процессе уже {len(state.steps)} этапов — больше {LIMITS['max_steps']} быть не может.",
            "Сначала уберите или объедините другие этапы.")])
    pos = 0 if after is None else state.index(after) + 1
    new = deepcopy(step)
    state.steps.insert(pos, {"step": new, "origin": "added", "leaves": [new["step_id"]], "moved": False, "updated": []})
    state.used_ids.add(new["step_id"])
    state.assumptions.append({
        "code": "restructure.added_times", "path": f"{p}.step",
        "message": f"Добавленный этап {_label(new)}: времена ({calc.ru(new['processing_min'])} мин активно, "
                   f"{calc.ru(new['waiting_min'])} мин ожидания) заданы пользователем и увеличивают трудозатраты процесса."})
    where = "в начало процесса" if after is None else f"после этапа «{short(after, 30)}»"
    return f"Добавлен этап {_label(new)} {where}, политика {policy_ru(new['automation_policy'])}."


def _op_move(i, op, state):
    sid, after = op["step_id"], op["after_step_id"]
    errors = []
    if state.index(sid) is None:
        errors.append(_unknown(i, "step_id", sid, state, "move"))
    if after is not None and state.index(after) is None:
        errors.append(_unknown(i, "after_step_id", after, state, "move"))
    if not errors and after == sid:
        errors.append(_err("restructure.move_after_self", f"operations[{i}].after_step_id",
                           f"Операция №{i + 1} (move): этап нельзя поставить после самого себя.",
                           "Укажите другой этап или null (в начало)."))
    if errors:
        raise RestructureError(errors)
    idx = state.index(sid)
    item = state.steps.pop(idx)
    pos = 0 if after is None else state.index(after) + 1
    state.steps.insert(pos, item)
    step = item["step"]
    if pos == idx:
        state.warnings.append(make_warning(
            "restructure.move_noop", f"operations[{i}]",
            f"Операция №{i + 1} (move): этап {_label(step)} уже стоит на этом месте — порядок не изменился."))
    else:
        item["moved"] = True
        if step["automation_policy"] != "allow":
            state.warnings.append(make_warning(
                "restructure.control_moved", f"operations[{i}]",
                f"Перенесён этап {_label(step)} с политикой {policy_ru(step['automation_policy'])}: проверьте, что "
                "контроль по-прежнему "
                "стоит до действий, которые он должен контролировать."))
    where = "в начало процесса" if after is None else f"после этапа «{short(after, 30)}»"
    return f"Этап {_label(step)} перенесён {where} (позиция {idx + 1} → {pos + 1})."


def _op_update(i, op, state):
    sid = op["step_id"]
    idx = state.index(sid)
    if idx is None:
        raise RestructureError([_unknown(i, "step_id", sid, state, "update")])
    item = state.steps[idx]
    candidate = deepcopy(item["step"])
    candidate.update(deepcopy(op["fields"]))
    errors = _check_step_object(candidate, f"operations[{i}].fields", f"Операция №{i + 1} (update), этап «{short(sid, 30)}»")
    if errors:
        raise RestructureError(errors)
    before = item["step"]
    new_role = op["fields"].get("role")
    if (before["automation_policy"] in PROTECTED_POLICIES and new_role is not None and is_machine_role(new_role)
            and not is_machine_role(before["role"])):
        raise RestructureError([_err(
            "restructure.protected_role_to_machine", f"operations[{i}].fields.role",
            f"Операция №{i + 1} (update): у этапа {_label(before)} политика {policy_ru(before['automation_policy'])} — "
            f"сменить исполнителя «{short(before['role'], 40)}» на машинную роль «{short(new_role, 40)}» нельзя: это "
            "ослабило бы политику автоматизации в обход правил.",
            "Оставьте исполнителя-человека; автоматизацию с проверкой человеком задайте в сценарии To-Be.")])
    changed = [k for k in UPDATE_ALLOWED if k in op["fields"] and before.get(k) != op["fields"][k]]
    if not changed:
        state.warnings.append(make_warning(
            "restructure.update_noop", f"operations[{i}]",
            f"Операция №{i + 1} (update): значения этапа {_label(before)} не изменились."))
    parts = []
    for k in changed:
        old = before.get(k)
        if k == "action_type":
            parts.append(f"тип действия {ACTION_NAME.get(old, old)} → {ACTION_NAME.get(op['fields'][k], op['fields'][k])}")
        elif k == "description":
            parts.append("описание")
        else:
            parts.append(f"{'название' if k == 'name' else 'исполнитель'} «{short(old, 40)}» → «{short(op['fields'][k], 40)}»")
    item["step"] = candidate
    for k in changed:
        if k not in item["updated"]:
            item["updated"].append(k)
    return f"Этап «{short(sid, 30)}» изменён: " + (", ".join(parts) if parts else "без изменений") + \
        "; политика и времена сохранены."


HANDLERS = {"remove": _op_remove, "merge": _op_merge, "add": _op_add, "move": _op_move, "update": _op_update}


# ------------------------------------------------------------------ результат

def _assemble(state):
    steps = []
    for k, item in enumerate(state.steps):
        step = deepcopy(item["step"])
        step["next_steps"] = [state.steps[k + 1]["step"]["step_id"]] if k + 1 < len(state.steps) else []
        steps.append(step)
    order = ("process_id", "name", "description", "monthly_volume", "hourly_cost_rub")
    process = {key: deepcopy(state.original[key]) for key in order if key in state.original}
    process["steps"] = [_ordered_step(s) for s in steps]
    return process


def _ordered_step(step):
    order = ("step_id", "name", "role", "action_type", "processing_min", "waiting_min", "error_rate",
             "automation_policy", "next_steps", "description")
    return {key: step[key] for key in order if key in step}


def _diff(state):
    original_steps = state.original["steps"]
    final_index = {item["step"]["step_id"]: k for k, item in enumerate(state.steps)}
    absorbed = {}
    entries = []
    for k, item in enumerate(state.steps):
        sid = item["step"]["step_id"]
        if item["origin"] == "original":
            changes = (["moved"] if item["moved"] else []) + (["updated"] if item["updated"] else [])
            entry = {"step_id": sid, "status": changes[0] if changes else "kept",
                     "original_index": item["original_index"], "new_index": k}
            if changes:
                entry["changes"] = changes
            if item["updated"]:
                entry["updated_fields"] = list(item["updated"])
        elif item["origin"] == "added":
            entry = {"step_id": sid, "status": "added", "new_index": k}
        else:
            entry = {"step_id": sid, "status": "merged_result", "from": list(item["leaves"]), "new_index": k}
            for leaf in item["leaves"]:
                absorbed[leaf] = sid
        entries.append(entry)
    gone = []
    for i, s in enumerate(original_steps):
        sid = s["step_id"]
        if sid in final_index and state.steps[final_index[sid]]["origin"] == "original":
            continue
        if sid in absorbed:
            gone.append({"step_id": sid, "status": "merged_into", "into": absorbed[sid], "original_index": i})
        else:
            gone.append({"step_id": sid, "status": "removed", "original_index": i})
    entries += gone
    return {"steps": entries,
            "removed_count": sum(1 for e in entries if e["status"] == "removed"),
            "added_count": sum(1 for e in entries if e["status"] == "added"),
            "merged_count": sum(1 for e in entries if e["status"] == "merged_result")}


def _delta(before, after):
    keys = (("active_saved_per_case_min", "active_minutes"), ("waiting_saved_per_case_min", "waiting_minutes"),
            ("cycle_saved_per_case_min", "cycle_minutes"), ("monthly_labor_hours_saved", "monthly_labor_hours"),
            ("gross_labor_saving_rub_per_month", "monthly_labor_cost_rub"))
    delta = {name: calc.out(CTX.subtract(before[k], after[k])) for name, k in keys}
    delta["active_reduction_percent"] = calc.out(calc.reduction_percent(before["active_minutes"], after["active_minutes"]))
    delta["cycle_reduction_percent"] = calc.out(calc.reduction_percent(before["cycle_minutes"], after["cycle_minutes"]))
    delta["waiting_reduction_percent"] = calc.out(calc.reduction_percent(before["waiting_minutes"], after["waiting_minutes"]))
    return delta


def _kpi(process, volume, rate):
    return calc.kpi([D(s["processing_min"]) for s in process["steps"]],
                    [D(s["waiting_min"]) for s in process["steps"]], volume, rate)


def restructure(process, operations, comparison_context=None):
    """Валидный процесс + операции → ответ /restructure (без ok). Ошибки — RestructureError."""
    errors = _shape_errors(operations) + _context_errors(comparison_context)
    if errors:
        raise RestructureError(errors)
    state = _State(deepcopy(process))
    for i, op in enumerate(operations):
        op = deepcopy(op)
        summary = HANDLERS[op["op"]](i, op, state)
        state.applied.append({"index": i, "op": op["op"], "summary": summary, "justification": op["justification"]})
    new_process = _assemble(state)
    p_errors, p_warnings = validate_process(new_process)
    if p_errors:
        raise RestructureError([dict(e, code="restructure.result_invalid", path="result." + e["path"],
                                     message="Итоговый процесс не прошёл проверку: " + e["message"]) for e in p_errors])

    context, original, changed = calc.resolve_context(process, {"comparison_context": comparison_context or {}})
    volume, rate = context["monthly_volume"], context["hourly_cost_rub"]
    before, after = _kpi(process, volume, rate), _kpi(new_process, volume, rate)
    assumptions = [{"code": "restructure.separate_model", "path": "$",
                    "message": "Перестройка — отдельная дополнительная модель: базовый To-Be (без изменения графа) и "
                               "исходный As-Is не меняются. Показатели посчитаны по тем же формулам, что и основной расчёт; "
                               "денежный показатель — условная валовая экономия трудозатрат, не ROI."}]
    assumptions += state.assumptions
    return {
        "label": LABEL,
        "original": calc.kpi_out(before),
        "restructured": calc.kpi_out(after),
        "delta": _delta(before, after),
        "context": {"monthly_volume": volume, "hourly_cost_rub": rate, "original": original,
                    "overridden": bool(changed), "overridden_fields": changed},
        "process": new_process,
        "graph": build_graph(new_process),
        "diff": _diff(state),
        "applied": state.applied,
        "warnings": state.warnings + p_warnings,
        "assumptions": assumptions,
    }


# ------------------------------------------------------------------ предложения

def _unique_id(base, taken):
    base = base if len(base) <= LIMITS["max_short_string"] else "merged"
    candidate, n = base, 2
    while candidate in taken:
        candidate = f"{base}_{n}"
        n += 1
    return candidate


def suggest(process):
    """Правила → предложения перестройки (не применяются). Удаление этапов не предлагается никогда."""
    steps = process["steps"]
    taken = {s["step_id"] for s in steps}
    suggestions = []
    for i in range(len(steps) - 1):
        a, b = steps[i], steps[i + 1]
        policies = (a["automation_policy"], b["automation_policy"])
        if "manual_only" in policies:
            continue
        if _automated(a) and _automated(b):
            continue  # передача между уже автоматическими этапами — не ручная передача
        same_role = a["role"].strip().lower() == b["role"].strip().lower()
        both_allow = policies == ("allow", "allow")
        both_routine = a["action_type"] in ROUTINE_ACTIONS and b["action_type"] in ROUTINE_ACTIONS
        both_checks = a["action_type"] in CHECK_ACTIONS and b["action_type"] in CHECK_ACTIONS
        rule_role = same_role and both_allow and both_routine
        rule_checks = both_checks
        if not (rule_role or rule_checks):
            continue
        strict = max(policies, key=lambda x: POLICY_RANK[x])
        dominant = a if D(a["processing_min"]) >= D(b["processing_min"]) else b
        if rule_checks:
            action = "rule_check" if "rule_check" in (a["action_type"], b["action_type"]) else "data_lookup"
        else:
            action = dominant["action_type"]
        role = a["role"] if same_role else dominant["role"]
        sum_p = calc.dsum([D(a["processing_min"]), D(b["processing_min"])])
        sum_w = calc.dsum([D(a["waiting_min"]), D(b["waiting_min"])])
        new_id = _unique_id(f"{a['step_id']}_{b['step_id']}", taken)
        taken.add(new_id)
        name = short(f"{a['name']} + {b['name']}", LIMITS["max_short_string"])
        evidence = [f"{_label(s)}: исполнитель «{short(s['role'], 30)}», тип «{ACTION_NAME[s['action_type']]}», "
                    f"политика {policy_ru(s['automation_policy'])}, {calc.ru(s['processing_min'])} мин работы, "
                    f"{calc.ru(s['waiting_min'])} мин ожидания" for s in (a, b)]
        reasons = []
        if rule_role:
            reasons.append(f"соседние этапы одного исполнителя, оба с политикой {policy_ru('allow')} и рутинного типа — "
                           "передача работы между ними лишняя")
        if rule_checks:
            reasons.append("два подряд этапа проверки/поиска данных можно выполнять одной автоматической проверкой "
                           "по общему набору правил")
        caveats = ["Предложение не применяется само: примените его, чтобы увидеть вариант процесса и пересчёт показателей.",
                   f"Время объединённого этапа по умолчанию — сумма исходных ({calc.ru(sum_p)} мин работы, "
                   f"{calc.ru(sum_w)} мин ожидания), поэтому экономии в расчёте нет. Чтобы оценить эффект, задайте "
                   "свою гипотезу по времени объединённого этапа с обоснованием (например, насколько сократится "
                   "ожидание без передачи работы).",
                   "Доля ошибок объединённого этапа не выводится из исходных — укажите её, если она измерена."]
        if strict != "allow":
            caveats.append(f"Политика результата — {policy_ru(strict)} (самая строгая из объединяемых): "
                           + ("проверка человеком распространяется на всю объединённую работу." if strict == "human_review"
                              else "вся объединённая работа выполняется человеком."))
        if not same_role:
            caveats.append(f"Исполнители различаются («{short(a['role'], 30)}» и «{short(b['role'], 30)}»): "
                           f"исполнитель нового этапа — «{short(role, 30)}», его нужно согласовать.")
        justification = "Правило перестройки: " + "; ".join(reasons) + "."
        suggestions.append({
            "id": f"merge:{a['step_id']}+{b['step_id']}",
            "kind": "merge",
            "rules": (["same_role_routine_allow"] if rule_role else []) + (["consecutive_checks"] if rule_checks else []),
            "step_ids": [a["step_id"], b["step_id"]],
            "title": f"Объединить {_label(a)} и {_label(b)}",
            "evidence": evidence,
            "rationale": justification,
            "caveats": caveats,
            "effect": {"status": "hypothesis", "processing_min_default": calc.out(sum_p),
                       "waiting_min_default": calc.out(sum_w),
                       "note": "Трудозатраты по умолчанию не меняются; возможное сокращение ожидания на передаче — гипотеза."},
            "operation": {"op": "merge", "step_ids": [a["step_id"], b["step_id"]],
                          "new_step": {"step_id": new_id, "name": name, "role": role, "action_type": action,
                                       "automation_policy": strict},
                          "justification": justification},
            "conflicts_with": [],
        })
    for s in suggestions:
        s["conflicts_with"] = [o["id"] for o in suggestions
                               if o is not s and set(o["step_ids"]) & set(s["step_ids"])]
    if suggestions:
        explanation = (f"Найдено предложений: {len(suggestions)}. Это кандидаты на объединение соседних этапов; "
                       "удаление этапов не предлагается. Предложения, затрагивающие один и тот же этап, "
                       "взаимоисключающие — применить можно только одно из них.")
    else:
        protected = sum(1 for s in steps if s["automation_policy"] != "allow")
        explanation = ("Структура не даёт оснований для перестройки: нет пар соседних этапов одного исполнителя с политикой "
                       f"{policy_ru('allow')} и рутинным типом и нет двух подряд проверок по правилам, которые можно объединить "
                       f"(этапов под контролем человека: {protected} из {len(steps)}).")
    return {"label": LABEL, "suggestions": suggestions, "explanation": explanation,
            "note": "Предложения выведены правилами из данных процесса и не применяются автоматически."}
