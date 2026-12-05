import { useEffect, useId, useRef, type ReactNode } from 'react';
import { KIND_LABEL, techName, toList, type MetaView } from '../api/normalize';
import { TECHNOLOGIES, type StepFacts, type StepOverride, type Technology } from '../api/types';
import { factor, hours, isNum, minutes, money, pct, rate } from '../lib/format';
import { ASSUMPTION_DRAFT, AUTOMATION_FREE, emptyMetric, RATIONALE_DRAFT, type MetricDraft, type Mode, type StepDraft } from '../lib/scenario';
import { Field, Seg } from './common';
import { IconAlert, IconApply, IconChevronDown, IconClose, IconEye, IconLock, IconPersonCheck, IconReset } from './Icons';
import { Diff, TimeBar } from './StepBits';
import type { Scale, StepView } from './stepModel';

interface Props {
  view: StepView;
  meta: MetaView;
  scale: Scale;
  suggested: StepOverride | undefined;
  errors: Record<string, string>;
  globalFactor: number | null;
  mobile: boolean;
  onChange: (d: StepDraft | undefined) => void;
  onAccept: () => void;
  onClose: () => void;
}

export function StepPanel(p: Props) {
  const { view, meta } = p;
  const s = view.step;
  const a = view.analysis;
  const rec = a?.recommendation;
  const ref = useRef<HTMLElement>(null);
  const hid = useId();
  const editId = `${hid}-edit`;
  const toEditor = () => {
    const el = document.getElementById(editId);
    if (!el) return;
    el.scrollIntoView({ block: 'start', behavior: 'smooth' });
    el.querySelector<HTMLElement>('select, input, textarea')?.focus({ preventScroll: true });
  };

  useEffect(() => {
    ref.current?.focus();
  }, [s.step_id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !document.querySelector('.modal-backdrop')) p.onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [p]);

  const policyName = meta.policies[s.automation_policy] ?? s.automation_policy;

  return (
    <>
      {p.mobile ? <div className="sheet-backdrop" onClick={p.onClose} aria-hidden="true" /> : null}
      <aside ref={ref} className={p.mobile ? 'sheet' : 'panel'} aria-labelledby={hid} tabIndex={-1} role={p.mobile ? 'dialog' : 'complementary'} aria-modal={p.mobile ? true : undefined}>
        {p.mobile ? <div className="sheet-grip" aria-hidden="true" /> : null}
        <header className="panel-head">
          <div className="panel-head-main">
            <div className="panel-kicker">
              Этап {view.index + 1} · <code>{s.step_id}</code>
            </div>
            <h2 id={hid} className="panel-title">
              {s.name}
            </h2>
            <div className="panel-meta">
              <span>{s.role}</span>
              <span>{meta.actionTypes[s.action_type] ?? s.action_type}</span>
              <span className={`policy-pill policy-pill-${s.automation_policy}`}>
                {s.automation_policy === 'manual_only' ? <IconLock size={13} /> : s.automation_policy === 'human_review' ? <IconEye size={13} /> : null}
                {policyName}
              </span>
            </div>
          </div>
          <button type="button" className="icon-btn" aria-label="Закрыть панель этапа" onClick={p.onClose}>
            <IconClose />
          </button>
        </header>

        <div className="panel-body">
          <div className="panel-jump">
            <button type="button" className="btn btn-sm" onClick={toEditor}>
              <IconChevronDown />
              <span>Изменить допущения To-Be</span>
            </button>
            <span className="small muted">{view.draft ? 'этап изменён в сценарии' : 'сейчас как в As-Is'}</span>
          </div>
          <Block n="1" title="Факты" sub="из JSON процесса и расчётные доли">
            <TimeBar processing={s.processing_min} waiting={s.waiting_min} scale={p.scale} />
            <dl className="facts">
              <Fact k="Активное время" v={`${minutes(s.processing_min)} мин`} />
              <Fact k="Ожидание" v={`${minutes(s.waiting_min)} мин`} />
              <Fact k="Доля ошибок" v={a?.facts.error_rate_display ?? rate(s.error_rate)} />
              {a ? (
                <>
                  <Fact k="Доля в активном времени" v={pct(a.facts.active_share_pct)} />
                  <Fact k="Доля в ожидании" v={pct(a.facts.waiting_share_pct)} />
                  <Fact k="Ожидание / работа" v={a.facts.wait_to_work_ratio === null ? 'не определено' : `${minutes(a.facts.wait_to_work_ratio)} : 1`} />
                  <Fact k="Трудозатраты" v={`${hours(a.facts.monthly_labor_hours)} ч/мес`} />
                  <Fact k="Стоимость труда" v={`${money(a.facts.monthly_labor_cost_rub)} ₽/мес`} />
                  <Fact k="Уже автоматизирован" v={a.facts.already_automated ? 'да' : 'нет'} />
                </>
              ) : null}
            </dl>
            {s.description ? <p className="panel-desc">«{s.description}»</p> : null}
          </Block>

          <Block n="2" title="Предложение" sub="правила анализа, не решение">
            {!a || !rec ? (
              <p className="muted">Анализ ещё не получен.</p>
            ) : (
              <>
                <div className="rec-head">
                  <span className={`kind kind-${rec.kind}`}>{KIND_LABEL[rec.kind] ?? rec.kind}</span>
                  <span className="rec-tech">{techName(meta, rec.technology)}</span>
                </div>
                {a.signals.length ? (
                  <ul className="signals">
                    {a.signals.map((sg) => (
                      <li key={sg.code} className={`signal sev-${sg.severity}`}>
                        <div className="signal-title">{sg.title}</div>
                        <div className="signal-ev">{sg.evidence}</div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted small">Сигналов по порогам нет.</p>
                )}
                <RecBody rec={rec} meta={meta} facts={a.facts} />
              </>
            )}
          </Block>

          <Block n="3" id={editId} title="Допущения To-Be" sub="ваши гипотезы — меняют только To-Be">
            <Editor {...p} />
          </Block>
        </div>
      </aside>
    </>
  );
}

function Block({ n, title, sub, children, id }: { n: string; title: string; sub: string; children: ReactNode; id?: string }) {
  return (
    <section id={id} className={`pblock pblock-${n}`}>
      <div className="pblock-head">
        <span className="pblock-n">{n}</span>
        <h3>{title}</h3>
        <span className="pblock-sub">{sub}</span>
      </div>
      <div className="pblock-body">{children}</div>
    </section>
  );
}

function Fact({ k, v }: { k: string; v: string }) {
  return (
    <div className="fact">
      <dt>{k}</dt>
      <dd>{v}</dd>
    </div>
  );
}

export function RecBody({ rec, meta, facts }: { rec: NonNullable<StepView['analysis']>['recommendation']; meta: MetaView; facts?: StepFacts }) {
  const eh = rec.effect_hypothesis;
  return (
    <div className="recbody">
      {rec.problem ? (
        <div className="rb">
          <div className="rb-k">Проблема</div>
          <p>{rec.problem}</p>
        </div>
      ) : null}
      {rec.rationale ? (
        <div className="rb">
          <div className="rb-k">Почему эта технология</div>
          <p>{rec.rationale}</p>
        </div>
      ) : null}
      {rec.arguments.length ? (
        <div className="rb">
          <div className="rb-k">Аргументы</div>
          <ul>
            {rec.arguments.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {rec.alternatives_rejected.length ? (
        <div className="rb">
          <div className="rb-k">Отклонённые альтернативы</div>
          <ul className="alts">
            {rec.alternatives_rejected.map((x, i) => (
              <li key={i}>
                <b>{techName(meta, x.technology)}</b> — {x.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {rec.limitations.length ? (
        <div className="rb">
          <div className="rb-k">Ограничения</div>
          <ul>
            {rec.limitations.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {rec.risks.length ? (
        <div className="rb">
          <div className="rb-k">Риски</div>
          <ul className="risks">
            {rec.risks.map((r, i) => (
              <li key={i}>
                <span className={`lvl lvl-${r.level}`}>{r.level === 'high' ? 'высокий' : r.level === 'medium' ? 'средний' : 'низкий'}</span>
                <span>
                  <b>{r.title}.</b> {r.mitigation}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {rec.human_control ? (
        <div className="rb rb-hc">
          <IconPersonCheck size={16} />
          <div>
            <div className="rb-k">Контроль человека</div>
            <p>{rec.human_control}</p>
          </div>
        </div>
      ) : null}
      {rec.policy_note ? <p className="rb-policy">{rec.policy_note}</p> : null}
      {eh && (eh.processing_factor !== null || eh.waiting_factor !== null) ? (
        <div className="rb rb-hyp">
          <div className="rb-k">
            Гипотеза эффекта <span className="tag tag-hyp">гипотеза</span>
          </div>
          {facts && (isNum(eh.processing_min_after) || isNum(eh.gross_labor_saving_rub_per_month)) ? (
            <p className="hyp-line">
              {eh.processing_factor !== null && isNum(eh.processing_min_after) ? (
                <>
                  работа {minutes(facts.processing_min)} → <b>{minutes(eh.processing_min_after)}</b> мин
                </>
              ) : null}
              {eh.waiting_factor !== null && isNum(eh.waiting_min_after) ? (
                <>
                  {eh.processing_factor !== null ? ', ' : ''}ожидание {minutes(facts.waiting_min)} → <b>{minutes(eh.waiting_min_after)}</b> мин
                </>
              ) : null}
              {isNum(eh.gross_labor_saving_rub_per_month) && eh.gross_labor_saving_rub_per_month !== 0 ? (
                <>
                  , ≈ <b>{money(eh.gross_labor_saving_rub_per_month)} ₽/мес</b>
                </>
              ) : null}
            </p>
          ) : null}
          <ul>
            {eh.processing_factor !== null ? (
              <li>
                Активное время {factor(eh.processing_factor)}
                {eh.processing_assumption ? ` — ${eh.processing_assumption}` : ''}
              </li>
            ) : null}
            {eh.waiting_factor !== null ? (
              <li>
                Ожидание {factor(eh.waiting_factor)}
                {eh.waiting_assumption ? ` — ${eh.waiting_assumption}` : ''}
              </li>
            ) : null}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

const MODE_OPTS: { value: Mode; label: string }[] = [
  { value: 'unchanged', label: 'Без изменений' },
  { value: 'value', label: 'Значение' },
  { value: 'factor', label: 'Множитель' },
];

function Editor(p: Props) {
  const { view, meta, errors } = p;
  const s = view.step;
  const d = view.draft;
  const c = view.calc;
  const uid = useId();
  const manualOnly = s.automation_policy === 'manual_only';
  const allowed: readonly Technology[] = manualOnly ? ['manual', 'none'] : TECHNOLOGIES;
  const rec = view.analysis?.recommendation;

  const setTech = (v: string) => {
    if (!v) {
      p.onChange(undefined);
      return;
    }
    const t = v as Technology;
    const base: StepDraft = d ?? { technology: t, rationale: '', processing: emptyMetric(), waiting: emptyMetric(), human_control: '' };
    const next: StepDraft = { ...base, technology: t };
    if (!d && rec && rec.technology === t) next.rationale = rec.rationale;
    /* Технология выбрана вручную: черновик обоснования, чтобы пересчёт не блокировался пустым полем. */
    if (!next.rationale.trim()) next.rationale = RATIONALE_DRAFT;
    if (s.automation_policy === 'human_review' && !AUTOMATION_FREE.has(t) && !next.human_control && rec?.human_control) next.human_control = rec.human_control;
    p.onChange(next);
  };

  const setMetric = (field: 'processing' | 'waiting', m: MetricDraft) => {
    if (!d) return;
    p.onChange({ ...d, [field]: m });
  };

  const needHc = !!d && s.automation_policy === 'human_review' && !AUTOMATION_FREE.has(d.technology);
  const globalHere = view.globalFactor;

  return (
    <div className="editor">
      {errors.step ? (
        <div className="inline-err" role="alert">
          <IconAlert size={14} /> {errors.step}
        </div>
      ) : null}

      <Field
        label="Технология To-Be"
        htmlFor={`${uid}-tech`}
        error={errors.technology}
        hint={
          manualOnly
            ? 'Политика «только вручную»: выполнение этапа остаётся за человеком, поэтому доступны только «Ручная операция» и «Без изменений».'
            : undefined
        }
      >
        <select id={`${uid}-tech`} className="input" value={d?.technology ?? ''} onChange={(e) => setTech(e.target.value)}>
          <option value="">Не назначена — этап без изменений</option>
          {allowed.map((t) => (
            <option key={t} value={t}>
              {techName(meta, t)}
              {rec && rec.technology === t ? ' — рекомендована' : ''}
            </option>
          ))}
        </select>
      </Field>

      {d && meta.technologies[d.technology]?.description ? <TechInfo meta={meta} id={d.technology} /> : null}

      {d ? (
        <>
          <Field
            label="Обоснование выбора"
            htmlFor={`${uid}-rat`}
            error={errors.rationale}
            hint={d.rationale.trim() === RATIONALE_DRAFT ? 'Это черновик — замените своим обоснованием выбора технологии.' : undefined}
          >
            <textarea
              id={`${uid}-rat`}
              className="input"
              rows={2}
              maxLength={2000}
              value={d.rationale}
              onChange={(e) => p.onChange({ ...d, rationale: e.target.value })}
              placeholder="Почему эта технология подходит этапу"
            />
          </Field>

          <MetricEditor
            title="Активное время"
            uid={`${uid}-p`}
            base={s.processing_min}
            result={c?.to_be.processing_min}
            m={d.processing}
            onChange={(m) => setMetric('processing', m)}
            err={errors.processing}
            errA={errors.processing_assumption}
            disabledNote={globalHere && p.globalFactor !== null ? `Сейчас действует общий множитель ${factor(p.globalFactor)} из раздела «Расчёт». Отключите его, чтобы задать значение для этапа.` : undefined}
            note={manualOnly ? 'Этап только ручной: сокращать активное время нельзя — допустимо сохранить или увеличить.' : undefined}
            placeholderA="На чём основано изменение активного времени"
          />
          <MetricEditor
            title="Ожидание"
            uid={`${uid}-w`}
            base={s.waiting_min}
            result={c?.to_be.waiting_min}
            m={d.waiting}
            onChange={(m) => setMetric('waiting', m)}
            err={errors.waiting}
            errA={errors.waiting_assumption}
            note="Снижение ожидания — отдельная организационная гипотеза; оно не следует из автоматизации активной работы."
            placeholderA="Например: приоритизация очереди, SLA на взятие в работу"
          />

          {needHc || d.human_control ? (
            <Field
              label={
                <>
                  <IconPersonCheck size={14} /> Контроль человека{needHc ? ' (обязательно)' : ''}
                </>
              }
              htmlFor={`${uid}-hc`}
              error={errors.human_control}
              hint="Кто и как подтверждает результат до передачи дальше."
            >
              <textarea
                id={`${uid}-hc`}
                className="input"
                rows={2}
                maxLength={2000}
                value={d.human_control}
                onChange={(e) => p.onChange({ ...d, human_control: e.target.value })}
              />
            </Field>
          ) : null}
        </>
      ) : (
        <p className="muted small">Этап не входит в сценарий: в To-Be используются исходные значения. Выберите технологию или примите рекомендацию.</p>
      )}

      <div className="editor-actions">
        <button type="button" className="btn btn-primary btn-sm" onClick={p.onAccept} disabled={!p.suggested}>
          <IconApply />
          <span>Принять рекомендацию</span>
        </button>
        <button type="button" className="btn btn-sm" onClick={() => p.onChange(undefined)} disabled={!d}>
          <IconReset />
          <span>Сбросить этап</span>
        </button>
      </div>
    </div>
  );
}

function TechInfo({ meta, id }: { meta: MetaView; id: Technology }) {
  const t = meta.technologies[id];
  const fit = toList(t.suitable_when);
  const unfit = toList(t.not_suitable_when);
  return (
    <details className="techinfo">
      <summary>
        <span>{t.description}</span>
        {t.is_ai ? <span className="tag">ИИ-компонент</span> : null}
      </summary>
      {fit.length ? (
        <div className="rb">
          <div className="rb-k">Уместна, когда</div>
          <ul>
            {fit.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {unfit.length ? (
        <div className="rb">
          <div className="rb-k">Не подходит, когда</div>
          <ul>
            {unfit.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </details>
  );
}

function MetricEditor({
  title,
  uid,
  base,
  result,
  m,
  onChange,
  err,
  errA,
  note,
  disabledNote,
  placeholderA,
}: {
  title: string;
  uid: string;
  base: number;
  result: number | undefined;
  m: MetricDraft;
  onChange: (m: MetricDraft) => void;
  err?: string;
  errA?: string;
  note?: string;
  disabledNote?: string;
  placeholderA: string;
}) {
  return (
    <fieldset className="metric" disabled={!!disabledNote}>
      <legend className="metric-title">
        {title}
        <span className="metric-base">
          As-Is {minutes(base)} мин
          {result !== undefined ? (
            <>
              {' '}
              → To-Be <b>{minutes(result)}</b> мин <Diff from={base} to={result} />
            </>
          ) : null}
        </span>
      </legend>
      {disabledNote ? <div className="metric-note">{disabledNote}</div> : null}
      <Seg
        name={`${uid}-mode`}
        label={`${title}: способ изменения`}
        value={m.mode}
        options={MODE_OPTS}
        onChange={(mode) =>
          onChange({
            ...m,
            mode,
            input: mode === m.mode ? m.input : mode === 'factor' ? '1' : mode === 'value' ? String(base).replace('.', ',') : '',
            /* Своё время без объяснения блокировало бы пересчёт: подставляем редактируемый черновик допущения. */
            assumption: mode !== 'unchanged' && !m.assumption.trim() ? ASSUMPTION_DRAFT : m.assumption,
          })
        }
      />
      {m.mode !== 'unchanged' ? (
        <>
          <div className={`field${err ? ' field-invalid' : ''}`}>
            <label className="field-label" htmlFor={`${uid}-v`}>
              {m.mode === 'factor' ? 'Множитель к исходному As-Is' : 'Новое значение, мин'}
            </label>
            <div className="input-affix">
              {m.mode === 'factor' ? <span className="affix">×</span> : null}
              <input
                id={`${uid}-v`}
                className="input num"
                inputMode="decimal"
                value={m.input}
                onChange={(e) => onChange({ ...m, input: e.target.value, assumption: m.assumption.trim() ? m.assumption : ASSUMPTION_DRAFT })}
                aria-invalid={!!err}
              />
              {m.mode === 'value' ? <span className="affix">мин</span> : null}
            </div>
            {err ? <div className="field-error">{err}</div> : null}
          </div>
          <Field
            label="Объяснение допущения (обязательно)"
            htmlFor={`${uid}-a`}
            error={errA}
            hint={m.assumption.trim() === ASSUMPTION_DRAFT ? 'Это черновик допущения — замените его своим основанием: на чём основано новое время.' : undefined}
          >
            <textarea
              id={`${uid}-a`}
              className="input"
              rows={2}
              maxLength={2000}
              value={m.assumption}
              placeholder={placeholderA}
              onChange={(e) => onChange({ ...m, assumption: e.target.value })}
            />
          </Field>
        </>
      ) : null}
      {note ? <div className="metric-note">{note}</div> : null}
    </fieldset>
  );
}
