import { useCallback, useEffect, useId, useRef, useState, type DragEvent } from 'react';
import type { MetaView } from '../api/normalize';
import type { ApiErrorItem, Process, SampleInfo } from '../api/types';
import { readTextFile } from '../lib/download';
import { integer, plural } from '../lib/format';
import { ErrorList, HeroFx, Spinner } from './common';
import { IconAlert, IconArrowRight, IconCheck, IconChevronDown, IconFile, IconRules, IconTable, IconUpload } from './Icons';
import { SelfCheckModal } from './SelfCheckModal';
import { TextToProcess } from './TextToProcess';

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
  meta: MetaView;
  onDraft: (draft: Process) => void;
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
  const firstSample = p.samples?.[0];
  const [selfOpen, setSelfOpen] = useState(false);
  const closeSelf = useCallback(() => setSelfOpen(false), []);
  const errRef = useRef<HTMLDivElement>(null);

  /* Ошибка появляется ниже зоны загрузки и может оказаться за краем экрана: показываем её и переводим на неё фокус. */
  useEffect(() => {
    const el = errRef.current;
    if (!p.error || !el) return;
    el.scrollIntoView({ block: 'center', behavior: 'auto' });
    el.focus({ preventScroll: true });
  }, [p.error]);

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
        <header className="start-head hero-surface">
          <HeroFx />
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
            </span>
            <span className="brand-name">AI Process Architect</span>
          </div>
          <h1 className="start-title">Найдите узкие места процесса и оцените эффект изменений</h1>
          <p className="start-lead">
            Загрузите описание линейного процесса — сервис по раскрытым правилам покажет, какие этапы стоит автоматизировать, а какие оставить, и посчитает
            To-Be на том же графе.
          </p>
          {firstSample ? (
            <div className="start-cta">
              <button type="button" className="btn" onClick={() => p.onSample(firstSample.id)} disabled={!!p.busy}>
                <span>Открыть пример {firstSample.id}</span>
                <IconArrowRight />
              </button>
              <span className="muted small">или загрузите свой файл ниже</span>
            </div>
          ) : null}
          <StartVisual />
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
              <div className="dropzone-title">
                <span className="dz-desk">Перетащите JSON процесса сюда</span>
                <span className="dz-mob">Загрузите JSON процесса</span>
              </div>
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

            {p.error ? (
              <div ref={errRef} className="start-error" tabIndex={-1}>
                <StartErrorView error={p.error} />
              </div>
            ) : null}

            <TextToProcess meta={p.meta} disabled={!!p.busy} onOpen={p.onDraft} />

            <ol className="howto" aria-label="Как это работает">
              <li>
                <b>Проверка</b>
                <span>Схема JSON и связи этапов; ошибки — с путём и подсказкой.</span>
              </li>
              <li>
                <b>Анализ</b>
                <span>Сигналы по порогам, вердикт и технология для каждого этапа с учётом политики.</span>
              </li>
              <li>
                <b>To-Be</b>
                <span>Ваши допущения по этапам, расчёт по формулам, сравнение вариантов и отчёт.</span>
              </li>
            </ol>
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
            <section className="card card-pad selfcheck-card" aria-labelledby={`${inputId}-sc`}>
              <h2 id={`${inputId}-sc`} className="card-title">
                <IconCheck />
                Самопроверка движка
              </h2>
              <p className="small muted">Живой прогон публичных тестов организаторов P01–P16 на этом сервере: ожидалось и получено по каждой проверке.</p>
              <button type="button" className="btn" onClick={() => setSelfOpen(true)}>
                Запустить самопроверку
              </button>
            </section>
            <details className="card card-pad engine-note">
              <summary className="engine-note-head">
                <IconRules />
                <span>Движок: правила, без LLM</span>
                <IconChevronDown className="engine-chev" />
              </summary>
              <p>{p.disclosure}</p>
            </details>
          </aside>
        </div>
      </div>
      {selfOpen ? <SelfCheckModal onClose={closeSelf} /> : null}
    </main>
  );
}

/** Декоративная мини-схема в шапке: две строки этапов с полосами времени, без данных. */
const SV_ROWS: { id: 'asis' | 'tobe'; label: string; widths: number[] }[] = [
  { id: 'asis', label: 'As-Is', widths: [72, 92, 58, 84] },
  { id: 'tobe', label: 'To-Be', widths: [38, 52, 58, 30] },
];

function StartVisual() {
  return (
    <div className="start-visual" aria-hidden="true">
      {SV_ROWS.map((r) => (
        <div key={r.id} className={`sv-row sv-${r.id}`}>
          <span className="sv-tag">{r.label}</span>
          <div className="sv-nodes">
            {r.widths.map((w, i) => (
              <span key={i} className="sv-node">
                <span className="sv-line" />
                <span className="sv-bar">
                  <i style={{ width: `${w}%`, animationDelay: `${0.3 + i * 0.12 + (r.id === 'tobe' ? 0.5 : 0)}s` }} />
                </span>
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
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
