import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import {
  EmptyState, ErrorState, Icon, SkeletonRows, StatusPill, VerdictPill,
  errText, fmtDate, inspectionRefLabel, useToast,
} from '../ui';
import type { CursorPage, Inspection, InspectionPhoto } from '../types';
import { nextPendingReviewId, statusBannerClass, statusExplanation } from '../webUi';
import { allowedReviewActions, ngRemarkMissing, reviewCommentError } from '../validation';

function PhotoCard({ photo }: { photo: InspectionPhoto }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let revoke: string | null = null;
    apiBlob(`/photos/${photo.id}/content`)
      .then(({ blob }) => { revoke = URL.createObjectURL(blob); setUrl(revoke); })
      .catch(() => setFailed(true));
    return () => { if (revoke) URL.revokeObjectURL(revoke); };
  }, [photo.id]);
  return (
    <div className="photo-card">
      {url ? <img src={url} alt={photo.caption ?? `${photo.photo_type} evidence photo`} loading="lazy" />
        : <div style={{ height: 150, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--faint)' }}>
            {failed ? <span className="small">Photo unavailable</span> : <span className="spinner" />}
          </div>}
      <div className="cap">
        <b>{photo.photo_type.replace(/_/g, ' ')}</b>
        <div className="muted">{photo.caption ?? 'No caption'} · {Math.round(photo.size_bytes / 1024)} KB · {photo.upload_status}</div>
      </div>
    </div>
  );
}

export default function InspectionDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<'checkpoints' | 'barcodes' | 'photos' | 'history'>('checkpoints');
  const [comment, setComment] = useState('');
  const [pendingAction, setPendingAction] = useState<string | null>(null);

  const q = useQuery({ queryKey: ['inspection', id], queryFn: () => api<Inspection>(`/inspections/${id}`) });
  const revisions = useQuery({
    queryKey: ['inspection-revisions', id],
    queryFn: () => api<Record<string, unknown>[]>(`/inspections/${id}/revisions`),
    enabled: tab === 'history',
  });

  const review = useMutation({
    mutationFn: (action: string) => api(`/inspections/${id}/reviews`, { method: 'POST', body: { action, comment: comment.trim() || null } }),
    onSuccess: async (_d, action) => {
      toast('success', `Review recorded: ${action.replace(/_/g, ' ')}`);
      setComment(''); setPendingAction(null);
      qc.invalidateQueries({ queryKey: ['inspection', id] });
      qc.invalidateQueries({ queryKey: ['review-queue'] });
      qc.invalidateQueries({ queryKey: ['review-queue-count'] });
      qc.invalidateQueries({ queryKey: ['dashboard'] });
      // Auto-open the next pending review so a reviewer can work the
      // queue without going back to the list. Own inspections are
      // skipped (four-eyes). Comment-only actions stay on this record.
      if (['APPROVE', 'REJECT_CONFIRM', 'CLOSE'].includes(action)) {
        try {
          const queue = await api<CursorPage<Inspection>>('/reviews/queue?limit=100');
          const nextId = nextPendingReviewId(queue.data, id, user?.id);
          if (nextId) {
            toast('success', 'Opening next pending review…');
            navigate(`/inspections/${nextId}`);
          } else {
            toast('success', 'Queue clear — no more pending reviews');
            navigate('/reviews');
          }
        } catch { /* stay on this record if the queue fetch fails */ }
      }
    },
    onError: (e) => { toast('error', errText(e)); setPendingAction(null); },
  });

  if (q.isLoading) return <SkeletonRows rows={8} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const r = q.data!;
  const canReview = can(user, 'inspections:review');
  const isOwn = user?.id === r.inspector_id;
  const enabledCps = r.checkpoints.filter((c) => c.is_enabled !== false);
  const okCount = enabledCps.filter((c) => c.verdict === 'PASS' || c.verdict === 'OK').length;
  const ngCount = enabledCps.filter((c) => c.verdict === 'NG' || c.verdict === 'FAIL').length;
  const reasons = (r.status_reasons ?? []).map((x: any) => (typeof x === 'string' ? x : x?.message || x?.code || JSON.stringify(x)));

  function act(action: string) {
    const commentError = reviewCommentError(action, comment);
    if (commentError) { toast('error', commentError); return; }
    setPendingAction(action);
    review.mutate(action);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <Link to="/inspections" className="small" style={{ fontWeight: 700 }}>← Inspections</Link>
          <h1 className="mono" style={{ marginTop: 6 }}>{inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}</h1>
          <p>{r.machine?.code} · {r.part?.part_number} Rev {r.part?.revision_code} · by {r.inspector?.full_name}</p>
        </div>
        <div className="page-head-actions"><StatusPill status={r.status} /></div>
      </div>

      <div className={statusBannerClass(r.status)} role="note">
        <Icon name={r.status === 'APPROVED' ? 'check' : r.status === 'REJECTED' ? 'x' : 'alert'} size={18} />
        <div><b>Why this status? — {r.status.replace(/_/g, ' ')}</b>
          {reasons.length > 0
            ? reasons.join(' · ')
            : statusExplanation(r.status, { ok: okCount, ng: ngCount, total: enabledCps.length })}
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="meta-grid">
          <div><div className="k">Machine</div><div className="v mono">{r.machine?.code ?? '—'}</div><div className="small muted">{r.machine?.name}</div></div>
          <div><div className="k">Part / Revision</div><div className="v mono">{r.part?.part_number ?? '—'} · Rev {r.part?.revision_code ?? '—'}</div><div className="small muted">{r.part?.name}</div></div>
          <div><div className="k">Inspector</div><div className="v">{r.inspector?.full_name ?? '—'}</div><div className="small muted">@{r.inspector?.username}</div></div>
          <div><div className="k">Batch / Lot</div><div className="v mono">{r.batch_lot ?? '—'}</div></div>
          <div><div className="k">Checkpoints</div><div className="v num"><span style={{ color: 'var(--ok)' }}>{okCount} OK</span> · <span style={{ color: 'var(--ng)' }}>{ngCount} NG</span> <span className="muted">/ {enabledCps.length}</span></div></div>
          <div><div className="k">Submitted</div><div className="v">{fmtDate(r.submitted_at)}</div><div className="small muted">Created {fmtDate(r.created_at)} · Revision {r.revision_number}</div></div>
        </div>
        {r.grade_note && <p className="small muted" style={{ margin: '14px 0 0' }}>Grade note: {r.grade_note}</p>}
      </div>

      <div className="grid-main">
        <div className="card">
          <div className="tabs" role="tablist" aria-label="Inspection evidence" style={{ marginBottom: 18 }}>
            {([['checkpoints', `Checkpoints (${enabledCps.length})`], ['barcodes', `Barcodes (${r.barcodes.length})`],
               ['photos', `Photos (${r.photos.length})`], ['history', 'History']] as const).map(([k, l]) => (
              <button type="button" key={k} role="tab" aria-selected={tab === k} className={`tab ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>{l}</button>
            ))}
          </div>

          {tab === 'checkpoints' && (enabledCps.length === 0
            ? <EmptyState icon="list" title="No checkpoints recorded" hint="Checkpoint results appear once the inspector completes the 20-point checklist." />
            : enabledCps.map((c, i) => (
              <div className="mini-row" key={c.id}>
                <span className="feed-dot muted" style={{ width: 34, height: 34, fontWeight: 800, fontSize: 12.5 }}>{i + 1}</span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 650 }}>{c.label ?? c.code} <span className="tag mono">{c.code}</span>
                    {c.is_required && <span className="tag">Required</span>}
                    {c.photo_required && <span className="tag">Photo</span>}</div>
                  <div className="small muted">
                    {c.result_value ?? (c.numeric_value !== null ? String(c.numeric_value) : 'No value')}
                    {c.remark ? ` · “${c.remark}”` : ''}
                    {ngRemarkMissing(c.verdict, c.remark) && <span className="pill pill-ng" style={{ marginLeft: 8 }}>NG remark missing</span>}
                  </div>
                </div>
                <span style={{ marginLeft: 'auto' }}><VerdictPill verdict={c.verdict} /></span>
              </div>
            )))}

          {tab === 'barcodes' && (r.barcodes.length === 0
            ? <EmptyState icon="qr" title="No barcodes recorded" hint="Internal, external and bin-card barcodes will appear here with validation status." />
            : r.barcodes.map((b) => (
              <div className="mini-row" key={b.id}>
                <span className="feed-dot info"><Icon name="qr" size={17} /></span>
                <div>
                  <div style={{ fontWeight: 650 }}>{b.barcode_type.replace(/_/g, ' ')} <span className="tag">{b.scan_source}</span></div>
                  <div className="mono small">{b.value}</div>
                  {b.manual_reason && <div className="small muted">Manual entry reason: {b.manual_reason}</div>}
                </div>
                <span style={{ marginLeft: 'auto' }}>
                  <span className={`pill ${b.validation_status === 'VALID' ? 'pill-ok' : b.validation_status === 'INVALID' ? 'pill-ng' : 'pill-warn'}`}>{b.validation_status}</span>
                </span>
              </div>
            )))}

          {tab === 'photos' && (r.photos.length === 0
            ? <EmptyState icon="camera" title="No photo evidence" hint="Photos captured during inspection are stored here as audit evidence." />
            : <div className="photo-grid">{r.photos.map((p) => <PhotoCard key={p.id} photo={p} />)}</div>)}

          {tab === 'history' && (
            <>
              {r.reviews.length === 0 && <p className="muted small">No review actions yet.</p>}
              {r.reviews.map((rv) => (
                <div className="feed-item" key={rv.id}>
                  <span className={`feed-dot ${rv.action === 'APPROVE' ? 'ok' : rv.action === 'REJECT_CONFIRM' ? 'ng' : 'info'}`}>
                    <Icon name={rv.action === 'APPROVE' ? 'check' : rv.action === 'REJECT_CONFIRM' ? 'x' : 'eye'} size={16} />
                  </span>
                  <div>
                    <div style={{ fontWeight: 650 }}>{rv.action.replace(/_/g, ' ')} <span className="muted small">{rv.from_status} → {rv.to_status}</span></div>
                    {rv.comment && <div className="small">“{rv.comment}”</div>}
                    <div className="small muted">{fmtDate(rv.created_at)}{rv.reason_code ? ` · ${rv.reason_code}` : ''}</div>
                  </div>
                </div>
              ))}
              {revisions.isLoading ? <SkeletonRows rows={2} />
                : revisions.isError ? <ErrorState error={revisions.error} onRetry={() => revisions.refetch()} />
                : (revisions.data ?? []).length > 0 && (
                  <>
                    <h3 style={{ margin: '18px 0 8px', fontSize: 14.5 }}>Revision chain</h3>
                    {(revisions.data ?? []).map((rev, i) => (
                      <div className="mini-row" key={i}>
                        <span className="tag">#{String(rev.revision_number ?? i + 1)}</span>
                        <span className="mono small">{String(rev.inspection_number ?? 'Draft')}</span>
                        <span style={{ marginLeft: 'auto' }}><StatusPill status={String(rev.status ?? '')} /></span>
                      </div>
                    ))}
                  </>
                )}
            </>
          )}
        </div>

        {/* Sticky: Approve/Reject decision stays in view while the
            checkpoint evidence column scrolls. */}
        <div className="stack sticky-panel">
          {canReview ? (
            <div className="card">
              <div className="card-head"><div><h2>Quality Decision</h2><div className="sub">Comment is mandatory for every action except Close</div></div></div>
              {isOwn && (
                <div className="banner banner-warn" style={{ marginBottom: 14 }}><Icon name="shield" size={17} />
                  <div><b>Four-eyes rule</b>You inspected this part — another reviewer must decide. Decision actions are hidden; you may only comment.</div>
                </div>
              )}
              <div className="field">
                <label htmlFor="review-comment">Review comment</label>
                <textarea id="review-comment" className="input" placeholder="Evidence-based reason for your decision…"
                  value={comment} onChange={(e) => setComment(e.target.value)} />
              </div>
              <div className="review-actions" style={{ marginTop: 16 }}>
                {allowedReviewActions(r.status, isOwn).map((a) => (
                  <button type="button" key={a.action} className={`btn ${a.cls}`} disabled={review.isPending}
                    onClick={() => act(a.action)}>
                    {pendingAction === a.action && review.isPending ? <span className="spinner" /> : <Icon name={a.icon} size={15} />}
                    {a.label}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="card">
              <div className="card-head"><div><h2>Quality Decision</h2><div className="sub">Read-only for your role</div></div></div>
              <p className="muted small" style={{ margin: 0 }}>Review actions are available to Quality Engineers and Managers. You can track the outcome in History.</p>
            </div>
          )}
          <div className="card">
            <div className="card-head"><div><h2>Evidence Summary</h2></div></div>
            <div className="mini-row"><span>Checkpoints OK</span><b className="num" style={{ marginLeft: 'auto', color: 'var(--ok)' }}>{okCount}</b></div>
            <div className="mini-row"><span>Checkpoints NG</span><b className="num" style={{ marginLeft: 'auto', color: 'var(--ng)' }}>{ngCount}</b></div>
            <div className="mini-row"><span>Barcodes</span><b className="num" style={{ marginLeft: 'auto' }}>{r.barcodes.length} / 3</b></div>
            <div className="mini-row"><span>Photos</span><b className="num" style={{ marginLeft: 'auto' }}>{r.photos.length}</b></div>
            <div className="mini-row"><span>Review actions</span><b className="num" style={{ marginLeft: 'auto' }}>{r.reviews.length}</b></div>
          </div>
        </div>
      </div>
    </>
  );
}
