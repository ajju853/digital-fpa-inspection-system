import { useMemo, useRef, useState, type DragEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { downloadBlob } from '../api';
import { useAuth } from '../auth';
import {
  EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, errText, fmtDate, useToast,
} from '../ui';
import {
  IMPORT_MODES, MAX_IMPORT_BYTES, ROW_STATUS_META, allowedEntities, canCommit, commitBlockedReason, commitImport,
  countsText, downloadImportErrors, downloadTemplate, entityLabel, fetchImportHistory,
  formatRowValues, importErrorText, previewImport, uploadedByLabel, validateImportFile,
  type ImportCommitResult, type ImportEntity, type ImportMode, type ImportPreview, type PreviewRowStatus,
} from '../bulkImport';

const ROW_RENDER_CAP = 300;
type StatusFilter = 'ALL' | PreviewRowStatus;

export default function BulkImport() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const allowed = useMemo(() => allowedEntities(user), [user]);
  const [entity, setEntity] = useState<ImportEntity | null>(null);
  const activeEntity: ImportEntity | null = entity && allowed.some((e) => e.id === entity)
    ? entity : (allowed[0]?.id ?? null);
  const [mode, setMode] = useState<ImportMode>('create_only');
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [previewMode, setPreviewMode] = useState<ImportMode>('create_only');
  const [previewEntity, setPreviewEntity] = useState<ImportEntity | null>(null);
  const [result, setResult] = useState<ImportCommitResult | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');
  const [downloading, setDownloading] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false); // validate/commit in flight: inputs locked

  const history = useQuery({ queryKey: ['import-history'], queryFn: fetchImportHistory });

  // Any change to entity/mode/file invalidates the preview: a stale job must
  // never be committable against different inputs than it was validated with.
  function resetPreview() {
    setPreview(null); setPreviewEntity(null); setResult(null); setStatusFilter('ALL');
  }
  function pickEntity(next: ImportEntity) { if (!busy) { setEntity(next); resetPreview(); } }
  function pickMode(next: ImportMode) { if (!busy) { setMode(next); resetPreview(); } }
  function pickFile(next: File | null) {
    if (busy) return;
    resetPreview();
    if (!next) { setFile(null); return; }
    const problem = validateImportFile(next);
    if (problem) { setFile(null); toast('error', problem); return; }
    setFile(next);
  }
  function onDrop(e: DragEvent) {
    e.preventDefault(); setDragOver(false);
    if ((e.dataTransfer.files?.length ?? 0) > 1) {
      toast('error', 'Drop one .xlsx file at a time.'); return;
    }
    pickFile(e.dataTransfer.files?.[0] ?? null);
  }

  async function runDownload(key: string, fn: () => Promise<{ blob: Blob; filename: string | null }>, fallback: string, done: string) {
    setDownloading(key);
    try {
      const { blob, filename } = await fn();
      downloadBlob(blob, filename ?? fallback);
      toast('success', done);
    } catch (e) { toast('error', errText(e)); } finally { setDownloading(null); }
  }

  const validate = useMutation({
    mutationFn: () => previewImport(activeEntity!, file!, mode),
    onMutate: () => setBusy(true),
    onSettled: () => setBusy(false),
    onSuccess: (p) => {
      setPreview(p); setPreviewMode(mode); setPreviewEntity(activeEntity);
      setResult(null); setStatusFilter('ALL');
      toast(p.invalid_count > 0 ? 'info' : 'success',
        `Validated ${p.total} rows — ${p.valid_count} valid, ${p.invalid_count} invalid, ${p.duplicate_count} duplicate, ${p.existing_count} existing. Nothing imported yet.`);
      qc.invalidateQueries({ queryKey: ['import-history'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  const commit = useMutation({
    // Commit against the entity the preview was validated for, never
    // whatever happens to be selected when the button is clicked.
    mutationFn: () => commitImport(previewEntity ?? activeEntity!, preview!.job_id),
    onMutate: () => setBusy(true),
    onSettled: () => setBusy(false),
    onSuccess: (r) => {
      setResult(r);
      toast(r.failed > 0 ? 'info' : 'success',
        `Import complete — ${r.created} created, ${r.updated} updated, ${r.skipped} skipped`
        + (r.failed > 0 ? ` (including ${r.failed} invalid/duplicate).` : '.'));
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['machines'] });
      qc.invalidateQueries({ queryKey: ['parts'] });
      qc.invalidateQueries({ queryKey: ['templates'] });
      qc.invalidateQueries({ queryKey: ['qr-label-machines'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  function confirmCommit() {
    if (!preview || !activeEntity) return;
    const label = entityLabel(previewEntity ?? activeEntity);
    const updates = previewMode === 'create_or_update' ? ` and update ${preview.existing_count} existing` : '';
    if (window.confirm(
      `Import ${label} now? This will create ${preview.valid_count} new record(s)${updates}. `
      + `${preview.invalid_count + preview.duplicate_count} invalid/duplicate row(s) will be skipped. This cannot be undone from here.`)) {
      commit.mutate();
    }
  }

  const filteredRows = useMemo(() => {
    const rows = preview?.rows ?? [];
    return statusFilter === 'ALL' ? rows : rows.filter((r) => r.status === statusFilter);
  }, [preview, statusFilter]);

  const historyCard = (
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="card-head" style={{ padding: '20px 22px 0' }}>
          <div><h2>Import History</h2><div className="sub">Every validation and import job, with its error report</div></div>
          <button type="button" className="btn btn-sm right" disabled={history.isFetching} onClick={() => history.refetch()}>
            <Icon name="sync" size={14} /> {history.isFetching ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
        <div style={{ padding: '0 22px 20px' }}>
          {history.isLoading ? <SkeletonRows rows={3} />
            : history.isError ? <ErrorState error={history.error} onRetry={() => history.refetch()} />
            : (history.data?.data ?? []).length === 0
              ? <EmptyState icon="upload" title="No imports yet"
                  hint={allowed.length ? 'Validate a template file above — the job will appear here with its counts and error report.' : 'Import jobs run by an Administrator will appear here with counts and error reports.'} />
              : (
                <div className="table-wrap" style={{ boxShadow: 'none' }}><table style={{ minWidth: 1000 }}>
                  <thead><tr><th>Entity</th><th>File</th><th>Status</th><th>Counts</th><th>Uploaded by</th><th>When</th><th style={{ textAlign: 'right' }}>Error report</th></tr></thead>
                  <tbody>
                    {(history.data?.data ?? []).map((h) => (
                      <tr key={h.id}>
                        <td className="td-main">{entityLabel(h.entity_type)}</td>
                        <td className="mono small">{h.file_name}</td>
                        <td><StatusPill status={h.status} /></td>
                        <td className="small muted">{countsText(h.counts)}</td>
                        <td>{uploadedByLabel(h.uploaded_by, h.uploaded_by_username)}</td>
                        <td className="muted">{fmtDate(h.created_at)}</td>
                        <td style={{ textAlign: 'right' }}>
                          <button type="button" className="btn btn-sm" disabled={downloading === h.id}
                            aria-label={`Download error report for ${h.file_name}`}
                            onClick={() => runDownload(h.id, () => downloadImportErrors(h.id),
                              `${h.entity_type}-import-errors.xlsx`, 'Error report downloaded')}>
                            <Icon name="download" size={14} /> {downloading === h.id ? 'Preparing…' : 'Errors (.xlsx)'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
        </div>
      </div>
  );

  if (allowed.length === 0 || !activeEntity) {
    // QM matrix cell is View: history only, no upload/template UI.
    // (Route guard already excludes Inspector/QE.)
    return (
      <>
        <PageHead title="Bulk Import" sub="Import history — uploads are an Administrator action" />
        <div className="banner banner-info" role="note"><Icon name="eye" size={18} />
          <div><b>Read-only for your role</b>
            You can review past import jobs and error reports. Uploading and committing
            imports needs an Administrator.</div>
        </div>
        {historyCard}
      </>
    );
  }

  const meta = allowed.find((e) => e.id === activeEntity)!;
  const blocked = commitBlockedReason(preview, previewMode);
  const committed = result !== null;

  const summaryCards = preview ? [
    { label: 'Total rows', value: preview.total, icon: 'clipboardList', color: 'var(--secondary)', tint: 'rgba(255,255,255,.05)' },
    { label: 'Valid', value: preview.valid_count, icon: 'check', color: 'var(--ok)', tint: 'var(--ok-bg)' },
    { label: 'Invalid', value: preview.invalid_count, icon: 'x', color: 'var(--ng)', tint: 'var(--ng-bg)' },
    { label: 'Duplicates in file', value: preview.duplicate_count, icon: 'copy', color: 'var(--warn)', tint: 'var(--warn-bg)' },
    { label: 'Already exists', value: preview.existing_count, icon: 'eye', color: 'var(--secondary)', tint: 'rgba(255,255,255,.05)' },
  ] : [];

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Bulk Import"
        sub="Download the template, fill it in, validate — nothing is written until you confirm the preview"
        actions={(
          <button type="button" className="btn" disabled={downloading === 'template'}
            onClick={() => runDownload('template', () => downloadTemplate(activeEntity),
              `${activeEntity}-import-template.xlsx`, `${meta.label} template downloaded`)}>
            <Icon name="download" size={15} /> {downloading === 'template' ? 'Preparing…' : `Download ${meta.label} Template`}
          </button>
        )} />

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="form-grid">
          <div className="field">
            <label>Import</label>
            <div className="chip-row" role="group" aria-label="Entity to import">
              {allowed.map((e) => (
                <button key={e.id} type="button" aria-pressed={activeEntity === e.id}
                  disabled={busy} className={`chip ${activeEntity === e.id ? 'active' : ''}`} onClick={() => pickEntity(e.id)}>
                  <Icon name={e.icon} size={14} /> {e.label}
                </button>
              ))}
            </div>
            <span className="hint">{meta.hint}</span>
          </div>
          <div className="field">
            <label>Mode</label>
            <div className="chip-row" role="group" aria-label="Import mode">
              {IMPORT_MODES.map((m) => (
                <button key={m.id} type="button" aria-pressed={mode === m.id}
                  disabled={busy} className={`chip ${mode === m.id ? 'active' : ''}`} onClick={() => pickMode(m.id)}>
                  {m.label}
                </button>
              ))}
            </div>
            <span className="hint">{IMPORT_MODES.find((m) => m.id === mode)?.hint}</span>
          </div>
        </div>

        <div className={`dropzone ${dragOver ? 'drag' : ''}`} style={{ marginTop: 18 }}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)} onDrop={onDrop}>
          <div className="empty-icon"><Icon name="upload" size={28} /></div>
          {file ? (
            <>
              <h3 style={{ fontSize: 15.5 }}>{file.name}</h3>
              <p>{file.size >= 1024 * 1024 ? `${(file.size / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(file.size / 1024))} KB`} · ready to validate against {meta.label} ({IMPORT_MODES.find((m) => m.id === mode)?.label}).</p>
              <div className="chip-row" style={{ justifyContent: 'center' }}>
                <button type="button" className="btn btn-sm" disabled={busy} onClick={() => fileInput.current?.click()}>Choose a different file</button>
                <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => pickFile(null)}>Remove</button>
              </div>
            </>
          ) : (
            <>
              <h3 style={{ fontSize: 15.5 }}>Drag &amp; drop your .xlsx file here</h3>
              <p>Use the downloaded {meta.label.toLowerCase()} template so columns match. Max {MAX_IMPORT_BYTES / (1024 * 1024)} MB, up to 5,000 rows. Validation never writes data — you review every row first.</p>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => fileInput.current?.click()}>
                <Icon name="upload" size={15} /> Choose File
              </button>
            </>
          )}
          <input ref={fileInput} type="file" accept=".xlsx" hidden aria-label={`Choose ${meta.label} import file`}
            onChange={(e) => { pickFile(e.target.files?.[0] ?? null); e.target.value = ''; }} />
        </div>

        {validate.isPending && (
          <div style={{ marginTop: 16 }} role="status" aria-live="polite">
            <div className="small muted" style={{ marginBottom: 6 }}>Uploading &amp; validating every row…</div>
            <div className="bar-track"><div className="bar-fill" style={{ width: '65%' }} /></div>
          </div>
        )}

        <div className="modal-foot" style={{ justifyContent: 'flex-start' }}>
          <button type="button" className="btn btn-primary" disabled={!file || validate.isPending || busy}
            onClick={() => validate.mutate()}>
            {validate.isPending ? <span className="spinner" /> : <Icon name="check" size={15} />}
            {validate.isPending ? 'Validating…' : 'Validate File'}
          </button>
          {!file && <span className="small muted">Choose a file to enable validation.</span>}
        </div>
      </div>

      {preview && (
        <>
          <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(auto-fill,minmax(min(160px,100%),1fr))' }}>
            {summaryCards.map((c, i) => (
              <div className="kpi" key={c.label} style={{ animationDelay: `${i * 45}ms` }}>
                <span className="kpi-icon" style={{ ['--kpi-color' as string]: c.color, ['--kpi-tint' as string]: c.tint }}>
                  <Icon name={c.icon} size={19} />
                </span>
                <div className="kpi-label">{c.label}</div>
                <div className="kpi-value">{c.value}</div>
              </div>
            ))}
          </div>

          {result ? (
            <div className="banner banner-info" role="status">
              <Icon name="check" size={18} />
              <div>
                <b>Import complete — {result.created} created · {result.updated} updated · {result.skipped} skipped
                  {result.failed > 0 ? ` (including ${result.failed} invalid/duplicate)` : ''}</b>
                {result.errors.length > 0
                  ? <>
                      {result.errors.slice(0, 20).map((e, i) => <div key={i} className="small">{importErrorText(e)}</div>)}
                      {result.errors.length > 20 && (
                        <div className="small">…and {result.errors.length - 20} more — download the error report for the full list.</div>)}
                    </>
                  : <div className="small">All applied rows were written successfully.</div>}
              </div>
            </div>
          ) : blocked ? (
            <div className="banner banner-warn" role="status">
              <Icon name="alertTriangle" size={18} /><div><b>Not ready to import</b>{blocked}</div>
            </div>
          ) : (
            <div className="banner banner-info" role="status">
              <Icon name="eye" size={18} />
              <div><b>Preview only — nothing imported yet</b>
                Review the rows below, then confirm. Invalid and duplicate rows are skipped, never written.</div>
            </div>
          )}

          <div className="toolbar">
            <div className="chip-row" role="group" aria-label="Filter preview rows by status">
              {(['ALL', 'valid', 'invalid', 'duplicate', 'existing'] as StatusFilter[]).map((s) => {
                const count = s === 'ALL' ? preview.total
                  : s === 'valid' ? preview.valid_count
                  : s === 'invalid' ? preview.invalid_count
                  : s === 'duplicate' ? preview.duplicate_count : preview.existing_count;
                return (
                  <button key={s} type="button" aria-pressed={statusFilter === s}
                    className={`chip ${statusFilter === s ? 'active' : ''}`} onClick={() => setStatusFilter(s)}>
                    {s === 'ALL' ? 'All rows' : ROW_STATUS_META[s].label} · {count}
                  </button>
                );
              })}
            </div>
            <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {(preview.invalid_count > 0 || preview.duplicate_count > 0 || preview.existing_count > 0) && (
                <button type="button" className="btn" disabled={downloading === 'errors'}
                  onClick={() => runDownload('errors', () => downloadImportErrors(preview.job_id),
                    `${activeEntity}-import-errors.xlsx`, 'Error report downloaded')}>
                  <Icon name="download" size={15} /> {downloading === 'errors' ? 'Preparing…' : 'Download Error Report'}
                </button>
              )}
              <button type="button" className="btn btn-ok"
                disabled={!canCommit(preview, previewMode) || committed || commit.isPending}
                onClick={confirmCommit}>
                {commit.isPending ? <span className="spinner" /> : <Icon name="check" size={15} />}
                {commit.isPending ? 'Importing…' : committed ? 'Imported' : `Confirm Import (${entityLabel(previewEntity ?? activeEntity)})`}
              </button>
            </div>
          </div>

          {filteredRows.length === 0
            ? <EmptyState icon="clipboardList" title="No rows with this status" hint="Pick another status filter above." />
            : (
              <>
                {filteredRows.length > ROW_RENDER_CAP && (
                  <div className="banner banner-warn"><Icon name="alertTriangle" size={18} />
                    <div><b>Showing first {ROW_RENDER_CAP} of {filteredRows.length} rows</b>
                      Counts above cover the whole file; the error report lists every problem row.</div>
                  </div>
                )}
                <div className="table-wrap" style={{ marginBottom: 20 }}><table style={{ minWidth: 780 }}>
                  <thead><tr><th>Row</th><th>Status</th><th>Values</th><th>Errors</th></tr></thead>
                  <tbody>
                    {filteredRows.slice(0, ROW_RENDER_CAP).map((r) => (
                      <tr key={r.row_number}>
                        <td className="num td-main">{r.row_number}</td>
                        <td><span className={`pill pill-${ROW_STATUS_META[r.status]?.cls ?? 'muted'}`}>
                          <i className="pill-dot" />{ROW_STATUS_META[r.status]?.label ?? r.status}</span></td>
                        <td className="small" style={{ overflowWrap: 'anywhere' }}>{formatRowValues(r.values)}</td>
                        <td className="small" style={{ overflowWrap: 'anywhere', ...(r.errors.length ? { color: 'var(--ng)' } : {}) }}>
                          {r.errors.length ? r.errors.join(' · ') : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              </>
            )}
        </>
      )}

      {historyCard}
    </>
  );
}
