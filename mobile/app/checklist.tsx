/** Screen 14 — Inspection checklist: compact rows (5–6 checkpoints per
 * screen) with OK/NG on the right of each row, NG remark + photo inline,
 * Next-pending jump, disabled placeholders hidden. No bulk marking.
 *
 * Performance: rows are memoised and every callback is stable, so an
 * OK/NG toggle or an NG-remark keystroke re-renders only the touched
 * row (patchResult preserves the identity of every other result object)
 * instead of the whole list. Derived counts are memoised on the results
 * map, and per-checkpoint photo counts come from one pass over
 * photoUris instead of a filter per row. */
import React, { memo, useCallback, useMemo, useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Platform, Pressable, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Checkpoint, CheckpointResult } from '../src/lib/types';
import { OkNg } from '../src/components/okng';
import { Card, EmptyState, GhostButton, PrimaryButton, ProgressBar, Screen, ScreenHeader } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { checkpointLabel } from '../src/i18n';
import { LanguageSelector } from '../src/components/LanguageSelector';
import { CopilotEntry } from '../src/ai/CopilotSheet';
import { WEB_NO_OUTLINE } from '../src/lib/layout';
import { checkpointNeedsGauge } from '../src/lib/gauges';
import { buildCheckpointResultsPayload } from '../src/lib/offlineSync';
import { keyboardBehavior } from '../src/lib/layout';
import {
  hasCheckpointResult, isSaveBlocked, nextPendingIndex,
  ngMissingRemarkCount, pendingCheckpoints, requiredMissingCount,
} from '../src/lib/checklist';

const keyExtractor = (c: Checkpoint) => c.checkpoint_id;

type RowProps = {
  item: Checkpoint; index: number; total: number;
  result?: CheckpointResult; highlighted: boolean; photoCount: number;
  lang: ReturnType<typeof useApp>['lang'];
  t: ReturnType<typeof useApp>['t'];
  checkpointTranslations: ReturnType<typeof useApp>['checkpointTranslations'];
  okNgLabels: { ok: string; ng: string; markOk: string; markNg: string };
  onSetResult: (index: number, id: string, v: 'OK' | 'NG') => void;
  onPatchRemark: (id: string, text: string) => void;
  onOpenDetail: (id: string) => void;
  onAddPhoto: (id: string) => void;
  onVoice: (id: string) => void;
};

const ChecklistRow = memo(function ChecklistRow({
  item, index, total, result, highlighted, photoCount,
  lang, t, checkpointTranslations, okNgLabels,
  onSetResult, onPatchRemark, onOpenDetail, onAddPhoto, onVoice,
}: RowProps) {
  const isNg = result?.result_value === 'NG';
  return (
    <Card style={{
      marginBottom: 6, paddingVertical: 8, paddingHorizontal: 10,
      borderColor: highlighted ? C.primaryDeep : isNg ? C.ng : C.border,
      borderWidth: highlighted ? 2 : 1,
      backgroundColor: highlighted ? C.surfaceMuted : C.card,
    }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
        <Pressable accessibilityRole="button"
          accessibilityLabel={`${item.code} ${t('checklist.detailRemarkPhoto')}`}
          onPress={() => onOpenDetail(item.checkpoint_id)}
          style={({ pressed }) => ({ flex: 1, minWidth: 0, minHeight: 52, justifyContent: 'center', opacity: pressed ? 0.7 : 1 })}>
          <Text style={{ color: C.neutralIcon, fontFamily: FONT.medium, fontWeight: '500', fontSize: 10.5, letterSpacing: 1.1, fontVariant: ['tabular-nums'] }} numberOfLines={1}>
            {item.code} · {index + 1}/{total}{item.is_required ? ` · ${t('common.required')}` : ''}
          </Text>
          <Text style={{ color: C.text, fontSize: 14, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.1, marginTop: 1, lineHeight: 17 }}
            numberOfLines={2} ellipsizeMode="tail">
            {checkpointLabel(lang, item, checkpointTranslations)}
          </Text>
        </Pressable>
        <OkNg row value={result?.result_value ?? null}
          onChange={(v) => onSetResult(index, item.checkpoint_id, v)}
          labels={okNgLabels} />
      </View>
      {checkpointNeedsGauge(item) ? (
        <Text style={{ color: result?.gauge_code ? C.okDark : C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, marginTop: 6, lineHeight: 18 }}>
          {result?.gauge_code
            ? t('flow.gauge.selected', { code: result.gauge_code })
            : t('flow.gauge.required')}
        </Text>
      ) : null}
      {isNg ? (
        <View style={{ marginTop: S.sm, borderTopWidth: 1, borderColor: C.ngBg, paddingTop: S.sm }}>
          <TextInput
            accessibilityLabel={`${item.code} ${t('checklist.ngRemarkInline')}`}
            value={result?.remark || ''}
            onChangeText={(text) => onPatchRemark(item.checkpoint_id, text)}
            placeholder={t('checklist.ngRemarkInline')}
            placeholderTextColor={C.faint}
            multiline
            style={[{
              minHeight: 48, borderWidth: 1.5, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 8,
              borderColor: result?.remark?.trim() ? C.border : C.ng, backgroundColor: C.inputBg,
              color: C.text, fontSize: 14, textAlignVertical: 'top',
            }, WEB_NO_OUTLINE]} />
          {!result?.remark?.trim() ? (
            <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12, marginTop: 5 }}>
              {t('checklist.ngRemarkMissing')}
            </Text>
          ) : null}
          <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.sm }}>
            <View style={{ flex: 1 }}>
              <GhostButton size="small" title={`${t('checklist.addPhoto')}${photoCount ? ` (${photoCount})` : ''}`} icon="camera"
                onPress={() => onAddPhoto(item.checkpoint_id)} />
            </View>
            <View style={{ flex: 1.35 }}>
              <GhostButton size="small" title={t('voice.add')} icon="mic" danger
                onPress={() => onVoice(item.checkpoint_id)} />
            </View>
          </View>
        </View>
      ) : null}
    </Card>
  );
});

export default function Checklist() {
  const { draft, setDraft, lang, t, checkpointTranslations } = useApp(); const router = useRouter();
  const [busy, setBusy] = useState(false);
  const listRef = useRef<FlatList<Checkpoint>>(null);
  const [cursor, setCursor] = useState(-1); // last marked / jumped-to row
  const [highlight, setHighlight] = useState(-1); const insets = useSafeAreaInsets();
  // Latest-draft ref + synchronous save guard: rapid OK/NG/remark edits
  // and edits made while the save PUT is in flight must merge into the
  // newest draft, never be overwritten by a stale closure; a double-tap
  // Save must not fire two PUTs.
  const draftRef = useRef(draft); draftRef.current = draft;
  const savingRef = useRef(false);
  // Hooks stay above the no-draft return so a draft appearing/clearing
  // while mounted can never change the hook count.
  const checkpoints = draft?.checkpoints;
  const results = draft?.results;
  const photoUris = draft?.photoUris;
  const cps = useMemo(
    () => (checkpoints ?? []).filter((x) => x.is_enabled !== false), // disabled placeholders hidden
    [checkpoints]);
  const stats = useMemo(() => {
    const draftResults = results ?? {};
    const hasResult = (c: Checkpoint) => hasCheckpointResult(draftResults[c.checkpoint_id]);
    const gaugeMissing = cps.filter((c) => checkpointNeedsGauge(c) && hasResult(c)
      && !draftResults[c.checkpoint_id]?.gauge_id && !draftResults[c.checkpoint_id]?.gauge_code);
    return {
      done: cps.filter(hasResult).length,
      ngCount: cps.filter((c) => draftResults[c.checkpoint_id]?.result_value === 'NG').length,
      pending: pendingCheckpoints(cps, draftResults),
      reqMissing: requiredMissingCount(cps, draftResults),
      ngNoRemark: ngMissingRemarkCount(cps, draftResults),
      gaugeMissing,
      saveBlocked: isSaveBlocked(cps, draftResults, gaugeMissing.length),
    };
  }, [cps, results]);
  const photoCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const p of photoUris ?? []) {
      if (p.checkpoint_id) counts[p.checkpoint_id] = (counts[p.checkpoint_id] ?? 0) + 1;
    }
    return counts;
  }, [photoUris]);
  const okNgLabels = useMemo(() => ({
    ok: t('result.okWord'), ng: t('result.ngWord'),
    markOk: t('result.markOk'), markNg: t('result.markNg'),
  }), [t]);
  const patchResult = useCallback((id: string, p: Partial<CheckpointResult>) => {
    const base = draftRef.current;
    if (!base) return;
    const prev: CheckpointResult = base.results[id] ?? { checkpoint_id: id, result_value: null };
    const next = { ...base, results: { ...base.results, [id]: { ...prev, ...p } }, updatedAt: Date.now() };
    draftRef.current = next; setDraft(next);
  }, [setDraft]);
  const setResult = useCallback((index: number, id: string, v: 'OK' | 'NG') => {
    patchResult(id, { result_value: v });
    setCursor(index); setHighlight(-1);
  }, [patchResult]);
  const patchRemark = useCallback((id: string, text: string) => {
    patchResult(id, { remark: text });
  }, [patchResult]);
  const openDetail = useCallback((id: string) => {
    router.push({ pathname: '/checkpoint/[id]', params: { id } });
  }, [router]);
  const addPhoto = useCallback((id: string) => {
    router.push({ pathname: '/camera', params: { photoType: 'CHECKPOINT', checkpointId: id } });
  }, [router]);
  const openVoice = useCallback((id: string) => {
    router.push({ pathname: '/checkpoint/[id]', params: { id, voice: '1' } });
  }, [router]);
  const total = cps.length;
  const renderItem = useCallback(({ item, index }: { item: Checkpoint; index: number }) => (
    <ChecklistRow item={item} index={index} total={total}
      result={results?.[item.checkpoint_id]}
      highlighted={index === highlight}
      photoCount={photoCounts[item.checkpoint_id] ?? 0}
      lang={lang} t={t} checkpointTranslations={checkpointTranslations}
      okNgLabels={okNgLabels}
      onSetResult={setResult} onPatchRemark={patchRemark}
      onOpenDetail={openDetail} onAddPhoto={addPhoto} onVoice={openVoice} />
  ), [total, results, highlight, photoCounts, lang, t, checkpointTranslations,
    okNgLabels, setResult, patchRemark, openDetail, addPhoto, openVoice]);
  if (!draft) return <Screen><EmptyState icon="inspections" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const { done, ngCount, pending, reqMissing, ngNoRemark, gaugeMissing, saveBlocked } = stats;
  const hasResult = (c: Checkpoint) => hasCheckpointResult(draft.results[c.checkpoint_id]);
  const jumpToNextPending = () => {
    const i = nextPendingIndex(cps, draft.results, cursor);
    if (i < 0) return;
    setCursor(i); setHighlight(i);
    listRef.current?.scrollToIndex({ index: i, animated: true, viewPosition: 0.08 });
  };
  const saveAndContinue = async () => {
    if (savingRef.current) return;
    // Button is disabled while blocked; these alerts stay as a second gate.
    const missing = cps.filter((c) => c.is_required && !hasResult(c));
    if (missing.length) return showAlert(t('checklist.pendingTitle'), t('checklist.pendingBody', { count: missing.length }));
    const ngRemark = cps.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG' && !draft.results[c.checkpoint_id]?.remark?.trim());
    if (ngRemark.length) return showAlert(t('checklist.ngRemarkTitle'), t('checklist.ngRemarkBody', { count: ngRemark.length, codes: ngRemark.map((x) => x.code).join(', ') }));
    if (gaugeMissing.length) return showAlert(t('flow.gauge.requiredTitle'),
      t('flow.gauge.requiredBody', { codes: gaugeMissing.map((c) => c.code).join(', ') }));
    if (!draft.serverId) {
      // Offline-created draft with locally known checkpoints: results stay
      // in the draft and sync pushes them after server creation. With no
      // checkpoint template yet (never reached the server), say so plainly
      // instead of pretending the checklist is done — sync will create the
      // inspection, load its checkpoints, and the draft can be completed.
      if (!cps.length) return showAlert(t('checklist.notOnServerTitle'),
        t('flow.checklist.notOnServerBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/grades') }]);
      return showAlert(t('checklist.offlineTitle'), t('checklist.offlineBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/grades') }]);
    }
    savingRef.current = true; setBusy(true);
    try {
      // Explicit nulls for cleared/unmarked checkpoints (FPA-QA-006):
      // omitting them would keep stale server values.
      const saving = draftRef.current ?? draft;
      const results = buildCheckpointResultsPayload(saving, cps.map((c) => c.checkpoint_id));
      const d = await api<any>(`/inspections/${saving.serverId}/checkpoints`, { method: 'PUT', body: { results, expected_version: saving.version } });
      // Merge only the new version into the LATEST draft so edits made
      // while the PUT was in flight survive (they re-sync on submit).
      const latest = draftRef.current ?? saving;
      const merged = { ...latest, version: d.version ?? latest.version, updatedAt: Date.now() };
      draftRef.current = merged; setDraft(merged);
      router.push('/grades');
    } catch (e: any) {
      if (isNetworkError(e)) showAlert(t('checklist.offlineTitle'), t('checklist.offlineBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/grades') }]);
      else showAlert(t('checklist.saveFailed'), safeErrorMessage(e));
    } finally { savingRef.current = false; setBusy(false); }
  };
  const blockedHint = [
    reqMissing ? t('checklist.pendingBody', { count: reqMissing }) : '',
    ngNoRemark ? t('checklist.ngRemarkMissing') + ` (${ngNoRemark})` : '',
    gaugeMissing.length ? t('flow.gauge.requiredShort', { codes: gaugeMissing.map((c) => c.code).join(', ') }) : '',
  ].filter(Boolean).join(' · ');

  return (
    <Screen>
      <ScreenHeader title={t('flow.checklist.title')} />
      <View style={{ padding: S.md, paddingTop: 0, paddingBottom: 0 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center', gap: S.sm }}>
          {ngCount ? (
            <View accessible accessibilityLabel={t('flow.checklist.ngMarkedA11y', { count: ngCount })} style={{ backgroundColor: C.ng, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 5, flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: 4 }}>
              <Icon name="x" size={13} color={C.onPrimary} />
              <Text maxFontSizeMultiplier={1.3} style={{ color: C.onPrimary, fontFamily: FONT.heading, fontWeight: '700', fontSize: 12, fontVariant: ['tabular-nums'] }}>{ngCount} NG</Text>
            </View>
          ) : null}
          <View style={{ borderWidth: 1.5, borderColor: C.hairline, borderRadius: R.pill, paddingHorizontal: 12, paddingVertical: 5, flexShrink: 0 }}><Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 14, fontVariant: ['tabular-nums'] }}>{t('checklist.done', { done, total: cps.length })}</Text></View>
        </View>
        <View style={{ marginVertical: 6 }}><ProgressBar done={done} total={cps.length} /></View>
        <View style={{ marginBottom: 8, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.sm, flexWrap: 'wrap' }}>
          <LanguageSelector compact />
          {/* AI Copilot quick-ask (blueprint p.06): hidden entirely when
              AI_ENABLED=0; context locked to this draft's machine/part/rev. */}
          <CopilotEntry context={{
            machine_id: draft.machine?.id,
            part_id: draft.part?.id,
            machine_code: draft.machine?.code,
            part_number: draft.part?.part_number,
            revision_code: draft.revision?.revision_code,
            checkpoint_code: cps.find((c) => !hasResult(c))?.code ?? cps[0]?.code,
            inspection_id: draft.serverId,
          }} />
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginBottom: S.sm }}>
          <Icon name={ngCount ? 'alertTriangle' : 'checkCircle'} size={17} color={ngCount ? C.ng : C.muted} />
          <Text style={{ color: ngCount ? C.ngDark : C.muted, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>{ngCount ? t('checklist.ngMarked', { count: ngCount }) : t('checklist.instruction')}</Text>
        </View>
      </View>
      <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}>
      <FlatList ref={listRef} data={cps} keyExtractor={keyExtractor}
        keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" automaticallyAdjustKeyboardInsets
        initialNumToRender={8} maxToRenderPerBatch={8} windowSize={7} updateCellsBatchingPeriod={50}
        contentContainerStyle={{ padding: S.md, paddingTop: 0, paddingBottom: 24 + insets.bottom }}
        onScrollToIndexFailed={(info) => listRef.current?.scrollToOffset({ offset: info.averageItemLength * info.index, animated: true })}
        ListEmptyComponent={<EmptyState icon="template" title={t('checklist.emptyTitle')} hint={t('checklist.emptyHint')} />}
        renderItem={renderItem} />
      <View style={{ paddingHorizontal: 12, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 12) + 4, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.bg }}>
        {saveBlocked && blockedHint ? (
          <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, marginBottom: S.sm, lineHeight: 18 }}>
            {blockedHint}
          </Text>
        ) : null}
        {/* Both labels must fit in full at 390px (incl. Hindi/Marathi
            Save labels): Next-pending is compact and shrinkable, Save
            takes all remaining width with minWidth 0 so it can flex
            instead of truncating its text. */}
        <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'stretch' }}>
          <Pressable accessibilityRole="button"
            accessibilityLabel={pending.length ? t('checklist.nextPending') : t('checklist.allMarked')}
            accessibilityState={{ disabled: !pending.length }}
            disabled={!pending.length} onPress={jumpToNextPending}
            style={({ pressed }) => ({
              minHeight: 58, paddingHorizontal: 12, borderRadius: R.pill, borderWidth: 1.5, flexShrink: 1,
              borderColor: pending.length ? C.amber : C.border,
              backgroundColor: pressed ? C.surfaceMuted : C.card,
              flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4,
              opacity: pending.length ? 1 : 0.55,
            })}>
            <Icon name={pending.length ? 'arrowRight' : 'checkCircle'} size={16}
              color={pending.length ? C.amberDark : C.okDark} />
            <Text numberOfLines={2} style={{ color: pending.length ? C.amberDark : C.okDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, flexShrink: 1, textAlign: 'center', lineHeight: 16 }}>
              {pending.length ? t('checklist.nextPending') : t('checklist.allMarked')}
            </Text>
          </Pressable>
          <View style={{ flex: 1, minWidth: 0 }}>
            {/* No left icon here: the black orb carries the arrow, and
                the freed width keeps the full label untruncated at 390px. */}
            <PrimaryButton title={t('checklist.saveContinue', { done, total: cps.length })}
              onPress={saveAndContinue} loading={busy} disabled={saveBlocked} />
          </View>
        </View>
      </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}
