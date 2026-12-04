import { techName, type MetaView } from '../api/normalize';
import { minutes, rate } from '../lib/format';
import { IconPersonCheck } from './Icons';
import { Diff, PolicyMark, SignalChips, TimeBar } from './StepBits';
import type { Scale, StepView } from './stepModel';

/** Телефон: вертикальная цепочка, As-Is и To-Be — два столбца в одной карточке этапа. */
export function MobileChain({ views, meta, scale, selected, onSelect }: { views: StepView[]; meta: MetaView; scale: Scale; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <ol className="mchain" aria-label="Этапы процесса: As-Is и To-Be">
      {views.map((v, i) => {
        const s = v.step;
        const c = v.calc;
        const tp = c?.to_be.processing_min ?? s.processing_min;
        const tw = c?.to_be.waiting_min ?? s.waiting_min;
        const tech = v.draft?.technology ?? c?.technology ?? null;
        const changed = c?.changed ?? false;
        const hc = c?.human_control ?? (v.draft?.human_control || null);
        return (
          <li key={s.step_id} className="mchain-item">
            <button
              type="button"
              data-step={s.step_id}
              className={`mcard${selected === s.step_id ? ' is-selected' : ''}${v.hasError ? ' has-error' : ''}${v.isBottleneck ? ' is-bottleneck' : ''}`}
              onClick={() => onSelect(s.step_id)}
              aria-label={`Этап ${i + 1}: ${s.name}. Открыть панель этапа`}
            >
              <span className="mcard-top">
                <span className="gnode-num">{String(i + 1).padStart(2, '0')}</span>
                <span className="mcard-name">{s.name}</span>
                <PolicyMark policy={s.automation_policy} name={meta.policies[s.automation_policy] ?? s.automation_policy} />
              </span>
              <span className="gnode-sub">
                {s.role} · {meta.actionTypes[s.action_type] ?? s.action_type} · ошибки {v.analysis?.facts.error_rate_display ?? rate(s.error_rate)}
              </span>
              {v.isBottleneck || v.analysis?.signals.length ? (
                <span className="mcard-tags">
                  {v.isBottleneck ? <span className="flag flag-bottleneck">Узкое место</span> : null}
                  <SignalChips signals={v.analysis?.signals ?? []} />
                </span>
              ) : null}
              <span className="mcard-cols">
                <span className="mcol">
                  <span className="mcol-h">As-Is</span>
                  <TimeBar processing={s.processing_min} waiting={s.waiting_min} scale={scale} />
                  <span className="mcol-n">
                    <span className="k">работа</span> <b>{minutes(s.processing_min)}</b>
                  </span>
                  <span className="mcol-n">
                    <span className="k">ожид.</span> <b>{minutes(s.waiting_min)}</b>
                  </span>
                </span>
                <span className="mcol mcol-tobe">
                  <span className="mcol-h">
                    To-Be <span className={`state ${changed ? 'state-on' : 'state-off'}`}>{changed ? 'изменён' : 'без изм.'}</span>
                  </span>
                  <TimeBar processing={tp} waiting={tw} scale={scale} tone="tobe" />
                  <span className="mcol-n">
                    <span className="k">работа</span> <b>{minutes(tp)}</b> <Diff from={s.processing_min} to={tp} />
                  </span>
                  <span className="mcol-n">
                    <span className="k">ожид.</span> <b>{minutes(tw)}</b> <Diff from={s.waiting_min} to={tw} />
                  </span>
                </span>
              </span>
              <span className="mcard-tech">
                <span className={tech && tech !== 'none' && tech !== 'manual' ? 'tech tech-auto' : 'tech'}>{tech ? techName(meta, tech) : 'Технология не назначена'}</span>
                {hc ? (
                  <span className="hc-line">
                    <IconPersonCheck size={14} />
                    проверяет: {s.role}
                  </span>
                ) : null}
                {v.hasError ? <span className="mcard-err">ошибка в допущениях</span> : null}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
