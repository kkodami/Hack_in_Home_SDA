"""Движок анализа: факты → сигналы → рекомендация → предлагаемый сценарий → вердикт.

Только раскрытые правила (см. catalog.py и GET /api/v1/meta). Идентификаторы и названия
процессов в выборе не участвуют: всё выводится из числовых полей, типа действия, роли,
политики и (как слабый признак) ключевых слов описания этапа.
"""
import re
from decimal import ROUND_UP, Decimal

from . import calc
from .calc import CTX, D, HUNDRED, SIXTY, ZERO, out, pct_ru, ru
from .catalog import (TINY_PROCESSING_MIN, ACTION_NAME, CUE_GROUPS_BY_TECHNOLOGY, DEFAULT_PROCESSING_FACTORS, ENGINE,
                      FACTOR_BASIS, FACTOR_NOTE, KEYWORD_EXCLUSIONS, KEYWORDS, ROUTINE_ACTIONS,
                      PROGRAM_RULES, SMALL_EFFECT_HOURS_MULTIPLIER, TECHNOLOGY_BY_ID, WAITING_BASIS_MANUAL,
                      WAITING_BASIS_SERVICE, WAITING_FACTOR, WAITING_NOT_FROM_TECHNOLOGY, is_machine_role)

MAX_TEXT = 2000
SCENARIO_ID_MAX = 200
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
HUMAN_CHECK_TECH = ("ocr_llm_human_review", "llm_assistant", "classic_ml")
STRUCTURED_DATA_CUE = "структурир"  # основа из KEYWORDS["structured"]: «структурированные данные»
_WORD_START = r"(?<![0-9a-zа-яё])"


def _clip(text, limit=MAX_TEXT):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _cmp(value, threshold):
    return "≥" if value >= threshold else "<"


def _plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def _of_steps(n):
    """«из 1 этапа», «из 6 этапов» — родительный падеж после «из»."""
    return f"из {n} {'этапа' if n % 10 == 1 and n % 100 != 11 else 'этапов'}"


def _cap(text):
    return text[:1].upper() + text[1:] if text else text


def _volume_phrase(volume):
    """«при 1 000 экземплярах в месяц», «при 1 экземпляре в месяц»."""
    word = "экземпляре" if volume % 10 == 1 and volume % 100 != 11 else "экземплярах"
    return f"при {ru(volume, 0)} {word} в месяц"


def _cues(description):
    """Ключевые слова описания с начала слова → {группа: [найденные основы]}."""
    text = (description or "").casefold()
    found = {}
    for group, words in KEYWORDS.items():
        hits = []
        for w in words:
            for m in re.finditer(_WORD_START + re.escape(w), text):
                if not any(text.startswith(x, m.start()) for x in KEYWORD_EXCLUSIONS):
                    hits.append(w)
                    break
        if hits:
            found[group] = hits
    return found


def _quote(description):
    d = " ".join((description or "").split())
    return d if len(d) <= 160 else d[:159] + "…"


def _times(value):
    """«в 40 раз», «в 3 раза», «в 2,22 раза»."""
    if value != value.to_integral_value():
        return f"в {ru(value)} раза"
    return f"в {ru(value)} {_plural(int(value), 'раз', 'раза', 'раз')}"


# ------------------------------------------------------------------ факты и сигналы

def _facts(process, settings):
    steps = process["steps"]
    volume, rate = D(process["monthly_volume"]), D(process["hourly_cost_rub"])
    total_p = calc.dsum(D(s["processing_min"]) for s in steps)
    total_w = calc.dsum(D(s["waiting_min"]) for s in steps)
    total_c = CTX.add(total_p, total_w)
    big_h = D(settings["high_monthly_hours"])
    result = []
    for i, s in enumerate(steps):
        p, w = D(s["processing_min"]), D(s["waiting_min"])
        hours = CTX.divide(CTX.multiply(volume, p), SIXTY)
        cost = CTX.divide(CTX.multiply(CTX.multiply(volume, p), rate), SIXTY)
        if is_machine_role(s["role"]):
            reason = "role"
        elif p < TINY_PROCESSING_MIN and hours < big_h:
            reason = "tiny_processing"  # ручной работы почти нет и объём не делает этап крупным
        else:
            reason = None
        result.append({
            "index": i, "step": s, "p": p, "w": w, "hours": hours, "cost": cost,
            "err": D(s["error_rate"]) if "error_rate" in s else None,
            "active_share": CTX.multiply(CTX.divide(p, total_p), HUNDRED) if total_p else None,
            "waiting_share": CTX.multiply(CTX.divide(w, total_w), HUNDRED) if total_w else None,
            "cycle_share": CTX.multiply(CTX.divide(w, total_c), HUNDRED) if total_c else None,
            "ratio": CTX.divide(w, p) if p else None,
            "automated": reason is not None, "automated_reason": reason,
            "cues": _cues(s.get("description")),
            "total_p": total_p,
        })
    totals = {"p": total_p, "w": total_w, "c": total_c, "volume": volume, "rate": rate, "n": len(steps)}
    return result, totals


def _material(f, st):
    """Существенность работы этапа: (минуты и часы выше порогов) или крупный объём часов."""
    p, hours = f["p"], f["hours"]
    min_p, min_h, big_h = D(st["min_processing_min"]), D(st["min_monthly_hours"]), D(st["high_monthly_hours"])
    if f["automated_reason"] == "role" or hours < min_h:  # машинное время сервиса — не работа сотрудников
        return False, None
    if p >= min_p:
        return True, "minutes"
    if hours >= big_h:
        return True, "volume"
    return False, None


def _work_evidence(f, st, how):
    p, hours = f["p"], f["hours"]
    if how == "volume":
        return (f"{ru(p)} мин на экземпляр < порога {ru(st['min_processing_min'])} мин, но объём даёт {ru(hours)} ч/мес "
                f"≥ порога крупного этапа {ru(st['high_monthly_hours'])} ч/мес")
    return (f"{ru(p)} мин ≥ порога {ru(st['min_processing_min'])} мин, {ru(hours)} ч/мес ≥ порога "
            f"{ru(st['min_monthly_hours'])} ч/мес")


def _waiting_test(f, st):
    """→ (сработал, по доле, по отношению). Отношение засчитывается только при заметном вкладе этапа в ожидание."""
    w = f["w"]
    min_w = D(st["min_waiting_min"])
    ws_thr, ws_min, ratio_thr = D(st["high_waiting_share_pct"]), D(st["min_waiting_share_pct"]), D(st["high_wait_to_work_ratio"])
    share = f["waiting_share"]
    by_share = share is not None and share >= ws_thr
    ratio_ok = (f["ratio"] is not None and f["ratio"] >= ratio_thr) or (f["p"] == 0 and w > 0)
    by_ratio = ratio_ok and share is not None and share >= ws_min
    return (w >= min_w and w > 0 and (by_share or by_ratio)), by_share, by_ratio


def _signals(f, st, totals):
    s = f["step"]
    p, w, hours = f["p"], f["w"], f["hours"]
    min_p, min_h = D(st["min_processing_min"]), D(st["min_monthly_hours"])
    material, how = _material(f, st)
    signals = []
    if s["action_type"] in ROUTINE_ACTIONS and not f["automated"] and material:
        sev = "low" if hours < 3 * min_h else ("medium" if hours < 10 * min_h else "high")
        signals.append({
            "code": "routine_manual_work", "severity": sev, "title": "Рутинная ручная работа",
            "evidence": f"тип «{ACTION_NAME[s['action_type']]}», выполняет «{s['role']}»: {_work_evidence(f, st, how)}",
            "metric": "monthly_labor_hours", "value": out(hours, 4), "threshold": st["min_monthly_hours"]})
    share_thr = D(st["high_active_share_pct"])
    if totals["n"] > 1 and f["active_share"] is not None and f["active_share"] >= share_thr and material:
        sev = "high" if f["active_share"] >= 2 * share_thr else "medium"
        signals.append({
            "code": "high_active_share", "severity": sev, "title": "Крупная доля активного времени",
            "evidence": (f"доля этапа в активном времени процесса {ru(f['active_share'])}% ≥ порога {ru(share_thr)}% "
                         f"({ru(p)} мин из {ru(totals['p'])} мин, {ru(hours)} ч/мес)"),
            "metric": "active_share_pct", "value": out(f["active_share"], 4), "threshold": st["high_active_share_pct"]})
    hit, by_share, by_ratio = _waiting_test(f, st)
    if hit:
        ws_thr, ratio_thr = D(st["high_waiting_share_pct"]), D(st["high_wait_to_work_ratio"])
        high = (f["waiting_share"] >= 2 * ws_thr) or (f["ratio"] is None) or (f["ratio"] >= 3 * ratio_thr)
        parts = [f"ожидание {ru(w)} мин ≥ порога {ru(st['min_waiting_min'])} мин",
                 f"вклад в суммарное ожидание процесса {ru(f['waiting_share'])}% ({ru(w)} из {ru(totals['w'])} мин) "
                 + (f"≥ порога {ru(ws_thr)}%" if by_share else f"≥ минимального вклада {ru(st['min_waiting_share_pct'])}%")]
        parts.append(f"ожидание/работа = {ru(f['ratio'])} {_cmp(f['ratio'], ratio_thr)} порога {ru(ratio_thr)}"
                     if f["ratio"] is not None else "активной работы нет — ожидание целиком простой")
        metric, value, thr = (("waiting_share_pct", f["waiting_share"], st["high_waiting_share_pct"]) if by_share
                              else ("wait_to_work_ratio", f["ratio"], st["high_wait_to_work_ratio"]))
        signals.append({
            "code": "waiting_bottleneck", "severity": "high" if high else "medium", "title": "Узкое место по ожиданию",
            "evidence": "; ".join(parts), "metric": metric,
            "value": out(value, 4) if value is not None else None, "threshold": thr})
    med, hi = D(st["error_rate_medium"]), D(st["error_rate_high"])
    # Высокая доля ошибок (≥ error_rate_high) — сигнал при любом ненулевом активном времени: и у человека, и у сервиса.
    # Заметная (≥ error_rate_medium) — только у этапа заметного размера или у сервиса.
    if f["err"] is not None and f["err"] >= med and ((f["err"] >= hi and p > 0) or p >= min_p or material
                                                     or f["automated_reason"] == "role"):
        sev = "high" if f["err"] >= hi else "medium"
        thr = hi if sev == "high" else med
        signals.append({
            "code": "high_error_rate", "severity": sev,
            "title": "Высокая доля ошибок" if sev == "high" else "Заметная доля ошибок",
            "evidence": f"доля ошибок {pct_ru(f['err'])} ≥ порога {pct_ru(thr)}",
            "metric": "error_rate", "value": out(f["err"], 6), "threshold": out(thr, 6)})
    return signals, material


def _checks(f, st):
    """Все проверки порогов этапа одной строкой — для прозрачности."""
    p, w, hours = f["p"], f["w"], f["hours"]
    lines = [f"активное время {ru(p)} мин {_cmp(p, D(st['min_processing_min']))} порога {ru(st['min_processing_min'])} мин",
             f"трудозатраты {ru(hours)} ч/мес {_cmp(hours, D(st['min_monthly_hours']))} порога {ru(st['min_monthly_hours'])} ч/мес"]
    if f["active_share"] is not None:
        lines.append(f"доля в активном времени {ru(f['active_share'])}% {_cmp(f['active_share'], D(st['high_active_share_pct']))} "
                     f"порога {ru(st['high_active_share_pct'])}%")
    wl = f"ожидание {ru(w)} мин {_cmp(w, D(st['min_waiting_min']))} порога {ru(st['min_waiting_min'])} мин"
    if f["waiting_share"] is not None:
        wl += f" (вклад в ожидание процесса {ru(f['waiting_share'])}%"
        wl += f", ожидание/работа {ru(f['ratio'])})" if f["ratio"] is not None else ")"
    lines.append(wl)
    if f["err"] is None:
        lines.append("доля ошибок: нет данных (сигнал не оценивается)")
    else:
        line = f"доля ошибок {pct_ru(f['err'])} {_cmp(f['err'], D(st['error_rate_medium']))} порога {pct_ru(D(st['error_rate_medium']))}"
        if f["err"] >= D(st["error_rate_high"]):
            line += f" и ≥ порога высокой доли {pct_ru(D(st['error_rate_high']))}"
        lines.append(line)
    return lines


def _why_no_signal(f, st):
    """Решающие причины, по которым сигналов нет (без противоречий с перечнем проверок)."""
    p, w, hours = f["p"], f["w"], f["hours"]
    min_p, min_h = D(st["min_processing_min"]), D(st["min_monthly_hours"])
    reasons = []
    if f["automated_reason"] == "role":
        reasons.append(f"этап выполняет «{f['step']['role']}» — это автоматическая обработка, ручной работы нет")
    elif f["automated_reason"] == "tiny_processing":
        reasons.append(f"ручной работы почти нет — {ru(p)} мин на экземпляр, {ru(hours)} ч/мес < порога крупного "
                       f"этапа {ru(st['high_monthly_hours'])} ч/мес")
    material, _ = _material(f, st)
    if not material and f["automated_reason"] is None:
        failed = []
        if p < min_p:
            failed.append(f"активное время {ru(p)} мин < порога {ru(min_p)} мин")
        if hours < min_h:
            failed.append(f"трудозатраты {ru(hours)} ч/мес < порога {ru(min_h)} ч/мес")
        if p < min_p and hours >= min_h:
            failed.append(f"объём {ru(hours)} ч/мес не достигает порога крупного этапа {ru(st['high_monthly_hours'])} ч/мес")
        text = "работа несущественна — " + ", ".join(failed)
        if f["active_share"] is not None and f["active_share"] >= D(st["high_active_share_pct"]):
            text += (f" (доля {ru(f['active_share'])}% в активном времени велика лишь потому, что весь процесс "
                     f"короткий — {ru(f['total_p'])} мин)")
        reasons.append(text)
    elif not f["automated"]:
        reasons.append(f"тип «{ACTION_NAME[f['step']['action_type']]}» не относится к рутинным операциям, "
                       f"а доля в активном времени {ru(f['active_share'] or 0)}% < порога {ru(st['high_active_share_pct'])}%")
    min_w = D(st["min_waiting_min"])
    if w < min_w:
        reasons.append(f"ожидание {ru(w)} мин < порога {ru(min_w)} мин")
    else:
        share = f["waiting_share"] or ZERO
        saved = CTX.multiply(w, D("0.1"))
        reasons.append(f"ожидание {ru(w)} мин не узкое место: вклад в ожидание процесса {ru(share)}% < порога "
                       f"{ru(st['high_waiting_share_pct'])}%"
                       + (f" и < минимального вклада {ru(st['min_waiting_share_pct'])}% — даже −10% очереди этапа "
                          f"({ru(saved)} мин) изменили бы ожидание процесса лишь на {ru(CTX.multiply(share, D('0.1')))}%"
                          if share < D(st["min_waiting_share_pct"]) else
                          f", а отношение ожидание/работа {ru(f['ratio'] or 0)} < порога {ru(st['high_wait_to_work_ratio'])}"))
    if f["err"] is None:
        reasons.append("доля ошибок не указана (нет данных — сигнал не оценивается)")
    elif f["err"] < D(st["error_rate_medium"]):
        reasons.append(f"доля ошибок {pct_ru(f['err'])} < порога {pct_ru(D(st['error_rate_medium']))}")
    else:
        reasons.append(f"доля ошибок {pct_ru(f['err'])} ≥ порога заметной доли {pct_ru(D(st['error_rate_medium']))}, но ниже "
                       f"порога высокой доли {pct_ru(D(st['error_rate_high']))}, а этап слишком мал для отдельной меры "
                       f"(активное время {ru(p)} мин < {ru(min_p)} мин)")
    return reasons


# ------------------------------------------------------------------ тексты по технологиям

def _tech_text(tech, action, c):
    """Содержательная часть рекомендации для выбранной технологии. c — контекст этапа."""
    cue_note = c["cue_note"]
    if tech == "rules_api":
        fit = {
            "data_entry": ("Ввод полей заменяется приёмом данных из источника через API или интеграцию с автоматической "
                           "валидацией по правилам; вручную разбираются только записи, не прошедшие проверку."),
            "rule_check": ("Проверка по заранее заданным правилам переводится в детерминированный набор проверок с журналом "
                           "срабатываний; сотрудник разбирает только расхождения."),
            "data_lookup": ("Сбор данных заменяется регулярной выгрузкой из источников через API или коннекторы; "
                            "сотрудник контролирует полноту загрузки и разбирает сбои."),
        }[action]
        limitations = ["Нужен доступ к API или выгрузке источника и согласованный формат данных; во входных данных "
                       "наличие интеграции не подтверждено — это проверяется при проектировании.",
                       "Правила покрывают только формализованные случаи; исключения остаются ручными, и их доля "
                       "определит фактический эффект."]
        if action == "rule_check":
            limitations.append("Правила согласуются с владельцем регламента; при изменении регламента их нужно обновить "
                               "и перепроверить регрессионными тестами.")
        risks = [{"title": "Неполнота правил: нестандартный случай пройдёт без проверки", "level": "medium",
                  "mitigation": "Режим «правила + ручной разбор отклонений», контрольная выборка результатов в первые месяцы, журнал срабатываний."},
                 {"title": "Изменение формата или недоступность источника", "level": "medium",
                  "mitigation": "Мониторинг интеграции с оповещением о сбоях и сохранённый ручной порядок работы на время простоя."}]
        alternatives = [{"technology": "llm_assistant",
                         "reason": "Задача решается детерминированно: языковая модель дала бы невоспроизводимый результат, "
                                   "потребовала бы проверки каждого ответа и платы за вызовы без выигрыша в качестве."}]
        if action in ("data_entry", "data_lookup"):
            alternatives.append({"technology": "rpa",
                                 "reason": "Роботизация интерфейса хрупка к изменениям экранов и оправдана только при отсутствии "
                                           "API; в описании этапа таких признаков нет."})
        if action == "data_entry":
            alternatives.append({"technology": "ocr_llm_human_review",
                                 "reason": "Признаков сканов или неструктурированных документов нет — распознавание не нужно."})
        if action == "rule_check":
            alternatives.append({"technology": "classic_ml",
                                 "reason": "Правила известны заранее: обучать модель нечему, а вероятностный результат хуже "
                                           "детерминированной проверки с понятным журналом."})
        error_how = "валидация на входе отсекает ошибки ручного ввода и сверки до передачи на следующий этап"
    elif tech == "rpa":
        fit = (f"Перенос данных выполняет программный робот по фиксированному сценарию в интерфейсе системы; "
               f"выбран, потому что {cue_note or 'у источника нет API'}.")
        limitations = ["Робот зависит от стабильности экранов: любое изменение интерфейса требует доработки сценария.",
                       "Это переходное решение до появления API у источника; после него стоит перейти на интеграцию."]
        risks = [{"title": "Остановка робота после изменения интерфейса", "level": "high",
                  "mitigation": "Мониторинг выполнения, оповещение о сбоях, актуальная ручная инструкция на случай простоя."},
                 {"title": "Учётная запись робота с избыточными правами", "level": "medium",
                  "mitigation": "Отдельная учётная запись с минимальными правами и журналом действий."}]
        alternatives = [{"technology": "rules_api",
                         "reason": f"Предпочтительный вариант, но {cue_note or 'API у источника нет'} — интеграция требует "
                                   "доработки источника; вернуться к API, когда он появится."},
                        {"technology": "llm_assistant",
                         "reason": "Перенос данных детерминирован; генеративная модель не нужна и добавила бы риск искажения."}]
        error_how = "робот не допускает опечаток ручного переноса, а поля дополнительно проверяются правилами"
    elif tech == "ocr_llm_human_review":
        if action == "document_analysis":
            fit = ("Документ разбирается автоматически: извлекаются поля и признаки, отмечаются пропуски и расхождения "
                   "с правилами; сотрудник получает предзаполненную карточку и подтверждает или исправляет её.")
        else:
            fit = (f"Данные вводятся из документов ({cue_note or 'неструктурированный источник'}): поля извлекаются "
                   "распознаванием, оператор сверяет их с оригиналом и подтверждает.")
        limitations = ["Распознавание (OCR) нужно, только если документы приходят сканами; для цифровых документов "
                       "достаточно извлечения текста.",
                       "Качество извлечения зависит от разнообразия форм — нужен пилот на реальной выборке с замером "
                       "точности по каждому полю.",
                       "Решение о полноте и корректности остаётся за сотрудником; модель только готовит карточку."]
        risks = [{"title": "Ошибки распознавания и пропуск полей", "level": "high" if c["err_high"] else "medium",
                  "mitigation": "Подсветка полей с низкой уверенностью, обязательная сверка с оригиналом, замер точности по полям на пилоте."},
                 {"title": "Значения, которых нет в документе", "level": "high",
                  "mitigation": "Каждое извлечённое значение хранит ссылку на место в документе; поле без источника не заполняется."},
                 {"title": "Персональные и банковские данные во внешнем контуре", "level": "high",
                  "mitigation": "Развёртывание только в контуре банка, без передачи документов во внешние API; маскирование в журналах."}]
        alternatives = [{"technology": "rules_api",
                         "reason": "Содержание документов вариативно: правила проверят формальные реквизиты, но не извлекут "
                                   "данные из текста; они используются внутри решения для сверки извлечённых полей."},
                        {"technology": "llm_assistant",
                         "reason": "Свободный помощник без фиксированной структуры результата не даёт контроля по полям; "
                                   "нужен режим извлечения с обязательным подтверждением."},
                        {"technology": "classic_ml",
                         "reason": "Задача — извлечение данных, а не оценка; размеченной выборки документов во входных данных нет."}]
        error_how = "сверка извлечённых полей с правилами и подсветка расхождений снижает пропуски при ручном просмотре"
    elif tech == "template_automation":
        if action == "notification":
            fit = ("Сообщение стандартное: текст формируется по утверждённому шаблону с подстановкой данных из "
                   "системы и отправляется автоматически по событию завершения предыдущего этапа.")
        else:
            fit = ("Документ собирается по утверждённому шаблону с подстановкой данных из системы; сотрудник "
                   "проверяет итог и дополняет нетиповые части.")
        limitations = ["Нужны утверждённый шаблон и доступ к данным для подстановки.",
                       "Нестандартные случаи остаются ручными."]
        risks = [{"title": "Ошибка в шаблоне тиражируется на все экземпляры", "level": "medium",
                  "mitigation": "Утверждение шаблона владельцем, тестовый прогон, версионирование шаблонов."},
                 {"title": "Устаревшие или неполные данные подстановки", "level": "low",
                  "mitigation": "Проверка обязательных полей перед формированием, контроль статуса доставки."}]
        alternatives = [{"technology": "llm_assistant",
                         "reason": "Содержание типовое: генерация языковой моделью добавила бы риск искажения формулировок "
                                   "и стоимость без пользы."},
                        {"technology": "rpa",
                         "reason": "Формирование по событию через интеграцию надёжнее имитации действий в интерфейсе."}]
        error_how = "исключаются ошибки ручного набора и подстановки"
    elif tech == "llm_assistant":
        fit = ("Цифры и отклонения считаются детерминированно из сверенных данных; языковая модель готовит черновик "
               "текстовой части, сотрудник проверяет цифры и редактирует текст.")
        limitations = ["Модель не источник цифр: показатели подставляются из сверенных данных, модель формулирует только текст.",
                       "Если черновики придётся сильно переписывать, эффекта не будет — на пилоте замеряется время "
                       "редактирования и доля принятых черновиков.",
                       "Ответственность за текст остаётся за сотрудником."]
        risks = [{"title": "Искажение цифр или выдуманные причины", "level": "high",
                  "mitigation": "Цифры подставляются из данных, а не генерируются; автоматическая сверка чисел в тексте с источником; утверждение человеком."},
                 {"title": "Утечка конфиденциальных данных", "level": "high",
                  "mitigation": "Модель развёрнута в контуре банка, без внешних API; в запрос передаётся минимально необходимый объём данных."},
                 {"title": "Невоспроизводимые формулировки", "level": "low",
                  "mitigation": "Фиксированные инструкции и структура текста, сохранение черновика и итоговой редакции."}]
        alternatives = [{"technology": "template_automation",
                         "reason": "Шаблон покрывает структуру и цифры, но не пояснения, которые от экземпляра к экземпляру "
                                   "разные; шаблон остаётся источником цифр для черновика."},
                        {"technology": "rules_api",
                         "reason": "Правила вычислят отклонения, но не сформулируют текст; они остаются источником цифр."}]
        error_how = "цифры в черновике подставляются из данных и автоматически сверяются с источником, что снижает ошибки переноса"
    elif tech == "classic_ml":
        fit = ("Интерпретируемая модель на истории прошлых решений оценивает случай и показывает ключевые факторы; "
               "специалист использует оценку как подсказку и для очерёдности разбора, решение принимает сам.")
        limitations = ["Нужна размеченная история решений; во входных данных её наличие не подтверждено.",
                       "Модель поддерживает, а не заменяет решение; ответственность остаётся за специалистом.",
                       "Нужны регулярная проверка качества модели и контроль дрейфа данных."]
        if c["err_high"]:
            limitations.append(f"Доля ошибок {c['err_text']} означает, что и прошлые решения содержат ошибки: "
                               "до обучения разметку нужно очистить, иначе модель воспроизведёт те же ошибки.")
        risks = [{"title": "Автоматическое доверие к оценке модели", "level": "high",
                  "mitigation": "Решение фиксирует специалист с обоснованием; выборочный аудит случаев согласия и несогласия с моделью."},
                 {"title": "Смещение и дрейф модели", "level": "medium",
                  "mitigation": "Проверка на исторических данных, мониторинг качества по сегментам, плановое переобучение."},
                 {"title": "Непрозрачность оценки", "level": "medium",
                  "mitigation": "Только интерпретируемые модели с выводом факторов оценки."}]
        alternatives = [{"technology": "rules_api",
                         "reason": "Экспертная оценка не сводится к фиксированным правилам — иначе этап был бы проверкой по правилам."},
                        {"technology": "llm_assistant",
                         "reason": "Оценка должна быть воспроизводимой и объяснимой; генеративная модель не даёт стабильного результата."}]
        error_how = "единая оценка по одинаковым факторам снижает разброс решений между специалистами"
    else:
        raise ValueError(tech)
    return {"fit": fit, "limitations": limitations, "risks": risks, "alternatives": alternatives, "error_how": error_how}


def _choose_technology(action, policy, cues, volume, st):
    """→ (technology | None, cue_note, rejected) по таблице раздела 4.4. rejected — почему технология не предложена.
    volume=None — «какая технология подошла бы по типу», без проверки объёма (для перечня отклонённых альтернатив)."""
    if action == "data_entry":
        if "scan" in cues:
            return "ocr_llm_human_review", f"в описании есть признак документов-сканов («{cues['scan'][0]}»)", None
        if "no_api" in cues:
            return "rpa", f"в описании есть признак отсутствия API («{cues['no_api'][0]}»)", None
        return "rules_api", None, None
    if action == "rule_check":
        return "rules_api", None, None
    if action == "data_lookup":
        if "no_api" in cues:
            return "rpa", f"в описании есть признак отсутствия API («{cues['no_api'][0]}»)", None
        if "free_text" in cues and "structured" not in cues:
            # Каталог: «Правила, API и интеграции» не подходят, когда вход — свободный текст.
            return None, None, {"technology": "rules_api",
                                "reason": f"В описании указан свободный текст («{cues['free_text'][0]}»): правила и API не "
                                          "подходят, когда вход — свободный текст, а другой технологии для типа «"
                                          f"{ACTION_NAME[action]}» в таблице выбора нет. Стоит уточнить, что именно "
                                          "собирается и в каком виде приходят ответы."}
        return "rules_api", None, None
    if action == "document_analysis":
        if STRUCTURED_DATA_CUE in cues.get("structured", ()) and "scan" not in cues:
            # Каталог: извлечение из документов не подходит, когда данные уже приходят структурированно.
            return None, None, {"technology": "ocr_llm_human_review",
                                "reason": f"В описании указаны структурированные данные («{STRUCTURED_DATA_CUE}»): извлечение "
                                          "из документов не нужно, когда данные уже приходят структурированно. Стоит "
                                          "уточнить тип действия этапа (проверка по правилам или ввод данных) — тогда "
                                          "подойдут правила и API."}
        return "ocr_llm_human_review", None, None
    if action == "notification":
        return "template_automation", None, None
    if action == "reporting":
        if "free_text" in cues:
            return "llm_assistant", f"в описании указан свободный текст («{cues['free_text'][0]}»)", None
        if "structured" in cues:
            return "template_automation", f"в описании указан типовой результат («{cues['structured'][0]}»)", None
        if policy == "human_review":
            return ("llm_assistant", "признаков шаблона нет, а политика «только с проверкой человеком» говорит о результате, который "
                                     "проверяет человек, — это характерно для нетиповых текстов", None)
        return "template_automation", None, None
    if action == "expert_judgment":
        min_v = D(st["min_volume_for_ml"])
        if volume is not None and volume < min_v:
            return None, None, {"technology": "classic_ml",
                                "reason": f"{ru(volume, 0)} экземпляров в месяц < порога {ru(min_v, 0)}: истории решений "
                                          "мало, чтобы обучить модель и честно проверить её на отложенной выборке."}
        return "classic_ml", None, None
    return None, None, None


def _human_control(tech, step, next_name):
    role = step["role"]
    dest = f"на этап «{next_name}»" if next_name else "дальше по процессу"
    if tech == "ocr_llm_human_review":
        return (f"{role} сверяет извлечённые поля и отметки о пропусках с исходным документом и подтверждает карточку "
                f"до передачи {dest}; поля с низкой уверенностью и расхождения с правилами — полная ручная проверка.")
    if tech == "llm_assistant":
        return (f"{role} проверяет каждый черновик: цифры сверяются с исходными данными, текст редактируется и "
                f"утверждается до передачи {dest}; без подтверждения черновик не используется.")
    if tech == "classic_ml":
        return (f"{role} принимает решение самостоятельно; модель выдаёт только оценку и факторы, решение и его "
                "обоснование фиксирует специалист, расхождения с оценкой модели разбираются выборочно.")
    return (f"{role} подтверждает результат автоматической обработки до передачи {dest}; при срабатывании "
            "исключений или низкой уверенности — полная ручная обработка.")


def _waiting_measures(f, action):
    if f["automated_reason"] == "role":
        return ["перевод запуска с пакетного расписания на обработку по событию",
                "мониторинг очереди интеграции с оповещением о задержках"]
    measures = ["регламент срока взятия в работу (SLA)", "напоминания исполнителю при приближении к сроку",
                "замещение при отсутствии исполнителя", "очередь по приоритету срочности"]
    if action == "approval":
        measures += ["фиксированные окна согласования в течение дня",
                     "передача на согласование полного комплекта с краткой сводкой, чтобы исключить возвраты"]
    return measures


def _ceil2(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_UP)


# ------------------------------------------------------------------ рекомендация по этапу

def _recommend(f, signals, material, st, totals, process, main_bottleneck, keep_why=None):
    """keep_why — необязательный словарь {индекс этапа: причина}, куда записывается, почему этап с сигналом
    оставлен без изменений (нужно вердикту, в ответ не попадает)."""
    s = f["step"]
    action, policy, role = s["action_type"], s["automation_policy"], s["role"]
    codes = {x["code"] for x in signals}
    waiting_sig = "waiting_bottleneck" in codes
    error_sig = next((x for x in signals if x["code"] == "high_error_rate"), None)
    work_sig = bool(codes & {"routine_manual_work", "high_active_share"})
    p, w, hours, cost = f["p"], f["w"], f["hours"], f["cost"]
    volume = totals["volume"]
    steps = process["steps"]
    next_name = steps[f["index"] + 1]["name"] if f["index"] + 1 < len(steps) else None
    action_ru = ACTION_NAME[action]
    scale = (f"{ru(p)} мин на экземпляр" + (f" ({ru(f['active_share'])}% активного времени процесса)" if f["active_share"] is not None else "")
             + f"; {_volume_phrase(volume)} это {ru(hours)} ч и {ru(cost)} ₽ условных трудозатрат")
    checks = _checks(f, st)
    min_h = D(st["min_monthly_hours"])

    tech, cue_note, rejected, dropped = None, None, None, None
    if policy != "manual_only" and not f["automated"] and material and (work_sig or error_sig):
        tech, cue_note, rejected = _choose_technology(action, policy, f["cues"], volume, st)

    # Множитель и нижняя граница времени проверки человеком
    factor, floor = None, None
    if tech is not None:
        assist = policy == "human_review" or tech in HUMAN_CHECK_TECH
        factor = D(str(DEFAULT_PROCESSING_FACTORS[(action, tech)]))
        if assist:
            floor_min = D(st["min_human_check_min"])
            if CTX.multiply(p, factor) < floor_min:
                raised = _ceil2(CTX.divide(floor_min, p)) if p else D(1)
                if raised >= 1:
                    dropped = {"technology": tech,
                               "reason": f"После внедрения у человека осталась бы проверка не короче {ru(floor_min)} мин, "
                                         f"а весь этап занимает {ru(p)} мин — экономии не остаётся."}
                    tech, factor = None, None
                else:
                    factor, floor = raised, floor_min

    rec = {"kind": "keep", "technology": "none", "problem": "", "rationale": "", "arguments": [],
           "alternatives_rejected": [], "limitations": [], "risks": [], "human_control": None, "policy_note": "",
           "effect_hypothesis": {"processing_factor": None, "processing_assumption": None,
                                 "waiting_factor": None, "waiting_assumption": None, "status": "hypothesis",
                                 "processing_floor_min": None}}

    if policy == "manual_only":
        rec["policy_note"] = ("Политика «только вручную»: этап выполняет человек (ручное выполнение), активное время не "
                              "сокращается. Менять можно только ожидание — отдельной организационной гипотезой.")
    elif policy == "human_review":
        rec["policy_note"] = ("Политика «только с проверкой человеком»: технология только готовит результат, подтверждает его человек "
                              "(см. human_control).")
    else:
        rec["policy_note"] = "Политика «автоматизация допустима»: автоматизация возможна, но не обязательна — предлагается только при существенном сигнале."

    problem_parts = [f"{x['title']} — {x['evidence']}" for x in signals]
    if main_bottleneck and waiting_sig:
        problem_parts.insert(0, f"Главное узкое место процесса — ожидание {ru(w)} мин, {ru(f['cycle_share'])}% "
                                f"всего времени цикла ({ru(totals['c'])} мин)")
    problem_text = ("; ".join(problem_parts) + ".") if problem_parts else ""

    if tech is not None:
        # ---------------- автоматизация / поддержка
        t = _tech_text(tech, action, {"cue_note": cue_note,
                                      "err_high": bool(error_sig and error_sig["severity"] == "high"),
                                      "err_text": pct_ru(f["err"]) if f["err"] is not None else ""})
        assist = policy == "human_review" or tech in HUMAN_CHECK_TECH
        rec["kind"] = "assist" if assist else "automate"
        rec["technology"] = tech
        rec["problem"] = problem_text
        policy_clause = ("Политика «автоматизация допустима» это разрешает." if policy == "allow"
                         else "Политика «только с проверкой человеком» соблюдена: результат подтверждает человек.")
        rec["rationale"] = f"{t['fit']} {policy_clause}"
        args = [f"Масштаб: {scale}."]
        when_idx = 1 if (tech == "ocr_llm_human_review" and "scan" not in f["cues"]) else 0
        args.append(f"Технология «{TECHNOLOGY_BY_ID[tech]['name']}» подходит для типа «{action_ru}», когда "
                    f"{TECHNOLOGY_BY_ID[tech]['suitable_when'][when_idx]}.")
        relevant = [w_ for g in CUE_GROUPS_BY_TECHNOLOGY.get(tech, ()) for w_ in f["cues"].get(g, [])]
        if s.get("description") and (relevant or cue_note):
            args.append(f"Описание этапа: «{_quote(s['description'])}» — "
                        + (f"{cue_note}. " if cue_note else f"{'ключевые слова' if len(relevant) > 1 else 'ключевое слово'} "
                                                             f"{', '.join('«' + x + '»' for x in relevant)} "
                                                             f"{'согласуются' if len(relevant) > 1 else 'согласуется'} с выбором. ")
                        + "Это слабый признак: основа выбора — тип действия и цифры этапа.")
        if error_sig:
            # Тот же порог, что сработал в сигнале: высокая доля — error_rate_high, заметная — error_rate_medium.
            args.append(f"Доля ошибок {pct_ru(f['err'])} ≥ порога {pct_ru(D(str(error_sig['threshold'])))}: {t['error_how']}. "
                        "Ошибки — диагностический признак и в расчёт трудозатрат не входят.")
        if "high_active_share" in codes:
            args.append(f"Этап занимает {ru(f['active_share'])}% активного времени процесса — изменение заметно для процесса в целом.")
        rec["arguments"] = args
        rec["alternatives_rejected"] = t["alternatives"]
        rec["limitations"] = list(t["limitations"])
        rec["risks"] = t["risks"]
        if assist:
            rec["human_control"] = _human_control(tech, s, next_name)
        new_p = CTX.multiply(p, factor)
        saved_h = CTX.divide(CTX.multiply(volume, CTX.subtract(p, new_p)), SIXTY)
        if saved_h < SMALL_EFFECT_HOURS_MULTIPLIER * min_h:
            rec["limitations"].append(
                f"Эффект невелик: по гипотезе {ru(saved_h)} ч/мес ({ru(CTX.multiply(saved_h, totals['rate']))} ₽/мес "
                f"валовой экономии) — меньше {ru(SMALL_EFFECT_HOURS_MULTIPLIER * min_h)} ч/мес. Внедрять имеет смысл "
                "штатными средствами или вместе с соседними изменениями, а не отдельным проектом.")
        basis = FACTOR_BASIS[(action, tech)]
        floor_note = ""
        if floor is not None:
            floor_note = (f" Множитель поднят с ×{ru(D(str(DEFAULT_PROCESSING_FACTORS[(action, tech)])))} до ×{ru(factor)}: "
                          f"проверка человеком не короче {ru(floor)} мин (порог min_human_check_min).")
        rec["effect_hypothesis"]["processing_factor"] = float(factor)
        rec["effect_hypothesis"]["processing_floor_min"] = out(floor) if floor is not None else None
        rec["effect_hypothesis"]["processing_assumption"] = _clip(
            f"Гипотеза: активное время {ru(p)} → {ru(new_p)} мин (×{ru(factor)}). Основание: {basis}.{floor_note} "
            + FACTOR_NOTE)
    elif policy == "manual_only":
        # ---------------- ручной этап по политике
        rec["technology"] = "manual"
        would = _choose_technology(action, "allow", f["cues"], None, st)[0] if action != "approval" else None
        if would:
            rec["alternatives_rejected"].append({"technology": would,
                                                 "reason": f"Запрещено политикой «только вручную»: этап «{action_ru}» выполняет человек."})
        rec["alternatives_rejected"].append({"technology": "llm_assistant",
                                             "reason": "Подсказки модели при выполнении этапа — тоже автоматизация выполнения; политика «только вручную» её исключает."})
        rec["kind"] = "organizational" if (waiting_sig or error_sig) else "keep"
        rec["problem"] = problem_text or "Существенных сигналов нет."
        rec["arguments"] = [f"Масштаб: {scale}.", "Проверки порогов: " + "; ".join(checks) + "."]
        rec["limitations"] = ["Активное время ручного этапа в модели не меняется; оптимизация самого ручного действия "
                              "(чек-листы, обучение) не оценивается."]
    elif f["automated"] and not waiting_sig and not error_sig:
        # ---------------- уже автоматизировано или работы нет
        rec["technology"] = "none"
        if p == 0 and w == 0:
            rec["problem"] = ("У этапа нулевые времена (0 мин работы и 0 мин ожидания) — оптимизировать нечего. "
                              "Если это пропуск в данных, заполните фактические значения.")
        elif f["automated_reason"] == "role":
            rec["problem"] = (f"Проблем нет: этап выполняет «{role}», {ru(p)} мин на экземпляр, ожидание {ru(w)} мин, "
                              f"доля ошибок {pct_ru(f['err']) if f['err'] is not None else 'не указана'}.")
        else:
            rec["problem"] = f"Проблем нет: ручной работы почти нет — {ru(p)} мин на экземпляр, {ru(hours)} ч/мес."
        rec["arguments"] = ["Проверки порогов: " + "; ".join(checks) + "."]
        if f["automated_reason"] == "role" and hours >= min_h:
            rec["arguments"].append(f"Минуты роли «{role}» — машинное время: в учебном калькуляторе они дают {ru(hours)} ч/мес "
                                    "условных трудозатрат, но это не работа сотрудников, и новая технология их не сократит.")
        rec["alternatives_rejected"] = [{"technology": "rules_api",
                                         "reason": "Дополнительная автоматизация не даст эффекта: ручной работы на этапе нет."},
                                        {"technology": "llm_assistant",
                                         "reason": "Языковая модель на работающем детерминированном этапе усложнит его без пользы."}]
        rec["limitations"] = (["Модель видит только поля процесса; сбои и ручные обходы существующей автоматизации "
                               "подтверждаются мониторингом."] if f["automated_reason"] == "role" else
                              ["Модель видит только поля процесса; если время этапа занижено в данных, вывод нужно пересмотреть."])
    else:
        # ---------------- нет оснований для технологии: keep или организационные меры
        rec["technology"] = "none" if f["automated"] else "manual"
        rec["kind"] = "organizational" if (waiting_sig or error_sig) else "keep"
        rec["problem"] = problem_text or "Существенных сигналов нет."
        rec["arguments"] = [f"Масштаб: {scale}.", "Проверки порогов: " + "; ".join(checks) + "."]
        if action == "approval":
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Автоутверждение не предлагается: за решение отвечает уполномоченное лицо."})
        elif action == "other":
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Тип действия «Прочее» не говорит, из чего состоит работа; без этого выбор технологии был бы угадыванием."})
            if f["cues"] and s.get("description"):
                found = sorted({x for v in f["cues"].values() for x in v})
                rec["arguments"].append(f"В описании есть слабые признаки ({', '.join('«' + x + '»' for x in found)}), но для "
                                        "типа «Прочее» их недостаточно: этап стоит разложить на операции, после чего "
                                        "выбор технологии можно повторить.")
        elif f["automated_reason"] == "role":
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Этап уже выполняет сервис; новая технология не нужна — нужна доработка существующей."})
        elif f["automated"]:
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": f"Ручной работы на этапе почти нет ({ru(p)} мин на экземпляр, {ru(hours)} ч/мес): "
                                                           "автоматизировать нечего, нужен разбор причин сигнала."})
        elif rejected is not None:
            rec["alternatives_rejected"].append(rejected)
        elif dropped is not None:
            rec["alternatives_rejected"].append(dropped)
        else:
            would = _choose_technology(action, policy, f["cues"], None, st)[0]
            if not material:
                fac = DEFAULT_PROCESSING_FACTORS.get((action, would))
                pot = (CTX.divide(CTX.multiply(volume, CTX.multiply(p, CTX.subtract(D(1), D(str(fac))))), SIXTY)
                       if fac is not None else None)
                if hours < min_h:
                    reason = f"Трудозатраты этапа {ru(hours)} ч/мес < порога {ru(min_h)} ч/мес"
                    if pot is not None:
                        reason += f": даже при множителе ×{ru(D(str(fac)))} экономия составила бы {ru(pot)} ч/мес"
                    reason += " — отдельное изменение не оправдано."
                else:
                    reason = (f"Операция короткая ({ru(p)} мин < порога {ru(st['min_processing_min'])} мин), а {ru(hours)} ч/мес "
                              f"< порога крупного этапа {ru(st['high_monthly_hours'])} ч/мес: отдельным кандидатом этап не "
                              "считается.")
                    if pot is not None:
                        reason += (f" Потенциал (до {ru(pot)} ч/мес при ×{ru(D(str(fac)))}) стоит учесть, если будут "
                                   "автоматизироваться соседние этапы.")
            else:
                reason = "Сигналов по объёму работы нет — оснований для автоматизации недостаточно."
            rec["alternatives_rejected"].append({"technology": would or "rules_api", "reason": reason})
        if not any(a["technology"] == "llm_assistant" for a in rec["alternatives_rejected"]):
            rec["alternatives_rejected"].append({"technology": "llm_assistant", "reason": (
                "Сигналы этапа — очередь или ошибки, а не объём текстовой работы: языковая модель их не устраняет."
                if signals else "Языковая модель без существенного сигнала — технология ради технологии.")})
        rec["limitations"] = ["Модель видит только поля процесса; проблемы вне данных (качество результата, "
                              "удовлетворённость клиентов) не оцениваются."]

    # ---------------- ожидание: только при сигнале, отдельным допущением
    if waiting_sig:
        # P15: один организационный множитель независимо от технологии; меры перечисляются явно.
        wf = D(str(WAITING_FACTOR))
        new_w = CTX.multiply(w, wf)
        measures = _waiting_measures(f, action)
        basis = WAITING_BASIS_SERVICE if f["automated_reason"] == "role" else WAITING_BASIS_MANUAL
        tech_clause = ""
        if rec["kind"] in ("automate", "assist"):
            tech_clause = (f" Технология «{TECHNOLOGY_BY_ID[rec['technology']]['name']}» меняет только активное время; "
                           "на ожидание она в этой гипотезе не влияет.")
        rec["effect_hypothesis"]["waiting_factor"] = float(wf)
        rec["effect_hypothesis"]["waiting_assumption"] = _clip(
            f"Гипотеза: ожидание {ru(w)} → {ru(new_w)} мин (×{ru(wf)}) за счёт организационных мер: "
            f"{', '.join(measures)}. Основание: {basis}. {WAITING_NOT_FROM_TECHNOLOGY}.{tech_clause} Это изменение "
            "очереди, а не автоматизация выполнения этапа; оно не следует из сокращения активной работы и "
            "подтверждается отдельным замером времени в очереди до и после.")
        if f["ratio"] is not None and f["ratio"] >= D(st["high_wait_to_work_ratio"]):
            relation = f" {_times(f['ratio'])} больше активной работы ({ru(p)} мин)"
            cause = "соотношение указывает на очередь к исполнителю, а не на трудоёмкость этапа; причину подтверждает замер"
        elif f["ratio"] is not None:
            relation = f" при {ru(p)} мин работы"
            cause = ("это крупнейший вклад в ожидание процесса; причину (очередь, пакетная обработка, ожидание данных) "
                     "нужно установить замером")
        else:
            relation = " при нулевой активной работе"
            cause = "это чистый простой между этапами"
        if f["automated_reason"] == "role":
            cause = "у сервиса это обычно пакетное расписание запуска или очередь интеграции"
        org_text = (f"Ожидание {ru(w)} мин{relation} и составляет {ru(f['waiting_share'])}% ожидания процесса: {cause}.")
        if rec["kind"] == "organizational":
            base = f"Организационные меры, а не автоматизация этапа: {', '.join(measures)}. "
            if action == "approval":
                base += "Решение остаётся за ответственным лицом; автоутверждение не предлагается. "
            rec["rationale"] = base + org_text
            if f["automated_reason"] == "role":
                rec["risks"] = [{"title": "Нагрузка на смежные системы при обработке по событию", "level": "medium",
                                 "mitigation": "Нагрузочный тест и ограничение частоты вызовов; сохранение пакетного режима как резервного."}]
            else:
                rec["risks"] = [{"title": "Формальный SLA без изменения загрузки исполнителя", "level": "medium",
                                 "mitigation": "Замер очереди до и после, эскалация просрочек руководителю, пересмотр распределения нагрузки."},
                                {"title": "Снижение качества решения из-за давления сроков",
                                 "level": "medium" if action in ("approval", "expert_judgment") else "low",
                                 "mitigation": "SLA на взятие в работу, а не на само решение; право исполнителя запросить продление с обоснованием."}]
        else:
            rec["arguments"].append(org_text + " Сокращение ожидания оформлено отдельным допущением.")
    if error_sig and rec["kind"] == "organizational":
        if f["automated_reason"] == "role":
            err_text = (f"Доля ошибок {pct_ru(f['err'])} ≥ порога у автоматического этапа — это дефект существующей "
                        "автоматизации: разбор отклонённых случаев, корректировка правил или настроек, контрольная "
                        "выборка результатов. Новая технология не нужна.")
            risk = {"title": "Ошибки автоматики уходят на следующие этапы", "level": error_sig["severity"],
                    "mitigation": "Классификация ошибок по причинам, регрессионные тесты после корректировки, мониторинг доли ошибок."}
        else:
            if policy == "manual_only":
                why = "политика «только вручную»"
            elif not material:
                why = "трудозатраты ниже порога существенности"
            elif rejected is not None:
                why = ("модель отклонена — см. альтернативы" if rejected["technology"] == "classic_ml"
                       else "технология отклонена — см. альтернативы")
            elif dropped is not None:
                why = "после проверки человеком экономии не остаётся"
            elif action == "other":
                why = "тип «Прочее» — сначала нужна декомпозиция этапа"
            elif action == "approval":
                why = "решение остаётся за ответственным лицом"
            else:
                why = "для типа действия нет обоснованной технологии"
            err_text = (f"Доля ошибок {pct_ru(f['err'])} ≥ порога: разбор причин ошибок, чек-лист этапа и выборочный "
                        f"контроль «четырёх глаз»; автоматизация не предлагается ({why}).")
            risk = {"title": "Повторение ошибок без изменения порядка работы", "level": error_sig["severity"],
                    "mitigation": "Классификация ошибок по причинам, чек-лист, выборочная повторная проверка."}
        rec["rationale"] = (rec["rationale"] + " " + err_text).strip()
        rec["risks"] = rec["risks"] + [risk]

    if rec["kind"] == "keep" and signals:
        if policy == "manual_only":
            why = "политика «только вручную» запрещает автоматизацию выполнения, а сигнала по ожиданию или ошибкам нет"
        elif action == "approval":
            why = "для согласования автоутверждение не предлагается, а сигнала по ожиданию или ошибкам нет"
        elif action == "other":
            why = "тип действия «Прочее» не даёт оснований для выбора технологии"
        elif rejected is not None:
            why = rejected["reason"][0].lower() + rejected["reason"][1:].rstrip(".")
        elif dropped is not None:
            why = "после проверки человеком экономии не остаётся"
        else:
            why = "оснований для конкретной технологии недостаточно"
        if keep_why is not None:
            keep_why[f["index"]] = why
        rec["rationale"] = (f"Сигнал есть ({'; '.join(x['evidence'] for x in signals)}), но изменения не предлагаются: "
                            f"{why}. Этап стоит разобрать с владельцем процесса.")
        rec["risks"] = [{"title": "Трудоёмкий этап остаётся без изменений", "level": "medium",
                         "mitigation": "Разбор этапа с владельцем процесса: декомпозиция действия, стандартизация, обучение."}]
    elif rec["kind"] == "keep" and p == 0 and w == 0:
        rec["rationale"] = "Изменения не требуются: у этапа нулевые времена, ни один порог не может быть превышен."
        rec["risks"] = [{"title": "Нули — пропуск в данных, а не реальное время", "level": "medium",
                         "mitigation": "Сверить время этапа с регламентом или замером и повторить анализ."}]
    elif rec["kind"] == "keep":
        why = "; ".join(_why_no_signal(f, st))
        prefix = "Изменения не требуются (этап остаётся ручным по политике «только вручную»): " if policy == "manual_only" \
            else "Изменения не требуются: "
        rec["rationale"] = prefix + why + "."
        rec["risks"] = [{"title": "Проблема вне данных процесса останется незамеченной", "level": "low",
                         "mitigation": "Периодический пересмотр по фактическим замерам времени и ошибок."}]
    if rec["kind"] == "organizational" and not rec["rationale"]:
        rec["rationale"] = "Организационные меры по сигналам этапа."

    rec["rationale"] = _clip(rec["rationale"])
    eh = rec["effect_hypothesis"]
    new_p = CTX.multiply(p, D(str(eh["processing_factor"]))) if eh["processing_factor"] is not None else p
    new_w = CTX.multiply(w, D(str(eh["waiting_factor"]))) if eh["waiting_factor"] is not None else w
    saved_h = CTX.divide(CTX.multiply(volume, CTX.subtract(p, new_p)), SIXTY)
    eh["processing_min_after"] = out(new_p)
    eh["waiting_min_after"] = out(new_w)
    eh["monthly_labor_hours_saved"] = out(saved_h)
    eh["gross_labor_saving_rub_per_month"] = out(CTX.multiply(saved_h, totals["rate"]))
    return rec


def _override(step, rec):
    o = {"step_id": step["step_id"], "technology": rec["technology"], "rationale": rec["rationale"]}
    eh = rec["effect_hypothesis"]
    if eh["processing_factor"] is not None:
        o["processing_factor"] = eh["processing_factor"]
        o["processing_assumption"] = eh["processing_assumption"]
    if eh["waiting_factor"] is not None:
        o["waiting_factor"] = eh["waiting_factor"]
        o["waiting_assumption"] = eh["waiting_assumption"]
    if rec["human_control"]:
        o["human_control"] = _clip(rec["human_control"])
    return o


# ------------------------------------------------------------------ точка входа

def analyze(process, settings):
    """process — провалидированный процесс, settings — применённые пороги. Вход не изменяется."""
    facts, totals = _facts(process, settings)
    evaluated = []
    for f in facts:
        signals, material = _signals(f, settings, totals)
        signals.sort(key=lambda x: SEVERITY_ORDER[x["severity"]])
        evaluated.append((f, signals, material))

    waiting_candidates = [(f["w"], -f["index"], f["index"]) for f, sig, _ in evaluated
                          if any(x["code"] == "waiting_bottleneck" for x in sig)]
    main_idx = max(waiting_candidates)[2] if waiting_candidates else None

    steps_out, overrides, keep_why = [], [], {}
    for f, signals, material in evaluated:
        s = f["step"]
        rec = _recommend(f, signals, material, settings, totals, process, f["index"] == main_idx, keep_why)
        steps_out.append({
            "step_id": s["step_id"], "index": f["index"], "name": s["name"],
            "main_bottleneck": f["index"] == main_idx,
            "facts": {
                "processing_min": out(f["p"]), "waiting_min": out(f["w"]),
                "error_rate": out(f["err"]) if f["err"] is not None else None,
                "error_rate_display": pct_ru(f["err"]) if f["err"] is not None else "нет данных",
                "active_share_pct": out(f["active_share"], 2) if f["active_share"] is not None else None,
                "waiting_share_pct": out(f["waiting_share"], 2) if f["waiting_share"] is not None else None,
                "cycle_share_pct": out(f["cycle_share"], 2) if f["cycle_share"] is not None else None,
                "wait_to_work_ratio": out(f["ratio"], 2) if f["ratio"] is not None else None,
                "monthly_labor_hours": out(f["hours"], 2), "monthly_labor_cost_rub": out(f["cost"], 2),
                "already_automated": f["automated"],
                "automated_reason": f["automated_reason"],
                "role": s["role"], "action_type": s["action_type"], "automation_policy": s["automation_policy"],
                "material": material,
            },
            "signals": signals,
            "recommendation": rec,
        })
        overrides.append(_override(s, rec))

    scenario = {
        # Лимит строк схемы — 200 символов: длинный process_id обрезается, иначе сценарий не пройдёт /calculate.
        "scenario_id": ("SUGGESTED-" + process["process_id"])[:SCENARIO_ID_MAX],
        "process_id": process["process_id"],
        "name": "Предлагаемый сценарий по правилам анализа",
        "note": ("Сформирован правилами анализа. Все множители — гипотезы до пилота, а не измеренные эффекты; "
                 "ожидание меняется только по отдельным организационным допущениям. Исходный As-Is не изменяется."),
        "step_overrides": overrides,
    }
    effect = calc.compute(process, scenario)
    priority = _implementation_priority(steps_out, totals)
    verdict = _verdict(process, steps_out, facts, totals, settings, effect, priority, keep_why)
    return {
        "engine": dict(ENGINE),
        "settings": dict(settings),
        "as_is": calc.kpi_out(calc.as_is_values(process)),
        "steps": steps_out,
        "verdict": verdict,
        "suggested_scenario": scenario,
        "implementation_priority": priority,
        "suggested_effect": {"to_be": effect["to_be"], "delta": effect["delta"],
                             "status": "hypothesis",
                             "note": "Расчёт по предлагаемому сценарию; все множители — гипотезы до пилота. "
                                     "Деньги — условная валовая экономия трудозатрат, не ROI."},
    }


def _implementation_priority(steps_out, totals):
    """Приоритет внедрения: этапы с технологией по вкладу в экономию и признаки одной программы внедрения."""
    rules = PROGRAM_RULES
    n = totals["n"]
    tech_steps = [x for x in steps_out if x["recommendation"]["kind"] in ("automate", "assist")]
    total = calc.dsum(D(str(x["recommendation"]["effect_hypothesis"]["gross_labor_saving_rub_per_month"]))
                      for x in tech_steps) if tech_steps else ZERO
    ranked = sorted(tech_steps, key=lambda x: (-D(str(x["recommendation"]["effect_hypothesis"]["gross_labor_saving_rub_per_month"])),
                                               -D(str(x["recommendation"]["effect_hypothesis"]["monthly_labor_hours_saved"])),
                                               x["index"]))
    top_n = rules["start_with_top_n"]
    items = []
    for rank, x in enumerate(ranked, 1):
        eh = x["recommendation"]["effect_hypothesis"]
        rub = D(str(eh["gross_labor_saving_rub_per_month"]))
        items.append({
            "rank": rank, "step_id": x["step_id"], "name": x["name"],
            "technology": x["recommendation"]["technology"],
            "technology_name": TECHNOLOGY_BY_ID[x["recommendation"]["technology"]]["name"],
            "monthly_labor_hours_saved": eh["monthly_labor_hours_saved"],
            "gross_labor_saving_rub_per_month": eh["gross_labor_saving_rub_per_month"],
            "share_of_saving_pct": out(CTX.multiply(CTX.divide(rub, total), HUNDRED), 2) if total > 0 else None,
            "start_with": rank <= top_n,
        })
    programs = []
    by_tech = {}
    for x in tech_steps:
        by_tech.setdefault(x["recommendation"]["technology"], []).append(x)
    for tech, group in by_tech.items():
        idx = sorted(x["index"] for x in group)
        run = best = 1
        for a, b in zip(idx, idx[1:]):
            run = run + 1 if b == a + 1 else 1
            best = max(best, run)
        count = len(group)
        share = CTX.multiply(CTX.divide(D(count), D(n)), HUNDRED)
        reasons = []
        if count >= rules["min_steps_same_technology"]:
            reasons.append("many_steps")
        if count >= rules["min_steps_for_share_rule"] and share >= rules["min_share_same_technology_pct"]:
            reasons.append("large_share")
        if best >= rules["min_adjacent_same_technology"]:
            reasons.append("adjacent_chain")
        if not reasons:
            continue
        saving = calc.dsum(D(str(x["recommendation"]["effect_hypothesis"]["gross_labor_saving_rub_per_month"])) for x in group)
        programs.append({"technology": tech, "technology_name": TECHNOLOGY_BY_ID[tech]["name"],
                         "step_ids": [x["step_id"] for x in sorted(group, key=lambda x: x["index"])],
                         "steps_count": count, "share_of_steps_pct": out(share, 2), "longest_adjacent_run": best,
                         "triggers": reasons, "gross_labor_saving_rub_per_month": out(saving, 2),
                         # этапы программы с наибольшим вкладом (items уже упорядочены по вкладу)
                         "start_with": [it["step_id"] for it in items if it["technology"] == tech][:top_n]})
    return {
        "status": "hypothesis",
        "technology_steps": len(tech_steps),
        "total_gross_labor_saving_rub_per_month": out(total, 2),
        "start_with": [it["step_id"] for it in items[:top_n]],
        "items": items,
        "programs": programs,
        "rules": dict(rules),
        "note": ("Порядок — по вкладу этапа в условную валовую экономию трудозатрат (гипотеза до пилота). Эффекты этапов "
                 "суммируются как гипотеза; начинать стоит с этапов с наибольшим вкладом и проверять множители замером."),
    }


def _program_observations(priority):
    obs = []
    for prog in priority["programs"]:
        top = [it for it in priority["items"] if it["step_id"] in prog["start_with"]]
        top_text = ", ".join(f"«{it['name']}» ({ru(D(str(it['gross_labor_saving_rub_per_month'])))} ₽/мес)" for it in top)
        count = prog["steps_count"]
        chain = (f", подряд до {prog['longest_adjacent_run']} {_plural(prog['longest_adjacent_run'], 'этапа', 'этапов', 'этапов')}"
                 if "adjacent_chain" in prog["triggers"] else "")
        obs.append(
            f"Технология «{prog['technology_name']}» предложена для {count} "
            f"{_plural(count, 'этапа', 'этапов', 'этапов')} ({ru(D(str(prog['share_of_steps_pct'])))}% этапов процесса{chain}). "
            f"Это одна программа внедрения для цепочки этапов, а не {count} отдельных проектов: эффект по этапам "
            f"({ru(D(str(prog['gross_labor_saving_rub_per_month'])))} ₽/мес условной валовой экономии до затрат на "
            "внедрение) суммируется как гипотеза и подтверждается пилотом. Начинать стоит с 2–3 этапов с наибольшим "
            f"вкладом в экономию: {top_text}.")
    return obs


def _observations(steps_out, facts, totals, st, priority=None):
    """Наблюдения уровня процесса: структура цикла, распределённое ожидание, ограничения политик."""
    obs = []
    n = totals["n"]
    if totals["c"] > 0 and totals["w"] > 0:
        wshare = CTX.multiply(CTX.divide(totals["w"], totals["c"]), HUNDRED)
        has_wait = any(sg["code"] == "waiting_bottleneck" for x in steps_out for sg in x["signals"])
        top = max(facts, key=lambda f: (f["w"], -f["index"]))
        material_wait = totals["w"] >= D(st["min_waiting_min"])
        if (wshare >= 50 and not has_wait and n > 1 and material_wait
                and top["waiting_share"] < D(st["min_waiting_share_pct"])):
            obs.append(f"Ожидание — {ru(wshare)}% цикла ({ru(totals['w'])} из {ru(totals['c'])} мин), но распределено по "
                       f"этапам: наибольший вклад одного этапа {ru(top['waiting_share'])}% («{top['step']['name']}») < "
                       f"минимального вклада {ru(st['min_waiting_share_pct'])}%. Выраженного узкого места нет; потери, "
                       "вероятно, на передачах между этапами — это вопрос маршрута процесса (вне базового To-Be без "
                       "изменения графа), а не мер по отдельному этапу.")
        elif wshare >= 50 and material_wait and has_wait:
            obs.append(f"Ожидание — {ru(wshare)}% цикла ({ru(totals['w'])} из {ru(totals['c'])} мин): на срок исполнения "
                       "сильнее влияют меры по очереди, чем сокращение активной работы.")
    if priority is not None:
        obs.extend(_program_observations(priority))
    manual = sum(1 for f in facts if f["step"]["automation_policy"] == "manual_only")
    if manual == n and n > 1:
        obs.append(f"Все {n} этапов выполняются только вручную: технологии выполнения не применимы по политике, возможны только "
                   "организационные меры по очереди и качеству.")
    return obs


def _process_issues(steps_out, facts, totals, st):
    """Проблемы уровня процесса, которые не видны по отдельным этапам. Новых порогов нет: используются
    min_waiting_min, min_waiting_share_pct и high_monthly_hours. → [(короткая формулировка, наблюдение | None)]."""
    issues = []
    n = totals["n"]
    # 1. Ожидание — большая часть цикла, но размазано по этапам (то же условие, что у наблюдения в _observations).
    if totals["c"] > 0 and totals["w"] > 0 and n > 1:
        wshare = CTX.multiply(CTX.divide(totals["w"], totals["c"]), HUNDRED)
        has_wait = any(sg["code"] == "waiting_bottleneck" for x in steps_out for sg in x["signals"])
        top = max(facts, key=lambda f: (f["w"], -f["index"]))
        if (wshare >= 50 and not has_wait and totals["w"] >= D(st["min_waiting_min"])
                and top["waiting_share"] < D(st["min_waiting_share_pct"])):
            issues.append((f"ожидание — {ru(wshare)}% цикла ({ru(totals['w'])} из {ru(totals['c'])} мин), оно распределено "
                           "по этапам без выраженного узкого места", None))
    # 2. Ручная работа, которую можно менять, по отдельности ниже порогов, а в сумме — крупный объём.
    #    Не считаются: этапы сервиса, политика «только вручную», согласование и экспертная оценка (ответственные решения).
    big_h = D(st["high_monthly_hours"])
    group = [f for f, x in zip(facts, steps_out)
             if f["automated_reason"] != "role" and f["step"]["automation_policy"] != "manual_only"
             and f["step"]["action_type"] not in ("approval", "expert_judgment")
             and x["recommendation"]["kind"] == "keep"]
    hours = calc.dsum(f["hours"] for f in group) if group else ZERO
    if group and hours > 0 and hours >= big_h:
        k = len(group)
        short = (f"ручная работа {k} {_plural(k, 'этапа', 'этапов', 'этапов')} без отдельного предложения в сумме даёт "
                 f"{ru(hours)} ч/мес ≥ порога крупного этапа {ru(big_h)} ч/мес")
        names = [f"«{f['step']['name']}»" for f in group]
        shown = ", ".join(names[:6]) + (f" и ещё {len(names) - 6}" if len(names) > 6 else "")
        obs = (f"Ручная работа, для которой не предложено изменений, в сумме даёт {ru(hours)} ч/мес ≥ порога крупного этапа "
               f"{ru(big_h)} ч/мес ({k} {_plural(k, 'этап', 'этапа', 'этапов')}: {shown}; этапы сервиса, политика «только "
               "вручную», согласование и экспертная оценка не считаются). Правила не подобрали для этой работы технологию "
               "(операция короткая, тип «Прочее» или проверка человеком не оставляет экономии), поэтому точечных "
               "предложений нет; её стоит разобрать целиком с владельцем процесса: объединение соседних операций одного "
               "исполнителя, декомпозиция этапов типа «Прочее», общий источник данных для однотипных действий. Это "
               "изменение маршрута процесса, а не множитель для отдельного этапа.")
        issues.append((short, obs))
    return issues


def _verdict(process, steps_out, facts, totals, st, effect, priority=None, keep_why=None):
    n = len(steps_out)
    flagged = [x for x in steps_out if x["signals"]]
    # Вердикт «предложены улучшения» — только если хотя бы для одного этапа что-то предложено (kind ≠ keep).
    proposed = [x for x in steps_out if x["recommendation"]["kind"] != "keep"]
    noted = [x for x in flagged if x["recommendation"]["kind"] == "keep"]  # сигнал есть, предложения нет
    keep_why = keep_why or {}
    automated = sum(1 for f in facts if f["automated_reason"] == "role")
    known_err = [(f["err"], f) for f in facts if f["err"] is not None]
    if known_err:
        max_err, max_f = max(known_err, key=lambda x: x[0])
        max_step = max_f["step"]
        if max_err < D(st["error_rate_medium"]):
            err_text = (f"Максимальная доля ошибок {pct_ru(max_err)} (этап «{max_step['name']}») ниже порога "
                        f"{pct_ru(D(st['error_rate_medium']))}.")
        else:
            err_text = (f"Максимальная доля ошибок {pct_ru(max_err)} (этап «{max_step['name']}») ≥ порога заметной доли "
                        f"{pct_ru(D(st['error_rate_medium']))}, но ниже порога высокой доли {pct_ru(D(st['error_rate_high']))}, "
                        f"а этап слишком мал для отдельной меры ({ru(max_f['p'])} мин, {ru(max_f['hours'])} ч/мес).")
    else:
        err_text = "Доля ошибок не указана ни для одного этапа (нет данных — сигнал не оценивается)."
    hours_total = CTX.divide(CTX.multiply(totals["volume"], totals["p"]), SIXTY)
    observations = _observations(steps_out, facts, totals, st, priority)
    if not proposed:
        issues = _process_issues(steps_out, facts, totals, st)
        observations = observations + [o for _, o in issues if o]
        title = "Изменения не требуются"
        auto_text = ("все этапы выполняет сервис" if automated == n else
                     f"{automated} {_of_steps(n)} уже выполняет сервис" if automated else "автоматизированных этапов нет")
        times_text = f"{ru(totals['p'])} мин работы и {ru(totals['w'])} мин ожидания на экземпляр, {auto_text}"
        noted_idx = {x["index"] for x in noted}
        if totals["p"] == 0 and totals["w"] == 0:
            summary = (f"У всех {n} этапов нулевые времена: оптимизировать нечего, доли и проценты не определены. "
                       "Если нули — пропуск в данных, заполните фактические времена и повторите анализ.")
            reasons = ["Активное время 0 мин и ожидание 0 мин на экземпляр — ни один порог не может быть превышен.",
                       err_text]
        else:
            if issues:
                title = "Изменения этапов не предлагаются, но есть проблемы уровня процесса"
                summary = (f"Отдельных этапов-кандидатов на изменение нет ({times_text}), поэтому предлагаемый To-Be "
                           f"совпадает с As-Is. Но назвать процесс эффективным нельзя: {'; '.join(i for i, _ in issues)}. "
                           "Это вопрос организации процесса в целом (маршрут, передачи между этапами, объединение "
                           "операций), а не технологии для отдельного этапа — см. наблюдения.")
            elif noted:
                k = len(noted)
                summary = (f"Процесс уже эффективен: {times_text}. Сигнал есть у {k} {_of_steps(n)}, но менять "
                           f"{'этот этап' if k == 1 else 'эти этапы'} нельзя или нечем (см. причины); остальные этапы "
                           "порогов не превышают. Технология без оснований была бы оптимизацией ради оптимизации, "
                           "поэтому предлагаемый To-Be совпадает с As-Is.")
            else:
                summary = (f"Процесс уже эффективен: {times_text}, ни один этап не превышает порогов. Технология без "
                           "сигнала была бы оптимизацией ради оптимизации, поэтому предлагаемый To-Be совпадает с As-Is.")
            max_w = max(facts, key=lambda f: (f["w"], -f["index"]))
            human = [f for f in facts if f["automated_reason"] != "role"]
            reasons = []
            for x in noted:
                sig = ", ".join(f"«{sg['title'].lower()}»" for sg in x["signals"])
                why = keep_why.get(x["index"], "оснований для конкретной технологии недостаточно")
                reasons.append(f"Этап «{x['name']}» ({x['step_id']}) заметен — {sig}: {x['signals'][0]['evidence']}. "
                               f"Изменения для него не предлагаются: {why}.")
            if human:
                max_p = max(human, key=lambda f: (f["p"], -f["index"]))
                if max_p["index"] not in noted_idx:
                    reasons.append(f"Самый трудоёмкий этап с участием человека — «{max_p['step']['name']}» "
                                   f"({ru(max_p['p'])} мин, {ru(max_p['hours'])} ч/мес): {_why_no_signal(max_p, st)[0]}.")
            if automated:
                svc_h = calc.dsum(f["hours"] for f in facts if f["automated_reason"] == "role")
                reasons.append(f"Этапы сервиса дают {ru(svc_h)} из {ru(hours_total)} ч/мес условных трудозатрат: это машинное "
                               "время, а не работа сотрудников, новая технология его не сократит.")
            if max_w["w"] < D(st["min_waiting_min"]):
                reasons.append(f"Наибольшее ожидание {ru(max_w['w'])} мин (этап «{max_w['step']['name']}») ниже порога "
                               f"узкого места {ru(st['min_waiting_min'])} мин.")
            else:
                reasons.append(f"Наибольшее ожидание {ru(max_w['w'])} мин (этап «{max_w['step']['name']}») не проходит "
                               "по вкладу в ожидание процесса и отношению ожидание/работа.")
            reasons.append(err_text)
        reasons.append(f"Уже автоматизировано этапов: {automated} из {n}.")
        reasons.extend(observations)
        return {"status": "no_changes_needed", "title": title,
                "summary": summary, "reasons": reasons, "observations": observations,
                "flagged_steps": [x["step_id"] for x in noted], "main_bottleneck_step_id": None}

    kinds = {}
    for x in flagged:
        kinds.setdefault(x["recommendation"]["kind"], []).append(x)
    reasons = []
    main = next((x for x in steps_out if x["main_bottleneck"]), None)
    for x in flagged:
        r = x["recommendation"]
        tech = TECHNOLOGY_BY_ID[r["technology"]]["name"]
        sig = ", ".join(sg["title"].lower() for sg in x["signals"])
        kind_ru = {"automate": "автоматизация", "assist": "технология с проверкой человеком",
                   "organizational": "организационные меры", "keep": "без изменений"}[r["kind"]]
        reasons.append(f"«{x['name']}» ({x['step_id']}): {sig} → {kind_ru}"
                       + (f" ({tech})" if r["kind"] in ("automate", "assist") else "")
                       + (f": {keep_why[x['index']]}" if r["kind"] == "keep" and x["index"] in keep_why else "") + ".")
    reasons.extend(observations)
    parts = [f"Сигналы найдены у {len(flagged)} {_of_steps(n)}"
             + (f", изменения предложены для {len(proposed)} из них." if noted else ".")]
    if main is not None:
        parts.append(f"Главное узкое место — ожидание на этапе «{main['name']}»: {ru(D(str(main['facts']['waiting_min'])))} мин, "
                     f"{ru(D(str(main['facts']['waiting_share_pct'])))}% всего ожидания; мера — "
                     + ("организационная." if main["recommendation"]["kind"] == "organizational"
                        else "технология плюс отдельное допущение по очереди."))
    auto = sorted(kinds.get("automate", []) + kinds.get("assist", []), key=lambda x: x["index"])
    if auto:
        names = [f"«{x['name']}»" for x in auto]
        shown = ", ".join(names[:6]) + (f" и ещё {len(names) - 6}" if len(names) > 6 else "")
        parts.append(f"Технологии предложены для {_of_steps(len(names))[3:]}: {shown}.")
    d, asis, tobe = effect["delta"], effect["as_is"], effect["to_be"]
    if d["active_reduction_percent"] is not None and D(str(d["active_saved_per_case_min"])) > 0:
        parts.append(f"Гипотеза предлагаемого сценария: активное время {ru(D(str(asis['active_minutes'])))} → "
                     f"{ru(D(str(tobe['active_minutes'])))} мин (−{ru(D(str(d['active_reduction_percent'])))}%), цикл "
                     f"{ru(D(str(asis['cycle_minutes'])))} → {ru(D(str(tobe['cycle_minutes'])))} мин, условная валовая "
                     f"экономия {ru(D(str(d['gross_labor_saving_rub_per_month'])))} ₽/мес до затрат на внедрение; "
                     "множители — стартовые допущения до пилота.")
    elif d["cycle_reduction_percent"] is not None and D(str(d["cycle_saved_per_case_min"])) > 0:
        parts.append(f"Активное время не меняется — все меры организационные, экономии трудозатрат нет. Гипотеза по "
                     f"очереди: цикл {ru(D(str(asis['cycle_minutes'])))} → {ru(D(str(tobe['cycle_minutes'])))} мин "
                     f"(−{ru(D(str(d['cycle_reduction_percent'])))}%) до подтверждения замером.")
    else:
        parts.append("Предлагаемый сценарий не меняет времена: найденные сигналы (ошибки, крупные ручные этапы) "
                     "требуют разбора причин с владельцем процесса, их эффект в минутах не оценивается.")
    return {"status": "improvements_suggested",
            "title": _verdict_title(kinds, len(proposed), n, len(noted)),
            "summary": " ".join(parts), "reasons": reasons, "observations": observations,
            "flagged_steps": [x["step_id"] for x in flagged],
            "main_bottleneck_step_id": main["step_id"] if main else None}


def _verdict_title(kinds, proposed, n, noted=0):
    """Счётчик заголовка — этапы, для которых что-то предложено; этап с сигналом без предложения считается отдельно."""
    tech = len(kinds.get("automate", [])) + len(kinds.get("assist", []))
    org = len(kinds.get("organizational", []))
    parts = []
    if tech:
        parts.append(f"технологии — {tech}")
    if org:
        parts.append(f"организационные меры — {org}")
    tail = f" ({', '.join(parts)})" if parts else ""
    if noted:
        return (f"Предложены улучшения: изменения у {proposed} {_of_steps(n)}{tail}; ещё у {noted} — сигнал без "
                "предложения")
    return f"Предложены улучшения: сигналы у {proposed} {_of_steps(n)}{tail}"


def effect_as(effect, key):
    return effect["as_is"][key + "_minutes"]
