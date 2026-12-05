import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { api, ApiFailure, isAbort } from '../api/client';
import type { MetaView } from '../api/normalize';
import type { AnalyzeResponse, ApiErrorItem, ApiWarning, Process, Scenario, Settings, ValidateProcessResponse } from '../api/types';
import { useCalculate } from '../hooks/useCalculate';
import { MOBILE_QUERY, useMediaQuery } from '../hooks/useMediaQuery';
import { downloadJson, downloadText, safeFileName } from '../lib/download';
import { dict } from '../lib/dict';
import { buildReportMarkdown, noChangeKind } from '../lib/reportMd';
import { integer, money, plural } from '../lib/format';
import {
  draftFromScenario,
  editorField,
  emptyDraft,
  parseOverridePath,
  serialize,
  stepDraftFromOverride,
  type ScenarioDraft,
  type StepDraft,
} from '../lib/scenario';
import { AnalysisView } from './AnalysisView';
import { CalcView } from './CalcView';
import { EconomicsView } from './EconomicsView';
import { ExplainModal } from './ExplainModal';
import { RestructureView } from './RestructureView';
import { SelfCheckModal } from './SelfCheckModal';
import { ErrorList, HeroFx, Spinner, WarnSummary } from './common';
import { IconAlert, IconApply, IconArrowLeft, IconCheck, IconChevron, IconDownload, IconInfo, IconPrint, IconReset, IconRules, IconUpload } from './Icons';
import { KpiStrip } from './KpiStrip';
import { MobileChain } from './MobileChain';
import { PrintReport } from './PrintReport';
import { ProcessGraph } from './ProcessGraph';
import { ScenarioLoadModal } from './ScenarioLoadModal';
import { SourceView } from './SourceView';
import { StepPanel } from './StepPanel';
import type { Scale, StepView } from './stepModel';
import { MAX_VARIANTS, VariantsView, type Variant } from './VariantsView';

const NO_ERRORS: ApiErrorItem[] = [];

type Tab = 'scheme' | 'analysis' | 'calc' | 'economics' | 'restructure' | 'variants' | 'source';
const TABS: { id: Tab; label: string; short?: string }[] = [
  { id: 'scheme', label: 'Схема' },
  { id: 'analysis', label: 'Анализ' },
  { id: 'calc', label: 'Расчёт' },
  { id: 'economics', label: 'Экономика' },
  { id: 'restructure', label: 'Перестройка' },
  { id: 'variants', label: 'Варианты' },
  { id: 'source', label: 'Исходные данные', short: 'Данные' },
];

interface Props {
  source: unknown;
  process: Process;
  validation: ValidateProcessResponse;
  meta: MetaView;
  sampleScenario: boolean;
  onExit: () => void;
  /** Сообщает приложению, есть ли несохранённая работа (изменённый сценарий или варианты). */
  onDirty?: (dirty: boolean) => void;
}

export const LEAVE_CONFIRM = 'Сценарий To-Be изменён, а сохранённые варианты хранятся только на этой странице. Закрыть процесс и потерять изменения?';

export function Workspace({ source, process, validation, meta, sampleScenario, onExit, onDirty }: Props) {
  const mobile = useMediaQuery(MOBILE_QUERY);
  const [tab, setTab] = useState<Tab>('scheme');
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<ScenarioDraft>(() => emptyDraft(process));
  const [settings, setSettings] = useState<Settings | undefined>(undefined);
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);
  const [anaErr, setAnaErr] = useState<ApiErrorItem[] | null>(null);
  const [anaPending, setAnaPending] = useState(true);
  const [anaNonce, setAnaNonce] = useState(0);
  const [calcNonce, setCalcNonce] = useState(0);
  const [variants, setVariants] = useState<Variant[]>([]);
  const [activeVariant, setActiveVariant] = useState<number | null>(null);
  const [loadOpen, setLoadOpen] = useState(false);
  const [engineOpen, setEngineOpen] = useState(false);
  const [explainOpen, setExplainOpen] = useState(false);
  const [selfOpen, setSelfOpen] = useState(false);
  const closeExplain = useCallback(() => setExplainOpen(false), []);
  const closeSelf = useCallback(() => setSelfOpen(false), []);
  const tabsRef = useRef<HTMLDivElement>(null);
  const [tabEdge, setTabEdge] = useState({ left: false, right: false });
  const [toast, setToast] = useState<{ text: string; tone: 'ok' | 'warn' } | null>(null);
  const variantSeq = useRef(1);

  /* ---------- Анализ ---------- */
  useEffect(() => {
    const ctrl = new AbortController();
    setAnaPending(true);
    api
      .analyze(source, settings, ctrl.signal)
      .then((r) => {
        setAnalysis(r);
        setAnaErr(null);
      })
      .catch((e: unknown) => {
        if (isAbort(e)) return;
        setAnaErr(e instanceof ApiFailure ? (e.errors.length ? e.errors : [{ code: e.kind, path: '', message: e.message }]) : [{ code: 'error', path: '', message: String(e) }]);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setAnaPending(false);
      });
    return () => ctrl.abort();
  }, [source, settings, anaNonce]);

  /* ---------- Сценарий и расчёт ---------- */
  const ser = useMemo(() => serialize(process, draft), [process, draft]);
  const blocked = Object.keys(ser.localErrors).length > 0;
  const calc = useCalculate(source, ser.scenario, blocked, calcNonce);
  const curKey = JSON.stringify(ser.scenario);
  const stale = blocked || !!calc.failure || (calc.dataKey !== null && calc.dataKey !== curKey);

  const serverErrors = calc.failure && calc.failure.kind === 'validation' ? calc.failure.errors : NO_ERRORS;
  const { stepErrors, ctxErrors, generalErrors } = useMemo(() => {
    /* Ключи — step_id и имена полей из ответа сервера: словари без прототипа. */
    const se = dict<Record<string, string>>();
    const ce = dict<string>();
    const ge: ApiErrorItem[] = [];
    for (const [k, msg] of Object.entries(ser.localErrors)) {
      const dot = k.lastIndexOf('.');
      const sid = k.slice(0, dot);
      (se[sid] ??= dict<string>())[k.slice(dot + 1)] = msg;
    }
    for (const e of serverErrors) {
      const ov = parseOverridePath(e.path);
      const sid = ov ? ser.order[ov.index] : undefined;
      if (ov && sid) {
        const f = editorField(ov.field);
        const box = (se[sid] ??= dict<string>());
        box[f] = box[f] ? `${box[f]} ${e.message}` : e.message;
        continue;
      }
      const cm = /comparison_context\.([a-z_]+)/.exec(e.path);
      if (cm) {
        ce[cm[1]] = e.message;
        continue;
      }
      ge.push(e);
    }
    return { stepErrors: se, ctxErrors: ce, generalErrors: ge };
  }, [ser, serverErrors]);

  const errorCount = Object.values(stepErrors).reduce((n, x) => n + Object.keys(x).length, 0) + Object.keys(ctxErrors).length + generalErrors.length;

  /* ---------- Представление этапов ---------- */
  const views = useMemo<StepView[]>(() => {
    const byA = new Map(analysis?.steps.map((s) => [s.step_id, s]) ?? []);
    const byC = new Map(calc.data?.steps.map((s) => [s.step_id, s]) ?? []);
    const bottleneckId = analysis?.verdict.main_bottleneck_step_id ?? null;
    return process.steps.map((step, index) => ({
      index,
      step,
      analysis: byA.get(step.step_id),
      calc: byC.get(step.step_id),
      draft: draft.steps[step.step_id],
      hasError: !!stepErrors[step.step_id],
      isBottleneck: !!byA.get(step.step_id)?.main_bottleneck || (bottleneckId !== null && step.step_id === bottleneckId),
      globalFactor: ser.globalApplied.includes(step.step_id),
    }));
  }, [process, analysis, calc.data, draft, stepErrors, ser.globalApplied]);

  const scale = useMemo<Scale>(() => {
    let max = 0;
    for (const v of views) {
      max = Math.max(max, v.step.processing_min + v.step.waiting_min);
      if (v.calc) max = Math.max(max, v.calc.to_be.processing_min + v.calc.to_be.waiting_min);
    }
    return { max };
  }, [views]);

  const suggestedFor = useCallback((id: string) => analysis?.suggested_scenario.step_overrides.find((o) => o.step_id === id), [analysis]);

  /* ---------- Действия ---------- */
  const flash = (text: string, tone: 'ok' | 'warn' = 'ok') => setToast({ text, tone });
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2600);
    return () => window.clearTimeout(t);
  }, [toast]);

  const setStep = useCallback((id: string, d: StepDraft | undefined) => {
    setActiveVariant(null);
    setDraft((prev) => {
      const steps = dict(prev.steps);
      if (d) steps[id] = d;
      else delete steps[id];
      return { ...prev, steps };
    });
  }, []);

  const acceptStep = useCallback(
    (id: string) => {
      const o = suggestedFor(id);
      if (o) {
        setStep(id, stepDraftFromOverride(o));
        flash('Рекомендация принята для этапа');
      }
    },
    [suggestedFor, setStep],
  );

  const applyAll = () => {
    if (!analysis) return;
    const s = analysis.suggested_scenario;
    const steps = dict<StepDraft>();
    for (const o of s.step_overrides) steps[o.step_id] = stepDraftFromOverride(o);
    setActiveVariant(null);
    setDraft((prev) => ({ ...prev, steps, scenario_id: s.scenario_id, name: s.name, note: s.note ?? prev.note }));
    flash('Рекомендации применены к To-Be. Проверьте допущения по этапам.');
  };

  /** Сбрасывает только изменения этапов и общий множитель; условия сравнения не трогает. */
  const resetScenario = () => {
    setActiveVariant(null);
    setDraft((prev) => ({ ...emptyDraft(process), volume: prev.volume, rate: prev.rate }));
    flash('Изменения этапов сброшены');
  };

  const resetConditions = () => {
    setActiveVariant(null);
    setDraft((prev) => ({ ...prev, volume: null, rate: null }));
    flash('Исходные объём и ставка возвращены');
  };

  const exportScenario = () => {
    const full = serialize(process, draft, { forExport: true });
    if (Object.keys(full.localErrors).length || serverErrors.length) {
      flash('Исправьте ошибки сценария перед экспортом', 'warn');
      return;
    }
    downloadJson(full.scenario, safeFileName(`${process.process_id}_to_be`, 'json'));
  };

  const exportReport = () => {
    const text = buildReportMarkdown({ process, analysis, calc: calc.data, views, meta, scenarioName: draftCount ? draft.name : 'To-Be = As-Is' });
    downloadText(text, safeFileName(`${process.process_id}_report`, 'md'));
    flash('Отчёт сохранён файлом');
  };

  const onLoadedScenario = (s: Scenario) => {
    setLoadOpen(false);
    setActiveVariant(null);
    setDraft(draftFromScenario(process, s));
    flash('Сценарий загружен и проверен');
  };

  const opener = useRef<HTMLElement | null>(null);
  const onSelect = useCallback((id: string) => {
    const a = document.activeElement;
    if (a instanceof HTMLElement && a !== document.body && !a.closest('.panel, .sheet')) opener.current = a;
    setSelected((cur) => (cur === id ? cur : id));
  }, []);
  const closePanel = useCallback(() => {
    const id = selected;
    setSelected(null);
    window.setTimeout(() => {
      const el = opener.current;
      if (el && el.isConnected) el.focus({ preventScroll: true });
      else if (id) document.querySelector<HTMLElement>(`[data-step="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
    }, 0);
  }, [selected]);

  /* ---------- Защита от потери работы ---------- */
  const dirty = Object.keys(draft.steps).length > 0 || draft.globalFactor !== null || draft.volume !== null || draft.rate !== null || variants.length > 0;
  useEffect(() => {
    onDirty?.(dirty);
  }, [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const exit = () => {
    if (dirty && !window.confirm(LEAVE_CONFIRM)) return;
    onExit();
  };

  const selView = selected ? views.find((v) => v.step.step_id === selected) : undefined;

  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = TABS.findIndex((t) => t.id === tab);
    let n = -1;
    if (e.key === 'ArrowRight') n = (i + 1) % TABS.length;
    if (e.key === 'ArrowLeft') n = (i - 1 + TABS.length) % TABS.length;
    if (e.key === 'Home') n = 0;
    if (e.key === 'End') n = TABS.length - 1;
    if (n >= 0) {
      e.preventDefault();
      setTab(TABS[n].id);
      document.getElementById(`tab-${TABS[n].id}`)?.focus();
    }
  };

  /* Вкладки на телефоне листаются: показываем край, за которым есть ещё вкладки, и докручиваем к активной. */
  useEffect(() => {
    const el = tabsRef.current;
    if (!el) return;
    const upd = () => setTabEdge({ left: el.scrollLeft > 2, right: el.scrollLeft + el.clientWidth < el.scrollWidth - 2 });
    upd();
    el.addEventListener('scroll', upd, { passive: true });
    window.addEventListener('resize', upd);
    return () => {
      el.removeEventListener('scroll', upd);
      window.removeEventListener('resize', upd);
    };
  }, [mobile]);
  useEffect(() => {
    const el = tabsRef.current;
    const btn = document.getElementById(`tab-${tab}`);
    if (!el || !btn) return;
    const l = btn.offsetLeft - el.offsetLeft;
    if (l < el.scrollLeft + 24 || l + btn.offsetWidth > el.scrollLeft + el.clientWidth - 24) {
      el.scrollTo({ left: Math.max(0, l - (el.clientWidth - btn.offsetWidth) / 2), behavior: 'smooth' });
    }
  }, [tab]);
  const scrollTabs = (dir: 1 | -1) => tabsRef.current?.scrollBy({ left: dir * tabsRef.current.clientWidth * 0.6, behavior: 'smooth' });

  const condOverridden = draft.volume !== null || draft.rate !== null;
  const allWarnings = useMemo(() => {
    const seen = new Set<string>();
    const out: ApiWarning[] = [];
    for (const w of [...(analysis?.warnings ?? []), ...(calc.data?.warnings ?? [])]) {
      const k = `${w.code}|${w.path}|${w.message}`;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(w);
    }
    return out;
  }, [analysis, calc.data]);

  const changedCount = calc.data?.steps.filter((s) => s.changed).length ?? 0;
  const draftCount = Object.keys(draft.steps).length;
  const engine = analysis?.engine ?? meta.engine;
  const fitToken = `${tab}-${mobile}-${selected ? 1 : 0}-${process.process_id}`;

  return (
    <div className={`ws${selView && !mobile ? ' has-panel' : ''}`}>
      <div className="ws-hero hero-surface">
      <HeroFx />
      <header className="ws-head">
        <div className="ws-head-main">
          <button type="button" className="btn btn-ghost btn-sm ws-back" onClick={exit}>
            <IconArrowLeft />
            <span>Другой процесс</span>
          </button>
          <div className="ws-title-wrap">
            <h1 className="ws-title">{process.name}</h1>
            <div className="ws-sub">
              <code>{process.process_id}</code>
              <span>
                {integer(validation.summary.steps_count)} {plural(validation.summary.steps_count, 'этап', 'этапа', 'этапов')}
              </span>
              <span>
                {integer(validation.summary.edges_count)} {plural(validation.summary.edges_count, 'связь', 'связи', 'связей')}
              </span>
              <span className="engine-wrap">
                <button type="button" className="engine-badge" aria-expanded={engineOpen} aria-controls="engine-pop" onClick={() => setEngineOpen((x) => !x)}>
                  <IconRules size={14} />
                  <span>Движок: правила, без LLM</span>
                </button>
                {engineOpen ? (
                  <div id="engine-pop" className="engine-pop" role="note">
                    <div className="engine-pop-title">Как получены выводы</div>
                    <p>{engine.disclosure}</p>
                    <div className="small muted">
                      Режим: {engine.mode === 'rules' ? 'правила' : engine.mode}; LLM: {engine.llm_used ? 'используется' : 'не используется'}.
                    </div>
                    <button type="button" className="btn btn-sm" onClick={() => setEngineOpen(false)}>
                      Понятно
                    </button>
                  </div>
                ) : null}
              </span>
            </div>
          </div>
        </div>
        <div className="ws-actions">
          <button type="button" className="btn btn-sm" onClick={() => setExplainOpen(true)}>
            <IconInfo />
            <span>Объяснить простыми словами</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setSelfOpen(true)}>
            <IconCheck />
            <span>Самопроверка</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setLoadOpen(true)}>
            <IconUpload />
            <span>Загрузить сценарий</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={exportScenario}>
            <IconDownload />
            <span>Экспорт сценария</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={() => window.print()}>
            <IconPrint />
            <span>Отчёт PDF</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={exportReport}>
            <IconDownload />
            <span>Отчёт файлом</span>
          </button>
        </div>
      </header>

      <div className="ws-scenario">
        <div className="ws-scenario-status" aria-live="polite">
          <span className={`dot-state ${calc.pending ? 'is-pending' : stale ? 'is-bad' : 'is-ok'}`} aria-hidden="true" />
          {calc.pending ? (
            <span>Пересчёт…</span>
          ) : blocked || errorCount ? (
            <span className="text-bad">
              {errorCount} {plural(errorCount, 'ошибка', 'ошибки', 'ошибок')} в сценарии — показан последний корректный расчёт
            </span>
          ) : calc.failure ? (
            <span className="text-bad">{calc.failure.message}</span>
          ) : draftCount === 0 && draft.globalFactor === null ? (
            <span>
              {analysis?.verdict.status === 'no_changes_needed'
                ? 'To-Be = As-Is. Анализ не нашёл этапов, которые нужно менять; свои допущения можно задать в панели этапа.'
                : 'To-Be = As-Is. Рекомендации показаны как предложения — примените их или задайте свои допущения.'}
            </span>
          ) : (
            <span>
              Сценарий: изменено {changedCount} из {process.steps.length} {plural(process.steps.length, 'этапа', 'этапов', 'этапов')}
              {draft.globalFactor !== null ? ' · общий множитель' : ''}

            </span>
          )}
        </div>
        <div className="ws-scenario-actions">
          <button type="button" className="btn btn-sm" onClick={resetScenario} disabled={draftCount === 0 && draft.globalFactor === null}>
            <IconReset />
            <span>Сбросить сценарий</span>
          </button>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={applyAll}
            disabled={!analysis || analysis.verdict.status === 'no_changes_needed' && analysis.suggested_scenario.step_overrides.every((o) => o.technology === 'none' || o.technology === 'manual')}
          >
            <IconApply />
            <span>Применить рекомендации</span>
          </button>
        </div>
      </div>
      </div>

      {condOverridden ? (
        <div className="cond-bar" role="status">
          <IconInfo className="cond-icon" />
          <div className="cond-text">
            <b>Сценарные условия для обоих состояний:</b>{' '}
            <span className={draft.volume !== null ? 'cond-changed' : ''}>
              объём {integer(draft.volume ?? process.monthly_volume)} экз./мес
              {draft.volume !== null ? <span className="muted"> (было {integer(process.monthly_volume)})</span> : null}
            </span>
            {', '}
            <span className={draft.rate !== null ? 'cond-changed' : ''}>
              ставка {money(draft.rate ?? process.hourly_cost_rub)} ₽/час
              {draft.rate !== null ? <span className="muted"> (было {money(process.hourly_cost_rub)})</span> : null}
            </span>
            . Минуты на экземпляр от условий не зависят.
            {Object.keys(ctxErrors).length ? <span className="text-bad"> Введённые условия с ошибкой не применены — показатели посчитаны по предыдущим значениям.</span> : null}
          </div>
          <button type="button" className="btn btn-sm" onClick={resetConditions}>
            <IconReset />
            <span>Вернуть исходные условия</span>
          </button>
        </div>
      ) : null}

      {calc.failure && calc.failure.kind !== 'validation' && !calc.data ? (
        <ErrorList title="Расчёт не выполнен" errors={calc.failure.errors.length ? calc.failure.errors : [{ code: calc.failure.kind, path: '', message: calc.failure.message }]} onRetry={() => setCalcNonce((n) => n + 1)} />
      ) : (
        <KpiStrip calc={calc.data} stale={stale} pending={calc.pending} />
      )}
      {calc.failure && calc.failure.kind !== 'validation' && calc.data ? (
        <ErrorList title="Последний пересчёт не выполнен" errors={calc.failure.errors.length ? calc.failure.errors : [{ code: calc.failure.kind, path: '', message: calc.failure.message }]} onRetry={() => setCalcNonce((n) => n + 1)} compact />
      ) : null}
      {generalErrors.length ? <ErrorList title="Сценарий не прошёл проверку" errors={generalErrors} compact /> : null}
      <WarnSummary items={allWarnings} />

      <div className="ws-body">
        <div className="ws-main">
          <div className={`tabs-shell${tabEdge.left ? ' can-left' : ''}${tabEdge.right ? ' can-right' : ''}`}>
          {tabEdge.left ? (
            <button type="button" className="tabs-arrow tabs-arrow-left" tabIndex={-1} aria-hidden="true" onClick={() => scrollTabs(-1)}>
              <IconChevron size={16} />
            </button>
          ) : null}
          <div className="tabs" role="tablist" aria-label="Разделы" onKeyDown={onTabKey} ref={tabsRef}>
            {TABS.map((t) => (
              <button
                key={t.id}
                id={`tab-${t.id}`}
                type="button"
                role="tab"
                aria-selected={tab === t.id}
                aria-controls={`panel-${t.id}`}
                tabIndex={tab === t.id ? 0 : -1}
                className={`tab${tab === t.id ? ' is-on' : ''}`}
                onClick={() => setTab(t.id)}
              >
                {mobile && t.short ? (
                  <>
                    {t.short}
                    <span className="sr-only"> (исходные)</span>
                  </>
                ) : (
                  t.label
                )}
                {t.id === 'analysis' && analysis ? (
                  <span className={`tab-badge ${analysis.verdict.status === 'no_changes_needed' ? 'is-good' : ''}`}>
                    {analysis.verdict.status === 'no_changes_needed' ? noChangeKind(analysis) === 'process' ? <IconInfo size={12} /> : <IconCheck size={12} /> : analysis.steps.filter((s) => s.signals.length).length}
                  </span>
                ) : null}
                {t.id === 'variants' && variants.length ? <span className="tab-badge">{variants.length}</span> : null}
              </button>
            ))}
          </div>
          {tabEdge.right ? (
            <button type="button" className="tabs-arrow tabs-arrow-right" tabIndex={-1} aria-hidden="true" onClick={() => scrollTabs(1)}>
              <IconChevron size={16} />
            </button>
          ) : null}
          </div>

          <div id={`panel-${tab}`} role="tabpanel" aria-labelledby={`tab-${tab}`} className="tabpanel" tabIndex={-1}>
            {tab === 'scheme' ? (
              <>
                {anaErr && !analysis ? <ErrorList title="Анализ не выполнен" errors={anaErr} onRetry={() => setAnaNonce((n) => n + 1)} compact /> : null}
                {mobile ? (
                  <MobileChain views={views} meta={meta} scale={scale} selected={selected} onSelect={onSelect} />
                ) : (
                  <ProcessGraph views={views} edges={validation.graph.edges} meta={meta} scale={scale} selected={selected} onSelect={onSelect} fitToken={fitToken} />
                )}
                <p className="muted small scheme-note">
                  Граф неизменяем: To-Be сохраняет этапы, порядок и связи As-Is. Нажмите на этап, чтобы увидеть факты, предложение и задать допущения.
                </p>
              </>
            ) : null}
            {tab === 'analysis' ? (
              <AnalysisView
                process={process}
                analysis={analysis}
                pending={anaPending}
                errors={anaErr}
                views={views}
                meta={meta}
                settings={settings}
                onSettings={setSettings}
                onSelect={onSelect}
                onAcceptStep={acceptStep}
                onApplyAll={applyAll}
                onRetry={() => setAnaNonce((n) => n + 1)}
              />
            ) : null}
            {tab === 'calc' ? (
              <CalcView
                process={process}
                calc={calc.data}
                views={views}
                meta={meta}
                volume={draft.volume}
                rate={draft.rate}
                globalFactor={draft.globalFactor}
                globalApplied={ser.globalApplied}
                ctxErrors={ctxErrors}
                onContext={(volume, rate) => {
                  setActiveVariant(null);
                  setDraft((d) => ({ ...d, volume, rate }));
                }}
                onGlobal={(f) => {
                  setActiveVariant(null);
                  setDraft((d) => ({ ...d, globalFactor: f }));
                }}
                onSelect={onSelect}
              />
            ) : null}
            {tab === 'variants' ? (
              <VariantsView
                variants={variants}
                current={calc.data && !stale ? calc.data : null}
                canSave={!!calc.data && !stale && !calc.pending}
                activeId={activeVariant}
                onSave={(name) => {
                  if (!calc.data || variants.length >= MAX_VARIANTS) return;
                  /* Повторное нажатие: тот же сценарий подряд второй раз не сохраняем. */
                  const last = variants[variants.length - 1];
                  if (last && JSON.stringify(last.draft) === JSON.stringify(draft)) {
                    setActiveVariant(last.id);
                    flash(`Этот сценарий уже сохранён как «${last.name}»`, 'warn');
                    return;
                  }
                  const id = variantSeq.current++;
                  setVariants((v) => [...v, { id, name, draft, calc: calc.data! }]);
                  setActiveVariant(id);
                  flash(`Вариант «${name}» сохранён`);
                }}
                onOpen={(id) => {
                  const v = variants.find((x) => x.id === id);
                  if (v) {
                    setDraft(v.draft);
                    setActiveVariant(id);
                    flash(`Открыт вариант «${v.name}»`);
                  }
                }}
                onDelete={(id) => {
                  setVariants((v) => v.filter((x) => x.id !== id));
                  if (activeVariant === id) setActiveVariant(null);
                }}
              />
            ) : null}
            {tab === 'economics' ? <EconomicsView source={source} scenario={ser.scenario} blocked={blocked} meta={meta} /> : null}
            {tab === 'restructure' ? <RestructureView source={source} process={process} /> : null}
            {tab === 'source' ? <SourceView source={source} validation={validation} /> : null}
          </div>
        </div>

        {selView ? (
          <StepPanel
            view={selView}
            meta={meta}
            scale={scale}
            suggested={suggestedFor(selView.step.step_id)}
            errors={stepErrors[selView.step.step_id] ?? {}}
            globalFactor={draft.globalFactor}
            mobile={mobile}
            onChange={(d) => setStep(selView.step.step_id, d)}
            onAccept={() => acceptStep(selView.step.step_id)}
            onClose={closePanel}
          />
        ) : null}
      </div>

      {anaPending && !analysis ? (
        <div className="sr-only" role="status">
          <Spinner label="Анализируем процесс" />
        </div>
      ) : null}

      {explainOpen ? <ExplainModal source={source} process={process} analysis={analysis} stepId={selected} onClose={closeExplain} /> : null}
      {selfOpen ? <SelfCheckModal onClose={closeSelf} /> : null}
      {loadOpen ? <ScenarioLoadModal source={source} processId={process.process_id} hasSample={sampleScenario} onClose={() => setLoadOpen(false)} onLoaded={onLoadedScenario} /> : null}

      {toast ? (
        <div className={`toast toast-${toast.tone}`} role="status">
          {toast.tone === 'ok' ? <IconCheck size={16} /> : <IconAlert size={16} />}
          <span>{toast.text}</span>
        </div>
      ) : null}

      <PrintReport process={process} analysis={analysis} calc={calc.data} views={views} meta={meta} scenarioName={draftCount ? draft.name : 'To-Be = As-Is'} />
    </div>
  );
}
