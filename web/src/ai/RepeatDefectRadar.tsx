import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Icon, useDebouncedValue, useToast } from '../ui';
import {
  RADAR_DEBOUNCE_MS, RADAR_MIN_CHARS, RADAR_MIN_MATCH_PCT, aiErrorStatus,
  fetchSimilarDefects, insertDraftNoteValue, lessonsDraftText,
  radarQueryReady, useAiHealth,
  type SimilarDefect,
} from './aiApi';
import './ai.css';

/* Repeat-defect radar (V2): while a QE types a problem statement,
 * surface similar CLOSED NCRs as a hint. Debounced 500ms, min 15
 * chars. Hint only — it never blocks, disables or delays raising
 * the NCR, and hides entirely when AI is disabled/unreachable. */

export type RadarState =
  | 'idle' | 'loading' | 'ready' | 'empty' | 'unavailable';

export interface RadarViewProps {
  state: RadarState;
  chars: number;
  results: SimilarDefect[];
  copiedId: string | null;
  onCopyLessons: (d: SimilarDefect) => void;
  /** Same-page host (raise-NCR modal): open detail without navigating
   * away from the draft. Falls back to the /ncr?id= link. */
  onOpenDefect?: (d: SimilarDefect) => void;
}

export function RepeatDefectRadarView(p: RadarViewProps) {
  return (
    <div className="ai-radar" data-ai-radar data-state={p.state}
      role="region" aria-label="Repeat defect radar">
      <h4>✦ Repeat-defect radar
        <span className="ai-draft-badge">HINT ONLY</span>
      </h4>
      <div className="ai-sr-only" aria-live="polite">
        {p.state === 'ready'
          ? `${p.results.length} similar closed NCR${p.results.length === 1 ? '' : 's'} found. Hint only — raising is never blocked.`
          : p.state === 'empty' ? 'No similar closed NCRs found.'
          : p.state === 'loading' ? 'Checking similar closed NCRs.'
          : ''}
      </div>
      {p.state === 'idle' && (
        <p className="ai-radar-note">
          Keep typing the problem statement — similar closed NCRs appear
          here after {RADAR_MIN_CHARS} characters
          {p.chars > 0 ? ` (${p.chars}/${RADAR_MIN_CHARS})` : ''}.
          This is a hint only; it never blocks raising the NCR.
        </p>
      )}
      {p.state === 'loading' && (
        <p className="ai-radar-note" role="status">
          <span className="spinner" aria-hidden="true" /> Checking
          similar closed NCRs…
        </p>
      )}
      {p.state === 'empty' && (
        <p className="ai-radar-note">
          No Data — no strong match (≥{RADAR_MIN_MATCH_PCT}%) among
          similar closed NCRs for this problem yet. Weak matches are
          hidden as noise. Raise the NCR as planned; nothing is blocked.
        </p>
      )}
      {p.state === 'unavailable' && (
        <p className="ai-radar-note" role="status">
          Similar-defect check unavailable right now — you can still
          raise the NCR normally.
        </p>
      )}
      {p.state === 'ready' && p.results.length === 0 && (
        <p className="ai-radar-note">
          No strong match (≥{RADAR_MIN_MATCH_PCT}%) — weak matches
          are hidden as noise.
        </p>
      )}
      {p.state === 'ready' && p.results.length > 0 && (
        <>
          <p className="ai-radar-note">
            This defect may have happened before. Check the verified
            root cause before repeating a fix that already failed.
          </p>
          <ul className="ai-radar-list">
            {p.results.map((d) => (
              <li key={d.id} className="ai-radar-item">
                <div style={{
                  display: 'flex', gap: 8, alignItems: 'center',
                  flexWrap: 'wrap',
                }}>
                  <span className="ai-match-pill">
                    {d.matchPct !== null ? `${d.matchPct}% MATCH` : 'MATCH —'}
                  </span>
                  <b>{d.ncrNumber}</b>
                  {(d.machineCode || d.partNumber) && (
                    <span className="ai-radar-note" style={{ margin: 0 }}>
                      {[d.machineCode, d.partNumber]
                        .filter(Boolean).join(' · ')}
                    </span>
                  )}
                </div>
                {d.problem && <p>{d.problem}</p>}
                {d.snippet && d.snippet !== d.problem && (
                  <p>{d.snippet}</p>
                )}
                {d.rootCause && (
                  <p><b>Root cause then:</b> {d.rootCause}</p>
                )}
                {d.lessons && <p><b>What worked:</b> {d.lessons}</p>}
                <div className="ai-radar-actions">
                  {p.onOpenDefect ? (
                    <button type="button" className="ai-v2-btn"
                      onClick={() => p.onOpenDefect?.(d)}>
                      Open {d.ncrNumber}
                    </button>
                  ) : d.route && (
                    <Link className="ai-v2-btn" to={d.route}>
                      Open {d.ncrNumber}
                    </Link>
                  )}
                  <button type="button" className="ai-v2-btn"
                    onClick={() => p.onCopyLessons(d)}>
                    <Icon name="copy" size={14} />
                    {p.copiedId === d.id
                      ? 'Copied to draft ✓' : 'Copy Lessons to Draft'}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

export default function RepeatDefectRadar({ problemText, machineId,
  partId, windowDays, onCopyLessons, onOpenDefect }: {
  problemText: string;
  machineId?: string | null;
  partId?: string | null;
  windowDays?: number;
  /** Append lessons to the separate editable lessons draft (never
   * into a submitted field, never saves anything). Return false
   * when those lessons are already in the draft (no duplicate).
   * Without it, lessons go to the clipboard. */
  onCopyLessons?: (text: string, defect: SimilarDefect) => boolean | void;
  onOpenDefect?: (defect: SimilarDefect) => void;
}) {
  const toast = useToast();
  const { aiEnabled, loading: healthLoading } = useAiHealth();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const debounced = useDebouncedValue(problemText, RADAR_DEBOUNCE_MS);
  const ready = radarQueryReady(debounced);
  const q = useQuery({
    queryKey: ['ai-similar-defects', debounced.trim(),
      machineId ?? '', partId ?? '', windowDays ?? ''],
    queryFn: () => fetchSimilarDefects({
      problemText: debounced, machineId, partId, windowDays,
    }),
    enabled: aiEnabled && ready,
    retry: false,
    staleTime: 60_000,
  });

  // Zero dead UI: no panel at all while health is unknown or AI off.
  if (healthLoading || !aiEnabled) return null;
  // 503 mid-session = AI paused: hide rather than nag inside a form.
  if (q.isError && aiErrorStatus(q.error) === 503) return null;

  const state: RadarState = !ready ? 'idle'
    : q.isLoading || q.isFetching && !q.data ? 'loading'
    : q.isError ? 'unavailable'
    : (q.data ?? []).length === 0 ? 'empty' : 'ready';

  const copyLessons = async (d: SimilarDefect) => {
    const text = lessonsDraftText(d);
    if (onCopyLessons) {
      const added = onCopyLessons(text, d);
      setCopiedId(d.id);
      if (added === false) {
        toast('success',
          `Lessons from ${d.ncrNumber} are already in the draft — not duplicated.`);
      }
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(d.id);
    } catch {
      toast('error', 'Could not copy lessons — open the NCR and copy manually.');
    }
  };

  return (
    <RepeatDefectRadarView
      state={state}
      chars={problemText.trim().length}
      results={q.data ?? []}
      copiedId={copiedId}
      onCopyLessons={(d) => void copyLessons(d)}
      onOpenDefect={onOpenDefect}
    />
  );
}

/** Append radar lessons to the separate lessons draft, at most once
 * per source NCR: the "Lessons from <NCR> …" marker line dedupes
 * repeat clicks even after the human edits the block, and nothing
 * is truncated. This draft is never submitted — the human copies
 * what is relevant into the problem statement themselves. */
export function appendLessonsToDraft(
  existing: string, lessons: string,
): string {
  const marker = lessons.trim().split('\n')[0]?.trim();
  if (marker && existing.includes(marker)) return existing;
  return insertDraftNoteValue(existing, lessons);
}
