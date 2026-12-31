import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob, qs } from '../api';
import { useAuth } from '../auth';
import { canManageGauges } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, fmtDate, fmtDay, useDebouncedValue, useToast,
} from '../ui';
import type { Page } from '../types';
import {
  STATUS_LABEL, dueLabel, expiryPillClass, isDueSoon, optNumber, rangeLabel,
  utcToday, validateCertificateFile, validateGaugeForm, validateRenewForm,
  type CalibrationRecord, type Gauge, type GaugeUsage,
} from '../gauges';
import { deepLinkId, useDeepLinkHighlight } from '../ai/aiApi';
import '../ai/ai.css';

type Tab = 'all' | 'expired' | 'upcoming';

const EMPTY_FORM = {
  code: '', name: '', gauge_type: '', serial_number: '',
  range_min: '', range_max: '', range_unit: '', resolution: '',
  resolution_unit: '', certificate_number: '', last_calibration_date: '',
  calibration_due_date: '', calibrated_by: '', notes: '',
};

export default function Gauges() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageGauges(user); // QE/QM/Admin
  const [tab, setTab] = useState<Tab>('all');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [withinDays, setWithinDays] = useState('30');
  const [editing, setEditing] = useState<Gauge | 'new' | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [renewFor, setRenewFor] = useState<Gauge | null>(null);
  const [renewForm, setRenewForm] = useState({
    certificate_number: '', calibration_date: '', due_date: '',
    calibrated_by: '', notes: '',
  });
  const [detailFor, setDetailFor] = useState<Gauge | null>(null);
  // ?id= deep link (Copilot evidence): highlight row + open history.
  const [searchParams] = useSearchParams();
  const deepLinkGaugeId = deepLinkId(searchParams, 'id');
  const deepLinkGaugeApplied = useRef(false);
  const [certTarget, setCertTarget] = useState<CalibrationRecord | null>(null);
  const certInput = useRef<HTMLInputElement>(null);

  const windowDays = Math.max(0, Math.min(3650, Number(withinDays) || 0));
  const debouncedSearch = useDebouncedValue(search.trim());
  const gauges = useQuery({
    queryKey: ['gauges', tab, windowDays, tab === 'all' ? debouncedSearch : '',
      tab === 'all' ? statusFilter : ''],
    queryFn: () => tab === 'expired'
      ? api<Page<Gauge>>(`/gauges/expired${qs({ page_size: 200 })}`)
      : tab === 'upcoming'
        ? api<Page<Gauge>>(`/gauges/upcoming${qs({ within_days: windowDays, page_size: 200 })}`)
        : api<Page<Gauge>>(`/gauges${qs({
            page_size: 200, q: debouncedSearch || undefined,
            status: statusFilter === 'ALL' ? undefined : statusFilter,
          })}`),
    enabled: tab === 'all' || manage,
    placeholderData: keepPreviousData, // no skeleton flash per keystroke
  });
  // Accurate expired total for the banner for EVERY role: status filter
  // is gauges:read (the /expired report is manage-only), and a page-1
  // count undercounts >200 / inherits the current search+filter.
  const expiredTotal = useQuery({
    queryKey: ['gauges-expired-total'],
    queryFn: () => api<Page<Gauge>>(`/gauges${qs({ status: 'EXPIRED', page_size: 1 })}`),
  });
  const history = useQuery({
    queryKey: ['gauge-history', detailFor?.id],
    queryFn: () => api<CalibrationRecord[]>(`/gauges/${detailFor!.id}/calibrations`),
    enabled: !!detailFor,
  });
  const usage = useQuery({
    queryKey: ['gauge-usage', detailFor?.id],
    queryFn: () => api<Page<GaugeUsage>>(`/gauges/${detailFor!.id}/usage${qs({ page_size: 50 })}`),
    enabled: !!detailFor && manage,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['gauges'] });
    qc.invalidateQueries({ queryKey: ['gauges-expired-total'] });
    qc.invalidateQueries({ queryKey: ['gauge-history'] });
    qc.invalidateQueries({ queryKey: ['gauge-usage'] });
  };

  const save = useMutation({
    mutationFn: () => {
      const base = {
        name: form.name.trim(), gauge_type: form.gauge_type.trim(),
        serial_number: form.serial_number.trim() || null,
        range_min: optNumber(form.range_min), range_max: optNumber(form.range_max),
        range_unit: form.range_unit.trim() || null,
        resolution: optNumber(form.resolution),
        resolution_unit: form.resolution_unit.trim() || null,
        notes: form.notes.trim() || null,
      };
      return editing === 'new'
        ? api<Gauge>('/gauges', {
            method: 'POST',
            body: {
              ...base, code: form.code.trim(),
              certificate_number: form.certificate_number.trim() || null,
              last_calibration_date: form.last_calibration_date || null,
              calibration_due_date: form.calibration_due_date || null,
              calibrated_by: form.calibrated_by.trim() || null,
            },
          })
        : api<Gauge>(`/gauges/${(editing as Gauge).id}`, {
            method: 'PATCH',
            body: { ...base, expected_version: (editing as Gauge).version },
          });
    },
    onSuccess: () => {
      toast('success', editing === 'new' ? 'Gauge registered' : 'Gauge updated');
      setEditing(null); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const renew = useMutation({
    mutationFn: () => api<CalibrationRecord>(`/gauges/${renewFor!.id}/calibrations`, {
      method: 'POST',
      body: {
        certificate_number: renewForm.certificate_number.trim(),
        calibration_date: renewForm.calibration_date,
        due_date: renewForm.due_date,
        calibrated_by: renewForm.calibrated_by.trim() || null,
        notes: renewForm.notes.trim() || null,
      },
    }),
    onSuccess: (rec) => {
      toast('success', `Calibration recorded for ${renewFor!.code} — now ${rec.gauge ? STATUS_LABEL[rec.gauge.calibration_status] : 'updated'}`);
      if (rec.gauge) setDetailFor((d) => (d && d.id === rec.gauge!.id ? rec.gauge! : d));
      setRenewFor(null); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const toggleActive = useMutation({
    mutationFn: (g: Gauge) => g.is_active
      ? api(`/gauges/${g.id}`, { method: 'DELETE' })
      : api(`/gauges/${g.id}`, { method: 'PATCH', body: { is_active: true, expected_version: g.version } }),
    onSuccess: (_d, g) => {
      toast('success', g.is_active ? `${g.code} deactivated` : `${g.code} reactivated`);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const reminders = useMutation({
    mutationFn: () => api<{ gauges_flagged: unknown[]; notifications_created: number }>(
      '/gauges/reminders/run', { method: 'POST', body: { within_days: windowDays } }),
    onSuccess: (r) => toast('success',
      `Reminders: ${r.gauges_flagged.length} gauge(s) flagged, ${r.notifications_created} new in-app notification(s) for QM/Admin`),
    onError: (e) => toast('error', errText(e)),
  });

  const uploadCert = useMutation({
    mutationFn: ({ record, file }: { record: CalibrationRecord; file: File }) => {
      const fd = new FormData();
      fd.append('file', file);
      return api(`/gauges/${detailFor!.id}/calibrations/${record.id}/certificate`,
        { method: 'POST', formData: fd });
    },
    onSuccess: () => { toast('success', 'Certificate attached'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  async function downloadCert(record: CalibrationRecord) {
    try {
      const { blob, filename } = await apiBlob(
        `/gauges/${detailFor!.id}/calibrations/${record.id}/certificate`);
      downloadBlob(blob, filename ?? record.certificate?.file_name ?? 'certificate');
    } catch (e) { toast('error', errText(e)); }
  }

  const rows = useMemo(() => {
    const data = gauges.data?.data ?? [];
    const needle = search.trim().toLowerCase();
    const filtered = tab === 'all' || !needle ? data // q + status applied server-side
      : data.filter((g) => `${g.code} ${g.name} ${g.gauge_type} ${g.serial_number ?? ''}`
        .toLowerCase().includes(needle));
    // Action-needed first: expired gauges were buried last by code order
    // even though the banner above warns about them.
    const rank = (g: (typeof filtered)[number]) =>
      !g.is_active ? 4 : g.calibration_status === 'EXPIRED' ? 0
        : g.calibration_status === 'NO_CALIBRATION' ? 1 : 2;
    return [...filtered].sort((a, b) => rank(a) - rank(b)
      || (a.calibration_due_date ?? '9999').localeCompare(b.calibration_due_date ?? '9999')
      || a.code.localeCompare(b.code, undefined, { numeric: true }));
  }, [gauges.data, search, tab]);

  // Unknown is not zero: while loading / on error the banner must not
  // silently claim "no expired gauges" (false zero).
  useDeepLinkHighlight(
    !!deepLinkGaugeId
      && rows.some((g) => g.id === deepLinkGaugeId
        || g.code === deepLinkGaugeId),
    [rows.length]);
  useEffect(() => {
    if (!deepLinkGaugeId || deepLinkGaugeApplied.current) return;
    const found = rows.find((g) => g.id === deepLinkGaugeId
      || g.code === deepLinkGaugeId);
    if (found) {
      deepLinkGaugeApplied.current = true;
      setDetailFor(found); // open calibration history (existing pattern)
    }
  }, [deepLinkGaugeId, rows]);
  const expiredCount = expiredTotal.data?.total ?? null;
  const total = gauges.data?.total ?? 0;

  function openForm(g: Gauge | 'new') {
    setEditing(g);
    setForm(g === 'new' ? EMPTY_FORM : {
      code: g.code, name: g.name, gauge_type: g.gauge_type,
      serial_number: g.serial_number ?? '',
      range_min: g.range_min?.toString() ?? '', range_max: g.range_max?.toString() ?? '',
      range_unit: g.range_unit ?? '', resolution: g.resolution?.toString() ?? '',
      resolution_unit: g.resolution_unit ?? '', certificate_number: '',
      last_calibration_date: '', calibration_due_date: '', calibrated_by: '',
      notes: g.notes ?? '',
    });
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    const problem = validateGaugeForm(form, editing === 'new');
    if (problem) { toast('error', problem); return; }
    save.mutate();
  }
  function submitRenew(e: FormEvent) {
    e.preventDefault();
    const problem = validateRenewForm(renewForm);
    if (problem) { toast('error', problem); return; }
    renew.mutate();
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Gauge Calibration"
        sub="Gauge master · calibration validity is enforced by the server — expired gauges cannot be used in inspections"
        actions={manage ? (
          <button type="button" className="btn btn-primary" onClick={() => openForm('new')}>
            <Icon name="plus" size={15} /> Register Gauge
          </button>
        ) : undefined} />

      {expiredCount !== null && expiredCount > 0 && (
        <div className="banner banner-warn" role="alert"><Icon name="alertTriangle" size={18} />
          <div><b>{expiredCount} gauge(s) calibration expired</b>
            They are blocked from inspection use until renewed.</div>
        </div>
      )}
      {expiredTotal.isError && (
        <div className="banner banner-ng" role="alert"><Icon name="alertTriangle" size={18} />
          <div><b>Expired-gauge count could not be loaded</b>
            Do not assume zero expired gauges. {errText(expiredTotal.error)}{' '}
            <button type="button" className="btn btn-sm" onClick={() => expiredTotal.refetch()}>Retry</button></div>
        </div>
      )}
      {expiredTotal.isLoading && (
        <p className="muted small" role="status" style={{ margin: '0 0 12px' }}>
          Checking for expired gauges…</p>
      )}

      <div className="toolbar">
        <div className="chip-row" role="tablist" aria-label="Gauge reports">
          <button type="button" role="tab" aria-selected={tab === 'all'}
            className={`chip ${tab === 'all' ? 'active' : ''}`} onClick={() => setTab('all')}>
            All gauges
          </button>
          {manage && (
            <>
              <button type="button" role="tab" aria-selected={tab === 'expired'}
                className={`chip ${tab === 'expired' ? 'active' : ''}`} onClick={() => setTab('expired')}>
                Expired report
              </button>
              <button type="button" role="tab" aria-selected={tab === 'upcoming'}
                className={`chip ${tab === 'upcoming' ? 'active' : ''}`} onClick={() => setTab('upcoming')}>
                Upcoming calibration
              </button>
            </>
          )}
        </div>
        {manage && tab !== 'expired' && (
          <label className="small muted" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            Window (days)
            <input className="input" type="number" min={0} max={3650} value={withinDays}
              style={{ width: 84 }} aria-label="Reminder / upcoming window in days"
              onChange={(e) => setWithinDays(e.target.value)}
              onBlur={() => setWithinDays(String(windowDays))} />
          </label>
        )}
        {manage && (
          <button type="button" className="btn btn-sm" disabled={reminders.isPending}
            onClick={() => reminders.mutate()}>
            <Icon name="alerts" size={14} /> {reminders.isPending ? 'Sending…' : 'Run expiry reminders'}
          </button>
        )}
        <div className="search-box grow" style={{ maxWidth: 300, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search code, name, type, serial…"
            value={search} onChange={(e) => setSearch(e.target.value)}
            aria-label="Search gauges" />
        </div>
      </div>

      {tab === 'all' && (
        <div className="toolbar">
          <div className="chip-row">
            {['ALL', 'VALID', 'EXPIRED', 'NO_CALIBRATION', 'INACTIVE'].map((s) => (
              <button type="button" key={s} aria-pressed={statusFilter === s}
                className={`chip ${statusFilter === s ? 'active' : ''}`}
                onClick={() => setStatusFilter(s)}>
                {s === 'ALL' ? 'All statuses' : STATUS_LABEL[s as keyof typeof STATUS_LABEL]}
              </button>
            ))}
          </div>
        </div>
      )}

      {!gauges.isLoading && !gauges.isError && (
        <p className="muted small" style={{ margin: '0 0 8px' }}>
          Showing {rows.length} of {total} gauge(s)
          {total > (gauges.data?.data.length ?? 0)
            ? ' — list capped at 200; narrow with search/status to see the rest.' : ''}
        </p>
      )}

      {gauges.isLoading ? <SkeletonRows rows={8} />
        : gauges.isError ? <ErrorState error={gauges.error} onRetry={() => gauges.refetch()} />
        : rows.length === 0 ? (
          <EmptyState icon="gauge"
            title={tab === 'expired' ? 'No expired gauges' : tab === 'upcoming' ? 'Nothing due in this window' : 'No gauges match'}
            hint={tab === 'all' && manage && !search.trim() && statusFilter === 'ALL'
              ? 'Register the first gauge with its calibration certificate and due date.'
              : 'Try another search, status or window.'} />
        ) : (
          <div className="table-wrap"><table style={{ minWidth: 1100 }}>
            <thead><tr>
              <th>Gauge ID</th><th>Gauge</th><th>Range</th><th>Certificate</th>
              <th>Calibration due</th><th>Status</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr></thead>
            <tbody>
              {rows.map((g) => (
                <tr key={g.id} data-deeplink-id={g.id}
                  className={g.id === deepLinkGaugeId
                    || g.code === deepLinkGaugeId
                    ? 'ai-deeplink-highlight' : undefined}
                  style={g.is_active ? undefined : { opacity: 0.55 }}>
                  <td className="td-main mono">{g.code}</td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{g.name}</div>
                    <div className="td-sub">{g.gauge_type}{g.serial_number ? ` · S/N ${g.serial_number}` : ''}</div>
                  </td>
                  <td>{rangeLabel(g)}{g.resolution != null
                    ? <div className="td-sub">res. {g.resolution} {g.resolution_unit ?? ''}</div> : null}</td>
                  <td className="mono small">{g.certificate_number ?? '—'}
                    {g.last_calibration_date
                      ? <div className="td-sub">cal. {fmtDay(g.last_calibration_date)}</div> : null}</td>
                  <td>{dueLabel(g)}</td>
                  <td><span className={`pill ${expiryPillClass(g, windowDays)}`}>
                    <i className="pill-dot" />{STATUS_LABEL[g.calibration_status]}
                    {isDueSoon(g, windowDays) ? ' · due soon' : ''}</span></td>
                  <td>
                    <div className="row-actions">
                      <button type="button" className="btn btn-sm" onClick={() => setDetailFor(g)}>
                        <Icon name="eye" size={14} /> History
                      </button>
                      {manage && (
                        <button type="button" className="btn btn-sm"
                          onClick={() => {
                            setRenewFor(g);
                            setRenewForm({ certificate_number: '', calibration_date: '',
                              due_date: '', calibrated_by: '', notes: '' });
                          }}>
                          <Icon name="sync" size={14} /> Renew
                        </button>
                      )}
                      {manage && <button type="button" className="btn btn-sm" onClick={() => openForm(g)}>Edit</button>}
                      {manage && (
                        <button type="button" className={`btn btn-sm ${g.is_active ? '' : 'btn-ok'}`}
                          disabled={toggleActive.isPending}
                          onClick={() => {
                            if (!g.is_active || window.confirm(
                              `Deactivate ${g.code}? Inspectors will no longer be able to use it.`))
                              toggleActive.mutate(g);
                          }}>
                          {g.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {editing && (
        <Modal title={editing === 'new' ? 'Register Gauge' : `Edit ${editing.code}`}
          onClose={() => setEditing(null)} wide>
          <form onSubmit={submit}>
            <div className="form-grid">
              <div className="field"><label htmlFor="gauge-code">Gauge ID / code</label>
                <input id="gauge-code" className="input mono" maxLength={64} value={form.code}
                  disabled={editing !== 'new'} placeholder="e.g. MIC-001"
                  onChange={(e) => setForm({ ...form, code: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-type">Gauge type</label>
                <input id="gauge-type" className="input" maxLength={128} value={form.gauge_type}
                  placeholder="e.g. Micrometer"
                  onChange={(e) => setForm({ ...form, gauge_type: e.target.value })} /></div>
              <div className="field full"><label htmlFor="gauge-name">Gauge name</label>
                <input id="gauge-name" className="input" maxLength={255} value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-serial">Serial number</label>
                <input id="gauge-serial" className="input mono" maxLength={128} value={form.serial_number}
                  onChange={(e) => setForm({ ...form, serial_number: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-unit">Range unit</label>
                <input id="gauge-unit" className="input" maxLength={32} value={form.range_unit}
                  placeholder="e.g. mm"
                  onChange={(e) => setForm({ ...form, range_unit: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-min">Range min</label>
                <input id="gauge-min" className="input" type="number" step="any" value={form.range_min}
                  onChange={(e) => setForm({ ...form, range_min: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-max">Range max</label>
                <input id="gauge-max" className="input" type="number" step="any" value={form.range_max}
                  onChange={(e) => setForm({ ...form, range_max: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-res">Resolution</label>
                <input id="gauge-res" className="input" type="number" step="any" value={form.resolution}
                  onChange={(e) => setForm({ ...form, resolution: e.target.value })} /></div>
              <div className="field"><label htmlFor="gauge-res-unit">Resolution unit</label>
                <input id="gauge-res-unit" className="input" maxLength={32} value={form.resolution_unit}
                  onChange={(e) => setForm({ ...form, resolution_unit: e.target.value })} /></div>
              {editing === 'new' && (
                <>
                  <div className="field full"><b>Initial calibration (optional — all three together)</b></div>
                  <div className="field"><label htmlFor="gauge-cert">Certificate number</label>
                    <input id="gauge-cert" className="input mono" maxLength={128} value={form.certificate_number}
                      onChange={(e) => setForm({ ...form, certificate_number: e.target.value })} /></div>
                  <div className="field"><label htmlFor="gauge-agency">Calibrated by (agency)</label>
                    <input id="gauge-agency" className="input" maxLength={255} value={form.calibrated_by}
                      onChange={(e) => setForm({ ...form, calibrated_by: e.target.value })} /></div>
                  <div className="field"><label htmlFor="gauge-cal-date">Last calibration date</label>
                    <input id="gauge-cal-date" className="input" type="date" lang="en-GB" max={utcToday()} value={form.last_calibration_date}
                      onChange={(e) => setForm({ ...form, last_calibration_date: e.target.value })} /><span className="hint">DD/MM/YYYY</span></div>
                  <div className="field"><label htmlFor="gauge-due-date">Calibration due date</label>
                    <input id="gauge-due-date" className="input" type="date" lang="en-GB" value={form.calibration_due_date}
                      onChange={(e) => setForm({ ...form, calibration_due_date: e.target.value })} /><span className="hint">DD/MM/YYYY</span></div>
                </>
              )}
              <div className="field full"><label htmlFor="gauge-notes">Notes (optional)</label>
                <input id="gauge-notes" className="input" value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })} /></div>
            </div>
            {editing !== 'new' && (
              <p className="muted small">Calibration certificate/dates change only via Renew,
                so calibration history is never rewritten.</p>
            )}
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={save.isPending}>
                {save.isPending ? 'Saving…' : editing === 'new' ? 'Register Gauge' : 'Save Gauge'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {renewFor && (
        <Modal title={`Record calibration — ${renewFor.code}`} onClose={() => setRenewFor(null)}>
          <form onSubmit={submitRenew}>
            <p className="muted small" style={{ marginTop: 0 }}>
              Current: {STATUS_LABEL[renewFor.calibration_status]}
              {renewFor.calibration_due_date ? ` · due ${fmtDay(renewFor.calibration_due_date)}` : ''}.
              The previous calibration record and past inspection snapshots are preserved.
            </p>
            <div className="form-grid">
              <div className="field"><label htmlFor="renew-cert">Certificate number</label>
                <input id="renew-cert" className="input mono" maxLength={128} value={renewForm.certificate_number}
                  onChange={(e) => setRenewForm({ ...renewForm, certificate_number: e.target.value })} /></div>
              <div className="field"><label htmlFor="renew-agency">Calibrated by (agency)</label>
                <input id="renew-agency" className="input" maxLength={255} value={renewForm.calibrated_by}
                  onChange={(e) => setRenewForm({ ...renewForm, calibrated_by: e.target.value })} /></div>
              <div className="field"><label htmlFor="renew-date">Calibration date</label>
                <input id="renew-date" className="input" type="date" lang="en-GB" max={utcToday()} value={renewForm.calibration_date}
                  onChange={(e) => setRenewForm({ ...renewForm, calibration_date: e.target.value })} /><span className="hint">DD/MM/YYYY</span></div>
              <div className="field"><label htmlFor="renew-due">Due date</label>
                <input id="renew-due" className="input" type="date" lang="en-GB" value={renewForm.due_date}
                  onChange={(e) => setRenewForm({ ...renewForm, due_date: e.target.value })} /><span className="hint">DD/MM/YYYY</span></div>
              <div className="field full"><label htmlFor="renew-notes">Notes (optional)</label>
                <input id="renew-notes" className="input" value={renewForm.notes}
                  onChange={(e) => setRenewForm({ ...renewForm, notes: e.target.value })} /></div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setRenewFor(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={renew.isPending}>
                {renew.isPending ? 'Saving…' : 'Record Calibration'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {detailFor && (
        <Modal title={`Gauge ${detailFor.code} — calibration history`}
          onClose={() => setDetailFor(null)} wide>
          <p className="muted small" style={{ marginTop: 0 }}>
            {detailFor.name} · {detailFor.gauge_type}
            {detailFor.serial_number ? ` · S/N ${detailFor.serial_number}` : ''}
            {' · '}{rangeLabel(detailFor)} · {STATUS_LABEL[detailFor.calibration_status]}
          </p>
          {history.isLoading ? <SkeletonRows rows={3} />
            : history.isError ? <ErrorState error={history.error} onRetry={() => history.refetch()} />
            : (history.data ?? []).length === 0
              ? <p className="muted">No calibration records yet.</p>
              : (
                <div className="table-wrap"><table style={{ minWidth: 680 }}>
                  <thead><tr><th>Certificate</th><th>Calibrated</th><th>Due</th>
                    <th>Agency</th><th>Attachment</th></tr></thead>
                  <tbody>
                    {(history.data ?? []).map((r) => (
                      <tr key={r.id}>
                        <td className="td-main mono">{r.certificate_number}</td>
                        <td>{fmtDay(r.calibration_date)}</td>
                        <td>{fmtDay(r.due_date)}</td>
                        <td>{r.calibrated_by ?? '—'}</td>
                        <td>
                          <div className="row-actions">
                            {r.certificate && (
                              <button type="button" className="btn btn-sm"
                                onClick={() => downloadCert(r)}>
                                <Icon name="download" size={14} /> {r.certificate.file_name ?? 'Certificate'}
                              </button>
                            )}
                            {manage && (
                              <button type="button" className="btn btn-sm"
                                disabled={uploadCert.isPending}
                                aria-label={`Upload certificate for ${r.certificate_number}`}
                                onClick={() => { setCertTarget(r); certInput.current?.click(); }}>
                                <Icon name="upload" size={14} /> {uploadCert.isPending && certTarget?.id === r.id
                                  ? 'Uploading…' : `${r.certificate ? 'Replace' : 'Upload'} PDF/JPG/PNG`}
                              </button>
                            )}
                            {!r.certificate && !manage && <span className="muted small">None</span>}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
          <h3 style={{ marginBottom: 6 }}>Usage history</h3>
          {!manage ? <p className="muted small">Usage history is available with gauge-manage access (QE / QM / Administrator).</p>
            : usage.isLoading ? <SkeletonRows rows={3} />
            : usage.isError ? <ErrorState error={usage.error} onRetry={() => usage.refetch()} />
            : (usage.data?.data ?? []).length === 0
              ? <p className="muted">This gauge has not been used in an inspection yet.</p>
              : (
                <div className="table-wrap"><table style={{ minWidth: 680 }}>
                  <thead><tr><th>Inspection</th><th>Checkpoint</th><th>Measurement</th>
                    <th>Validity at use</th><th>Used at</th></tr></thead>
                  <tbody>
                    {(usage.data?.data ?? []).map((u) => (
                      <tr key={u.id}>
                        <td className="td-main mono">{u.inspection_number ?? 'Draft inspection'}
                          <div className="td-sub">{u.inspection_status ?? ''}</div></td>
                        <td>{u.checkpoint_code ?? '—'}</td>
                        <td>{u.measurement_value ?? '—'} {u.measurement_unit ?? ''}</td>
                        <td>{u.snapshot.calibration_status_at_use ?? '—'}
                          <div className="td-sub">cert {u.snapshot.certificate_number ?? '—'}
                            {u.snapshot.calibration_due_date ? ` · due ${fmtDay(u.snapshot.calibration_due_date)}` : ''}</div></td>
                        <td>{fmtDate(u.used_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
          <input ref={certInput} type="file" accept="application/pdf,image/jpeg,image/png"
            style={{ display: 'none' }} aria-hidden="true" tabIndex={-1}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = '';
              if (!file || !certTarget) return;
              const problem = validateCertificateFile(file);
              if (problem) { toast('error', problem); return; }
              uploadCert.mutate({ record: certTarget, file });
            }} />
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setDetailFor(null)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}
