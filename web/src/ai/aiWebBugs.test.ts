import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api';
import {
  AI_CHAT_IDLE_TIMEOUT_MS, AI_CHAT_TOTAL_TIMEOUT_MS,
  applyStreamEvent, buildChatBody, classifyChatResult, createSseParser,
  internalRoute, normalizeSimilarDefects, normalizeSopDoc,
  pickSopSelection, retryAfterSeconds, sendAiFeedback, stateForError,
  streamAiChat, type AiChatResult, type SseEvent,
} from './aiApi';
import { CopilotDrawerView, STARTER_CHIPS } from './CopilotDrawer';
import { RepeatDefectRadarView } from './RepeatDefectRadar';
import { SopVaultView, type SopVaultViewProps } from '../pages/SopVault';
import drawerSrc from './CopilotDrawer.tsx?raw';
import sopSrc from '../pages/SopVault.tsx?raw';
import nginxConf from '../../nginx.conf?raw';

/* Regression tests for the confirmed WEB AI bug batch. */

const empty: AiChatResult = {
  text: '', citations: [], refused: false,
  interactionId: null, model: null, latencyMs: null,
};
const noop = () => {};
const wrap = (el: React.ReactElement) =>
  renderToString(createElement(MemoryRouter, null, el));

function parseChunks(chunks: string[]): SseEvent[] {
  const events: SseEvent[] = [];
  const parser = createSseParser((e) => events.push(e));
  for (const c of chunks) parser.push(c);
  parser.end();
  return events;
}
const fold = (events: SseEvent[]) =>
  events.reduce(applyStreamEvent, empty);

afterEach(() => { vi.unstubAllGlobals(); });

describe('1. CRLF SSE parser', () => {
  const stream = 'event: token\r\ndata: {"delta":"draft "}\r\n\r\n'
    + 'event: replace_refusal\r\ndata: {"answer":"Refused."}\r\n\r\n'
    + 'event: done\r\ndata: {"answer":"resurrected","citations":[]}\r\n\r\n';
  it('CRLF: replace_refusal parses and latches against later done', () => {
    const events = parseChunks([stream]);
    expect(events.map((e) => e.event))
      .toEqual(['token', 'replace_refusal', 'done']);
    const acc = fold(events);
    expect(acc.text).toBe('Refused.');
    expect(acc.refused).toBe(true);
    expect(classifyChatResult(acc)).toBe('refusal');
  });
  it('split CRLF at every byte boundary yields identical events', () => {
    const whole = parseChunks([stream]);
    for (let i = 1; i < stream.length; i += 1) {
      expect(parseChunks([stream.slice(0, i), stream.slice(i)]))
        .toEqual(whole);
    }
  });
  it('CR-only endings, BOM, padded event value, error event', () => {
    const events = parseChunks([
      '\uFEFFevent:  error \rdata: {"status":502,"message":"boom"}\r\r',
    ]);
    expect(events).toEqual([
      { event: 'error', data: '{"status":502,"message":"boom"}' },
    ]);
  });
  it('whitespace-only tokens are preserved', () => {
    const acc = fold(parseChunks([
      'event: token\ndata: {"delta":"Hello"}\n\n',
      'event: token\ndata: {"delta":" "}\n\n',
      'event: token\ndata: {"delta":"world"}\n\n',
    ]));
    expect(acc.text).toBe('Hello world');
  });
  it('empty JSON fallback rejects instead of grounded-empty', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', {
      status: 200, headers: { 'content-type': 'application/json' },
    })));
    await expect(streamAiChat({ query: 'q' }))
      .rejects.toMatchObject({ code: 'AI_EMPTY_STREAM' });
  });
  it('CRLF stream over fetch: refusal wins end to end', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, {
      status: 200, headers: { 'content-type': 'text/event-stream' },
    })));
    const result = await streamAiChat({ query: 'q' });
    expect(result.text).toBe('Refused.');
    expect(result.refused).toBe(true);
  });
});

describe('2. chat context reaches the backend body', () => {
  const uuid = '123e4567-e89b-12d3-a456-426614174000';
  it('maps context fields top-level with validation', () => {
    expect(buildChatBody({
      query: 'q', language: 'hi',
      context: {
        inspection_id: uuid, machine_code: 'MLD-03',
        part_number: 'PN-1', revision: 'R2', checkpoint_code: 'CP-01',
      },
    })).toEqual({
      message: 'q', language: 'hi', inspection_id: uuid,
      machine_code: 'MLD-03', part_number: 'PN-1',
      revision_code: 'R2', checkpoint_code: 'CP-01',
    });
  });
  it('drops invalid shapes instead of 422-ing the question', () => {
    expect(buildChatBody({
      query: 'q',
      context: {
        inspection_id: 'not-a-uuid', machine_code: 'bad\ncode',
        part_number: '"; DROP', revision_code: '',
      },
    })).toEqual({ message: 'q' });
  });
  it('drawer chips carry language and ask() forwards it', () => {
    expect(STARTER_CHIPS.find((c) => c.label.includes('हिंदी'))?.language)
      .toBe('hi');
    expect(STARTER_CHIPS.find((c) => c.label.includes('मराठी'))?.language)
      .toBe('mr');
    expect(drawerSrc).toContain('language: askLanguage');
    expect(drawerSrc).toContain('onAsk(c.query, c.language)');
  });
});

describe('3. feedback is never faked', () => {
  it('sendAiFeedback without interactionId rejects (no silent success)', async () => {
    await expect(sendAiFeedback(null, 'up'))
      .rejects.toMatchObject({ code: 'AI_FEEDBACK_NO_INTERACTION' });
  });
  it('drawer awaits POST, latches repeats, error+retry wired', () => {
    expect(drawerSrc).toContain('await sendAiFeedback(');
    expect(drawerSrc).toContain('feedbackBusyRef.current || feedbackSentRef.current');
    expect(drawerSrc).toContain("setFeedbackError('Feedback could not be sent. Retry?')");
    expect(drawerSrc).not.toContain('setFeedbackSent(true);\n              void sendAiFeedback');
  });
  it('pending/sent disables thumbs; error shows retry', () => {
    const base = {
      state: 'grounded' as const, scopeLabel: 's', model: null,
      question: 'q', answer: 'a', citations: [], latencyMs: 1,
      errorNote: null, input: '', inserted: false, copied: false,
      feedback: 'up' as const,
      onClose: noop, onInput: noop, onAsk: noop, onStop: noop,
      onRetry: noop, onInsert: noop, onCopy: noop, onFeedback: noop,
    };
    const pending = wrap(createElement(CopilotDrawerView,
      { ...base, feedbackPending: true }));
    expect(pending).toContain('Sending feedback');
    expect(pending).toMatch(/disabled[^>]*aria-label="Helpful"|aria-label="Helpful"[^>]*disabled/);
    const failed = wrap(createElement(CopilotDrawerView,
      { ...base, feedbackError: 'Feedback could not be sent. Retry?',
        onFeedbackRetry: noop }));
    expect(failed).toContain('Retry feedback');
    expect(failed).not.toContain('feedback logged');
  });
});

describe('4. stop / close-reopen', () => {
  it('generation guard + pending clear + stopped state in drawer', () => {
    expect(drawerSrc).toContain('generationRef.current += 1');
    expect(drawerSrc).toContain("pendingAnswerRef.current = '';");
    expect(drawerSrc).toContain("setState('stopped')");
    expect(drawerSrc).not.toContain('classifyChatResult({\n                text: partial');
  });
  it('stopped view: unverified, no Insert, no thumbs', () => {
    const html = wrap(createElement(CopilotDrawerView, {
      state: 'stopped', scopeLabel: 's', model: null, question: 'q',
      answer: 'partial draft', citations: [], latencyMs: null,
      errorNote: null, input: '', inserted: false, copied: false,
      feedback: null, onClose: noop, onInput: noop, onAsk: noop,
      onStop: noop, onRetry: noop, onInsert: noop, onCopy: noop,
      onFeedback: noop,
    }));
    expect(html).toContain('partial answer unverified');
    expect(html).toContain('partial draft');
    expect(html).not.toContain('Insert as Draft Note');
    expect(html).not.toContain('aria-label="Helpful"');
  });
});

describe('5. timeouts + nginx', () => {
  it('idle >= 120s generation budget, total sane', () => {
    expect(AI_CHAT_IDLE_TIMEOUT_MS).toBeGreaterThanOrEqual(120_000);
    expect(AI_CHAT_TOTAL_TIMEOUT_MS).toBeGreaterThan(AI_CHAT_IDLE_TIMEOUT_MS);
    expect(AI_CHAT_TOTAL_TIMEOUT_MS).toBeLessThanOrEqual(300_000);
  });
  it('nginx /api/: long read timeout, buffering off, body >= 16m', () => {
    expect(nginxConf).toContain('proxy_read_timeout 180s;');
    expect(nginxConf).toContain('proxy_buffering off;');
    expect(nginxConf).toContain('client_max_body_size 16m;');
  });
});

describe('6. internalRoute guard', () => {
  it('rejects dot-segment and encoded traversal to /tv', () => {
    expect(internalRoute('/inspections/../tv')).toBeNull();
    expect(internalRoute('/inspections/%2e%2e/tv')).toBeNull();
    expect(internalRoute('/inspections/%2E%2E%2Ftv')).toBeNull();
    expect(internalRoute('/ncr/../../tv')).toBeNull();
    expect(internalRoute('/inspections/./abc')).toBeNull();
    expect(internalRoute('/tv')).toBeNull();
  });
  it('legacy ids map to deep-link query params', () => {
    expect(internalRoute('/ncr/abc-123')).toBe('/ncr?id=abc-123');
    expect(internalRoute('/suppliers/scars/s1'))
      .toBe('/suppliers/reports?scar=s1');
    expect(internalRoute('/suppliers/grn/g1')).toBe('/suppliers?grn=g1');
    expect(internalRoute('/inspections/abc')).toBe('/inspections/abc');
  });
});

describe('7+9. SOP Vault selection, gating, status normaliser', () => {
  const docs = [
    normalizeSopDoc({ version_id: 'v3', doc_code: 'SOP-1', title: 'T',
      revision: 'R3', status: 'PENDING_APPROVAL' }),
    normalizeSopDoc({ version_id: 'v2', doc_code: 'SOP-1', title: 'T',
      revision: 'R2', status: 'APPROVED', is_current: true }),
    normalizeSopDoc({ version_id: 'v1', doc_code: 'SOP-1', title: 'T',
      revision: 'R1', status: 'ARCHIVED' }),
  ];
  it('PENDING_APPROVAL / NOT_APPROVED never become APPROVED', () => {
    expect(docs[0].status).toBe('PENDING');
    expect(docs[0].isCurrent).toBe(false);
    expect(normalizeSopDoc({ status: 'NOT_APPROVED' }).status)
      .toBe('REJECTED');
    expect(normalizeSopDoc({ status: 'APPROVED_PENDING' }).status)
      .not.toBe('APPROVED');
  });
  it('auto-select: approved/current first, never pending', () => {
    expect(pickSopSelection(docs, 'SOP-1', null)?.id).toBe('v2');
    expect(pickSopSelection(docs, null, null)?.id).toBe('v2');
    expect(pickSopSelection([docs[0]], 'SOP-1', null)).toBeNull();
    // Manual click on the pending rev still wins.
    expect(pickSopSelection(docs, 'SOP-1', 'v3')?.id).toBe('v3');
  });
  it('confirm before Approve & Swap; disabled banner gates actions', () => {
    expect(sopSrc).toContain('window.confirm(');
    expect(sopSrc).toContain('Approve & Swap Rev:');
    const html = wrap(createElement(SopVaultView, {
      state: 'ready',
      data: { docs, kpis: { approvedCurrent: 1, pendingQmSign: 1,
        archivedRevs: 1, ragChunks: 0 } },
      selected: docs[0], highlightId: null, canUpload: true,
      userId: 'qm-1', roles: ['QUALITY_MANAGER'], aiPaused: true,
      file: { name: 'a.pdf', size: 100 }, fileError: null,
      meta: { title: 'T', docCode: 'SOP-1', revision: 'R3', scope: '' },
      uploading: false, approving: false, downloading: false,
      dragging: false, onSelect: noop, onFile: noop, onMeta: noop,
      onUpload: noop, onApprove: noop, onDownload: noop, onRetry: noop,
      onDragging: noop,
    } satisfies SopVaultViewProps));
    expect(html).toContain('uploads &amp; approvals unavailable');
    expect(html).not.toContain('approvals still work');
    expect(html).toMatch(/disabled[^>]*>Approve/);
    expect(html).toMatch(/disabled[^>]*>Upload for QM sign/);
  });
});

describe('8. stateForError + retry_after', () => {
  it('401/403/5xx/network are error, not rate_limited', () => {
    expect(stateForError(new ApiError(401, 'X', 'no'))).toBe('error');
    expect(stateForError(new ApiError(403, 'X', 'no'))).toBe('error');
    expect(stateForError(new ApiError(500, 'X', 'boom'))).toBe('error');
    expect(stateForError(new TypeError('fetch failed'))).toBe('error');
    expect(stateForError(new ApiError(503, 'X', 'off'))).toBe('disabled');
    expect(stateForError(new ApiError(429, 'X', 'slow')))
      .toBe('rate_limited');
  });
  it('parses retry_after_seconds from error details', () => {
    const err = new ApiError(429, 'RATE_LIMITED', 'slow',
      { retry_after_seconds: 42 });
    expect(retryAfterSeconds(err)).toBe(42);
    expect(retryAfterSeconds(new ApiError(429, 'X', 's',
      { retryAfterSec: 7 }))).toBe(7);
    expect(retryAfterSeconds(new Error('x'))).toBeNull();
  });
});

describe('10. radar match semantics + threshold', () => {
  it('match_pct 1 is 1% (filtered), score 0.87 is 87%', () => {
    const results = normalizeSimilarDefects({ hints: [
      { ncr_id: 'a', ncr_number: 'A', match_pct: 1 },
      { ncr_id: 'b', ncr_number: 'B', score: 0.87 },
      { ncr_id: 'c', ncr_number: 'C', score: 0 },
      { ncr_id: 'd', ncr_number: 'D', score: -0.4 },
      { ncr_id: 'e', ncr_number: 'E', match_pct: 55 },
    ] });
    expect(results.map((r) => [r.ncrNumber, r.matchPct]))
      .toEqual([['B', 87], ['E', 55]]);
  });
  it('empty view labels no strong match', () => {
    const html = wrap(createElement(RepeatDefectRadarView, {
      state: 'empty', chars: 30, results: [], copiedId: null,
      onCopyLessons: noop,
    }));
    expect(html).toContain('no strong match');
  });
});
