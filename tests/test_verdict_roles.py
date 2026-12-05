"""Вердикт согласован с таблицей этапов, проблемы уровня процесса названы, машинные роли распознаются словом
в любой позиции, сигнал высокой доли ошибок не зависит от размера этапа, описание этапа может отклонить технологию."""
import json
from copy import deepcopy

import pytest

from architect import analysis
from architect.catalog import DEFAULT_SETTINGS, is_machine_role
from architect.validation import validate_process, validate_scenario
from helpers import client, process

NO_CHANGES_TITLE = "Изменения не требуются"
PROCESS_LEVEL_TITLE = "Изменения этапов не предлагаются, но есть проблемы уровня процесса"


def run(p, settings=None):
    validate_process(p)
    return analysis.analyze(deepcopy(p), dict(DEFAULT_SETTINGS, **(settings or {})))


def step(sid, name, role, action, p, w, policy="allow", **extra):
    d = {"step_id": sid, "name": name, "role": role, "action_type": action, "processing_min": p,
         "waiting_min": w, "automation_policy": policy, "next_steps": []}
    d.update(extra)
    return d


def proc(pid, steps, volume=1000, rate=1200):
    for a, b in zip(steps, steps[1:]):
        a["next_steps"] = [b["step_id"]]
    return {"process_id": pid, "name": "Тест", "monthly_volume": volume, "hourly_cost_rub": rate, "steps": steps}


def service_frame(middle, volume=300):
    """Оптимальный каркас: сервис → этап человека → сервис."""
    return proc("OPT", [step("s1", "Регистрация", "Сервис", "data_entry", 0.3, 0.1, error_rate=0.001),
                        step("s2", "Проверка", "Сервис", "rule_check", 0.3, 0.1, error_rate=0.001),
                        middle,
                        step("s4", "Уведомление", "Сервис", "notification", 0.3, 0.1, error_rate=0.001)], volume=volume)


def kinds(r):
    return [s["recommendation"]["kind"] for s in r["steps"]]


def assert_verdict_matches_table(r):
    """Главный инвариант: «предложены улучшения» ⇔ хотя бы у одного этапа kind ≠ keep."""
    proposed = [s for s in r["steps"] if s["recommendation"]["kind"] != "keep"]
    v = r["verdict"]
    assert (v["status"] == "improvements_suggested") == bool(proposed)
    if not proposed:
        assert v["main_bottleneck_step_id"] is None
        d = r["suggested_effect"]["delta"]
        assert d["monthly_labor_hours_saved"] == 0 and d["gross_labor_saving_rub_per_month"] == 0
        assert not v["title"].startswith("Предложены улучшения")
    else:
        assert v["title"].startswith("Предложены улучшения")
        assert f"у {len(proposed)} из {len(r['steps'])} " in v["title"]


# ------------------------------------------------------------------ 1. оптимальный процесс с сигналом без предложения

OPTIMAL_WITH_SIGNAL = {
    "manual_only_3min": step("s3", "Ответственный контроль", "Специалист", "expert_judgment", 3, 3, "manual_only",
                             error_rate=0.005),
    "manual_only_5min": step("s3", "Ответственный контроль", "Специалист", "expert_judgment", 5, 3, "manual_only",
                             error_rate=0.005),
    "approval_allow": step("s3", "Утверждение", "Руководитель", "approval", 4, 5, "allow", error_rate=0),
    "approval_manual": step("s3", "Ответственный контроль", "Комплаенс", "approval", 10, 15, "manual_only",
                            error_rate=0.002),
    "expert_small_volume": step("s3", "Экспертная проверка", "Эксперт", "expert_judgment", 4, 5, "human_review",
                                error_rate=0.01),
}


@pytest.mark.parametrize("name", sorted(OPTIMAL_WITH_SIGNAL))
def test_signal_without_proposal_is_no_changes(name):
    r = run(service_frame(deepcopy(OPTIMAL_WITH_SIGNAL[name])))
    v = r["verdict"]
    assert kinds(r) == ["keep"] * 4
    assert [x["code"] for x in r["steps"][2]["signals"]] == ["high_active_share"]
    assert v["status"] == "no_changes_needed" and v["title"] == NO_CHANGES_TITLE
    assert v["summary"].startswith("Процесс уже эффективен")
    assert "ни один этап не превышает порогов" not in v["summary"]  # сигнал есть — так говорить нельзя
    assert "Сигнал есть у 1 из 4 этапов" in v["summary"]
    assert v["flagged_steps"] == ["s3"]
    noted = [x for x in v["reasons"] if "(s3) заметен" in x]
    assert len(noted) == 1 and "крупная доля активного времени" in noted[0]
    assert "Изменения для него не предлагаются" in noted[0]
    assert not any("Самый трудоёмкий этап" in x for x in v["reasons"])  # про этот этап сказано отдельной строкой
    assert_verdict_matches_table(r)


def test_signal_without_proposal_names_the_reason():
    def reason(name):
        r = run(service_frame(deepcopy(OPTIMAL_WITH_SIGNAL[name])))
        return next(x for x in r["verdict"]["reasons"] if "(s3) заметен" in x)
    assert "политика «только вручную» запрещает автоматизацию" in reason("manual_only_3min")
    assert "автоутверждение не предлагается" in reason("approval_allow")
    assert "< порога 500" in reason("expert_small_volume")


def test_P003_variants_stay_no_changes():
    base = process("P003")
    longer = deepcopy(base)
    longer["steps"][2]["processing_min"] = 3
    bigger = deepcopy(base)
    bigger["monthly_volume"] = 30000
    for p in (longer, bigger):
        r = run(p)
        assert r["verdict"]["status"] == "no_changes_needed" and r["verdict"]["title"] == NO_CHANGES_TITLE
        assert all(o["technology"] in ("none", "manual") for o in r["suggested_scenario"]["step_overrides"])
        assert_verdict_matches_table(r)


def test_P003_verdict_text_unchanged():
    v = run(process("P003"))["verdict"]
    assert v["status"] == "no_changes_needed" and v["title"] == NO_CHANGES_TITLE
    assert v["summary"] == ("Процесс уже эффективен: 2,9 мин работы и 3,4 мин ожидания на экземпляр, 3 из 4 этапов уже "
                            "выполняет сервис, ни один этап не превышает порогов. Технология без сигнала была бы "
                            "оптимизацией ради оптимизации, поэтому предлагаемый To-Be совпадает с As-Is.")
    assert v["flagged_steps"] == [] and v["observations"] == [] and len(v["reasons"]) == 5
    assert v["reasons"][3] == "Максимальная доля ошибок 0,5% (этап «Ответственный контроль исключений») ниже порога 3%."


def test_title_counts_only_steps_with_proposals():
    p = proc("MIX", [step("s1", "Ввод", "Оператор", "data_entry", 10, 0),
                     step("s2", "Ручной разбор", "Оператор", "other", 30, 0, "manual_only")], volume=1000)
    r = run(p)
    v = r["verdict"]
    assert kinds(r) == ["automate", "keep"] and len(r["steps"][1]["signals"]) == 1
    assert v["status"] == "improvements_suggested"
    assert v["title"] == ("Предложены улучшения: изменения у 1 из 2 этапов (технологии — 1); ещё у 1 — сигнал без "
                          "предложения")
    assert v["summary"].startswith("Сигналы найдены у 2 из 2 этапов, изменения предложены для 1 из них.")
    assert v["flagged_steps"] == ["s1", "s2"]
    assert any(x.startswith("«Ручной разбор» (s2)") and "без изменений: политика «только вручную»" in x
               for x in v["reasons"])
    assert_verdict_matches_table(r)


def test_title_unchanged_when_every_signal_has_proposal():
    for pid, title in (("P001", "Предложены улучшения: сигналы у 6 из 6 этапов (технологии — 4, организационные меры — 2)"),
                       ("P002", "Предложены улучшения: сигналы у ")):
        v = run(process(pid))["verdict"]
        assert v["title"].startswith(title) and "без предложения" not in v["title"]
        assert "изменения предложены для" not in v["summary"]


def test_verdict_matches_table_on_all_samples_and_synthetic():
    from helpers import synthetic
    for p in [process("P001"), process("P002"), process("P003")] + [synthetic(n) for n in range(1, 31)]:
        assert_verdict_matches_table(run(p))


# ------------------------------------------------------------------ 2. проблемы уровня процесса

def test_distributed_waiting_is_not_called_efficient():
    p = proc("FN1", [step(f"s{i}", f"Согласование {i}", "Руководитель", "approval", 5, 1440, "manual_only")
                     for i in range(1, 7)], volume=50, rate=1500)
    r = run(p)
    v = r["verdict"]
    assert kinds(r) == ["keep"] * 6
    assert v["status"] == "no_changes_needed" and v["title"] == PROCESS_LEVEL_TITLE
    assert "уже эффективен" not in v["summary"] and "назвать процесс эффективным нельзя" in v["summary"]
    assert "ожидание — 99,65% цикла (8\xa0640 из 8\xa0670 мин)" in v["summary"]
    assert any(x.startswith("Ожидание — 99,65% цикла") for x in v["observations"])
    assert_verdict_matches_table(r)


def test_many_small_manual_steps_are_not_called_efficient():
    p = proc("FN3", [step(f"s{i}", f"Ввод {i}", "Оператор", "data_entry", 2.9, 0, error_rate=0.02)
                     for i in range(1, 31)], volume=200)
    r = run(p)
    v = r["verdict"]
    assert kinds(r) == ["keep"] * 30 and not any(s["signals"] for s in r["steps"])
    assert v["status"] == "no_changes_needed" and v["title"] == PROCESS_LEVEL_TITLE
    assert "уже эффективен" not in v["summary"]
    assert "30 этапов без отдельного предложения в сумме даёт 290 ч/мес ≥ порога крупного этапа 160 ч/мес" in v["summary"]
    assert any("в сумме даёт 290 ч/мес" in x and "и ещё 24" in x for x in v["observations"])
    assert v["observations"][-1] in v["reasons"]
    assert_verdict_matches_table(r)


def test_large_non_routine_manual_work_is_not_called_efficient():
    actions = ["other", "approval", "other", "approval", "other"]
    p = proc("FN4", [step(f"s{i + 1}", f"Шаг {i + 1}", "Оператор", a, 20, 10) for i, a in enumerate(actions)],
             volume=5000, rate=1000)
    r = run(p)
    v = r["verdict"]
    assert kinds(r) == ["keep"] * 5
    assert v["status"] == "no_changes_needed" and v["title"] == PROCESS_LEVEL_TITLE
    # Согласования в сумму не входят: считаются три этапа «Прочее» по 1 666,67 ч/мес.
    assert "ручная работа 3 этапов без отдельного предложения в сумме даёт 5\xa0000 ч/мес" in v["summary"]
    assert_verdict_matches_table(r)


def test_process_level_threshold_is_high_monthly_hours():
    def build(volume):
        return proc("THR", [step(f"s{i}", f"Ввод {i}", "Оператор", "data_entry", 2, 0) for i in range(1, 5)],
                    volume=volume)
    below, at = run(build(1199)), run(build(1200))  # 4 × 2 мин × объём / 60: 159,87 и 160 ч/мес
    assert below["verdict"]["title"] == NO_CHANGES_TITLE and below["verdict"]["summary"].startswith("Процесс уже эффективен")
    assert at["verdict"]["title"] == PROCESS_LEVEL_TITLE
    custom = run(build(1200), {"high_monthly_hours": 200})
    assert custom["verdict"]["title"] == NO_CHANGES_TITLE


OPTIMAL = {
    "all_services_big_volume": proc("O5", [step(f"s{i}", f"Авто {i}", "Сервис", "rule_check", 0.3, 0.1, error_rate=0.001)
                                           for i in range(1, 8)], volume=50000),
    "long_services": proc("O6", [step("s1", "Авто 1", "Сервис", "data_lookup", 4, 0.5, error_rate=0.001),
                                 step("s2", "Авто 2", "Сервис", "rule_check", 6, 1, error_rate=0.001),
                                 step("s3", "Авто 3", "Сервис", "reporting", 2, 0, error_rate=0.001)], volume=2000),
    "single_manual": proc("O7", [step("s1", "Подтверждение", "Оператор", "approval", 2, 1, "manual_only")], volume=100),
    "tiny_volume": proc("O8", [step("s1", "Ввод", "Оператор", "data_entry", 5, 5, error_rate=0.01),
                               step("s2", "Сверка", "Оператор", "rule_check", 4, 5, error_rate=0.01),
                               step("s3", "Письмо", "Оператор", "notification", 2, 1)], volume=20),
    "control_145h": proc("O9", [step("s1", "Приём", "API", "data_entry", 0.5, 0.2),
                                step("s2", "Скоринг", "Сервис (скоринг)", "rule_check", 0.9, 0.3),
                                step("s3", "Контроль исключений", "Риск-менеджер", "expert_judgment", 2.9, 10, "manual_only"),
                                step("s4", "Ответ", "Робот", "notification", 0.2, 0.1)], volume=3000),
    "even_small_waits": proc("O10", [step("s1", "Авто 1", "Сервис", "data_entry", 0.3, 20, error_rate=0.001),
                                     step("s2", "Авто 2", "Сервис", "rule_check", 0.3, 20, error_rate=0.001),
                                     step("s3", "Контроль", "Специалист", "expert_judgment", 2, 20, "manual_only",
                                          error_rate=0.01),
                                     step("s4", "Авто 3", "Сервис", "notification", 0.3, 20, error_rate=0.001)], volume=800),
    "named_systems": proc("O12", [step("s1", "Регистрация", "CRM", "data_entry", 1, 0.2, error_rate=0.001),
                                  step("s2", "Скоринг", "Скоринговый сервис", "rule_check", 1.5, 0.1, error_rate=0.001),
                                  step("s3", "Контроль", "Специалист", "expert_judgment", 2, 3, "manual_only"),
                                  step("s4", "Письмо", "Почтовый шлюз", "notification", 1, 0.1)], volume=1000),
    "P003_volume_3000": dict(process("P003"), monthly_volume=3000),
}


@pytest.mark.parametrize("name", sorted(OPTIMAL))
def test_optimal_processes_stay_efficient(name):
    r = run(deepcopy(OPTIMAL[name]))
    v = r["verdict"]
    assert v["status"] == "no_changes_needed" and v["title"] == NO_CHANGES_TITLE
    assert v["summary"].startswith("Процесс уже эффективен") and "ни один этап не превышает порогов" in v["summary"]
    assert not any(s["signals"] for s in r["steps"]) and v["flagged_steps"] == [] and v["observations"] == []
    assert_verdict_matches_table(r)


def test_named_systems_are_services_in_optimal_process():
    r = run(deepcopy(OPTIMAL["named_systems"]))
    assert [s["facts"]["automated_reason"] for s in r["steps"]] == ["role", "role", None, "role"]
    assert "3 из 4 этапов уже выполняет сервис" in r["verdict"]["summary"]


# ------------------------------------------------------------------ 2а. высокая доля ошибок — при любом размере этапа

def test_high_error_rate_signals_on_small_human_step():
    p = proc("ERR", [step("s1", "Опись", "Архивариус", "reporting", 30, 0, error_rate=0.5),
                     step("s2", "Сканирование", "Оператор", "data_entry", 0.9, 0, error_rate=1),
                     step("s3", "Проверка", "Архивариус", "rule_check", 2.9, 0, error_rate=0.9)], volume=200)
    r = run(p)
    for s in r["steps"][1:]:
        sig = [x for x in s["signals"] if x["code"] == "high_error_rate"]
        assert len(sig) == 1 and sig[0]["severity"] == "high"
        rec = s["recommendation"]
        assert rec["kind"] == "organizational" and rec["effect_hypothesis"]["processing_factor"] is None
        assert "автоматизация не предлагается (трудозатраты ниже порога существенности)" in rec["rationale"]
    tiny = r["steps"][1]["recommendation"]
    assert tiny["technology"] == "none" and "Ручной работы на этапе почти нет" in tiny["alternatives_rejected"][0]["reason"]
    assert not any("уже выполняет сервис" in a["reason"] for a in tiny["alternatives_rejected"])
    assert r["verdict"]["status"] == "improvements_suggested"
    assert_verdict_matches_table(r)


def test_many_steps_with_high_errors_are_not_called_efficient():
    p = proc("FN2", [step(f"s{i}", f"Шаг {i}", "Оператор", "data_entry", 2.5, 480, error_rate=0.6)
                     for i in range(1, 11)], volume=150, rate=1000)
    r = run(p)
    assert kinds(r) == ["organizational"] * 10
    assert r["verdict"]["title"] == "Предложены улучшения: сигналы у 10 из 10 этапов (организационные меры — 10)"
    assert r["suggested_effect"]["delta"]["monthly_labor_hours_saved"] == 0
    assert_verdict_matches_table(r)


@pytest.mark.parametrize("err,signal", [(0.0499, False), (0.05, True), (0.03, False), (1, True)])
def test_error_signal_boundary_on_small_step(err, signal):
    p = proc("EB", [step("s1", "Ввод", "Оператор", "data_entry", 2, 0, error_rate=err),
                    step("s2", "Сверка", "Оператор", "rule_check", 2, 0, error_rate=0)], volume=50)
    r = run(p)
    assert bool(r["steps"][0]["signals"]) is signal
    assert r["verdict"]["status"] == ("improvements_suggested" if signal else "no_changes_needed")
    if not signal and err >= 0.03:
        reason = next(x for x in r["verdict"]["reasons"] if x.startswith("Максимальная доля ошибок"))
        assert "ниже порога 3%" not in reason and "≥ порога заметной доли 3%" in reason
        assert "но ниже порога высокой доли 5%" in r["steps"][0]["recommendation"]["rationale"]


def test_error_signal_needs_nonzero_work_and_spares_services_with_small_errors():
    zero = proc("Z", [step("s1", "Передача", "Оператор", "other", 0, 0, error_rate=0.9),
                      step("s2", "Сверка", "Оператор", "rule_check", 2, 0, error_rate=0)], volume=50)
    assert not run(zero)["steps"][0]["signals"]
    r = run(process("P003"))
    assert not any(s["signals"] for s in r["steps"])


# ------------------------------------------------------------------ 3. машинные роли

MACHINE_ROLES = [
    "Сервис", "сервис", "СЕРВИС", "Сервис ", "  Сервис  ", "Сервисы", "Service", "Сервис.", "Сервис,", "Сервис/API",
    "\"Сервис\"", "«Сервис»", "“Сервис”", "'Сервис'", "Автоматическая система", "Автоматизированная система",
    "Автоматизированная банковская система", "Информационная система", "АБС", "CRM", "crm", "CRM-система", "ERP",
    "1С", "Скоринговый сервис", "Интеграционный сервис", "Внешний сервис", "Платёжный шлюз", "Почтовый шлюз",
    "Почтовый сервер", "Сервер", "Автомат", "Автоматика", "Автоматически", "Алгоритм", "Нейросеть", "LLM",
    "RPA-робот", "Робот RPA", "Робот", "Бот", "Телеграм-бот", "HR-бот", "Чат-бот", "Чат — бот", "чатбот",
    "Скрипт", "API", "Система", "Система ДБО", "Сервис (скоринг)", "Сервис скоринга", "Скоринговая платформа",
    "System", "Bot", "Chatbot", "Scoring service", "Payment gateway",
]
HUMAN_ROLES = [
    "Сервис-деск", "Сервис деск", "Service desk", "Сервис доставки", "Сервис заказчика", "Система безопасности",
    "Служба безопасности", "API-команда", "Сервис (ручной разбор)", "Сервис поддержки", "Сервис технической поддержки",
    "Сервис-менеджер", "Сервис — менеджер", "Менеджер сервиса", "Сотрудник сервиса", "Оператор бота", "Бот-оператор",
    "Система / оператор", "Оператор + система", "Специалист (в системе)", "Оператор, CRM", "Бухгалтерия и 1С",
    "Системный аналитик", "Системный администратор", "Администратор системы", "Сервисный инженер",
    "Системный интегратор", "System administrator", "Service owner", "Отдел автоматизации", "Клиентский сервис",
    "Пользователь системы", "Команда платформы", "Группа сопровождения сервиса", "Робототехник", "Ботаник",
    "Скриптер", "Автоматчик", "Системотехник", "ИИ-агент", "AI-agent", "Планировщик", "Интеграция", "Шина данных",
    "Оператор", "Специалист", "Руководитель", "Аналитик", "Комплаенс", "Архивариус", "", "   ", "«»", "—",
]


@pytest.mark.parametrize("role", MACHINE_ROLES)
def test_machine_role_table(role):
    assert is_machine_role(role)


@pytest.mark.parametrize("role", HUMAN_ROLES)
def test_human_role_table(role):
    assert not is_machine_role(role)


def test_roles_of_organizer_samples_and_examples_unchanged():
    from helpers import DATA
    expected = {"Сервис": True}
    files = sorted((DATA / "processes").glob("P*.json")) + sorted(
        f for f in (DATA.parent / "examples" / "valid").glob("V*.json") if ".expected" not in f.name)
    assert len(files) == 13
    seen = set()
    for f in files:
        for s in json.loads(f.read_text(encoding="utf-8"))["steps"]:
            seen.add(s["role"])
            assert is_machine_role(s["role"]) is expected.get(s["role"], False), s["role"]
    assert "Сервис" in seen and len(seen) > 5


def test_machine_role_gets_no_automation_and_human_lookalike_does():
    p = proc("R", [step("r1", "Скоринг", "Скоринговый сервис", "rule_check", 5, 1),
                   step("r2", "Разбор обращений", "Сервис-деск", "rule_check", 5, 1)], volume=2000)
    r = run(p)
    machine, human = r["steps"]
    assert machine["facts"]["automated_reason"] == "role" and machine["recommendation"]["kind"] == "keep"
    assert machine["recommendation"]["technology"] == "none" and not machine["signals"]
    assert human["facts"]["automated_reason"] is None and human["recommendation"]["kind"] == "automate"


def test_meta_discloses_role_rule():
    rules = client().get("/api/v1/meta").json()["rules"]
    for word in ("сервис", "crm", "erp", "абс", "шлюз", "сервер", "платформа", "бот"):
        assert word in rules["automated_roles"]
    for word in ("деск", "служб", "доставк", "заказчик", "команд", "отдел", "безопасност", "ручн", "оператор"):
        assert word in rules["human_role_words"]
    assert "в любой позиции" in rules["automated_rule"]


# ------------------------------------------------------------------ 4. описание этапа против технологии

def test_structured_data_description_rejects_document_extraction():
    p = proc("INS", [step("s1", "Приём", "Сервис", "data_entry", 0.3, 0.1),
                     step("s2", "Разбор заявки", "Специалист", "document_analysis", 12, 5, "human_review",
                          description="Структурированные данные из личного кабинета, документов нет")], volume=800)
    rec = run(p)["steps"][1]["recommendation"]
    assert rec["kind"] == "keep" and rec["technology"] == "manual"
    rejected = {a["technology"]: a["reason"] for a in rec["alternatives_rejected"]}
    assert "структурированные данные" in rejected["ocr_llm_human_review"]
    assert "в описании указаны структурированные данные" in rec["rationale"]


@pytest.mark.parametrize("description", [None, "Проверка полноты и содержания документов; итог подтверждает сотрудник",
                                         "Проверка пакета по стандартному чек-листу и правилам",
                                         "Неструктурированные сканы договоров",
                                         "Структурированные поля и сканы паспорта"])
def test_document_analysis_keeps_extraction_otherwise(description):
    s2 = step("s2", "Разбор", "Специалист", "document_analysis", 12, 5, "human_review")
    if description:
        s2["description"] = description
    rec = run(proc("DOC", [step("s1", "Приём", "Сервис", "data_entry", 0.3, 0.1), s2], volume=800))["steps"][1]["recommendation"]
    assert rec["kind"] == "assist" and rec["technology"] == "ocr_llm_human_review"


def test_free_text_description_rejects_rules_for_data_lookup():
    def rec(description):
        s2 = step("s2", "Запрос предложений", "Закупщик", "data_lookup", 40, 5, description=description)
        return run(proc("PRC", [step("s1", "Приём", "Сервис", "data_entry", 0.3, 0.1), s2], volume=300))["steps"][1]["recommendation"]
    free = rec("Письма поставщикам, ответы в свободной форме")
    assert free["kind"] == "keep" and free["technology"] == "manual"
    assert any(a["technology"] == "rules_api" and "свободный текст" in a["reason"] for a in free["alternatives_rejected"])
    assert rec("Регулярная выгрузка данных")["technology"] == "rules_api"
    assert rec("Выгрузка по шаблону с текстовым комментарием")["technology"] == "rules_api"  # есть и признак структуры
    assert rec("Свободный поиск: у источника нет API")["technology"] == "rpa"


# ------------------------------------------------------------------ контракт и детерминизм

def test_api_contract_and_determinism_for_new_verdicts():
    c = client()
    bodies = [{"process": proc("FN1", [step(f"s{i}", f"Согласование {i}", "Руководитель", "approval", 5, 1440, "manual_only")
                                       for i in range(1, 7)], volume=50)},
              {"process": service_frame(deepcopy(OPTIMAL_WITH_SIGNAL["manual_only_3min"]))},
              {"process": process("P003")}]
    for body in bodies:
        first = c.post("/api/v1/analyze", json=body)
        second = c.post("/api/v1/analyze", json=body)
        assert first.status_code == 200 and first.content == second.content
        data = first.json()
        v = data["verdict"]
        assert set(v) == {"status", "title", "summary", "reasons", "observations", "flagged_steps",
                          "main_bottleneck_step_id"}
        assert v["status"] == "no_changes_needed"
        assert all(isinstance(x, str) and 0 < len(x) <= 2000 for x in v["reasons"] + [v["summary"], v["title"]])
        validate_scenario(body["process"], data["suggested_scenario"])
        calc = c.post("/api/v1/calculate", json={"process": body["process"], "scenario": data["suggested_scenario"]})
        assert calc.status_code == 200
        delta = calc.json()["delta"]
        assert delta["active_saved_per_case_min"] == 0 and delta["cycle_saved_per_case_min"] == 0
