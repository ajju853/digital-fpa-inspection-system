import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../api';
import {
  applyStreamEvent, classifyChatResult, createSseParser, insertDraftNoteValue,
  internalRoute, normalizeAdminStatus, normalizeCitation, normalizeHealth, stateForError,
  type AiChatResult, type CopilotState,
} from './aiApi';
import {
  CopilotDrawerView, STARTER_CHIPS, composerHeight, renderAnswerWithSrcChips,
  restoreInputAfterError,
} from './CopilotDrawer';
import { NcrDraftCardView } from './NcrDraftCard';
import { AiAdminTabView } from './AiAdminTab';
import drawerSrcRaw from './CopilotDrawer.tsx?raw';
import apiSrcRaw from './aiApi.ts?raw';
import ncrCardSrcRaw from './NcrDraftCard.tsx?raw';
import appSrcRaw from '../App.tsx?raw';
import cmdkSrcRaw from '../CommandSearch.tsx?raw';
import tvSrcRaw from '../pages/ShopFloorTv.tsx?raw';
import ncrPageSrcRaw from '../pages/NcrCapa.tsx?raw';
import settingsSrcRaw from '../pages/Settings.tsx?raw';
import aiCssRaw from './ai.css?raw';

// Windows CRLF: source assertions use \n literals.
const normalizeSrc = (src: string) => src.replace(/\r\n/g, '\n');
const drawerSrc = normalizeSrc(drawerSrcRaw);
const apiSrc = normalizeSrc(apiSrcRaw);
const ncrCardSrc = normalizeSrc(ncrCardSrcRaw);
const appSrc = normalizeSrc(appSrcRaw);
const cmdkSrc = normalizeSrc(cmdkSrcRaw);
const tvSrc = normalizeSrc(tvSrcRaw);
const ncrPageSrc = normalizeSrc(ncrPageSrcRaw);
const settingsSrc = normalizeSrc(settingsSrcRaw);
const aiCss = normalizeSrc(aiCssRaw);

const empty: AiChatResult = {
  text: '', citations: [], refused: false,
  interactionId: null, model: null, latencyMs: null,
};
const noop = () => {};
function renderDrawer(state: CopilotState, extra: Record<string, unknown> = {}) {
  return renderToString(createElement(MemoryRouter, null,
    createElement(CopilotDrawerView, {
      state, scopeLabel: 'Grounded: MLD-03 · Rev A · 14 current docs',
      model: 'gemma3:12b', question: 'Why sink marks?',
      answer: 'Check cushion setting [SRC-1].',
      citations: [{
        id: 'SRC-1', title: 'NCR-2026-0012 · Rib Boss Sink',
        subtitle: 'Closed · Verified 8D', badge: 'VERIFIED', route: '/ncr?id=1',
      }, {
        id: 'SRC-2', title: 'External leak attempt', badge: 'REF',
        route: 'https://evil.example/x',
      }],
      latencyMs: 1400, errorNote: null, input: 'Why sink marks?',
      inserted: false, copied: false, feedback: null,
      onClose: noop, onInput: noop, onAsk: noop, onStop: noop,
      onRetry: noop, onInsert: noop, onCopy: noop, onFeedback: noop,
      ...extra,
    })));
}

describe('AI SSE client (typed + AbortController)', () => {
  it('parses frames split across chunks, CRLF and comments', () => {
    const events: { event: string; data: string }[] = [];
    const parser = createSseParser((e) => events.push(e));
    parser.push(': ping\r\nevent: token\r\ndata: {"delta":"Hel');
    parser.push('lo "}\r\n\r\ndata: {"delta":"world [SRC-1]"}\n\n');
    parser.push('event: done\ndata: {"citations":[{"id":"SRC-1","title":"NCR-1","route":"/ncr"}],'
      + '"interaction_id":"i1","model":"gemma3:12b","latency_ms":1400}\n\n');
    parser.end();
    expect(events).toHaveLength(3);
    let acc = empty;
    for (const e of events) acc = applyStreamEvent(acc, e);
    expect(acc.text).toBe('Hello world [SRC-1]');
    expect(acc.citations[0].route).toBe('/ncr');
    expect(acc.interactionId).toBe('i1');
    expect(classifyChatResult(acc)).toBe('grounded');
  });
  it('refusal event and INSUFFICIENT_EVIDENCE classify as refusal', () => {
    const acc = applyStreamEvent(empty,
      { event: 'refusal', data: '{"refused":true,"answer":"INSUFFICIENT_EVIDENCE"}' });
    expect(classifyChatResult(acc)).toBe('refusal');
  });
  it('streamAiChat wires caller AbortSignal + separate timeout', () => {
    expect(apiSrc).toContain('signal?.addEventListener(\'abort\'');
    expect(apiSrc).toContain("new ApiError(408, 'TIMEOUT'");
    expect(apiSrc).toContain("`${BASE}/ai/chat`");
    for (const path of ['/ai/health', '/ai/draft/ncr-5why', '/ai/draft/shift-brief',
      '/ai/draft/scar-triage', '/ai/feedback', '/ai/admin/status', '/ai/admin/reindex']) {
      expect(apiSrc).toContain(path);
    }
  });
  it('503 => disabled, 429/timeout => rate_limited', () => {
    expect(stateForError(new ApiError(503, 'AI_DISABLED', 'off'))).toBe('disabled');
    expect(stateForError(new ApiError(429, 'RATE', 'slow'))).toBe('rate_limited');
    expect(stateForError(new ApiError(408, 'TIMEOUT', 't'))).toBe('rate_limited');
  });
});

describe('evidence routes: internal only', () => {
  it('allowlist passes, external/tv/protocol-relative blocked', () => {
    expect(internalRoute('/ncr?id=1')).toBe('/ncr?id=1');
    expect(internalRoute('/templates')).toBe('/templates');
    expect(internalRoute('/inspections/abc')).toBe('/inspections/abc');
    expect(internalRoute('https://evil.example/x')).toBeNull();
    expect(internalRoute('//evil.example/x')).toBeNull();
    expect(internalRoute('/tv')).toBeNull();
    expect(internalRoute('/admin/secret')).toBeNull();
    expect(internalRoute(null)).toBeNull();
  });
  it('legacy extractor routes map to registered App.tsx routes', () => {
    // Stored in the index pre-fix; none of these match an App.tsx
    // <Route> (/ncr, /suppliers/reports, /suppliers are registered).
    expect(internalRoute('/ncr/abc-123')).toBe('/ncr?id=abc-123');
    expect(internalRoute('/suppliers/scars/abc-123'))
      .toBe('/suppliers/reports?scar=abc-123');
    expect(internalRoute('/suppliers/grn')).toBe('/suppliers');
    // Registered routes pass through untouched.
    expect(internalRoute('/ncr')).toBe('/ncr');
    expect(internalRoute('/suppliers/reports')).toBe('/suppliers/reports');
    expect(internalRoute('/suppliers')).toBe('/suppliers');
  });
  it('grounded drawer links internal evidence, never external', () => {
    const html = renderDrawer('grounded');
    expect(html).toContain('href="/ncr?id=1"');
    expect(html).not.toContain('evil.example');
    expect(html).toContain('SRC-1');
    expect(html).toContain('DRAFT ONLY');
    expect(html).toContain('Grounded: MLD-03 · Rev A · 14 current docs');
    expect(html).toContain('verify against approved SOP before action');
    expect(html).toContain('Insert as Draft Note');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('role="dialog"');
  });
});

describe('6 copilot states (blueprint p.8)', () => {
  it('idle: starter chips EN/HI/MR', () => {
    const html = renderDrawer('idle', { question: '', answer: '', input: '' });
    expect(html).toContain('Ask Digital FPA Copilot');
    expect(html).toContain('हिंदी में बताओ');
    expect(html).toContain('मराठीत सांगा');
    expect(STARTER_CHIPS.length).toBeGreaterThanOrEqual(5);
  });
  it('streaming: searching + Stop button', () => {
    const html = renderDrawer('streaming');
    expect(html).toContain('Searching current approved docs');
    expect(html).toContain('Stop');
  });
  it('refusal: No Data, escalate path, no insert', () => {
    const html = renderDrawer('refusal', { answer: '' });
    expect(html).toContain('No Data in approved docs');
    expect(html).toContain('Open Templates');
    expect(html).not.toContain('Insert as Draft Note');
  });
  it('disabled 503: calm offline, inspections normal', () => {
    const html = renderDrawer('disabled', { answer: '' });
    expect(html).toContain('Copilot paused / offline');
    expect(html).toContain('stay fully operational');
  });
  it('429/timeout: question preserved + retry', () => {
    const html = renderDrawer('rate_limited', { answer: '' });
    expect(html).toContain('Request timed out');
    expect(html).toContain('Retry prompt');
    expect(html).toContain('Why sink marks?');
  });
});

describe('insert as draft note — never auto-submit', () => {
  it('appends below human text, never replaces', () => {
    expect(insertDraftNoteValue('', 'draft')).toBe('draft');
    expect(insertDraftNoteValue('my note', 'draft')).toBe('my note\n\ndraft');
    expect(insertDraftNoteValue('my note', '  ')).toBe('my note');
  });
  it('insert path sets value only: no submit/save call anywhere', () => {
    expect(apiSrc).toContain('insertDraftIntoPage');
    expect(apiSrc).not.toMatch(/\.submit\(|requestSubmit/);
    expect(drawerSrc).toContain('never submits/saves');
    expect(ncrCardSrc).not.toContain('putFiveWhys');
    expect(ncrPageSrc).toContain('never auto-saves');
  });
});

describe('keyboard: Esc, focus trap, focus return', () => {
  it('drawer traps Tab, Esc closes, returns focus', () => {
    expect(drawerSrc).toContain("e.key === 'Escape'");
    expect(drawerSrc).toContain("e.key !== 'Tab'");
    expect(drawerSrc).toContain('returnFocusRef.current?.focus');
    expect(drawerSrc).toContain('aria-live="polite"');
    expect(aiCss).toContain('width:420px');
    expect(aiCss).toContain('#121412');
    expect(aiCss).toContain('#DCFF00');
    expect(aiCss).toContain('prefers-reduced-motion');
    expect(aiCss).toContain('[data-theme="daylight"] .ai-drawer');
    // Lime always carries black text, never white.
    expect(aiCss).not.toMatch(/background:#DCFF00[^}]*color:#fff/i);
  });
});

describe('hidden when AI_ENABLED off + TV zero AI', () => {
  it('health normalisation: disabled flag wins', () => {
    expect(normalizeHealth({ enabled: false, healthy: true }).enabled).toBe(false);
    expect(normalizeHealth({ ai_enabled: 0 }).healthy).toBe(false);
    expect(normalizeHealth({ enabled: true, model: 'gemma3:4b' }).model).toBe('gemma3:4b');
  });
  it('triggers gated on health in shell, cmdk and NCR card', () => {
    expect(appSrc).toContain('{aiEnabled && (');
    expect(appSrc).toContain('aiEnabled={aiEnabled}');
    expect(cmdkSrc).toContain('aiEnabled && onAskAi');
    expect(cmdkSrc).toContain('Ask AI about');
    expect(ncrCardSrc).toContain('if (loading || !aiEnabled) return null');
    expect(drawerSrc).toContain('if (!aiEnabled) return null');
  });
  it('/tv untouched: no AI import, route outside Shell', () => {
    expect(tvSrc).not.toMatch(/from '\.\.\/ai|aiApi|Copilot/);
    expect(appSrc).toContain('<Route path="/tv" element={<ShopFloorTv />} />');
    expect(appSrc).toContain('mounted in Shell only');
  });
});

describe('NCR draft card + admin tab (blueprint p.5)', () => {
  it('draft W1-W5 with copy-to-form + discard, not saved', () => {
    const html = renderToString(createElement(MemoryRouter, null,
      createElement(NcrDraftCardView, {
        ncrNumber: 'NCR-2026-0018', state: 'ready',
        whys: ['Sink mark [SRC-1]', 'Low packing pressure',
          '[Verify on machine — no PLC log in RAG] heater drift', 'Warm-up purge skipped [SRC-1]',
          'Proposed check: SOP startup checklist [SRC-2]'],
        citations: [{ id: 'SRC-1', title: 'NCR-2026-0012', route: '/ncr' }],
        similarCount: 2, errorNote: null, copied: false,
        onGenerate: noop, onCopyToForm: noop, onDiscard: noop,
      })));
    expect(html).toContain('Not saved');
    expect(html).toContain('Copy to Editable 5-Why Form');
    expect(html).toContain('Discard');
    expect(html).toContain('Verify on machine');
    expect(html).toContain('2 similar NCRs');
    expect(html).not.toContain('Save 5-Why');
  });
  it('admin: No Data KPI, TV LOCKED OFF, audit EXCLUDED, resync/probe', () => {
    const status = normalizeAdminStatus({
      enabled: true, healthy: true, model: 'gemma3:12b',
      indexed_docs: 284, pending: 0, failed: 0, queries: 0, refusal_rate: 0,
    });
    expect(status.refusalRate).toBeNull(); // honest No Data
    const html = renderToString(createElement(AiAdminTabView, {
      status, busy: false, onResync: noop, onProbe: noop,
    }));
    expect(html).toContain('No Data');
    expect(html).toContain('LOCKED OFF');
    expect(html).toContain('EXCLUDED');
    expect(html).toContain('Re-sync Outbox');
    expect(html).toContain('Run Health Probe');
    expect(html).toContain('HEALTHY');
    expect(html).toContain('AI_ENABLED');
  });
  it('settings tab is QM/Admin only at ?tab=ai', () => {
    expect(settingsSrc).toContain("hasRole(user, 'QUALITY_MANAGER', 'ADMINISTRATOR')");
    expect(settingsSrc).toContain("searchParams.get('tab') === 'ai'");
  });
});

describe('best-practice hardening (research pass)', () => {
  it('SSE parser handles CR-only line endings', () => {
    const events: { event: string; data: string }[] = [];
    const parser = createSseParser((e) => events.push(e));
    parser.push('data: {"delta":"a"}\r\rdata: {"delta":"b"}\r\r');
    parser.end();
    expect(events).toHaveLength(2);
  });
  it('markdown bullets render as clean bullets, not raw dashes', () => {
    const html = renderToString(createElement(MemoryRouter, null,
      createElement('div', null, renderAnswerWithSrcChips(
        'Check:\n- cooling time\n* holding pressure [SRC-1]',
        [{ id: 'SRC-1', title: 'SOP', route: '/sop-vault' }]))));
    expect(html).toContain('• cooling time');
    expect(html).toContain('• holding pressure');
    expect(html).not.toContain('- cooling');
    expect(html).toContain('SRC-1');
  });
  it('invalid SRC tags are stripped, verified ones kept', () => {
    const html = renderToString(createElement(MemoryRouter, null,
      createElement('div', null, renderAnswerWithSrcChips(
        'Real [SRC-1] fake [SRC-99] end',
        [{ id: 'SRC-1', title: 'NCR-1', route: '/ncr' }]))));
    expect(html).toContain('SRC-1');
    expect(html).not.toContain('SRC-99');
  });
  it('stream guards: idle timeout, error event, content-type, no auto-retry', () => {
    expect(apiSrc).toContain('idleTimeoutMs');
    expect(apiSrc).toContain('AI_STREAM_ERROR');
    expect(apiSrc).toContain('AI_BAD_CONTENT_TYPE');
    expect(apiSrc).toContain('AI_EMPTY_STREAM');
    expect(apiSrc).toContain('No automatic reconnect/retry');
    expect(apiSrc).toContain('reader.cancel()');
  });
  it('model output is never injected as HTML', () => {
    for (const src of [drawerSrc, apiSrc, ncrCardSrc]) {
      expect(src).not.toContain('dangerouslySetInnerHTML');
      expect(src).not.toContain('innerHTML');
    }
  });
  it('token rendering is rAF-batched with final flush', () => {
    expect(drawerSrc).toContain('requestAnimationFrame');
    expect(drawerSrc).toContain('pendingAnswerRef');
    expect(drawerSrc).toContain('never leave last tokens unshown');
  });
});

describe('backend contract alignment (router.py field names)', () => {
  it('health: ollama:"unavailable" is not healthy', () => {
    const h = normalizeHealth({ enabled: true, ollama: 'unavailable', chat_model: 'gemma3:12b' });
    expect(h.enabled).toBe(true); expect(h.healthy).toBe(false);
    expect(normalizeHealth({ enabled: true, ollama: 'healthy' }).healthy).toBe(true);
  });
  it('admin: indexed_documents_current + outbox/refusal fields map', () => {
    const s = normalizeAdminStatus({ enabled: true, ollama: 'healthy',
      indexed_documents_current: 42, outbox_pending: 3, outbox_failed: 1,
      interactions: 10, refusal_rate: 0.2 });
    expect(s.indexedDocs).toBe(42); expect(s.pending).toBe(3);
    expect(s.failed).toBe(1); expect(s.queries).toBe(10);
    expect(s.refusalRate).toBeCloseTo(0.2);
  });
  it('citation: internal_route + rev_code map', () => {
    const c = normalizeCitation({ tag: 'SRC-1', title: 'SOP', rev_code: 'R2',
      section_ref: '4.1', internal_route: '/ncr', source_type: 'NCR' }, 0);
    expect(c.route).toBe('/ncr'); expect(c.revision).toBe('R2');
    expect(c.subtitle).toBe('4.1');
  });
  it('chat/feedback/shift bodies use backend field names', () => {
    expect(apiSrc).toContain('message: ncrId');
    expect(apiSrc).toContain('feedback: rating.toUpperCase()');
    expect(apiSrc).toContain('shift_label: payload.shift');
    expect(apiSrc).toContain("r.evidence_status === 'INSUFFICIENT_EVIDENCE'");
    expect(apiSrc).toContain('r.missing_items');
  });
});

describe('textarea: clear on send, preserve on error', () => {
  it('restoreInputAfterError returns sent question when input is empty', () => {
    expect(restoreInputAfterError('', 'Why sink marks?')).toBe('Why sink marks?');
    expect(restoreInputAfterError('   ', 'Why sink marks?')).toBe('Why sink marks?');
  });
  it('restoreInputAfterError never clobbers a newly typed question', () => {
    expect(restoreInputAfterError('Next question', 'Why sink marks?'))
      .toBe('Next question');
  });
  it('ask() clears input on send and restores it on error paths', () => {
    expect(drawerSrc).toContain("setQuestion(query); setInput('');");
    expect(drawerSrc).not.toContain('setInput(query)');
    // Disabled pre-check, stream failure, stop-with-no-answer and
    // refusal "Edit question" all restore via the same helper.
    expect(drawerSrc.match(/restoreInputAfterError\(prev, (query|question)\)/g))
      .toHaveLength(4);
    expect(drawerSrc).toContain(
      'setInput((prev) => restoreInputAfterError(prev, query));');
  });
  it('sent question shows as bubble with empty textarea; error keeps text', () => {
    const sent = renderDrawer('grounded', { input: '' });
    expect(sent).toContain('ai-user-msg');
    expect(sent).toContain('Why sink marks?');
    expect(sent).toMatch(/<textarea[^>]*><\/textarea>/);
    const failed = renderDrawer('rate_limited', { answer: '' });
    expect(failed).toMatch(/<textarea[^>]*>Why sink marks\?<\/textarea>/);
  });
});

describe('web AI UI audit fixes', () => {
  it('composer auto-grows 48-120px, shrinks on clear, no manual resize', () => {
    expect(composerHeight(20)).toBe(48);
    expect(composerHeight(84)).toBe(84);
    expect(composerHeight(400)).toBe(120);
    expect(drawerSrc).toContain('composerHeight(el.scrollHeight)');
    expect(drawerSrc).toContain("el.style.height = 'auto'");
    expect(aiCss).toMatch(/\.ai-ask textarea\{[^}]*resize:none/);
    expect(aiCss).toMatch(/\.ai-ask textarea\{[^}]*min-width:0/);
  });
  it('Enter never submits mid-IME-composition (HI/MR)', () => {
    expect(drawerSrc).toContain('!e.nativeEvent.isComposing');
  });
  it('control links are not underlined by the global `a` rule', () => {
    expect(aiCss).toMatch(/\.ai-src-chip\{[^}]*text-decoration:none/);
    expect(aiCss).toMatch(/\.ai-btn\{text-decoration:none/);
  });
  it('long evidence/NCR/admin text cannot overflow its flex row', () => {
    expect(aiCss).toContain('.ai-evidence-card>span:first-child{min-width:0}');
    expect(aiCss).toContain('.ai-ncr-whys li>span{min-width:0;overflow-wrap:anywhere}');
    expect(aiCss).toContain('.ai-corpus-row>span:first-child{min-width:0;overflow-wrap:anywhere}');
    expect(aiCss).toMatch(/\.ai-body\{[^}]*overflow-x:hidden/);
  });
  it('focus trap keys on open only; return focus never steals insert/nav focus', () => {
    // Inline onClose from Shell must not re-run the trap effect.
    expect(drawerSrc).toContain('onCloseRef.current()');
    expect(drawerSrc).toContain('}, [open]);');
    expect(drawerSrc).not.toContain('}, [open, onClose]);');
    expect(drawerSrc).toContain('wrap?.contains(active)');
    // Ctrl+K open: cmdk input unmounts, fall back to its trigger.
    expect(drawerSrc).toContain("querySelector<HTMLElement>('.cmdk-trigger')");
    expect(drawerSrc).toContain('aria-describedby="ai-copilot-ribbon"');
  });
  it('cmdk Esc closes one layer; ArrowDown on empty list stays at 0', () => {
    expect(cmdkSrc.match(/e\.stopPropagation\(\); close\(\)/g)).toHaveLength(2);
    expect(cmdkSrc).toContain('items.length ? Math.min(a + 1, items.length - 1) : 0');
  });
  it('NCR card rescues focus after Generate/Discard unmounts the button', () => {
    expect(ncrCardSrc).toContain('document.activeElement === document.body');
    expect(ncrCardSrc).toContain("querySelector<HTMLElement>('button')?.focus()");
  });
  it('settings tabs: roving tabindex, panel wiring, focus follows selection', () => {
    expect(settingsSrc).toContain("tabIndex={tab === 'ai' ? 0 : -1}");
    expect(settingsSrc).toContain('aria-controls="settings-panel"');
    expect(settingsSrc).toContain("role={canAiAdmin ? 'tabpanel' : undefined}");
    expect(settingsSrc).toContain('settings-tab-${next}');
  });
  it('admin: unreadable status is UNKNOWN, never a false AI_ENABLED OFF', () => {
    const status = normalizeAdminStatus({ enabled: false });
    const html = renderToString(createElement(AiAdminTabView, {
      status, busy: false, unavailable: true, onResync: noop, onProbe: noop,
    }));
    expect(html).toContain('UNKNOWN');
    expect(html).toContain('UNREACHABLE');
    expect(html).not.toContain('AI_ENABLED is off');
  });
});
