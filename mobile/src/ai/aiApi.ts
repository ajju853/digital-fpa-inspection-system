/**
 * AI Copilot API client — Digital FPA AI RAG / Gemma 3 blueprint.
 *
 * Contract (base already includes /api/v1, see src/lib/api.ts):
 *   GET  /ai/health            -> { enabled, status, chat_model?,
 *                                   indexed_docs?, ollama_reachable? }
 *                                 503 {error:{code:"AI_DISABLED"}} when
 *                                 AI_ENABLED=0; 503 OLLAMA_UNREACHABLE
 *                                 when the local model is down.
 *   POST /ai/chat              { message, language, context? }
 *                              -> { answer, citations[], refused,
 *                                   interaction_id?, model?,
 *                                   grounded_doc_count? }
 *   POST /ai/draft/shift-brief { hours, shift_label?, language }
 *                              -> { stats{...SQL integers}, draft_text,
 *                                   citations[], interaction_id? }
 *   POST /ai/feedback          { interaction_id, feedback: "UP"|"DOWN" }
 *
 * Safety shape (blueprint golden rule): this client can only ask and
 * draft. There is no approve/reject/save call here, answers are DRAFT
 * text with server-verified [SRC-n] citations, and unknown citation
 * tags are stripped before display. Chat history is EPHEMERAL: kept
 * in module memory for the session only, never persisted to storage,
 * and wiped on logout (store.logout -> wipeAiSession) so shared
 * shop-floor tablets stay clean.
 */
import { api, ApiError, onBaseUrlChange } from '../lib/api';
import type { Locale, TranslationKey } from '../i18n';

export interface AiCitation {
  /** Inline tag as cited in the answer, e.g. "SRC-1". */
  tag: string;
  title: string;
  docId?: string;
  sourceType?: string;
  revisionCode?: string;
  sectionRef?: string;
}

export interface AiContext {
  /** Backend ChatIn ids (UUID) — codes below are display/chip only. */
  machine_id?: string;
  part_id?: string;
  machine_code?: string;
  part_number?: string;
  revision_code?: string;
  checkpoint_code?: string;
  inspection_id?: string;
}

export interface AiChatReply {
  answer: string;
  citations: AiCitation[];
  refused: boolean;
  interactionId?: string;
  model?: string;
  groundedDocCount?: number;
}

export interface AiShiftBrief {
  /** Deterministic SQL integers from the server — never LLM-counted. */
  stats: Record<string, number>;
  draftText: string;
  citations: AiCitation[];
  interactionId?: string;
  model?: string;
}

export type AiHealthState =
  | { kind: 'loading' }
  | { kind: 'enabled'; model?: string; indexedDocs?: number }
  | { kind: 'disabled' }
  | { kind: 'unavailable'; code: string }
  | { kind: 'offline'; code: string };

export type AiErrorKind = 'disabled' | 'offline' | 'unavailable' | 'rate_limited' | 'forbidden' | 'error';

/** Classify a failed AI call into the calm UI states (blueprint p.06/08).
 * Raw stack traces / ECONNREFUSED / ports never reach the UI: callers
 * render localized copy plus this stable code only. */
export function classifyAiError(e: unknown): { kind: AiErrorKind; code: string } {
  const status = e instanceof ApiError ? e.status : (e as any)?.status;
  const code = String((e as any)?.code ?? '').toUpperCase();
  if (code.includes('DISABLED')) return { kind: 'disabled', code: 'AI_DISABLED' };
  if (status === 0 || code === 'NETWORK') return { kind: 'offline', code: 'OFFLINE' };
  if (status === 403) return { kind: 'forbidden', code: code || 'FORBIDDEN' };
  if (status === 429 || code.includes('RATE')) return { kind: 'rate_limited', code: 'RATE_LIMITED' };
  if (status === 503) return { kind: 'unavailable', code: code || 'OLLAMA_UNREACHABLE' };
  return { kind: 'error', code: code || 'AI_ERROR' };
}

/**
 * Entry-point visibility (shop-floor rule, blueprint p.06): when the
 * server says AI_ENABLED=0 the Copilot trigger is hidden cleanly —
 * zero dead buttons. While health is still loading it stays hidden
 * (no flash of a dead button). Offline/unavailable still shows the
 * entry so the operator gets the calm offline sheet (phone 3) and a
 * retry, instead of wondering where the assistant went.
 */
export function shouldShowCopilotEntry(health: AiHealthState): boolean {
  return health.kind === 'enabled'
    || health.kind === 'unavailable'
    || health.kind === 'offline';
}

/**
 * Voice trigger visibility (Voice-to-AI slice): stricter than the
 * Copilot entry — the mic only appears when AI is actually enabled.
 * Disabled/loading hides it (zero dead buttons); offline/unavailable
 * shows the calm sheet card instead of a mic that cannot answer.
 */
export function shouldShowVoiceTrigger(health: AiHealthState): boolean {
  return health.kind === 'enabled';
}

// ------------------------------------------------------------ health
let healthCache: AiHealthState | null = null;
let healthCachedAt = 0;
let healthInFlight: Promise<AiHealthState> | null = null;
/** Monotonic guards: only the latest health probe may populate the
 * cache (a slow pre-retry probe must not overwrite a fresh result),
 * and a probe/chat started before a wipe (logout / clear) must never
 * resurrect cached health or history for the next operator. */
let healthSeq = 0;
let sessionEpoch = 0;
export function aiSessionEpoch(): number { return sessionEpoch; }
/** Health is cached with a TTL, not forever: AI flipped on/off
 * mid-shift (or Wi-Fi returning) must reflect without a re-login.
 * Enabled = 5 min (stable), anything else = 60s (re-probe soon). */
export function healthCacheFresh(now = Date.now()): boolean {
  if (!healthCache) return false;
  const ttl = healthCache.kind === 'enabled' ? 300_000 : 60_000;
  return now - healthCachedAt < ttl;
}

/** Probe /ai/health once per session (cached); force=true re-probes
 * (Retry button). Never throws — failure maps to a calm state. */
export function fetchAiHealth(force = false): Promise<AiHealthState> {
  if (!force && healthCache && healthCacheFresh()) return Promise.resolve(healthCache);
  if (!force && healthInFlight) return healthInFlight;
  const seq = ++healthSeq;
  const epoch = sessionEpoch;
  const request = (async (): Promise<AiHealthState> => {
    try {
      const d = await api<any>('/ai/health', { timeoutMs: 6000, cacheTtlMs: 0 });
      if (d?.enabled === false) return { kind: 'disabled' };
      if (d?.ollama_reachable === false
        || String(d?.ollama ?? d?.status ?? '').toUpperCase() === 'UNAVAILABLE') {
        return { kind: 'unavailable', code: 'OLLAMA_UNREACHABLE' };
      }
      return {
        kind: 'enabled',
        model: typeof d?.chat_model === 'string' ? d.chat_model : undefined,
        indexedDocs: typeof d?.indexed_documents_current === 'number'
          ? d.indexed_documents_current
          : typeof d?.indexed_docs === 'number' ? d.indexed_docs : undefined,
      };
    } catch (e) {
      const { kind, code } = classifyAiError(e);
      if (kind === 'disabled') return { kind: 'disabled' };
      if (kind === 'offline') return { kind: 'offline', code };
      return { kind: 'unavailable', code };
    }
  })();
  healthInFlight = request;
  request.then((h) => {
    if (seq === healthSeq && epoch === sessionEpoch) {
      healthCache = h; healthCachedAt = Date.now();
    }
    if (healthInFlight === request) healthInFlight = null;
  });
  return request;
}

// ------------------------------------------------------- normalization
function normalizeCitations(raw: unknown): AiCitation[] {
  if (!Array.isArray(raw)) return [];
  const out: AiCitation[] = [];
  raw.forEach((c: any, i: number) => {
    if (!c || typeof c !== 'object') return;
    const tag = String(c.tag ?? c.id ?? `SRC-${i + 1}`).replace(/^\[|\]$/g, '');
    out.push({
      tag: /^SRC-\d+$/i.test(tag) ? tag.toUpperCase() : `SRC-${i + 1}`,
      title: String(c.title ?? c.doc_title ?? c.source_title ?? tag),
      docId: c.doc_id ?? c.document_id ?? undefined,
      sourceType: c.source_type ?? undefined,
      revisionCode: c.revision_code ?? c.rev_code ?? undefined,
      sectionRef: c.section_ref ?? undefined,
    });
  });
  return out;
}

/** Strip [SRC-n] tags the server did not verify (mirror of the backend
 * citation validator): an unverified tag must never look like proof. */
export function sanitizeAnswerCitations(answer: string, citations: AiCitation[]): string {
  const valid = new Set(citations.map((c) => c.tag.toUpperCase()));
  // OWASP LLM05 (improper output handling): model output is untrusted.
  // Unverified [SRC-n] tags and external URLs (injection exfil/phish
  // vector; citations resolve to internal routes only) never render.
  return answer
    .replace(/https?:\/\/[^\s)\]]+/gi, '')
    .replace(/\[SRC-(\d+)\]/gi, (m, n) =>
      (valid.has(`SRC-${n}`) ? `[SRC-${n}]` : ''));
}

/** Blueprint prompt-length gate, enforced client-side too. */
export const AI_MAX_QUESTION_CHARS = 2000;

/** Split an answer into text / citation segments for inline chips. */
export function citationSegments(
  answer: string,
): { text: string; tag?: string }[] {
  const parts: { text: string; tag?: string }[] = [];
  const re = /\[(SRC-\d+)\]/gi;
  let last = 0; let m: RegExpExecArray | null;
  while ((m = re.exec(answer)) !== null) {
    if (m.index > last) parts.push({ text: answer.slice(last, m.index) });
    parts.push({ text: `[${m[1].toUpperCase()}]`, tag: m[1].toUpperCase() });
    last = m.index + m[0].length;
  }
  if (last < answer.length) parts.push({ text: answer.slice(last) });
  return parts.length ? parts : [{ text: answer }];
}

// -------------------------------------------------------------- calls
/** Backend /ai/chat streams SSE (meta/token/done); the `done` frame
 * carries the full answer + citations. Exported for contract tests. */
export function parseChatSse(raw: string): any {
  let done: any = null; let text = '';
  for (const frame of String(raw ?? '').split(/\r?\n\r?\n/)) {
    let event = ''; const dataLines: string[] = [];
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) continue;
    try {
      const data = JSON.parse(dataLines.join('\n'));
      if (event === 'done') done = data;
      else if (event === 'token' && typeof data?.token === 'string') text += data.token;
    } catch { /* ignore malformed frame */ }
  }
  if (done) return done;
  return text ? { answer: text.trim(), citations: [], refused: false } : {};
}

/**
 * The ONLY /ai/chat payload shape: confirmed transcript/question
 * TEXT + language + locked UUID context ids. There is deliberately
 * no audio field, file body or upload path anywhere in this
 * client — voice input reaches here as reviewed text only.
 * Exported for contract tests.
 */
export function buildAiChatBody(args: {
  message: string; language: Locale; context?: AiContext;
}): Record<string, string> {
  return {
    message: args.message.slice(0, AI_MAX_QUESTION_CHARS), language: args.language,
    // Full locked context: UUID ids scope retrieval directly;
    // codes are resolved server-side (router.py) when ids are
    // absent, revision/checkpoint sharpen the retrieval query.
    ...(args.context?.machine_id ? { machine_id: args.context.machine_id } : {}),
    ...(args.context?.part_id ? { part_id: args.context.part_id } : {}),
    ...(args.context?.machine_code ? { machine_code: args.context.machine_code } : {}),
    ...(args.context?.part_number ? { part_number: args.context.part_number } : {}),
    ...(args.context?.revision_code ? { revision_code: args.context.revision_code } : {}),
    ...(args.context?.checkpoint_code ? { checkpoint_code: args.context.checkpoint_code } : {}),
    ...(args.context?.inspection_id ? { inspection_id: args.context.inspection_id } : {}),
  };
}

/** Stop-stream abort: caller cancelled consumption of the reply. */
export function aiAbortError(): Error & { code: string } {
  const e = new Error('AI request stopped by user') as Error & { code: string };
  e.name = 'AbortError'; e.code = 'AI_ABORTED';
  return e;
}
export function isAiAbortError(e: unknown): boolean {
  return (e as any)?.code === 'AI_ABORTED' || (e as any)?.name === 'AbortError';
}

export async function askCopilot(args: {
  message: string; language: Locale; context?: AiContext;
  /** Stop-stream: aborting rejects with aiAbortError() and the late
   * reply is discarded by the caller. NOTE: src/lib/api.ts buffers
   * the SSE body (res.text()) and takes no AbortSignal, so this
   * cancels UI consumption, not the underlying socket — token-level
   * streaming/abort needs an api.ts change (outside this slice). */
  signal?: AbortSignal;
}): Promise<AiChatReply> {
  if (args.signal?.aborted) throw aiAbortError();
  const request = api<string>('/ai/chat', {
    method: 'POST', timeoutMs: 60000, rawText: true,
    body: buildAiChatBody(args),
  });
  const raw = args.signal
    ? await new Promise<string>((resolve, reject) => {
      const onAbort = () => reject(aiAbortError());
      args.signal!.addEventListener('abort', onAbort, { once: true });
      request.then(
        (v) => { args.signal!.removeEventListener('abort', onAbort); resolve(v); },
        (e) => { args.signal!.removeEventListener('abort', onAbort); reject(e); },
      );
    })
    : await request;
  const d = parseChatSse(raw);
  const citations = normalizeCitations(d?.citations);
  return {
    answer: sanitizeAnswerCitations(String(d?.answer ?? ''), citations),
    citations,
    refused: d?.refused === true,
    interactionId: d?.interaction_id ?? undefined,
    model: typeof d?.model === 'string' ? d.model : undefined,
    groundedDocCount: typeof d?.grounded_doc_count === 'number'
      ? d.grounded_doc_count : undefined,
  };
}

export async function draftShiftBrief(args: {
  /** Kept for caller compatibility; backend ShiftBriefIn has no
   * handover_id — stats are a rolling SQL window, not per-handover. */
  handoverId?: string;
  hours?: number; shiftLabel?: string; language: Locale;
}): Promise<AiShiftBrief> {
  const d = await api<any>('/ai/draft/shift-brief', {
    method: 'POST', timeoutMs: 60000,
    body: {
      hours: args.hours ?? 12,
      ...(args.shiftLabel ? { shift_label: args.shiftLabel } : {}),
      language: args.language,
    },
  });
  const rawStats = (d?.stats ?? d?.metrics ?? {}) as Record<string, unknown>;
  const stats: Record<string, number> = {};
  for (const [k, v] of Object.entries(rawStats)) {
    // Locked SQL tiles: integers only. Anything non-numeric from the
    // wire is dropped rather than rendered as a "count".
    if (typeof v === 'number' && Number.isFinite(v)) stats[k] = Math.trunc(v);
  }
  const citations = normalizeCitations(d?.citations);
  const draftText = String(
    d?.brief ?? d?.draft_text ?? d?.draft ?? d?.prose
    ?? (Array.isArray(d?.bullets) ? d.bullets.join('\n') : ''));
  return {
    stats,
    draftText: sanitizeAnswerCitations(draftText, citations),
    citations,
    interactionId: d?.interaction_id ?? undefined,
    model: typeof d?.model === 'string' ? d.model : undefined,
  };
}

/** Thumbs feedback feeds the eval/audit log; fire-and-forget for UI. */
export async function sendAiFeedback(
  interactionId: string, rating: 'up' | 'down',
): Promise<void> {
  await api('/ai/feedback', {
    method: 'POST',
    body: { interaction_id: interactionId, feedback: rating.toUpperCase() },
  });
}

// ------------------------------------------- ephemeral session history
export interface AiMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  citations?: AiCitation[];
  refused?: boolean;
  interactionId?: string;
  model?: string;
}

let sessionMessages: AiMessage[] = [];
let messageSeq = 0;
const sessionListeners = new Set<() => void>();
const notifySession = () => sessionListeners.forEach((fn) => fn());

export function getAiSessionMessages(): AiMessage[] { return sessionMessages; }
export function appendAiMessage(m: Omit<AiMessage, 'id'>): AiMessage {
  messageSeq += 1;
  const msg: AiMessage = { ...m, id: `ai-${messageSeq}` };
  // Bounded ephemeral history (shared tablet memory + privacy).
  sessionMessages = [...sessionMessages, msg].slice(-50);
  notifySession();
  return msg;
}
export function subscribeAiSession(fn: () => void): () => void {
  sessionListeners.add(fn);
  return () => { sessionListeners.delete(fn); };
}

/**
 * Wipe ALL ephemeral AI state: chat history + cached health. Called
 * on logout (store.logout) alongside the photo-vault wipe so a shared
 * tablet never shows the previous operator's questions. Nothing AI
 * related is ever written to device storage.
 */
export function wipeAiSession(): void {
  sessionEpoch += 1;
  sessionMessages = [];
  healthCache = null; healthCachedAt = 0;
  healthInFlight = null;
  notifySession();
}

// Server URL fixed in Settings/Login: cached health (offline /
// disabled / unavailable) belongs to the OLD server — wipe it (and
// ephemeral history) so the entry re-probes the new server at once
// instead of staying hidden/stale for the 60s-5m TTL.
if (typeof onBaseUrlChange === 'function') onBaseUrlChange(wipeAiSession);

/** Known SQL stat keys -> i18n tile labels (aliases deduped, first wins). */
const STAT_LABELS: [string, TranslationKey][] = [
  // Backend _shift_stats keys (router.py) first, legacy aliases after.
  ['inspections_submitted', 'ai.shiftStatTotal'],
  ['ok_approved', 'ai.shiftStatApproved'],
  ['ng_rejected', 'ai.shiftStatRejected'],
  ['pending_review', 'ai.shiftStatPendingReviews'],
  ['ok_fpa', 'ai.shiftStatOkFpa'],
  ['approved', 'ai.shiftStatApproved'],
  ['ng_hold', 'ai.shiftStatNgHold'],
  ['open_holds', 'ai.shiftStatOpenHolds'],
  ['patrol_due', 'ai.shiftStatPatrolDue'],
  ['patrols_due', 'ai.shiftStatPatrolDue'],
  ['total_inspections', 'ai.shiftStatTotal'],
  ['rejected', 'ai.shiftStatRejected'],
  ['pending', 'ai.shiftStatPending'],
  ['under_review', 'ai.shiftStatUnderReview'],
  ['pending_quality_reviews', 'ai.shiftStatPendingReviews'],
  ['repeat_defect_alerts_open', 'ai.shiftStatRepeatAlerts'],
  ['open_escalations', 'ai.shiftStatEscalations'],
];

export function lockedStatTiles(
  stats: Record<string, number>,
): { key: string; labelKey: TranslationKey; value: number }[] {
  const seen = new Set<TranslationKey>();
  const tiles: { key: string; labelKey: TranslationKey; value: number }[] = [];
  for (const [key, labelKey] of STAT_LABELS) {
    if (typeof stats[key] === 'number' && !seen.has(labelKey)) {
      seen.add(labelKey);
      tiles.push({ key, labelKey, value: stats[key] });
    }
  }
  return tiles;
}

