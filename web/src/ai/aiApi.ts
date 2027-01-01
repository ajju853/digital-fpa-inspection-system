import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ApiError, api, apiBlob, tokenStore } from '../api';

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
    revision_code?: string | null;
    checkpoint_code?: string | null;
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
  /** Latched by replace_refusal: later token/done events must never
   * resurrect the retracted grounded draft. */
  refusalLatched?: boolean;
}

export interface AiStreamHandlers {
  onToken?: (delta: string, full: string) => void;
  onCitations?: (citations: AiCitation[]) => void;
  /** V2: server retracted a streamed draft (post-stream grounding
   * check failed) — swap the whole answer to the refusal text. */
  onReplaceRefusal?: (text: string) => void;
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
  /** null => backend did not report corpora at all (render No Data /
   * not-reported, never fabricated ON rows). [] => reported empty. */
  corpora: AiCorpus[] | null;
  /** null => backend did not report recent interactions (render
   * not-reported, never "no interactions"). [] => reported empty. */
  recent: AiInteractionMeta[] | null;
  /** V2 indexer worker (heartbeat) + open feedback tickets. */
  workerHealthy?: boolean | null;
  workerLabel?: string | null;
  feedbackOpen?: number | null;
}

/** The 6 blueprint UI states (p.8). */
export type CopilotState =
  | 'idle' | 'streaming' | 'grounded' | 'refusal' | 'disabled' | 'rate_limited'
  | 'error' | 'stopped';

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
  void index; // never fabricate a SRC-n tag the server did not send
  const id = str(r.id, r.tag, r.src, r.citation_id) ?? '';
  return {
    id: id.replace(/^\[|\]$/g, ''),
    title: str(r.title, r.label, r.doc_title, r.name, r.document, r.source_id) ?? 'Source',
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
  // Fail-closed: missing/unknown flag is OFF, never assumed ON.
  const enabled = bool(r.enabled, r.ai_enabled, r.flag, r.aiEnabled) ?? false;
  const status = str(r.status, r.state, r.ollama)?.toLowerCase();
  const healthy = bool(r.healthy, r.ollama_reachable, r.ollama_ok, r.reachable)
    ?? (status ? ['ok', 'healthy', 'ready', 'up'].includes(status) : false);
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
  // The real /ai/admin/status payload omits corpora and recent
  // interactions entirely — keep that as null (not-reported) instead
  // of collapsing it to a fabricated empty/ON picture.
  const corporaRaw = Array.isArray(r.corpora) ? r.corpora : null;
  const recentRaw = Array.isArray(r.recent_interactions)
    ? r.recent_interactions
    : Array.isArray(r.recent) ? r.recent : null;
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
    corpora: corporaRaw === null ? null : corporaRaw.map((c) => {
      const cr = rec(c);
      const on = bool(cr.enabled, cr.on);
      return {
        name: str(cr.name, cr.label, cr.corpus) ?? 'Corpus',
        // No status and no enabled flag => UNKNOWN, never a
        // fabricated ON (or OFF).
        status: str(cr.status, cr.state)
          ?? (on === null ? 'UNKNOWN' : on ? 'ON' : 'OFF'),
        docs: num(cr.docs, cr.doc_count, cr.count),
      };
    }),
    workerHealthy: (() => {
      if (str(r.in_process_worker) === 'running') return true;
      const w = rec(r.standalone_worker ?? r.worker);
      const st = str(w.status)?.toLowerCase();
      return bool(w.healthy) ?? (st ? st === 'healthy' : null);
    })(),
    workerLabel: str(r.in_process_worker) === 'running'
      ? 'running (in-process)'
      : str(rec(r.standalone_worker ?? r.worker).status),
    feedbackOpen: num(r.feedback_open),
    // Audit summary metadata only — never prompt/answer contents.
    recent: recentRaw === null ? null : recentRaw.slice(0, 8).map((c) => {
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
  '/gauges', '/notifications', '/sop-vault', '/settings',
];

/** Evidence links resolve strictly to internal routes (blueprint p.3).
 * Anything external / protocol-relative / off-allowlist => null
 * (card renders non-clickable). /tv is deliberately not allowlisted.
 * Dot segments (raw or %-encoded, e.g. /inspections/../tv,
 * /inspections/%2e%2e/tv) are rejected outright BEFORE allowlisting,
 * and the allowlist runs on the URL-normalised pathname. */
export function internalRoute(route: string | null | undefined): string | null {
  if (!route) return null;
  const r = route.trim();
  if (!r.startsWith('/') || r.startsWith('//') || r.includes('://')
      || r.includes('\\') || /[\s<>"'\u0000-\u001f]/.test(r)) return null;
  const rawPath = r.split(/[?#]/)[0];
  for (const seg of rawPath.split('/')) {
    if (!seg) continue;
    // Encoded separators/dots can smuggle a traversal past a naive
    // prefix check while the router/browser decodes it later.
    if (/%2e|%2f|%5c/i.test(seg)) return null;
    let decoded: string;
    try { decoded = decodeURIComponent(seg); } catch { return null; }
    if (decoded === '.' || decoded === '..'
        || decoded.includes('/') || decoded.includes('\\')) return null;
  }
  let url: URL;
  try { url = new URL(r, 'http://internal.invalid'); } catch { return null; }
  if (url.origin !== 'http://internal.invalid') return null;
  const path = url.pathname;
  if (!INTERNAL_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`))) {
    return null;
  }
  // Legacy citation routes stored in the index before the extractor
  // fix match no App.tsx route (catch-all redirect home). Map them to
  // the registered landing pages, preserving the record id as the
  // deep-link query param those pages actually read (?id= / ?scar= /
  // ?grn=), until a reindex rewrites them.
  const legacy = (base: string, param: string, id: string | undefined) => {
    const params = new URLSearchParams(url.search);
    if (id && /^[A-Za-z0-9._-]+$/.test(id) && !params.has(param)) {
      params.set(param, id);
    }
    const q = params.toString();
    return `${base}${q ? `?${q}` : ''}${url.hash}`;
  };
  const ncr = /^\/ncr\/([^/]+)$/.exec(path);
  if (ncr) return legacy('/ncr', 'id', ncr[1]);
  const scar = /^\/suppliers\/scars(?:\/([^/]+))?$/.exec(path);
  if (scar) return legacy('/suppliers/reports', 'scar', scar[1]);
  const grn = /^\/suppliers\/grn(?:\/([^/]+))?$/.exec(path);
  if (grn) return legacy('/suppliers', 'grn', grn[1]);
  return `${path}${url.search}${url.hash}`;
}

/* ---------------- draft-note insertion (never auto-submit) ---------------- */

/** Append draft below any existing human text; never replaces it and
 * never duplicates a draft that is already present verbatim. */
export function insertDraftNoteValue(existing: string, draft: string): string {
  const d = draft.trim();
  if (!d) return existing;
  if (!existing.trim()) return d;
  if (existing.includes(d)) return existing;
  return `${existing.replace(/\s+$/, '')}\n\n${d}`;
}

/** Insert the draft ONLY into a field that explicitly opted in with
 * data-ai-draft-target (outside the drawer). Guessing a textarea by
 * id/placeholder dropped AI text into submitted fields (problem
 * statement, remarks, …) the human never chose. Sets the value only
 * — dispatches input so React controlled fields update — and NEVER
 * submits/saves anything. Returns false when no opt-in field exists
 * so the caller offers Copy instead. */
export function insertDraftIntoPage(draft: string, doc: Document = document): boolean {
  if (!draft.trim()) return false;
  const target = Array.from(
    doc.querySelectorAll<HTMLTextAreaElement | HTMLInputElement>(
      'textarea[data-ai-draft-target]:not([disabled]), '
      + 'input[type="text"][data-ai-draft-target]:not([disabled])'))
    .filter((el) => !el.closest('[data-ai-copilot]')
      && el.offsetParent !== null)[0];
  if (!target) return false;
  const proto = target.tagName === 'TEXTAREA'
    ? globalThis.HTMLTextAreaElement?.prototype
    : globalThis.HTMLInputElement?.prototype;
  const setter = proto
    ? Object.getOwnPropertyDescriptor(proto, 'value')?.set : undefined;
  const next = insertDraftNoteValue(target.value, draft);
  if (setter) setter.call(target, next); else target.value = next;
  target.dispatchEvent(new Event('input', { bubbles: true }));
  target.dispatchEvent(new Event('change', { bubbles: true }));
  target.focus();
  return true;
}

/* ---------------- SSE parsing ---------------- */

export interface SseEvent { event: string; data: string }

/** Incremental SSE parser: feed decoded chunks, get whole events.
 * Line-based (not frame-regex): a trailing CR is HELD across chunk
 * boundaries until the next byte decides CRLF vs CR vs CR-CR, so a
 * CRLF split between chunks can never eat/merge event names. Handles
 * LF / CRLF / CR endings, a leading BOM, comments (":"), multi-line
 * data, and trims the event value (a stray CR/space must not turn
 * "replace_refusal" into an unknown event). Data values keep their
 * whitespace (only the single spec space after the colon is eaten),
 * so whitespace-only tokens survive. */
const MAX_SSE_BUFFER = 1_000_000; // bound memory on a broken/hostile stream

export function createSseParser(onEvent: (e: SseEvent) => void) {
  let buf = '';
  let started = false;
  let event = 'message';
  let data: string[] = [];
  const dispatch = () => {
    if (data.length) onEvent({ event, data: data.join('\n') });
    event = 'message'; data = [];
  };
  const processLine = (rawLine: string) => {
    const line = rawLine.replace(/^\uFEFF/, '');
    if (!line) { dispatch(); return; }
    if (line.startsWith(':')) return;
    const i = line.indexOf(':');
    const field = (i === -1 ? line : line.slice(0, i)).trim();
    const value = i === -1 ? '' : line.slice(i + 1).replace(/^ /, '');
    if (field === 'event') event = value.trim() || 'message';
    else if (field === 'data') data.push(value);
  };
  const extract = (final: boolean) => {
    if (!started) {
      if (!buf && !final) return;
      buf = buf.replace(/^\uFEFF/, '');
      started = true;
    }
    for (;;) {
      const idx = buf.search(/[\r\n]/);
      if (idx === -1) break;
      // Trailing CR: hold it — the next chunk may start with LF
      // (CRLF) or another CR (blank line); guessing here is what
      // corrupted event names under split-CRLF delivery.
      if (buf[idx] === '\r' && idx === buf.length - 1 && !final) break;
      const line = buf.slice(0, idx);
      let consumed = idx + 1;
      if (buf[idx] === '\r' && buf[consumed] === '\n') consumed += 1;
      buf = buf.slice(consumed);
      processLine(line);
    }
    if (final) {
      if (buf) processLine(buf);
      buf = '';
      dispatch();
    }
  };
  return {
    push(chunk: string) {
      buf += chunk;
      if (buf.length > MAX_SSE_BUFFER) {
        throw new ApiError(502, 'AI_STREAM_TOO_LARGE', 'AI stream exceeded safe size.');
      }
      extract(false);
    },
    end() { extract(true); },
  };
}

const REFUSAL_RE = /INSUFFICIENT_EVIDENCE|no (current )?(approved )?(sop|evidence|data)|cannot answer reliably/i;

/** Fold one SSE event into the accumulating chat result. Pure + tested. */
export const DEFAULT_REFUSAL_TEXT =
  'I cannot answer reliably without guessing. No current approved '
  + 'evidence supports an answer — check Templates / SOP Vault or '
  + 'escalate to your Quality Manager.';

export function applyStreamEvent(
  acc: AiChatResult, e: SseEvent,
): AiChatResult {
  if (e.data === '[DONE]') return acc;
  let payload: unknown;
  try { payload = JSON.parse(e.data); } catch { payload = null; }
  if (acc.refusalLatched && e.event !== 'replace_refusal') {
    // Latched retraction: a later token/done/final must not
    // resurrect the withdrawn draft or its citations. Only benign
    // metadata (interaction id / model / latency) may still land.
    let meta: Rec = {};
    try { meta = rec(JSON.parse(e.data)); } catch { /* plain text: ignore */ }
    return {
      ...acc,
      interactionId: str(meta.interaction_id, meta.interactionId, meta.id)
        ?? acc.interactionId,
      model: str(meta.model) ?? acc.model,
      latencyMs: num(meta.latency_ms, meta.latencyMs) ?? acc.latencyMs,
    };
  }
  if (e.event === 'replace_refusal') {
    // V2 grounding retraction: the streamed draft is withdrawn whole.
    // Replace (never append), drop its citations, mark refused — the
    // partial grounded text must not survive anywhere in the result.
    const r = rec(payload);
    const text = payload === null
      ? (e.data.trim() || DEFAULT_REFUSAL_TEXT)
      : (str(r.answer, r.text, r.refusal_text, r.message, r.content)
        ?? DEFAULT_REFUSAL_TEXT);
    return {
      ...acc, text, citations: [], refused: true, refusalLatched: true,
      interactionId: str(r.interaction_id, r.interactionId, r.id)
        ?? acc.interactionId,
      model: str(r.model) ?? acc.model,
      latencyMs: num(r.latency_ms, r.latencyMs) ?? acc.latencyMs,
    };
  }
  if (payload === null) {
    // Plain-text token frame.
    return { ...acc, text: acc.text + e.data };
  }
  const r = rec(payload);
  const citations = normalizeCitations(r.citations ?? r.sources ?? r.evidence);
  // Whitespace-only deltas are real tokens (word spacing) — str()
  // would drop them and glue words together, so read them raw.
  const rawDelta = [r.delta, r.token, r.text_delta,
    ...(e.event === 'token' || e.event === 'delta'
      ? [r.text, r.content] : [])]
    .find((v): v is string => typeof v === 'string');
  const delta = rawDelta ?? null;
  const fullText = e.event === 'done' || e.event === 'final' || e.event === 'answer'
    ? str(r.answer, r.text, r.content) : null;
  const refused = bool(r.refused, r.refusal) ?? (e.event === 'refusal' ? true : null);
  return {
    text: fullText ?? (delta !== null ? acc.text + delta : acc.text),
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

/** Map a failure to a blueprint state. Only 429 / timeouts are
 * rate_limited; 401/403/5xx/network are a plain error state (never
 * mislabelled as throttling). User Stop (AbortError with the
 * caller's own signal) is handled by the drawer, not here. */
export function stateForError(err: unknown): CopilotState {
  if (err instanceof ApiError) {
    if (err.status === 503) return 'disabled';
    if (err.status === 429 || err.status === 408 || err.status === 504
        || err.code === 'TIMEOUT') return 'rate_limited';
    return 'error';
  }
  if (err instanceof Error && /timed? ?out/i.test(err.message)) return 'rate_limited';
  return 'error';
}

/** Seconds to wait before retrying, from error details
 * (retry_after_seconds, as the backend rate limiter sends) or a
 * Retry-After value captured into details. Null when unknown. */
export function retryAfterSeconds(err: unknown): number | null {
  const details = rec((err as { details?: unknown } | null)?.details);
  const v = num(details.retry_after_seconds, details.retryAfterSec,
    details.retry_after, details.retryAfterSeconds);
  return v !== null && v > 0 ? Math.ceil(v) : null;
}

/* ---------------- endpoints ---------------- */

export async function fetchAiHealth(): Promise<AiHealth> {
  return normalizeHealth(await api<unknown>('/ai/health', { retry: false, timeoutMs: 8_000 }));
}

/** Shared health gate. Any failure (503 disabled, 404 not deployed,
 * network) => aiEnabled:false so triggers hide cleanly, zero dead UI.
 * Never called from /tv (Shell-only mount).
 *
 * aiEnabled = flag ON *and* Ollama healthy: every generation trigger
 * (drawer, radar, dossier, NCR draft, nav/cmdk) must hide when the
 * model is unreachable, not just when AI_ENABLED=0 — otherwise the
 * trigger is live and every click 503s. flagEnabled is the raw
 * AI_ENABLED flag for surfaces that only need the flag (SOP Vault
 * list/upload/approve, admin console), which stay accessible while
 * Ollama is down so QM/Admin can see and fix the state. */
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
    aiEnabled: !!q.data?.enabled && !!q.data?.healthy,
    flagEnabled: !!q.data?.enabled,
    healthy: !!q.data?.healthy,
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
  let details: Rec = {};
  try {
    const body = await res.json();
    const e = rec(body).error ? rec(rec(body).error) : rec(body);
    code = str(e.code) ?? code;
    const m = str(e.message, e.detail);
    if (m && m.length < 300) message = m;
    details = rec(e.details);
  } catch { /* non-JSON */ }
  const retryAfter = Number(res.headers.get('retry-after'));
  if (Number.isFinite(retryAfter) && retryAfter > 0
      && details.retry_after_seconds === undefined) {
    details = { ...details, retry_after_seconds: retryAfter };
  }
  return new ApiError(res.status, code, message,
    Object.keys(details).length ? details : undefined);
}

/** Backend generation budget: AI_TIMEOUT_SECONDS defaults to 30s
 * and may be configured up to 300s, and retrieval/embedding runs
 * before the first token — a 30s idle cap killed healthy >30s
 * generations. Idle 120s (reset on every chunk), total 180s. */
export const AI_CHAT_IDLE_TIMEOUT_MS = 120_000;
export const AI_CHAT_TOTAL_TIMEOUT_MS = 180_000;

const UUID_RE = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
// Same shape the backend ChatIn pattern enforces for display codes.
const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9._\-/ ]{0,63}$/;
const validCode = (v: string | null | undefined): string | undefined => {
  const t = v?.trim();
  return t && CODE_RE.test(t) ? t : undefined;
};

/** Chat request body: context is flattened to the top-level fields
 * the backend ChatIn schema actually reads (nested context was
 * silently dropped). Invalid shapes are dropped, never sent — a
 * malformed inspection_id would 422 the whole question. */
export function buildChatBody(req: AiChatRequest): Record<string, unknown> {
  const c = req.context ?? {};
  const inspectionId = c.inspection_id?.trim();
  const ncrId = c.ncr_id?.trim();
  return {
    message: ncrId && UUID_RE.test(ncrId)
      ? `${req.query} (context: NCR record ${ncrId})` : req.query,
    ...(req.language && ['en', 'hi', 'mr'].includes(req.language)
      ? { language: req.language } : {}),
    ...(inspectionId && UUID_RE.test(inspectionId)
      ? { inspection_id: inspectionId } : {}),
    ...(validCode(c.machine_code) ? { machine_code: validCode(c.machine_code) } : {}),
    ...(validCode(c.part_number) ? { part_number: validCode(c.part_number) } : {}),
    ...(validCode(c.revision_code ?? c.revision)
      ? { revision_code: validCode(c.revision_code ?? c.revision) } : {}),
    ...(validCode(c.checkpoint_code)
      ? { checkpoint_code: validCode(c.checkpoint_code) } : {}),
  };
}

/** POST /ai/chat as SSE. Caller owns the AbortController (Stop button);
 * an internal timeout aborts separately and is reported
 * as TIMEOUT so the drawer can show the 429/timeout state, while a
 * user Stop rethrows the AbortError untouched. */
export async function streamAiChat(
  req: AiChatRequest,
  handlers: AiStreamHandlers = {},
  signal?: AbortSignal,
  timeoutMs = AI_CHAT_TOTAL_TIMEOUT_MS,
  idleTimeoutMs = AI_CHAT_IDLE_TIMEOUT_MS,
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
        body: JSON.stringify(buildChatBody(req)), signal: ctrl.signal,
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
      if (e.event === 'replace_refusal') {
        // Clean swap, not a delta: drawer drops the retracted draft
        // and its citations immediately, before the stream closes.
        handlers.onReplaceRefusal?.(acc.text);
        handlers.onToken?.('', acc.text);
        handlers.onCitations?.([]);
      } else if (acc.text !== prev.text) {
        handlers.onToken?.(
          acc.text.startsWith(prev.text)
            ? acc.text.slice(prev.text.length) : '', acc.text);
      }
      if (e.event !== 'replace_refusal'
          && acc.citations !== prev.citations) {
        handlers.onCitations?.(acc.citations);
      }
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
      if (!acc.text.trim() && !acc.refused) {
        // Empty JSON fallback is a broken response, not a grounded
        // empty answer (same rule as the empty-stream check below).
        throw new ApiError(502, 'AI_EMPTY_STREAM',
          'AI returned an empty response. Retry the question.');
      }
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

export type AiFeedbackReasonCode =
  | 'MISSING_SOP' | 'OUTDATED_REV' | 'LANGUAGE' | 'UNHELPFUL';

export const AI_FEEDBACK_REASONS: {
  code: AiFeedbackReasonCode; label: string;
}[] = [
  { code: 'MISSING_SOP', label: 'Missing SOP' },
  { code: 'OUTDATED_REV', label: 'Outdated Rev' },
  { code: 'LANGUAGE', label: 'Wrong Language' },
  { code: 'UNHELPFUL', label: 'Unhelpful' },
];

export function feedbackReasonLabel(
  code: string | null | undefined,
): string | null {
  if (!code) return null;
  if (code === 'WRONG_LANGUAGE') return 'Wrong Language';
  return AI_FEEDBACK_REASONS.find((r) => r.code === code)?.label
    ?? code.replace(/_/g, ' ').toLowerCase()
      .replace(/^./, (c) => c.toUpperCase());
}

export async function sendAiFeedback(
  interactionId: string | null, rating: 'up' | 'down',
  reasonCode?: AiFeedbackReasonCode | null,
): Promise<void> {
  if (!interactionId) {
    // Backend requires the interaction id; resolving silently here
    // faked a successful log that never happened.
    throw new ApiError(400, 'AI_FEEDBACK_NO_INTERACTION',
      'Feedback could not be logged — this answer has no interaction id.');
  }
  await api('/ai/feedback', {
    method: 'POST',
    body: {
      interaction_id: interactionId, feedback: rating.toUpperCase(),
      ...(reasonCode ? { reason_code: reasonCode } : {}),
    },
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

/* ================= Advanced AI V2 =================
   SOP Vault, repeat-defect radar, audit dossier, feedback quality
   queue. Same rules as V1: draft/hint only, No Data honesty, every
   failure (403/503/empty) degrades gracefully, core FPA unaffected.
   Normalisers tolerate backend alias fields; unknown shapes render
   as empty/No Data, never invented values. */

const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const firstArr = (r: Rec, keys: string[]): unknown[] => {
  for (const k of keys) if (Array.isArray(r[k])) return r[k] as unknown[];
  const data = rec(r.data);
  for (const k of keys) if (Array.isArray(data[k])) return data[k] as unknown[];
  return [];
};
const strArr = (v: unknown): string[] =>
  arr(v).filter((x): x is string => typeof x === 'string' && !!x.trim());
const enc = (id: string) => encodeURIComponent(id);

/** HTTP status of an unknown error, for 403/503 state rendering. */
export function aiErrorStatus(err: unknown): number | null {
  return err instanceof ApiError ? err.status : null;
}
export type AiPanelState = 'ready' | 'empty' | 'forbidden' | 'disabled' | 'error';
export function panelStateForError(err: unknown): AiPanelState {
  const s = aiErrorStatus(err);
  if (s === 403) return 'forbidden';
  if (s === 503) return 'disabled';
  return 'error';
}

/* ---------------- deep-link highlight ---------------- */

/** Parse a deep-link id (?id= / ?scar= / ?grn= / ?doc=). Only safe
 * id/code characters survive; anything else is ignored (harmless). */
export function deepLinkId(
  search: string | URLSearchParams, param: string,
): string | null {
  const v = (typeof search === 'string'
    ? new URLSearchParams(search.startsWith('?') ? search.slice(1) : search)
    : search).get(param)?.trim();
  if (!v || v.length > 128 || !/^[A-Za-z0-9._-]+$/.test(v)) return null;
  return v;
}

/** Scroll the `.ai-deeplink-highlight` row into view once it exists.
 * No-op when the id is absent/not found — deep links never break a page. */
export function useDeepLinkHighlight(active: boolean, deps: unknown[] = []) {
  useEffect(() => {
    if (!active || typeof document === 'undefined') return;
    const t = setTimeout(() => {
      const el = document.querySelector<HTMLElement>(
        '.ai-deeplink-highlight');
      if (!el) return;
      const reduced = typeof window !== 'undefined'
        && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      el.scrollIntoView({
        block: 'center', behavior: reduced ? 'auto' : 'smooth',
      });
    }, 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, ...deps]);
}

/* ---------------- SOP Vault ---------------- */

export type SopDocStatus =
  | 'APPROVED' | 'PENDING' | 'ARCHIVED' | 'DRAFT' | 'REJECTED' | string;

export interface SopDocVersion {
  pageCount?: number | null;
  parser?: string | null;
  /** Version id (approve/download target). */
  id: string;
  docId: string | null;
  docCode: string | null;
  title: string;
  revision: string | null;
  scope: string | null;
  status: SopDocStatus;
  isCurrent: boolean;
  chunks: number | null;
  sha256: string | null;
  fileName: string | null;
  sizeBytes: number | null;
  uploadedBy: string | null;
  uploadedById: string | null;
  approvedBy: string | null;
  createdAt: string | null;
  /** Role codes that may see this doc in RAG answers. */
  roles: string[];
  chunkPreview: string[];
  downloadPath: string | null;
}

export interface SopVaultData {
  docs: SopDocVersion[];
  kpis: {
    approvedCurrent: number | null;
    pendingQmSign: number | null;
    archivedRevs: number | null;
    ragChunks: number | null;
  };
}

export function normalizeSopDoc(v: unknown, index = 0): SopDocVersion {
  const r = rec(v);
  const statusRaw = (str(r.status, r.state, r.approval_status) ?? 'PENDING')
    .toUpperCase();
  // Exact-match only: substring matching turned PENDING_APPROVAL /
  // NOT_APPROVED into APPROVED. Unknown statuses pass through raw
  // and are never treated as approved/current.
  const status = ['APPROVED', 'CURRENT', 'PUBLISHED'].includes(statusRaw)
    ? 'APPROVED'
    : ['PENDING', 'PENDING_APPROVAL', 'PENDING_QM_SIGN',
      'PENDING_REVIEW', 'IN_REVIEW', 'QM_SIGN', 'AWAITING_APPROVAL']
      .includes(statusRaw) ? 'PENDING'
    : ['ARCHIVED', 'SUPERSEDED'].includes(statusRaw) ? 'ARCHIVED'
    : ['NOT_APPROVED', 'REJECTED'].includes(statusRaw) ? 'REJECTED'
    : statusRaw;
  const previewRaw = r.chunk_preview ?? r.chunks_preview ?? r.preview_chunks;
  return {
    id: str(r.version_id, r.id, r.document_version_id) ?? `sop-${index}`,
    docId: str(r.doc_id, r.document_id, r.sop_id),
    docCode: str(r.doc_code, r.code, r.document_code, r.sop_code),
    title: str(r.title, r.name, r.doc_title, r.file_name, r.filename)
      ?? 'Untitled SOP',
    revision: str(r.revision, r.rev, r.rev_code, r.version_label),
    scope: str(r.scope, r.category, r.area, r.applies_to, r.machine_scope),
    status,
    isCurrent: bool(r.is_current, r.current) ?? status === 'APPROVED',
    chunks: num(r.chunk_count, r.chunks, r.rag_chunks, r.indexed_chunks),
    sha256: str(r.sha256, r.sha_256, r.checksum, r.file_sha256),
    fileName: str(r.file_name, r.filename, r.original_filename),
    sizeBytes: num(r.size_bytes, r.file_size, r.size),
    // Backend sends uploader/approver UUIDs (no names): keep them as
    // ids for four-eyes; only display a name when one is provided.
    uploadedBy: str(r.uploaded_by_name, r.created_by_name),
    uploadedById: str(r.uploaded_by_id, r.created_by_id, r.uploader_id,
      r.uploaded_by),
    approvedBy: str(r.approved_by_name),
    createdAt: str(r.created_at, r.uploaded_at),
    roles: strArr(r.roles ?? r.role_scope ?? r.visible_roles
      ?? r.role_visibility ?? r.visibility_roles),
    chunkPreview: arr(previewRaw).map((c) => {
      if (typeof c === 'string') return c;
      const cr = rec(c);
      return str(cr.text, cr.content, cr.snippet, cr.preview) ?? '';
    }).filter(Boolean).slice(0, 5),
    downloadPath: str(r.download_url, r.download_path, r.download_route,
      r.file_url),
    pageCount: num(r.page_count),
    parser: str(r.parser),
  };
}

export function normalizeSopVault(v: unknown): SopVaultData {
  const r = rec(v);
  const rawDocs = Array.isArray(v) ? v
    : firstArr(r, ['documents', 'docs', 'versions', 'items', 'data', 'results']);
  // Backend shape: documents[] each nesting versions[] — flatten to
  // one row per revision, inheriting doc_code/title/category/roles.
  const flat: unknown[] = [];
  for (const d of rawDocs) {
    const dr = rec(d);
    if (Array.isArray(dr.versions) && dr.versions.length) {
      for (const ver of dr.versions) {
        flat.push({
          ...dr, ...rec(ver),
          doc_id: str(dr.id, dr.doc_id),
          version_id: str(rec(ver).id, rec(ver).version_id),
        });
      }
    } else {
      flat.push(d);
    }
  }
  const docs = flat.map(normalizeSopDoc);
  const k = { ...rec(r.kpis), ...rec(r.summary), ...rec(r.counts) };
  const computed = {
    approvedCurrent: docs.filter(
      (d) => d.status === 'APPROVED' && d.isCurrent).length,
    pendingQmSign: docs.filter((d) => d.status === 'PENDING').length,
    archivedRevs: docs.filter((d) => d.status === 'ARCHIVED').length,
    ragChunks: docs.some((d) => d.chunks !== null)
      ? docs.reduce((sum, d) => sum + (d.chunks ?? 0), 0) : null,
  };
  // Server KPIs win; otherwise derive from the list itself (real
  // counts of what was returned — never a fabricated total). An
  // empty list with no KPIs is honestly 0 / No Data for chunks.
  return {
    docs,
    kpis: {
      approvedCurrent: num(k.approved_current, k.approved, k.current)
        ?? computed.approvedCurrent,
      pendingQmSign: num(k.pending_qm_sign, k.pending, k.pending_sign)
        ?? computed.pendingQmSign,
      archivedRevs: num(k.archived_revs, k.archived) ?? computed.archivedRevs,
      ragChunks: num(k.rag_chunks, k.chunks, k.total_chunks)
        ?? computed.ragChunks,
    },
  };
}

export const SOP_MAX_BYTES = 15 * 1024 * 1024;

/** Client-side upload gate (backend re-checks): PDF only, ≤15 MB. */
export function validateSopUpload(
  file: { name: string; size: number; type?: string } | null,
): string | null {
  if (!file) return 'Choose a PDF first.';
  if (!/\.pdf$/i.test(file.name)
      && file.type && file.type !== 'application/pdf') {
    return 'Only PDF SOPs are accepted.';
  }
  if (file.size <= 0) return 'That file is empty.';
  if (file.size > SOP_MAX_BYTES) {
    return `PDF is ${(file.size / 1048576).toFixed(1)} MB — limit is 15 MB.`;
  }
  return null;
}

/** Four-eyes approve gate: QM only, pending only, never own upload. */
export function sopApproveState(
  doc: SopDocVersion, userId: string | null, roles: string[],
): { canApprove: boolean; reason: string | null } {
  if (doc.status !== 'PENDING') {
    if (doc.status === 'OCR_CHECK') {
      return { canApprove: false, reason: 'OCR check needed: near-zero '
        + 'extracted text (scanned PDF?) — resolve OCR before approval. '
        + 'It is never indexed in this state.' };
    }
    return { canApprove: false, reason: doc.status === 'APPROVED'
      ? 'Already the approved current revision.'
      : `Only a pending revision can be approved (this one is ${doc.status}).` };
  }
  if (!roles.includes('QUALITY_MANAGER')) {
    return { canApprove: false,
      reason: 'Approve & Swap Rev is Quality Manager sign-off only.' };
  }
  if (userId && doc.uploadedById && doc.uploadedById === userId) {
    return { canApprove: false,
      reason: 'Four-eyes: you uploaded this revision — another QM must sign it.' };
  }
  return { canApprove: true, reason: null };
}

/** Which revision the inspector auto-selects. A manual click
 * (selectedId) always wins. Otherwise the deep-linked document's
 * APPROVED/current revision first — a pending revision is NEVER
 * auto-selected (it made the vault open on an unapproved rev and
 * invited approving the wrong one); the QM clicks it explicitly. */
export function pickSopSelection(
  docs: SopDocVersion[], highlightId: string | null,
  selectedId: string | null,
): SopDocVersion | null {
  const manual = docs.find((d) => d.id === selectedId);
  if (manual) return manual;
  const pool = highlightId
    ? docs.filter((d) => d.id === highlightId
      || d.docCode === highlightId || d.docId === highlightId)
    : docs;
  return pool.find((d) => d.status === 'APPROVED' && d.isCurrent)
    ?? pool.find((d) => d.status === 'APPROVED')
    ?? pool.find((d) => d.status === 'ARCHIVED')
    ?? null;
}

export async function fetchSopVault(): Promise<SopVaultData> {
  return normalizeSopVault(await api<unknown>('/ai/sop-vault'));
}

export async function uploadSopPdf(
  file: File, meta: { title?: string; docCode?: string;
    revision?: string; scope?: string } = {},
): Promise<SopDocVersion | null> {
  const fd = new FormData();
  fd.append('file', file);
  // Backend contract: doc_code + title + rev_code are required form
  // fields; scope maps to category.
  fd.append('title', meta.title?.trim() ?? '');
  fd.append('doc_code', meta.docCode?.trim() ?? '');
  fd.append('rev_code', meta.revision?.trim() ?? '');
  if (meta.scope?.trim()) fd.append('category', meta.scope.trim());
  const r = await api<unknown>('/ai/sop-vault/upload',
    { method: 'POST', formData: fd, timeoutMs: 120_000 });
  const recR = rec(r);
  const docRaw = recR.document ?? recR.version ?? recR.doc ?? r;
  return docRaw && typeof docRaw === 'object'
    ? normalizeSopDoc(docRaw) : null;
}

export async function approveSopVersion(versionId: string): Promise<void> {
  await api(`/ai/sop-vault/${enc(versionId)}/approve`,
    { method: 'POST', body: {} });
}

/** Original PDF download. Prefers a server-provided internal path;
 * falls back to the conventional version download route. External
 * URLs are never followed (authenticated blob download only). */
export async function downloadSopOriginal(
  doc: SopDocVersion,
): Promise<{ blob: Blob; filename: string | null }> {
  let path = `/ai/sop-vault/${enc(doc.id)}/download`;
  const provided = doc.downloadPath?.trim();
  if (provided && provided.startsWith('/') && !provided.startsWith('//')
      && !provided.includes('://')) {
    path = provided.replace(/^\/api\/v1/, '');
  }
  return apiBlob(path);
}

/* ---------------- repeat-defect radar ---------------- */

export const RADAR_MIN_CHARS = 15;
/** Below this, a cosine hint is noise, not a repeat defect. */
export const RADAR_MIN_MATCH_PCT = 20;
export const RADAR_DEBOUNCE_MS = 500;

export function radarQueryReady(text: string): boolean {
  return text.trim().length >= RADAR_MIN_CHARS;
}

export interface SimilarDefect {
  id: string;
  ncrId: string | null;
  ncrNumber: string;
  problem: string;
  /** 0–100, or null when the backend sends no score (never faked). */
  matchPct: number | null;
  rootCause: string | null;
  lessons: string | null;
  snippet?: string | null;
  status: string | null;
  machineCode: string | null;
  partNumber: string | null;
  closedAt: string | null;
  route: string | null;
}

export function normalizeSimilarDefect(
  v: unknown, index = 0,
): SimilarDefect {
  const r = rec(v);
  // Backend radar.py sends `score` = cosine fraction (0–1, can be
  // negative). Fields NAMED *_pct/*_percent are already percent —
  // match_pct: 1 means 1%, not 100%.
  const pct = num(r.match_pct, r.match_percent, r.similarity_pct);
  const fraction = num(r.match, r.similarity, r.score);
  let match = pct ?? (fraction === null ? null
    : fraction <= 1 ? fraction * 100 : fraction);
  if (match !== null) {
    match = Math.max(0, Math.min(100, Math.round(match)));
  }
  const ncrId = str(r.ncr_id, r.id);
  return {
    id: ncrId ?? `similar-${index}`,
    ncrId,
    ncrNumber: str(r.ncr_number, r.number, r.title) ?? 'Closed NCR',
    problem: str(r.problem_statement, r.problem, r.title, r.summary) ?? '',
    matchPct: match,
    rootCause: str(r.root_cause, r.root_cause_preview, r.cause,
      r.five_why_summary),
    lessons: str(r.lessons, r.lessons_learned, r.preventive_summary,
      r.corrective_action, r.effectiveness_note),
    snippet: str(r.snippet),
    status: str(r.status),
    machineCode: str(r.machine_code, r.machine),
    partNumber: str(r.part_number, r.part),
    closedAt: str(r.closed_at, r.closed_date),
    route: internalRoute(str(r.internal_route, r.route, r.url))
      ?? (ncrId ? `/ncr?id=${enc(ncrId)}` : null),
  };
}

export function normalizeSimilarDefects(v: unknown): SimilarDefect[] {
  const r = rec(v);
  return (Array.isArray(v) ? v
    : firstArr(r, ['hints', 'similar', 'results', 'ncrs', 'items', 'data', 'matches']))
    .map(normalizeSimilarDefect)
    // Hide weak/noise matches (incl. 0% and negative cosines)
    // instead of presenting them as repeat defects. A missing
    // score stays (labelled MATCH —, never a faked %).
    .filter((d) => d.matchPct === null
      || d.matchPct >= RADAR_MIN_MATCH_PCT)
    .sort((a, b) => (b.matchPct ?? -1) - (a.matchPct ?? -1));
}

export async function fetchSimilarDefects(payload: {
  problemText: string; machineId?: string | null;
  partId?: string | null; windowDays?: number;
}): Promise<SimilarDefect[]> {
  return normalizeSimilarDefects(await api<unknown>('/ai/similar-defects', {
    method: 'POST', timeoutMs: 30_000,
    body: {
      // Backend contract field is `query` (min 15 chars server-side).
      query: payload.problemText.trim().slice(0, 2000),
      ...(payload.machineId ? { machine_id: payload.machineId } : {}),
      ...(payload.partId ? { part_id: payload.partId } : {}),
      ...(payload.windowDays ? { window_days: payload.windowDays } : {}),
    },
  }));
}

/** Draft text copied from a similar NCR — editable, never auto-saved. */
export function lessonsDraftText(d: SimilarDefect): string {
  const lines = [`Lessons from ${d.ncrNumber} (similar closed NCR — verify before use):`];
  if (d.rootCause) lines.push(`Root cause then: ${d.rootCause}`);
  if (d.lessons) lines.push(`What worked: ${d.lessons}`);
  if (d.snippet) lines.push(d.snippet);
  if (!d.rootCause && !d.lessons && !d.snippet && d.problem) {
    lines.push(`Problem then: ${d.problem}`);
  }
  return lines.join('\n');
}

/* ---------------- audit dossier ---------------- */

export interface DossierCount { label: string; value: number | null }
export interface AuditDossier {
  machineId: string | null;
  machineLabel: string | null;
  windowDays: number | null;
  /** SQL-verified counts (backend-computed; null = No Data). */
  counts: DossierCount[];
  summaryDraft: string | null;
  sources: AiCitation[];
  generatedAt: string | null;
  refused: boolean;
}

const DOSSIER_COUNT_LABELS: Record<string, string> = {
  fpas_submitted: 'FPAs submitted', fpas_approved: 'FPAs approved',
  fpas_rejected: 'FPAs rejected',
  fpas_pending_review: 'FPAs pending review',
  gauge_certs_used: 'Gauge certs used',
  gauge_certs_recorded_plant: 'Gauge certs recorded (plant)',
  hold_tags: 'Hold tags', hold_tags_open: 'Hold tags open',
  sop_revisions_approved: 'SOP revisions approved',
  sop_documents: 'SOP documents',
  inspections: 'Inspections', total_inspections: 'Inspections',
  ok: 'OK', ok_count: 'OK', approved: 'Approved',
  ng: 'NG', ng_count: 'NG', rejected: 'Rejected',
  pending_review: 'Pending review', in_review: 'In review',
  open_ncrs: 'Open NCRs', closed_ncrs: 'Closed NCRs', ncrs: 'NCRs',
  open_holds: 'Open holds', holds: 'Holds / quarantine',
  patrol_misses: 'Patrol misses', patrols: 'Patrols',
  changeovers: 'Changeovers', repeat_defects: 'Repeat defects',
  overdue_capas: 'Overdue CAPAs', scars: 'SCARs',
};

export function normalizeDossier(v: unknown): AuditDossier {
  const r = rec(v);
  const counts: DossierCount[] = [];
  const rawCounts = r.stats ?? r.counts ?? r.tiles ?? r.metrics ?? r.sql_counts;
  if (Array.isArray(rawCounts)) {
    for (const c of rawCounts) {
      const cr = rec(c);
      const label = str(cr.label, cr.name, cr.key);
      if (label) {
        counts.push({
          label: DOSSIER_COUNT_LABELS[label] ?? label.replace(/_/g, ' '),
          value: num(cr.value, cr.count),
        });
      }
    }
  } else if (rawCounts && typeof rawCounts === 'object') {
    for (const [k, val] of Object.entries(rec(rawCounts))) {
      if (k === 'window_days') continue;
      if (typeof val === 'number' || val === null) {
        counts.push({
          label: DOSSIER_COUNT_LABELS[k] ?? k.replace(/_/g, ' '),
          value: typeof val === 'number' ? val : null,
        });
      }
    }
  }
  if (counts.length === 0) {
    // Known top-level count fields, only when actually present.
    for (const k of Object.keys(DOSSIER_COUNT_LABELS)) {
      if (typeof r[k] === 'number') {
        counts.push({ label: DOSSIER_COUNT_LABELS[k], value: r[k] as number });
      }
    }
  }
  const machine = rec(r.machine);
  return {
    machineId: str(r.machine_id, machine.id),
    machineLabel: str(r.machine_code, r.machine_label, machine.code,
      machine.name),
    windowDays: num(r.window_days, r.window, rec(r.stats).window_days),
    counts,
    summaryDraft: str(r.summary_draft, r.summary, r.draft, r.answer,
      r.text),
    sources: normalizeCitations(r.sources ?? r.citations ?? r.evidence
      ?? r.source_links),
    generatedAt: str(r.generated_at, r.created_at),
    refused: (bool(r.refused, r.refusal) ?? false)
      || r.evidence_status === 'INSUFFICIENT_EVIDENCE'
      || r.data_status === 'NO_DATA',
  };
}

export async function fetchDossier(payload: {
  machineId: string; windowDays: number;
}): Promise<AuditDossier> {
  return normalizeDossier(await api<unknown>('/ai/dossier', {
    method: 'POST', timeoutMs: 90_000,
    body: {
      machine_id: payload.machineId, window_days: payload.windowDays,
      format: 'json',
    },
  }));
}

export async function exportDossier(
  payload: { machineId: string; windowDays: number },
  format: 'pdf' | 'csv',
): Promise<{ blob: Blob; filename: string | null }> {
  // Backend: same POST /ai/dossier with format=csv|pdf returns file.
  return apiBlob('/ai/dossier', {
    method: 'POST', timeoutMs: 120_000,
    body: {
      machine_id: payload.machineId, window_days: payload.windowDays,
      format,
    },
  });
}

/* ---------------- feedback quality queue + DLQ ---------------- */

export interface FeedbackTicket {
  id: string;
  interactionId: string | null;
  rating: string | null;
  reasonCode: string | null;
  reasonLabel: string | null;
  question: string | null;
  answerPreview: string | null;
  userLabel: string | null;
  status: string;
  createdAt: string | null;
  route: string | null;
}

export interface FeedbackQueueData {
  tickets: FeedbackTicket[];
  dlqFailed: number | null;
  worker: {
    healthy: boolean | null;
    label: string | null;
    pending: number | null;
    lastSeenAt: string | null;
  };
}

export function normalizeFeedbackTicket(
  v: unknown, index = 0,
): FeedbackTicket {
  const r = rec(v);
  const reasonCode = str(r.reason_code, r.reason);
  return {
    id: str(r.id, r.ticket_id, r.feedback_id) ?? `feedback-${index}`,
    interactionId: str(r.interaction_id),
    rating: str(r.feedback, r.rating),
    reasonCode,
    reasonLabel: feedbackReasonLabel(reasonCode),
    question: str(r.question, r.query, r.prompt_preview, r.user_query),
    answerPreview: str(r.answer_preview, r.answer, r.response_preview),
    userLabel: str(r.user, r.username, r.user_label, r.created_by_name, r.role),
    status: (str(r.status, r.state) ?? 'OPEN').toUpperCase(),
    createdAt: str(r.created_at, r.at),
    route: internalRoute(str(r.internal_route, r.route, r.url)),
  };
}

export function normalizeFeedbackQueue(v: unknown): FeedbackQueueData {
  const r = rec(v);
  const worker = rec(r.worker ?? r.worker_health ?? r.indexer);
  const dlq = rec(r.dlq ?? r.dead_letter ?? r.outbox);
  const workerStatus = str(worker.status, worker.state, r.worker_status)
    ?.toLowerCase();
  return {
    tickets: (Array.isArray(v) ? v
      : firstArr(r, ['tickets', 'items', 'feedback', 'queue', 'data',
        'results'])).map(normalizeFeedbackTicket),
    dlqFailed: num(r.dlq_failed, r.failed_jobs, r.dead_letter_count,
      r.dlq_count, dlq.failed, dlq.count, r.failed),
    worker: {
      healthy: bool(worker.healthy, worker.ok, r.worker_healthy)
        ?? (workerStatus
          ? ['ok', 'healthy', 'ready', 'up', 'running'].includes(workerStatus)
          : null),
      label: str(worker.label, worker.name, worker.status, r.worker_status),
      pending: num(worker.pending, r.worker_pending, dlq.pending),
      lastSeenAt: str(worker.last_seen_at, worker.last_heartbeat_at,
        worker.heartbeat_at),
    },
  };
}

export async function fetchFeedbackQueue(): Promise<FeedbackQueueData> {
  return normalizeFeedbackQueue(
    await api<unknown>('/ai/admin/feedback-queue?status=ALL'));
}

export async function resolveFeedbackTicket(id: string): Promise<void> {
  await api(`/ai/admin/feedback/${enc(id)}/resolve`,
    { method: 'POST', body: {} });
}

export async function retryDlq(): Promise<{
  retried: number | null; message: string | null;
}> {
  const r = rec(await api<unknown>('/ai/admin/dlq/retry',
    { method: 'POST', body: {} }));
  return {
    retried: num(r.retried, r.requeued, r.queued, r.jobs),
    message: str(r.message, r.status),
  };
}
