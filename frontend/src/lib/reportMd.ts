import { KIND_LABEL, techName, type MetaView } from '../api/normalize';
import type { AnalyzeResponse, CalculateResponse, Process } from '../api/types';
import type { StepView } from '../components/stepModel';
import { dateTime, factor, formulaText, hours, integer, isNum, minutes, money, pct, plural, rate, signed } from './format';

const STATE: Record<string, string> = { as_is: 'As-Is: ', to_be: 'To-Be: ', delta: 'Разница: ' };

function sentence(t: string): string {
  const x = t.trim().replace(/[.;\s]+$/, '');
  return x ? `${x}.` : '';
}

export const SUGGESTION_TITLE = 'Предложение анализа (сценарий движка)';
export const DIFFERS_NOTE = 'Текущий сценарий отличается от предложения анализа: показатели выше посчитаны по текущему сценарию.';
export const VERDICT_SCOPE_NOTE = 'Числа в вердикте и рекомендациях относятся к предложению анализа (сценарию движка), а не к текущему сценарию.';

/**
 * Вид вердикта «изменения не требуются»:
 * clean — сигналов нет; noted — сигнал есть, но менять этап нельзя или нечем;
 * process — этапы не меняются, но есть проблемы уровня процесса.
 */
export type NoChangeKind = 'clean' | 'noted' | 'process';

export function noChangeKind(analysis: AnalyzeResponse | null): NoChangeKind | null {
  if (!analysis || analysis.verdict.status !== 'no_changes_needed') return null;
  if (analysis.verdict.title.trim().startsWith('Изменения этапов не предлагаются')) return 'process';
  return analysis.verdict.flagged_steps?.length ? 'noted' : 'clean';
}

export const NO_CHANGE_NOTE: Record<NoChangeKind, string> = {
  clean: 'Это полноценный результат анализа: ни один этап не превысил пороги с учётом условий существенности, поэтому предлагать технологии ради технологий не нужно.',
  noted: 'Это полноценный результат анализа: у отмеченного этапа есть сигнал, но менять его нельзя или нечем — причины перечислены выше.',
  process: 'Изменения отдельных этапов не предлагаются, но процесс нельзя назвать эффективным: проблемы уровня процесса перечислены выше.',
};

const NO_RECS_TEXT: Record<NoChangeKind, string> = {
  clean: 'Изменений не предлагается: по порогам анализа этапы не требуют вмешательства.',
  noted: 'Изменений не предлагается: у отмеченного этапа есть сигнал, но менять его нельзя или нечем — причины указаны в вердикте.',
  process: 'Изменения отдельных этапов не предлагаются, но процесс нельзя назвать эффективным: проблемы уровня процесса указаны в вердикте.',
};

/** Фраза для раздела рекомендаций, когда предложений по этапам нет. */
export function noRecsText(analysis: AnalyzeResponse | null): string {
  return NO_RECS_TEXT[noChangeKind(analysis) ?? 'clean'];
}

/**
 * Совпадает ли текущий сценарий To-Be с тем, что предложил движок.
 * Сравниваются итоговые значения этапов и технологии; сценарные объём и ставка тоже считаются отличием,
 * потому что рубли в вердикте посчитаны по исходным условиям.
 */
export function differsFromSuggestion(analysis: AnalyzeResponse | null, calc: CalculateResponse | null, views: StepView[]): boolean {
  if (!analysis || !calc) return false;
  if (calc.context.overridden) return true;
  const sug = new Map(analysis.suggested_scenario.step_overrides.map((o) => [o.step_id, o]));
  const tech = (t: string | null | undefined) => (!t || t === 'none' ? '' : t);
  for (const v of views) {
    const c = v.calc;
    if (!c) continue;
    const o = sug.get(v.step.step_id);
    const p = o ? (isNum(o.processing_min) ? o.processing_min : isNum(o.processing_factor) ? v.step.processing_min * o.processing_factor : v.step.processing_min) : v.step.processing_min;
    const w = o ? (isNum(o.waiting_min) ? o.waiting_min : isNum(o.waiting_factor) ? v.step.waiting_min * o.waiting_factor : v.step.waiting_min) : v.step.waiting_min;
    if (Math.abs(c.to_be.processing_min - p) > 0.005 || Math.abs(c.to_be.waiting_min - w) > 0.005) return true;
    if (tech(c.technology) !== tech(o?.technology)) return true;
  }
  return false;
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
  out.push(`Отчёт сформирован: ${dateTime(new Date())}`, '');
  const differs = differsFromSuggestion(analysis, calc, views);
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
    if (differs) out.push(`_${VERDICT_SCOPE_NOTE} ${DIFFERS_NOTE}_`, '');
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
    out.push(`## Рекомендации. ${SUGGESTION_TITLE}`, '');
    if (differs && recs.length) out.push(`_${DIFFERS_NOTE}_`, '');
    if (!recs.length) out.push(noRecsText(analysis), '');
    for (const v of recs) {
      const r = v.analysis!.recommendation;
      const eh = r.effect_hypothesis;
      let t = `- **${v.index + 1}. ${line(v.step.name)}: ${KIND_LABEL[r.kind] ?? r.kind}, ${techName(meta, r.technology)}.** ${sentence(r.rationale)}`;
      if (r.limitations.length) t += ` Ограничения: ${r.limitations.map(sentence).join(' ')}`;
      if (r.human_control) t += ` Контроль человека: ${sentence(r.human_control)}`;
      if (eh && isNum(eh.processing_min_after) && eh.processing_factor !== null) {
        t += ` Гипотеза эффекта по предложению анализа: работа ${minutes(v.step.processing_min)} → ${minutes(eh.processing_min_after)} мин`;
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
      out.push(`- ${STATE[f.state ?? ''] ?? ''}${line(f.expression)} = ${formulaText(line(f.substitution))} = ${f.result === null ? 'не определено' : minutes(f.result)}`);
    out.push('');
  }

  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n';
}
