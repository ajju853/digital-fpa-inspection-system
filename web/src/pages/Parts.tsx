import { useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, useToast } from '../ui';
import type { Page, Part } from '../types';

export default function Parts() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = can(user, 'parts:manage');
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Part | 'new' | null>(null);
  const [revFor, setRevFor] = useState<Part | null>(null);
  const [form, setForm] = useState({ part_number: '', name: '', description: '', revision_code: 'A' });
  const [rev, setRev] = useState({ revision_code: '', make_current: true, notes: '' });

  const q = useQuery({ queryKey: ['parts'], queryFn: () => api<Page<Part>>(`/parts${qs({ page_size: 200 })}`) });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['parts'] });

  const save = useMutation({
    mutationFn: () => editing === 'new'
      ? api('/parts', { method: 'POST', body: { part_number: form.part_number.trim(), name: form.name.trim(), description: form.description || null, revision_code: form.revision_code.trim() || 'A' } })
      : api(`/parts/${(editing as Part).id}`, { method: 'PATCH', body: { name: form.name.trim(), description: form.description || null } }),
    onSuccess: () => { toast('success', editing === 'new' ? 'Part created with initial revision' : 'Part updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const addRev = useMutation({
    mutationFn: () => api(`/parts/${revFor!.id}/revisions`, { method: 'POST', body: { revision_code: rev.revision_code.trim(), make_current: rev.make_current, notes: rev.notes || null } }),
    onSuccess: () => { toast('success', `Revision ${rev.revision_code} added`); setRevFor(null); setRev({ revision_code: '', make_current: true, notes: '' }); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const toggle = useMutation({
    mutationFn: (p: Part) => api(`/parts/${p.id}`, { method: 'PATCH', body: { is_active: !p.is_active } }),
    onSuccess: (_d, p) => { toast('success', p.is_active ? 'Part deactivated' : 'Part reactivated'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  const rows = useMemo(() => {
    const data = q.data?.data ?? [];
    const needle = search.trim().toLowerCase();
    return needle ? data.filter((p) => `${p.part_number} ${p.name}`.toLowerCase().includes(needle)) : data;
  }, [q.data, search]);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!form.name.trim() || (editing === 'new' && !form.part_number.trim())) { toast('error', 'Part number and name are required.'); return; }
    save.mutate();
  }

  return (
    <>
      <PageHead title="Parts" sub="Part numbers and engineering revisions inspected at First Piece Approval"
        actions={manage ? <button type="button" className="btn btn-primary" onClick={() => { setEditing('new'); setForm({ part_number: '', name: '', description: '', revision_code: 'A' }); }}><Icon name="plus" size={15} /> Add Part</button> : undefined} />
      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 340 }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search part number or name…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search parts" />
        </div>
        <span className="muted small">{q.data?.total ?? 0} parts</span>
      </div>

      {(q.data?.total ?? 0) > (q.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alert" size={18} />
          <div><b>Showing first {q.data?.data.length} of {q.data?.total} parts</b>Search applies to this loaded set only.</div>
        </div>
      )}
      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? <EmptyState icon="box" title="No parts yet" hint={manage ? 'Add the first part number — inspectors pick part + revision when starting an FPA.' : 'Parts are added by Quality Engineers and Managers.'}
              action={manage ? <button type="button" className="btn btn-primary" onClick={() => setEditing('new')}><Icon name="plus" size={15} /> Add Part</button> : undefined} />
          : (
            <div className="table-wrap"><table>
              <thead><tr><th>Part Number</th><th>Name</th><th>Revisions</th><th>Status</th>{manage && <th style={{ textAlign: 'right' }}>Actions</th>}</tr></thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id} style={p.is_active ? undefined : { opacity: 0.55 }}>
                    <td className="td-main mono">{p.part_number}</td>
                    <td><div style={{ fontWeight: 600 }}>{p.name}</div>{p.description && <div className="td-sub">{p.description}</div>}</td>
                    <td>{p.revisions.length === 0 ? <span className="muted">—</span> : p.revisions.map((r) => (
                      <span key={r.id} className="tag" style={r.is_current ? { background: 'var(--ok-bg)', color: 'var(--ok)' } : undefined}>
                        Rev {r.revision_code}{r.is_current ? ' · current' : ''}
                      </span>))}</td>
                    <td><span className={`pill ${p.is_active ? 'pill-ok' : 'pill-muted'}`}><><i className="pill-dot" />{p.is_active ? 'Active' : 'Inactive'}</></span></td>
                    {manage && <td><div className="row-actions">
                      {manage && <button type="button" className="btn btn-sm" onClick={() => setRevFor(p)}><Icon name="plus" size={13} /> Revision</button>}
                      {manage && <button type="button" className="btn btn-sm" onClick={() => { setEditing(p); setForm({ part_number: p.part_number, name: p.name, description: p.description ?? '', revision_code: 'A' }); }}>Edit</button>}
                      {manage && <button type="button" className="btn btn-sm" disabled={toggle.isPending}
                        onClick={() => { if (!p.is_active || window.confirm(`Deactivate part ${p.part_number}?`)) toggle.mutate(p); }}>{p.is_active ? 'Deactivate' : 'Activate'}</button>}
                    </div></td>}
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

      {editing && (
        <Modal title={editing === 'new' ? 'Add Part' : `Edit ${editing.part_number}`} onClose={() => setEditing(null)}>
          <form onSubmit={submit}><div className="form-grid">
            <div className="field"><label htmlFor="part-number">Part number</label>
              <input id="part-number" className="input mono" value={form.part_number} disabled={editing !== 'new'} placeholder="e.g. PN-1024"
                onChange={(e) => setForm({ ...form, part_number: e.target.value })} /></div>
            {editing === 'new' && (
              <div className="field"><label htmlFor="part-revision">Initial revision</label>
                <input id="part-revision" className="input mono" value={form.revision_code} onChange={(e) => setForm({ ...form, revision_code: e.target.value })} /></div>
            )}
            <div className="field full"><label htmlFor="part-name">Part name</label>
              <input id="part-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
            <div className="field full"><label htmlFor="part-desc">Description (optional)</label>
              <input id="part-desc" className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save Part'}</button>
          </div></form>
        </Modal>
      )}

      {revFor && (
        <Modal title={`New Revision — ${revFor.part_number}`} onClose={() => setRevFor(null)}>
          <form onSubmit={(e) => { e.preventDefault(); if (!rev.revision_code.trim()) { toast('error', 'Revision code is required.'); return; } addRev.mutate(); }}>
            <div className="form-grid">
              <div className="field"><label htmlFor="rev-code">Revision code</label>
                <input id="rev-code" className="input mono" value={rev.revision_code} placeholder="e.g. B" onChange={(e) => setRev({ ...rev, revision_code: e.target.value })} /></div>
              <div className="field"><label>Make current</label>
                <span className="switch"><input type="checkbox" checked={rev.make_current} onChange={(e) => setRev({ ...rev, make_current: e.target.checked })} aria-label="Make current revision" /><i /></span></div>
              <div className="field full"><label htmlFor="rev-notes">Change notes (optional)</label>
                <input id="rev-notes" className="input" value={rev.notes} onChange={(e) => setRev({ ...rev, notes: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setRevFor(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={addRev.isPending}>{addRev.isPending ? 'Adding…' : 'Add Revision'}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
