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
  state: 'idle' | 'loading' | 'ready' | 'refusal' | 'disabled' | 'rate_limited';
  whys: string[];
  citations: AiCitation[];
  similarCount: number | null;
  errorNote: string | null;
  copied: boolean;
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
      {(p.state === 'disabled' || p.state === 'rate_limited') && (
        <>
          <p className="ai-ncr-note" role="alert">
            {p.state === 'disabled'
              ? 'Copilot paused / offline — the official 5-Why form below works normally.'
              : (p.errorNote ?? 'Request timed out. Retry, or write the 5-Why manually.')}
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

export default function NcrDraftCard({ ncrId, ncrNumber, onCopyToForm }: {
  ncrId: string;
  ncrNumber: string;
  /** Fill local editable form fields only — must NOT save. */
  onCopyToForm: (whys: string[]) => void;
}) {
  const { aiEnabled, loading } = useAiHealth();
  const [state, setState] = useState<NcrDraftViewProps['state']>('idle');
  const [whys, setWhys] = useState<string[]>([]);
  const [citations, setCitations] = useState<AiCitation[]>([]);
  const [similarCount, setSimilarCount] = useState<number | null>(null);
  const [errorNote, setErrorNote] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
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
    try {
      const draft = await draftNcr5Why(ncrId);
      setWhys(draft.whys);
      setCitations(draft.citations);
      setSimilarCount(draft.similarCount);
      setState(draft.refused || draft.whys.length === 0 ? 'refusal' : 'ready');
    } catch (err) {
      const s: CopilotState = stateForError(err);
      setState(s === 'disabled' ? 'disabled' : 'rate_limited');
      if (err instanceof ApiError) setErrorNote(err.message);
    }
  };

  return (
    <div ref={wrapRef}>
    <NcrDraftCardView
      ncrNumber={ncrNumber} state={state} whys={whys} citations={citations}
      similarCount={similarCount} errorNote={errorNote} copied={copied}
      onGenerate={() => void generate()}
      onCopyToForm={() => { onCopyToForm(whys); setCopied(true); }}
      onDiscard={() => {
        setState('idle'); setWhys([]); setCitations([]);
        setSimilarCount(null); setCopied(false);
      }}
    />
    </div>
  );
}
