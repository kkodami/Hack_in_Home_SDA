"""Маршруты необязательного слоя генеративной модели (без префикса — подключается в api.py).

GET  /ai/status            — доступна ли модель, режим, раскрытие для интерфейса.
POST /ai/text-to-process   — свободный текст → черновик процесса + штатная валидация + unresolved.
POST /ai/explain           — пересказ уже посчитанных движком фактов, проверка чисел ответа.

Модель ничего не считает и не принимает решений; без LLM_API_KEY работает резервный режим без сети.
"""
import math

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from . import llm
from .v1 import ApiError, read_body, _body_doc
from .validation import make_error, short, validate_process

router = APIRouter(tags=["ai"])

_DEFAULT_KEYS = ("process_id", "name", "monthly_volume", "hourly_cost_rub")


def _bad(code, path, message, hint=None):
    return make_error(code, path, message, hint)


def _check_text(value, field, max_len, required):
    if value is None and not required:
        return None, []
    if not isinstance(value, str):
        return None, [_bad("ai.type", field, f"Поле «{field}» должно быть строкой.", "Передайте текст.")]
    if required and not value.strip():
        return None, [_bad("ai.empty_text", field, f"Поле «{field}» пустое.",
                           "Опишите этапы процесса: «Название — роль, 8 мин работа, 12 мин ожидание».")]
    if len(value) > max_len:
        return None, [_bad("ai.text_too_long", field, f"Поле «{field}»: {len(value)} символов, допускается не более {max_len}.",
                           "Сократите текст.")]
    return value, []


def _check_defaults(defaults):
    if defaults is None:
        return {}, []
    if not isinstance(defaults, dict):
        return {}, [_bad("ai.defaults_type", "defaults", "defaults должно быть объектом.",
                         "Пример: {\"process_id\": \"P100\", \"monthly_volume\": 500}.")]
    errors, out = [], {}
    for key in sorted(defaults):
        value = defaults[key]
        path = f"defaults.{short(key, 40)}"
        if key not in _DEFAULT_KEYS:
            errors.append(_bad("ai.defaults_unknown", path, f"defaults: лишнее поле «{short(key, 40)}».",
                               "Допустимые: " + ", ".join(_DEFAULT_KEYS) + "."))
        elif value is None:
            continue
        elif key in ("process_id", "name"):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                errors.append(_bad("ai.defaults_value", path, f"defaults.{key}: ожидается непустая строка до 200 символов."))
            else:
                out[key] = value.strip()
        elif key == "monthly_volume":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1_000_000_000:
                errors.append(_bad("ai.defaults_value", path, "defaults.monthly_volume: ожидается целое число от 1."))
            else:
                out[key] = value
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or \
                    (isinstance(value, float) and not math.isfinite(value)) or not 0 <= value <= 1_000_000_000:
                errors.append(_bad("ai.defaults_value", path, "defaults.hourly_cost_rub: ожидается число ≥ 0."))
            else:
                out[key] = value
    return out, errors


@router.get("/ai/status")
def ai_status():
    return llm.status()


@router.post("/ai/text-to-process", openapi_extra=_body_doc(
        {"text": {"type": "string", "maxLength": llm.MAX_TEXT_CHARS},
         "defaults": {"type": ["object", "null"],
                      "description": "Необязательно: process_id, name, monthly_volume, hourly_cost_rub"}}, ["text"]))
async def ai_text_to_process(request: Request):
    body = await read_body(request, ("text",), ("defaults",))
    text, errors = _check_text(body["text"], "text", llm.MAX_TEXT_CHARS, True)
    defaults, d_errors = _check_defaults(body.get("defaults"))
    errors += d_errors
    if errors:
        raise ApiError(422, errors)
    return await run_in_threadpool(llm.text_to_process, text, defaults)


@router.post("/ai/explain", openapi_extra=_body_doc(
        {"process": {"type": "object", "description": "Процесс по data/process.schema.json"},
         "analysis": {"type": ["object", "null"], "description": "Ответ /analyze или null — тогда анализ считается здесь"},
         "question": {"type": ["string", "null"], "maxLength": llm.MAX_QUESTION_CHARS},
         "step_id": {"type": ["string", "null"]}}, ["process"]))
async def ai_explain(request: Request):
    body = await read_body(request, ("process",), ("analysis", "question", "step_id"))
    process = body["process"]
    errors = []
    if process is None:
        errors.append(_bad("request.missing_process", "$", "Процесс не передан (process = null).",
                           "Передайте объект процесса."))
    else:
        errors += validate_process(process)[0]
    question, q_errors = _check_text(body.get("question"), "question", llm.MAX_QUESTION_CHARS, False)
    errors += q_errors
    analysis = body.get("analysis")
    if analysis is not None and not isinstance(analysis, dict):
        errors.append(_bad("ai.analysis_type", "analysis", "analysis должно быть объектом (ответ /analyze) или null."))
    step_id = body.get("step_id")
    if step_id is not None:
        if not isinstance(step_id, str):
            errors.append(_bad("ai.type", "step_id", "step_id должен быть строкой."))
        elif not errors and step_id not in {s["step_id"] for s in process["steps"]}:
            errors.append(_bad("ai.unknown_step", "step_id", f"Этапа «{short(step_id, 40)}» нет в процессе.",
                               "Укажите step_id из процесса или не передавайте поле."))
    if errors:
        raise ApiError(422, errors)
    return await run_in_threadpool(llm.explain, process, analysis, question, step_id)
