/**
 * Mobile Shop-Floor Copilot — blueprint p.06 phone 1 (Obsidian Quick
 * Ask) + phone 3 (calm offline). Bottom sheet over the checklist,
 * context locked to machine/part/revision, quick chips, cited DRAFT
 * answers, human-decision warning. Every label reads from i18n
 * (EN/HI/MR) — zero hardcoded strings. Tokens: R.hero sheet,
 * R.card cards, R.ctrl controls, lime fill always black text,
 * touch targets >= 44dp, KeyboardAvoidingView + scrollEnabled sheet
 * (gloved hands / Android keypad). History is ephemeral (aiApi
 * session store, wiped on logout). Entry hides itself when the
 * server reports AI_ENABLED=0 — zero dead buttons. The mic trigger
 * in the input row (VoiceAskModal, transcript-text-only) shows only
 * when AI is enabled (shouldShowVoiceTrigger).
 */
import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  ActivityIndicator, KeyboardAvoidingView, Modal, Platform, Pressable,
  ScrollView, Text, TextInput, View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFocusEffect } from 'expo-router';
import { useApp } from '../lib/store';
import { C, FONT, R, S, getActiveThemeMode } from '../theme';
import { Icon } from '../components/icons';
import { keyboardBehavior, WEB_NO_OUTLINE } from '../lib/layout';
import {
  AiCitation, AiContext, AiHealthState, AiMessage, appendAiMessage, askCopilot,
  citationSegments, classifyAiError, copilotChipPrompts, fetchAiHealth,
  getAiSessionMessages,
  AI_MAX_QUESTION_CHARS, aiSessionEpoch, isAiAbortError, sendAiFeedback,
  shouldShowCopilotEntry, shouldShowVoiceTrigger, subscribeAiSession,
  wipeAiSession,
} from './aiApi';
import { getSpeechRecognizer } from '../voice/recognizer';
import { VoiceAskModal } from './VoiceAskModal';

// Duplicate-sheet guard: Home banner + checklist pill (or a
// frozen navigation screen) must never stack two AI sheets.
let activeSheetId: string | null = null;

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

function AnswerText({ message }: { message: AiMessage }) {
  return (
    <Text style={{ color: C.text, fontSize: 14.5, lineHeight: 21, fontFamily: FONT.body }}>
      {citationSegments(message.text).map((seg, i) => (seg.tag ? (
        <Text key={i}>{' '}<Text style={{
          color: C.primaryDeep, backgroundColor: C.primaryTint,
          fontFamily: FONT.monoSemibold, fontSize: 12,
        }}>{seg.text}</Text></Text>
      ) : (
        <Text key={i}>{seg.text}</Text>
      )))}
    </Text>
  );
}

export function CopilotSheet({ visible, onClose, context }: {
  visible: boolean;
  onClose: () => void;
  context?: AiContext;
}) {
  const { t, lang } = useApp();
  const insets = useSafeAreaInsets();
  const [health, setHealth] = useState<AiHealthState>({ kind: 'loading' });
  const [messages, setMessages] = useState<AiMessage[]>(getAiSessionMessages());
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  // Evidence-first: verified sources stream in ~1 s, before the
  // CPU model finishes drafting — shown immediately, replaced by
  // the final answer card on done.
  const [liveSources, setLiveSources] = useState<AiCitation[]>([]);
  const [errorKind, setErrorKind] =
    useState<'rate_limited' | 'timeout' | 'error' | null>(null);
  const [stopped, setStopped] = useState(false);
  const [feedback, setFeedback] = useState<Record<string, 'pending' | 'sent' | 'error'>>({});
  const [voiceOpen, setVoiceOpen] = useState(false);
  const scrollRef = useRef<ScrollView>(null);
  const inputRef = useRef<TextInput>(null);
  const busyRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const sheetId = useId();
  const [isActiveSheet, setIsActiveSheet] = useState(false);
  useEffect(() => {
    if (!visible) { setIsActiveSheet(false); return undefined; }
    if (activeSheetId && activeSheetId !== sheetId) {
      onClose();  // another sheet already owns the screen
      return undefined;
    }
    activeSheetId = sheetId;
    setIsActiveSheet(true);
    return () => {
      if (activeSheetId === sheetId) activeSheetId = null;
      setIsActiveSheet(false);
    };
  }, [visible, sheetId, onClose]);

  useEffect(() => subscribeAiSession(() => setMessages([...getAiSessionMessages()])), []);
  useEffect(() => {
    if (!visible) return;
    let alive = true;
    fetchAiHealth().then((h) => { if (alive) setHealth(h); });
    return () => { alive = false; };
  }, [visible]);
  // AI switched off server-side while open: close cleanly, no dead sheet.
  useEffect(() => { if (visible && health.kind === 'disabled') onClose(); },
    [visible, health.kind, onClose]);
  useEffect(() => {
    if (visible) {
      const id = setTimeout(() => scrollRef.current?.scrollToEnd({ animated: false }), 60);
      return () => clearTimeout(id);
    }
    return undefined;
  }, [visible, messages.length, busy]);

  const retryHealth = useCallback(async () => {
    setHealth({ kind: 'loading' });
    setHealth(await fetchAiHealth(true));
  }, []);

  const ask = useCallback(async (raw: string) => {
    const question = raw.trim();
    if (!question || busyRef.current) return;
    busyRef.current = true; setBusy(true); setErrorKind(null);
    setStopped(false); setLiveSources([]);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const epoch = aiSessionEpoch();
    appendAiMessage({ role: 'user', text: question });
    setInput('');
    // On failure the question stays as its chat bubble (the record
    // of what was asked) and is NOT restored into the input — that
    // duplicated it in both places at once.
    try {
      const reply = await askCopilot({
        message: question, language: lang, context, signal: ctrl.signal,
        onSources: (citations) => {
          if (epoch === aiSessionEpoch()) setLiveSources(citations);
        },
      });
      // Logout / clear-chat during the request wiped the session:
      // the late reply must not resurrect history.
      if (epoch !== aiSessionEpoch()) return;
      appendAiMessage({
        role: 'assistant',
        text: reply.answer ? reply.answer : t('ai.noEvidence'),
        citations: reply.citations, refused: reply.refused || !reply.answer,
        interactionId: reply.interactionId, model: reply.model,
      });
    } catch (e) {
      if (epoch !== aiSessionEpoch()) return;
      // Stop pressed during the buffered wait: honest stopped
      // state, and no partial/late reply is ever appended as an
      // answer (askCopilot discards it on abort).
      if (isAiAbortError(e)) { setStopped(true); return; }
      const { kind, code } = classifyAiError(e);
      if (kind === 'disabled') { setHealth({ kind: 'disabled' }); }
      else if (kind === 'offline') { setHealth({ kind: 'offline', code }); }
      else if (kind === 'unavailable') { setHealth({ kind: 'unavailable', code }); }
      else if (kind === 'auth' || kind === 'forbidden') {
        setHealth({ kind: 'auth', code });
      }
      // Timeout stays inline (not the offline sheet): the question
      // bubble and chat context stay visible for an immediate retry.
      else if (kind === 'timeout') { setErrorKind('timeout'); }
      else { setErrorKind(kind === 'rate_limited' ? kind : 'error'); }
    } finally {
      if (abortRef.current === ctrl) abortRef.current = null;
      busyRef.current = false; setBusy(false); setLiveSources([]);
    }
  }, [context, lang, t]);

  const giveFeedback = useCallback(async (m: AiMessage, rating: 'up' | 'down') => {
    if (!m.interactionId || feedback[m.id] === 'pending' || feedback[m.id] === 'sent') return;
    const epoch = aiSessionEpoch();
    setFeedback((f) => ({ ...f, [m.id]: 'pending' }));
    try {
      await sendAiFeedback(m.interactionId, rating);
      if (epoch !== aiSessionEpoch()) return;
      setFeedback((f) => ({ ...f, [m.id]: 'sent' }));
    } catch {
      // Stale reply (e.g. backend restarted on another DB -> 404) or
      // offline: never show a false thank-you. Revert to the buttons
      // with an honest warning so the operator can ask again / retry.
      if (epoch !== aiSessionEpoch()) return;
      setFeedback((f) => ({ ...f, [m.id]: 'error' }));
    }
  }, [feedback]);

  // Context-free prompts on Home (no locked context): never send a
  // literal "—" placeholder as if it were a checkpoint/part code.
  const chipPrompts = copilotChipPrompts(context, t);
  const chips = [
    { key: 'sop', icon: 'clipboard' as const, label: t('ai.chipSop'), prompt: chipPrompts.sop },
    { key: 'past', icon: 'history' as const, label: t('ai.chipPastDefect'), prompt: chipPrompts.past },
    { key: 'gauge', icon: 'gauge' as const, label: t('ai.chipGauge'), prompt: chipPrompts.gauge },
  ];
  const contextLine = context?.machine_code || context?.part_number
    ? t('ai.contextLine', {
      machine: context?.machine_code ?? '—',
      part: context?.part_number ?? '—',
      rev: context?.revision_code ?? '—',
    }) : null;
  const calm = health.kind === 'offline' || health.kind === 'unavailable'
    || health.kind === 'auth';
  // Chips stay disabled while health is still loading too — tapping
  // one before we know AI is up would fire a doomed request.
  const chipsDisabled = busy || calm || health.kind === 'loading';
  // Refusal recovery: restore the question that produced this card
  // into the composer (never auto-send — the operator edits first).
  const editQuestion = (idx: number) => {
    const prev = [...messages.slice(0, idx)].reverse()
      .find((x) => x.role === 'user');
    if (prev) setInput(prev.text);
    inputRef.current?.focus();
  };
  const askShorter = () => {
    setInput(t('ai.askShorterHint'));
    inputRef.current?.focus();
  };

  return (
    <>
    <Modal visible={visible && isActiveSheet} transparent animationType="slide"
      onRequestClose={onClose} accessibilityViewIsModal>
      <View style={{ flex: 1, justifyContent: 'flex-end' }}>
        <Pressable accessible={false} accessibilityRole="button"
          accessibilityLabel={t('ai.close')} onPress={onClose}
          style={{
            position: 'absolute', top: 0, left: 0, right: 0, bottom: 0,
            backgroundColor: C.overlayBg,
          }} />
        <View accessibilityViewIsModal
          style={{
            backgroundColor: C.bg, borderTopLeftRadius: R.hero,
            borderTopRightRadius: R.hero, borderTopWidth: 1,
            borderTopColor: C.border, maxHeight: '92%',
            paddingBottom: !calm && health.kind !== 'loading'
              ? 0 : Math.max(insets.bottom, S.sm),
          }}>
          <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)}
            style={{ flexShrink: 1, maxHeight: '100%' }}>
            <View style={{
              alignSelf: 'center', width: 44, height: 5, borderRadius: R.pill,
              backgroundColor: getActiveThemeMode() === 'daylight' ? '#C5CBC3' : '#4A4F4A', marginTop: 10,
            }} />
            <View style={{ paddingHorizontal: S.md, paddingTop: S.sm }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                <View style={{
                  width: 38, height: 38, borderRadius: R.ctrl,
                  backgroundColor: C.primaryTint, alignItems: 'center',
                  justifyContent: 'center',
                }}>
                  <Icon name="intelligence" size={20} color={C.primaryDeep} />
                </View>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
                    <Text accessibilityRole="header" style={{
                      color: C.text, fontSize: 17, fontFamily: FONT.heading,
                      fontWeight: '700', lineHeight: 21, flexShrink: 1,
                    }} numberOfLines={2}>{t('ai.title')}</Text>
                    <DraftPill />
                  </View>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}>
                    {health.kind === 'enabled' ? (
                      <View style={{
                        width: 6, height: 6, borderRadius: R.pill,
                        backgroundColor: C.ok, flexShrink: 0,
                      }} />
                    ) : null}
                    <Text style={{ color: C.muted, fontSize: 12, lineHeight: 16, flexShrink: 1 }} numberOfLines={1}>
                      {contextLine ?? t('ai.localAssistant')}
                      {health.kind === 'enabled' && health.indexedDocs !== undefined
                        ? ` · ${t('ai.currentDocs', { count: health.indexedDocs })}` : ''}
                    </Text>
                  </View>
                </View>
                {messages.length > 0 ? (
                  <Pressable accessibilityRole="button" accessibilityLabel={t('ai.clearChat')}
                    onPress={() => {
                      abortRef.current?.abort();
                      busyRef.current = false; setBusy(false);
                      setLiveSources([]);
                      wipeAiSession(); setFeedback({});
                      setErrorKind(null); setInput('');
                      setStopped(false);
                    }}
                    style={({ pressed }) => ({
                      width: 48, height: 48, borderRadius: R.pill,
                      alignItems: 'center', justifyContent: 'center',
                      backgroundColor: pressed ? C.surfaceMuted : C.card,
                      borderWidth: 1, borderColor: C.border,
                    })}>
                    <Icon name="trash" size={18} color={C.muted} />
                  </Pressable>
                ) : null}
                <Pressable accessibilityRole="button" accessibilityLabel={t('ai.close')}
                  onPress={onClose}
                  style={({ pressed }) => ({
                    width: 48, height: 48, borderRadius: R.pill,
                    alignItems: 'center', justifyContent: 'center',
                    backgroundColor: pressed ? C.surfaceMuted : C.card,
                    borderWidth: 1, borderColor: C.border,
                  })}>
                  <Icon name="x" size={19} color={C.text} />
                </Pressable>
              </View>

              <ScrollView horizontal showsHorizontalScrollIndicator={false}
                style={{ marginTop: S.md }}
                contentContainerStyle={{ flexDirection: 'row', gap: S.sm, paddingRight: S.md }}>
                {chips.map((chip) => (
                  <Pressable key={chip.key} accessibilityRole="button"
                    accessibilityLabel={chip.label}
                    accessibilityState={{ disabled: chipsDisabled }}
                    disabled={chipsDisabled} onPress={() => ask(chip.prompt)}
                    style={({ pressed }) => ({
                      minHeight: 48, justifyContent: 'center', maxWidth: '100%',
                      paddingHorizontal: 14, borderRadius: R.pill,
                      flexDirection: 'row', alignItems: 'center', gap: 6,
                      backgroundColor: pressed ? C.surfaceMuted : C.card,
                      borderWidth: 1, borderColor: C.border,
                      opacity: chipsDisabled ? 0.5 : 1,
                    })}>
                    <Icon name={chip.icon} size={15} color={C.neutralIcon} />
                    <Text style={{
                      flexShrink: 1,
                      color: C.text, fontSize: 13,
                      fontFamily: FONT.semibold, fontWeight: '600',
                    }}>{chip.label}</Text>
                  </Pressable>
                ))}
              </ScrollView>
              {/* Sticky separation: messages scroll under this hairline,
                  never clipping hard against the quick chips. */}
              <View style={{
                height: 1, backgroundColor: C.border,
                marginTop: S.md, marginHorizontal: -S.md,
              }} />
            </View>

            <ScrollView ref={scrollRef} scrollEnabled
              style={{ flexShrink: 1 }}
              keyboardShouldPersistTaps="handled"
              contentContainerStyle={{
                paddingHorizontal: S.md, paddingTop: S.md, paddingBottom: S.sm,
              }}>
              {health.kind === 'loading' ? (
                <View style={{ alignItems: 'center', paddingVertical: S.lg, gap: S.sm }}>
                  <ActivityIndicator color={C.primaryDeep} />
                  <Text accessibilityLiveRegion="polite"
                    style={{ color: C.muted, fontSize: 13.5 }}>{t('ai.connecting')}</Text>
                </View>
              ) : calm && messages.length === 0 ? (
                <View style={{
                  backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
                  borderColor: C.border, padding: S.lg, alignItems: 'center',
                }}>
                  <View style={{
                    width: 56, height: 56, borderRadius: R.ctrl,
                    backgroundColor: C.surfaceMuted, alignItems: 'center',
                    justifyContent: 'center', marginBottom: S.md,
                  }}>
                    <Icon name={health.kind === 'auth' ? 'lock' : 'wifiOff'}
                      size={26} color={C.muted} />
                  </View>
                  <Text accessibilityRole="header" style={{
                    color: C.text, fontSize: 17, fontFamily: FONT.heading,
                    fontWeight: '700', textAlign: 'center', lineHeight: 22,
                  }}>{health.kind === 'offline' ? t('ai.offlineTitle')
                    : health.kind === 'auth' ? t('ai.authTitle')
                      : t('ai.unavailableTitle')}</Text>
                  <Text style={{
                    color: C.muted, fontSize: 13.5, lineHeight: 20,
                    textAlign: 'center', marginTop: 6,
                  }}>{health.kind === 'offline' ? t('ai.offlineBody')
                    : health.kind === 'auth' ? t('ai.authBody')
                      : t('ai.unavailableBody')}</Text>
                  <Text style={{
                    color: C.faint, fontSize: 11.5, fontFamily: FONT.mono,
                    marginTop: S.md, textAlign: 'center',
                  }}>{t('ai.statusLine', { code: health.code })}</Text>
                  {health.kind !== 'auth' ? (
                  <Pressable accessibilityRole="button" accessibilityLabel={t('ai.retry')}
                    onPress={retryHealth}
                    style={({ pressed }) => ({
                      minHeight: 52, alignSelf: 'stretch', marginTop: S.md,
                      borderRadius: R.pill, backgroundColor: C.primary,
                      alignItems: 'center', justifyContent: 'center',
                      opacity: pressed ? 0.85 : 1,
                    })}>
                    <Text style={{
                      color: C.onPrimary, fontSize: 15, fontFamily: FONT.heading,
                      fontWeight: '700',
                    }}>{t('ai.retry')}</Text>
                  </Pressable>
                  ) : null}
                  <Pressable accessibilityRole="button"
                    accessibilityLabel={t('ai.backToChecklist')} onPress={onClose}
                    style={({ pressed }) => ({
                      minHeight: 52, alignSelf: 'stretch', marginTop: S.sm,
                      borderRadius: R.pill, backgroundColor: C.surfaceMuted,
                      borderWidth: 1, borderColor: C.border,
                      alignItems: 'center', justifyContent: 'center',
                      opacity: pressed ? 0.85 : 1,
                    })}>
                    <Text style={{
                      color: C.text, fontSize: 15, fontFamily: FONT.semibold,
                      fontWeight: '600',
                    }}>{t('ai.backToChecklist')}</Text>
                  </Pressable>
                </View>
              ) : (
                <>
                  {!contextLine ? (
                    <View style={{
                      alignSelf: 'center', flexDirection: 'row',
                      alignItems: 'center', gap: 5,
                      backgroundColor: C.surfaceMuted, borderWidth: 1,
                      borderColor: C.border, borderRadius: R.pill,
                      paddingHorizontal: 10, paddingVertical: 4,
                    }}>
                      <Icon name="info" size={12} color={C.faint} />
                      <Text style={{ color: C.muted, fontSize: 11.5, lineHeight: 15 }}>
                        {t('ai.scopeAll')}
                      </Text>
                    </View>
                  ) : null}
                  {messages.length === 0 && !busy ? (
                    <View style={{
                      backgroundColor: C.card, borderRadius: R.card, borderWidth: 1,
                      borderColor: C.border, padding: S.md,
                    }}>
                      <Text style={{
                        color: C.text, fontSize: 15, fontFamily: FONT.heading,
                        fontWeight: '700', lineHeight: 20,
                      }}>{t('ai.emptyTitle')}</Text>
                      <Text style={{ color: C.muted, fontSize: 13.5, lineHeight: 20, marginTop: 4 }}>
                        {t('ai.emptyHint')}
                      </Text>
                    </View>
                  ) : null}
                  {messages.map((m, mi) => (m.role === 'user' ? (
                    <View key={m.id} style={{
                      alignSelf: 'flex-end', maxWidth: '86%',
                      alignItems: 'flex-end', marginTop: S.sm,
                    }}>
                      <View style={{
                        backgroundColor: getActiveThemeMode() === 'daylight' ? '#121412' : C.card2,
                        borderTopLeftRadius: 18, borderTopRightRadius: 18,
                        borderBottomLeftRadius: 18, borderBottomRightRadius: 5,
                        borderWidth: 1, borderColor: C.border,
                        paddingHorizontal: 14, paddingVertical: 10,
                      }}>
                        <Text style={{ color: '#FFFFFF', fontSize: 14.5, lineHeight: 20 }}>{m.text}</Text>
                      </View>
                      {m.createdAt ? (
                        <Text style={{
                          color: C.faint, fontSize: 10.5, lineHeight: 14,
                          marginTop: 3, fontFamily: FONT.mono,
                        }}>{new Date(m.createdAt).toLocaleTimeString([], {
                          hour: '2-digit', minute: '2-digit',
                        })}</Text>
                      ) : null}
                    </View>
                  ) : (
                    <View key={m.id} style={{
                      backgroundColor: m.refused
                        ? (getActiveThemeMode() === 'daylight' ? '#FFFBF2' : C.amberBg)
                        : C.card,
                      borderRadius: R.card, borderWidth: 1,
                      borderStyle: m.refused ? 'dashed' : 'solid',
                      borderColor: m.refused ? C.amber : C.border,
                      padding: S.md, marginTop: S.sm,
                    }}>
                      {m.refused ? (
                        <>
                          <View style={{
                            flexDirection: 'row', alignItems: 'center',
                            gap: S.sm, marginBottom: 6,
                          }}>
                            <View style={{
                              width: 26, height: 26, borderRadius: 8,
                              backgroundColor: C.amberBg, alignItems: 'center',
                              justifyContent: 'center', flexShrink: 0,
                            }}>
                              <Icon name="alertTriangle" size={15} color={C.amberDark} />
                            </View>
                            <Text style={{
                              color: C.amberDark, fontSize: 13.5, flex: 1, minWidth: 0,
                              fontFamily: FONT.heading, fontWeight: '700',
                            }} numberOfLines={1}>{t('ai.refusedTitle')}</Text>
                            <View style={{
                              borderWidth: 1, borderColor: C.border,
                              borderRadius: R.pill, paddingHorizontal: 8,
                              paddingVertical: 2, flexShrink: 0,
                            }}>
                              <Text style={{
                                color: C.muted, fontSize: 10.5,
                                fontFamily: FONT.mono,
                              }} numberOfLines={1}>{m.model
                                ?? (health.kind === 'enabled' ? health.model : undefined)
                                ?? t('ai.title')}</Text>
                            </View>
                          </View>
                          <Text style={{
                            color: C.text, fontSize: 14, lineHeight: 20,
                            fontFamily: FONT.body,
                          }}>{m.text && m.text.length > 20
                            ? m.text : t('ai.refusedBody')}</Text>
                          <View style={{
                            flexDirection: 'row', flexWrap: 'wrap',
                            gap: S.sm, marginTop: S.sm,
                          }}>
                            <Pressable accessibilityRole="button"
                              accessibilityLabel={t('ai.editQuestion')}
                              disabled={busy} onPress={() => editQuestion(mi)}
                              style={({ pressed }) => ({
                                minHeight: 48, paddingHorizontal: 14,
                                borderRadius: R.pill, borderWidth: 1,
                                borderColor: C.border, backgroundColor: C.card,
                                flexDirection: 'row', alignItems: 'center', gap: 6,
                                opacity: busy ? 0.5 : pressed ? 0.8 : 1,
                              })}>
                              <Icon name="pencil" size={14} color={C.neutralIcon} />
                              <Text style={{
                                color: C.text, fontSize: 13,
                                fontFamily: FONT.semibold, fontWeight: '600',
                              }}>{t('ai.editQuestion')}</Text>
                            </Pressable>
                            <Pressable accessibilityRole="button"
                              accessibilityLabel={t('ai.askShorter')}
                              disabled={busy} onPress={askShorter}
                              style={({ pressed }) => ({
                                minHeight: 48, paddingHorizontal: 14,
                                borderRadius: R.pill, borderWidth: 1,
                                borderColor: C.border, backgroundColor: C.card,
                                flexDirection: 'row', alignItems: 'center', gap: 6,
                                opacity: busy ? 0.5 : pressed ? 0.8 : 1,
                              })}>
                              <Icon name="template" size={14} color={C.neutralIcon} />
                              <Text style={{
                                color: C.text, fontSize: 13,
                                fontFamily: FONT.semibold, fontWeight: '600',
                              }}>{t('ai.askShorter')}</Text>
                            </Pressable>
                          </View>
                        </>
                      ) : (
                        <>
                          <View style={{
                            flexDirection: 'row', alignItems: 'center',
                            gap: S.sm, marginBottom: 6, flexWrap: 'wrap',
                          }}>
                            <Text style={{
                              color: C.primaryDeep, fontSize: 11, letterSpacing: 0.8,
                              fontFamily: FONT.monoSemibold, flex: 1, minWidth: 0,
                            }} numberOfLines={1}>{m.model ? t('ai.modelLine', { model: m.model }) : t('ai.title')}</Text>
                            {m.citations && m.citations.length > 0 ? (
                              <Text style={{
                                color: C.muted, fontSize: 11.5, fontFamily: FONT.semibold,
                                fontWeight: '600', flexShrink: 0,
                              }}>{t(m.citations.length === 1 ? 'ai.sourceCount' : 'ai.sourceCountPlural',
                                { count: m.citations.length })}</Text>
                            ) : null}
                          </View>
                          <AnswerText message={m} />
                        </>
                      )}
                      {m.citations && m.citations.length > 0 ? (
                        <View style={{ marginTop: S.sm, gap: 6 }}>
                          <Text style={{
                            color: C.muted, fontSize: 11.5, letterSpacing: 0.6,
                            fontFamily: FONT.semibold, fontWeight: '600',
                          }}>{t('ai.verifiedSources', { count: m.citations.length })}</Text>
                          {m.citations.map((c) => (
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
                        flexDirection: 'row', alignItems: 'center', gap: 6,
                        marginTop: S.sm,
                      }}>
                        <Icon name="firewall" size={14} color={C.amberDark} />
                        <Text style={{
                          color: C.amberDark, fontSize: 12.5, lineHeight: 17,
                          flexShrink: 1,
                        }}>{t('ai.safetyCaption')}</Text>
                      </View>
                      {m.interactionId ? (feedback[m.id] === 'sent' ? (
                        <Text accessibilityLiveRegion="polite"
                          style={{ color: C.muted, fontSize: 12.5, marginTop: S.sm }}>
                          {t('ai.feedbackThanks')}
                        </Text>
                      ) : (
                        <>
                        {feedback[m.id] === 'error' ? (
                          <Text accessibilityLiveRegion="polite" style={{
                            color: C.amberDark, fontSize: 12.5, lineHeight: 17,
                            marginTop: S.sm,
                          }}>{t('ai.feedbackFailed')}</Text>
                        ) : null}
                        <View style={{
                          flexDirection: 'row', alignItems: 'center',
                          gap: S.sm, marginTop: S.sm,
                        }}>
                          <Text style={{
                            color: C.muted, fontSize: 12.5, flex: 1, minWidth: 0,
                          }} numberOfLines={1}>{t('ai.helpfulQ')}</Text>
                          <Pressable accessibilityRole="button"
                            accessibilityLabel={t('ai.helpful')}
                            disabled={feedback[m.id] === 'pending'}
                            hitSlop={4}
                            onPress={() => giveFeedback(m, 'up')}
                            style={({ pressed }) => ({
                              minHeight: 48, paddingHorizontal: 14,
                              borderRadius: R.pill, borderWidth: 1,
                              borderColor: C.border, backgroundColor: 'transparent',
                              flexDirection: 'row', alignItems: 'center',
                              justifyContent: 'center', gap: 5,
                              opacity: feedback[m.id] === 'pending' ? 0.55 : pressed ? 0.8 : 1,
                            })}>
                            <Icon name="check" size={14} color={C.okDark} />
                            <Text numberOfLines={1} style={{ color: C.text, fontSize: 13 }}>{t('ai.yes')}</Text>
                          </Pressable>
                          <Pressable accessibilityRole="button"
                            accessibilityLabel={t('ai.notHelpful')}
                            disabled={feedback[m.id] === 'pending'}
                            hitSlop={4}
                            onPress={() => giveFeedback(m, 'down')}
                            style={({ pressed }) => ({
                              minHeight: 48, paddingHorizontal: 14,
                              borderRadius: R.pill, borderWidth: 1,
                              borderColor: C.border, backgroundColor: 'transparent',
                              flexDirection: 'row', alignItems: 'center',
                              justifyContent: 'center', gap: 5,
                              opacity: feedback[m.id] === 'pending' ? 0.55 : pressed ? 0.8 : 1,
                            })}>
                            <Icon name="x" size={14} color={C.ngDark} />
                            <Text numberOfLines={1} style={{ color: C.text, fontSize: 13 }}>{t('ai.no')}</Text>
                          </Pressable>
                        </View>
                        </>
                      )) : null}
                    </View>
                  )))}
                  {busy ? (
                    <View style={{ marginTop: S.md, gap: S.md }}>
                      <View style={{
                        flexDirection: 'row', alignItems: 'center', gap: S.sm,
                        paddingHorizontal: 4,
                      }}>
                        <ActivityIndicator color={C.primaryDeep} />
                        <Text accessibilityLiveRegion="polite"
                          style={{ color: C.muted, fontSize: 13.5 }}>
                          {liveSources.length
                            ? t('ai.draftingFromSources')
                            : t('ai.searching')}</Text>
                      </View>
                      {liveSources.length ? (
                        <View style={{
                          backgroundColor: C.card, borderWidth: 1,
                          borderColor: C.border, borderRadius: R.ctrl,
                          padding: S.md, gap: 6,
                        }}>
                          <Text style={{
                            color: C.muted, fontSize: 12,
                            fontFamily: FONT.semibold, fontWeight: '600',
                          }}>{t('ai.verifiedSources', {
                            count: liveSources.length })}</Text>
                          {liveSources.map((c) => (
                            <Text key={c.tag} numberOfLines={1}
                              style={{ color: C.text, fontSize: 13.5 }}>
                              {`[${c.tag}] ${c.title}`}
                              {c.revisionCode
                                ? ` · ${t('ai.sourceRev', { rev: c.revisionCode })}`
                                : ''}
                            </Text>
                          ))}
                        </View>
                      ) : null}
                      <Pressable accessibilityRole="button"
                        accessibilityLabel={t('ai.stopAnswer')}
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
                        }}>{t('ai.stopAnswer')}</Text>
                      </Pressable>
                    </View>
                  ) : null}
                  {!busy && stopped ? (
                    <Text accessibilityLiveRegion="polite" style={{
                      color: C.amberDark, fontSize: 13.5, lineHeight: 19,
                      marginTop: S.md,
                    }}>{t('ai.stopped')}</Text>
                  ) : null}
                  {errorKind ? (<>
                    <Text accessibilityLiveRegion="polite" style={{
                      color: C.amberDark, fontSize: 13.5, lineHeight: 19,
                      marginTop: S.md,
                    }}>{errorKind === 'rate_limited' ? t('ai.rateLimited')
                      : errorKind === 'timeout' ? t('ai.timeoutBody')
                        : t('ai.genericError')}</Text>
                    <Pressable accessibilityRole="button"
                      accessibilityLabel={t('ai.editQuestion')}
                      onPress={() => editQuestion(messages.length)}
                      style={{ minHeight: 48, justifyContent: 'center' }}>
                      <Text style={{ color: C.primaryDeep, fontSize: 13.5,
                        fontFamily: FONT.semibold }}>{t('ai.editQuestion')}</Text>
                    </Pressable></>
                  ) : null}
                </>
              )}
            </ScrollView>

            {!calm && health.kind !== 'loading' ? (
              <View style={{
                backgroundColor: getActiveThemeMode() === 'daylight' ? '#FFFFFF' : C.card,
                borderTopWidth: 1, borderTopColor: C.border,
                paddingHorizontal: S.md, paddingTop: S.sm,
                paddingBottom: Math.max(insets.bottom, S.sm),
              }}>
              <View style={{
                flexDirection: 'row', alignItems: 'center', gap: S.sm,
              }}>
                {shouldShowVoiceTrigger(health) ? (
                  <Pressable accessibilityRole="button"
                    accessibilityLabel={getSpeechRecognizer().kind === 'web'
                      ? t('ai.voiceEntryA11yWeb') : t('ai.voiceEntryA11y')}
                    accessibilityState={{ disabled: busy, expanded: voiceOpen }}
                    disabled={busy} onPress={() => setVoiceOpen(true)}
                    style={({ pressed }) => ({
                      width: 52, height: 52, borderRadius: R.pill,
                      backgroundColor: C.primaryTint, borderWidth: 1,
                      borderColor: C.border, alignItems: 'center',
                      justifyContent: 'center',
                      opacity: busy ? 0.45 : pressed ? 0.8 : 1,
                    })}>
                    <Icon name="mic" size={22} color={C.primaryDeep} />
                  </Pressable>
                ) : null}
                <TextInput ref={inputRef} accessibilityLabel={t('ai.askPlaceholder')}
                  value={input} onChangeText={setInput}
                  placeholder={t('ai.askPlaceholder')}
                  placeholderTextColor={C.faint} multiline
                  returnKeyType="send" maxLength={AI_MAX_QUESTION_CHARS}
                  onSubmitEditing={() => ask(input)}
                  style={[{
                    flex: 1, minWidth: 0, minHeight: 52, maxHeight: 110, borderWidth: 1,
                    textAlignVertical: 'top',
                    borderRadius: R.pill, paddingHorizontal: 16,
                    paddingVertical: 12, borderColor: C.border,
                    backgroundColor: getActiveThemeMode() === 'daylight'
                      ? C.surfaceMuted : C.inputBg,
                    color: C.text, fontSize: 15,
                  }, WEB_NO_OUTLINE]} />
                <Pressable accessibilityRole="button" accessibilityLabel={t('ai.send')}
                  accessibilityState={{ disabled: busy || !input.trim(), busy }}
                  disabled={busy || !input.trim()} onPress={() => ask(input)}
                  style={({ pressed }) => ({
                    width: 52, height: 52, borderRadius: R.pill,
                    backgroundColor: busy || !input.trim() ? C.surfaceMuted : C.primary,
                    alignItems: 'center', justifyContent: 'center',
                    opacity: pressed && !busy && input.trim() ? 0.85 : 1,
                  })}>
                  <Icon name="arrowRight" size={22}
                    color={busy || !input.trim() ? C.faint : C.onPrimary} />
                </Pressable>
              </View>
              <Text style={{
                color: C.faint, fontSize: 10.5, lineHeight: 14,
                textAlign: 'center', marginTop: 6,
              }}>{t('ai.composerNote')}</Text>
              </View>
            ) : null}
          </KeyboardAvoidingView>
        </View>
      </View>
    </Modal>
    <VoiceAskModal visible={voiceOpen && visible}
      onClose={() => setVoiceOpen(false)} context={context}
      onAiDisabled={() => { setVoiceOpen(false); setHealth({ kind: 'disabled' }); }} />
    </>
  );
}

/**
 * Self-contained entry point: probes /ai/health, renders NOTHING when
 * AI is disabled (or still loading), otherwise a >=44dp trigger that
 * opens the sheet with the caller's locked context.
 */
export function CopilotEntry({ context, variant = 'pill' }: {
  context?: AiContext;
  variant?: 'pill' | 'banner';
}) {
  const { t } = useApp();
  const [health, setHealth] = useState<AiHealthState>({ kind: 'loading' });
  const [open, setOpen] = useState(false);
  const healthRef = useRef(health);
  healthRef.current = health;
  // Probe on mount; on every later focus, re-probe when the last
  // state was offline/unavailable/disabled (Wi-Fi back, Ollama up,
  // or server URL fixed in Settings) so the entry never stays
  // hidden/stale behind the health-cache TTL.
  useFocusEffect(useCallback(() => {
    let alive = true;
    const stale = healthRef.current.kind !== 'enabled'
      && healthRef.current.kind !== 'loading';
    fetchAiHealth(stale).then((h) => { if (alive) setHealth(h); });
    return () => { alive = false; };
  }, []));
  if (!shouldShowCopilotEntry(health)) return null;
  const close = () => {
    setOpen(false);
    // Forced re-probe: a 503 AI_DISABLED from /ai/chat does not
    // update the health cache, so a cached "enabled" would leave a
    // dead entry that reopens a self-closing sheet.
    fetchAiHealth(true).then(setHealth);
  };
  return (
    <>
      {variant === 'banner' ? (
        <Pressable accessibilityRole="button" accessibilityLabel={t('ai.entryA11y')}
          accessibilityState={{ expanded: open }}
          onPress={() => setOpen(true)}
          style={({ pressed }) => ({
            minHeight: 64, alignSelf: 'stretch', width: '100%',
            paddingHorizontal: 14, paddingVertical: 10, borderRadius: R.card,
            backgroundColor: '#121412', borderWidth: 1, borderColor: '#262C26',
            flexDirection: 'row', alignItems: 'center', gap: 11,
            opacity: pressed ? 0.9 : 1,
          })}>
          <View style={{
            width: 40, height: 40, borderRadius: 12, backgroundColor: '#DCFF00',
            alignItems: 'center', justifyContent: 'center', flexShrink: 0,
          }}>
            <Icon name="intelligence" size={20} color="#121412" />
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7 }}>
              <Text numberOfLines={2} style={{
                flexShrink: 1, color: '#FFFFFF', fontSize: 15.5,
                fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20,
              }}>{t('ai.entryBanner')}</Text>
              <DraftPill />
            </View>
            <Text numberOfLines={2} style={{
              color: '#B0B5B0', fontSize: 12, lineHeight: 16, marginTop: 1, letterSpacing: -0.2,
            }}>{t('ai.entryBannerSub')}</Text>
          </View>
          <Icon name="chevronRight" size={20} color="#DCFF00" />
        </Pressable>
      ) : (
        <Pressable accessibilityRole="button" accessibilityLabel={t('ai.entryA11y')}
          accessibilityState={{ expanded: open }}
          onPress={() => setOpen(true)}
          style={({ pressed }) => ({
            minHeight: 48, maxWidth: '100%', paddingHorizontal: 14, borderRadius: R.pill,
            backgroundColor: C.card, borderWidth: 1.5, borderColor: C.primaryDeep,
            flexDirection: 'row', alignItems: 'center', gap: 7,
            opacity: pressed ? 0.8 : 1,
          })}>
          <Icon name="intelligence" size={17} color={C.primaryDeep} />
          <Text numberOfLines={1} style={{
            flexShrink: 1,
            color: C.text, fontSize: 13.5, fontFamily: FONT.semibold, fontWeight: '600',
          }}>{t('ai.entry')}</Text>
          <DraftPill />
        </Pressable>
      )}
      <CopilotSheet visible={open} onClose={close} context={context} />
    </>
  );
}
