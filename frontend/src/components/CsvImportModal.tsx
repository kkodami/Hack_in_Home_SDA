import { useRef, useState } from 'react';
import { api, ApiFailure } from '../api/client';
import type { ApiErrorItem, ValidateProcessResponse } from '../api/types';
import { readTextFile } from '../lib/download';
import { parseNum } from '../lib/format';
import { ErrorList, Field, Modal, Spinner } from './common';
import { IconFile } from './Icons';

const HEADER = 'step_id,name,role,action_type,processing_min,waiting_min,error_rate,automation_policy,description';
const EXAMPLE = `${HEADER}
s1,Регистрация заявки,Оператор,data_entry,8,12,0.03,allow,Ввод из стандартной формы
s2,Проверка документов,Специалист,document_analysis,18,40,0.08,human_review,Итог подтверждает сотрудник
s3,Уведомление клиента,Оператор,notification,5,5,0.01,allow,Стандартное уведомление`;

export function CsvImportModal({ onClose, onImported }: { onClose: () => void; onImported: (r: ValidateProcessResponse) => void }) {
  const [pid, setPid] = useState('CSV001');
  const [name, setName] = useState('Процесс из CSV');
  const [volume, setVolume] = useState('1000');
  const [rate, setRate] = useState('1200');
  const [csv, setCsv] = useState('');
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<ApiErrorItem[] | null>(null);
  const [local, setLocal] = useState<Record<string, string>>({});
  const fileRef = useRef<HTMLInputElement>(null);

  const submit = async () => {
    const le: Record<string, string> = {};
    const v = parseNum(volume);
    const r = parseNum(rate);
    if (!pid.trim()) le.pid = 'Укажите идентификатор процесса.';
    if (!name.trim()) le.name = 'Укажите название процесса.';
    if (v === null || !Number.isInteger(v) || v < 1) le.volume = 'Целое число не меньше 1.';
    if (r === null || r < 0) le.rate = 'Число не меньше 0.';
    if (!csv.trim()) le.csv = 'Вставьте строки CSV или выберите файл.';
    setLocal(le);
    if (Object.keys(le).length) return;
    setBusy(true);
    setErrors(null);
    try {
      const res = await api.importCsv({ csv, process: { process_id: pid.trim(), name: name.trim(), monthly_volume: v as number, hourly_cost_rub: r as number } });
      onImported(res);
    } catch (e) {
      setErrors(e instanceof ApiFailure ? (e.errors.length ? e.errors : [{ code: e.kind, path: '', message: e.message }]) : [{ code: 'error', path: '', message: String(e) }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Импорт процесса из CSV"
      onClose={onClose}
      wide
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy}>
            {busy ? <Spinner label="Импортируем" /> : 'Импортировать и проверить'}
          </button>
        </>
      }
    >
      <p className="muted small">
        Одна строка — один этап, порядок строк задаёт последовательность. Разделитель «,» или «;», десятичная запятая допустима. Результат проходит ту же
        проверку, что и JSON.
      </p>
      <div className="form-grid form-grid-4">
        <Field label="ID процесса" htmlFor="csv-pid" error={local.pid}>
          <input id="csv-pid" className="input" value={pid} maxLength={200} onChange={(e) => setPid(e.target.value)} />
        </Field>
        <Field label="Название" htmlFor="csv-name" error={local.name}>
          <input id="csv-name" className="input" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Объём, экз./мес" htmlFor="csv-vol" error={local.volume}>
          <input id="csv-vol" className="input num" inputMode="numeric" value={volume} onChange={(e) => setVolume(e.target.value)} />
        </Field>
        <Field label="Ставка, ₽/час" htmlFor="csv-rate" error={local.rate}>
          <input id="csv-rate" className="input num" inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />
        </Field>
      </div>
      <Field
        label="Строки CSV"
        htmlFor="csv-text"
        error={local.csv}
        hint={
          <>
            Колонки: <code>{HEADER}</code>
          </>
        }
      >
        <textarea id="csv-text" className="input mono" rows={8} value={csv} spellCheck={false} onChange={(e) => setCsv(e.target.value)} placeholder={EXAMPLE} />
      </Field>
      <div className="row gap-8 wrap">
        <input
          ref={fileRef}
          type="file"
          accept=".csv,text/csv"
          className="sr-only"
          aria-label="Файл CSV"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = '';
            if (!f) return;
            if (!/\.csv$/i.test(f.name)) {
              setLocal({ csv: 'Выберите файл с расширением .csv.' });
              return;
            }
            try {
              setCsv(await readTextFile(f));
              setLocal({});
            } catch (err) {
              setLocal({ csv: err instanceof Error ? err.message : 'Не удалось прочитать файл.' });
            }
          }}
        />
        <button type="button" className="btn btn-sm" onClick={() => fileRef.current?.click()}>
          <IconFile />
          <span>Загрузить .csv</span>
        </button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCsv(EXAMPLE)}>
          Вставить пример
        </button>
      </div>
      {errors ? <ErrorList title="CSV не прошёл проверку" errors={errors} compact /> : null}
    </Modal>
  );
}
