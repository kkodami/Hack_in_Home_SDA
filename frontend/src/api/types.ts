/**
 * Типы контракта /api/v1 — строго по docs/SPEC.md.
 * Входные данные (процесс, сценарий) — по data/process.schema.json и data/to_be.schema.json.
 */

/* ---------- Справочные перечисления ---------- */

export type ActionType =
  | 'data_entry'
  | 'document_analysis'
  | 'rule_check'
  | 'data_lookup'
  | 'expert_judgment'
  | 'approval'
  | 'notification'
  | 'reporting'
  | 'other';

export type AutomationPolicy = 'allow' | 'human_review' | 'manual_only';

export type Technology =
  | 'manual'
  | 'rules_api'
  | 'rpa'
  | 'classic_ml'
  | 'ocr_llm_human_review'
  | 'llm_assistant'
  | 'template_automation'
  | 'none';

export const TECHNOLOGIES: readonly Technology[] = [
  'manual',
  'none',
  'rules_api',
  'rpa',
  'template_automation',
  'classic_ml',
  'ocr_llm_human_review',
  'llm_assistant',
];

/* ---------- Процесс (process.schema.json) ---------- */

export interface ProcessStep {
  step_id: string;
  name: string;
  role: string;
  action_type: ActionType;
  processing_min: number;
  waiting_min: number;
  error_rate?: number;
  automation_policy: AutomationPolicy;
  next_steps: string[];
  description?: string;
}

export interface Process {
  process_id: string;
  name: string;
  description?: string;
  monthly_volume: number;
  hourly_cost_rub: number;
  steps: ProcessStep[];
}

/* ---------- Сценарий To-Be (to_be.schema.json) ---------- */

export interface ComparisonContext {
  monthly_volume?: number;
  hourly_cost_rub?: number;
}

export interface StepOverride {
  step_id: string;
  technology: Technology;
  rationale: string;
  processing_min?: number;
  processing_factor?: number;
  waiting_min?: number;
  waiting_factor?: number;
  processing_assumption?: string;
  waiting_assumption?: string;
  human_control?: string;
}

export interface Scenario {
  scenario_id: string;
  process_id: string;
  name: string;
  note?: string;
  comparison_context?: ComparisonContext;
  step_overrides: StepOverride[];
}

/* ---------- Ошибки ---------- */

export interface ApiErrorItem {
  code: string;
  path: string;
  message: string;
  hint?: string;
}

export interface ApiErrorBody {
  ok: false;
  errors: ApiErrorItem[];
}

export interface ApiWarning {
  code: string;
  path: string;
  message: string;
}

/* ---------- §2.1 /health ---------- */

export interface HealthResponse {
  ok: true;
  version: string;
}

/* ---------- §2.2 /meta ---------- */

export interface Engine {
  mode: 'rules' | string;
  llm_used: boolean;
  disclosure: string;
}

export interface MetaTechnology {
  id: Technology;
  name: string;
  description?: string;
  suitable_when?: string[];
  not_suitable_when?: string[];
  typical_risks?: string[];
  is_ai?: boolean;
}

export interface MetaNamed {
  id: string;
  name: string;
  description?: string;
}

export interface MetaThreshold {
  key: string;
  default: number;
  title?: string;
  description?: string;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
}

export interface MetaFormula {
  id: string;
  title?: string;
  expression: string;
}

/**
 * SPEC перечисляет содержимое /meta, но не фиксирует точную форму.
 * Клиент принимает и массивы, и словари (см. api/normalize.ts).
 */
export interface MetaResponse {
  ok?: true;
  technologies: MetaTechnology[] | Record<string, Omit<MetaTechnology, 'id'>>;
  action_types: MetaNamed[] | Record<string, string | Omit<MetaNamed, 'id'>>;
  policies?: MetaNamed[] | Record<string, string | Omit<MetaNamed, 'id'>>;
  automation_policies?: MetaNamed[] | Record<string, string | Omit<MetaNamed, 'id'>>;
  /** Пороги анализа (в ответе сервера — ключ settings). */
  settings?: MetaThreshold[] | Record<string, Omit<MetaThreshold, 'key'> | number>;
  thresholds?: MetaThreshold[] | Record<string, Omit<MetaThreshold, 'key'> | number>;
  default_settings?: Settings;
  formulas?: MetaFormula[] | Record<string, string>;
  engine: Engine;
}

/* ---------- §2.3 /samples ---------- */

export interface SampleInfo {
  id: string;
  name: string;
  description?: string | null;
  steps_count: number;
  has_scenario?: boolean;
}

/* ---------- §2.4 /process/validate ---------- */

export interface GraphNode {
  id: string;
  index: number;
}
export interface GraphEdge {
  source: string;
  target: string;
}

export interface ValidateProcessResponse {
  ok: true;
  process: Process;
  graph: { nodes: GraphNode[]; edges: GraphEdge[] };
  summary: { steps_count: number; edges_count: number; roles: string[]; has_error_rates: boolean };
  warnings: ApiWarning[];
}

/* ---------- KPI ---------- */

export interface Kpi {
  active_minutes: number;
  waiting_minutes: number;
  cycle_minutes: number;
  monthly_labor_hours: number;
  monthly_labor_cost_rub: number;
}

/* ---------- §2.5 /analyze ---------- */

export type Severity = 'high' | 'medium' | 'low';
export type SignalCode =
  | 'routine_manual_work'
  | 'high_active_share'
  | 'waiting_bottleneck'
  | 'high_error_rate'
  | string;

export interface Signal {
  code: SignalCode;
  severity: Severity;
  title: string;
  evidence: string;
  metric: string;
  value: number;
  threshold: number;
}

export interface StepFacts {
  processing_min: number;
  waiting_min: number;
  error_rate: number | null;
  active_share_pct: number | null;
  waiting_share_pct: number | null;
  wait_to_work_ratio: number | null;
  monthly_labor_hours: number;
  monthly_labor_cost_rub: number;
  already_automated: boolean;
  /** Готовая строка доли ошибок от сервера («8%», «нет данных»). */
  error_rate_display?: string;
  automated_reason?: string | null;
  role?: string;
  material?: boolean;
}

export type RecommendationKind = 'automate' | 'assist' | 'organizational' | 'keep';

export interface Risk {
  title: string;
  level: Severity;
  mitigation: string;
}

export interface EffectHypothesis {
  processing_factor: number | null;
  processing_assumption: string | null;
  waiting_factor: number | null;
  waiting_assumption: string | null;
  status: 'hypothesis';
  processing_min_after?: number | null;
  waiting_min_after?: number | null;
  monthly_labor_hours_saved?: number | null;
  gross_labor_saving_rub_per_month?: number | null;
}

export interface Recommendation {
  kind: RecommendationKind;
  technology: Technology;
  problem: string;
  rationale: string;
  arguments: string[];
  alternatives_rejected: { technology: Technology | string; reason: string }[];
  limitations: string[];
  risks: Risk[];
  human_control: string | null;
  policy_note: string;
  effect_hypothesis: EffectHypothesis;
}

export interface StepAnalysis {
  step_id: string;
  index: number;
  name?: string;
  /** Главное узкое место процесса по мнению сервера. */
  main_bottleneck?: boolean;
  facts: StepFacts;
  signals: Signal[];
  recommendation: Recommendation;
}

export interface Verdict {
  status: 'no_changes_needed' | 'improvements_suggested';
  title: string;
  summary: string;
  reasons: string[];
  flagged_steps?: string[];
  main_bottleneck_step_id?: string | null;
}

export type Settings = Record<string, number>;

export interface AnalyzeResponse {
  ok: true;
  engine: Engine;
  settings: Settings;
  as_is: Kpi;
  steps: StepAnalysis[];
  verdict: Verdict;
  suggested_scenario: Scenario;
  /** Расчёт по предлагаемому сценарию — гипотеза. */
  suggested_effect?: { to_be: Kpi; delta: CalcDelta; status?: string; note?: string } | null;
  warnings?: ApiWarning[];
}

/* ---------- §2.6 /scenario/validate, /calculate ---------- */

export type ValueSource = 'unchanged' | 'value' | 'factor';

export interface CalcStep {
  step_id: string;
  name?: string;
  technology: Technology | null;
  as_is: { processing_min: number; waiting_min: number };
  to_be: { processing_min: number; waiting_min: number };
  processing_source: ValueSource;
  waiting_source: ValueSource;
  processing_factor: number | null;
  waiting_factor: number | null;
  changed: boolean;
  rationale: string | null;
  processing_assumption: string | null;
  waiting_assumption: string | null;
  human_control: string | null;
}

export interface CalcDelta {
  active_saved_per_case_min: number;
  waiting_saved_per_case_min: number;
  cycle_saved_per_case_min: number;
  monthly_labor_hours_saved: number;
  gross_labor_saving_rub_per_month: number;
  active_reduction_percent: number | null;
  cycle_reduction_percent: number | null;
  waiting_reduction_percent?: number | null;
}

export interface CalcFormula {
  id: string;
  expression: string;
  substitution: string;
  result: number | null;
  /** as_is | to_be | delta */
  state?: string;
  title?: string;
}

export interface CalculateResponse {
  ok: true;
  context: {
    monthly_volume: number;
    hourly_cost_rub: number;
    original: { monthly_volume: number; hourly_cost_rub: number };
    overridden: boolean;
    overridden_fields?: string[];
  };
  as_is: Kpi;
  to_be: Kpi;
  delta: CalcDelta;
  steps: CalcStep[];
  graph_unchanged: boolean;
  warnings: ApiWarning[];
  formulas: CalcFormula[];
}

export interface ScenarioValidateResponse {
  ok: true;
  warnings: ApiWarning[];
  scenario?: Scenario;
}

/* ---------- §2.7 /import/csv ---------- */

export interface CsvImportRequest {
  csv: string;
  process: { process_id: string; name: string; monthly_volume: number; hourly_cost_rub: number };
}

export type CsvImportResponse = ValidateProcessResponse;

/* ---------- Дополнительно: GET /selfcheck ---------- */

export interface SelfCheckItem {
  id: string;
  title: string;
  what: string;
  expected: string;
  actual: string;
  passed: boolean;
  kind: 'technical' | 'expert' | string;
}

export interface SelfCheckResponse {
  ok?: boolean;
  passed: number;
  total: number;
  engine_version: string;
  checks: SelfCheckItem[];
}

/* ---------- Дополнительно: POST /economics ---------- */

export interface EconomicsCosts {
  one_time_rub?: number;
  monthly_rub?: number;
}

export interface EconomicsRequest {
  process: unknown;
  scenario: Scenario | null;
  costs: EconomicsCosts | null;
  horizon_months: number;
}

export interface EconomicsSensitivity {
  level: number;
  level_pct: number;
  to_be: Kpi;
  monthly_labor_hours_saved: number;
  gross_labor_saving_rub_per_month: number;
  net_monthly_saving_rub: number | null;
  payback_months: number | null;
  net_over_horizon_rub: number | null;
}

export interface EconomicsContribution {
  step_id: string;
  index: number;
  name: string;
  technology: Technology | null;
  processing_as_is_min: number;
  processing_to_be_min: number;
  active_saved_per_case_min: number;
  monthly_labor_hours_saved: number;
  saving_rub_per_month: number;
  share_pct: number | null;
  one_time_cost_rub: number | null;
  monthly_cost_rub: number | null;
}

export interface EconomicsFormula {
  id: string;
  expression: string;
  substitution: string;
  result: number | null;
}

export interface EconomicsResponse {
  ok: true;
  model: { id: string; title: string; status: string; separate_from_base: boolean; note: string };
  horizon_months: number;
  context: { monthly_volume: number; hourly_cost_rub: number; overridden: boolean; overridden_fields: string[] };
  gross: {
    gross_labor_saving_rub_per_month: number;
    monthly_labor_hours_saved: number;
    active_saved_per_case_min: number;
    saving_per_case_rub: number;
    as_is_monthly_labor_cost_rub: number;
    to_be_monthly_labor_cost_rub: number;
  };
  costs: { provided: boolean; one_time_rub: number | null; monthly_rub: number | null; note: string | null };
  net: {
    net_monthly_saving_rub: number | null;
    payback_months: number | null;
    payback_note: string | null;
    cumulative: { month: number; cumulative_net_rub: number }[] | null;
    net_over_horizon_rub: number | null;
    total_costs_over_horizon_rub: number | null;
    roi_over_horizon_pct: number | null;
    roi_note: string | null;
    note: string | null;
  };
  break_even: {
    saving_per_case_rub: number;
    current_monthly_volume: number;
    monthly_volume_break_even: number | null;
    monthly_volume_break_even_note: string | null;
    volume_for_payback_within_horizon: number | null;
    volume_for_payback_within_horizon_note: string | null;
  };
  sensitivity: EconomicsSensitivity[];
  step_contribution: EconomicsContribution[];
  assumptions: string[];
  formulas: EconomicsFormula[];
  warnings: ApiWarning[];
}

/* ---------- Дополнительно: перестройка графа ---------- */

export interface RestructureOperation {
  op: string;
  justification: string;
  time_assumption?: string;
  new_step?: Partial<ProcessStep> & { step_id: string; name: string };
  step_ids?: string[];
  [key: string]: unknown;
}

export interface RestructureSuggestion {
  id: string;
  kind: string;
  rules: string[];
  step_ids: string[];
  title: string;
  evidence: string[];
  rationale: string;
  caveats: string[];
  effect: { status: string; processing_min_default: number; waiting_min_default: number; note: string } | null;
  operation: RestructureOperation;
  conflicts_with: string[];
}

export interface RestructureSuggestResponse {
  ok: true;
  label: string;
  suggestions: RestructureSuggestion[];
  explanation: string;
  note: string;
}

export interface RestructureDiffItem {
  step_id: string;
  status: 'kept' | 'merged_result' | 'merged_into' | 'removed' | 'added' | 'moved' | 'updated' | string;
  from?: string[];
  into?: string;
  original_index?: number;
  new_index?: number;
}

export interface RestructureMessage {
  code: string;
  path: string;
  message: string;
}

export interface RestructureResponse {
  ok: true;
  label: string;
  original: Kpi;
  restructured: Kpi;
  delta: Record<string, number | null>;
  context: { monthly_volume: number; hourly_cost_rub: number };
  process: Process;
  diff: { steps: RestructureDiffItem[]; removed_count: number; added_count: number; merged_count: number };
  applied: { index: number; op: string; summary: string; justification: string }[];
  warnings: RestructureMessage[];
  assumptions: RestructureMessage[];
}

/* ---------- Дополнительно: ИИ под контролем ---------- */

export type AiMode = 'llm' | 'fallback_rules' | string;

export interface AiModeInfo {
  mode: AiMode;
  model: string | null;
  fallback_reason: string | null;
  disclosure: string;
}

export interface AiStatusResponse extends AiModeInfo {
  available: boolean;
}

export interface AiUnresolved {
  path: string;
  question: string;
  assumed?: unknown;
}

export interface AiDraftResponse extends AiModeInfo {
  ok: true;
  draft: Process | null;
  validation: { ok: boolean; errors: ApiErrorItem[]; warnings: ApiWarning[] };
  unresolved: AiUnresolved[];
  notes: string[];
  status: string;
}

export interface AiFact {
  id: string;
  label: string;
  value: unknown;
}

export interface AiExplainResponse extends AiModeInfo {
  ok: true;
  answer: string;
  grounded_facts: AiFact[];
  analysis_source: string;
}
