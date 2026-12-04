# AI Process Architect — единый контракт (источник истины для бэкенда и фронтенда)

Хакатон Hack iN Home 2026, кейс Альфа-Банка. Условие: `docs/task.pdf`. Данные и правила организаторов: `data/` (README, CALCULATION_RULES, TO_BE_RULES, FIELD_GUIDE, TESTS_PUBLIC, обе JSON Schema, P001–P003, сценарий, эталонные метрики). **Правила из `data/*.md` обязательны и важнее этого файла при расхождении.**

## 0. Принципы (за них дают или снимают баллы)

1. Никаких зашитых ответов: всё считается из входного JSON. На защите дадут незнакомый процесс.
2. Детерминизм: одинаковый вход → побайтно одинаковый ответ. Никакого random, времени, порядка словарей.
3. Ядро — раскрытые правила, без LLM. В интерфейсе и README это сказано прямо.
4. «Не менять» — полноценный результат. Проблема выдаётся только при выполнении порога **и** условия существенности.
5. `automation_policy` важнее любой рекомендации.
6. Везде разделены: **факты** (из JSON), **предложения** (рекомендации), **допущения** (гипотезы эффекта). Эффект — гипотеза, деньги — «условная валовая экономия трудозатрат», не ROI.
7. Исходный As-Is неизменяем. Сервер без состояния: каждый запрос несёт процесс и сценарий целиком. Нет БД, нет учёток, нет идентификаторов чужих объектов.
8. Язык интерфейса и сообщений — русский.

## 1. Стек и раскладка

Репозиторий командный. В нём уже есть рабочее ядро (`architect/core.py`, `architect/api.py`, `tests/test_core.py`) — его публичное поведение **сохраняется**: функции `validate_process`, `metrics`, `apply_scenario`, `compare`, `analyze`, класс `InputError`, маршруты `POST /api/evaluate` и `GET /api/examples/{name}` продолжают работать, старые тесты проходят.

```
architect/   Python 3.10+ (разработка на 3.12), FastAPI, jsonschema (Draft 2020-12)
  api.py          приложение, middleware, старые маршруты, подключение /api/v1, раздача static/
  v1.py           маршруты /api/v1
  validation.py   схема + логическая валидация процесса и сценария, список ошибок
  calc.py         формулы KPI (Decimal)
  analysis.py     сигналы, вердикт, рекомендации, предлагаемый сценарий
  catalog.py      справочник технологий, пороги по умолчанию
  importers.py    CSV → процесс
  core.py         прежний фасад (совместимость), внутри использует новые модули где это не ломает тесты
tests/         unittest/pytest, включая все публичные тесты P01–P16
frontend/      исходники: Vite, React 18, TypeScript strict, @xyflow/react, без UI-китов
static/        СОБРАННЫЙ фронт (vite build, base=/static/), коммитится — запуск без Node
data/          материалы организаторов (не менять)
```

Dev: бэкенд `127.0.0.1:8000`, Vite `5173` с прокси `/api` → 8000. Прод и защита: `uvicorn architect.api:app` раздаёт `static/index.html` на `/` и ассеты на `/static/`.

## 2. API `/api/v1`

Все ответы JSON, UTF-8. Ошибки — единый формат:

```json
{ "ok": false, "errors": [ { "code": "schema.minimum", "path": "steps[1].processing_min", "message": "Этап «Проверка…» (s2): processing_min = -1, значение не может быть отрицательным.", "hint": "Укажите число минут ≥ 0." } ] }
```

`path` — человекочитаемый путь (`steps[1].processing_min`), `code` — стабильный машинный код, `message` — по-русски, называет этап по имени и id, фактическое значение и что не так. Возвращать **все** найденные ошибки, отсортированные по пути, максимум 50. HTTP: 200 для успешных, 422 для ошибок валидации содержимого, 400 для нечитаемого JSON, 413 для слишком большого тела, 429 при превышении лимита, 500 без стектрейса.

### 2.1 `GET /health` → `{ "ok": true, "version": "…" }`

### 2.2 `GET /meta`
Справочник: технологии (id, название, описание, когда уместна, когда нет, типичные риски, `is_ai`), типы действий и политики с русскими названиями, пороги анализа по умолчанию с описанием и допустимым диапазоном, формулы (текстом), `engine: { "mode": "rules", "llm_used": false, "disclosure": "…" }`.

### 2.3 `GET /samples` → список `{id, name, steps_count}`; `GET /samples/{id}` → процесс. Только из белого списка файлов `data/processes/*.json`; `id` сверяется со списком, путь из запроса никогда не склеивается с файловой системой. `GET /samples/{id}/scenario` — для P001 отдаёт `scenario_P001_to_be.json`.

### 2.4 `POST /process/validate`
Тело: `{ "process": <любой JSON> }`. Ответ при успехе:

```json
{ "ok": true,
  "process": { …нормализованный процесс… },
  "graph": { "nodes": [ { "id": "s1", "index": 0 } ], "edges": [ { "source": "s1", "target": "s2" } ] },
  "summary": { "steps_count": 6, "edges_count": 5, "roles": ["Оператор", …], "has_error_rates": true },
  "warnings": [ { "code": "…", "path": "…", "message": "…" } ] }
```

Валидация процесса, по порядку:
1. JSON Schema `process.schema.json` (Draft 2020-12). Сообщения jsonschema перевести в понятные русские (required, type, minimum, maximum, enum, additionalProperties, minItems, maxItems, minLength, uniqueItems). `true/false` не являются числами. `NaN`, `Infinity` отвергаются на разборе.
2. Логика (только если схема пройдена): уникальность `step_id`; каждая ссылка `next_steps` существует; ссылка на самого себя; линейность — у каждого шага, кроме последнего, ровно один `next_steps`, и это id следующего по массиву шага; у последнего `[]`. Коды: `logic.duplicate_step_id`, `logic.unknown_next_step`, `logic.self_reference`, `logic.not_linear`, `logic.order_mismatch`, `logic.last_step_has_next`.
3. Предупреждения (не блокируют): нулевая ставка; все времена нулевые (проценты не определены); шаг с `processing_min = 0`.

### 2.5 `POST /analyze`
Тело: `{ "process": …, "settings": { …необязательные пороги… } }`. Сначала полная валидация процесса. Ответ:

```json
{ "ok": true,
  "engine": { "mode": "rules", "llm_used": false, "disclosure": "…" },
  "settings": { …фактически применённые пороги… },
  "as_is": <Kpi>,
  "steps": [ <StepAnalysis> ],
  "verdict": { "status": "no_changes_needed" | "improvements_suggested", "title": "…", "summary": "…", "reasons": ["…"] },
  "suggested_scenario": <сценарий по to_be.schema.json> }
```

`StepAnalysis`:

```json
{ "step_id": "s2", "index": 1,
  "facts": { "processing_min": 18, "waiting_min": 40, "error_rate": 0.08,
             "active_share_pct": 26.47, "waiting_share_pct": 16.33, "wait_to_work_ratio": 2.22,
             "monthly_labor_hours": 300.0, "monthly_labor_cost_rub": 360000.0,
             "already_automated": false },
  "signals": [ { "code": "high_error_rate", "severity": "high"|"medium"|"low", "title": "…",
                 "evidence": "error_rate 8% ≥ порога 5%", "metric": "error_rate", "value": 0.08, "threshold": 0.05 } ],
  "recommendation": {
     "kind": "automate" | "assist" | "organizational" | "keep",
     "technology": "ocr_llm_human_review",
     "problem": "…", "rationale": "…",
     "arguments": ["…"], "alternatives_rejected": [ { "technology": "rules_api", "reason": "…" } ],
     "limitations": ["…"], "risks": [ { "title": "…", "level": "low|medium|high", "mitigation": "…" } ],
     "human_control": "…" | null, "policy_note": "…",
     "effect_hypothesis": { "processing_factor": 0.5 | null, "processing_assumption": "…" | null,
                            "waiting_factor": 0.85 | null, "waiting_assumption": "…" | null,
                            "status": "hypothesis" } } }
```

`suggested_scenario` — валидный по `to_be.schema.json` объект (`scenario_id` = `"SUGGESTED-" + process_id`), содержит overrides для **всех** шагов (у неизменяемых `technology: "none"` или `"manual"` и `rationale`, без временных полей). Использует **множители**, не прямые значения.

### 2.6 `POST /scenario/validate` и `POST /calculate`
Тело: `{ "process": …, "scenario": … | null }`. `scenario = null` → To-Be равен As-Is. Валидация сценария:
1. Схема `to_be.schema.json` (сама ловит «и значение, и множитель»; сообщение должно прямо говорить: «для одного показателя укажите либо прямое значение, либо множитель»). Код `scenario.both_value_and_factor`. Отсутствие обязательного assumption — `scenario.missing_assumption`.
2. `process_id` совпадает (`scenario.process_mismatch`); каждый `step_id` существует (`scenario.unknown_step`); нет дублей (`scenario.duplicate_step`).
3. Политики: `manual_only` → технология только `manual`/`none` (`policy.manual_only_technology`); итоговое активное время не меньше исходного (`policy.manual_only_processing_reduced`); ожидание менять можно при наличии `waiting_assumption`. `human_review` + технология не из {`manual`,`none`} → обязателен `human_control` (`policy.human_control_required`).
4. Предупреждения: время стало больше исходного; множитель > 1; ожидание уменьшено у шага без изменения технологии (допустимо, это организационная гипотеза).

`/calculate` ответ:

```json
{ "ok": true,
  "context": { "monthly_volume": 1000, "hourly_cost_rub": 1200,
               "original": { "monthly_volume": 1000, "hourly_cost_rub": 1200 }, "overridden": false },
  "as_is": <Kpi>, "to_be": <Kpi>,
  "delta": { "active_saved_per_case_min", "waiting_saved_per_case_min", "cycle_saved_per_case_min",
             "monthly_labor_hours_saved", "gross_labor_saving_rub_per_month",
             "active_reduction_percent": число | null, "cycle_reduction_percent": число | null },
  "steps": [ { "step_id", "technology": "…" | null,
               "as_is": { "processing_min", "waiting_min" },
               "to_be": { "processing_min", "waiting_min" },
               "processing_source": "unchanged" | "value" | "factor", "waiting_source": …,
               "processing_factor": … | null, "waiting_factor": … | null,
               "changed": bool, "rationale", "processing_assumption", "waiting_assumption", "human_control" } ],
  "graph_unchanged": true,
  "warnings": [ … ],
  "formulas": [ { "id": "active_minutes", "expression": "…", "substitution": "8 + 18 + …", "result": 68 } ] }
```

`Kpi` = `{ active_minutes, waiting_minutes, cycle_minutes, monthly_labor_hours, monthly_labor_cost_rub }`. Имена полей совпадают с `data/tests/expected_public_metrics.json`.

### 2.7 `POST /import/csv`
Тело: `{ "csv": "текст", "process": { "process_id", "name", "monthly_volume", "hourly_cost_rub" } }`. Колонки: `step_id,name,role,action_type,processing_min,waiting_min,error_rate,automation_policy,description`. Разделитель `,` или `;` (автоопределение), запятая как десятичный разделитель допустима. `next_steps` строятся по порядку строк. Результат проходит обычную валидацию. Ячейки, начинающиеся с `= + - @`, считаются текстом как есть — формулы не исполняются.

## 3. Формулы (строго `data/CALCULATION_RULES.md`)

Внутри расчёта — `Decimal(str(x))`, суммы без промежуточного округления; в ответе числа округлены до 6 знаков (`ROUND_HALF_UP`) и отданы как JSON-числа. Проценты: при нулевом знаменателе `null`. Значения могут быть отрицательными. Множитель всегда от исходного As-Is. `comparison_context` применяется **к обоим** состояниям. `error_rate` в формулы не входит. Шаги роли «Сервис» считаются на общих основаниях.

## 4. Движок анализа (правила)

### 4.1 Пороги по умолчанию (все раскрыты в `/meta`, передаются в `settings`, редактируются в UI)

| Ключ | Значение | Смысл |
|---|---|---|
| `min_processing_min` | 3 | активное время ниже — автоматизация несущественна |
| `min_monthly_hours` | 10 | месячные трудозатраты этапа ниже — эффект несущественен |
| `high_active_share_pct` | 25 | доля в активном времени процесса |
| `min_waiting_min` | 30 | ожидание ниже — не узкое место |
| `high_waiting_share_pct` | 30 | доля в суммарном ожидании |
| `high_wait_to_work_ratio` | 3 | ожидание во столько раз больше работы |
| `error_rate_medium` | 0.03 | заметная доля ошибок |
| `error_rate_high` | 0.05 | высокая доля ошибок |

### 4.2 Признак «уже автоматизировано»
`role` (без регистра, обрезав пробелы) ∈ {сервис, система, робот, api, автомат, bot, service, system} **или** `processing_min < 1`. Такой этап получает `none`, если нет сигнала по ошибкам.

### 4.3 Сигналы
- `routine_manual_work` — тип ∈ {data_entry, rule_check, data_lookup, notification, reporting, document_analysis}, не автоматизирован, `processing_min ≥ min_processing_min` и месячные часы ≥ `min_monthly_hours`.
- `high_active_share` — доля ≥ порога и выполнена существенность (те же два условия).
- `waiting_bottleneck` — `waiting_min ≥ min_waiting_min` **и** (доля ожидания ≥ порога **или** отношение ≥ порога).
- `high_error_rate` — `error_rate ≥ error_rate_medium` (medium) / `≥ error_rate_high` (high) и `processing_min ≥ min_processing_min`. Отсутствие `error_rate` — не сигнал; в фактах пишется «нет данных».

Сигнал всегда несёт измеренное значение и порог. Ключевые слова в `description` — слабые уточняющие признаки, только для выбора между близкими технологиями, и упоминаются в аргументах («в описании указано: …»).

### 4.4 Выбор технологии (детерминированная таблица, политика в приоритете)

`manual_only`: технология `manual`; при `waiting_bottleneck` — рекомендация `organizational` (SLA, напоминания, делегирование, приоритизация очереди) с `waiting_factor` по умолчанию 0.9 и явной пометкой, что это не автоматизация этапа; `processing_factor` всегда `null`. Без сигналов — `kind: keep`.

Нет сигналов или этап уже автоматизирован → `none`, `kind: keep`, с объяснением по цифрам.

Иначе по `action_type` (в скобках множитель активного времени по умолчанию — **гипотеза**):
- `data_entry` → `rules_api` (0.4): структурированные данные, интеграция и валидация формы. Если в описании скан/фото/бумажн/неструктур/pdf → `ocr_llm_human_review` (0.5). Если в описании «нет api»/унаследован/legacy/интерфейс → `rpa` (0.5).
- `rule_check` → `rules_api` (0.35): фиксированные правила детерминированы, LLM отклонён из-за невоспроизводимости и стоимости.
- `data_lookup` → `rules_api` (0.3); `rpa` при признаках отсутствия API.
- `document_analysis` → `ocr_llm_human_review` (0.5), всегда с `human_control`.
- `notification` → `template_automation` (0.3).
- `reporting` → при `human_review` или признаках свободного текста (текст/комментар/объяснен/пояснен) `llm_assistant` (0.6) с проверкой цифр человеком; иначе `template_automation` (0.4).
- `expert_judgment` → `allow`/`human_review`: `classic_ml` (0.7) как поддержка решения (скоринг, приоритизация), решение остаётся за человеком, `human_control` обязателен в обоих случаях.
- `approval` → `manual`; при `waiting_bottleneck` организационная рекомендация по ожиданию. Автоутверждение не предлагается.
- `other` → `manual`, `kind: keep`, «недостаточно признаков для обоснованного выбора».

`human_review`: `kind: assist`, `human_control` — конкретная роль этапа и механизм («{role} подтверждает результат до передачи дальше; при низкой уверенности — полная ручная обработка»).

Ожидание: `waiting_factor` предлагается **только** при сигнале `waiting_bottleneck`, отдельным допущением с организационным обоснованием (0.85 для автоматизируемых этапов — устранение очереди на взятие в работу; 0.9 для ручных). Иначе `null`.

Каждая рекомендация называет отклонённые альтернативы (минимум одну, когда выбрана не-LLM технология — почему не LLM; когда выбрана LLM — почему не правила).

### 4.5 Вердикт
`no_changes_needed`, если ни у одного шага нет сигналов: объяснение с цифрами (суммарное активное время, максимум ошибок, доля уже автоматизированных шагов). Иначе `improvements_suggested` с кратким перечнем.

## 5. Безопасность (обязательно)

- Лимит тела 256 КБ (проверка до разбора, включая chunked), 413.
- Ограничение частоты: 120 запросов/мин на IP, in-memory, 429 с `Retry-After`.
- CORS: только из переменной окружения `ALLOWED_ORIGINS` (по умолчанию `http://localhost:5173`), без `*`, без credentials.
- Заголовки: `Content-Security-Policy` (default-src 'self'; без unsafe-eval; style-src 'self' 'unsafe-inline' допустим), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`.
- Docs/OpenAPI включены (это учебный API), debug выключен, стектрейсы наружу не уходят.
- Никаких eval/exec/pickle/shell, никаких путей из запроса, никаких исходящих запросов.
- Строки: максимум 200 символов для id/имён, 2000 для описаний и обоснований (сверх схемы — как `limits.*` ошибка). Числа: конечные, ≤ 1e9.
- Фронт: никакого `dangerouslySetInnerHTML`, все пользовательские строки только как текст; файл читается локально через FileReader, лимит 256 КБ, только `.json`/`.csv`.
- Никаких секретов в репозитории. Зависимости закреплены по версиям.

## 6. Тесты бэкенда (pytest)

Обязательны все P01–P16 из `data/TESTS_PUBLIC.md`, сверка с `expected_public_metrics.json` с допуском 0.01, плюс: детерминизм (два вызова → одинаковые байты), неизменность входа, P003 → `no_changes_needed`, ни одной автоматизации на `manual_only` для P001–P003, `suggested_scenario` каждого примера проходит валидацию сценария, синтетический процесс из 30 шагов и из 1 шага, нулевые времена (проценты `null`), лимит тела, заголовки безопасности.
