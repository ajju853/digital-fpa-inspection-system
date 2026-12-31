import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../api';
import { Icon } from '../ui';
import {
  draftNcr5Why, stateForError, useAiHealth,
  type AiCitation, type CopilotState,
} from './aiApi';
import { renderAnswerWithSrcChips } from './CopilotDrawer';
import './ai.css';

/* NCR 8D 5-Why draft card (blueprint p.5, Daylight + Obsidian).
   QE/QM only (parent gates on canManageNcr). The draft is NEVER
   auto-saved, never advances the D-stage, never bypasses the
   effectiveness gate: "Copy to Editable 5-Why Form" only fills the
   local form fields for human edit; Save stays the QE's own action.
   Trigger hides entirely when AI_ENABLED is off (health check). */

export interface NcrDraftViewProps {
  ncrNumber: string;
  state: 'idle' | 'loading' | 'ready' | 'refusal' | 'disabled' | 'rate_limited' | 'error';
  whys: string[];
  citations: AiCitation[];
  similarCount: number | null;
  errorNote: string | null;
  copied: boolean;
  /** Merge outcome note (human rows kept / nothing overwritten). */
  copyNote?: string | null;
  onGenerate: () => void;
  onCopyToForm: () => void;
  onDiscard: () => void;
}

export function NcrDraftCardView(p: NcrDraftViewProps) {
  if (p.state === 'idle') {
    return (
      <div className="ai-ncr-card" data-ai-ncr-draft data-state="idle">
        <h3>✦ AI 5-Why draft
          <span className="ai-draft-badge">DRAFT ONLY</span>
        </h3>
        <p className="ai-ncr-note">
          Draft W1–W5 from similar closed NCRs for {p.ncrNumber}.
          Nothing is saved until you review, edit and save the form yourself.
        </p>
        <div className="ai-ncr-actions" style={{ marginTop: 12 }}>
          <button type="button" className="ai-ncr-copy" onClick={p.onGenerate}>
            ✦ Draft 5-Why
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="ai-ncr-card" data-ai-ncr-draft data-state={p.state}
      role="region" aria-label={`AI 5-Why draft for ${p.ncrNumber}`}>
      <div className="ai-ncr-eyebrow">
        ⚠ AI draft · Not saved · QE review required
        {p.similarCount !== null && ` · ${p.similarCount} similar NCR${p.similarCount === 1 ? '' : 's'}`}
      </div>
      <h3 style={{ marginTop: 6 }}>Draft 5-Why — {p.ncrNumber} · D4 Root Cause</h3>
      <div className="ai-sr-only" aria-live="polite">
        {p.state === 'ready' ? 'AI 5-Why draft ready. Not saved.'
          : p.state === 'loading' ? 'Drafting 5-Why from similar closed NCRs.'
          : p.state === 'refusal' ? 'No evidence for a draft. Nothing was invented.'
          : ''}
      </div>

      {p.state === 'loading' && (
        <p className="ai-ncr-note" role="status">
          <span className="spinner" aria-hidden="true" /> Drafting from similar closed NCRs…
        </p>
      )}
      {p.state === 'ready' && (
        <>
          <ol className="ai-ncr-whys">
            {p.whys.map((w, i) => (
              <li key={i}><b>W{i + 1}</b>
                <span>{renderAnswerWithSrcChips(w, p.citations)}</span>
              </li>
            ))}
          </ol>
          <div className="ai-ncr-actions">
            <button type="button" className="ai-ncr-copy" onClick={p.onCopyToForm}>
              {p.copied ? 'Copied to form — review & save yourself ✓'
                : 'Copy to Editable 5-Why Form'}
            </button>
            <button type="button" className="ai-ncr-discard" onClick={p.onDiscard}>
              Discard
            </button>
          </div>
          {p.copyNote && (
            <p className="ai-ncr-note" role="status">{p.copyNote}</p>
          )}
          <p className="ai-ncr-note">
            AI never auto-fills the official record, never advances the
            D-stage and never bypasses the Effectiveness Check before D8.
          </p>
        </>
      )}
      {p.state === 'refusal' && (
        <>
          <p className="ai-ncr-note" role="alert">
            No Data — no similar closed NCR or approved SOP supports a
            draft, so nothing was invented. Write the 5-Why from machine
            evidence, or escalate to your Quality Manager.
          </p>
          <div className="ai-ncr-actions" style={{ marginTop: 10 }}>
            <button type="button" className="ai-ncr-discard" onClick={p.onDiscard}>Discard</button>
          </div>
        </>
      )}
      {(p.state === 'disabled' || p.state === 'rate_limited'
        || p.state === 'error') && (
        <>
          <p className="ai-ncr-note" role="alert">
            {p.state === 'disabled'
              ? 'Copilot paused / offline — the official 5-Why form below works normally.'
              : p.state === 'rate_limited'
                ? (p.errorNote ?? 'Request timed out or rate limited. Retry, or write the 5-Why manually.')
                : (p.errorNote ?? 'Draft request failed. Retry, or write the 5-Why manually.')}
          </p>
          <div className="ai-ncr-actions" style={{ marginTop: 10 }}>
            <button type="button" className="ai-ncr-discard" onClick={p.onGenerate}>
              <Icon name="sync" size={14} /> Retry
            </button>
            <button type="button" className="ai-ncr-discard" onClick={p.onDiscard}>Discard</button>
          </div>
        </>
      )}
    </div>
  );
}

/** Merge a draft 5-Why into the human's rows positionally, filling
 * ONLY empty rows. A human row is never erased or overwritten;
 * skipped counts draft rows that had nowhere empty to land. */
export function mergeDraftWhys(
  existing: string[], draft: string[],
): { rows: string[]; filled: number; skipped: number } {
  const rows = ['', '', '', '', ''].map((_, i) => existing[i] ?? '');
  let filled = 0; let skipped = 0;
  draft.slice(0, 5).forEach((w, i) => {
    if (!w.trim()) return;
    if (rows[i].trim()) { skipped += 1; return; }
    rows[i] = w; filled += 1;
  });
  return { rows, filled, skipped };
}

export default function NcrDraftCard({ ncrId, ncrNumber, onCopyToForm }: {
  ncrId: string;
  ncrNumber: string;
  /** Fill local editable form fields only — must NOT save, and must
   * not erase human rows. Returns the merge outcome when known. */
  onCopyToForm: (whys: string[]) =>
    { filled: number; skipped: number } | void;
}) {
  const { aiEnabled, loading } = useAiHealth();
  const [state, setState] = useState<NcrDraftViewProps['state']>('idle');
  const [whys, setWhys] = useState<string[]>([]);
  const [citations, setCitations] = useState<AiCitation[]>([]);
  const [similarCount, setSimilarCount] = useState<number | null>(null);
  const [errorNote, setErrorNote] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyNote, setCopyNote] = useState<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  // Generate/Discard unmount the clicked button; if focus fell to
  // <body>, rescue it to the card's first action instead of losing
  // the keyboard user's place. Never steal focus from elsewhere.
  useEffect(() => {
    if (document.activeElement === document.body) {
      wrapRef.current?.querySelector<HTMLElement>('button')?.focus();
    }
  }, [state]);

  // Hide trigger when AI_ENABLED off / health unreachable / still
  // checking — zero dead buttons.
  if (loading || !aiEnabled) return null;

  const generate = async () => {
    setState('loading'); setErrorNote(null); setCopied(false);
    setCopyNote(null);
    try {
      const draft = await draftNcr5Why(ncrId);
      setWhys(draft.whys);
      setCitations(draft.citations);
      setSimilarCount(draft.similarCount);
      setState(draft.refused || draft.whys.length === 0 ? 'refusal' : 'ready');
    } catch (err) {
      const s: CopilotState = stateForError(err);
      // Only 503 is disabled and only 429/timeout is rate_limited;
      // 401/403/5xx/network are a plain error, never throttling.
      setState(s === 'disabled' ? 'disabled'
        : s === 'rate_limited' ? 'rate_limited' : 'error');
      if (err instanceof ApiError) setErrorNote(err.message);
    }
  };

  return (
    <div ref={wrapRef}>
    <NcrDraftCardView
      ncrNumber={ncrNumber} state={state} whys={whys} citations={citations}
      similarCount={similarCount} errorNote={errorNote} copied={copied}
      onGenerate={() => void generate()}
      copyNote={copyNote}
      onCopyToForm={() => {
        const r = onCopyToForm(whys);
        if (r && r.filled === 0) {
          setCopied(false);
          setCopyNote('All 5-Why rows already have your text — '
            + 'nothing was overwritten. Clear a row first to copy '
            + 'the draft into it.');
        } else {
          setCopied(true);
          setCopyNote(r && r.skipped > 0
            ? `Filled ${r.filled} empty row${r.filled === 1 ? '' : 's'}; `
              + `kept your ${r.skipped} existing row${r.skipped === 1 ? '' : 's'} unchanged.`
            : null);
        }
      }}
      onDiscard={() => {
        setState('idle'); setWhys([]); setCitations([]);
        setSimilarCount(null); setCopied(false); setCopyNote(null);
      }}
    />
    </div>
  );
}
