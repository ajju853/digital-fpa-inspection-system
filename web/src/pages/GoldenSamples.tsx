import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, qs } from '../api';
import { useAuth } from '../auth';
import {
  approveBlockReason, canManageGoldenSamples, goldenStatusLabel, goldenStatusPill,
  groupGoldenHistory, resolveRevisionId, utcToday, validateGoldenFile,
  type GoldenSample,
} from '../goldenSamples';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, fmtDay, useToast } from '../ui';
import type { Page, Part } from '../types';
import { cleanPartDisplayName, formatRevisionLabel } from '../displayLabels';

function SampleImage({ sample }: { sample: GoldenSample }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let revoke: string | null = null;
    let live = true;
    setUrl(null); setFailed(false);
    apiBlob(`/golden-samples/${sample.id}/content`)
      .then(({ blob }) => { if (live) { revoke = URL.createObjectURL(blob); setUrl(revoke); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; if (revoke) URL.revokeObjectURL(revoke); };
  }, [sample.id, attempt]);
  if (failed) return (
    <div className="muted small">Could not load this master photo.{' '}
      <button type="button" className="btn btn-sm" onClick={() => setAttempt((a) => a + 1)}>Retry</button>
    </div>);
  if (!url) return <div className="muted small">Loading image…</div>;
  return <img src={url} alt={`Golden sample ${sample.view_label} revision ${sample.revision_number}`}
    style={{ width: '100%', maxHeight: 420, objectFit: 'contain', borderRadius: 14, background: '#121412' }} />;
}

export default function GoldenSamples() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageGoldenSamples(user);
  const [partId, setPartId] = useState('');
  const [uploadOpen, setUploadOpen] = useState(false);
  const [viewing, setViewing] = useState<GoldenSample | null>(null);
  const [editing, setEditing] = useState<GoldenSample | null>(null);
  const [form, setForm] = useState({ part_revision_id: '', view_label: '', reference_description: '', effective_date: '' });
  const [file, setFile] = useState<File | null>(null);
  const [editDesc, setEditDesc] = useState('');
  const [editView, setEditView] = useState('');
  const [editEffective, setEditEffective] = useState('');
  const [superseding, setSuperseding] = useState<GoldenSample | null>(null);
  const [supersedeReason, setSupersedeReason] = useState('');

  const partsQ = useQuery({
    queryKey: ['parts'],
    queryFn: () => api<Page<Part>>(`/parts${qs({ page_size: 200 })}`),
  });
  const parts = useMemo(() => partsQ.data?.data ?? [], [partsQ.data]);
  const part = parts.find((p) => p.id === partId) ?? parts[0] ?? null;

  const samplesQ = useQuery({
    queryKey: ['golden-samples', part?.id],
    queryFn: () => api<{ data: GoldenSample[]; total: number }>(`/parts/${part!.id}/golden-samples`),
    enabled: !!part,
  });
  const groups = useMemo(() => groupGoldenHistory(samplesQ.data?.data ?? []), [samplesQ.data]);
  const invalidate = () => qc.invalidateQueries({ queryKey: ['golden-samples', part?.id] });

  const upload = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      fd.append('file', file!);
      fd.append('part_revision_id', resolveRevisionId(part!.revisions, form.part_revision_id));
      fd.append('view_label', form.view_label.trim());
      if (form.reference_description.trim()) fd.append('reference_description', form.reference_description.trim());
      if (form.effective_date) fd.append('effective_date', form.effective_date);
      return api<GoldenSample>(`/parts/${part!.id}/golden-samples`, { method: 'POST', formData: fd });
    },
    onSuccess: (s) => {
      toast('success', `Draft golden sample rev ${s.revision_number} uploaded — approve it to make it effective`);
      setUploadOpen(false); setFile(null);
      setForm({ part_revision_id: '', view_label: '', reference_description: '', effective_date: '' });
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const approve = useMutation({
    mutationFn: (s: GoldenSample) => api<GoldenSample>(`/golden-samples/${s.id}/approve`, { method: 'POST', body: {} }),
    onSuccess: (s) => { toast('success', `Golden sample rev ${s.revision_number} approved and effective; previous revision superseded`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const supersede = useMutation({
    mutationFn: (s: GoldenSample) => api<GoldenSample>(`/golden-samples/${s.id}/supersede`,
      { method: 'POST', body: { reason: supersedeReason.trim() || null } }),
    onSuccess: () => { toast('success', 'Golden sample superseded — no reference is served for that view now'); setSuperseding(null); setSupersedeReason(''); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const removeDraft = useMutation({
    mutationFn: (s: GoldenSample) => api(`/golden-samples/${s.id}`, { method: 'DELETE' }),
    onSuccess: () => { toast('success', 'Draft deleted'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const saveEdit = useMutation({
    mutationFn: () => api<GoldenSample>(`/golden-samples/${editing!.id}`, {
      method: 'PATCH',
      body: {
        reference_description: editDesc.trim() || null,
        view_label: editView.trim(),
        effective_date: editEffective || null,
      },
    }),
    onSuccess: () => { toast('success', 'Draft updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  function submitUpload(e: FormEvent) {
    e.preventDefault();
    if (!file) { toast('error', 'Choose the master photo file.'); return; }
    const fileProblem = validateGoldenFile(file);
    if (fileProblem) { toast('error', fileProblem); return; }
    if (!form.view_label.trim()) { toast('error', 'View / angle label is required (use the name Quality uses for this view).'); return; }
    if (form.effective_date && form.effective_date > utcToday()) {
      toast('error', 'Effective date cannot be in the future — approval supersedes the previous revision immediately, so approve on the effective date.');
      return;
    }
    if (!part || !resolveRevisionId(part.revisions, form.part_revision_id)) { toast('error', 'This part has no revision to link.'); return; }
    upload.mutate();
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Golden Samples"
        sub="QM-managed master reference photos per part, revision and view — inspectors overlay the approved photo while capturing evidence"
        actions={manage && part ? (
          <button type="button" className="btn btn-primary" onClick={() => setUploadOpen(true)}>
            <Icon name="plus" size={15} /> Upload Master Photo
          </button>) : undefined} />

      <div className="banner banner-info"><Icon name="eye" size={18} />
        <div><b>Visual aid only</b>
          The golden sample helps the inspector align the part by eye. It does not detect
          defects, measure dimensions, or decide pass/fail. Only an approved, effective
          revision is served to inspectors; approving a new revision supersedes the previous one.</div>
      </div>

      <div className="toolbar">
        <div className="field" style={{ minWidth: 'min(280px, 100%)', flex: '1 1 280px' }}>
          <label htmlFor="gs-part">Part</label>
          <select id="gs-part" className="input" value={part?.id ?? ''}
            disabled={partsQ.isLoading || parts.length === 0}
            onChange={(e) => {
              setPartId(e.target.value);
              setForm((f) => ({ ...f, part_revision_id: '' }));
            }}>
            {parts.length === 0 && <option value="">{partsQ.isLoading ? 'Loading parts…' : 'No parts'}</option>}
            {parts.map((p) => (
              <option key={p.id} value={p.id}>{p.part_number} — {cleanPartDisplayName(p.name, p.part_number).name}</option>
            ))}
          </select>
        </div>
        <span className="muted small">{samplesQ.data?.total ?? 0} golden sample revisions
          {(partsQ.data?.total ?? 0) > parts.length
            ? ` · showing first ${parts.length} of ${partsQ.data?.total} parts` : ''}</span>
      </div>

      {partsQ.isLoading || samplesQ.isLoading ? <SkeletonRows rows={6} />
        : partsQ.isError ? <ErrorState error={partsQ.error} onRetry={() => partsQ.refetch()} />
        : samplesQ.isError ? <ErrorState error={samplesQ.error} onRetry={() => samplesQ.refetch()} />
        : !part ? (
          <EmptyState icon="part" title="No parts yet"
            hint="Add a part first (Parts page), then upload its master photo here." />
        ) : groups.length === 0 ? (
          <EmptyState icon="goldenSample" title="No golden samples for this part"
            hint={manage
              ? 'Upload the approved master photo for a part revision and view, then approve it so inspectors can overlay it.'
              : 'Quality has not approved a master photo for this part yet.'}
            action={manage ? (
              <button type="button" className="btn btn-primary" onClick={() => setUploadOpen(true)}>
                <Icon name="plus" size={15} /> Upload Master Photo
              </button>) : undefined} />
        ) : groups.map((g) => (
          <div key={g.key} style={{ marginBottom: 22 }}>
            <h3 style={{ margin: '0 0 10px' }}>{g.label}</h3>
            <div className="table-wrap"><table style={{ minWidth: 940 }}>
              <thead><tr>
                <th>GS Rev</th><th>Status</th><th>Effective</th><th>Approved by</th>
                <th>Reference description</th><th style={{ textAlign: 'right' }}>Actions</th>
              </tr></thead>
              <tbody>
                {g.rows.map((s) => (
                  <tr key={s.id} style={s.status === 'SUPERSEDED' ? { opacity: 0.6 } : undefined}>
                    <td className="td-main mono">Rev {s.revision_number}</td>
                    <td><span className={goldenStatusPill(s)}><i className="pill-dot" />{goldenStatusLabel(s)}</span></td>
                    <td>{s.effective_date ? fmtDay(s.effective_date) : '—'}
                      {s.status === 'DRAFT' && s.effective_date && s.effective_date > utcToday()
                        ? <div className="td-sub">Approve on/after this date</div> : null}</td>
                    <td>{s.approved_by_name
                      ? <>{s.approved_by_name}<div className="td-sub">{s.approved_at ? fmtDay(s.approved_at) : ''}</div></>
                      : <span className="muted">Not approved</span>}
                      {s.superseded_at && <div className="td-sub">Superseded {fmtDay(s.superseded_at)}{s.supersede_reason ? ` — ${s.supersede_reason}` : ''}</div>}
                    </td>
                    <td>{s.reference_description || <span className="muted">—</span>}</td>
                    <td><div className="row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => setViewing(s)}>
                        <Icon name="eye" size={13} /> View
                      </button>
                      {manage && s.status === 'DRAFT' && (
                        <>
                          <button type="button" className="btn btn-sm" disabled={approve.isPending}
                            onClick={() => {
                              const blocked = approveBlockReason(s, undefined, user?.id);
                              if (blocked) { toast('error', blocked); return; }
                              if (window.confirm(`Approve golden sample rev ${s.revision_number} (${s.view_label})? It becomes effective immediately and supersedes the previous approved revision of this view.`)) approve.mutate(s);
                            }}>Approve</button>
                          <button type="button" className="btn btn-sm"
                            onClick={() => {
                              setEditing(s); setEditDesc(s.reference_description ?? '');
                              setEditView(s.view_label); setEditEffective(s.effective_date ?? '');
                            }}>Edit</button>
                          <button type="button" className="btn btn-sm" disabled={removeDraft.isPending}
                            onClick={() => {
                              if (window.confirm(`Delete draft golden sample rev ${s.revision_number}?`)) removeDraft.mutate(s);
                            }}>Delete draft</button>
                        </>
                      )}
                      {manage && s.status === 'APPROVED' && (
                        <button type="button" className="btn btn-sm" disabled={supersede.isPending}
                          onClick={() => { setSuperseding(s); setSupersedeReason(''); }}>Supersede</button>
                      )}
                    </div></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </div>
        ))}

      {uploadOpen && part && (
        <Modal title={`Upload Master Photo — ${part.part_number}`} onClose={() => setUploadOpen(false)}>
          <form onSubmit={submitUpload}><div className="form-grid">
            <div className="field"><label htmlFor="gs-revision">Part revision</label>
              <select id="gs-revision" className="input"
                value={resolveRevisionId(part.revisions, form.part_revision_id)}
                onChange={(e) => setForm({ ...form, part_revision_id: e.target.value })}>
                {part.revisions.map((r) => (
                  <option key={r.id} value={r.id}>{formatRevisionLabel(r.revision_code)}{r.is_current ? ' · current' : ''}</option>
                ))}
              </select></div>
            <div className="field"><label htmlFor="gs-view">View / angle label</label>
              <input id="gs-view" className="input" maxLength={128} value={form.view_label}
                placeholder="Name Quality uses for this view"
                onChange={(e) => setForm({ ...form, view_label: e.target.value })} /></div>
            <div className="field full"><label htmlFor="gs-file">Master photo (JPEG/PNG/WebP, max 10 MB)</label>
              <input id="gs-file" className="input" type="file" accept="image/jpeg,image/png,image/webp"
                onChange={(e) => {
                  const picked = e.target.files?.[0] ?? null;
                  const problem = picked ? validateGoldenFile(picked) : null;
                  if (problem) { toast('error', problem); e.target.value = ''; setFile(null); return; }
                  setFile(picked);
                }} />
              {file && <div className="td-sub">{file.name} · {(file.size / 1024).toFixed(0)} KB</div>}</div>
            <div className="field full"><label htmlFor="gs-desc">Reference description (optional)</label>
              <textarea id="gs-desc" className="input" maxLength={2000} value={form.reference_description}
                placeholder="What this reference shows, in Quality's words"
                onChange={(e) => setForm({ ...form, reference_description: e.target.value })} /></div>
            <div className="field"><label htmlFor="gs-effective">Effective date (optional)</label>
              <input id="gs-effective" className="input" type="date" lang="en-GB" max={utcToday()} value={form.effective_date}
                onChange={(e) => setForm({ ...form, effective_date: e.target.value })} /><span className="hint">DD/MM/YYYY</span></div>
          </div>
          <p className="muted small">Uploads start as DRAFT. Approve the draft to make it the
            effective reference; approval supersedes the previous approved revision of the same view.</p>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setUploadOpen(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={upload.isPending}>
              {upload.isPending ? 'Uploading…' : 'Upload Draft'}
            </button>
          </div></form>
        </Modal>
      )}

      {editing && (
        <Modal title={`Edit Draft — ${editing.view_label} rev ${editing.revision_number}`}
          onClose={() => setEditing(null)}>
          <div className="form-grid">
            <div className="field"><label htmlFor="gs-edit-view">View / angle label</label>
              <input id="gs-edit-view" className="input" maxLength={128} value={editView}
                onChange={(e) => setEditView(e.target.value)} /></div>
            <div className="field"><label htmlFor="gs-edit-effective">Effective date (optional)</label>
              <input id="gs-edit-effective" className="input" type="date" lang="en-GB"
                max={utcToday()} value={editEffective}
                onChange={(e) => setEditEffective(e.target.value)} /><span className="hint">DD/MM/YYYY</span></div>
            <div className="field full"><label htmlFor="gs-edit-desc">Reference description</label>
              <textarea id="gs-edit-desc" className="input" maxLength={2000} value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)} /></div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={saveEdit.isPending}
              onClick={() => {
                if (!editView.trim()) { toast('error', 'View / angle label is required.'); return; }
                if (editEffective && editEffective > utcToday()) {
                  toast('error', 'Effective date cannot be in the future — approve on the effective date.');
                  return;
                }
                saveEdit.mutate();
              }}>
              {saveEdit.isPending ? 'Saving…' : 'Save'}
            </button>
          </div>
        </Modal>
      )}

      {superseding && (
        <Modal title={`Supersede rev ${superseding.revision_number} — ${superseding.view_label}`}
          onClose={() => setSuperseding(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>
            Retire this approved reference without a replacement? Inspectors will get
            no reference for this view until a new revision is approved.</p>
          <div className="form-grid">
            <div className="field full"><label htmlFor="gs-supersede-reason">Reason (optional, kept in history)</label>
              <textarea id="gs-supersede-reason" className="input" maxLength={2000}
                value={supersedeReason} placeholder="Why Quality is retiring this reference"
                onChange={(e) => setSupersedeReason(e.target.value)} /></div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setSuperseding(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={supersede.isPending}
              onClick={() => supersede.mutate(superseding)}>
              {supersede.isPending ? 'Superseding…' : 'Supersede'}
            </button>
          </div>
        </Modal>
      )}

      {viewing && (
        <Modal wide title={`${viewing.part_number ?? ''} · ${viewing.view_label} · GS rev ${viewing.revision_number}`}
          onClose={() => setViewing(null)}>
          <SampleImage sample={viewing} />
          <p className="muted small" style={{ marginTop: 12, whiteSpace: 'pre-wrap' }}>
            {goldenStatusLabel(viewing)}
            {viewing.approved_by_name ? ` · approved by ${viewing.approved_by_name}` : ''}
            {viewing.effective_date ? ` · effective ${fmtDay(viewing.effective_date)}` : ''}
            {viewing.reference_description ? `\n${viewing.reference_description}` : ''}
          </p>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setViewing(null)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}
