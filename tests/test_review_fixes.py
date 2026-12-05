"""Исправления по независимому ревью: отказ в обслуживании разбора текста, ожидание по P15, роль «машина»,
лимиты дорогих маршрутов /ai, политики перестройки, длинный process_id, llm_assistant без контроля,
программа внедрения для многих однотипных этапов, политика по исходному тексту в режиме модели."""
import json
import threading
import time
from copy import deepcopy

import httpx
import pytest

from architect import analysis, api, catalog, llm, text_parser
from architect.catalog import DEFAULT_SETTINGS, is_machine_role
from architect.validation import validate_process, validate_scenario
from helpers import client, process, scenario

SECRET = "sk-test-review-fixes"
TYPICAL = ("Процесс: Заявка\n1000 заявок в месяц, ставка 1200 ₽/час.\n"
           "1. Регистрация заявки — оператор, 8 мин работа, 12 мин ожидание\n"
           "2. Сверка реквизитов — специалист, 12 мин работа, 40 мин ожидание\n")


def run(p, settings=None):
    validate_process(p)
    return analysis.analyze(deepcopy(p), dict(DEFAULT_SETTINGS, **(settings or {})))


def step(sid, name, role, action, p, w, policy, **extra):
    d = {"step_id": sid, "name": name, "role": role, "action_type": action, "processing_min": p,
         "waiting_min": w, "automation_policy": policy, "next_steps": []}
    d.update(extra)
    return d


def proc(pid, steps, volume=1000, rate=1200):
    for a, b in zip(steps, steps[1:]):
        a["next_steps"] = [b["step_id"]]
    return {"process_id": pid, "name": "Тест", "monthly_volume": volume, "hourly_cost_rub": rate, "steps": steps}


# ------------------------------------------------------------------ 1. отказ в обслуживании

WORST = {
    "digits": "1" * 7999,
    "digits_dot": "1" * 4000 + "." + "1" * 3990,
    "grouped": "1" + " 000" * 1999,
    "grouped_nbsp": "1" + " 000" * 1999,
    "spaces": "процесс" + " " * 7990 + "x",
    "tabs_digits": "1\t" * 3999,
    "comma_digits": "1," * 3999,
    "words": "ожидание " * 888,
    "dashes": "а — " * 2000,
    "hours": "1 ч " * 2000,
    "rub": "1 ₽ " * 2000,
    "lines": "1\n" * 3999,
    "sut": "1" * 7990 + " сутки",
}


@pytest.mark.parametrize("name", sorted(WORST))
def test_worst_case_text_parses_fast(name):
    text = WORST[name][:8000]
    start = time.perf_counter()
    text_parser.parse_text(text)
    llm._source_numbers(text, {})
    llm.extract_numbers(text)
    assert time.perf_counter() - start < 0.3, name


def test_worst_case_through_api_is_fast(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = client()
    start = time.perf_counter()
    r = c.post("/api/v1/ai/text-to-process", json={"text": "1" * 7999})
    assert r.status_code == 200 and r.json()["mode"] == "fallback_rules"
    assert time.perf_counter() - start < 0.5


def test_parsing_unchanged_for_normal_numbers():
    draft, _, _ = text_parser.parse_text(
        "Процесс: П\n1 360 заявок в месяц, ставка 1 200,5 ₽/час.\n"
        "Ввод — оператор, 1 ч 30 мин работа,12 мин ожидание, ошибки 2,5%\n"
        "Сверка — специалист, 0,5 мин работа, 2 часа ожидание")
    assert draft["monthly_volume"] == 1360 and draft["hourly_cost_rub"] == 1200.5
    s1, s2 = draft["steps"]
    assert (s1["processing_min"], s1["waiting_min"], s1["error_rate"]) == (90, 12, 0.025)
    assert (s2["processing_min"], s2["waiting_min"]) == (0.5, 120)


def test_grounded_minutes_set_built_once_and_correct():
    nums = llm._source_numbers("1 ч 30 мин, 2 часа, 45 мин, сутки, 1,5 ч", {})
    grounds = llm._MinuteGrounds(nums)
    for ok in (0, 90, 120, 45, 1440, 1.5, 2700, 60 + 45):
        assert ok in grounds, ok
    for bad in (200, 7, 1000):
        assert bad not in grounds, bad
    # Много чисел в тексте: проверка значения не перебирает пары.
    many = " ".join(str(i) for i in range(1, 1800))[:8000]
    grounds = llm._MinuteGrounds(llm._source_numbers(many, {}))
    start = time.perf_counter()
    for v in range(10 ** 6, 10 ** 6 + 60):
        assert v not in grounds
    assert time.perf_counter() - start < 0.3


def test_sanitize_draft_with_many_numbers_is_fast():
    text = " ".join(str(i) for i in range(1, 1800))[:8000]
    raw = {"process": {"steps": [{"name": f"Этап {i}", "role": "Оператор", "action_type": "data_entry",
                                  "processing_min": 10 ** 6 + i, "waiting_min": 10 ** 6 + i,
                                  "automation_policy": "allow"} for i in range(30)]}}
    start = time.perf_counter()
    draft, _, _ = llm.sanitize_draft(raw, text, {})
    assert time.perf_counter() - start < 0.3
    assert all(s["processing_min"] == 0 for s in draft["steps"])


def test_model_json_fence_without_regex():
    assert llm.parse_model_json("```json\n{\"a\": 1}\n```") == {"a": 1}
    assert llm.parse_model_json("```\n{\"a\": 2}\n```") == {"a": 2}
    start = time.perf_counter()
    assert llm.parse_model_json("```" + " " * 59000 + "x") is None
    assert time.perf_counter() - start < 0.3


# ------------------------------------------------------------------ 2. ожидание по P15

def test_waiting_factor_single_and_organizational_everywhere():
    for pid in ("P001", "P002", "P003"):
        for s in run(process(pid))["steps"]:
            eh = s["recommendation"]["effect_hypothesis"]
            if eh["waiting_factor"] is not None:
                assert eh["waiting_factor"] == catalog.WAITING_FACTOR == 0.9
                assert "не следствие технологии" in eh["waiting_assumption"]
                assert "за счёт организационных мер:" in eh["waiting_assumption"]


def test_waiting_measures_for_approval_include_windows():
    p = proc("APR", [step("a1", "Ввод", "Оператор", "data_entry", 2, 1, "allow"),
                     step("a2", "Согласование", "Руководитель", "approval", 10, 300, "manual_only")])
    eh = run(p)["steps"][1]["recommendation"]["effect_hypothesis"]
    assert eh["waiting_factor"] == 0.9 and "окна согласования" in eh["waiting_assumption"]


# ------------------------------------------------------------------ 3. роль «машина»

@pytest.mark.parametrize("role", ["Сервис", "сервис", "Система", "Робот", "Бот", "Чат-бот", "Чат — бот", "чатбот",
                                  "API", "Скрипт", "Автоматически", "Сервис (скоринг)", "Сервис скоринга",
                                  "Система ДБО", "Робот RPA", "RPA-робот", "Service", "System", "Bot", "Chatbot"])
def test_machine_roles(role):
    assert is_machine_role(role)


@pytest.mark.parametrize("role", ["Service desk", "System administrator", "Сервис-менеджер", "Сервис — менеджер",
                                  "Менеджер сервиса", "Системный администратор", "Системный аналитик",
                                  "Сервисный инженер", "Администратор системы", "Ботаник", "Оператор",
                                  "Специалист", "Сервис поддержки", "", "   "])
def test_human_roles(role):
    assert not is_machine_role(role)


def test_role_rule_used_in_analysis_and_restructure():
    p = proc("R", [step("r1", "Ввод заявки", "Service desk", "data_entry", 10, 5, "allow"),
                   step("r2", "Ответ клиенту", "Чат-бот", "notification", 0.5 + 1, 5, "allow"),
                   step("r3", "Проверка", "Системный администратор", "rule_check", 10, 5, "allow")])
    facts = {s["step_id"]: s["facts"] for s in run(p)["steps"]}
    assert facts["r1"]["already_automated"] is False
    assert facts["r2"]["already_automated"] is True and facts["r2"]["automated_reason"] == "role"
    assert facts["r3"]["already_automated"] is False
    from architect import restructure
    assert restructure._automated(p["steps"][1]) and not restructure._automated(p["steps"][0])


def test_text_parser_role_uses_same_rule():
    for line, role in (("Проверка — системный администратор, 5 мин", "Системный администратор"),
                       ("Проверка — сервис-менеджер, 5 мин", "Сервис-менеджер"),
                       ("Ответ — чат-бот, 1 мин", "Сервис"),
                       ("Скоринг — сервис скоринга, 1 мин", "Сервис")):
        draft, _, _ = text_parser.parse_text(line)
        assert draft["steps"][0]["role"] == role, line


def test_meta_exposes_role_rule():
    rules = client().get("/api/v1/meta").json()["rules"]
    assert rules["automated_roles"] == list(catalog.AUTOMATED_ROLES)
    assert "Service desk" in rules["human_role_examples"] and "desk" in rules["human_role_words"]
    assert "чат-бот" in rules["automated_roles"]


# ------------------------------------------------------------------ 4. лимиты дорогих /ai

class _Transport:
    def __init__(self, status=200, content='{"answer": "ok"}'):
        self.calls = 0
        self.status, self.content = status, content

    def __call__(self, request):
        self.calls += 1
        if self.status == "boom":
            raise httpx.ConnectError("refused")
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "x"})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.content}}]})


def _client(transport, timeout=None):
    env = {"LLM_API_KEY": SECRET, "LLM_BASE_URL": "https://llm.example.test/v1", "LLM_MODEL": "m"}
    if timeout is not None:
        env["LLM_TIMEOUT_S"] = str(timeout)
    cfg, _ = llm.load_config(env)
    return llm.LLMClient(cfg, transport=httpx.MockTransport(transport))


def test_ai_routes_have_strict_per_ip_limit(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = client()
    assert api.ai_limiter.limit == llm.AI_RATE_LIMIT_PER_MINUTE == 10
    for _ in range(10):
        assert c.post("/api/v1/ai/text-to-process", json={"text": TYPICAL}).status_code == 200
    r = c.post("/api/v1/ai/explain", json={"process": process("P001")})
    assert r.status_code == 429 and r.headers["retry-after"]
    assert "генеративной модели" in r.json()["errors"][0]["message"]
    for _ in range(15):  # статус под строгий лимит не подводится
        assert c.get("/api/v1/ai/status").status_code == 200
    assert c.post("/api/v1/analyze", json={"process": process("P001")}).status_code == 200


def test_provider_429_is_not_retried():
    t = _Transport(status=429)
    result = llm.text_to_process(TYPICAL, {}, client=_client(t))
    assert t.calls == 1 and result["mode"] == "fallback_rules"
    assert "429" in result["fallback_reason"]


@pytest.mark.parametrize("status", [500, "boom"])
def test_at_most_two_model_calls_per_request(status):
    t = _Transport(status=status)
    assert llm.text_to_process(TYPICAL, {}, client=_client(t))["mode"] == "fallback_rules"
    assert t.calls == 2
    t = _Transport(status=200, content="не JSON")
    assert llm.text_to_process(TYPICAL, {}, client=_client(t))["mode"] == "fallback_rules"
    assert t.calls == 2
    t = _Transport(status=status)
    assert llm.explain(process("P001"), client=_client(t))["mode"] == "fallback_rules"
    assert t.calls == 2


def test_global_budget_exhausted_gives_fallback_not_error(monkeypatch):
    monkeypatch.setattr(llm, "budget", llm.CallBudget(per_minute=3, per_day=500))
    t = _Transport()
    reasons = [llm.explain(process("P001"), client=_client(t))["fallback_reason"] for _ in range(5)]
    assert reasons[:3] == [None, None, None] and t.calls == 3
    assert reasons[3] == reasons[4] == llm.FALLBACK_REASONS["budget_exhausted"]
    day = llm.CallBudget(per_minute=100, per_day=2)
    assert day.try_acquire() and day.try_acquire() and not day.try_acquire()


def test_budget_windows_slide():
    now = [0.0]
    b = llm.CallBudget(per_minute=2, per_day=3, clock=lambda: now[0])
    assert b.try_acquire() and b.try_acquire() and not b.try_acquire()
    now[0] = 61.0
    assert b.try_acquire() and not b.try_acquire()  # минута освободилась, суточный потолок 3 исчерпан
    now[0] = 86401.0
    assert b.try_acquire()


def test_timeout_capped_and_request_deadline():
    cfg, _ = llm.load_config({"LLM_API_KEY": SECRET, "LLM_BASE_URL": "https://x.test/v1", "LLM_MODEL": "m",
                              "LLM_TIMEOUT_S": "120"})
    assert cfg.timeout_s == llm.MAX_TIMEOUT_S == 30
    req = llm.RequestCalls(deadline_s=0)
    t = _Transport()
    with pytest.raises(llm.LLMError) as exc:
        llm._ask(_client(t), [], 10, req)
    assert exc.value.reason == "timeout" and t.calls == 0
    assert llm.REQUEST_DEADLINE_S == 45 and llm.MAX_CALLS_PER_REQUEST == 2


def test_busy_slots_give_fallback():
    taken = 0
    while llm.slots.acquire(blocking=False):
        taken += 1
    try:
        assert taken == llm.MAX_CONCURRENT == 4
        t = _Transport()
        r1 = llm.text_to_process(TYPICAL, {}, client=_client(t))
        r2 = llm.explain(process("P001"), client=_client(t))
        assert t.calls == 0
        assert r1["fallback_reason"] == r2["fallback_reason"] == llm.FALLBACK_REASONS["busy"]
    finally:
        for _ in range(taken):
            llm.slots.release()


def test_slots_released_after_calls():
    t = _Transport(status=500)
    for _ in range(llm.MAX_CONCURRENT + 2):
        llm.explain(process("P001"), client=_client(t))
    got = [llm.slots.acquire(blocking=False) for _ in range(llm.MAX_CONCURRENT)]
    for ok in got:
        if ok:
            llm.slots.release()
    assert all(got)


def test_status_and_meta_disclose_limits(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = client()
    st = c.get("/api/v1/ai/status").json()
    meta = c.get("/api/v1/meta").json()
    for limits in (st["limits"], meta["ai_limits"]):
        assert limits["max_calls_per_minute"] == 30 and limits["max_calls_per_day"] == 500
        assert limits["max_concurrent_calls"] == 4 and limits["max_calls_per_request"] == 2
        assert limits["ai_rate_limit_per_minute_per_ip"] == 10 and limits["retry_on_provider_429"] is False


# ------------------------------------------------------------------ 6. длинный process_id

def test_long_process_id_suggested_scenario_passes_calculate():
    p = process("P001")
    p["process_id"] = "P" * 200
    c = client()
    a = c.post("/api/v1/analyze", json={"process": p})
    assert a.status_code == 200
    sc = a.json()["suggested_scenario"]
    assert len(sc["scenario_id"]) == 200 and sc["scenario_id"].startswith("SUGGESTED-")
    r = c.post("/api/v1/calculate", json={"process": p, "scenario": sc})
    assert r.status_code == 200, r.json()


# ------------------------------------------------------------------ 7. llm_assistant без human_control

def _llm_scenario(human_control=None):
    p = proc("L", [step("l1", "Отчёт", "Аналитик", "reporting", 30, 10, "allow")])
    o = {"step_id": "l1", "technology": "llm_assistant", "rationale": "Черновик текста",
         "processing_factor": 0.6, "processing_assumption": "Черновик готовит модель"}
    if human_control is not None:
        o["human_control"] = human_control
    return p, {"scenario_id": "S", "process_id": "L", "name": "s", "step_overrides": [o]}


def test_llm_assistant_on_allow_without_control_is_warning_not_error():
    p, s = _llm_scenario()
    errors, warnings = validate_scenario(p, s)
    assert errors == []
    assert "warn.llm_assistant_without_human_control" in [w["code"] for w in warnings]
    r = client().post("/api/v1/calculate", json={"process": p, "scenario": s})
    assert r.status_code == 200
    p, s = _llm_scenario("Аналитик проверяет и утверждает черновик")
    errors, warnings = validate_scenario(p, s)
    assert errors == [] and "warn.llm_assistant_without_human_control" not in [w["code"] for w in warnings]


def test_public_scenario_unaffected():
    errors, _ = validate_scenario(process("P001"), scenario())
    assert errors == []
    sc = client().get("/api/v1/selfcheck").json()
    assert sc["passed"] == sc["total"] == 16


# ------------------------------------------------------------------ 8. программа внедрения

def _many_small():
    actions = ["data_entry", "rule_check", "notification", "other"]
    steps = [step(f"e{i}", f"Мелкая операция {i}", "Кладовщик", actions[i % 4], 1.5, 2, "allow") for i in range(1, 31)]
    return proc("WH-30", steps, volume=50000, rate=400)


def test_many_similar_steps_are_one_program():
    r = run(_many_small())
    pr = r["implementation_priority"]
    assert pr["status"] == "hypothesis" and pr["technology_steps"] >= 20
    assert len(pr["start_with"]) == 3 and [it["rank"] for it in pr["items"]] == list(range(1, len(pr["items"]) + 1))
    savings = [it["gross_labor_saving_rub_per_month"] for it in pr["items"]]
    assert savings == sorted(savings, reverse=True)
    assert pr["start_with"] == [it["step_id"] for it in pr["items"][:3]]
    rules_api = next(x for x in pr["programs"] if x["technology"] == "rules_api")
    assert rules_api["steps_count"] >= catalog.PROGRAM_RULES["min_steps_same_technology"]
    assert "many_steps" in rules_api["triggers"]
    obs = [o for o in r["verdict"]["observations"] if "одна программа внедрения" in o]
    assert obs and "а не" in obs[0] and "суммируется как гипотеза" in obs[0]
    names = {it["step_id"]: it["name"] for it in pr["items"]}
    assert len(rules_api["start_with"]) == 3
    assert all(f"«{names[sid]}»" in obs[0] for sid in rules_api["start_with"])
    program_items = [it for it in pr["items"] if it["step_id"] in rules_api["step_ids"]]
    assert rules_api["start_with"] == [it["step_id"] for it in program_items[:3]]
    assert any("одна программа внедрения" in x for x in r["verdict"]["reasons"])


def test_adjacent_chain_triggers_program():
    steps = [step(f"c{i}", f"Ввод {i}", "Оператор", "data_entry", 10, 1, "allow") for i in range(1, 5)]
    steps += [step(f"m{i}", f"Решение {i}", "Эксперт", "expert_judgment", 10, 1, "manual_only") for i in range(1, 4)]
    pr = run(proc("CH", steps))["implementation_priority"]
    prog = pr["programs"][0]
    assert prog["longest_adjacent_run"] == 4 and "adjacent_chain" in prog["triggers"]


def test_small_process_has_priority_but_no_program():
    r = run(process("P001"))
    pr = r["implementation_priority"]
    assert pr["programs"] == [] and pr["items"]
    assert not any("одна программа внедрения" in o for o in r["verdict"]["observations"])
    meta = client().get("/api/v1/meta").json()["rules"]
    assert meta["implementation_program"] == catalog.PROGRAM_RULES


# ------------------------------------------------------------------ мелочь: политика по исходному тексту

class _Stub:
    model = "stub"

    def __init__(self, payload):
        self.payload = payload

    def chat(self, messages, max_tokens):
        return json.dumps(self.payload, ensure_ascii=False)


def test_model_mode_policy_floor_from_source_text():
    text = ("Регистрация заявки — оператор, 8 мин работа, только вручную\n"
            "Подготовка ответа клиенту — оператор, 5 мин работа\n")
    payload = {"process": {"steps": [
        {"name": "Регистрация заявки", "role": "Оператор", "action_type": "data_entry", "processing_min": 8,
         "waiting_min": None, "automation_policy": "allow"},
        {"name": "Подготовка ответа клиенту", "role": "Оператор", "action_type": "notification",
         "processing_min": 5, "waiting_min": None, "automation_policy": "allow"}]}}
    body = llm.text_to_process(text, {}, client=_Stub(payload))
    assert body["mode"] == "llm"
    pol = [s["automation_policy"] for s in body["draft"]["steps"]]
    assert pol == ["manual_only", "allow"]
    assert any("по исходному тексту" in n for n in body["notes"])


def test_source_floor_skips_ambiguous_names():
    segs = text_parser.source_segments("Проверка — только вручную\nПроверка — оператор\n")
    assert llm._source_floor("Проверка", segs) == (False, None)
    assert llm._source_floor("Ввод", segs) == (False, None)  # короткое и не найдено


def test_limits_configured_from_env_after_dotenv(monkeypatch):
    try:
        llm.configure_from_env({"LLM_MAX_CALLS_PER_MINUTE": "7", "LLM_MAX_CALLS_PER_DAY": "",
                                "LLM_MAX_CONCURRENT": "x", "AI_RATE_LIMIT_PER_MINUTE": "3"})
        info = llm.limits_info()
        assert info["max_calls_per_minute"] == 7 and info["max_calls_per_day"] == 500
        assert info["max_concurrent_calls"] == 4 and info["ai_rate_limit_per_minute_per_ip"] == 3
    finally:
        llm.configure_from_env({})
    assert llm.limits_info()["max_calls_per_minute"] == 30
