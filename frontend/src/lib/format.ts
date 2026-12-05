/** Форматирование чисел для интерфейса (ru-RU, tabular-nums задаётся в CSS). */

const MINUS = '−';

const fmtMin = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const fmt2 = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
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
  return isNum(x) ? `${fix(fmtPct.format(x))}%` : 'не определено';
}

/** error_rate 0.08 → «8 %». */
export function rate(x: number | null | undefined): string {
  return isNum(x) ? `${fix(fmtPct.format(x * 100))}%` : 'нет данных';
}

export function factor(x: number | null | undefined): string {
  return isNum(x) ? `×${fmtMin.format(x)}` : '—';
}

/** Число со знаком: +5, −3. */
export function signed(x: number, f: (n: number) => string = minutes): string {
  const zero = f(0);
  /* Разница меньше точности отображения: без знака, чтобы не получалось «−0». */
  if (f(Math.abs(x)) === zero) return zero;
  if (x > 0) return `+${f(x)}`;
  if (x < 0) return `${MINUS}${f(-x)}`;
  return zero;
}

/** Разбор пользовательского ввода с запятой; допускается и экспоненциальная запись («1e-7», «2,5E3»). */
export function parseNum(s: string): number | null {
  const t = s.trim().replace(/\s| /g, '').replace(',', '.').replace(/[еЕ]/g, 'e');
  if (!/^-?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

/**
 * Десятичная запись числа без экспоненты и без потери точности: 1e-7 → «0.0000001», 1e21 → «1000000000000000000000».
 * Цифры берутся из String(x) (кратчайшая запись, восстанавливающая то же число) и только сдвигаются.
 */
function plainDecimal(x: number): string {
  const s = String(x);
  const m = /^(-?)(\d+)(?:\.(\d+))?e([+-]\d+)$/.exec(s);
  if (!m) return s;
  const [, sign, int, frac = '', exp] = m;
  const digits = int + frac;
  const point = int.length + Number(exp);
  if (point <= 0) return `${sign}0.${'0'.repeat(-point)}${digits}`;
  if (point >= digits.length) return `${sign}${digits}${'0'.repeat(point - digits.length)}`;
  return `${sign}${digits.slice(0, point)}.${digits.slice(point)}`;
}

/** Число → текст поля ввода: запятая вместо точки, всегда обычная десятичная запись (её принимает parseNum). */
export function numToInput(x: number | null | undefined): string {
  return isNum(x) ? plainDecimal(x).replace('.', ',') : '';
}

export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}

const fmtSub = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const fmtSubFine = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 6 });

/**
 * Подстановка формулы приходит с сервера строкой вида «1133.333333 × 1200».
 * Приводит числа в ней к виду остального отчёта: десятичная запятая, пробелы в тысячах, настоящий минус.
 * Остальной текст не меняется.
 */
export function formulaText(s: string): string {
  return s
    .replace(/\d+(?:\.\d+)?/g, (t) => {
      const n = Number(t);
      if (!Number.isFinite(n)) return t;
      const short = fmtSub.format(n);
      /* очень малые значения не превращаем в «0» */
      return n !== 0 && Number(short.replace(/\s/g, '').replace(',', '.')) === 0 ? fmtSubFine.format(n) : short;
    })
    .replace(/(^|[\s(])-(?=[\s\d])/g, `$1${MINUS}`);
}

const fmtDate = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });

/** Дата и время формирования отчёта: «05.12.2026, 14:32». */
export function dateTime(d: Date): string {
  return fmtDate.format(d);
}
