import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, qs } from '../api';
import { useAuth } from '../auth';
import {
  canManageGoldenSamples, goldenStatusLabel, goldenStatusPill,
  groupGoldenHistory, type GoldenSample,
} from '../goldenSamples';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, fmtDay, useToast } from '../ui';
import type { Page, Part } from '../types';

function SampleImage({ sample }: { sample: GoldenSample }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let revoke: string | null = null;
    let live = true;
    apiBlob(`/golden-samples/${sample.id}/content`)
      .then(({ blob }) => { if (live) { revoke = URL.createObjectURL(blob); setUrl(revoke); } })
      .catch(() => { if (live) setUrl(null); });
    return () => { live = false; if (revoke) URL.revokeObjectURL(revoke); };
  }, [sample.id]);
  if (!url) return <div className="muted small">Loading image…</div>;
  return <img src={url} alt={`Golden sample ${sample.view_label} revision ${sample.revision_number}`}
    style={{ width: '100%', maxHeight: 420, objectFit: 'contain', borderRadius: 14, background: '#07182E' }} />;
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
      fd.append('part_revision_id', form.part_revision_id || part!.revisions[0]?.id || '');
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
    mutationFn: (s: GoldenSample) => api<GoldenSample>(`/golden-samples/${s.id}/supersede`, { method: 'POST', body: {} }),
    onSuccess: () => { toast('success', 'Golden sample superseded — no reference is served for that view now'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const removeDraft = useMutation({
    mutationFn: (s: GoldenSample) => api(`/golden-samples/${s.id}`, { method: 'DELETE' }),
    onSuccess: () => { toast('success', 'Draft deleted'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const saveEdit = useMutation({
    mutationFn: () => api<GoldenSample>(`/golden-samples/${editing!.id}`, {
      method: 'PATCH', body: { reference_description: editDesc.trim() || null },
    }),
    onSuccess: () => { toast('success', 'Draft updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  function submitUpload(e: FormEvent) {
    e.preventDefault();
    if (!file) { toast('error', 'Choose the master photo file.'); return; }
    if (!form.view_label.trim()) { toast('error', 'View / angle label is required (use the name Quality uses for this view).'); return; }
    if (!(form.part_revision_id || part?.revisions[0]?.id)) { toast('error', 'This part has no revision to link.'); return; }
    upload.mutate();
  }

  return (
    <>
      <PageHead title="Golden Samples"
        sub="QE-managed master reference photos per part, revision and view — inspectors overlay the approved photo while capturing evidence"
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
        <div className="field" style={{ minWidth: 280 }}>
          <label htmlFor="gs-part">Part</label>
          <select id="gs-part" className="input" value={part?.id ?? ''}
            onChange={(e) => setPartId(e.target.value)}>
            {parts.map((p) => (
              <option key={p.id} value={p.id}>{p.part_number} — {p.name}</option>
            ))}
          </select>
        </div>
        <span className="muted small">{samplesQ.data?.total ?? 0} golden sample revisions</span>
      </div>

      {partsQ.isLoading || samplesQ.isLoading ? <SkeletonRows rows={6} />
        : partsQ.isError ? <ErrorState error={partsQ.error} onRetry={() => partsQ.refetch()} />
        : samplesQ.isError ? <ErrorState error={samplesQ.error} onRetry={() => samplesQ.refetch()} />
        : !part ? (
          <EmptyState icon="box" title="No parts yet"
            hint="Add a part first (Parts page), then upload its master photo here." />
        ) : groups.length === 0 ? (
          <EmptyState icon="camera" title="No golden samples for this part"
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
            <div className="table-wrap"><table>
              <thead><tr>
                <th>GS Rev</th><th>Status</th><th>Effective</th><th>Approved by</th>
                <th>Reference description</th><th style={{ textAlign: 'right' }}>Actions</th>
              </tr></thead>
              <tbody>
                {g.rows.map((s) => (
                  <tr key={s.id} style={s.status === 'SUPERSEDED' ? { opacity: 0.6 } : undefined}>
                    <td className="td-main mono">Rev {s.revision_number}</td>
                    <td><span className={goldenStatusPill(s)}><i className="pill-dot" />{goldenStatusLabel(s)}</span></td>
                    <td>{s.effective_date ? fmtDay(s.effective_date) : '—'}</td>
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
                              if (window.confirm(`Approve golden sample rev ${s.revision_number} (${s.view_label})? It becomes effective immediately and supersedes the previous approved revision of this view.`)) approve.mutate(s);
                            }}>Approve</button>
                          <button type="button" className="btn btn-sm"
                            onClick={() => { setEditing(s); setEditDesc(s.reference_description ?? ''); }}>Edit</button>
                          <button type="button" className="btn btn-sm" disabled={removeDraft.isPending}
                            onClick={() => {
                              if (window.confirm(`Delete draft golden sample rev ${s.revision_number}?`)) removeDraft.mutate(s);
                            }}>Delete draft</button>
                        </>
                      )}
                      {manage && s.status === 'APPROVED' && (
                        <button type="button" className="btn btn-sm" disabled={supersede.isPending}
                          onClick={() => {
                            if (window.confirm(`Supersede golden sample rev ${s.revision_number} without a replacement? Inspectors will get no reference for this view until a new revision is approved.`)) supersede.mutate(s);
                          }}>Supersede</button>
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
                value={form.part_revision_id || part.revisions[0]?.id || ''}
                onChange={(e) => setForm({ ...form, part_revision_id: e.target.value })}>
                {part.revisions.map((r) => (
                  <option key={r.id} value={r.id}>Rev {r.revision_code}{r.is_current ? ' · current' : ''}</option>
                ))}
              </select></div>
            <div className="field"><label htmlFor="gs-view">View / angle label</label>
              <input id="gs-view" className="input" value={form.view_label}
                placeholder="Name Quality uses for this view"
                onChange={(e) => setForm({ ...form, view_label: e.target.value })} /></div>
            <div className="field full"><label htmlFor="gs-file">Master photo (JPEG/PNG/WebP, max 10 MB)</label>
              <input id="gs-file" className="input" type="file" accept="image/jpeg,image/png,image/webp"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
            <div className="field full"><label htmlFor="gs-desc">Reference description (optional)</label>
              <textarea id="gs-desc" className="input" value={form.reference_description}
                placeholder="What this reference shows, in Quality's words"
                onChange={(e) => setForm({ ...form, reference_description: e.target.value })} /></div>
            <div className="field"><label htmlFor="gs-effective">Effective date (optional)</label>
              <input id="gs-effective" className="input" type="date" value={form.effective_date}
                onChange={(e) => setForm({ ...form, effective_date: e.target.value })} /></div>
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
            <div className="field full"><label htmlFor="gs-edit-desc">Reference description</label>
              <textarea id="gs-edit-desc" className="input" value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)} /></div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={saveEdit.isPending}
              onClick={() => saveEdit.mutate()}>
              {saveEdit.isPending ? 'Saving…' : 'Save'}
            </button>
          </div>
        </Modal>
      )}

      {viewing && (
        <Modal wide title={`${viewing.part_number ?? ''} · ${viewing.view_label} · GS rev ${viewing.revision_number}`}
          onClose={() => setViewing(null)}>
          <SampleImage sample={viewing} />
          <p className="muted small" style={{ marginTop: 12 }}>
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
