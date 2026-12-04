import { useEffect, useState } from 'react';
import { techName, type MetaView } from '../api/normalize';
import type { CalculateResponse, Process } from '../api/types';
import { factor, hours, integer, minutes, money, numToInput, parseNum } from '../lib/format';
import { Field, Warnings } from './common';
import { IconInfo, IconReset } from './Icons';
import { Diff } from './StepBits';
import type { StepView } from './stepModel';

interface Props {
  process: Process;
  calc: CalculateResponse | null;
  views: StepView[];
  meta: MetaView;
  volume: number | null;
  rate: number | null;
  globalFactor: number | null;
  globalApplied: string[];
  ctxErrors: Record<string, string>;
  onContext: (volume: number | null, rate: number | null) => void;
  onGlobal: (f: number | null) => void;
  onSelect: (id: string) => void;
}

const STATE: Record<string, string> = { as_is: 'As-Is', to_be: 'To-Be', delta: 'Разница' };
const SRC: Record<string, string> = { unchanged: 'без изм.', value: 'значение', factor: 'множитель' };

export function CalcView(p: Props) {
  const pr = p.process;
  const [vol, setVol] = useState(numToInput(p.volume ?? pr.monthly_volume));
  const [rate, setRate] = useState(numToInput(p.rate ?? pr.hourly_cost_rub));
  useEffect(() => setVol(numToInput(p.volume ?? pr.monthly_volume)), [p.volume, pr.monthly_volume]);
  useEffect(() => setRate(numToInput(p.rate ?? pr.hourly_cost_rub)), [p.rate, pr.hourly_cost_rub]);

  const vNum = parseNum(vol);
  const rNum = parseNum(rate);
  const volErr = vNum === null || !Number.isInteger(vNum) || vNum < 1 ? 'Целое число не меньше 1' : p.ctxErrors.monthly_volume;
  const rateErr = rNum === null || rNum < 0 ? 'Число не меньше 0' : p.ctxErrors.hourly_cost_rub;

  const commit = (v: string, r: string) => {
    const vn = parseNum(v);
    const rn = parseNum(r);
    const vOk = vn !== null && Number.isInteger(vn) && vn >= 1;
    const rOk = rn !== null && rn >= 0;
    p.onContext(vOk ? (vn === pr.monthly_volume ? null : vn) : p.volume, rOk ? (rn === pr.hourly_cost_rub ? null : rn) : p.rate);
  };

  const overridden = p.volume !== null || p.rate !== null;
  const gOn = p.globalFactor !== null;
  const c = p.calc;

  return (
    <div className="stack-16">
      <div className="calc-grid">
        <section className="card" aria-labelledby="ctx-h">
          <div className="card-head">
            <h2 id="ctx-h" className="card-title">
              Условия сравнения
            </h2>
          </div>
          <div className="card-pad stack-12">
            {overridden ? (
              <div className="notice notice-accent" role="status">
                <IconInfo className="notice-icon" />
                <div>
                  <div className="notice-title">Сценарные условия: применяются и к As-Is, и к To-Be</div>
                  <div className="small">
                    Исходно: {integer(pr.monthly_volume)} экз./мес, {money(pr.hourly_cost_rub)} ₽/час. Минуты на экземпляр от условий не зависят.
                  </div>
                </div>
              </div>
            ) : null}
            <div className="form-grid form-grid-2">
              <Field label="Объём, экземпляров в месяц" htmlFor="ctx-vol" error={volErr} hint={`Исходно ${integer(pr.monthly_volume)}`}>
                <div className="input-row">
                  <input
                    id="ctx-vol"
                    className="input num"
                    inputMode="numeric"
                    value={vol}
                    onChange={(e) => {
                      setVol(e.target.value);
                      commit(e.target.value, rate);
                    }}
                  />
                  <button type="button" className="btn btn-sm" disabled={p.volume === null} onClick={() => p.onContext(null, p.rate)} aria-label="Вернуть исходный объём">
                    <IconReset />
                  </button>
                </div>
              </Field>
              <Field label="Ставка, ₽ за час" htmlFor="ctx-rate" error={rateErr} hint={`Исходно ${money(pr.hourly_cost_rub)}`}>
                <div className="input-row">
                  <input
                    id="ctx-rate"
                    className="input num"
                    inputMode="decimal"
                    value={rate}
                    onChange={(e) => {
                      setRate(e.target.value);
                      commit(vol, e.target.value);
                    }}
                  />
                  <button type="button" className="btn btn-sm" disabled={p.rate === null} onClick={() => p.onContext(p.volume, null)} aria-label="Вернуть исходную ставку">
                    <IconReset />
                  </button>
                </div>
              </Field>
            </div>
            {overridden ? (
              <button type="button" className="btn btn-sm" onClick={() => p.onContext(null, null)}>
                <IconReset />
                <span>Вернуть исходные условия</span>
              </button>
            ) : null}
          </div>
        </section>

        <section className="card" aria-labelledby="wi-h">
          <div className="card-head">
            <h2 id="wi-h" className="card-title">
              What-if: общий множитель активного времени
            </h2>
            <span className="tag tag-hyp">гипотеза</span>
          </div>
          <div className="card-pad stack-12">
            <p className="small muted">
              Применяется как <code>processing_factor</code> только к этапам с политикой «допустимо» или «проверка человеком», для которых в сценарии выбрана технология
              автоматизации (не «Ручная операция» и не «Без изменений»). Текст допущения подставляется автоматически.
            </p>
            <label className="check">
              <input type="checkbox" checked={gOn} onChange={(e) => p.onGlobal(e.target.checked ? 0.6 : null)} />
              <span>Включить общий множитель</span>
            </label>
            <div className={`slider${gOn ? '' : ' is-off'}`}>
              <label htmlFor="wi-range" className="field-label">
                Множитель к исходному активному времени: <b className="tnum">{factor(p.globalFactor ?? 0.6)}</b>
              </label>
              <input
                id="wi-range"
                type="range"
                min={0.1}
                max={1.5}
                step={0.05}
                disabled={!gOn}
                value={p.globalFactor ?? 0.6}
                onChange={(e) => p.onGlobal(Number(e.target.value))}
              />
              <div className="slider-scale" aria-hidden="true">
                <span>×0,1</span>
                <span>×1</span>
                <span>×1,5</span>
              </div>
            </div>
            <div className="small">
              {gOn ? (
                p.globalApplied.length ? (
                  <>
                    Действует на этапы:{' '}
                    {p.globalApplied
                      .map((id) => p.views.find((v) => v.step.step_id === id))
                      .filter(Boolean)
                      .map((v) => `${v!.index + 1}. ${v!.step.name}`)
                      .join('; ')}
                    .
                  </>
                ) : (
                  <span className="text-warn">Нет подходящих этапов: сначала выберите технологии автоматизации (например, «Применить рекомендации»).</span>
                )
              ) : (
                <span className="muted">Выключен — действуют допущения по этапам.</span>
              )}
            </div>
          </div>
        </section>
      </div>

      {c?.warnings?.length ? <Warnings items={c.warnings} title="Предупреждения расчёта" /> : null}

      <section className="card" aria-labelledby="st-h">
        <div className="card-head">
          <h2 id="st-h" className="card-title">
            Этапы: As-Is → To-Be
          </h2>
          {c ? <span className={`tag ${c.graph_unchanged ? 'tag-ok' : 'tag-bad'}`}>{c.graph_unchanged ? 'Граф не изменён' : 'Граф изменён'}</span> : null}
        </div>
        <div className="table-wrap">
          <table className="table table-cards">
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">Этап</th>
                <th scope="col">Технология</th>
                <th scope="col" className="num">
                  Работа, мин
                </th>
                <th scope="col" className="num">
                  Ожидание, мин
                </th>
                <th scope="col">Допущения</th>
              </tr>
            </thead>
            <tbody>
              {p.views.map((v) => {
                const cs = v.calc;
                return (
                  <tr key={v.step.step_id} className={cs?.changed ? 'is-changed' : ''}>
                    <td data-label="#" className="muted tnum">
                      {v.index + 1}
                    </td>
                    <td data-label="Этап">
                      <button type="button" className="linkish" onClick={() => p.onSelect(v.step.step_id)}>
                        {v.step.name}
                      </button>
                    </td>
                    <td data-label="Технология">{techName(p.meta, cs?.technology ?? null)}</td>
                    <td data-label="Работа, мин" className="num">
                      {cs ? (
                        <>
                          {minutes(cs.as_is.processing_min)} → <b>{minutes(cs.to_be.processing_min)}</b> <Diff from={cs.as_is.processing_min} to={cs.to_be.processing_min} />
                          <span className="cell-sub">
                            {SRC[cs.processing_source]}
                            {cs.processing_factor !== null ? ` ${factor(cs.processing_factor)}` : ''}
                          </span>
                        </>
                      ) : (
                        minutes(v.step.processing_min)
                      )}
                    </td>
                    <td data-label="Ожидание, мин" className="num">
                      {cs ? (
                        <>
                          {minutes(cs.as_is.waiting_min)} → <b>{minutes(cs.to_be.waiting_min)}</b> <Diff from={cs.as_is.waiting_min} to={cs.to_be.waiting_min} />
                          <span className="cell-sub">
                            {SRC[cs.waiting_source]}
                            {cs.waiting_factor !== null ? ` ${factor(cs.waiting_factor)}` : ''}
                          </span>
                        </>
                      ) : (
                        minutes(v.step.waiting_min)
                      )}
                    </td>
                    <td data-label="Допущения" className="cell-assume">
                      {cs?.processing_assumption ? <div>Работа: {cs.processing_assumption}</div> : null}
                      {cs?.waiting_assumption ? <div>Ожидание: {cs.waiting_assumption}</div> : null}
                      {!cs?.processing_assumption && !cs?.waiting_assumption ? <span className="muted">—</span> : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
            {c ? (
              <tfoot>
                <tr>
                  <td />
                  <td data-label="">Итого на экземпляр</td>
                  <td />
                  <td data-label="Работа, мин" className="num">
                    {minutes(c.as_is.active_minutes)} → <b>{minutes(c.to_be.active_minutes)}</b>
                  </td>
                  <td data-label="Ожидание, мин" className="num">
                    {minutes(c.as_is.waiting_minutes)} → <b>{minutes(c.to_be.waiting_minutes)}</b>
                  </td>
                  <td data-label="Цикл">
                    цикл {minutes(c.as_is.cycle_minutes)} → <b>{minutes(c.to_be.cycle_minutes)}</b> мин; {hours(c.to_be.monthly_labor_hours)} ч/мес при {integer(c.context.monthly_volume)} экз.
                  </td>
                </tr>
              </tfoot>
            ) : null}
          </table>
        </div>
      </section>

      <section className="card" aria-labelledby="f-h">
        <div className="card-head">
          <h2 id="f-h" className="card-title">
            Формулы с подстановкой
          </h2>
          <span className="muted small">по data/CALCULATION_RULES.md, считает сервер</span>
        </div>
        {c?.formulas?.length ? (
          <ol className="formulas">
            {c.formulas.map((f, i) => (
              <li key={`${f.id}-${i}`} className="formula">
                <div className="formula-id">
                  <code>{f.id}</code>
                  {f.title ? <span>{f.title}</span> : null}
                  {f.state ? <span className={`tag tag-state-${f.state}`}>{STATE[f.state] ?? f.state}</span> : null}
                </div>
                <div className="formula-expr mono">{f.expression}</div>
                <div className="formula-sub mono">
                  = {f.substitution} = <b>{f.result === null ? 'не определено' : minutes(f.result)}</b>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <div className="card-pad muted">Формулы появятся после расчёта.</div>
        )}
      </section>
    </div>
  );
}
