import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { ApiErrorItem, ApiWarning } from '../api/types';
import { copyText } from '../lib/download';
import { IconAlert, IconCheck, IconClose, IconCopy, IconInfo } from './Icons';

export function CopyButton({ text, label = 'Скопировать', className = 'btn btn-ghost btn-sm' }: { text: string; label?: string; className?: string }) {
  const [done, setDone] = useState<'idle' | 'ok' | 'fail'>('idle');
  useEffect(() => {
    if (done === 'idle') return;
    const t = window.setTimeout(() => setDone('idle'), 1800);
    return () => window.clearTimeout(t);
  }, [done]);
  return (
    <button type="button" className={className} onClick={async () => setDone((await copyText(text)) ? 'ok' : 'fail')}>
      {done === 'ok' ? <IconCheck /> : <IconCopy />}
      <span>{done === 'ok' ? 'Скопировано' : done === 'fail' ? 'Не удалось' : label}</span>
    </button>
  );
}

export function errorsAsText(errors: ApiErrorItem[]): string {
  return errors
    .map((e) => [e.path ? `${e.path}: ` : '', e.message, e.hint ? `\n  Подсказка: ${e.hint}` : '', e.code ? `\n  Код: ${e.code}` : ''].join(''))
    .join('\n');
}

export function ErrorList({ title, errors, onRetry, compact }: { title: string; errors: ApiErrorItem[]; onRetry?: () => void; compact?: boolean }) {
  return (
    <div className={`errorbox${compact ? ' errorbox-compact' : ''}`} role="alert">
      <div className="errorbox-head">
        <IconAlert className="errorbox-icon" />
        <div className="errorbox-title">
          {title}
          {errors.length > 1 ? <span className="errorbox-count">{errors.length}</span> : null}
        </div>
        <div className="errorbox-actions">
          {onRetry ? (
            <button type="button" className="btn btn-sm" onClick={onRetry}>
              Повторить
            </button>
          ) : null}
          {errors.length ? <CopyButton text={errorsAsText(errors)} /> : null}
        </div>
      </div>
      {errors.length ? (
        <ol className="errorbox-list">
          {errors.map((e, i) => (
            <li key={`${e.path}-${e.code}-${i}`}>
              {e.path ? <code className="errorbox-path">{e.path}</code> : null}
              <div className="errorbox-msg">{e.message}</div>
              {e.hint ? <div className="errorbox-hint">{e.hint}</div> : null}
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

export function Warnings({ items, title = 'Предупреждения' }: { items: ApiWarning[]; title?: string }) {
  if (!items.length) return null;
  return (
    <div className="notice notice-warn">
      <IconInfo className="notice-icon" />
      <div>
        <div className="notice-title">{title}</div>
        <ul className="notice-list">
          {items.map((w, i) => (
            <li key={`${w.code}-${w.path}-${i}`}>
              {w.message}
              {w.path ? <span className="muted"> · {w.path}</span> : null}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** Ненавязчивый свёрнутый список предупреждений сервера. */
export function WarnSummary({ items }: { items: ApiWarning[] }) {
  if (!items.length) return null;
  return (
    <details className="warnsum">
      <summary>
        <IconInfo size={15} />
        <span>
          {items.length === 1 ? 'Предупреждение сервера' : `Предупреждения сервера: ${items.length}`}
          <span className="muted"> — {items.length === 1 ? 'не мешает' : 'не мешают'} расчёту</span>
        </span>
      </summary>
      <ul>
        {items.map((w, i) => (
          <li key={`${w.code}-${w.path}-${i}`}>
            {w.message}
            {w.path ? <code className="warnsum-path">{w.path}</code> : null}
          </li>
        ))}
      </ul>
    </details>
  );
}

export function Modal({
  title,
  onClose,
  children,
  footer,
  wide,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const el = ref.current;
    const first = el?.querySelector<HTMLElement>('input, textarea, select, button:not(.modal-close)');
    (first ?? el)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onClose();
      }
      if (e.key === 'Tab' && el) {
        const f = Array.from(el.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')).filter(
          (x) => !x.hasAttribute('disabled'),
        );
        if (!f.length) return;
        const a = f[0];
        const b = f[f.length - 1];
        if (e.shiftKey && document.activeElement === a) {
          e.preventDefault();
          b.focus();
        } else if (!e.shiftKey && document.activeElement === b) {
          e.preventDefault();
          a.focus();
        }
      }
    };
    document.addEventListener('keydown', onKey);
    document.body.classList.add('no-scroll');
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.classList.remove('no-scroll');
      prev?.focus?.();
    };
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${wide ? ' modal-wide' : ''}`} role="dialog" aria-modal="true" aria-labelledby={id} ref={ref} tabIndex={-1}>
        <div className="modal-head">
          <h2 id={id}>{title}</h2>
          <button type="button" className="icon-btn modal-close" aria-label="Закрыть" onClick={onClose}>
            <IconClose />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer ? <div className="modal-foot">{footer}</div> : null}
      </div>
    </div>
  );
}

/** Декоративный слой для градиентной плашки: мягкие медленные пятна света. */
export function HeroFx() {
  return (
    <span className="hero-fx" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spinner-wrap" role="status">
      <span className="spinner" aria-hidden="true" />
      {label ? <span>{label}</span> : <span className="sr-only">Загрузка</span>}
    </span>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
  htmlFor,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
  htmlFor: string;
}) {
  return (
    <div className={`field${error ? ' field-invalid' : ''}`}>
      <label className="field-label" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {error ? (
        <div className="field-error" id={`${htmlFor}-err`}>
          {error}
        </div>
      ) : hint ? (
        <div className="field-hint">{hint}</div>
      ) : null}
    </div>
  );
}

export function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
  name,
}: {
  value: T;
  options: { value: T; label: string; disabled?: boolean }[];
  onChange: (v: T) => void;
  label: string;
  name: string;
}) {
  return (
    <div className="seg" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <label key={o.value} className={`seg-item${value === o.value ? ' is-on' : ''}${o.disabled ? ' is-disabled' : ''}`}>
          <input type="radio" name={name} value={o.value} checked={value === o.value} disabled={o.disabled} onChange={() => onChange(o.value)} />
          <span>{o.label}</span>
        </label>
      ))}
    </div>
  );
}
