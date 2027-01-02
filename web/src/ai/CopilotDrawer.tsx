import {
  useCallback, useEffect, useRef, useState, type ReactNode,
} from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../ui';
import {
  AI_FEEDBACK_REASONS, classifyChatResult, insertDraftIntoPage,
  internalRoute, retryAfterSeconds, sendAiFeedback, stateForError,
  streamAiChat, useAiHealth,
  type AiChatRequest, type AiCitation, type AiFeedbackReasonCode,
  type AiHealth, type AiLanguage, type CopilotState,
} from './aiApi';
import './ai.css';

/* Context-aware AI Copilot drawer (blueprint p.4): 420px non-blocking
   slide-over. Draft-only — Insert as Draft Note populates a remarks
   field for human edit and never auto-saves/submits. All 6 states
   (p.8): idle / streaming / grounded / refusal / disabled 503 /
   429-timeout. Focus trap + Esc + focus return + aria-live. */

export const STARTER_CHIPS:
  { label: string; query: string; language: AiLanguage }[] = [
  { label: 'Explain current SOP', query: 'Explain the current approved SOP steps for this context.', language: 'en' },
  { label: 'Similar past defects', query: 'Show similar past defects and what was checked.', language: 'en' },
  { label: 'Check Hold SOP', query: 'What does the current Hold / containment SOP say?', language: 'en' },
  { label: 'हिंदी में बताओ', query: 'हिंदी में बताओ — पिछले defect क्या थे और क्या check करना है?', language: 'hi' },
  { label: 'मराठीत सांगा', query: 'मराठीत सांगा — मागील defect काय होते आणि काय तपासायचे?', language: 'mr' },
];

/** Render answer text with [SRC-n] as chips. Chips for citations with a
 * valid internal route navigate; others are inert labels. */
export function renderAnswerWithSrcChips(
  text: string, citations: AiCitation[], onClose?: () => void,
): ReactNode[] {
  const byId = new Map(citations.map((c) => [c.id.toUpperCase(), c]));
  // Markdown list markers (- / *) render as clean bullets; the raw
  // dash/asterisk prefix read like unrendered markdown in the drawer.
  const cleaned = text.replace(/^(\s*)[-*]\s+/gm, '$1• ');
  const parts = cleaned.split(/(\[SRC-\d+\])/gi);
  return parts.map((part, i) => {
    const m = /^\[(SRC-\d+)\]$/i.exec(part);
    if (!m) return <span key={i}>{part}</span>;
    const cite = byId.get(m[1].toUpperCase());
    if (!cite) return null; // invalid/unverified tag: stripped, never shown
    const route = internalRoute(cite.route);
    const label = m[1].toUpperCase();
    return route
      ? <Link key={i} className="ai-src-chip" to={route} onClick={onClose} aria-label={`${label}: ${cite.title}`}>{label}</Link>
      : <span key={i} className="ai-src-chip" aria-label={`${label} citation`}>{label}</span>;
  });
}

/** Input to restore after a failed send: the sent question comes back
 * for edit/retry — unless the user already typed a new question while
 * streaming, which is never clobbered. */
/** Composer auto-grow bounds (px): one line at rest, capped so the
 * drawer body keeps room; beyond the cap the textarea scrolls. */
export function composerHeight(scrollHeight: number): number {
  return Math.min(120, Math.max(48, scrollHeight));
}

export function restoreInputAfterError(
  currentInput: string, sentQuery: string,
): string {
  return currentInput.trim() ? currentInput : sentQuery;
}

export interface CopilotViewProps {
  state: CopilotState;
  scopeLabel: string;
  model: string | null;
  question: string;
  answer: string;
  citations: AiCitation[];
  latencyMs: number | null;
  errorNote: string | null;
  input: string;
  inserted: boolean;
  copied: boolean;
  feedback: 'up' | 'down' | null;
  /** V2 thumbs-down reason pills (optional for older callers). */
  feedbackReason?: AiFeedbackReasonCode | null;
  feedbackSent?: boolean;
  /** Feedback POST in flight — thumbs/pills disabled, no success yet. */
  feedbackPending?: boolean;
  /** Feedback POST failed (or no interaction id) — shown with retry. */
  feedbackError?: string | null;
  onFeedbackRetry?: () => void;
  /** Rate-limit countdown seconds; retry disabled while > 0. */
  retryAfterSec?: number | null;
  /** Health flipped off/unhealthy while open: asking is paused but
   * the typed question and any answer stay exactly as they are. */
  unavailable?: boolean;
  /** Insert-as-Draft found no opt-in field; Copy was offered instead. */
  insertNote?: string | null;
  onClose: () => void;
  onInput: (v: string) => void;
  onAsk: (q: string, language?: AiLanguage) => void;
  onStop: () => void;
  onRetry: () => void;
  onInsert: () => void;
  onCopy: () => void;
  onFeedback: (r: 'up' | 'down') => void;
  onFeedbackReason?: (code: AiFeedbackReasonCode | null) => void;
}

/** Thumbs-down reason pills: one tap logs the ticket with a
 * reason_code for the QM feedback queue; skip sends without one. */
export function FeedbackReasonPills({ reason, sent, pending, error,
  onPick, onRetry }: {
  reason: AiFeedbackReasonCode | null;
  sent: boolean;
  pending?: boolean;
  error?: string | null;
  onPick: (code: AiFeedbackReasonCode | null) => void;
  onRetry?: () => void;
}) {
  if (sent) {
    return (
      <p className="ai-foot-note" role="status" style={{ textAlign: 'left' }}>
        Thanks — logged for Quality Manager review
        {reason ? ` (${AI_FEEDBACK_REASONS.find((r) => r.code === reason)?.label})` : ''}.
      </p>
    );
  }
  return (
    <div>
      <p className="ai-foot-note" style={{ textAlign: 'left', marginBottom: 0 }}>
        What went wrong? One tap sends it to the QM feedback queue.
      </p>
      <div className="ai-reason-pills" role="group"
        aria-label="Why was this answer not helpful?">
        {AI_FEEDBACK_REASONS.map((r) => (
          <button key={r.code} type="button" className="ai-reason-pill"
            aria-pressed={reason === r.code} disabled={!!pending}
            onClick={() => onPick(r.code)}>{r.label}</button>
        ))}
        <button type="button" className="ai-reason-pill"
          disabled={!!pending}
          onClick={() => onPick(null)}>Send without reason</button>
      </div>
      {pending && (
        <p className="ai-foot-note" role="status" style={{ textAlign: 'left' }}>
          Sending feedback…
        </p>
      )}
      {error && !pending && (
        <p className="ai-foot-note" role="alert" style={{ textAlign: 'left' }}>
          {error}{' '}
          {onRetry && (
            <button type="button" className="ai-btn" onClick={onRetry}>
              Retry feedback
            </button>
          )}
        </p>
      )}
    </div>
  );
}

/** Feedback status line for thumbs-up (down uses the reason pills). */
export function FeedbackStatus({ sent, pending, error, onRetry }: {
  sent?: boolean; pending?: boolean; error?: string | null;
  onRetry?: () => void;
}) {
  if (pending) {
    return <p className="ai-foot-note" role="status" style={{ textAlign: 'left' }}>
      Sending feedback…</p>;
  }
  if (error) {
    return (
      <p className="ai-foot-note" role="alert" style={{ textAlign: 'left' }}>
        {error}{' '}
        {onRetry && (
          <button type="button" className="ai-btn" onClick={onRetry}>
            Retry feedback
          </button>
        )}
      </p>
    );
  }
  if (sent) {
    return <p className="ai-foot-note" role="status" style={{ textAlign: 'left' }}>
      Thanks — feedback logged.</p>;
  }
  return null;
}

/** Presentational drawer (SSR-testable for all 6 states). */
export function CopilotDrawerView(p: CopilotViewProps) {
  const composerRef = useRef<HTMLTextAreaElement>(null);
  // Auto-grow with wrapped/multiline text and shrink back on clear
  // (send empties the input) instead of hiding long questions behind
  // a 1-row inner scrollbar or leaving a manually-dragged tall box.
  useEffect(() => {
    const el = composerRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${composerHeight(el.scrollHeight)}px`;
  }, [p.input]);
  const live = p.state === 'grounded' ? 'Answer ready. Draft only — verify against approved SOP.'
    : p.state === 'refusal' ? 'No evidence in approved docs. Safe refusal.'
    : p.state === 'disabled' ? 'Copilot offline. Inspections work normally.'
    : p.state === 'rate_limited' ? 'Request timed out or rate limited. Your question is preserved.'
    : p.state === 'streaming' ? 'Searching current approved docs.'
    : p.state === 'stopped' ? 'Stopped. Partial answer is unverified.'
    : p.state === 'error' ? 'Copilot request failed. Your question is preserved.'
    : '';
  return (
    <div className="ai-drawer" data-ai-copilot data-state={p.state}
      role="dialog" aria-modal="true" aria-labelledby="ai-copilot-title"
      aria-describedby="ai-copilot-ribbon">
      <div className="ai-head">
        <span className="ai-head-icon" aria-hidden="true"><Icon name="intelligence" size={16} /></span>
        <div>
          <h2 id="ai-copilot-title">AI Copilot
            <span className="ai-draft-badge">DRAFT ONLY</span>
          </h2>
          <p className="ai-scope">{p.scopeLabel}</p>
        </div>
        <button type="button" className="ai-close" aria-label="Close AI Copilot"
          onClick={p.onClose}><Icon name="x" size={18} /></button>
      </div>
      <div className="ai-ribbon" id="ai-copilot-ribbon" role="note">
        <Icon name="alertTriangle" size={15} />
        Copilot only — verify against approved SOP before action.
      </div>
      <div className="ai-body">
        <div className="ai-sr-only" aria-live="polite">{live}</div>

        {p.state === 'idle' && (
          <>
            <p style={{ margin: 0, fontSize: 14 }}>
              Ask Digital FPA Copilot — answers come only from current
              approved records your role can see, with citations.
            </p>
            <div className="ai-starters" aria-label="Starter questions">
              {STARTER_CHIPS.map((c) => (
                <button key={c.label} type="button" className="ai-starter"
                  disabled={!!p.unavailable}
                  onClick={() => p.onAsk(c.query, c.language)}>{c.label}</button>
              ))}
            </div>
          </>
        )}

        {p.unavailable && p.state !== 'disabled' && (
          <div className="ai-state calm" role="status">
            <h3>Copilot paused / offline</h3>
            <p>Asking is paused until the local AI service recovers.
              Your typed question is preserved below — nothing is lost.</p>
          </div>
        )}

        {p.question && p.state !== 'idle' && (
          <div className="ai-user-msg">{p.question}</div>
        )}

        {p.state === 'streaming' && (
          <>
            <div className="ai-streaming" role="status">
              <span className="spinner" aria-hidden="true" />
              Searching current approved docs…
            </div>
            {p.answer && (
              <div className="ai-answer">
                <div className="ai-answer-text">
                  {renderAnswerWithSrcChips(p.answer, p.citations, p.onClose)}
                </div>
              </div>
            )}
          </>
        )}

        {p.state === 'grounded' && (
          <>
            <div className="ai-answer">
              <div className="ai-answer-meta">
                {(p.model ?? 'Model not reported').toUpperCase()}
                {p.latencyMs !== null && ` · ${(p.latencyMs / 1000).toFixed(1)}s`}
                {` · ${p.citations.length} source${p.citations.length === 1 ? '' : 's'}`}
              </div>
              <div className="ai-answer-text">
                {renderAnswerWithSrcChips(p.answer, p.citations, p.onClose)}
              </div>
              <div className="ai-answer-actions">
                <button type="button" className="ai-btn-primary" onClick={p.onInsert}>
                  {p.inserted ? 'Inserted as draft ✓' : 'Insert as Draft Note'}
                </button>
                <button type="button" className="ai-btn" onClick={p.onCopy}>
                  <Icon name="copy" size={14} /> {p.copied ? 'Copied' : 'Copy'}
                </button>
                <span className="ai-thumbs">
                  <button type="button" className="ai-thumb" aria-label="Helpful"
                    aria-pressed={p.feedback === 'up'}
                    disabled={!!p.feedbackPending || !!p.feedbackSent}
                    onClick={() => p.onFeedback('up')}>👍</button>
                  <button type="button" className="ai-thumb" aria-label="Not helpful"
                    aria-pressed={p.feedback === 'down'}
                    disabled={!!p.feedbackPending || !!p.feedbackSent}
                    onClick={() => p.onFeedback('down')}>👎</button>
                </span>
              </div>
              {p.insertNote && (
                <p className="ai-foot-note" role="status"
                  style={{ textAlign: 'left' }}>{p.insertNote}</p>
              )}
              {p.feedback === 'up' && (
                <FeedbackStatus sent={!!p.feedbackSent}
                  pending={!!p.feedbackPending}
                  error={p.feedbackError ?? null}
                  onRetry={p.onFeedbackRetry} />
              )}
            {p.feedback === 'down' && p.onFeedbackReason && (
                <FeedbackReasonPills
                  reason={p.feedbackReason ?? null}
                  sent={!!p.feedbackSent}
                  pending={!!p.feedbackPending}
                  error={p.feedbackError ?? null}
                  onPick={p.onFeedbackReason}
                  onRetry={p.onFeedbackRetry} />
              )}
            </div>
            {p.citations.length > 0 && (
              <div className="ai-evidence">
                <div className="ai-evidence-label">Cited evidence (click to open)</div>
                {p.citations.map((c) => {
                  const route = internalRoute(c.route);
                  const badge = (c.badge ?? 'REF').toUpperCase();
                  const inner = (
                    <>
                      <span>
                        <b>[{c.id}] {c.title}</b>
                        {(c.subtitle || c.revision) && (
                          <span>{[c.subtitle, c.revision ? `Rev ${c.revision}` : null]
                            .filter(Boolean).join(' · ')}</span>
                        )}
                      </span>
                      <span className={`ai-evidence-badge ${badge === 'CURRENT' ? 'current' : badge === 'VERIFIED' ? '' : 'ref'}`}>
                        {badge}
                      </span>
                    </>
                  );
                  return route
                    ? <Link key={c.id} className="ai-evidence-card" to={route} onClick={p.onClose}>{inner}</Link>
                    : <div key={c.id} className="ai-evidence-card">{inner}</div>;
                })}
              </div>
            )}
            <div className="ai-starters" aria-label="Follow-up questions">
              {STARTER_CHIPS.slice(3).map((c) => (
                <button key={c.label} type="button" className="ai-starter"
                  disabled={!!p.unavailable}
                  onClick={() => p.onAsk(c.query, c.language)}>{c.label}</button>
              ))}
            </div>
          </>
        )}

        {p.state === 'refusal' && (
          <div className="ai-state" role="alert">
            <h3>No Data in approved docs</h3>
            <p>{p.answer
              || 'I cannot answer reliably without guessing. No current SOP matches this request — check Templates or escalate to your Quality Manager.'}</p>
            <div className="ai-answer-actions" style={{ marginTop: 0 }}>
              <Link className="ai-btn" to="/templates" onClick={p.onClose}>Open Templates</Link>
              <button type="button" className="ai-btn" onClick={p.onRetry}>Edit question</button>
              <span className="ai-thumbs">
                <button type="button" className="ai-thumb" aria-label="Helpful refusal"
                  aria-pressed={p.feedback === 'up'}
                  disabled={!!p.feedbackPending || !!p.feedbackSent}
                  onClick={() => p.onFeedback('up')}>👍</button>
                <button type="button" className="ai-thumb" aria-label="Not helpful"
                  aria-pressed={p.feedback === 'down'}
                  disabled={!!p.feedbackPending || !!p.feedbackSent}
                  onClick={() => p.onFeedback('down')}>👎</button>
              </span>
            </div>
            {p.feedback === 'up' && (
              <FeedbackStatus sent={!!p.feedbackSent}
                pending={!!p.feedbackPending}
                error={p.feedbackError ?? null}
                onRetry={p.onFeedbackRetry} />
            )}
            {p.feedback === 'down' && p.onFeedbackReason && (
              <FeedbackReasonPills
                reason={p.feedbackReason ?? null}
                sent={!!p.feedbackSent}
                pending={!!p.feedbackPending}
                error={p.feedbackError ?? null}
                onPick={p.onFeedbackReason}
                onRetry={p.onFeedbackRetry} />
            )}
          </div>
        )}

        {p.state === 'disabled' && (
          <div className="ai-state calm" role="alert">
            <h3>Copilot paused / offline</h3>
            <p>Local AI service is unreachable. All FPA, QMS &amp; SQM screens
              stay fully operational — inspections work normally.</p>
            <button type="button" className="ai-btn" onClick={p.onRetry}>
              <Icon name="sync" size={14} /> Retry
            </button>
          </div>
        )}

        {p.state === 'rate_limited' && (
          <div className="ai-state calm" role="alert">
            <h3>Request timed out / rate limited</h3>
            <p>{p.errorNote
              || 'Your typed question is preserved. Retry, or narrow the question to one machine / part.'}</p>
            <button type="button" className="ai-btn" onClick={p.onRetry}
              disabled={!!p.retryAfterSec && p.retryAfterSec > 0}>
              <Icon name="sync" size={14} />
              {p.retryAfterSec && p.retryAfterSec > 0
                ? ` Retry in ${p.retryAfterSec}s` : ' Retry prompt'}
            </button>
          </div>
        )}

        {p.state === 'error' && (
          <div className="ai-state calm" role="alert">
            <h3>Copilot request failed</h3>
            <p>{p.errorNote
              || 'The request failed. Your typed question is preserved — retry, or check with your Quality Manager if it keeps failing.'}</p>
            <button type="button" className="ai-btn" onClick={p.onRetry}>
              <Icon name="sync" size={14} /> Retry prompt
            </button>
          </div>
        )}

        {p.state === 'stopped' && (
          <div className="ai-state calm" role="alert">
            <h3>Stopped — partial answer unverified</h3>
            <p>Generation was stopped before grounding checks finished.
              The partial text below is NOT a verified answer: it cannot
              be inserted as a draft note or rated as grounded.</p>
            {p.answer && (
              <div className="ai-answer">
                <div className="ai-answer-text">{p.answer}</div>
              </div>
            )}
            <div className="ai-answer-actions">
              <button type="button" className="ai-btn" onClick={p.onRetry}>
                <Icon name="sync" size={14} /> Ask again
              </button>
              {p.answer && (
                <button type="button" className="ai-btn" onClick={p.onCopy}>
                  <Icon name="copy" size={14} /> {p.copied ? 'Copied' : 'Copy partial'}
                </button>
              )}
            </div>
          </div>
        )}
      </div>
      <div className="ai-foot">
        <form className="ai-ask" onSubmit={(e) => {
          e.preventDefault();
          if (p.input.trim() && p.state !== 'streaming'
              && !p.unavailable) p.onAsk(p.input.trim());
        }}>
          <textarea ref={composerRef} value={p.input} rows={1} maxLength={2000}
            aria-label="Ask about current SOP or history"
            placeholder="Ask about current SOP or history…"
            onChange={(e) => p.onInput(e.target.value)}
            onKeyDown={(e) => {
              // Never submit mid-IME-composition (Hindi/Marathi input):
              // Enter there confirms the candidate, not the question.
              if (e.key === 'Enter' && !e.shiftKey
                  && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                if (p.input.trim() && p.state !== 'streaming'
                    && !p.unavailable) p.onAsk(p.input.trim());
              }
            }} />
          {p.state === 'streaming'
            ? <button type="button" className="ai-stop" onClick={p.onStop}>■ Stop</button>
            : <button type="submit" className="ai-send" aria-label="Ask AI"
                disabled={!p.input.trim() || !!p.unavailable}>↑</button>}
        </form>
        <p className="ai-foot-note">
          Logged to ai_interactions · Esc to close · Never auto-saves
        </p>
      </div>
    </div>
  );
}

export interface CopilotDrawerProps {
  open: boolean;
  onClose: () => void;
  health: AiHealth | null;
  /** e.g. "Grounded: MLD-03 · Rev A · 14 current docs" */
  scopeLabel?: string;
  context?: AiChatRequest['context'];
  initialQuery?: string;
  /** Bump to re-ask the same initialQuery (Ctrl+K). */
  initialQueryKey?: number;
  /** Override insert target; default inserts into page remarks field. */
  onInsertDraft?: (text: string) => boolean;
}

export default function CopilotDrawer(props: CopilotDrawerProps) {
  const { open, onClose, health } = props;
  const [state, setState] = useState<CopilotState>('idle');
  const [input, setInput] = useState('');
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState('');
  const [citations, setCitations] = useState<AiCitation[]>([]);
  const [model, setModel] = useState<string | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [errorNote, setErrorNote] = useState<string | null>(null);
  const [inserted, setInserted] = useState(false);
  const [insertNote, setInsertNote] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState<'up' | 'down' | null>(null);
  const [feedbackReason, setFeedbackReason] =
    useState<AiFeedbackReasonCode | null>(null);
  const [feedbackSent, setFeedbackSent] = useState(false);
  const [feedbackPending, setFeedbackPending] = useState(false);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const [retryAfterSec, setRetryAfterSec] = useState<number | null>(null);
  const [language, setLanguage] = useState<AiLanguage | undefined>(undefined);
  const abortRef = useRef<AbortController | null>(null);
  const rafRef = useRef<number>(0);
  const pendingAnswerRef = useRef('');
  const interactionRef = useRef<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const lastInitialKey = useRef<number | undefined>(undefined);
  // Generation guard: every ask/stop/close bumps this; async
  // completions from an older generation must never write state.
  const generationRef = useRef(0);
  const stateRef = useRef<CopilotState>('idle');
  stateRef.current = state;
  const questionRef = useRef('');
  // Feedback latch (refs, not state — rapid clicks before a
  // re-render must not double-POST).
  const feedbackBusyRef = useRef(false);
  const feedbackSentRef = useRef(false);
  const feedbackPayloadRef = useRef<{
    rating: 'up' | 'down'; reason: AiFeedbackReasonCode | null;
  } | null>(null);
  // Shell passes an inline onClose (new identity every render); the
  // focus-trap effect must key on `open` only, or its cleanup would
  // yank focus back to the trigger on every Shell re-render.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const ask = useCallback(async (q: string, lang?: AiLanguage) => {
    const query = q.trim().slice(0, 2000);
    if (!query) return;
    const generation = ++generationRef.current;
    const isCurrent = () => generationRef.current === generation;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    // Never let a previous answer's buffered tokens flush into this
    // ask (stop/close-reopen corruption).
    cancelAnimationFrame(rafRef.current); rafRef.current = 0;
    pendingAnswerRef.current = '';
    questionRef.current = query;
    const askLanguage = lang ?? language;
    if (lang) setLanguage(lang);
    // Clear the textarea on send (question stays visible as the user
    // bubble); a failed send restores it via restoreInputAfterError.
    setQuestion(query); setInput(''); setAnswer(''); setCitations([]);
    setErrorNote(null); setInserted(false); setInsertNote(null);
    setCopied(false); setFeedback(null);
    setFeedbackReason(null); setFeedbackSent(false);
    setFeedbackPending(false); setFeedbackError(null);
    feedbackBusyRef.current = false; feedbackSentRef.current = false;
    feedbackPayloadRef.current = null;
    setRetryAfterSec(null);
    setLatencyMs(null); interactionRef.current = null;
    if (health && (!health.enabled || !health.healthy)) {
      // Flag off OR Ollama unreachable: never fire a doomed request,
      // and the question goes back into the composer untouched.
      setInput((prev) => restoreInputAfterError(prev, query));
      setState('disabled'); return;
    }
    setState('streaming');
    const started = performance.now();
    try {
      const result = await streamAiChat(
        { query, language: askLanguage, context: props.context },
        {
          // Buffer tokens in a ref, flush once per animation frame —
          // network cadence must not dictate React render cadence.
          onToken: (_d, full) => {
            if (ctrl.signal.aborted || !isCurrent()) return;
            pendingAnswerRef.current = full;
            if (!rafRef.current) {
              rafRef.current = requestAnimationFrame(() => {
                rafRef.current = 0;
                setAnswer(pendingAnswerRef.current);
              });
            }
          },
          onCitations: (c) => { if (!ctrl.signal.aborted && isCurrent()) setCitations(c); },
          // V2 grounding retraction: swap the streamed draft for the
          // refusal immediately — partial grounded text never lingers.
          onReplaceRefusal: (text) => {
            if (ctrl.signal.aborted || !isCurrent()) return;
            cancelAnimationFrame(rafRef.current); rafRef.current = 0;
            pendingAnswerRef.current = text;
            // Keep 'streaming' (Stop stays available) until the
            // stream actually closes; final classify sets refusal.
            setAnswer(text); setCitations([]);
          },
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted || !isCurrent()) return;
      cancelAnimationFrame(rafRef.current); rafRef.current = 0;
      pendingAnswerRef.current = result.text;
      setAnswer(result.text); // final flush: never leave last tokens unshown
      setCitations(result.citations);
      setModel(result.model ?? health?.model ?? null);
      setLatencyMs(result.latencyMs ?? Math.round(performance.now() - started));
      interactionRef.current = result.interactionId;
      setState(classifyChatResult(result));
    } catch (err) {
      // User Stop / close / superseded ask already transitioned the
      // state; a stale completion must not overwrite it.
      if (ctrl.signal.aborted || !isCurrent()) return;
      // Preserve the question in the textarea for edit/retry.
      setInput((prev) => restoreInputAfterError(prev, query));
      const next = stateForError(err);
      setState(next);
      if (err instanceof Error) {
        const retryAfter = retryAfterSeconds(err);
        if (next === 'rate_limited' && retryAfter) {
          setRetryAfterSec(retryAfter);
          setErrorNote(
            `${err.message} Your question is preserved.`);
        } else {
          setErrorNote(err.message);
        }
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health?.enabled, health?.healthy, health?.model, language, JSON.stringify(props.context ?? {})]);

  // Ctrl+K / trigger opens with a prefilled query: ask it once per key.
  useEffect(() => {
    if (!open) return;
    if (props.initialQuery && props.initialQueryKey !== lastInitialKey.current) {
      lastInitialKey.current = props.initialQueryKey;
      void ask(props.initialQuery);
    }
  }, [open, props.initialQuery, props.initialQueryKey, ask]);

  // Focus trap + Esc + return focus; abort stream on unmount/close.
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    // Opened from Ctrl+K: the cmdk input unmounts in the same commit,
    // leaving focus on <body> — fall back to the search trigger so
    // closing the drawer returns focus somewhere real.
    returnFocusRef.current = prev && prev !== document.body && prev.isConnected
      ? prev
      : document.querySelector<HTMLElement>('.cmdk-trigger');
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(() => {
      wrapRef.current?.querySelector<HTMLElement>('textarea')?.focus();
    });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); onCloseRef.current(); return; }
      if (e.key !== 'Tab') return;
      const items = Array.from(wrapRef.current?.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])') ?? [])
        .filter((el) => el.offsetParent !== null);
      if (!items.length) return;
      const first = items[0]; const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!wrapRef.current?.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    const wrap = wrapRef.current;
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener('keydown', onKey);
      // Return focus only when it would otherwise be lost (still
      // inside the drawer, or on <body>). Insert-as-Draft focuses the
      // remarks field and evidence links move focus to the new page —
      // never steal it back to the trigger in those flows.
      const active = document.activeElement;
      if (!active || active === document.body || wrap?.contains(active)) {
        returnFocusRef.current?.focus?.();
      }
    };
  }, [open]);

  useEffect(() => () => {
    abortRef.current?.abort();
    cancelAnimationFrame(rafRef.current);
  }, []);
  // Keep the streaming answer in view only if the user is already
  // near the bottom (never yank scroll while they read evidence).
  useEffect(() => {
    if (state !== 'streaming') return;
    const body = wrapRef.current?.querySelector<HTMLElement>('.ai-body');
    if (body && body.scrollHeight - body.scrollTop - body.clientHeight < 160) {
      body.scrollTop = body.scrollHeight;
    }
  }, [answer, state]);
  // Rate-limit countdown ticks down to an enabled Retry.
  useEffect(() => {
    if (!retryAfterSec || retryAfterSec <= 0) return;
    const t = setInterval(() => {
      setRetryAfterSec((v) => (v && v > 1 ? v - 1 : null));
    }, 1000);
    return () => clearInterval(t);
  }, [retryAfterSec !== null && retryAfterSec > 0]); // eslint-disable-line react-hooks/exhaustive-deps
  // Closing mid-stream (backdrop, Esc, evidence link, parent) must
  // transition state, not leave a dead 'streaming' drawer on reopen.
  useEffect(() => {
    if (open || stateRef.current !== 'streaming') return;
    generationRef.current += 1;
    abortRef.current?.abort();
    cancelAnimationFrame(rafRef.current); rafRef.current = 0;
    const partial = pendingAnswerRef.current;
    if (partial) {
      setAnswer(partial); setCitations([]); setState('stopped');
    } else {
      setInput((prev) => restoreInputAfterError(prev, questionRef.current));
      setState('idle');
    }
  }, [open]);
  // State changes unmount the clicked control (starter chip, Retry):
  // if focus fell to <body>/outside the modal, rescue it to the
  // composer instead of dropping keyboard users out of the dialog.
  useEffect(() => {
    if (!open) return;
    const active = document.activeElement;
    if (!active || active === document.body
        || !wrapRef.current?.contains(active)) {
      wrapRef.current?.querySelector<HTMLElement>('textarea')?.focus();
    }
  }, [open, state]);

  if (!open) return null;

  const scope = props.scopeLabel
    ?? health?.scopeLabel
    ?? (health?.scopeDocs !== null && health?.scopeDocs !== undefined
      ? `Grounded: role-scoped · ${health.scopeDocs} current docs`
      : 'Grounded: role-scoped current approved docs');

  const copy = async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(answer);
      } else {
        // Non-secure LAN origin: clipboard API unavailable.
        const ta = document.createElement('textarea');
        ta.value = answer; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        const ok = document.execCommand('copy');
        ta.remove();
        if (!ok) throw new Error('copy failed');
      }
      setCopied(true);
      return true;
    } catch { setCopied(false); return false; }
  };

  const submitFeedback = async (
    rating: 'up' | 'down', reason: AiFeedbackReasonCode | null,
  ) => {
    // Repeated clicks / double-taps: one POST per answer, ever.
    if (feedbackBusyRef.current || feedbackSentRef.current) return;
    feedbackPayloadRef.current = { rating, reason };
    if (!interactionRef.current) {
      setFeedbackError(
        'Feedback could not be logged — this answer has no interaction id.');
      return;
    }
    feedbackBusyRef.current = true;
    setFeedbackPending(true); setFeedbackError(null);
    try {
      await sendAiFeedback(interactionRef.current, rating, reason);
      feedbackSentRef.current = true;
      setFeedbackSent(true); // success only after the POST resolves
    } catch {
      setFeedbackError('Feedback could not be sent. Retry?');
    } finally {
      feedbackBusyRef.current = false;
      setFeedbackPending(false);
    }
  };

  const stop = () => {
    generationRef.current += 1;
    abortRef.current?.abort();
    cancelAnimationFrame(rafRef.current); rafRef.current = 0;
    const partial = pendingAnswerRef.current || answer;
    if (partial) {
      // Distinct unverified state: never grounded, no Insert/feedback.
      setAnswer(partial); setCitations([]); setState('stopped');
    } else {
      setInput((prev) => restoreInputAfterError(prev, question));
      setState('idle');
    }
  };

  const unavailable = !!health && (!health.enabled || !health.healthy);
  // Health flip while open: idle becomes the disabled panel, but the
  // component (and typed question / answer) stays mounted. A
  // grounded/streaming answer is never wiped by a health blip.
  const effectiveState: CopilotState = unavailable
    && (state === 'idle' || state === 'disabled') ? 'disabled' : state;

  return (
    <>
      <div className="ai-drawer-backdrop" aria-hidden="true" onClick={onClose} />
      <div ref={wrapRef}>
        <CopilotDrawerView
          state={effectiveState} unavailable={unavailable}
          insertNote={insertNote}
          scopeLabel={scope} model={model ?? health?.model ?? null}
          question={question} answer={answer} citations={citations}
          latencyMs={latencyMs} errorNote={errorNote} input={input}
          inserted={inserted} copied={copied} feedback={feedback}
          feedbackReason={feedbackReason} feedbackSent={feedbackSent}
          feedbackPending={feedbackPending} feedbackError={feedbackError}
          retryAfterSec={retryAfterSec}
          onFeedbackRetry={() => {
            const payload = feedbackPayloadRef.current;
            if (payload) void submitFeedback(payload.rating, payload.reason);
          }}
          onClose={onClose} onInput={setInput}
          onAsk={(q, lang) => void ask(q, lang)}
          onStop={stop}
          onRetry={() => {
            if (state === 'stopped') { void ask(question || input); return; }
            if (state === 'refusal') {
              // "Edit question": restore it into the cleared textarea.
              setInput((prev) => restoreInputAfterError(prev, question));
              setState('idle'); return;
            }
            void ask(question || input);
          }}
          onInsert={() => {
            // Draft-note insert only — never submits/saves the form.
            const ok = props.onInsertDraft
              ? props.onInsertDraft(answer)
              : insertDraftIntoPage(answer);
            if (ok) { setInserted(true); setInsertNote(null); onClose(); }
            else {
              // No explicit data-ai-draft-target field on this page:
              // never guess a textarea — offer Copy instead.
              void copy().then((copiedOk) => setInsertNote(copiedOk
                ? 'No draft-note field on this page — answer copied '
                  + 'instead. Paste it where you need it.'
                : 'No draft-note field on this page — use Copy and '
                  + 'paste the answer where you need it.'));
            }
          }}
          onCopy={() => void copy()}
          onFeedback={(r) => {
            if (feedbackBusyRef.current || feedbackSentRef.current) return;
            setFeedback(r); setFeedbackError(null);
            if (r === 'up') void submitFeedback('up', null);
            // Thumbs-down waits for a reason pill (or explicit skip)
            // so one ticket carries the reason_code, not two tickets.
          }}
          onFeedbackReason={(code) => {
            if (feedbackBusyRef.current || feedbackSentRef.current) return;
            setFeedbackReason(code);
            void submitFeedback('down', code);
          }}
        />
      </div>
    </>
  );
}

/** Sidebar/topbar trigger. Hidden entirely when AI_ENABLED is off or
 * health is unreachable (zero dead buttons). */
export function AiCopilotTrigger({ onOpen, compact = false }: {
  onOpen: () => void; compact?: boolean;
}) {
  const { aiEnabled, health } = useAiHealth();
  if (!aiEnabled) return null;
  return (
    <button type="button" className="ai-trigger" onClick={onOpen}
      aria-haspopup="dialog" aria-label="Open AI Copilot">
      Ask AI
      {!compact && <small>Local{health?.model ? ` · ${health.model}` : ''}</small>}
    </button>
  );
}
