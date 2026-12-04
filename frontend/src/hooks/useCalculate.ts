import { useEffect, useRef, useState } from 'react';
import { api, ApiFailure, isAbort } from '../api/client';
import type { CalculateResponse, Scenario } from '../api/types';

export interface CalcState {
  data: CalculateResponse | null;
  failure: ApiFailure | null;
  pending: boolean;
  /** Ключ сценария, к которому относится data. */
  dataKey: string | null;
}

/**
 * Пересчёт через POST /calculate: debounce, отмена устаревших запросов,
 * результат применяется только от последнего запроса.
 */
export function useCalculate(process: unknown, scenario: Scenario | null, blocked: boolean, nonce: number, delay = 250): CalcState {
  const [state, setState] = useState<CalcState>({ data: null, failure: null, pending: true, dataKey: null });
  const seq = useRef(0);
  const key = JSON.stringify(scenario);
  const first = useRef(true);

  useEffect(() => {
    if (blocked) {
      setState((s) => ({ ...s, pending: false }));
      return;
    }
    const my = ++seq.current;
    const ctrl = new AbortController();
    setState((s) => ({ ...s, pending: true }));
    const wait = first.current ? 0 : delay;
    first.current = false;
    const t = window.setTimeout(() => {
      api
        .calculate(process, scenario, ctrl.signal)
        .then((data) => {
          if (my !== seq.current) return;
          setState({ data, failure: null, pending: false, dataKey: key });
        })
        .catch((e: unknown) => {
          if (isAbort(e) || my !== seq.current) return;
          const f = e instanceof ApiFailure ? e : new ApiFailure('http', 0, [{ code: 'unknown', path: '', message: String(e) }]);
          setState((s) => ({ ...s, failure: f, pending: false }));
        });
    }, wait);
    return () => {
      window.clearTimeout(t);
      ctrl.abort();
    };
    // scenario сравнивается по сериализованному ключу
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [process, key, blocked, nonce, delay]);

  return state;
}
