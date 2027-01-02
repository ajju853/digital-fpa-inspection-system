/**
 * Mobile Voice-to-AI slice: EN/HI/MR parity for ai.voice* keys,
 * transcript-only payload (no audio upload path exists), stop-stream
 * abort, calm mic fallback, hidden-when-AI-disabled trigger, 64dp
 * orb / >=44dp targets, DRAFT + [SRC-n] + feedback rendering, and
 * logout epoch wipe. Pure logic + CRLF-safe source checks (Jest runs
 * without the RN runtime in this repo).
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
  return { ApiError, api, apiStreamText,
    onBaseUrlChange: () => () => undefined };
});

import { LOCALES, translate } from '../src/i18n';
import { aiEn, aiHi, aiMr } from '../src/i18n/fragments/ai';
import {
  aiSessionEpoch, appendAiMessage, askCopilot, buildAiChatBody,
  getAiSessionMessages, isAiAbortError, shouldShowVoiceTrigger,
  wipeAiSession,
} from '../src/ai/aiApi';
import { api } from '../src/lib/api';
import {
  getSpeechRecognizer, setSpeechRecognizerForTest,
} from '../src/voice/recognizer';
import { initialVoiceState, voiceReducer } from '../src/voice/transcript';

const mockApi = api as unknown as jest.Mock;
const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
    .replace(/\r\n/g, '\n');
const DEVANAGARI = /[ऀ-ॿ]/;
const voiceKeys = Object.keys(aiEn).filter((k) => k.startsWith('ai.voice'));
const modalSrc = () => read('src/ai/VoiceAskModal.tsx');
const sheetSrc = () => read('src/ai/CopilotSheet.tsx');

describe('voice i18n parity EN/HI/MR (zero hardcoded labels)', () => {
  it('has a complete voice string catalog', () => {
    expect(voiceKeys.length).toBeGreaterThanOrEqual(30);
  });
  it.each([['hi', aiHi], ['mr', aiMr]] as const)(
    '%s translates every ai.voice* key in Devanagari', (loc, dict) => {
      for (const k of voiceKeys) {
        const v = (dict as Record<string, string>)[k];
        expect(v).toBeTruthy();
        expect(DEVANAGARI.test(v)).toBe(true);
        expect(translate(loc, k as never)).toBe(v);
        expect(LOCALES[loc][k as never]).toBe(v);
      }
    });
  it('placeholders match EN in hi/mr for every voice key', () => {
    const ph = (v: string) => (v.match(/\{\w+\}/g) ?? []).sort();
    for (const k of voiceKeys) {
      expect(ph((aiHi as Record<string, string>)[k]))
        .toEqual(ph((aiEn as Record<string, string>)[k]));
      expect(ph((aiMr as Record<string, string>)[k]))
        .toEqual(ph((aiEn as Record<string, string>)[k]));
    }
  });
  it('blueprint labels: local mic, ask, speak again, stop, languages', () => {
    expect(aiEn['ai.voiceLocalMic']).toContain('LOCAL MIC');
    expect(aiEn['ai.voiceLocalMic']).toContain('Audio stays on device');
    expect(aiEn['ai.voiceAskCopilot']).toContain('Ask AI Copilot');
    expect(aiEn['ai.voiceSpeakAgain']).toBe('Speak again');
    expect(aiEn['ai.voiceStopStream']).toBe('Stop stream');
    expect(aiEn['ai.voiceLangEn']).toBe('EN');
    expect(aiEn['ai.voiceLangHi']).toBe('हिन्दी');
    expect(aiEn['ai.voiceLangMr']).toBe('मराठी');
    expect(translate('hi', 'ai.voiceListening'))
      .not.toBe(translate('en', 'ai.voiceListening'));
    expect(translate('mr', 'ai.voiceConfirmTitle'))
      .not.toBe(translate('en', 'ai.voiceConfirmTitle'));
  });
  it('modal + sheet render no hardcoded JSX text', () => {
    for (const src of [modalSrc(), sheetSrc()]) {
      const hardcoded = src.match(/>\s*[A-Za-z][A-Za-z ]{2,}</g) ?? [];
      expect(hardcoded).toEqual([]);
    }
    expect(modalSrc()).toContain("t('ai.voice");
  });
});

describe('transcript-only: no audio ever leaves the device', () => {
  it('chat body is text + language + locked context, nothing else', () => {
    const body = buildAiChatBody({
      message: 'sink mark ka SOP kya hai?', language: 'hi',
      context: {
        machine_id: '123e4567-e89b-12d3-a456-426614174000',
        part_id: '123e4567-e89b-12d3-a456-426614174001',
        machine_code: 'MC-01', part_number: 'PN-1', revision_code: 'B',
      },
    });
    expect(Object.keys(body).sort())
      .toEqual(['language', 'machine_code', 'machine_id', 'message',
        'part_id', 'part_number', 'revision_code']);
    expect(body.message).toBe('sink mark ka SOP kya hai?');
    expect(JSON.stringify(body)).not.toMatch(/audio|file|form|base64|uri/i);
  });
  it('askCopilot sends only that text payload to /ai/chat', async () => {
    mockApi.mockReset();
    mockApi.mockResolvedValue(
      'event: done\ndata: {"answer":"Check SOP [SRC-1]","citations":'
      + '[{"tag":"SRC-1","title":"SOP"}],"refused":false}\n\n');
    const reply = await askCopilot({
      message: 'confirmed transcript text', language: 'mr',
      context: { machine_id: '123e4567-e89b-12d3-a456-426614174000' },
    });
    expect(reply.answer).toContain('[SRC-1]');
    expect(mockApi).toHaveBeenCalledTimes(1);
    const [pathArg, opts] = mockApi.mock.calls[0];
    expect(pathArg).toBe('/ai/chat');
    expect(opts.method).toBe('POST');
    expect(Object.keys(opts.body).sort())
      .toEqual(['language', 'machine_id', 'message']);
    expect(opts.body.message).toBe('confirmed transcript text');
    expect(opts.body).not.toBeInstanceOf(FormData);
  });
  it('no audio-upload API exists in modal or aiApi source', () => {
    for (const src of [modalSrc(), read('src/ai/aiApi.ts')]) {
      expect(src).not.toMatch(/FormData|uploadPhoto|MediaRecorder|apiMultipart/);
      expect(src).not.toMatch(/audio\/(wav|mpeg|mp4|webm)|recordAsync|Audio\.Recording/);
    }
    // Modal asks with confirmed transcript text via existing chat call.
    expect(modalSrc()).toContain('askCopilot({');
    expect(modalSrc()).toContain('message: question');
    expect(modalSrc()).not.toMatch(/\bfetch\(/);
  });
  it('recognizer contract delivers text only (mock final/interim)', () => {
    let handlers: any = null;
    setSpeechRecognizerForTest({
      kind: 'native',
      isAvailable: () => true,
      start: (_lang, h) => { handlers = h; },
      stop: () => undefined,
    });
    try {
      const rec = getSpeechRecognizer();
      const seen: string[] = [];
      rec.start('hi', {
        onInterim: (t) => seen.push(`interim:${t}`),
        onFinal: (t) => seen.push(`final:${t}`),
        onError: (c) => seen.push(`error:${c}`),
        onEnd: () => seen.push('end'),
      });
      handlers.onInterim('sink');
      handlers.onFinal('sink mark SOP');
      handlers.onEnd();
      expect(seen).toEqual(['interim:sink', 'final:sink mark SOP', 'end']);
    } finally {
      setSpeechRecognizerForTest(null);
    }
  });
  it('web recognizer gets the honest browser-mic pill, not local claim', () => {
    expect(modalSrc()).toContain("kind === 'web'");
    expect(modalSrc()).toContain("t('ai.voiceWebMicNote')");
    expect(modalSrc()).toContain("t('ai.voiceLocalMic')");
  });
});

describe('stop stream', () => {
  it('aborting rejects with aiAbortError and discards the late reply', async () => {
    mockApi.mockReset();
    mockApi.mockImplementation(() => new Promise(() => undefined));
    const ctrl = new AbortController();
    const pending = askCopilot({
      message: 'q', language: 'en', signal: ctrl.signal,
    });
    ctrl.abort();
    const err = await pending.catch((e) => e);
    expect(isAiAbortError(err)).toBe(true);
  });
  it('pre-aborted signal never hits the network', async () => {
    mockApi.mockReset();
    const ctrl = new AbortController();
    ctrl.abort();
    const err = await askCopilot({
      message: 'q', language: 'en', signal: ctrl.signal,
    }).catch((e) => e);
    expect(isAiAbortError(err)).toBe(true);
    expect(mockApi).not.toHaveBeenCalled();
  });
  it('modal wires Stop Stream to the abort controller', () => {
    const src = modalSrc();
    expect(src).toContain("t('ai.voiceStopStream')");
    expect(src).toContain('abortRef.current?.abort()');
    expect(src).toContain("setReplyStatus('stopped')");
    expect(src).toContain("t('ai.voiceStopped')");
  });
});

describe('calm fallback when mic denied / unavailable', () => {
  it('recognition error keeps text and manual edit recovers', () => {
    let s = initialVoiceState('hi');
    s = voiceReducer(s, { type: 'edit', text: 'typed question' });
    s = voiceReducer(s, { type: 'recognitionError', errorCode: 'permission' });
    expect(s.phase).toBe('error');
    expect(s.errorCode).toBe('permission');
    expect(s.transcript).toBe('typed question');
    s = voiceReducer(s, { type: 'edit', text: 'typed question edited' });
    expect(s.phase).toBe('review');
    expect(s.transcript).toBe('typed question edited');
  });
  it('unavailable recognizer falls back the same way', () => {
    const s = voiceReducer(initialVoiceState('mr'),
      { type: 'recognitionError', errorCode: 'unavailable' });
    expect(s.phase).toBe('error');
    expect(s.errorCode).toBe('unavailable');
  });
  it('fallback card is calm (no red) with type-instead path', () => {
    const src = modalSrc();
    expect(src).toContain("t('ai.voiceFallbackTitle')");
    expect(src).toContain("t('ai.voicePermissionBody')");
    expect(src).toContain("t('ai.voiceUnavailableBody')");
    expect(src).toContain("t('ai.voiceTypeInstead')");
    expect(src).not.toMatch(/C\.ng|ngDark|#FF3B30/);
  });
});

describe('hidden when AI disabled', () => {
  it('voice trigger shows only when health is enabled', () => {
    expect(shouldShowVoiceTrigger({ kind: 'enabled' })).toBe(true);
    expect(shouldShowVoiceTrigger({ kind: 'disabled' })).toBe(false);
    expect(shouldShowVoiceTrigger({ kind: 'loading' })).toBe(false);
    expect(shouldShowVoiceTrigger({ kind: 'offline', code: 'OFFLINE' }))
      .toBe(false);
    expect(shouldShowVoiceTrigger({ kind: 'unavailable', code: 'X' }))
      .toBe(false);
  });
  it('sheet gates the mic trigger and mounts the modal', () => {
    const src = sheetSrc();
    expect(src).toContain('shouldShowVoiceTrigger(health)');
    expect(src).toContain("t('ai.voiceEntryA11y')");
    expect(src).toContain('<VoiceAskModal');
    expect(src).toContain('onAiDisabled');
  });
});

describe('blueprint UI: waveform, orb, targets, reply pattern', () => {
  it('SVG waveform + 64dp mic orb, lime with black icon', () => {
    const src = modalSrc();
    expect(src).toContain("from 'react-native-svg'");
    expect(src).toContain('<Svg');
    expect(src).toContain('<Rect');
    expect(src).toContain('width: 64, height: 64');
    expect(src).toContain('backgroundColor: C.primary');
    expect(src).toContain('<Icon name="mic" size={28} color={C.onPrimary} />');
  });
  it('every minHeight target is >= 44dp', () => {
    const heights = [...modalSrc().matchAll(/minHeight: (\d+)/g)]
      .map((m) => Number(m[1]));
    expect(heights.length).toBeGreaterThan(5);
    for (const h of heights) expect(h).toBeGreaterThanOrEqual(44);
    const src = modalSrc();
    expect(src).toContain('minHeight: 52'); // language toggle / secondary
    expect(src).toContain('minHeight: 56'); // primary CTA
    expect(src).toContain('minHeight: 48, minWidth: 48'); // feedback
    expect(src).toContain('width: 48, height: 48'); // close
    expect(sheetSrc()).toContain('width: 52, height: 52'); // sheet mic
  });
  it('3 steps, language toggle, context lock, confirm editor', () => {
    const src = modalSrc();
    for (const k of ['ai.voiceStepListen', 'ai.voiceStepConfirm',
      'ai.voiceStepReply', 'ai.voiceConfirmTitle', 'ai.voiceConfirmHint',
      'ai.voiceTranscriptLabel', 'ai.voiceAskCopilot',
      'ai.voiceSpeakAgain', 'ai.voiceContextLocked']) {
      expect(src).toContain(`t('${k}')`);
    }
    // Language toggle keys ride in LANG_OPTIONS labelKeys.
    for (const k of ['ai.voiceLangEn', 'ai.voiceLangHi', 'ai.voiceLangMr']) {
      expect(src).toContain(`labelKey: '${k}'`);
    }
    expect(src).toContain('maxLength={AI_MAX_QUESTION_CHARS}');
    expect(src).toContain("accessibilityRole=\"radio\"");
  });
  it('reply reuses DRAFT ribbon, [SRC-n] chips, sources, feedback', () => {
    const src = modalSrc();
    expect(src).toContain("t('ai.draft')");
    expect(src).toContain('citationSegments(message.text)');
    expect(src).toContain("t('ai.verifiedSources'");
    expect(src).toContain("t('ai.humanDecision')");
    expect(src).toContain('sendAiFeedback(reply.interactionId, rating)');
    expect(src).toContain("t('ai.helpful')");
    expect(src).toContain("t('ai.notHelpful')");
  });
});

describe('logout / close wipe (ephemeral voice session)', () => {
  it('wipe clears history and bumps the session epoch', () => {
    wipeAiSession();
    const epoch = aiSessionEpoch();
    appendAiMessage({ role: 'user', text: 'voice question' });
    expect(getAiSessionMessages()).toHaveLength(1);
    wipeAiSession();
    expect(getAiSessionMessages()).toEqual([]);
    expect(aiSessionEpoch()).toBeGreaterThan(epoch);
  });
  it('modal wipes local state on close and closes on epoch wipe', () => {
    const src = modalSrc();
    expect(src).toContain('subscribeAiSession');
    expect(src).toContain('aiSessionEpoch() !== epoch');
    expect(src).toContain('resetAll()');
    // No persistence of transcript/reply anywhere in the modal.
    expect(src).not.toMatch(/AsyncStorage|SecureStore|setJSON|localStorage/);
  });
});
