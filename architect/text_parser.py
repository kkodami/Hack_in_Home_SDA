"""Резервный разбор свободного текста в черновик процесса — без сети и без модели.

Детерминированные правила: строки/предложения вида
«Название — роль, 8 мин работа, 12 мин ожидание, ошибки 3%», объём «N заявок в месяц»,
ставка «N ₽/час» (в том числе в одной строке с «Процесс: …»). Тип действия и политика — по таблице ключевых слов (политика по умолчанию
строже для согласований, экспертных решений и документов). Всё, чего в тексте нет, попадает
в `unresolved`; времена не выдумываются: в черновике 0, в `unresolved` — `assumed: null`.
"""
import re
from decimal import Decimal, InvalidOperation

from .catalog import is_machine_role

MAX_SHORT = 200
MAX_LONG = 2000
MAX_STEPS = 30

POLICY_RANK = {"allow": 0, "human_review": 1, "manual_only": 2}

# Порядок важен: первое совпадение определяет тип действия.
ACTION_RULES = [
    ("approval", "manual_only", ("согласов", "согласу", "утвержд", "одобрен", "визирован")),
    ("expert_judgment", "manual_only", ("экспертн", "оценка риск", "оценки риск", "оценку риск", "оценк риск",
                                         "андеррайт", "принятие решени")),
    ("document_analysis", "human_review", ("документ", "договор", "скан")),
    ("rule_check", "allow", ("правил", "сверк", "сверя", "контроль реквизит", "проверка реквизит", "комплаенс")),
    ("data_entry", "allow", ("ввод", "регистрац", "заведени", "внесени", "заполнени")),
    ("notification", "allow", ("уведомл", "рассыл", "информирован", "оповещ", "письмо клиент")),
    ("reporting", "allow", ("отчёт", "отчет", "отчетност", "отчётност")),
    ("data_lookup", "allow", ("выгрузк", "сбор данных", "сбор сведений", "запрос данных", "поиск данных",
                              "получение данных", "запрос в бки", "запрос выписк")),
]

# Политика по умолчанию для типа действия: модель и разбор могут сделать её только строже.
POLICY_FLOOR = {
    "approval": "manual_only",
    "expert_judgment": "manual_only",
    "document_analysis": "human_review",
}

ROLE_WORDS = [
    ("риск-менеджер", "Риск-менеджер"), ("риск менеджер", "Риск-менеджер"),
    ("руководител", "Руководитель"), ("директор", "Руководитель"), ("начальник", "Руководитель"),
    ("оператор", "Оператор"), ("специалист", "Специалист"), ("менеджер", "Менеджер"),
    ("юрист", "Юрист"), ("бухгалтер", "Бухгалтер"), ("аналитик", "Аналитик"), ("кассир", "Кассир"),
    ("администратор", "Администратор"), ("инспектор", "Инспектор"), ("контролёр", "Контролёр"),
    ("контролер", "Контролёр"), ("эксперт", "Эксперт"), ("андеррайтер", "Андеррайтер"),
    ("комплаенс", "Комплаенс-офицер"), ("сотрудник", "Сотрудник"), ("клиент", "Клиент"),
    ("сервис", "Сервис"), ("систем", "Сервис"), ("робот", "Сервис"), ("автоматически", "Сервис"),
]

# В строке без явной роли машинным исполнителем считаются только эти слова («выполняется автоматически»).
LINE_MACHINE_KEYS = ("робот", "автоматически")

WAIT_WORDS = ("ожидани", "ожида", "очеред", "ждёт", "ждет", "ждут", "простой", "пауз", "лежит")
WORK_WORDS = ("работ", "обработк", "активн", "выполнен", "занимает", "трудоёмк", "трудоемк")
ERROR_WORDS = ("ошиб", "брак", "возврат", "доработк")

# Защита от квадратичного перебора (отказ в обслуживании): цепочки цифр длиннее 12 знаков вырезаются до
# разбора (prepare), группы разрядов «1 000 000» ограничены четырьмя, числа начинаются только с начала цепочки.
_LONG_DIGITS = re.compile(r"\d{13,}")
_HSPACE = re.compile(r"[^\S\r\n]+")
_START = r"(?<!\d)(?<!\d[.,])"  # число начинается только с начала цепочки цифр, не с её середины или дробной части
_NUM = _START + r"\d{1,12}(?:[.,]\d{1,12})?"
_GROUPED = r"\d{1,3}(?:[   ]\d{3}){1,4}"
_HOURS_MIN = re.compile(rf"({_NUM})\s*(?:ч|час(?:а|ов)?)\.?\s+(\d{{1,12}})\s*(?:мин(?:ут[аы]?)?)\.?", re.I)
_TIME = re.compile(rf"({_NUM})\s*(мин(?:ут[аы]?)?|ч(?:ас(?:а|ов)?)?)(?![а-яёa-z])\.?", re.I)
_PERCENT = re.compile(rf"({_NUM})\s*%")
_VOLUME = re.compile(
    _START + r"(" + _GROUPED + r"|\d{1,12})\s*(?:[а-яё]+\s+){0,2}?(?:в|за|/)\s*месяц", re.I)
_VOLUME_ALT = re.compile(r"(?:в|за)\s*месяц\s*[:—–-]?\s*(" + _GROUPED + r"|\d{1,12})", re.I)
_MONEY = _START + r"(" + _GROUPED + r"(?:[.,]\d{1,12})?|\d{1,12}(?:[.,]\d{1,12})?)"
_CURRENCY = r"(?:₽|руб(?:л[а-яё]*)?\.?|р\.)"
# «1200 ₽/час», «1 200 ₽ в час», «1000 руб/ч», «1000 рублей за час».
_RATE = re.compile(
    _MONEY + r"\s*" + _CURRENCY + r"\s*(?:/|в|за)\s*(?:1\s*)?(?:час|ч(?![а-яёa-z]))", re.I)
# «ставка 1200», «стоимость часа (работы) 1000».
_RATE_ALT = re.compile(r"(?:ставк\w*|стоимост\w*\s+часа(?:\s+работы)?)\s*[:—–-]?\s*" + _MONEY, re.I)
# «час работы стоит 1000 рублей», «час сотрудника обходится в 900 ₽».
_RATE_VERB = re.compile(
    r"(?<![а-яё])час(?:\s+[а-яё]+){0,2}?\s+(?:стоит|обходится(?:\s+в)?|оценивается\s+в)\s*[:—–-]?\s*" + _MONEY,
    re.I)
_PROCESS_NAME = re.compile(r"^\s*(?:процесс|название процесса)\s*[:—–-]\s*(.+)$", re.I)
_LIST_MARK = re.compile(r"^\s*(?:\d{1,2}\s*[.)]|[-•*–—])\s*")
_INLINE_ENUM = re.compile(r"\s(?=\d{1,2}[.)]\s)")
_LEAD_WORDS = re.compile(r"^(?:сначала|потом|затем|далее|после этого|в конце|наконец)[,\s]+", re.I)
_DASH_SPLIT = re.compile(r"(?<!\s)\s+[—–-]\s+|:\s+")


def clip(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def to_number(raw):
    """«1 360 000», «26,47», «8.5» → int|float; None, если не число."""
    cleaned = re.sub(r"[   ]", "", raw).replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def prepare(text):
    """Нормализация перед разбором: цепочки из 13+ цифр (значений такого размера в процессе не бывает) вырезаются,
    пробельные серии внутри строки схлопываются в один пробел. Так все шаблоны работают за линейное время."""
    text = _LONG_DIGITS.sub(" ", str(text))
    return _HSPACE.sub(" ", text)


def classify(text):
    """→ (action_type, policy_floor, matched_keyword) по таблице ключевых слов; (None, None, None) — нет признаков."""
    low = text.lower().replace("ё", "е")
    for action, policy, words in ACTION_RULES:
        for w in words:
            if w.replace("ё", "е") in low:
                return action, policy, w
    return None, None, None


def explicit_policy(text):
    """Явное указание политики в тексте этапа (может только ужесточить)."""
    low = text.lower()
    if re.search(r"только\s+(?:вручную|человек)|без\s+автоматизац|автоматизац\w*\s+(?:запрещ|недопуст)", low):
        return "manual_only"
    if re.search(r"с\s+проверкой|подтвержда|проверяет\s+человек|под\s+контролем", low):
        return "human_review"
    return None


def stricter(a, b):
    """Более строгая из двух политик (None игнорируется)."""
    if a is None:
        return b
    if b is None:
        return a
    return a if POLICY_RANK[a] >= POLICY_RANK[b] else b


def policy_floor(action_type, *texts):
    """Минимально допустимая политика по типу действия и ключевым словам названия/описания."""
    floor = POLICY_FLOOR.get(action_type, "allow")
    for t in texts:
        if t:
            _, kw_floor, _ = classify(t)
            floor = stricter(floor, kw_floor)
            floor = stricter(floor, explicit_policy(t))
    return floor


def _minutes(value, unit):
    unit = unit.lower()
    if unit.startswith("ч"):
        return value * 60
    return value


def _clean_number(v):
    v = Decimal(str(v))
    return int(v) if v == v.to_integral_value() else float(v)


def _times(line):
    """Времена в строке этапа: → (processing|None, waiting|None, [notes])."""
    processing = waiting = None
    unlabeled = []
    notes = []
    clauses = re.split(r"(?<!\d),|,(?!\d)|;|\s+и\s+|\s+а\s+", line)
    for clause in clauses:
        low = clause.lower()
        found = []
        for m in _HOURS_MIN.finditer(clause):
            found.append(_clean_number(Decimal(str(to_number(m.group(1)))) * 60 + Decimal(m.group(2))))
        rest = _HOURS_MIN.sub(" ", clause)
        for m in _TIME.finditer(rest):
            num = to_number(m.group(1))
            if num is None:
                continue
            found.append(_clean_number(_minutes(Decimal(str(num)), m.group(2))))
        if not found:
            continue
        is_wait = any(w in low for w in WAIT_WORDS)
        is_work = any(w in low for w in WORK_WORDS)
        for value in found:
            if is_wait and not is_work and waiting is None:
                waiting = value
            elif is_work and not is_wait and processing is None:
                processing = value
            else:
                unlabeled.append(value)
    for value in unlabeled:
        if processing is None:
            processing = value
            notes.append(("processing_min", value))
        elif waiting is None:
            waiting = value
            notes.append(("waiting_min", value))
    return processing, waiting, notes


def _error_rate(line):
    low = line.lower()
    if not any(w in low for w in ERROR_WORDS):
        return None
    m = _PERCENT.search(line)
    if not m:
        return None
    value = to_number(m.group(1))
    if value is None or value > 100:
        return None
    return _clean_number(Decimal(str(value)) / 100)


def _role(line, name_part, after_dash):
    if after_dash:
        cand = re.split(r",|\d", after_dash, maxsplit=1)[0].strip(" .;:—–-")
        if cand and len(cand) <= 60 and not any(w in cand.lower() for w in WAIT_WORDS + WORK_WORDS + ERROR_WORDS):
            if is_machine_role(cand):
                return "Сервис"
            low = cand.lower()
            if any(low.startswith(key) for key, _ in ROLE_WORDS) or len(cand.split()) <= 3:
                return clip(cand[:1].upper() + cand[1:], MAX_SHORT)
    low = line.lower()
    for key, role in ROLE_WORDS:
        if role == "Сервис" and key not in LINE_MACHINE_KEYS:
            continue  # «ввод в систему», «через сервис» — не исполнитель: такая роль берётся только после тире
        if re.search(r"(?<![а-яё])" + re.escape(key), low):
            return role
    return None


def _find_volume(text):
    m = _VOLUME.search(text) or _VOLUME_ALT.search(text)
    return to_number(m.group(1)) if m else None


def _find_rate(text):
    m = _RATE.search(text) or _RATE_VERB.search(text) or _RATE_ALT.search(text)
    return to_number(m.group(1)) if m else None


def _has_meta(text):
    return _find_volume(text) is not None or _find_rate(text) is not None


def _is_process_line(line):
    return _has_meta(line) and not _TIME.search(line)


_NAME_SPLIT = re.compile(r"(?<!\s)\s*(?:,(?!\d)|;|\s[—–-]\s)\s*")


def _process_name(raw):
    """«Обработка заявки, 1000 заявок в месяц, ставка 1200 ₽/час» → «Обработка заявки» (объём и ставка — не имя)."""
    kept = []
    for part in _NAME_SPLIT.split(raw):
        if _has_meta(part):
            break
        kept.append(part)
    name = ", ".join(p for p in kept if p.strip()).strip(" .;:—–-")
    return clip(name, MAX_SHORT) if name else None


def _segments(text):
    lines = [ln for ln in (s.strip() for s in text.replace("\r", "\n").split("\n")) if ln]
    if len(lines) <= 2:
        out = []
        for ln in lines:
            parts = _INLINE_ENUM.split(ln)
            for p in parts:
                out.extend(s for s in re.split(r"(?<=[.!?;])\s+(?=[А-ЯЁA-Z0-9])", p) if s.strip())
        lines = out
    return [_LIST_MARK.sub("", ln).strip() for ln in lines if _LIST_MARK.sub("", ln).strip()]


def source_segments(text):
    """Строки-кандидаты этапов исходного текста (та же разбивка, что у резервного разбора)."""
    return _segments(prepare(text))


def segment_name(line):
    """Название этапа из строки «Название — роль, …» (часть до тире или двоеточия)."""
    parts = _DASH_SPLIT.split(line, maxsplit=1)
    return parts[0] if len(parts) > 1 else re.split(r",|\d", line, maxsplit=1)[0]


def parse_text(text, defaults=None):
    """Текст → (draft, unresolved, notes). Детерминированно, без сети."""
    defaults = defaults or {}
    text = prepare(text)
    unresolved = []
    notes = []

    def need(path, question, assumed=None):
        unresolved.append({"path": path, "question": question, "assumed": assumed})

    volume = rate = None
    name = None
    step_lines = []
    for seg in _segments(text):
        if volume is None:
            volume = _find_volume(seg)
        if rate is None:
            rate = _find_rate(seg)
        m = _PROCESS_NAME.match(seg)
        if m and not _TIME.search(seg):
            name = name or _process_name(m.group(1))
            continue
        if _is_process_line(seg):
            continue
        action, _, _ = classify(seg)
        if _TIME.search(seg) or action or _DASH_SPLIT.search(seg) or _role(seg, seg, "") is not None:
            step_lines.append(seg)
        else:
            notes.append(f"Фрагмент не распознан как этап и пропущен: «{clip(seg, 80)}».")

    if len(step_lines) > MAX_STEPS:
        notes.append(f"Найдено {len(step_lines)} этапов, в черновик взяты первые {MAX_STEPS} (лимит схемы).")
        step_lines = step_lines[:MAX_STEPS]

    steps = []
    for i, line in enumerate(step_lines):
        sid = f"s{i + 1}"
        base = f"steps[{i}]"
        parts = _DASH_SPLIT.split(line, maxsplit=1)
        name_part = parts[0] if len(parts) > 1 else re.split(r",|\d", line, maxsplit=1)[0]
        name_part = _LEAD_WORDS.sub("", name_part.strip(" .;:—–-")).strip() or f"Этап {i + 1}"
        after = parts[1] if len(parts) > 1 else ""
        step_name = clip(name_part[:1].upper() + name_part[1:], MAX_SHORT)

        role = _role(line, name_part, after)
        if role is None:
            role = "Исполнитель"
            need(f"{base}.role", f"Этап «{step_name}»: кто выполняет этап? В тексте роль не указана.", role)

        action, floor, kw = classify(line)
        if action is None:
            action = "other"
            floor = "human_review"
            need(f"{base}.action_type", f"Этап «{step_name}»: тип действия не распознан по ключевым словам — уточните.",
                 action)
        policy = stricter(POLICY_FLOOR.get(action, "allow"), stricter(floor, explicit_policy(line)))

        processing, waiting, time_notes = _times(line)
        for field, value in time_notes:
            label = "активное время" if field == "processing_min" else "ожидание"
            need(f"{base}.{field}", f"Этап «{step_name}»: время {value} мин указано без пояснения и принято как "
                                    f"{label} — подтвердите.", value)
        if processing is None:
            processing = 0
            need(f"{base}.processing_min", f"Этап «{step_name}»: сколько минут активной работы занимает этап? "
                                           "В тексте нет — в черновике 0.", None)
        if waiting is None:
            waiting = 0
            need(f"{base}.waiting_min", f"Этап «{step_name}»: сколько минут этап ждёт (очередь, ожидание)? "
                                        "В тексте нет — в черновике 0.", None)

        step = {"step_id": sid, "name": step_name, "role": role, "action_type": action,
                "processing_min": processing, "waiting_min": waiting}
        err = _error_rate(line)
        if err is not None:
            step["error_rate"] = err
        step["automation_policy"] = policy
        step["next_steps"] = []
        step["description"] = clip("Из текста: " + line, MAX_LONG)
        steps.append(step)
    for i in range(len(steps) - 1):
        steps[i]["next_steps"] = [steps[i + 1]["step_id"]]

    draft = {}
    pid = defaults.get("process_id")
    if not pid:
        pid = "DRAFT"
        need("process_id", "Идентификатор процесса не задан — принят условный.", pid)
    draft["process_id"] = clip(pid, MAX_SHORT)
    pname = defaults.get("name") or name
    if not pname:
        pname = "Черновик процесса из текста"
        need("name", "Как называется процесс? В тексте нет строки «Процесс: …».", pname)
    draft["name"] = clip(pname, MAX_SHORT)
    draft["description"] = "Черновик, собранный из свободного текста правилами разбора; требует проверки человеком."

    if volume is None or (isinstance(volume, int) is False) or volume < 1:
        volume = defaults.get("monthly_volume")
    if volume is not None:
        draft["monthly_volume"] = volume
    else:
        need("monthly_volume", "Сколько раз в месяц выполняется процесс? Укажите, например, «1000 заявок в месяц».")
    if rate is None:
        rate = defaults.get("hourly_cost_rub")
    if rate is not None:
        draft["hourly_cost_rub"] = rate
    else:
        need("hourly_cost_rub", "Какова условная стоимость часа работы? Укажите, например, «1200 ₽/час».")

    if not steps:
        need("steps", "В тексте не найдено ни одного этапа. Опишите этапы по строкам: "
                      "«Название — роль, 8 мин работа, 12 мин ожидание».")
    draft["steps"] = steps
    return draft, unresolved, notes
