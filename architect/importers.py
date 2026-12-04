"""Импорт CSV → процесс. Формулы в ячейках не исполняются: значения — просто текст."""
import csv
import io
import math
import re

from .validation import make_error, short, validate_process

COLUMNS = ("step_id", "name", "role", "action_type", "processing_min", "waiting_min", "error_rate",
           "automation_policy", "description")
REQUIRED = ("step_id", "name", "role", "action_type", "processing_min", "waiting_min", "automation_policy")
NUMERIC = ("processing_min", "waiting_min", "error_rate")
META_KEYS = ("process_id", "name", "monthly_volume", "hourly_cost_rub", "description")
MAX_ROWS = 200
NUMBER_RE = re.compile(r"^[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?$")
STEP_PATH_RE = re.compile(r"^steps\[(\d+)\](?:\.([a-z_]+))?")
_PROBE_META = {"process_id": "csv", "name": "csv", "monthly_volume": 1, "hourly_cost_rub": 0}


def _delimiter(header_line):
    """Разделитель по строке заголовка: «;», если точек с запятой больше, чем запятых."""
    return ";" if header_line.count(";") > header_line.count(",") else ","


def _number(text):
    """Ячейка → int/float или None, если это не число (формула, текст, бесконечность, исчезающе малое)."""
    t = text.strip().replace("\u00a0", "").replace(" ", "")
    if not NUMBER_RE.match(t):
        return None
    value = float(t.replace(",", "."))
    if not math.isfinite(value):
        return None
    if value == 0 and any(ch in "123456789" for ch in t.lower().partition("e")[0]):
        return None  # 1e-400: ненулевое значение, которое float превратил бы в 0
    return int(value) if value.is_integer() and "." not in t and "," not in t and "e" not in t.lower() else value


def parse_csv(text, meta):
    """Текст CSV + параметры процесса → (process | None, errors, info).

    Ячейки — только текст и числа: формулы не вычисляются (в числовой колонке «=1+1» — ошибка «не число»,
    в текстовой — остаётся обычной строкой).
    """
    errors = []
    if not isinstance(text, str):
        return None, [make_error("csv.type", "csv", "Поле csv должно быть строкой с содержимым файла.",
                                 "Передайте текст CSV в поле csv.")], {}
    if not isinstance(meta, dict):
        return None, [make_error("csv.meta_type", "process",
                                 "Поле process должно быть объектом с process_id, name, monthly_volume, hourly_cost_rub.",
                                 "Пример: {\"process_id\": \"P100\", \"name\": \"…\", \"monthly_volume\": 100, \"hourly_cost_rub\": 1000}.")], {}
    for key in sorted(meta):
        if key not in META_KEYS:
            errors.append(make_error("csv.meta_unknown_field", f"process.{key}",
                                     f"Параметры процесса: лишнее поле «{short(key, 40)}».",
                                     "Допустимые поля: " + ", ".join(META_KEYS) + "."))
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    first = next((ln for ln in lines if ln.strip()), "")
    if not first:
        errors.append(make_error("csv.empty", "csv", "CSV пуст: нет строки заголовка и этапов.",
                                 "Первая строка — заголовок: " + ",".join(COLUMNS) + "."))
        return None, errors, {}
    delim = _delimiter(first)
    reader = csv.reader(io.StringIO(text), delimiter=delim, quotechar='"', strict=False)
    try:
        rows = [r for r in reader]
    except csv.Error as exc:
        return None, errors + [make_error("csv.malformed", "csv", f"CSV не удалось разобрать: {short(str(exc), 120)}.",
                                          "Проверьте кавычки и разделители.")], {}
    rows = [(n + 1, r) for n, r in enumerate(rows) if any(c.strip() for c in r)]
    if not rows:  # например, строка из одних разделителей «,,,,»
        errors.append(make_error("csv.empty", "csv", "CSV пуст: нет строки заголовка и этапов.",
                                 "Первая строка — заголовок: " + ",".join(COLUMNS) + "."))
        return None, errors, {}
    _, header = rows[0]
    header = [h.strip().lower() for h in header]
    for i, h in enumerate(header):
        if h not in COLUMNS:
            errors.append(make_error("csv.unknown_column", f"csv.header[{i}]",
                                     f"Заголовок CSV: неизвестная колонка «{short(h, 40)}».",
                                     "Допустимые колонки: " + ", ".join(COLUMNS) + "."))
    for col in REQUIRED:
        if col not in header:
            errors.append(make_error("csv.missing_column", "csv.header",
                                     f"Заголовок CSV: нет обязательной колонки «{col}».",
                                     "Обязательные колонки: " + ", ".join(REQUIRED) + "."))
    seen = set()
    for h in header:
        if h in seen and h in COLUMNS:
            errors.append(make_error("csv.duplicate_column", "csv.header", f"Заголовок CSV: колонка «{h}» повторяется.",
                                     "Оставьте одну колонку с этим именем."))
        seen.add(h)
    data = rows[1:]
    if len(data) > MAX_ROWS:
        errors.append(make_error("csv.too_many_rows", "csv", f"CSV содержит {len(data)} строк этапов, допускается не более {MAX_ROWS} (в процессе — не более 30 этапов).",
                                 "Сократите число этапов."))
        return None, errors, {}
    if errors:
        return None, errors, {}

    steps = []
    probe_rows = []  # (idx, line_no, step) — строки, из которых удалось собрать этап (плохие числа → 0)
    decimal_comma = False
    for idx, (line_no, row) in enumerate(data):
        if len(row) > len(header):
            errors.append(make_error("csv.extra_cells", f"rows[{idx}]",
                                     f"Строка {line_no} файла: {len(row)} ячеек при {len(header)} колонках заголовка.",
                                     "Проверьте разделитель и кавычки вокруг текста с запятыми."))
            continue
        cells = {h: (row[i] if i < len(row) else "") for i, h in enumerate(header)}
        step = {}
        bad_cells = set()
        for col in COLUMNS:
            if col not in cells:
                continue
            raw = cells[col]
            if col in NUMERIC:
                if not raw.strip():
                    if col != "error_rate":
                        errors.append(make_error("csv.missing_value", f"rows[{idx}].{col}",
                                                 f"Строка {line_no} файла, колонка {col}: пустая ячейка.",
                                                 "Укажите число минут ≥ 0."))
                        bad_cells.add(col)
                    continue
                value = _number(raw)
                if value is None:
                    errors.append(make_error("csv.not_a_number", f"rows[{idx}].{col}",
                                             f"Строка {line_no} файла, колонка {col}: «{short(raw, 40)}» — не число.",
                                             "Допустимы числа вида 12, 12.5 или 12,5; формулы не вычисляются."))
                    bad_cells.add(col)
                    continue
                if "," in raw:
                    decimal_comma = True
                step[col] = value
            elif col == "description":
                if raw.strip():
                    step[col] = raw.strip()
            else:
                step[col] = raw.strip()
        steps.append(step)
        probe_rows.append((idx, line_no, step, bad_cells))
    if errors:
        # Ошибки ячеек не мешают проверить остальные поля строк: этапы с подставленным 0 вместо
        # нераспознанных чисел проходят штатную валидацию, её ошибки дописываются с номером строки и колонкой.
        return None, errors + _row_validation_errors(probe_rows), {}
    for i, step in enumerate(steps):
        step["next_steps"] = [steps[i + 1].get("step_id", "")] if i + 1 < len(steps) else []
    order = ("step_id", "name", "role", "action_type", "processing_min", "waiting_min", "error_rate",
             "automation_policy", "next_steps", "description")
    steps = [{k: s[k] for k in order if k in s} for s in steps]
    process = {k: meta[k] for k in META_KEYS if k in meta}
    process["steps"] = steps
    info = {"rows": len(steps), "delimiter": delim, "decimal_comma": decimal_comma,
            "line_numbers": [line_no for _, line_no, _, _ in probe_rows]}
    return process, [], info


def _with_next_steps(steps):
    out = []
    for i, step in enumerate(steps):
        nxt = [steps[i + 1].get("step_id", "")] if i + 1 < len(steps) else []
        out.append(dict(step, next_steps=nxt))
    return out


def annotate_rows(errors, line_numbers):
    """Ошибки валидации этапов (steps[i].поле) → в начале сообщения номер строки файла и колонка. Путь не меняется."""
    out = []
    for e in errors:
        m = STEP_PATH_RE.match(e["path"])
        if m and int(m.group(1)) < len(line_numbers):
            col = m.group(2) if m.group(2) in COLUMNS else None
            where = f"Строка {line_numbers[int(m.group(1))]} файла" + (f", колонка {col}" if col else "")
            e = dict(e, message=f"{where}: {e['message']}")
        out.append(e)
    return out


def _row_validation_errors(probe_rows):
    """Штатная валидация этапов из строк с ошибками ячеек: остальные ошибки строк, пути rows[i].колонка."""
    if not probe_rows:
        return []
    filled = []
    for _, _, step, bad in probe_rows:
        step = dict(step)
        for col in bad:
            step[col] = 0  # нейтральное значение: об этой ячейке уже сообщено
        filled.append(step)
    probe = dict(_PROBE_META, steps=_with_next_steps(filled))
    errors, _ = validate_process(probe)
    out = []
    for e in errors:
        m = STEP_PATH_RE.match(e["path"])
        if not m or int(m.group(1)) >= len(probe_rows):
            continue  # ошибки уровня процесса проверяются после исправления файла
        idx, line_no, _, bad = probe_rows[int(m.group(1))]
        col = m.group(2) if m.group(2) in COLUMNS else None
        if col in bad:
            continue
        path = f"rows[{idx}]" + (f".{col}" if col else "")
        where = f"Строка {line_no} файла" + (f", колонка {col}" if col else "")
        out.append(dict(e, path=path, message=f"{where}: {e['message']}"))
    return out
