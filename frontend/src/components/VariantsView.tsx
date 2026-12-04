import { useState } from 'react';
import type { CalculateResponse } from '../api/types';
import { hours, integer, minutes, money } from '../lib/format';
import type { ScenarioDraft } from '../lib/scenario';
import { IconAlert, IconPlus, IconTrash } from './Icons';

export interface Variant {
  id: number;
  name: string;
  draft: ScenarioDraft;
  calc: CalculateResponse;
}

export const MAX_VARIANTS = 4;

interface Props {
  variants: Variant[];
  current: CalculateResponse | null;
  canSave: boolean;
  activeId: number | null;
  onSave: (name: string) => void;
  onOpen: (id: number) => void;
  onDelete: (id: number) => void;
}

export function VariantsView(p: Props) {
  const [name, setName] = useState('');
  const full = p.variants.length >= MAX_VARIANTS;
  const rows: { key: string; name: string; calc: CalculateResponse; id: number | null }[] = [];
  if (p.current) rows.push({ key: 'cur', name: 'Текущий сценарий', calc: p.current, id: null });
  for (const v of p.variants) rows.push({ key: `v${v.id}`, name: v.name, calc: v.calc, id: v.id });
  const base = p.current ?? p.variants[0]?.calc ?? null;
  const condKey = (c: CalculateResponse) => `${c.context.monthly_volume}|${c.context.hourly_cost_rub}`;
  const mixed = new Set(rows.map((r) => condKey(r.calc))).size > 1;
  const mixedVol = new Set(rows.map((r) => r.calc.context.monthly_volume)).size > 1;
  const mixedRate = new Set(rows.map((r) => r.calc.context.hourly_cost_rub)).size > 1;

  return (
    <div className="stack-16">
      <section className="card" aria-labelledby="var-h">
        <div className="card-head">
          <h2 id="var-h" className="card-title">
            Сохранить текущий сценарий как вариант
          </h2>
          <span className="muted small">
            {p.variants.length} из {MAX_VARIANTS} · хранится только на этой странице
          </span>
        </div>
        <form
          className="card-pad row gap-8 wrap"
          onSubmit={(e) => {
            e.preventDefault();
            if (!p.canSave || full) return;
            p.onSave(name.trim() || `Вариант ${p.variants.length + 1}`);
            setName('');
          }}
        >
          <label htmlFor="var-name" className="sr-only">
            Название варианта
          </label>
          <input
            id="var-name"
            className="input grow"
            placeholder={`Вариант ${p.variants.length + 1}`}
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={full}
          />
          <button type="submit" className="btn btn-primary" disabled={!p.canSave || full}>
            <IconPlus />
            <span>Сохранить вариант</span>
          </button>
          {!p.canSave ? <span className="small text-warn">Сценарий содержит ошибки или ещё пересчитывается.</span> : null}
          {full ? <span className="small muted">Достигнут предел — удалите один из вариантов.</span> : null}
        </form>
      </section>

      <section className="card" aria-labelledby="cmp-h">
        <div className="card-head">
          <h2 id="cmp-h" className="card-title">
            Сравнение вариантов To-Be
          </h2>
          {base ? (
            <span className="muted small">
              As-Is: работа {minutes(base.as_is.active_minutes)} мин, цикл {minutes(base.as_is.cycle_minutes)} мин
            </span>
          ) : null}
        </div>
        {mixed ? (
          <div className="notice notice-bad" role="alert">
            <IconAlert className="notice-icon" />
            <div>
              <div className="notice-title">Условия вариантов различаются — рубли и часы несопоставимы</div>
              <div className="small">
                Варианты посчитаны при разном объёме или ставке. Сравнивайте минуты на экземпляр; для сравнения денег приведите варианты к одинаковым условиям.
              </div>
            </div>
          </div>
        ) : null}
        {rows.length ? (
          <div className="table-wrap">
            <table className="table table-cards">
              <thead>
                <tr>
                  <th scope="col">Вариант</th>
                  <th scope="col" className="num">
                    Объём, экз./мес
                  </th>
                  <th scope="col" className="num">
                    Ставка, ₽/ч
                  </th>
                  <th scope="col" className="num">
                    Работа, мин
                  </th>
                  <th scope="col" className="num">
                    Ожидание, мин
                  </th>
                  <th scope="col" className="num">
                    Цикл, мин
                  </th>
                  <th scope="col" className="num">
                    Часы/мес
                  </th>
                  <th scope="col" className="num">
                    Стоимость, ₽/мес
                  </th>
                  <th scope="col" className="num">
                    Экономия, ₽/мес
                  </th>
                  <th scope="col">
                    <span className="sr-only">Действия</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const s = r.calc.delta.gross_labor_saving_rub_per_month;
                  return (
                    <tr key={r.key} className={r.id === null ? 'is-current' : p.activeId === r.id ? 'is-active' : ''}>
                      <td data-label="Вариант">
                        <b>{r.name}</b>
                        {r.calc.context.overridden ? <span className="cell-sub">сценарные условия</span> : null}
                      </td>
                      <td data-label="Объём, экз./мес" className={`num${mixedVol ? ' cell-cond' : ''}`}>
                        {integer(r.calc.context.monthly_volume)}
                      </td>
                      <td data-label="Ставка, ₽/ч" className={`num${mixedRate ? ' cell-cond' : ''}`}>
                        {money(r.calc.context.hourly_cost_rub)}
                      </td>
                      <td data-label="Работа, мин" className="num">
                        {minutes(r.calc.to_be.active_minutes)}
                      </td>
                      <td data-label="Ожидание, мин" className="num">
                        {minutes(r.calc.to_be.waiting_minutes)}
                      </td>
                      <td data-label="Цикл, мин" className="num">
                        {minutes(r.calc.to_be.cycle_minutes)}
                      </td>
                      <td data-label="Часы/мес" className="num">
                        {hours(r.calc.to_be.monthly_labor_hours)}
                      </td>
                      <td data-label="Стоимость, ₽/мес" className="num">
                        {money(r.calc.to_be.monthly_labor_cost_rub)}
                      </td>
                      <td data-label="Экономия, ₽/мес" className={`num ${s < 0 ? 'text-bad' : s > 0 ? 'text-good' : ''}`}>
                        {money(s)}
                      </td>
                      <td data-label="" className="cell-actions">
                        {r.id !== null ? (
                          <span className="row gap-8">
                            <button type="button" className="btn btn-sm" onClick={() => p.onOpen(r.id as number)}>
                              Открыть
                            </button>
                            <button type="button" className="icon-btn" aria-label={`Удалить вариант ${r.name}`} onClick={() => p.onDelete(r.id as number)}>
                              <IconTrash />
                            </button>
                          </span>
                        ) : (
                          <span className="muted small">открыт</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="card-pad muted">Пока нет вариантов.</div>
        )}
      </section>
    </div>
  );
}
