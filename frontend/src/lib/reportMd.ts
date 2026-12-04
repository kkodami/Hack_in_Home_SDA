import { KIND_LABEL, techName, type MetaView } from '../api/normalize';
import type { AnalyzeResponse, CalculateResponse, Process } from '../api/types';
import type { StepView } from '../components/stepModel';
import { factor, hours, integer, isNum, minutes, money, pct, plural, rate, signed } from './format';

const STATE: Record<string, string> = { as_is: 'As-Is: ', to_be: 'To-Be: ', delta: 'Разница: ' };

function sentence(t: string): string {
  const x = t.trim().replace(/[.;\s]+$/, '');
  return x ? `${x}.` : '';
}

/** Текст для ячейки таблицы: без переносов строк и без символа-разделителя. */
function cell(t: string | number): string {
  return String(t).replace(/\s*\n\s*/g, ' ').replace(/\|/g, '\\|').trim() || '—';
}

/** Текст в одну строку для абзаца или пункта списка. */
function line(t: string): string {
  return t.replace(/\s*\n\s*/g, ' ').trim();
}

function table(head: string[], rows: (string | number)[][]): string {
  return [`| ${head.join(' | ')} |`, `| ${head.map(() => '---').join(' | ')} |`, ...rows.map((r) => `| ${r.map(cell).join(' | ')} |`)].join('\n');
}

/** Тот же отчёт, что и версия для печати, но файлом Markdown. */
export function buildReportMarkdown({
  process,
  analysis,
  calc,
  views,
  meta,
  scenarioName,
}: {
  process: Process;
  analysis: AnalyzeResponse | null;
  calc: CalculateResponse | null;
  views: StepView[];
  meta: MetaView;
  scenarioName: string;
}): string {
  const out: string[] = [];
  const n = process.steps.length;
  out.push(`# ${line(process.name)}`, '');
  out.push(`AI Process Architect · отчёт по процессу`, '');
  out.push(`${process.process_id} · ${integer(n)} ${plural(n, 'этап', 'этапа', 'этапов')} · сценарий To-Be: ${line(scenarioName)}`, '');
  if (calc) {
    const c = calc.context;
    out.push(
      `Условия сравнения: объём ${integer(c.monthly_volume)} экз./мес, ставка ${money(c.hourly_cost_rub)} ₽/час` +
        (c.overridden
          ? ` — сценарные, применены к обоим состояниям (исходно ${integer(c.original.monthly_volume)} экз./мес, ${money(c.original.hourly_cost_rub)} ₽/час).`
          : ' — исходные из JSON процесса.'),
      '',
    );
  }
  out.push(line((analysis?.engine ?? meta.engine).disclosure), '');

  if (calc) {
    const rows: [string, (x: number) => string, keyof CalculateResponse['as_is']][] = [
      ['Активное время, мин/экз.', minutes, 'active_minutes'],
      ['Ожидание, мин/экз.', minutes, 'waiting_minutes'],
      ['Цикл, мин/экз.', minutes, 'cycle_minutes'],
      ['Трудозатраты, ч/мес', hours, 'monthly_labor_hours'],
      ['Стоимость труда, ₽/мес', money, 'monthly_labor_cost_rub'],
    ];
    out.push('## Ключевые показатели', '');
    out.push(
      table(
        ['Показатель', 'As-Is', 'To-Be', 'Разница'],
        rows.map(([label, f, k]) => [label, f(calc.as_is[k]), f(calc.to_be[k]), signed(calc.to_be[k] - calc.as_is[k], f)]),
      ),
      '',
    );
    out.push(
      `Условная валовая экономия трудозатрат: **${money(calc.delta.gross_labor_saving_rub_per_month)} ₽/мес** (${hours(calc.delta.monthly_labor_hours_saved)} ч/мес). ` +
        `Сокращение активного времени: ${pct(calc.delta.active_reduction_percent)}, цикла: ${pct(calc.delta.cycle_reduction_percent)}.`,
      '',
    );
    out.push(
      'Гипотеза, не ROI: это условная валовая экономия трудозатрат без затрат на разработку, лицензии, инфраструктуру и сопровождение. Параметры To-Be — допущения до пилота, а не доказанный эффект.',
      '',
    );
  }

  if (analysis) {
    out.push('## Вердикт анализа', '');
    out.push(`**${sentence(analysis.verdict.title)}** ${line(analysis.verdict.summary)}`, '');
    if (analysis.verdict.reasons.length) out.push(...analysis.verdict.reasons.map((r) => `- ${line(r)}`), '');
  }

  out.push('## Этапы: As-Is → To-Be', '');
  out.push(
    table(
      ['#', 'Этап', 'Роль', 'Ошибки', 'Политика', 'Сигналы', 'Технология To-Be', 'Работа, мин', 'Ожидание, мин'],
      views.map((v) => [
        v.index + 1,
        v.step.name + (v.isBottleneck ? ' (узкое место)' : ''),
        v.step.role,
        rate(v.step.error_rate),
        meta.policies[v.step.automation_policy] ?? v.step.automation_policy,
        v.analysis?.signals.map((s) => s.evidence).join('; ') || '—',
        techName(meta, v.calc?.technology ?? null),
        `${minutes(v.step.processing_min)} → ${minutes(v.calc?.to_be.processing_min ?? v.step.processing_min)}`,
        `${minutes(v.step.waiting_min)} → ${minutes(v.calc?.to_be.waiting_min ?? v.step.waiting_min)}`,
      ]),
    ),
    '',
  );

  if (calc && calc.steps.some((s) => s.changed)) {
    out.push('## Допущения сценария', '');
    for (const s of calc.steps.filter((x) => x.changed || x.human_control)) {
      const v = views.find((x) => x.step.step_id === s.step_id);
      let t = `- **${line(v?.step.name ?? s.step_id)}** (${techName(meta, s.technology)}).`;
      if (s.processing_assumption)
        t += ` Работа ${minutes(s.as_is.processing_min)} → ${minutes(s.to_be.processing_min)} мин${s.processing_factor !== null ? ` (${factor(s.processing_factor)})` : ''}: ${sentence(s.processing_assumption)}`;
      if (s.waiting_assumption)
        t += ` Ожидание ${minutes(s.as_is.waiting_min)} → ${minutes(s.to_be.waiting_min)} мин${s.waiting_factor !== null ? ` (${factor(s.waiting_factor)})` : ''}: ${sentence(s.waiting_assumption)}`;
      if (s.human_control) t += ` Контроль человека: ${sentence(s.human_control)}`;
      out.push(line(t));
    }
    out.push('');
  }

  if (analysis) {
    const recs = views.filter((v) => v.analysis && v.analysis.recommendation.kind !== 'keep');
    out.push('## Рекомендации', '');
    if (!recs.length) out.push('Изменений не предлагается: по порогам анализа этапы не требуют вмешательства.', '');
    for (const v of recs) {
      const r = v.analysis!.recommendation;
      const eh = r.effect_hypothesis;
      let t = `- **${v.index + 1}. ${line(v.step.name)}: ${KIND_LABEL[r.kind] ?? r.kind}, ${techName(meta, r.technology)}.** ${sentence(r.rationale)}`;
      if (r.limitations.length) t += ` Ограничения: ${r.limitations.map(sentence).join(' ')}`;
      if (r.human_control) t += ` Контроль человека: ${sentence(r.human_control)}`;
      if (eh && isNum(eh.processing_min_after) && eh.processing_factor !== null) {
        t += ` Гипотеза эффекта: работа ${minutes(v.step.processing_min)} → ${minutes(eh.processing_min_after)} мин`;
        if (eh.waiting_factor !== null && isNum(eh.waiting_min_after)) t += `, ожидание ${minutes(v.step.waiting_min)} → ${minutes(eh.waiting_min_after)} мин`;
        if (isNum(eh.gross_labor_saving_rub_per_month)) t += `, ≈ ${money(eh.gross_labor_saving_rub_per_month)} ₽/мес`;
        t += ' (до пилота).';
      }
      out.push(line(t));
    }
    if (recs.length) out.push('');
  }

  if (calc?.formulas?.length) {
    out.push('## Формулы', '');
    for (const f of calc.formulas)
      out.push(`- ${STATE[f.state ?? ''] ?? ''}${line(f.expression)} = ${line(f.substitution)} = ${f.result === null ? 'не определено' : minutes(f.result)}`);
    out.push('');
  }

  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n';
}
