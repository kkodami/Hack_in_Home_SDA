import type { AutomationPolicy, Signal } from '../api/types';
import { SIGNAL_SHORT } from '../api/normalize';
import { minutes, signed } from '../lib/format';
import { IconEye, IconLock } from './Icons';
import { barParts, type Scale } from './stepModel';

export function TimeBar({ processing, waiting, scale, tone = 'asis', label }: { processing: number; waiting: number; scale: Scale; tone?: 'asis' | 'tobe'; label?: string }) {
  const { a, w } = barParts(processing, waiting, scale);
  return (
    <div
      className={`tbar tbar-${tone}`}
      role="img"
      aria-label={label ?? `Активное время ${minutes(processing)} мин, ожидание ${minutes(waiting)} мин`}
    >
      {a > 0 ? <span className="tbar-a" style={{ width: `max(${a}%, 2px)` }} /> : null}
      {w > 0 ? <span className="tbar-w" style={{ width: `max(${w}%, 2px)` }} /> : null}
    </div>
  );
}

export function PolicyMark({ policy, name }: { policy: AutomationPolicy; name: string }) {
  if (policy === 'manual_only')
    return (
      <span className="policy policy-manual" title={name}>
        <IconLock size={14} title={name} />
      </span>
    );
  if (policy === 'human_review')
    return (
      <span className="policy policy-review" title={name}>
        <IconEye size={14} title={name} />
      </span>
    );
  return null;
}

export const SEV: Record<string, string> = { high: 'высокая', medium: 'средняя', low: 'низкая' };

export function SignalChips({ signals, max = 4 }: { signals: Signal[]; max?: number }) {
  if (!signals.length) return null;
  return (
    <span className="chips">
      {signals.slice(0, max).map((s) => (
        <span key={s.code} className={`chip chip-sig sev-${s.severity}`} title={`${s.title} · значимость: ${SEV[s.severity] ?? s.severity}. ${s.evidence}`}>
          {SIGNAL_SHORT[s.code] ?? s.title}
          <span className="sr-only">, значимость {SEV[s.severity] ?? s.severity}</span>
        </span>
      ))}
    </span>
  );
}

/** Разница To-Be − As-Is; уменьшение — улучшение. */
export function Diff({ from, to, unit = '' }: { from: number; to: number; unit?: string }) {
  const d = to - from;
  if (Math.abs(d) < 1e-9) return null;
  /* Разница меньше точности отображения — не показываем «−0». */
  if (minutes(Math.abs(d)) === minutes(0)) return null;
  return (
    <span className={`diff ${d < 0 ? 'diff-good' : 'diff-bad'}`}>
      {signed(d)}
      {unit}
    </span>
  );
}
