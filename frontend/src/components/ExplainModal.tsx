import { useEffect, useId, useRef, useState } from 'react';
import { api, failureList, isAbort } from '../api/client';
import type { AiExplainResponse, AnalyzeResponse, ApiErrorItem, Process } from '../api/types';
import { integer, numToInput, plural } from '../lib/format';
import { AiBadge, AiDisclosure, useAiStatus, useElapsed } from './AiBits';
import { ErrorList, Modal, Spinner } from './common';

const MAX_Q = 500;

interface Props {
  source: unknown;
  process: Process;
  analysis: AnalyzeResponse | null;
  stepId: string | null;
  onClose: () => void;
}

function factValue(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'string') return v;
  if (typeof v === 'number') return Number.isFinite(v) ? numToInput(v) : String(v);
  if (typeof v === 'boolean') return v ? 'да' : 'нет';
  if (Array.isArray(v)) {
    if (!v.length) return 'нет';
    return v.map((x) => (x && typeof x === 'object' && 'title' in x ? String((x as { title: unknown }).title) : factValue(x))).join('; ');
  }
  return JSON.stringify(v);
}

export function ExplainModal({ source, process, analysis, stepId, onClose }: Props) {
  const uid = useId();
  const status = useAiStatus();
  const [question, setQuestion] = useState('');
  const [step, setStep] = useState<string>(stepId ?? '');
  const [result, setResult] = useState<AiExplainResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [pending, setPending] = useState(false);
  const sec = useElapsed(pending);
  const ctrl = useRef<AbortController | null>(null);
  useEffect(() => () => ctrl.current?.abort(), []);

  const ask = () => {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setPending(true);
    setErrors(null);
    api
      .aiExplain({ process: source, analysis: analysis ?? null, question: question.trim() || null, step_id: step || null }, c.signal)
      .then(setResult)
      .catch((e: unknown) => {
        if (!isAbort(e)) setErrors(failureList(e));
      })
      .finally(() => {
        if (ctrl.current === c) setPending(false);
      });
  };

  return (
    <Modal
      title="Объяснить простыми словами"
      onClose={onClose}
      wide
      footer={
        <>
          {pending ? (
            <button
              type="button"
              className="btn"
              onClick={() => {
                ctrl.current?.abort();
                setPending(false);
              }}
            >
              Отменить
            </button>
          ) : null}
          <button type="button" className="btn btn-primary" onClick={ask} disabled={pending}>
            {result ? 'Спросить ещё раз' : 'Объяснить'}
          </button>
        </>
      }
    >
      <div className="row gap-8 wrap">
        <AiBadge info={result ?? status} />
        <span className="small muted">Пересказ уже посчитанных движком фактов; числа ответа сверяются с расчётом.</span>
      </div>
      <div className="form-grid ex-form">
        <div className="field">
          <label className="field-label" htmlFor={`${uid}-q`}>
            Вопрос (необязательно)
          </label>
          <textarea
            id={`${uid}-q`}
            className="input"
            rows={2}
            maxLength={MAX_Q}
            value={question}
            placeholder="Например: почему согласование не предлагается автоматизировать?"
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !pending) ask();
            }}
          />
          <div className="field-hint">
            {integer(question.length)} из {MAX_Q} · без вопроса будет общий пересказ результата
          </div>
        </div>
        <div className="field">
          <label className="field-label" htmlFor={`${uid}-s`}>
            Этап
          </label>
          <select id={`${uid}-s`} className="input" value={step} onChange={(e) => setStep(e.target.value)}>
            <option value="">Весь процесс</option>
            {process.steps.map((s, i) => (
              <option key={s.step_id} value={s.step_id}>
                {i + 1}. {s.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {pending ? (
        <div className="t2p-wait" role="status">
          <Spinner label={`Готовим объяснение… ${sec} с`} />
          <span className="small muted">Может занять до 30 секунд. Если модель не ответит или назовёт непроверенные числа, будет показан резервный ответ по правилам.</span>
        </div>
      ) : null}
      {errors ? <ErrorList title="Объяснение не получено" errors={errors} onRetry={ask} compact /> : null}

      {result && !pending ? (
        <div className="ex-result stack-12" aria-live="polite">
          <div className="ex-answer">{result.answer}</div>
          <AiDisclosure info={result} />
          {result.analysis_source === 'recomputed_mismatch' ? (
            <p className="small muted">Переданный анализ не совпал с пересчётом — использован пересчёт движка.</p>
          ) : null}
          <details className="ex-facts">
            <summary className="small">{factsSummary(result)}</summary>
            <dl className="ex-facts-list small">
              {result.grounded_facts.map((f) => (
                <div key={f.id}>
                  <dt>{f.label}</dt>
                  <dd>{factValue(f.value)}</dd>
                </div>
              ))}
            </dl>
          </details>
        </div>
      ) : null}
    </Modal>
  );
}

/** Подпись к списку фактов: что именно значит число. Модели передаются все факты расчёта, а каждое число её ответа
 *  сверяется с ними (иначе показывается резервный ответ); резервный ответ собирается правилами из тех же фактов. */
function factsSummary(r: AiExplainResponse): string {
  const n = r.grounded_facts.length;
  return r.mode === 'llm'
    ? `Ответ сверен с ${n} ${plural(n, 'фактом', 'фактами', 'фактами')} расчёта: чисел вне расчёта в нём нет`
    : `Ответ составлен правилами из ${n} ${plural(n, 'факта', 'фактов', 'фактов')} расчёта`;
}
