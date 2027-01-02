import { useEffect, useState, type CSSProperties } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob } from '../api';
import { useAuth } from '../auth';
import { canCreateHold, canManageNcr, canReviewInspections } from '../permissions';
import { createHold, validateCreateHold } from '../containment';
import {
  EmptyState, ErrorState, Icon, Modal, SkeletonRows, StatusPill, VerdictPill,
  errText, fmtDate, inspectionRefLabel, titleCase, useToast,
} from '../ui';
import type { CursorPage, Inspection, InspectionPhoto } from '../types';
import { nextReviewOutcome, shouldAutoNextReview, statusBannerClass, statusExplanation } from '../webUi';
import { allowedReviewActions, ngRemarkMissing, reviewCommentError } from '../validation';
import {
  cleanMachineDisplayName, cleanPartDisplayName, formatCheckpointRow, formatRevisionLabel,
} from '../displayLabels';

// Long unbroken values (barcode payloads, part numbers, remarks, backend
// reason codes) must wrap inside their card instead of widening the page.
const wrapAnywhere: CSSProperties = { overflowWrap: 'anywhere', minWidth: 0 };

function PhotoCard({ photo }: { photo: InspectionPhoto }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    let revoke: string | null = null;
    setUrl(null); setFailed(false);
    apiBlob(`/photos/${photo.id}/content`)
      .then(({ blob }) => {
        // Unmounted (or photo changed) before the blob arrived: revoke
        // immediately instead of leaking the object URL / setting state.
        const objectUrl = URL.createObjectURL(blob);
        if (cancelled) { URL.revokeObjectURL(objectUrl); return; }
        revoke = objectUrl; setUrl(objectUrl);
      })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; if (revoke) URL.revokeObjectURL(revoke); };
  }, [photo.id, attempt]);
  const label = titleCase(photo.photo_type);
  const size = photo.size_bytes < 1024 ? `${photo.size_bytes} B` : `${Math.round(photo.size_bytes / 1024)} KB`;
  return (
    <div className="photo-card">
      {url && !failed
        ? <a href={url} target="_blank" rel="noreferrer" aria-label={`Open full-size ${label} evidence photo`} title="Open full-size photo">
            <img src={url} alt={photo.caption ?? `${label} evidence photo`} loading="lazy" onError={() => setFailed(true)} />
          </a>
        : <div style={{ height: 150, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--faint)' }}>
            {failed ? <span className="small">Photo unavailable{' '}
              <button type="button" className="btn btn-sm" onClick={() => setAttempt((a) => a + 1)}>Retry</button></span>
              : <span className="spinner" />}
          </div>}
      <div className="cap" style={wrapAnywhere}>
        <b>{label}</b>
        <div className="muted">{photo.caption?.trim() || 'No caption'} · {size} · {titleCase(photo.upload_status)}</div>
      </div>
    </div>
  );
}

export default function InspectionDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  // Reviewers arriving from the queue go back to the queue, not the
  // register. Only the exact queue path is honoured from nav state.
  const fromReviews = (location.state as { from?: string } | null)?.from === '/reviews';
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<'checkpoints' | 'barcodes' | 'photos' | 'history'>('checkpoints');
  const [comment, setComment] = useState('');
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [holdOpen, setHoldOpen] = useState(false);
  const [holdForm, setHoldForm] = useState({
    qty_initial: '', qty_unit: 'PCS', current_location: '', reason: '',
  });

  // Auto-next reuses this component for the next record: reset the
  // evidence tab/comment and scroll to the top so the reviewer does
  // not land mid-page on the previous record's History tab.
  useEffect(() => {
    setTab('checkpoints'); setComment(''); setPendingAction(null);
    setHoldOpen(false);
    setHoldForm({ qty_initial: '', qty_unit: 'PCS', current_location: '', reason: '' });
    window.scrollTo({ top: 0 });
  }, [id]);

  const q = useQuery({ queryKey: ['inspection', id], queryFn: () => api<Inspection>(`/inspections/${id}`) });
  const revisions = useQuery({
    queryKey: ['inspection-revisions', id],
    queryFn: () => api<Record<string, unknown>[]>(`/inspections/${id}/revisions`),
    enabled: tab === 'history',
  });

  const review = useMutation({
    mutationFn: (action: string) => api(`/inspections/${id}/reviews`, { method: 'POST', body: { action, comment: comment.trim() || null, expected_version: q.data?.version } }),
    onSuccess: async (_d, action) => {
      toast('success', `Review recorded: ${titleCase(action)}`);
      setComment(''); setPendingAction(null);
      qc.invalidateQueries({ queryKey: ['inspection', id] });
      qc.invalidateQueries({ queryKey: ['review-queue'] });
      qc.invalidateQueries({ queryKey: ['review-queue-count'] });
      qc.invalidateQueries({ queryKey: ['dashboard'] });
      // Auto-open the next pending review so a reviewer can work the
      // queue without going back to the list. Own inspections are
      // skipped (four-eyes). Comment-only actions stay on this record.
      // Scan past the first page: 100 own/just-decided rows must not
      // hide a reviewable record (or falsely show "queue clear") beyond it.
      if (shouldAutoNextReview(action)) {
        try {
          let cursor: string | null = null;
          let nextId: string | null = null;
          let currentStillQueued = false;
          let moreBeyondScan = false;
          for (let page = 0; page < 20; page++) {
            const queue: CursorPage<Inspection> = await api<CursorPage<Inspection>>(
              `/reviews/queue?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
            const outcome = nextReviewOutcome(queue.data, id, user?.id);
            currentStillQueued ||= outcome.currentStillQueued;
            if (outcome.nextId) { nextId = outcome.nextId; break; }
            moreBeyondScan = queue.has_more;
            if (!queue.has_more || !queue.next_cursor) break;
            cursor = queue.next_cursor;
          }
          if (nextId) {
            toast('success', 'Opening next pending review…');
            navigate(`/inspections/${nextId}`, { state: { from: '/reviews' } });
          } else {
            // REJECT_CONFIRM / REQUEST_REVISION / ESCALATE keep this
            // record queued — never claim the queue is clear then.
            toast('success', currentStillQueued
              ? 'No other pending reviews — this record stays in the queue'
              : moreBeyondScan
                ? 'More reviews are waiting in the queue'
                : 'Queue clear — no more pending reviews');
            navigate('/reviews');
          }
        } catch { /* stay on this record if the queue fetch fails */ }
      }
    },
    onError: (e) => { toast('error', errText(e)); setPendingAction(null); },
  });

  const hold = useMutation({
    mutationFn: () => createHold({
      client_event_id: globalThis.crypto?.randomUUID?.()
        ?? `evt-${Date.now()}`,
      inspection_id: id!,
      qty_initial: Number(holdForm.qty_initial),
      qty_unit: holdForm.qty_unit,
      current_location: holdForm.current_location.trim(),
      reason: holdForm.reason.trim(),
    }),
    onSuccess: (created) => {
      toast('success',
        `Quarantine hold ${created.hold_tag_no} created for batch/lot ${created.batch_lot}`);
      setHoldOpen(false);
      qc.invalidateQueries({ queryKey: ['containment'] });
      navigate('/containment');
    },
    onError: (e) => toast('error', errText(e)),
  });

  if (q.isLoading) return <SkeletonRows rows={8} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const r = q.data!;
  const canReview = canReviewInspections(user); // QE/QM; Admin read-only
  const isOwn = user?.id === r.inspector_id;
  // Template order, not payload order: sort_order decides the numbering
  // shown to reviewers (nulls last, stable for equal orders).
  const enabledCps = r.checkpoints
    .filter((c) => c.is_enabled !== false)
    .slice()
    .sort((a, b) => (a.sort_order ?? Number.MAX_SAFE_INTEGER) - (b.sort_order ?? Number.MAX_SAFE_INTEGER));
  const okCount = enabledCps.filter((c) => c.verdict === 'PASS' || c.verdict === 'OK').length;
  const ngCount = enabledCps.filter((c) => c.verdict === 'NG' || c.verdict === 'FAIL').length;
  const reasons = [...new Set((r.status_reasons ?? [])
    .map((x: any) => (typeof x === 'string' ? x : x?.message || x?.code || JSON.stringify(x)))
    .map((x: string) => x.trim())
    .filter(Boolean))];



  function act(action: string) {
    const commentError = reviewCommentError(action, comment);
    if (commentError) { toast('error', commentError); return; }
    setPendingAction(action);
    review.mutate(action);
  }

  return (
    <>
      <div className="page-head">
        <div style={wrapAnywhere}>
          <Link to={fromReviews ? '/reviews' : '/inspections'} className="back-link"><Icon name="arrowLeft" size={14} /> {fromReviews ? 'Review Queue' : 'Inspections'}</Link>
          <h1 className="mono" style={{ marginTop: 6, overflowWrap: 'anywhere' }}>{inspectionRefLabel({ inspection_number: r.inspection_number, machine_code: r.machine?.code, part_number: r.part?.part_number, status: r.status })}</h1>
          <p style={wrapAnywhere}>{r.machine?.code} · {r.part?.part_number} <span className="nowrap">{formatRevisionLabel(r.part?.revision_code)}</span> · by {r.inspector?.full_name}</p>
        </div>
        <div className="page-head-actions"><StatusPill status={r.status} /></div>
      </div>

      <div className={statusBannerClass(r.status)} role="note">
        <span style={{ flex: '0 0 auto', display: 'inline-flex' }}>
          <Icon name={r.status === 'APPROVED' ? 'check' : r.status === 'REJECTED' ? 'x' : 'alert'} size={18} />
        </span>
        <div style={wrapAnywhere}><b>Why this status? — {titleCase(r.status)}</b>
          {reasons.length > 0
            ? reasons.join(' · ')
            : statusExplanation(r.status, { ok: okCount, ng: ngCount, total: enabledCps.length })}
        </div>
      </div>

      {r.status === 'REJECTED' && (
        <div className="banner banner-ng" role="alert" style={{ marginBottom: 20 }}>
          <Icon name="shield" size={18} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <b>Rejected lot must be contained.</b>{' '}
            Place batch/lot <span className="mono">{r.batch_lot ?? '—'}</span> on
            quarantine hold so it cannot reach production or dispatch.
            Approving a new FPA never auto-releases a held lot.
          </div>
          {canCreateHold(user) && (
            <button type="button" className="btn btn-primary"
              onClick={() => setHoldOpen(true)}>
              <Icon name="shield" size={15} /> Create quarantine hold
            </button>)}
          {canManageNcr(user) && (
            <button type="button" className="btn"
              onClick={() => navigate(
                `/ncr?inspection_id=${r.id}&problem=${encodeURIComponent(
                  `Rejected FPA ${r.inspection_number ?? r.id}`)}`)}>
              <Icon name="clipboardList" size={15} /> Raise NCR
            </button>)}
        </div>
      )}

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="meta-grid">
          <div><div className="k">Machine</div><div className="v mono">{r.machine?.code ?? '—'}</div><div className="small muted" style={wrapAnywhere}>{(() => { const d = cleanMachineDisplayName(r.machine?.name, r.machine?.code ?? '—'); return <>{d.name}{d.needsConfirm && <span className="tag" style={{ marginLeft: 8 }}>Name to confirm</span>}</>; })()}</div></div>
          <div><div className="k">Part / Revision</div><div className="v mono">{r.part?.part_number ?? '—'} · <span className="nowrap">{formatRevisionLabel(r.part?.revision_code)}</span></div><div className="small muted" style={wrapAnywhere}>{(() => { const d = cleanPartDisplayName(r.part?.name); return <>{d.name}{d.isUnapproved && <span className="tag" style={{ marginLeft: 8 }}>Unapproved</span>}</>; })()}</div></div>
          <div><div className="k">Inspector</div><div className="v">{r.inspector?.full_name ?? '—'}</div><div className="small muted" style={wrapAnywhere}>@{r.inspector?.username}</div></div>
          <div><div className="k">Batch / Lot</div><div className="v mono">{r.batch_lot ?? '—'}</div></div>
          <div><div className="k">Checkpoints</div><div className="v num"><span style={{ color: 'var(--ok)' }}>{okCount} OK</span> · <span style={{ color: 'var(--ng)' }}>{ngCount} NG</span> <span className="muted">/ {enabledCps.length}</span></div></div>
          <div><div className="k">Submitted</div><div className="v">{fmtDate(r.submitted_at)}</div><div className="small muted">Created {fmtDate(r.created_at)} · Revision {r.revision_number}</div></div>
        </div>
        {r.grade_note && <p className="small muted" style={{ margin: '14px 0 0', overflowWrap: 'anywhere' }}>Grade note: {r.grade_note}</p>}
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
            ? <EmptyState icon="template" title="No checkpoints recorded" hint="Checkpoint results appear once the inspector completes the checklist." />
            : enabledCps.map((c, i) => { const cp = formatCheckpointRow(c.code, c.label); return (
              <div className="mini-row" key={c.id}>
                <span className="feed-dot muted" style={{ width: 34, height: 34, fontWeight: 800, fontSize: 12.5 }}>{i + 1}</span>
                <div style={{ ...wrapAnywhere, flex: 1 }}>
                  <div style={{ fontWeight: 650, overflowWrap: 'anywhere' }}>{cp.title} <span className="tag mono" style={wrapAnywhere}>{c.code}</span>
                    {cp.isUnapproved && <span className="tag">Criteria unapproved</span>}
                    {c.is_required && <span className="tag">Required</span>}
                    {c.photo_required && <span className="tag">Photo</span>}</div>
                  <div className="small muted" style={wrapAnywhere}>
                    {c.result_value?.trim() || (c.numeric_value != null ? String(c.numeric_value) : 'No value')}
                    {c.remark?.trim() ? ` · “${c.remark.trim()}”` : ''}
                    {ngRemarkMissing(c.verdict, c.remark) && <span className="pill pill-ng" style={{ marginLeft: 8 }}>NG remark missing</span>}
                  </div>
                </div>
                <span style={{ marginLeft: 'auto', flex: '0 0 auto' }}><VerdictPill verdict={c.verdict} /></span>
              </div>
            ); }))}

          {tab === 'barcodes' && (r.barcodes.length === 0
            ? <EmptyState icon="barcode" title="No barcodes recorded" hint="Internal, external and bin-card barcodes will appear here with validation status." />
            : r.barcodes.map((b) => (
              <div className="mini-row" key={b.id}>
                <span className="feed-dot info"><Icon name={/BIN/i.test(b.barcode_type) ? 'part' : /EXT/i.test(b.barcode_type) ? 'barcode' : 'qr'} size={17} /></span>
                <div style={{ ...wrapAnywhere, flex: 1 }}>
                  <div style={{ fontWeight: 650, overflowWrap: 'anywhere' }}>{/BIN/i.test(b.barcode_type) ? 'Bin card' : /EXT/i.test(b.barcode_type) ? 'External' : /INT/i.test(b.barcode_type) ? 'Internal' : titleCase(b.barcode_type)} barcode <span className="tag">{titleCase(b.scan_source)}</span></div>
                  <div className="mono small" style={{ overflowWrap: 'anywhere' }}>{b.value}</div>
                  {b.manual_reason && <div className="small muted" style={wrapAnywhere}>Manual entry reason: {b.manual_reason}</div>}
                  {b.scanned_at && <div className="small muted">Scanned {fmtDate(b.scanned_at)}</div>}
                </div>
                <span style={{ marginLeft: 'auto', flex: '0 0 auto' }}>
                  <span className={`pill ${b.validation_status === 'VALID' ? 'pill-ok' : b.validation_status === 'INVALID' ? 'pill-ng' : 'pill-warn'}`}><i className="pill-dot" />{titleCase(b.validation_status)}</span>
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
                  <div style={{ ...wrapAnywhere, flex: 1 }}>
                    <div style={{ fontWeight: 650, overflowWrap: 'anywhere' }}>{titleCase(rv.action)} <span className="muted small">{rv.from_status ? titleCase(rv.from_status) : '—'} <Icon name="arrowRight" size={12} /> {rv.to_status ? titleCase(rv.to_status) : '—'}</span></div>
                    {rv.comment && <div className="small" style={wrapAnywhere}>“{rv.comment}”</div>}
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
                        <span className="mono small" style={wrapAnywhere}>{String(rev.inspection_number ?? 'Draft')}</span>
                        <span style={{ marginLeft: 'auto', flex: '0 0 auto' }}><StatusPill status={String(rev.status ?? '')} /></span>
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
            <div className="card decision-card">
              <div className="card-head"><div><h2 style={{ color: '#121412' }}>Quality Decision</h2><div className="sub" style={{ color: '#4A4F4A' }}>Comment is mandatory for every action, including Close</div></div></div>
              {isOwn && (
                <div className="banner banner-warn" style={{ marginBottom: 14 }}><Icon name="shield" size={17} />
                  <div><b>Four-eyes rule</b>You inspected this part — another reviewer must decide. Decision actions are hidden; you may only comment.</div>
                </div>
              )}
              <div className="field">
                <label htmlFor="review-comment">Review comment</label>
                <textarea id="review-comment" className="input" placeholder="Evidence-based reason for your decision…"
                  maxLength={4000} aria-describedby="review-comment-count"
                  value={comment} onChange={(e) => setComment(e.target.value)} />
                <span id="review-comment-count" className="hint">{comment.length} / 4000</span>
              </div>
              <div className="review-actions decision-actions" style={{ marginTop: 16 }}>
                {allowedReviewActions(r.status, isOwn).map((a) => (
                  <button type="button" key={a.action} className={`btn ${a.cls}${a.action === 'REQUEST_REVISION' ? ' btn-warn' : ''}`} disabled={review.isPending}
                    onClick={() => act(a.action)}>
                    {pendingAction === a.action && review.isPending ? <span className="spinner" /> : <Icon name={a.icon} size={15} />}
                    {a.label}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="card decision-card">
              <div className="card-head"><div><h2 style={{ color: '#121412' }}>Quality Decision</h2><div className="sub" style={{ color: '#4A4F4A' }}>Read-only for your role</div></div></div>
              <p className="muted small" style={{ margin: 0 }}>Review actions are available to Quality Engineers and Managers. You can track the outcome in History.</p>
            </div>
          )}
          <div className="card">
            <div className="card-head"><div><h2>Evidence Summary</h2></div></div>
            <div className="mini-row"><span>Checkpoints OK</span><b className="num" style={{ marginLeft: 'auto', color: 'var(--ok)' }}>{okCount}</b></div>
            <div className="mini-row"><span>Checkpoints NG</span><b className="num" style={{ marginLeft: 'auto', color: 'var(--ng)' }}>{ngCount}</b></div>
            <div className="mini-row"><span>Barcodes</span><b className="num" style={{ marginLeft: 'auto' }}>{r.barcodes.length}{r.barcodes.length <= 3 ? ' / 3' : ''}</b></div>
            <div className="mini-row"><span>Photos</span><b className="num" style={{ marginLeft: 'auto' }}>{r.photos.length}</b></div>
            <div className="mini-row"><span>Review actions</span><b className="num" style={{ marginLeft: 'auto' }}>{r.reviews.length}</b></div>
          </div>
        </div>
      </div>
      {holdOpen && (
        <Modal title="Create quarantine hold" onClose={() => setHoldOpen(false)}>
          <form onSubmit={(e) => {
            e.preventDefault();
            const errors = validateCreateHold({
              client_event_id: 'x', inspection_id: r.id,
              qty_initial: Number(holdForm.qty_initial),
              qty_unit: holdForm.qty_unit,
              current_location: holdForm.current_location,
              reason: holdForm.reason,
            });
            const first = Object.values(errors)[0];
            if (first) { toast('error', first); return; }
            hold.mutate();
          }}>
            <p className="small muted" style={{ marginTop: 0 }}>
              Prefilled from this inspection: {r.machine?.code} ·{' '}
              {r.part?.part_number} · batch/lot{' '}
              <span className="mono">{r.batch_lot ?? '—'}</span>
            </p>
            <div className="field"><label htmlFor="detail-hold-qty">Quantity held</label>
              <input id="detail-hold-qty" className="input" type="number"
                min="0" step="any" value={holdForm.qty_initial}
                onChange={(e) => setHoldForm(
                  { ...holdForm, qty_initial: e.target.value })} /></div>
            <div className="field"><label htmlFor="detail-hold-unit">Unit</label>
              <select id="detail-hold-unit" className="input"
                value={holdForm.qty_unit}
                onChange={(e) => setHoldForm(
                  { ...holdForm, qty_unit: e.target.value })}>
                <option>PCS</option><option>KG</option><option>BIN</option>
              </select></div>
            <div className="field"><label htmlFor="detail-hold-location">
              Quarantine location</label>
              <input id="detail-hold-location" className="input" maxLength={255}
                placeholder="e.g. Red Cage B2"
                value={holdForm.current_location}
                onChange={(e) => setHoldForm(
                  { ...holdForm, current_location: e.target.value })} /></div>
            <div className="field"><label htmlFor="detail-hold-reason">Reason</label>
              <textarea id="detail-hold-reason" className="input" maxLength={2000}
                value={holdForm.reason}
                onChange={(e) => setHoldForm(
                  { ...holdForm, reason: e.target.value })} /></div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={hold.isPending}>Place on hold</button>
              <button type="button" className="btn"
                onClick={() => setHoldOpen(false)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
