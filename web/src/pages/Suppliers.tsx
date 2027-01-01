import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { downloadBlob } from '../api';
import { useAuth } from '../auth';
import {
  canApproveVendor, canManageSuppliers, canReceiveGrn,
} from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows,
  TruncationBanner, errText, fmtDate, useDebouncedValue, useToast,
} from '../ui';
import {
  CATEGORY_LABELS, MATERIAL_CATEGORIES, MODE_LABELS,
  STATUS_LABELS, SUPPLIER_STATUSES, addMaterial, aslInspectionModes,
  aslStatuses,
  createGrn, createSupplier, downloadLotLabel, fetchGrns,
  fetchPartOptions, fetchSupplier, fetchSuppliers, setSupplierStatus,
  fmtMetric, statusPillClass, suspendMaterial, tierLabel,
  tierPillClass, updateSupplier,
  uploadCoa,
  type AslStatus, type InspectionMode, type MaterialCategory,
  type Supplier, type SupplierStatus,
} from '../sqm';
import { deepLinkId, useDeepLinkHighlight } from '../ai/aiApi';
import '../ai/ai.css';

// SQM Phase 1: Approved Supplier List + store GRN receiving.
// Internal-only V1 (no supplier login). New suppliers start
// Probation/Unrated — "No IQC data", never a fake score. Blocked
// vendors cannot receive a GRN except by audited QM waiver; lots
// land PENDING_IQC fully quarantined until SQM-2 IQC releases them.

type Tab = 'overview' | 'materials' | 'scorecard' | 'lots';

const emptySupplier = {
  legal_name: '', contact_person: '', email: '', phone: '',
  address: '', gst_or_tax_id: '',
};

export default function Suppliers() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // ?grn= deep link (Copilot evidence): resolve GRN -> supplier lots.
  const [searchParams] = useSearchParams();
  const deepLinkGrnId = deepLinkId(searchParams, 'grn');
  const deepLinkGrnApplied = useRef(false);
  const [tab, setTab] = useState<Tab>('overview');
  const [supplierForm, setSupplierForm] = useState(emptySupplier);
  const [editing, setEditing] = useState<Supplier | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [statusForm, setStatusForm] = useState<{
    status: SupplierStatus; remarks: string;
  } | null>(null);
  const [materialForm, setMaterialForm] = useState<{
    part_id: string; material_category: MaterialCategory;
    supplier_part_code: string; inspection_mode: InspectionMode;
    approval_status: AslStatus; valid_until: string;
    is_primary: boolean;
  } | null>(null);
  const [grnOpen, setGrnOpen] = useState(false);
  const [grnForm, setGrnForm] = useState({
    supplier_id: '', part_id: '',
    material_category: 'RAW_MATERIAL' as MaterialCategory,
    supplier_batch_no: '', qty_received: '', unit: 'NOS',
    storage_bin: '', invoice_no: '', po_no: '', waiver_reason: '',
    expiry_date: '',
  });

  const debouncedSearch = useDebouncedValue(search);
  const list = useQuery({
    queryKey: ['sqm-suppliers', debouncedSearch, statusFilter],
    queryFn: () => fetchSuppliers({
      search: debouncedSearch || undefined,
      status: statusFilter || undefined,
    }),
    placeholderData: keepPreviousData,
  });
  const detail = useQuery({
    queryKey: ['sqm-supplier', selectedId],
    queryFn: () => fetchSupplier(selectedId!),
    enabled: !!selectedId,
  });
  const grns = useQuery({
    queryKey: ['sqm-grns', selectedId],
    queryFn: () => fetchGrns(selectedId ?? undefined),
    enabled: tab === 'lots',
  });
  const deepLinkGrns = useQuery({
    queryKey: ['sqm-grn-deeplink', deepLinkGrnId],
    queryFn: () => fetchGrns(undefined),
    enabled: !!deepLinkGrnId,
  });
  const deepLinkGrn = (deepLinkGrns.data?.data ?? []).find(
    (g) => g.id === deepLinkGrnId || g.grn_number === deepLinkGrnId);
  useEffect(() => {
    if (deepLinkGrn && !deepLinkGrnApplied.current) {
      deepLinkGrnApplied.current = true;
      setSelectedId(deepLinkGrn.supplier_id);
      setTab('lots');
    }
  }, [deepLinkGrn]);
  useDeepLinkHighlight(!!deepLinkGrn && tab === 'lots',
    [tab, grns.data?.data.length, detail.data?.recent_lots.length]);
  const grnSuppliers = useQuery({
    queryKey: ['sqm-suppliers-unfiltered'],
    queryFn: () => fetchSuppliers({}),
    enabled: grnOpen,
  });
  const parts = useQuery({
    queryKey: ['sqm-parts'], queryFn: fetchPartOptions,
    enabled: !!materialForm || grnOpen,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['sqm-suppliers'] });
    qc.invalidateQueries({ queryKey: ['sqm-supplier'] });
    qc.invalidateQueries({ queryKey: ['sqm-grns'] });
  };
  const fail = (e: unknown) => toast('error', errText(e));

  const saveSupplier = useMutation({
    mutationFn: () => editing
      ? updateSupplier(editing.id, editing.version, supplierForm)
      : createSupplier(supplierForm),
    onSuccess: (s) => {
      invalidate(); setFormOpen(false); setEditing(null);
      setSupplierForm(emptySupplier); setSelectedId(s.id);
      toast('success', editing
        ? 'Supplier updated'
        : `Supplier ${s.supplier_code} created (Probation)`);
    },
    onError: fail,
  });
  const changeStatus = useMutation({
    mutationFn: () => setSupplierStatus(
      detail.data!.id, detail.data!.version,
      statusForm!.status, statusForm!.remarks.trim()),
    onSuccess: () => {
      invalidate(); setStatusForm(null);
      toast('success', 'Supplier status updated');
    },
    onError: fail,
  });
  const saveMaterial = useMutation({
    mutationFn: () => addMaterial(selectedId!, {
      ...materialForm!,
      // APPROVED / SKIP_LOT are QM-only (sqm:approve_vendor);
      // options are hidden without it, and this coercion keeps a
      // stale form state from ever sending them (backend 403s).
      approval_status: canApproveVendor(user)
        ? materialForm!.approval_status : 'PROBATION',
      inspection_mode: canApproveVendor(user)
        || materialForm!.inspection_mode !== 'SKIP_LOT'
        ? materialForm!.inspection_mode : 'NORMAL',
      valid_until: materialForm!.valid_until || undefined,
      supplier_part_code: materialForm!.supplier_part_code || undefined,
    }),
    onSuccess: () => {
      invalidate(); setMaterialForm(null);
      toast('success', 'ASL mapping added');
    },
    onError: fail,
  });
  const suspend = useMutation({
    mutationFn: (materialId: string) =>
      suspendMaterial(selectedId!, materialId),
    onSuccess: () => { invalidate(); toast('success', 'Mapping suspended'); },
    onError: fail,
  });
  const receive = useMutation({
    mutationFn: () => createGrn({
      client_event_id: `web-${Date.now()}-${Math.random()
        .toString(36).slice(2, 10)}`,
      supplier_id: grnForm.supplier_id,
      invoice_no: grnForm.invoice_no || undefined,
      po_no: grnForm.po_no || undefined,
      waiver_reason: grnForm.waiver_reason.trim() || undefined,
      lines: [{
        part_id: grnForm.part_id,
        material_category: grnForm.material_category,
        supplier_batch_no: grnForm.supplier_batch_no.trim(),
        qty_received: Number(grnForm.qty_received),
        unit: grnForm.unit || 'NOS',
        storage_bin: grnForm.storage_bin || undefined,
        expiry_date: grnForm.expiry_date || undefined,
      }],
    }),
    onSuccess: (grn) => {
      invalidate(); setGrnOpen(false);
      setSelectedId(grn.supplier_id); setTab('lots');
      toast('success',
        `${grn.grn_number} received — lot `
        + `${grn.batches?.[0]?.internal_lot_code ?? ''} pending IQC`);
    },
    onError: fail,
  });

  const suppliers = list.data?.data ?? [];
  const d = detail.data;
  const grnSupplier = suppliers.find(
    (s) => s.id === grnForm.supplier_id);

  const labelPdf = async (batchId: string, lot: string) => {
    try {
      const { blob, filename } = await downloadLotLabel(
        { id: batchId } as never);
      downloadBlob(blob, filename ?? `${lot}-label.pdf`);
    } catch (e) { fail(e); }
  };

  return (
    <div>
      <PageHead
        title="Suppliers / GRN"
        sub="Approved Supplier List and store receiving. Lots stay quarantined pending IQC — nothing reaches production unapproved."
        actions={(
          <>
            {canReceiveGrn(user) && (
              <button type="button" className="btn"
                onClick={() => {
                  setGrnForm((f) => ({
                    ...f, supplier_id: selectedId ?? f.supplier_id,
                    waiver_reason: '',
                  }));
                  setGrnOpen(true);
                }}>
                <Icon name="upload" size={15} /> Receive GRN
              </button>
            )}
            {canManageSuppliers(user) && (
              <button type="button" className="btn btn-primary"
                onClick={() => {
                  setEditing(null); setSupplierForm(emptySupplier);
                  setFormOpen(true);
                }}>
                <Icon name="plus" size={15} /> Add supplier
              </button>
            )}
          </>
        )} />

      <div className="card" style={{ marginBottom: 16 }}>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="sqm-search">Search</label>
            <input id="sqm-search" value={search}
              placeholder="Name, SUP code, contact, GST…"
              onChange={(e) => setSearch(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="sqm-status-filter">Approval status</label>
            <select id="sqm-status-filter" value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">All statuses</option>
              {SUPPLIER_STATUSES.map((s) => (
                <option key={s} value={s}>{STATUS_LABELS[s]}</option>
              ))}
            </select>
          </div>
        </div>
      </div>

      <TruncationBanner shown={list.data?.data.length}
        total={list.data?.total} label="suppliers"
        hint="Search or filter by status to narrow the list." />
      {list.isLoading ? <SkeletonRows /> : list.isError ? (
        <ErrorState error={list.error} onRetry={() => list.refetch()} />
      ) : suppliers.length === 0 ? (
        <EmptyState icon="users"
          title={(search.trim() || statusFilter)
            ? 'No suppliers match these filters' : 'No suppliers yet'}
          hint={canManageSuppliers(user)
            ? 'Add the first supplier — it starts on Probation, Unrated, until IQC data exists.'
            : 'No suppliers match. Quality maintains the Approved Supplier List.'} />
      ) : (
        <div className="table-wrap" style={{ marginBottom: 16 }}>
          <table>
            <thead><tr>
              <th>Code</th><th>Supplier</th><th>Status</th><th>Tier</th>
              <th>Score</th><th>ASL parts</th><th>Pending IQC lots</th>
              <th>Last GRN</th>
            </tr></thead>
            <tbody>
              {suppliers.map((s) => (
                <tr key={s.id}
                  onClick={() => { setSelectedId(s.id); setTab('overview'); }}
                  style={{
                    cursor: 'pointer',
                    outline: s.id === selectedId
                      ? '2px solid var(--lime)' : undefined,
                  }}>
                  <td><button type="button" className="btn btn-sm"
                    aria-label={`Open supplier ${s.supplier_code} ${s.legal_name}`}
                    aria-pressed={s.id === selectedId}
                    onClick={(e) => { e.stopPropagation(); setSelectedId(s.id); setTab('overview'); }}>
                    {s.supplier_code}</button></td>
                  <td><b>{s.legal_name}</b>
                    {s.contact_person
                      ? <div className="hint">{s.contact_person}</div>
                      : null}</td>
                  <td><span className={statusPillClass(s.approval_status)}>
                    {STATUS_LABELS[s.approval_status]}</span></td>
                  <td>{tierLabel(s.quality_tier)}</td>
                  <td>{s.cached_score === null
                    ? 'No IQC data' : s.cached_score}</td>
                  <td>{s.materials_count ?? 0}</td>
                  <td>{s.open_lots ?? 0}</td>
                  <td>{s.last_grn_at ? fmtDate(s.last_grn_at) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedId && (detail.isLoading ? <SkeletonRows rows={3} />
        : detail.isError ? (
          <ErrorState error={detail.error}
            onRetry={() => detail.refetch()} />
        ) : d && (
          <div className="card">
            {d.approval_status === 'BLOCKED' && (
              <div role="alert" style={{
                background: 'var(--danger-fill)', color: 'var(--on-danger)', borderRadius: 10,
                padding: '12px 16px', marginBottom: 16, fontWeight: 700,
              }}>
                ✕ BLOCKED VENDOR — receiving is paused for{' '}
                {d.legal_name}. GRN is rejected unless the Quality
                Manager grants an audited waiver.
                {d.status_remarks ? ` Reason: ${d.status_remarks}` : ''}
              </div>
            )}
            <div className="card-head">
              <div>
                <h2>{d.supplier_code} · {d.legal_name}</h2>
                <div className="sub">
                  <span className={statusPillClass(d.approval_status)}>
                    {STATUS_LABELS[d.approval_status]}</span>{' '}
                  {tierLabel(d.quality_tier)} ·{' '}
                  {d.cached_score === null
                    ? 'No IQC data' : `Score ${d.cached_score}`}
                </div>
              </div>
              <div className="right row-actions">
                {canManageSuppliers(user) && (
                  <button type="button" className="btn"
                    onClick={() => {
                      setEditing(d);
                      setSupplierForm({
                        legal_name: d.legal_name,
                        contact_person: d.contact_person ?? '',
                        email: d.email ?? '', phone: d.phone ?? '',
                        address: d.address ?? '',
                        gst_or_tax_id: d.gst_or_tax_id ?? '',
                      });
                      setFormOpen(true);
                    }}>
                    <Icon name="pencil" size={14} /> Edit
                  </button>
                )}
                {canApproveVendor(user) && (
                  <button type="button" className="btn"
                    onClick={() => setStatusForm({
                      status: d.approval_status, remarks: '',
                    })}>
                    Change status (QM)
                  </button>
                )}
              </div>
            </div>

            <div className="chip-row" role="tablist"
              aria-label="Supplier detail" style={{ marginBottom: 16 }}>
              {([
                ['overview', 'Overview & contacts'],
                ['materials', 'Approved materials (ASL)'],
                ['scorecard', 'Scorecard & trends'],
                ['lots', 'Lots & GRNs'],
              ] as [Tab, string][]).map(([key, label]) => (
                <button type="button" key={key} role="tab"
                  aria-selected={tab === key}
                  className={tab === key ? 'btn btn-primary' : 'btn'}
                  onClick={() => setTab(key)}>{label}</button>
              ))}
            </div>

            {tab === 'overview' && (
              <div className="form-grid">
                <div className="field"><span className="field-label">Contact person</span>
                  <div>{d.contact_person ?? '—'}</div></div>
                <div className="field"><span className="field-label">Email</span>
                  <div>{d.email ?? '—'}</div></div>
                <div className="field"><span className="field-label">Phone</span>
                  <div>{d.phone ?? '—'}</div></div>
                <div className="field"><span className="field-label">GST / tax ID</span>
                  <div>{d.gst_or_tax_id ?? '—'}</div></div>
                <div className="field full"><span className="field-label">Address</span>
                  <div>{d.address ?? '—'}</div></div>
                <div className="field"><span className="field-label">Approved at</span>
                  <div>{d.approved_at ? fmtDate(d.approved_at) : '—'}</div></div>
                <div className="field"><span className="field-label">Status remarks</span>
                  <div>{d.status_remarks ?? '—'}</div></div>
              </div>
            )}

            {tab === 'materials' && (
              <>
                {canManageSuppliers(user) && (
                  <button type="button" className="btn btn-primary"
                    style={{ marginBottom: 12 }}
                    onClick={() => setMaterialForm({
                      part_id: '', material_category: 'RAW_MATERIAL',
                      supplier_part_code: '',
                      inspection_mode: 'NORMAL',
                      approval_status: 'PROBATION', valid_until: '',
                      is_primary: false,
                    })}>
                    <Icon name="plus" size={14} /> Map part (ASL)
                  </button>
                )}
                {d.materials.length === 0 ? (
                  <EmptyState icon="part" title="No ASL mappings"
                    hint="GRN receiving is blocked until this supplier is mapped to a part/category." />
                ) : (
                  <div className="table-wrap"><table>
                    <thead><tr>
                      <th>Part</th><th>Category</th><th>Supplier code</th>
                      <th>Inspection</th><th>ASL status</th>
                      <th>Valid until</th><th />
                    </tr></thead>
                    <tbody>
                      {d.materials.map((m) => (
                        <tr key={m.id}>
                          <td><b>{m.part_number}</b> {m.part_name}
                            {m.is_primary ? ' · Primary' : ''}</td>
                          <td>{CATEGORY_LABELS[m.material_category]}</td>
                          <td>{m.supplier_part_code ?? '—'}</td>
                          <td>{MODE_LABELS[m.inspection_mode]}</td>
                          <td><span className={
                            m.approval_status === 'APPROVED'
                              ? 'pill pill-ok'
                              : m.approval_status === 'SUSPENDED'
                                ? 'pill pill-ng' : 'pill pill-warn'}>
                            {m.approval_status}</span></td>
                          <td>{m.valid_until
                            ? `${m.valid_until}${m.expired ? ' (expired)' : ''}`
                            : '—'}</td>
                          <td>{canManageSuppliers(user)
                            && m.approval_status !== 'SUSPENDED' && (
                            <button type="button" className="btn"
                              onClick={() => suspend.mutate(m.id)}>
                              Suspend</button>)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table></div>
                )}
              </>
            )}

            {tab === 'scorecard' && (d.scorecard ? (
              <div>
                <p>
                  <span className={tierPillClass(d.scorecard.tier)}>
                    {tierLabel(d.scorecard.tier)}</span>
                  {' '}Composite {d.scorecard.score_label}
                  {' · '}{d.scorecard.decided_lots} decided lots
                  {' · '}{d.open_scars} open SCAR(s)
                  {d.scorecard.config_is_demo
                    ? ' · DEMO config' : ''}
                </p>
                <div className="table-wrap"><table>
                  <tbody>
                    <tr><td>Acceptance</td>
                      <td>{fmtMetric(d.scorecard.acceptance_rate)}</td>
                      <td>Rejection</td>
                      <td>{fmtMetric(d.scorecard.rejection_rate)}</td></tr>
                    <tr><td>Defect PPM</td>
                      <td>{fmtMetric(d.scorecard.defect_ppm, '')}</td>
                      <td>SCAR on-time</td>
                      <td>{fmtMetric(d.scorecard.on_time_scar_pct)}</td></tr>
                    <tr><td>Accepted / rejected / RTV</td>
                      <td>{d.scorecard.accepted_lots} /{' '}
                        {d.scorecard.rejected_lots} /{' '}
                        {d.scorecard.rtv_lots}</td>
                      <td>Pending / on hold</td>
                      <td>{d.scorecard.pending_lots} /{' '}
                        {d.scorecard.on_hold_lots}</td></tr>
                  </tbody>
                </table></div>
                <p className="hint">{d.scorecard.formula}</p>
                <p className="hint">{d.scorecard.disclaimer}</p>
              </div>
            ) : (
              <EmptyState icon="analytics" title="No Data"
                hint="Scorecard metrics need the supplier-reports permission (QE/QM/Admin) and decided IQC lots. Until then this supplier stays Unrated — no fabricated score." />
            ))}

            {tab === 'lots' && (
              <>
                {d.recent_lots.length === 0 ? (
                  <EmptyState icon="clipboardList" title="No lots yet"
                    hint="Received GRN lots appear here, quarantined pending IQC." />
                ) : (
                  <div className="table-wrap"><table>
                    <thead><tr>
                      <th>Lot</th><th>GRN</th><th>Part</th>
                      <th>Supplier batch</th><th>Qty</th><th>IQC</th>
                      <th>Bin</th><th />
                    </tr></thead>
                    <tbody>
                      {d.recent_lots.map((b) => (
                        <tr key={b.id} data-deeplink-id={b.grn_id ?? b.id}
                          className={deepLinkGrn
                            && (b.grn_id === deepLinkGrn.id
                              || b.grn_number === deepLinkGrn.grn_number)
                            ? 'ai-deeplink-highlight' : undefined}>
                          <td><b>{b.internal_lot_code}</b></td>
                          <td>{b.grn_number}</td>
                          <td>{b.part_number}</td>
                          <td>{b.supplier_batch_no}</td>
                          <td>{b.qty_received} {b.unit}</td>
                          <td><span className={
                            b.iqc_status === 'PENDING_IQC'
                              ? 'pill pill-warn' : 'pill pill-muted'}>
                            {b.iqc_status}</span></td>
                          <td>{b.storage_bin ?? '—'}</td>
                          <td><button type="button" className="btn"
                            onClick={() => labelPdf(
                              b.id, b.internal_lot_code)}>
                            <Icon name="qr" size={14} /> Lot label
                          </button></td>
                        </tr>
                      ))}
                    </tbody>
                  </table></div>
                )}
                <p className="hint">Recent lots shown (capped list) — older lots remain in the IQC batch register.</p>
                {grns.isLoading && <SkeletonRows rows={2} />}
                {grns.isError && <ErrorState error={grns.error} onRetry={() => grns.refetch()} />}
                <TruncationBanner shown={grns.data?.data.length}
                  total={grns.data?.total} label="GRNs"
                  hint="Older GRNs beyond this cap are not shown." />
                {(grns.data?.data ?? []).map((g) => (
                  <div key={g.id} data-deeplink-id={g.id}
                    className={`hint ${g.id === deepLinkGrnId
                      || g.grn_number === deepLinkGrnId
                      ? 'ai-deeplink-highlight' : ''}`}
                    style={{ marginTop: 8, padding: '6px 8px',
                      borderRadius: 8 }}>
                    {g.grn_number} · {fmtDate(g.received_at)} ·{' '}
                    {g.batch_count ?? 0} lot(s)
                    {g.waiver_reason
                      ? ` · QM waiver: ${g.waiver_reason}` : ''}
                    {g.coa ? ` · COA: ${g.coa.file_name}` : ' · No COA'}
                    {canReceiveGrn(user) && (
                      <label className="btn coa-upload"
                        style={{ marginLeft: 10, cursor: 'pointer' }}>
                        Upload COA
                        <input type="file" className="sr-only"
                          aria-label={`Upload COA for ${g.grn_number}`}
                          accept="application/pdf,image/jpeg,image/png"
                          onChange={async (e) => {
                            const file = e.target.files?.[0];
                            if (!file) return;
                            try {
                              await uploadCoa(g.id, file);
                              invalidate();
                              toast('success', 'COA uploaded');
                            } catch (err) { fail(err); }
                          }} />
                      </label>
                    )}
                  </div>
                ))}
              </>
            )}
          </div>
        ))}

      {formOpen && (
        <Modal title={editing ? 'Edit supplier' : 'Add supplier'}
          onClose={() => setFormOpen(false)}>
          <div className="form-grid">
            {([
              ['legal_name', 'Legal name *'],
              ['contact_person', 'Contact person'],
              ['email', 'Email'], ['phone', 'Phone'],
              ['gst_or_tax_id', 'GST / tax ID'],
            ] as const).map(([key, label]) => (
              <div className="field" key={key}>
                <label htmlFor={`sup-${key}`}>{label}</label>
                <input id={`sup-${key}`} value={supplierForm[key]}
                  onChange={(e) => setSupplierForm(
                    { ...supplierForm, [key]: e.target.value })} />
              </div>
            ))}
            <div className="field full">
              <label htmlFor="sup-address">Address</label>
              <input id="sup-address" value={supplierForm.address}
                onChange={(e) => setSupplierForm(
                  { ...supplierForm, address: e.target.value })} />
            </div>
          </div>
          {!editing && (
            <p className="hint">New suppliers start on Probation,
              Unrated (No IQC data). Only the QM can approve or
              block a vendor.</p>
          )}
          <div className="row-actions" style={{ marginTop: 16 }}>
            <button type="button" className="btn btn-primary"
              disabled={!supplierForm.legal_name.trim()
                || saveSupplier.isPending}
              onClick={() => saveSupplier.mutate()}>
              {editing ? 'Save changes' : 'Create supplier'}
            </button>
            <button type="button" className="btn"
              onClick={() => setFormOpen(false)}>Cancel</button>
          </div>
        </Modal>
      )}

      {statusForm && d && (
        <Modal title={`Vendor status — ${d.legal_name}`}
          onClose={() => setStatusForm(null)}>
          <div className="field">
            <label htmlFor="sqm-new-status">New status</label>
            <select id="sqm-new-status" value={statusForm.status}
              onChange={(e) => setStatusForm({
                ...statusForm,
                status: e.target.value as SupplierStatus,
              })}>
              {SUPPLIER_STATUSES.map((s) => (
                <option key={s} value={s}>{STATUS_LABELS[s]}</option>
              ))}
            </select>
          </div>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="sqm-status-remarks">
              Remarks (mandatory, audited)</label>
            <textarea id="sqm-status-remarks" rows={3}
              value={statusForm.remarks}
              onChange={(e) => setStatusForm(
                { ...statusForm, remarks: e.target.value })} />
          </div>
          <div className="row-actions" style={{ marginTop: 16 }}>
            <button type="button" className="btn btn-primary"
              disabled={!statusForm.remarks.trim()
                || changeStatus.isPending}
              onClick={() => changeStatus.mutate()}>
              Apply status
            </button>
            <button type="button" className="btn"
              onClick={() => setStatusForm(null)}>Cancel</button>
          </div>
        </Modal>
      )}

      {materialForm && (
        <Modal title="Map part to supplier (ASL)"
          onClose={() => setMaterialForm(null)}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="asl-part">Part *</label>
              <select id="asl-part" value={materialForm.part_id}
                onChange={(e) => setMaterialForm(
                  { ...materialForm, part_id: e.target.value })}>
                <option value="">Select part…</option>
                {(parts.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.part_number} — {p.name}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="asl-category">Category</label>
              <select id="asl-category"
                value={materialForm.material_category}
                onChange={(e) => setMaterialForm({
                  ...materialForm,
                  material_category: e.target.value as MaterialCategory,
                })}>
                {MATERIAL_CATEGORIES.map((c) => (
                  <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="asl-mode">Inspection mode</label>
              <select id="asl-mode" value={materialForm.inspection_mode}
                onChange={(e) => setMaterialForm({
                  ...materialForm,
                  inspection_mode: e.target.value as InspectionMode,
                })}>
                {aslInspectionModes(canApproveVendor(user))
                  .map((m) => (
                    <option key={m} value={m}>{MODE_LABELS[m]}</option>
                  ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="asl-status">ASL status</label>
              <select id="asl-status"
                value={materialForm.approval_status}
                onChange={(e) => setMaterialForm({
                  ...materialForm,
                  approval_status: e.target.value as AslStatus,
                })}>
                {aslStatuses(canApproveVendor(user)).map((s) => (
                  <option key={s} value={s}>
                    {s === 'APPROVED' ? 'Approved' : 'Probation'}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="asl-code">Supplier part code</label>
              <input id="asl-code"
                value={materialForm.supplier_part_code}
                onChange={(e) => setMaterialForm({
                  ...materialForm,
                  supplier_part_code: e.target.value,
                })} />
            </div>
            <div className="field">
              <label htmlFor="asl-valid">Valid until</label>
              <input id="asl-valid" type="date"
                value={materialForm.valid_until}
                onChange={(e) => setMaterialForm(
                  { ...materialForm, valid_until: e.target.value })} />
            </div>
          </div>
          <div className="row-actions" style={{ marginTop: 16 }}>
            <button type="button" className="btn btn-primary"
              disabled={!materialForm.part_id || saveMaterial.isPending}
              onClick={() => saveMaterial.mutate()}>
              Add mapping
            </button>
            {!canApproveVendor(user) && (
              <span className="small muted">
                Approved status and Skip-lot are QM-only — this
                mapping starts on Probation.
              </span>)}
            <button type="button" className="btn"
              onClick={() => setMaterialForm(null)}>Cancel</button>
          </div>
        </Modal>
      )}

      {grnOpen && (
        <Modal title="Receive GRN" onClose={() => setGrnOpen(false)}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="grn-supplier">Supplier *</label>
              <select id="grn-supplier" value={grnForm.supplier_id}
                onChange={(e) => setGrnForm(
                  { ...grnForm, supplier_id: e.target.value })}>
                <option value="">Select supplier…</option>
                {(grnSuppliers.data?.data ?? suppliers).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.supplier_code} — {s.legal_name} (
                    {STATUS_LABELS[s.approval_status]})</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="grn-part">Part *</label>
              <select id="grn-part" value={grnForm.part_id}
                onChange={(e) => setGrnForm(
                  { ...grnForm, part_id: e.target.value })}>
                <option value="">Select part…</option>
                {(parts.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.part_number} — {p.name}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="grn-category">Category</label>
              <select id="grn-category"
                value={grnForm.material_category}
                onChange={(e) => setGrnForm({
                  ...grnForm,
                  material_category: e.target.value as MaterialCategory,
                })}>
                {MATERIAL_CATEGORIES.map((c) => (
                  <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="grn-batch">Supplier batch no *</label>
              <input id="grn-batch" value={grnForm.supplier_batch_no}
                onChange={(e) => setGrnForm(
                  { ...grnForm, supplier_batch_no: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-qty">Quantity received *</label>
              <input id="grn-qty" type="number" min="0" step="any"
                value={grnForm.qty_received}
                onChange={(e) => setGrnForm(
                  { ...grnForm, qty_received: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-unit">Unit</label>
              <input id="grn-unit" value={grnForm.unit}
                onChange={(e) => setGrnForm(
                  { ...grnForm, unit: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-invoice">Invoice no</label>
              <input id="grn-invoice" value={grnForm.invoice_no}
                onChange={(e) => setGrnForm(
                  { ...grnForm, invoice_no: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-po">PO no</label>
              <input id="grn-po" value={grnForm.po_no}
                onChange={(e) => setGrnForm(
                  { ...grnForm, po_no: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-bin">Storage bin</label>
              <input id="grn-bin" value={grnForm.storage_bin}
                onChange={(e) => setGrnForm(
                  { ...grnForm, storage_bin: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="grn-expiry">Expiry date (if any)</label>
              <input id="grn-expiry" type="date"
                value={grnForm.expiry_date}
                onChange={(e) => setGrnForm(
                  { ...grnForm, expiry_date: e.target.value })} />
            </div>
          </div>
          {grnSupplier?.approval_status === 'BLOCKED' && (
            <div role="alert" style={{
              background: 'var(--danger-fill)', color: 'var(--on-danger)', borderRadius: 10,
              padding: '10px 14px', marginTop: 14, fontWeight: 700,
            }}>
              ✕ This vendor is BLOCKED. Receiving will be rejected
              {canApproveVendor(user)
                ? ' unless you record a QM waiver reason below.'
                : ' — only the Quality Manager can grant a waiver.'}
            </div>
          )}
          {canApproveVendor(user) && (
            <div className="field" style={{ marginTop: 12 }}>
              <label htmlFor="grn-waiver">
                QM waiver reason (only if blocked / no ASL)</label>
              <textarea id="grn-waiver" rows={2}
                value={grnForm.waiver_reason}
                onChange={(e) => setGrnForm(
                  { ...grnForm, waiver_reason: e.target.value })} />
            </div>
          )}
          <p className="hint">The lot is created PENDING IQC and fully
            quarantined. Print its lot label from Lots &amp; GRNs.</p>
          <div className="row-actions" style={{ marginTop: 16 }}>
            <button type="button" className="btn btn-primary"
              disabled={!grnForm.supplier_id || !grnForm.part_id
                || !grnForm.supplier_batch_no.trim()
                || !(Number(grnForm.qty_received) > 0)
                || receive.isPending}
              onClick={() => receive.mutate()}>
              Receive GRN
            </button>
            <button type="button" className="btn"
              onClick={() => setGrnOpen(false)}>Cancel</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
