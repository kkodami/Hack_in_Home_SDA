import { useEffect, useId, useRef, useState } from 'react';
import { api, failureList, isAbort } from '../api/client';
import type { MetaView } from '../api/normalize';
import type { AiDraftResponse, ApiErrorItem, Process } from '../api/types';
import { downloadJson, safeFileName } from '../lib/download';
import { integer, minutes, money, rate } from '../lib/format';
import { AiBadge, AiDisclosure, useAiStatus, useElapsed } from './AiBits';
import { ErrorList, Spinner, Warnings } from './common';
import { IconArrowRight, IconCheck, IconDownload, IconInfo } from './Icons';

const MAX_TEXT = 8000;

const EXAMPLE = `Процесс: Обработка корпоративной заявки
1000 заявок в месяц, ставка 1200 ₽/час.
1. Регистрация заявки — оператор, 8 мин работа, 12 мин ожидание, ошибки 3%
2. Проверка комплекта документов — специалист, 18 мин обработка, 40 мин ожидание, ошибки 8%
3. Сверка реквизитов по правилам — специалист, 12 мин работа, 8 мин ожидания, ошибки 2%
4. Экспертная оценка рисков — риск-менеджер, 15 мин работа, 1 ч ожидание
5. Согласование решения — руководитель, 10 мин работа, 2 часа в очереди
6. Уведомление заявителя — оператор, 5 мин работа, 5 мин ожидание`;

interface Props {
  meta: MetaView;
  disabled: boolean;
  onOpen: (draft: Process) => void;
}

function assumedText(x: unknown): string | null {
  if (x === null || x === undefined) return null;
  return typeof x === 'string' ? x : JSON.stringify(x);
}

export function TextToProcess({ meta, disabled, onOpen }: Props) {
  const uid = useId();
  const status = useAiStatus();
  const [text, setText] = useState('');
  const [result, setResult] = useState<AiDraftResponse | null>(null);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [pending, setPending] = useState(false);
  const sec = useElapsed(pending);
  const ctrl = useRef<AbortController | null>(null);
  const resRef = useRef<HTMLDivElement>(null);
  useEffect(() => () => ctrl.current?.abort(), []);

  const submit = () => {
    if (!text.trim()) {
      setErrors([{ code: 'ai.empty_text', path: '', message: 'Опишите процесс: по строке на этап — название, исполнитель, минуты работы и ожидания.' }]);
      return;
    }
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setPending(true);
    setErrors(null);
    setResult(null);
    api
      .aiTextToProcess(text, c.signal)
      .then((r) => {
        setResult(r);
        window.setTimeout(() => resRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50);
      })
      .catch((e: unknown) => {
        if (!isAbort(e)) setErrors(failureList(e));
      })
      .finally(() => {
        if (ctrl.current === c) setPending(false);
      });
  };

  const cancel = () => {
    ctrl.current?.abort();
    setPending(false);
  };

  const draft = result?.draft ?? null;
  const ok = !!result?.validation.ok && !!draft;

  return (
    <section className="card t2p" aria-labelledby={`${uid}-h`}>
      <div className="card-head">
        <h2 id={`${uid}-h`} className="card-title">
          Описать процесс текстом
        </h2>
        <AiBadge info={status} />
      </div>
      <div className="card-pad stack-12">
        <p className="small muted">
          Опишите этапы обычными словами — получите черновик процесса. Это только черновик: числа берутся из вашего текста, недостающее не подставляется, а анализ
          и расчёт по-прежнему делает движок правил.
        </p>
        <div className="field">
          <label className="field-label" htmlFor={`${uid}-t`}>
            Текст процесса
          </label>
          <textarea
            id={`${uid}-t`}
            className="input t2p-text"
            rows={7}
            maxLength={MAX_TEXT}
            value={text}
            placeholder="Регистрация заявки — оператор, 8 мин работа, 12 мин ожидание…"
            onChange={(e) => setText(e.target.value)}
            aria-describedby={`${uid}-c`}
          />
          <div className="field-hint t2p-count" id={`${uid}-c`}>
            {integer(text.length)} из {integer(MAX_TEXT)} символов
          </div>
        </div>
        <div className="row gap-8 wrap t2p-actions">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={pending || disabled}>
            <span>Собрать черновик</span>
          </button>
          <button type="button" className="btn" onClick={() => setText(EXAMPLE)} disabled={pending}>
            Вставить пример
          </button>
          {pending ? (
            <button type="button" className="btn btn-ghost" onClick={cancel}>
              Отменить
            </button>
          ) : null}
        </div>
        {pending ? (
          <div className="t2p-wait" role="status">
            <Spinner label={`Собираем черновик… ${sec} с`} />
            <span className="small muted">Обращение к модели может занять до 30 секунд; если она не ответит, включится резервный разбор правилами.</span>
          </div>
        ) : null}
        {errors ? <ErrorList title="Черновик не собран" errors={errors} compact /> : null}
      </div>

      {result ? (
        <div ref={resRef} className="t2p-result card-pad stack-12" aria-live="polite">
          <div className="row gap-8 wrap">
            <h3 className="section-title">Черновик</h3>
            <AiBadge info={result} />
            <span className={`tag ${ok ? 'tag-ok' : 'tag-bad'}`}>{ok ? 'проверка пройдена' : 'не прошёл проверку'}</span>
          </div>
          <AiDisclosure info={result} />

          {draft ? (
            <>
              <div className="small">
                <b>{draft.name}</b>
                <span className="muted">
                  {' '}
                  · <code>{draft.process_id}</code> · объём {draft.monthly_volume ? `${integer(draft.monthly_volume)} экз./мес` : 'не указан'} · ставка{' '}
                  {draft.hourly_cost_rub !== undefined && draft.hourly_cost_rub !== null ? `${money(draft.hourly_cost_rub)} ₽/ч` : 'не указана'}
                </span>
              </div>
              <ol className="t2p-steps">
                {(draft.steps ?? []).map((s, i) => (
                  <li key={`${s.step_id}-${i}`}>
                    <div className="t2p-step-name">
                      {i + 1}. {s.name}
                    </div>
                    <div className="small muted">
                      {s.role} · {meta.actionTypes[s.action_type] ?? s.action_type} · {minutes(s.processing_min)} мин работы, {minutes(s.waiting_min)} мин ожидания
                      {s.error_rate !== undefined && s.error_rate !== null ? ` · ошибки ${rate(s.error_rate)}` : ''} ·{' '}
                      {meta.policies[s.automation_policy] ?? s.automation_policy}
                    </div>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className="muted small">Этапы в тексте не распознаны.</p>
          )}

          {result.unresolved.length ? (
            <div className="notice notice-warn">
              <IconInfo className="notice-icon" />
              <div>
                <div className="notice-title">Вопросы к тексту: {result.unresolved.length}</div>
                <ul className="notice-list">
                  {result.unresolved.map((u, i) => {
                    const a = assumedText(u.assumed);
                    return (
                      <li key={`${u.path}-${i}`}>
                        {u.question}
                        <span className="muted">
                          {' '}
                          · <code>{u.path}</code>
                          {a ? ` · принято: ${a}` : ''}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </div>
          ) : null}

          {result.notes.length ? (
            <ul className="t2p-notes small muted">
              {result.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          ) : null}

          {result.validation.errors.length ? <ErrorList title="Валидация черновика" errors={result.validation.errors} compact /> : null}
          {ok ? (
            <p className="small text-good row gap-8">
              <IconCheck size={14} /> <span>Черновик прошёл штатную проверку схемы и связей.</span>
            </p>
          ) : null}
          <Warnings items={result.validation.warnings} title="Предупреждения проверки" />

          <div className="row gap-8 wrap t2p-actions">
            <button type="button" className="btn btn-primary" disabled={!ok || disabled} onClick={() => draft && onOpen(draft)} aria-describedby={ok ? undefined : `${uid}-why`}>
              <span>Открыть черновик в анализе</span>
              <IconArrowRight />
            </button>
            {draft ? (
              <button type="button" className="btn" onClick={() => downloadJson(draft, safeFileName(`${draft.process_id || 'draft'}_draft`, 'json'))}>
                <IconDownload />
                <span>Скачать JSON</span>
              </button>
            ) : null}
          </div>
          {!ok ? (
            <p id={`${uid}-why`} className="small muted">
              Открыть в анализе можно только черновик, прошедший проверку: дополните текст ответами на вопросы выше и соберите черновик заново.
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
