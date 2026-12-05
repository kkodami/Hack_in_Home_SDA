/**
 * Черновик сценария To-Be в интерфейсе и его сериализация в JSON по to_be.schema.json.
 * Никаких расчётов KPI здесь нет — только преобразование пользовательского ввода.
 */
import type { Process, ProcessStep, Scenario, StepOverride, Technology } from '../api/types';
import { dict } from './dict';
import { numToInput, parseNum } from './format';

export type Mode = 'unchanged' | 'value' | 'factor';

export interface MetricDraft {
  mode: Mode;
  input: string;
  assumption: string;
}

export interface StepDraft {
  technology: Technology;
  rationale: string;
  processing: MetricDraft;
  waiting: MetricDraft;
  human_control: string;
}

export interface ScenarioDraft {
  scenario_id: string;
  name: string;
  note: string;
  steps: Record<string, StepDraft>;
  volume: number | null;
  rate: number | null;
  /** Общий what-if множитель активного времени для автоматизируемых этапов. */
  globalFactor: number | null;
}

export const AUTOMATION_FREE: ReadonlySet<Technology> = new Set<Technology>(['manual', 'none']);

/** Черновик текста допущения: подставляется, когда пользователь задал своё время, а объяснение ещё не написал. */
export const ASSUMPTION_DRAFT = 'Допущение пользователя: уточнить основание до пилота.';
/** Черновик обоснования, когда технология выбрана вручную и не совпадает с рекомендацией. */
export const RATIONALE_DRAFT = 'Выбор пользователя: уточнить обоснование до пилота.';

export function emptyMetric(): MetricDraft {
  return { mode: 'unchanged', input: '', assumption: '' };
}

/** Серверный предел длины коротких строк (scenario_id, name): LIMITS.max_short_string. */
const MAX_SHORT_STRING = 200;

/** Обрезка по символам Юникода (сервер считает так же), без разрыва суррогатных пар. */
function clip(s: string, max = MAX_SHORT_STRING): string {
  if (s.length <= max) return s;
  const chars = Array.from(s);
  return chars.length > max ? chars.slice(0, max).join('') : s;
}

/** Идентификатор и название сценария по умолчанию: при длинном process_id укладываются в серверный предел. */
function defaultScenarioId(process: Process): string {
  return clip(`UI-${process.process_id}`);
}

function defaultScenarioName(process: Process): string {
  return clip(`Сценарий To-Be для ${process.process_id}`);
}

export function emptyDraft(process: Process): ScenarioDraft {
  return {
    scenario_id: defaultScenarioId(process),
    name: defaultScenarioName(process),
    note: 'Гипотезы аналитика; исходный As-Is не изменяется.',
    /* step_id — произвольная строка, в том числе «constructor» и «__proto__»: словарь без прототипа. */
    steps: dict<StepDraft>(),
    volume: null,
    rate: null,
    globalFactor: null,
  };
}

function metricFrom(value: number | undefined, factor: number | undefined, assumption: string | undefined): MetricDraft {
  if (typeof factor === 'number') return { mode: 'factor', input: numToInput(factor), assumption: assumption ?? '' };
  if (typeof value === 'number') return { mode: 'value', input: numToInput(value), assumption: assumption ?? '' };
  return { mode: 'unchanged', input: '', assumption: assumption ?? '' };
}

export function stepDraftFromOverride(o: StepOverride): StepDraft {
  return {
    technology: o.technology,
    rationale: o.rationale ?? '',
    processing: metricFrom(o.processing_min, o.processing_factor, o.processing_assumption),
    waiting: metricFrom(o.waiting_min, o.waiting_factor, o.waiting_assumption),
    human_control: o.human_control ?? '',
  };
}

export function draftFromScenario(process: Process, s: Scenario): ScenarioDraft {
  const base = emptyDraft(process);
  const steps = dict<StepDraft>();
  for (const o of s.step_overrides ?? []) steps[o.step_id] = stepDraftFromOverride(o);
  return {
    ...base,
    scenario_id: s.scenario_id || base.scenario_id,
    name: s.name || base.name,
    note: s.note ?? '',
    steps,
    volume: s.comparison_context?.monthly_volume ?? null,
    rate: s.comparison_context?.hourly_cost_rub ?? null,
  };
}

export function isAutomatable(step: ProcessStep, d: StepDraft | undefined): boolean {
  return !!d && step.automation_policy !== 'manual_only' && !AUTOMATION_FREE.has(d.technology);
}

export function globalAssumption(f: number): string {
  return `Общий сценарный множитель активного времени ×${numToInput(f)} для автоматизируемых этапов — гипотеза для оценки чувствительности, не подтверждённый эффект.`;
}

/** Ключ локальной ошибки: `${step_id}.${field}`; в step_id могут быть точки, в field их нет. */
export type LocalErrors = Record<string, string>;

export interface Serialized {
  scenario: Scenario | null;
  /** Индекс в step_overrides → step_id, чтобы сопоставлять ошибки сервера с этапами. */
  order: string[];
  localErrors: LocalErrors;
  /** Этапы, на которые действует общий множитель. */
  globalApplied: string[];
}

export function serialize(process: Process, d: ScenarioDraft, opts: { forExport?: boolean } = {}): Serialized {
  const localErrors: LocalErrors = {};
  const overrides: StepOverride[] = [];
  const order: string[] = [];
  const globalApplied: string[] = [];

  for (const step of process.steps) {
    const sd = d.steps[step.step_id];
    if (!sd) continue;
    const o: StepOverride = { step_id: step.step_id, technology: sd.technology, rationale: sd.rationale.trim() };
    if (!o.rationale) localErrors[`${step.step_id}.rationale`] = 'Укажите обоснование выбора технологии.';

    let proc = sd.processing;
    if (d.globalFactor !== null && isAutomatable(step, sd)) {
      proc = { mode: 'factor', input: numToInput(d.globalFactor), assumption: globalAssumption(d.globalFactor) };
      globalApplied.push(step.step_id);
    }

    const put = (m: MetricDraft, field: 'processing' | 'waiting') => {
      if (m.mode === 'unchanged') return;
      const n = parseNum(m.input);
      if (n === null) {
        localErrors[`${step.step_id}.${field}`] = 'Введите число, например 0,5 или 12.';
        return;
      }
      if (n < 0) {
        localErrors[`${step.step_id}.${field}`] = 'Значение не может быть отрицательным.';
        return;
      }
      if (m.mode === 'value') o[`${field}_min`] = n;
      else o[`${field}_factor`] = n;
      const a = m.assumption.trim();
      if (a) o[`${field}_assumption`] = a;
      else localErrors[`${step.step_id}.${field}_assumption`] = 'Опишите допущение: на чём основано изменение времени.';
    };
    put(proc, 'processing');
    put(sd.waiting, 'waiting');

    const hc = sd.human_control.trim();
    if (hc) o.human_control = hc;
    else if (step.automation_policy === 'human_review' && !AUTOMATION_FREE.has(sd.technology)) {
      localErrors[`${step.step_id}.human_control`] = 'Для этапа с проверкой человеком укажите, кто и как подтверждает результат.';
    }

    overrides.push(o);
    order.push(step.step_id);
  }

  const ctx: Scenario['comparison_context'] = {};
  if (d.volume !== null && d.volume !== process.monthly_volume) ctx.monthly_volume = d.volume;
  if (d.rate !== null && d.rate !== process.hourly_cost_rub) ctx.hourly_cost_rub = d.rate;
  const hasCtx = Object.keys(ctx).length > 0;

  if (!opts.forExport && overrides.length === 0 && !hasCtx) {
    return { scenario: null, order, localErrors, globalApplied };
  }
  const scenario: Scenario = {
    scenario_id: d.scenario_id || defaultScenarioId(process),
    process_id: process.process_id,
    name: d.name || defaultScenarioName(process),
    ...(d.note.trim() ? { note: d.note.trim() } : {}),
    ...(hasCtx ? { comparison_context: ctx } : {}),
    step_overrides: overrides,
  };
  return { scenario, order, localErrors, globalApplied };
}

/** Разбор пути ошибки сервера вида `step_overrides[2].processing_assumption`. */
export function parseOverridePath(path: string): { index: number; field: string } | null {
  const m = /step_overrides\[(\d+)\](?:\.([a-z_]+))?/.exec(path);
  if (!m) return null;
  return { index: Number(m[1]), field: m[2] ?? '' };
}

/** Поле сервера → поле редактора. */
export function editorField(field: string): string {
  if (field === 'processing_min' || field === 'processing_factor') return 'processing';
  if (field === 'waiting_min' || field === 'waiting_factor') return 'waiting';
  return field || 'step';
}
