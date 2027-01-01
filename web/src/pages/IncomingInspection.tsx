import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../auth';
import { canInspectIqc, canManageScar, canReleaseBatch, canViewContainment, canViewSqmReports } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows,
  TruncationBanner, errText, fmtDate, useDebouncedValue, useToast,
} from '../ui';
import {
  IQC_PHOTO_KINDS, MODE_LABELS, createIqc, fetchBatches,
  fetchGrnCoaBlob, fetchIqc, fetchIqcList, fetchIqcPhotoBlob,
  iqcPillClass, issueScar, putIqcResults, releaseBatch, submitIqc,
  uploadIqcPhoto,
  type IqcPhotoKind, type IqcResult, type MaterialBatch,
} from '../sqm';

// SQM Phase 2: Incoming Inspection (IQC). Pending GRN lots stay
// quarantined until IQC decides; the receiver can never inspect
// their own lot (backend 403, audited). ON_HOLD/REJECTED auto-link
// a quarantine hold; REJECTED flags the draft-SCAR prompt (full
// SCAR prompt; QE/QM issue the SCAR from here (SQM-3). Only
// ACCEPTED lots can be released to production.

type Tab = 'pending' | 'active' | 'register';
// Raw-string numeric state: typing "1." / "0.5" / "-" must not be
// re-parsed through Number() on every keystroke (that ate the dot).
type IqcRow = Omit<IqcResult,'spec_min'|'spec_max'|'measured_value'> & {
  spec_min: string; spec_max: string; measured_value: string; };
const toRow=(r:IqcResult):IqcRow=>({...r,
  spec_min:r.spec_min==null?'':String(r.spec_min),
  spec_max:r.spec_max==null?'':String(r.spec_max),
  measured_value:r.measured_value==null?'':String(r.measured_value)});
const fromRow=(r:IqcRow):IqcResult=>({...r,
  spec_min:num(r.spec_min),spec_max:num(r.spec_max),
  measured_value:num(r.measured_value)});

const DEFAULT_CHECKS: IqcResult[] = [
  { check_label: 'Packaging intact / no damage', is_mandatory: true,
    spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'Label & supplier batch match GRN',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'COA verified against specification',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
  { check_label: 'Visual / dimensional sample check',
    is_mandatory: true, spec_min: null, spec_max: null, unit: null,
    measured_value: null, verdict: 'NA', remark: null },
];

function num(v: string): number | null {
  const n = Number(v);
  return v.trim() === '' || !Number.isFinite(n) ? null : n;
}

export default function IncomingInspection() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('pending');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedIqc, setSelectedIqc] = useState<string | null>(null);
  const [rows, setRows] = useState<IqcRow[]>(DEFAULT_CHECKS.map(toRow));
  const [qtys, setQtys] = useState({ sample: '10', inspected: '10',
                                     rejected: '0' });
  const [photoKind, setPhotoKind] =
    useState<IqcPhotoKind>('PACKAGING');
  const [preview, setPreview] = useState<{
    title: string; url: string; isPdf: boolean;
  } | null>(null);

  const pending = useQuery({
    queryKey: ['iqc-pending'],
    queryFn: () => fetchBatches({ bucket: 'pending' }),
    enabled: tab === 'pending',
  });
  const active = useQuery({
    queryKey: ['iqc-active'],
    queryFn: () => fetchIqcList({}),
    enabled: tab === 'active',
  });
  const debouncedSearch = useDebouncedValue(search);
  const register = useQuery({
    queryKey: ['iqc-register', debouncedSearch, statusFilter],
    queryFn: () => fetchBatches({
      search: debouncedSearch || undefined,
      iqc_status: statusFilter || undefined,
    }),
    enabled: tab === 'register',
    placeholderData: keepPreviousData,
  });
  const detail = useQuery({
    queryKey: ['iqc-detail', selectedIqc],
    queryFn: () => fetchIqc(selectedIqc!),
    enabled: !!selectedIqc,
  });

  useEffect(() => {
    const d = detail.data;
    if (!d) return;
    setRows((d.results && d.results.length > 0
      ? d.results : DEFAULT_CHECKS).map(toRow));
    setQtys({
      sample: String(d.sample_qty || 10),
      inspected: String(d.inspected_qty || d.sample_qty || 10),
      rejected: String(d.rejected_qty || 0),
    });
  }, [detail.data?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview.url);
  }, [preview]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['iqc-pending'] });
    qc.invalidateQueries({ queryKey: ['iqc-active'] });
    qc.invalidateQueries({ queryKey: ['iqc-register'] });
    qc.invalidateQueries({ queryKey: ['iqc-detail'] });
  };
  const fail = (e: unknown) => toast('error', errText(e));

  const start = useMutation({
    mutationFn: (batch: MaterialBatch) => createIqc(batch.id, 10),
    onSuccess: (iqc) => {
      invalidate(); setSelectedIqc(iqc.id); setTab('active');
      toast('success', `${iqc.iqc_number} started for `
        + `${iqc.internal_lot_code} (${MODE_LABELS[iqc.inspection_mode]})`);
    },
    onError: fail,
  });
  const save = useMutation({
    mutationFn: () => putIqcResults(selectedIqc!, {
      results: rows.map(fromRow),
      sample_qty: num(qtys.sample) ?? 0,
      inspected_qty: num(qtys.inspected) ?? 0,
      rejected_qty: num(qtys.rejected) ?? 0,
    }),
    onSuccess: () => { invalidate(); toast('success', 'Results saved'); },
    onError: fail,
  });
  const submit = useMutation({
    mutationFn: async () => {
      await putIqcResults(selectedIqc!, {
        results: rows.map(fromRow),
        sample_qty: num(qtys.sample) ?? 0,
        inspected_qty: num(qtys.inspected) ?? 0,
        rejected_qty: num(qtys.rejected) ?? 0,
      });
      return submitIqc(selectedIqc!);
    },
    onSuccess: (iqc) => {
      invalidate();
      toast(iqc.verdict === 'ACCEPTED' ? 'success' : 'error',
        `${iqc.iqc_number}: ${iqc.verdict}`
        + (iqc.quarantine_id ? ' — quarantine hold linked' : '')
        + (iqc.draft_scar_prompt
          ? ' — issue the SCAR from this lot (QE/QM)' : ''));
    },
    onError: fail,
  });
  const photo = useMutation({
    mutationFn: (file: File) =>
      uploadIqcPhoto(selectedIqc!, photoKind, file),
    onSuccess: () => { invalidate(); toast('success', 'Photo uploaded'); },
    onError: fail,
  });
  const release = useMutation({
    mutationFn: (batch: MaterialBatch) => releaseBatch(batch.id),
    onSuccess: (b) => {
      invalidate();
      toast('success', `${b.internal_lot_code} released to production `
        + `(${b.qty_available} ${b.unit} available)`);
    },
    onError: fail,
  });

  const raiseScar = useMutation({
    mutationFn: (iqcId: string) => issueScar(iqcId),
    onSuccess: (scar) => {
      invalidate();
      toast('success',
        `${scar.ncr_number} issued (${scar.scar_discipline}) — `
        + 'export PDF from Supplier Reports and log the reply');
    },
    onError: fail,
  });

  const openPreview = async (title: string,
                             load: () => Promise<{ blob: Blob }>) => {
    try {
      const { blob } = await load();
      setPreview({ title, url: URL.createObjectURL(blob),
                   isPdf: blob.type === 'application/pdf' });
    } catch (e) { fail(e); }
  };

  const d = detail.data;
  const mine = !!d && !!user && d.inspector_id === user.id;
  const editable = !!d && d.verdict === 'DRAFT' && mine
    && canInspectIqc(user);

  const batchTable = (batches: MaterialBatch[], mode: Tab) => (
    batches.length === 0 ? (
      <EmptyState icon="clipboardList"
        title={mode === 'pending' ? 'No lots pending IQC'
          : (search.trim() || statusFilter)
            ? 'No lots match these filters' : 'No material lots'}
        hint={mode === 'pending'
          ? 'Received GRN lots appear here, quarantined until IQC decides.'
          : 'Lots appear here after GRN receiving.'} />
    ) : (
      <div className="table-wrap"><table>
        <thead><tr>
          <th>Lot</th><th>GRN</th><th>Part</th><th>Supplier</th>
          <th>Supplier batch</th><th>Qty</th><th>Mode</th>
          <th>IQC status</th><th>Expiry</th><th />
        </tr></thead>
        <tbody>
          {batches.map((b) => (
            <tr key={b.id}>
              <td><b>{b.internal_lot_code}</b>
                {b.storage_bin ? <div>{b.storage_bin}</div> : null}</td>
              <td>{b.grn_number ?? '—'}
                {b.coa_present && (
                  <button type="button" className="btn"
                    onClick={() => openPreview(
                      `COA — ${b.grn_number}`,
                      () => fetchGrnCoaBlob(b.grn_id))}>
                    COA preview</button>)}</td>
              <td><b>{b.part_number}</b> {b.part_name}</td>
              <td>{b.supplier_name ?? '—'}</td>
              <td>{b.supplier_batch_no}</td>
              <td>{b.qty_received} {b.unit}
                <div>avail {b.qty_available} · quar {b.qty_quarantined}</div></td>
              <td>{MODE_LABELS[b.inspection_mode]}</td>
              <td><span className={iqcPillClass(b.iqc_status)}>
                {b.iqc_status}</span></td>
              <td>{b.expiry_date ?? '—'}{b.expired ? ' (expired)' : ''}</td>
              <td>
                {mode === 'pending' && canInspectIqc(user)
                  && b.received_by !== user?.id && (
                  <button type="button" className="btn"
                    disabled={start.isPending}
                    onClick={() => start.mutate(b)}>
                    Start IQC</button>)}
                {mode === 'pending' && canInspectIqc(user)
                  && b.received_by === user?.id && (
                  <span className="hint">Received by you — another
                    inspector must decide IQC</span>)}
                {b.iqc_status === 'ACCEPTED' && !b.expired
                  && canReleaseBatch(user) && (
                  <button type="button" className="btn"
                    disabled={release.isPending}
                    onClick={() => release.mutate(b)}>
                    Release to production</button>)}
                {(b.iqc_status === 'ON_HOLD'
                  || b.iqc_status === 'REJECTED')
                  && canViewContainment(user) && (
                  <Link className="btn" to="/containment">
                    Quarantine hold</Link>)}
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
    )
  );

  return (
    <div>
      <PageHead title="Incoming Inspection (IQC)"
        sub="Pending GRNs · Active IQC · Batch register — receiver ≠ inspector, only ACCEPTED lots release" />
      <div className="chip-row" role="tablist"
        aria-label="Incoming inspection" style={{ marginBottom: 16 }}>
        {([['pending', 'Pending GRNs'], ['active', 'Active IQC'],
           ['register', 'Batch Register']] as [Tab, string][])
          .map(([key, label]) => (
            <button type="button" key={key} role="tab"
              aria-selected={tab === key}
              className={tab === key ? 'btn btn-primary' : 'btn'}
              onClick={() => setTab(key)}>{label}</button>
          ))}
      </div>

      {tab === 'pending' && (<>
        <TruncationBanner shown={pending.data?.data.length}
          total={pending.data?.total} label="pending lots"
          hint="Lots beyond this cap are waiting but not shown — clear pending IQC to reveal them." />
        {pending.isLoading ? <SkeletonRows />
        : pending.isError
          ? <ErrorState error={pending.error}
              onRetry={() => pending.refetch()} />
          : batchTable(pending.data?.data ?? [], 'pending')}</>)}

      {tab === 'register' && (
        <>
          <div className="chip-row" style={{ marginBottom: 12 }}>
            <input aria-label="Search lots" placeholder="Search lot / supplier batch"
              value={search} onChange={(e) => setSearch(e.target.value)} />
            <select aria-label="IQC status filter" value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">All statuses</option>
              {['PENDING_IQC', 'ACCEPTED', 'ON_HOLD', 'REJECTED',
                'RELEASED', 'EXPIRED'].map((s) => (
                <option key={s} value={s}>{s}</option>))}
            </select>
          </div>
          <TruncationBanner shown={register.data?.data.length}
            total={register.data?.total} label="lots"
            hint="Search or filter by status to narrow the register." />
          {register.isLoading ? <SkeletonRows />
            : register.isError
              ? <ErrorState error={register.error}
                  onRetry={() => register.refetch()} />
              : batchTable(register.data?.data ?? [], 'register')}
        </>
      )}

      {tab === 'active' && (
        <>
          <TruncationBanner shown={active.data?.data.length}
            total={active.data?.total} label="active IQC inspections"
            hint="Inspections beyond this cap are not shown." />
          {active.isLoading ? <SkeletonRows />
            : active.isError
              ? <ErrorState error={active.error}
                  onRetry={() => active.refetch()} />
              : (active.data?.data ?? []).length === 0 ? (
                <EmptyState icon="clipboardList" title="No IQC inspections"
                  hint="Start IQC from a pending GRN lot." />
              ) : (
                <div className="table-wrap"><table>
                  <thead><tr>
                    <th>IQC</th><th>Lot</th><th>Part</th>
                    <th>Supplier</th><th>Mode</th><th>Inspector</th>
                    <th>Verdict</th><th />
                  </tr></thead>
                  <tbody>
                    {(active.data?.data ?? []).map((i) => (
                      <tr key={i.id}>
                        <td><b>{i.iqc_number}</b></td>
                        <td>{i.internal_lot_code}</td>
                        <td>{i.part_number} {i.part_name}</td>
                        <td>{i.supplier_name ?? '—'}</td>
                        <td>{MODE_LABELS[i.inspection_mode]}</td>
                        <td>{i.inspector_name ?? '—'}</td>
                        <td><span className={iqcPillClass(i.verdict)}>
                          {i.verdict}</span></td>
                        <td><button type="button" className="btn"
                          onClick={() => setSelectedIqc(i.id)}>
                          Open</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}

          {selectedIqc && detail.isLoading && <SkeletonRows rows={4} />}
          {selectedIqc && detail.isError && (
            <ErrorState error={detail.error}
              onRetry={() => detail.refetch()} />)}
          {d && (
            <section aria-label="IQC detail" style={{ marginTop: 20 }}>
              <h2>{d.iqc_number} · {d.internal_lot_code} ·{' '}
                <span className={iqcPillClass(d.verdict)}>
                  {d.verdict}</span></h2>
              <p>{d.part_number} {d.part_name} · {d.supplier_name}
                {' '}· {MODE_LABELS[d.inspection_mode]} mode · GRN{' '}
                {d.grn_number} · COA {d.coa_present ? 'attached'
                  : 'missing'}
                {d.inspection_mode === 'TIGHTENED'
                  ? ' (COA + evidence photo mandatory)' : ''}
                {d.inspection_mode === 'SKIP_LOT'
                  ? ' (doc check only, still traceable)' : ''}</p>
              {d.decision_reasons.length > 0 && (
                <ul>
                  {d.decision_reasons.map((r) => (
                    <li key={r.code}><b>{r.code}</b> — {r.message}</li>
                  ))}
                </ul>
              )}
              <div className="chip-row" style={{ marginBottom: 12 }}>
                {d.coa_present && d.grn_id && (
                  <button type="button" className="btn"
                    onClick={() => openPreview(`COA — ${d.grn_number}`,
                      () => fetchGrnCoaBlob(d.grn_id!))}>
                    COA preview</button>)}
                {d.quarantine_id && canViewContainment(user) && (
                  <Link className="btn" to="/containment">
                    <Icon name="shield" size={14} /> Quarantine hold
                  </Link>)}
                {d.draft_scar_prompt && canManageScar(user) && (
                  <button type="button" className="btn btn-primary"
                    disabled={raiseScar.isPending}
                    onClick={() => raiseScar.mutate(d.id)}>
                    Issue SCAR to supplier</button>)}
                {d.scar_id && canViewSqmReports(user) && (
                  <Link className="btn" to="/suppliers/reports">
                    SCAR issued — view in Supplier Reports</Link>)}
                {d.batch && d.batch.iqc_status === 'ACCEPTED'
                  && !d.batch.expired && canReleaseBatch(user) && (
                  <button type="button" className="btn btn-primary"
                    disabled={release.isPending}
                    onClick={() => release.mutate(d.batch!)}>
                    Release to production</button>)}
              </div>

              <div className="form-grid">
                {(['sample', 'inspected', 'rejected'] as const).map(
                  (k) => (
                    <div className="field" key={k}>
                      <label>{k} qty ({d.unit ?? 'NOS'})</label>
                      <input inputMode="decimal" value={qtys[k]}
                        disabled={!editable}
                        onChange={(e) => setQtys(
                          { ...qtys, [k]: e.target.value })} />
                    </div>
                  ))}
              </div>

              <div className="table-wrap"><table>
                <thead><tr>
                  <th>Check</th><th>Mandatory</th><th>Spec min</th>
                  <th>Spec max</th><th>Unit</th><th>Measured</th>
                  <th>Verdict</th><th>Remark</th><th />
                </tr></thead>
                <tbody>
                  {rows.map((r, idx) => {
                    const set = (patch: Partial<IqcRow>) =>
                      setRows(rows.map((x, i) =>
                        i === idx ? { ...x, ...patch } : x));
                    return (
                      <tr key={idx}>
                        <td><input aria-label="Check label"
                          value={r.check_label} disabled={!editable}
                          onChange={(e) => set(
                            { check_label: e.target.value })} /></td>
                        <td><input type="checkbox"
                          aria-label="Mandatory"
                          checked={r.is_mandatory} disabled={!editable}
                          onChange={(e) => set(
                            { is_mandatory: e.target.checked })} /></td>
                        <td><input aria-label="Spec min"
                          inputMode="decimal" disabled={!editable}
                          value={r.spec_min}
                          onChange={(e) => set(
                            { spec_min: e.target.value })} /></td>
                        <td><input aria-label="Spec max"
                          inputMode="decimal" disabled={!editable}
                          value={r.spec_max}
                          onChange={(e) => set(
                            { spec_max: e.target.value })} /></td>
                        <td><input aria-label="Unit" disabled={!editable}
                          value={r.unit ?? ''}
                          onChange={(e) => set(
                            { unit: e.target.value || null })} /></td>
                        <td><input aria-label="Measured value"
                          inputMode="decimal" disabled={!editable}
                          value={r.measured_value}
                          onChange={(e) => set(
                            { measured_value: e.target.value })} /></td>
                        <td><select aria-label="Verdict"
                          value={r.verdict} disabled={!editable}
                          onChange={(e) => set({ verdict:
                            e.target.value as IqcResult['verdict'] })}>
                          <option value="OK">OK</option>
                          <option value="NG">NG</option>
                          <option value="NA">NA</option>
                        </select></td>
                        <td><input aria-label="Remark"
                          disabled={!editable} value={r.remark ?? ''}
                          onChange={(e) => set(
                            { remark: e.target.value || null })} /></td>
                        <td>{editable && (
                          <button type="button" className="btn"
                            onClick={() => setRows(
                              rows.filter((_, i) => i !== idx))}>
                            Remove</button>)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table></div>
              <p>Numeric measured values outside spec are forced NG
                by the server. Mandatory NG or any rejected sample
                qty rejects the lot; non-mandatory NG holds it.</p>

              {editable && (
                <div className="chip-row">
                  <button type="button" className="btn"
                    onClick={() => setRows([...rows, {
                      check_label: '', is_mandatory: true,
                      spec_min: '', spec_max: '', unit: null,
                      measured_value: '', verdict: 'NA',
                      remark: null,
                    }])}>
                    <Icon name="plus" size={14} /> Add check</button>
                  <button type="button" className="btn"
                    disabled={save.isPending}
                    onClick={() => save.mutate()}>Save results</button>
                  <button type="button" className="btn btn-primary"
                    disabled={submit.isPending}
                    onClick={() => submit.mutate()}>
                    Submit IQC verdict</button>
                </div>
              )}
              {!mine && d.verdict === 'DRAFT' && (
                <p>Only the inspector who started this IQC
                  ({d.inspector_name ?? '—'}) can record results.</p>
              )}

              <h3>Evidence photos</h3>
              {(d.photos ?? []).length === 0
                ? <p>No photos yet.</p>
                : (
                  <div className="chip-row">
                    {(d.photos ?? []).map((p) => (
                      <button type="button" key={p.id} className="btn"
                        onClick={() => openPreview(
                          `${p.kind} — ${p.file_name ?? ''}`,
                          () => fetchIqcPhotoBlob(d.id, p.id))}>
                        {p.kind} · {fmtDate(p.created_at)}</button>
                    ))}
                  </div>
                )}
              {editable && (
                <div className="chip-row" style={{ marginTop: 8 }}>
                  <select aria-label="Photo kind" value={photoKind}
                    onChange={(e) => setPhotoKind(
                      e.target.value as IqcPhotoKind)}>
                    {IQC_PHOTO_KINDS.map((k) => (
                      <option key={k} value={k}>{k}</option>))}
                  </select>
                  <input type="file" aria-label="IQC photo file"
                    accept="image/jpeg,image/png,application/pdf"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) photo.mutate(f);
                      e.target.value = '';
                    }} />
                </div>
              )}
            </section>
          )}
        </>
      )}

      {preview && (
        <Modal title={preview.title} wide
          onClose={() => setPreview(null)}>
          {preview.isPdf
            ? <iframe title={preview.title} src={preview.url}
                style={{ width: '100%', height: '70vh', border: 0 }} />
            : <img alt={preview.title} src={preview.url}
                style={{ maxWidth: '100%' }} />}
        </Modal>
      )}
    </div>
  );
}
