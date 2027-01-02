import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery,
  useQueryClient } from '@tanstack/react-query';
import { api, downloadBlob } from '../api';
import { useAuth } from '../auth';
import { canApproveDebitNote, canManageComplaints }
  from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead,
  SkeletonRows, errText, fmtDate, useToast } from '../ui';
import {
  CHARGE_TYPES, SEVERITIES, SLA_LABELS, SLA_STAGES,
  approveDebitNote, canApproveDebitNote as fourEyesOk,
  closeComplaint, createComplaint, createDebitNote,
  fetchComplaint, fetchComplaints, fetchDebitPdf, formatInr,
  previewTotal, rejectDebitNote, setComplaintStatus, setErpRef,
  severityPill, slaBadge, submitDebitNote, validateDebitLines,
  type ChargeType, type Complaint, type DebitLineInput,
} from '../complaints';

interface PartRow { id: string; part_number: string; name: string }

const STATUS_FILTERS = ['ALL', 'OPEN', 'CONTAINED', 'CAPA',
  'CLOSED'] as const;

export default function Complaints() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [searchParams] = useSearchParams();
  const [status, setStatus] = useState<string>('ALL');
  const [search, setSearch] = useState('');
  const [detailId, setDetailId] = useState<string | null>(
    searchParams.get('id'));
  const [creating, setCreating] = useState(false);
  const [nowMs, setNowMs] = useState(Date.now());
  const [form, setForm] = useState({
    customer_name: '', part_id: '', affected_lot_code: '',
    reported_qty: '0', severity: 'HIGH', description: '',
  });
  const [lines, setLines] = useState<DebitLineInput[]>([
    { charge_type: 'SORTING', description: '', qty: 1,
      rate_inr: 0 }]);
  const [taxNote, setTaxNote] = useState(
    'GST as applicable in ERP');
  const [erpRef, setErpRefInput] = useState<Record<string, string>>(
    {});

  // Live SLA badges: re-render every 30s + refetch server state.
  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const list = useQuery({
    queryKey: ['complaints', status, search],
    queryFn: () => fetchComplaints({
      status: status === 'ALL' ? undefined : status,
      q: search.trim() || undefined }),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  });
  const detail = useQuery({
    queryKey: ['complaint-detail', detailId],
    queryFn: () => fetchComplaint(detailId!),
    enabled: !!detailId,
    refetchInterval: 60_000,
  });
  const parts = useQuery({
    queryKey: ['complaint-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200'),
    enabled: creating,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['complaints'] });
    qc.invalidateQueries({ queryKey: ['complaint-detail'] });
  };
  const run = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => invalidate(),
    onError: (e) => toast('error', errText(e)),
  });
  const act = (fn: () => Promise<unknown>, ok: string) =>
    run.mutateAsync(fn).then(() => toast('success', ok))
      .catch(() => {});
  const busy = run.isPending;
  const manage = canManageComplaints(user);
  const approvePerm = canApproveDebitNote(user);

  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    act(async () => {
      const created = await createComplaint({
        customer_name: form.customer_name.trim(),
        part_id: form.part_id,
        affected_lot_code: form.affected_lot_code.trim() || null,
        reported_qty: Number(form.reported_qty) || 0,
        severity: form.severity,
        description: form.description.trim(),
      });
      setCreating(false);
      setDetailId(created.id);
    }, 'Complaint logged — linked NCR created');
  };

  const submitDebit = (complaint: Complaint) => {
    const error = validateDebitLines(lines);
    if (error) { toast('error', error); return; }
    act(() => createDebitNote(complaint.id, taxNote, lines),
        'Debit note draft created (server total)');
  };

  const downloadPdf = async (id: string, dn: string) => {
    try {
      const { blob, filename } = await fetchDebitPdf(id);
      downloadBlob(blob, filename ?? `${dn}.pdf`);
    } catch (e) { toast('error', errText(e)); }
  };

  const rows = list.data?.data ?? [];
  const open = rows.filter((r) => r.status !== 'CLOSED').length;
  const overdue = rows.filter((r) => r.status !== 'CLOSED'
    && SLA_STAGES.some((s) => r.sla[s]?.overdue)).length;
  const pendingDebit = rows.flatMap((r) => r.debit_notes)
    .filter((d) => d.status === 'DRAFT' || d.status === 'REVIEW')
    .length;
  const d = detail.data;

  return (
    <div>
      <PageHead title="Customer Complaints & Debit Notes"
        sub="OEM 8D SLA (D3 24h · D4 7d · D6 14d · D8 30d IST) · linked NCR · QM four-eyes debit note"
        actions={manage ? (
          <button type="button" className="btn btn-primary"
            onClick={() => setCreating(true)}>
            <Icon name="plus" size={15} /> Log complaint
          </button>) : undefined} />

      <div className="kpi-grid">
        <div className="kpi"><div className="kpi-label">Open complaints</div>
          <div className="kpi-value">{list.isLoading ? '—' : open}</div>
          <div className="kpi-sub">of {list.data?.total ?? 'No Data'} shown</div></div>
        <div className="kpi"><div className="kpi-label">SLA overdue</div>
          <div className="kpi-value">{list.isLoading ? '—' : overdue}</div>
          <div className="kpi-sub">any D3/D4/D6/D8 breached</div></div>
        <div className="kpi"><div className="kpi-label">Debit notes pending</div>
          <div className="kpi-value">{list.isLoading ? '—' : pendingDebit}</div>
          <div className="kpi-sub">draft / in review</div></div>
        <div className="kpi"><div className="kpi-label">Accounting boundary</div>
          <div className="kpi-sub" style={{ marginTop: 8 }}>
            Quality claim + QM sign-off only. GST / IRN / GL stay
            in ERP — link via erp_ref_no.</div></div>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <div className="row-actions" style={{ flexWrap: 'wrap' }}>
          {STATUS_FILTERS.map((s) => (
            <button key={s} type="button" disabled={busy}
              className={`btn btn-sm${status === s ? ' btn-primary' : ''}`}
              onClick={() => setStatus(s)}>{s}</button>
          ))}
          <input className="input" style={{ maxWidth: 320 }}
            placeholder="Search CC no, customer, lot…"
            value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>

      {list.isLoading && <SkeletonRows rows={5} />}
      {list.isError && <ErrorState error={list.error}
        onRetry={() => list.refetch()} />}
      {!list.isLoading && !list.isError && rows.length === 0 && (
        <EmptyState icon="alertTriangle" title="No complaints"
          hint="Customer complaints logged by QE/QM appear here with live SLA badges." />)}

      {rows.length > 0 && (
        <div className="table-wrap" style={{ marginBottom: 18 }}>
          <table className="table">
            <thead><tr>
              <th>Complaint</th><th>Customer / Part / Lot</th>
              <th>Severity</th><th>SLA (live)</th><th>Linked NCR</th>
              <th>Debit note</th><th>Status</th><th />
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><b>{r.complaint_no}</b><br />
                    <span className="muted">{fmtDate(r.created_at)}</span></td>
                  <td>{r.customer_name}<br />
                    <span className="muted">
                      {r.part_number ?? 'No Data'} · lot{' '}
                      {r.affected_lot_code ?? 'No Data'} · qty{' '}
                      {r.reported_qty.toLocaleString('en-IN')}
                    </span></td>
                  <td><span className={`pill ${severityPill(r.severity)}`}>
                    {r.severity}</span><br />
                    <span className="muted">{r.discipline}</span></td>
                  <td>{SLA_STAGES.map((stage) => {
                    const badge = slaBadge(stage, r.sla[stage],
                      r.status, nowMs);
                    return (
                      <span key={stage}
                        className={`pill ${badge.pill}`}
                        title={`${SLA_LABELS[stage]} due ${r.sla[stage]?.due_at_ist ?? 'No Data'}`}
                        style={{ marginRight: 4, marginBottom: 4 }}>
                        {badge.label}</span>);
                  })}</td>
                  <td>{r.ncr_id ? (
                    <Link className="pill pill-info"
                      to={`/ncr?id=${r.ncr_id}`}>
                      {r.ncr_number} · {r.ncr_stage}
                    </Link>) : 'No Data'}</td>
                  <td>{r.debit_notes.length
                    ? r.debit_notes.map((n) => (
                      <div key={n.id}>{n.dn_number} · {n.status}<br />
                        <b>{formatInr(n.total_inr)}</b></div>))
                    : <span className="muted">No Data</span>}</td>
                  <td><span className="pill pill-muted">
                    {r.status}</span></td>
                  <td><button type="button" className="btn btn-sm"
                    onClick={() => setDetailId(r.id)}>Open</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {detailId && detail.isLoading && <SkeletonRows rows={4} />}
      {d && (
        <div className="card">
          <div className="card-head">
            <div>
              <h2>{d.complaint_no} — {d.customer_name}</h2>
              <div className="sub">{d.description}</div>
            </div>
            <div className="right row-actions">
              {d.ncr_id && (
                <Link className="btn btn-sm"
                  to={`/ncr?id=${d.ncr_id}`}>
                  Open {d.ncr_number} (8D)</Link>)}
              {manage && d.status === 'OPEN' && (
                <button type="button" className="btn btn-sm"
                  disabled={busy}
                  onClick={() => act(
                    () => setComplaintStatus(d.id, 'CONTAINED'),
                    'Marked CONTAINED (D3)')}>Mark contained</button>)}
              {manage && d.status === 'CONTAINED' && (
                <button type="button" className="btn btn-sm"
                  disabled={busy}
                  onClick={() => act(
                    () => setComplaintStatus(d.id, 'CAPA'),
                    'Marked CAPA')}>Mark CAPA</button>)}
              {manage && d.status !== 'CLOSED' && (
                <button type="button" className="btn btn-sm btn-primary"
                  disabled={busy}
                  onClick={() => act(
                    () => closeComplaint(d.id, ''),
                    'Complaint closed (D8)')}>Close (D8)</button>)}
            </div>
          </div>
          <p className="muted">
            Part {d.part_number ?? 'No Data'} · lot{' '}
            {d.affected_lot_code ?? 'No Data'} · reported{' '}
            {d.reported_qty.toLocaleString('en-IN')} · effectiveness{' '}
            {d.effectiveness_status ?? 'No Data'} · evidence files{' '}
            {d.evidence_count}
          </p>
          {(d.close_blockers ?? []).length > 0
            && d.status !== 'CLOSED' && (
            <p role="alert">Close blocked: {(d.close_blockers ?? [])
              .join(' · ')}</p>)}

          <h3>Debit notes</h3>
          {d.debit_notes.length === 0 && (
            <p className="muted">No debit note yet — No Data.</p>)}
          {d.debit_notes.map((note) => (
            <div key={note.id} className="card"
              style={{ marginBottom: 12 }}>
              <b>{note.dn_number}</b> · {note.status} ·{' '}
              <b>{formatInr(note.total_inr)}</b>
              <span className="muted">
                {' '}· by {note.creator_name ?? 'No Data'}
                {note.approver_name
                  ? ` · approved by ${note.approver_name}` : ''}
                {' '}· ERP ref {note.erp_ref_no ?? 'pending'}
              </span>
              <ul>
                {note.lines.map((ln) => (
                  <li key={ln.id}>{ln.charge_type} —{' '}
                    {ln.description}: {ln.qty} ×{' '}
                    {formatInr(ln.rate_inr)} ={' '}
                    {formatInr(ln.amount_inr)}</li>
                ))}
              </ul>
              <div className="row-actions" style={{ flexWrap: 'wrap' }}>
                {manage && note.status === 'DRAFT' && (
                  <button type="button" className="btn btn-sm"
                    disabled={busy}
                    onClick={() => act(
                      () => submitDebitNote(note.id),
                      'Submitted for QM review')}>
                    Submit for review</button>)}
                {fourEyesOk(user?.id, approvePerm, note) && (
                  <>
                    <button type="button"
                      className="btn btn-sm btn-primary"
                      disabled={busy}
                      onClick={() => act(
                        () => approveDebitNote(note.id),
                        'Debit note approved (QM four-eyes)')}>
                      Approve (QM)</button>
                    <button type="button" className="btn btn-sm"
                      disabled={busy}
                      onClick={() => act(
                        () => rejectDebitNote(note.id, ''),
                        'Debit note rejected')}>Reject</button>
                  </>)}
                {approvePerm && note.created_by === user?.id
                  && (note.status === 'DRAFT'
                    || note.status === 'REVIEW') && (
                  <span className="muted">
                    Four-eyes: creator cannot approve own note.
                  </span>)}
                {note.status === 'APPROVED' && (
                  <button type="button" className="btn btn-sm"
                    onClick={() => downloadPdf(note.id,
                      note.dn_number)}>
                    Download signed PDF</button>)}
                {manage && note.status === 'APPROVED' && (
                  <>
                    <input className="input" style={{ maxWidth: 220 }}
                      placeholder="erp_ref_no (Tally/SAP)"
                      value={erpRef[note.id] ?? ''}
                      onChange={(e) => setErpRefInput({
                        ...erpRef, [note.id]: e.target.value })} />
                    <button type="button" className="btn btn-sm"
                      disabled={busy || !(erpRef[note.id] ?? '').trim()}
                      onClick={() => act(
                        () => setErpRef(note.id,
                          erpRef[note.id].trim()),
                        'ERP reference saved')}>Save ERP ref</button>
                  </>)}
              </div>
            </div>
          ))}

          {manage && (
            <>
              <h3>Debit Note line builder</h3>
              <p className="muted">
                Preview total {formatInr(previewTotal(lines))} —
                server recomputes; client total is never trusted.
              </p>
              {lines.map((ln, idx) => (
                <div key={idx} className="row-actions"
                  style={{ flexWrap: 'wrap', marginBottom: 8 }}>
                  <select className="input" style={{ maxWidth: 170 }}
                    aria-label="Charge type" value={ln.charge_type}
                    onChange={(e) => setLines(lines.map((x, i) =>
                      i === idx ? { ...x, charge_type:
                        e.target.value as ChargeType } : x))}>
                    {CHARGE_TYPES.map((c) => (
                      <option key={c} value={c}>{c}</option>))}
                  </select>
                  <input className="input" style={{ maxWidth: 300 }}
                    placeholder="Description" value={ln.description}
                    onChange={(e) => setLines(lines.map((x, i) =>
                      i === idx ? { ...x,
                        description: e.target.value } : x))} />
                  <input className="input" style={{ maxWidth: 110 }}
                    type="number" min="0" step="any"
                    aria-label="Qty" value={ln.qty}
                    onChange={(e) => setLines(lines.map((x, i) =>
                      i === idx ? { ...x,
                        qty: Number(e.target.value) } : x))} />
                  <input className="input" style={{ maxWidth: 140 }}
                    type="number" min="0" step="any"
                    aria-label="Rate INR" value={ln.rate_inr}
                    onChange={(e) => setLines(lines.map((x, i) =>
                      i === idx ? { ...x,
                        rate_inr: Number(e.target.value) } : x))} />
                  <span>{formatInr((Number(ln.qty) || 0)
                    * (Number(ln.rate_inr) || 0))}</span>
                  <button type="button" className="btn btn-sm"
                    disabled={lines.length === 1}
                    onClick={() => setLines(
                      lines.filter((_, i) => i !== idx))}>
                    Remove</button>
                </div>
              ))}
              <div className="row-actions" style={{ flexWrap: 'wrap' }}>
                <button type="button" className="btn btn-sm"
                  onClick={() => setLines([...lines, {
                    charge_type: 'FREIGHT', description: '',
                    qty: 1, rate_inr: 0 }])}>Add line</button>
                <input className="input" style={{ maxWidth: 300 }}
                  placeholder="Tax note (ERP owns GST/IRN)"
                  value={taxNote}
                  onChange={(e) => setTaxNote(e.target.value)} />
                <button type="button" className="btn btn-primary"
                  disabled={busy} onClick={() => submitDebit(d)}>
                  Create debit note draft</button>
              </div>
            </>
          )}
        </div>
      )}

      {creating && (
        <Modal title="Log customer complaint"
          onClose={() => setCreating(false)}>
          <form onSubmit={submitCreate}>
            <label>Customer (OEM / Tier-1)
              <input className="input" required maxLength={255}
                value={form.customer_name}
                onChange={(e) => setForm({ ...form,
                  customer_name: e.target.value })} /></label>
            <label>Part
              <select className="input" required value={form.part_id}
                onChange={(e) => setForm({ ...form,
                  part_id: e.target.value })}>
                <option value="">Select part…</option>
                {(parts.data?.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.part_number} — {p.name}</option>))}
              </select></label>
            <label>Affected lot code
              <input className="input" maxLength={128}
                value={form.affected_lot_code}
                onChange={(e) => setForm({ ...form,
                  affected_lot_code: e.target.value })} /></label>
            <label>Reported NG qty
              <input className="input" type="number" min="0"
                value={form.reported_qty}
                onChange={(e) => setForm({ ...form,
                  reported_qty: e.target.value })} /></label>
            <label>Severity (HIGH/CRITICAL → full 8D)
              <select className="input" value={form.severity}
                onChange={(e) => setForm({ ...form,
                  severity: e.target.value })}>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>{s}</option>))}
              </select></label>
            <label>Problem description
              <textarea className="input" required maxLength={4000}
                value={form.description}
                onChange={(e) => setForm({ ...form,
                  description: e.target.value })} /></label>
            <div className="row-actions">
              <button type="submit" className="btn btn-primary"
                disabled={busy}>Log + create linked NCR</button>
              <button type="button" className="btn"
                onClick={() => setCreating(false)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
