import Ajv2020 from 'ajv/dist/2020.js';
import processSchema from './data/process.schema.json' with { type: 'json' };
import scenarioSchema from './data/to_be.schema.json' with { type: 'json' };

const ajv = new Ajv2020({ strictRequired: false });
const checkProcess = ajv.compile(processSchema);
const checkScenario = ajv.compile(scenarioSchema);

export const technologies = {
  none: 'Без изменений', manual: 'Ручная работа', rules_api: 'Правила и API',
  rpa: 'RPA', classic_ml: 'Классический ML', ocr_llm_human_review: 'OCR и LLM с проверкой',
  llm_assistant: 'LLM-ассистент', template_automation: 'Автоматизация по шаблону',
};

function validate(check, input) {
  if (check(input)) return;
  const { instancePath, keyword, params } = check.errors[0];
  const messages = {
    required: 'заполните поле ' + params.missingProperty,
    additionalProperties: 'неизвестное поле ' + params.additionalProperty,
    not: 'задайте либо минуты, либо множитель для каждого показателя',
    minimum: 'значение должно быть не меньше ' + params.limit,
  };
  throw new Error((instancePath || 'JSON') + ' — ' + (messages[keyword] || 'значение не соответствует схеме'));
}

export function validateProcess(process) {
  validate(checkProcess, process);
  const ids = new Set();
  process.steps.forEach((step, index) => {
    if (ids.has(step.step_id)) throw new Error('Повторяется идентификатор этапа ' + step.step_id);
    ids.add(step.step_id);
    const next = process.steps[index + 1];
    if (step.next_steps.length !== Number(Boolean(next)) || step.next_steps[0] !== next?.step_id) {
      throw new Error('Некорректная связь next_steps у этапа ' + step.step_id);
    }
  });
  return process;
}

export function emptyScenario(process) {
  return { scenario_id: 'web', process_id: process.process_id, name: 'Пользовательский сценарий', step_overrides: [] };
}

export function compare(process, scenario) {
  validate(checkScenario, scenario);
  if (scenario.process_id !== process.process_id) throw new Error('Сценарий относится к другому процессу.');
  const steps = new Map(process.steps.map(step => [step.step_id, step]));
  const overrides = new Map();
  for (const change of scenario.step_overrides) {
    const step = steps.get(change.step_id);
    if (!step || overrides.has(change.step_id)) throw new Error('Неизвестный или повторяющийся этап ' + change.step_id);
    const automatic = !['manual', 'none'].includes(change.technology);
    if (step.automation_policy === 'manual_only' && automatic) {
      throw new Error('Этап «' + step.name + '» должен выполняться вручную.');
    }
    if (step.automation_policy === 'human_review' && automatic && !change.human_control?.trim()) {
      throw new Error('Укажите, кто и как подтверждает результат для этапа «' + step.name + '».');
    }
    overrides.set(change.step_id, change);
  }
  const context = {
    monthly_volume: process.monthly_volume,
    hourly_cost_rub: process.hourly_cost_rub,
    ...scenario.comparison_context,
  };
  const rows = process.steps.map(step => {
    const change = overrides.get(step.step_id);
    const processing = change?.processing_min ?? step.processing_min * (change?.processing_factor ?? 1);
    const waiting = change?.waiting_min ?? step.waiting_min * (change?.waiting_factor ?? 1);
    if (step.automation_policy === 'manual_only' && processing < step.processing_min) {
      throw new Error('Для ручного этапа «' + step.name + '» нельзя сокращать активное время.');
    }
    if (!Number.isFinite(processing + waiting)) throw new Error('Время этапа выходит за допустимые пределы.');
    return { step, change, processing, waiting };
  });
  const baseline = metrics(rows.map(({ step }) => [step.processing_min, step.waiting_min]), context);
  const proposed = metrics(rows.map(({ processing, waiting }) => [processing, waiting]), context);
  return { rows, baseline, proposed, context };
}

function metrics(times, context) {
  const active = times.reduce((sum, [processing]) => sum + processing, 0);
  const waiting = times.reduce((sum, [, delay]) => sum + delay, 0);
  const hours = context.monthly_volume * active / 60;
  const cost = hours * context.hourly_cost_rub;
  if (![active + waiting, hours, cost].every(Number.isFinite)) throw new Error('Итоговые показатели выходят за допустимые пределы.');
  return { active, waiting, cycle: active + waiting, hours, cost };
}
