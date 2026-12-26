import { useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob, qs } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, useToast,
} from '../ui';
import type { Area, Machine, Page } from '../types';

export default function Machines() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = can(user, 'machines:manage');
  const [areaId, setAreaId] = useState('ALL');
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Machine | 'new' | null>(null);
  const [qrFor, setQrFor] = useState<Machine | null>(null);
  const [form, setForm] = useState({ code: '', name: '', description: '', area_id: '' });

  const areas = useQuery({ queryKey: ['areas'], queryFn: () => api<Area[]>('/production-areas') });
  const machines = useQuery({
    queryKey: ['machines'],
    queryFn: () => api<Page<Machine>>(`/machines${qs({ page_size: 200 })}`),
  });

  const invalidate = () => { qc.invalidateQueries({ queryKey: ['machines'] }); qc.invalidateQueries({ queryKey: ['areas'] }); };
  const save = useMutation({
    mutationFn: () => editing === 'new'
      ? api('/machines', { method: 'POST', body: { code: form.code.trim(), name: form.name.trim(), description: form.description || null, area_id: form.area_id } })
      : api(`/machines/${(editing as Machine).id}`, { method: 'PATCH', body: { name: form.name.trim(), description: form.description || null, area_id: form.area_id } }),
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
    onSuccess: (m) => { toast('success', `New QR issued for ${m.code} — old label is now invalid`); setQrFor(m); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  const rows = useMemo(() => {
    let data = machines.data?.data ?? [];
    if (areaId !== 'ALL') data = data.filter((m) => m.area?.id === areaId);
    const needle = search.trim().toLowerCase();
    if (needle) data = data.filter((m) => `${m.code} ${m.name} ${m.area?.name ?? ''}`.toLowerCase().includes(needle));
    return data;
  }, [machines.data, areaId, search]);
  const active = (machines.data?.data ?? []).filter((m) => m.is_active).length;

  function openForm(m: Machine | 'new') {
    setEditing(m);
    setForm(m === 'new'
      ? { code: '', name: '', description: '', area_id: areas.data?.[0]?.id ?? '' }
      : { code: m.code, name: m.name, description: m.description ?? '', area_id: m.area?.id ?? '' });
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!form.name.trim() || !form.area_id || (editing === 'new' && !form.code.trim())) { toast('error', 'Code, name and area are required.'); return; }
    save.mutate();
  }
  async function labelPdf(m: Machine) {
    try {
      const { blob, filename } = await apiBlob(`/machines/${m.id}/qr-label.pdf`);
      downloadBlob(blob, filename ?? `${m.code}-qr-label.pdf`);
      toast('success', `QR label downloaded for ${m.code}`);
    } catch (e) { toast('error', errText(e)); }
  }
  async function copyPayload(m: Machine) {
    if (!m.qr_payload) { toast('error', 'No active QR payload for this machine.'); return; }
    try { await navigator.clipboard.writeText(m.qr_payload); toast('success', 'QR payload copied'); }
    catch { toast('error', 'Clipboard unavailable — copy it manually from the QR view.'); }
  }

  return (
    <>
      <PageHead title="Machines" sub={`${machines.data?.total ?? '—'} stations · ${active} active · QR identity for scan-to-inspect`}
        actions={manage ? <button type="button" className="btn btn-primary" onClick={() => openForm('new')}><Icon name="plus" size={15} /> Add Machine</button> : undefined} />

      {areas.isError && <ErrorState error={areas.error} onRetry={() => areas.refetch()} />}
      {(machines.data?.total ?? 0) > (machines.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alert" size={18} />
          <div><b>Showing first {machines.data?.data.length} of {machines.data?.total} machines</b>Search and area filters apply to this loaded set only.</div>
        </div>
      )}
      <div className="toolbar">
        <div className="chip-row">
          <button type="button" aria-pressed={areaId === 'ALL'} className={`chip ${areaId === 'ALL' ? 'active' : ''}`} onClick={() => setAreaId('ALL')}>All areas · {machines.data?.total ?? 0}</button>
          {(areas.data ?? []).map((a) => (
            <button type="button" key={a.id} aria-pressed={areaId === a.id} className={`chip ${areaId === a.id ? 'active' : ''}`} onClick={() => setAreaId(a.id)}>
              {a.name} · {a.machine_count}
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
        : rows.length === 0 ? <EmptyState icon="factory" title="No machines match" hint="Try another area or search term." />
        : (
          <div className="table-wrap"><table>
            <thead><tr><th>Code</th><th>Machine</th><th>Area</th><th>Status</th><th>QR Payload</th><th style={{ textAlign: 'right' }}>Actions</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id} style={m.is_active ? undefined : { opacity: 0.55 }}>
                  <td className="td-main mono">{m.code}</td>
                  <td><div style={{ fontWeight: 600 }}>{m.name}</div>{m.description && <div className="td-sub">{m.description}</div>}</td>
                  <td>{m.area?.name ?? '—'}</td>
                  <td><span className={`pill ${m.is_active ? 'pill-ok' : 'pill-muted'}`}><><i className="pill-dot" />{m.is_active ? 'Active' : 'Inactive'}</></span></td>
                  <td className="mono small" title={m.qr_payload ?? undefined} style={{ maxWidth: 210, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{m.qr_payload ?? '—'}</td>
                  <td>
                    <div className="row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => setQrFor(m)} title="View QR"><Icon name="qr" size={14} /> QR</button>
                      <button type="button" className="btn btn-sm" onClick={() => copyPayload(m)} title="Copy QR payload" aria-label={`Copy QR payload for ${m.code}`}><Icon name="copy" size={14} /></button>
                      <button type="button" className="btn btn-sm" onClick={() => labelPdf(m)} title="Download QR label PDF"><Icon name="download" size={14} /> Label</button>
                      {manage && <button type="button" className="btn btn-sm" onClick={() => openForm(m)}>Edit</button>}
                      {manage && (
                        <button type="button" className={`btn btn-sm ${m.is_active ? '' : 'btn-ok'}`} disabled={toggleActive.isPending}
                          onClick={() => { if (!m.is_active || window.confirm(`Deactivate ${m.code}? Inspectors will no longer be able to start FPAs on it.`)) toggleActive.mutate(m); }}>{m.is_active ? 'Deactivate' : 'Activate'}</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {editing && (
        <Modal title={editing === 'new' ? 'Add Machine' : `Edit ${editing.code}`} onClose={() => setEditing(null)}>
          <form onSubmit={submit}>
            <div className="form-grid">
              <div className="field"><label htmlFor="machine-code">Machine code</label>
                <input id="machine-code" className="input mono" value={form.code} disabled={editing !== 'new'} placeholder="e.g. MLD-30"
                  onChange={(e) => setForm({ ...form, code: e.target.value })} /></div>
              <div className="field"><label htmlFor="machine-area">Production area</label>
                <select id="machine-area" className="input" value={form.area_id} onChange={(e) => setForm({ ...form, area_id: e.target.value })}>
                  {(areas.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </select></div>
              <div className="field full"><label htmlFor="machine-name">Machine name</label>
                <input id="machine-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
              <div className="field full"><label htmlFor="machine-desc">Description (optional)</label>
                <input id="machine-desc" className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save Machine'}</button>
            </div>
          </form>
        </Modal>
      )}

      {qrFor && (
        <Modal title={`QR Identity — ${qrFor.code}`} onClose={() => setQrFor(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>{qrFor.name} · {qrFor.area?.name}. Inspectors scan this label to start an FPA. Replacing the QR invalidates every previously printed label.</p>
          <div className="qr-payload">{qrFor.qr_payload ?? 'No active QR — issue one below.'}</div>
          <div className="modal-foot" style={{ justifyContent: 'flex-start', flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => copyPayload(qrFor)}><Icon name="copy" size={15} /> Copy payload</button>
            <button type="button" className="btn" onClick={() => labelPdf(qrFor)}><Icon name="download" size={15} /> Label PDF</button>
            {manage && (
              <button type="button" className="btn btn-ng" disabled={replaceQr.isPending}
                onClick={() => { if (window.confirm(`Replace QR for ${qrFor.code}? Every previously printed label becomes invalid.`)) replaceQr.mutate(qrFor); }}>
                <Icon name="refresh" size={15} /> {replaceQr.isPending ? 'Issuing…' : 'Replace QR'}
              </button>
            )}
            <button type="button" className="btn btn-ghost" style={{ marginLeft: 'auto' }} onClick={() => setQrFor(null)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}
