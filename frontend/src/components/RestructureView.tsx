import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { api, failureList, isAbort } from '../api/client';
import type { ApiErrorItem, Kpi, Process, RestructureOperation, RestructureResponse, RestructureSuggestResponse, RestructureSuggestion } from '../api/types';
import { hours, minutes, money, numToInput, parseNum, signed } from '../lib/format';
import { ErrorList, Field, Spinner } from './common';
import { IconArrowRight, IconGraph, IconInfo } from './Icons';

interface Props {
  source: unknown;
  process: Process;
}

const RULE: Record<string, string> = {
  same_role_routine_allow: 'один исполнитель, рутина, «автоматизация допустима»',
  consecutive_checks: 'две проверки подряд',
};

export function RestructureView({ source, process }: Props) {
  const [data, setData] = useState<RestructureSuggestResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setErrors(null);
    api
      .restructureSuggest(source, ctrl.signal)
      .then(setData)
      .catch((e: unknown) => {
        if (!isAbort(e)) setErrors(failureList(e));
      });
    return () => ctrl.abort();
  }, [source, nonce]);

  return (
    <div className="stack-16 rs">
      <div className="notice notice-warn" role="note">
        <IconInfo className="notice-icon" />
        <div>
          <div className="notice-title">Отдельный режим: перестройка графа — гипотеза для обсуждения</div>
          <p>
            Основной To-Be по правилам организаторов сохраняет этапы, порядок и связи As-Is — здесь он не меняется. Ниже — вариант с изменённой структурой,
            посчитанный отдельно теми же формулами. Предложения не применяются автоматически.
          </p>
        </div>
      </div>

      {errors ? <ErrorList title="Предложения не получены" errors={errors} onRetry={() => setNonce((n) => n + 1)} compact /> : null}
      {!data && !errors ? (
        <div className="card card-pad">
          <Spinner label="Ищем основания для перестройки" />
        </div>
      ) : null}

      {data && data.suggestions.length === 0 ? (
        <div className="card card-pad rs-empty">
          <div className="rs-empty-icon" aria-hidden="true">
            <IconGraph size={22} />
          </div>
          <h2 className="section-title">Структура не даёт оснований для перестройки</h2>
          <p className="muted">{data.explanation}</p>
          <p className="small muted">{data.note} Это полноценный результат: граф As-Is остаётся как есть.</p>
        </div>
      ) : null}

      {data && data.suggestions.length ? (
        <>
          <p className="small muted">
            {data.explanation} {data.note}
          </p>
          {data.suggestions.map((s) => (
            <SuggestionCard key={s.id} s={s} source={source} process={process} all={data.suggestions} />
          ))}
        </>
      ) : null}
    </div>
  );
}

function SuggestionCard({ s, source, process, all }: { s: RestructureSuggestion; source: unknown; process: Process; all: RestructureSuggestion[] }) {
  const uid = useId();
  const [custom, setCustom] = useState(false);
  const [proc, setProc] = useState(numToInput(s.effect?.processing_min_default));
  const [wait, setWait] = useState(numToInput(s.effect?.waiting_min_default));
  const [why, setWhy] = useState('');
  const [result, setResult] = useState<RestructureResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [pending, setPending] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const resRef = useRef<HTMLDivElement>(null);
  useEffect(() => () => ctrl.current?.abort(), []);

  const pNum = parseNum(proc);
  const wNum = parseNum(wait);
  const pErr = custom && (pNum === null || pNum < 0) ? 'Минуты, число не меньше 0' : undefined;
  const wErr = custom && (wNum === null || wNum < 0) ? 'Минуты, число не меньше 0' : undefined;
  const changedTime = custom && pNum !== null && wNum !== null && (pNum !== s.effect?.processing_min_default || wNum !== s.effect?.waiting_min_default);
  const whyErr = changedTime && !why.trim() ? 'Опишите, почему время изменится — без обоснования гипотеза не принимается' : undefined;

  const run = useCallback(() => {
    const op: RestructureOperation = { ...s.operation };
    if (changedTime && pNum !== null && wNum !== null && s.operation.new_step) {
      op.new_step = { ...s.operation.new_step, processing_min: pNum, waiting_min: wNum };
      op.time_assumption = why.trim();
    }
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setPending(true);
    setErrors(null);
    api
      .restructure(source, [op], c.signal)
      .then((r) => {
        setResult(r);
        window.setTimeout(() => resRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50);
      })
      .catch((e: unknown) => {
        if (!isAbort(e)) setErrors(failureList(e));
      })
      .finally(() => {
        if (!c.signal.aborted) setPending(false);
      });
  }, [s, source, changedTime, pNum, wNum, why]);

  const names = new Map(process.steps.map((x) => [x.step_id, x.name]));
  const conflicts = s.conflicts_with.map((id) => all.find((x) => x.id === id)?.title ?? id);

  return (
    <section className="card rs-card" aria-labelledby={`${uid}-h`}>
      <div className="card-head">
        <h2 id={`${uid}-h`} className="card-title rs-title">
          {s.title}
        </h2>
        <span className="tag tag-hyp">гипотеза</span>
      </div>
      <div className="card-pad stack-12">
        <div className="chips">
          {s.rules.map((r) => (
            <span key={r} className="tag">
              {RULE[r] ?? r}
            </span>
          ))}
        </div>
        <div>
          <div className="rs-k">Основания из данных</div>
          <ul className="rs-list small">
            {s.evidence.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </div>
        <div>
          <div className="rs-k">Обоснование</div>
          <p className="small">{s.rationale}</p>
        </div>
        <div>
          <div className="rs-k">Оговорки</div>
          <ul className="rs-list small muted">
            {s.caveats.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
            {conflicts.length ? <li>Взаимоисключается с: {conflicts.join('; ')}.</li> : null}
          </ul>
        </div>
        {s.effect ? (
          <p className="small">
            По умолчанию объединённый этап: {minutes(s.effect.processing_min_default)} мин работы, {minutes(s.effect.waiting_min_default)} мин ожидания.{' '}
            <span className="muted">{s.effect.note}</span>
          </p>
        ) : null}

        {s.operation.new_step ? (
          <div className="rs-custom">
            <label className="check">
              <input type="checkbox" checked={custom} onChange={(e) => setCustom(e.target.checked)} />
              <span>Задать свою гипотезу по времени объединённого этапа</span>
            </label>
            {custom ? (
              <div className="stack-12 rs-custom-body">
                <div className="form-grid form-grid-2">
                  <Field label="Активная работа, мин" htmlFor={`${uid}-p`} error={pErr} hint={`Сумма исходных: ${minutes(s.effect?.processing_min_default)}`}>
                    <input id={`${uid}-p`} className="input num" inputMode="decimal" value={proc} onChange={(e) => setProc(e.target.value)} />
                  </Field>
                  <Field label="Ожидание, мин" htmlFor={`${uid}-w`} error={wErr} hint={`Сумма исходных: ${minutes(s.effect?.waiting_min_default)}`}>
                    <input id={`${uid}-w`} className="input num" inputMode="decimal" value={wait} onChange={(e) => setWait(e.target.value)} />
                  </Field>
                </div>
                <Field label="Обоснование гипотезы" htmlFor={`${uid}-why`} error={whyErr} hint="Например: передача между этапами исчезает, очередь на второй этап не нужна">
                  <textarea id={`${uid}-why`} className="input" rows={2} maxLength={2000} value={why} onChange={(e) => setWhy(e.target.value)} />
                </Field>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="row gap-8 wrap">
          <button type="button" className="btn btn-primary" onClick={run} disabled={pending || !!pErr || !!wErr || !!whyErr}>
            <span>Посмотреть эффект</span>
            <IconArrowRight />
          </button>
          {pending ? <Spinner label="Считаем вариант" /> : null}
        </div>
        {errors ? <ErrorList title="Вариант не посчитан" errors={errors} compact /> : null}
      </div>

      {result ? (
        <div ref={resRef} className="rs-result" aria-live="polite">
          <RestructureResult r={result} process={process} names={names} />
        </div>
      ) : null}
    </section>
  );
}

const KPI_ROWS: { key: keyof Kpi; label: string; fmt: (n: number) => string; unit: string }[] = [
  { key: 'active_minutes', label: 'Активное время', fmt: minutes, unit: 'мин' },
  { key: 'waiting_minutes', label: 'Ожидание', fmt: minutes, unit: 'мин' },
  { key: 'cycle_minutes', label: 'Цикл', fmt: minutes, unit: 'мин' },
  { key: 'monthly_labor_hours', label: 'Трудозатраты', fmt: hours, unit: 'ч/мес' },
  { key: 'monthly_labor_cost_rub', label: 'Стоимость трудозатрат', fmt: (n) => money(Math.round(n)), unit: '₽/мес' },
];

const STATUS: Record<string, string> = {
  kept: 'без изменений',
  moved: 'перенесён',
  updated: 'изменён',
  added: 'добавлен',
  removed: 'удалён',
  merged_into: 'объединён',
  merged_result: 'новый, объединённый',
};

function RestructureResult({ r, process, names }: { r: RestructureResponse; process: Process; names: Map<string, string> }) {
  const byId = new Map(r.diff.steps.map((d) => [d.step_id, d]));
  return (
    <div className="stack-16">
      <h3 className="section-title">Было / стало</h3>
      <div className="rs-compare">
        <div className="rs-col">
          <div className="rs-col-h">As-Is · {process.steps.length} этапов</div>
          <ol className="rs-steps">
            {process.steps.map((s) => {
              const d = byId.get(s.step_id);
              const gone = d && (d.status === 'merged_into' || d.status === 'removed');
              return (
                <li key={s.step_id} className={gone ? 'is-gone' : ''}>
                  <span className="rs-step-name">{s.name}</span>
                  <span className="rs-step-meta small muted">
                    <code>{s.step_id}</code> · {minutes(s.processing_min)} + {minutes(s.waiting_min)} мин
                    {d && d.status === 'merged_into' ? <> · объединён в {d.into}</> : null}
                    {d && d.status === 'removed' ? <> · удалён</> : null}
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
        <div className="rs-col rs-col-new">
          <div className="rs-col-h">Вариант · {r.process.steps.length} этапов</div>
          <ol className="rs-steps">
            {r.process.steps.map((s) => {
              const d = byId.get(s.step_id);
              const st = d?.status ?? 'kept';
              return (
                <li key={s.step_id} className={st === 'kept' ? '' : 'is-new'}>
                  <span className="rs-step-name">{s.name}</span>
                  <span className="rs-step-meta small muted">
                    <code>{s.step_id}</code> · {minutes(s.processing_min)} + {minutes(s.waiting_min)} мин
                    {st !== 'kept' ? <> · {STATUS[st] ?? st}</> : null}
                    {d?.from ? <>: {d.from.map((x) => `«${names.get(x) ?? x}»`).join(' + ')}</> : null}
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      </div>

      <div className="table-wrap">
        <table className="table table-cards">
          <thead>
            <tr>
              <th scope="col">Показатель на экземпляр / в месяц</th>
              <th scope="col" className="num">
                As-Is
              </th>
              <th scope="col" className="num">
                Вариант
              </th>
              <th scope="col" className="num">
                Разница
              </th>
            </tr>
          </thead>
          <tbody>
            {KPI_ROWS.map((k) => {
              const a = r.original[k.key];
              const b = r.restructured[k.key];
              const diff = b - a;
              return (
                <tr key={k.key}>
                  <td data-label="" className="rs-kpi-name">
                    {k.label}, {k.unit}
                  </td>
                  <td data-label="As-Is" className="num">
                    {k.fmt(a)}
                  </td>
                  <td data-label="Вариант" className="num">
                    {k.fmt(b)}
                  </td>
                  <td data-label="Разница" className={`num ${diff < 0 ? 'text-good' : diff > 0 ? 'text-bad' : 'muted'}`}>
                    {diff === 0 ? 'без изменений' : signed(diff, k.fmt)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {KPI_ROWS.every((k) => r.original[k.key] === r.restructured[k.key]) ? (
        <p className="small muted">KPI не изменились: при объединении время по умолчанию суммируется. Чтобы оценить эффект устранения передачи, задайте свою гипотезу по времени выше.</p>
      ) : null}

      <div>
        <div className="rs-k">Что сделано</div>
        <ul className="rs-list small">
          {r.applied.map((a) => (
            <li key={a.index}>{a.summary}</li>
          ))}
        </ul>
      </div>
      <div>
        <div className="rs-k">Допущения</div>
        <ul className="rs-list small">
          {r.assumptions.map((a, i) => (
            <li key={`${a.code}-${i}`}>{a.message}</li>
          ))}
        </ul>
      </div>
      {r.warnings.length ? (
        <div>
          <div className="rs-k">Предупреждения</div>
          <ul className="rs-list small text-warn">
            {r.warnings.map((a, i) => (
              <li key={`${a.code}-${i}`}>{a.message}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
