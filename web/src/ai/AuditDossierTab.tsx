import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api, downloadBlob } from '../api';
import { Icon, SkeletonRows, errText, useToast } from '../ui';
import { cleanMachineDisplayName } from '../displayLabels';
import {
  exportDossier, fetchDossier, internalRoute, panelStateForError,
  useAiHealth,
  type AiPanelState, type AuditDossier,
} from './aiApi';
import './ai.css';

/* Audit dossier (V2, Reports tab): SQL-verified counts for one
 * machine + window, an AI summary DRAFT (dashed amber, never an
 * official record), source links, PDF/CSV export. Counts come from
 * the backend SQL — the model only drafts the narrative. */

export const DOSSIER_WINDOWS = [7, 30, 90, 180, 365] as const;

interface MachineRow { id: string; code: string; name: string }

export interface DossierViewProps {
  state: AiPanelState | 'idle' | 'loading';
  machines: MachineRow[];
  machinesLoading?: boolean;
  machinesError?: boolean;
  onRetryMachines?: () => void;
  machineId: string;
  windowDays: number;
  dossier: AuditDossier | null;
  exporting: 'pdf' | 'csv' | null;
  onMachine: (id: string) => void;
  onWindow: (days: number) => void;
  onGenerate: () => void;
  onExport: (format: 'pdf' | 'csv') => void;
}

/** A generated dossier only counts for the exact machine+window it
 * was generated for — changing either invalidates it (including an
 * in-flight generation that resolves after the change). */
export function dossierMatchesSelection(
  vars: { machineId: string; windowDays: number } | undefined,
  machineId: string, windowDays: number,
): boolean {
  return !!vars && vars.machineId === machineId
    && vars.windowDays === windowDays;
}

export function AuditDossierView(p: DossierViewProps) {
  const d = p.dossier;
  // Export only a dossier that was actually generated for the
  // current selection — never before generate, never mid-generation.
  const exportDisabled = !p.machineId || p.exporting !== null
    || p.state !== 'ready' || !d || !!p.machinesError;
  return (
    <div className="ai-v2" data-ai-dossier data-state={p.state}>
      <div className="card">
        <div className="card-head">
          <div>
            <h2>✦ Audit Dossier</h2>
            <div className="sub">
              SQL-verified counts + AI summary draft for one machine.
              The draft is never an official record.
            </div>
          </div>
          <span className="ai-draft-badge">DRAFT ONLY</span>
        </div>
        <div className="ai-v2-form">
          <div className="ai-v2-field">
            <label htmlFor="dossier-machine">Machine</label>
            <select id="dossier-machine" value={p.machineId}
              disabled={!!p.machinesLoading || !!p.machinesError}
              onChange={(e) => p.onMachine(e.target.value)}>
              <option value="">{p.machinesLoading
                ? 'Loading machines…' : 'Select machine…'}</option>
              {p.machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.code} — {cleanMachineDisplayName(m.name, m.code).name}
                </option>
              ))}
            </select>
          </div>
          <div className="ai-v2-field">
            <label htmlFor="dossier-window">Window</label>
            <select id="dossier-window" value={p.windowDays}
              onChange={(e) => p.onWindow(Number(e.target.value))}>
              {DOSSIER_WINDOWS.map((w) => (
                <option key={w} value={w}>Last {w} days</option>
              ))}
            </select>
          </div>
        </div>
        {p.machinesError && (
          <div className="ai-v2-state" role="alert"
            style={{ marginTop: 14 }}>
            <h3>Machine list could not be loaded</h3>
            <p>The dossier needs a machine — retry loading the list.
              Standard reports still work.</p>
            <button type="button" className="ai-v2-btn"
              onClick={p.onRetryMachines}>
              <Icon name="sync" size={14} /> Retry machines
            </button>
          </div>
        )}
        <div className="ai-v2-actions" style={{ marginTop: 14 }}>
          <button type="button" className="ai-v2-primary"
            disabled={!p.machineId || p.state === 'loading'
              || !!p.machinesError || !!p.machinesLoading}
            onClick={p.onGenerate}>
            {p.state === 'loading'
              ? <><span className="spinner" aria-hidden="true" /> Building dossier…</>
              : '✦ Generate dossier'}
          </button>
          <button type="button" className="ai-v2-btn"
            disabled={exportDisabled}
            title={exportDisabled && p.state !== 'loading'
              ? 'Generate the dossier first, then export it'
              : undefined}
            onClick={() => p.onExport('pdf')}>
            <Icon name="download" size={14} />
            {p.exporting === 'pdf' ? 'Exporting…' : 'Export PDF'}
          </button>
          <button type="button" className="ai-v2-btn"
            disabled={exportDisabled}
            title={exportDisabled && p.state !== 'loading'
              ? 'Generate the dossier first, then export it'
              : undefined}
            onClick={() => p.onExport('csv')}>
            <Icon name="download" size={14} />
            {p.exporting === 'csv' ? 'Exporting…' : 'Export CSV'}
          </button>
        </div>
        {!p.machineId && (
          <p className="ai-v2-note" style={{ marginTop: 10 }}>
            Pick a machine to build its audit dossier.
          </p>
        )}
      </div>

      {p.state === 'forbidden' && (
        <div className="ai-v2-state calm" role="alert">
          <h3>No access to the audit dossier</h3>
          <p>Your role does not include AI audit dossiers. The backend
            enforces the same rule — standard reports above still work.</p>
        </div>
      )}
      {p.state === 'disabled' && (
        <div className="ai-v2-state calm" role="alert">
          <h3>Copilot paused / offline</h3>
          <p>The dossier needs the local AI service. All standard
            R1–R10 reports stay fully operational.</p>
        </div>
      )}
      {p.state === 'error' && (
        <div className="ai-v2-state" role="alert">
          <h3>Dossier could not be built</h3>
          <p>Nothing was invented to fill the gap. Retry, or use the
            standard reports.</p>
          <button type="button" className="ai-v2-btn"
            disabled={!p.machineId} onClick={p.onGenerate}>
            <Icon name="sync" size={14} /> Retry
          </button>
        </div>
      )}

      {d && p.state === 'ready' && (
        <>
          <div>
            <div style={{
              display: 'flex', gap: 8, alignItems: 'center',
              flexWrap: 'wrap', marginBottom: 10,
            }}>
              <span className="ai-sql-badge">✓ SQL-VERIFIED COUNTS</span>
              <span className="ai-v2-note">
                {d.machineLabel ?? 'Machine'}
                {d.windowDays ? ` · last ${d.windowDays} days` : ''}
                {' · counted by the database, not the model'}
              </span>
            </div>
            {d.counts.length === 0 ? (
              <div className="ai-v2-state calm">
                <h3>No Data</h3>
                <p>No counted records for this machine in the selected
                  window — no figures were fabricated.</p>
              </div>
            ) : (
              <div className="ai-admin-kpis">
                {d.counts.map((c) => (
                  <div className="ai-admin-kpi" key={c.label}>
                    <label>{c.label}</label>
                    {c.value === null
                      ? <b className="no-data">No Data</b>
                      : <b>{c.value}</b>}
                    <span>SQL count</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="ai-dossier-summary">
            <h3>AI summary draft — verify before audit use</h3>
            {d.refused || !d.summaryDraft ? (
              <p>No Data — there is not enough approved evidence to
                draft a summary, so nothing was invented. Use the
                SQL counts and source records directly.</p>
            ) : <p>{d.summaryDraft}</p>}
          </div>

          {d.sources.length > 0 && (
            <div className="card">
              <div className="card-head"><div>
                <h2>Sources</h2>
                <div className="sub">Records behind this dossier — click to open</div>
              </div></div>
              <div className="ai-evidence">
                {d.sources.map((c) => {
                  const route = internalRoute(c.route);
                  const inner = (
                    <>
                      <span>
                        <b>[{c.id}] {c.title}</b>
                        {(c.subtitle || c.revision) && (
                          <span>{[c.subtitle,
                            c.revision ? `Rev ${c.revision}` : null]
                            .filter(Boolean).join(' · ')}</span>
                        )}
                      </span>
                      <span className="ai-evidence-badge ref">
                        {(c.badge ?? 'REF').toUpperCase()}
                      </span>
                    </>
                  );
                  return route
                    ? <Link key={c.id} className="ai-evidence-card" to={route}>{inner}</Link>
                    : <div key={c.id} className="ai-evidence-card">{inner}</div>;
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function AuditDossierTab() {
  const toast = useToast();
  const { aiEnabled, loading: healthLoading } = useAiHealth();
  const [machineId, setMachineId] = useState('');
  const [windowDays, setWindowDays] = useState(30);
  const [exporting, setExporting] = useState<'pdf' | 'csv' | null>(null);
  const machines = useQuery({
    queryKey: ['dossier-machines'],
    queryFn: () => api<{ data: MachineRow[] }>(
      '/machines?page_size=200&is_active=true'),
  });
  const generate = useMutation({
    mutationFn: (vars: { machineId: string; windowDays: number }) =>
      fetchDossier(vars),
    onError: (e) => {
      // 403/503 render as panel states; other errors toast + state.
      const s = panelStateForError(e);
      if (s === 'error') toast('error', errText(e));
    },
  });

  if (healthLoading) return <SkeletonRows rows={4} />;
  if (!aiEnabled) {
    return (
      <AuditDossierView state="disabled" machines={[]}
        machineId="" windowDays={windowDays} dossier={null}
        exporting={null} onMachine={setMachineId}
        onWindow={setWindowDays} onGenerate={() => {}}
        onExport={() => {}} />
    );
  }

  const selectionMatches = dossierMatchesSelection(
    generate.variables, machineId, windowDays);
  const state: DossierViewProps['state'] =
    generate.isPending && selectionMatches ? 'loading'
    : generate.isError && selectionMatches
      ? panelStateForError(generate.error)
    : generate.data && selectionMatches ? 'ready' : 'idle';

  const onExport = async (format: 'pdf' | 'csv') => {
    // No export before a dossier exists for this exact selection,
    // and none while a generation is in flight.
    if (!machineId || exporting || generate.isPending
        || !generate.data || !selectionMatches) return;
    setExporting(format);
    try {
      const { blob, filename } = await exportDossier(
        { machineId, windowDays }, format);
      downloadBlob(blob, filename ?? `audit-dossier.${format}`);
      toast('success', `Dossier ${format.toUpperCase()} downloaded`);
    } catch (e) {
      toast('error', errText(e));
    } finally {
      setExporting(null);
    }
  };

  return (
    <AuditDossierView
      state={state}
      machines={machines.data?.data ?? []}
      machineId={machineId}
      windowDays={windowDays}
      dossier={selectionMatches ? (generate.data ?? null) : null}
      exporting={exporting}
      machinesLoading={machines.isLoading}
      machinesError={machines.isError}
      onRetryMachines={() => void machines.refetch()}
      onMachine={(id) => { setMachineId(id); generate.reset(); }}
      onWindow={(days) => { setWindowDays(days); generate.reset(); }}
      onGenerate={() => {
        if (machineId) generate.mutate({ machineId, windowDays });
      }}
      onExport={(f) => void onExport(f)}
    />
  );
}
