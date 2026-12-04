import { useMemo } from 'react';
import type { ValidateProcessResponse } from '../api/types';
import { integer } from '../lib/format';
import { CopyButton, Warnings } from './common';
import { IconLock } from './Icons';

export function SourceView({ source, validation }: { source: unknown; validation: ValidateProcessResponse }) {
  const text = useMemo(() => JSON.stringify(source, null, 2), [source]);
  const s = validation.summary;
  return (
    <div className="stack-16">
      <section className="card" aria-labelledby="src-h">
        <div className="card-head">
          <h2 id="src-h" className="card-title">
            <IconLock size={15} /> Исходный JSON процесса
          </h2>
          <span className="muted small">Только чтение · снимок заморожен и не меняется при работе со сценарием</span>
          <CopyButton text={text} />
        </div>
        <dl className="src-summary card-pad">
          <div>
            <dt>Этапов</dt>
            <dd>{integer(s.steps_count)}</dd>
          </div>
          <div>
            <dt>Связей</dt>
            <dd>{integer(s.edges_count)}</dd>
          </div>
          <div>
            <dt>Роли</dt>
            <dd>{s.roles.join(', ')}</dd>
          </div>
          <div>
            <dt>Доля ошибок</dt>
            <dd>{s.has_error_rates ? 'указана' : 'не указана'}</dd>
          </div>
        </dl>
        <pre className="code" tabIndex={0} aria-label="Исходный JSON">
          {text}
        </pre>
      </section>
      <Warnings items={validation.warnings} title="Предупреждения проверки" />
    </div>
  );
}
