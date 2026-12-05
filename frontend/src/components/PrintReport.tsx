import { KIND_LABEL, techName, type MetaView } from '../api/normalize';
import type { AnalyzeResponse, CalculateResponse, Process } from '../api/types';
import { useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { dateTime, factor, formulaText, hours, integer, isNum, minutes, money, pct, plural, rate, signed } from '../lib/format';
import { DIFFERS_NOTE, differsFromSuggestion, noRecsText, SUGGESTION_TITLE, VERDICT_SCOPE_NOTE } from '../lib/reportMd';
import type { StepView } from './stepModel';

const STATE: Record<string, string> = { as_is: 'As-Is:', to_be: 'To-Be:', delta: 'Разница:' };

/** Строка, гарантированно заканчивающаяся одной точкой. */
function sentence(t: string): string {
  const x = t.trim().replace(/[.;\s]+$/, '');
  return x ? `${x}.` : '';
}

/** Версия для печати (window.print → PDF). На экране скрыта. */
export function PrintReport({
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
}) {
  const rows: [string, (n: number) => string, keyof CalculateResponse['as_is'], string][] = [
    ['Активное время', minutes, 'active_minutes', 'мин/экз.'],
    ['Ожидание', minutes, 'waiting_minutes', 'мин/экз.'],
    ['Цикл', minutes, 'cycle_minutes', 'мин/экз.'],
    ['Трудозатраты', hours, 'monthly_labor_hours', 'ч/мес'],
    ['Стоимость труда', money, 'monthly_labor_cost_rub', '₽/мес'],
  ];
  const differs = differsFromSuggestion(analysis, calc, views);
  const hasRecs = views.some((v) => v.analysis && v.analysis.recommendation.kind !== 'keep');
  /* Дата формирования обновляется в момент печати. */
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const upd = () => flushSync(() => setNow(new Date()));
    window.addEventListener('beforeprint', upd);
    return () => window.removeEventListener('beforeprint', upd);
  }, []);
  return (
    <div className="print-report" aria-hidden="true">
      <header className="pr-head">
        <div className="pr-kicker">AI Process Architect · отчёт по процессу</div>
        <h1>{process.name}</h1>
        <div className="pr-meta">
          {process.process_id} · {integer(process.steps.length)} {plural(process.steps.length, 'этап', 'этапа', 'этапов')} · сценарий To-Be: {scenarioName}
        </div>
        {calc ? (
          <div className="pr-meta">
            Условия сравнения: объём {integer(calc.context.monthly_volume)} экз./мес, ставка {money(calc.context.hourly_cost_rub)} ₽/час
            {calc.context.overridden
              ? ` — сценарные, применены к обоим состояниям (исходно ${integer(calc.context.original.monthly_volume)} экз./мес, ${money(calc.context.original.hourly_cost_rub)} ₽/час)`
              : ' — исходные из JSON процесса'}
            .
          </div>
        ) : null}
        <div className="pr-meta">Отчёт сформирован: {dateTime(now)}</div>
        <p className="pr-engine">{(analysis?.engine ?? meta.engine).disclosure}</p>
      </header>

      {calc ? (
        <section>
          <h2>Ключевые показатели</h2>
          <table className="pr-table">
            <thead>
              <tr>
                <th>Показатель</th>
                <th className="pr-num">As-Is</th>
                <th className="pr-num">To-Be</th>
                <th className="pr-num">Разница</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, f, k, u]) => (
                <tr key={k}>
                  <td>
                    {label}, {u}
                  </td>
                  <td className="pr-num">{f(calc.as_is[k])}</td>
                  <td className="pr-num">{f(calc.to_be[k])}</td>
                  <td className="pr-num">{signed(calc.to_be[k] - calc.as_is[k], f)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="pr-hero">
            Условная валовая экономия трудозатрат: <b>{money(calc.delta.gross_labor_saving_rub_per_month)} ₽/мес</b> ({hours(calc.delta.monthly_labor_hours_saved)} ч/мес).
            Сокращение активного времени: {pct(calc.delta.active_reduction_percent)}, цикла: {pct(calc.delta.cycle_reduction_percent)}.
          </p>
          <p className="pr-note pr-disclaimer">
            Гипотеза, не ROI: это условная валовая экономия трудозатрат без затрат на разработку, лицензии, инфраструктуру и сопровождение. Параметры To-Be — допущения
            до пилота, а не доказанный эффект.
          </p>
        </section>
      ) : null}

      {analysis ? (
        <section>
          <h2>Вердикт анализа</h2>
          <p>
            <b>{analysis.verdict.title}.</b> {analysis.verdict.summary}
          </p>
          {analysis.verdict.reasons.length ? (
            <ul>
              {analysis.verdict.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          ) : null}
          {differs ? (
            <p className="pr-note">
              {VERDICT_SCOPE_NOTE} {DIFFERS_NOTE}
            </p>
          ) : null}
        </section>
      ) : null}

      <section>
        <h2>Этапы: As-Is → To-Be</h2>
        <table className="pr-table pr-steps">
          <colgroup>
            <col style={{ width: '4%' }} />
            <col style={{ width: '22%' }} />
            <col style={{ width: '15%' }} />
            <col style={{ width: '27%' }} />
            <col style={{ width: '14%' }} />
            <col style={{ width: '9%' }} />
            <col style={{ width: '9%' }} />
          </colgroup>
          <thead>
            <tr>
              <th>#</th>
              <th>Этап</th>
              <th>Политика</th>
              <th>Сигналы</th>
              <th>Технология To-Be</th>
              <th>Работа, мин</th>
              <th>Ожид., мин</th>
            </tr>
          </thead>
          <tbody>
            {views.map((v) => (
              <tr key={v.step.step_id}>
                <td>{v.index + 1}</td>
                <td>
                  {v.step.name}
                  {v.isBottleneck ? <b> · узкое место</b> : null}
                  <div className="pr-sub">
                    {v.step.role}, ошибки {rate(v.step.error_rate)}
                  </div>
                </td>
                <td>{meta.policies[v.step.automation_policy] ?? v.step.automation_policy}</td>
                <td>{v.analysis?.signals.map((s) => s.evidence).join('; ') || '—'}</td>
                <td>{techName(meta, v.calc?.technology ?? null)}</td>
                <td>
                  {minutes(v.step.processing_min)} → {minutes(v.calc?.to_be.processing_min ?? v.step.processing_min)}
                </td>
                <td>
                  {minutes(v.step.waiting_min)} → {minutes(v.calc?.to_be.waiting_min ?? v.step.waiting_min)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {calc && calc.steps.some((s) => s.changed) ? (
        <section>
          <h2>Допущения сценария</h2>
          <ul className="pr-list">
            {calc.steps
              .filter((s) => s.changed || s.human_control)
              .map((s) => {
                const v = views.find((x) => x.step.step_id === s.step_id);
                return (
                  <li key={s.step_id}>
                    <b>{v?.step.name ?? s.step_id}</b> ({techName(meta, s.technology)}).
                    {s.processing_assumption ? ` Работа ${minutes(s.as_is.processing_min)} → ${minutes(s.to_be.processing_min)} мин${s.processing_factor !== null ? ` (${factor(s.processing_factor)})` : ''}: ${sentence(s.processing_assumption)}` : ''}
                    {s.waiting_assumption ? ` Ожидание ${minutes(s.as_is.waiting_min)} → ${minutes(s.to_be.waiting_min)} мин${s.waiting_factor !== null ? ` (${factor(s.waiting_factor)})` : ''}: ${sentence(s.waiting_assumption)}` : ''}
                    {s.human_control ? ` Контроль человека: ${sentence(s.human_control)}` : ''}
                  </li>
                );
              })}
          </ul>
        </section>
      ) : null}

      {analysis ? (
        <section>
          <h2>Рекомендации. {SUGGESTION_TITLE}</h2>
          {differs && hasRecs ? <p className="pr-note">{DIFFERS_NOTE}</p> : null}
          {!hasRecs ? <p>{noRecsText(analysis)}</p> : null}
          <ul className="pr-list">
            {views
              .filter((v) => v.analysis && v.analysis.recommendation.kind !== 'keep')
              .map((v) => {
                const r = v.analysis!.recommendation;
                const eh = r.effect_hypothesis;
                return (
                  <li key={v.step.step_id}>
                    <b>
                      {v.index + 1}. {v.step.name}: {KIND_LABEL[r.kind] ?? r.kind}, {techName(meta, r.technology)}.
                    </b>{' '}
                    {sentence(r.rationale)}
                    {r.limitations.length ? ` Ограничения: ${r.limitations.map(sentence).join(' ')}` : ''}
                    {r.human_control ? ` Контроль человека: ${sentence(r.human_control)}` : ''}
                    {eh && isNum(eh.processing_min_after) && eh.processing_factor !== null ? (
                      <div className="pr-sub">
                        Гипотеза эффекта по предложению анализа: работа {minutes(v.step.processing_min)} → {minutes(eh.processing_min_after)} мин
                        {eh.waiting_factor !== null && isNum(eh.waiting_min_after) ? `, ожидание ${minutes(v.step.waiting_min)} → ${minutes(eh.waiting_min_after)} мин` : ''}
                        {isNum(eh.gross_labor_saving_rub_per_month) ? `, ≈ ${money(eh.gross_labor_saving_rub_per_month)} ₽/мес` : ''} (до пилота).
                      </div>
                    ) : null}
                  </li>
                );
              })}
          </ul>
        </section>
      ) : null}

      {calc?.formulas?.length ? (
        <section>
          <h2>Формулы</h2>
          <ul className="pr-list pr-mono">
            {calc.formulas.map((f) => (
              <li key={`${f.state ?? 'all'}:${f.id}`}>
                <span className="pr-fstate">{STATE[f.state ?? ''] ?? ''}</span> {f.expression} = {formulaText(f.substitution)} = {f.result === null ? 'не определено' : minutes(f.result)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
