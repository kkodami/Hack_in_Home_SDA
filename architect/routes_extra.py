"""Дополнительные маршруты: POST /economics и GET /selfcheck. Роутер без префикса — подключается с /api/v1."""
from copy import deepcopy

from fastapi import APIRouter, Request

from . import economics, selfcheck
from .v1 import ApiError, read_body
from .validation import make_error, validate_process, validate_scenario

router = APIRouter(tags=["extra"])

_ECONOMICS_DOC = {"requestBody": {"required": True, "content": {"application/json": {"schema": {
    "type": "object", "additionalProperties": False, "required": ["process"],
    "properties": {
        "process": {"type": "object", "description": "Процесс по data/process.schema.json"},
        "scenario": {"type": ["object", "null"], "description": "Сценарий по data/to_be.schema.json или null"},
        "costs": {"type": ["object", "null"], "description": "Затраты, введённые пользователем",
                  "properties": {"one_time_rub": {"type": "number", "minimum": 0},
                                 "monthly_rub": {"type": "number", "minimum": 0},
                                 "per_step": {"type": "array", "items": {"type": "object", "properties": {
                                     "step_id": {"type": "string"}, "one_time_rub": {"type": "number", "minimum": 0},
                                     "monthly_rub": {"type": "number", "minimum": 0}}}}}},
        "horizon_months": {"type": "integer", "minimum": 1, "maximum": economics.MAX_HORIZON, "default": 12},
        "realization_levels": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1},
                               "default": list(economics.DEFAULT_LEVELS)},
    }}}}}}


@router.post("/economics", openapi_extra=_ECONOMICS_DOC)
async def economics_route(request: Request):
    body = await read_body(request, ("process",), ("scenario", "costs", "horizon_months", "realization_levels"))
    process, scenario = body["process"], body.get("scenario")
    if process is None:
        raise ApiError(422, [make_error("request.missing_process", "$", "Процесс не передан (process = null).",
                                        "Передайте объект процесса.")])
    p_errors, p_warnings = validate_process(process)
    s_errors, s_warnings = ([], []) if scenario is None else validate_scenario(process, scenario, not p_errors)
    errors = p_errors + s_errors
    errors += economics.validate_costs(body.get("costs"), None if p_errors else process)
    h_errors, horizon = economics.validate_horizon(body.get("horizon_months"))
    l_errors, levels = economics.validate_levels(body.get("realization_levels"))
    errors += h_errors + l_errors
    if errors:
        raise ApiError(422, errors)
    result = economics.compute(deepcopy(process), deepcopy(scenario), body.get("costs"), horizon, levels)
    return {"ok": True, **result, "warnings": p_warnings + s_warnings}


@router.get("/selfcheck")
def selfcheck_route():
    return selfcheck.run()
