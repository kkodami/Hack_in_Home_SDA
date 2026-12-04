"""Маршруты дополнительной модели «Перестройка графа»: POST /restructure и POST /restructure/suggest.

Роутер без префикса — подключается с prefix="/api/v1". Ошибки в едином формате {ok: false, errors: [...]}.
"""
from copy import deepcopy

from fastapi import APIRouter, Request

from . import restructure as rs
from .v1 import ApiError, _check_process, read_body

router = APIRouter(tags=["restructure"])

_PROCESS_BODY = {"type": "object", "description": "Процесс по data/process.schema.json"}
_OPERATION = {"type": "object", "description": "Операция: remove | merge | add | move | update (у каждой justification)"}


def _doc(properties, required):
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}}}}


@router.post("/restructure", openapi_extra=_doc({
    "process": _PROCESS_BODY,
    "operations": {"type": "array", "items": _OPERATION, "maxItems": rs.MAX_OPERATIONS},
    "comparison_context": {"type": ["object", "null"], "description": "monthly_volume, hourly_cost_rub — к обоим состояниям"},
}, ["process", "operations"]))
async def restructure(request: Request):
    try:
        body = await read_body(request, ("process", "operations"), ("comparison_context",))
        _check_process(body["process"])
        try:
            result = rs.restructure(deepcopy(body["process"]), body["operations"], body.get("comparison_context"))
        except rs.RestructureError as exc:
            raise ApiError(422, exc.errors) from None
    except ApiError as exc:
        return exc.response()
    return {"ok": True, **result}


@router.post("/restructure/suggest", openapi_extra=_doc({"process": _PROCESS_BODY}, ["process"]))
async def restructure_suggest(request: Request):
    try:
        body = await read_body(request, ("process",))
        _check_process(body["process"])
    except ApiError as exc:
        return exc.response()
    return {"ok": True, **rs.suggest(deepcopy(body["process"]))}
