/**
 * Voice remark panel for one NG checkpoint.
 * Mic -> speech-to-text (en/hi/mr) -> editable transcript -> review ->
 * save. Manual typing is always available; recognition failure or an
 * unavailable native module never blocks the remark. Saving writes the
 * transcript into the draft checkpoint remark immediately (offline-safe)
 * and posts/queues the voice-remark record via the store. No audio is
 * recorded, stored or uploaded — transcript only.
 */
import React, { useEffect, useReducer, useRef } from 'react';
import { Pressable, Text, View } from 'react-native';
import { LOCALE_OPTIONS, Locale, translate } from '../i18n';
import { useApp } from '../lib/store';
import { getSpeechRecognizer } from '../voice/recognizer';
import {
  canSave, initialVoiceState, voiceReducer,
} from '../voice/transcript';
import { C, FONT, S } from '../theme';
import { Card, Field, GhostButton, PrimaryButton } from './ui';
import { Icon } from './icons';

export function VoiceRemarkPanel({
  checkpointId, checkpointCode, initialTranscript, autoStart,
  onSaved,
}: {
  checkpointId: string;
  checkpointCode: string;
  initialTranscript?: string;
  autoStart?: boolean;
  /** Called with the reviewed transcript so the caller can write it
   * into the draft checkpoint remark. */
  onSaved: (transcript: string, language: Locale) => void;
}) {
  const { lang, t, draft, saveVoiceRemark } = useApp();
  const [state, dispatch] = useReducer(
    voiceReducer,
    undefined as unknown as Locale,
    () => ({
      ...initialVoiceState(lang),
      transcript: initialTranscript ?? '',
      phase: initialTranscript ? 'review' as const : 'idle' as const,
    }),
  );
  const recognizerRef = useRef(getSpeechRecognizer());
  const available = recognizerRef.current.isAvailable();

  const start = () => {
    dispatch({ type: 'startListening' });
    recognizerRef.current.start(state.language, {
      onInterim: (text) => dispatch({ type: 'interim', text }),
      onFinal: (text) => dispatch({ type: 'final', text }),
      onError: (code) => dispatch({ type: 'recognitionError', errorCode: code }),
      onEnd: () => dispatch({ type: 'stopListening' }),
    });
  };
  const stop = () => {
    recognizerRef.current.stop();
    dispatch({ type: 'stopListening' });
  };
  useEffect(() => () => recognizerRef.current.stop(), []);
  const autoStarted = useRef(false);
  useEffect(() => {
    if (autoStart && available && !autoStarted.current) {
      autoStarted.current = true;
      start();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, available]);

  const save = async () => {
    if (!canSave(state) || !draft) return;
    dispatch({ type: 'saveStarted' });
    // Draft remark first: NG gate satisfied even fully offline.
    onSaved(state.transcript, state.language);
    try {
      const result = await saveVoiceRemark({
        inspectionLocalId: draft.localId,
        inspectionServerId: draft.serverId ?? null,
        checkpointId, checkpointCode,
        transcript: state.transcript, language: state.language,
        source: state.source,
      });
      dispatch({ type: result === 'saved' ? 'saved' : 'queuedOffline' });
    } catch {
      dispatch({ type: 'saveFailed' });
    }
  };

  const errorText = state.errorCode === 'unavailable' ? t('voice.unavailable')
    : state.errorCode === 'permission' ? t('voice.permissionDenied')
    : state.errorCode === 'recognition' ? t('voice.error')
    : state.errorCode === 'save' ? t('checklist.saveFailed') : null;

  return (
    <Card style={{ marginTop: S.md, borderColor: C.ng + '55' }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
        <Icon name="mic" size={20} color={C.ngDark} />
        <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, flex: 1 }}>
          {t('voice.title')} · {checkpointCode}
        </Text>
      </View>

      <Text style={{ color: C.muted, fontFamily: FONT.medium, fontWeight: '500', fontSize: 12, marginTop: S.md, marginBottom: 6, letterSpacing: 0.6 }}>
        {t('voice.language').toUpperCase()}
      </Text>
      <View style={{ flexDirection: 'row', gap: S.sm }}>
        {LOCALE_OPTIONS.map(({ code, labelKey }) => {
          const selected = state.language === code;
          return (
            <Pressable key={code} accessibilityRole="radio"
              accessibilityLabel={translate(code as Locale, labelKey)}
              accessibilityState={{ selected }}
              onPress={() => dispatch({ type: 'setLanguage', language: code as Locale })}
              style={{
                flex: 1, minHeight: 48, borderRadius: 14, alignItems: 'center',
                justifyContent: 'center', paddingHorizontal: 4, flexDirection: 'row', gap: 5,
                backgroundColor: selected ? C.primary : C.surfaceMuted,
                borderWidth: 1, borderColor: selected ? C.primaryDeep : C.border,
              }}>
              {selected ? <Icon name="check" size={13} color={C.onPrimary} /> : null}
              <Text style={{ color: selected ? C.onPrimary : C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, textAlign: 'center' }}>
                {translate(code as Locale, labelKey)}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {available ? (
        <View style={{ marginTop: S.md }}>
          {state.phase === 'listening' ? (
            <PrimaryButton title={t('voice.stop')} icon="mic" danger onPress={stop} />
          ) : (
            <GhostButton
              title={state.errorCode ? t('voice.retry') : state.transcript ? t('voice.start') : t('voice.record')}
              icon="mic" onPress={start} />
          )}
        </View>
      ) : (
        <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.md, lineHeight: 20 }}>
          {t('voice.unavailable')}
        </Text>
      )}
      {state.phase === 'listening' ? (
        <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm }}>
          {t('voice.listening')}{state.interim ? ` — ${state.interim}` : ''}
        </Text>
      ) : null}
      {errorText && state.phase === 'error' ? (
        <Text style={{ color: C.ngDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm, lineHeight: 20 }}>
          {errorText}
        </Text>
      ) : null}

      <View style={{ marginTop: S.md }}>
        <Field label={t('voice.transcriptLabel')} value={state.transcript}
          onChangeText={(text: string) => dispatch({ type: 'edit', text })}
          placeholder={t('checkpoint.remarkNgPlaceholder')} multiline />
      </View>
      <Text style={{ color: C.muted, fontSize: 12, lineHeight: 17 }}>
        {t('voice.review')} {t('voice.manualAlways')}{' '}
        {recognizerRef.current.kind === 'web'
          ? t('voice.privacyWeb') : t('voice.privacy')}
      </Text>

      <View style={{ marginTop: S.md }}>
        <PrimaryButton title={t('voice.saveRemark')} icon="check"
          onPress={save} disabled={!canSave(state)}
          loading={state.phase === 'saving'} />
      </View>
      {state.phase === 'saved' ? (
        <Text style={{ color: C.okDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm }}>
          {t('voice.saved')}
        </Text>
      ) : null}
      {state.phase === 'queued' ? (
        <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', marginTop: S.sm }}>
          {t('voice.queuedOffline')}
        </Text>
      ) : null}
    </Card>
  );
}
