"""Маршруты /api/v1. Тело запроса разбирается вручную из байтов (см. read_json)."""
import json
import math
from copy import deepcopy

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import __version__, analysis, calc, llm
from .catalog import (ACTION_TYPES, CALCULATION_NOTES, DATA_DIR, ENGINE, FORMULAS, KEYWORDS, LIMITS, POLICIES,
                      SETTINGS, SIGNALS, TECHNOLOGIES, AUTOMATED_ROLES, DEFAULT_PROCESSING_FACTORS,
                      WAITING_FACTOR, WAITING_FACTOR_MANUAL, DEFAULT_SETTINGS, CUE_GROUPS_BY_TECHNOLOGY,
                      FACTOR_BASIS, FACTOR_NOTE, KEYWORD_EXCLUSIONS, ROUTINE_ACTIONS, SMALL_EFFECT_HOURS_MULTIPLIER,
                      TINY_PROCESSING_MIN, WAITING_BASIS_MANUAL, WAITING_BASIS_SERVICE, WAITING_NOT_FROM_TECHNOLOGY,
                      HUMAN_ROLE_WORDS, HUMAN_ROLE_EXAMPLES, PROGRAM_RULES)
from .importers import COLUMNS, annotate_rows, parse_csv
from .validation import (build_graph, finalize, make_error, short, summarize, validate_process, validate_scenario,
                         validate_settings)

router = APIRouter(prefix="/api/v1", tags=["v1"])


class ApiError(Exception):
    """Ошибка API: HTTP-статус и список ошибок в едином формате {ok: false, errors: [...]}."""

    def __init__(self, status, errors, warnings=None):
        super().__init__(status)
        self.status = status
        self.errors = finalize(errors)
        self.warnings = warnings or []

    def response(self):
        content = {"ok": False, "errors": self.errors}
        if self.warnings:
            content["warnings"] = self.warnings
        return JSONResponse(status_code=self.status, content=content)


# ------------------------------------------------------------------ разбор тела

class _NonFinite(ValueError):
    """Число в JSON не представимо конечным float (NaN, Infinity, 1e999)."""


class _Underflow(ValueError):
    """Ненулевое число в JSON настолько мало, что float превращает его в 0 (1e-400)."""


class _DuplicateKey(ValueError):
    def __init__(self, key):
        super().__init__(key)
        self.key = key


def _parse_constant(name):
    raise _NonFinite(name)


def _parse_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise _NonFinite(text)
    if value == 0 and any(ch in "123456789" for ch in text.lower().partition("e")[0]):
        raise _Underflow(text)
    return value


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise _DuplicateKey(key)
        obj[key] = value
    return obj


def _has_lone_surrogate(text):
    """Escape \\ud800 без пары даёт строку, которую нельзя закодировать в UTF-8 (и вернуть в ответе)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def structure_problem(value, max_depth):
    """Итеративный обход разобранного JSON → None, «too_deep» или «lone_surrogate»."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, str):
            if _has_lone_surrogate(item):
                return "lone_surrogate"
        elif isinstance(item, (dict, list)):
            if depth > max_depth:
                return "too_deep"
            if isinstance(item, dict):
                if any(_has_lone_surrogate(key) for key in item):
                    return "lone_surrogate"
                children = item.values()
            else:
                children = item
            stack.extend((child, depth + 1) for child in children if isinstance(child, (str, dict, list)))
    return None


def parse_json_bytes(raw):
    """Байты тела → объект JSON. Любая проблема разбора — ApiError 400 с понятным сообщением."""
    def bad(code, message, hint):
        return ApiError(400, [make_error(code, "$", message, hint)])
    if not raw or not raw.strip():
        raise bad("request.empty_body", "Тело запроса пустое.", "Передайте JSON-объект, например {\"process\": {…}}.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise bad("request.encoding", "Тело запроса не в кодировке UTF-8.", "Сохраните файл в UTF-8.") from None
    try:
        return_value = json.loads(text, parse_constant=_parse_constant, parse_float=_parse_float,
                                  object_pairs_hook=_pairs)
    except _NonFinite as exc:
        raise bad("request.non_finite", f"JSON содержит недопустимое число {short(str(exc), 30)}: NaN и Infinity не поддерживаются.",
                  "Замените значение обычным конечным числом.") from None
    except _Underflow as exc:
        raise bad("limits.number_too_small", f"JSON содержит число {short(str(exc), 30)}: оно слишком мало и "
                  "при чтении превратилось бы в 0.", "Укажите 0 или число не меньше 0.000000001.") from None
    except _DuplicateKey as exc:
        raise bad("request.duplicate_key", f"В JSON-объекте ключ «{short(exc.key, 40)}» встречается дважды — неясно, какое значение использовать.",
                  "Оставьте один экземпляр ключа.") from None
    except RecursionError:
        raise bad("request.too_deep", "JSON слишком глубоко вложен.",
                  f"Допускается не более {LIMITS['max_json_depth']} уровней вложенности.") from None
    except json.JSONDecodeError as exc:
        raise bad("request.invalid_json", f"Не удалось прочитать JSON: строка {exc.lineno}, позиция {exc.colno} — {_json_reason(exc.msg)}.",
                  "Проверьте запятые, кавычки и скобки.") from None
    except ValueError as exc:  # например, слишком длинное целое
        raise bad("request.invalid_json", f"Не удалось прочитать JSON: {short(str(exc), 80)}.",
                  "Проверьте числа и структуру JSON.") from None
    problem = structure_problem(return_value, LIMITS["max_json_depth"])
    if problem == "too_deep":
        raise bad("request.too_deep", "JSON слишком глубоко вложен.",
                  f"Допускается не более {LIMITS['max_json_depth']} уровней вложенности.")
    if problem == "lone_surrogate":
        raise bad("request.encoding", "Строка в JSON содержит непарный суррогат Unicode (escape \\ud800–\\udfff без пары).",
                  "Удалите повреждённый символ или сохраните файл в UTF-8 заново.")
    return return_value


def _json_reason(msg):
    table = {
        "Expecting value": "ожидается значение",
        "Expecting property name enclosed in double quotes": "имя поля должно быть в двойных кавычках",
        "Expecting ',' delimiter": "пропущена запятая",
        "Expecting ':' delimiter": "пропущено двоеточие",
        "Unterminated string starting at": "незакрытая строка",
        "Extra data": "лишние данные после конца JSON",
        "Invalid control character at": "управляющий символ внутри строки",
        "Invalid \\escape": "неверная escape-последовательность",
        "Illegal trailing comma before end of object": "лишняя запятая перед }",
        "Illegal trailing comma before end of array": "лишняя запятая перед ]",
    }
    return table.get(msg, msg)


async def read_body(request, required, optional=()):
    """Тело запроса → dict с обязательными и необязательными полями; лишние/отсутствующие поля — 422."""
    raw = await request.body()
    body = parse_json_bytes(raw)
    if not isinstance(body, dict):
        raise ApiError(422, [make_error("request.not_object", "$",
                                        "Тело запроса должно быть JSON-объектом, а не " +
                                        ("массивом." if isinstance(body, list) else "отдельным значением."),
                                        "Пример: {\"process\": {…}}.")])
    errors = []
    allowed = set(required) | set(optional)
    for key in sorted(body):
        if key not in allowed:
            errors.append(make_error("request.unknown_field", key, f"Запрос: лишнее поле «{short(key, 40)}».",
                                     "Допустимые поля: " + ", ".join(list(required) + list(optional)) + "."))
    for key in required:
        if key not in body:
            errors.append(make_error("request.missing_field", key, f"Запрос: отсутствует обязательное поле «{key}».",
                                     "Допустимые поля: " + ", ".join(list(required) + list(optional)) + "."))
    if errors:
        raise ApiError(422, errors)
    return body


def _check_process(process):
    if process is None:
        raise ApiError(422, [make_error("request.missing_process", "$", "Процесс не передан (process = null).",
                                        "Передайте объект процесса по process.schema.json.")])
    errors, warnings = validate_process(process)
    if errors:
        raise ApiError(422, errors)
    return warnings


# ------------------------------------------------------------------ справочники

def _load_samples():
    """Примеры процессов из data/processes и подходящие к ним сценарии — белый список для /samples."""
    samples, scenarios = {}, {}
    for path in sorted((DATA_DIR / "processes").glob("*.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))
        if not validate_process(obj)[0]:
            samples[path.stem] = obj
    for path in sorted(DATA_DIR.glob("scenario_*_to_be.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))
        pid = obj.get("process_id")
        for sid, proc in samples.items():
            if proc["process_id"] == pid and not validate_scenario(proc, obj)[0]:
                scenarios.setdefault(sid, obj)
    return samples, scenarios


SAMPLES, SAMPLE_SCENARIOS = _load_samples()


def _meta():
    return {
        "ok": True,
        "version": __version__,
        "engine": dict(ENGINE),
        "technologies": deepcopy(TECHNOLOGIES),
        "action_types": deepcopy(ACTION_TYPES),
        "policies": deepcopy(POLICIES),
        "settings": deepcopy(SETTINGS),
        "default_settings": dict(DEFAULT_SETTINGS),
        "signals": deepcopy(SIGNALS),
        "rules": {
            "automated_roles": list(AUTOMATED_ROLES),
            "automated_if_processing_below_min": TINY_PROCESSING_MIN,
            "automated_rule": (
                "Этап считается уже автоматизированным, если в роли (без учёта регистра, ё/е, кавычек и вида тире) "
                "есть слово из automated_roles отдельным словом в любой позиции («Сервис (скоринг)», «Сервис скоринга», "
                "«Скоринговый сервис», «CRM-система», «Чат-бот»; прилагательные и косвенные падежи — «Системный…», "
                "«…сервиса» — не считаются) и нет слова, начинающегося с основы из human_role_words («Service desk», "
                "«Сервис-деск», «Сервис-менеджер», «Сервис доставки», «Система безопасности» — люди; при нескольких "
                "исполнителях через «/», «+», «,», «и» машиной должен быть каждый; сомнительное — человек); либо если "
                f"активное время меньше {TINY_PROCESSING_MIN} мин и месячные трудозатраты этапа ниже порога "
                "high_monthly_hours."),
            "human_role_words": list(HUMAN_ROLE_WORDS),
            "human_role_examples": list(HUMAN_ROLE_EXAMPLES),
            "routine_action_types": list(ROUTINE_ACTIONS),
            "description_keywords": {k: list(v) for k, v in KEYWORDS.items()},
            "description_keyword_exclusions": list(KEYWORD_EXCLUSIONS),
            "keyword_groups_by_technology": {k: list(v) for k, v in CUE_GROUPS_BY_TECHNOLOGY.items()},
            "default_processing_factors": [
                {"action_type": a, "technology": t, "factor": f, "basis": FACTOR_BASIS[(a, t)]}
                for (a, t), f in DEFAULT_PROCESSING_FACTORS.items()],
            "processing_factor_note": FACTOR_NOTE,
            "small_effect_hours_multiplier": SMALL_EFFECT_HOURS_MULTIPLIER,
            "waiting_factor": WAITING_FACTOR,
            # Прежние ключи сохранены для совместимости интерфейса: значения теперь одинаковые.
            "waiting_factor_automated": WAITING_FACTOR,
            "waiting_factor_manual": WAITING_FACTOR_MANUAL,
            "waiting_factor_basis": {"automated": WAITING_BASIS_MANUAL, "manual": WAITING_BASIS_MANUAL,
                                     "service": WAITING_BASIS_SERVICE},
            "waiting_factor_rule": (
                f"Множитель ожидания {WAITING_FACTOR} предлагается только при сигнале waiting_bottleneck, отдельным "
                "организационным допущением с перечнем мер (регламент срока взятия в работу, очередь по приоритету, "
                "окна согласования и т.п.) — одинаковый для любого вида рекомендации. "
                f"{WAITING_NOT_FROM_TECHNOLOGY} (правило P15)."),
            "implementation_program": dict(PROGRAM_RULES),
            "implementation_program_rule": (
                "Если одна технология предложена для ≥ min_steps_same_technology этапов, или для ≥ "
                "min_share_same_technology_pct% этапов (при ≥ min_steps_for_share_rule этапах), или для ≥ "
                "min_adjacent_same_technology соседних этапов подряд — анализ добавляет наблюдение: это одна программа "
                "внедрения, эффект суммируется как гипотеза, начинать с start_with_top_n этапов с наибольшим вкладом "
                "(поле implementation_priority)."),
        },
        "formulas": deepcopy(FORMULAS),
        "calculation_notes": list(CALCULATION_NOTES),
        "limits": dict(LIMITS),
        "ai_limits": llm.limits_info(),
        "csv_columns": list(COLUMNS),
    }


META = _meta()

_PROCESS_BODY = {"type": "object", "description": "Процесс по data/process.schema.json"}
_SCENARIO_BODY = {"type": ["object", "null"], "description": "Сценарий по data/to_be.schema.json или null"}


def _body_doc(properties, required):
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}}}}


# ------------------------------------------------------------------ маршруты

@router.get("/health")
def health():
    return {"ok": True, "version": __version__}


@router.get("/meta")
def meta():
    return deepcopy(META)


@router.get("/samples")
def samples():
    return {"ok": True, "samples": [
        {"id": sid, "name": p["name"], "description": p.get("description"), "steps_count": len(p["steps"]),
         "has_scenario": sid in SAMPLE_SCENARIOS} for sid, p in SAMPLES.items()]}


def _unknown_sample(sid):
    return ApiError(404, [make_error("samples.not_found", "id",
                                     f"Пример «{short(sid, 40)}» не найден.",
                                     "Доступные примеры: " + ", ".join(SAMPLES) + ".")])


@router.get("/samples/{sample_id}")
def sample(sample_id: str):
    if sample_id not in SAMPLES:
        raise _unknown_sample(sample_id)
    return deepcopy(SAMPLES[sample_id])


@router.get("/samples/{sample_id}/scenario")
def sample_scenario(sample_id: str):
    if sample_id not in SAMPLES:
        raise _unknown_sample(sample_id)
    if sample_id not in SAMPLE_SCENARIOS:
        raise ApiError(404, [make_error("samples.no_scenario", "id",
                                        f"Для примера {sample_id} готовый сценарий To-Be не опубликован.",
                                        "Используйте suggested_scenario из POST /api/v1/analyze или задайте параметры вручную.")])
    return deepcopy(SAMPLE_SCENARIOS[sample_id])


@router.post("/process/validate", openapi_extra=_body_doc({"process": _PROCESS_BODY}, ["process"]))
async def process_validate(request: Request):
    body = await read_body(request, ("process",))
    warnings = _check_process(body["process"])
    process = deepcopy(body["process"])
    return {"ok": True, "process": process, "graph": build_graph(process), "summary": summarize(process),
            "warnings": warnings}


@router.post("/analyze", openapi_extra=_body_doc(
        {"process": _PROCESS_BODY, "settings": {"type": ["object", "null"], "description": "Пороги анализа"}}, ["process"]))
async def analyze(request: Request):
    body = await read_body(request, ("process",), ("settings",))
    process = body["process"]
    errors = []
    proc_errors, warnings = (validate_process(process) if process is not None else
                             ([make_error("request.missing_process", "$", "Процесс не передан (process = null).", None)], []))
    errors += proc_errors
    settings_errors, applied = validate_settings(body.get("settings"))
    errors += settings_errors
    if errors:
        raise ApiError(422, errors)
    result = analysis.analyze(deepcopy(process), applied)
    return {"ok": True, **result, "warnings": warnings}


def _validate_pair(body):
    """Проверка процесса и (необязательного) сценария вместе: все ошибки обоих сразу."""
    process, scenario = body["process"], body.get("scenario")
    if process is None:
        raise ApiError(422, [make_error("request.missing_process", "$", "Процесс не передан (process = null).",
                                        "Передайте объект процесса.")])
    p_errors, p_warnings = validate_process(process)
    s_errors, s_warnings = ([], []) if scenario is None else validate_scenario(process, scenario, not p_errors)
    if p_errors or s_errors:
        raise ApiError(422, p_errors + s_errors)
    return process, scenario, p_warnings + s_warnings


@router.post("/scenario/validate", openapi_extra=_body_doc(
        {"process": _PROCESS_BODY, "scenario": _SCENARIO_BODY}, ["process", "scenario"]))
async def scenario_validate(request: Request):
    body = await read_body(request, ("process", "scenario"))
    process, scenario, warnings = _validate_pair(body)
    if scenario is None:
        return {"ok": True, "scenario": None, "warnings": warnings,
                "summary": {"overrides_count": 0, "changed_steps": [],
                            "steps_without_override": [s["step_id"] for s in process["steps"]],
                            "note": "Сценарий не задан: To-Be совпадает с As-Is."}}
    result = calc.compute(process, scenario)
    overridden = {o["step_id"] for o in scenario["step_overrides"]}
    return {"ok": True, "scenario": deepcopy(scenario), "warnings": warnings,
            "summary": {"overrides_count": len(scenario["step_overrides"]),
                        "changed_steps": [s["step_id"] for s in result["steps"] if s["changed"]],
                        "steps_without_override": [s["step_id"] for s in process["steps"] if s["step_id"] not in overridden]}}


@router.post("/calculate", openapi_extra=_body_doc(
        {"process": _PROCESS_BODY, "scenario": _SCENARIO_BODY}, ["process"]))
async def calculate(request: Request):
    body = await read_body(request, ("process",), ("scenario",))
    process, scenario, warnings = _validate_pair(body)
    result = calc.compute(process, scenario)
    return {"ok": True, **result, "warnings": warnings}


@router.post("/import/csv", openapi_extra=_body_doc(
        {"csv": {"type": "string"}, "process": {"type": "object",
                                                "description": "process_id, name, monthly_volume, hourly_cost_rub"}},
        ["csv", "process"]))
async def import_csv(request: Request):
    body = await read_body(request, ("csv", "process"))
    process, errors, info = parse_csv(body["csv"], body["process"])
    if errors:
        raise ApiError(422, errors)
    line_numbers = info.pop("line_numbers", [])
    p_errors, warnings = validate_process(process)
    if p_errors:
        raise ApiError(422, annotate_rows(p_errors, line_numbers))
    return {"ok": True, "process": process, "graph": build_graph(process), "summary": summarize(process),
            "warnings": warnings, "import": info}
