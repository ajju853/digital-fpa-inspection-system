import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../auth';
import { hasRole } from '../permissions';
import { Icon, SkeletonRows, errText, fmtDate, useToast } from '../ui';
import {
  fetchFeedbackQueue, panelStateForError, resolveFeedbackTicket,
  retryDlq,
  type AiPanelState, type FeedbackQueueData, type FeedbackTicket,
} from './aiApi';
import './ai.css';

/* Feedback quality queue (V2, Settings → AI Copilot → Quality):
 * thumbs-down tickets with reason codes for QM review, dead-letter
 * (DLQ) failed-job retry, and indexer worker health. Resolve is
 * QM-only; Admin sees the queue read-only with the reason shown. */

export interface FeedbackQueueViewProps {
  state: AiPanelState | 'loading';
  data: FeedbackQueueData | null;
  /** Fallbacks from admin status when the queue payload omits them. */
  fallbackDlqFailed?: number | null;
  fallbackWorkerHealthy?: boolean | null;
  canResolve: boolean;
  resolvingId: string | null;
  retrying: boolean;
  onResolve: (t: FeedbackTicket) => void;
  onRetryDlq: () => void;
  onRetryLoad: () => void;
}

export function FeedbackQueueView(p: FeedbackQueueViewProps) {
  const tickets = p.data?.tickets ?? [];
  const dlqFailed = p.data?.dlqFailed ?? p.fallbackDlqFailed ?? null;
  const workerHealthy = p.data?.worker.healthy
    ?? p.fallbackWorkerHealthy ?? null;
  const workerLabel = p.data?.worker.label
    ?? (workerHealthy === null ? 'UNKNOWN'
      : workerHealthy ? 'HEALTHY' : 'UNREACHABLE');
  // DLQ retry is ai:admin (QM + Administrator per backend — Admin is
  // NOT locked out), but it must not fire from a queue that failed
  // to load: in error/forbidden/disabled/loading the count may be a
  // stale fallback and the POST would fail the same way.
  const dlqRetryBlocked = p.state !== 'ready' && p.state !== 'empty';
  return (
    <div className="ai-v2" data-ai-feedback-queue data-state={p.state}>
      <div className="card">
        <div className="card-head">
          <div>
            <h2>Feedback quality queue</h2>
            <div className="sub">
              Thumbs-down answers with reason codes — QM reviews and
              resolves; fixing the SOP/index is the real closure.
            </div>
          </div>
          <span className={`ai-health-pill ${workerHealthy ? '' : 'off'}`}
            role="status"
            aria-label={`Indexer worker ${workerLabel}`}>
            {`● WORKER ${workerLabel.toUpperCase()}`}
          </span>
        </div>
        <div className="ai-admin-kpis">
          <div className="ai-admin-kpi">
            <label>Open feedback tickets</label>
            {p.state === 'ready' || p.state === 'empty'
              ? <b>{tickets.filter((t) => t.status !== 'RESOLVED').length}</b>
              : <b className="no-data">No Data</b>}
            <span>{tickets.length} ticket{tickets.length === 1 ? '' : 's'} loaded</span>
          </div>
          <div className="ai-admin-kpi">
            <label>DLQ failed jobs</label>
            {dlqFailed === null
              ? <b className="no-data">No Data</b> : <b>{dlqFailed}</b>}
            <span>
              {p.data?.worker.pending !== null
                && p.data?.worker.pending !== undefined
                ? `${p.data.worker.pending} pending in outbox`
                : 'Dead-letter indexing jobs'}
            </span>
          </div>
          <div className="ai-admin-kpi">
            <label>Worker health</label>
            <b>{workerHealthy === null ? 'No Data'
              : workerHealthy ? 'Healthy' : 'Unreachable'}</b>
            <span>{p.data?.worker.lastSeenAt
              ? `Last heartbeat ${fmtDate(p.data.worker.lastSeenAt)}`
              : 'Indexer / outbox worker'}</span>
          </div>
        </div>
        <div className="ai-v2-actions" style={{ marginTop: 14 }}>
          <button type="button" className="ai-v2-btn"
            disabled={p.retrying || dlqRetryBlocked
              || dlqFailed === null || dlqFailed === 0}
            title={dlqRetryBlocked
              ? 'Retry is unavailable until the feedback queue loads'
              : dlqFailed === null
                ? 'Failed-job count unavailable (No Data)'
                : dlqFailed === 0 ? 'No failed jobs to retry' : undefined}
            onClick={p.onRetryDlq}>
            <Icon name="sync" size={14} />
            {p.retrying ? 'Retrying…' : 'Retry Failed Jobs'}
          </button>
          {dlqFailed === 0 && (
            <span className="ai-v2-note" style={{ alignSelf: 'center' }}>
              No failed jobs — dead-letter queue is clear.
            </span>
          )}
        </div>
      </div>

      {p.state === 'loading' && <SkeletonRows rows={3} />}
      {p.state === 'forbidden' && (
        <div className="ai-v2-state calm" role="alert">
          <h3>No access to the feedback queue</h3>
          <p>Your role does not include AI quality review. The backend
            enforces the same rule.</p>
        </div>
      )}
      {p.state === 'disabled' && (
        <div className="ai-v2-state calm" role="alert">
          <h3>Copilot paused / offline</h3>
          <p>Feedback tickets load when the local AI service is back.
            Core FPA is unaffected.</p>
          <button type="button" className="ai-v2-btn" onClick={p.onRetryLoad}>
            <Icon name="sync" size={14} /> Retry
          </button>
        </div>
      )}
      {p.state === 'error' && (
        <div className="ai-v2-state" role="alert">
          <h3>Feedback queue could not be loaded</h3>
          <p>No tickets are shown rather than stale or invented ones.</p>
          <button type="button" className="ai-v2-btn" onClick={p.onRetryLoad}>
            <Icon name="sync" size={14} /> Retry
          </button>
        </div>
      )}
      {p.state === 'empty' && (
        <div className="ai-v2-state calm">
          <h3>No Data — no feedback tickets</h3>
          <p>Nobody has flagged a Copilot answer yet. Thumbs-down
            reasons (Missing SOP, Outdated Rev, Wrong Language,
            Unhelpful) will land here for QM review.</p>
        </div>
      )}
      {(p.state === 'ready') && (
        <ul className="ai-feedback-list">
          {tickets.map((t) => {
            const resolved = t.status === 'RESOLVED';
            return (
              <li key={t.id} className="ai-feedback-item">
                <div style={{
                  display: 'flex', gap: 8, flexWrap: 'wrap',
                  alignItems: 'center',
                }}>
                  <span className={`ai-status-pill ${resolved ? 'approved' : 'pending'}`}>
                    {resolved ? '✓ RESOLVED' : '● OPEN'}
                  </span>
                  {t.reasonLabel && (
                    <span className="ai-role-pill">{t.reasonLabel}</span>
                  )}
                  {t.rating && (
                    <span className="ai-feedback-meta">
                      {t.rating.toUpperCase() === 'DOWN' ? '👎 Not helpful' : t.rating}
                    </span>
                  )}
                  <span className="ai-feedback-meta">
                    {[t.userLabel,
                      t.createdAt ? fmtDate(t.createdAt) : null]
                      .filter(Boolean).join(' · ')}
                  </span>
                </div>
                {t.question && <p><b>Q:</b> {t.question}</p>}
                {t.answerPreview && <p>{t.answerPreview}</p>}
                {!t.question && !t.answerPreview && (
                  <p className="ai-feedback-meta">
                    Ticket {t.id} — answer detail stays in the audit log.
                  </p>
                )}
                <div className="ai-v2-actions" style={{ marginTop: 10 }}>
                  {t.route && (
                    <Link className="ai-v2-btn" to={t.route}>
                      Open context
                    </Link>
                  )}
                  {!resolved && (
                    <button type="button" className="ai-v2-primary"
                      disabled={!p.canResolve || p.resolvingId === t.id}
                      title={!p.canResolve
                        ? 'Resolve is Quality Manager only'
                        : undefined}
                      onClick={() => p.onResolve(t)}>
                      {p.resolvingId === t.id ? 'Resolving…' : 'Resolve (QM)'}
                    </button>
                  )}
                  {!resolved && !p.canResolve && (
                    <span className="ai-v2-note" style={{ alignSelf: 'center' }}>
                      Resolve is Quality Manager only.
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export default function FeedbackQueue({ fallbackDlqFailed = null,
  fallbackWorkerHealthy = null, focusOnMount = false }: {
  fallbackDlqFailed?: number | null;
  fallbackWorkerHealthy?: boolean | null;
  /** ?view=quality deep link: bring the queue into view. */
  focusOnMount?: boolean;
}) {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const wrapRef = useRef<HTMLDivElement>(null);
  const canResolve = hasRole(user, 'QUALITY_MANAGER');
  const q = useQuery({
    queryKey: ['ai-feedback-queue'],
    queryFn: fetchFeedbackQueue,
    retry: false,
    staleTime: 30_000,
  });
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ai-feedback-queue'] });
    qc.invalidateQueries({ queryKey: ['ai-admin-status'] });
  };
  const resolve = useMutation({
    mutationFn: (t: FeedbackTicket) => resolveFeedbackTicket(t.id),
    onSuccess: () => { toast('success', 'Feedback ticket resolved'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const retry = useMutation({
    mutationFn: retryDlq,
    onSuccess: (r) => {
      toast('success', r.retried !== null
        ? `Retry queued for ${r.retried} failed job${r.retried === 1 ? '' : 's'}`
        : 'Failed-job retry queued');
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  useEffect(() => {
    if (focusOnMount) {
      wrapRef.current?.scrollIntoView({ block: 'start' });
    }
  }, [focusOnMount]);

  const state: FeedbackQueueViewProps['state'] = q.isLoading
    ? 'loading'
    : q.isError ? panelStateForError(q.error)
    : (q.data?.tickets.length ?? 0) === 0 ? 'empty' : 'ready';

  return (
    <div ref={wrapRef} id="ai-feedback-queue">
      <FeedbackQueueView
        state={state}
        data={q.data ?? null}
        fallbackDlqFailed={fallbackDlqFailed}
        fallbackWorkerHealthy={fallbackWorkerHealthy}
        canResolve={canResolve}
        resolvingId={resolve.isPending
          ? (resolve.variables?.id ?? null) : null}
        retrying={retry.isPending}
        onResolve={(t) => resolve.mutate(t)}
        onRetryDlq={() => retry.mutate()}
        onRetryLoad={() => void q.refetch()}
      />
    </div>
  );
}
