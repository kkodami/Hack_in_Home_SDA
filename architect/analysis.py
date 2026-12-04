"""Движок анализа: факты → сигналы → рекомендация → предлагаемый сценарий → вердикт.

Только раскрытые правила (см. catalog.py и GET /api/v1/meta). Идентификаторы и названия
процессов в выборе не участвуют: всё выводится из числовых полей, типа действия, роли,
политики и (как слабый признак) ключевых слов описания этапа.
"""
from decimal import Decimal

from . import calc
from .calc import CTX, D, HUNDRED, SIXTY, ZERO, out, pct_ru, ru
from .catalog import (ACTION_NAME, AUTOMATED_ROLES, DEFAULT_PROCESSING_FACTORS, ENGINE, KEYWORDS,
                      NON_AUTOMATION_TECHNOLOGIES, ROUTINE_ACTIONS, TECHNOLOGY_BY_ID, WAITING_FACTOR_AUTOMATED,
                      WAITING_FACTOR_MANUAL)

MAX_TEXT = 2000
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _clip(text, limit=MAX_TEXT):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _cmp(value, threshold):
    return "≥" if value >= threshold else "<"


def _cues(description):
    text = (description or "").casefold()
    found = {}
    for group, words in KEYWORDS.items():
        hits = [w for w in words if w in text]
        if group == "structured" and "неструктур" in text:
            hits = [w for w in hits if w != "структурир"]
        if hits:
            found[group] = hits
    return found


def _quote(description):
    d = " ".join((description or "").split())
    return d if len(d) <= 160 else d[:159] + "…"


# ------------------------------------------------------------------ факты и сигналы

def _facts(process, settings):
    steps = process["steps"]
    volume, rate = D(process["monthly_volume"]), D(process["hourly_cost_rub"])
    total_p = calc.dsum(D(s["processing_min"]) for s in steps)
    total_w = calc.dsum(D(s["waiting_min"]) for s in steps)
    total_c = CTX.add(total_p, total_w)
    result = []
    for i, s in enumerate(steps):
        p, w = D(s["processing_min"]), D(s["waiting_min"])
        hours = CTX.divide(CTX.multiply(volume, p), SIXTY)
        cost = CTX.divide(CTX.multiply(CTX.multiply(volume, p), rate), SIXTY)
        role_key = s["role"].strip().casefold()
        if role_key in AUTOMATED_ROLES:
            reason = "role"
        elif p < 1:
            reason = "tiny_processing"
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
    totals = {"p": total_p, "w": total_w, "c": total_c, "volume": volume, "rate": rate}
    return result, totals


def _signals(f, st):
    s = f["step"]
    p, w, hours = f["p"], f["w"], f["hours"]
    min_p, min_h = D(st["min_processing_min"]), D(st["min_monthly_hours"])
    material = p >= min_p and hours >= min_h
    signals = []
    if s["action_type"] in ROUTINE_ACTIONS and not f["automated"] and material:
        sev = "low" if hours < 3 * min_h else ("medium" if hours < 10 * min_h else "high")
        signals.append({
            "code": "routine_manual_work", "severity": sev, "title": "Рутинная ручная работа",
            "evidence": (f"тип «{ACTION_NAME[s['action_type']]}», выполняет «{s['role']}»: {ru(p)} мин ≥ порога "
                         f"{ru(min_p)} мин, {ru(hours)} ч/мес ≥ порога {ru(min_h)} ч/мес"),
            "metric": "monthly_labor_hours", "value": out(hours, 4), "threshold": st["min_monthly_hours"]})
    share_thr = D(st["high_active_share_pct"])
    if f["active_share"] is not None and f["active_share"] >= share_thr and material:
        sev = "high" if f["active_share"] >= 2 * share_thr else "medium"
        signals.append({
            "code": "high_active_share", "severity": sev, "title": "Крупная доля активного времени",
            "evidence": (f"доля этапа в активном времени процесса {ru(f['active_share'])}% ≥ порога {ru(share_thr)}% "
                         f"({ru(p)} мин, {ru(hours)} ч/мес)"),
            "metric": "active_share_pct", "value": out(f["active_share"], 4), "threshold": st["high_active_share_pct"]})
    min_w = D(st["min_waiting_min"])
    ws_thr, ratio_thr = D(st["high_waiting_share_pct"]), D(st["high_wait_to_work_ratio"])
    by_share = f["waiting_share"] is not None and f["waiting_share"] >= ws_thr
    by_ratio = f["ratio"] is not None and f["ratio"] >= ratio_thr
    if f["p"] == 0 and w > 0 and w >= min_w:
        by_ratio = True  # ожидание при нулевой работе — отношение бесконечно
    if w >= min_w and (by_share or by_ratio):
        high = (f["waiting_share"] is not None and f["waiting_share"] >= 2 * ws_thr) or \
               (f["ratio"] is None and by_ratio) or (f["ratio"] is not None and f["ratio"] >= 3 * ratio_thr)
        parts = [f"ожидание {ru(w)} мин ≥ порога {ru(min_w)} мин"]
        if f["waiting_share"] is not None:
            parts.append(f"доля в суммарном ожидании {ru(f['waiting_share'])}% {_cmp(f['waiting_share'], ws_thr)} порога {ru(ws_thr)}%")
        parts.append(f"ожидание/работа = {ru(f['ratio'])} {_cmp(f['ratio'], ratio_thr)} порога {ru(ratio_thr)}"
                     if f["ratio"] is not None else "активной работы нет, ожидание/работа не ограничено")
        metric, value, thr = (("waiting_share_pct", f["waiting_share"], st["high_waiting_share_pct"]) if by_share
                              else ("wait_to_work_ratio", f["ratio"], st["high_wait_to_work_ratio"]))
        signals.append({
            "code": "waiting_bottleneck", "severity": "high" if high else "medium", "title": "Узкое место по ожиданию",
            "evidence": "; ".join(parts), "metric": metric,
            "value": out(value, 4) if value is not None else None, "threshold": thr})
    med, hi = D(st["error_rate_medium"]), D(st["error_rate_high"])
    if f["err"] is not None and f["err"] >= med and p >= min_p:
        sev = "high" if f["err"] >= hi else "medium"
        thr = hi if sev == "high" else med
        signals.append({
            "code": "high_error_rate", "severity": sev, "title": "Высокая доля ошибок",
            "evidence": f"доля ошибок {pct_ru(f['err'])} ≥ порога {pct_ru(thr)}",
            "metric": "error_rate", "value": out(f["err"], 6), "threshold": out(thr, 6)})
    return signals, material


def _checks(f, st, totals):
    """Все проверки этапа текстом — для объяснения «почему не меняем»."""
    p, w, hours = f["p"], f["w"], f["hours"]
    lines = [f"активное время {ru(p)} мин {_cmp(p, D(st['min_processing_min']))} порога {ru(st['min_processing_min'])} мин",
             f"трудозатраты {ru(hours)} ч/мес {_cmp(hours, D(st['min_monthly_hours']))} порога {ru(st['min_monthly_hours'])} ч/мес"]
    if f["active_share"] is not None:
        lines.append(f"доля в активном времени {ru(f['active_share'])}% {_cmp(f['active_share'], D(st['high_active_share_pct']))} "
                     f"порога {ru(st['high_active_share_pct'])}%")
    wl = f"ожидание {ru(w)} мин {_cmp(w, D(st['min_waiting_min']))} порога {ru(st['min_waiting_min'])} мин"
    if f["waiting_share"] is not None:
        wl += f" (доля в ожидании {ru(f['waiting_share'])}%"
        wl += f", ожидание/работа {ru(f['ratio'])})" if f["ratio"] is not None else ")"
    lines.append(wl)
    if f["err"] is None:
        lines.append("доля ошибок: нет данных (сигнал не оценивается)")
    else:
        lines.append(f"доля ошибок {pct_ru(f['err'])} {_cmp(f['err'], D(st['error_rate_medium']))} порога {pct_ru(D(st['error_rate_medium']))}")
    return lines


def _times(value):
    """«в 40 раз», «в 3 раза», «в 2,22 раза»."""
    if value != value.to_integral_value():
        return f"в {ru(value)} раза"
    n = int(value)
    word = "раза" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "раз"
    return f"в {ru(value)} {word}"


def _why_no_signal(f, st):
    """Решающие причины, по которым сигналов нет (без противоречий с перечнем проверок)."""
    p, w, hours = f["p"], f["w"], f["hours"]
    min_p, min_h = D(st["min_processing_min"]), D(st["min_monthly_hours"])
    reasons = []
    if f["automated"]:
        reasons.append(f"роль «{f['step']['role']}» означает автоматическую обработку" if f["automated_reason"] == "role"
                       else f"активное время {ru(p)} мин < 1 мин — ручной работы практически нет")
    if p < min_p or hours < min_h:
        failed = []
        if p < min_p:
            failed.append(f"активное время {ru(p)} мин < порога {ru(min_p)} мин")
        if hours < min_h:
            failed.append(f"трудозатраты {ru(hours)} ч/мес < порога {ru(min_h)} ч/мес")
        text = "работа несущественна: " + " и ".join(failed)
        if f["active_share"] is not None and f["active_share"] >= D(st["high_active_share_pct"]):
            text += (f" (доля {ru(f['active_share'])}% в активном времени велика лишь потому, что весь процесс "
                     f"короткий — {ru(f['total_p'])} мин; без существенности это не сигнал)")
        reasons.append(text)
    elif not f["automated"]:
        reasons.append(f"тип «{ACTION_NAME[f['step']['action_type']]}» не относится к рутинным операциям, "
                       f"а доля в активном времени {ru(f['active_share'] or 0)}% < порога {ru(st['high_active_share_pct'])}%")
    min_w = D(st["min_waiting_min"])
    if w < min_w:
        reasons.append(f"ожидание {ru(w)} мин < порога {ru(min_w)} мин")
    else:
        reasons.append(f"ожидание {ru(w)} мин не узкое место: доля {ru(f['waiting_share'] or 0)}% < порога "
                       f"{ru(st['high_waiting_share_pct'])}% и отношение ожидание/работа {ru(f['ratio'] or 0)} < порога "
                       f"{ru(st['high_wait_to_work_ratio'])}")
    if f["err"] is None:
        reasons.append("доля ошибок не указана (нет данных — сигнал не оценивается)")
    elif f["err"] < D(st["error_rate_medium"]):
        reasons.append(f"доля ошибок {pct_ru(f['err'])} < порога {pct_ru(D(st['error_rate_medium']))}")
    else:
        reasons.append(f"доля ошибок {pct_ru(f['err'])} ≥ порога, но этап слишком мал для отдельной меры "
                       f"(активное время {ru(p)} мин < {ru(min_p)} мин)")
    return reasons


# ------------------------------------------------------------------ тексты по технологиям

def _tech_text(tech, action, c):
    """Содержательная часть рекомендации для выбранной технологии. c — контекст этапа."""
    cue_note = c["cue_note"]
    if tech == "rules_api":
        fit = {
            "data_entry": ("Ввод полей заменяется приёмом данных из источника через API/интеграцию и автоматической "
                           "валидацией формы по правилам; вручную разбираются только записи, не прошедшие проверку."),
            "rule_check": ("Сверка по заранее заданным правилам формализуется в детерминированный набор проверок с журналом "
                           "срабатываний; специалист разбирает только расхождения."),
            "data_lookup": ("Сбор данных заменяется регулярной выгрузкой из источников через API/коннекторы в единую витрину; "
                            "сотрудник контролирует полноту загрузки и разбирает сбои."),
        }[action]
        mechanism = {
            "data_entry": "поля поступают из источника через интеграцию, формат проверяется правилами; вручную остаётся разбор отклонённых записей",
            "rule_check": "проверки выполняются автоматически, человек разбирает только расхождения и исключения",
            "data_lookup": "выгрузка идёт по расписанию через интеграции, вручную — контроль полноты и разбор сбоев",
        }[action]
        limitations = ["Нужен доступ к API или выгрузке источника и согласованный формат данных; наличие интеграции "
                       "во входных данных не подтверждено и проверяется на этапе проектирования.",
                       "Правила покрывают только формализованные случаи; исключения остаются ручными, и их доля "
                       "определит фактический эффект."]
        if action == "rule_check":
            limitations.append("Правила должны быть полными и согласованными с владельцем регламента; изменение регламента "
                               "требует обновления правил и регрессионных тестов.")
        risks = [{"title": "Неполнота правил: нестандартные случаи пройдут без проверки", "level": "medium",
                  "mitigation": "Режим «правила + ручной разбор отклонений», контрольная выборка результатов в первые месяцы, журнал срабатываний."},
                 {"title": "Изменение формата или недоступность источника", "level": "medium",
                  "mitigation": "Мониторинг интеграции с оповещением о сбоях и сохранённый ручной порядок работы на время простоя."}]
        alternatives = [{"technology": "llm_assistant",
                         "reason": "Задача решается детерминированно: языковая модель дала бы невоспроизводимый результат, "
                                   "потребовала бы проверки каждого ответа и платы за вызовы без выигрыша в качестве."}]
        if action in ("data_entry", "data_lookup"):
            alternatives.append({"technology": "rpa",
                                 "reason": "Роботизация интерфейса хрупка к изменениям экранов; оправдана только при отсутствии API, "
                                           "а в описании этапа таких признаков нет."})
        if action == "data_entry":
            alternatives.append({"technology": "ocr_llm_human_review",
                                 "reason": "Признаков сканов или неструктурированных документов нет — распознавание не требуется."})
        if action == "rule_check":
            alternatives.append({"technology": "classic_ml",
                                 "reason": "Правила известны заранее: обучать модель нечему, а вероятностный результат хуже "
                                           "детерминированной проверки с понятным журналом."})
        error_how = "валидация на входе отсекает ошибки ручного ввода и сверки до передачи на следующий этап"
    elif tech == "rpa":
        fit = (f"Перенос данных выполняет программный робот по фиксированному сценарию в интерфейсе системы; "
               f"выбран, потому что {cue_note or 'у источника нет API'}.")
        mechanism = "робот переносит данные через интерфейс, человек обрабатывает исключения, на которых робот остановился"
        limitations = ["Робот зависит от стабильности экранов унаследованной системы: любое изменение интерфейса требует доработки сценария.",
                       "Это переходное решение до появления API у источника; после него стоит перейти на интеграцию."]
        risks = [{"title": "Остановка робота после изменения интерфейса", "level": "high",
                  "mitigation": "Мониторинг выполнения, оповещение о сбоях, актуальная ручная инструкция на случай простоя."},
                 {"title": "Учётная запись робота с избыточными правами", "level": "medium",
                  "mitigation": "Отдельная учётная запись с минимальными правами и журналом действий."}]
        alternatives = [{"technology": "rules_api",
                         "reason": f"Предпочтительный вариант, но {cue_note or 'API у источника нет'} — интеграция требует доработки "
                                   "источника; вернуться к API, когда он появится."},
                        {"technology": "llm_assistant",
                         "reason": "Перенос данных детерминирован; генеративная модель не нужна и добавила бы риск искажения."}]
        error_how = "робот не допускает опечаток ручного переноса, а поля дополнительно проверяются правилами"
    elif tech == "ocr_llm_human_review":
        if action == "document_analysis":
            fit = ("Извлечение реквизитов и проверка комплектности документов выполняются автоматически (распознавание "
                   "сканов при необходимости и извлечение полей), специалист получает предзаполненную карточку с отметками "
                   "о пропусках и расхождениях и подтверждает её.")
        else:
            fit = (f"Данные вводятся из документов ({cue_note or 'неструктурированный источник'}): поля извлекаются "
                   "распознаванием, оператор сверяет их с оригиналом и подтверждает.")
        mechanism = ("специалист проверяет предзаполненную карточку вместо ручного просмотра и переноса данных; "
                     "время на проверку человеком сохраняется в оценке")
        limitations = ["OCR-часть нужна, только если документы поступают сканами; для цифровых документов достаточно извлечения текста.",
                       "Качество извлечения зависит от разнообразия форм документов — нужен пилот на реальной выборке с замером точности по полям.",
                       "Модель не принимает решение о полноте и корректности комплекта: решение остаётся за сотрудником."]
        risks = [{"title": "Ошибки распознавания и пропуск полей", "level": "high" if c["err_high"] else "medium",
                  "mitigation": "Подсветка полей с низкой уверенностью, обязательная сверка с оригиналом, замер точности по полям на пилоте."},
                 {"title": "Значения, которых нет в документе", "level": "high",
                  "mitigation": "Каждое извлечённое значение хранит ссылку на место в документе; поле без источника не заполняется."},
                 {"title": "Персональные и банковские данные во внешнем контуре", "level": "high",
                  "mitigation": "Развёртывание только в контуре банка, без передачи документов во внешние API; маскирование в журналах."}]
        alternatives = [{"technology": "rules_api",
                         "reason": "Содержание документов вариативно: фиксированные правила проверят формальные реквизиты, но не "
                                   "извлекут данные из текста документа."},
                        {"technology": "llm_assistant",
                         "reason": "Свободный помощник без фиксированной структуры результата и обязательного подтверждения не даёт контроля; "
                                   "нужен режим извлечения полей с проверкой."},
                        {"technology": "classic_ml",
                         "reason": "Задача — извлечение данных, а не оценка; размеченной выборки документов для обучения нет."}]
        error_how = "сверка извлечённых полей с правилами и подсветка расхождений снижает пропуски при ручном просмотре"
    elif tech == "template_automation":
        if action == "notification":
            fit = ("Уведомление стандартизировано: текст формируется по утверждённому шаблону с подстановкой данных из "
                   "системы и отправляется автоматически по событию завершения предыдущего этапа.")
            mechanism = "сообщение формируется и отправляется автоматически по событию; вручную — только нестандартные случаи"
        else:
            fit = ("Типовой отчёт собирается по утверждённому шаблону из сверенных данных автоматически; сотрудник "
                   "проверяет итог и вносит нетиповые комментарии.")
            mechanism = "структура и цифры отчёта заполняются автоматически, вручную — проверка и нетиповые пояснения"
        limitations = ["Нужны утверждённый шаблон и доступ к данным для подстановки.",
                       "Нестандартные случаи остаются ручными."]
        risks = [{"title": "Ошибка в шаблоне тиражируется на все экземпляры", "level": "medium",
                  "mitigation": "Утверждение шаблона владельцем, тестовый прогон, версионирование шаблонов."},
                 {"title": "Устаревшие или неполные данные подстановки", "level": "low",
                  "mitigation": "Проверка обязательных полей перед формированием, контроль статуса доставки."}]
        alternatives = [{"technology": "llm_assistant",
                         "reason": "Содержание типовое: генерация языковой моделью добавила бы риск искажения формулировок и "
                                   "стоимость без пользы."},
                        {"technology": "rpa",
                         "reason": "Формирование по событию через интеграцию надёжнее имитации действий в интерфейсе."}]
        error_how = "исключаются ошибки ручного набора и подстановки"
    elif tech == "llm_assistant":
        fit = ("Цифры и отклонения считаются детерминированно из сверенных данных; языковая модель готовит черновик "
               "текстовых пояснений, сотрудник проверяет цифры и редактирует текст.")
        mechanism = ("сотрудник редактирует готовый черновик вместо написания текста с нуля; проверка цифр "
                     "человеком сохраняется в оценке")
        limitations = ["Модель не источник цифр: все показатели подставляются из сверенных данных, модель формулирует только текст.",
                       "Если доля правок черновиков окажется высокой, эффект будет меньше — нужен пилот с замером времени редактирования.",
                       "Ответственность за текст остаётся за сотрудником."]
        risks = [{"title": "Искажение цифр или выдуманные причины отклонений", "level": "high",
                  "mitigation": "Цифры подставляются из данных, а не генерируются; автоматическая сверка чисел в тексте с источником; утверждение человеком."},
                 {"title": "Утечка управленческих данных", "level": "high",
                  "mitigation": "Модель развёрнута в контуре банка, без внешних API; минимально необходимый объём данных в запросе."},
                 {"title": "Невоспроизводимые формулировки", "level": "low",
                  "mitigation": "Фиксированные инструкции и структура текста, сохранение версии черновика и итоговой редакции."}]
        alternatives = [{"technology": "template_automation",
                         "reason": "Шаблон покрывает структуру и цифры, но не пояснение причин, которые от экземпляра к экземпляру разные; "
                                   "шаблон используется вместе с помощником как источник цифр."},
                        {"technology": "rules_api",
                         "reason": "Правила вычислят отклонения, но не сформулируют объяснение; они остаются источником цифр для черновика."}]
        error_how = "цифры в черновике подставляются из данных и автоматически сверяются с источником, что снижает ошибки переноса"
    elif tech == "classic_ml":
        fit = ("Модель на истории решений рассчитывает оценку и приоритет случая с объяснением ключевых факторов; "
               "специалист принимает решение сам, используя оценку как подсказку и для очерёдности.")
        mechanism = "специалист быстрее ориентируется в случае благодаря предварительной оценке и факторам; решение принимает сам"
        limitations = ["Нужна размеченная история решений достаточного объёма; во входных данных её наличие не подтверждено.",
                       "Модель поддерживает, а не заменяет решение; ответственность остаётся за специалистом.",
                       "Требуется регулярная проверка качества модели и дрейфа данных."]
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
        error_how = "единая оценка по одинаковым факторам снижает разброс решений"
    else:
        raise ValueError(tech)
    return {"fit": fit, "mechanism": mechanism, "limitations": limitations, "risks": risks,
            "alternatives": alternatives, "error_how": error_how}


def _choose_technology(action, policy, cues):
    """→ (technology, cue_note) по таблице раздела 4.4; None — автоматизация не предлагается."""
    if action == "data_entry":
        if "scan" in cues:
            return "ocr_llm_human_review", f"в описании есть признак документов-сканов («{cues['scan'][0]}»)"
        if "no_api" in cues:
            return "rpa", f"в описании есть признак отсутствия API («{cues['no_api'][0]}»)"
        return "rules_api", None
    if action == "rule_check":
        return "rules_api", None
    if action == "data_lookup":
        if "no_api" in cues:
            return "rpa", f"в описании есть признак отсутствия API («{cues['no_api'][0]}»)"
        return "rules_api", None
    if action == "document_analysis":
        return "ocr_llm_human_review", None
    if action == "notification":
        return "template_automation", None
    if action == "reporting":
        if policy == "human_review" or "free_text" in cues:
            note = (f"в описании указан свободный текст («{cues['free_text'][0]}»)" if "free_text" in cues
                    else "политика human_review предполагает проверку результата человеком")
            return "llm_assistant", note
        return "template_automation", None
    if action == "expert_judgment":
        return "classic_ml", None
    return None, None


def _human_control(tech, step, next_name):
    role = step["role"]
    dest = f"на этап «{next_name}»" if next_name else "дальше по процессу"
    if tech == "ocr_llm_human_review":
        return (f"{role} сверяет извлечённые поля и отметки о пропусках с исходным документом и подтверждает карточку "
                f"до передачи {dest}; поля с низкой уверенностью и расхождения с правилами — полная ручная проверка.")
    if tech == "llm_assistant":
        return (f"{role} проверяет каждый черновик: цифры сверяются с исходными данными, текст редактируется и "
                f"утверждается человеком до передачи {dest}; без подтверждения черновик не используется.")
    if tech == "classic_ml":
        return (f"{role} принимает решение самостоятельно; модель выдаёт только оценку и факторы, решение и его "
                "обоснование фиксирует специалист, расхождения с оценкой модели анализируются выборочно.")
    return (f"{role} подтверждает результат автоматической обработки до передачи {dest}; при срабатывании "
            "исключений или низкой уверенности — полная ручная обработка.")


def _waiting_measures(step, action):
    measures = ["SLA на взятие в работу", "напоминания исполнителю при приближении к сроку",
                "замещение/делегирование при отсутствии исполнителя", "приоритизация очереди по срочности"]
    if action == "approval":
        measures.append("согласование пакетами в фиксированные окна")
    return measures


# ------------------------------------------------------------------ рекомендация по этапу

def _recommend(f, signals, material, st, totals, process, main_bottleneck):
    s = f["step"]
    action, policy, role = s["action_type"], s["automation_policy"], s["role"]
    codes = {x["code"] for x in signals}
    waiting_sig = "waiting_bottleneck" in codes
    error_sig = next((x for x in signals if x["code"] == "high_error_rate"), None)
    work_sig = bool(codes & {"routine_manual_work", "high_active_share"})
    p, w, hours, cost = f["p"], f["w"], f["hours"], f["cost"]
    steps = process["steps"]
    next_name = steps[f["index"] + 1]["name"] if f["index"] + 1 < len(steps) else None
    action_ru = ACTION_NAME[action]
    scale = (f"{ru(p)} мин на экземпляр" + (f" ({ru(f['active_share'])}% активного времени процесса)" if f["active_share"] is not None else "")
             + f"; при {ru(totals['volume'], 0)} экземплярах в месяц это {ru(hours)} ч и {ru(cost)} ₽ условных трудозатрат")
    checks = _checks(f, st, totals)

    tech, cue_note = None, None
    if policy != "manual_only" and not f["automated"] and material and (work_sig or error_sig):
        tech, cue_note = _choose_technology(action, policy, f["cues"])

    rec = {"kind": "keep", "technology": "none", "problem": "", "rationale": "", "arguments": [],
           "alternatives_rejected": [], "limitations": [], "risks": [], "human_control": None, "policy_note": "",
           "effect_hypothesis": {"processing_factor": None, "processing_assumption": None,
                                 "waiting_factor": None, "waiting_assumption": None, "status": "hypothesis"}}

    # Политика
    if policy == "manual_only":
        rec["policy_note"] = ("Политика manual_only: выполнение остаётся за человеком, технология — manual; активное время "
                              "не сокращается. Допустимо только организационное изменение ожидания с отдельным обоснованием.")
    elif policy == "human_review":
        rec["policy_note"] = ("Политика human_review: технология может только подготовить результат; финальное подтверждение "
                              "выполняет человек (human_control).")
    else:
        rec["policy_note"] = "Политика allow: автоматизация допустима, но не обязательна — предлагается только при существенном сигнале."

    problem_parts = [f"{x['title']}: {x['evidence']}" for x in signals]
    if main_bottleneck and waiting_sig:
        problem_parts.insert(0, f"Главное узкое место процесса: ожидание {ru(w)} мин — "
                                f"{ru(f['cycle_share'])}% всего времени цикла ({ru(totals['c'])} мин)")

    if tech is not None:
        # ---------------- автоматизация / поддержка
        t = _tech_text(tech, action, {"cue_note": cue_note, "err_high": bool(error_sig and error_sig["severity"] == "high")})
        assist = policy == "human_review" or tech in ("ocr_llm_human_review", "llm_assistant", "classic_ml")
        rec["kind"] = "assist" if assist else "automate"
        rec["technology"] = tech
        rec["problem"] = "; ".join(problem_parts) + "."
        policy_reason = {"allow": "политика allow допускает автоматизацию",
                         "human_review": "политика human_review допускает технологию только с подтверждением человеком"}[policy]
        rec["rationale"] = f"{t['fit']} Тип действия «{action_ru}», {policy_reason}."
        args = [f"Масштаб: {scale}."]
        args.append(f"Тип действия «{action_ru}»: технология «{TECHNOLOGY_BY_ID[tech]['name']}» подходит, когда "
                    f"{TECHNOLOGY_BY_ID[tech]['suitable_when'][0]}.")
        if s.get("description"):
            matched = [w_ for g in ("structured", "free_text", "scan", "no_api") for w_ in f["cues"].get(g, [])]
            if matched or cue_note:
                args.append(f"В описании этапа указано: «{_quote(s['description'])}»"
                            + (f" — {cue_note}." if cue_note else f" (признаки: {', '.join(matched)})."))
        if error_sig:
            args.append(f"Доля ошибок {pct_ru(f['err'])} (порог {pct_ru(D(st['error_rate_medium']))}): {t['error_how']}. "
                        "Ошибки — диагностический признак и в расчёт трудозатрат не входят.")
        if "high_active_share" in codes:
            args.append(f"Этап занимает {ru(f['active_share'])}% активного времени процесса — изменение заметно для процесса в целом.")
        rec["arguments"] = args
        rec["alternatives_rejected"] = t["alternatives"]
        rec["limitations"] = t["limitations"]
        rec["risks"] = t["risks"]
        if assist:
            rec["human_control"] = _human_control(tech, s, next_name)
        factor = D(str(DEFAULT_PROCESSING_FACTORS[(action, tech)]))
        new_p = CTX.multiply(p, factor)
        rec["effect_hypothesis"]["processing_factor"] = float(factor)
        rec["effect_hypothesis"]["processing_assumption"] = _clip(
            f"Гипотеза: активное время {ru(p)} → {ru(new_p)} мин (×{ru(factor)}), потому что {t['mechanism']}. "
            "Множитель — стартовое допущение правил, не измеренный эффект; подтверждается пилотом с замером времени.")
    elif policy == "manual_only":
        # ---------------- ручной этап по политике
        rec["technology"] = "manual"
        would = _choose_technology(action, "allow", f["cues"])[0] if action != "approval" else None
        if would:
            rec["alternatives_rejected"].append({"technology": would,
                                                 "reason": f"Запрещено политикой manual_only: выполнение этапа «{action_ru}» остаётся за человеком."})
        rec["alternatives_rejected"].append({"technology": "llm_assistant",
                                             "reason": "Любая автоматизация выполнения, включая подсказки модели, исключена политикой manual_only."})
        if waiting_sig or error_sig:
            rec["kind"] = "organizational"
        else:
            rec["kind"] = "keep"
        rec["problem"] = ("; ".join(problem_parts) + ".") if problem_parts else "Существенных сигналов нет."
        rec["arguments"] = [f"Масштаб: {scale}.", "Проверки порогов: " + "; ".join(checks) + "."]
        rec["limitations"] = ["Активное время ручного этапа в модели не меняется; оптимизация самого ручного действия "
                              "(чек-листы, обучение) не оценивается."]
    elif f["automated"] and not waiting_sig and not error_sig:
        rec["technology"] = "none"
        rec["problem"] = "Существенных проблем нет: этап уже автоматизирован или почти не требует работы."
        rec["arguments"] = ["Проверки порогов: " + "; ".join(checks) + "."]
        rec["alternatives_rejected"] = [{"technology": "rules_api",
                                         "reason": "Дополнительная автоматизация не даст эффекта: этап уже выполняется без заметной ручной работы."},
                                        {"technology": "llm_assistant",
                                         "reason": "Добавление языковой модели к работающему детерминированному этапу усложнит его без пользы."}]
        rec["limitations"] = ["Пороговая модель видит только поля процесса; качество существующей автоматизации "
                              "(сбои, ручные обходы) нужно подтверждать мониторингом."]
    else:
        # ---------------- нет оснований для технологии: keep или организационные меры
        rec["technology"] = "none" if f["automated"] else "manual"
        if waiting_sig or error_sig:
            rec["kind"] = "organizational"
        else:
            rec["kind"] = "keep"
        rec["problem"] = ("; ".join(problem_parts) + ".") if problem_parts else "Существенных сигналов нет."
        rec["arguments"] = [f"Масштаб: {scale}.", "Проверки порогов: " + "; ".join(checks) + "."]
        if action == "approval":
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Автоутверждение не предлагается: за решение отвечает уполномоченное лицо."})
        elif action == "other":
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Тип действия «Прочее»: недостаточно признаков для обоснованного выбора технологии."})
        elif f["automated"]:
            rec["alternatives_rejected"].append({"technology": "rules_api",
                                                 "reason": "Этап уже выполняется без заметной ручной работы; новая технология не нужна."})
        else:
            would = _choose_technology(action, policy, f["cues"])[0]
            reason = (f"Трудозатраты этапа {ru(hours)} ч/мес и {ru(p)} мин на экземпляр не превышают порогов существенности "
                      f"({ru(st['min_monthly_hours'])} ч/мес и {ru(st['min_processing_min'])} мин) — затраты на внедрение не окупятся."
                      if not material else "Сигналов по объёму работы нет — оснований для автоматизации недостаточно.")
            rec["alternatives_rejected"].append({"technology": would or "rules_api", "reason": reason})
        if not any(a["technology"] == "llm_assistant" for a in rec["alternatives_rejected"]):
            rec["alternatives_rejected"].append({"technology": "llm_assistant",
                                                 "reason": "Применение языковой модели без существенного сигнала — технология ради технологии."})
        rec["limitations"] = ["Пороговая модель видит только поля процесса; проблемы вне данных (качество, удовлетворённость) не оцениваются."]

    # ---------------- ожидание: только при сигнале, отдельным допущением
    if waiting_sig:
        wf = D(str(WAITING_FACTOR_AUTOMATED if rec["kind"] in ("automate", "assist") else WAITING_FACTOR_MANUAL))
        new_w = CTX.multiply(w, wf)
        measures = _waiting_measures(s, action)
        if rec["kind"] in ("automate", "assist"):
            reason = ("автоматическая маршрутизация и постановка в очередь без ручной передачи, уведомление исполнителя о "
                      "поступлении и SLA на взятие в работу")
        else:
            reason = ", ".join(measures)
        rec["effect_hypothesis"]["waiting_factor"] = float(wf)
        rec["effect_hypothesis"]["waiting_assumption"] = _clip(
            f"Гипотеза: ожидание {ru(w)} → {ru(new_w)} мин (×{ru(wf)}) за счёт организационных мер: {reason}. "
            "Это изменение очереди, а не автоматизация выполнения этапа; оно не следует из сокращения активной работы "
            "и подтверждается отдельным замером времени в очереди до и после.")
        org_text = (f"Ожидание {ru(w)} мин"
                    + (f" {_times(f['ratio'])} больше активной работы ({ru(p)} мин)" if f["ratio"] is not None
                       else " при отсутствии активной работы")
                    + (f" и составляет {ru(f['waiting_share'])}% всего ожидания процесса" if f["waiting_share"] is not None else "")
                    + f": задержка связана с очередью к исполнителю «{role}», а не с трудоёмкостью этапа.")
        if rec["kind"] == "organizational":
            base = (f"Рекомендация организационная, не автоматизация этапа: {', '.join(measures)}. ")
            if action == "approval":
                base += "Согласование остаётся за ответственным лицом; автоутверждение не предлагается. "
            rec["rationale"] = base + org_text
            rec["risks"] = [{"title": "Формальный SLA без изменения загрузки исполнителя", "level": "medium",
                             "mitigation": "Замер очереди до и после, эскалация просрочек руководителю, пересмотр распределения нагрузки."},
                            {"title": "Снижение качества решения из-за давления сроков", "level": "medium" if action in ("approval", "expert_judgment") else "low",
                             "mitigation": "SLA на взятие в работу, а не на само решение; право исполнителя запросить продление с обоснованием."}]
        else:
            rec["arguments"].append(org_text + " Сокращение ожидания оформлено отдельным допущением.")
    if error_sig and rec["kind"] == "organizational":
        err_text = (f"Доля ошибок {pct_ru(f['err'])} ≥ порога: разбор причин ошибок, чек-лист этапа и выборочный "
                    "контроль «четырёх глаз»; автоматизация не предлагается"
                    + (" (политика manual_only)." if policy == "manual_only" else
                       " (трудозатраты ниже порога существенности)." if not material else "."))
        rec["rationale"] = (rec["rationale"] + " " + err_text).strip()
        rec["risks"] = rec["risks"] + [{"title": "Повторение ошибок без изменения порядка работы", "level": error_sig["severity"],
                                         "mitigation": "Классификация ошибок по причинам, чек-лист, выборочная повторная проверка."}]

    if rec["kind"] == "keep" and signals:
        if policy == "manual_only":
            why = "политика manual_only запрещает автоматизацию выполнения этапа, а сигнала по ожиданию или ошибкам нет"
        elif action == "approval":
            why = "для согласования автоутверждение не предлагается, а сигнала по ожиданию или ошибкам нет"
        elif action == "other":
            why = "тип действия «Прочее» не даёт оснований для выбора технологии"
        else:
            why = "оснований для конкретной технологии недостаточно"
        rec["rationale"] = (f"Сигнал зафиксирован ({'; '.join(x['evidence'] for x in signals)}), но изменения не предлагаются: "
                            f"{why}. Этап стоит разобрать с владельцем процесса вручную.")
        rec["risks"] = [{"title": "Трудоёмкий этап остаётся без изменений", "level": "medium",
                         "mitigation": "Разбор этапа с владельцем процесса: декомпозиция действия, стандартизация, обучение."}]
    elif rec["kind"] == "keep":
        why = "; ".join(_why_no_signal(f, st))
        if policy == "manual_only":
            rec["rationale"] = f"Изменения не требуются: этап остаётся ручным по политике manual_only, и сигналов нет — {why}."
        else:
            rec["rationale"] = f"Изменения не требуются: {why}."
        rec["risks"] = [{"title": "Проблема вне данных процесса останется незамеченной", "level": "low",
                         "mitigation": "Периодический пересмотр по фактическим замерам времени и ошибок."}]
    if rec["kind"] == "organizational" and not rec["rationale"]:
        rec["rationale"] = "Организационные меры по сигналам этапа."

    rec["rationale"] = _clip(rec["rationale"])
    eh = rec["effect_hypothesis"]
    new_p = CTX.multiply(p, D(str(eh["processing_factor"]))) if eh["processing_factor"] is not None else p
    new_w = CTX.multiply(w, D(str(eh["waiting_factor"]))) if eh["waiting_factor"] is not None else w
    saved_h = CTX.divide(CTX.multiply(totals["volume"], CTX.subtract(p, new_p)), SIXTY)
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
        signals, material = _signals(f, settings)
        signals.sort(key=lambda x: SEVERITY_ORDER[x["severity"]])
        evaluated.append((f, signals, material))

    waiting_candidates = [(f["w"], -f["index"], f["index"]) for f, sig, _ in evaluated
                          if any(x["code"] == "waiting_bottleneck" for x in sig)]
    main_idx = max(waiting_candidates)[2] if waiting_candidates else None

    steps_out, overrides = [], []
    for f, signals, material in evaluated:
        s = f["step"]
        rec = _recommend(f, signals, material, settings, totals, process, f["index"] == main_idx)
        steps_out.append({
            "step_id": s["step_id"], "index": f["index"], "name": s["name"],
            "main_bottleneck": f["index"] == main_idx,
            "facts": {
                "processing_min": out(f["p"]), "waiting_min": out(f["w"]),
                "error_rate": out(f["err"]) if f["err"] is not None else None,
                "error_rate_display": pct_ru(f["err"]) if f["err"] is not None else "нет данных",
                "active_share_pct": out(f["active_share"], 2) if f["active_share"] is not None else None,
                "waiting_share_pct": out(f["waiting_share"], 2) if f["waiting_share"] is not None else None,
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
        "scenario_id": "SUGGESTED-" + process["process_id"],
        "process_id": process["process_id"],
        "name": "Предлагаемый сценарий по правилам анализа",
        "note": ("Сформирован правилами анализа. Все множители — гипотезы до пилота, а не измеренные эффекты; "
                 "ожидание меняется только по отдельным организационным допущениям. Исходный As-Is не изменяется."),
        "step_overrides": overrides,
    }
    effect = calc.compute(process, scenario)
    verdict = _verdict(process, steps_out, facts, totals, settings, effect)
    return {
        "engine": dict(ENGINE),
        "settings": dict(settings),
        "as_is": calc.kpi_out(calc.as_is_values(process)),
        "steps": steps_out,
        "verdict": verdict,
        "suggested_scenario": scenario,
        "suggested_effect": {"to_be": effect["to_be"], "delta": effect["delta"],
                             "status": "hypothesis",
                             "note": "Расчёт по предлагаемому сценарию; все множители — гипотезы до пилота. "
                                     "Деньги — условная валовая экономия трудозатрат, не ROI."},
    }


def _verdict(process, steps_out, facts, totals, st, effect):
    n = len(steps_out)
    flagged = [x for x in steps_out if x["signals"]]
    automated = sum(1 for f in facts if f["automated"])
    known_err = [(f["err"], f["step"]) for f in facts if f["err"] is not None]
    if known_err:
        max_err, max_step = max(known_err, key=lambda x: x[0])
        err_text = f"максимальная доля ошибок {pct_ru(max_err)} (этап «{max_step['name']}») ниже порога {pct_ru(D(st['error_rate_medium']))}"
    else:
        err_text = "доля ошибок не указана ни для одного этапа (нет данных)"
    hours_total = CTX.divide(CTX.multiply(totals["volume"], totals["p"]), SIXTY)
    if not flagged:
        max_w = max(facts, key=lambda f: f["w"])
        max_p = max(facts, key=lambda f: f["p"])
        reasons = [
            f"Суммарное активное время {ru(totals['p'])} мин на экземпляр ({ru(hours_total)} ч/мес); самый трудоёмкий этап "
            f"«{max_p['step']['name']}» — {ru(max_p['p'])} мин, порог существенности {ru(st['min_processing_min'])} мин "
            f"и {ru(st['min_monthly_hours'])} ч/мес.",
            f"Наибольшее ожидание {ru(max_w['w'])} мин (этап «{max_w['step']['name']}») ниже порога узкого места {ru(st['min_waiting_min'])} мин."
            if max_w["w"] < D(st["min_waiting_min"]) else
            f"Наибольшее ожидание {ru(max_w['w'])} мин (этап «{max_w['step']['name']}») не превышает порогов доли ожидания и отношения ожидание/работа.",
            err_text[0].upper() + err_text[1:] + ".",
            f"Уже автоматизировано этапов: {automated} из {n}.",
        ]
        return {"status": "no_changes_needed", "title": "Изменения не требуются",
                "summary": ("Ни один этап не превышает порогов существенности: процесс уже эффективен, и предлагать "
                            "автоматизацию ради автоматизации было бы неверно. " + " ".join(reasons[:2])),
                "reasons": reasons, "flagged_steps": [], "main_bottleneck_step_id": None}

    kinds = {}
    for x in flagged:
        kinds.setdefault(x["recommendation"]["kind"], []).append(x)
    reasons = []
    main = next((x for x in steps_out if x["main_bottleneck"]), None)
    for x in flagged:
        r = x["recommendation"]
        tech = TECHNOLOGY_BY_ID[r["technology"]]["name"]
        sig = ", ".join(sg["title"].lower() for sg in x["signals"])
        kind_ru = {"automate": "автоматизация", "assist": "поддержка технологией с проверкой человеком",
                   "organizational": "организационные меры", "keep": "без изменений"}[r["kind"]]
        reasons.append(f"«{x['name']}» ({x['step_id']}): {sig} → {kind_ru}"
                       + (f" ({tech})" if r["kind"] in ("automate", "assist") else "") + ".")
    parts = [f"Сигналы найдены у {len(flagged)} из {n} этапов."]
    if main is not None:
        parts.append(f"Главное узкое место по времени цикла — «{main['name']}»: ожидание {ru(D(str(main['facts']['waiting_min'])))} мин "
                     f"({ru(D(str(main['facts']['waiting_share_pct'])))}% всего ожидания); рекомендация по нему — "
                     + ("организационная." if main["recommendation"]["kind"] == "organizational" else "технология с отдельным допущением по ожиданию."))
    auto = sorted(kinds.get("automate", []) + kinds.get("assist", []), key=lambda x: x["index"])
    if auto:
        parts.append("Кандидаты на технологии: " + ", ".join(f"«{x['name']}»" for x in auto) + ".")
    d = effect["delta"]
    if d["active_reduction_percent"] is not None:
        parts.append(f"Гипотеза эффекта предлагаемого сценария: активное время {ru(D(str(effect_as(effect, 'active'))))} → "
                     f"{ru(D(str(effect['to_be']['active_minutes'])))} мин (−{ru(D(str(d['active_reduction_percent'])))}%), "
                     f"условная валовая экономия {ru(D(str(d['gross_labor_saving_rub_per_month'])))} ₽/мес — до подтверждения пилотом.")
    return {"status": "improvements_suggested",
            "title": _verdict_title(kinds, len(flagged), n),
            "summary": " ".join(parts), "reasons": reasons,
            "flagged_steps": [x["step_id"] for x in flagged],
            "main_bottleneck_step_id": main["step_id"] if main else None}


def _verdict_title(kinds, flagged, n):
    tech = len(kinds.get("automate", [])) + len(kinds.get("assist", []))
    org = len(kinds.get("organizational", []))
    parts = []
    if tech:
        parts.append(f"технологии — {tech}")
    if org:
        parts.append(f"организационные меры — {org}")
    tail = f" ({', '.join(parts)})" if parts else ""
    return f"Предложены улучшения: сигналы у {flagged} из {n} этапов{tail}"


def effect_as(effect, key):
    return effect["as_is"][key + "_minutes"]
