/**
 * Regressions for the remaining confirmed mobile AI bugs:
 *  1 voice privacy copy was false on web (Chrome browser-vendor
 *    processing) — web copy names it, native copy unchanged;
 *  2 the 60s chat timeout was reported as offline — TIMEOUT now
 *    classifies distinctly with its own EN/HI/MR copy;
 *  3 CopilotSheet had no Stop during the buffered wait — Stop is
 *    wired to askCopilot's abort signal, stopped state is honest,
 *    and no partial/late reply renders as an answer;
 *  4 health 401/403 fell into unavailable + retry loop — auth is a
 *    distinct calm state with re-login copy and no retry button.
 * Pure logic + source checks (Jest runs without the RN runtime).
 * The real api.ts TIMEOUT code is covered in api-timeout.test.ts.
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

import { translate } from '../src/i18n';
import { aiEn, aiHi, aiMr } from '../src/i18n/fragments/ai';
import {
  askCopilot, classifyAiError, fetchAiHealth, getAiSessionMessages,
  isAiAbortError, shouldShowCopilotEntry, shouldShowVoiceTrigger,
  wipeAiSession,
} from '../src/ai/aiApi';
import { api } from '../src/lib/api';
const mockApi = api as unknown as jest.Mock;

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
    .replace(/\r\n/g, '\n');
const DEVANAGARI = /[ऀ-ॿ]/;
const NEW_KEYS = [
  'ai.timeoutTitle', 'ai.timeoutBody', 'ai.authTitle', 'ai.authBody',
  'ai.stopAnswer', 'ai.stopped', 'ai.voiceEntryA11yWeb',
  'ai.voiceListeningHintWeb', 'ai.voiceConfirmHintWeb',
] as const;

describe('bug 1: voice privacy copy on web names browser-vendor processing', () => {
  it('web copy discloses vendor processing in EN/HI/MR', () => {
    expect(aiEn['ai.voiceWebMicNote']).toMatch(/browser vendor/i);
    expect(aiEn['ai.voiceWebMicNote']).toMatch(/online/i);
    expect(aiEn['ai.voiceConfirmHintWeb']).toMatch(/browser vendor/i);
    expect(aiEn['ai.voiceConfirmHintWeb']).toContain('Chrome');
    expect(aiEn['ai.voiceEntryA11yWeb']).toMatch(/browser vendor/i);
    expect(aiEn['ai.voiceListeningHintWeb']).toMatch(/browser vendor/i);
    expect(translate('en', 'voice.privacyWeb')).toMatch(/browser vendor/i);
    expect(translate('en', 'voice.privacyWeb')).toContain('Chrome');
    for (const loc of ['hi', 'mr'] as const) {
      for (const k of [
        'ai.voiceWebMicNote', 'ai.voiceEntryA11yWeb',
        'ai.voiceListeningHintWeb', 'ai.voiceConfirmHintWeb',
      ] as const) {
        const v = translate(loc, k);
        expect(DEVANAGARI.test(v)).toBe(true);
        expect(v).not.toBe(aiEn[k]);
      }
      expect(translate(loc, 'ai.voiceConfirmHintWeb')).toContain('Chrome');
      expect(translate(loc, 'voice.privacyWeb')).toContain('Chrome');
      expect(DEVANAGARI.test(translate(loc, 'voice.privacyWeb'))).toBe(true);
    }
  });
  it('web copy never claims audio stays on device / is never sent', () => {
    for (const k of [
      'ai.voiceWebMicNote', 'ai.voiceEntryA11yWeb',
      'ai.voiceListeningHintWeb', 'ai.voiceConfirmHintWeb',
    ] as const) {
      expect(aiEn[k]).not.toMatch(/stays on device|never audio|no audio ever/i);
    }
    expect(translate('en', 'voice.privacyWeb'))
      .not.toMatch(/stays on device|never audio|no audio ever/i);
  });
  it('native copy is unchanged', () => {
    expect(aiEn['ai.voiceLocalMic']).toBe('LOCAL MIC · Audio stays on device');
    expect(aiEn['ai.voiceEntryA11y'])
      .toBe('Ask AI Copilot by voice. Only confirmed text is sent, never audio.');
    expect(aiEn['ai.voiceConfirmHint']).toContain(
      'no audio ever leaves this device from this app');
    expect(translate('en', 'voice.privacy')).toBe(
      'Only the reviewed text is saved. No audio is stored or uploaded by this app.');
  });
  it('surfaces select web copy by recognizer kind (existing pattern)', () => {
    const modal = read('src/ai/VoiceAskModal.tsx');
    expect(modal).toContain("recognizerRef.current.kind === 'web'");
    expect(modal).toContain("t('ai.voiceConfirmHintWeb')");
    expect(modal).toContain("t('ai.voiceListeningHintWeb')");
    expect(modal).toContain("t('ai.voiceWebMicNote')");
    const sheet = read('src/ai/CopilotSheet.tsx');
    expect(sheet).toContain("getSpeechRecognizer().kind === 'web'");
    expect(sheet).toContain("t('ai.voiceEntryA11yWeb')");
    const panel = read('src/components/VoiceRemarkPanel.tsx');
    expect(panel).toContain("recognizerRef.current.kind === 'web'");
    expect(panel).toContain("t('voice.privacyWeb')");
  });
});

describe('bug 2: timeout is not offline', () => {
  it('classifies TIMEOUT (status 0) and 504 as timeout, NETWORK as offline', () => {
    expect(classifyAiError({ status: 0, code: 'TIMEOUT' }))
      .toEqual({ kind: 'timeout', code: 'TIMEOUT' });
    expect(classifyAiError({ status: 504, code: 'GATEWAY_TIMEOUT' }).kind)
      .toBe('timeout');
    expect(classifyAiError({ status: 0, code: 'NETWORK' }))
      .toEqual({ kind: 'offline', code: 'OFFLINE' });
  });
  it('timeout copy exists in EN/HI/MR and says it is not offline', () => {
    expect(aiEn['ai.timeoutBody']).toMatch(/not an offline error/i);
    for (const loc of ['hi', 'mr'] as const) {
      expect(DEVANAGARI.test(translate(loc, 'ai.timeoutTitle'))).toBe(true);
      expect(DEVANAGARI.test(translate(loc, 'ai.timeoutBody'))).toBe(true);
      expect(translate(loc, 'ai.timeoutBody'))
        .not.toBe(aiEn['ai.timeoutBody']);
    }
  });
  it('sheet shows timeout inline, never flips to the offline sheet', () => {
    const sheet = read('src/ai/CopilotSheet.tsx');
    expect(sheet).toContain("kind === 'timeout'");
    expect(sheet).toContain("setErrorKind('timeout')");
    expect(sheet).toContain("t('ai.timeoutBody')");
    const voice = read('src/ai/VoiceAskModal.tsx');
    expect(voice).toContain("errorKind === 'timeout'");
    expect(voice).toContain("t('ai.timeoutBody')");
    const card = read('src/ai/ShiftBriefCard.tsx');
    expect(card).toContain("shownError.kind === 'timeout'");
    expect(card).toContain("t('ai.timeoutTitle')");
    expect(card).toContain("t('ai.timeoutBody')");
  });
});

describe('bug 3: CopilotSheet Stop during the buffered wait', () => {
  it('aborting discards the late reply; nothing is appended', async () => {
    wipeAiSession(); mockApi.mockReset();
    let resolveLate: (v: string) => void = () => undefined;
    mockApi.mockImplementation(
      () => new Promise<string>((res) => { resolveLate = res; }));
    const ctrl = new AbortController();
    const pending = askCopilot({
      message: 'q', language: 'en', signal: ctrl.signal,
    });
    ctrl.abort();
    const err = await pending.catch((e) => e);
    expect(isAiAbortError(err)).toBe(true);
    // The buffered reply lands after Stop: it must not become an
    // answer anywhere (sheet appends only on resolve).
    resolveLate('event: done\ndata: {"answer":"late","citations":[],'
      + '"refused":false}\n\n');
    await Promise.resolve();
    expect(getAiSessionMessages()).toEqual([]);
  });
  it('sheet wires Stop to the abort signal with an honest stopped state', () => {
    const sheet = read('src/ai/CopilotSheet.tsx');
    expect(sheet).toContain('signal: ctrl.signal');
    expect(sheet).toContain('abortRef.current?.abort()');
    expect(sheet).toContain("accessibilityLabel={t('ai.stopAnswer')}");
    expect(sheet).toContain('isAiAbortError(e)');
    expect(sheet).toContain('setStopped(true)');
    expect(sheet).toContain("t('ai.stopped')");
    // Stop is a real touch target, card surface + dark text
    // (never white-on-lime).
    const stopBtn = sheet.slice(sheet.indexOf("t('ai.stopAnswer')"));
    expect(stopBtn).toContain('minHeight: 52');
    expect(stopBtn).toContain('backgroundColor: C.card');
    expect(stopBtn).toContain('color: C.text');
    expect(aiEn['ai.stopped']).toMatch(/no answer was added/i);
    for (const loc of ['hi', 'mr'] as const) {
      expect(DEVANAGARI.test(translate(loc, 'ai.stopAnswer'))).toBe(true);
      expect(DEVANAGARI.test(translate(loc, 'ai.stopped'))).toBe(true);
    }
  });
});

describe('bug 4: health 401/403 is auth, not unavailable retry loop', () => {
  beforeEach(() => { wipeAiSession(); mockApi.mockReset(); });
  it('classifies 401 as auth; 403 stays forbidden', () => {
    expect(classifyAiError({ status: 401, code: 'UNAUTHORIZED' }))
      .toEqual({ kind: 'auth', code: 'UNAUTHORIZED' });
    expect(classifyAiError({ status: 403, code: 'FORBIDDEN' }))
      .toEqual({ kind: 'forbidden', code: 'FORBIDDEN' });
  });
  it('health 401 and 403 map to the auth state', async () => {
    mockApi.mockRejectedValue({ status: 401, code: 'UNAUTHORIZED' });
    await expect(fetchAiHealth(true))
      .resolves.toEqual({ kind: 'auth', code: 'UNAUTHORIZED' });
    wipeAiSession();
    mockApi.mockRejectedValue({ status: 403, code: 'FORBIDDEN' });
    await expect(fetchAiHealth(true))
      .resolves.toEqual({ kind: 'auth', code: 'FORBIDDEN' });
  });
  it('health 503/network keep their calm states', async () => {
    mockApi.mockRejectedValue({ status: 503, code: 'OLLAMA_UNREACHABLE' });
    await expect(fetchAiHealth(true))
      .resolves.toEqual({ kind: 'unavailable', code: 'OLLAMA_UNREACHABLE' });
    wipeAiSession();
    mockApi.mockRejectedValue({ status: 0, code: 'NETWORK' });
    await expect(fetchAiHealth(true))
      .resolves.toEqual({ kind: 'offline', code: 'OFFLINE' });
  });
  it('entry shows for auth (calm sheet), voice trigger does not', () => {
    expect(shouldShowCopilotEntry({ kind: 'auth', code: 'UNAUTHORIZED' }))
      .toBe(true);
    expect(shouldShowVoiceTrigger({ kind: 'auth', code: 'UNAUTHORIZED' }))
      .toBe(false);
  });
  it('re-login copy in EN/HI/MR; no retry button in auth states', () => {
    expect(aiEn['ai.authTitle']).toMatch(/log in again/i);
    expect(aiEn['ai.authBody']).toMatch(/log in again/i);
    for (const loc of ['hi', 'mr'] as const) {
      expect(DEVANAGARI.test(translate(loc, 'ai.authTitle'))).toBe(true);
      expect(DEVANAGARI.test(translate(loc, 'ai.authBody'))).toBe(true);
    }
    const sheet = read('src/ai/CopilotSheet.tsx');
    expect(sheet).toContain("health.kind === 'auth'");
    expect(sheet).toContain("t('ai.authTitle')");
    expect(sheet).toContain("t('ai.authBody')");
    expect(sheet).toContain("health.kind !== 'auth'");
    const card = read('src/ai/ShiftBriefCard.tsx');
    expect(card).toContain('authBlocked');
    expect(card).toContain('{!authBlocked ? (');
    // Recovery after re-login without remount: focus re-probe.
    expect(card).toContain('useFocusEffect');
    expect(card).toContain("t('ai.authBody')");
    const voice = read('src/ai/VoiceAskModal.tsx');
    expect(voice).toContain("errorKind === 'auth'");
    expect(voice).toContain("t('ai.authBody')");
  });
});

describe('i18n parity for the new keys', () => {
  it('every new ai.* key is translated in HI/MR (Devanagari)', () => {
    for (const k of NEW_KEYS) {
      expect(aiEn[k]).toBeTruthy();
      expect((aiHi as Record<string, string>)[k]).toBeTruthy();
      expect((aiMr as Record<string, string>)[k]).toBeTruthy();
      expect(DEVANAGARI.test((aiHi as Record<string, string>)[k])).toBe(true);
      expect(DEVANAGARI.test((aiMr as Record<string, string>)[k])).toBe(true);
    }
  });
});
