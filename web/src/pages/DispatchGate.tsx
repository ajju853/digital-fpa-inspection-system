import { useRef, useState, type FormEvent } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient }
  from '@tanstack/react-query';
import { api, downloadBlob } from '../api';
import { useAuth } from '../auth';
import { canVerifyDispatch, canWaiveDispatch } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows,
  errText, fmtDate, useDebouncedValue, useToast,
} from '../ui';
import {
  STATUS_FILTERS, closeDispatchSession, createDispatchSession,
  downloadDispatchPdf, fetchDispatchSession, fetchDispatchSessions,
  fmtQty, gatePill, parseCustomerLabel, scanDispatchBox,
  sessionsToCsv, statusLabel, statusPillClass, validateSession,
  validateWaiver, verdictPillClass, waiveDispatchScan,
  type DispatchScan, type DispatchSession,
} from '../dispatch';

interface PartRow {
  id: string; part_number: string; name: string;
  revisions?: { id: string; revision_code: string;
    is_current?: boolean }[];
}

function newEventId(): string {
  return globalThis.crypto?.randomUUID?.()
    ?? `evt-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function GatePills({ session }: { session: DispatchSession }) {
  const pills = [
    gatePill('FPA', session.pills.fpa),
    gatePill('QTY', session.pills.qty),
    gatePill('LABEL', session.pills.label),
    gatePill('HOLD', session.pills.hold),
  ];
  return (
    <div className="row-actions" style={{ flexWrap: 'wrap' }}>
      {pills.map((p) => (
        <span key={p.text} className={`pill ${p.cls}`}>
          <i className="pill-dot" />{p.text}
        </span>
      ))}
    </div>
  );
}

export default function DispatchGate() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [status, setStatus] = useState<string>('ALL');
  const [dock, setDock] = useState('');
  const [search, setSearch] = useState('');
  const [creating, setCreating] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [waiveFor, setWaiveFor] = useState<DispatchScan | null>(null);
  const [form, setForm] = useState({
    customer_name: '', dock_code: '', expected_part_id: '',
    expected_revision_id: '', expected_qty: '',
  });
  const [scanForm, setScanForm] = useState({
    internal_lot_code: '', customer_label_raw: '',
  });
  const scanEventId = useRef(newEventId());
  const [waiveForm, setWaiveForm] = useState({ reason: '',
    expires_at: '' });
  const debouncedSearch = useDebouncedValue(search.trim());
  const debouncedDock = useDebouncedValue(dock.trim());

  const list = useQuery({
    queryKey: ['dispatch', status, debouncedDock, debouncedSearch],
    queryFn: () => fetchDispatchSessions({
      status: status === 'ALL' ? undefined : status,
      dock_code: debouncedDock || undefined,
      q: debouncedSearch || undefined,
    }),
    placeholderData: keepPreviousData,
  });
  const detail = useQuery({
    queryKey: ['dispatch-detail', detailId],
    queryFn: () => fetchDispatchSession(detailId!),
    enabled: !!detailId,
  });
  const parts = useQuery({
    queryKey: ['dispatch-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200'),
    enabled: creating,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['dispatch'] });
    qc.invalidateQueries({ queryKey: ['dispatch-detail'] });
  };
  const create = useMutation({
    mutationFn: () => createDispatchSession({
      customer_name: form.customer_name.trim(),
      dock_code: form.dock_code.trim(),
      expected_part_id: form.expected_part_id,
      expected_revision_id: form.expected_revision_id,
      expected_qty: Number(form.expected_qty),
    }),
    onSuccess: (s) => {
      toast('success', `${s.dispatch_no} picklist created`);
      setCreating(false); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const scan = useMutation({
    mutationFn: () => scanDispatchBox(detailId!, {
      client_event_id: scanEventId.current,
      internal_lot_code: scanForm.internal_lot_code.trim(),
      customer_label_raw: scanForm.customer_label_raw.trim(),
    }),
    onSuccess: (r) => {
      scanEventId.current = newEventId();
      if (r.verdict === 'OK') {
        toast('success', 'DISPATCH OK — box cleared');
      } else {
        toast('error', `HARD BLOCK — ${r.blocking_reasons[0]?.message
          ?? 'see scan register'}`);
      }
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const waive = useMutation({
    mutationFn: () => waiveDispatchScan(waiveFor!.id, {
      reason: waiveForm.reason.trim(),
      expires_at: new Date(waiveForm.expires_at).toISOString(),
    }),
    onSuccess: () => {
      toast('success', 'Waiver recorded (QM, four-eyes)');
      setWaiveFor(null); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const close = useMutation({
    mutationFn: (id: string) => closeDispatchSession(id),
    onSuccess: (s) => {
      toast('success', `${s.dispatch_no} closed`);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    const first = Object.values(validateSession(form))[0];
    if (first) { toast('error', first); return; }
    create.mutate();
  };
  const submitWaive = (e: FormEvent) => {
    e.preventDefault();
    const first = Object.values(
      validateWaiver(waiveForm.reason, waiveForm.expires_at))[0];
    if (first) { toast('error', first); return; }
    waive.mutate();
  };
  const printPdf = async (session: DispatchSession) => {
    try {
      const { blob, filename } = await downloadDispatchPdf(session.id);
      downloadBlob(blob, filename
        ?? `dispatch-${session.dispatch_no}.pdf`);
    } catch (err) { toast('error', errText(err)); }
  };
  const exportCsv = () => {
    const blob = new Blob([sessionsToCsv(rows)],
      { type: 'text/csv;charset=utf-8' });
    downloadBlob(blob, 'dispatch-register.csv');
  };

  const summary = list.data?.summary;
  const rows = list.data?.data ?? [];
  const verifyAllowed = canVerifyDispatch(user);
  const waiveAllowed = canWaiveDispatch(user);
  const selectedPart = (parts.data?.data ?? [])
    .find((p) => p.id === form.expected_part_id);
  const preview = parseCustomerLabel(scanForm.customer_label_raw);

  return (
    <>
      <PageHead title="Dispatch & Label Verification Gate"
        sub="Fail-closed 3-way check — label vs picklist, FPA validity, quarantine holds"
        actions={(
          <div className="row-actions">
            <button type="button" className="btn" onClick={exportCsv}
              disabled={rows.length === 0}>
              <Icon name="download" size={15} /> CSV
            </button>
            {verifyAllowed && (
              <button type="button" className="btn btn-primary"
                onClick={() => setCreating(true)}>
                <Icon name="plus" size={15} /> New shipment
              </button>)}
          </div>)} />

      <div className="kpi-grid">
        {[
          ['Open shipments', summary?.open, 'barcode'],
          ['Verified', summary?.verified, 'checkCircle'],
          ['Blocked', summary?.blocked, 'alertTriangle'],
          ['Scans blocked', summary?.scans_blocked, 'shield'],
        ].map(([label, value, icon]) => (
          <div className="kpi" key={label as string}>
            <div className="kpi-icon">
              <Icon name={icon as string} size={20} /></div>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value num">
              {value === undefined ? 'No Data'
                : fmtQty(value as number)}</div>
          </div>
        ))}
      </div>

      <div className="toolbar">
        <div className="chip-row" role="group" aria-label="Status">
          {STATUS_FILTERS.map((s) => (
            <button type="button" key={s} aria-pressed={status === s}
              className={`chip ${status === s ? 'active' : ''}`}
              onClick={() => setStatus(s)}>
              {s === 'ALL' ? 'All' : statusLabel(s)}
            </button>
          ))}
        </div>
        <div className="search-box" style={{ maxWidth: 180 }}>
          <input className="input" placeholder="Dock code…"
            aria-label="Filter by dock" value={dock}
            onChange={(e) => setDock(e.target.value)} />
        </div>
        <div className="search-box grow"
          style={{ maxWidth: 320, marginLeft: 'auto' }}>
          <input className="input"
            placeholder="Search dispatch no, customer, dock…"
            aria-label="Search shipments" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>

      {list.isLoading ? <SkeletonRows rows={6} />
        : list.isError ? <ErrorState error={list.error}
            onRetry={() => list.refetch()} />
        : rows.length === 0 ? (
          <EmptyState icon="barcode" title="No dispatch sessions"
            hint="Create a shipment picklist, then scan each box at the dock. No scan yet means No Data — never a fake pass." />)
        : (
          <div className="table-wrap"><table style={{ minWidth: 1080 }}>
            <thead><tr>
              <th>Dispatch</th><th>Customer / Dock</th>
              <th>Expected</th><th>Qty cleared</th><th>Gate</th>
              <th>Status</th><th aria-label="Actions" />
            </tr></thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id}>
                  <td className="td-main mono">{s.dispatch_no}
                    {s.is_demo && (
                      <span className="pill pill-warn">
                        <i className="pill-dot" />DEMO</span>)}
                    <div className="td-sub">{fmtDate(s.created_at)}</div>
                  </td>
                  <td>{s.customer_name}
                    <div className="td-sub mono">{s.dock_code}</div></td>
                  <td className="mono">{s.expected_part_number ?? '—'}
                    <div className="td-sub">
                      {s.expected_revision_code ?? '—'}</div></td>
                  <td className="num">{fmtQty(s.cleared_qty)}
                    <div className="td-sub">
                      of {fmtQty(s.expected_qty)}</div></td>
                  <td><GatePills session={s} /></td>
                  <td><span className={
                    `pill ${statusPillClass(s.status)}`}>
                    <i className="pill-dot" />
                    {statusLabel(s.status)}</span></td>
                  <td><div className="row-actions">
                    <button type="button" className="btn btn-sm"
                      onClick={() => setDetailId(s.id)}>
                      Register</button>
                    <button type="button" className="btn btn-sm"
                      onClick={() => printPdf(s)}>
                      <Icon name="download" size={14} /> PDF</button>
                    {verifyAllowed && s.status !== 'CLOSED' && (
                      <button type="button"
                        className="btn btn-sm btn-primary"
                        disabled={close.isPending}
                        onClick={() => close.mutate(s.id)}>
                        Close</button>)}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {creating && (
        <Modal title="New dispatch shipment"
          onClose={() => setCreating(false)}>
          <form onSubmit={submitCreate}>
            <div className="form-grid">
              {parts.isLoading && <SkeletonRows rows={2} />}
              {parts.isError && <ErrorState error={parts.error}
                onRetry={() => parts.refetch()} />}
              <div className="field">
                <label htmlFor="dsp-customer">Customer</label>
                <input id="dsp-customer" className="input"
                  maxLength={255} value={form.customer_name}
                  onChange={(e) => setForm({ ...form,
                    customer_name: e.target.value })} /></div>
              <div className="field">
                <label htmlFor="dsp-dock">Dock code</label>
                <input id="dsp-dock" className="input mono"
                  maxLength={64} value={form.dock_code}
                  onChange={(e) => setForm({ ...form,
                    dock_code: e.target.value })} /></div>
              <div className="field">
                <label htmlFor="dsp-part">Expected part</label>
                <select id="dsp-part" className="input"
                  value={form.expected_part_id}
                  onChange={(e) => {
                    const part = (parts.data?.data ?? [])
                      .find((p) => p.id === e.target.value);
                    const current = (part?.revisions ?? [])
                      .find((r) => r.is_current);
                    setForm({ ...form,
                      expected_part_id: e.target.value,
                      expected_revision_id: current?.id ?? '' });
                  }}>
                  <option value="">Select part…</option>
                  {(parts.data?.data ?? []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.part_number} — {p.name}</option>))}
                </select></div>
              <div className="field">
                <label htmlFor="dsp-rev">Expected revision</label>
                <select id="dsp-rev" className="input"
                  value={form.expected_revision_id}
                  onChange={(e) => setForm({ ...form,
                    expected_revision_id: e.target.value })}>
                  <option value="">Select revision…</option>
                  {(selectedPart?.revisions ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.revision_code}
                      {r.is_current ? ' (current)' : ''}</option>))}
                </select></div>
              <div className="field">
                <label htmlFor="dsp-qty">Expected qty</label>
                <input id="dsp-qty" className="input num" type="number"
                  min="1" step="1" value={form.expected_qty}
                  onChange={(e) => setForm({ ...form,
                    expected_qty: e.target.value })} /></div>
            </div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={create.isPending}>Create picklist</button>
              <button type="button" className="btn"
                onClick={() => setCreating(false)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}

      {detailId && (
        <Modal wide title={detail.data
          ? `${detail.data.dispatch_no} — dock register`
          : 'Dispatch detail'}
          onClose={() => setDetailId(null)}>
          {detail.isLoading ? <SkeletonRows rows={4} />
            : detail.isError ? <ErrorState error={detail.error}
                onRetry={() => detail.refetch()} />
            : detail.data && (
              <>
                <p className="small muted">
                  {detail.data.customer_name} · {detail.data.dock_code}
                  {' · '}{detail.data.expected_part_number}{' '}
                  {detail.data.expected_revision_code} · cleared{' '}
                  <span className="num">
                    {fmtQty(detail.data.cleared_qty)} /{' '}
                    {fmtQty(detail.data.expected_qty)}</span>
                  {detail.data.is_demo && (
                    <span className="pill pill-warn">
                      <i className="pill-dot" />DEMO</span>)}
                </p>
                <GatePills session={detail.data} />
                {verifyAllowed && detail.data.status !== 'CLOSED' && (
                  <form style={{ marginTop: 16 }} onSubmit={(e) => {
                    e.preventDefault(); scan.mutate();
                  }}>
                    <div className="form-grid">
                      <div className="field">
                        <label htmlFor="dsp-lot">Internal lot code</label>
                        <input id="dsp-lot" className="input mono"
                          maxLength={128}
                          value={scanForm.internal_lot_code}
                          onChange={(e) => setScanForm({ ...scanForm,
                            internal_lot_code: e.target.value })} />
                      </div>
                      <div className="field">
                        <label htmlFor="dsp-label">
                          Customer label (PART|REV|QTY)</label>
                        <input id="dsp-label" className="input mono"
                          maxLength={2000}
                          value={scanForm.customer_label_raw}
                          onChange={(e) => setScanForm({ ...scanForm,
                            customer_label_raw: e.target.value })} />
                        <div className="td-sub mono">
                          Parsed: {preview.part_no ?? '—'} /{' '}
                          {preview.rev ?? '—'} x{' '}
                          {preview.qty ?? '—'} (server decides)
                        </div>
                      </div>
                    </div>
                    <div className="row-actions"
                      style={{ marginTop: 12 }}>
                      <button type="submit" className="btn btn-primary"
                        disabled={scan.isPending}>
                        Verify box (fail-closed)</button>
                    </div>
                  </form>
                )}
                <div className="table-wrap" style={{ marginTop: 16 }}>
                  <table style={{ minWidth: 760 }}>
                    <thead><tr>
                      <th>Verdict</th><th>Lot / Label</th>
                      <th>Reasons</th><th>Scanned</th>
                      <th aria-label="Actions" />
                    </tr></thead>
                    <tbody>
                      {detail.data.scans.length === 0 && (
                        <tr><td colSpan={5}>No Data — no scans yet.
                          </td></tr>)}
                      {detail.data.scans.map((s) => (
                        <tr key={s.id}>
                          <td><span className={
                            `pill ${verdictPillClass(s.verdict)}`}>
                            <i className="pill-dot" />{s.verdict}
                            </span></td>
                          <td className="mono">{s.internal_lot_code}
                            <div className="td-sub mono">
                              {s.parsed_part_no ?? '—'} /{' '}
                              {s.parsed_rev ?? '—'} x{' '}
                              {s.parsed_qty ?? '—'}</div></td>
                          <td>{s.blocking_reasons.length === 0
                            ? '—'
                            : s.blocking_reasons.map((r) => (
                              <div key={r.code} className="small">
                                <b className="mono">{r.code}</b>:{' '}
                                {r.message}</div>))}
                            {s.waiver && (
                              <div className="small">
                                Waived by {s.waiver.approved_by_name}
                                {' '}until {fmtDate(s.waiver.expires_at)}
                                {s.waiver.expired ? ' (expired)' : ''}
                                : {s.waiver.reason}</div>)}
                          </td>
                          <td>{s.scanned_by_name ?? '—'}
                            <div className="td-sub">
                              {fmtDate(s.scanned_at)}</div></td>
                          <td><div className="row-actions">
                            {waiveAllowed && s.verdict === 'BLOCK'
                              && detail.data!.status !== 'CLOSED' && (
                              <button type="button"
                                className="btn btn-sm"
                                onClick={() => {
                                  setWaiveForm({ reason: '',
                                    expires_at: '' });
                                  setWaiveFor(s);
                                }}>Waive (QM)</button>)}
                          </div></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
        </Modal>
      )}

      {waiveFor && (
        <Modal title="QM waiver — four-eyes"
          onClose={() => setWaiveFor(null)}>
          <form onSubmit={submitWaive}>
            <p className="small muted">
              Approver must differ from the scanner (
              {waiveFor.scanned_by_name ?? 'scanner'}). The exact
              blocking reasons stay on the register.
            </p>
            {waiveFor.blocking_reasons.map((r) => (
              <div key={r.code} className="small">
                <b className="mono">{r.code}</b>: {r.message}</div>
            ))}
            <div className="form-grid" style={{ marginTop: 12 }}>
              <div className="field full">
                <label htmlFor="dsp-waive-reason">
                  Reason (min 15 characters)</label>
                <textarea id="dsp-waive-reason" className="input"
                  maxLength={2000} value={waiveForm.reason}
                  onChange={(e) => setWaiveForm({ ...waiveForm,
                    reason: e.target.value })} /></div>
              <div className="field">
                <label htmlFor="dsp-waive-expiry">Expires at</label>
                <input id="dsp-waive-expiry" className="input"
                  type="datetime-local" value={waiveForm.expires_at}
                  onChange={(e) => setWaiveForm({ ...waiveForm,
                    expires_at: e.target.value })} /></div>
            </div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={waive.isPending}>Record waiver</button>
              <button type="button" className="btn"
                onClick={() => setWaiveFor(null)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
