import { useEffect, useId, useMemo, useState } from 'react';
import { api, failureList, isAbort } from '../api/client';
import { techName, type MetaView } from '../api/normalize';
import type { ApiErrorItem, EconomicsCosts, EconomicsResponse, Scenario } from '../api/types';
import { hours, integer, isNum, minutes, money, parseNum, pct } from '../lib/format';
import { ErrorList, Field, Spinner } from './common';
import { IconInfo, IconReset } from './Icons';

interface Props {
  source: unknown;
  scenario: Scenario | null;
  blocked: boolean;
  meta: MetaView;
}

const FORMULA_TITLE: Record<string, string> = {
  gross_labor_saving_rub_per_month: 'Валовая экономия, ₽/мес',
  saving_per_case_rub: 'Экономия на один экземпляр, ₽',
  net_monthly_saving_rub: 'Чистая экономия, ₽/мес',
  payback_months: 'Срок окупаемости, мес',
  net_over_horizon_rub: 'Итог за горизонт, ₽',
  roi_over_horizon_pct: 'ROI за горизонт, %',
  monthly_volume_break_even: 'Порог объёма, экз./мес',
  sensitivity: 'Чувствительность',
};

const MAX_HORIZON = 60;

function rub(x: number | null | undefined): string {
  return isNum(x) ? `${money(Math.round(x))} ₽` : '—';
}

function months(x: number | null | undefined): string {
  if (!isNum(x)) return '—';
  return `${hours(x)} мес`;
}

export function EconomicsView({ source, scenario, blocked, meta }: Props) {
  const uid = useId();
  const [oneTime, setOneTime] = useState('');
  const [monthly, setMonthly] = useState('');
  const [horizon, setHorizon] = useState('12');
  const [data, setData] = useState<EconomicsResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [pending, setPending] = useState(false);
  const [nonce, setNonce] = useState(0);

  const otNum = oneTime.trim() ? parseNum(oneTime) : null;
  const moNum = monthly.trim() ? parseNum(monthly) : null;
  const hNum = parseNum(horizon);
  const otErr = oneTime.trim() && (otNum === null || otNum < 0) ? 'Сумма в рублях, число не меньше 0' : undefined;
  const moErr = monthly.trim() && (moNum === null || moNum < 0) ? 'Сумма в рублях, число не меньше 0' : undefined;
  const hErr = hNum === null || !Number.isInteger(hNum) || hNum < 1 || hNum > MAX_HORIZON ? `Целое число месяцев от 1 до ${MAX_HORIZON}` : undefined;
  const localBad = !!(otErr || moErr || hErr);

  const costs = useMemo<EconomicsCosts | null>(() => {
    const c: EconomicsCosts = {};
    if (otNum !== null && otNum >= 0) c.one_time_rub = otNum;
    if (moNum !== null && moNum >= 0) c.monthly_rub = moNum;
    return Object.keys(c).length ? c : null;
  }, [otNum, moNum]);
  const body = useMemo(
    () => (blocked || localBad || hNum === null ? null : { process: source, scenario, costs, horizon_months: hNum }),
    [blocked, localBad, source, scenario, costs, hNum],
  );
  const bodyKey = JSON.stringify(body ? { s: body.scenario, c: body.costs, h: body.horizon_months } : null);

  useEffect(() => {
    /* Сообщение сервера относилось к прошлому вводу: при любом изменении полей оно снимается. */
    setErrors(null);
    if (!body) {
      setPending(false);
      return;
    }
    const ctrl = new AbortController();
    setPending(true);
    const t = window.setTimeout(() => {
      api
        .economics(body, ctrl.signal)
        .then((r) => {
          setData(r);
          setErrors(null);
        })
        .catch((e: unknown) => {
          if (!isAbort(e)) setErrors(failureList(e));
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setPending(false);
        });
    }, 300);
    return () => {
      window.clearTimeout(t);
      ctrl.abort();
    };
  }, [bodyKey, nonce]);

  const d = data;
  const provided = !!d?.costs.provided;
  const noEffect = !!d && d.gross.gross_labor_saving_rub_per_month === 0;
  /** Ввод с ошибкой не отправляется на сервер: ниже остаётся результат прошлого корректного ввода. */
  const outdated = !!d && (localBad || blocked || !!errors);

  return (
    <div className="stack-16 eco">
      <div className="notice notice-warn" role="note">
        <IconInfo className="notice-icon" />
        <div>
          <div className="notice-title">Оценка, а не обещание</div>
          <p>
            Затраты на внедрение и сопровождение вводите вы — модель их не проверяет и не придумывает. Экономия взята из гипотезы текущего сценария To-Be до
            пилота. Это отдельная модель поверх обязательного расчёта: базовые KPI она не меняет.
          </p>
        </div>
      </div>

      <section className="card" aria-labelledby={`${uid}-in`}>
        <div className="card-head">
          <h2 id={`${uid}-in`} className="card-title">
            Затраты и горизонт
          </h2>
          {pending ? <Spinner label="Считаем" /> : null}
        </div>
        <div className="card-pad stack-12">
          <div className="form-grid eco-form">
            <Field label="Затраты на внедрение, ₽ (разово)" htmlFor={`${uid}-ot`} error={otErr} hint="Разработка, лицензии, обучение">
              <input id={`${uid}-ot`} className="input num" inputMode="decimal" placeholder="например 1 200 000" value={oneTime} onChange={(e) => setOneTime(e.target.value)} />
            </Field>
            <Field label="Сопровождение, ₽ в месяц" htmlFor={`${uid}-mo`} error={moErr} hint="Поддержка, подписки, проверка человеком">
              <input id={`${uid}-mo`} className="input num" inputMode="decimal" placeholder="например 120 000" value={monthly} onChange={(e) => setMonthly(e.target.value)} />
            </Field>
            <Field label="Горизонт, месяцев" htmlFor={`${uid}-h`} error={hErr} hint={`От 1 до ${MAX_HORIZON}`}>
              <input id={`${uid}-h`} className="input num" inputMode="numeric" value={horizon} onChange={(e) => setHorizon(e.target.value)} />
            </Field>
          </div>
          {oneTime || monthly || horizon !== '12' ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setOneTime('');
                setMonthly('');
                setHorizon('12');
              }}
            >
              <IconReset />
              <span>Очистить затраты</span>
            </button>
          ) : null}
        </div>
      </section>

      {blocked ? (
        <div className="notice" role="status">
          <IconInfo className="notice-icon" />
          <div>В сценарии To-Be есть ошибки — исправьте их на схеме или в панели этапа, затем экономика пересчитается.</div>
        </div>
      ) : null}
      {errors ? <ErrorList title="Экономика не рассчитана" errors={errors} onRetry={() => setNonce((n) => n + 1)} compact /> : null}
      {!d && !errors && !blocked ? (
        <div className="card card-pad">
          <Spinner label="Считаем экономику" />
        </div>
      ) : null}

      {outdated && localBad ? (
        <div className="notice" role="status">
          <IconInfo className="notice-icon" />
          <div>
            Во вводе есть ошибка — расчёт не обновлён. Ниже показан результат <b>по предыдущим значениям</b>; исправьте поле, и экономика пересчитается.
          </div>
        </div>
      ) : null}

      {d ? (
        <div className={`stack-16${pending || outdated ? ' is-stale-soft' : ''}${outdated ? ' eco-outdated' : ''}`} aria-disabled={outdated || undefined}>
          {outdated ? <div className="eco-outdated-tag">по предыдущим значениям</div> : null}
          {noEffect ? (
            <div className="notice" role="status">
              <IconInfo className="notice-icon" />
              <div>
                Сценарий To-Be сейчас совпадает с As-Is по активному времени — валовой экономии нет. Примените рекомендации или задайте допущения по этапам,
                и экономика пересчитается.
              </div>
            </div>
          ) : null}

          <div className={`eco-tiles${provided ? '' : ' is-single'}`}>
            <div className="eco-tile">
              <div className="eco-tile-label">Валовая экономия</div>
              <div className="eco-tile-num">{rub(d.gross.gross_labor_saving_rub_per_month)}</div>
              <div className="eco-tile-sub">
                в месяц · {hours(d.gross.monthly_labor_hours_saved)} ч высвобождено, {money(d.gross.saving_per_case_rub)} ₽ на экземпляр
              </div>
            </div>
            {provided ? (
              <>
                <div className="eco-tile">
                  <div className="eco-tile-label">Чистая экономия</div>
                  <div className={`eco-tile-num ${(d.net.net_monthly_saving_rub ?? 0) > 0 ? 'text-good' : 'text-bad'}`}>{rub(d.net.net_monthly_saving_rub)}</div>
                  <div className="eco-tile-sub">в месяц, за вычетом сопровождения {rub(d.costs.monthly_rub)}</div>
                </div>
                <div className="eco-tile">
                  <div className="eco-tile-label">Срок окупаемости</div>
                  <div className="eco-tile-num">{d.net.payback_months === null ? 'не окупается' : months(d.net.payback_months)}</div>
                  <div className="eco-tile-sub">{d.net.payback_note}</div>
                </div>
                <div className="eco-tile">
                  <div className="eco-tile-label">Итог за {integer(d.horizon_months)} мес</div>
                  <div className={`eco-tile-num ${(d.net.net_over_horizon_rub ?? 0) >= 0 ? 'text-good' : 'text-bad'}`}>{rub(d.net.net_over_horizon_rub)}</div>
                  <div className="eco-tile-sub">
                    затраты за горизонт {rub(d.net.total_costs_over_horizon_rub)}
                    {d.net.roi_over_horizon_pct !== null ? ` · ROI ${pct(d.net.roi_over_horizon_pct)}` : ''}
                  </div>
                </div>
              </>
            ) : null}
          </div>

          {!provided ? (
            <div className="card card-pad eco-invite">
              <div className="section-title">Чтобы увидеть чистый эффект, введите затраты</div>
              <p className="muted small">
                Без затрат показываем только валовую экономию: чистая экономия, окупаемость, накопленный итог и порог объёма не считаются, чтобы не подставлять
                выдуманные значения. Достаточно одной суммы — вторая будет принята равной 0.
              </p>
              <button type="button" className="btn btn-sm" onClick={() => document.getElementById(`${uid}-ot`)?.focus()}>
                Ввести затраты
              </button>
            </div>
          ) : null}

          {provided && d.net.cumulative ? <CumulativeChart points={d.net.cumulative} payback={d.net.payback_months} /> : null}

          {provided ? (
            <section className="card" aria-labelledby={`${uid}-be`}>
              <div className="card-head">
                <h2 id={`${uid}-be`} className="card-title">
                  Порог объёма
                </h2>
                <span className="muted small">сейчас {integer(d.break_even.current_monthly_volume)} экз./мес</span>
              </div>
              <div className="card-pad eco-be">
                <div>
                  <div className="eco-be-num">{d.break_even.monthly_volume_break_even === null ? '—' : `${integer(d.break_even.monthly_volume_break_even)} экз./мес`}</div>
                  <p className="small muted">{d.break_even.monthly_volume_break_even_note}</p>
                </div>
                <div>
                  <div className="eco-be-num">
                    {d.break_even.volume_for_payback_within_horizon === null ? '—' : `${integer(d.break_even.volume_for_payback_within_horizon)} экз./мес`}
                  </div>
                  <p className="small muted">{d.break_even.volume_for_payback_within_horizon_note}</p>
                </div>
              </div>
            </section>
          ) : null}

          <section className="card" aria-labelledby={`${uid}-sens`}>
            <div className="card-head">
              <h2 id={`${uid}-sens`} className="card-title">
                Чувствительность: если эффект реализуется частично
              </h2>
            </div>
            <div className="table-wrap">
              <table className="table table-cards">
                <thead>
                  <tr>
                    <th scope="col">Эффект реализован</th>
                    <th scope="col" className="num">
                      Валовая, ₽/мес
                    </th>
                    {provided ? (
                      <>
                        <th scope="col" className="num">
                          Чистая, ₽/мес
                        </th>
                        <th scope="col" className="num">
                          Окупаемость
                        </th>
                        <th scope="col" className="num">
                          Итог за {integer(d.horizon_months)} мес
                        </th>
                      </>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {d.sensitivity.map((s) => (
                    <tr key={s.level} className={s.level === 1 ? 'is-current' : ''}>
                      <td data-label="Эффект реализован">
                        <b>{pct(s.level_pct)}</b>
                      </td>
                      <td data-label="Валовая, ₽/мес" className="num">
                        {money(Math.round(s.gross_labor_saving_rub_per_month))}
                      </td>
                      {provided ? (
                        <>
                          <td data-label="Чистая, ₽/мес" className={`num ${(s.net_monthly_saving_rub ?? 0) > 0 ? '' : 'text-bad'}`}>
                            {money(Math.round(s.net_monthly_saving_rub ?? 0))}
                          </td>
                          <td data-label="Окупаемость" className="num">
                            {s.payback_months === null ? 'не окупается' : months(s.payback_months)}
                          </td>
                          <td data-label={`Итог за ${d.horizon_months} мес`} className={`num ${(s.net_over_horizon_rub ?? 0) >= 0 ? '' : 'text-bad'}`}>
                            {money(Math.round(s.net_over_horizon_rub ?? 0))}
                          </td>
                        </>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small muted card-pad eco-foot">Время каждого этапа = As-Is − доля × (As-Is − To-Be); 100% — сценарий полностью.</p>
          </section>

          <section className="card" aria-labelledby={`${uid}-st`}>
            <div className="card-head">
              <h2 id={`${uid}-st`} className="card-title">
                Вклад этапов в валовую экономию
              </h2>
            </div>
            <ul className="eco-steps">
              {d.step_contribution.map((s) => (
                <li key={s.step_id} className="eco-step">
                  <div className="eco-step-head">
                    <span className="eco-step-name">
                      {s.index + 1}. {s.name}
                    </span>
                    <span className="eco-step-val tnum">{money(Math.round(s.saving_rub_per_month))} ₽/мес</span>
                  </div>
                  <div className="eco-bar" aria-hidden="true">
                    <span style={{ width: `${Math.max(0, Math.min(100, s.share_pct ?? 0))}%` }} />
                  </div>
                  <div className="small muted">
                    {s.technology ? techName(meta, s.technology) : 'без изменений'} · активно {minutes(s.processing_as_is_min)} → {minutes(s.processing_to_be_min)} мин
                    {s.share_pct !== null ? ` · ${pct(s.share_pct)} экономии` : ''}
                  </div>
                </li>
              ))}
            </ul>
          </section>

          <div className="eco-two">
            <section className="card" aria-labelledby={`${uid}-as`}>
              <div className="card-head">
                <h2 id={`${uid}-as`} className="card-title">
                  Допущения модели
                </h2>
                <span className="tag tag-hyp">гипотеза</span>
              </div>
              <ul className="card-pad eco-list small">
                {d.assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </section>
            <section className="card" aria-labelledby={`${uid}-fx`}>
              <div className="card-head">
                <h2 id={`${uid}-fx`} className="card-title">
                  Формулы с подстановкой
                </h2>
              </div>
              <ul className="card-pad eco-formulas">
                {d.formulas.map((f) => (
                  <li key={f.id}>
                    <div className="small">
                      <b>{FORMULA_TITLE[f.id] ?? f.id}</b>
                    </div>
                    <code className="eco-fx">{f.expression}</code>
                    <div className="small muted eco-sub">
                      {f.substitution}
                      {f.result !== null ? (
                        <>
                          {' = '}
                          <b className="tnum">{money(f.result)}</b>
                        </>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          </div>

        </div>
      ) : null}
    </div>
  );
}

function CumulativeChart({ points, payback }: { points: { month: number; cumulative_net_rub: number }[]; payback: number | null }) {
  const uid = useId();
  const vals = points.map((p) => p.cumulative_net_rub);
  const max = Math.max(0, ...vals);
  const min = Math.min(0, ...vals);
  const span = max - min || 1;
  const W = 100;
  const H = 100;
  const bw = W / points.length;
  const zeroY = (max / span) * H;
  const last = points[points.length - 1];
  return (
    <section className="card" aria-labelledby={`${uid}-h`}>
      <div className="card-head">
        <h2 id={`${uid}-h`} className="card-title">
          Накопленный итог по месяцам
        </h2>
        <span className="muted small">с учётом разовых затрат в месяце 0</span>
      </div>
      <div className="card-pad">
        <div className="eco-chart">
          <div className="eco-chart-y small muted" aria-hidden="true">
            <span>{money(Math.round(max))}</span>
            <span>{money(Math.round(min))}</span>
          </div>
          <div className="eco-chart-plot">
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Накопленный итог: от ${money(Math.round(vals[0]))} ₽ в месяце 0 до ${money(Math.round(last.cumulative_net_rub))} ₽ в месяце ${last.month}`}>
              {points.map((p, i) => {
                const v = p.cumulative_net_rub;
                const h = (Math.abs(v) / span) * H;
                const y = v >= 0 ? zeroY - h : zeroY;
                return <rect key={p.month} x={i * bw + bw * 0.15} y={y} width={bw * 0.7} height={Math.max(h, 0.4)} className={v >= 0 ? 'bar-pos' : 'bar-neg'} />;
              })}
              <line x1={0} x2={W} y1={zeroY} y2={zeroY} className="bar-zero" vectorEffect="non-scaling-stroke" />
            </svg>
            <div className="eco-chart-x small muted" aria-hidden="true">
              <span>мес 0</span>
              {payback !== null && payback > 0 && payback < last.month ? <span>окупаемость ≈ {hours(payback)} мес</span> : null}
              <span>мес {last.month}</span>
            </div>
          </div>
        </div>
        <details className="eco-details">
          <summary className="small">Таблица по месяцам</summary>
          <div className="eco-months">
            {points.map((p) => (
              <div key={p.month} className="eco-month small">
                <span className="muted">{p.month === 0 ? 'старт' : `${p.month} мес`}</span>
                <span className={`tnum ${p.cumulative_net_rub < 0 ? 'text-bad' : ''}`}>{money(Math.round(p.cumulative_net_rub))} ₽</span>
              </div>
            ))}
          </div>
        </details>
      </div>
    </section>
  );
}
