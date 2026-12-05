# AI Process Architect — спецификация API и правил

Хакатон Hack iN Home 2026, кейс «AI Process Architect». Условие: `docs/task.pdf`. Данные и правила организаторов: `data/` (README, CALCULATION_RULES, TO_BE_RULES, FIELD_GUIDE, TESTS_PUBLIC, обе JSON Schema, P001–P003, сценарий, эталонные метрики). **Правила из `data/*.md` обязательны и важнее этого файла при расхождении.**

Версия движка: `2.0.0` (`architect/__init__.py`, отдаётся в `/health`, `/meta`, `/selfcheck`).

## 0. Принципы

1. Никаких зашитых ответов: всё считается из входного JSON. Решение обязано работать на незнакомом процессе.
2. Детерминизм: одинаковый вход → побайтно одинаковый ответ. Никакого random, времени, порядка словарей.
3. Ядро (валидация, анализ, расчёт, экономика, перестройка, самопроверка) — раскрытые правила, без языковой модели. Необязательный слой ИИ (§2.11) только готовит черновик процесса из текста и пересказывает уже посчитанные факты; он ничего не считает, а всё, что он вернул, проходит штатную валидацию и сверку чисел.
4. «Не менять» — полноценный результат. Проблема выдаётся только при выполнении порога **и** условия существенности.
5. `automation_policy` важнее любой рекомендации — в анализе, в сценарии, в перестройке и в черновике из текста.
6. Везде разделены: **факты** (из JSON), **предложения** (рекомендации), **допущения** (гипотезы эффекта). Эффект — гипотеза, деньги в базовом расчёте — «условная валовая экономия трудозатрат», не ROI. Чистый эффект считается только отдельной моделью по затратам, которые ввёл пользователь (§2.9).
7. Исходный As-Is неизменяем. Сервер без состояния: каждый запрос несёт процесс и сценарий целиком. Нет БД, нет учёток, нет идентификаторов чужих объектов.
8. Язык интерфейса и сообщений — русский.

## 1. Стек и раскладка

Публичное поведение первой версии ядра сохранено: функции `validate_process`, `metrics`, `apply_scenario`, `compare`, `analyze`, класс `InputError` в `core.py`, маршруты `POST /api/evaluate` и `GET /api/examples/{name}`.

```
architect/   Python 3.10+ (разработка и прогон тестов на 3.12), FastAPI, jsonschema (Draft 2020-12), httpx
  api.py                 приложение, слои безопасности, старые маршруты, подключение роутеров, раздача static/, чтение .env
  v1.py                  маршруты /api/v1: health, meta, samples, validate, analyze, calculate, import; разбор тела
  validation.py          схема + логическая валидация процесса, сценария и порогов; единый формат ошибок
  calc.py                формулы KPI (Decimal)
  analysis.py            факты, сигналы, рекомендации, предлагаемый сценарий, вердикт
  catalog.py             справочник технологий, пороги, ключевые слова, множители и их основания, лимиты
  importers.py           CSV → процесс
  economics.py           дополнительная модель: затраты пользователя → чистая экономия, окупаемость, порог объёма
  restructure.py         дополнительная модель: перестройка графа (remove/merge/add/move/update) и предложения
  selfcheck.py           живой прогон публичных проверок P01–P16
  llm.py                 необязательный слой генеративной модели: клиент, проверки ответа, резервный режим
  text_parser.py         резервный разбор свободного текста без сети
  routes_extra.py        POST /economics, GET /selfcheck
  routes_restructure.py  POST /restructure, POST /restructure/suggest
  routes_ai.py           GET /ai/status, POST /ai/text-to-process, POST /ai/explain
  core.py                прежний фасад (совместимость)
tests/         pytest (часть тестов — unittest.TestCase), включая все публичные тесты P01–P16
frontend/      исходники: Vite, React 18, TypeScript strict, @xyflow/react, без UI-китов
static/        СОБРАННЫЙ фронт (vite build, base=/static/), коммитится — запуск без Node
data/          материалы организаторов (не менять)
examples/      синтетические наборы: корректные V01–V10, некорректные I01–I19, сценарии, CSV
```

Dev: бэкенд `127.0.0.1:8000`, Vite `5173` с прокси `/api` → 8000. Прод и защита: `uvicorn architect.api:app` раздаёт `static/index.html` на `/` и ассеты на `/static/`.

## 2. API `/api/v1`

Все ответы JSON, UTF-8. Ошибки — единый формат:

```json
{ "ok": false, "errors": [ { "code": "schema.minimum", "path": "steps[1].processing_min", "message": "Этап «Проверка комплекта документов» (s2): поле processing_min (активное время, мин) = -1 — время не может быть отрицательным.", "hint": "…" } ] }
```

`path` — человекочитаемый путь (`steps[1].processing_min`, `$` — всё тело), `code` — стабильный машинный код, `message` — по-русски, называет этап по имени и id, фактическое значение и что не так. Возвращаются **все** найденные ошибки, отсортированные по пути, максимум 50.

HTTP-коды:

| Код | Когда |
|---|---|
| 200 | Успех |
| 400 | Тело не читается как JSON: `request.empty_body`, `request.encoding` (не UTF-8 или непарный суррогат), `request.invalid_json`, `request.non_finite` (NaN, Infinity, 1e999), `limits.number_too_small` (1e-400 и подобные, которые при чтении стали бы нулём), `request.duplicate_key`, `request.too_deep` (> 32 уровней), `request.bad_content_length`; отказ CORS-preflight — `request.cors_rejected` |
| 404 | Неизвестный адрес (`http.404`), неизвестный пример (`samples.not_found`, `samples.no_scenario`) |
| 405 | Метод не поддерживается (`http.405`) |
| 413 | Тело больше 256 КБ (`request.body_too_large`) |
| 422 | Ошибка содержимого: схема, логика, политики, лишние/отсутствующие поля запроса (`request.unknown_field`, `request.missing_field`, `request.not_object`, `request.missing_process`) |
| 429 | Превышен лимит частоты (`request.rate_limited`), заголовок `Retry-After` |
| 500 | Внутренняя ошибка (`internal`), без стектрейса и подробностей |

### 2.1 `GET /health` → `{ "ok": true, "version": "2.0.0" }`

### 2.2 `GET /meta`
Справочник. Всё берётся из `architect/catalog.py`, без захардкоженных копий. Разделы ответа:

- `engine` — `mode: "rules"`, `llm_used: false`, `disclosure`;
- `technologies` — id, название, описание, когда уместна, когда нет, типичные риски, `is_ai`;
- `action_types`, `policies`;
- `settings` — пороги: ключ, значение по умолчанию, `min`, `max`, единица, заголовок, описание; `default_settings`;
- `signals` — правило и важность каждого сигнала текстом;
- `rules` — правила анализа, см. ниже;
- `formulas`, `calculation_notes`, `limits`, `csv_columns`;
- `ai_limits` — лимиты слоя ИИ, см. 2.11.

Состав `rules`:

- `automated_roles`, `automated_if_processing_below_min` и текстовое правило `automated_rule`;
- `human_role_words` и `human_role_examples` — исключения для ролей-людей;
- `routine_action_types`;
- `description_keywords` с `description_keyword_exclusions` и `keyword_groups_by_technology`;
- `default_processing_factors` с основанием `basis` и `processing_factor_note`;
- `small_effect_hours_multiplier`;
- `waiting_factor` — единый 0.9 — с `waiting_factor_basis` и `waiting_factor_rule`; прежние ключи `waiting_factor_automated` и `waiting_factor_manual` сохранены с тем же значением;
- `implementation_program` с `implementation_program_rule`.

### 2.3 Примеры
`GET /samples` → `{ ok, samples: [ {id, name, description, steps_count, has_scenario} ] }`; `GET /samples/{id}` → процесс; `GET /samples/{id}/scenario` — для P001 отдаёт `scenario_P001_to_be.json`, для остальных 404 `samples.no_scenario`. Только из белого списка файлов `data/processes/*.json`, прошедших валидацию при старте; `id` сверяется со списком, путь из запроса никогда не склеивается с файловой системой.

### 2.4 `POST /process/validate`
Тело: `{ "process": <любой JSON> }`. Ответ при успехе:

```json
{ "ok": true,
  "process": { …процесс… },
  "graph": { "nodes": [ { "id": "s1", "index": 0 } ], "edges": [ { "source": "s1", "target": "s2" } ] },
  "summary": { "steps_count": 6, "edges_count": 5, "roles": ["Оператор", "Специалист", "Риск-менеджер", "Руководитель"],
               "has_error_rates": true, "error_rates_complete": true },
  "warnings": [ { "code": "…", "path": "…", "message": "…" } ] }
```

Валидация процесса, по порядку:
1. JSON Schema `process.schema.json` (Draft 2020-12). Сообщения jsonschema переведены в понятные русские (required, type, minimum, maximum, enum, additionalProperties, minItems, maxItems, minLength, uniqueItems). `true/false` не являются числами.
2. Логика (только если схема пройдена): уникальность `step_id`; каждая ссылка `next_steps` существует; ссылка на самого себя; линейность — у каждого шага, кроме последнего, ровно один `next_steps`, и это id следующего по массиву шага; у последнего `[]`. Коды: `logic.duplicate_step_id`, `logic.unknown_next_step`, `logic.self_reference`, `logic.not_linear`, `logic.order_mismatch`, `logic.last_step_has_next`.
3. Лимиты сверх схемы: строки id/имён — до 200 символов, описаний — до 2000 (`limits.string_too_long`); числа конечные (`limits.non_finite`), по модулю ≤ 1e9 (`limits.number_too_large`), ненулевые — не меньше 1e-9 (`limits.number_too_small`).
4. Предупреждения (не блокируют): `warn.zero_hourly_cost`, `warn.all_times_zero`, `warn.no_active_time`, `warn.zero_processing`, `warn.missing_error_rate`, `warn.blank_text`.

### 2.5 `POST /analyze`
Тело: `{ "process": …, "settings": { …необязательные пороги… } | null }`. Сначала полная валидация процесса и порогов (`settings.unknown_key`, `settings.type`, `settings.out_of_range`, `settings.inconsistent` — `error_rate_medium` больше `error_rate_high`). Ответ:

```json
{ "ok": true,
  "engine": { "mode": "rules", "llm_used": false, "disclosure": "…" },
  "settings": { …фактически применённые пороги… },
  "as_is": <Kpi>,
  "steps": [ <StepAnalysis> ],
  "verdict": { "status": "no_changes_needed" | "improvements_suggested", "title": "…", "summary": "…",
               "reasons": ["…"], "observations": ["…"], "flagged_steps": ["s1"], "main_bottleneck_step_id": "s5" | null },
  "suggested_scenario": <сценарий по to_be.schema.json>,
  "suggested_effect": { "to_be": <Kpi>, "delta": <Delta>, "status": "hypothesis", "note": "…" },
  "implementation_priority": { "status": "hypothesis", "technology_steps": 3, "total_gross_labor_saving_rub_per_month": 502000,
      "start_with": ["s2", "s3", "s1"],
      "items": [ { "rank": 1, "step_id": "s2", "name": "…", "technology": "…", "technology_name": "…",
                   "monthly_labor_hours_saved": 150, "gross_labor_saving_rub_per_month": 180000,
                   "share_of_saving_pct": 35.86, "start_with": true } ],
      "programs": [ { "technology": "rules_api", "technology_name": "…", "step_ids": ["…"], "steps_count": 14,
                      "share_of_steps_pct": 46.67, "longest_adjacent_run": 5,
                      "triggers": ["many_steps" | "large_share" | "adjacent_chain"],
                      "gross_labor_saving_rub_per_month": 1263500, "start_with": ["…"] } ],
      "rules": { …пороги PROGRAM_RULES… }, "note": "…" },
  "warnings": [ … ] }
```

`StepAnalysis`:

```json
{ "step_id": "s2", "index": 1, "name": "…", "main_bottleneck": false,
  "facts": { "processing_min": 18, "waiting_min": 40, "error_rate": 0.08, "error_rate_display": "8%",
             "active_share_pct": 26.47, "waiting_share_pct": 16.33, "cycle_share_pct": 12.78, "wait_to_work_ratio": 2.22,
             "monthly_labor_hours": 300, "monthly_labor_cost_rub": 360000,
             "already_automated": false, "automated_reason": null | "role" | "tiny_processing",
             "role": "…", "action_type": "…", "automation_policy": "…", "material": true },
  "signals": [ { "code": "high_error_rate", "severity": "high"|"medium"|"low", "title": "…",
                 "evidence": "доля ошибок 8% ≥ порога 5%", "metric": "error_rate", "value": 0.08, "threshold": 0.05 } ],
  "recommendation": {
     "kind": "automate" | "assist" | "organizational" | "keep",
     "technology": "ocr_llm_human_review",
     "problem": "…", "rationale": "…",
     "arguments": ["…"], "alternatives_rejected": [ { "technology": "rules_api", "reason": "…" } ],
     "limitations": ["…"], "risks": [ { "title": "…", "level": "low|medium|high", "mitigation": "…" } ],
     "human_control": "…" | null, "policy_note": "…",
     "effect_hypothesis": { "processing_factor": 0.5 | null, "processing_assumption": "…" | null,
                            "waiting_factor": 0.9 | null, "waiting_assumption": "…" | null,
                            "processing_floor_min": 2 | null, "status": "hypothesis",
                            "processing_min_after": 9, "waiting_min_after": 40,
                            "monthly_labor_hours_saved": 150, "gross_labor_saving_rub_per_month": 180000 } } }
```

`suggested_scenario` — валидный по `to_be.schema.json` объект (`scenario_id` = `"SUGGESTED-" + process_id`, обрезанный до 200 символов — лимита строк схемы), содержит overrides для **всех** шагов (у неизменяемых `technology: "none"` или `"manual"` и `rationale`, без временных полей). Использует **множители**, не прямые значения. `suggested_effect` — расчёт этого сценария штатными формулами, помечен как гипотеза.

### 2.6 `POST /scenario/validate` и `POST /calculate`
Тело: `{ "process": …, "scenario": … | null }` (в `/scenario/validate` поле `scenario` обязательно, может быть `null`; в `/calculate` необязательно). `scenario = null` → To-Be равен As-Is. Валидация сценария:
1. Схема `to_be.schema.json`. «И значение, и множитель» — код `scenario.both_value_and_factor`, сообщение прямо говорит: «для одного показателя укажите либо прямое значение, либо множитель». Отсутствие обязательного assumption — `scenario.missing_assumption`; пустой `rationale` — `scenario.blank_rationale`.
2. `process_id` совпадает (`scenario.process_mismatch`); каждый `step_id` существует (`scenario.unknown_step`); нет дублей (`scenario.duplicate_step`).
3. Политики: `manual_only` → технология только `manual`/`none` (`policy.manual_only_technology`); итоговое активное время не меньше исходного (`policy.manual_only_processing_reduced`); ожидание менять можно при наличии `waiting_assumption`. `human_review` + технология не из {`manual`,`none`} → обязателен `human_control` (`policy.human_control_required`).
4. Предупреждения (не блокируют):
   - `warn.time_increased`, `warn.factor_above_one`, `warn.technology_without_effect`.
   - `warn.waiting_reduced_without_technology` — на этапе с `manual`/`none` ожидание уменьшено, но `waiting_assumption` не выглядит отдельным допущением: совпадает с `rationale` или `processing_assumption` после нормализации регистра и знаков либо короче трёх слов. Само сокращение ожидания по отдельному организационному допущению — требование правил, а не повод для предупреждения, поэтому на предложенных движком сценариях его нет. Смысл текста проверяет человек.
   - `warn.llm_assistant_without_human_control` — `llm_assistant` на этапе `allow` без `human_control`. Правила организаторов требуют контроль только для `human_review`, поэтому это предупреждение, а не отказ. Но помощник не принимает автономных решений, результат проверяет человек.

Ошибки схемы не скрывают нарушений политик: пункты 2–4 выполняются для тех записей `step_overrides[i]`, в которых нет ошибок схемы и лимитов (записи с такими ошибками пропускаются), `process_id` сверяется, если он сам прошёл схему. Если ошибка относится ко всему массиву `step_overrides` или сценарий — не объект, проверяются только схема и лимиты. В сообщениях политики и технологии названы по-русски («только вручную», «Правила, API и интеграции»); коды и пути — машинные.

`/scenario/validate` отвечает `{ ok, scenario, warnings, summary: { overrides_count, changed_steps, steps_without_override } }`.

`/calculate` ответ:

```json
{ "ok": true,
  "context": { "monthly_volume": 1000, "hourly_cost_rub": 1200,
               "original": { "monthly_volume": 1000, "hourly_cost_rub": 1200 }, "overridden": false, "overridden_fields": [] },
  "as_is": <Kpi>, "to_be": <Kpi>,
  "delta": { "active_saved_per_case_min", "waiting_saved_per_case_min", "cycle_saved_per_case_min",
             "monthly_labor_hours_saved", "gross_labor_saving_rub_per_month",
             "active_reduction_percent": число | null, "cycle_reduction_percent": число | null,
             "waiting_reduction_percent": число | null },
  "steps": [ { "step_id", "name", "technology": "…" | null,
               "as_is": { "processing_min", "waiting_min" },
               "to_be": { "processing_min", "waiting_min" },
               "processing_source": "unchanged" | "value" | "factor", "waiting_source": …,
               "processing_factor": … | null, "waiting_factor": … | null,
               "changed": bool, "rationale", "processing_assumption", "waiting_assumption", "human_control" } ],
  "graph_unchanged": true,
  "warnings": [ … ],
  "formulas": [ { "id": "active_minutes", "state": "as_is", "expression": "Σ processing_min", "substitution": "8 + 18 + 12 + 15 + 10 + 5", "result": 68 } ] }
```

`Kpi` = `{ active_minutes, waiting_minutes, cycle_minutes, monthly_labor_hours, monthly_labor_cost_rub }`. Имена полей совпадают с `data/tests/expected_public_metrics.json`.

### 2.7 `POST /import/csv`
Тело: `{ "csv": "текст", "process": { "process_id", "name", "monthly_volume", "hourly_cost_rub" } }`. Колонки: `step_id,name,role,action_type,processing_min,waiting_min,error_rate,automation_policy,description`. Разделитель `,` или `;` (автоопределение), запятая как десятичный разделитель допустима. `next_steps` строятся по порядку строк. Результат проходит обычную валидацию и возвращается как в §2.4 плюс поле `import`. Ячейки, начинающиеся с `= + - @`, считаются текстом как есть — формулы не исполняются. Пустой CSV или строка из одних разделителей — 422 `csv.empty`; прочие коды: `csv.type`, `csv.meta_type`, `csv.meta_unknown_field`, `csv.malformed`, `csv.unknown_column`, `csv.missing_column`, `csv.duplicate_column`, `csv.too_many_rows`, `csv.extra_cells`, `csv.missing_value`, `csv.not_a_number`. Ошибки строк собираются все (в пределах общего лимита 50): при ошибках ячеек (`csv.*`, путь `rows[i].колонка`) остальные поля тех же и других строк проходят штатную валидацию этапа, её ошибки тоже возвращаются с путём `rows[i].колонка`; если ошибок ячеек нет, ошибки валидации идут с обычным путём `steps[i].поле`. В начале каждого сообщения — «Строка N файла, колонка X».

### 2.8 `GET /selfcheck`
Живой прогон публичных проверок P01–P16 из `data/TESTS_PUBLIC.md` на реальных функциях движка: каждая проверка заново читает файлы `data/`, вызывает валидацию, расчёт и анализ и сверяет фактические значения с ожидаемыми (KPI — с `expected_public_metrics.json`, допуск 0.01). Сбой одной проверки не роняет остальные. Без тела, всегда 200.

```json
{ "ok": true, "passed": 16, "total": 16, "engine_version": "2.0.0",
  "checks": [ { "id": "P02", "title": "As-Is для P001", "what": "…", "expected": "68 / 245 / 313 мин; 1 133,33 ч/мес; 1 360 000 ₽/мес",
                "actual": "68 / 245 / 313 мин; 1 133,33 ч/мес; 1 360 000 ₽/мес", "passed": true,
                "kind": "technical" | "expert" } ] }
```

`kind` повторяет деление организаторов: технические P01–P08, P11–P13, P16; экспертные P09, P10, P14, P15. Ответ детерминирован.

### 2.9 `POST /economics`
Дополнительная модель для руководителя, отдельная от обязательного расчёта (§2.6 не меняется).

Тело:

```json
{ "process": …, "scenario": … | null,
  "costs": { "one_time_rub": 3000000, "monthly_rub": 150000,
             "per_step": [ { "step_id": "s2", "one_time_rub": 500000, "monthly_rub": 20000 } ] } | null,
  "horizon_months": 12,
  "realization_levels": [0.25, 0.5, 0.75, 1] }
```

- `costs` вводит пользователь. Если затраты не заданы, чистый эффект, окупаемость, ROI и пороги объёма равны `null` с пояснением «Затраты не заданы: чистый эффект не рассчитывается, чтобы не подставлять выдуманные значения». Общие затраты и затраты по этапам суммируются.
- `horizon_months` — целое 1…60, по умолчанию 12. `realization_levels` — от 1 до 21 различных долей 0…1, по умолчанию `[0.25, 0.5, 0.75, 1]`.

Ответ: `model` (`status: "hypothesis"`, `separate_from_base: true`), `horizon_months`, `context`, `gross` (валовая экономия, часы, минуты и рубли на экземпляр, стоимость As-Is и To-Be), `costs` (`provided`, итоги, разбивка), `net` (`net_monthly_saving_rub`, `payback_months`, `payback_note`, `cumulative` по месяцам 0…H, `net_over_horizon_rub`, `total_costs_over_horizon_rub`, `roi_over_horizon_pct`, `roi_note`), `break_even` (`saving_per_case_rub`, `monthly_volume_break_even`, `volume_for_payback_within_horizon` и пояснения), `sensitivity` (по каждому уровню: To-Be KPI, валовая и чистая экономия, окупаемость, итог за горизонт), `step_contribution` (вклад этапов в экономию, по убыванию), `assumptions`, `formulas` (с подстановкой), `warnings`. Формулы — `docs/METHODOLOGY.md`, раздел 9.

Ошибки 422: всё из §2.6 для процесса и сценария, плюс `economics.type`, `economics.negative`, `economics.too_large` (> 1e9 ₽), `economics.unknown_field`, `economics.too_many_items` (> 30 записей `per_step`), `economics.missing_step_id`, `economics.unknown_step`, `economics.duplicate_step`, `economics.empty_step_costs`, `economics.horizon_type`, `economics.horizon_range`, `economics.levels_count`, `economics.level_range`, `economics.duplicate_level`.

Пример (P001, опубликованный сценарий, разовые 3 000 000 ₽, ежемесячные 150 000 ₽, 12 мес): валовая экономия 520 000 ₽/мес, чистая 370 000 ₽/мес, окупаемость 8,11 мес, итог за 12 мес 1 440 000 ₽, ROI за горизонт 30 %, порог объёма 289 экз./мес, окупаемость за 12 мес при объёме от 770 экз./мес; при реализации гипотезы на 25 % чистая экономия −20 000 ₽/мес.

### 2.10 `POST /restructure` и `POST /restructure/suggest`
Дополнительная модель «Перестройка графа». Основной To-Be (§2.6) граф не меняет и от этих маршрутов не зависит; исходный As-Is не меняется.

`POST /restructure`, тело: `{ "process": …, "operations": [ … ], "comparison_context": { "monthly_volume", "hourly_cost_rub" } | null }`. Операции применяются по порядку к копии процесса, не более 50, у каждой обязательное непустое `justification` (до 2000 символов):

| `op` | Поля | Правила |
|---|---|---|
| `remove` | `step_id` | Этап `manual_only` удалить нельзя (`restructure.manual_only_remove`); этап `human_review` тоже нельзя — проверку человеком перестройкой не убрать и не показать как экономию (`restructure.human_review_remove`); последний этап удалить нельзя (`restructure.empty_result`); работа удалённого этапа — допущение пользователя |
| `merge` | `step_ids` (≥ 2, подряд), `new_step` {`step_id`, `name`, `role`, `action_type`, необяз. `automation_policy`, `processing_min`, `waiting_min`, `description`, `error_rate`}, необяз. `time_assumption` | Только соседние этапы (`restructure.merge_not_adjacent`); `manual_only` объединяется только с `manual_only` (`restructure.manual_only_merge`); политика результата — самая строгая из объединяемых, мягче нельзя (`restructure.policy_weakened`); времена по умолчанию — суммы исходных; уменьшение времени — только с `time_assumption` (`restructure.missing_assumption`); у `manual_only` активное время не уменьшается (`restructure.manual_only_processing_reduced`); объединённый этап `manual_only`/`human_review` нельзя отдать машинной роли (`restructure.protected_role_to_machine`) |
| `add` | `after_step_id` (id или `null` — в начало), `step` (этап по схеме, без `next_steps`) | Не более 30 этапов (`restructure.too_many_steps`); времена добавленного этапа — допущение пользователя |
| `move` | `step_id`, `after_step_id` | Перенос этапа с политикой не `allow` — предупреждение «проверьте, что контроль стоит до контролируемых действий» |
| `update` | `step_id`, `fields` | Меняются только `name`, `role`, `action_type`, `description`; политика, времена, `error_rate`, `step_id`, `next_steps` — нельзя (`restructure.update_forbidden_field`); роль этапа `manual_only`/`human_review` нельзя сменить на машинную (`restructure.protected_role_to_machine`, правило `is_machine_role`) |

Общие правила: id удалённого или объединённого этапа нельзя использовать повторно (`restructure.reused_step_id`); связи пересобираются по порядку; итоговый процесс проходит полную валидацию (`restructure.result_invalid`). Прочие коды: `restructure.operations_type`, `restructure.no_operations`, `restructure.too_many_operations`, `restructure.unknown_op`, `restructure.unknown_field`, `restructure.missing_field`, `restructure.missing_justification`, `restructure.unknown_step`, `restructure.duplicate_step_id`, `restructure.move_after_self`, `restructure.context_*`.

Ответ 200: `{ ok, label, original: <Kpi>, restructured: <Kpi>, delta: <Delta>, context, process, graph, diff: { steps: [ {step_id, status: kept|moved|updated|added|merged_result|merged_into|removed, …} ], removed_count, added_count, merged_count }, applied, warnings, assumptions }`. KPI считаются штатными формулами.

`POST /restructure/suggest`, тело `{ "process": … }` → `{ ok, label, suggestions: [ { id, kind: "merge", rules, step_ids, title, evidence, rationale, caveats, effect, operation, conflicts_with } ], explanation, note }`. Предложения не применяются; поле `operation` можно отправить в `/restructure`. Правила — `docs/METHODOLOGY.md`, раздел 10. Удаление этапов не предлагается никогда. Пример: для P001 и P003 предложений нет, для P002 одно — объединить s1 и s2.

### 2.11 Необязательный слой ИИ: `GET /ai/status`, `POST /ai/text-to-process`, `POST /ai/explain`
Модель подключается переменными окружения `LLM_BASE_URL` (OpenAI-совместимый Chat Completions; только `https://…` или `http://localhost`/`127.0.0.1`/`[::1]`), `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_S` (по умолчанию 20 с, не больше 30). Шаблон — `.env.example`. Без ключа слой работает в резервном режиме по правилам и не делает сетевых вызовов. Каждый ответ содержит `mode` (`"llm"` или `"fallback_rules"`), `model`, `fallback_reason` и `disclosure`.

- Защита платного ключа: `POST /ai/text-to-process` и `POST /ai/explain` — отдельный лимит 10 запросов/мин на IP (`AI_RATE_LIMIT_PER_MINUTE`, поверх общего; `GET /ai/status` не входит); общий потолок вызовов модели на процесс — 30 в минуту и 500 в сутки (`LLM_MAX_CALLS_PER_MINUTE`, `LLM_MAX_CALLS_PER_DAY`); одновременно не больше 4 обращений к модели (`LLM_MAX_CONCURRENT`, слот берётся без ожидания). На один запрос — не больше 2 вызовов модели (повтор временного сбоя или одна попытка исправления) и не больше 45 с суммарно; таймаут одного вызова — не больше 30 с; ответ 429 провайдера не повторяется. Исчерпанный потолок или занятые слоты — не ошибка, а резервный режим с `fallback_reason` (`budget_exhausted`, `busy`, `provider_rate_limited`).
- `GET /ai/status` → `{ available, mode, model, fallback_reason, disclosure, limits }` (`limits` — те же значения, что `ai_limits` в `/meta`).
- `POST /ai/text-to-process`, тело `{ "text": "до 8000 символов", "defaults": { "process_id", "name", "monthly_volume", "hourly_cost_rub" } | null }` → `{ ok, mode, model, fallback_reason, draft, validation: { ok, errors, warnings }, unresolved: [ { path, question, assumed } ], notes, status: "draft_requires_human_review", disclosure }`. Черновик проходит штатную валидацию процесса; числа, которых нет в тексте, отбрасываются; политика не может быть мягче значения по умолчанию для типа этапа; всё, чего не хватило, перечислено в `unresolved`.
- `POST /ai/explain`, тело `{ "process": …, "analysis": <ответ /analyze> | null, "question": "до 500 символов" | null, "step_id": … | null }` → `{ ok, mode, model, fallback_reason, answer, grounded_facts: [ {id, label, value} ], analysis_source: "computed" | "provided_verified" | "recomputed_mismatch", disclosure }`. Анализ всегда пересчитывает движок; ответ модели с числом, которого нет среди `grounded_facts`, отбрасывается и заменяется резервным. `disclosure` здесь — отдельный текст для объяснения (а не для черновика): объяснение составлено по фактам движка, чисел не добавляет, решений не принимает. Политики и технологии в ответе называются по-русски (в резервном режиме — шаблоном, для модели — требованием системной подсказки; в `grounded_facts` есть `automation_policy_name` и `action_type_name`).

Ошибки 422: `ai.type`, `ai.empty_text`, `ai.text_too_long`, `ai.defaults_type`, `ai.defaults_unknown`, `ai.defaults_value`, `ai.analysis_type`, `ai.unknown_step`, а также ошибки валидации процесса. Сбой модели (таймаут, сеть, 5xx/429, неверный формат) — не ошибка запроса: ответ 200 в резервном режиме с причиной в `fallback_reason`.

### 2.12 Прежние маршруты
`POST /api/evaluate` (процесс и необязательный сценарий → анализ и сравнение через `core.py`) и `GET /api/examples/{name}` (`P001`, `P002`, `P003`, `scenario`). Ошибки — 422 `{ "error": "…" }`.

## 3. Формулы (строго `data/CALCULATION_RULES.md`)

Внутри расчёта — `Decimal(str(x))`, суммы без промежуточного округления; в ответе числа округлены до 6 знаков (`ROUND_HALF_UP`) и отданы как JSON-числа. Проценты: при нулевом знаменателе `null`. Значения могут быть отрицательными. Множитель всегда от исходного As-Is. `comparison_context` применяется **к обоим** состояниям. `error_rate` в формулы не входит. Шаги роли «Сервис» считаются на общих основаниях.

## 4. Движок анализа (правила)

Значения ниже взяты из `architect/catalog.py` и `architect/analysis.py`; те же данные отдаёт `/meta`.

### 4.1 Пороги по умолчанию (раскрыты в `/meta`, передаются в `settings`, редактируются в UI)

| Ключ | По умолчанию | Диапазон | Смысл |
|---|---|---|---|
| `min_processing_min` | 3 мин | 0–1440 | Активное время ниже — автоматизация несущественна (если объём не делает этап крупным) |
| `min_monthly_hours` | 10 ч/мес | 0–1 000 000 | Месячные трудозатраты этапа ниже — эффект несущественен |
| `high_monthly_hours` | 160 ч/мес | 0–100 000 000 | Этап существенен даже с коротким временем на экземпляр (порядок одной полной ставки) |
| `high_active_share_pct` | 25 % | 0–100 | Доля этапа в активном времени процесса (не применяется к процессу из одного этапа) |
| `min_waiting_min` | 30 мин | 0–1 000 000 | Ожидание ниже — не узкое место |
| `high_waiting_share_pct` | 30 % | 0–100 | Доля в суммарном ожидании, при которой этап — узкое место независимо от отношения |
| `min_waiting_share_pct` | 20 % | 0–100 | Минимальный вклад в ожидание, при котором засчитывается высокое отношение ожидание/работа |
| `high_wait_to_work_ratio` | 3 | 0–100 000 | Во сколько раз ожидание больше работы |
| `error_rate_medium` | 0.03 | 0–1 | Заметная доля ошибок (средняя важность) |
| `error_rate_high` | 0.05 | 0–1 | Высокая доля ошибок (высокая важность); `error_rate_medium` ≤ `error_rate_high` |
| `min_volume_for_ml` | 500 экз./мес | 0–100 000 000 | Классическое ML для экспертного решения — только при таком объёме (≈ 6 000 случаев в год) |
| `min_human_check_min` | 2 мин | 0–1440 | Нижняя граница активного времени после технологии с проверкой человеком |

### 4.2 Факты, «уже автоматизировано», существенность
Факты этапа: времена, `error_rate` (или «нет данных»), доля в активном времени, доля в ожидании, доля в цикле, отношение ожидание/работа, месячные часы `N × p / 60` и стоимость.

«Уже автоматизировано» (`automated_reason`):
- `role` — `catalog.is_machine_role`: роль нормализуется (регистр, ё → е, кавычки убираются, любое тире → дефис, лишние пробелы) и делится на слова. Машинная — если в любой позиции есть слово из `automated_roles` отдельным словом в именительном падеже (сервис, сервисы, система, платформа, автоматически, автомат, автоматика, робот, бот, чат-бот, чатбот, api, скрипт, rpa, crm, erp, абс, 1с, шлюз, сервер, алгоритм, нейросеть, llm, service, system, platform, bot, robot, chatbot, script, server, gateway): «Сервис», «Сервисы», «"Сервис"», «Сервис (скоринг)», «Сервис скоринга», «Скоринговый сервис», «Автоматизированная система», «CRM-система», «Телеграм-бот», «Платёжный шлюз». Прилагательные и косвенные падежи («Системный администратор», «Сервисный инженер», «Менеджер сервиса») словарным словом не считаются. Слово, начинающееся с основы из `human_role_words` (менеджер, администратор, аналитик, desk, деск, инженер, специалист, оператор, поддержка, служба, отдел, команда, доставка, заказчик, клиент, безопасность, ручной…), побеждает — роль человеческая: «Service desk», «Сервис-деск», «Сервис-менеджер», «Сервис доставки», «Сервис заказчика», «Система безопасности», «API-команда», «Сервис (ручной разбор)». Если исполнителей несколько (через «/», «+», «,», «и»), машиной должен быть каждый («Сервис/API» — машина, «Система / оператор» — человек). Сомнительное трактуется как человек: человеку не будет сказано «уже автоматизировано». Одна функция для анализа, перестройки и разбора текста;
- `tiny_processing` — `processing_min < 1` **и** месячные часы этапа < `high_monthly_hours`.

Существенность работы (`material`): этап роли-сервиса — никогда (машинное время — не работа сотрудников); иначе нужно `часы ≥ min_monthly_hours` и (`processing_min ≥ min_processing_min` **или** `часы ≥ high_monthly_hours`).

### 4.3 Сигналы
- `routine_manual_work` — тип ∈ {data_entry, rule_check, data_lookup, notification, reporting, document_analysis}, этап не автоматизирован и существенен. Важность: low при часах < 3 × `min_monthly_hours`, medium при < 10 ×, иначе high.
- `high_active_share` — в процессе больше одного этапа, доля ≥ `high_active_share_pct`, этап существенен. High при доле ≥ 2 × порога.
- `waiting_bottleneck` — `waiting_min ≥ min_waiting_min`, `waiting_min > 0` и (доля в ожидании ≥ `high_waiting_share_pct` **или** (отношение ≥ `high_wait_to_work_ratio` (или работы нет) **и** доля ≥ `min_waiting_share_pct`)). High при доле ≥ 2 × `high_waiting_share_pct`, отношении ≥ 3 × порога или нулевой работе.
- `high_error_rate` — `error_rate ≥ error_rate_high` при ненулевом активном времени — сигнал при любом размере этапа (и у человека, и у сервиса); `error_rate ≥ error_rate_medium` — сигнал, если `processing_min ≥ min_processing_min`, или этап существенен, или его выполняет сервис (ошибки автоматики важны при любом времени). High при `error_rate ≥ error_rate_high`. У короткого ручного этапа такой сигнал даёт организационную рекомендацию (разбор причин, чек-лист), а не технологию. Отсутствие `error_rate` — не сигнал; в фактах «нет данных».

Сигнал всегда несёт измеренное значение и порог. **Главное узкое место** — этап с сигналом `waiting_bottleneck` и наибольшим ожиданием (при равенстве — более ранний).

Ключевые слова описания — слабый признак, поиск с начала слова без учёта регистра:

| Группа | Основы |
|---|---|
| `scan` | скан, фото, бумажн, неструктур, pdf, рукопис, изображен |
| `no_api` | нет api, без api, api отсутств, унаследован, legacy, через интерфейс, нет интеграц |
| `free_text` | текст, свободн, комментар, объяснен, пояснен |
| `structured` | структурир, стандартн, шаблон, фиксированн, правил, формул, детерминир, регулярн, типов |

Исключения: основы, начинающиеся с «формулир» и «правильн», не считаются совпадением. Найденные слова цитируются в аргументах.

### 4.4 Выбор технологии (детерминированная таблица, политика в приоритете)

Технология выбирается, только если политика не `manual_only`, этап не автоматизирован, существенен и есть сигнал по работе (`routine_manual_work`, `high_active_share`) или по ошибкам.

| Тип действия | Технология (множитель активного времени — гипотеза) |
|---|---|
| `data_entry` | `scan` → `ocr_llm_human_review` (0.5); иначе `no_api` → `rpa` (0.5); иначе `rules_api` (0.4) |
| `rule_check` | `rules_api` (0.35) |
| `data_lookup` | `no_api` → `rpa` (0.5); иначе `free_text` без `structured` → технологии нет, `rules_api` в отклонённых («правила и API не подходят, когда вход — свободный текст»); иначе `rules_api` (0.3) |
| `document_analysis` | в описании основа «структурир» и нет признаков `scan` → технологии нет, `ocr_llm_human_review` в отклонённых («данные уже приходят структурированно»); иначе `ocr_llm_human_review` (0.5) |
| `notification` | `template_automation` (0.3) |
| `reporting` | `free_text` → `llm_assistant` (0.6); иначе `structured` → `template_automation` (0.4); иначе политика `human_review` → `llm_assistant` (0.6); иначе `template_automation` (0.4) |
| `expert_judgment` | объём ≥ `min_volume_for_ml` → `classic_ml` (0.7) как поддержка решения; иначе технологии нет, `classic_ml` в отклонённых с причиной «истории решений мало» |
| `approval` | технологии нет; автоутверждение не предлагается |
| `other` | технологии нет: «тип не говорит, из чего состоит работа» |

Основание каждого множителя («какая часть времени остаётся у человека») — `FACTOR_BASIS` в `catalog.py`, цитируется в `processing_assumption` вместе с оговоркой «стартовая гипотеза для пилота, уточняется замером до и после».

Вид рекомендации и контроль человека:
- `kind: assist`, если политика `human_review` или технология ∈ {`ocr_llm_human_review`, `llm_assistant`, `classic_ml`}; тогда обязателен `human_control` — конкретная роль этапа и механизм (для OCR — сверка полей с документом до передачи на следующий этап; для LLM — проверка цифр и утверждение каждого черновика; для ML — решение и обоснование фиксирует специалист). Иначе `kind: automate`.
- Нижняя граница проверки человеком: для `assist`, если `p × множитель < min_human_check_min`, множитель поднимается до `⌈min_human_check_min / p⌉` (с точностью 0.01); если он получается ≥ 1, технология снимается («экономии не остаётся») и попадает в отклонённые альтернативы.
- Малый эффект: если гипотеза экономит < 3 × `min_monthly_hours` ч/мес, в ограничения добавляется оговорка «внедрять штатными средствами или вместе с соседними изменениями».

Без технологии:
- `manual_only` → `technology: manual`, активное время не меняется; `kind: organizational` при сигнале по ожиданию или ошибкам, иначе `keep`. Подсказки модели при выполнении этапа тоже считаются автоматизацией и отклоняются.
- Этап уже автоматизирован и нет сигналов по ожиданию и ошибкам → `none`, `keep`.
- Остальные → `manual` (или `none` для сервиса); `organizational` при сигнале по ожиданию или ошибкам, иначе `keep`. Для ошибок у сервиса — «дефект существующей автоматизации», новая технология не предлагается; для ошибок у ручного этапа — разбор причин, чек-лист, выборочный контроль.

Ожидание: `waiting_factor` предлагается **только** при сигнале `waiting_bottleneck`, отдельным организационным допущением: **0.9** для любого вида рекомендации — от технологии не зависит (правило P15: одного факта автоматизации для уменьшения ожидания недостаточно). `waiting_assumption` перечисляет конкретные меры (регламент срока взятия в работу, напоминания, замещение, очередь по приоритету; для согласований — окна согласования; для сервиса — запуск по событию и мониторинг очереди интеграции) и прямо говорит, что это отдельная гипотеза, а не следствие технологии. Иначе `null`.

Каждая рекомендация называет отклонённые альтернативы (минимум одну; при не-LLM технологии — почему не LLM, при LLM — почему не правила).

### 4.5 Вердикт
`no_changes_needed`, если ни для одного этапа ничего не предложено (у всех `recommendation.kind = keep`); `improvements_suggested` — только если хотя бы у одного этапа `kind ≠ keep`. Статус всегда согласован с таблицей этапов: при `no_changes_needed` предлагаемый сценарий равен As-Is и эффект 0.

`no_changes_needed` бывает трёх видов (статус один, различаются заголовок и резюме):
- сигналов нет — заголовок «Изменения не требуются», резюме «Процесс уже эффективен… ни один этап не превышает порогов»; объяснение с цифрами (активное время и ожидание процесса, самый трудоёмкий ручной этап и почему он ниже порогов, доля машинного времени сервисов, наибольшее ожидание, максимум ошибок, число уже автоматизированных этапов);
- сигнал есть, но предложить нечего (политика `manual_only`, согласование, тип «Прочее», мало истории для модели, проверка человеком не оставляет экономии) — заголовок тот же, в резюме «Сигнал есть у K из N этапов, но менять этот этап нельзя или нечем», в `reasons` по каждому такому этапу строка «Этап … заметен — «сигнал»: значение и порог. Изменения для него не предлагаются: причина»; id таких этапов — в `flagged_steps`;
- по отдельности этапы порогов не проходят, но видна проблема уровня процесса — заголовок «Изменения этапов не предлагаются, но есть проблемы уровня процесса», резюме не говорит «процесс уже эффективен», а называет проблему. Проверок две, новых порогов нет: (1) ожидание ≥ 50 % цикла, суммарное ожидание ≥ `min_waiting_min`, сигнала `waiting_bottleneck` нет и наибольший вклад одного этапа < `min_waiting_share_pct` (ожидание распределено по этапам); (2) суммарные месячные часы этапов без предложения, которые выполняет человек, ≥ `high_monthly_hours` — без этапов сервиса, политики `manual_only`, согласований и экспертных оценок (ответственные решения). Вторая проверка добавляет наблюдение в `observations`.

`improvements_suggested` — с перечнем этапов, видов мер, главным узким местом и итогом предлагаемого сценария как гипотезы. Счётчик в заголовке — этапы, для которых что-то предложено: «Предложены улучшения: сигналы у K из N этапов (технологии — a, организационные меры — b)»; если ещё у M этапов сигнал без предложения — «Предложены улучшения: изменения у K из N этапов (…); ещё у M — сигнал без предложения», а резюме начинается с «Сигналы найдены у K+M из N этапов, изменения предложены для K из них». `observations` — наблюдения уровня процесса: ожидание ≥ 50 % цикла (распределённое или сосредоточенное), все этапы `manual_only`, программа внедрения: если одна технология предложена для ≥ 8 этапов, или для ≥ 60 % этапов (при ≥ 3 этапах), или для ≥ 4 соседних этапов подряд — это одна программа для цепочки, а не N отдельных проектов, эффект суммируется как гипотеза, начинать с 2–3 этапов с наибольшим вкладом (они перечислены). Пороги — `PROGRAM_RULES` в `catalog.py`, раскрыты в `/meta` (`rules.implementation_program`); приоритет по вкладу — поле `implementation_priority`.

## 5. Безопасность

- Слои запроса (снаружи внутрь): **заголовки безопасности → CORS → лимиты → приложение**. Поэтому заголовки есть на каждом ответе, включая CORS-preflight, 413, 429 и 500; необработанная ошибка превращается во внешнем слое в 500 единого формата без подробностей.
- Лимит тела 256 КБ, проверка до разбора: по `Content-Length` и по фактическому объёму (chunked) — 413. Некорректный `Content-Length` — 400.
- Ограничение частоты для `/api/*`: 120 запросов/мин на IP соединения (переменная `RATE_LIMIT_PER_MINUTE`), скользящее окно в памяти, не более 10 000 адресов (вытеснение старых), 429 с `Retry-After`. Заголовки вроде `X-Forwarded-For` лимит не сбрасывают. Для `POST /ai/text-to-process` и `/ai/explain` — дополнительно 10/мин на IP (`AI_RATE_LIMIT_PER_MINUTE`) и бюджеты вызовов модели (раздел 2.11).
- Разбор свободного текста работает за линейное время: цепочки из 13+ цифр вырезаются, серии пробелов схлопываются, числовые шаблоны начинаются только с начала цепочки цифр, группы разрядов ограничены; 8000 символов худшего входа разбираются быстрее 0,3 с (`tests/test_review_fixes.py`).
- CORS: только из переменной окружения `ALLOWED_ORIGINS` (по умолчанию `http://localhost:5173`), `*` игнорируется, без credentials, методы GET и POST, заголовок `Content-Type`. Отказ preflight — 400 в едином формате.
- Заголовки: `Content-Security-Policy` (приложение: `default-src 'self'`, `script-src 'self'`, без `unsafe-eval`, `frame-ancestors 'none'`; для `/docs` и `/redoc` — ослабленная политика с CDN Swagger/ReDoc), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy` и `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-store` на `/api/*`.
- Разбор JSON: дубли ключей, NaN/Infinity и числа вне диапазона float, числа, которые при чтении превратились бы в 0 (1e-400), непарные суррогаты Unicode (`\ud800` без пары), вложенность > 32 — 400 с понятным сообщением. Прежний маршрут `/api/evaluate` отклоняет суррогаты и глубокую вложенность так же.
- Docs/OpenAPI включены (учебный API), debug выключен, стектрейсы и версии библиотек наружу не уходят.
- Никаких eval/exec/pickle/shell, никаких путей из запроса (примеры и `/selfcheck` читают только фиксированные файлы `data/`).
- Исходящие запросы — только из слоя ИИ, только если задан `LLM_API_KEY`, только на `LLM_BASE_URL` (https или localhost, без логина и параметров в адресе), без следования редиректам, с таймаутом и лимитом размера ответа. Ключ читается из окружения или локального `.env` (файл в `.gitignore`), не логируется и не попадает в ответы. Текст пользователя передаётся модели в явных маркерах как данные, а не инструкции.
- Строки: максимум 200 символов для id/имён, 2000 для описаний и обоснований (сверх схемы — как `limits.*` ошибка). Числа: конечные, по модулю ≤ 1e9, ненулевые ≥ 1e-9. Ошибок в ответе — не больше 50.
- CSV: пустой файл и строка из одних разделителей — 422 `csv.empty`, а не 500; ячейки с `= + - @` — текст.
- Фронт: никакого `dangerouslySetInnerHTML`, все пользовательские строки только как текст; файл читается локально через FileReader, лимит 256 КБ, только `.json`/`.csv`.
- Никаких секретов в репозитории. Зависимости закреплены по версиям (`fastapi==0.140.13`, `starlette==1.10.0`, `uvicorn==0.38.0`, `jsonschema==4.25.1`, `httpx==0.28.1` и др., `requirements.txt`).

## 6. Тесты бэкенда (pytest)

Покрыты все P01–P16 из `data/TESTS_PUBLIC.md`, сверка с `expected_public_metrics.json` с допуском 0.01, плюс: детерминизм (два вызова → одинаковые байты, в том числе 100 одинаковых запросов), неизменность входа на всех маршрутах, P003 → `no_changes_needed`, ни одной автоматизации на `manual_only` для P001–P003, `suggested_scenario` каждого примера проходит валидацию сценария, синтетические процессы из 30 шагов и из 1 шага, нулевые времена (проценты `null`), лимит тела, заголовки безопасности, экономика, перестройка, самопроверка, слой ИИ без сети (подменный клиент), разбор враждебного ввода.

Фактический прогон (`.venv/bin/python -m pytest -q`, Python 3.12.15, macOS 26.7.1 arm64): **525 passed, 1560 subtests passed за 2,06 с**, одно предупреждение об устаревании в `starlette.testclient`.

| Файл | Тестов | Что проверяет |
|---|---|---|
| `tests/test_public.py` | 16 | Публичные P01–P16 |
| `tests/test_core.py` | 13 | Прежний фасад `core.py` и маршруты `/api/evaluate`, `/api/examples` |
| `tests/test_validation.py` | 34 | Схема, логика, сценарий, политики, пороги, сообщения, отдельное допущение об ожидании |
| `tests/test_analysis.py` | 40 | Сигналы, выбор технологий, вердикты, примеры V01–V10 |
| `tests/test_api.py` | 24 | Маршруты `/api/v1`, формат ошибок, коды ответов |
| `tests/test_hardening.py` | 37 | Unicode и разбор JSON, CSV, заголовки и CORS, обход путей, лимит частоты, нагрузка, крайние числа, детерминизм |
| `tests/test_economics.py` | 14 | `/economics`: формулы, отсутствие затрат, ошибки ввода |
| `tests/test_restructure.py` | 52 | `/restructure` и `/restructure/suggest`: операции, политики, ошибки |
| `tests/test_selfcheck.py` | 6 | `/selfcheck`: 16/16, детерминизм, изоляция сбоя одной проверки |
| `tests/test_ai.py` | 27 | Слой ИИ: резервный режим, проверка чисел, политики черновика, конфигурация, ошибки |
| `tests/test_review_fixes.py` | 77 | Исправления по ревью: разбор текста без отказа в обслуживании, ожидание по P15, машинные роли, лимиты `/ai`, политики перестройки, длинный `process_id`, `llm_assistant` без контроля, программа внедрения |
| `tests/test_acceptance_fixes.py` | 25 | Доработки по приёмке: раскрытие `/ai/explain`, тексты перестройки, русские названия политик и технологий, объём и ставка из текста, все ошибки CSV, `/meta` = каталог, ошибки схемы и политик сценария вместе |
| `tests/test_verdict_roles.py` | 154 | Вердикт согласован с таблицей этапов, проблемы уровня процесса, таблица машинных и человеческих ролей, сигнал высокой доли ошибок, отклонение технологии по описанию |
| `tests/test_external_review.py` | 6 | Внешняя проверка кода: объединение очень малых времён без ложной экономии, запрет автоматизации при переименовании этапа моделью, точка безубыточности при ухудшающем To-Be |
| **Итого** | **525** | |
