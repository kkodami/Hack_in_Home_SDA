import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiFailure, unwrapProcess } from './api/client';
import { normalizeMeta, type MetaView } from './api/normalize';
import type { Process, SampleInfo, ValidateProcessResponse } from './api/types';
import { CsvImportModal } from './components/CsvImportModal';
import { StartScreen, type StartError } from './components/StartScreen';
import { LEAVE_CONFIRM, Workspace } from './components/Workspace';
import { deepFreeze } from './lib/freeze';

interface Loaded {
  /** Исходный JSON процесса как есть — глубоко заморожен. */
  source: unknown;
  process: Process;
  validation: ValidateProcessResponse;
  key: number;
  /** Для учебного примера на сервере есть сценарий To-Be. */
  sampleScenario: boolean;
}

export function App() {
  const [meta, setMeta] = useState<MetaView>(() => normalizeMeta(null));
  const [samples, setSamples] = useState<SampleInfo[] | null>(null);
  const [samplesFailed, setSamplesFailed] = useState(false);
  const [backendDown, setBackendDown] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<StartError | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [csvOpen, setCsvOpen] = useState(false);
  const [boot, setBoot] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setBackendDown(false);
    setSamples(null);
    setSamplesFailed(false);
    api
      .meta(ctrl.signal)
      .then((m) => setMeta(normalizeMeta(m)))
      .catch((e: unknown) => {
        if (e instanceof ApiFailure && e.kind === 'network') setBackendDown(true);
      });
    api
      .samples(ctrl.signal)
      .then(setSamples)
      .catch((e: unknown) => {
        if (e instanceof ApiFailure && e.kind === 'aborted') return;
        setSamplesFailed(true);
        if (e instanceof ApiFailure && e.kind === 'network') setBackendDown(true);
      });
    return () => ctrl.abort();
  }, [boot]);

  const accept = useCallback((raw: unknown, r: ValidateProcessResponse, sampleScenario = false) => {
    setError(null);
    setLoaded({ source: deepFreeze(raw), process: deepFreeze(r.process), validation: deepFreeze(r), key: Date.now(), sampleScenario });
    window.scrollTo(0, 0);
  }, []);

  const loadRaw = useCallback(
    async (raw: unknown, label: string, sampleScenario = false) => {
      setBusy('Проверяем схему и связи');
      setError(null);
      try {
        const r = await api.validateProcess(raw);
        accept(raw, r, sampleScenario);
      } catch (e) {
        if (e instanceof ApiFailure) {
          if (e.kind === 'network') {
            setBackendDown(true);
            setError({ kind: 'network', message: e.message });
          } else setError({ kind: 'validation', fileName: label, errors: e.errors.length ? e.errors : [{ code: e.kind, path: '', message: e.message }] });
        } else setError({ kind: 'file', message: String(e) });
      } finally {
        setBusy(null);
      }
    },
    [accept],
  );

  const onText = useCallback(
    (text: string, fileName: string) => {
      let raw: unknown;
      try {
        raw = JSON.parse(text.replace(/^﻿/, ''));
      } catch (e) {
        setError({ kind: 'parse', fileName, detail: e instanceof Error ? e.message : 'неизвестная ошибка' });
        return;
      }
      void loadRaw(raw, fileName);
    },
    [loadRaw],
  );

  const onSample = useCallback(
    async (id: string) => {
      setBusy('Загружаем пример');
      setError(null);
      try {
        const raw = unwrapProcess(await api.sample(id));
        await loadRaw(raw, `${id}.json`, !!samples?.find((x) => x.id === id)?.has_scenario);
      } catch (e) {
        setBusy(null);
        if (e instanceof ApiFailure && e.kind === 'network') setBackendDown(true);
        setError({ kind: 'network', message: e instanceof Error ? e.message : 'Не удалось загрузить пример.' });
      }
    },
    [loadRaw, samples],
  );

  /* ---------- Кнопка «Назад» браузера возвращает на стартовый экран, а не уводит со страницы ---------- */
  const dirtyRef = useRef(false);
  const onDirty = useCallback((d: boolean) => {
    dirtyRef.current = d;
  }, []);
  const closeProcess = useCallback(() => {
    dirtyRef.current = false;
    setLoaded(null);
    setBoot((b) => b + 1);
  }, []);
  const loadedKey = loaded?.key ?? null;
  useEffect(() => {
    if (loadedKey === null) return;
    const mark = { apaWorkspace: loadedKey };
    try {
      window.history.pushState(mark, '');
    } catch {
      return;
    }
    const onPop = () => {
      if (dirtyRef.current && !window.confirm(LEAVE_CONFIRM)) {
        /* Пользователь остался: возвращаем запись истории рабочего экрана. */
        window.history.pushState(mark, '');
        return;
      }
      closeProcess();
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [loadedKey, closeProcess]);

  if (loaded) {
    return (
      <Workspace
        key={loaded.key}
        source={loaded.source}
        process={loaded.process}
        validation={loaded.validation}
        meta={meta}
        sampleScenario={loaded.sampleScenario}
        onDirty={onDirty}
        onExit={() => {
          /* Подтверждение уже получено в рабочем экране. Уходим через историю, чтобы «Вперёд/Назад» остались согласованными. */
          dirtyRef.current = false;
          const st = window.history.state as { apaWorkspace?: number } | null;
          if (st && st.apaWorkspace === loaded.key) window.history.back();
          else closeProcess();
        }}
      />
    );
  }

  return (
    <>
      <StartScreen
        samples={samples}
        samplesFailed={samplesFailed}
        backendDown={backendDown}
        busy={busy}
        error={error}
        disclosure={meta.engine.disclosure}
        meta={meta}
        onDraft={(d) => void loadRaw(d, 'черновик из текста')}
        onText={onText}
        onSample={(id) => void onSample(id)}
        onCsv={() => setCsvOpen(true)}
        onRetry={() => setBoot((b) => b + 1)}
        onFileError={(message) => setError({ kind: 'file', message })}
      />
      {csvOpen ? (
        <CsvImportModal
          onClose={() => setCsvOpen(false)}
          onImported={(r) => {
            setCsvOpen(false);
            accept(r.process, r);
          }}
        />
      ) : null}
    </>
  );
}
