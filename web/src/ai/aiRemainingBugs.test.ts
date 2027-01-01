import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api';
import {
  insertDraftIntoPage, normalizeAdminStatus, normalizeHealth,
  stateForError,
} from './aiApi';
import { AiAdminTabView } from './AiAdminTab';
import {
  AuditDossierView, dossierMatchesSelection,
} from './AuditDossierTab';
import { CopilotDrawerView } from './CopilotDrawer';
import { FeedbackQueueView } from './FeedbackQueue';
import { NcrDraftCardView, mergeDraftWhys } from './NcrDraftCard';
import { appendLessonsToDraft } from './RepeatDefectRadar';
import aiApiSrcRaw from './aiApi.ts?raw';
import adminSrcRaw from './AiAdminTab.tsx?raw';
import dossierSrcRaw from './AuditDossierTab.tsx?raw';
import drawerSrcRaw from './CopilotDrawer.tsx?raw';
import ncrCardSrcRaw from './NcrDraftCard.tsx?raw';
import appSrcRaw from '../App.tsx?raw';
import ncrSrcRaw from '../pages/NcrCapa.tsx?raw';
import reportsSrcRaw from '../pages/Reports.tsx?raw';
import settingsSrcRaw from '../pages/Settings.tsx?raw';
import sopSrcRaw from '../pages/SopVault.tsx?raw';

// Windows CRLF: source assertions use \n literals.
const normalizeSrc = (src: string) => src.replace(/\r\n/g, '\n');
const aiApiSrc = normalizeSrc(aiApiSrcRaw);
const adminSrc = normalizeSrc(adminSrcRaw);
const dossierSrc = normalizeSrc(dossierSrcRaw);
const drawerSrc = normalizeSrc(drawerSrcRaw);
const ncrCardSrc = normalizeSrc(ncrCardSrcRaw);
const appSrc = normalizeSrc(appSrcRaw);
const ncrSrc = normalizeSrc(ncrSrcRaw);
const reportsSrc = normalizeSrc(reportsSrcRaw);
const settingsSrc = normalizeSrc(settingsSrcRaw);
const sopSrc = normalizeSrc(sopSrcRaw);

/* Regressions for the remaining confirmed WEB AI bug batch. */

const noop = () => {};
const wrap = (el: React.ReactElement) =>
  renderToString(createElement(MemoryRouter, null, el));

/** Is the <button> whose label contains `label` disabled? */
function buttonDisabled(html: string, label: string): boolean {
  const idx = html.indexOf(label);
  expect(idx, `button ${label}`).toBeGreaterThan(-1);
  const start = html.lastIndexOf('<button', idx);
  return html.slice(start, html.indexOf('>', start)).includes('disabled');
}

describe('1. radar lessons never pollute problem_statement', () => {
  const lessons = 'Lessons from NCR-1 (similar closed NCR — verify before use):\n'
    + 'Root cause then: low packing\nWhat worked: raise cushion';
  it('append once: repeat copy (even after edits) does not duplicate', () => {
    const once = appendLessonsToDraft('', lessons);
    expect(once).toBe(lessons);
    expect(appendLessonsToDraft(once, lessons)).toBe(once);
    const edited = `${once} (checked on MLD-03)`;
    expect(appendLessonsToDraft(edited, lessons)).toBe(edited);
    const other = appendLessonsToDraft(once,
      'Lessons from NCR-2 (similar closed NCR — verify before use):\nWhat worked: x');
    expect(other).toContain('NCR-1');
    expect(other).toContain('NCR-2');
  });
  it('no truncation of long lessons', () => {
    const long = `Lessons from NCR-9 (similar closed NCR — verify before use):\n${'x'.repeat(6000)}`;
    expect(appendLessonsToDraft('', long)).toHaveLength(long.length);
  });
  it('NCR page: lessons go to separate non-submitted draft field', () => {
    expect(ncrSrc).toContain('const [lessonsDraft, setLessonsDraft]');
    expect(ncrSrc).toContain('appendLessonsToDraft(\n                      lessonsDraft, lessons)');
    expect(ncrSrc).not.toContain('appendLessonsToDraft(\n                      f.problem_statement');
    expect(ncrSrc).not.toMatch(/lessons[\s\S]{0,200}slice\(0, 4000\)/);
    // create payload still sends only the human problem statement
    expect(ncrSrc).toContain(
      'problem_statement: form.problem_statement.trim()');
    expect(ncrSrc).toContain('Lessons draft (not submitted)');
  });
  it('5-Why copy fills only empty rows, never erases human rows', () => {
    const merged = mergeDraftWhys(
      ['human why 1', '', 'human why 3', '', ''],
      ['draft 1', 'draft 2', 'draft 3', 'draft 4', 'draft 5']);
    expect(merged.rows).toEqual(
      ['human why 1', 'draft 2', 'human why 3', 'draft 4', 'draft 5']);
    expect(merged).toMatchObject({ filled: 3, skipped: 2 });
    const full = mergeDraftWhys(
      ['a', 'b', 'c', 'd', 'e'], ['1', '2', '3', '4', '5']);
    expect(full.rows).toEqual(['a', 'b', 'c', 'd', 'e']);
    expect(full).toMatchObject({ filled: 0, skipped: 5 });
    expect(ncrSrc).toContain('mergeDraftWhys(whys, draftWhys)');
    expect(ncrSrc).not.toContain('draftWhys.slice(0, 5).forEach');
  });
});

describe('2. Insert-as-Draft only into explicit opt-in field', () => {
  interface FakeEl {
    tagName: string; value: string; offsetParent: object | null;
    closest: () => null; dispatchEvent: () => boolean;
    focus: () => void; optIn: boolean;
  }
  const el = (value: string, optIn: boolean): FakeEl => ({
    tagName: 'TEXTAREA', value, offsetParent: {}, optIn,
    closest: () => null, dispatchEvent: () => true, focus: noop,
  });
  const fakeDoc = (els: FakeEl[], selectors: string[]) => ({
    querySelectorAll: (sel: string) => {
      selectors.push(sel);
      // Emulate the browser: an opt-in selector matches only opt-ins.
      return sel.includes('data-ai-draft-target')
        ? els.filter((e) => e.optIn) : els;
    },
  }) as unknown as Document;

  it('no opt-in field => false, guessed textarea untouched (Copy offered)', () => {
    const problem = el('human problem statement', false);
    const remarks = el('', false);
    const selectors: string[] = [];
    expect(insertDraftIntoPage('AI draft',
      fakeDoc([problem, remarks], selectors))).toBe(false);
    expect(problem.value).toBe('human problem statement');
    expect(remarks.value).toBe('');
    expect(selectors[0]).toContain('[data-ai-draft-target]');
    expect(aiApiSrc).not.toMatch(/remark\|note\|comment/);
  });
  it('opt-in field receives draft once, appended below human text', () => {
    const lessons = el('my notes', true);
    const doc = fakeDoc([el('problem', false), lessons], []);
    expect(insertDraftIntoPage('AI draft', doc)).toBe(true);
    expect(lessons.value).toBe('my notes\n\nAI draft');
    expect(insertDraftIntoPage('AI draft', doc)).toBe(true);
    expect(lessons.value).toBe('my notes\n\nAI draft'); // no duplicate
    expect(insertDraftIntoPage('   ', doc)).toBe(false);
  });
  it('NCR draft fields opt in; problem statement does not', () => {
    expect(ncrSrc.match(/data-ai-draft-target/g)).toHaveLength(2);
    expect(ncrSrc).toContain('id="ncr-lessons-draft"');
    expect(ncrSrc).toContain('id="ncr-draft-notes"');
    expect(ncrSrc).not.toMatch(/id="ncr-problem"[^>]*data-ai-draft-target/);
    expect(drawerSrc).toContain('No draft-note field on this page');
  });
});

describe('3. admin console honesty + DLQ gating', () => {
  // Real backend /ai/admin/status shape: no corpora, no recent.
  const backendStatus = normalizeAdminStatus({
    enabled: true, ollama: 'healthy', chat_model: 'gemma3:4b',
    indexed_documents_current: 12, outbox_pending: 1,
    outbox_failed: 2, interactions: 5, refusal_rate: 0.2,
  });
  const renderAdmin = (status = backendStatus) =>
    renderToString(createElement(AiAdminTabView, {
      status, busy: false, onResync: noop, onProbe: noop,
    }));
  it('omitted corpora/recent => not-reported, never fabricated ON', () => {
    expect(backendStatus.corpora).toBeNull();
    expect(backendStatus.recent).toBeNull();
    const html = renderAdmin();
    expect(html).toContain('did not report approved corpora');
    expect(html).toContain('did not report recent interactions');
    expect(html).not.toContain('Published Templates');
    expect(html).not.toContain('Closed NCRs / Verified 8D');
    expect(html).not.toContain('no AI interactions recorded yet');
    expect(adminSrc).not.toContain('DEFAULT_CORPORA');
  });
  it('reported-empty is distinct from not-reported', () => {
    const html = renderAdmin(normalizeAdminStatus({
      enabled: true, ollama: 'healthy', corpora: [], recent: [],
    }));
    expect(html).toContain('no approved corpora reported');
    expect(html).toContain('No AI interactions recorded yet');
  });
  it('corpus without status/enabled is UNKNOWN, not ON/OFF', () => {
    const s = normalizeAdminStatus({
      enabled: true, corpora: [{ name: 'SOP PDFs' }],
    });
    expect(s.corpora?.[0].status).toBe('UNKNOWN');
    expect(renderAdmin(s)).toContain('UNKNOWN');
  });
  it('no hardcoded Ollama URL presented as fact', () => {
    expect(renderAdmin()).not.toContain('127.0.0.1');
    expect(adminSrc).not.toContain('11434');
    expect(renderAdmin()).toContain('server-configured');
  });
  it('DLQ retry disabled in error/forbidden/disabled/loading', () => {
    for (const state of ['error', 'forbidden', 'disabled', 'loading'] as const) {
      const html = wrap(createElement(FeedbackQueueView, {
        state, data: null, fallbackDlqFailed: 3, canResolve: true,
        resolvingId: null, retrying: false, onResolve: noop,
        onRetryDlq: noop, onRetryLoad: noop,
      }));
      expect(buttonDisabled(html, 'Retry Failed Jobs'), state).toBe(true);
    }
  });
  it('Admin (canResolve=false) may still DLQ-retry: backend is ai:admin QM+Admin', () => {
    const html = wrap(createElement(FeedbackQueueView, {
      state: 'ready',
      data: {
        tickets: [{
          id: 't1', interactionId: null, rating: 'DOWN',
          reasonCode: 'MISSING_SOP', reasonLabel: 'Missing SOP',
          question: 'Q', answerPreview: null, userLabel: 'qe',
          status: 'OPEN', createdAt: null, route: null,
        }],
        dlqFailed: 3,
        worker: { healthy: true, label: 'healthy', pending: 0, lastSeenAt: null },
      },
      canResolve: false, resolvingId: null, retrying: false,
      onResolve: noop, onRetryDlq: noop, onRetryLoad: noop,
    }));
    expect(buttonDisabled(html, 'Retry Failed Jobs')).toBe(false);
    expect(buttonDisabled(html, 'Resolve (QM)')).toBe(true);
  });
});

describe('4. dossier: Admin hidden, export/selection/machines guards', () => {
  const dossier = {
    machineId: 'm1', machineLabel: 'MLD-03', windowDays: 30,
    counts: [{ label: 'Inspections', value: 3 }],
    summaryDraft: 'Draft.', sources: [], generatedAt: null,
    refused: false,
  };
  const render = (extra: Record<string, unknown> = {}) =>
    wrap(createElement(AuditDossierView, {
      state: 'idle', machines: [{ id: 'm1', code: 'MLD-03', name: 'M3' }],
      machineId: 'm1', windowDays: 30, dossier: null, exporting: null,
      onMachine: noop, onWindow: noop, onGenerate: noop,
      onExport: noop, ...extra,
    }));
  it('export disabled before generate and during generation', () => {
    expect(buttonDisabled(render(), 'Export PDF')).toBe(true);
    expect(buttonDisabled(render(), 'Export CSV')).toBe(true);
    const loading = render({ state: 'loading', dossier });
    expect(buttonDisabled(loading, 'Export PDF')).toBe(true);
    const ready = render({ state: 'ready', dossier });
    expect(buttonDisabled(ready, 'Export PDF')).toBe(false);
    expect(buttonDisabled(ready, 'Export CSV')).toBe(false);
  });
  it('changing machine/window invalidates generated dossier', () => {
    const vars = { machineId: 'm1', windowDays: 30 };
    expect(dossierMatchesSelection(vars, 'm1', 30)).toBe(true);
    expect(dossierMatchesSelection(vars, 'm2', 30)).toBe(false);
    expect(dossierMatchesSelection(vars, 'm1', 90)).toBe(false);
    expect(dossierMatchesSelection(undefined, 'm1', 30)).toBe(false);
    expect(dossierSrc).toContain('generate.reset()');
    expect(dossierSrc).toContain('selectionMatches ? (generate.data ?? null) : null');
  });
  it('machines error shows retry and blocks generate', () => {
    const html = render({ machines: [], machineId: '', machinesError: true });
    expect(html).toContain('Machine list could not be loaded');
    expect(html).toContain('Retry machines');
    expect(dossierSrc).toContain('onRetryMachines={() => void machines.refetch()}');
  });
  it('Reports tab hidden for Admin-only (backend QE/QM only)', () => {
    expect(reportsSrc).toContain(
      "hasRole(\n    user, 'QUALITY_ENGINEER', 'QUALITY_MANAGER')");
    expect(reportsSrc).toContain('aiEnabled && canDossier');
    expect(reportsSrc).not.toContain('ADMINISTRATOR\',\n    \'QUALITY');
  });
});

describe('5. health gating considers healthy; question preserved', () => {
  it('enabled but Ollama unavailable is not healthy', () => {
    const h = normalizeHealth({ enabled: true, ollama: 'unavailable' });
    expect(h.enabled).toBe(true);
    expect(h.healthy).toBe(false);
    expect(aiApiSrc).toContain(
      'aiEnabled: !!q.data?.enabled && !!q.data?.healthy');
    expect(aiApiSrc).toContain('flagEnabled: !!q.data?.enabled');
  });
  it('triggers/nav/cmdk/radar/dossier all gate on aiEnabled', () => {
    expect(appSrc).toContain('aiEnabled={aiEnabled}'); // cmdk
    expect(drawerSrc).toContain('if (!aiEnabled) return null'); // trigger
    expect(reportsSrc).toContain('aiEnabled && canDossier'); // dossier tab
  });
  it('admin console + SOP vault stay accessible on flag only', () => {
    expect(settingsSrc).toContain(
      "hasRole(user, 'QUALITY_MANAGER', 'ADMINISTRATOR')");
    expect(settingsSrc).not.toContain('aiEnabled');
    expect(sopSrc).toContain('flagEnabled');
  });
  it('drawer stays mounted across health flip; typed question kept', () => {
    expect(appSrc).not.toMatch(/\{aiEnabled && \(\s*<CopilotDrawer/);
    expect(appSrc).toContain('Drawer stays mounted');
    expect(drawerSrc).toContain('effectiveState');
    expect(drawerSrc).toContain('!health.enabled || !health.healthy');
    const html = wrap(createElement(CopilotDrawerView, {
      state: 'disabled', unavailable: true, scopeLabel: 'Grounded',
      model: null, question: '', answer: '', citations: [],
      latencyMs: null, errorNote: null,
      input: 'my typed question about MLD-03', inserted: false,
      copied: false, feedback: null, onClose: noop, onInput: noop,
      onAsk: noop, onStop: noop, onRetry: noop, onInsert: noop,
      onCopy: noop, onFeedback: noop,
    }));
    expect(html).toContain('my typed question about MLD-03');
    expect(html).toContain('Copilot paused / offline');
    expect(buttonDisabled(html, '↑')).toBe(true);
  });
});

describe('6. NcrDraftCard error mapping', () => {
  it('non-503 failures are error, only 429/timeout rate_limited', () => {
    expect(stateForError(new ApiError(503, 'AI_DISABLED', 'off')))
      .toBe('disabled');
    expect(stateForError(new ApiError(429, 'RATE', 'slow')))
      .toBe('rate_limited');
    for (const status of [401, 403, 404, 500, 502]) {
      expect(stateForError(new ApiError(status, 'X', 'boom')))
        .toBe('error');
    }
    expect(stateForError(new Error('network down'))).toBe('error');
    expect(ncrCardSrc).not.toContain(
      "s === 'disabled' ? 'disabled' : 'rate_limited'");
    expect(ncrCardSrc).toContain(": 'error');");
  });
  it('error state renders as failure, not rate limiting', () => {
    const html = wrap(createElement(NcrDraftCardView, {
      ncrNumber: 'NCR-1', state: 'error', whys: [], citations: [],
      similarCount: null, errorNote: 'Draft request failed (403).',
      copied: false, onGenerate: noop, onCopyToForm: noop,
      onDiscard: noop,
    }));
    expect(html).toContain('data-state="error"');
    expect(html).toContain('Draft request failed (403).');
    expect(html.toLowerCase()).not.toContain('rate limited');
    expect(html).toContain('Retry');
  });
});
