/** Mold Life & Shot-Count PM (Module 5) — registry with dual progress
 * bars (PM interval + lifetime wear), honest UNINITIALIZED/No Data,
 * CSV shot import, PLC webhook API modal. Obsidian/Daylight via the
 * shared shell tokens; lime is the only primary accent, amber/red are
 * semantic PM bands only. */
import { useRef, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { canManageMolds, canMoldMaster, canMoldPm } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText,
  useToast,
} from '../ui';
import type { Page } from '../types';
import {
  CSV_TEMPLATE, PLC_CANONICAL, barWidth, fmtShots, pmAlertLabel, pmBand,
  statusPillClass, totalShotsLabel, type CsvImportResult, type Mold,
} from '../molds';

function DualBar({ label, percent, detail }: {
  label: string; percent: number | null; detail: string;
}) {
  const width = barWidth(percent);
  const band = pmBand(percent);
  const color = band === 'ng' ? 'var(--ng)'
    : band === 'warn' ? 'var(--warn)' : 'var(--lime)';
  return (
    <div style={{ minWidth: 170 }}>
      <div className="small muted" style={{ display: 'flex', justifyContent: 'space-between' }}>
        <span>{label}</span>
        <span className="mono">{percent === null ? 'No Data' : `${percent.toFixed(1)}%`}</span>
      </div>
      <div className="bar-track" role="progressbar" aria-label={label}
        aria-valuenow={width ?? undefined} aria-valuemin={0} aria-valuemax={100}>
        {width !== null && (
          <div className="bar-fill" style={{ width: `${width}%`, background: color }} />
        )}
      </div>
      <div className="td-sub">{detail}</div>
    </div>
  );
}

const EMPTY = {
  mold_code: '', name: '', cavity_count: '1', pm_interval_shots: '',
  rated_life_shots: '', total_shots: '', shots_since_pm: '',
  pm_lock_mode: 'WARN',
};

export default function Molds() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const master = canMoldMaster(user);
  const manage = canManageMolds(user);
  const pmWork = canMoldPm(user);
  const [search, setSearch] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [showPlc, setShowPlc] = useState(false);
  const [importResult, setImportResult] = useState<CsvImportResult | null>(null);
  const csvInput = useRef<HTMLInputElement>(null);

  const molds = useQuery({
    queryKey: ['molds', search],
    queryFn: () => api<Page<Mold>>(`/molds${qs({ page_size: 200, q: search || undefined })}`),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['molds'] });

  const create = useMutation({
    mutationFn: () => api<Mold>('/molds', {
      method: 'POST',
      body: {
        mold_code: form.mold_code.trim(),
        name: form.name.trim() || null,
        cavity_count: Number(form.cavity_count),
        pm_interval_shots: form.pm_interval_shots ? Number(form.pm_interval_shots) : null,
        rated_life_shots: form.rated_life_shots ? Number(form.rated_life_shots) : null,
        // Blank = UNINITIALIZED (null), never a fake 0.
        total_shots: form.total_shots ? Number(form.total_shots) : null,
        shots_since_pm: form.shots_since_pm ? Number(form.shots_since_pm) : null,
        pm_lock_mode: form.pm_lock_mode,
      },
    }),
    onSuccess: (m) => {
      toast('success', `Mold ${m.mold_code} registered`);
      setShowForm(false); setForm(EMPTY); invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const importCsv = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append('file', file);
      return api<CsvImportResult>('/molds/import-shots-csv', {
        method: 'POST', formData: fd,
      });
    },
    onSuccess: (r) => {
      setImportResult(r);
      toast(r.errors.length ? 'info' : 'success',
        `CSV import: ${r.imported} imported, ${r.duplicates} duplicate(s), ${r.errors.length} row error(s)`);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const doPm = useMutation({
    mutationFn: (mold: Mold) => api(`/molds/${mold.id}/pm`, {
      method: 'POST', body: { pm_type: 'CLEANING' },
    }),
    onSuccess: () => { toast('success', 'PM recorded — awaiting 4-eyes verification'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  const rows = molds.data?.data ?? [];
  const overdue = rows.filter((m) => (m.pm_percent ?? 0) >= 100).length;

  return (
    <div>
      <PageHead title="Mold Life & PM"
        sub="Shot-count PM · Lifetime wear · WARN/BLOCK release lock (IST)"
        actions={(
          <>
            <button type="button" className="btn" onClick={() => setShowPlc(true)}>
              <Icon name="settings" size={15} /> PLC API
            </button>
            {manage && (
              <>
                <input ref={csvInput} type="file" accept=".csv,text/csv" hidden
                  aria-label="Import shots CSV"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) importCsv.mutate(f);
                    e.target.value = '';
                  }} />
                <button type="button" className="btn" disabled={importCsv.isPending}
                  onClick={() => csvInput.current?.click()}>
                  <Icon name="upload" size={15} /> Import shots CSV
                </button>
              </>
            )}
            {master && (
              <button type="button" className="btn btn-primary" onClick={() => setShowForm(true)}>
                <Icon name="plus" size={15} /> Register mold
              </button>
            )}
          </>
        )} />

      {overdue > 0 && (
        <div className="banner banner-ng" role="alert">
          <Icon name="alertTriangle" size={18} />
          {overdue} mold(s) PM OVERDUE (≥100% of PM interval).
          BLOCK lock-mode molds stop production release until PM is verified.
        </div>
      )}
      {importResult && importResult.errors.length > 0 && (
        <div className="banner banner-warn" role="alert">
          CSV row errors: {importResult.errors.map((e) => `line ${e.line}: ${e.error}`).join('; ')}
        </div>
      )}

      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 320 }}>
          <input className="input" placeholder="Search mold code…"
            aria-label="Search mold code" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
        <span className="muted small">{molds.data?.total ?? 0} mold(s)</span>
      </div>

      {molds.isPending ? <SkeletonRows />
        : molds.isError ? <ErrorState error={molds.error} onRetry={() => molds.refetch()} />
        : rows.length === 0 ? (
          <EmptyState icon="machine" title="No molds registered"
            hint="Register a mold with its cavity count and PM interval. Leave total shots blank if the lifetime counter is not initialized — it will show UNINITIALIZED / No Data, never 0." />
        ) : (
          <div className="table-wrap"><table style={{ minWidth: 1080 }}>
            <thead><tr>
              <th>Mold</th><th>Mounted</th><th>PM interval</th>
              <th>Lifetime wear</th><th>Lock</th><th>Status</th><th />
            </tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id}>
                  <td className="td-main mono">{m.mold_code}
                    <div className="td-sub">
                      {m.name ?? ''}{m.part_number ? ` · ${m.part_number}` : ''}
                      {` · ${m.cavity_count} cavit${m.cavity_count === 1 ? 'y' : 'ies'}`}
                      {m.is_demo ? ' · DEMO' : ''}
                    </div>
                  </td>
                  <td className="mono">{m.mounted_machine_code ?? '—'}</td>
                  <td>
                    <DualBar label="Since PM" percent={m.pm_percent}
                      detail={`${fmtShots(m.shots_since_pm)} / ${fmtShots(m.pm_interval_shots)} shots${pmAlertLabel(m.pm_percent) ? ` · ${pmAlertLabel(m.pm_percent)}` : ''}`} />
                  </td>
                  <td>
                    <DualBar label="Lifetime" percent={m.life_percent}
                      detail={`${totalShotsLabel(m)} / ${fmtShots(m.rated_life_shots)} rated`} />
                  </td>
                  <td><span className={`pill ${m.pm_lock_mode === 'BLOCK' ? 'pill-ng' : 'pill-muted'}`}>
                    <i className="pill-dot" />{m.pm_lock_mode}</span></td>
                  <td><span className={`pill ${statusPillClass(m.status)}`}>
                    <i className="pill-dot" />{m.status.replace('_', ' ')}</span></td>
                  <td><div className="row-actions">
                    {pmWork && m.status !== 'RETIRED' && m.status !== 'IN_PM' && (
                      <button type="button" className="btn btn-sm"
                        disabled={doPm.isPending} onClick={() => doPm.mutate(m)}>
                        Record PM
                      </button>
                    )}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {showForm && (
        <Modal title="Register mold" onClose={() => setShowForm(false)}>
          <form onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }}>
            <div className="form-grid">
              <div className="field"><label htmlFor="mold-code">Mold code</label>
                <input id="mold-code" className="input mono" required maxLength={64}
                  value={form.mold_code}
                  onChange={(e) => setForm({ ...form, mold_code: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-name">Name</label>
                <input id="mold-name" className="input" maxLength={255}
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-cavity">Cavity count</label>
                <input id="mold-cavity" className="input" type="number" min={1} required
                  value={form.cavity_count}
                  onChange={(e) => setForm({ ...form, cavity_count: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-interval">PM interval (shots)</label>
                <input id="mold-interval" className="input" type="number" min={1}
                  value={form.pm_interval_shots}
                  onChange={(e) => setForm({ ...form, pm_interval_shots: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-rated">Rated life (shots)</label>
                <input id="mold-rated" className="input" type="number" min={1}
                  value={form.rated_life_shots}
                  onChange={(e) => setForm({ ...form, rated_life_shots: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-total">Total shots (blank = UNINITIALIZED)</label>
                <input id="mold-total" className="input" type="number" min={0}
                  value={form.total_shots}
                  onChange={(e) => setForm({ ...form, total_shots: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-since">Shots since PM</label>
                <input id="mold-since" className="input" type="number" min={0}
                  value={form.shots_since_pm}
                  onChange={(e) => setForm({ ...form, shots_since_pm: e.target.value })} /></div>
              <div className="field"><label htmlFor="mold-lock">PM lock mode (QM only for BLOCK)</label>
                <select id="mold-lock" className="input" value={form.pm_lock_mode}
                  onChange={(e) => setForm({ ...form, pm_lock_mode: e.target.value })}>
                  <option value="WARN">WARN — alert only</option>
                  <option value="BLOCK">BLOCK — stop release when overdue</option>
                </select></div>
            </div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary" disabled={create.isPending}>
                Register mold
              </button>
              <button type="button" className="btn" onClick={() => setShowForm(false)}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}

      {showPlc && (
        <Modal title="PLC shot-count API" onClose={() => setShowPlc(false)} wide>
          <p className="small">
            POST <code className="mono">/api/v1/molds/&lt;mold_id&gt;/shots</code> with
            {' '}<code className="mono">source: "PLC_WEBHOOK"</code>. No JWT — send header
            {' '}<code className="mono">X-Mold-Plc-Signature</code> = hex HMAC-SHA256
            (env <code className="mono">MOLD_PLC_HMAC_KEY</code>, separate from JWT;
            fail-closed when unset) over the canonical string:
          </p>
          <pre className="mono small" style={{ whiteSpace: 'pre-wrap' }}>{PLC_CANONICAL}</pre>
          <p className="small muted">
            client_event_id is the idempotency key — replays never double-count.
            CSV import columns:
          </p>
          <pre className="mono small" style={{ whiteSpace: 'pre-wrap' }}>{CSV_TEMPLATE}</pre>
          <div className="row-actions">
            <button type="button" className="btn btn-primary" onClick={() => setShowPlc(false)}>Done</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
