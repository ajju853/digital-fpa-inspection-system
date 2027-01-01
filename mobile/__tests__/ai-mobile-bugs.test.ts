/**
 * Regression tests for the confirmed mobile AI bugs:
 *  1 truncated/token-only/error SSE must not render as an answer,
 *    replace_refusal honored, BOM + lone-CR separators parse;
 *  2 context codes/ids failing backend validation are dropped
 *    client-side instead of 422-ing the whole chat;
 *  3 voice feedback pending/sent/error (no false "Thanks");
 *  4 Home chips send context-free prompts, never literal "—";
 *  5 chips disabled while health loads + honest connecting label;
 *  6 clear-chat also clears the unsent input draft;
 *  7 sanitizer strips bare www. links, [SRC-01] padding normalizes;
 *  8 failed question kept as bubble only, not restored to input;
 *  9 recognizer stop() stale handlers cannot corrupt next session.
 * Pure logic + source checks (Jest runs without the RN runtime).
 */
import * as fs from 'fs';
import * as path from 'path';

jest.mock('../src/lib/api', () => {
  class ApiError extends Error {
    status: number; code: string;
    constructor(status: number, code: string, message: string) {
      super(message); this.status = status; this.code = code;
    }
  }

  const api = jest.fn();
  const apiStreamText = (path: string, opts: any = {}) => {
    const request = api(path, { method: 'POST', body: opts.body,
      timeoutMs: opts.timeoutMs, rawText: true });
    const streamed = Promise.resolve(request).then((raw: string) => {
      opts.onChunk?.(raw, raw); return raw;
    });
    if (!opts.signal) return streamed;
    return new Promise((resolve, reject) => {
      const onAbort = () => {
        const e: any = new Error('stopped');
        e.name = 'AbortError'; e.code = 'AI_ABORTED'; reject(e);
      };
      if (opts.signal.aborted) { onAbort(); return; }
      opts.signal.addEventListener('abort', onAbort, { once: true });
      streamed.then(resolve, reject);
    });
  };
  return {
    ApiError, api, apiStreamText,
    onBaseUrlChange: () => () => undefined,
  };
});

import { makeTranslator, translate } from '../src/i18n';
import {
  askCopilot, buildAiChatBody, citationSegments, classifyAiError,
  copilotChipPrompts, parseChatSse, sanitizeAnswerCitations,
  wipeAiSession,
} from '../src/ai/aiApi';
import { WebSpeechRecognizer } from '../src/voice/recognizer';
import { api } from '../src/lib/api';
const mockApi = api as unknown as jest.Mock;

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
    .replace(/\r\n/g, '\n');
const DONE = 'event: done\ndata: {"answer":"Check torque [SRC-1]",'
  + '"citations":[{"tag":"SRC-1","title":"SOP"}],"refused":false,'
  + '"interaction_id":"i1"}\n\n';
const UUID = '123e4567-e89b-12d3-a456-426614174000';

describe('bug 1: SSE requires verified done frame', () => {
  it('token-only (truncated) stream is a retryable error, not an answer', () => {
    const raw = 'event: meta\ndata: {"refused":false}\n\n'
      + 'event: token\ndata: {"token":"Unverified partial "}\n\n'
      + 'event: token\ndata: {"token":"answer"}\n\n';
    let caught: any = null;
    try { parseChatSse(raw); } catch (e) { caught = e; }
    expect(caught?.code).toBe('AI_STREAM_INCOMPLETE');
    expect(classifyAiError(caught).kind).toBe('error'); // retry copy
  });
  it('empty / meta-only / malformed-done streams throw', () => {
    expect(() => parseChatSse('')).toThrow();
    expect(() => parseChatSse('event: meta\ndata: {}\n\n')).toThrow();
    expect(() => parseChatSse('event: done\ndata: {broken\n\n')).toThrow();
  });
  it('error-event stream is a retryable error carrying its code', () => {
    const raw = 'event: token\ndata: {"token":"partial"}\n\n'
      + 'event: error\ndata: {"code":"OLLAMA_UNREACHABLE"}\n\n';
    let caught: any = null;
    try { parseChatSse(raw); } catch (e) { caught = e; }
    expect(caught?.code).toBe('OLLAMA_UNREACHABLE');
    // Even a done frame after an error event is not trusted.
    expect(() => parseChatSse(raw + DONE)).toThrow();
    expect(() => parseChatSse(
      'event: error\ndata: {"message":"boom"}\n\n')).toThrow();
  });
  it('replace_refusal swaps partial text for the refusal', () => {
    const raw = 'event: token\ndata: {"token":"Made-up steps"}\n\n'
      + 'event: replace_refusal\ndata: {"answer":"No evidence.",'
      + '"refused":true}\n\n'
      + 'event: done\ndata: {"answer":"Made-up steps [SRC-1]",'
      + '"citations":[{"tag":"SRC-1","title":"SOP"}],"refused":false,'
      + '"interaction_id":"i9"}\n\n';
    const d = parseChatSse(raw);
    expect(d.refused).toBe(true);
    expect(d.answer).toBe('No evidence.');
    expect(d.citations).toEqual([]);
    expect(d.interaction_id).toBe('i9');
  });
  it('replace_refusal without done still requires the done frame', () => {
    expect(() => parseChatSse(
      'event: replace_refusal\ndata: {"answer":"No.","refused":true}\n\n'))
      .toThrow();
  });
  it('strips BOM and parses lone-CR frame/line separators', () => {
    expect(parseChatSse(`\uFEFF${DONE}`).interaction_id).toBe('i1');
    const cr = DONE.replace(/\n/g, '\r');
    expect(parseChatSse(cr).answer).toContain('[SRC-1]');
    expect(parseChatSse(`\uFEFF${cr}`).interaction_id).toBe('i1');
  });
  it('askCopilot rejects a truncated stream instead of answering', async () => {
    wipeAiSession(); mockApi.mockReset();
    mockApi.mockResolvedValue(
      'event: token\ndata: {"token":"half an answer"}\n\n');
    await expect(askCopilot({ message: 'q', language: 'en' }))
      .rejects.toMatchObject({ code: 'AI_STREAM_INCOMPLETE' });
  });
});

describe('bug 2: invalid context dropped before sending', () => {
  it('drops codes failing the backend pattern, keeps valid ones', () => {
    const body = buildAiChatBody({
      message: 'q', language: 'en',
      context: {
        machine_code: '—', part_number: 'M/C #3',
        revision_code: 'Rev B', checkpoint_code: 'CP-04',
      },
    });
    expect(body).not.toHaveProperty('machine_code');
    expect(body).not.toHaveProperty('part_number');
    expect(body.revision_code).toBe('Rev B');
    expect(body.checkpoint_code).toBe('CP-04');
  });
  it('drops leading-symbol, empty and overlong codes', () => {
    for (const bad of ['-M1', ' M1', '', 'A'.repeat(65), 'M1!', 'मशीन1']) {
      const body = buildAiChatBody({
        message: 'q', language: 'en', context: { machine_code: bad },
      });
      expect(body).not.toHaveProperty('machine_code');
    }
    const ok = buildAiChatBody({
      message: 'q', language: 'en',
      context: { machine_code: 'A'.repeat(64), part_number: 'P.1/2-A_B' },
    });
    expect(ok.machine_code).toHaveLength(64);
    expect(ok.part_number).toBe('P.1/2-A_B');
  });
  it('drops non-UUID ids, keeps real UUIDs', () => {
    const body = buildAiChatBody({
      message: 'q', language: 'en',
      context: {
        machine_id: 'm-uuid', part_id: UUID.toUpperCase(),
        inspection_id: 'not-an-id',
      },
    });
    expect(body).not.toHaveProperty('machine_id');
    expect(body.part_id).toBe(UUID.toUpperCase());
    expect(body).not.toHaveProperty('inspection_id');
  });
});

describe('bug 4: context-free chip prompts (no literal —)', () => {
  it.each(['en', 'hi', 'mr'] as const)(
    '%s Home chips send context-free prompts', (loc) => {
      const prompts = copilotChipPrompts(undefined, makeTranslator(loc));
      for (const p of Object.values(prompts)) {
        expect(p).not.toContain('—');
        expect(p).not.toContain('{');
      }
      expect(prompts.sop).toBe(translate(loc, 'ai.chipSopPromptNoContext'));
      expect(prompts.past)
        .toBe(translate(loc, 'ai.chipPastDefectPromptNoContext'));
      expect(prompts.gauge)
        .toBe(translate(loc, 'ai.chipGaugePromptNoContext'));
    });
  it('locked context still names checkpoint/part', () => {
    const prompts = copilotChipPrompts(
      { checkpoint_code: 'CP-04', part_number: 'P1', machine_code: 'M1' },
      makeTranslator('en'));
    expect(prompts.sop).toContain('CP-04');
    expect(prompts.past).toContain('P1');
    expect(prompts.gauge).toBe(translate('en', 'ai.chipGaugePrompt'));
  });
  it('sheet builds chips via the helper, no — placeholder prompt', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).toContain('copilotChipPrompts(context, t)');
    expect(src).not.toContain("checkpoint_code ?? '—' })");
    expect(src).not.toContain("part_number ?? '—' })");
  });
});

describe('bug 7: sanitizer www. links + zero-padded tags', () => {
  const cites = [{ tag: 'SRC-1', title: 'Template Rev A' }];
  it('strips bare www. links', () => {
    expect(sanitizeAnswerCitations(
      'See www.evil.example.com/x now [SRC-1]', cites))
      .toBe('See  now [SRC-1]');
    expect(sanitizeAnswerCitations('go to WWW.EVIL.example.com', cites))
      .not.toContain('EVIL');
  });
  it('normalizes [SRC-01] to the verified [SRC-1]', () => {
    expect(sanitizeAnswerCitations('Do X [SRC-01] and Y [SRC-001].', cites))
      .toBe('Do X [SRC-1] and Y [SRC-1].');
  });
  it('still strips unverified padded tags and [SRC-00]', () => {
    expect(sanitizeAnswerCitations('Do X [SRC-09] [SRC-00].', cites))
      .toBe('Do X  .');
  });
  it('padded citation-list tag matches unpadded answer tag', () => {
    expect(sanitizeAnswerCitations(
      'Do X [SRC-1].', [{ tag: 'SRC-01', title: 'SOP' }]))
      .toBe('Do X [SRC-1].');
  });
  it('citation segments normalize padding', () => {
    expect(citationSegments('A [SRC-02] B')).toEqual([
      { text: 'A ' }, { text: '[SRC-2]', tag: 'SRC-2' }, { text: ' B' },
    ]);
  });
});

describe('bug 9: recognizer stale handlers cannot corrupt next session', () => {
  class FakeRecognition {
    static instances: FakeRecognition[] = [];
    onresult: any = null; onerror: any = null; onend: any = null;
    lang = ''; interimResults = false; continuous = true;
    maxAlternatives = 0; stopped = false;
    constructor() { FakeRecognition.instances.push(this); }
    start() { /* running */ }
    stop() { this.stopped = true; }
  }
  const handlers = () => ({
    onInterim: jest.fn(), onFinal: jest.fn(),
    onError: jest.fn(), onEnd: jest.fn(),
  });
  beforeEach(() => {
    FakeRecognition.instances = [];
    (globalThis as any).SpeechRecognition = FakeRecognition;
  });
  afterEach(() => { delete (globalThis as any).SpeechRecognition; });

  it('stop() detaches handlers; queued stale events are dropped', () => {
    const rec = new WebSpeechRecognizer();
    const h1 = handlers(); const h2 = handlers();
    rec.start('en', h1);
    const first = FakeRecognition.instances[0];
    // Browser may queue these before stop() detaches them.
    const stale = {
      onresult: first.onresult, onerror: first.onerror, onend: first.onend,
    };
    rec.stop();
    expect(first.onresult).toBeNull();
    expect(first.onerror).toBeNull();
    expect(first.onend).toBeNull();
    expect(first.stopped).toBe(true);

    rec.start('en', h2);
    stale.onend();
    stale.onerror({ error: 'not-allowed' });
    stale.onresult({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: 'stale words' } }],
    });
    expect(h1.onEnd).not.toHaveBeenCalled();
    expect(h1.onError).not.toHaveBeenCalled();
    expect(h1.onFinal).not.toHaveBeenCalled();
    expect(h2.onEnd).not.toHaveBeenCalled();
    expect(h2.onError).not.toHaveBeenCalled();
    expect(h2.onFinal).not.toHaveBeenCalled();

    // The live session still works, and ends exactly once; a late
    // result after its onend is dropped too.
    const second = FakeRecognition.instances[1];
    second.onresult({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: 'real words' } }],
    });
    expect(h2.onFinal).toHaveBeenCalledWith('real words');
    const lateResult = second.onresult;
    second.onend();
    expect(h2.onEnd).toHaveBeenCalledTimes(1);
    lateResult({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: 'too late' } }],
    });
    expect(h2.onFinal).toHaveBeenCalledTimes(1);
  });
});

describe('bugs 3/5/6/8: sheet + voice wiring (source checks)', () => {
  it('voice feedback mirrors pending/sent/error, honest failure copy', () => {
    const src = read('src/ai/VoiceAskModal.tsx');
    expect(src).toContain("'pending' | 'sent' | 'error' | null");
    expect(src).toContain("setFeedback('pending')");
    expect(src).toContain("setFeedback('sent')");
    expect(src).toContain("setFeedback('error')");
    expect(src).toContain("feedback === 'sent'");
    expect(src).toContain("t('ai.feedbackFailed')");
    expect(src).toContain("disabled={feedback === 'pending'}");
    // The old false-Thanks pattern is gone.
    expect(src).not.toContain('.catch(() => undefined)');
    expect(src).not.toContain("setFeedback(rating)");
  });
  it('chips disabled while health loading; loading label is connecting', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).toContain(
      "const chipsDisabled = busy || calm || health.kind === 'loading';");
    expect(src).toContain('disabled={chipsDisabled}');
    expect(src).toContain("t('ai.connecting')");
    for (const loc of ['en', 'hi', 'mr'] as const) {
      expect(translate(loc, 'ai.connecting')).toBeTruthy();
      expect(translate(loc, 'ai.connecting'))
        .not.toBe(translate(loc, 'ai.searching'));
    }
  });
  it('clear-chat also clears the unsent input draft', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).toContain(
      "wipeAiSession(); setFeedback({});\n                      setErrorKind(null); setInput('');");
  });
  it('failed question stays as bubble only, never restored to input', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).not.toContain('cur || question');
    expect(src).not.toContain('restore()');
    expect(src).toContain("appendAiMessage({ role: 'user', text: question })");
  });
});
