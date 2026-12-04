import { useId, useRef, useState, type DragEvent } from 'react';
import type { ApiErrorItem, SampleInfo } from '../api/types';
import { readTextFile } from '../lib/download';
import { integer, plural } from '../lib/format';
import { ErrorList, Spinner } from './common';
import { IconAlert, IconArrowRight, IconFile, IconRules, IconTable, IconUpload } from './Icons';

export type StartError =
  | { kind: 'parse'; fileName: string; detail: string }
  | { kind: 'validation'; fileName: string; errors: ApiErrorItem[] }
  | { kind: 'file'; message: string }
  | { kind: 'network'; message: string };

interface Props {
  samples: SampleInfo[] | null;
  samplesFailed: boolean;
  backendDown: boolean;
  busy: string | null;
  error: StartError | null;
  disclosure: string;
  onText: (text: string, fileName: string) => void;
  onSample: (id: string) => void;
  onCsv: () => void;
  onRetry: () => void;
  onFileError: (message: string) => void;
}

export function StartScreen(p: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const inputId = useId();

  const take = async (file: File | undefined) => {
    if (!file) return;
    if (!/\.json$/i.test(file.name)) {
      p.onFileError(`Файл «${file.name}» не похож на JSON. Выберите файл с расширением .json или воспользуйтесь импортом CSV.`);
      return;
    }
    try {
      const text = await readTextFile(file);
      p.onText(text, file.name);
    } catch (e) {
      p.onFileError(e instanceof Error ? e.message : 'Не удалось прочитать файл.');
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    void take(e.dataTransfer.files?.[0]);
  };

  return (
    <main className="start" id="main">
      <div className="start-inner">
        <header className="start-head">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
            </span>
            <span className="brand-name">AI Process Architect</span>
          </div>
          <h1 className="start-title">Анализ бизнес-процесса: от As-Is к To-Be на том же графе</h1>
          <p className="start-lead">
            Загрузите JSON линейного процесса. Сервис проверит схему и связи, найдёт узкие места по раскрытым порогам, предложит технологии с учётом
            политики автоматизации и посчитает условный эффект по опубликованным формулам. Исходные данные не изменяются.
          </p>
        </header>

        {p.backendDown ? (
          <div className="errorbox" role="alert">
            <div className="errorbox-head">
              <IconAlert className="errorbox-icon" />
              <div className="errorbox-title">Сервер анализа недоступен</div>
              <div className="errorbox-actions">
                <button type="button" className="btn btn-sm" onClick={p.onRetry}>
                  Повторить
                </button>
              </div>
            </div>
            <div className="errorbox-body">
              Интерфейс не смог связаться с API <code>/api/v1</code>. Запустите бэкенд командой <code>uvicorn architect.api:app</code> и нажмите «Повторить».
            </div>
          </div>
        ) : null}

        <div className="start-grid">
          <section aria-labelledby={`${inputId}-h`} className="start-main">
            <h2 id={`${inputId}-h`} className="sr-only">
              Загрузка процесса
            </h2>
            <div
              className={`dropzone${drag ? ' is-drag' : ''}${p.busy ? ' is-busy' : ''}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDrag(true);
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={onDrop}
            >
              <div className="dropzone-icon" aria-hidden="true">
                <IconUpload size={22} />
              </div>
              <div className="dropzone-title">Перетащите JSON процесса сюда</div>
              <div className="dropzone-sub">Формат — process.schema.json, до 256 КБ. Файл читается в браузере и отправляется только на ваш сервер анализа.</div>
              <input
                ref={inputRef}
                id={inputId}
                type="file"
                accept=".json,application/json"
                className="sr-only"
                onChange={(e) => {
                  void take(e.target.files?.[0]);
                  e.target.value = '';
                }}
              />
              <div className="dropzone-actions">
                <button type="button" className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={!!p.busy}>
                  <IconFile />
                  <span>Выбрать файл</span>
                </button>
                <button type="button" className="btn" onClick={p.onCsv} disabled={!!p.busy}>
                  <IconTable />
                  <span>Импорт CSV</span>
                </button>
              </div>
              {p.busy ? (
                <div className="dropzone-busy">
                  <Spinner label={p.busy} />
                </div>
              ) : null}
            </div>

            {p.error ? <StartErrorView error={p.error} /> : null}
          </section>

          <aside className="start-side">
            <section className="card" aria-labelledby={`${inputId}-s`}>
              <div className="card-head">
                <h2 id={`${inputId}-s`} className="card-title">
                  Учебные примеры
                </h2>
              </div>
              {p.samples === null && !p.samplesFailed ? (
                <div className="card-pad">
                  <Spinner label="Загружаем список" />
                </div>
              ) : p.samplesFailed ? (
                <div className="card-pad muted">Список примеров недоступен.</div>
              ) : (
                <ul className="sample-list">
                  {(p.samples ?? []).map((s) => (
                    <li key={s.id}>
                      <button type="button" className="sample" onClick={() => p.onSample(s.id)} disabled={!!p.busy}>
                        <span className="sample-id">{s.id}</span>
                        <span className="sample-name">{s.name}</span>
                        <span className="sample-meta">
                          {integer(s.steps_count)} {plural(s.steps_count, 'этап', 'этапа', 'этапов')}
                        </span>
                        <IconArrowRight className="sample-go" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="card card-pad engine-note">
              <div className="engine-note-head">
                <IconRules />
                <span>Движок: правила, без LLM</span>
              </div>
              <p>{p.disclosure}</p>
            </section>
          </aside>
        </div>
      </div>
    </main>
  );
}

function StartErrorView({ error }: { error: StartError }) {
  if (error.kind === 'parse') {
    return (
      <div className="errorbox" role="alert">
        <div className="errorbox-head">
          <IconAlert className="errorbox-icon" />
          <div className="errorbox-title">Файл «{error.fileName}» не читается как JSON</div>
        </div>
        <div className="errorbox-body">
          <p>Проверьте, что файл сохранён в UTF-8 и содержит один JSON-объект: без комментариев, лишних запятых и обрезанного конца.</p>
          <p className="muted">Сообщение разборщика: {error.detail}</p>
        </div>
      </div>
    );
  }
  if (error.kind === 'validation') {
    return <ErrorList title={`Процесс «${error.fileName}» не прошёл проверку`} errors={error.errors} />;
  }
  return (
    <div className="errorbox" role="alert">
      <div className="errorbox-head">
        <IconAlert className="errorbox-icon" />
        <div className="errorbox-title">{error.kind === 'network' ? 'Нет связи с сервером' : 'Файл не принят'}</div>
      </div>
      <div className="errorbox-body">{error.message}</div>
    </div>
  );
}
