import { memo, useEffect, useMemo } from 'react';
import {
  Background,
  BackgroundVariant,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import type { GraphEdge } from '../api/types';
import { techName, type MetaView } from '../api/normalize';
import { minutes, rate } from '../lib/format';
import { IconFit, IconPersonCheck, IconZoomIn, IconZoomOut } from './Icons';
import { Diff, PolicyMark, SignalChips, TimeBar } from './StepBits';
import type { Scale, StepView } from './stepModel';

const NODE_W = 252;
const GAP_X = 52;
const ROW_Y = 268;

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
  if (row === 'asis' && view.isMaxWait) cls.push('is-maxwait');
  if (row === 'asis' && view.isMaxActive) cls.push('is-maxactive');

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

  if (row === 'asis') {
    const signals = view.analysis?.signals ?? [];
    return (
      <div className={cls.join(' ')} style={{ width: NODE_W }}>
        {handles}
        <button
          type="button"
          className="gnode-hit nodrag nopan"
          onClick={() => onSelect(s.step_id)}
          aria-pressed={selected}
          aria-label={`As-Is, этап ${view.index + 1}: ${s.name}. Открыть панель этапа`}
        >
          <span className="gnode-top">
            <span className="gnode-num">{num}</span>
            <span className="gnode-name">{s.name}</span>
            <PolicyMark policy={s.automation_policy} name={policyName} />
          </span>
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
              <span className="k">ошибки</span> <b>{rate(s.error_rate)}</b>
            </span>
          </span>
          <span className="gnode-foot">
            {signals.length ? <SignalChips signals={signals} /> : <span className="chip chip-quiet">Сигналов нет</span>}
          </span>
          {view.isMaxWait || view.isMaxActive ? (
            <span className="gnode-flags">
              {view.isMaxWait ? <span className="flag flag-wait">Макс. ожидание</span> : null}
              {view.isMaxActive ? <span className="flag flag-active">Макс. работа</span> : null}
            </span>
          ) : null}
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
        <span className="gnode-top">
          <span className="gnode-num gnode-num-tobe">{num}</span>
          <span className="gnode-name">{s.name}</span>
          <span className={`state ${changed ? 'state-on' : 'state-off'}`}>{changed ? 'изменён' : 'без изменений'}</span>
        </span>
        <span className="gnode-sub gnode-tech">
          <span className={tech && tech !== 'none' && tech !== 'manual' ? 'tech tech-auto' : 'tech'}>{tech ? techName(meta, tech) : 'Технология не назначена'}</span>
          {hc ? (
            <span className="hc" title={`Контроль человека: ${hc}`}>
              <IconPersonCheck size={14} title="Контроль человека" />
            </span>
          ) : null}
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
        {view.hasError ? <span className="gnode-errline">Ошибка в допущениях этапа</span> : null}
        {view.globalFactor ? <span className="gnode-errline gnode-note">Общий множитель активного времени</span> : null}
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

const noop = () => undefined;
const nodeTypes = { step: StepNode, rowLabel: RowLabel };

function Controls() {
  const rf = useReactFlow();
  return (
    <div className="gcontrols" role="group" aria-label="Масштаб схемы">
      <button type="button" className="icon-btn" aria-label="Приблизить" onClick={() => rf.zoomIn({ duration: 150 })}>
        <IconZoomIn />
      </button>
      <button type="button" className="icon-btn" aria-label="Отдалить" onClick={() => rf.zoomOut({ duration: 150 })}>
        <IconZoomOut />
      </button>
      <button type="button" className="icon-btn" aria-label="Показать всю схему" onClick={() => rf.fitView({ padding: 0.12, duration: 200 })}>
        <IconFit />
      </button>
    </div>
  );
}

function FitOnChange({ token, selected }: { token: string; selected: string | null }) {
  const rf = useReactFlow();
  useEffect(() => {
    const t = window.setTimeout(() => {
      if (selected) {
        rf.fitView({ nodes: [{ id: `asis:${selected}` }, { id: `tobe:${selected}` }], padding: 0.2, minZoom: 0.7, maxZoom: 0.85, duration: 200 });
      } else {
        rf.fitView({ padding: 0.12, minZoom: 0.55, duration: 0 });
      }
    }, 30);
    return () => window.clearTimeout(t);
  }, [token, selected, rf]);
  return null;
}

interface Props {
  views: StepView[];
  edges: GraphEdge[];
  meta: MetaView;
  scale: Scale;
  selected: string | null;
  onSelect: (id: string) => void;
  fitToken: string;
}

function GraphInner({ views, edges, meta, scale, selected, onSelect, fitToken }: Props) {
  const nodes = useMemo<(StepNodeT | LabelNodeT)[]>(() => {
    const out: (StepNodeT | LabelNodeT)[] = [
      {
        id: 'label-asis',
        type: 'rowLabel',
        position: { x: -176, y: 8 },
        data: { title: 'As-Is', sub: 'исходный снимок', tone: 'asis' },
        draggable: false,
        selectable: false,
        focusable: false,
      },
      {
        id: 'label-tobe',
        type: 'rowLabel',
        position: { x: -176, y: ROW_Y + 8 },
        data: { title: 'To-Be', sub: 'тот же граф', tone: 'tobe' },
        draggable: false,
        selectable: false,
        focusable: false,
      },
    ];
    views.forEach((v, i) => {
      const x = i * (NODE_W + GAP_X);
      const sel = selected === v.step.step_id;
      out.push({
        id: `asis:${v.step.step_id}`,
        type: 'step',
        position: { x, y: 0 },
        data: { view: v, row: 'asis', scale, meta, selected: sel, onSelect },
        draggable: false,
        selectable: false,
        focusable: false,
      });
      out.push({
        id: `tobe:${v.step.step_id}`,
        type: 'step',
        position: { x, y: ROW_Y },
        data: { view: v, row: 'tobe', scale, meta, selected: sel, onSelect },
        draggable: false,
        selectable: false,
        focusable: false,
      });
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
          markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: row === 'asis' ? '#8A8F99' : '#0E6B63' },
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

  return (
    <div className="graph" aria-label="Схема процесса: As-Is сверху, To-Be снизу, этапы и связи совпадают">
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
        fitView
        fitViewOptions={{ padding: 0.12, minZoom: 0.55 }}
        minZoom={0.2}
        maxZoom={1.6}
        proOptions={{ hideAttribution: true }}
        panOnScroll={false}
        zoomOnDoubleClick={false}
        deleteKeyCode={null}
        selectionKeyCode={null}
        multiSelectionKeyCode={null}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#D9D6CF" />
        <Controls />
        <FitOnChange token={fitToken} selected={selected} />
      </ReactFlow>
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
