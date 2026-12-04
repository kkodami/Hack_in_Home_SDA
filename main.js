import './style.css';
import { compare, emptyScenario, technologies, validateProcess } from './model.js';
import demoProcess from './data/processes/P001.json';
import demoScenario from './data/scenario_P001_to_be.json';

const $ = id => document.getElementById(id);
const format = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 }).format;
const rubles = value => format(value) + ' ₽';
const policies = { allow: 'Автоматизация разрешена', human_review: 'Требуется проверка человеком', manual_only: 'Выполняет человек' };
const timeFields = [['processing', 'Работа'], ['waiting', 'Ожидание']];
let process;
let scenario;
let editing;
let recommendations = new Map();
let analysisRequest;
const analysisPrompt = $('analysis-status').textContent;
let loadSequence = 0;

function node(tag, value = '', className = '') {
  const element = document.createElement(tag);
  element.textContent = value;
  element.className = className;
  return element;
}

function notice(id, message = '') {
  $(id).textContent = message;
  $(id).hidden = !message;
}

function load(nextProcess, nextScenario) {
  validateProcess(nextProcess);
  nextScenario ??= emptyScenario(nextProcess);
  const result = compare(nextProcess, nextScenario);
  analysisRequest?.abort();
  recommendations = new Map();
  $('analysis-status').textContent = analysisPrompt;
  $('analyze').disabled = false;
  process = nextProcess;
  scenario = nextScenario;
  render(result);
}

function update(nextScenario) {
  const result = compare(process, nextScenario);
  scenario = nextScenario;
  render(result);
}

function render({ rows, baseline, proposed, context }) {
  $('workspace').hidden = false;
  $('process-id').textContent = process.process_id;
  $('process-name').textContent = process.name;
  $('step-count').textContent = rows.length + ' эт. · ' + (rows.length - 1) + ' связ.';
  notice('scenario-note', scenario.note);
  $('saving').textContent = rubles(baseline.cost - proposed.cost) + '/мес.';
  $('hours-saved').textContent = format(baseline.hours - proposed.hours) + ' ч/мес.';
  const metrics = [
    ['Работа, мин', 'active'], ['Ожидание, мин', 'waiting'], ['Цикл, мин', 'cycle'],
    ['Трудозатраты, ч/мес.', 'hours'], ['Стоимость, ₽/мес.', 'cost'],
  ];
  $('metrics').replaceChildren(...metrics.map(([label, key]) => {
    const row = node('tr');
    const title = node('th', label);
    title.scope = 'row';
    row.append(title, node('td', format(baseline[key])), node('td', format(proposed[key])));
    return row;
  }));
  for (const [field, value] of Object.entries(context)) $('context').elements[field].value = value;
  $('reset-context').disabled = !scenario.comparison_context;
  $('flow').replaceChildren(...rows.map(renderStep));
}

function times(active, waiting) {
  const group = node('div', '', 'times');
  group.append(node('strong', format(active) + ' мин'), node('small', 'ожидание ' + format(waiting) + ' мин'));
  return group;
}

function renderStep(row) {
  const { step, change, processing, waiting } = row;
  const item = node('li');
  const line = node('div', '', 'step');
  const title = node('div');
  title.append(node('strong', step.name), node('small', step.role), node('small', policies[step.automation_policy]));
  const after = times(processing, waiting);
  after.append(node('small', technologies[change?.technology ?? (step.automation_policy === 'manual_only' ? 'manual' : 'none')]));
  line.append(title, times(step.processing_min, step.waiting_min), after);
  const tools = node('div', '', 'step-tools');
  const edit = node('button', 'Изменить этап');
  edit.type = 'button';
  edit.setAttribute('aria-label', 'Изменить этап «' + step.name + '»');
  edit.addEventListener('click', () => openEditor(step, change));
  tools.append(edit);
  if (change) {
    const details = node('details');
    details.append(node('summary', 'Допущения и контроль'));
    for (const [label, value] of [
      ['Обоснование', change.rationale], ['Работа', change.processing_assumption],
      ['Ожидание', change.waiting_assumption], ['Контроль', change.human_control],
    ]) {
      if (value) details.append(node('p', label + ' — ' + value));
    }
    tools.append(details);
  }
  const recommendation = recommendations.get(step.step_id);
  if (recommendation) {
    const details = node('details', '', 'recommendation');
    details.append(node('summary', 'Рекомендация · ' + technologies[recommendation.technology]));
    for (const signal of recommendation.signals) details.append(node('p', signal));
    for (const [label, text] of [
      ['Основание', recommendation.rationale], ['Ограничение', recommendation.limitation],
      ['Гипотеза эффекта', recommendation.effect_hypothesis], ['Контроль', recommendation.human_control],
    ]) {
      if (text) details.append(node('p', label + ' — ' + text));
    }
    const apply = node('button', 'Открыть в редакторе');
    apply.addEventListener('click', () => openEditor(step, {
      ...change, technology: recommendation.technology, rationale: recommendation.rationale,
      human_control: recommendation.human_control ?? change?.human_control,
    }));
    details.append(apply);
    tools.append(details);
  }
  item.append(line, tools);
  return item;
}

function openEditor(step, change) {
  editing = step.step_id;
  $('step-title').textContent = step.name;
  $('step-policy').textContent = policies[step.automation_policy];
  const form = $('step-form');
  const { technology, rationale, human_control: control } = form.elements;
  technology.replaceChildren(...Object.entries(technologies)
    .filter(([id]) => step.automation_policy !== 'manual_only' || ['none', 'manual'].includes(id))
    .map(([id, label]) => new Option(label, id)));
  technology.value = change?.technology ?? (step.automation_policy === 'manual_only' ? 'manual' : 'none');
  rationale.value = change?.rationale ?? '';
  control.value = change?.human_control ?? '';
  $('control-label').hidden = step.automation_policy !== 'human_review';
  $('time-fields').replaceChildren(...timeFields.map(([key, title]) => {
    const group = node('fieldset');
    group.append(node('legend', title));
    const mode = node('select');
    mode.name = key + '_mode';
    mode.setAttribute('aria-label', title + ' — способ задания');
    mode.append(new Option('Как в As-Is', ''), new Option('Минуты', 'min'), new Option('Множитель', 'factor'));
    mode.value = change?.[key + '_min'] !== undefined ? 'min' : change?.[key + '_factor'] !== undefined ? 'factor' : '';
    const value = node('input');
    value.name = key + '_value';
    value.type = 'number';
    value.min = '0';
    value.step = 'any';
    value.setAttribute('aria-label', title + ' — значение');
    value.value = change?.[key + '_' + mode.value] ?? '';
    const assumption = node('input');
    assumption.name = key + '_assumption';
    assumption.placeholder = 'Обоснование допущения';
    assumption.setAttribute('aria-label', title + ' — обоснование допущения');
    assumption.value = change?.[assumption.name] ?? '';
    const toggle = () => {
      for (const control of [value, assumption]) control.hidden = control.disabled = !mode.value;
      value.required = assumption.required = Boolean(mode.value);
    };
    mode.addEventListener('change', toggle);
    toggle();
    group.append(mode, value, assumption);
    return group;
  }));
  notice('edit-error');
  $('editor').showModal();
}

$('step-form').addEventListener('submit', event => {
  event.preventDefault();
  const data = new FormData(event.currentTarget);
  const change = { step_id: editing, technology: data.get('technology'), rationale: data.get('rationale').trim() };
  const control = data.get('human_control').trim();
  if (control) change.human_control = control;
  for (const [key] of timeFields) {
    const mode = data.get(key + '_mode');
    if (!mode) continue;
    change[key + '_' + mode] = Number(data.get(key + '_value'));
    change[key + '_assumption'] = data.get(key + '_assumption').trim();
  }
  try {
    const remaining = scenario.step_overrides.filter(item => item.step_id !== editing);
    update({ ...scenario, step_overrides: [...remaining, change] });
    notice('file-error');
    $('editor').close();
  } catch (error) {
    notice('edit-error', error.message);
  }
});

function attempt(action) {
  try {
    action();
    notice('file-error');
  } catch (error) {
    notice('file-error', error.message);
  }
}

function importFile(id, apply) {
  $(id).addEventListener('change', async ({ currentTarget }) => {
    const file = currentTarget.files[0];
    currentTarget.value = '';
    if (!file) return;
    const sequence = ++loadSequence;
    try {
      const input = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
      if (sequence === loadSequence) attempt(() => apply(input));
    } catch (error) {
      if (sequence === loadSequence) notice('file-error', error instanceof SyntaxError ? 'Файл содержит некорректный JSON.' : 'Не удалось прочитать файл.');
    }
  });
}

importFile('process-file', load);
importFile('scenario-file', update);
$('demo').addEventListener('click', () => {
  loadSequence++;
  attempt(() => load(demoProcess, demoScenario));
});
$('reset').addEventListener('click', () => {
  loadSequence++;
  attempt(() => update(emptyScenario(process)));
});
$('cancel').addEventListener('click', () => $('editor').close());
$('context').addEventListener('submit', event => {
  event.preventDefault();
  const comparison_context = Object.fromEntries([...new FormData(event.currentTarget)].map(([key, value]) => [key, Number(value)]));
  attempt(() => update({ ...scenario, comparison_context }));
});
$('reset-context').addEventListener('click', () => {
  const { comparison_context, ...next } = scenario;
  attempt(() => update(next));
});

const preview = compare(demoProcess, demoScenario);
$('preview-before').textContent = format(preview.baseline.cycle) + ' мин';
$('preview-after').textContent = format(preview.proposed.cycle) + ' мин';
$('preview-bar').style.width = (100 * preview.proposed.cycle / preview.baseline.cycle) + '%';

$('analyze').addEventListener('click', async () => {
  const request = new AbortController();
  analysisRequest = request;
  $('analyze').disabled = true;
  $('analysis-status').textContent = 'Анализируем этапы…';
  try {
    const response = await fetch('/api/evaluate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ process }), signal: request.signal,
    });
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error('Сервис анализа недоступен. Проверьте запуск FastAPI и повторите попытку.');
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Сервис анализа вернул ошибку.');
    if (request.signal.aborted) return;
    recommendations = new Map(data.analysis.recommendations.map(rec => [rec.step_id, rec]));
    render(compare(process, scenario));
    $('analysis-status').textContent = data.analysis.summary + '. Обоснования доступны в карточках этапов.';
  } catch (error) {
    if (!request.signal.aborted) $('analysis-status').textContent = error.message;
  } finally {
    if (!request.signal.aborted) $('analyze').disabled = false;
  }
});
