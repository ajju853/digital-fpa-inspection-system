import { useEffect, useMemo, useState, type FormEvent, type MouseEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob, qs } from '../api';
import { useAuth } from '../auth';
import { canManageMachines } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, areaIcon, errText, useToast,
} from '../ui';
import type { Area, Machine, Page } from '../types';
import { menuTop } from '../webUi';
import { cleanMachineDisplayName } from '../displayLabels';

/** Plant order everywhere: Moulding, then Assembly, then Firewall. */
export function areaRank(area: { code?: string; name?: string } | null | undefined): number {
  const s = `${area?.code ?? ''} ${area?.name ?? ''}`.toUpperCase();
  if (s.includes('MOULD')) return 0;
  if (s.includes('ASSEMBL')) return 1;
  if (s.includes('FIREWALL')) return 2;
  return 3;
}

export default function Machines() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageMachines(user); // Admin only; QE/QM view
  const [areaId, setAreaId] = useState('ALL');
  const [searchParams] = useSearchParams();
  const [search, setSearch] = useState(searchParams.get('search') ?? '');
  useEffect(() => { const v = searchParams.get('search'); if (v) setSearch(v); }, [searchParams]);
  const [editing, setEditing] = useState<Machine | 'new' | null>(null);
  // ⋯ overflow menu (Edit / Activate / Deactivate), fixed-positioned from
  // the button rect so .table-wrap overflow never clips it.
  const [menu, setMenu] = useState<{ machine: Machine; top: number; right: number } | null>(null);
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
  function toggleMenu(e: MouseEvent<HTMLButtonElement>, m: Machine) {
    if (menu?.machine.id === m.id) { setMenu(null); return; }
    const r = e.currentTarget.getBoundingClientRect();
    // 2 menu items ≈ 96px tall incl. padding/gap; flip above the button
    // near the viewport bottom so Deactivate is never clipped off-screen.
    // Clamp `right` too: with the table scrolled sideways on a narrow
    // screen the button can sit <190px from the left edge, which would
    // push the fixed menu off-screen left.
    setMenu({ machine: m, top: menuTop(r.top, r.bottom, 96, window.innerHeight),
      right: Math.min(Math.max(8, window.innerWidth - r.right), Math.max(8, window.innerWidth - 206)) });
  }
  const [qrFor, setQrFor] = useState<Machine | null>(null);
  // QR payload is a scan credential — masked in the modal until revealed.
  const [qrRevealed, setQrRevealed] = useState(false);
  const openQr = (m: Machine | null) => { setQrFor(m); setQrRevealed(false); };
  const [labelBusy, setLabelBusy] = useState<string | null>(null);
  const [form, setForm] = useState({ code: '', name: '', description: '', area_id: '' });

  const areas = useQuery({ queryKey: ['areas'], queryFn: () => api<Area[]>('/production-areas') });
  const machines = useQuery({
    queryKey: ['machines'],
    queryFn: () => api<Page<Machine>>(`/machines${qs({ page_size: 200 })}`),
  });

  const invalidate = () => { qc.invalidateQueries({ queryKey: ['machines'] }); qc.invalidateQueries({ queryKey: ['areas'] }); };
  const save = useMutation({
    mutationFn: () => editing === 'new'
      ? api('/machines', { method: 'POST', body: { code: form.code.trim(), name: form.name.trim(), description: form.description.trim() || null, area_id: form.area_id } })
      : api(`/machines/${(editing as Machine).id}`, { method: 'PATCH', body: { name: form.name.trim(), description: form.description.trim() || null, area_id: form.area_id } }),
    onSuccess: () => { toast('success', editing === 'new' ? 'Machine added' : 'Machine updated'); setEditing(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const toggleActive = useMutation({
    mutationFn: (m: Machine) => m.is_active
      ? api(`/machines/${m.id}`, { method: 'DELETE' })
      : api(`/machines/${m.id}`, { method: 'PATCH', body: { is_active: true } }),
    onSuccess: (_d, m) => { toast('success', m.is_active ? `${m.code} deactivated` : `${m.code} reactivated`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const replaceQr = useMutation({
    mutationFn: (m: Machine) => api<Machine>(`/machines/${m.id}/qr-codes`, { method: 'POST', body: {} }),
    onSuccess: (m) => { toast('success', `New QR issued for ${m.code} — old label is now invalid`); openQr(m); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  const orderedAreas = useMemo(() => [...(areas.data ?? [])].sort(
    (a, b) => areaRank(a) - areaRank(b) || a.name.localeCompare(b.name)), [areas.data]);
  const rows = useMemo(() => {
    let data = [...(machines.data?.data ?? [])].sort((a, b) =>
      areaRank(a.area) - areaRank(b.area)
      || a.code.localeCompare(b.code, undefined, { numeric: true }));
    if (areaId !== 'ALL') data = data.filter((m) => m.area?.id === areaId);
    const needle = search.trim().toLowerCase();
    if (needle) data = data.filter((m) => `${m.code} ${m.name} ${m.description ?? ''} ${m.area?.name ?? ''}`.toLowerCase().includes(needle));
    return data;
  }, [machines.data, areaId, search]);
  const active = (machines.data?.data ?? []).filter((m) => m.is_active).length;

  function openForm(m: Machine | 'new') {
    setEditing(m);
    setForm(m === 'new'
      ? { code: '', name: '', description: '', area_id: orderedAreas[0]?.id ?? '' }
      : { code: m.code, name: m.name, description: m.description ?? '', area_id: m.area?.id ?? '' });
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (save.isPending) return;
    if (!form.name.trim() || !form.area_id || (editing === 'new' && !form.code.trim())) { toast('error', 'Code, name and area are required.'); return; }
    save.mutate();
  }
  async function labelPdf(m: Machine) {
    if (labelBusy) return;
    setLabelBusy(m.id);
    try {
      const { blob, filename } = await apiBlob(`/machines/${m.id}/qr-label.pdf`);
      downloadBlob(blob, filename ?? `${m.code}-qr-label.pdf`);
      toast('success', `QR label downloaded for ${m.code}`);
    } catch (e) { toast('error', errText(e)); } finally { setLabelBusy(null); }
  }
  async function copyPayload(m: Machine) {
    if (!m.qr_payload) { toast('error', 'No active QR payload for this machine.'); return; }
    try { await navigator.clipboard.writeText(m.qr_payload); toast('success', 'QR payload copied'); }
    catch { toast('error', 'Clipboard unavailable — reveal the payload in the QR view and copy it manually.'); }
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Machines" sub={`${machines.data?.total ?? '—'} stations · ${active} active of ${(machines.data?.data ?? []).length} loaded${(machines.data?.total ?? 0) > (machines.data?.data.length ?? 0) ? ' (server total above)' : ''} · QR identity for scan-to-inspect`}
        actions={manage ? <button type="button" className="btn btn-primary" onClick={() => openForm('new')}><Icon name="plus" size={15} /> Add Machine</button> : undefined} />

      {areas.isError && <ErrorState error={areas.error} onRetry={() => areas.refetch()} />}
      {(machines.data?.total ?? 0) > (machines.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alertTriangle" size={18} />
          <div><b>Showing first {machines.data?.data.length} of {machines.data?.total} machines</b>Search and area filters apply to this loaded set only.</div>
        </div>
      )}
      <div className="toolbar">
        <div className="chip-row">
          <button type="button" aria-pressed={areaId === 'ALL'} className={`chip ${areaId === 'ALL' ? 'active' : ''}`} onClick={() => setAreaId('ALL')}>All areas · {machines.data?.total ?? 0}</button>
          {orderedAreas.map((a) => (
            <button type="button" key={a.id} aria-pressed={areaId === a.id} className={`chip ${areaId === a.id ? 'active' : ''}`} onClick={() => setAreaId(a.id)}>
              <Icon name={areaIcon(a)} size={14} /> {a.name} · {a.machine_count}
            </button>
          ))}
        </div>
        <div className="search-box grow" style={{ maxWidth: 300, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search code or name…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search machines" />
        </div>
      </div>

      {machines.isLoading ? <SkeletonRows rows={8} />
        : machines.isError ? <ErrorState error={machines.error} onRetry={() => machines.refetch()} />
        : rows.length === 0
          ? ((machines.data?.total ?? 0) === 0 && areaId === 'ALL' && !search.trim()
            ? <EmptyState icon="machine" title="No machines yet" hint={manage ? 'Add the first station — each machine gets a QR identity inspectors scan to start an FPA.' : 'Machines are added by Administrators.'}
                action={manage ? <button type="button" className="btn btn-primary" onClick={() => openForm('new')}><Icon name="plus" size={15} /> Add Machine</button> : undefined} />
            : <EmptyState icon="search" title="No machines match" hint="Try another area or search term."
                action={<button type="button" className="btn" onClick={() => { setAreaId('ALL'); setSearch(''); }}><Icon name="x" size={14} /> Clear filters</button>} />)
        : (
          <div className="table-wrap"><table style={{ minWidth: 880 }}>
            <thead><tr><th>Code</th><th>Machine</th><th>Area</th><th>Status</th><th style={{ textAlign: 'right' }}>Actions</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id}>
                  <td className="td-main mono">{m.code}</td>
                  <td>{(() => { const d = cleanMachineDisplayName(m.name, m.code); return <><div style={{ fontWeight: 600 }} title={d.name}>{d.name}{d.needsConfirm && <span className="tag" style={{ marginLeft: 8 }}>Name to confirm</span>}</div>{m.description && <div className="td-sub" title={m.description}>{m.description}</div>}</>; })()}</td>
                  <td>{m.area?.name ?? '—'}</td>
                  <td><span className={`pill ${m.is_active ? 'pill-ok' : 'pill-muted'}`}><><i className="pill-dot" />{m.is_active ? 'Active' : 'Inactive'}</></span></td>
                  <td>
                    <div className="row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => openQr(m)} title="View QR"><Icon name="qr" size={14} /> QR</button>
                      {manage && <button type="button" className="btn btn-sm" style={{ minWidth: 40, minHeight: 36, justifyContent: 'center' }} disabled={!m.qr_payload} onClick={() => copyPayload(m)} title="Copy QR payload" aria-label={`Copy QR payload for ${m.code}`}><Icon name="copy" size={14} /></button>}
                      {manage && <button type="button" className="btn btn-sm" disabled={!m.qr_payload || labelBusy === m.id} onClick={() => labelPdf(m)} title="Download QR label PDF"><Icon name="download" size={14} /> {labelBusy === m.id ? 'Preparing…' : 'Label'}</button>}
                      {manage && (
                        <span className="menu-wrap">
                          <button type="button" className="btn btn-sm" style={{ minWidth: 40, minHeight: 36, justifyContent: 'center' }} aria-haspopup="menu" aria-expanded={menu?.machine.id === m.id}
                            aria-label={`More actions for ${m.code}`} title="More actions" onClick={(e) => toggleMenu(e, m)}>
                            <Icon name="moreVertical" size={15} />
                          </button>
                        </span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {menu && manage && (
        <div className="menu" role="menu" aria-label={`Actions for ${menu.machine.code}`}
          ref={(el) => { el?.querySelector<HTMLElement>('.menu-item:not([disabled])')?.focus(); }}
          onKeyDown={(e) => {
            const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('.menu-item:not([disabled])'));
            const i = items.indexOf(document.activeElement as HTMLElement);
            if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length]?.focus(); }
            else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus(); }
            else if (e.key === 'Home') { e.preventDefault(); items[0]?.focus(); }
            else if (e.key === 'End') { e.preventDefault(); items[items.length - 1]?.focus(); }
            else if (e.key === 'Tab') setMenu(null);
          }}
          style={{ top: menu.top, right: menu.right, maxWidth: 'min(320px, calc(100vw - 16px))' }}>
          <button type="button" role="menuitem" className="menu-item"
            onClick={() => { const m = menu.machine; setMenu(null); openForm(m); }}>
            <Icon name="pencil" size={15} /> <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>Edit {menu.machine.code}</span>
          </button>
          <button type="button" role="menuitem" className={`menu-item ${menu.machine.is_active ? 'danger' : ''}`}
            disabled={toggleActive.isPending}
            onClick={() => {
              const m = menu.machine; setMenu(null);
              if (!m.is_active || window.confirm(`Deactivate ${m.code}? Inspectors will no longer be able to start FPAs on it.`)) toggleActive.mutate(m);
            }}>
            <Icon name={menu.machine.is_active ? 'x' : 'check'} size={15} /> {menu.machine.is_active ? 'Deactivate' : 'Activate'}
          </button>
        </div>
      )}

      {editing && (
        <Modal title={editing === 'new' ? 'Add Machine' : `Edit ${editing.code}`} onClose={() => setEditing(null)}>
          <form onSubmit={submit}>
            <div className="form-grid">
              <div className="field"><label htmlFor="machine-code">Machine code</label>
                <input id="machine-code" className="input mono" value={form.code} disabled={editing !== 'new'} placeholder="e.g. MLD-30"
                  required maxLength={32} autoFocus={editing === 'new'} autoComplete="off"
                  onChange={(e) => setForm({ ...form, code: e.target.value })} />
                {editing !== 'new' && <div className="td-sub">Code cannot be changed after creation.</div>}</div>
              <div className="field"><label htmlFor="machine-area">Production area</label>
                <select id="machine-area" className="input" value={form.area_id} required disabled={!areas.data?.length}
                  onChange={(e) => setForm({ ...form, area_id: e.target.value })}>
                  <option value="">{areas.isLoading ? 'Loading areas…' : areas.data?.length ? 'Select area…' : 'No areas available'}</option>
                  {orderedAreas.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </select></div>
              <div className="field full"><label htmlFor="machine-name">Machine name</label>
                <input id="machine-name" className="input" value={form.name} required maxLength={128} autoFocus={editing !== 'new'} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
              <div className="field full"><label htmlFor="machine-desc">Description (optional)</label>
                <input id="machine-desc" className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" disabled={save.isPending} onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save Machine'}</button>
            </div>
          </form>
        </Modal>
      )}

      {qrFor && (
        <Modal title={`QR Identity — ${qrFor.code}`} onClose={() => openQr(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>{cleanMachineDisplayName(qrFor.name, qrFor.code).name} · {qrFor.area?.name}. Inspectors scan this label to start an FPA. Replacing the QR invalidates every previously printed label.</p>
          <div className="qr-payload" aria-label={qrFor.qr_payload && !qrRevealed ? 'QR payload hidden' : undefined}>
            {!qrFor.qr_payload ? 'No active QR — issue one below.'
              : qrRevealed && manage ? qrFor.qr_payload : 'FPA1:••••••••-••••-••••-••••-••••••••••••:••••'}
          </div>
          <div className="modal-foot" style={{ justifyContent: 'flex-start', flexWrap: 'wrap' }}>
            {manage && qrFor.qr_payload && (
              <button type="button" className="btn" aria-pressed={qrRevealed} onClick={() => setQrRevealed((v) => !v)}>
                <Icon name={qrRevealed ? 'eyeOff' : 'eye'} size={15} /> {qrRevealed ? 'Hide payload' : 'Reveal payload'}
              </button>
            )}
            {manage && <button type="button" className="btn" disabled={!qrFor.qr_payload} onClick={() => copyPayload(qrFor)}><Icon name="copy" size={15} /> Copy payload</button>}
            {manage && <button type="button" className="btn" disabled={!qrFor.qr_payload || labelBusy === qrFor.id} onClick={() => labelPdf(qrFor)}><Icon name="download" size={15} /> {labelBusy === qrFor.id ? 'Preparing…' : 'Label PDF'}</button>}
            {manage && (
              <button type="button" className="btn btn-ng" disabled={replaceQr.isPending}
                onClick={() => { if (window.confirm(`Replace QR for ${qrFor.code}? Every previously printed label becomes invalid.`)) replaceQr.mutate(qrFor); }}>
                <Icon name="sync" size={15} /> {replaceQr.isPending ? 'Issuing…' : 'Replace QR'}
              </button>
            )}
            <button type="button" className="btn btn-ghost" style={{ marginLeft: 'auto' }} onClick={() => openQr(null)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}
