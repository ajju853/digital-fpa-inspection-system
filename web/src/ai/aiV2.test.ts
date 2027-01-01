import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api';
import {
  RADAR_DEBOUNCE_MS, RADAR_MIN_CHARS, applyStreamEvent,
  classifyChatResult, deepLinkId, feedbackReasonLabel,
  internalRoute, lessonsDraftText, normalizeDossier,
  normalizeFeedbackQueue, normalizeSimilarDefects, normalizeSopVault,
  panelStateForError, radarQueryReady, sopApproveState,
  validateSopUpload, type AiChatResult,
} from './aiApi';
import { CopilotDrawerView, FeedbackReasonPills } from './CopilotDrawer';
import { RepeatDefectRadarView, appendLessonsToDraft }
  from './RepeatDefectRadar';
import { AuditDossierView } from './AuditDossierTab';
import { FeedbackQueueView } from './FeedbackQueue';
import { SopVaultView, type SopVaultViewProps }
  from '../pages/SopVault';
import apiSrcRaw from './aiApi.ts?raw';
import drawerSrcRaw from './CopilotDrawer.tsx?raw';
import radarSrcRaw from './RepeatDefectRadar.tsx?raw';
import adminSrcRaw from './AiAdminTab.tsx?raw';
import appSrcRaw from '../App.tsx?raw';
import ncrSrcRaw from '../pages/NcrCapa.tsx?raw';
import reportsSrcRaw from '../pages/Reports.tsx?raw';
import scarSrcRaw from '../pages/SupplierReports.tsx?raw';
import suppliersSrcRaw from '../pages/Suppliers.tsx?raw';
import gaugesSrcRaw from '../pages/Gauges.tsx?raw';
import aiCssRaw from './ai.css?raw';

// Windows CRLF: source assertions use \n literals.
const normalizeSrc = (src: string) => src.replace(/\r\n/g, '\n');
const apiSrc = normalizeSrc(apiSrcRaw);
const drawerSrc = normalizeSrc(drawerSrcRaw);
const radarSrc = normalizeSrc(radarSrcRaw);
const adminSrc = normalizeSrc(adminSrcRaw);
const appSrc = normalizeSrc(appSrcRaw);
const ncrSrc = normalizeSrc(ncrSrcRaw);
const reportsSrc = normalizeSrc(reportsSrcRaw);
const scarSrc = normalizeSrc(scarSrcRaw);
const suppliersSrc = normalizeSrc(suppliersSrcRaw);
const gaugesSrc = normalizeSrc(gaugesSrcRaw);
const aiCss = normalizeSrc(aiCssRaw);

const noop = () => {};
const wrap = (el: React.ReactElement) =>
  renderToString(createElement(MemoryRouter, null, el));

const sopData = normalizeSopVault({
  kpis: { approved_current: 12, pending_qm_sign: 2, archived_revs: 5, rag_chunks: 340 },
  documents: [
    { version_id: 'v2', doc_code: 'SOP-MLD-001', title: 'Moulding Startup',
      revision: 'R3', scope: 'Moulding', status: 'PENDING_QM_SIGN',
      chunk_count: 0, sha256: 'abc123', uploaded_by_name: 'QE One',
      uploaded_by_id: 'qe-1', roles: ['QUALITY_ENGINEER', 'QUALITY_MANAGER'],
      chunk_preview: [] },
    { version_id: 'v1', doc_code: 'SOP-MLD-001', title: 'Moulding Startup',
      revision: 'R2', scope: 'Moulding', status: 'APPROVED',
      is_current: true, chunk_count: 42, sha256: 'def456',
      roles: ['INSPECTOR'], chunk_preview: ['Check cushion setting.'] },
  ],
});

function renderSop(extra: Partial<SopVaultViewProps> = {}) {
  return wrap(createElement(SopVaultView, {
    state: 'ready', data: sopData, selected: sopData.docs[0],
    highlightId: 'v2', canUpload: true, userId: 'qm-1',
    roles: ['QUALITY_MANAGER'], aiPaused: false, file: null,
    fileError: null,
    meta: { title: '', docCode: '', revision: '', scope: '' },
    uploading: false, approving: false, downloading: false,
    dragging: false, onSelect: noop, onFile: noop, onMeta: noop,
    onUpload: noop, onApprove: noop, onDownload: noop, onRetry: noop,
    onDragging: noop, ...extra,
  }));
}

describe('V2 SOP Vault', () => {
  it('normalises docs + KPIs, pending status alias maps', () => {
    expect(sopData.kpis).toEqual({
      approvedCurrent: 12, pendingQmSign: 2, archivedRevs: 5, ragChunks: 340,
    });
    expect(sopData.docs[0].status).toBe('PENDING');
    expect(sopData.docs[1].isCurrent).toBe(true);
  });
  it('empty vault: honest zeros + No Data chunks, never fake totals', () => {
    const empty = normalizeSopVault({ documents: [] });
    expect(empty.kpis.approvedCurrent).toBe(0);
    expect(empty.kpis.ragChunks).toBeNull();
    const html = renderSop({ state: 'empty', data: empty, selected: null });
    expect(html).toContain('No SOPs in the vault yet');
    expect(html).toContain('No Data');
  });
  it('renders KPI tiles, table, inspector, ZERO CLOUD OCR, highlight', () => {
    const html = renderSop();
    for (const t of ['Approved Current', 'Pending QM Sign', 'Archived Revs',
      'RAG Chunks', 'ZERO CLOUD OCR', 'max 15 MB', 'SOP-MLD-001',
      'Pending QM Sign', 'abc123', 'Quality Engineer',
      'Approve &amp; Swap Rev', 'Download Original PDF',
      'ai-deeplink-highlight']) {
      expect(html).toContain(t);
    }
  });
  it('403 / 503 states degrade gracefully', () => {
    expect(renderSop({ state: 'forbidden', data: null, selected: null }))
      .toContain('No access to the SOP Vault');
    expect(renderSop({ state: 'disabled', data: null, selected: null }))
      .toContain('inspections work normally');
    expect(panelStateForError(new ApiError(403, 'X', 'no'))).toBe('forbidden');
    expect(panelStateForError(new ApiError(503, 'X', 'off'))).toBe('disabled');
  });
  it('four-eyes: QM only, never own upload, pending only', () => {
    const doc = sopData.docs[0];
    expect(sopApproveState(doc, 'qm-1', ['QUALITY_MANAGER']).canApprove)
      .toBe(true);
    expect(sopApproveState(doc, 'qe-1', ['QUALITY_MANAGER']).reason)
      .toContain('Four-eyes');
    expect(sopApproveState(doc, 'qe-2', ['QUALITY_ENGINEER']).reason)
      .toContain('Quality Manager sign-off only');
    expect(sopApproveState(sopData.docs[1], 'qm-1', ['QUALITY_MANAGER'])
      .canApprove).toBe(false);
    // Disabled button carries the reason in the page.
    const html = renderSop({ roles: ['QUALITY_ENGINEER'], userId: 'qe-2' });
    expect(html).toContain('Approve &amp; Swap Rev is Quality Manager');
    expect(html).toMatch(/disabled[^>]*>Approve/);
  });
  it('upload gate: PDF only, ≤15MB', () => {
    expect(validateSopUpload(null)).toContain('Choose a PDF');
    expect(validateSopUpload({ name: 'sop.docx', size: 100, type: 'x' }))
      .toContain('Only PDF');
    expect(validateSopUpload({ name: 'sop.pdf', size: 16 * 1048576 }))
      .toContain('limit is 15 MB');
    expect(validateSopUpload({ name: 'sop.pdf', size: 1024 })).toBeNull();
  });
  it('backend nested documents[].versions[] flatten per revision', () => {
    const nested = normalizeSopVault({ documents: [{
      id: 'doc-1', doc_code: 'SOP-MLD-001', title: 'Moulding Startup',
      category: 'Moulding', role_scope: ['INSPECTOR', 'QUALITY_ENGINEER'],
      versions: [
        { id: 'ver-2', rev_code: 'R3', status: 'PENDING', sha256: 'aaa',
          uploaded_by: 'qe-uuid', page_count: 4, parser: 'PYPDF',
          download_route: '/api/v1/ai/sop-vault/ver-2/download' },
        { id: 'ver-1', rev_code: 'R2', status: 'APPROVED', sha256: 'bbb',
          uploaded_by: 'qe-uuid', approved_by: 'qm-uuid' },
        { id: 'ver-3', rev_code: 'R4', status: 'OCR_CHECK', sha256: 'ccc',
          uploaded_by: 'qe-uuid' },
      ],
    }] });
    expect(nested.docs).toHaveLength(3);
    expect(nested.docs[0]).toMatchObject({
      id: 'ver-2', docId: 'doc-1', docCode: 'SOP-MLD-001',
      revision: 'R3', scope: 'Moulding', status: 'PENDING',
      uploadedById: 'qe-uuid', pageCount: 4,
    });
    expect(nested.docs[0].roles).toContain('INSPECTOR');
    expect(nested.kpis.approvedCurrent).toBe(1);
    expect(nested.kpis.pendingQmSign).toBe(1);
    expect(sopApproveState(nested.docs[2], 'qm-1', ['QUALITY_MANAGER'])
      .reason).toContain('OCR check');
    expect(apiSrc).toContain("fd.append('rev_code'");
  });
  it('route + endpoints wired, internal evidence route allowed', () => {
    expect(appSrc).toContain('path="/sop-vault"');
    expect(apiSrc).toContain("'/ai/sop-vault/upload'");
    expect(apiSrc).toContain('/approve`');
    expect(internalRoute('/sop-vault?doc=v2')).toBe('/sop-vault?doc=v2');
  });
});

describe('V2 repeat-defect radar', () => {
  const results = normalizeSimilarDefects({ similar: [
    { ncr_id: 'n1', ncr_number: 'NCR-2026-0012', match_pct: 87,
      problem_statement: 'Sink marks on rib boss',
      root_cause: 'Low packing pressure', lessons: 'Raise cushion +2mm' },
    { ncr_id: 'n2', ncr_number: 'NCR-2026-0004', similarity: 0.62,
      problem_statement: 'Sink near gate' },
  ] });
  it('debounce 500ms + min 15 chars gate', () => {
    expect(RADAR_DEBOUNCE_MS).toBe(500);
    expect(RADAR_MIN_CHARS).toBe(15);
    expect(radarQueryReady('short')).toBe(false);
    expect(radarQueryReady('  sink marks on rib boss  ')).toBe(true);
    expect(radarSrc).toContain(
      'useDebouncedValue(problemText, RADAR_DEBOUNCE_MS)');
    expect(radarSrc).toContain('if (healthLoading || !aiEnabled) return null');
  });
  it('match % normalises 0-1 and 0-100, sorts desc, deep-links NCR', () => {
    expect(results[0].matchPct).toBe(87);
    expect(results[1].matchPct).toBe(62);
    expect(results[0].route).toBe('/ncr?id=n1');
    const html = wrap(createElement(RepeatDefectRadarView, {
      state: 'ready', chars: 30, results, copiedId: null,
      onCopyLessons: noop,
    }));
    expect(html).toContain('87% MATCH');
    expect(html).toContain('Root cause then:');
    expect(html).toContain('href="/ncr?id=n1"');
    expect(html).toContain('Copy Lessons to Draft');
    expect(html).toContain('HINT ONLY');
  });
  it('idle/empty/unavailable never block raising', () => {
    for (const [state, text] of [
      ['idle', 'never blocks raising'],
      ['empty', 'No Data'],
      ['unavailable', 'still'],
    ] as const) {
      const html = wrap(createElement(RepeatDefectRadarView, {
        state, chars: 3, results: [], copiedId: null, onCopyLessons: noop,
      }));
      expect(html).toContain(text);
    }
  });
  it('lessons append below human draft, never replace it', () => {
    const merged = appendLessonsToDraft(
      'My problem text', lessonsDraftText(results[0]));
    expect(merged.startsWith('My problem text')).toBe(true);
    expect(merged).toContain('Lessons from NCR-2026-0012');
    expect(ncrSrc).toContain('<RepeatDefectRadar');
    expect(ncrSrc).toContain('appendLessonsToDraft');
    // Backend radar contract: query field + hints[] with score/snippet.
    expect(apiSrc).toContain('query: payload.problemText');
    const hints = normalizeSimilarDefects({ hints: [{
      ncr_id: 'n9', ncr_number: 'NCR-9', title: 'Sink', score: 0.9,
      snippet: 'Root cause: low packing', internal_route: '/ncr?id=n9',
    }] });
    expect(hints[0].matchPct).toBe(90);
    expect(hints[0].snippet).toContain('low packing');
  });
});

describe('V2 audit dossier', () => {
  const dossier = normalizeDossier({
    machine_code: 'MLD-03', window_days: 30,
    counts: { inspections: 120, ng: 4, open_ncrs: 2, patrol_misses: null },
    summary_draft: 'NG concentrated on night shift.',
    sources: [{ id: 'SRC-1', title: 'NCR-2026-0012', route: '/ncr?id=n1' },
      { id: 'SRC-2', title: 'External', route: 'https://evil.example/x' }],
  });
  const render = (extra: Record<string, unknown> = {}) =>
    wrap(createElement(AuditDossierView, {
      state: 'ready', machines: [{ id: 'm1', code: 'MLD-03', name: 'Moulding 3' }],
      machineId: 'm1', windowDays: 30, dossier, exporting: null,
      onMachine: noop, onWindow: noop, onGenerate: noop, onExport: noop,
      ...extra,
    }));
  it('SQL count tiles + No Data + draft summary + safe source links', () => {
    const html = render();
    expect(html).toContain('SQL-VERIFIED COUNTS');
    expect(html).toContain('120');
    expect(html).toContain('No Data'); // patrol_misses null
    expect(html).toContain('AI summary draft');
    expect(html).toContain('href="/ncr?id=n1"');
    expect(html).not.toContain('evil.example');
    expect(html).toContain('Export PDF');
    expect(html).toContain('Export CSV');
  });
  it('403/503/empty-count states', () => {
    expect(render({ state: 'forbidden', dossier: null }))
      .toContain('No access to the audit dossier');
    expect(render({ state: 'disabled', dossier: null }))
      .toContain('Copilot paused');
    const empty = normalizeDossier({ counts: {}, summary_draft: null });
    expect(render({ dossier: empty })).toContain('No Data');
    expect(render({ dossier: empty })).toContain('nothing was invented');
  });
  it('reports tab gated on AI health + ?tab=dossier', () => {
    expect(reportsSrc).toContain('<AuditDossierTab />');
    expect(reportsSrc).toContain("searchParams.get('tab') === 'dossier'");
    expect(apiSrc).toContain("'/ai/dossier'");
    const backendShape = normalizeDossier({
      machine_code: 'MLD-03', data_status: 'OK',
      stats: { window_days: 30, fpas_submitted: 10, open_ncrs: 1 },
      summary: 'Draft prose.',
      source_links: [{ label: 'SOP Vault', internal_route: '/sop-vault' }],
    });
    expect(backendShape.counts).toEqual([
      { label: 'FPAs submitted', value: 10 },
      { label: 'Open NCRs', value: 1 },
    ]);
    expect(backendShape.windowDays).toBe(30);
    expect(backendShape.sources[0].title).toBe('SOP Vault');
    expect(apiSrc).toContain("apiBlob('/ai/dossier'");
  });
});

describe('V2 feedback queue + DLQ + worker health', () => {
  const data = normalizeFeedbackQueue({
    tickets: [{ id: 't1', reason_code: 'MISSING_SOP', feedback: 'DOWN',
      question: 'Hold SOP?', status: 'OPEN', user: 'qe1' }],
    dlq_failed: 3,
    worker: { status: 'healthy', pending: 5 },
  });
  const render = (extra: Record<string, unknown> = {}) =>
    wrap(createElement(FeedbackQueueView, {
      state: 'ready', data, canResolve: true, resolvingId: null,
      retrying: false, onResolve: noop, onRetryDlq: noop,
      onRetryLoad: noop, ...extra,
    }));
  it('tickets, reason label, DLQ count, worker pill, QM resolve', () => {
    expect(data.dlqFailed).toBe(3);
    expect(data.worker.healthy).toBe(true);
    expect(feedbackReasonLabel('OUTDATED_REV')).toBe('Outdated Rev');
    const html = render();
    for (const t of ['Missing SOP', 'DLQ failed jobs', 'Retry Failed Jobs',
      'WORKER HEALTHY', 'Resolve (QM)', 'Hold SOP?']) {
      expect(html).toContain(t);
    }
  });
  it('Admin read-only: resolve disabled with QM-only reason', () => {
    const html = render({ canResolve: false });
    expect(html).toContain('Resolve is Quality Manager only');
    expect(html).toMatch(/disabled[^>]*>Resolve/);
  });
  it('empty/403/503 + DLQ zero disables retry honestly', () => {
    expect(render({ state: 'empty', data: normalizeFeedbackQueue({ tickets: [], dlq_failed: 0 }) }))
      .toContain('No Data — no feedback tickets');
    expect(render({ state: 'forbidden', data: null }))
      .toContain('No access to the feedback queue');
    expect(render({ state: 'disabled', data: null }))
      .toContain('Copilot paused');
    const zero = render({
      data: normalizeFeedbackQueue({ tickets: [], dlq_failed: 0 }),
      state: 'empty',
    });
    expect(zero).toContain('dead-letter queue is clear');
  });
  it('admin tab wires queue + ?view=quality; endpoints present', () => {
    expect(adminSrc).toContain('<FeedbackQueue');
    expect(adminSrc).toContain("searchParams.get('view') === 'quality'");
    expect(apiSrc).toContain("'/ai/admin/feedback-queue?status=ALL'");
    expect(apiSrc).toContain('/resolve`');
    expect(apiSrc).toContain("'/ai/admin/dlq/retry'");
  });
});

describe('V2 replace_refusal + reason pills', () => {
  const grounded: AiChatResult = {
    text: 'Check cushion [SRC-1].', citations: [{
      id: 'SRC-1', title: 'NCR', route: '/ncr',
    }],
    refused: false, interactionId: 'i1', model: 'gemma3', latencyMs: 10,
  };
  it('replace_refusal swaps whole answer, drops citations', () => {
    const acc = applyStreamEvent(grounded, {
      event: 'replace_refusal',
      data: '{"answer":"No approved evidence — refusal.","interaction_id":"i1"}',
    });
    expect(acc.text).toBe('No approved evidence — refusal.');
    expect(acc.citations).toEqual([]);
    expect(acc.refused).toBe(true);
    expect(classifyChatResult(acc)).toBe('refusal');
  });
  it('plain-text + empty replace_refusal still refuse cleanly', () => {
    expect(applyStreamEvent(grounded, {
      event: 'replace_refusal', data: 'Refused.',
    }).text).toBe('Refused.');
    const empty = applyStreamEvent(grounded, {
      event: 'replace_refusal', data: '{}',
    });
    expect(empty.text).toContain('cannot answer reliably');
    expect(empty.text).not.toContain('cushion');
  });
  it('drawer handles onReplaceRefusal + sends reason_code', () => {
    expect(drawerSrc).toContain('onReplaceRefusal');
    expect(apiSrc).toContain('reason_code: reasonCode');
    const pills = renderToString(createElement(FeedbackReasonPills, {
      reason: null, sent: false, onPick: noop,
    }));
    for (const label of ['Missing SOP', 'Outdated Rev', 'Wrong Language',
      'Unhelpful', 'Send without reason']) {
      expect(pills).toContain(label);
    }
    const drawer = wrap(createElement(CopilotDrawerView, {
      state: 'grounded', scopeLabel: 'Grounded', model: 'gemma3',
      question: 'Q', answer: 'A', citations: [], latencyMs: 1,
      errorNote: null, input: '', inserted: false, copied: false,
      feedback: 'down', feedbackReason: null, feedbackSent: false,
      onClose: noop, onInput: noop, onAsk: noop, onStop: noop,
      onRetry: noop, onInsert: noop, onCopy: noop, onFeedback: noop,
      onFeedbackReason: noop,
    }));
    expect(drawer).toContain('Missing SOP');
  });
});

describe('V2 deep-link highlight parsing + wiring', () => {
  it('parses id/scar/grn/doc, rejects unsafe values', () => {
    expect(deepLinkId('?id=abc-123', 'id')).toBe('abc-123');
    expect(deepLinkId(new URLSearchParams('scar=NCR-2026-1'), 'scar'))
      .toBe('NCR-2026-1');
    expect(deepLinkId('?grn=GRN.42', 'grn')).toBe('GRN.42');
    expect(deepLinkId('?doc=SOP-MLD-001', 'doc')).toBe('SOP-MLD-001');
    expect(deepLinkId('?id=https://evil.example', 'id')).toBeNull();
    expect(deepLinkId('?id=a b', 'id')).toBeNull();
    expect(deepLinkId('', 'id')).toBeNull();
    expect(deepLinkId(`?id=${'x'.repeat(200)}`, 'id')).toBeNull();
  });
  it('all four pages highlight + scroll, harmless when absent', () => {
    for (const src of [ncrSrc, scarSrc, suppliersSrc, gaugesSrc]) {
      expect(src).toContain('ai-deeplink-highlight');
      expect(src).toContain('useDeepLinkHighlight');
    }
    expect(scarSrc).toContain("deepLinkId(searchParams, 'scar')");
    expect(suppliersSrc).toContain("deepLinkId(searchParams, 'grn')");
    expect(gaugesSrc).toContain("deepLinkId(searchParams, 'id')");
    expect(gaugesSrc).toContain('setDetailFor(found)');
    expect(apiSrc).toContain("querySelector<HTMLElement>(\n        '.ai-deeplink-highlight')");
  });
  it('css: lime never carries white, 44px targets, daylight highlight', () => {
    expect(aiCss).toMatch(/\.ai-v2-primary\{background:#DCFF00;color:#121412/);
    expect(aiCss).toMatch(/\.ai-zero-cloud\{[^}]*background:#DCFF00;color:#121412/);
    expect(aiCss).not.toMatch(/background:#DCFF00[^}]*color:#fff/i);
    expect(aiCss).toContain('.ai-v2 .btn,.ai-v2 button,.ai-v2 select,.ai-v2 input{min-height:44px}');
    expect(aiCss).toContain(':root[data-theme="daylight"] .ai-deeplink-highlight');
    expect(aiCss).toMatch(/\.ai-v2-grid\{[^}]*minmax\(0,1fr\)/);
  });
});
