/** Форматирование чисел для интерфейса (ru-RU, tabular-nums задаётся в CSS). */

const MINUS = '−';

const fmtMin = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const fmt2 = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtPct = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const fmtInt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });

function fix(s: string): string {
  return s.replace('-', MINUS);
}

export function isNum(x: unknown): x is number {
  return typeof x === 'number' && Number.isFinite(x);
}

export function minutes(x: number | null | undefined): string {
  return isNum(x) ? fix(fmtMin.format(x)) : '—';
}

export function money(x: number | null | undefined): string {
  return isNum(x) ? fix(fmt2.format(x)) : '—';
}

export function hours(x: number | null | undefined): string {
  return isNum(x) ? fix(fmt2.format(x)) : '—';
}

export function integer(x: number | null | undefined): string {
  return isNum(x) ? fix(fmtInt.format(x)) : '—';
}

export function pct(x: number | null | undefined): string {
  return isNum(x) ? `${fix(fmtPct.format(x))} %` : 'не определено';
}

/** error_rate 0.08 → «8 %». */
export function rate(x: number | null | undefined): string {
  return isNum(x) ? `${fix(fmtPct.format(x * 100))} %` : 'нет данных';
}

export function factor(x: number | null | undefined): string {
  return isNum(x) ? `×${fmtMin.format(x)}` : '—';
}

/** Число со знаком: +5, −3. */
export function signed(x: number, f: (n: number) => string = minutes): string {
  if (x > 0) return `+${f(x)}`;
  if (x < 0) return `${MINUS}${f(-x)}`;
  return f(0);
}

/** Разбор пользовательского ввода с запятой. */
export function parseNum(s: string): number | null {
  const t = s.trim().replace(/\s| /g, '').replace(',', '.');
  if (!t || !/^-?\d*(\.\d*)?$/.test(t) || t === '.' || t === '-') return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

export function numToInput(x: number | null | undefined): string {
  return isNum(x) ? String(x).replace('.', ',') : '';
}

export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}
