import { useEffect, useState } from 'react';
import { KIND_LABEL, THRESHOLD_TITLE, techName, type MetaView } from '../api/normalize';
import type { AnalyzeResponse, ApiErrorItem, MetaThreshold, Process, Settings } from '../api/types';
import { hours, integer, isNum, minutes, money, numToInput, parseNum, pct, plural, rate, signed } from '../lib/format';
import { NO_CHANGE_NOTE, noChangeKind } from '../lib/reportMd';
import { ErrorList, Spinner } from './common';
import { IconApply, IconCheck, IconChevronDown, IconInfo, IconReset, IconRules } from './Icons';
import { PolicyMark, SignalChips } from './StepBits';
import { RecBody } from './StepPanel';
import type { StepView } from './stepModel';

interface Props {
  process: Process;
  analysis: AnalyzeResponse | null;
  pending: boolean;
  errors: ApiErrorItem[] | null;
  views: StepView[];
  meta: MetaView;
  settings: Settings | undefined;
  onSettings: (s: Settings | undefined) => void;
  onSelect: (id: string) => void;
  onAcceptStep: (id: string) => void;
  onApplyAll: () => void;
  onRetry: () => void;
}

export function AnalysisView(p: Props) {
  const a = p.analysis;
  if (!a) {
    if (p.errors) return <ErrorList title="Анализ не выполнен" errors={p.errors} onRetry={p.onRetry} />;
    return (
      <div className="card card-pad">
        <Spinner label="Анализируем процесс" />
      </div>
    );
  }
  const good = a.verdict.status === 'no_changes_needed';
  /* «Изменения не требуются» бывает трёх видов; «проблемы уровня процесса» — не «всё хорошо». */
  const kind = noChangeKind(a) ?? 'clean';
  const withRec = p.views.filter((v) => v.analysis && v.analysis.recommendation.kind !== 'keep').length;

  return (
    <div className="stack-16">
      <section className={`verdict ${good ? 'verdict-good' : 'verdict-work'}`} aria-labelledby="verdict-title">
        <div className="verdict-icon" aria-hidden="true">
          {good ? kind === 'process' ? <IconInfo size={22} /> : <IconCheck size={22} /> : <IconRules size={22} />}
        </div>
        <div className="verdict-main">
          <div className="verdict-kicker">{good ? 'Вердикт анализа' : `Вердикт: есть что улучшить · ${withRec} из ${p.views.length} ${plural(p.views.length, 'этапа', 'этапов', 'этапов')}`}</div>
          <h2 id="verdict-title" className="verdict-title">
            {a.verdict.title}
          </h2>
          <p className="verdict-summary">{a.verdict.summary}</p>
          {a.verdict.reasons.length && !a.verdict.reasons.every((r) => a.verdict.summary.includes(r.replace(/\.$/, ''))) ? (
            <ul className="verdict-reasons">
              {a.verdict.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          ) : null}
          {good ? (
            <p className="verdict-note">{NO_CHANGE_NOTE[kind]}</p>
          ) : (
            <div className="verdict-actions">
              <button type="button" className="btn btn-primary" onClick={p.onApplyAll}>
                <IconApply />
                <span>Применить все рекомендации</span>
              </button>
              <span className="muted small">Рекомендации — предложения. To-Be изменится только после вашего решения.</span>
            </div>
          )}
        </div>
        {p.pending ? (
          <div className="verdict-pending">
            <Spinner label="Пересчёт" />
          </div>
        ) : null}
      </section>

      {a.suggested_effect && !good ? <SuggestedEffect a={a} volume={p.process.monthly_volume} rate={p.process.hourly_cost_rub} /> : null}

      <section className="card" aria-labelledby="sig-h">
        <div className="card-head">
          <h2 id="sig-h" className="card-title">
            Этапы и сигналы
          </h2>
          <span className="muted small">Сигнал выдаётся при превышении порога и выполнении условия существенности</span>
        </div>
        <div className="table-wrap">
          <table className="table table-cards">
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">Этап</th>
                <th scope="col" className="num">
                  Работа, мин
                </th>
                <th scope="col" className="num">
                  Ожидание, мин
                </th>
                <th scope="col" className="num">
                  Ошибки
                </th>
                <th scope="col">Сигналы</th>
                <th scope="col">Предложение</th>
              </tr>
            </thead>
            <tbody>
              {p.views.map((v) => {
                const r = v.analysis?.recommendation;
                return (
                  <tr key={v.step.step_id}>
                    <td data-label="#" className="muted tnum">
                      {v.index + 1}
                    </td>
                    <td data-label="Этап">
                      <button type="button" className="linkish" onClick={() => p.onSelect(v.step.step_id)}>
                        {v.step.name}
                      </button>
                      <span className="cell-sub">
                        {v.isBottleneck ? <span className="flag flag-bottleneck">Узкое место</span> : null}
                        {v.step.role} <PolicyMark policy={v.step.automation_policy} name={p.meta.policies[v.step.automation_policy] ?? ''} />
                      </span>
                    </td>
                    <td data-label="Работа, мин" className="num">
                      {minutes(v.step.processing_min)}
                    </td>
                    <td data-label="Ожидание, мин" className="num">
                      {minutes(v.step.waiting_min)}
                    </td>
                    <td data-label="Ошибки" className="num">
                      {v.analysis?.facts.error_rate_display ?? rate(v.step.error_rate)}
                    </td>
                    <td data-label="Сигналы">{v.analysis?.signals.length ? <SignalChips signals={v.analysis.signals} /> : <span className="muted">нет</span>}</td>
                    <td data-label="Предложение">
                      {r ? (
                        <span className="cell-rec">
                          <span className={`kind kind-${r.kind}`}>{KIND_LABEL[r.kind] ?? r.kind}</span>
                          <span>{techName(p.meta, r.technology)}</span>
                        </span>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="rec-h" className="stack-8">
        <h2 id="rec-h" className="section-title">
          Рекомендации по этапам
        </h2>
        {p.views.map((v) => {
          const r = v.analysis?.recommendation;
          if (!r || !v.analysis) return null;
          const keep = r.kind === 'keep';
          return (
            <details key={v.step.step_id} className={`rec ${keep ? 'rec-keep' : ''}`} open={!keep && withRec <= 3}>
              <summary>
                <span className="rec-num">{String(v.index + 1).padStart(2, '0')}</span>
                <span className="rec-name">{v.step.name}</span>
                <span className={`kind kind-${r.kind}`}>{KIND_LABEL[r.kind] ?? r.kind}</span>
                <span className="rec-tech">{techName(p.meta, r.technology)}</span>
                <IconChevronDown className="rec-chev" />
              </summary>
              <div className="rec-body">
                {v.analysis.signals.length ? (
                  <ul className="signals">
                    {v.analysis.signals.map((sg) => (
                      <li key={sg.code} className={`signal sev-${sg.severity}`}>
                        <div className="signal-title">{sg.title}</div>
                        <div className="signal-ev">{sg.evidence}</div>
                      </li>
                    ))}
                  </ul>
                ) : null}
                <RecBody rec={r} meta={p.meta} facts={v.analysis.facts} />
                <div className="row gap-8 wrap">
                  {!keep ? (
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => p.onAcceptStep(v.step.step_id)}>
                      <IconApply />
                      <span>Принять для этапа</span>
                    </button>
                  ) : null}
                  <button type="button" className="btn btn-sm" onClick={() => p.onSelect(v.step.step_id)}>
                    Открыть этап
                  </button>
                </div>
              </div>
            </details>
          );
        })}
      </section>

      <Thresholds meta={p.meta} applied={a.settings} custom={p.settings} onApply={p.onSettings} errors={p.errors} pending={p.pending} />
    </div>
  );
}

function SuggestedEffect({ a, volume, rate }: { a: AnalyzeResponse; volume: number; rate: number }) {
  const e = a.suggested_effect!;
  const rows: { label: string; from: number; to: number; f: (n: number) => string; unit: string; p?: number | null }[] = [
    { label: 'Активное время', from: a.as_is.active_minutes, to: e.to_be.active_minutes, f: minutes, unit: 'мин', p: e.delta.active_reduction_percent },
    { label: 'Ожидание', from: a.as_is.waiting_minutes, to: e.to_be.waiting_minutes, f: minutes, unit: 'мин', p: e.delta.waiting_reduction_percent },
    { label: 'Цикл', from: a.as_is.cycle_minutes, to: e.to_be.cycle_minutes, f: minutes, unit: 'мин', p: e.delta.cycle_reduction_percent },
    { label: 'Трудозатраты', from: a.as_is.monthly_labor_hours, to: e.to_be.monthly_labor_hours, f: hours, unit: 'ч/мес' },
  ];
  return (
    <section className="card" aria-labelledby="pot-h">
      <div className="card-head">
        <h2 id="pot-h" className="card-title">
          Потенциал предложенного сценария
        </h2>
        <span className="tag tag-hyp">гипотеза</span>
      </div>
      <div className="card-pad pot">
        <div className="pot-hero">
          <div className="pot-k">Условная валовая экономия</div>
          <div className="pot-num">
            ≈ {money(e.delta.gross_labor_saving_rub_per_month)} <span>₽/мес</span>
          </div>
          <div className="small muted">если применить все рекомендации с их множителями</div>
        </div>
        <dl className="pot-grid">
          {rows.map((r) => (
            <div key={r.label}>
              <dt>{r.label}</dt>
              <dd>
                {r.f(r.from)} → <b>{r.f(r.to)}</b> {r.unit}
                {isNum(r.p) ? <span className="pot-pct"> {signed(-r.p, (n) => pct(n))}</span> : null}
              </dd>
            </div>
          ))}
        </dl>
        <p className="small muted pot-note">
          Считается при исходных условиях процесса: объём {integer(volume)} экз./мес, ставка {money(rate)} ₽/час.{e.note ? ` ${e.note}` : ''}
        </p>
      </div>
    </section>
  );
}

function Thresholds({
  meta,
  applied,
  custom,
  onApply,
  errors,
  pending,
}: {
  meta: MetaView;
  applied: Settings;
  custom: Settings | undefined;
  onApply: (s: Settings | undefined) => void;
  errors: ApiErrorItem[] | null;
  pending: boolean;
}) {
  const list: MetaThreshold[] = meta.thresholds.length ? meta.thresholds : Object.keys(applied).map((k) => ({ key: k, default: applied[k] }));
  const [vals, setVals] = useState<Record<string, string>>({});
  useEffect(() => {
    const v: Record<string, string> = {};
    for (const t of list) v[t.key] = numToInput(applied[t.key] ?? t.default);
    setVals(v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [applied]);

  const local: Record<string, string> = {};
  const parsed: Settings = {};
  for (const t of list) {
    const n = parseNum(vals[t.key] ?? '');
    if (n === null) local[t.key] = 'Введите число';
    else if (t.min !== undefined && n < t.min) local[t.key] = `Не меньше ${numToInput(t.min)}`;
    else if (t.max !== undefined && n > t.max) local[t.key] = `Не больше ${numToInput(t.max)}`;
    else parsed[t.key] = n;
  }
  const serverErr: Record<string, string> = {};
  for (const e of errors ?? []) {
    const m = /settings\.([a-z_0-9]+)/.exec(e.path);
    if (m) serverErr[m[1]] = e.message;
  }
  const dirty = list.some((t) => parsed[t.key] !== undefined && parsed[t.key] !== applied[t.key]);
  const isDefault = list.every((t) => (applied[t.key] ?? t.default) === t.default);

  return (
    <section className="card" aria-labelledby="thr-h">
      <div className="card-head">
        <h2 id="thr-h" className="card-title">
          Пороги анализа
        </h2>
        <span className="muted small">{custom ? 'Применены изменённые пороги' : 'Значения по умолчанию'}</span>
      </div>
      <form
        className="card-pad"
        onSubmit={(e) => {
          e.preventDefault();
          if (Object.keys(local).length) return;
          onApply(parsed);
        }}
      >
        <div className="thr-grid">
          {list.map((t) => {
            const id = `thr-${t.key}`;
            const err = local[t.key] ?? serverErr[t.key];
            const title = t.title ?? THRESHOLD_TITLE[t.key] ?? t.key;
            // Единица уже в названии («…, %», «…, экз./мес», «(0–1)») — второй раз не показываем.
            const showUnit = !!t.unit && !title.includes(t.unit) && !title.includes('(0–1)');
            return (
              <div key={t.key} className={`field thr${err ? ' field-invalid' : ''}`}>
                <label className="field-label" htmlFor={id}>
                  {title}
                  {showUnit ? <span className="muted"> · {t.unit}</span> : null}
                </label>
                <input
                  id={id}
                  className="input num"
                  inputMode="decimal"
                  value={vals[t.key] ?? ''}
                  onChange={(e) => setVals({ ...vals, [t.key]: e.target.value })}
                  aria-describedby={`${id}-d`}
                />
                <div className="field-hint" id={`${id}-d`}>
                  {err ? <span className="field-error">{err}</span> : null}
                  {t.description ? <span>{t.description}</span> : null}
                  <span className="thr-meta">
                    <code>{t.key}</code> · по умолчанию {numToInput(t.default)}
                    {t.min !== undefined || t.max !== undefined ? ` · диапазон ${t.min !== undefined ? numToInput(t.min) : '…'}–${t.max !== undefined ? numToInput(t.max) : '…'}` : ''}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
        <div className="row gap-8 wrap thr-actions">
          <button type="submit" className="btn btn-primary" disabled={!dirty || pending || Object.keys(local).length > 0}>
            Пересчитать
          </button>
          <button type="button" className="btn" disabled={isDefault && !custom} onClick={() => onApply(undefined)}>
            <IconReset />
            <span>Вернуть по умолчанию</span>
          </button>
          {pending ? <Spinner label="Анализ" /> : null}
        </div>
      </form>
    </section>
  );
}
