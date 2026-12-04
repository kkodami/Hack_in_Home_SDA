import type { CalculateResponse, Kpi } from '../api/types';
import { hours, minutes, money, pct, signed } from '../lib/format';
import { HeroFx } from './common';

interface Item {
  key: keyof Kpi;
  label: string;
  unit: string;
  f: (n: number) => string;
  pctKey?: 'active_reduction_percent' | 'cycle_reduction_percent';
}

const ITEMS: Item[] = [
  { key: 'active_minutes', label: 'Активное время', unit: 'мин / экз.', f: minutes, pctKey: 'active_reduction_percent' },
  { key: 'waiting_minutes', label: 'Ожидание', unit: 'мин / экз.', f: minutes },
  { key: 'cycle_minutes', label: 'Цикл', unit: 'мин / экз.', f: minutes, pctKey: 'cycle_reduction_percent' },
  { key: 'monthly_labor_hours', label: 'Трудозатраты', unit: 'ч / мес', f: hours },
  { key: 'monthly_labor_cost_rub', label: 'Стоимость труда', unit: '₽ / мес', f: money },
];

/** Мини-график: две полосы As-Is и To-Be в одном масштабе (чисто визуальная подсказка, значения — в тексте выше). */
function KpiBars({ a, b }: { a: number; b: number }) {
  const max = Math.max(Math.abs(a), Math.abs(b));
  const w = (n: number) => (max > 0 ? `${Math.max((Math.abs(n) / max) * 100, n === 0 ? 0 : 2)}%` : '0%');
  return (
    <div className="kpi-bars" aria-hidden="true">
      <span className="kpi-bar">
        <i className="kpi-bar-a" style={{ width: w(a) }} />
      </span>
      <span className="kpi-bar">
        <i className="kpi-bar-b" style={{ width: w(b) }} />
      </span>
    </div>
  );
}

export function KpiStrip({ calc, stale, pending }: { calc: CalculateResponse | null; stale: boolean; pending: boolean }) {
  if (!calc) {
    return (
      <section className="kpis is-loading" aria-label="Ключевые показатели" aria-busy="true">
        {ITEMS.map((i) => (
          <div key={i.key} className="kpi">
            <div className="kpi-label">{i.label}</div>
            <div className="skeleton skeleton-line" />
            <div className="skeleton skeleton-line short" />
          </div>
        ))}
        <div className="kpi kpi-hero">
          <div className="kpi-label">Условная валовая экономия трудозатрат</div>
          <div className="skeleton skeleton-line" />
        </div>
      </section>
    );
  }
  const saving = calc.delta.gross_labor_saving_rub_per_month;
  const savedHours = calc.delta.monthly_labor_hours_saved;
  return (
    <section className={`kpis${stale ? ' is-stale' : ''}`} aria-label="Ключевые показатели As-Is → To-Be" aria-busy={pending}>
      {ITEMS.map((i) => {
        const a = calc.as_is[i.key];
        const b = calc.to_be[i.key];
        const d = b - a;
        const p = i.pctKey ? calc.delta[i.pctKey] : undefined;
        const tone = Math.abs(d) < 1e-9 ? 'flat' : d < 0 ? 'good' : 'bad';
        return (
          <div key={i.key} className="kpi">
            <div className="kpi-label">
              {i.label} <span className="kpi-unit">{i.unit}</span>
            </div>
            <div className="kpi-tobe">
              <span className="sr-only">To-Be: </span>
              {i.f(b)}
            </div>
            <div className="kpi-asis">As-Is {i.f(a)}</div>
            <KpiBars a={a} b={b} />
            <div className={`kpi-delta kpi-${tone}`}>
              {tone === 'flat' ? 'без изменений' : signed(d, i.f)}
              {i.pctKey && tone !== 'flat' ? <span className="kpi-pct">{p === null || p === undefined ? 'доля не определена' : `${signed(-p, (n) => pct(n))}`}</span> : null}
              {i.pctKey && tone === 'flat' && (p === null || p === undefined) ? <span className="kpi-pct">доля не определена</span> : null}
            </div>
          </div>
        );
      })}
      <div className={`kpi kpi-hero ${saving < 0 ? 'is-worse' : saving > 0 ? 'is-better' : ''}`}>
        <HeroFx />
        <div className="kpi-label">Условная валовая экономия трудозатрат</div>
        <div className="kpi-hero-val">
          {saving < 0 ? <span className="kpi-hero-tag">Ухудшение</span> : null}
          <span className="kpi-hero-num">{money(saving)}</span>
          <span className="kpi-hero-unit">₽ / мес</span>
        </div>
        <div className="kpi-hero-sub">
          {Math.abs(savedHours) < 1e-9
            ? 'To-Be не меняет трудозатраты'
            : `${savedHours < 0 ? 'Трудозатраты растут на ' : 'Высвобождается '}${hours(Math.abs(savedHours))} ч / мес`}
        </div>
        <div className="kpi-hero-note">Не ROI: без затрат на внедрение и сопровождение; эффект — гипотеза.</div>
      </div>
    </section>
  );
}
