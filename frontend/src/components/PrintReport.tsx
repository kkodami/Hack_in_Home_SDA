import { KIND_LABEL, techName, type MetaView } from '../api/normalize';
import type { AnalyzeResponse, CalculateResponse, Process } from '../api/types';
import { factor, hours, integer, minutes, money, pct, rate, signed } from '../lib/format';
import type { StepView } from './stepModel';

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
  return (
    <div className="print-report" aria-hidden="true">
      <header className="pr-head">
        <div className="pr-kicker">AI Process Architect · отчёт по процессу</div>
        <h1>{process.name}</h1>
        <div className="pr-meta">
          {process.process_id} · {integer(process.steps.length)} этапов · сценарий: {scenarioName}
          {calc ? ` · объём ${integer(calc.context.monthly_volume)} экз./мес, ставка ${money(calc.context.hourly_cost_rub)} ₽/час${calc.context.overridden ? ' (сценарные условия для обоих состояний)' : ''}` : ''}
        </div>
        <p className="pr-engine">{(analysis?.engine ?? meta.engine).disclosure}</p>
      </header>

      {calc ? (
        <section>
          <h2>Ключевые показатели</h2>
          <table className="pr-table">
            <thead>
              <tr>
                <th>Показатель</th>
                <th>As-Is</th>
                <th>To-Be</th>
                <th>Разница</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, f, k, u]) => (
                <tr key={k}>
                  <td>
                    {label}, {u}
                  </td>
                  <td>{f(calc.as_is[k])}</td>
                  <td>{f(calc.to_be[k])}</td>
                  <td>{signed(calc.to_be[k] - calc.as_is[k], f)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="pr-hero">
            Условная валовая экономия трудозатрат: <b>{money(calc.delta.gross_labor_saving_rub_per_month)} ₽/мес</b> ({hours(calc.delta.monthly_labor_hours_saved)} ч/мес).
            Сокращение активного времени: {pct(calc.delta.active_reduction_percent)}, цикла: {pct(calc.delta.cycle_reduction_percent)}.
          </p>
          <p className="pr-note">Не ROI: без затрат на разработку, лицензии, инфраструктуру и сопровождение. Параметры To-Be — гипотезы, не доказанный эффект.</p>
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
        </section>
      ) : null}

      <section>
        <h2>Этапы: As-Is → To-Be</h2>
        <table className="pr-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Этап</th>
              <th>Политика</th>
              <th>Сигналы</th>
              <th>Технология To-Be</th>
              <th>Работа, мин</th>
              <th>Ожидание, мин</th>
            </tr>
          </thead>
          <tbody>
            {views.map((v) => (
              <tr key={v.step.step_id}>
                <td>{v.index + 1}</td>
                <td>
                  {v.step.name}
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
                    {s.processing_assumption ? ` Работа${s.processing_factor !== null ? ` ${factor(s.processing_factor)}` : ''}: ${s.processing_assumption}` : ''}
                    {s.waiting_assumption ? ` Ожидание${s.waiting_factor !== null ? ` ${factor(s.waiting_factor)}` : ''}: ${s.waiting_assumption}` : ''}
                    {s.human_control ? ` Контроль человека: ${s.human_control}` : ''}
                  </li>
                );
              })}
          </ul>
        </section>
      ) : null}

      {analysis ? (
        <section>
          <h2>Рекомендации</h2>
          <ul className="pr-list">
            {views
              .filter((v) => v.analysis && v.analysis.recommendation.kind !== 'keep')
              .map((v) => {
                const r = v.analysis!.recommendation;
                return (
                  <li key={v.step.step_id}>
                    <b>
                      {v.index + 1}. {v.step.name}: {KIND_LABEL[r.kind] ?? r.kind}, {techName(meta, r.technology)}.
                    </b>{' '}
                    {r.problem} {r.rationale}
                    {r.limitations.length ? ` Ограничения: ${r.limitations.join('; ')}.` : ''}
                    {r.human_control ? ` Контроль человека: ${r.human_control}` : ''}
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
            {calc.formulas.map((f, i) => (
              <li key={`${f.id}-${i}`}>
                {f.expression} = {f.substitution} = {f.result === null ? 'не определено' : minutes(f.result)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
