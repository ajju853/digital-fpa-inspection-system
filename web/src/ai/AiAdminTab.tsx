import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Icon, SkeletonRows, errText, useToast } from '../ui';
import { ApiError } from '../api';
import {
  fetchAiAdminStatus, fetchAiHealth, reindexAi,
  type AiAdminStatus,
} from './aiApi';
import FeedbackQueue from './FeedbackQueue';
import './ai.css';

/* Settings → AI Copilot tab (blueprint p.5): QM / Administrator only
   (parent gates the tab). Health, honest KPIs (No Data — never fake
   metrics), approved corpora with Factory TV LOCKED OFF and Audit
   Logs / Secrets / Tokens EXCLUDED, outbox re-sync + health probe,
   recent interaction audit metadata only (no prompt contents).
   AI_ENABLED is env-controlled: shown read-only, 0 DB rollback. */

const LOCKED_ROWS = [
  { name: 'Factory TV (/tv) Chatbot', status: 'LOCKED OFF', cls: 'locked' },
  { name: 'Audit Logs / Secrets / Tokens', status: 'EXCLUDED', cls: 'excluded' },
] as const;

export function AiAdminTabView({ status, busy, onResync, onProbe, unavailable = false }: {
  status: AiAdminStatus;
  busy: boolean;
  /** Status endpoint unreachable (non-503): flag state is UNKNOWN,
   * never claim AI_ENABLED is OFF when we simply could not read it. */
  unavailable?: boolean;
  onResync: () => void;
  onProbe: () => void;
}) {
  // Backend /ai/admin/status does not report corpora: show that
  // honestly instead of fabricating approved corpora as ON.
  const corpora = status.corpora === null ? null
    : status.corpora.filter(
      (c) => !/tv|audit|secret|token/i.test(c.name));
  return (
    <div className="ai-admin" data-ai-admin>
      <div className="card">
        <div className="card-head">
          <div>
            <h2>AI Copilot Controls</h2>
            <div className="sub">Ollama local · On-prem only · loopback only (server-configured OLLAMA_BASE_URL)</div>
          </div>
          <span className={`ai-health-pill ${status.healthy ? '' : 'off'}`} role="status">
            ● {status.healthy ? 'HEALTHY' : status.enabled || unavailable ? 'UNREACHABLE' : 'DISABLED'}
          </span>
        </div>
        <div className="ai-corpus-row">
          <span>
            <b>Master Feature Flag (AI_ENABLED)</b>
            <span className="small muted" style={{ display: 'block' }}>
              Env-controlled kill-switch · Turning off needs 0 DB rollback
            </span>
          </span>
          <span className={`ai-corpus-status ${status.enabled ? 'on' : 'locked'}`}>
            {status.enabled ? '● ON' : unavailable ? '● UNKNOWN' : '● OFF'}
          </span>
        </div>
      </div>

      <div className="ai-admin-kpis">
        <div className="ai-admin-kpi">
          <label>Chat model</label>
          <b>{status.model ?? 'No Data'}</b>
          <span>Loopback only · server-configured endpoint</span>
        </div>
        <div className="ai-admin-kpi">
          <label>Indexed docs</label>
          <b>{status.indexedDocs ?? 'No Data'}</b>
          <span>
            {status.pending === null && status.failed === null
              ? 'Outbox counts unavailable'
              : `${status.pending ?? 0} pending · ${status.failed ?? 0} fail`}
          </span>
        </div>
        <div className="ai-admin-kpi">
          <label>Refusal rate</label>
          {status.refusalRate === null
            ? <b className="no-data">No Data</b>
            : <b>{`${Math.round(status.refusalRate * 100)}%`}</b>}
          <span>{status.queries === null || status.queries === 0
            ? '0 queries yet'
            : `${status.queries} queries`}</span>
        </div>
      </div>

      <div className="card">
        <div className="card-head"><div><h2>Approved index corpora</h2>
          <div className="sub">Only Quality Manager approves which SOP corpora are published into the RAG index</div>
        </div></div>
        {corpora === null && (
          <p className="small muted" style={{ margin: '0 0 8px' }}>
            No Data — the backend did not report approved corpora, so
            no corpus is shown as ON or OFF here.
          </p>
        )}
        {corpora !== null && corpora.length === 0 && (
          <p className="small muted" style={{ margin: '0 0 8px' }}>
            No Data — no approved corpora reported.
          </p>
        )}
        {(corpora ?? []).map((c) => (
          <div className="ai-corpus-row" key={c.name}>
            <span>{c.name}{c.docs !== null && <span className="small muted"> · {c.docs} docs</span>}</span>
            <span className={`ai-corpus-status ${/^on$/i.test(c.status) ? 'on' : 'locked'}`}>
              {/^on$/i.test(c.status) ? '● ON' : c.status.toUpperCase()}
            </span>
          </div>
        ))}
        {LOCKED_ROWS.map((r) => (
          <div className="ai-corpus-row" key={r.name}>
            <span>{r.name}</span>
            <span className={`ai-corpus-status ${r.cls}`}>{r.status}</span>
          </div>
        ))}
        <div className="row-actions" style={{ marginTop: 16, display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-primary" disabled={busy || !status.enabled}
            onClick={onResync}>
            <Icon name="sync" size={15} /> Re-sync Outbox
          </button>
          <button type="button" className="btn" disabled={busy} onClick={onProbe}>
            Run Health Probe
          </button>
        </div>
        {!status.enabled && (
          <p className="small muted" style={{ marginTop: 10 }}>
            {unavailable
              ? 'AI status could not be read — the flag state above is unknown, not OFF. Core FPA runs normally; run a health probe to retry.'
              : 'AI_ENABLED is off — Copilot triggers are hidden everywhere and core FPA runs normally. Set AI_ENABLED=1 on the server to enable.'}
          </p>
        )}
      </div>

      <div className="card">
        <div className="card-head"><div><h2>Recent AI interactions</h2>
          <div className="sub">Audit summary metadata only — prompt contents are never shown here</div>
        </div></div>
        {status.recent === null
          ? <p className="small muted" style={{ margin: 0 }}>No Data — the backend did not report recent interactions.</p>
          : status.recent.length === 0
          ? <p className="small muted" style={{ margin: 0 }}>No AI interactions recorded yet.</p>
          : (
            <div className="ai-recent">
              {status.recent.map((r, i) => (
                <div key={i}>
                  {[r.at, r.user, r.mode,
                    r.citations !== null ? `${r.citations} cites` : null,
                    r.latencyMs !== null ? `${(r.latencyMs / 1000).toFixed(1)}s` : null,
                    r.outcome].filter(Boolean).join(' · ')}
                </div>
              ))}
            </div>
          )}
      </div>
    </div>
  );
}

export default function AiAdminTab() {
  const toast = useToast();
  const qc = useQueryClient();
  // /settings?tab=ai&view=quality deep-links the feedback queue.
  const [searchParams, setSearchParams] = useSearchParams();
  const qualityView = searchParams.get('view') === 'quality';
  const [probing, setProbing] = useState(false);
  const statusQ = useQuery({
    queryKey: ['ai-admin-status'],
    queryFn: fetchAiAdminStatus,
    retry: false,
    staleTime: 30_000,
  });
  const reindex = useMutation({
    mutationFn: reindexAi,
    onSuccess: (r) => {
      toast('success', r.queued !== null
        ? `Re-sync queued (${r.queued} jobs)` : 'Re-sync queued');
      qc.invalidateQueries({ queryKey: ['ai-admin-status'] });
      qc.invalidateQueries({ queryKey: ['ai-health'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  if (statusQ.isLoading) return <SkeletonRows rows={5} />;
  // 503 / unreachable: still show the console honestly as DISABLED so
  // QM/Admin can see the flag state and run a probe.
  const status: AiAdminStatus = statusQ.data ?? {
    enabled: false, healthy: false, model: null, indexedDocs: null,
    pending: null, failed: null, refusalRate: null, queries: null,
    corpora: null, recent: null,
  };
  const unavailable = !statusQ.data && statusQ.isError
    && !(statusQ.error instanceof ApiError && statusQ.error.status === 503);
  return (
    <div className="ai-admin">
      <div className="chip-row" role="tablist"
        aria-label="AI Copilot admin sections">
        <button type="button" role="tab" aria-selected={!qualityView}
          className={`chip ${!qualityView ? 'active' : ''}`}
          onClick={() => setSearchParams({ tab: 'ai' })}>
          Overview
        </button>
        <button type="button" role="tab" aria-selected={qualityView}
          className={`chip ${qualityView ? 'active' : ''}`}
          onClick={() => setSearchParams({ tab: 'ai', view: 'quality' })}>
          Quality queue
        </button>
      </div>
    {!qualityView && <AiAdminTabView
      status={status} unavailable={unavailable}
      busy={reindex.isPending || probing || statusQ.isFetching}
      onResync={() => reindex.mutate()}
      onProbe={() => {
        setProbing(true);
        Promise.allSettled([fetchAiHealth(), statusQ.refetch()])
          .then(([h]) => {
            if (h.status === 'fulfilled' && h.value.healthy) {
              toast('success', `Ollama healthy · ${h.value.model ?? 'model ready'}`);
            } else {
              toast('error', 'Copilot unreachable — core FPA is unaffected.');
            }
          })
          .finally(() => {
            setProbing(false);
            qc.invalidateQueries({ queryKey: ['ai-health'] });
          });
      }}
    />}
    {qualityView && <FeedbackQueue
      fallbackDlqFailed={status.failed}
      fallbackWorkerHealthy={status.workerHealthy ?? null}
      focusOnMount={qualityView} />}
    </div>
  );
}
