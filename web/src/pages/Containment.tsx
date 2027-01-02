import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, downloadBlob } from '../api';
import { useAuth } from '../auth';
import { canCreateHold, canManageNcr, canMoveHold, canReleaseHold } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, TruncationBanner,
  errText, fmtDate, useDebouncedValue, useToast,
} from '../ui';
import {
  canDisposeRecord, createHold, dispositionLabel, disposeHold,
  downloadHoldTag, fetchContainment, fetchContainmentDetail, moveHold,
  statusLabel, statusPillClass, validateCreateHold, validateDispose,
  type Disposition, type QuarantineRecord,
} from '../containment';
import { cleanMachineDisplayName, cleanPartDisplayName, formatRevisionLabel } from '../displayLabels';

interface MachineRow { id: string; code: string; name: string }
interface PartRow {
  id: string; part_number: string; name: string;
  revisions?: { id: string; revision_code: string }[];
}

const STATUS_FILTERS = ['ALL', 'HOLD', 'PARTIAL_RELEASE', 'RELEASED',
  'REWORKED', 'SCRAPPED'] as const;
const DISPOSITIONS: Disposition[] = ['RELEASE', 'PARTIAL_RELEASE',
  'REWORK', 'SCRAP'];

function newEventId(): string {
  return globalThis.crypto?.randomUUID?.()
    ?? `evt-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function Containment() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const [status, setStatus] = useState<string>('ALL');
  const [search, setSearch] = useState('');
  const [agingOnly, setAgingOnly] = useState(false);
  const [creating, setCreating] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [moveFor, setMoveFor] = useState<QuarantineRecord | null>(null);
  // One client_event_id per move/dispose form instance: a retry of
  // the same submission replays idempotently on the backend.
  const moveEventId = useRef(newEventId());
  const disposeEventId = useRef(newEventId());
  const [disposeFor, setDisposeFor] = useState<QuarantineRecord | null>(null);
  const [form, setForm] = useState({
    machine_id: '', part_id: '', batch_lot: '', qty_initial: '',
    qty_unit: 'PCS', current_location: '', reason: '',
  });
  const [moveForm, setMoveForm] = useState({ to_location: '', remarks: '' });
  const [disposeForm, setDisposeForm] = useState<{
    disposition: Disposition; qty: string; remarks: string;
  }>({ disposition: 'RELEASE', qty: '', remarks: '' });

  const debouncedSearch = useDebouncedValue(search.trim());
  const list = useQuery({
    queryKey: ['containment', status, debouncedSearch, agingOnly],
    queryFn: () => fetchContainment({
      status: status === 'ALL' ? undefined : status,
      q: debouncedSearch || undefined, aging_over_24h: agingOnly,
    }),
    placeholderData: keepPreviousData,
  });
  const detail = useQuery({
    queryKey: ['containment-detail', detailId],
    queryFn: () => fetchContainmentDetail(detailId!),
    enabled: !!detailId,
  });
  const machines = useQuery({
    queryKey: ['containment-machines'],
    queryFn: () => api<{ data: MachineRow[] }>(
      '/machines?page_size=200&is_active=true'),
    enabled: creating,
  });
  const parts = useQuery({
    queryKey: ['containment-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200'),
    enabled: creating,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['containment'] });
    qc.invalidateQueries({ queryKey: ['containment-detail'] });
  };
  const create = useMutation({
    mutationFn: () => createHold({
      client_event_id: newEventId(),
      machine_id: form.machine_id, part_id: form.part_id,
      batch_lot: form.batch_lot.trim(),
      qty_initial: Number(form.qty_initial), qty_unit: form.qty_unit,
      current_location: form.current_location.trim(),
      reason: form.reason.trim(),
    }),
    onSuccess: (r) => {
      toast('success', `Hold ${r.hold_tag_no} created — print the tag`);
      setCreating(false); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const move = useMutation({
    mutationFn: () => moveHold(moveFor!.id, moveForm.to_location.trim(),
      moveForm.remarks, moveFor!.version, moveEventId.current),
    onSuccess: () => {
      toast('success', 'Hold moved'); setMoveFor(null); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const dispose = useMutation({
    mutationFn: () => disposeHold(disposeFor!.id,
      disposeForm.disposition,
      disposeForm.qty.trim() === '' ? null : Number(disposeForm.qty),
      disposeForm.remarks, disposeFor!.version,
      disposeEventId.current),
    onSuccess: (r) => {
      toast('success', `${r.hold_tag_no}: ${statusLabel(r.status)}`);
      setDisposeFor(null); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    const errors = validateCreateHold({
      client_event_id: 'x', machine_id: form.machine_id,
      part_id: form.part_id, batch_lot: form.batch_lot,
      qty_initial: Number(form.qty_initial), qty_unit: form.qty_unit,
      current_location: form.current_location, reason: form.reason,
    });
    const first = Object.values(errors)[0];
    if (first) { toast('error', first); return; }
    create.mutate();
  };
  const submitDispose = (e: FormEvent) => {
    e.preventDefault();
    const errors = validateDispose(disposeFor!, disposeForm.disposition,
      disposeForm.qty, disposeForm.remarks);
    const first = Object.values(errors)[0];
    if (first) { toast('error', first); return; }
    dispose.mutate();
  };
  const printTag = async (record: QuarantineRecord) => {
    try {
      const { blob, filename } = await downloadHoldTag(record.id);
      downloadBlob(blob, filename ?? `hold-tag-${record.hold_tag_no}.pdf`);
    } catch (err) { toast('error', errText(err)); }
  };

  const summary = list.data?.summary;
  const rows = list.data?.data ?? [];
  const releaseAllowed = canReleaseHold(user);

  return (
    <>
      <PageHead title="Containment / Quarantine"
        sub="NG lots on hold — custody ledger, four-eyes release, no auto-release"
        actions={canCreateHold(user) ? (
          <button type="button" className="btn btn-primary"
            onClick={() => { setForm({ machine_id: '', part_id: '', batch_lot: '', qty_initial: '', qty_unit: 'PCS', current_location: '', reason: '' }); setCreating(true); }}>
            <Icon name="plus" size={15} /> Create hold
          </button>) : undefined} />

      <div className="kpi-grid">
        {[
          ['Open holds', summary?.open_holds, 'shield'],
          ['Qty held', summary?.qty_held, 'part'],
          ['Aging > 24h', summary?.aging_over_24h, 'clock'],
          ['Released (7d)', summary?.released_7d, 'checkCircle'],
        ].map(([label, value, icon]) => (
          <div className="kpi" key={label as string}>
            <div className="kpi-icon"><Icon name={icon as string} size={20} /></div>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value num">{value ?? '—'}</div>
          </div>
        ))}
      </div>

      <div className="toolbar">
        <div className="chip-row" role="group" aria-label="Hold status">
          {STATUS_FILTERS.map((s) => (
            <button type="button" key={s} aria-pressed={status === s}
              className={`chip ${status === s ? 'active' : ''}`}
              onClick={() => setStatus(s)}>
              {s === 'ALL' ? 'All' : statusLabel(s)}
            </button>
          ))}
        </div>
        <label className="small muted" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          <input type="checkbox" checked={agingOnly}
            onChange={(e) => setAgingOnly(e.target.checked)} />
          Aging &gt; 24h only
        </label>
        <div className="search-box grow" style={{ maxWidth: 320, marginLeft: 'auto' }}>
          <input className="input" placeholder="Search hold tag, batch/lot, location…"
            aria-label="Search holds" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>

      <TruncationBanner shown={list.data?.data.length} total={list.data?.total}
        label="holds" hint="Search or filter by status to narrow the register." />
      {list.isLoading ? <SkeletonRows rows={6} />
        : list.isError ? <ErrorState error={list.error}
            onRetry={() => list.refetch()} />
        : rows.length === 0 ? (
          <EmptyState icon="shield" title={(status !== 'ALL' || search.trim() || agingOnly) ? 'No holds match these filters' : 'No quarantine holds'}
            hint="Rejected lots placed on hold appear here with their custody ledger." />)
        : (
          <div className="table-wrap"><table className="containment-table"
            style={{ minWidth: 1080 }}>
            <thead><tr>
              <th>Hold tag</th><th>Machine / Part</th><th>Batch / Lot</th>
              <th>Qty remaining</th><th>Location</th><th>Status</th>
              <th>Held by</th><th>Age</th><th aria-label="Actions" />
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="td-main mono">{r.hold_tag_no}
                    {r.inspection_number && (
                      <div className="td-sub mono">{r.inspection_number}</div>)}
                  </td>
                  <td><span className="mono">{r.machine_code ?? '—'}</span>
                    <div className="td-sub mono">{r.part_number ?? '—'}
                      {r.revision_code ? ` · ${formatRevisionLabel(r.revision_code)}` : ''}</div></td>
                  <td className="mono">{r.batch_lot}</td>
                  <td className="num">{r.qty_remaining} {r.qty_unit}
                    <div className="td-sub">of {r.qty_initial}</div></td>
                  <td>{r.current_location}</td>
                  <td><span className={`pill ${statusPillClass(r.status)}`}>
                    <i className="pill-dot" />{statusLabel(r.status)}</span></td>
                  <td>{r.held_by_name ?? '—'}
                    <div className="td-sub">{fmtDate(r.created_at)}</div></td>
                  <td className="num">{r.age_hours != null
                    ? `${Math.floor(r.age_hours)}h` : '—'}
                    {r.aging_over_24h && (
                      <span className="pill pill-warn age-pill">
                        <i className="pill-dot" />&gt;24h</span>)}
                  </td>
                  <td><div className="row-actions">
                    <button type="button" className="btn btn-sm"
                      onClick={() => setDetailId(r.id)}>Ledger</button>
                    {r.is_open && !r.ncr_id && canManageNcr(user) && (
                      <button type="button" className="btn btn-sm"
                        onClick={() => navigate(
                          `/ncr?quarantine_id=${r.id}&problem=${encodeURIComponent(
                            `Quarantine hold ${r.hold_tag_no}: ${r.reason}`)}`)}>
                        Raise NCR</button>)}
                    <button type="button" className="btn btn-sm"
                      onClick={() => printTag(r)}>
                      <Icon name="download" size={14} /> Tag</button>
                    {r.is_open && canMoveHold(user) && (
                      <button type="button" className="btn btn-sm"
                        onClick={() => {
                          setMoveForm({ to_location: '', remarks: '' });
                          moveEventId.current = newEventId();
                          setMoveFor(r);
                        }}>Move</button>)}
                    {canDisposeRecord(user?.id, r, releaseAllowed) && (
                      <button type="button" className="btn btn-sm btn-primary"
                        onClick={() => {
                          setDisposeForm({ disposition: 'RELEASE',
                            qty: '', remarks: '' });
                          disposeEventId.current = newEventId();
                          setDisposeFor(r);
                        }}>Dispose</button>)}
                    {r.is_open && releaseAllowed
                      && r.held_by === user?.id && (
                      <span className="small muted"
                        title="Four-eyes: another QE/QM must dispose your hold">
                        Four-eyes</span>)}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {creating && (
        <Modal title="Create quarantine hold" onClose={() => setCreating(false)}>
          <form onSubmit={submitCreate}>
            <div className="form-grid">
              {(machines.isLoading || parts.isLoading) && <SkeletonRows rows={2} />}
              {machines.isError && <ErrorState error={machines.error} onRetry={() => machines.refetch()} />}
              {parts.isError && <ErrorState error={parts.error} onRetry={() => parts.refetch()} />}
              <div className="field"><label htmlFor="hold-machine">Machine</label>
                <select id="hold-machine" className="input" value={form.machine_id}
                  onChange={(e) => setForm({ ...form, machine_id: e.target.value })}>
                  <option value="">Select machine…</option>
                  {(machines.data?.data ?? []).map((m) => (
                    <option key={m.id} value={m.id}>{m.code} — {cleanMachineDisplayName(m.name, m.code).name}</option>))}
                </select></div>
              <div className="field"><label htmlFor="hold-part">Part</label>
                <select id="hold-part" className="input" value={form.part_id}
                  onChange={(e) => setForm({ ...form, part_id: e.target.value })}>
                  <option value="">Select part…</option>
                  {(parts.data?.data ?? []).map((p) => (
                    <option key={p.id} value={p.id}>{p.part_number} — {cleanPartDisplayName(p.name).name}</option>))}
                </select></div>
              <div className="field"><label htmlFor="hold-batch">Batch / lot (mandatory)</label>
                <input id="hold-batch" className="input mono" maxLength={128}
                  value={form.batch_lot}
                  onChange={(e) => setForm({ ...form, batch_lot: e.target.value })} /></div>
              <div className="field"><label htmlFor="hold-qty">Quantity held</label>
                <input id="hold-qty" className="input" type="number" min="0"
                  step="any" value={form.qty_initial}
                  onChange={(e) => setForm({ ...form, qty_initial: e.target.value })} /></div>
              <div className="field"><label htmlFor="hold-unit">Unit</label>
                <select id="hold-unit" className="input" value={form.qty_unit}
                  onChange={(e) => setForm({ ...form, qty_unit: e.target.value })}>
                  <option>PCS</option><option>KG</option><option>BIN</option>
                </select></div>
              <div className="field"><label htmlFor="hold-location">Quarantine location</label>
                <input id="hold-location" className="input" maxLength={255}
                  placeholder="e.g. Red Cage B2" value={form.current_location}
                  onChange={(e) => setForm({ ...form, current_location: e.target.value })} /></div>
              <div className="field full"><label htmlFor="hold-reason">Reason</label>
                <textarea id="hold-reason" className="input" maxLength={2000}
                  value={form.reason}
                  onChange={(e) => setForm({ ...form, reason: e.target.value })} /></div>
            </div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={create.isPending}>Place on hold</button>
              <button type="button" className="btn"
                onClick={() => setCreating(false)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}

      {detailId && (
        <Modal title={detail.data
          ? `${detail.data.hold_tag_no} — custody ledger` : 'Hold detail'}
          onClose={() => setDetailId(null)} wide>
          {detail.isLoading ? <SkeletonRows rows={4} />
            : detail.isError ? <ErrorState error={detail.error}
                onRetry={() => detail.refetch()} />
            : detail.data && (
              <>
                <p className="small muted" style={{ marginTop: 0 }}>
                  {detail.data.machine_code} · {detail.data.part_number}
                  {' · Batch/Lot '}<span className="mono">{detail.data.batch_lot}</span>
                  {' · '}{detail.data.qty_remaining}/{detail.data.qty_initial}
                  {' '}{detail.data.qty_unit} at {detail.data.current_location}
                </p>
                <p className="small"><b>Reason:</b> {detail.data.reason}</p>
                {(detail.data.movements ?? []).map((m) => (
                  <div className="mini-row" key={m.id}>
                    <span className="tag mono">{m.movement_type}</span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="small">
                        {m.from_location ?? '—'} → {m.to_location ?? '—'}
                        {' · Δ '}<span className="num">{m.qty_delta}</span>
                        {' · after '}<span className="num">{m.qty_after}</span>
                      </div>
                      <div className="small muted">
                        {m.performed_by_name ?? '—'} · {fmtDate(m.created_at)}
                        {m.remarks ? ` · ${m.remarks}` : ''}
                      </div>
                    </div>
                  </div>
                ))}
              </>
            )}
        </Modal>
      )}

      {moveFor && (
        <Modal title={`Move ${moveFor.hold_tag_no}`}
          onClose={() => setMoveFor(null)}>
          <form onSubmit={(e) => {
            e.preventDefault();
            if (!moveForm.to_location.trim()) {
              toast('error', 'New location is required'); return;
            }
            move.mutate();
          }}>
            <div className="field"><label htmlFor="move-to">New location</label>
              <input id="move-to" className="input" maxLength={255}
                placeholder="e.g. Red Cage B3" value={moveForm.to_location}
                onChange={(e) => setMoveForm(
                  { ...moveForm, to_location: e.target.value })} /></div>
            <div className="field"><label htmlFor="move-remarks">Remarks</label>
              <textarea id="move-remarks" className="input" maxLength={2000}
                value={moveForm.remarks}
                onChange={(e) => setMoveForm(
                  { ...moveForm, remarks: e.target.value })} /></div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={move.isPending}>Move hold</button>
              <button type="button" className="btn"
                onClick={() => setMoveFor(null)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}

      {disposeFor && (
        <Modal title={`Dispose ${disposeFor.hold_tag_no}`}
          onClose={() => setDisposeFor(null)}>
          <form onSubmit={submitDispose}>
            <p className="small muted" style={{ marginTop: 0 }}>
              {disposeFor.qty_remaining} {disposeFor.qty_unit} remaining ·
              batch/lot <span className="mono">{disposeFor.batch_lot}</span>.
              Four-eyes: you did not create this hold.
            </p>
            <div className="field"><label htmlFor="dispose-kind">Disposition</label>
              <select id="dispose-kind" className="input"
                value={disposeForm.disposition}
                onChange={(e) => setDisposeForm({ ...disposeForm,
                  disposition: e.target.value as Disposition })}>
                {DISPOSITIONS.map((d) => (
                  <option key={d} value={d}>{dispositionLabel(d)}</option>))}
              </select></div>
            <div className="field"><label htmlFor="dispose-qty">
              Quantity {disposeForm.disposition === 'PARTIAL_RELEASE'
                ? '(required, less than remaining)'
                : '(blank = all remaining)'}</label>
              <input id="dispose-qty" className="input" type="number"
                min="0" step="any" value={disposeForm.qty}
                onChange={(e) => setDisposeForm(
                  { ...disposeForm, qty: e.target.value })} /></div>
            <div className="field"><label htmlFor="dispose-remarks">
              Remarks (mandatory)</label>
              <textarea id="dispose-remarks" className="input"
                maxLength={2000} value={disposeForm.remarks}
                onChange={(e) => setDisposeForm(
                  { ...disposeForm, remarks: e.target.value })} /></div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={dispose.isPending}>Confirm disposition</button>
              <button type="button" className="btn"
                onClick={() => setDisposeFor(null)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
