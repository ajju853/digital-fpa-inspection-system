import { useEffect, useMemo, useState, type FormEvent, type MouseEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { canManageParts } from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, useToast } from '../ui';
import type { Page, Part } from '../types';
import { menuTop } from '../webUi';
import { cleanPartDisplayName, formatRevisionLabel } from '../displayLabels';

export default function Parts() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageParts(user); // Admin only; QE/QM view
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Part | 'new' | null>(null);
  const [revFor, setRevFor] = useState<Part | null>(null);
  const [form, setForm] = useState({ part_number: '', name: '', description: '', revision_code: 'A' });
  const [rev, setRev] = useState({ revision_code: '', make_current: true, notes: '' });
  // ⋯ overflow menu (Edit / Activate / Deactivate), fixed-positioned like
  // Machines so .table-wrap overflow never clips it; + Revision stays visible.
  const [menu, setMenu] = useState<{ part: Part; top: number; right: number } | null>(null);
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    const onDown = (e: globalThis.MouseEvent) => {
      if (!(e.target as HTMLElement).closest('.menu,.menu-wrap')) close();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
    };
  }, [menu]);
  function toggleMenu(e: MouseEvent<HTMLButtonElement>, part: Part) {
    if (menu?.part.id === part.id) { setMenu(null); return; }
    const r = e.currentTarget.getBoundingClientRect();
    setMenu({ part, top: menuTop(r.top, r.bottom, 96, window.innerHeight),
      right: Math.min(Math.max(8, window.innerWidth - r.right), Math.max(8, window.innerWidth - 206)) });
  }
  const openNew = () => { setForm({ part_number: '', name: '', description: '', revision_code: 'A' }); setEditing('new'); };
  const openEdit = (part: Part) => { setForm({ part_number: part.part_number, name: part.name, description: part.description ?? '', revision_code: 'A' }); setEditing(part); };
  const openRev = (part: Part) => { setRev({ revision_code: '', make_current: true, notes: '' }); setRevFor(part); };

  const q = useQuery({ queryKey: ['parts'], queryFn: () => api<Page<Part>>(`/parts${qs({ page_size: 200 })}`) });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['parts'] });

  const save = useMutation({
    mutationFn: () => editing === 'new'
      ? api('/parts', { method: 'POST', body: { part_number: form.part_number.trim(), name: form.name.trim(), description: form.description.trim() || null, revision_code: form.revision_code.trim() || 'A' } })
      : api(`/parts/${(editing as Part).id}`, { method: 'PATCH', body: { name: form.name.trim(), description: form.description.trim() || null } }),
    onSuccess: () => { toast('success', editing === 'new' ? 'Part created with initial revision' : 'Part updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const addRev = useMutation({
    mutationFn: () => api(`/parts/${revFor!.id}/revisions`, { method: 'POST', body: { revision_code: rev.revision_code.trim(), make_current: rev.make_current, notes: rev.notes.trim() || null } }),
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
    return needle ? data.filter((p) => `${p.part_number} ${p.name} ${p.description ?? ''} ${p.revisions.map((r) => r.revision_code).join(' ')}`.toLowerCase().includes(needle)) : data;
  }, [q.data, search]);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (save.isPending) return;
    if (!form.name.trim() || (editing === 'new' && !form.part_number.trim())) { toast('error', 'Part number and name are required.'); return; }
    save.mutate();
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Parts" sub="Part numbers and engineering revisions inspected at First Piece Approval"
        actions={manage ? <button type="button" className="btn btn-primary" onClick={openNew}><Icon name="plus" size={15} /> Add Part</button> : undefined} />
      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 340 }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search part number or name…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search parts" />
        </div>
        <span className="muted small">{search.trim() ? `${rows.length} of ${q.data?.total ?? 0} parts` : `${q.data?.total ?? 0} parts`}</span>
      </div>

      {(q.data?.total ?? 0) > (q.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alertTriangle" size={18} />
          <div><b>Showing first {q.data?.data.length} of {q.data?.total} parts</b>Search applies to this loaded set only.</div>
        </div>
      )}
      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : rows.length === 0
          ? (search.trim()
            ? <EmptyState icon="search" title="No parts match" hint={`Nothing matches “${search.trim()}” in the loaded parts. Check the spelling or clear the search.`}
                action={<button type="button" className="btn" onClick={() => setSearch('')}><Icon name="x" size={14} /> Clear search</button>} />
            : <EmptyState icon="part" title="No parts yet" hint={manage ? 'Add the first part number — inspectors pick part + revision when starting an FPA.' : 'Parts are added by Administrators.'}
                action={manage ? <button type="button" className="btn btn-primary" onClick={openNew}><Icon name="plus" size={15} /> Add Part</button> : undefined} />)
          : (
            <div className="table-wrap"><table style={{ minWidth: 920 }}>
              <thead><tr><th>Part Number</th><th>Name</th><th>Revisions</th><th>Status</th>{manage && <th style={{ textAlign: 'right' }}>Actions</th>}</tr></thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id}>
                    <td className="td-main mono">{p.part_number}</td>
                    <td>{(() => { const d = cleanPartDisplayName(p.name, p.part_number); return <div style={{ fontWeight: 600 }} title={d.name}>{d.name}{d.isUnapproved && <span className="tag" style={{ marginLeft: 8 }}>Unapproved</span>}</div>; })()}{p.description && <div className="td-sub" title={p.description}>{p.description}</div>}</td>
                    <td>{p.revisions.length === 0 ? <span className="muted">—</span> : (() => {
                      const sorted = [...p.revisions].sort((a, b) =>
                        Number(b.is_current) - Number(a.is_current) || a.revision_code.localeCompare(b.revision_code));
                      return <>{sorted.slice(0, 4).map((r) => (
                        <span key={r.id} className="tag" style={{ margin: '0 6px 4px 0', ...(r.is_current ? { background: 'var(--ok-bg)', color: 'var(--ok)' } : {}) }}>
                          {formatRevisionLabel(r.revision_code)}{r.is_current ? ' · current' : ''}
                        </span>))}
                        {sorted.length > 4 && <span className="tag" title={sorted.slice(4).map((r) => formatRevisionLabel(r.revision_code)).join(', ')}>+{sorted.length - 4} more</span>}</>;
                    })()}</td>
                    <td><span className={`pill ${p.is_active ? 'pill-ok' : 'pill-muted'}`}><><i className="pill-dot" />{p.is_active ? 'Active' : 'Inactive'}</></span></td>
                    {manage && <td><div className="row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => openRev(p)}><Icon name="plus" size={13} /> Revision</button>
                      <span className="menu-wrap">
                        <button type="button" className="btn btn-sm" style={{ minWidth: 40, minHeight: 36, justifyContent: 'center' }} aria-haspopup="menu" aria-expanded={menu?.part.id === p.id}
                          aria-label={`More actions for ${p.part_number}`} title="More actions" onClick={(e) => toggleMenu(e, p)}>
                          <Icon name="moreVertical" size={15} />
                        </button>
                      </span>
                    </div></td>}
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

      {menu && manage && (
        <div className="menu" role="menu" aria-label={`Actions for ${menu.part.part_number}`}
          style={{ top: menu.top, right: menu.right, maxWidth: 'min(320px, calc(100vw - 16px))' }}>
          <button type="button" role="menuitem" className="menu-item"
            onClick={() => { const part = menu.part; setMenu(null); openEdit(part); }}>
            <Icon name="pencil" size={15} /> <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>Edit {menu.part.part_number}</span>
          </button>
          <button type="button" role="menuitem" className={`menu-item ${menu.part.is_active ? 'danger' : ''}`}
            disabled={toggle.isPending && toggle.variables?.id === menu.part.id}
            onClick={() => {
              const part = menu.part; setMenu(null);
              if (!part.is_active || window.confirm(`Deactivate part ${part.part_number}? Inspectors will no longer be able to pick it for an FPA.`)) toggle.mutate(part);
            }}>
            <Icon name={menu.part.is_active ? 'x' : 'check'} size={15} /> {menu.part.is_active ? 'Deactivate' : 'Activate'}
          </button>
        </div>
      )}

      {editing && (
        <Modal title={editing === 'new' ? 'Add Part' : `Edit ${editing.part_number}`} onClose={() => setEditing(null)}>
          <form onSubmit={submit}><div className="form-grid">
            <div className="field"><label htmlFor="part-number">Part number</label>
              <input id="part-number" className="input mono" value={form.part_number} disabled={editing !== 'new'} placeholder="e.g. PN-1024"
                required maxLength={64} autoFocus={editing === 'new'} autoComplete="off"
                onChange={(e) => setForm({ ...form, part_number: e.target.value })} />
              {editing !== 'new' && <div className="td-sub">Part number cannot be changed after creation.</div>}</div>
            {editing === 'new' && (
              <div className="field"><label htmlFor="part-revision">Initial revision</label>
                <input id="part-revision" className="input mono" value={form.revision_code} required maxLength={32} onChange={(e) => setForm({ ...form, revision_code: e.target.value })} /></div>
            )}
            <div className="field full"><label htmlFor="part-name">Part name</label>
              <input id="part-name" className="input" value={form.name} required maxLength={255} autoFocus={editing !== 'new'} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
            <div className="field full"><label htmlFor="part-desc">Description (optional)</label>
              <input id="part-desc" className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" disabled={save.isPending} onClick={() => setEditing(null)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save Part'}</button>
          </div></form>
        </Modal>
      )}

      {revFor && (
        <Modal title={`New Revision — ${revFor.part_number}`} onClose={() => setRevFor(null)}>
          <form onSubmit={(e) => { e.preventDefault(); if (addRev.isPending) return; if (!rev.revision_code.trim()) { toast('error', 'Revision code is required.'); return; } addRev.mutate(); }}>
            <div className="form-grid">
              <div className="field"><label htmlFor="rev-code">Revision code</label>
                <input id="rev-code" className="input mono" value={rev.revision_code} placeholder="e.g. B" required maxLength={32} autoFocus autoComplete="off" onChange={(e) => setRev({ ...rev, revision_code: e.target.value })} /></div>
              <div className="field"><label htmlFor="rev-current">Make current</label>
                <span className="switch"><input id="rev-current" type="checkbox" checked={rev.make_current} onChange={(e) => setRev({ ...rev, make_current: e.target.checked })} aria-label="Make current revision" /><i /></span></div>
              <div className="field full"><label htmlFor="rev-notes">Change notes (optional)</label>
                <input id="rev-notes" className="input" value={rev.notes} onChange={(e) => setRev({ ...rev, notes: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" disabled={addRev.isPending} onClick={() => setRevFor(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={addRev.isPending}>{addRev.isPending ? 'Adding…' : 'Add Revision'}</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
