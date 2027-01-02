import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob } from '../api';
import { useAuth } from '../auth';
import { canManageGrades } from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, useToast } from '../ui';
import type { Grade } from '../types';
import { referencePhotoError } from '../validation';

/* v2: Grade A green (OK semantic, never lime), B amber-neutral, C red. */
const GRADE_STYLE: Record<string, { grad: string; bg: string; color: string; fg: string }> = {
  A: { grad: '#14532D', bg: 'var(--ok-bg)', color: 'var(--ok)', fg: '#DCFCE7' },
  B: { grad: '#3A2A05', bg: 'var(--warn-bg)', color: 'var(--warn)', fg: '#FEF3C7' },
  C: { grad: '#7F1D1D', bg: 'var(--ng-bg)', color: 'var(--ng)', fg: '#FEE2E2' },
};

export default function Grades() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageGrades(user); // QM only; QE/Admin view
  const [editing, setEditing] = useState<Grade | null>(null);
  const [form, setForm] = useState({ label: '', description: '' });
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploadFor, setUploadFor] = useState<Grade | null>(null);
  const [preview, setPreview] = useState<{title:string;url:string}|null>(null);
  const [thumbs, setThumbs] = useState<Record<string,string>>({});
  const q = useQuery({ queryKey: ['grades'], queryFn: () => api<Grade[]>('/surface-grades') });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['grades'] });
  // Authenticated thumbnails: download_url needs the bearer token, so
  // fetch blobs (plain <img src> would 401); revoke URLs on unmount.
  const thumbsRef = useRef<Record<string,string>>({});
  useEffect(() => { thumbsRef.current = thumbs; }, [thumbs]);
  useEffect(() => () => { Object.values(thumbsRef.current).forEach((u)=>URL.revokeObjectURL(u)); }, []);
  useEffect(() => {
    let live = true;
    for (const g of q.data ?? []) for (const ph of g.reference_photos) {
      if (thumbsRef.current[ph.id]) continue;
      apiBlob(ph.download_url.replace(/^\/api\/v1/, ''))
        .then(({blob})=>{ if(live) setThumbs((t)=>t[ph.id]?t:{...t,[ph.id]:URL.createObjectURL(blob)}); })
        .catch(()=>{ /* keep camera icon */ });
    }
    return () => { live = false; };
  }, [q.data]);

  const save = useMutation({
    mutationFn: () => api(`/surface-grades/${editing!.id}`, { method: 'PATCH', body: { label: form.label.trim(), description: form.description || null } }),
    onSuccess: () => { toast('success', 'Grade updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const upload = useMutation({
    mutationFn: ({ grade, file }: { grade: Grade; file: File }) => {
      const fd = new FormData();
      fd.append('file', file);
      return api(`/surface-grades/${grade.id}/reference-photos`, { method: 'POST', formData: fd });
    },
    onSuccess: (_d, { grade }) => { toast('success', `Reference photo added to Grade ${grade.code}`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const removePhoto = useMutation({
    mutationFn: ({ gradeId, photoId }: { gradeId: string; photoId: string }) =>
      api(`/surface-grades/${gradeId}/reference-photos/${photoId}`, { method: 'DELETE' }),
    onSuccess: () => { toast('success', 'Reference photo removed'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Surface Grades" sub="Grade A / B / C reference standards inspectors compare against — reference only, never an auto-decision" />
      <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="Reference photo file"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file && uploadFor) {
            const err = referencePhotoError(file);
            if (err) toast('error', err);
            else upload.mutate({ grade: uploadFor, file });
          }
          e.target.value = '';
        }} />

      {q.isLoading ? <SkeletonRows rows={3} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : (q.data ?? []).length === 0
          ? <EmptyState icon="grade" title="No grades configured" hint="Surface grades A, B and C are seeded by the backend." />
          : (
            <div className="grid-3">
              {(q.data ?? []).map((g) => {
                const st = GRADE_STYLE[g.code] ?? GRADE_STYLE.B;
                return (
                  <div className="card" key={g.id} style={{ padding: 0, overflow: 'hidden' }}>
                    <div style={{ background: st.grad, color: st.fg, padding: '18px 20px' }}>
                      <div className="grade-hero">{g.code}</div>
                      <div style={{ fontWeight: 750, fontSize: 16, marginTop: 4 }}>{g.label}</div>
                      <div style={{ opacity: 0.88, fontSize: 13 }}>{g.reference_photos.length} reference photo{g.reference_photos.length === 1 ? '' : 's'}</div>
                    </div>
                    <div style={{ padding: '16px 20px 18px' }}>
                      <p className="muted" style={{ marginTop: 0, fontSize: 13.8, minHeight: 42 }}>
                        {g.description ?? 'No criteria described yet — Quality to configure what this grade looks like.'}
                      </p>
                      {g.reference_photos.length === 0
                        ? <div className="empty" style={{ padding: '22px 14px' }}>
                            <div className="empty-icon" style={{ width: 48, height: 48 }}><Icon name="camera" size={22} /></div>
                            <p style={{ margin: 0 }}>No reference photos yet</p>
                          </div>
                        : g.reference_photos.map((p) => (
                          <div className="mini-row" key={p.id}>
                            {thumbs[p.id]
                              ? <button type="button" aria-label={`View Grade ${g.code} reference photo`}
                                  onClick={() => setPreview({ title: `Grade ${g.code} reference photo`, url: thumbs[p.id] })}
                                  style={{ padding: 0, border: 0, background: 'none', cursor: 'pointer', flex: '0 0 auto' }}>
                                  <img alt="" src={thumbs[p.id]} style={{ width: 56, height: 42, objectFit: 'cover', borderRadius: 8, display: 'block' }} />
                                </button>
                              : <span className="feed-dot info" style={{ width: 32, height: 32 }}><Icon name="camera" size={15} /></span>}
                            <span className="small" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0, flex: 1 }}>{p.caption ?? `Grade ${g.code} reference photo`}</span>
                            {manage && (
                              <button type="button" className="btn btn-sm btn-ghost" style={{ marginLeft: 'auto', minWidth: 40, minHeight: 36, justifyContent: 'center' }} aria-label={`Remove Grade ${g.code} reference photo`}
                                disabled={removePhoto.isPending}
                                onClick={() => { if (window.confirm(`Remove this Grade ${g.code} reference photo?`)) removePhoto.mutate({ gradeId: g.id, photoId: p.id }); }}><Icon name="x" size={14} /></button>
                            )}
                          </div>
                        ))}
                      {manage && (
                        <div style={{ display: 'flex', gap: 9, marginTop: 16 }}>
                          {/* Tonal primary action: tinted with the grade's own
                              semantic colour, Edit stays ghost-quiet. */}
                          <button type="button" className="btn" style={{ flex: 1, justifyContent: 'center', minHeight: 44, background: st.bg, color: st.color, borderColor: 'transparent', fontWeight: 750 }} disabled={upload.isPending}
                            onClick={() => { setUploadFor(g); fileRef.current?.click(); }}>
                            <Icon name="camera" size={15} /> {upload.isPending && uploadFor?.id === g.id ? 'Uploading…' : 'Add Photo'}
                          </button>
                          <button type="button" className="btn btn-ghost" style={{ minHeight: 44 }} onClick={() => { setEditing(g); setForm({ label: g.label, description: g.description ?? '' }); }}>Edit</button>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

      {preview && (
        <Modal title={preview.title} wide onClose={() => setPreview(null)}>
          <img alt={preview.title} src={preview.url} style={{ maxWidth: '100%', display: 'block', margin: '0 auto' }} />
        </Modal>
      )}
      {editing && (
        <Modal title={`Edit Grade ${editing.code}`} onClose={() => setEditing(null)}>
          <form onSubmit={(e) => { e.preventDefault(); if (!form.label.trim()) { toast('error', 'Label is required.'); return; } save.mutate(); }}>
            <div className="form-grid">
              <div className="field full"><label htmlFor="grade-label">Label</label>
                <input id="grade-label" className="input" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} /></div>
              <div className="field full"><label htmlFor="grade-desc">Criteria description</label>
                <textarea id="grade-desc" className="input" value={form.description} placeholder="What surface condition qualifies for this grade?"
                  onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save Grade'}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
