import {
  useCallback, useEffect, useRef, useState, type ReactNode,
} from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../ui';
import {
  AI_FEEDBACK_REASONS, classifyChatResult, insertDraftIntoPage,
  internalRoute, sendAiFeedback, stateForError, streamAiChat, useAiHealth,
  type AiChatRequest, type AiCitation, type AiFeedbackReasonCode,
  type AiHealth, type CopilotState,
} from './aiApi';
import './ai.css';

/* Context-aware AI Copilot drawer (blueprint p.4): 420px non-blocking
   slide-over. Draft-only — Insert as Draft Note populates a remarks
   field for human edit and never auto-saves/submits. All 6 states
   (p.8): idle / streaming / grounded / refusal / disabled 503 /
   429-timeout. Focus trap + Esc + focus return + aria-live. */

export const STARTER_CHIPS: { label: string; query: string }[] = [
  { label: 'Explain current SOP', query: 'Explain the current approved SOP steps for this context.' },
  { label: 'Similar past defects', query: 'Show similar past defects and what was checked.' },
  { label: 'Check Hold SOP', query: 'What does the current Hold / containment SOP say?' },
  { label: 'हिंदी में बताओ', query: 'हिंदी में बताओ — पिछले defect क्या थे और क्या check करना है?' },
  { label: 'मराठीत सांगा', query: 'मराठीत सांगा — मागील defect काय होते आणि काय तपासायचे?' },
];

/** Render answer text with [SRC-n] as chips. Chips for citations with a
 * valid internal route navigate; others are inert labels. */
export function renderAnswerWithSrcChips(
  text: string, citations: AiCitation[],
): ReactNode[] {
  const byId = new Map(citations.map((c) => [c.id.toUpperCase(), c]));
  const parts = text.split(/(\[SRC-\d+\])/gi);
  return parts.map((part, i) => {
    const m = /^\[(SRC-\d+)\]$/i.exec(part);
    if (!m) return <span key={i}>{part}</span>;
    const cite = byId.get(m[1].toUpperCase());
    if (!cite) return null; // invalid/unverified tag: stripped, never shown
    const route = internalRoute(cite.route);
    const label = m[1].toUpperCase();
    return route
      ? <Link key={i} className="ai-src-chip" to={route} aria-label={`${label}: ${cite.title}`}>{label}</Link>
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
  onClose: () => void;
  onInput: (v: string) => void;
  onAsk: (q: string) => void;
  onStop: () => void;
  onRetry: () => void;
  onInsert: () => void;
  onCopy: () => void;
  onFeedback: (r: 'up' | 'down') => void;
  onFeedbackReason?: (code: AiFeedbackReasonCode | null) => void;
}

/** Thumbs-down reason pills: one tap logs the ticket with a
 * reason_code for the QM feedback queue; skip sends without one. */
export function FeedbackReasonPills({ reason, sent, onPick }: {
  reason: AiFeedbackReasonCode | null;
  sent: boolean;
  onPick: (code: AiFeedbackReasonCode | null) => void;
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
            aria-pressed={reason === r.code}
            onClick={() => onPick(r.code)}>{r.label}</button>
        ))}
        <button type="button" className="ai-reason-pill"
          onClick={() => onPick(null)}>Send without reason</button>
      </div>
    </div>
  );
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
    : '';
  return (
    <div className="ai-drawer" data-ai-copilot data-state={p.state}
      role="dialog" aria-modal="true" aria-labelledby="ai-copilot-title"
      aria-describedby="ai-copilot-ribbon">
      <div className="ai-head">
        <span className="ai-head-icon" aria-hidden="true">✦</span>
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
                  onClick={() => p.onAsk(c.query)}>{c.label}</button>
              ))}
            </div>
          </>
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
                  {renderAnswerWithSrcChips(p.answer, p.citations)}
                </div>
              </div>
            )}
          </>
        )}

        {p.state === 'grounded' && (
          <>
            <div className="ai-answer">
              <div className="ai-answer-meta">
                {(p.model ?? 'Gemma 3').toUpperCase()}
                {p.latencyMs !== null && ` · ${(p.latencyMs / 1000).toFixed(1)}s`}
                {` · ${p.citations.length} source${p.citations.length === 1 ? '' : 's'}`}
              </div>
              <div className="ai-answer-text">
                {renderAnswerWithSrcChips(p.answer, p.citations)}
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
                    onClick={() => p.onFeedback('up')}>👍</button>
                  <button type="button" className="ai-thumb" aria-label="Not helpful"
                    aria-pressed={p.feedback === 'down'}
                    onClick={() => p.onFeedback('down')}>👎</button>
                </span>
              </div>
              {p.feedback === 'down' && p.onFeedbackReason && (
                <FeedbackReasonPills
                  reason={p.feedbackReason ?? null}
                  sent={!!p.feedbackSent}
                  onPick={p.onFeedbackReason} />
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
                  onClick={() => p.onAsk(c.query)}>{c.label}</button>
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
                  onClick={() => p.onFeedback('up')}>👍</button>
                <button type="button" className="ai-thumb" aria-label="Not helpful"
                  aria-pressed={p.feedback === 'down'}
                  onClick={() => p.onFeedback('down')}>👎</button>
              </span>
            </div>
            {p.feedback === 'down' && p.onFeedbackReason && (
              <FeedbackReasonPills
                reason={p.feedbackReason ?? null}
                sent={!!p.feedbackSent}
                onPick={p.onFeedbackReason} />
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
            <h3>Request timed out</h3>
            <p>{p.errorNote
              || 'Your typed question is preserved. Retry, or narrow the question to one machine / part.'}</p>
            <button type="button" className="ai-btn" onClick={p.onRetry}>
              <Icon name="sync" size={14} /> Retry prompt
            </button>
          </div>
        )}
      </div>
      <div className="ai-foot">
        <form className="ai-ask" onSubmit={(e) => {
          e.preventDefault();
          if (p.input.trim() && p.state !== 'streaming') p.onAsk(p.input.trim());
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
                if (p.input.trim() && p.state !== 'streaming') p.onAsk(p.input.trim());
              }
            }} />
          {p.state === 'streaming'
            ? <button type="button" className="ai-stop" onClick={p.onStop}>■ Stop</button>
            : <button type="submit" className="ai-send" aria-label="Ask AI"
                disabled={!p.input.trim()}>↑</button>}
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
  const [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState<'up' | 'down' | null>(null);
  const [feedbackReason, setFeedbackReason] =
    useState<AiFeedbackReasonCode | null>(null);
  const [feedbackSent, setFeedbackSent] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const rafRef = useRef<number>(0);
  const pendingAnswerRef = useRef('');
  const interactionRef = useRef<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const lastInitialKey = useRef<number | undefined>(undefined);
  // Shell passes an inline onClose (new identity every render); the
  // focus-trap effect must key on `open` only, or its cleanup would
  // yank focus back to the trigger on every Shell re-render.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const ask = useCallback(async (q: string) => {
    const query = q.trim().slice(0, 2000);
    if (!query) return;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    // Clear the textarea on send (question stays visible as the user
    // bubble); a failed send restores it via restoreInputAfterError.
    setQuestion(query); setInput(''); setAnswer(''); setCitations([]);
    setErrorNote(null); setInserted(false); setCopied(false); setFeedback(null);
    setFeedbackReason(null); setFeedbackSent(false);
    setLatencyMs(null); interactionRef.current = null;
    if (health && !health.enabled) {
      setInput((prev) => restoreInputAfterError(prev, query));
      setState('disabled'); return;
    }
    setState('streaming');
    const started = performance.now();
    try {
      const result = await streamAiChat(
        { query, context: props.context },
        {
          // Buffer tokens in a ref, flush once per animation frame —
          // network cadence must not dictate React render cadence.
          onToken: (_d, full) => {
            if (ctrl.signal.aborted) return;
            pendingAnswerRef.current = full;
            if (!rafRef.current) {
              rafRef.current = requestAnimationFrame(() => {
                rafRef.current = 0;
                setAnswer(pendingAnswerRef.current);
              });
            }
          },
          onCitations: (c) => { if (!ctrl.signal.aborted) setCitations(c); },
          // V2 grounding retraction: swap the streamed draft for the
          // refusal immediately — partial grounded text never lingers.
          onReplaceRefusal: (text) => {
            if (ctrl.signal.aborted) return;
            cancelAnimationFrame(rafRef.current); rafRef.current = 0;
            pendingAnswerRef.current = text;
            setAnswer(text); setCitations([]); setState('refusal');
          },
        },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      cancelAnimationFrame(rafRef.current); rafRef.current = 0;
      setAnswer(result.text); // final flush: never leave last tokens unshown
      setCitations(result.citations);
      setModel(result.model ?? health?.model ?? null);
      setLatencyMs(result.latencyMs ?? Math.round(performance.now() - started));
      interactionRef.current = result.interactionId;
      setState(classifyChatResult(result));
    } catch (err) {
      if (ctrl.signal.aborted) return; // user Stop — keep partial answer
      // Preserve the question in the textarea for edit/retry.
      setInput((prev) => restoreInputAfterError(prev, query));
      const next = stateForError(err);
      setState(next);
      if (next === 'rate_limited' && err instanceof Error) {
        const retryAfter = (err as { details?: { retryAfterSec?: number } })
          .details?.retryAfterSec;
        setErrorNote(retryAfter
          ? `${err.message} Retry in ${retryAfter}s — your question is preserved.`
          : err.message);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health?.enabled, health?.model, JSON.stringify(props.context ?? {})]);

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
  useEffect(() => { if (!open) abortRef.current?.abort(); }, [open]);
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
    } catch { setCopied(false); }
  };

  return (
    <>
      <div className="ai-drawer-backdrop" aria-hidden="true" onClick={onClose} />
      <div ref={wrapRef}>
        <CopilotDrawerView
          state={state} scopeLabel={scope} model={model ?? health?.model ?? null}
          question={question} answer={answer} citations={citations}
          latencyMs={latencyMs} errorNote={errorNote} input={input}
          inserted={inserted} copied={copied} feedback={feedback}
          feedbackReason={feedbackReason} feedbackSent={feedbackSent}
          onClose={onClose} onInput={setInput}
          onAsk={(q) => void ask(q)}
          onStop={() => {
            abortRef.current?.abort();
            cancelAnimationFrame(rafRef.current); rafRef.current = 0;
            const partial = pendingAnswerRef.current || answer;
            if (partial) setAnswer(partial);
            if (partial) {
              setState(classifyChatResult({
                text: partial, citations, refused: false,
                interactionId: null, model, latencyMs,
              }));
            } else {
              // Stopped before any answer: give the question back.
              setInput((prev) => restoreInputAfterError(prev, question));
              setState('idle');
            }
          }}
          onRetry={() => {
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
            if (ok) { setInserted(true); onClose(); }
            else void copy(); // no remarks field: clipboard fallback
          }}
          onCopy={() => void copy()}
          onFeedback={(r) => {
            setFeedback(r);
            if (r === 'up') {
              setFeedbackSent(true);
              void sendAiFeedback(interactionRef.current, r).catch(() => {});
            }
            // Thumbs-down waits for a reason pill (or explicit skip)
            // so one ticket carries the reason_code, not two tickets.
          }}
          onFeedbackReason={(code) => {
            setFeedbackReason(code);
            setFeedbackSent(true);
            void sendAiFeedback(interactionRef.current, 'down', code)
              .catch(() => {});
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
      ✦ Ask AI
      {!compact && <small>Local{health?.model ? ` · ${health.model}` : ''}</small>}
    </button>
  );
}
