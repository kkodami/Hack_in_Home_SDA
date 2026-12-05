/**
 * Словарь по идентификаторам из пользовательских данных (step_id и т.п.).
 * Объект без прототипа: ключи `constructor`, `toString`, `__proto__` — обычные свойства,
 * а чтение отсутствующего ключа всегда даёт undefined.
 * Копировать только через dict(src): спред `{ ...x }` вернул бы прототип.
 */
export function dict<T>(src?: Readonly<Record<string, T>>): Record<string, T> {
  const out = Object.create(null) as Record<string, T>;
  if (src) for (const k of Object.keys(src)) out[k] = src[k];
  return out;
}
