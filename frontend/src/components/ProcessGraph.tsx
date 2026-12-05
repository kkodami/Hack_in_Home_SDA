import { memo, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  Background,
  BackgroundVariant,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStore,
  type Edge,
  type Node,
  type NodeProps,
  type Rect,
} from '@xyflow/react';
import type { GraphEdge } from '../api/types';
import { techName, type MetaView } from '../api/normalize';
import { minutes, rate } from '../lib/format';
import { IconFit, IconPersonCheck, IconZoomIn, IconZoomOut } from './Icons';
import { Diff, PolicyMark, SignalChips, TimeBar } from './StepBits';
import type { Scale, StepView } from './stepModel';

const NODE_W = 248;
const GAP_X = 48;
/** Высоты рядов фиксированы в CSS (.gnode-asis / .gnode-tobe), поэтому узлы одного ряда выровнены. */
const ASIS_H = 158;
const TOBE_H = 160;
const ROW_GAP = 20;
const ROW_Y = ASIS_H + ROW_GAP;
const LABEL_X = -168;
/** Отступ полотна вокруг содержимого, px экрана. */
const PAD = 12;
/**
 * Ниже этого масштаба текст узлов перестаёт читаться (название этапа 13 px × 0,93 ≈ 12 px) —
 * длинная схема не ужимается, а прокручивается по горизонтали. «Уместить» показывает её целиком.
 */
const READABLE_ZOOM = 0.93;
/** Крупнее не увеличиваем даже короткие процессы — узлы выглядят одинаково на любых данных. */
const MAX_BASE_ZOOM = 1;

type StepNodeData = {
  view: StepView;
  row: 'asis' | 'tobe';
  scale: Scale;
  meta: MetaView;
  selected: boolean;
  onSelect: (id: string) => void;
};
type LabelNodeData = { title: string; sub: string; tone: 'asis' | 'tobe' };

type StepNodeT = Node<StepNodeData, 'step'>;
type LabelNodeT = Node<LabelNodeData, 'rowLabel'>;

const StepNode = memo(function StepNode({ data }: NodeProps<StepNodeT>) {
  const { view, row, scale, meta, selected, onSelect } = data;
  const s = view.step;
  const num = String(view.index + 1).padStart(2, '0');
  const c = view.calc;
  const policyName = meta.policies[s.automation_policy] ?? s.automation_policy;
  const cls = ['gnode', `gnode-${row}`, selected ? 'is-selected' : '', view.hasError && row === 'tobe' ? 'has-error' : ''];
  if (row === 'asis' && view.isBottleneck) cls.push('is-bottleneck');

  const handles = (
    <>
      <Handle type="target" position={Position.Left} id="l" isConnectable={false} className="ghandle" style={{ top: 21 }} />
      <Handle type="source" position={Position.Right} id="r" isConnectable={false} className="ghandle" style={{ top: 21 }} />
      {row === 'asis' ? (
        <Handle type="source" position={Position.Bottom} id="b" isConnectable={false} className="ghandle" />
      ) : (
        <Handle type="target" position={Position.Top} id="t" isConnectable={false} className="ghandle" />
      )}
    </>
  );

  const top = (
    <span className="gnode-top">
      <span className={`gnode-num${row === 'tobe' ? ' gnode-num-tobe' : ''}`}>{num}</span>
      <span className="gnode-name" title={s.name}>
        {s.name}
      </span>
      <PolicyMark policy={s.automation_policy} name={policyName} />
    </span>
  );

  if (row === 'asis') {
    const signals = view.analysis?.signals ?? [];
    return (
      <div className={cls.join(' ')} style={{ width: NODE_W }}>
        {handles}
        <button
          type="button"
          className="gnode-hit nodrag nopan"
          data-step={s.step_id}
          onClick={() => onSelect(s.step_id)}
          aria-pressed={selected}
          aria-label={`As-Is, этап ${view.index + 1}: ${s.name}${view.isBottleneck ? ', главное узкое место' : ''}. Открыть панель этапа`}
        >
          {top}
          <span className="gnode-sub">
            {s.role} · {meta.actionTypes[s.action_type] ?? s.action_type}
          </span>
          <TimeBar processing={s.processing_min} waiting={s.waiting_min} scale={scale} />
          <span className="gnode-nums">
            <span>
              <span className="k">работа</span> <b>{minutes(s.processing_min)}</b>
            </span>
            <span>
              <span className="k">ожид.</span> <b>{minutes(s.waiting_min)}</b>
            </span>
            <span className="gnode-err">
              <span className="k">ошибки</span> <b>{view.analysis?.facts.error_rate_display ?? rate(s.error_rate)}</b>
            </span>
          </span>
          <span className="gnode-foot">
            {view.isBottleneck ? <span className="flag flag-bottleneck">Узкое место</span> : null}
            {signals.length ? <SignalChips signals={signals} /> : <span className="chip chip-quiet">Сигналов нет</span>}
          </span>
        </button>
      </div>
    );
  }

  const tp = c?.to_be.processing_min ?? s.processing_min;
  const tw = c?.to_be.waiting_min ?? s.waiting_min;
  const changed = c?.changed ?? false;
  const tech = view.draft?.technology ?? c?.technology ?? null;
  const hc = c?.human_control ?? (view.draft?.human_control || null);
  return (
    <div className={cls.join(' ')} style={{ width: NODE_W }}>
      {handles}
      <button
        type="button"
        className="gnode-hit nodrag nopan"
        onClick={() => onSelect(s.step_id)}
        aria-pressed={selected}
        aria-label={`To-Be, этап ${view.index + 1}: ${s.name}. Открыть панель этапа`}
      >
        {top}
        <span className="gnode-tech">
          <span className={tech && tech !== 'none' && tech !== 'manual' ? 'tech tech-auto' : 'tech'}>{tech ? techName(meta, tech) : 'Без изменений'}</span>
          <span className={`state ${changed ? 'state-on' : 'state-off'}`}>{changed ? 'изменён' : 'как As-Is'}</span>
        </span>
        <TimeBar processing={tp} waiting={tw} scale={scale} tone="tobe" />
        <span className="gnode-nums">
          <span>
            <span className="k">работа</span> <b>{minutes(tp)}</b> <Diff from={s.processing_min} to={tp} />
          </span>
          <span>
            <span className="k">ожид.</span> <b>{minutes(tw)}</b> <Diff from={s.waiting_min} to={tw} />
          </span>
        </span>
        <span className="gnode-foot">
          {view.hasError ? (
            <span className="gnode-errline">Ошибка в допущениях этапа</span>
          ) : hc ? (
            <span className="hc-line" title={`Контроль человека: ${hc}`}>
              <IconPersonCheck size={13} />
              проверяет: {s.role}
            </span>
          ) : view.globalFactor ? (
            <span className="gnode-note">Общий множитель времени</span>
          ) : null}
        </span>
      </button>
    </div>
  );
});

function RowLabel({ data }: NodeProps<LabelNodeT>) {
  return (
    <div className={`rowlabel rowlabel-${data.tone}`}>
      <div className="rowlabel-title">{data.title}</div>
      <div className="rowlabel-sub">{data.sub}</div>
    </div>
  );
}

/** Нужен, чтобы xyflow оставил узлам pointer-events: клики обрабатывает кнопка внутри узла. */
const noop = () => undefined;
const nodeTypes = { step: StepNode, rowLabel: RowLabel };

interface Props {
  views: StepView[];
  edges: GraphEdge[];
  meta: MetaView;
  scale: Scale;
  selected: string | null;
  onSelect: (id: string) => void;
  fitToken: string;
}

/**
 * Полотно подстраивается под содержимое: высота = два ряда узлов + поля при «читаемом» масштабе.
 * Если схема шире полотна, она прокручивается по горизонтали (перетаскивание, горизонтальная прокрутка,
 * ползунок под схемой), а кнопка «уместить» показывает её целиком.
 */
function GraphInner({ views, edges, meta, scale, selected, onSelect, fitToken }: Props) {
  const rf = useReactFlow();
  const wrapRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const tx = useStore((st) => st.transform[0]);
  const tz = useStore((st) => st.transform[2]);

  const nodes = useMemo<(StepNodeT | LabelNodeT)[]>(() => {
    const out: (StepNodeT | LabelNodeT)[] = [
      { id: 'label-asis', type: 'rowLabel', position: { x: LABEL_X, y: 0 }, data: { title: 'As-Is', sub: 'исходный снимок', tone: 'asis' }, draggable: false, selectable: false, focusable: false },
      { id: 'label-tobe', type: 'rowLabel', position: { x: LABEL_X, y: ROW_Y }, data: { title: 'To-Be', sub: 'тот же граф', tone: 'tobe' }, draggable: false, selectable: false, focusable: false },
    ];
    views.forEach((v, i) => {
      const x = i * (NODE_W + GAP_X);
      const sel = selected === v.step.step_id;
      out.push({ id: `asis:${v.step.step_id}`, type: 'step', position: { x, y: 0 }, data: { view: v, row: 'asis', scale, meta, selected: sel, onSelect }, draggable: false, selectable: false, focusable: false });
      out.push({ id: `tobe:${v.step.step_id}`, type: 'step', position: { x, y: ROW_Y }, data: { view: v, row: 'tobe', scale, meta, selected: sel, onSelect }, draggable: false, selectable: false, focusable: false });
    });
    return out;
  }, [views, scale, meta, selected, onSelect]);

  const rfEdges = useMemo<Edge[]>(() => {
    const out: Edge[] = [];
    for (const e of edges) {
      for (const row of ['asis', 'tobe'] as const) {
        out.push({
          id: `${row}:${e.source}->${e.target}`,
          source: `${row}:${e.source}`,
          target: `${row}:${e.target}`,
          sourceHandle: 'r',
          targetHandle: 'l',
          type: 'straight',
          className: `gedge gedge-${row}`,
          markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: row === 'asis' ? '#7D8597' : '#0C54E6' },
          focusable: false,
          selectable: false,
        });
      }
    }
    for (const v of views) {
      out.push({
        id: `pair:${v.step.step_id}`,
        source: `asis:${v.step.step_id}`,
        target: `tobe:${v.step.step_id}`,
        sourceHandle: 'b',
        targetHandle: 't',
        type: 'straight',
        className: 'gedge gedge-pair',
        focusable: false,
        selectable: false,
      });
    }
    return out;
  }, [edges, views]);

  /* ширина полотна */
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  /* Границы содержимого известны заранее: высоты узлов зафиксированы в CSS. */
  const n = views.length;
  const bounds = useMemo<Rect>(() => ({ x: LABEL_X, y: 0, width: -LABEL_X + Math.max(1, n) * (NODE_W + GAP_X) - GAP_X, height: ROW_Y + TOBE_H }), [n]);

  const baseZoom = width ? Math.min(MAX_BASE_ZOOM, Math.max(READABLE_ZOOM, (width - 2 * PAD) / bounds.width)) : READABLE_ZOOM;
  const height = bounds ? Math.ceil(bounds.height * baseZoom + 2 * PAD) : 360;
  const overflow = !!bounds && width > 0 && bounds.width * baseZoom + 2 * PAD > width + 1;

  /** Сдвиг по x при текущем масштабе: от «левый край содержимого у поля» до «правый край у поля». */
  const panRange = useCallback(
    (z: number) => {
      if (!bounds) return { min: 0, max: 0 };
      const left = PAD - bounds.x * z;
      const right = width - PAD - (bounds.x + bounds.width) * z;
      return { min: Math.min(left, right), max: Math.max(left, right) };
    },
    [bounds, width],
  );

  const place = useCallback(
    (x: number, z: number, duration = 0) => {
      if (!bounds) return;
      const fitsW = bounds.width * z + 2 * PAD <= width;
      const r = panRange(z);
      const cx = fitsW ? (width - bounds.width * z) / 2 - bounds.x * z : Math.min(r.max, Math.max(r.min, x));
      const cy = (height - bounds.height * z) / 2 - bounds.y * z;
      void rf.setViewport({ x: cx, y: cy, zoom: z }, { duration });
    },
    [bounds, width, height, rf, panRange],
  );

  const overview = useCallback(
    (duration = 0) => {
      if (!bounds) return;
      place(PAD - bounds.x * baseZoom, baseZoom, duration);
    },
    [bounds, baseZoom, place],
  );

  /* Начальная раскладка и реакция на выбор этапа. */
  useEffect(() => {
    if (!bounds || !width) return;
    const t = window.setTimeout(() => {
      if (selected) {
        const idx = views.findIndex((v) => v.step.step_id === selected);
        if (idx >= 0) {
          const nodeCenter = idx * (NODE_W + GAP_X) + NODE_W / 2;
          place(width / 2 - nodeCenter * baseZoom, baseZoom, 200);
          return;
        }
      }
      overview(0);
    }, 20);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bounds, width, height, fitToken, selected]);

  /* Горизонтальный жест тачпада / Shift+колесо двигают схему; вертикальная прокрутка остаётся странице. */
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey) return;
      const dx = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0;
      if (!dx) return;
      const vp = rf.getViewport();
      const r = panRange(vp.zoom);
      if (r.max - r.min < 1) return;
      e.preventDefault();
      void rf.setViewport({ ...vp, x: Math.min(r.max, Math.max(r.min, vp.x - dx)) });
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [rf, panRange]);

  const r = panRange(tz);
  const canPan = bounds.width * tz + 2 * PAD > width + 1;
  const sliderVal = canPan ? Math.round(r.max - Math.min(r.max, Math.max(r.min, tx))) : 0;

  return (
    <div className="graph-box">
      <div className="graph-bar">
        <div className="graph-legend" aria-hidden="true">
          <span className="lg">
            <i className="lg-a" />
            активное время
          </span>
          <span className="lg">
            <i className="lg-w" />
            ожидание
          </span>
          <span className="lg">
            <i className="lg-t" />
            активное To-Be
          </span>
        </div>
        <div className="gcontrols" role="group" aria-label="Масштаб схемы">
          <button type="button" className="icon-btn" aria-label="Приблизить" title="Приблизить" onClick={() => rf.zoomIn({ duration: 150 })}>
            <IconZoomIn />
          </button>
          <button type="button" className="icon-btn" aria-label="Отдалить" title="Отдалить" onClick={() => rf.zoomOut({ duration: 150 })}>
            <IconZoomOut />
          </button>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            title="Показать всю схему"
            onClick={() => {
              if (!bounds) return;
              const z = Math.min(MAX_BASE_ZOOM, (width - 2 * PAD) / bounds.width, (height - 2 * PAD) / bounds.height);
              place(0, z, 200);
            }}
          >
            <IconFit />
            <span>Уместить</span>
          </button>
          {overflow ? (
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => overview(200)}>
              <span>Обычный масштаб</span>
            </button>
          ) : null}
        </div>
      </div>
      <div ref={wrapRef} className="graph" style={{ height }} aria-label="Схема процесса: As-Is сверху, To-Be снизу, этапы и связи совпадают">
        <ReactFlow
          nodes={nodes}
          edges={rfEdges}
          nodeTypes={nodeTypes}
          onNodeClick={noop}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          minZoom={0.15}
          maxZoom={1.6}
          proOptions={{ hideAttribution: true }}
          zoomOnScroll={false}
          panOnScroll={false}
          preventScrolling={false}
          zoomOnDoubleClick={false}
          deleteKeyCode={null}
          selectionKeyCode={null}
          multiSelectionKeyCode={null}
        >
          <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#D3DCEE" />
        </ReactFlow>
      </div>
      {canPan ? (
        <div className="graph-scroll">
          <label htmlFor="graph-pan" className="sr-only">
            Прокрутка схемы по горизонтали
          </label>
          <input
            id="graph-pan"
            type="range"
            min={0}
            max={Math.round(r.max - r.min)}
            step={1}
            value={sliderVal}
            style={{ '--fill': `${r.max - r.min > 0 ? (sliderVal / (r.max - r.min)) * 100 : 0}%` } as CSSProperties}
            onChange={(e) => {
              const vp = rf.getViewport();
              void rf.setViewport({ ...vp, x: r.max - Number(e.target.value) });
            }}
          />
          <span className="small muted">Перетащите схему или используйте ползунок — этапов {views.length}</span>
        </div>
      ) : null}
    </div>
  );
}

export function ProcessGraph(p: Props) {
  return (
    <ReactFlowProvider>
      <GraphInner {...p} />
    </ReactFlowProvider>
  );
}
