import { useCallback, useEffect, useRef, useState } from 'react';
import { api, failureList, isAbort } from '../api/client';
import type { ApiErrorItem, SelfCheckResponse } from '../api/types';
import { ErrorList, Modal, Spinner } from './common';
import { IconCheck, IconClose, IconReset } from './Icons';

const KIND: Record<string, string> = { technical: 'техническая', expert: 'экспертная' };

export function SelfCheckModal({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<SelfCheckResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [pending, setPending] = useState(true);
  const [runAt, setRunAt] = useState<string | null>(null);
  const ctrl = useRef<AbortController | null>(null);

  const run = useCallback(() => {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setPending(true);
    setErrors(null);
    api
      .selfcheck(c.signal)
      .then((r) => {
        setData(r);
        setRunAt(new Date().toLocaleTimeString('ru-RU'));
      })
      .catch((e: unknown) => {
        if (!isAbort(e)) setErrors(failureList(e));
      })
      .finally(() => {
        if (!c.signal.aborted) setPending(false);
      });
  }, []);

  useEffect(() => {
    run();
    return () => ctrl.current?.abort();
  }, [run]);

  const allOk = !!data && data.passed === data.total;

  return (
    <Modal
      title="Самопроверка движка"
      onClose={onClose}
      wide
    >
      <p className="small muted">
        Живой прогон публичных тестов организаторов P01–P16 на этом сервере: каждый раз проверки выполняются заново на текущем коде движка, результаты не
        сохранены заранее.
      </p>

      <div className="sc-head" aria-live="polite">
        {data ? (
          <div className={`sc-score ${allOk ? 'is-ok' : 'is-bad'}`}>
            <span className="sc-num">
              {data.passed} из {data.total}
            </span>
            <span className="sc-label">{allOk ? 'проверок пройдено' : 'проверок пройдено — есть расхождения'}</span>
          </div>
        ) : null}
        <div className="sc-meta small muted">
          {pending ? <Spinner label="Выполняем проверки" /> : null}
          {data && !pending ? (
            <span>
              Версия движка <code>{data.engine_version}</code>
              {runAt ? ` · прогон в ${runAt}` : ''}
            </span>
          ) : null}
        </div>
        <button type="button" className="btn btn-primary sc-rerun" onClick={run} disabled={pending}>
          <IconReset />
          <span>Запустить заново</span>
        </button>
      </div>

      {errors ? <ErrorList title="Самопроверка не выполнена" errors={errors} onRetry={run} compact /> : null}

      {data ? (
        <ol className={`sc-list${pending ? ' is-stale' : ''}`} aria-label="Проверки">
          {data.checks.map((c) => (
            <li key={c.id} className={`sc-item ${c.passed ? 'is-ok' : 'is-bad'}`}>
              <div className="sc-item-head">
                <span className={`sc-mark ${c.passed ? 'is-ok' : 'is-bad'}`} aria-hidden="true">
                  {c.passed ? <IconCheck size={14} /> : <IconClose size={14} />}
                </span>
                <code className="sc-id">{c.id}</code>
                <span className="sc-title">{c.title}</span>
                <span className="sr-only">{c.passed ? 'пройдена' : 'не пройдена'}</span>
                <span className={`tag ${c.kind === 'expert' ? 'tag-hyp' : ''}`}>{KIND[c.kind] ?? c.kind}</span>
              </div>
              <p className="sc-what small muted">{c.what}</p>
              <dl className="sc-cmp small">
                <div>
                  <dt>Ожидалось</dt>
                  <dd>{c.expected}</dd>
                </div>
                <div>
                  <dt>Получено</dt>
                  <dd className={c.passed ? '' : 'text-bad'}>{c.actual}</dd>
                </div>
              </dl>
            </li>
          ))}
        </ol>
      ) : null}
    </Modal>
  );
}
