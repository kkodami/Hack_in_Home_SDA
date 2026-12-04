import { useEffect, useRef, useState } from 'react';
import { api, ApiFailure, unwrapScenario } from '../api/client';
import type { ApiErrorItem, Scenario } from '../api/types';
import { readTextFile } from '../lib/download';
import { ErrorList, Modal, Spinner } from './common';
import { IconFile } from './Icons';

export function ScenarioLoadModal({
  source,
  processId,
  hasSample,
  onClose,
  onLoaded,
}: {
  source: unknown;
  processId: string;
  hasSample: boolean;
  onClose: () => void;
  onLoaded: (s: Scenario) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<{ title: string; list: ApiErrorItem[] } | null>(null);
  const [sample, setSample] = useState<unknown>(undefined);

  useEffect(() => {
    if (!hasSample) {
      setSample(null);
      return;
    }
    const ctrl = new AbortController();
    api
      .sampleScenario(processId, ctrl.signal)
      .then((s) => setSample(unwrapScenario(s)))
      .catch(() => setSample(null));
    return () => ctrl.abort();
  }, [processId, hasSample]);

  const check = async (raw: unknown, label: string) => {
    setBusy('Проверяем сценарий');
    setErrors(null);
    try {
      await api.validateScenario(source, raw);
      onLoaded(raw as Scenario);
    } catch (e) {
      const list = e instanceof ApiFailure ? (e.errors.length ? e.errors : [{ code: e.kind, path: '', message: e.message }]) : [{ code: 'error', path: '', message: String(e) }];
      setErrors({ title: `Сценарий «${label}» не принят`, list });
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal title="Загрузить сценарий To-Be" onClose={onClose}>
      <p className="small muted">
        JSON по схеме <code>to_be.schema.json</code>: меняет только параметры существующих этапов и технологию, граф остаётся прежним. Перед применением сценарий
        проверяется на сервере.
      </p>
      <input
        ref={fileRef}
        type="file"
        accept=".json,application/json"
        className="sr-only"
        aria-label="Файл сценария"
        onChange={async (e) => {
          const f = e.target.files?.[0];
          e.target.value = '';
          if (!f) return;
          if (!/\.json$/i.test(f.name)) {
            setErrors({ title: 'Файл не принят', list: [{ code: 'file.type', path: '', message: 'Выберите файл с расширением .json.' }] });
            return;
          }
          let text: string;
          try {
            text = await readTextFile(f);
          } catch (err) {
            setErrors({ title: 'Файл не принят', list: [{ code: 'file.read', path: '', message: err instanceof Error ? err.message : 'Не удалось прочитать файл.' }] });
            return;
          }
          let raw: unknown;
          try {
            raw = JSON.parse(text);
          } catch (err) {
            setErrors({
              title: `Файл «${f.name}» не читается как JSON`,
              list: [{ code: 'json.parse', path: '', message: err instanceof Error ? err.message : 'Ошибка разбора', hint: 'Проверьте кавычки, запятые и кодировку UTF-8.' }],
            });
            return;
          }
          void check(raw, f.name);
        }}
      />
      <div className="row gap-8 wrap">
        <button type="button" className="btn btn-primary" onClick={() => fileRef.current?.click()} disabled={!!busy}>
          <IconFile />
          <span>Выбрать файл сценария</span>
        </button>
        {sample ? (
          <button type="button" className="btn" onClick={() => void check(sample, 'учебный сценарий')} disabled={!!busy}>
            Учебный сценарий для {processId}
          </button>
        ) : null}
        {busy ? <Spinner label={busy} /> : null}
      </div>
      {errors ? <ErrorList title={errors.title} errors={errors.list} compact /> : null}
    </Modal>
  );
}
