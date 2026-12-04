"""Дополнительная модель «Перестройка графа»: операции, запреты политик, KPI, детерминизм, предложения."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from architect.routes_restructure import router
from architect.validation import validate_process

ROOT = Path(__file__).resolve().parents[1]
TOL = 0.01


def _app():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app)


CLIENT = _app()


def proc(pid="P001"):
    return json.loads((ROOT / "data" / "processes" / f"{pid}.json").read_text(encoding="utf-8"))


def v04():
    return json.loads((ROOT / "examples" / "valid" / "V04.json").read_text(encoding="utf-8"))


def post(body, url="/api/v1/restructure"):
    return CLIENT.post(url, json=body)


def run(process, operations, **extra):
    return post({"process": process, "operations": operations, **extra})


def ok(process, operations, **extra):
    r = run(process, operations, **extra)
    assert r.status_code == 200, r.json()
    data = r.json()
    assert data["ok"] is True
    return data


def fail(process, operations, **extra):
    r = run(process, operations, **extra)
    assert r.status_code == 422, r.json()
    data = r.json()
    assert data["ok"] is False
    for e in data["errors"]:
        assert set(e) == {"code", "path", "message", "hint"}
    return data["errors"]


def codes(errors):
    return [e["code"] for e in errors]


def ids(data):
    return [s["step_id"] for s in data["process"]["steps"]]


def assert_linear(process):
    steps = process["steps"]
    for k, s in enumerate(steps):
        assert s["next_steps"] == ([steps[k + 1]["step_id"]] if k + 1 < len(steps) else [])
    assert validate_process(process)[0] == []


def remove(sid, why="Этап дублирует работу соседнего"):
    return {"op": "remove", "step_id": sid, "justification": why}


def merge(step_ids, new_id="m1", **new_step):
    ns = {"step_id": new_id, "name": "Объединённый этап", "role": "Специалист", "action_type": "rule_check"}
    ns.update(new_step)
    extra = {}
    if "time_assumption" in ns:
        extra["time_assumption"] = ns.pop("time_assumption")
    return {"op": "merge", "step_ids": step_ids, "new_step": ns, "justification": "Одна передача вместо двух", **extra}


def control_step(sid="c1", policy="human_review"):
    return {"step_id": sid, "name": "Контрольная точка", "role": "Контролёр", "action_type": "rule_check",
            "processing_min": 3, "waiting_min": 2, "automation_policy": policy}


# ------------------------------------------------------------------ операции и перешивка связей

def test_remove_rewires_and_recalculates():
    data = ok(proc(), [remove("s6", "Уведомление уходит автоматически из системы")])
    assert ids(data) == ["s1", "s2", "s3", "s4", "s5"]
    assert_linear(data["process"])
    assert data["process"]["steps"][-1]["next_steps"] == []
    assert data["original"]["active_minutes"] == 68
    assert data["restructured"]["active_minutes"] == 63
    assert data["restructured"]["waiting_minutes"] == 240
    assert abs(data["delta"]["monthly_labor_hours_saved"] - 1000 * 5 / 60) < TOL
    assert data["delta"]["gross_labor_saving_rub_per_month"] == pytest.approx(100000, abs=TOL)
    removed = [s for s in data["diff"]["steps"] if s["status"] == "removed"]
    assert removed == [{"step_id": "s6", "status": "removed", "original_index": 5}]
    assert data["diff"]["removed_count"] == 1
    assert data["applied"][0]["op"] == "remove" and data["applied"][0]["index"] == 0
    assert data["applied"][0]["justification"].startswith("Уведомление")
    assert data["label"].startswith("Вариант с изменённой структурой")
    assert {e["target"] for e in data["graph"]["edges"]} == {"s2", "s3", "s4", "s5"}


def test_remove_middle_rewires_neighbours():
    data = ok(proc(), [remove("s3")])
    steps = {s["step_id"]: s for s in data["process"]["steps"]}
    assert steps["s2"]["next_steps"] == ["s4"]
    assert_linear(data["process"])


def test_merge_sums_times_and_has_no_error_rate():
    data = ok(proc("P002"), [merge(["s1", "s2"], "s12")])
    merged = data["process"]["steps"][0]
    assert merged["step_id"] == "s12"
    assert merged["processing_min"] == 80 and merged["waiting_min"] == 45
    assert "error_rate" not in merged
    assert merged["automation_policy"] == "allow"
    assert merged["next_steps"] == ["s3"]
    assert_linear(data["process"])
    assert data["delta"]["active_saved_per_case_min"] == 0
    assert data["delta"]["waiting_saved_per_case_min"] == 0
    statuses = {(s["step_id"], s["status"]) for s in data["diff"]["steps"]}
    assert ("s12", "merged_result") in statuses
    assert ("s1", "merged_into") in statuses and ("s2", "merged_into") in statuses
    res = next(s for s in data["diff"]["steps"] if s["status"] == "merged_result")
    assert res["from"] == ["s1", "s2"]
    assert all(s["into"] == "s12" for s in data["diff"]["steps"] if s["status"] == "merged_into")
    assert data["diff"]["merged_count"] == 1
    assert any(a["code"] == "restructure.merge_time_summed" for a in data["assumptions"])
    assert any(w["code"] == "restructure.merge_no_error_rate" for w in data["warnings"])


def test_merge_order_of_ids_does_not_matter_and_error_rate_explicit():
    data = ok(proc("P002"), [merge(["s2", "s1"], "s12", error_rate=0.02)])
    assert data["process"]["steps"][0]["error_rate"] == 0.02
    assert data["diff"]["steps"][0]["from"] == ["s1", "s2"]


def test_merge_reduced_time_requires_assumption():
    errs = fail(proc("P002"), [merge(["s1", "s2"], "s12", processing_min=60)])
    assert codes(errs) == ["restructure.missing_assumption"]
    assert errs[0]["path"] == "operations[0].time_assumption"
    data = ok(proc("P002"), [merge(["s1", "s2"], "s12", processing_min=60, waiting_min=30,
                                   time_assumption="Одна выгрузка вместо двух сессий")])
    assert data["process"]["steps"][0]["processing_min"] == 60
    assert data["delta"]["active_saved_per_case_min"] == 20
    assert data["delta"]["waiting_saved_per_case_min"] == 15
    assert sum(a["code"] == "restructure.merge_time_reduced" for a in data["assumptions"]) == 2


def test_merge_increased_time_warns():
    data = ok(proc("P002"), [merge(["s1", "s2"], "s12", processing_min=90)])
    assert any(w["code"] == "restructure.merge_time_increased" for w in data["warnings"])


def test_add_at_start_and_after_step():
    data = ok(proc(), [{"op": "add", "after_step_id": None, "step": control_step("c0", "allow"),
                        "justification": "Предварительная проверка входа"},
                       {"op": "add", "after_step_id": "s3", "step": control_step("c1"),
                        "justification": "Контрольная точка перед экспертизой"}])
    assert ids(data) == ["c0", "s1", "s2", "s3", "c1", "s4", "s5", "s6"]
    assert_linear(data["process"])
    assert data["restructured"]["active_minutes"] == 74
    assert data["delta"]["active_saved_per_case_min"] == -6
    assert data["diff"]["added_count"] == 2
    added = [s for s in data["diff"]["steps"] if s["status"] == "added"]
    assert [(s["step_id"], s["new_index"]) for s in added] == [("c0", 0), ("c1", 4)]
    kept = next(s for s in data["diff"]["steps"] if s["step_id"] == "s4")
    assert kept["status"] == "kept" and kept["original_index"] == 3 and kept["new_index"] == 5


def test_move_changes_order():
    data = ok(proc(), [{"op": "move", "step_id": "s6", "after_step_id": "s3", "justification": "Уведомить раньше"}])
    assert ids(data) == ["s1", "s2", "s3", "s6", "s4", "s5"]
    assert_linear(data["process"])
    moved = next(s for s in data["diff"]["steps"] if s["step_id"] == "s6")
    assert moved["status"] == "moved" and moved["original_index"] == 5 and moved["new_index"] == 3
    assert data["delta"]["cycle_saved_per_case_min"] == 0
    data = ok(proc(), [{"op": "move", "step_id": "s3", "after_step_id": None, "justification": "Сверка первой"}])
    assert ids(data)[0] == "s3"


def test_move_noop_and_control_moved_warnings():
    data = ok(proc(), [{"op": "move", "step_id": "s2", "after_step_id": "s1", "justification": "x"}])
    assert any(w["code"] == "restructure.move_noop" for w in data["warnings"])
    data = ok(proc(), [{"op": "move", "step_id": "s4", "after_step_id": "s5", "justification": "x"}])
    assert any(w["code"] == "restructure.control_moved" for w in data["warnings"])


def test_update_renames_and_keeps_policy_and_times():
    data = ok(proc(), [{"op": "update", "step_id": "s3", "fields": {"name": "Автосверка реквизитов", "role": "Сервис"},
                        "justification": "Сверку выполняет интеграция"}])
    s3 = data["process"]["steps"][2]
    assert s3["name"] == "Автосверка реквизитов" and s3["role"] == "Сервис"
    assert s3["automation_policy"] == "allow" and s3["processing_min"] == 12
    entry = next(s for s in data["diff"]["steps"] if s["step_id"] == "s3")
    assert entry["status"] == "updated" and entry["updated_fields"] == ["name", "role"]
    assert "Автосверка" in data["applied"][0]["summary"]


@pytest.mark.parametrize("field,value", [("automation_policy", "allow"), ("processing_min", 1),
                                         ("waiting_min", 0), ("step_id", "zz")])
def test_update_forbidden_fields(field, value):
    errs = fail(proc(), [{"op": "update", "step_id": "s4", "fields": {field: value}, "justification": "x"}])
    assert codes(errs) == ["restructure.update_forbidden_field"]
    assert errs[0]["path"] == f"operations[0].fields.{field}"


def test_update_invalid_action_type():
    errs = fail(proc(), [{"op": "update", "step_id": "s1", "fields": {"action_type": "magic"}, "justification": "x"}])
    assert errs and errs[0]["path"].startswith("operations[0].fields")


# ------------------------------------------------------------------ запреты политик

def test_p001_remove_manual_only_forbidden():
    errs = fail(proc(), [remove("s4")])
    assert codes(errs) == ["restructure.manual_only_remove"]
    assert errs[0]["path"] == "operations[0].step_id"
    assert "Экспертная оценка рисков" in errs[0]["message"]


def test_p001_merge_non_adjacent_forbidden():
    errs = fail(proc(), [merge(["s1", "s3"])])
    assert codes(errs) == ["restructure.merge_not_adjacent"]
    assert "s2" in errs[0]["message"]


def test_merge_manual_only_with_other_policy_forbidden():
    errs = fail(proc(), [merge(["s3", "s4"])])
    assert "restructure.manual_only_merge" in codes(errs)
    errs = fail(proc(), [merge(["s5", "s6"])])
    assert "restructure.manual_only_merge" in codes(errs)


def test_merge_manual_only_pair_stays_manual_only():
    data = ok(proc(), [merge(["s4", "s5"], "s45", action_type="approval", role="Руководитель")])
    s45 = data["process"]["steps"][3]
    assert s45["automation_policy"] == "manual_only"
    assert s45["processing_min"] == 25 and s45["waiting_min"] == 180


def test_merge_manual_only_cannot_reduce_processing_even_with_assumption():
    errs = fail(proc(), [merge(["s4", "s5"], "s45", processing_min=20, time_assumption="быстрее")])
    assert codes(errs) == ["restructure.manual_only_processing_reduced"]
    data = ok(proc(), [merge(["s4", "s5"], "s45", waiting_min=150, time_assumption="Одна очередь вместо двух")])
    assert data["process"]["steps"][3]["waiting_min"] == 150


def test_merge_takes_strictest_policy_and_forbids_weakening():
    data = ok(proc(), [merge(["s2", "s3"], "s23")])
    assert data["process"]["steps"][1]["automation_policy"] == "human_review"
    assert any(w["code"] == "restructure.merge_review_extended" for w in data["warnings"])
    errs = fail(proc(), [merge(["s2", "s3"], "s23", automation_policy="allow")])
    assert codes(errs) == ["restructure.policy_weakened"]
    assert errs[0]["path"] == "operations[0].new_step.automation_policy"
    data = ok(proc(), [merge(["s2", "s3"], "s23", automation_policy="manual_only")])
    assert data["process"]["steps"][1]["automation_policy"] == "manual_only"


def test_remove_human_review_is_forbidden_like_manual_only():
    """Проверку человеком нельзя убрать перестройкой и показать её время как экономию."""
    errs = fail(proc(), [remove("s2", "   ")])
    assert codes(errs) == ["restructure.missing_justification"]
    errs = fail(proc(), [remove("s2", "Комплект проверяется на входе системой")])
    assert codes(errs) == ["restructure.human_review_remove"]
    assert "проверку человеком нельзя убрать" in errs[0]["message"]
    assert errs[0]["path"] == "operations[0].step_id"


def _update(sid, **fields):
    return {"op": "update", "step_id": sid, "fields": fields, "justification": "Смена исполнителя"}


@pytest.mark.parametrize("sid,role", [("s2", "Сервис"), ("s4", "Сервис (скоринг)"), ("s5", "Чат-бот"),
                                      ("s4", "Робот"), ("s2", "API")])
def test_update_cannot_hand_protected_step_to_machine(sid, role):
    errs = fail(proc(), [_update(sid, role=role)])
    assert codes(errs) == ["restructure.protected_role_to_machine"]
    assert errs[0]["path"] == "operations[0].fields.role"


@pytest.mark.parametrize("role", ["Service desk", "Сервис-менеджер", "Системный администратор", "Эксперт"])
def test_update_protected_step_to_human_role_allowed(role):
    data = ok(proc(), [_update("s4", role=role)])
    step = next(s for s in data["process"]["steps"] if s["step_id"] == "s4")
    assert step["role"] == role and step["automation_policy"] == "manual_only"


def test_update_allow_step_to_machine_role_allowed_and_policy_untouchable():
    data = ok(proc(), [_update("s1", role="Сервис")])
    assert data["process"]["steps"][0]["role"] == "Сервис"
    errs = fail(proc(), [_update("s4", automation_policy="allow")])
    assert codes(errs) == ["restructure.update_forbidden_field"]


def test_merge_keeps_strictest_policy_and_protected_role():
    data = ok(proc(), [merge(["s2", "s3"])])
    merged = next(s for s in data["process"]["steps"] if s["step_id"] == "m1")
    assert merged["automation_policy"] == "human_review"
    errs = fail(proc(), [merge(["s2", "s3"], automation_policy="allow")])
    assert "restructure.policy_weakened" in codes(errs)
    errs = fail(proc(), [merge(["s2", "s3"], role="Сервис")])
    assert "restructure.protected_role_to_machine" in codes(errs)
    errs = fail(proc(), [merge(["s4", "s5"], role="Робот", action_type="approval")])
    assert "restructure.protected_role_to_machine" in codes(errs)


@pytest.mark.parametrize("op", [
    {"op": "remove", "step_id": "s6"},
    {"op": "move", "step_id": "s6", "after_step_id": None, "justification": ""},
    {"op": "update", "step_id": "s6", "fields": {"name": "x"}, "justification": 5},
])
def test_every_operation_requires_justification(op):
    errs = fail(proc(), [op])
    assert set(codes(errs)) & {"restructure.missing_field", "restructure.missing_justification"}
    assert all(e["path"].startswith("operations[0]") for e in errs)


# ------------------------------------------------------------------ ошибки ссылок и лимитов

def test_unknown_step_has_operation_index_in_path():
    errs = fail(proc(), [remove("s6"), remove("s5", "x"), remove("s99")])
    assert codes(errs) == ["restructure.manual_only_remove"]  # s5 manual_only — останов на операции №2
    errs = fail(proc(), [remove("s6"), remove("s3"), remove("s99")])
    assert codes(errs) == ["restructure.unknown_step"] and errs[0]["path"] == "operations[2].step_id"


def test_reference_to_removed_step_is_clear():
    errs = fail(proc(), [remove("s6"), {"op": "move", "step_id": "s6", "after_step_id": None, "justification": "x"}])
    assert codes(errs) == ["restructure.unknown_step"]
    assert errs[0]["path"] == "operations[1].step_id"
    assert "предыдущей операцией" in errs[0]["hint"]


def test_duplicate_and_reused_ids():
    errs = fail(proc(), [{"op": "add", "after_step_id": "s1", "step": control_step("s2"), "justification": "x"}])
    assert codes(errs) == ["restructure.duplicate_step_id"]
    errs = fail(proc(), [remove("s6"), {"op": "add", "after_step_id": "s1", "step": control_step("s6"),
                                         "justification": "x"}])
    assert codes(errs) == ["restructure.reused_step_id"] and errs[0]["path"] == "operations[1].step.step_id"
    errs = fail(proc(), [merge(["s1", "s2", "s1"])])
    assert codes(errs) == ["restructure.duplicate_ref"]
    errs = fail(proc(), [merge(["s4", "s5"], "s6")])
    assert codes(errs) == ["restructure.duplicate_step_id"]


def test_add_requires_valid_step_without_next_steps():
    bad = control_step()
    bad["processing_min"] = -1
    errs = fail(proc(), [{"op": "add", "after_step_id": "s1", "step": bad, "justification": "x"}])
    assert errs[0]["path"] == "operations[0].step.processing_min" and errs[0]["code"].startswith("schema.")
    errs = fail(proc(), [{"op": "add", "after_step_id": "s1", "step": dict(control_step(), next_steps=[]),
                          "justification": "x"}])
    assert codes(errs) == ["restructure.next_steps_not_allowed"]
    errs = fail(proc(), [{"op": "add", "after_step_id": "nope", "step": control_step(), "justification": "x"}])
    assert codes(errs) == ["restructure.unknown_step"]


def test_empty_result_forbidden():
    process = proc()
    process["steps"] = [process["steps"][0]]
    process["steps"][0]["next_steps"] = []
    errs = fail(process, [remove("s1")])
    assert codes(errs) == ["restructure.empty_result"] and errs[0]["path"] == "operations[0]"


def test_thirty_steps_then_add_hits_limit():
    process = v04()
    assert len(process["steps"]) == 30
    errs = fail(process, [{"op": "add", "after_step_id": "s1", "step": control_step(), "justification": "x"}])
    assert codes(errs) == ["restructure.too_many_steps"]
    data = ok(process, [remove("s30", "x"), {"op": "add", "after_step_id": "s1", "step": control_step(),
                                              "justification": "x"}])
    assert len(data["process"]["steps"]) == 30


def test_operation_list_limits_and_shape():
    assert codes(fail(proc(), [])) == ["restructure.no_operations"]
    many = [{"op": "move", "step_id": "s1", "after_step_id": None, "justification": "x"}] * 51
    assert codes(fail(proc(), many)) == ["restructure.too_many_operations"]
    errs = fail(proc(), [{"op": "explode", "justification": "x"}, "строка"])
    assert set(codes(errs)) == {"restructure.unknown_op", "restructure.operation_type"}
    errs = fail(proc(), [dict(remove("s6"), extra=1)])
    assert codes(errs) == ["restructure.unknown_field"]


def test_request_shape_errors():
    r = post({"process": proc()})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "request.missing_field"
    r = CLIENT.post("/api/v1/restructure", content=b"{bad", headers={"content-type": "application/json"})
    assert r.status_code == 400
    bad = proc()
    bad["steps"][0]["processing_min"] = -5
    r = run(bad, [remove("s6")])
    assert r.status_code == 422 and r.json()["errors"][0]["path"] == "steps[0].processing_min"


# ------------------------------------------------------------------ контекст, детерминизм, неизменность

def test_comparison_context_applies_to_both_states():
    data = ok(proc(), [remove("s6")], comparison_context={"monthly_volume": 2000, "hourly_cost_rub": 600})
    assert data["context"]["overridden"] is True
    assert data["context"]["original"] == {"monthly_volume": 1000, "hourly_cost_rub": 1200}
    assert abs(data["original"]["monthly_labor_hours"] - 2000 * 68 / 60) < TOL
    assert abs(data["restructured"]["monthly_labor_hours"] - 2000 * 63 / 60) < TOL
    assert data["process"]["monthly_volume"] == 1000
    errs = fail(proc(), [remove("s6")], comparison_context={"monthly_volume": 0, "x": 1})
    assert set(codes(errs)) == {"restructure.context_value", "restructure.context_unknown_field"}


def test_deterministic_and_input_not_mutated():
    process = proc()
    ops = [remove("s6"), merge(["s4", "s5"], "s45", action_type="approval"),
           {"op": "add", "after_step_id": "s1", "step": control_step(), "justification": "x"},
           {"op": "move", "step_id": "s3", "after_step_id": None, "justification": "x"},
           {"op": "update", "step_id": "s1", "fields": {"description": "новое"}, "justification": "x"}]
    body = {"process": process, "operations": ops}
    snapshot = deepcopy(body)
    r1 = post(body)
    r2 = post(body)
    assert r1.status_code == 200
    assert r1.content == r2.content
    assert body == snapshot
    data = r1.json()
    assert ids(data) == ["s3", "s1", "c1", "s2", "s45"]
    assert_linear(data["process"])
    assert [a["index"] for a in data["applied"]] == [0, 1, 2, 3, 4]


def test_module_does_not_mutate_arguments():
    from architect import restructure as rs
    process, ops = proc(), [merge(["s1", "s2"], "m", processing_min=1, time_assumption="x")]
    snap = deepcopy((process, ops))
    rs.restructure(process, ops)
    assert (process, ops) == snap


# ------------------------------------------------------------------ предложения

def suggest(process):
    r = post({"process": process}, "/api/v1/restructure/suggest")
    assert r.status_code == 200, r.json()
    return r.json()


def _check_suggestions(process, data):
    by_id = {s["step_id"]: s for s in process["steps"]}
    for s in data["suggestions"]:
        assert s["kind"] == "merge"
        for sid in s["step_ids"]:
            assert by_id[sid]["automation_policy"] != "manual_only"
        assert s["operation"]["op"] == "merge"
        assert s["effect"]["status"] == "hypothesis"
        assert s["evidence"] and s["caveats"]
        applied = ok(process, [s["operation"]])
        assert applied["delta"]["active_saved_per_case_min"] == 0
        assert applied["delta"]["waiting_saved_per_case_min"] == 0


def test_suggest_p001_none():
    data = suggest(proc("P001"))
    assert data["suggestions"] == []
    assert "Структура не даёт оснований для перестройки" in data["explanation"]


def test_suggest_p002_merge_lookup_and_check():
    process = proc("P002")
    data = suggest(process)
    assert [s["step_ids"] for s in data["suggestions"]] == [["s1", "s2"]]
    s = data["suggestions"][0]
    assert set(s["rules"]) == {"same_role_routine_allow", "consecutive_checks"}
    assert s["operation"]["new_step"]["automation_policy"] == "allow"
    _check_suggestions(process, data)


def test_suggest_p003_none_already_automated():
    data = suggest(proc("P003"))
    assert data["suggestions"] == []
    assert "Структура не даёт оснований для перестройки" in data["explanation"]


def test_suggest_v04():
    process = v04()
    data = suggest(process)
    pairs = [s["step_ids"] for s in data["suggestions"]]
    assert ["s1", "s2"] in pairs and ["s23", "s24"] in pairs
    by_pair = {tuple(s["step_ids"]): s for s in data["suggestions"]}
    assert "merge:s2+s3" in by_pair[("s1", "s2")]["conflicts_with"]
    assert by_pair[("s26", "s27")]["operation"]["new_step"]["automation_policy"] == "human_review"
    _check_suggestions(process, data)
    assert suggest(process) == data


def test_suggest_never_proposes_removal_of_controls():
    process = proc("P001")
    for s in process["steps"]:
        s["role"] = "Специалист"
    data = suggest(process)
    for s in data["suggestions"]:
        assert s["operation"]["op"] != "remove"
        assert all(process["steps"][int(x[1:]) - 1]["automation_policy"] != "manual_only" for x in s["step_ids"])
