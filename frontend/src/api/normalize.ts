import { dict } from '../lib/dict';
import type { Engine, MetaFormula, MetaResponse, MetaTechnology, MetaThreshold, Technology } from './types';

/** Нормализованный справочник, удобный для интерфейса. */
export interface MetaView {
  technologies: Record<string, MetaTechnology>;
  actionTypes: Record<string, string>;
  policies: Record<string, string>;
  thresholds: MetaThreshold[];
  formulas: MetaFormula[];
  engine: Engine;
}

/* Подписи по умолчанию — только для отображения, если сервер не прислал названия. */
const FALLBACK_TECH: Record<string, string> = {
  manual: 'Ручная операция',
  none: 'Без изменений',
  rules_api: 'Правила и API',
  rpa: 'RPA',
  classic_ml: 'Классическое ML',
  ocr_llm_human_review: 'OCR/LLM с проверкой человеком',
  llm_assistant: 'LLM-помощник',
  template_automation: 'Шаблонная автоматизация',
};

const FALLBACK_ACTION: Record<string, string> = {
  data_entry: 'Ввод данных',
  document_analysis: 'Анализ документов',
  rule_check: 'Проверка по правилам',
  data_lookup: 'Поиск данных',
  expert_judgment: 'Экспертное решение',
  approval: 'Согласование',
  notification: 'Уведомление',
  reporting: 'Отчётность',
  other: 'Другое',
};

const FALLBACK_POLICY: Record<string, string> = {
  allow: 'Автоматизация допустима',
  human_review: 'Проверка человеком',
  manual_only: 'Только вручную',
};

const FALLBACK_ENGINE: Engine = {
  mode: 'rules',
  llm_used: false,
  disclosure: 'Анализ выполняется детерминированными правилами с раскрытыми порогами; языковые модели не используются.',
};

function namedMap(src: unknown, fallback: Record<string, string>): Record<string, string> {
  /* Без прототипа: неизвестный ключ вроде «constructor» не должен находить свойства Object. */
  const out = dict(fallback);
  if (Array.isArray(src)) {
    for (const it of src) {
      if (it && typeof it === 'object' && 'id' in it) {
        const o = it as { id: unknown; name?: unknown; title?: unknown };
        out[String(o.id)] = String(o.name ?? o.title ?? out[String(o.id)] ?? o.id);
      }
    }
  } else if (src && typeof src === 'object') {
    for (const [k, v] of Object.entries(src as Record<string, unknown>)) {
      if (typeof v === 'string') out[k] = v;
      else if (v && typeof v === 'object') {
        const o = v as { name?: unknown; title?: unknown };
        out[k] = String(o.name ?? o.title ?? out[k] ?? k);
      }
    }
  }
  return out;
}

function techMap(src: unknown): Record<string, MetaTechnology> {
  const out = dict<MetaTechnology>();
  for (const [id, name] of Object.entries(FALLBACK_TECH)) out[id] = { id: id as Technology, name };
  const put = (id: string, v: Record<string, unknown>) => {
    out[id] = {
      ...(v as unknown as MetaTechnology),
      id: id as Technology,
      name: String(v.name ?? v.title ?? out[id]?.name ?? id),
    };
  };
  if (Array.isArray(src)) {
    for (const it of src) if (it && typeof it === 'object' && 'id' in it) put(String((it as { id: unknown }).id), it as Record<string, unknown>);
  } else if (src && typeof src === 'object') {
    for (const [k, v] of Object.entries(src as Record<string, unknown>)) if (v && typeof v === 'object') put(k, v as Record<string, unknown>);
  }
  return out;
}

function thresholdList(src: unknown): MetaThreshold[] {
  const out: MetaThreshold[] = [];
  const num = (x: unknown): number | undefined => (typeof x === 'number' && Number.isFinite(x) ? x : undefined);
  const fromObj = (key: string, o: Record<string, unknown>): MetaThreshold => {
    const range = Array.isArray(o.range) ? (o.range as unknown[]) : undefined;
    return {
      key,
      default: num(o.default) ?? num(o.value) ?? 0,
      title: o.title == null ? (o.name == null ? undefined : String(o.name)) : String(o.title),
      description: o.description == null ? undefined : String(o.description),
      min: num(o.min) ?? num(o.minimum) ?? (range ? num(range[0]) : undefined),
      max: num(o.max) ?? num(o.maximum) ?? (range ? num(range[1]) : undefined),
      step: num(o.step),
      unit: o.unit == null ? undefined : String(o.unit),
    };
  };
  if (Array.isArray(src)) {
    for (const it of src) {
      if (it && typeof it === 'object') {
        const o = it as Record<string, unknown>;
        const key = String(o.key ?? o.id ?? '');
        if (key) out.push(fromObj(key, o));
      }
    }
  } else if (src && typeof src === 'object') {
    for (const [k, v] of Object.entries(src as Record<string, unknown>)) {
      if (typeof v === 'number') out.push({ key: k, default: v });
      else if (v && typeof v === 'object') out.push(fromObj(k, v as Record<string, unknown>));
    }
  }
  return out;
}

function formulaList(src: unknown): MetaFormula[] {
  if (Array.isArray(src)) {
    return src
      .filter((x): x is Record<string, unknown> => !!x && typeof x === 'object')
      .map((x) => ({ id: String(x.id ?? ''), title: x.title == null ? undefined : String(x.title), expression: String(x.expression ?? x.text ?? '') }));
  }
  if (src && typeof src === 'object') {
    return Object.entries(src as Record<string, unknown>).map(([id, v]) => ({ id, expression: String(v) }));
  }
  return [];
}

export function normalizeMeta(m: MetaResponse | null): MetaView {
  if (!m) {
    return {
      technologies: techMap(null),
      actionTypes: { ...FALLBACK_ACTION },
      policies: { ...FALLBACK_POLICY },
      thresholds: [],
      formulas: [],
      engine: FALLBACK_ENGINE,
    };
  }
  return {
    technologies: techMap(m.technologies),
    actionTypes: namedMap(m.action_types, FALLBACK_ACTION),
    policies: namedMap(m.policies ?? m.automation_policies, FALLBACK_POLICY),
    thresholds: thresholdList(m.settings ?? m.thresholds).map((t) => ({ ...t, title: t.title ?? THRESHOLD_TITLE[t.key] })),
    formulas: formulaList(m.formulas),
    engine: m.engine ?? FALLBACK_ENGINE,
  };
}

export function techName(meta: MetaView, id: string | null | undefined): string {
  if (!id) return 'Не назначена';
  return meta.technologies[id]?.name ?? id;
}

export function toList(x: unknown): string[] {
  if (!x) return [];
  return Array.isArray(x) ? x.map(String) : [String(x)];
}

export const THRESHOLD_TITLE: Record<string, string> = {
  min_processing_min: 'Мин. активное время этапа, мин',
  min_monthly_hours: 'Мин. трудозатраты этапа, ч/мес',
  high_active_share_pct: 'Крупная доля активного времени, %',
  min_waiting_min: 'Мин. ожидание узкого места, мин',
  high_waiting_share_pct: 'Крупная доля ожидания, %',
  high_wait_to_work_ratio: 'Ожидание / работа, раз',
  error_rate_medium: 'Заметная доля ошибок (0–1)',
  error_rate_high: 'Высокая доля ошибок (0–1)',
};

export const SIGNAL_SHORT: Record<string, string> = {
  routine_manual_work: 'Рутина',
  high_active_share: 'Доля работы',
  waiting_bottleneck: 'Ожидание',
  high_error_rate: 'Ошибки',
};

export const KIND_LABEL: Record<string, string> = {
  automate: 'Автоматизация',
  assist: 'Поддержка с контролем человека',
  organizational: 'Организационная мера',
  keep: 'Оставить как есть',
};
