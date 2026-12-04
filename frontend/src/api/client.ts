import type {
  AiDraftResponse,
  AiExplainResponse,
  AiStatusResponse,
  AnalyzeResponse,
  ApiErrorItem,
  CalculateResponse,
  CsvImportRequest,
  CsvImportResponse,
  EconomicsRequest,
  EconomicsResponse,
  HealthResponse,
  MetaResponse,
  RestructureOperation,
  RestructureResponse,
  RestructureSuggestResponse,
  SampleInfo,
  Scenario,
  SelfCheckResponse,
  ScenarioValidateResponse,
  Settings,
  ValidateProcessResponse,
} from './types';

const BASE = '/api/v1';

export type ApiFailureKind = 'network' | 'validation' | 'http' | 'aborted';

export class ApiFailure extends Error {
  readonly kind: ApiFailureKind;
  readonly status: number;
  readonly errors: ApiErrorItem[];

  constructor(kind: ApiFailureKind, status: number, errors: ApiErrorItem[], message?: string) {
    super(message ?? errors[0]?.message ?? 'Ошибка запроса');
    this.kind = kind;
    this.status = status;
    this.errors = errors;
  }
}

export function isAbort(e: unknown): boolean {
  return e instanceof ApiFailure && e.kind === 'aborted';
}

function statusMessage(status: number): string {
  if (status === 413) return 'Файл слишком большой: сервер принимает не более 256 КБ.';
  if (status === 429) return 'Слишком много запросов подряд. Подождите несколько секунд и повторите.';
  if (status === 404) return 'Сервер не знает этот адрес API. Возможно, запущена старая версия бэкенда.';
  if (status >= 500) return 'Внутренняя ошибка сервера. Повторите запрос; если ошибка повторяется — проверьте журнал сервера.';
  return `Сервер ответил кодом ${status}.`;
}

function asErrorList(body: unknown): ApiErrorItem[] | null {
  if (!body || typeof body !== 'object') return null;
  const errs = (body as { errors?: unknown }).errors;
  if (!Array.isArray(errs)) return null;
  return errs
    .filter((e): e is Record<string, unknown> => !!e && typeof e === 'object')
    .map((e) => ({
      code: String(e.code ?? 'error'),
      path: String(e.path ?? ''),
      message: String(e.message ?? ''),
      hint: e.hint == null ? undefined : String(e.hint),
    }));
}

async function request<T>(method: 'GET' | 'POST', path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: body === undefined ? { Accept: 'application/json' } : { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      credentials: 'omit',
      cache: 'no-store',
    });
  } catch (e) {
    if (signal?.aborted || (e instanceof DOMException && e.name === 'AbortError')) {
      throw new ApiFailure('aborted', 0, []);
    }
    throw new ApiFailure('network', 0, [], 'Сервер анализа недоступен. Проверьте, что бэкенд запущен, и повторите.');
  }

  let data: unknown = null;
  const text = await res.text().catch(() => '');
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!res.ok || (data && typeof data === 'object' && (data as { ok?: unknown }).ok === false)) {
    const list = asErrorList(data);
    if (list && list.length) {
      throw new ApiFailure(res.status === 422 || res.status === 400 ? 'validation' : 'http', res.status, list);
    }
    throw new ApiFailure('http', res.status, [{ code: `http.${res.status}`, path: '', message: statusMessage(res.status) }]);
  }
  if (data === null) {
    throw new ApiFailure('http', res.status, [{ code: 'http.bad_json', path: '', message: 'Сервер вернул ответ, который не удалось прочитать.' }]);
  }
  return data as T;
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>('GET', '/health', undefined, signal),
  meta: (signal?: AbortSignal) => request<MetaResponse>('GET', '/meta', undefined, signal),
  samples: async (signal?: AbortSignal): Promise<SampleInfo[]> => {
    const r = await request<unknown>('GET', '/samples', undefined, signal);
    if (Array.isArray(r)) return r as SampleInfo[];
    const inner = (r as { samples?: unknown; items?: unknown }).samples ?? (r as { items?: unknown }).items;
    return Array.isArray(inner) ? (inner as SampleInfo[]) : [];
  },
  sample: (id: string, signal?: AbortSignal) => request<unknown>('GET', `/samples/${encodeURIComponent(id)}`, undefined, signal),
  sampleScenario: (id: string, signal?: AbortSignal) =>
    request<unknown>('GET', `/samples/${encodeURIComponent(id)}/scenario`, undefined, signal),
  validateProcess: (process: unknown, signal?: AbortSignal) =>
    request<ValidateProcessResponse>('POST', '/process/validate', { process }, signal),
  analyze: (process: unknown, settings: Settings | undefined, signal?: AbortSignal) =>
    request<AnalyzeResponse>('POST', '/analyze', settings ? { process, settings } : { process }, signal),
  validateScenario: (process: unknown, scenario: unknown, signal?: AbortSignal) =>
    request<ScenarioValidateResponse>('POST', '/scenario/validate', { process, scenario }, signal),
  calculate: (process: unknown, scenario: Scenario | null, signal?: AbortSignal) =>
    request<CalculateResponse>('POST', '/calculate', { process, scenario }, signal),
  importCsv: (body: CsvImportRequest, signal?: AbortSignal) => request<CsvImportResponse>('POST', '/import/csv', body, signal),
  /* Дополнительные модели */
  selfcheck: (signal?: AbortSignal) => request<SelfCheckResponse>('GET', '/selfcheck', undefined, signal),
  economics: (body: EconomicsRequest, signal?: AbortSignal) => request<EconomicsResponse>('POST', '/economics', body, signal),
  restructureSuggest: (process: unknown, signal?: AbortSignal) =>
    request<RestructureSuggestResponse>('POST', '/restructure/suggest', { process }, signal),
  restructure: (process: unknown, operations: RestructureOperation[], signal?: AbortSignal) =>
    request<RestructureResponse>('POST', '/restructure', { process, operations }, signal),
  /* Слой генеративной модели под контролем движка */
  aiStatus: (signal?: AbortSignal) => request<AiStatusResponse>('GET', '/ai/status', undefined, signal),
  aiTextToProcess: (text: string, signal?: AbortSignal) => request<AiDraftResponse>('POST', '/ai/text-to-process', { text }, signal),
  aiExplain: (body: { process: unknown; analysis?: unknown; question?: string | null; step_id?: string | null }, signal?: AbortSignal) =>
    request<AiExplainResponse>('POST', '/ai/explain', body, signal),
};

/** Ошибку запроса — в список для ErrorList. */
export function failureList(e: unknown) {
  if (e instanceof ApiFailure) return e.errors.length ? e.errors : [{ code: e.kind, path: '', message: e.message }];
  return [{ code: 'error', path: '', message: e instanceof Error ? e.message : String(e) }];
}

/** Сервер вернул процесс-обёртку {process: …} или сам процесс — берём сам процесс. */
export function unwrapProcess(x: unknown): unknown {
  if (x && typeof x === 'object' && 'process' in x && !('steps' in x)) {
    return (x as { process: unknown }).process;
  }
  return x;
}

export function unwrapScenario(x: unknown): unknown {
  if (x && typeof x === 'object' && 'scenario' in x && !('step_overrides' in x)) {
    return (x as { scenario: unknown }).scenario;
  }
  return x;
}
