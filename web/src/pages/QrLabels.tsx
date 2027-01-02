import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { downloadBlob } from '../api';
import { useAuth } from '../auth';
import { canManageQrLabels } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, fmtDate, useToast,
} from '../ui';
import {
  activeCount, areasOf, buildPdfRequest, downloadMachineLabel, fetchQrHistory, fetchQrMachines,
  filterQrMachines, sortQrMachines, generateQrPdf, generatedByLabel, qrStatusMeta, selectionState,
  setRowsSelected, toggleSelected, type QrMachine,
} from '../qrLabels';
import { cleanMachineDisplayName } from '../displayLabels';

export default function QrLabels() {
  const { user } = useAuth();
  const manage = canManageQrLabels(user); // Admin generate/regenerate; QM view-only
  const toast = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [area, setArea] = useState('ALL');
  const [includeInactive, setIncludeInactive] = useState(false);
  const [regenerate, setRegenerate] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [previewFor, setPreviewFor] = useState<QrMachine | null>(null);
  const [labelBusy, setLabelBusy] = useState<string | null>(null);
  const headerCheck = useRef<HTMLInputElement>(null);

  const machines = useQuery({ queryKey: ['qr-label-machines'], queryFn: fetchQrMachines });
  const history = useQuery({ queryKey: ['qr-label-history'], queryFn: fetchQrHistory });

  const all = useMemo(() => machines.data?.data ?? [], [machines.data]);
  // Plant order (MLD Moulding first, then ASM, then FWL) via qrLabels.
  const areas = useMemo(() => areasOf(all), [all]);
  const rows = useMemo(
    () => sortQrMachines(filterQrMachines(all, { search, area, includeInactive })),
    [all, search, area, includeInactive],
  );
  const active = activeCount(all);
  const withQr = all.filter((m) => m.is_active && m.has_active_qr).length;
  const headState = selectionState(rows, selected);

  useEffect(() => {
    if (headerCheck.current) headerCheck.current.indeterminate = headState === 'some';
  }, [headState]);

  // Drop selected ids that no longer exist in the loaded list, so
  // "Generate Selected (n)" never sends stale ids the backend rejects.
  useEffect(() => {
    if (!machines.data) return;
    const known = new Set(all.map((m) => m.id));
    setSelected((prev) => {
      const next = new Set([...prev].filter((id) => known.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [machines.data, all]);

  useEffect(() => {
    if (!previewFor || !machines.data) return;
    const fresh = all.find((m) => m.id === previewFor.id);
    if (!fresh) setPreviewFor(null);
    else if (fresh !== previewFor) setPreviewFor(fresh);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machines.data]);
  const generate = useMutation({
    mutationFn: (selectedIds: string[] | null) => generateQrPdf(
      buildPdfRequest({ selectedIds, includeInactive, regenerate })),
    onSuccess: ({ blob, filename }, selectedIds) => {
      downloadBlob(blob, filename ?? (selectedIds === null ? 'machine-qr-labels-all.pdf' : 'machine-qr-labels.pdf'));
      toast('success', selectedIds === null
        ? `QR labels PDF generated for all ${active} active machines`
        : `QR labels PDF generated for ${selectedIds.length} machine(s)`);
      // One-shot toggles/selection: leaving Regenerate armed (or the same
      // selection picked) invites an accidental second regeneration that
      // invalidates the labels just printed.
      setRegenerate(false);
      if (selectedIds !== null) setSelected(new Set());
      qc.invalidateQueries({ queryKey: ['qr-label-history'] });
      qc.invalidateQueries({ queryKey: ['qr-label-machines'] });
      qc.invalidateQueries({ queryKey: ['machines'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  function confirmGenerate(selectedIds: string[] | null) {
    if (labelBusy !== null || generate.isPending) return;
    if (regenerate && !window.confirm(
      'Regenerate QR codes? New codes replace the current ones — every previously printed label for these machines becomes invalid and must be reprinted.')) {
      return;
    }
    generate.mutate(selectedIds);
  }

  async function singleLabel(m: QrMachine) {
    if (labelBusy !== null || generate.isPending) return;
    if (regenerate && !window.confirm(
      `Regenerate the QR code for ${m.code}? The new code replaces the current one — every previously printed label for this machine becomes invalid and must be reprinted.`)) {
      return;
    }
    setLabelBusy(m.id);
    try {
      const { blob, filename } = await downloadMachineLabel(m.id, regenerate);
      downloadBlob(blob, filename ?? `${m.code}-qr-label.pdf`);
      toast('success', `QR label downloaded for ${m.code}`);
      setRegenerate(false);
      qc.invalidateQueries({ queryKey: ['qr-label-history'] });
      qc.invalidateQueries({ queryKey: ['qr-label-machines'] });
    } catch (e) { toast('error', errText(e)); } finally { setLabelBusy(null); }
  }

  async function copyPayload(m: QrMachine) {
    if (!m.qr_payload) { toast('error', 'No QR payload was provided for this machine.'); return; }
    try { await navigator.clipboard.writeText(m.qr_payload); toast('success', 'QR payload copied'); }
    catch { toast('error', 'Clipboard unavailable — copy it manually from the preview.'); }
  }

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="QR Labels"
        sub={machines.data
          ? `${all.length} machines · ${active} active · ${withQr} with an active QR · print-ready label PDFs`
          : 'Print-ready machine QR label PDFs'}
        actions={manage ? (
          <>
            <button type="button" className="btn" disabled={selected.size === 0 || generate.isPending || labelBusy !== null}
              onClick={() => confirmGenerate([...selected])}>
              <Icon name="qr" size={15} />
              {generate.isPending && Array.isArray(generate.variables)
                ? 'Generating…' : `Generate Selected (${selected.size})`}
            </button>
            <button type="button" className="btn btn-primary" disabled={active === 0 || generate.isPending || labelBusy !== null}
              onClick={() => confirmGenerate(null)}>
              <Icon name="download" size={15} />
              {generate.isPending && generate.variables === null
                ? 'Generating…' : `Generate All ${active} Machine QR Labels`}
            </button>
          </>
        ) : undefined} />
      {!manage && (
        <div className="banner banner-info" role="note"><Icon name="eye" size={18} />
          <div><b>Read-only for your role</b>
            QR label generation and regeneration are Administrator actions. You can view
            machine QR status and download history.</div>
        </div>
      )}

      <div className="toolbar">
        <div className="chip-row">
          <button type="button" aria-pressed={area === 'ALL'} className={`chip ${area === 'ALL' ? 'active' : ''}`}
            onClick={() => setArea('ALL')}>All areas</button>
          {areas.map((a) => (
            <button key={a} type="button" aria-pressed={area === a} className={`chip ${area === a ? 'active' : ''}`}
              onClick={() => setArea(a)}>{a}</button>
          ))}
        </div>
        <div className="search-box grow" style={{ maxWidth: 300, marginLeft: 'auto' }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search code or name…" value={search}
            onChange={(e) => setSearch(e.target.value)} aria-label="Search machines" />
        </div>
      </div>

      <div className="card" style={{ marginBottom: 16, padding: '16px 22px' }}>
        <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap', alignItems: 'center' }}>
          <label className="toggle-row" htmlFor="qr-include-inactive">
            <span className="switch">
              <input id="qr-include-inactive" type="checkbox" checked={includeInactive}
                onChange={(e) => {
                  setIncludeInactive(e.target.checked);
                  if (!e.target.checked) {
                    const inactive = new Set(all.filter((m) => !m.is_active).map((m) => m.id));
                    setSelected((prev) => new Set([...prev].filter((id) => !inactive.has(id))));
                  }
                }} /><i />
            </span>
            <span>Include inactive machines
              <span className="hint">Show them in the list and allow them in a selected PDF. “Generate All” always covers active machines only.</span>
            </span>
          </label>
          {manage && (<label className="toggle-row" htmlFor="qr-regenerate">
            <span className="switch">
              <input id="qr-regenerate" type="checkbox" checked={regenerate}
                onChange={(e) => setRegenerate(e.target.checked)} /><i />
            </span>
            <span>Regenerate QR codes
              <span className="hint">Issue fresh codes before printing — previously printed labels become invalid.</span>
            </span>
          </label>)}
          {manage && selected.size > 0 && (
            <button type="button" className="btn btn-sm btn-ghost" style={{ marginLeft: 'auto' }}
              onClick={() => setSelected(new Set())}>
              <Icon name="x" size={14} /> Clear selection ({selected.size})
            </button>
          )}
        </div>
      </div>

      {machines.isLoading ? <SkeletonRows rows={8} />
        : machines.isError ? <ErrorState error={machines.error} onRetry={() => machines.refetch()} />
        : all.length === 0 ? (
          <EmptyState icon="qr" title="No machines yet"
            hint="Add machines first (Machines page or Bulk Import), then generate their QR labels here." />
        ) : rows.length === 0 ? (
          <EmptyState icon="machine" title="No machines match"
            hint="Try another area or search term, or include inactive machines." />
        ) : (
          <div className="table-wrap" style={{ marginBottom: 20 }}><table style={{ minWidth: 1000 }}>
            <thead><tr>
              {manage && (<th className="check-cell">
                <input ref={headerCheck} type="checkbox" className="row-check"
                  checked={headState === 'all'} disabled={rows.length === 0}
                  aria-label="Select all machines shown"
                  onChange={(e) => setSelected(setRowsSelected(selected, rows, e.target.checked))} />
              </th>)}
              <th>Code</th><th>Machine</th><th>Area</th><th>Status</th>
              <th>QR payload</th><th style={{ textAlign: 'right' }}>Actions</th>
            </tr></thead>
            <tbody>
              {rows.map((m) => {
                const qr = qrStatusMeta(m);
                return (
                  <tr key={m.id} style={m.is_active ? undefined : { opacity: 0.55 }}>
                    {manage && (<td className="check-cell">
                      <input type="checkbox" className="row-check" checked={selected.has(m.id)}
                        aria-label={`Select ${m.code} for label PDF`}
                        onChange={() => setSelected(toggleSelected(selected, m.id))} />
                    </td>)}
                    <td className="td-main mono">{m.code}</td>
                    <td style={{ fontWeight: 600 }}>{(() => { const d = cleanMachineDisplayName(m.name, m.code); return <>{d.name}{d.needsConfirm && <span className="tag" style={{ marginLeft: 8 }}>Name to confirm</span>}</>; })()}</td>
                    <td>{m.area_name ?? '—'}</td>
                    <td><span className={`pill pill-${qr.cls}`}><i className="pill-dot" />{qr.label}</span>
                      {!m.is_active && <span className="pill pill-muted" style={{ marginLeft: 6 }}><i className="pill-dot" />Inactive</span>}</td>
                    <td className="mono small qr-payload-cell" title={m.qr_payload ?? undefined}>
                      {m.qr_payload ? `${m.qr_payload.slice(0, 14)}…` : '—'}
                    </td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-sm" onClick={() => setPreviewFor(m)}
                          aria-label={`Preview QR label for ${m.code}`}>
                          <Icon name="eye" size={14} /> Preview
                        </button>
                        {m.qr_payload && (
                          <button type="button" className="btn btn-sm" style={{ minWidth: 40, minHeight: 36, justifyContent: 'center' }} onClick={() => copyPayload(m)}
                            aria-label={`Copy QR payload for ${m.code}`} title="Copy QR payload">
                            <Icon name="copy" size={14} />
                          </button>
                        )}
                        {manage && (
                        <button type="button" className="btn btn-sm" disabled={labelBusy !== null || generate.isPending}
                          aria-label={`Download QR label PDF for ${m.code}`} onClick={() => singleLabel(m)}>
                          <Icon name="download" size={14} /> {labelBusy === m.id ? 'Preparing…' : 'Label PDF'}
                        </button>)}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table></div>
        )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="card-head" style={{ padding: '20px 22px 0' }}>
          <div><h2>Download History</h2><div className="sub">Label PDFs generated from this portal</div></div>
          <button type="button" className="btn btn-sm right" disabled={history.isFetching} onClick={() => history.refetch()}>
            <Icon name="sync" size={14} /> {history.isFetching ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
        <div style={{ padding: '0 22px 20px' }}>
          {history.isLoading ? <SkeletonRows rows={3} />
            : history.isError ? <ErrorState error={history.error} onRetry={() => history.refetch()} />
            : (history.data?.data ?? []).length === 0
              ? <EmptyState icon="qr" title="No label PDFs generated yet"
                  hint="Generate labels above — each PDF will be recorded here with its label count." />
              : (
                <div className="table-wrap" style={{ boxShadow: 'none' }}><table style={{ minWidth: 660 }}>
                  <thead><tr><th>Generated</th><th>Labels</th><th>Regenerated</th><th>Generated by</th></tr></thead>
                  <tbody>
                    {(history.data?.data ?? []).map((h) => (
                      <tr key={h.id}>
                        <td className="muted">{fmtDate(h.created_at)}</td>
                        <td className="num td-main">{h.count}</td>
                        <td>{h.regenerated
                          ? <span className="pill pill-warn"><i className="pill-dot" />Yes</span>
                          : <span className="muted">No</span>}</td>
                        <td>{generatedByLabel(h.generated_by, h.generated_by_username)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
        </div>
      </div>

      {previewFor && (
        <Modal title={`QR Label — ${previewFor.code}`} onClose={() => setPreviewFor(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>
            {cleanMachineDisplayName(previewFor.name, previewFor.code).name} · {previewFor.area_name ?? 'No area'} · {previewFor.is_active ? 'Active' : 'Inactive'} · {qrStatusMeta(previewFor).label}.
            Inspectors scan the printed label to start an FPA on this machine.
          </p>
          {previewFor.qr_payload ? (
            <>
              <div className="small muted" style={{ marginBottom: 6 }}>QR payload encoded in the label:</div>
              <div className="qr-payload">{previewFor.qr_payload}</div>
            </>
          ) : (
            <div className="banner banner-info" style={{ marginBottom: 0 }}>
              <Icon name="qr" size={18} />
              <div><b>Payload not shown here</b>
                The machine list does not include the payload text — the printable QR code itself is in the label PDF.</div>
            </div>
          )}
          <div className="modal-foot" style={{ justifyContent: 'flex-start', flexWrap: 'wrap' }}>
            {previewFor.qr_payload && (
              <button type="button" className="btn" onClick={() => copyPayload(previewFor)}>
                <Icon name="copy" size={15} /> Copy payload
              </button>
            )}
            {manage && (
            <button type="button" className="btn btn-primary" disabled={labelBusy !== null || generate.isPending}
              onClick={() => singleLabel(previewFor)}>
              <Icon name="download" size={15} /> {labelBusy === previewFor.id ? 'Preparing…' : 'Download Label PDF'}
            </button>)}
            <button type="button" className="btn btn-ghost" style={{ marginLeft: 'auto' }}
              onClick={() => setPreviewFor(null)}>Close</button>
          </div>
        </Modal>
      )}
    </>
  );
}
