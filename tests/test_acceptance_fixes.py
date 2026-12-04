"""Доработки по приёмке: раскрытие /ai/explain, человеческие тексты перестройки, русские названия политик
и технологий, разбор объёма и ставки, все ошибки CSV, /meta = каталог, ошибки схемы + политик сценария."""
import json
import re
from pathlib import Path

import pytest

from architect import catalog, llm, restructure, text_parser
from architect.validation import validate_scenario
from helpers import client, deepcopy, process, scenario
from test_ai import StubClient, make_app

ROOT = Path(__file__).resolve().parents[1]
POLICY_IDS = re.compile(r"\b(allow|human_review|manual_only)\b")
TECH_IDS = re.compile(r"\b(rules_api|rpa|classic_ml|ocr_llm_human_review|llm_assistant|template_automation)\b")


@pytest.fixture
def no_llm(monkeypatch):
    for k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_TIMEOUT_S"):
        monkeypatch.delenv(k, raising=False)


# ------------------------------------------------------------------ 1. раскрытие объяснения

def test_explain_disclosure_fallback_is_about_explanation(no_llm):
    body = make_app().post("/ai/explain", json={"process": process("P001")}).json()
    assert body["mode"] == "fallback_rules"
    d = body["disclosure"]
    assert "Черновик" not in d and "черновик" not in d
    assert "объяснение" in d.lower() and "не добавляет чисел" in d and "не принимает решений" in d


def test_explain_disclosure_llm_is_about_explanation(monkeypatch):
    client_ = StubClient({"answer": "Процесс «Обработка заявки» разобран движком; эффекты — гипотезы."})
    monkeypatch.setattr(llm, "get_client", lambda: (client_, None))
    body = make_app().post("/ai/explain", json={"process": process("P001")}).json()
    assert body["mode"] == "llm"
    d = body["disclosure"]
    assert "Черновик" not in d and "stub-model" in d
    assert "не добавляет чисел" in d and "не принимает решений" in d


def test_draft_disclosure_unchanged(no_llm):
    body = make_app().post("/ai/text-to-process", json={"text": "Ввод заявки — оператор, 5 мин работа"}).json()
    assert body["disclosure"].startswith("Генеративная модель не использовалась")
    assert "черновик" in body["disclosure"].lower()


# ------------------------------------------------------------------ 2–3. тексты для пользователя

def _suggest_process():
    p = process("P001")
    # два соседних рутинных этапа одного исполнителя с политикой allow → предложение объединить
    p["steps"][2]["role"] = p["steps"][0]["role"]
    p["steps"][1]["automation_policy"] = "allow"
    p["steps"][1]["role"] = p["steps"][0]["role"]
    return p


def test_suggest_texts_are_human():
    out = restructure.suggest(_suggest_process())
    assert out["suggestions"]
    for s in out["suggestions"]:
        text = " ".join(s["caveats"] + s["evidence"] + [s["rationale"], s["title"], s["effect"]["note"]])
        for bad in ("operation", "/restructure", "time_assumption", "error_rate", "conflicts_with"):
            assert bad not in text, bad
        assert not POLICY_IDS.search(text), text
        assert any("задайте свою гипотезу по времени объединённого этапа с обоснованием" in c for c in s["caveats"])
    assert "conflicts_with" not in out["explanation"]


def test_suggest_caveat_policy_in_russian():
    p = process("P001")
    p["steps"][2]["action_type"] = "data_lookup"  # s2 (human_review) + s3: две проверки подряд
    p["steps"][1]["action_type"] = "rule_check"
    out = restructure.suggest(p)
    caveats = " ".join(c for s in out["suggestions"] for c in s["caveats"])
    assert "«только с проверкой человеком»" in caveats
    assert not POLICY_IDS.search(caveats)


def test_restructure_summaries_use_russian_policy_names():
    p = process("P001")
    ops = [{"op": "merge", "step_ids": ["s1", "s2"], "justification": "Один исполнитель",
            "new_step": {"step_id": "m1", "name": "Приём и проверка", "role": "Оператор", "action_type": "data_entry"}},
           {"op": "move", "step_id": "s4", "after_step_id": "s5", "justification": "Проверка порядка"}]
    out = restructure.restructure(p, ops)
    texts = [a["summary"] for a in out["applied"]] + [w["message"] for w in out["warnings"]] + \
        [a["message"] for a in out["assumptions"]]
    joined = " ".join(texts)
    assert "«только с проверкой человеком»" in joined and "«только вручную»" in joined
    assert not POLICY_IDS.search(joined), joined
    assert "CALCULATION_RULES" not in joined
    assert "error_rate не задан" not in joined and "Доля ошибок (error_rate) не указана" in joined


def test_explain_fallback_answer_has_no_machine_ids(no_llm):
    app = make_app()
    p = process("P001")
    for extra in ({}, {"step_id": "s2"}, {"step_id": "s4"}, {"question": "Почему для s1 не LLM?"}):
        body = app.post("/ai/explain", json={"process": p, **extra}).json()
        assert not POLICY_IDS.search(body["answer"]), (extra, body["answer"])
        assert not TECH_IDS.search(body["answer"]), (extra, body["answer"])
    body = app.post("/ai/explain", json={"process": p, "step_id": "s4"}).json()
    assert "«только вручную»" in body["answer"]


def test_explain_system_prompt_requires_russian_names(monkeypatch):
    client_ = StubClient({"answer": "Пересказ."})
    monkeypatch.setattr(llm, "get_client", lambda: (client_, None))
    make_app().post("/ai/explain", json={"process": process("P001")})
    system = client_.calls[0][0]["content"]
    for phrase in ("«автоматизация допустима»", "«только с проверкой человеком»", "«только вручную»",
                   "Правила, API и интеграции"):
        assert phrase in system
    facts = json.loads(client_.calls[0][1]["content"].split("\n", 1)[1].split("\n\nВопрос")[0])["facts"]
    names = {f["id"]: f["value"] for f in facts}
    assert names["steps.s4.automation_policy_name"] == "только вручную"
    assert names["steps.s1.action_type_name"] == "Ввод данных"


def test_scenario_policy_messages_in_russian():
    s = scenario()
    s["step_overrides"][3]["technology"] = "rules_api"
    s["step_overrides"][3]["processing_min"] = 5
    s["step_overrides"][1].pop("human_control")
    errors, _ = validate_scenario(process("P001"), s)
    msgs = " ".join(e["message"] for e in errors)
    assert {"policy.manual_only_technology", "policy.manual_only_processing_reduced",
            "policy.human_control_required"} <= {e["code"] for e in errors}
    assert not POLICY_IDS.search(msgs) and not TECH_IDS.search(msgs), msgs
    assert "«Правила, API и интеграции»" in msgs and "«только вручную»" in msgs


# ------------------------------------------------------------------ 4. объём и ставка в тексте

@pytest.mark.parametrize("text, volume, rate, name", [
    ("Процесс: Обработка заявки, 1000 заявок в месяц, ставка 1200 ₽/час", 1000, 1200, "Обработка заявки"),
    ("Процесс: Выдача карт\n800 заявок в месяц\nчас работы стоит 1000 рублей", 800, 1000, "Выдача карт"),
    ("Процесс: Выдача карт\nв месяц 800 заявок, 1000 руб/ч", 800, 1000, "Выдача карт"),
    ("Процесс: Выдача карт; в месяц 800 заявок; 1 200 ₽ в час", 800, 1200, "Выдача карт"),
    ("Процесс: Выдача карт — 1 200 ₽ в час, 800 заявок в месяц", 800, 1200, "Выдача карт"),
    ("Процесс: Выдача карт\nОбъём 800 заявок в месяц, 1000 рублей за час", 800, 1000, "Выдача карт"),
])
def test_volume_and_rate_variants(text, volume, rate, name):
    draft, unresolved, _ = text_parser.parse_text(text + "\nВвод данных — оператор, 5 мин работа, 3 мин ожидание")
    assert draft["monthly_volume"] == volume
    assert draft["hourly_cost_rub"] == rate
    assert draft["name"] == name
    assert len(draft["steps"]) == 1
    paths = {u["path"] for u in unresolved}
    assert not paths & {"monthly_volume", "hourly_cost_rub", "name"}


def test_process_line_with_only_meta_has_no_name():
    draft, unresolved, _ = text_parser.parse_text("Процесс: 1000 заявок в месяц, 900 ₽/час\nВвод — оператор, 5 мин")
    assert draft["monthly_volume"] == 1000 and draft["hourly_cost_rub"] == 900
    assert "name" in {u["path"] for u in unresolved}


def test_step_hours_not_taken_as_rate():
    draft, _, _ = text_parser.parse_text("Проверка — специалист, 1 ч работа, 2 часа ожидание")
    assert "hourly_cost_rub" not in draft
    assert draft["steps"][0]["processing_min"] == 60


# ------------------------------------------------------------------ 5. все ошибки CSV

CSV_META = {"process_id": "CSV1", "name": "Из CSV", "monthly_volume": 100, "hourly_cost_rub": 1000}


def test_csv_reports_all_row_errors():
    text = (ROOT / "examples/csv/steps_broken.csv").read_text(encoding="utf-8")
    r = client().post("/api/v1/import/csv", json={"csv": text, "process": CSV_META})
    assert r.status_code == 422
    errors = r.json()["errors"]
    by_path = {e["path"]: e for e in errors}
    assert by_path["rows[2].processing_min"]["code"] == "csv.not_a_number"
    assert "Строка 4 файла, колонка processing_min" in by_path["rows[2].processing_min"]["message"]
    assert by_path["rows[1].action_type"]["code"] == "schema.enum"
    assert "Строка 3 файла, колонка action_type" in by_path["rows[1].action_type"]["message"]
    assert "approve_it" in by_path["rows[1].action_type"]["message"]


def test_csv_many_errors_capped_at_50():
    rows = [f"s{i},Этап {i},Оператор,bad_type,x{i},5,,allow," for i in range(40)]
    text = "step_id,name,role,action_type,processing_min,waiting_min,error_rate,automation_policy,description\n" + \
        "\n".join(rows)
    errors = client().post("/api/v1/import/csv", json={"csv": text, "process": CSV_META}).json()["errors"]
    assert len(errors) == 50
    assert {e["code"] for e in errors} == {"csv.not_a_number", "schema.enum"}


def test_csv_validation_only_errors_keep_steps_path_and_get_row_numbers():
    text = (ROOT / "examples/csv/steps_broken.csv").read_text(encoding="utf-8").replace("восемь", "8")
    errors = client().post("/api/v1/import/csv", json={"csv": text, "process": CSV_META}).json()["errors"]
    assert [(e["code"], e["path"]) for e in errors] == [("schema.enum", "steps[1].action_type")]
    assert errors[0]["message"].startswith("Строка 3 файла, колонка action_type: ")


# ------------------------------------------------------------------ 6. /meta = каталог

def test_meta_matches_catalog():
    meta = client().get("/api/v1/meta").json()
    assert len(meta["settings"]) == 12
    assert meta["settings"] == catalog.SETTINGS
    assert meta["default_settings"] == catalog.DEFAULT_SETTINGS
    assert meta["policies"] == catalog.POLICIES and meta["signals"] == catalog.SIGNALS
    assert meta["limits"] == catalog.LIMITS
    rules = meta["rules"]
    assert rules["automated_if_processing_below_min"] == catalog.TINY_PROCESSING_MIN
    assert "high_monthly_hours" in rules["automated_rule"]
    assert rules["automated_roles"] == list(catalog.AUTOMATED_ROLES)
    assert rules["routine_action_types"] == list(catalog.ROUTINE_ACTIONS)
    assert rules["description_keywords"] == {k: list(v) for k, v in catalog.KEYWORDS.items()}
    assert rules["description_keyword_exclusions"] == list(catalog.KEYWORD_EXCLUSIONS)
    factors = {(f["action_type"], f["technology"]): (f["factor"], f["basis"]) for f in rules["default_processing_factors"]}
    assert factors == {k: (v, catalog.FACTOR_BASIS[k]) for k, v in catalog.DEFAULT_PROCESSING_FACTORS.items()}
    assert rules["small_effect_hours_multiplier"] == catalog.SMALL_EFFECT_HOURS_MULTIPLIER
    # P15: один организационный множитель ожидания; прежние ключи сохранены с тем же значением.
    assert rules["waiting_factor"] == catalog.WAITING_FACTOR == 0.9
    assert rules["waiting_factor_automated"] == rules["waiting_factor_manual"] == catalog.WAITING_FACTOR
    assert rules["waiting_factor_basis"]["manual"] == catalog.WAITING_BASIS_MANUAL
    assert rules["waiting_factor_basis"]["automated"] == catalog.WAITING_BASIS_MANUAL
    assert str(catalog.WAITING_FACTOR) in rules["waiting_factor_rule"]
    assert not hasattr(catalog, "WAITING_FACTOR_AUTOMATED") and not hasattr(catalog, "WAITING_BASIS_AUTOMATED")
    assert rules["human_role_words"] == list(catalog.HUMAN_ROLE_WORDS)
    assert rules["implementation_program"] == catalog.PROGRAM_RULES


# ------------------------------------------------------------------ 8. схема + политики вместе

def test_scenario_schema_and_policy_errors_together():
    s = scenario()
    s["step_overrides"][0]["processing_min"] = "три"          # ошибка схемы в s1
    s["step_overrides"][3]["technology"] = "rules_api"        # нарушение политики в s4 (manual_only)
    errors, _ = validate_scenario(process("P001"), s)
    codes = {(e["code"], e["path"]) for e in errors}
    assert ("schema.type", "step_overrides[0].processing_min") in codes
    assert ("policy.manual_only_technology", "step_overrides[3].technology") in codes
    # изменение со схемной ошибкой логикой не проверяется
    assert not any(e["path"].startswith("step_overrides[0]") and not e["code"].startswith("schema.") for e in errors)


def test_scenario_broken_override_skipped_safely():
    s = scenario()
    s["step_overrides"][1] = {"step_id": 5}                    # совсем сломанное изменение
    s["step_overrides"][4]["processing_min"] = 1               # manual_only: сокращение активного времени
    s["process_id"] = "P999"
    errors, _ = validate_scenario(process("P001"), s)
    codes = {e["code"] for e in errors}
    assert "policy.manual_only_processing_reduced" in codes and "scenario.process_mismatch" in codes
    assert any(e["code"].startswith("schema.") for e in errors)


def test_scenario_not_object_and_bad_array_do_not_crash():
    p = process("P001")
    for bad in (None, [], "x", {"scenario_id": "S", "process_id": "P001", "step_overrides": "нет"}):
        errors, _ = validate_scenario(p, bad)
        assert errors


def test_scenario_errors_endpoint_returns_both():
    s = scenario()
    s["step_overrides"][0]["waiting_factor"] = 0.5            # и значение, и множитель — ошибка схемы
    s["step_overrides"][3]["technology"] = "rpa"
    r = client().post("/api/v1/calculate", json={"process": process("P001"), "scenario": s})
    assert r.status_code == 422
    codes = {e["code"] for e in r.json()["errors"]}
    assert "scenario.both_value_and_factor" in codes and "policy.manual_only_technology" in codes
