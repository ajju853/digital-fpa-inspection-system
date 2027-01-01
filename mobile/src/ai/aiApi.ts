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
import { api, ApiError, apiStreamText, onBaseUrlChange } from '../lib/api';
import type { Locale, TranslationKey, Translator } from '../i18n';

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
  | { kind: 'offline'; code: string }
  /** 401/403 on the health probe: session expired or role not
   * allowed. Distinct from unavailable — retrying the connection
   * cannot fix it, re-login (or a role grant) can. */
  | { kind: 'auth'; code: string };

export type AiErrorKind =
  | 'disabled' | 'offline' | 'unavailable' | 'rate_limited'
  | 'forbidden' | 'auth' | 'timeout' | 'error';

/** Classify a failed AI call into the calm UI states (blueprint p.06/08).
 * Raw stack traces / ECONNREFUSED / ports never reach the UI: callers
 * render localized copy plus this stable code only. */
export function classifyAiError(e: unknown): { kind: AiErrorKind; code: string } {
  const status = e instanceof ApiError ? e.status : (e as any)?.status;
  const code = String((e as any)?.code ?? '').toUpperCase();
  if (code.includes('DISABLED')) return { kind: 'disabled', code: 'AI_DISABLED' };
  // Our own deadline (api.ts TIMEOUT, status 0) is not offline:
  // the server may be up but slow. Must precede the status-0 rule.
  if (code === 'TIMEOUT' || code.includes('TIMED_OUT') || status === 504) {
    return { kind: 'timeout', code: 'TIMEOUT' };
  }
  if (status === 0 || code === 'NETWORK') return { kind: 'offline', code: 'OFFLINE' };
  if (status === 401 || code === 'UNAUTHORIZED') {
    return { kind: 'auth', code: code || 'UNAUTHORIZED' };
  }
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
  // 'auth' also shows: the sheet explains re-login calmly instead
  // of the entry silently vanishing (or looping on unavailable).
  return health.kind === 'enabled'
    || health.kind === 'unavailable'
    || health.kind === 'offline'
    || health.kind === 'auth';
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
      // 401 (auth) and 403 (forbidden) are not a sick AI service:
      // surface the re-login state, never an unavailable retry loop.
      // A health-probe timeout keeps unavailable + TIMEOUT code
      // (retry-connection is the right action there).
      if (kind === 'auth' || kind === 'forbidden') {
        return { kind: 'auth', code };
      }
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
/** Canonical citation tag: "src-01" / "SRC-007" -> "SRC-1" / "SRC-7"
 * (zero padding is formatting, not a different source); null when the
 * value is not a positive SRC-n tag at all. */
export function normalizeSrcTag(raw: string): string | null {
  const m = /^SRC-(\d+)$/i.exec(String(raw ?? '').trim());
  if (!m) return null;
  const n = parseInt(m[1], 10);
  return n > 0 ? `SRC-${n}` : null;
}

function normalizeCitations(raw: unknown): AiCitation[] {
  if (!Array.isArray(raw)) return [];
  const out: AiCitation[] = [];
  raw.forEach((c: any, i: number) => {
    if (!c || typeof c !== 'object') return;
    const tag = String(c.tag ?? c.id ?? `SRC-${i + 1}`).replace(/^\[|\]$/g, '');
    out.push({
      tag: normalizeSrcTag(tag) ?? `SRC-${i + 1}`,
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
  const valid = new Set(
    citations.map((c) => normalizeSrcTag(c.tag) ?? c.tag.toUpperCase()));
  // OWASP LLM05 (improper output handling): model output is untrusted.
  // Unverified [SRC-n] tags and external URLs (injection exfil/phish
  // vector; citations resolve to internal routes only) never render.
  // Bare "www.…" hosts are URLs too — no scheme required to phish.
  // Zero-padded tags ([SRC-01]) normalize to the verified tag
  // instead of being stripped as unknown.
  return answer
    .replace(/https?:\/\/[^\s)\]]+/gi, '')
    .replace(/\bwww\.[^\s)\]]+/gi, '')
    .replace(/\[SRC-(\d+)\]/gi, (_m, n) => {
      const tag = normalizeSrcTag(`SRC-${n}`);
      return tag && valid.has(tag) ? `[${tag}]` : '';
    });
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
    const tag = normalizeSrcTag(m[1]) ?? m[1].toUpperCase();
    parts.push({ text: `[${tag}]`, tag });
    last = m.index + m[0].length;
  }
  if (last < answer.length) parts.push({ text: answer.slice(last) });
  return parts.length ? parts : [{ text: answer }];
}

// -------------------------------------------------------------- calls
/** Retryable stream failure: the SSE body ended without a verified
 * `done` frame (truncated / token-only / error-event stream). The
 * partial token text is UNVERIFIED model output — it must never
 * render as an answer, so callers surface the calm retry copy via
 * classifyAiError instead. */
export function aiStreamError(code = 'AI_STREAM_INCOMPLETE'):
Error & { code: string } {
  const e = new Error('AI stream ended without a verified reply') as
    Error & { code: string };
  e.code = code;
  return e;
}

/** Backend /ai/chat streams SSE (meta/token/[replace_refusal]/done);
 * only the `done` frame carries the verified answer + citations.
 * A `replace_refusal` frame means any partial token text failed
 * server-side verification: the result is the refusal, never the
 * partial. No `done` frame -> aiStreamError (retryable), whatever
 * tokens arrived. Exported for contract tests. */
export function parseChatSse(raw: string): any {
  // Strip a UTF-8 BOM some proxies prepend; it would otherwise
  // poison the first frame's `event:` line.
  const body = String(raw ?? '').replace(/^\uFEFF/, '');
  let done: any = null;
  let refusal: any = null;
  let streamErrorCode: string | null = null;
  // Frame separators may be CRLF, LF or lone CR (old proxies).
  for (const frame of body.split(/\r\n\r\n|\n\n|\r\r/)) {
    let event = ''; const dataLines: string[] = [];
    for (const line of frame.split(/\r\n|\n|\r/)) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) continue;
    let data: any;
    try {
      data = JSON.parse(dataLines.join('\n'));
    } catch { continue; /* malformed frame: never an answer */ }
    if (event === 'done') done = data;
    else if (event === 'replace_refusal') refusal = data;
    else if (event === 'error') {
      const code = data?.code ?? data?.error?.code;
      streamErrorCode = typeof code === 'string' && code
        ? code.toUpperCase() : 'AI_STREAM_ERROR';
    }
    // meta/token frames are progress only — token text is never
    // promoted to an answer without the verified done frame.
  }
  if (streamErrorCode) throw aiStreamError(streamErrorCode);
  if (!done || typeof done !== 'object') {
    throw aiStreamError();
  }
  if (refusal) {
    // Server swapped the partial for the honest refusal: honor it
    // even if a done frame still carries partial text/citations.
    return {
      ...done,
      answer: typeof refusal.answer === 'string' && refusal.answer
        ? refusal.answer : done.answer,
      citations: [],
      refused: true,
    };
  }
  return done;
}

/**
 * The ONLY /ai/chat payload shape: confirmed transcript/question
 * TEXT + language + locked UUID context ids. There is deliberately
 * no audio field, file body or upload path anywhere in this
 * client — voice input reaches here as reviewed text only.
 * Exported for contract tests.
 */
/** Backend ChatIn code pattern (router.py _CODE): a code outside it
 * 422s the WHOLE chat request, so an odd display code (placeholder
 * "—", "M/C #3", overlong label) must be dropped client-side —
 * context is a retrieval hint, never worth killing the question. */
const AI_CONTEXT_CODE_RE = /^[A-Za-z0-9][A-Za-z0-9._\-/ ]{0,63}$/;
const AI_UUID_RE =
  /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const validCode = (v?: string): v is string =>
  typeof v === 'string' && AI_CONTEXT_CODE_RE.test(v);
const validUuid = (v?: string): v is string =>
  typeof v === 'string' && AI_UUID_RE.test(v);

export function buildAiChatBody(args: {
  message: string; language: Locale; context?: AiContext;
}): Record<string, string> {
  const ctx = args.context;
  return {
    message: args.message.slice(0, AI_MAX_QUESTION_CHARS), language: args.language,
    // Full locked context: UUID ids scope retrieval directly;
    // codes are resolved server-side (router.py) when ids are
    // absent, revision/checkpoint sharpen the retrieval query.
    // Anything failing the backend's own validation is dropped
    // here instead of failing the request with a 422.
    ...(validUuid(ctx?.machine_id) ? { machine_id: ctx.machine_id } : {}),
    ...(validUuid(ctx?.part_id) ? { part_id: ctx.part_id } : {}),
    ...(validCode(ctx?.machine_code) ? { machine_code: ctx.machine_code } : {}),
    ...(validCode(ctx?.part_number) ? { part_number: ctx.part_number } : {}),
    ...(validCode(ctx?.revision_code) ? { revision_code: ctx.revision_code } : {}),
    ...(validCode(ctx?.checkpoint_code) ? { checkpoint_code: ctx.checkpoint_code } : {}),
    ...(validUuid(ctx?.inspection_id) ? { inspection_id: ctx.inspection_id } : {}),
  };
}

/**
 * Quick-chip prompts. With locked context the prompt names the
 * checkpoint/part; without it (Home entry) a context-free prompt is
 * sent — never a literal "—" placeholder the model would treat as a
 * real checkpoint/part code.
 */
export function copilotChipPrompts(
  context: AiContext | undefined, t: Translator,
): { sop: string; past: string; gauge: string } {
  const hasScope = !!(context?.machine_code || context?.part_number);
  return {
    sop: context?.checkpoint_code
      ? t('ai.chipSopPrompt', { checkpoint: context.checkpoint_code })
      : t('ai.chipSopPromptNoContext'),
    past: context?.part_number
      ? t('ai.chipPastDefectPrompt', { part: context.part_number })
      : t('ai.chipPastDefectPromptNoContext'),
    gauge: hasScope
      ? t('ai.chipGaugePrompt') : t('ai.chipGaugePromptNoContext'),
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

const askInFlight = new Map<string, Promise<AiChatReply>>();

export function askCopilot(args: {
  message: string; language: Locale; context?: AiContext;
  /** Stop-stream: aborting cancels the underlying XHR stream. */
  signal?: AbortSignal;
  /** Evidence-first: verified sources arrive ~1 s in (retrieval
   * only), long before CPU generation finishes — render them while
   * the draft is still being written. */
  onSources?: (citations: AiCitation[]) => void;
}): Promise<AiChatReply> {
  // Reject, never throw synchronously: this wrapper is not async
  // (dedupe map), and .catch() callers must still get a promise.
  if (args.signal?.aborted) return Promise.reject(aiAbortError());
  // Duplicate guard: double-tap / sheet+voice asking the identical
  // question with identical context shares ONE generation instead
  // of two CPU generations and two answer bubbles.
  const dedupeKey = JSON.stringify([
    args.message.trim().toLowerCase(), args.language,
    args.context ?? null]);
  const existing = askInFlight.get(dedupeKey);
  if (existing) return existing;
  const promise = askCopilotOnce(args).finally(() => {
    if (askInFlight.get(dedupeKey) === promise) {
      askInFlight.delete(dedupeKey);
    }
  });
  askInFlight.set(dedupeKey, promise);
  return promise;
}

/** Extract complete SSE frames from a growing buffer; returns the
 * unconsumed tail. Exported for contract tests. */
export function drainSseFrames(buffer: string): {
  frames: { event: string; data: any }[]; rest: string;
} {
  const frames: { event: string; data: any }[] = [];
  let rest = buffer.replace(/^\uFEFF/, '');
  for (;;) {
    const match = /\r\n\r\n|\n\n|\r\r/.exec(rest);
    if (!match) break;
    const frame = rest.slice(0, match.index);
    rest = rest.slice(match.index + match[0].length);
    let event = ''; const dataLines: string[] = [];
    for (const line of frame.split(/\r\n|\n|\r/)) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!dataLines.length) continue;
    try {
      frames.push({ event, data: JSON.parse(dataLines.join('\n')) });
    } catch { /* malformed frame: never an answer */ }
  }
  return { frames, rest };
}

async function askCopilotOnce(args: {
  message: string; language: Locale; context?: AiContext;
  signal?: AbortSignal;
  onSources?: (citations: AiCitation[]) => void;
}): Promise<AiChatReply> {
  if (args.signal?.aborted) throw aiAbortError();
  // True streaming (XHR onprogress): sources render in ~1 s while
  // the CPU model drafts; the verified `done` frame still decides
  // the final answer (parseChatSse contract unchanged).
  let buffer = '';
  let sourcesSent = false;
  const raw = await apiStreamText('/ai/chat', {
    timeoutMs: 90000, signal: args.signal,
    body: buildAiChatBody(args),
    onChunk: (delta) => {
      if (!args.onSources || sourcesSent) return;
      buffer += delta;
      const { frames, rest } = drainSseFrames(buffer);
      buffer = rest;
      for (const frame of frames) {
        if (frame.event === 'sources') {
          sourcesSent = true;
          args.onSources(normalizeCitations(frame.data?.citations));
        }
      }
    },
  }).catch((e) => {
    if (isAiAbortError(e)) throw aiAbortError();
    throw e;
  });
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
  /** Ephemeral in-memory creation time (bubble timestamp); lives only
   * in the session array and is wiped on logout with the history. */
  createdAt?: number;
}

let sessionMessages: AiMessage[] = [];
let messageSeq = 0;
const sessionListeners = new Set<() => void>();
const notifySession = () => sessionListeners.forEach((fn) => fn());

export function getAiSessionMessages(): AiMessage[] { return sessionMessages; }
export function appendAiMessage(m: Omit<AiMessage, 'id'>): AiMessage {
  // Duplicate guard: same interaction (two sheets / late retry) or
  // an identical consecutive bubble (double-tap) appends once.
  if (m.interactionId) {
    const existing = sessionMessages.find(
      (x) => x.interactionId === m.interactionId);
    if (existing) return existing;
  }
  const last = sessionMessages[sessionMessages.length - 1];
  if (last && last.role === m.role
      && last.text.trim().toLowerCase()
        === m.text.trim().toLowerCase()) {
    return last;
  }
  messageSeq += 1;
  const msg: AiMessage = { ...m, id: `ai-${messageSeq}`, createdAt: m.createdAt ?? Date.now() };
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
  askInFlight.clear();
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

