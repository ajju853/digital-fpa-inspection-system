import { useQuery } from '@tanstack/react-query';
import { ApiError, api, tokenStore } from '../api';

/* Digital FPA AI Copilot — typed client for /api/v1/ai/* (blueprint
   pp.4/5/8/10). Draft-only: nothing here mutates quality records.
   The only POSTs are chat/draft generation, thumbs feedback, and the
   QM/Admin outbox reindex. AI_ENABLED=0 (or Ollama down) surfaces as
   503 and every trigger hides — core FPA never depends on this file. */

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api/v1';

/* ---------------- types ---------------- */

export type AiLanguage = 'en' | 'hi' | 'mr';

export interface AiCitation {
  /** Server tag, e.g. "SRC-1". */
  id: string;
  title: string;
  subtitle?: string | null;
  /** VERIFIED | CURRENT | REF | … (display only). */
  badge?: string | null;
  /** Internal route only — sanitised by internalRoute() before use. */
  route?: string | null;
  sourceType?: string | null;
  revision?: string | null;
}

export interface AiHealth {
  enabled: boolean;
  /** Ollama reachable + model present. */
  healthy: boolean;
  model: string | null;
  embedModel: string | null;
  indexedDocs: number | null;
  /** RBAC-permitted is_current docs in scope, when the backend sends it. */
  scopeDocs: number | null;
  scopeLabel: string | null;
  raw: Record<string, unknown>;
}

export interface AiChatRequest {
  query: string;
  language?: AiLanguage;
  context?: {
    route?: string;
    machine_code?: string | null;
    part_number?: string | null;
    revision?: string | null;
    inspection_id?: string | null;
    ncr_id?: string | null;
  };
}

export interface AiChatResult {
  text: string;
  citations: AiCitation[];
  refused: boolean;
  interactionId: string | null;
  model: string | null;
  latencyMs: number | null;
}

export interface AiStreamHandlers {
  onToken?: (delta: string, full: string) => void;
  onCitations?: (citations: AiCitation[]) => void;
}

export interface Ncr5WhyDraft {
  whys: string[];
  citations: AiCitation[];
  similarCount: number | null;
  refused: boolean;
  message: string | null;
  interactionId: string | null;
}

export interface AiDraftResult {
  text: string;
  citations: AiCitation[];
  refused: boolean;
  interactionId: string | null;
  stats: Record<string, unknown> | null;
  /** SCAR triage: reply sections the backend found missing. */
  missingItems?: string[];
}

export interface AiCorpus { name: string; status: string; docs: number | null }
export interface AiInteractionMeta {
  at: string | null; user: string | null; mode: string | null;
  citations: number | null; latencyMs: number | null; outcome: string | null;
}
export interface AiAdminStatus {
  enabled: boolean;
  healthy: boolean;
  model: string | null;
  indexedDocs: number | null;
  pending: number | null;
  failed: number | null;
  /** null => render "No Data", never a fake 0%. */
  refusalRate: number | null;
  queries: number | null;
  corpora: AiCorpus[];
  recent: AiInteractionMeta[];
}

/** The 6 blueprint UI states (p.8). */
export type CopilotState =
  | 'idle' | 'streaming' | 'grounded' | 'refusal' | 'disabled' | 'rate_limited';

/* ---------------- normalisation (tolerant of backend aliases) ---------------- */

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' ? (v as Rec) : {});
const str = (...vs: unknown[]): string | null => {
  for (const v of vs) if (typeof v === 'string' && v.trim()) return v;
  return null;
};
const num = (...vs: unknown[]): number | null => {
  for (const v of vs) if (typeof v === 'number' && Number.isFinite(v)) return v;
  return null;
};
const bool = (...vs: unknown[]): boolean | null => {
  for (const v of vs) {
    if (typeof v === 'boolean') return v;
    if (v === 1 || v === '1' || v === 'true') return true;
    if (v === 0 || v === '0' || v === 'false') return false;
  }
  return null;
};

export function normalizeCitation(v: unknown, index: number): AiCitation {
  const r = rec(v);
  const id = str(r.id, r.tag, r.src, r.citation_id) ?? `SRC-${index + 1}`;
  return {
    id: id.replace(/^\[|\]$/g, ''),
    title: str(r.title, r.doc_title, r.name, r.document, r.source_id) ?? id,
    subtitle: str(r.subtitle, r.section, r.section_ref, r.detail, r.snippet),
    badge: str(r.badge, r.status, r.rev_status),
    route: str(r.internal_route, r.route, r.url, r.link, r.href),
    sourceType: str(r.source_type, r.type),
    revision: str(r.revision, r.rev, r.rev_code),
  };
}
export const normalizeCitations = (v: unknown): AiCitation[] =>
  (Array.isArray(v) ? v : []).map(normalizeCitation);

export function normalizeHealth(v: unknown): AiHealth {
  const r = rec(v);
  const enabled = bool(r.enabled, r.ai_enabled, r.flag, r.aiEnabled) ?? true;
  const status = str(r.status, r.state, r.ollama)?.toLowerCase();
  const healthy = bool(r.healthy, r.ollama_reachable, r.ollama_ok, r.reachable)
    ?? (status ? ['ok', 'healthy', 'ready', 'up'].includes(status) : enabled);
  return {
    enabled,
    healthy: enabled && healthy,
    model: str(r.model, r.chat_model, r.ai_chat_model),
    embedModel: str(r.embed_model, r.ai_embed_model),
    indexedDocs: num(r.indexed_documents_current, r.indexed_docs, r.doc_count, r.documents, r.indexed),
    scopeDocs: num(r.scope_docs, r.current_docs, r.permitted_docs, r.docs_in_scope),
    scopeLabel: str(r.scope, r.scope_label),
    raw: r,
  };
}

export function normalizeAdminStatus(v: unknown): AiAdminStatus {
  const r = rec(v);
  const h = normalizeHealth(v);
  const corporaRaw = Array.isArray(r.corpora) ? r.corpora : [];
  const recentRaw = Array.isArray(r.recent_interactions) ? r.recent_interactions
    : Array.isArray(r.recent) ? r.recent : [];
  const queries = num(r.queries, r.query_count, r.total_queries, r.interactions);
  let refusalRate = num(r.refusal_rate, r.refusalRate);
  if (refusalRate !== null && refusalRate > 1) refusalRate /= 100;
  // Honest metrics: no queries yet => No Data, even if backend sends 0.
  if (queries === 0) refusalRate = null;
  return {
    enabled: h.enabled,
    healthy: h.healthy,
    model: h.model,
    indexedDocs: h.indexedDocs,
    pending: num(r.pending, r.outbox_pending, r.pending_outbox, rec(r.outbox).pending),
    failed: num(r.failed, r.outbox_failed, rec(r.outbox).failed),
    refusalRate,
    queries,
    corpora: corporaRaw.map((c) => {
      const cr = rec(c);
      return {
        name: str(cr.name, cr.label, cr.corpus) ?? 'Corpus',
        status: str(cr.status, cr.state) ?? (bool(cr.enabled, cr.on) ? 'ON' : 'OFF'),
        docs: num(cr.docs, cr.doc_count, cr.count),
      };
    }),
    // Audit summary metadata only — never prompt/answer contents.
    recent: recentRaw.slice(0, 8).map((c) => {
      const cr = rec(c);
      return {
        at: str(cr.at, cr.created_at, cr.time, cr.timestamp),
        user: str(cr.user, cr.username, cr.user_label),
        mode: str(cr.mode, cr.kind),
        citations: num(cr.citations, cr.cite_count, cr.cited_count),
        latencyMs: num(cr.latency_ms, cr.latencyMs),
        outcome: str(cr.outcome, cr.status, bool(cr.refused) ? 'REFUSED' : null),
      };
    }),
  };
}

/* ---------------- internal-route guard ---------------- */

const INTERNAL_PREFIXES = [
  '/dashboard', '/reviews', '/inspections', '/containment', '/ncr',
  '/patrol', '/changeover', '/suppliers', '/iqc', '/machines', '/parts',
  '/golden-samples', '/templates', '/grades', '/reports', '/intelligence',
  '/gauges', '/notifications',
];

/** Evidence links resolve strictly to internal routes (blueprint p.3).
 * Anything external / protocol-relative / off-allowlist => null
 * (card renders non-clickable). /tv is deliberately not allowlisted. */
export function internalRoute(route: string | null | undefined): string | null {
  if (!route) return null;
  const r = route.trim();
  if (!r.startsWith('/') || r.startsWith('//') || r.includes('://')
      || r.includes('\\') || /[\s<>"']/.test(r)) return null;
  const path = r.split(/[?#]/)[0];
  if (!INTERNAL_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`))) {
    return null;
  }
  // Legacy citation routes stored in the index before the extractor
  // fix match no App.tsx route (catch-all redirect home). Map them to
  // the registered landing pages until a reindex rewrites them.
  const suffix = r.slice(path.length);
  if (/^\/ncr\/[^/]+$/.test(path)) return `/ncr${suffix}`;
  if (/^\/suppliers\/scars(\/.*)?$/.test(path)) return `/suppliers/reports${suffix}`;
  if (path === '/suppliers/grn') return `/suppliers${suffix}`;
  return r;
}

/* ---------------- draft-note insertion (never auto-submit) ---------------- */

/** Append draft below any existing human text; never replaces it. */
export function insertDraftNoteValue(existing: string, draft: string): string {
  const d = draft.trim();
  if (!d) return existing;
  if (!existing.trim()) return d;
  return `${existing.replace(/\s+$/, '')}\n\n${d}`;
}

/** Find the page's remarks/note field (outside the drawer) and insert
 * the draft for human edit. Sets the value only — dispatches input so
 * React controlled fields update — and NEVER submits/saves anything.
 * Returns false when no field exists (caller falls back to Copy). */
export function insertDraftIntoPage(draft: string, doc: Document = document): boolean {
  const fields = Array.from(doc.querySelectorAll<HTMLTextAreaElement | HTMLInputElement>(
    'textarea:not([disabled]), input[type="text"]:not([disabled])'))
    .filter((el) => !el.closest('[data-ai-copilot]') && el.offsetParent !== null);
  const score = (el: HTMLElement) => {
    const key = `${el.id} ${el.getAttribute('name') ?? ''} ${el.getAttribute('placeholder') ?? ''}`.toLowerCase();
    if (el.hasAttribute('data-ai-draft-target')) return 100;
    if (/remark|note|comment/.test(key)) return 50;
    if (/why|root|cause|containment|preventive|summary|description|problem/.test(key)) return 30;
    return el.tagName === 'TEXTAREA' ? 10 : 1;
  };
  const target = fields.sort((a, b) => score(b) - score(a))[0];
  if (!target) return false;
  const proto = target.tagName === 'TEXTAREA'
    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  const next = insertDraftNoteValue(target.value, draft);
  if (setter) setter.call(target, next); else target.value = next;
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new Event('change', { bubbles: true }));
  target.focus();
  return true;
}

/* ---------------- SSE parsing ---------------- */

export interface SseEvent { event: string; data: string }

/** Incremental SSE frame parser: feed decoded chunks, get whole events.
 * Tolerates \n and \r\n, comments (":"), multi-line data. */
const MAX_SSE_BUFFER = 1_000_000; // bound memory on a broken/hostile stream

export function createSseParser(onEvent: (e: SseEvent) => void) {
  let buf = '';
  const flushFrame = (frame: string) => {
    let event = 'message';
    const data: string[] = [];
    for (const line of frame.split(/\r\n|\r|\n/)) {
      if (!line || line.startsWith(':')) continue;
      const i = line.indexOf(':');
      const field = i === -1 ? line : line.slice(0, i);
      const value = i === -1 ? '' : line.slice(i + 1).replace(/^ /, '');
      if (field === 'event') event = value;
      else if (field === 'data') data.push(value);
    }
    if (data.length) onEvent({ event, data: data.join('\n') });
  };
  return {
    push(chunk: string) {
      buf += chunk;
      if (buf.length > MAX_SSE_BUFFER) {
        throw new ApiError(502, 'AI_STREAM_TOO_LARGE', 'AI stream exceeded safe size.');
      }
      let m: RegExpExecArray | null;
      while ((m = /(?:\r\n|\r|\n)(?:\r\n|\r|\n)/.exec(buf)) !== null) {
        flushFrame(buf.slice(0, m.index));
        buf = buf.slice(m.index + m[0].length);
      }
    },
    end() { if (buf.trim()) flushFrame(buf); buf = ''; },
  };
}

const REFUSAL_RE = /INSUFFICIENT_EVIDENCE|no (current )?(approved )?(sop|evidence|data)|cannot answer reliably/i;

/** Fold one SSE event into the accumulating chat result. Pure + tested. */
export function applyStreamEvent(
  acc: AiChatResult, e: SseEvent,
): AiChatResult {
  if (e.data === '[DONE]') return acc;
  let payload: unknown;
  try { payload = JSON.parse(e.data); } catch { payload = null; }
  if (payload === null) {
    // Plain-text token frame.
    return { ...acc, text: acc.text + e.data };
  }
  const r = rec(payload);
  const citations = normalizeCitations(r.citations ?? r.sources ?? r.evidence);
  const delta = str(r.delta, r.token, r.text_delta)
    ?? (e.event === 'token' || e.event === 'delta' ? str(r.text, r.content) : null);
  const fullText = e.event === 'done' || e.event === 'final' || e.event === 'answer'
    ? str(r.answer, r.text, r.content) : null;
  const refused = bool(r.refused, r.refusal) ?? (e.event === 'refusal' ? true : null);
  return {
    text: fullText ?? (delta ? acc.text + delta : acc.text),
    citations: citations.length ? citations : acc.citations,
    refused: refused ?? acc.refused,
    interactionId: str(r.interaction_id, r.interactionId, r.id) ?? acc.interactionId,
    model: str(r.model) ?? acc.model,
    latencyMs: num(r.latency_ms, r.latencyMs) ?? acc.latencyMs,
  };
}

export function classifyChatResult(r: AiChatResult): 'grounded' | 'refusal' {
  if (r.refused || REFUSAL_RE.test(r.text)) return 'refusal';
  return 'grounded';
}

/** Map a failure to a blueprint state. User Stop (AbortError with the
 * caller's own signal) is handled by the drawer, not here. */
export function stateForError(err: unknown): CopilotState {
  if (err instanceof ApiError) {
    if (err.status === 503) return 'disabled';
    if (err.status === 429 || err.status === 408 || err.status === 504
        || err.code === 'TIMEOUT') return 'rate_limited';
  }
  if (err instanceof Error && /timed? ?out/i.test(err.message)) return 'rate_limited';
  return 'rate_limited';
}

/* ---------------- endpoints ---------------- */

export async function fetchAiHealth(): Promise<AiHealth> {
  return normalizeHealth(await api<unknown>('/ai/health', { retry: false, timeoutMs: 8_000 }));
}

/** Shared health gate. Any failure (503 disabled, 404 not deployed,
 * network) => enabled:false so triggers hide cleanly, zero dead UI.
 * Never called from /tv (Shell-only mount). */
export function useAiHealth(enabled = true) {
  const q = useQuery({
    queryKey: ['ai-health'],
    queryFn: fetchAiHealth,
    enabled,
    retry: false,
    staleTime: 60_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: false,
  });
  return {
    health: q.data ?? null,
    aiEnabled: !!q.data?.enabled,
    loading: q.isLoading,
    refetch: q.refetch,
  };
}

async function parseAiError(res: Response): Promise<ApiError> {
  let code = 'AI_ERROR';
  let message = res.status === 503
    ? 'Copilot paused / offline — inspections work normally.'
    : res.status === 429
      ? 'Too many AI requests. Wait a moment and retry.'
      : `AI request failed (${res.status}).`;
  try {
    const body = await res.json();
    const e = rec(body).error ? rec(rec(body).error) : rec(body);
    code = str(e.code) ?? code;
    const m = str(e.message, e.detail);
    if (m && m.length < 300) message = m;
  } catch { /* non-JSON */ }
  const retryAfter = Number(res.headers.get('retry-after'));
  return new ApiError(res.status, code, message,
    Number.isFinite(retryAfter) && retryAfter > 0 ? { retryAfterSec: retryAfter } : undefined);
}

/** POST /ai/chat as SSE. Caller owns the AbortController (Stop button);
 * an internal timeout (default 90s) aborts separately and is reported
 * as TIMEOUT so the drawer can show the 429/timeout state, while a
 * user Stop rethrows the AbortError untouched. */
export async function streamAiChat(
  req: AiChatRequest,
  handlers: AiStreamHandlers = {},
  signal?: AbortSignal,
  timeoutMs = 90_000,
  idleTimeoutMs = 30_000,
): Promise<AiChatResult> {
  // No automatic reconnect/retry: POST /chat starts model work and is
  // not safely replayable without a server idempotency/resume contract.
  // The drawer offers explicit user Retry with the question preserved.
  const ctrl = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs);
  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  const armIdle = () => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => { timedOut = true; ctrl.abort(); }, idleTimeoutMs);
  };
  const onCallerAbort = () => ctrl.abort();
  signal?.addEventListener('abort', onCallerAbort, { once: true });
  if (signal?.aborted) ctrl.abort();
  try {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json', Accept: 'text/event-stream',
    };
    if (tokenStore.access) headers.Authorization = `Bearer ${tokenStore.access}`;
    let res: Response;
    try {
      res = await fetch(`${BASE}/ai/chat`, {
        method: 'POST', headers, credentials: 'same-origin',
        body: JSON.stringify({ message: req.query, language: req.language }), signal: ctrl.signal,
      });
    } catch (err) {
      if (timedOut) throw new ApiError(408, 'TIMEOUT', 'Request timed out.');
      throw err;
    }
    if (!res.ok) throw await parseAiError(res);
    if (res.status === 204) {
      throw new ApiError(503, 'AI_DISABLED', 'Copilot paused / offline — inspections work normally.');
    }
    let acc: AiChatResult = {
      text: '', citations: [], refused: false,
      interactionId: null, model: null, latencyMs: null,
    };
    const emit = (e: SseEvent) => {
      // A 200 stream can still fail mid-flight: error/failed events are
      // terminal, never rendered as a grounded answer.
      if (e.event === 'error' || e.event === 'failed') {
        let status = 502; let message = 'AI stream failed. Retry the question.';
        try {
          const r = rec(JSON.parse(e.data));
          status = num(r.status) ?? status;
          message = str(r.message, rec(r.error).message) ?? message;
        } catch { /* keep defaults */ }
        throw new ApiError(status, 'AI_STREAM_ERROR', message.slice(0, 300));
      }
      const prev = acc;
      acc = applyStreamEvent(acc, e);
      if (acc.text !== prev.text) {
        handlers.onToken?.(acc.text.slice(prev.text.length), acc.text);
      }
      if (acc.citations !== prev.citations) handlers.onCitations?.(acc.citations);
    };
    const ctype = res.headers.get('content-type') ?? '';
    if (ctype && !ctype.includes('text/event-stream')
        && !ctype.includes('application/json')) {
      throw new ApiError(502, 'AI_BAD_CONTENT_TYPE',
        'AI service returned an unexpected response. Retry the question.');
    }
    if (!res.body || ctype.includes('application/json')) {
      // Non-streaming fallback (mock / proxy buffering): one JSON answer.
      const body = rec(await res.json().catch(() => ({})));
      acc = applyStreamEvent(acc, { event: 'done', data: JSON.stringify(body) });
      if (acc.text) handlers.onToken?.(acc.text, acc.text);
      if (acc.citations.length) handlers.onCitations?.(acc.citations);
      return acc;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    const parser = createSseParser(emit);
    armIdle();
    try {
      for (;;) {
        let chunk: ReadableStreamReadResult<Uint8Array>;
        try {
          chunk = await reader.read();
        } catch (err) {
          if (timedOut) throw new ApiError(408, 'TIMEOUT', 'Request timed out.');
          throw err;
        }
        if (chunk.done) break;
        armIdle(); // progress resets the idle budget, not the total
        parser.push(decoder.decode(chunk.value, { stream: true }));
      }
      parser.push(decoder.decode());
      parser.end();
    } finally {
      clearTimeout(idleTimer);
      reader.cancel().catch(() => { /* already closed/aborted */ });
    }
    if (!acc.text.trim() && !acc.refused) {
      // Stream closed without a usable answer: broken, not grounded.
      throw new ApiError(502, 'AI_EMPTY_STREAM',
        'AI returned an empty response. Retry the question.');
    }
    return acc;
  } finally {
    clearTimeout(timer);
    clearTimeout(idleTimer);
    signal?.removeEventListener('abort', onCallerAbort);
  }
}

export async function draftNcr5Why(ncrId: string): Promise<Ncr5WhyDraft> {
  const r = rec(await api<unknown>('/ai/draft/ncr-5why', {
    method: 'POST', body: { ncr_id: ncrId }, timeoutMs: 90_000,
  }));
  const rawWhys = Array.isArray(r.whys) ? r.whys
    : Array.isArray(r.five_whys) ? r.five_whys
    : Array.isArray(r.draft) ? r.draft : [];
  const whys = rawWhys.map((w) => {
    if (typeof w === 'string') return w;
    const wr = rec(w);
    return str(wr.answer, wr.text, wr.why) ?? '';
  }).filter(Boolean).slice(0, 5);
  const text = str(r.text, r.answer, r.draft_text);
  return {
    whys: whys.length ? whys : (text ? [text] : []),
    citations: normalizeCitations(r.citations ?? r.sources ?? r.evidence),
    similarCount: num(r.similar_count, r.similar_ncrs, r.similar),
    refused: (bool(r.refused, r.refusal) ?? false)
      || r.evidence_status === 'INSUFFICIENT_EVIDENCE',
    message: str(r.message),
    interactionId: str(r.interaction_id, r.id),
  };
}

export async function draftShiftBrief(payload: {
  shift?: string; language?: AiLanguage;
} = {}): Promise<AiDraftResult> {
  const r = rec(await api<unknown>('/ai/draft/shift-brief', {
    method: 'POST', timeoutMs: 90_000,
    body: { shift_label: payload.shift, language: payload.language },
  }));
  return {
    text: str(r.text, r.brief, r.answer, r.draft) ?? '',
    citations: normalizeCitations(r.citations ?? r.sources),
    refused: bool(r.refused) ?? false,
    interactionId: str(r.interaction_id, r.id),
    stats: r.stats && typeof r.stats === 'object' ? rec(r.stats) : null,
  };
}

export async function draftScarTriage(payload: {
  scar_id?: string; supplier_id?: string; text?: string;
}): Promise<AiDraftResult> {
  const r = rec(await api<unknown>('/ai/draft/scar-triage', {
    method: 'POST', body: payload, timeoutMs: 90_000,
  }));
  return {
    text: str(r.text, r.summary, r.answer, r.draft) ?? '',
    citations: normalizeCitations(r.citations ?? r.sources),
    refused: bool(r.refused) ?? false,
    interactionId: str(r.interaction_id, r.id),
    stats: null,
    missingItems: Array.isArray(r.missing_items)
      ? r.missing_items.filter((x): x is string => typeof x === 'string') : [],
  };
}

export async function sendAiFeedback(
  interactionId: string | null, rating: 'up' | 'down',
): Promise<void> {
  await api('/ai/feedback', {
    method: 'POST',
    body: { interaction_id: interactionId, feedback: rating.toUpperCase() },
  });
}

export async function fetchAiAdminStatus(): Promise<AiAdminStatus> {
  return normalizeAdminStatus(await api<unknown>('/ai/admin/status', { timeoutMs: 15_000 }));
}

export async function reindexAi(): Promise<{ queued: number | null; message: string | null }> {
  const r = rec(await api<unknown>('/ai/admin/reindex', { method: 'POST', body: {} }));
  return {
    queued: num(r.queued, r.enqueued, r.jobs),
    message: str(r.message, r.status),
  };
}
