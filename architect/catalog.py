"""Справочник: технологии, типы действий, политики, пороги анализа, формулы.

Всё, что использует движок анализа, раскрыто здесь и отдаётся через GET /api/v1/meta.
"""
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
STATIC_DIR = ROOT_DIR / "static"

ENGINE = {
    "mode": "rules",
    "llm_used": False,
    "disclosure": (
        "Анализ выполняет детерминированный набор раскрытых правил: пороги, таблица выбора "
        "технологии по типу действия и политике автоматизации, ключевые слова описания как "
        "слабый уточняющий признак. Языковые модели, обучение на примерах и внешние сервисы "
        "не вызываются; одинаковый вход всегда даёт одинаковый ответ. Названия технологий "
        "описывают возможные изменения процесса, а не подключённые системы. Эффекты — гипотезы "
        "до пилота; денежный показатель — условная валовая экономия трудозатрат, не ROI."
    ),
}

AUTOMATION_TECHNOLOGIES = ("rules_api", "rpa", "classic_ml", "ocr_llm_human_review",
                           "llm_assistant", "template_automation")
NON_AUTOMATION_TECHNOLOGIES = ("manual", "none")

TECHNOLOGIES = [
    {
        "id": "manual",
        "name": "Ручное выполнение",
        "description": "Этап выполняет сотрудник; технологических изменений не вносится.",
        "suitable_when": [
            "политика этапа manual_only",
            "решение требует персональной ответственности (утверждение, экспертное суждение)",
            "объём работы ниже порога существенности и автоматизация не окупится",
        ],
        "not_suitable_when": [
            "массовая рутинная операция по устойчивым правилам с заметными трудозатратами",
        ],
        "typical_risks": ["ошибки ручного переноса и усталости", "зависимость от доступности исполнителя"],
        "is_ai": False,
    },
    {
        "id": "rules_api",
        "name": "Правила, API и интеграции",
        "description": "Детерминированные правила, валидация полей и обмен данными между системами через API.",
        "suitable_when": [
            "данные структурированы, правила известны и формализуемы",
            "есть или может быть создан API источника",
            "результат должен быть воспроизводимым и проверяемым аудитом",
        ],
        "not_suitable_when": [
            "вход — сканы или свободный текст",
            "у источника нет API и доработка невозможна",
            "решение требует экспертного суждения",
        ],
        "typical_risks": ["неполнота правил и необработанные исключения", "изменение формата источника",
                          "недоступность смежной системы"],
        "is_ai": False,
    },
    {
        "id": "rpa",
        "name": "Роботизация интерфейса (RPA)",
        "description": "Программный робот повторяет действия пользователя в интерфейсе системы без API.",
        "suitable_when": [
            "унаследованная система без API, доработка которой дорога или невозможна",
            "стабильный интерфейс и повторяющиеся шаги",
        ],
        "not_suitable_when": [
            "у системы есть API (интеграция надёжнее)",
            "интерфейс часто меняется",
            "нужна интерпретация неструктурированных данных",
        ],
        "typical_risks": ["хрупкость при изменении экранов", "скрытые сбои без мониторинга",
                          "учётные записи роботов и права доступа"],
        "is_ai": False,
    },
    {
        "id": "classic_ml",
        "name": "Классическое машинное обучение",
        "description": "Скоринг, классификация, приоритизация на исторических данных; поддержка решения человека.",
        "suitable_when": [
            "есть размеченная история решений достаточного объёма",
            "нужна оценка или приоритет, а решение остаётся за человеком",
        ],
        "not_suitable_when": [
            "нет истории решений и разметки",
            "правила известны и детерминированы",
            "требуется генерация текста",
        ],
        "typical_risks": ["смещение и дрейф данных", "непрозрачность факторов",
                          "автоматическое доверие к оценке модели"],
        "is_ai": True,
    },
    {
        "id": "ocr_llm_human_review",
        "name": "Извлечение из документов (OCR/LLM) с проверкой человеком",
        "description": "Распознавание и извлечение полей из документов, предварительная проверка полноты; результат подтверждает сотрудник.",
        "suitable_when": [
            "входные документы неструктурированы или поступают сканами",
            "ручной перенос и просмотр документов занимает заметное время",
            "есть сотрудник, который подтверждает результат",
        ],
        "not_suitable_when": [
            "данные уже приходят структурированно (достаточно правил и API)",
            "нет возможности проверять результат человеком",
        ],
        "typical_risks": ["ошибки распознавания", "выдуманные или пропущенные факты",
                          "персональные данные во внешнем контуре"],
        "is_ai": True,
    },
    {
        "id": "llm_assistant",
        "name": "Помощник на языковой модели",
        "description": "Черновики текстов и пояснений; автономных решений не принимает, всё проверяет человек.",
        "suitable_when": [
            "основная работа — подготовка свободного текста",
            "человек проверяет и утверждает каждый результат",
        ],
        "not_suitable_when": [
            "задача решается фиксированными правилами или шаблоном",
            "нужно автономное решение без проверки",
            "критична точная воспроизводимость результата",
        ],
        "typical_risks": ["искажение цифр и фактов", "невоспроизводимость формулировок",
                          "утечка данных в запросах"],
        "is_ai": True,
    },
    {
        "id": "template_automation",
        "name": "Шаблонная автоматизация",
        "description": "Автоматическое формирование и отправка документов и сообщений по утверждённым шаблонам.",
        "suitable_when": [
            "результат стандартизирован (уведомление, типовой отчёт)",
            "данные для подстановки доступны в системе",
        ],
        "not_suitable_when": [
            "каждый результат уникален по содержанию",
            "нет стабильного источника данных для подстановки",
        ],
        "typical_risks": ["ошибка в шаблоне тиражируется на все экземпляры", "устаревшие данные подстановки"],
        "is_ai": False,
    },
    {
        "id": "none",
        "name": "Изменения не требуются",
        "description": "Этап уже эффективен или уже автоматизирован; улучшение не предлагается.",
        "suitable_when": [
            "этап уже выполняет сервис",
            "показатели ниже порогов существенности",
        ],
        "not_suitable_when": ["есть существенный сигнал по времени, ожиданию или ошибкам"],
        "typical_risks": ["пороговая модель не видит проблем, не отражённых в данных"],
        "is_ai": False,
    },
]
TECHNOLOGY_BY_ID = {t["id"]: t for t in TECHNOLOGIES}

ACTION_TYPES = [
    {"id": "data_entry", "name": "Ввод данных", "description": "Перенос и ввод данных в систему."},
    {"id": "document_analysis", "name": "Анализ документов", "description": "Проверка полноты и содержания документов."},
    {"id": "rule_check", "name": "Проверка по правилам", "description": "Сопоставление данных с заранее заданными правилами."},
    {"id": "data_lookup", "name": "Поиск и сбор данных", "description": "Получение данных из систем и источников."},
    {"id": "expert_judgment", "name": "Экспертная оценка", "description": "Суждение специалиста, не сводимое к фиксированным правилам."},
    {"id": "approval", "name": "Согласование", "description": "Утверждение ответственным лицом."},
    {"id": "notification", "name": "Уведомление", "description": "Информирование участников процесса."},
    {"id": "reporting", "name": "Отчётность", "description": "Подготовка отчётов и пояснений."},
    {"id": "other", "name": "Прочее", "description": "Действие, не отнесённое к типовым категориям."},
]
ACTION_NAME = {a["id"]: a["name"] for a in ACTION_TYPES}

POLICIES = [
    {"id": "allow", "name": "Автоматизация допустима",
     "description": "Автоматизация возможна, но не обязательна."},
    {"id": "human_review", "name": "Только с проверкой человеком",
     "description": "Любой автоматизированный результат проверяет и подтверждает человек (human_control обязателен)."},
    {"id": "manual_only", "name": "Только вручную",
     "description": "Выполнение остаётся за человеком; сокращение активного времени за счёт автоматизации недопустимо. Ожидание можно менять только организационной гипотезой."},
]
POLICY_NAME = {p["id"]: p["name"] for p in POLICIES}

# Пороги анализа: значение по умолчанию, допустимый диапазон, смысл.
SETTINGS = [
    {"key": "min_processing_min", "default": 3, "min": 0, "max": 1440, "unit": "мин",
     "description": "Активное время этапа ниже порога — автоматизация несущественна."},
    {"key": "min_monthly_hours", "default": 10, "min": 0, "max": 1000000, "unit": "ч/мес",
     "description": "Месячные трудозатраты этапа ниже порога — эффект несущественен."},
    {"key": "high_active_share_pct", "default": 25, "min": 0, "max": 100, "unit": "%",
     "description": "Доля этапа в суммарном активном времени процесса, начиная с которой этап считается крупным."},
    {"key": "min_waiting_min", "default": 30, "min": 0, "max": 1000000, "unit": "мин",
     "description": "Ожидание ниже порога — этап не считается узким местом."},
    {"key": "high_waiting_share_pct", "default": 30, "min": 0, "max": 100, "unit": "%",
     "description": "Доля этапа в суммарном ожидании процесса."},
    {"key": "high_wait_to_work_ratio", "default": 3, "min": 0, "max": 100000, "unit": "раз",
     "description": "Во сколько раз ожидание этапа больше его активного времени."},
    {"key": "error_rate_medium", "default": 0.03, "min": 0, "max": 1, "unit": "доля",
     "description": "Заметная доля ошибок (сигнал средней важности)."},
    {"key": "error_rate_high", "default": 0.05, "min": 0, "max": 1, "unit": "доля",
     "description": "Высокая доля ошибок (сигнал высокой важности)."},
]
DEFAULT_SETTINGS = {s["key"]: s["default"] for s in SETTINGS}
SETTINGS_BY_KEY = {s["key"]: s for s in SETTINGS}

AUTOMATED_ROLES = ("сервис", "система", "робот", "api", "автомат", "bot", "service", "system")
ROUTINE_ACTIONS = ("data_entry", "rule_check", "data_lookup", "notification", "reporting", "document_analysis")

# Ключевые слова описания этапа — слабый уточняющий признак (поиск подстроки без учёта регистра).
KEYWORDS = {
    "scan": ("скан", "фото", "бумажн", "неструктур", "pdf", "рукопис", "изображен"),
    "no_api": ("нет api", "без api", "api отсутств", "унаследован", "legacy", "интерфейс", "нет интеграц"),
    "free_text": ("текст", "комментар", "объяснен", "пояснен"),
    "structured": ("структурир", "стандартн", "шаблон", "фиксированн", "правил", "формул", "детерминир", "регулярн", "типов"),
}

# Множители активного времени по умолчанию — гипотезы, не измеренные эффекты.
DEFAULT_PROCESSING_FACTORS = {
    ("data_entry", "rules_api"): 0.4,
    ("data_entry", "ocr_llm_human_review"): 0.5,
    ("data_entry", "rpa"): 0.5,
    ("rule_check", "rules_api"): 0.35,
    ("data_lookup", "rules_api"): 0.3,
    ("data_lookup", "rpa"): 0.5,
    ("document_analysis", "ocr_llm_human_review"): 0.5,
    ("notification", "template_automation"): 0.3,
    ("reporting", "llm_assistant"): 0.6,
    ("reporting", "template_automation"): 0.4,
    ("expert_judgment", "classic_ml"): 0.7,
}
WAITING_FACTOR_AUTOMATED = 0.85
WAITING_FACTOR_MANUAL = 0.9

SIGNALS = [
    {"code": "routine_manual_work", "title": "Рутинная ручная работа",
     "rule": "тип действия ∈ {data_entry, rule_check, data_lookup, notification, reporting, document_analysis}, "
             "этап не автоматизирован, processing_min ≥ min_processing_min и месячные часы ≥ min_monthly_hours",
     "severity": "low при < 3×min_monthly_hours, medium при < 10×min_monthly_hours, иначе high"},
    {"code": "high_active_share", "title": "Крупная доля активного времени",
     "rule": "доля этапа в активном времени ≥ high_active_share_pct, processing_min ≥ min_processing_min и месячные часы ≥ min_monthly_hours",
     "severity": "high при доле ≥ 2×high_active_share_pct, иначе medium"},
    {"code": "waiting_bottleneck", "title": "Узкое место по ожиданию",
     "rule": "waiting_min ≥ min_waiting_min и (доля в ожидании ≥ high_waiting_share_pct или ожидание/работа ≥ high_wait_to_work_ratio)",
     "severity": "high при доле ≥ 2×high_waiting_share_pct или отношении ≥ 3×high_wait_to_work_ratio, иначе medium"},
    {"code": "high_error_rate", "title": "Высокая доля ошибок",
     "rule": "error_rate ≥ error_rate_medium и processing_min ≥ min_processing_min; отсутствие error_rate — не сигнал",
     "severity": "high при error_rate ≥ error_rate_high, иначе medium"},
]

FORMULAS = [
    {"id": "active_minutes", "expression": "active_minutes = Σ processing_min"},
    {"id": "waiting_minutes", "expression": "waiting_minutes = Σ waiting_min"},
    {"id": "cycle_minutes", "expression": "cycle_minutes = active_minutes + waiting_minutes"},
    {"id": "monthly_labor_hours", "expression": "monthly_labor_hours = monthly_volume × active_minutes / 60"},
    {"id": "monthly_labor_cost_rub", "expression": "monthly_labor_cost_rub = monthly_labor_hours × hourly_cost_rub"},
    {"id": "monthly_labor_hours_saved", "expression": "monthly_labor_hours_saved = hours_as_is − hours_to_be"},
    {"id": "gross_labor_saving_rub_per_month", "expression": "gross_labor_saving_rub_per_month = cost_as_is − cost_to_be"},
    {"id": "active_reduction_percent",
     "expression": "active_reduction_percent = (active_as_is − active_to_be) / active_as_is × 100; null при active_as_is = 0"},
    {"id": "cycle_reduction_percent",
     "expression": "cycle_reduction_percent = (cycle_as_is − cycle_to_be) / cycle_as_is × 100; null при cycle_as_is = 0"},
    {"id": "to_be_step_time",
     "expression": "to_be = прямое значение, либо original_as_is × factor; множитель всегда от исходного As-Is"},
]
CALCULATION_NOTES = [
    "Расчёт в десятичной арифметике без промежуточного округления; в ответе — 6 знаков (ROUND_HALF_UP).",
    "comparison_context (объём и ставка) применяется к обоим состояниям — As-Is и To-Be.",
    "error_rate в формулы не входит; ожидание не входит в стоимость труда.",
    "Показатели могут быть отрицательными (ухудшение); при нулевом знаменателе процент равен null.",
    "Денежный показатель — условная валовая экономия трудозатрат, не ROI: затраты на внедрение не учтены.",
]

LIMITS = {
    "max_body_bytes": 256 * 1024,
    "max_steps": 30,
    "max_short_string": 200,
    "max_long_string": 2000,
    "max_abs_number": 1_000_000_000,
    "min_abs_nonzero": 1e-9,
    "max_json_depth": 32,
    "max_errors": 50,
}
