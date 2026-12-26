/**
 * Multi-language + voice remarks (pure logic).
 * Covers: en/hi/mr translation, missing-key English fallback,
 * interpolation, OK/NG tokens preserved, status labels, checkpoint
 * label resolution by canonical code (backend translation >
 * localized placeholder > canonical English, never invented),
 * locale switching preserves draft/results by reference, transcript
 * edit flow with a mocked recognizer, recognition-failure manual
 * fallback, and the offline voice-remark queue.
 */
import {
  checkpointInstruction, checkpointLabel, isPlaceholderLabel,
  normalizeLocale, statusLabelI18n, switchLocalePreservingDraft,
  translate,
} from '../src/i18n';
import { en } from '../src/i18n/locales/en';
import { hi } from '../src/i18n/locales/hi';
import { mr } from '../src/i18n/locales/mr';
import {
  SpeechRecognizer, getSpeechRecognizer, setSpeechRecognizerForTest,
} from '../src/voice/recognizer';
import {
  canSave, initialVoiceState, voiceReducer, voiceRemarkPayload,
} from '../src/voice/transcript';
import {
  QueuedVoiceRemark, drainVoiceQueue, enqueueVoiceRemark,
} from '../src/voice/queue';

describe('i18n translation + fallback', () => {
  it('translates UI strings in hi and mr', () => {
    expect(translate('en', 'checklist.title')).toBe('Checkpoints');
    expect(translate('hi', 'checklist.title')).toBe('जाँच बिंदु');
    expect(translate('mr', 'checklist.title')).toBe('तपासणी बिंदू');
    expect(translate('hi', 'voice.add')).toContain('आवाज़');
    expect(translate('mr', 'voice.add')).toContain('आवाज');
  });

  it('every en key exists in hi and mr (no silent English gaps)', () => {
    for (const key of Object.keys(en)) {
      // Keys contain dots, so check own-property directly.
      expect(Object.prototype.hasOwnProperty.call(hi, key)).toBe(true);
      expect(Object.prototype.hasOwnProperty.call(mr, key)).toBe(true);
    }
  });

  it('missing translation falls back to English, never a raw key', () => {
    const partial = { en, hi: {}, mr: {} };
    expect(translate('hi', 'common.save', undefined, partial)).toBe('Save');
    expect(translate('mr', 'camera.capture', undefined, partial))
      .toBe('Capture photo');
  });

  it('unknown locale normalizes to English default', () => {
    expect(normalizeLocale('fr')).toBe('en');
    expect(normalizeLocale(undefined)).toBe('en');
    expect(normalizeLocale('mr')).toBe('mr');
  });

  it('interpolates params and leaves unknown placeholders intact', () => {
    expect(translate('hi', 'checklist.done', { done: 3, total: 20 }))
      .toBe('3/20 पूरे');
    expect(translate('en', 'checklist.done', { done: 3 }))
      .toBe('3/{total} done');
  });

  it('OK/NG tokens stay visible in every language', () => {
    for (const locale of ['en', 'hi', 'mr'] as const) {
      expect(translate(locale, 'result.okWord')).toContain('OK');
      expect(translate(locale, 'result.ngWord')).toContain('NG');
    }
  });

  it('status labels localize; unknown codes pass through unchanged', () => {
    expect(statusLabelI18n('mr', 'UNDER_REVIEW')).toBe('तपासणीत आहे');
    expect(statusLabelI18n('hi', 'APPROVED')).toBe('स्वीकृत');
    expect(statusLabelI18n('hi', 'SOME_FUTURE_STATUS'))
      .toBe('SOME_FUTURE_STATUS');
  });
});

describe('checkpoint label resolution by canonical code', () => {
  const placeholder = {
    checkpoint_id: 'cp-1', code: 'CP-01',
    label: 'Checkpoint CP-01 [QE TO CONFIGURE]',
  };
  const configured = {
    checkpoint_id: 'cp-2', code: 'CP-02',
    label: 'Surface scratch check',
    instruction: 'Inspect under white light',
  };
  const translations = {
    'cp-2': {
      checkpoint_id: 'cp-2', checkpoint_code: 'CP-02', language: 'hi',
      label: 'सतह खरोंच जाँच', instruction: 'सफ़ेद रोशनी में देखें',
      acceptance_criteria: null, is_reviewed: true,
      has_translation: true, english_label: 'Surface scratch check',
    },
  };

  it('detects seeded placeholder labels', () => {
    expect(isPlaceholderLabel(placeholder.label)).toBe(true);
    expect(isPlaceholderLabel(configured.label)).toBe(false);
  });

  it('placeholder shows localized text with canonical code', () => {
    expect(checkpointLabel('hi', placeholder)).toContain('CP-01');
    expect(checkpointLabel('hi', placeholder)).toContain('जाँच बिंदु');
    expect(checkpointLabel('mr', placeholder)).toContain('तपासणी बिंदू');
    expect(checkpointInstruction('mr', placeholder)).toContain('Quality');
  });

  it('Quality-managed backend translation wins', () => {
    expect(checkpointLabel('hi', configured, translations))
      .toBe('सतह खरोंच जाँच');
    expect(checkpointInstruction('hi', configured, translations))
      .toBe('सफ़ेद रोशनी में देखें');
  });

  it('configured English label is never invented into hi/mr', () => {
    // No Marathi translation row -> canonical English verbatim.
    expect(checkpointLabel('mr', configured, translations))
      .toBe('Surface scratch check');
    expect(checkpointLabel('hi', configured, null))
      .toBe('Surface scratch check');
    expect(checkpointInstruction('mr', configured, null))
      .toBe('Inspect under white light');
  });

  it('English always shows canonical label', () => {
    expect(checkpointLabel('en', configured, translations))
      .toBe('Surface scratch check');
  });
});

describe('locale switching preserves inspection state', () => {
  it('draft/results are returned unmodified (same reference)', () => {
    const draft = {
      localId: 'd1', serverId: 's1',
      results: {
        'cp-1': { checkpoint_id: 'cp-1', result_value: 'NG', remark: 'खरोंच' },
        'cp-2': { checkpoint_id: 'cp-2', result_value: 'OK' },
      },
      checkpoints: [{ checkpoint_id: 'cp-1', code: 'CP-01', label: 'x' }],
    };
    const snapshot = JSON.parse(JSON.stringify(draft));
    for (const next of ['hi', 'mr', 'en'] as const) {
      const switched = switchLocalePreservingDraft(draft, next);
      expect(switched.locale).toBe(next);
      expect(switched.draft).toBe(draft); // same object, untouched
    }
    expect(draft).toEqual(snapshot); // results identical after switches
  });
});

describe('voice transcript flow (mocked recognition)', () => {
  const mockRecognizer = (finalText: string): SpeechRecognizer => ({
    kind: 'native',
    isAvailable: () => true,
    start: (_lang, handlers) => {
      handlers.onInterim('पृष्ठभागावर');
      handlers.onFinal(finalText);
      handlers.onEnd();
    },
    stop: () => undefined,
  });

  it('listen -> interim -> final -> edit -> save payload verbatim', () => {
    setSpeechRecognizerForTest(mockRecognizer('पृष्ठभागावर ओरखडा आहे'));
    const rec = getSpeechRecognizer();
    expect(rec.isAvailable()).toBe(true);

    let state = initialVoiceState('mr');
    state = voiceReducer(state, { type: 'startListening' });
    expect(state.phase).toBe('listening');
    rec.start('mr', {
      onInterim: (text) => { state = voiceReducer(state, { type: 'interim', text }); },
      onFinal: (text) => { state = voiceReducer(state, { type: 'final', text }); },
      onError: () => undefined,
      onEnd: () => { state = voiceReducer(state, { type: 'stopListening' }); },
    });
    expect(state.phase).toBe('review');
    expect(state.transcript).toBe('पृष्ठभागावर ओरखडा आहे');
    expect(state.source).toBe('VOICE');
    expect(canSave(state)).toBe(true);

    // Inspector corrects before save; text saved exactly as reviewed.
    state = voiceReducer(state, { type: 'edit', text: 'पृष्ठभागावर खोल ओरखडा आहे.' });
    const payload = voiceRemarkPayload(state, 'cp-1', 'mut-1');
    expect(payload).toMatchObject({
      checkpoint_id: 'cp-1',
      transcript: 'पृष्ठभागावर खोल ओरखडा आहे.',
      language_code: 'mr', source: 'VOICE', client_mutation_id: 'mut-1',
    });
    state = voiceReducer(state, { type: 'saveStarted' });
    expect(state.phase).toBe('saving');
    state = voiceReducer(state, { type: 'saved' });
    expect(state.phase).toBe('saved');
    setSpeechRecognizerForTest(null);
  });

  it('recognition unavailable -> manual entry still saves', () => {
    let state = initialVoiceState('hi');
    state = voiceReducer(state, { type: 'startListening' });
    state = voiceReducer(state,
      { type: 'recognitionError', errorCode: 'unavailable' });
    expect(state.phase).toBe('error');
    expect(state.errorCode).toBe('unavailable');
    state = voiceReducer(state, { type: 'edit', text: 'हाथ से लिखा remark' });
    expect(state.phase).toBe('review');
    expect(state.source).toBe('MANUAL');
    expect(canSave(state)).toBe(true);
  });

  it('switching speaking language preserves transcript; retry appends', () => {
    let state = initialVoiceState('en');
    state = voiceReducer(state, { type: 'edit', text: 'scratch near edge' });
    state = voiceReducer(state, { type: 'setLanguage', language: 'hi' });
    expect(state.transcript).toBe('scratch near edge');
    state = voiceReducer(state, { type: 'startListening' });
    state = voiceReducer(state, { type: 'final', text: 'और गड़गड़ाहट भी' });
    expect(state.transcript).toBe('scratch near edge और गड़गड़ाहट भी');
  });

  it('blank transcript cannot save', () => {
    const state = initialVoiceState('en');
    expect(canSave(state)).toBe(false);
    expect(voiceReducer(state, { type: 'saveStarted' }).phase).toBe('idle');
  });
});

describe('offline voice-remark queue', () => {
  const item = (id: string, serverId: string | null = 'srv-1'): QueuedVoiceRemark => ({
    clientMutationId: id, inspectionLocalId: 'local-1',
    inspectionServerId: serverId, checkpointId: 'cp-1',
    checkpointCode: 'CP-01', transcript: 'ओरखडा', language: 'mr',
    source: 'VOICE', attempts: 0, createdAt: 1,
  });

  it('enqueue dedupes by clientMutationId', () => {
    const q = enqueueVoiceRemark(enqueueVoiceRemark([], item('a')), item('a'));
    expect(q).toHaveLength(1);
  });

  it('drain sends FIFO and removes sent items', async () => {
    const sent: string[] = [];
    const { queue, sent: count } = await drainVoiceQueue(
      [item('a'), item('b')],
      async (i) => { sent.push(i.clientMutationId); },
      () => 'srv-1');
    expect(sent).toEqual(['a', 'b']);
    expect(count).toBe(2);
    expect(queue).toHaveLength(0);
  });

  it('drain stops at first failure, keeps items queued with attempts', async () => {
    const { queue, sent } = await drainVoiceQueue(
      [item('a'), item('b')],
      async () => { throw new Error('offline'); },
      () => 'srv-1');
    expect(sent).toBe(0);
    expect(queue).toHaveLength(2);
    expect(queue[0].attempts).toBe(1);
    expect(queue[0].lastError).toBe('offline');
  });

  it('items without a server inspection id stay queued, not dropped', async () => {
    const { queue, sent } = await drainVoiceQueue(
      [item('a', null)],
      async () => { throw new Error('must not be called'); },
      () => null);
    expect(sent).toBe(0);
    expect(queue).toHaveLength(1);
    // Once the draft gets a server id, the same item drains.
    const second = await drainVoiceQueue(
      queue, async () => undefined, () => 'srv-9');
    expect(second.sent).toBe(1);
    expect(second.queue).toHaveLength(0);
  });
});
