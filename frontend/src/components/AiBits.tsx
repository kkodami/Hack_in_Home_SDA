import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { AiModeInfo, AiStatusResponse } from '../api/types';
import { IconRules } from './Icons';

let statusPromise: Promise<AiStatusResponse | null> | null = null;

/** Статус слоя генеративной модели: запрашивается один раз за сессию страницы. */
export function useAiStatus(): AiStatusResponse | null | undefined {
  const [st, setSt] = useState<AiStatusResponse | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    statusPromise ??= api.aiStatus().catch(() => {
      statusPromise = null;
      return null;
    });
    void statusPromise.then((s) => {
      if (alive) setSt(s);
    });
    return () => {
      alive = false;
    };
  }, []);
  return st;
}

export function isLlm(info: Pick<AiModeInfo, 'mode'>): boolean {
  return info.mode === 'llm';
}

/** Бейдж режима: «ИИ: модель …» или «Резервный режим: правила». */
export function AiBadge({ info }: { info: AiModeInfo | null | undefined }) {
  if (info === undefined) return <span className="ai-badge is-pending">Режим ИИ: проверяем…</span>;
  if (info === null) return <span className="ai-badge is-fallback">Режим ИИ неизвестен</span>;
  const llm = isLlm(info);
  return (
    <span className={`ai-badge ${llm ? 'is-llm' : 'is-fallback'}`} title={info.fallback_reason ?? undefined}>
      {llm ? null : <IconRules size={13} />}
      <span>{llm ? `ИИ: модель ${info.model ?? 'не названа'}` : 'Резервный режим: правила'}</span>
    </span>
  );
}

/** Раскрытие: как получен результат и почему мог включиться резервный режим. */
export function AiDisclosure({ info }: { info: AiModeInfo }) {
  return (
    <div className="ai-disclosure small">
      {info.fallback_reason ? <p className="text-warn">{info.fallback_reason}</p> : null}
      <p className="muted">{info.disclosure}</p>
    </div>
  );
}

/** Сколько секунд идёт запрос — для честного индикатора ожидания. */
export function useElapsed(running: boolean): number {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    if (!running) return;
    setSec(0);
    const t0 = Date.now();
    const t = window.setInterval(() => setSec(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(t);
  }, [running]);
  return sec;
}
