/**
 * Mobile Voice-to-AI (Advanced AI V2 slice) — 3 steps:
 *   1. Listening: SVG waveform, EN/हिन्दी/मराठी toggle, local-mic
 *      pill, 64dp mic orb. Speech is recognized by the existing
 *      src/voice recognizer contract (on-device where the build
 *      provides it); this app never records, stores or uploads audio.
 *      On web the browser vendor may process audio online (Chrome) —
 *      the copy says so wherever the recognizer kind is 'web'.
 *   2. Transcript Confirm: editable verbatim text. ONLY the confirmed
 *      transcript text is sent, via the existing aiApi chat call —
 *      no raw audio ever leaves the device from this app.
 *   3. Streaming Reply: CopilotSheet answer pattern (DRAFT ribbon,
 *      [SRC-n] chips, verified sources, thumbs feedback) with a
 *      Stop Stream button that aborts reply consumption and discards
 *      the late reply (api.ts buffers SSE; see aiApi.askCopilot).
 * Mic permission denied / no recognizer -> calm fallback card with
 * text input, never a red error. All labels via i18n EN/HI/MR.
 * Session state is local only: closing/unmounting wipes transcript
 * and reply, and a logout/clear-chat epoch wipe closes the modal —
 * same ephemeral rule as Copilot history.
 */
import React, { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import {
  ActivityIndicator, KeyboardAvoidingView, Modal, Platform, Pressable,
  ScrollView, Text, TextInput, View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Rect } from 'react-native-svg';
import { useApp } from '../lib/store';
import { C, FONT, R, S } from '../theme';
import { Icon } from '../components/icons';
import { keyboardBehavior, WEB_NO_OUTLINE } from '../lib/layout';
import type { Locale, TranslationKey } from '../i18n';
import { getSpeechRecognizer } from '../voice/recognizer';
import { initialVoiceState, voiceReducer } from '../voice/transcript';
import {
  AiContext, AiErrorKind, AiMessage, AI_MAX_QUESTION_CHARS,
  aiSessionEpoch, appendAiMessage, askCopilot, citationSegments,
  classifyAiError, isAiAbortError, sendAiFeedback, subscribeAiSession,
} from './aiApi';

type VoiceStep = 'listen' | 'confirm' | 'reply';
type ReplyStatus = 'idle' | 'streaming' | 'done' | 'stopped' | 'error';

const LANG_OPTIONS: { code: Locale; labelKey: TranslationKey }[] = [
  { code: 'en', labelKey: 'ai.voiceLangEn' },
  { code: 'hi', labelKey: 'ai.voiceLangHi' },
  { code: 'mr', labelKey: 'ai.voiceLangMr' },
];
const WAVE_BARS = 24;

function DraftPill() {
  const { t } = useApp();
  return (
    <View style={{
      backgroundColor: C.amberBg, borderWidth: 1, borderStyle: 'dashed',
      borderColor: C.amber, borderRadius: R.pill,
      paddingHorizontal: 9, paddingVertical: 3,
    }}>
      <Text style={{
        color: C.amberDark, fontSize: 11, fontFamily: FONT.semibold,
        fontWeight: '600', letterSpacing: 0.5,
      }}>{t('ai.draft')}</Text>
    </View>
  );
}

/** Same citation-chip rendering as CopilotSheet's AnswerText. */
function AnswerText({ message }: { message: AiMessage }) {
  return (
    <Text style={{ color: C.text, fontSize: 14.5, lineHeight: 21, fontFamily: FONT.body }}>
      {citationSegments(message.text).map((seg, i) => (seg.tag ? (
        <Text key={i} style={{
          color: C.primaryDeep, backgroundColor: C.primaryTint,
          fontFamily: FONT.monoSemibold, fontSize: 12,
        }}>{` ${seg.text} `}</Text>
      ) : (
        <Text key={i}>{seg.text}</Text>
      )))}
    </Text>
  );
}

/** Decorative listening waveform (SVG bars, no audio data involved). */
function Waveform({ active, tick, interimChars }: {
  active: boolean; tick: number; interimChars: number;
}) {
  const boost = Math.min(interimChars, 40) / 40;
  return (
    <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
      style={{ alignItems: 'center' }}>
      <Svg width={WAVE_BARS * 9} height={56}>
        {Array.from({ length: WAVE_BARS }, (_, i) => {
          const wave = active
            ? 0.35 + 0.65 * Math.abs(Math.sin(tick / 3 + i * 0.7)) * (0.6 + boost * 0.4)
            : 0.18 + 0.1 * Math.abs(Math.sin(i * 0.7));
          const h = Math.max(4, Math.round(48 * wave));
          return (
            <Rect key={i} x={i * 9 + 2} y={(56 - h) / 2} width={5} height={h}
              rx={2.5} fill={active ? C.primaryDeep : C.border} />
          );
        })}
      </Svg>
    </View>
  );
}

export function VoiceAskModal({ visible, onClose, context, onAiDisabled }: {
  visible: boolean;
  onClose: () => void;
  context?: AiContext;
  /** Server said AI_DISABLED mid-ask: parent hides entry + sheet. */
  onAiDisabled?: () => void;
}) {
  const { t, lang } = useApp();
  const insets = useSafeAreaInsets();
  const [step, setStep] = useState<VoiceStep>('listen');
  const [voice, dispatch] = useReducer(voiceReducer, lang, initialVoiceState);
  const [noSpeech, setNoSpeech] = useState(false);
  const [replyStatus, setReplyStatus] = useState<ReplyStatus>('idle');
  const [reply, setReply] = useState<AiMessage | null>(null);
  const [errorKind, setErrorKind] = useState<AiErrorKind | null>(null);
  // Same pending/sent/error machine as CopilotSheet: "Thanks" only
  // after the server confirms — never on tap.
  const [feedback, setFeedback] =
    useState<'pending' | 'sent' | 'error' | null>(null);
  const [tick, setTick] = useState(0);
  const recognizerRef = useRef(getSpeechRecognizer());
  const abortRef = useRef<AbortController | null>(null);
  const finalRef = useRef(false);
  const errorRef = useRef(false);
  const voiceRef = useRef(voice);
  voiceRef.current = voice;
  const visibleRef = useRef(visible);
  visibleRef.current = visible;
  const available = recognizerRef.current.isAvailable();
  const listening = voice.phase === 'listening';
  const fallback = !available || voice.phase === 'error';

  const resetAll = useCallback(() => {
    recognizerRef.current.stop();
    abortRef.current?.abort();
    abortRef.current = null;
    finalRef.current = false; errorRef.current = false;
    dispatch({ type: 'reset', language: lang });
    setStep('listen'); setNoSpeech(false);
    setReplyStatus('idle'); setReply(null);
    setErrorKind(null); setFeedback(null);
  }, [lang]);

  const startListening = useCallback((language: Locale) => {
    if (!recognizerRef.current.isAvailable()) {
      errorRef.current = true;
      dispatch({ type: 'recognitionError', errorCode: 'unavailable' });
      return;
    }
    finalRef.current = false; errorRef.current = false;
    setNoSpeech(false);
    dispatch({ type: 'startListening' });
    recognizerRef.current.start(language, {
      onInterim: (text) => dispatch({ type: 'interim', text }),
      onFinal: (text) => {
        finalRef.current = true;
        dispatch({ type: 'final', text });
        if (text.trim()) setStep('confirm');
        else setNoSpeech(true);
      },
      onError: (code) => {
        errorRef.current = true;
        dispatch({ type: 'recognitionError', errorCode: code });
      },
      onEnd: () => {
        // Error/final already decided the next state; a bare end with
        // neither means silence — calm no-speech note, stay on listen.
        if (finalRef.current || errorRef.current) return;
        dispatch({ type: 'stopListening' });
        if (!voiceRef.current.transcript.trim()) setNoSpeech(true);
      },
    });
  }, []);

  // Open: fresh session + auto-listen (user just tapped the mic
  // trigger, intent is clear). Close/unmount: wipe everything.
  useEffect(() => {
    if (visible) {
      resetAll();
      if (recognizerRef.current.isAvailable()) startListening(lang);
      else dispatch({ type: 'recognitionError', errorCode: 'unavailable' });
    } else {
      resetAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);
  useEffect(() => () => {
    recognizerRef.current.stop();
    abortRef.current?.abort();
  }, []);
  // Logout / clear-chat wipes the AI session epoch: close + wipe so
  // no transcript or reply survives into the next operator's session.
  useEffect(() => {
    const epoch = aiSessionEpoch();
    return subscribeAiSession(() => {
      if (visibleRef.current && aiSessionEpoch() !== epoch) {
        resetAll();
        onClose();
      }
    });
  }, [onClose, resetAll, visible]);
  // Waveform pulse while listening.
  useEffect(() => {
    if (!listening) return undefined;
    const id = setInterval(() => setTick((v) => v + 1), 120);
    return () => clearInterval(id);
  }, [listening]);

  const stopListening = useCallback(() => {
    const interim = voiceRef.current.interim.trim();
    recognizerRef.current.stop();
    if (interim) {
      finalRef.current = true;
      dispatch({ type: 'final', text: interim });
      setStep('confirm');
    } else {
      dispatch({ type: 'stopListening' });
      if (!voiceRef.current.transcript.trim()) setNoSpeech(true);
    }
  }, []);

  const selectLanguage = useCallback((language: Locale) => {
    dispatch({ type: 'setLanguage', language });
    if (voiceRef.current.phase === 'listening') {
      recognizerRef.current.stop();
      startListening(language);
    }
  }, [startListening]);

  const speakAgain = useCallback(() => {
    dispatch({ type: 'reset', language: voiceRef.current.language });
    setReplyStatus('idle'); setReply(null); setFeedback(null);
    if (!recognizerRef.current.isAvailable()) {
      // Typed-only device: "ask another" goes straight to typing.
      setStep('confirm');
      return;
    }
    setStep('listen');
    startListening(voiceRef.current.language);
  }, [startListening]);

  const ask = useCallback(async () => {
    const question = voiceRef.current.transcript.trim();
    if (!question || replyStatus === 'streaming') return;
    setStep('reply'); setReplyStatus('streaming');
    setErrorKind(null); setFeedback(null); setReply(null);
    const epoch = aiSessionEpoch();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      // Transcript TEXT only — the recognizer's audio never reaches
      // this call (buildAiChatBody has no audio field by construction).
      const r = await askCopilot({
        message: question, language: voiceRef.current.language,
        context, signal: ctrl.signal,
      });
      if (epoch !== aiSessionEpoch()) return; // wiped mid-ask
      appendAiMessage({ role: 'user', text: question });
      const msg = appendAiMessage({
        role: 'assistant',
        text: r.answer ? r.answer : t('ai.noEvidence'),
        citations: r.citations, refused: r.refused || !r.answer,
        interactionId: r.interactionId, model: r.model,
      });
      setReply(msg); setReplyStatus('done');
    } catch (e) {
      if (epoch !== aiSessionEpoch()) return;
      if (isAiAbortError(e)) { setReplyStatus('stopped'); return; }
      const { kind } = classifyAiError(e);
      if (kind === 'disabled') { onAiDisabled?.(); onClose(); return; }
      setErrorKind(kind); setReplyStatus('error');
    } finally {
      if (abortRef.current === ctrl) abortRef.current = null;
    }
  }, [context, onAiDisabled, onClose, replyStatus, t]);

  const giveFeedback = useCallback(async (rating: 'up' | 'down') => {
    if (!reply?.interactionId || feedback === 'pending'
      || feedback === 'sent') return;
    const epoch = aiSessionEpoch();
    setFeedback('pending');
    try {
      await sendAiFeedback(reply.interactionId, rating);
      if (epoch !== aiSessionEpoch()) return;
      setFeedback('sent');
    } catch {
      // Stale reply (backend restarted -> 404) or offline: never a
      // false thank-you. Buttons return with honest copy to retry.
      if (epoch !== aiSessionEpoch()) return;
      setFeedback('error');
    }
  }, [feedback, reply]);

  const contextLine = context?.machine_code || context?.part_number
    ? t('ai.contextLine', {
      machine: context?.machine_code ?? '—',
      part: context?.part_number ?? '—',
      rev: context?.revision_code ?? '—',
    }) : null;
  const steps: { key: VoiceStep; label: string }[] = [
    { key: 'listen', label: t('ai.voiceStepListen') },
    { key: 'confirm', label: t('ai.voiceStepConfirm') },
    { key: 'reply', label: t('ai.voiceStepReply') },
  ];
  const fallbackBody = voice.errorCode === 'permission'
    ? t('ai.voicePermissionBody')
    : voice.errorCode === 'recognition'
      ? t('ai.voiceErrorBody') : t('ai.voiceUnavailableBody');
  const errorBody = errorKind === 'offline' ? t('ai.offlineBody')
    : errorKind === 'unavailable' ? t('ai.unavailableBody')
      : errorKind === 'timeout' ? t('ai.timeoutBody')
        : errorKind === 'auth' || errorKind === 'forbidden'
          ? t('ai.authBody')
          : errorKind === 'rate_limited' ? t('ai.rateLimited')
            : t('ai.genericError');

  const primaryBtn = (label: string, onPress: () => void, disabled = false) => (
    <Pressable accessibilityRole="button" accessibilityLabel={label}
      accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 56, alignSelf: 'stretch', borderRadius: R.pill,
        backgroundColor: C.primary, flexDirection: 'row', gap: S.sm,
        alignItems: 'center', justifyContent: 'center',
        paddingHorizontal: S.md, opacity: disabled ? 0.45 : pressed ? 0.85 : 1,
      })}>
      <Text style={{
        color: C.onPrimary, fontSize: 15, fontFamily: FONT.heading, fontWeight: '700',
      }}>{label}</Text>
      <Icon name="arrowRight" size={19} color={C.onPrimary} />
    </Pressable>
  );
  const secondaryBtn = (label: string, onPress: () => void) => (
    <Pressable accessibilityRole="button" accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 52, alignSelf: 'stretch', borderRadius: R.pill,
        backgroundColor: C.surfaceMuted, borderWidth: 1, borderColor: C.border,
        alignItems: 'center', justifyContent: 'center',
        paddingHorizontal: S.md, opacity: pressed ? 0.85 : 1,
      })}>
      <Text style={{
        color: C.text, fontSize: 15, fontFamily: FONT.semibold, fontWeight: '600',
      }}>{label}</Text>
    </Pressable>
  );

  return (
    <Modal visible={visible} transparent animationType="slide"
      onRequestClose={onClose} accessibilityViewIsModal>
      <View style={{ flex: 1, justifyContent: 'flex-end' }}>
        <Pressable accessible={false} accessibilityRole="button"
          accessibilityLabel={t('ai.voiceClose')} onPress={onClose}
          style={{
            position: 'absolute', top: 0, left: 0, right: 0, bottom: 0,
            backgroundColor: C.overlayBg,
          }} />
        <View accessibilityViewIsModal
          style={{
            backgroundColor: C.bg, borderTopLeftRadius: R.hero,
            borderTopRightRadius: R.hero, borderTopWidth: 2,
            borderTopColor: C.primary, maxHeight: '92%',
            paddingBottom: Math.max(insets.bottom, S.sm),
          }}>
          <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)}
            style={{ flexShrink: 1, maxHeight: '100%' }}>
            <View style={{
              alignSelf: 'center', width: 44, height: 5, borderRadius: R.pill,
              backgroundColor: C.border, marginTop: 10,
            }} />
            <View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                <View style={{
                  width: 38, height: 38, borderRadius: R.ctrl,
                  backgroundColor: C.primaryTint, alignItems: 'center',
                  justifyContent: 'center',
                }}>
                  <Icon name="mic" size={20} color={C.primaryDeep} />
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text accessibilityRole="header" style={{
                    color: C.text, fontSize: 17, fontFamily: FONT.heading,
                    fontWeight: '700', lineHeight: 21,
                  }} numberOfLines={1}>{t('ai.voiceTitle')}</Text>
                  <Text style={{ color: C.muted, fontSize: 12, lineHeight: 16 }} numberOfLines={1}>
                    {contextLine ?? t('ai.localAssistant')}
                  </Text>
                </View>
                <DraftPill />
                <Pressable accessibilityRole="button"
                  accessibilityLabel={t('ai.voiceClose')} onPress={onClose}
                  style={({ pressed }) => ({
                    width: 48, height: 48, borderRadius: R.pill,
                    alignItems: 'center', justifyContent: 'center',
                    backgroundColor: pressed ? C.surfaceMuted : C.card,
                    borderWidth: 1, borderColor: C.border,
                  })}>
                  <Icon name="x" size={19} color={C.text} />
                </Pressable>
              </View>
              <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }}>
                {steps.map((s) => {
                  const active = step === s.key;
                  return (
                    <View key={s.key} style={{
                      flex: 1, minHeight: 44, borderRadius: R.pill,
                      alignItems: 'center', justifyContent: 'center',
                      paddingHorizontal: 6,
                      backgroundColor: active ? C.primary : C.card,
                      borderWidth: 1, borderColor: active ? C.primary : C.border,
                    }}>
                      <Text numberOfLines={1} style={{
                        color: active ? C.onPrimary : C.muted, fontSize: 12.5,
                        fontFamily: FONT.semibold, fontWeight: '600',
                      }}>{s.label}</Text>
                    </View>
                  );
                })}
              </View>
            </View>

            <ScrollView scrollEnabled keyboardShouldPersistTaps="handled"
              style={{ flexShrink: 1 }}
              contentContainerStyle={{
                paddingHorizontal: S.md, paddingTop: S.md, paddingBottom: S.md,
              }}>
              {step === 'listen' ? (
                <>
                  <View style={{ flexDirection: 'row', gap: S.sm }}>
                    {LANG_OPTIONS.map(({ code, labelKey }) => {
                      const selected = voice.language === code;
                      return (
                        <Pressable key={code} accessibilityRole="radio"
                          accessibilityLabel={t('ai.voiceLangA11y', { language: t(labelKey) })}
                          accessibilityState={{ selected }}
                          onPress={() => selectLanguage(code)}
                          style={({ pressed }) => ({
                            flex: 1, minHeight: 52, borderRadius: R.pill,
                            alignItems: 'center', justifyContent: 'center',
                            paddingHorizontal: 4, flexDirection: 'row', gap: 5,
                            backgroundColor: selected ? C.primary : C.card,
                            borderWidth: 1,
                            borderColor: selected ? C.primary : C.border,
                            opacity: pressed ? 0.85 : 1,
                          })}>
                          {selected
                            ? <Icon name="check" size={14} color={C.onPrimary} /> : null}
                          <Text numberOfLines={1} style={{
                            color: selected ? C.onPrimary : C.muted, fontSize: 13.5,
                            fontFamily: FONT.semibold, fontWeight: '600',
                          }}>{t(labelKey)}</Text>
                        </Pressable>
                      );
                    })}
                  </View>

                  <View style={{
                    flexDirection: 'row', alignItems: 'center', gap: 6,
                    alignSelf: 'center', minHeight: 44, marginTop: S.md,
                    paddingHorizontal: 14, borderRadius: R.pill,
                    backgroundColor: C.primaryTint, borderWidth: 1,
                    borderColor: C.border,
                  }}>
                    <Icon name="lock" size={14} color={C.primaryDeep} />
                    <Text style={{
                      color: C.text, fontSize: 12, fontFamily: FONT.monoSemibold,
                      letterSpacing: 0.4, flexShrink: 1, textAlign: 'center',
                    }}>{recognizerRef.current.kind === 'web'
                      ? t('ai.voiceWebMicNote') : t('ai.voiceLocalMic')}</Text>
                  </View>

                  {fallback ? (
                    <View style={{
                      backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
                      borderColor: C.border, padding: S.lg, marginTop: S.md,
                      alignItems: 'center',
                    }}>
                      <View style={{
                        width: 56, height: 56, borderRadius: R.ctrl,
                        backgroundColor: C.surfaceMuted, alignItems: 'center',
                        justifyContent: 'center', marginBottom: S.md,
                      }}>
                        <Icon name="keyboard" size={26} color={C.muted} />
                      </View>
                      <Text accessibilityRole="header" style={{
                        color: C.text, fontSize: 17, fontFamily: FONT.heading,
                        fontWeight: '700', textAlign: 'center', lineHeight: 22,
                      }}>{t('ai.voiceFallbackTitle')}</Text>
                      <Text style={{
                        color: C.muted, fontSize: 13.5, lineHeight: 20,
                        textAlign: 'center', marginTop: 6,
                      }}>{fallbackBody}</Text>
                      <View style={{ alignSelf: 'stretch', marginTop: S.md, gap: S.sm }}>
                        {primaryBtn(t('ai.voiceTypeInstead'), () => setStep('confirm'))}
                        {available
                          ? secondaryBtn(t('ai.voiceTryMicAgain'),
                            () => startListening(voice.language)) : null}
                      </View>
                    </View>
                  ) : (
                    <View style={{ alignItems: 'center', marginTop: S.lg }}>
                      <Waveform active={listening} tick={tick}
                        interimChars={voice.interim.length} />
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={listening
                          ? t('ai.voiceStopA11y') : t('ai.voiceStartA11y')}
                        accessibilityState={{ busy: listening }}
                        onPress={() => (listening
                          ? stopListening() : startListening(voice.language))}
                        style={({ pressed }) => ({
                          width: 64, height: 64, borderRadius: R.pill,
                          backgroundColor: C.primary, alignItems: 'center',
                          justifyContent: 'center', marginTop: S.md,
                          borderWidth: listening ? 3 : 1,
                          borderColor: listening ? C.primaryDeep : C.primary,
                          opacity: pressed ? 0.85 : 1,
                        })}>
                        <Icon name="mic" size={28} color={C.onPrimary} />
                      </Pressable>
                      <Text accessibilityLiveRegion="polite" style={{
                        color: C.text, fontSize: 15, fontFamily: FONT.heading,
                        fontWeight: '700', marginTop: S.md, textAlign: 'center',
                      }}>{listening ? t('ai.voiceListening') : t('ai.voiceTapToSpeak')}</Text>
                      <Text style={{
                        color: C.muted, fontSize: 13, lineHeight: 19,
                        marginTop: 4, textAlign: 'center',
                      }}>{recognizerRef.current.kind === 'web'
                        ? t('ai.voiceListeningHintWeb')
                        : t('ai.voiceListeningHint')}</Text>
                      {voice.interim ? (
                        <View style={{
                          alignSelf: 'stretch', marginTop: S.md,
                          backgroundColor: C.card, borderRadius: R.card,
                          borderWidth: 1, borderColor: C.border, padding: S.md,
                        }}>
                          <Text style={{
                            color: C.muted, fontSize: 11.5, letterSpacing: 0.6,
                            fontFamily: FONT.semibold, fontWeight: '600',
                          }}>{t('ai.voiceInterim')}</Text>
                          <Text style={{
                            color: C.text, fontSize: 15, lineHeight: 21, marginTop: 4,
                          }}>{voice.interim}</Text>
                        </View>
                      ) : null}
                      {noSpeech && !listening ? (
                        <Text accessibilityLiveRegion="polite" style={{
                          color: C.amberDark, fontSize: 13.5, lineHeight: 19,
                          marginTop: S.md, textAlign: 'center',
                        }}>{t('ai.voiceNoSpeech')}</Text>
                      ) : null}
                      <View style={{ alignSelf: 'stretch', marginTop: S.md }}>
                        {secondaryBtn(t('ai.voiceTypeInstead'), () => {
                          recognizerRef.current.stop();
                          setStep('confirm');
                        })}
                      </View>
                    </View>
                  )}
                </>
              ) : step === 'confirm' ? (
                <>
                  <Text accessibilityRole="header" style={{
                    color: C.text, fontSize: 17, fontFamily: FONT.heading,
                    fontWeight: '700', lineHeight: 22,
                  }}>{t('ai.voiceConfirmTitle')}</Text>
                  <Text style={{
                    color: C.muted, fontSize: 13.5, lineHeight: 20, marginTop: 4,
                  }}>{recognizerRef.current.kind === 'web'
                    ? t('ai.voiceConfirmHintWeb')
                    : t('ai.voiceConfirmHint')}</Text>
                  <Text style={{
                    color: C.muted, fontSize: 12, letterSpacing: 0.6,
                    fontFamily: FONT.semibold, fontWeight: '600',
                    marginTop: S.md, marginBottom: 6,
                  }}>{t('ai.voiceTranscriptLabel')}</Text>
                  <TextInput accessibilityLabel={t('ai.voiceTranscriptLabel')}
                    value={voice.transcript}
                    onChangeText={(text) => dispatch({ type: 'edit', text })}
                    placeholder={t('ai.voiceTranscriptPlaceholder')}
                    placeholderTextColor={C.faint} multiline
                    maxLength={AI_MAX_QUESTION_CHARS}
                    autoFocus={!voice.transcript}
                    style={[{
                      minHeight: 120, maxHeight: 200, borderWidth: 1,
                      textAlignVertical: 'top', borderRadius: R.card,
                      paddingHorizontal: 16, paddingVertical: 14,
                      borderColor: C.border, backgroundColor: C.inputBg,
                      color: C.text, fontSize: 16, lineHeight: 23,
                    }, WEB_NO_OUTLINE]} />
                  <View style={{
                    flexDirection: 'row', alignItems: 'center', gap: 6,
                    marginTop: S.md,
                  }}>
                    <Icon name="lock" size={14} color={C.primaryDeep} />
                    <Text style={{
                      color: C.muted, fontSize: 12.5, lineHeight: 17, flex: 1,
                    }}>{contextLine
                      ? `${t('ai.voiceContextLocked')} · ${contextLine}`
                      : t('ai.voiceContextLocked')}</Text>
                  </View>
                  <View style={{ marginTop: S.lg, gap: S.sm }}>
                    {primaryBtn(t('ai.voiceAskCopilot'), ask, !voice.transcript.trim())}
                    {available
                      ? secondaryBtn(t('ai.voiceSpeakAgain'), speakAgain) : null}
                  </View>
                </>
              ) : (
                <>
                  <View style={{
                    alignSelf: 'flex-end', maxWidth: '86%',
                    backgroundColor: C.surfaceMuted, borderRadius: R.card,
                    borderWidth: 1, borderColor: C.border,
                    paddingHorizontal: 14, paddingVertical: 10,
                  }}>
                    <Text style={{ color: C.text, fontSize: 14.5, lineHeight: 20 }}>
                      {voice.transcript.trim()}
                    </Text>
                  </View>
                  {replyStatus === 'streaming' ? (
                    <View style={{ marginTop: S.md, gap: S.md }}>
                      <View style={{
                        flexDirection: 'row', alignItems: 'center', gap: S.sm,
                        paddingHorizontal: 4,
                      }}>
                        <ActivityIndicator color={C.primaryDeep} />
                        <Text accessibilityLiveRegion="polite" style={{
                          color: C.muted, fontSize: 13.5, flex: 1, lineHeight: 19,
                        }}>{t('ai.voiceStreaming')}</Text>
                        <DraftPill />
                      </View>
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={t('ai.voiceStopStream')}
                        onPress={() => abortRef.current?.abort()}
                        style={({ pressed }) => ({
                          minHeight: 52, alignSelf: 'stretch', borderRadius: R.pill,
                          backgroundColor: C.card, borderWidth: 1,
                          borderColor: C.amber, flexDirection: 'row', gap: S.sm,
                          alignItems: 'center', justifyContent: 'center',
                          paddingHorizontal: S.md, opacity: pressed ? 0.85 : 1,
                        })}>
                        <Icon name="x" size={17} color={C.amberDark} />
                        <Text style={{
                          color: C.text, fontSize: 15, fontFamily: FONT.semibold,
                          fontWeight: '600',
                        }}>{t('ai.voiceStopStream')}</Text>
                      </Pressable>
                    </View>
                  ) : replyStatus === 'done' && reply ? (
                    <>
                      <View style={{
                        backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
                        borderStyle: reply.refused ? 'dashed' : 'solid',
                        borderColor: reply.refused ? C.amber : C.border,
                        padding: S.md, marginTop: S.sm,
                      }}>
                        <View style={{
                          flexDirection: 'row', alignItems: 'center',
                          gap: S.sm, marginBottom: 6, flexWrap: 'wrap',
                        }}>
                          <Text style={{
                            color: C.primaryDeep, fontSize: 11, letterSpacing: 0.8,
                            fontFamily: FONT.monoSemibold,
                          }}>{reply.model
                            ? t('ai.modelLine', { model: reply.model })
                            : t('ai.voiceReplyTitle')}</Text>
                          <DraftPill />
                        </View>
                        {reply.refused ? (
                          <Text style={{
                            color: C.amberDark, fontSize: 13,
                            fontFamily: FONT.heading, fontWeight: '700', marginBottom: 4,
                          }}>{t('ai.refusedTitle')}</Text>
                        ) : null}
                        <AnswerText message={reply} />
                        {reply.citations && reply.citations.length > 0 ? (
                          <View style={{ marginTop: S.sm, gap: 6 }}>
                            <Text style={{
                              color: C.muted, fontSize: 11.5, letterSpacing: 0.6,
                              fontFamily: FONT.semibold, fontWeight: '600',
                            }}>{t('ai.verifiedSources', { count: reply.citations.length })}</Text>
                            {reply.citations.map((c) => (
                              <View key={c.tag} style={{
                                flexDirection: 'row', gap: S.sm, alignItems: 'center',
                                backgroundColor: C.surfaceMuted, borderRadius: R.ctrl,
                                borderWidth: 1, borderColor: C.border,
                                paddingHorizontal: 10, paddingVertical: 8,
                              }}>
                                <Text style={{
                                  color: C.primaryDeep, fontFamily: FONT.monoSemibold,
                                  fontSize: 11.5,
                                }}>{`[${c.tag}]`}</Text>
                                <Text style={{
                                  color: C.text, fontSize: 13, flex: 1, lineHeight: 18,
                                }} numberOfLines={2}>
                                  {c.title}
                                  {c.revisionCode
                                    ? ` · ${t('ai.sourceRev', { rev: c.revisionCode })}` : ''}
                                  {c.sectionRef ? ` · ${c.sectionRef}` : ''}
                                </Text>
                              </View>
                            ))}
                          </View>
                        ) : null}
                        <View style={{
                          flexDirection: 'row', alignItems: 'center',
                          gap: S.sm, marginTop: S.sm, flexWrap: 'wrap',
                        }}>
                          <Text style={{
                            color: C.amberDark, fontSize: 12.5, lineHeight: 17,
                            flex: 1, minWidth: 160,
                          }}>{t('ai.humanDecision')}</Text>
                          {reply.interactionId ? (feedback === 'sent' ? (
                            <Text accessibilityLiveRegion="polite"
                              style={{ color: C.muted, fontSize: 12.5 }}>
                              {t('ai.feedbackThanks')}
                            </Text>
                          ) : (
                            <>
                              {feedback === 'error' ? (
                                <Text accessibilityLiveRegion="polite" style={{
                                  color: C.amberDark, fontSize: 12.5,
                                  lineHeight: 17, flexBasis: '100%',
                                }}>{t('ai.feedbackFailed')}</Text>
                              ) : null}
                              <Pressable accessibilityRole="button"
                                accessibilityLabel={t('ai.helpful')}
                                accessibilityState={{
                                  disabled: feedback === 'pending',
                                }}
                                disabled={feedback === 'pending'}
                                onPress={() => giveFeedback('up')}
                                style={({ pressed }) => ({
                                  minHeight: 48, minWidth: 48, paddingHorizontal: 12,
                                  borderRadius: R.pill, borderWidth: 1,
                                  borderColor: C.border, backgroundColor: C.surfaceMuted,
                                  flexDirection: 'row', alignItems: 'center', gap: 5,
                                  opacity: feedback === 'pending'
                                    ? 0.55 : pressed ? 0.8 : 1,
                                })}>
                                <Icon name="check" size={15} color={C.okDark} />
                                <Text style={{ color: C.text, fontSize: 12.5 }}>
                                  {t('ai.helpful')}
                                </Text>
                              </Pressable>
                              <Pressable accessibilityRole="button"
                                accessibilityLabel={t('ai.notHelpful')}
                                accessibilityState={{
                                  disabled: feedback === 'pending',
                                }}
                                disabled={feedback === 'pending'}
                                onPress={() => giveFeedback('down')}
                                style={({ pressed }) => ({
                                  minHeight: 48, minWidth: 48, paddingHorizontal: 12,
                                  borderRadius: R.pill, borderWidth: 1,
                                  borderColor: C.border, backgroundColor: C.surfaceMuted,
                                  flexDirection: 'row', alignItems: 'center', gap: 5,
                                  opacity: feedback === 'pending'
                                    ? 0.55 : pressed ? 0.8 : 1,
                                })}>
                                <Icon name="x" size={15} color={C.muted} />
                                <Text style={{ color: C.text, fontSize: 12.5 }}>
                                  {t('ai.notHelpful')}
                                </Text>
                              </Pressable>
                            </>
                          )) : null}
                        </View>
                      </View>
                      <View style={{ marginTop: S.lg, gap: S.sm }}>
                        {secondaryBtn(t('ai.voiceAskAnother'), speakAgain)}
                        {primaryBtn(t('ai.voiceDone'), onClose)}
                      </View>
                    </>
                  ) : (
                    <View style={{
                      backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
                      borderColor: C.border, padding: S.lg, marginTop: S.md,
                    }}>
                      <Text accessibilityLiveRegion="polite" style={{
                        color: C.muted, fontSize: 13.5, lineHeight: 20,
                      }}>{replyStatus === 'stopped'
                        ? t('ai.voiceStopped') : errorBody}</Text>
                      <View style={{ marginTop: S.md, gap: S.sm }}>
                        {primaryBtn(t('ai.voiceAskCopilot'), ask)}
                        {secondaryBtn(t('ai.voiceBackToTranscript'),
                          () => setStep('confirm'))}
                      </View>
                    </View>
                  )}
                </>
              )}
            </ScrollView>
          </KeyboardAvoidingView>
        </View>
      </View>
    </Modal>
  );
}
