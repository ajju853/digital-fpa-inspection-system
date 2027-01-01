import {
  useEffect, useRef, useState, type DragEvent,
} from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { downloadBlob } from '../api';
import { useAuth } from '../auth';
import { ROLE_LABELS, hasRole } from '../permissions';
import {
  EmptyState, Icon, PageHead, SkeletonRows, errText, fmtDate, useToast,
} from '../ui';
import {
  approveSopVersion, deepLinkId, downloadSopOriginal, fetchSopVault,
  panelStateForError, pickSopSelection, sopApproveState, uploadSopPdf,
  useAiHealth, useDeepLinkHighlight, validateSopUpload,
  type AiPanelState, type SopDocVersion, type SopVaultData,
} from '../ai/aiApi';
import '../ai/ai.css';

/* SOP Vault (Advanced AI V2): controlled SOP PDFs that feed the RAG
 * index. QE/QM upload a new revision (PDF ≤15 MB, local extraction —
 * ZERO CLOUD OCR), QM four-eyes approves & swaps the current rev;
 * the previous rev archives. Only the approved current revision is
 * cited by the Copilot. ?doc=<version-or-code> deep-links a row. */

const fmtBytes = (n: number | null): string | null => (n === null
  ? null : n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB`
  : `${Math.max(1, Math.round(n / 1024))} KB`);

export function sopStatusLabel(status: string): string {
  return status === 'APPROVED' ? '✓ Approved · Current'
    : status === 'PENDING' ? '● Pending QM Sign'
    : status === 'ARCHIVED' ? 'Archived Rev'
    : status === 'OCR_CHECK' ? '⚠ OCR Check'
    : status;
}

export interface SopVaultViewProps {
  state: AiPanelState | 'loading';
  data: SopVaultData | null;
  selected: SopDocVersion | null;
  highlightId: string | null;
  canUpload: boolean;
  userId: string | null;
  roles: string[];
  aiPaused: boolean;
  file: { name: string; size: number } | null;
  fileError: string | null;
  meta: { title: string; docCode: string; revision: string; scope: string };
  uploading: boolean;
  approving: boolean;
  downloading: boolean;
  dragging: boolean;
  onSelect: (d: SopDocVersion) => void;
  onFile: (f: File | null) => void;
  onMeta: (patch: Partial<SopVaultViewProps['meta']>) => void;
  onUpload: () => void;
  onApprove: (d: SopDocVersion) => void;
  onDownload: (d: SopDocVersion) => void;
  onRetry: () => void;
  onDragging: (v: boolean) => void;
}

export function SopVaultView(p: SopVaultViewProps) {
  const docs = p.data?.docs ?? [];
  const kpis = p.data?.kpis;
  const sel = p.selected;
  const approve = sel ? sopApproveState(sel, p.userId, p.roles) : null;
  const metaMissing = [
    !p.meta.title.trim() && 'title',
    !p.meta.docCode.trim() && 'doc code',
    !p.meta.revision.trim() && 'revision',
  ].filter(Boolean) as string[];
  const isHighlighted = (d: SopDocVersion) => !!p.highlightId
    && (d.id === p.highlightId || d.docCode === p.highlightId
      || d.docId === p.highlightId);
  return (
    <div className="ai-v2" data-sop-vault data-state={p.state}>
      {p.aiPaused && (
        <div className="ai-v2-state calm" role="status">
          <h3>AI paused — uploads &amp; approvals unavailable</h3>
          <p>The Copilot/indexer is offline (AI disabled), so SOP
            uploads and Approve &amp; Swap are paused too — the backend
            rejects them while AI is off. Vault records below remain
            the controlled truth; retry when AI returns.</p>
        </div>
      )}

      <div className="ai-admin-kpis" aria-label="SOP Vault summary">
        {([
          ['Approved Current', kpis?.approvedCurrent],
          ['Pending QM Sign', kpis?.pendingQmSign],
          ['Archived Revs', kpis?.archivedRevs],
          ['RAG Chunks', kpis?.ragChunks],
        ] as [string, number | null | undefined][]).map(([label, v]) => (
          <div className="ai-admin-kpi" key={label}>
            <label>{label}</label>
            {v === null || v === undefined
              ? <b className="no-data">No Data</b> : <b>{v}</b>}
            <span>{label === 'RAG Chunks'
              ? 'Indexed from approved current revs'
              : label === 'Pending QM Sign'
                ? 'Awaiting four-eyes QM approval'
                : 'Controlled SOP revisions'}</span>
          </div>
        ))}
      </div>

      <div className="ai-v2-grid">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 }}>
          {p.canUpload ? (
            <div
              className={`ai-dropzone ${p.dragging ? 'dragging' : ''}`}
              onDragOver={(e: DragEvent) => {
                e.preventDefault(); p.onDragging(true);
              }}
              onDragLeave={() => p.onDragging(false)}
              onDrop={(e: DragEvent) => {
                e.preventDefault(); p.onDragging(false);
                p.onFile(e.dataTransfer.files?.[0] ?? null);
              }}>
              <div style={{
                display: 'flex', gap: 8, flexWrap: 'wrap',
                alignItems: 'center',
              }}>
                <b>Upload new SOP revision</b>
                <span className="ai-zero-cloud">ZERO CLOUD OCR</span>
              </div>
              <p>
                PDF only, max 15 MB. Text is extracted locally on this
                server — the PDF never leaves the plant. A QM (not the
                uploader) must approve before it becomes current.
              </p>
              <div className="ai-v2-form">
                <div className="ai-v2-field">
                  <label htmlFor="sop-title">Title *</label>
                  <input id="sop-title" value={p.meta.title}
                    placeholder="e.g. Moulding Startup SOP"
                    onChange={(e) => p.onMeta({ title: e.target.value })} />
                </div>
                <div className="ai-v2-field">
                  <label htmlFor="sop-code">Doc code *</label>
                  <input id="sop-code" value={p.meta.docCode}
                    placeholder="e.g. SOP-MLD-001"
                    onChange={(e) => p.onMeta({ docCode: e.target.value })} />
                </div>
                <div className="ai-v2-field">
                  <label htmlFor="sop-rev">Revision *</label>
                  <input id="sop-rev" value={p.meta.revision}
                    placeholder="e.g. R3"
                    onChange={(e) => p.onMeta({ revision: e.target.value })} />
                </div>
                <div className="ai-v2-field">
                  <label htmlFor="sop-scope">Scope</label>
                  <input id="sop-scope" value={p.meta.scope}
                    placeholder="Plant / Moulding / Assembly…"
                    onChange={(e) => p.onMeta({ scope: e.target.value })} />
                </div>
              </div>
              <div className="ai-v2-actions">
                <label className="ai-v2-btn" style={{ cursor: 'pointer' }}>
                  <Icon name="upload" size={14} />
                  {p.file ? 'Choose a different PDF' : 'Choose PDF / drop here'}
                  <input type="file" hidden accept="application/pdf,.pdf"
                    aria-label="SOP PDF file" disabled={p.aiPaused}
                    onChange={(e) => p.onFile(e.target.files?.[0] ?? null)} />
                </label>
                <button type="button" className="ai-v2-primary"
                  disabled={p.aiPaused || !p.file || !!p.fileError || p.uploading
                    || metaMissing.length > 0}
                  title={metaMissing.length
                    ? `Fill ${metaMissing.join(', ')} first` : undefined}
                  onClick={p.onUpload}>
                  {p.uploading
                    ? <><span className="spinner" aria-hidden="true" /> Uploading…</>
                    : 'Upload for QM sign'}
                </button>
              </div>
              {metaMissing.length > 0 && (
                <p className="ai-v2-note">
                  Title, doc code and revision are required
                  (missing: {metaMissing.join(', ')}).
                </p>
              )}
              {p.file && !p.fileError && (
                <p role="status">{p.file.name} · {fmtBytes(p.file.size)}</p>
              )}
              {p.fileError && (
                <p className="ai-v2-error" role="alert">{p.fileError}</p>
              )}
            </div>
          ) : (
            <p className="ai-v2-note">
              Upload is Quality Engineer / Quality Manager only — you
              have read-only vault access.
            </p>
          )}

          {p.state === 'loading' && <SkeletonRows rows={5} />}
          {p.state === 'forbidden' && (
            <div className="ai-v2-state calm" role="alert">
              <h3>No access to the SOP Vault</h3>
              <p>Your role does not include controlled SOP documents.
                The backend enforces the same rule.</p>
            </div>
          )}
          {p.state === 'disabled' && (
            <div className="ai-v2-state calm" role="alert">
              <h3>SOP Vault unavailable (AI paused)</h3>
              <p>The vault service is offline with the AI stack. Core
                FPA inspections work normally.</p>
              <button type="button" className="ai-v2-btn" onClick={p.onRetry}>
                <Icon name="sync" size={14} /> Retry
              </button>
            </div>
          )}
          {p.state === 'error' && (
            <div className="ai-v2-state" role="alert">
              <h3>SOP Vault could not be loaded</h3>
              <p>No documents are shown rather than stale or invented ones.</p>
              <button type="button" className="ai-v2-btn" onClick={p.onRetry}>
                <Icon name="sync" size={14} /> Retry
              </button>
            </div>
          )}
          {p.state === 'empty' && (
            <EmptyState icon="template" title="No SOPs in the vault yet"
              hint="Upload the first controlled SOP PDF — after QM approval it becomes the current revision the Copilot cites." />
          )}
          {(p.state === 'ready') && (
            <div className="ai-v2-table-wrap">
              <table className="ai-v2-table">
                <thead><tr>
                  <th>Document</th><th>Rev</th><th>Scope</th>
                  <th>Status</th><th>RAG chunks</th>
                </tr></thead>
                <tbody>
                  {docs.map((d) => (
                    <tr key={d.id}
                      data-deeplink-id={d.id}
                      aria-selected={sel?.id === d.id}
                      className={[
                        sel?.id === d.id ? 'ai-row-selected' : '',
                        isHighlighted(d) ? 'ai-deeplink-highlight' : '',
                      ].filter(Boolean).join(' ') || undefined}
                      onClick={() => p.onSelect(d)}>
                      <td>
                        <button type="button" className="ai-row-btn"
                          aria-label={`Inspect ${d.docCode ?? ''} ${d.title} ${d.revision ?? ''}`}
                          onClick={(e) => {
                            e.stopPropagation(); p.onSelect(d);
                          }}>
                          {d.docCode ? `${d.docCode} · ` : ''}{d.title}
                        </button>
                        {d.fileName && (
                          <div className="ai-feedback-meta">{d.fileName}</div>
                        )}
                      </td>
                      <td>{d.revision ?? '—'}</td>
                      <td>{d.scope ?? '—'}</td>
                      <td>
                        <span className={`ai-status-pill ${d.status.toLowerCase()}`}>
                          {sopStatusLabel(d.status)}
                        </span>
                      </td>
                      <td>{d.chunks === null ? 'No Data' : d.chunks}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <aside className="ai-inspector" aria-label="SOP inspector">
          {!sel ? (
            <>
              <h3>Inspector</h3>
              <p className="ai-v2-note">
                Select a document to see its checksum, role visibility
                and indexed chunk preview.
              </p>
            </>
          ) : (
            <>
              <div>
                <span className={`ai-status-pill ${sel.status.toLowerCase()}`}>
                  {sopStatusLabel(sel.status)}
                </span>
                <h3 style={{ marginTop: 8 }}>
                  {sel.docCode ? `${sel.docCode} · ` : ''}{sel.title}
                </h3>
                <p className="ai-v2-note">
                  {[sel.revision ? `Rev ${sel.revision}` : null,
                    sel.scope, fmtBytes(sel.sizeBytes),
                    sel.createdAt ? fmtDate(sel.createdAt) : null]
                    .filter(Boolean).join(' · ')}
                </p>
              </div>
              <dl>
                <div>
                  <dt>SHA-256</dt>
                  <dd className="ai-sha">{sel.sha256 ?? 'No Data'}</dd>
                </div>
                <div>
                  <dt>Uploaded by</dt>
                  <dd>{sel.uploadedBy
                    ?? (sel.uploadedById ? 'QE/QM (see audit log)' : '—')}</dd>
                </div>
                {(sel.pageCount != null || sel.parser) && (
                  <div>
                    <dt>Extraction</dt>
                    <dd>{[sel.pageCount != null
                      ? `${sel.pageCount} page${sel.pageCount === 1 ? '' : 's'}` : null,
                      sel.parser ? `local ${sel.parser}` : null]
                      .filter(Boolean).join(' · ')}</dd>
                  </div>
                )}
                <div>
                  <dt>Approved by</dt>
                  <dd>{sel.approvedBy ?? (sel.status === 'PENDING'
                    ? 'Awaiting QM sign' : '—')}</dd>
                </div>
                <div>
                  <dt>Role visibility</dt>
                  <dd>
                    {sel.roles.length === 0
                      ? <span className="ai-v2-note">
                          No Data — backend has not reported role scope.
                        </span>
                      : (
                        <span className="ai-role-pills">
                          {sel.roles.map((r) => (
                            <span key={r} className="ai-role-pill">
                              {ROLE_LABELS[r] ?? r}
                            </span>
                          ))}
                        </span>
                      )}
                  </dd>
                </div>
                <div>
                  <dt>Chunk preview ({sel.chunks === null
                    ? 'No Data' : `${sel.chunks} chunks`})</dt>
                  <dd>
                    {sel.chunkPreview.length === 0 ? (
                      <span className="ai-v2-note">
                        {sel.status === 'PENDING'
                          ? 'Chunks index after QM approval.'
                          : 'No chunk preview reported — No Data.'}
                      </span>
                    ) : (
                      <ul className="ai-chunk-preview">
                        {sel.chunkPreview.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    )}
                  </dd>
                </div>
              </dl>
              <div className="ai-v2-actions">
                <button type="button" className="ai-v2-primary"
                  disabled={p.aiPaused || !approve?.canApprove || p.approving}
                  title={p.aiPaused
                    ? 'Approvals are paused while AI is disabled'
                    : approve?.reason ?? undefined}
                  onClick={() => p.onApprove(sel)}>
                  {p.approving ? 'Approving…' : 'Approve & Swap Rev'}
                </button>
                <button type="button" className="ai-v2-btn"
                  disabled={p.aiPaused || p.downloading}
                  onClick={() => p.onDownload(sel)}>
                  <Icon name="download" size={14} />
                  {p.downloading ? 'Downloading…' : 'Download Original PDF'}
                </button>
              </div>
              {approve?.reason && (
                <p className="ai-v2-note" role="status">{approve.reason}</p>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

export default function SopVault() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [searchParams] = useSearchParams();
  const highlightId = deepLinkId(searchParams, 'doc');
  // SOP Vault list/upload/approve need only the AI_ENABLED flag
  // (backend _require_enabled), not a healthy Ollama — indexing
  // queues while the model is down. Generation triggers elsewhere
  // use aiEnabled (flag + healthy).
  const { flagEnabled, loading: healthLoading } = useAiHealth();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [meta, setMeta] = useState({
    title: '', docCode: '', revision: '', scope: '',
  });
  const [dragging, setDragging] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const deepLinkApplied = useRef(false);

  const q = useQuery({
    queryKey: ['ai-sop-vault'],
    queryFn: fetchSopVault,
    retry: false,
    staleTime: 30_000,
  });
  const docs = q.data?.docs ?? [];
  // Approved/current first; a pending revision is never auto-selected.
  const selected = pickSopSelection(docs, highlightId, selectedId);

  useDeepLinkHighlight(!!highlightId && docs.length > 0, [docs.length]);
  useEffect(() => {
    if (highlightId && !deepLinkApplied.current && selected) {
      deepLinkApplied.current = true;
      setSelectedId(selected.id);
    }
  }, [highlightId, selected]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ai-sop-vault'] });
    qc.invalidateQueries({ queryKey: ['ai-health'] });
    qc.invalidateQueries({ queryKey: ['ai-admin-status'] });
  };
  const upload = useMutation({
    mutationFn: () => uploadSopPdf(file!, meta),
    onSuccess: (doc) => {
      toast('success', 'SOP revision uploaded — pending QM sign (four-eyes)');
      setFile(null); setFileError(null);
      setMeta({ title: '', docCode: '', revision: '', scope: '' });
      if (doc) setSelectedId(doc.id);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const approve = useMutation({
    mutationFn: (d: SopDocVersion) => approveSopVersion(d.id),
    onSuccess: () => {
      toast('success', 'Approved — this revision is now current; the old rev archived');
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const state: SopVaultViewProps['state'] = q.isLoading
    ? 'loading'
    : q.isError ? panelStateForError(q.error)
    : docs.length === 0 ? 'empty' : 'ready';

  return (
    <>
      <PageHead title="SOP Vault"
        sub="Controlled SOP PDFs for the Copilot — QE/QM upload, QM four-eyes approve & swap, only the approved current rev is cited" />
      <SopVaultView
        state={state}
        data={q.data ?? null}
        selected={selected}
        highlightId={highlightId}
        canUpload={hasRole(user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER')}
        userId={user?.id ?? null}
        roles={user?.roles ?? []}
        aiPaused={!healthLoading && !flagEnabled}
        file={file}
        fileError={fileError}
        meta={meta}
        uploading={upload.isPending}
        approving={approve.isPending}
        downloading={downloading}
        dragging={dragging}
        onSelect={(d) => setSelectedId(d.id)}
        onFile={(f) => {
          setFile(f);
          setFileError(f ? validateSopUpload(f) : null);
          if (f && !meta.title) {
            setMeta((m) => ({
              ...m, title: f.name.replace(/\.pdf$/i, ''),
            }));
          }
        }}
        onMeta={(patch) => setMeta((m) => ({ ...m, ...patch }))}
        onUpload={() => {
          if (file && !fileError && flagEnabled) upload.mutate();
        }}
        onApprove={(d) => {
          if (!flagEnabled || approve.isPending) return;
          if (window.confirm(
            `Approve & Swap Rev: ${d.docCode ?? ''} ${d.title} `
            + `Rev ${d.revision ?? '?'} becomes the current approved `
            + 'revision and the previous rev archives. Continue?')) {
            approve.mutate(d);
          }
        }}
        onDownload={async (d) => {
          if (downloading || !flagEnabled) return;
          setDownloading(true);
          try {
            const { blob, filename } = await downloadSopOriginal(d);
            downloadBlob(blob, filename ?? d.fileName
              ?? `${d.docCode ?? 'sop'}-${d.revision ?? 'rev'}.pdf`);
          } catch (e) {
            toast('error', errText(e));
          } finally {
            setDownloading(false);
          }
        }}
        onRetry={() => void q.refetch()}
        onDragging={setDragging}
      />
    </>
  );
}
