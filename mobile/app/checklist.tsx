/** Screen 14 — Inspection checklist: compact rows (5–6 checkpoints per
 * screen) with OK/NG on the right of each row, NG remark + photo inline,
 * Next-pending jump, disabled placeholders hidden. No bulk marking. */
import React, { useRef, useState } from 'react';
import { Alert, FlatList, Pressable, Text, TextInput, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Checkpoint, CheckpointResult } from '../src/lib/types';
import { OkNg } from '../src/components/okng';
import { Card, EmptyState, GhostButton, PrimaryButton, ProgressBar, Screen } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { checkpointLabel } from '../src/i18n';
import { LanguageSelector } from '../src/components/LanguageSelector';
import { checkpointNeedsGauge } from '../src/lib/gauges';
import {
  canSaveChecklist, hasCheckpointResult, nextPendingIndex,
  ngMissingRemarkCount, pendingCheckpoints, requiredMissingCount,
} from '../src/lib/checklist';

export default function Checklist() {
  const { draft, setDraft, lang, t, checkpointTranslations } = useApp(); const router = useRouter();
  const [busy, setBusy] = useState(false);
  const listRef = useRef<FlatList<Checkpoint>>(null);
  const [cursor, setCursor] = useState(-1); // last marked / jumped-to row
  const [highlight, setHighlight] = useState(-1);
  if (!draft) return <Screen><EmptyState icon="clipboard" title={t('checklist.noActive')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;
  const cps = draft.checkpoints.filter((x) => x.is_enabled !== false); // disabled placeholders hidden
  const hasResult = (c: Checkpoint) => hasCheckpointResult(draft.results[c.checkpoint_id]);
  const done = cps.filter(hasResult).length;
  const ngCount = cps.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG').length;
  const pending = pendingCheckpoints(cps, draft.results);
  const reqMissing = requiredMissingCount(cps, draft.results);
  const ngNoRemark = ngMissingRemarkCount(cps, draft.results);
  const gaugeMissing = cps.filter((c) => checkpointNeedsGauge(c) && hasResult(c)
    && !draft.results[c.checkpoint_id]?.gauge_id && !draft.results[c.checkpoint_id]?.gauge_code);
  const saveBlocked = !canSaveChecklist(cps, draft.results) || gaugeMissing.length > 0;

  const patchResult = (id: string, p: Partial<CheckpointResult>) => {
    const prev: CheckpointResult = draft.results[id] ?? { checkpoint_id: id, result_value: null };
    setDraft({ ...draft, results: { ...draft.results, [id]: { ...prev, ...p } }, updatedAt: Date.now() });
  };
  const setResult = (index: number, id: string, v: 'OK' | 'NG') => {
    patchResult(id, { result_value: v });
    setCursor(index); setHighlight(-1);
  };
  const jumpToNextPending = () => {
    const i = nextPendingIndex(cps, draft.results, cursor);
    if (i < 0) return;
    setCursor(i); setHighlight(i);
    listRef.current?.scrollToIndex({ index: i, animated: true, viewPosition: 0.08 });
  };
  const saveAndContinue = async () => {
    // Button is disabled while blocked; these alerts stay as a second gate.
    const missing = cps.filter((c) => c.is_required && !hasResult(c));
    if (missing.length) return Alert.alert(t('checklist.pendingTitle'), t('checklist.pendingBody', { count: missing.length }));
    const ngRemark = cps.filter((c) => draft.results[c.checkpoint_id]?.result_value === 'NG' && !draft.results[c.checkpoint_id]?.remark?.trim());
    if (ngRemark.length) return Alert.alert(t('checklist.ngRemarkTitle'), t('checklist.ngRemarkBody', { count: ngRemark.length, codes: ngRemark.map((x) => x.code).join(', ') }));
    if (gaugeMissing.length) return Alert.alert('Calibrated gauge required',
      `Select or scan a calibrated gauge in checkpoint detail for: ${gaugeMissing.map((c) => c.code).join(', ')}. Expired gauges cannot be used.`);
    if (!draft.serverId) return Alert.alert(t('checklist.notOnServerTitle'), t('checklist.notOnServerBody'));
    setBusy(true);
    try {
      const results = cps.map((c) => draft.results[c.checkpoint_id]).filter(Boolean);
      const d = await api<any>(`/inspections/${draft.serverId}/checkpoints`, { method: 'PUT', body: { results, expected_version: draft.version } });
      setDraft({ ...draft, version: d.version ?? draft.version, updatedAt: Date.now() });
      router.push('/grades');
    } catch (e: any) {
      if (isNetworkError(e)) Alert.alert(t('checklist.offlineTitle'), t('checklist.offlineBody'),
        [{ text: t('common.continue'), onPress: () => router.push('/grades') }]);
      else Alert.alert(t('checklist.saveFailed'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  const blockedHint = [
    reqMissing ? t('checklist.pendingBody', { count: reqMissing }) : '',
    ngNoRemark ? t('checklist.ngRemarkMissing') + ` (${ngNoRemark})` : '',
    gaugeMissing.length ? `Calibrated gauge required: ${gaugeMissing.map((c) => c.code).join(', ')}` : '',
  ].filter(Boolean).join(' · ');

  return (
    <Screen>
      <View style={{ padding: S.md, paddingBottom: 0 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={{ color: C.text, fontSize: 22, fontWeight: '900', letterSpacing: -0.4 }}>{t('checklist.title')}</Text>
          <View style={{ backgroundColor: '#E7F0FE', borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5 }}><Text style={{ color: C.primaryDeep, fontWeight: '900', fontSize: 14, fontVariant: ['tabular-nums'] }}>{t('checklist.done', { done, total: cps.length })}</Text></View>
        </View>
        <View style={{ marginVertical: 8 }}><ProgressBar done={done} total={cps.length} /></View>
        <View style={{ marginBottom: S.sm }}><LanguageSelector compact /></View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginBottom: S.sm }}>
          <Icon name={ngCount ? 'alert' : 'checkCircle'} size={17} color={ngCount ? C.ngDark : C.muted} />
          <Text style={{ color: ngCount ? C.ngDark : C.muted, fontWeight: '700', flex: 1 }}>{ngCount ? t('checklist.ngMarked', { count: ngCount }) : t('checklist.instruction')}</Text>
        </View>
      </View>
      <FlatList ref={listRef} data={cps} keyExtractor={(c) => c.checkpoint_id}
        contentContainerStyle={{ padding: S.md, paddingTop: 0 }}
        onScrollToIndexFailed={(info) => listRef.current?.scrollToOffset({ offset: info.averageItemLength * info.index, animated: true })}
        ListEmptyComponent={<EmptyState icon="file" title={t('checklist.emptyTitle')} hint={t('checklist.emptyHint')} />}
        renderItem={({ item, index }) => {
          const result = draft.results[item.checkpoint_id];
          const isNg = result?.result_value === 'NG';
          const photoCount = draft.photoUris.filter((p) => p.checkpoint_id === item.checkpoint_id).length;
          return (
            <Card style={{
              marginBottom: S.sm, padding: 12,
              borderColor: index === highlight ? C.primary : isNg ? '#FECDCA' : C.border,
              borderWidth: index === highlight ? 2 : 1,
              backgroundColor: index === highlight ? '#F2F7FF' : C.card,
            }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm }}>
                <Pressable accessibilityRole="button"
                  accessibilityLabel={`${item.code} ${t('checklist.detailRemarkPhoto')}`}
                  onPress={() => router.push({ pathname: '/checkpoint/[id]', params: { id: item.checkpoint_id } })}
                  style={({ pressed }) => ({ flex: 1, opacity: pressed ? 0.7 : 1, paddingVertical: 2 })}>
                  <Text style={{ color: C.primary, fontWeight: '800', fontSize: 11, letterSpacing: 1.1 }}>
                    {item.code} · {index + 1}/{cps.length}{item.is_required ? ` · ${t('common.required')}` : ''}
                  </Text>
                  <Text style={{ color: C.text, fontSize: 15, fontWeight: '700', letterSpacing: -0.1, marginTop: 3, lineHeight: 20 }}
                    numberOfLines={2} ellipsizeMode="tail">
                    {checkpointLabel(lang, item, checkpointTranslations)}
                  </Text>
                  <Text style={{ color: C.primary, fontWeight: '800', fontSize: 12, marginTop: 3 }}>
                    {t('checklist.detail')} ›
                  </Text>
                </Pressable>
                <OkNg row value={result?.result_value ?? null}
                  onChange={(v) => setResult(index, item.checkpoint_id, v)}
                  labels={{ ok: t('result.okWord'), ng: t('result.ngWord'), markOk: t('result.markOk'), markNg: t('result.markNg') }} />
              </View>
              {checkpointNeedsGauge(item) ? (
                <Text style={{ color: result?.gauge_code ? C.okDark : C.amberDark, fontWeight: '800', marginTop: 8 }}>
                  {result?.gauge_code
                    ? `Gauge ${result.gauge_code} selected`
                    : 'Calibrated gauge required — open detail to select/scan'}
                </Text>
              ) : null}
              {isNg ? (
                <View style={{ marginTop: S.sm, borderTopWidth: 1, borderColor: '#FECDCA', paddingTop: S.sm }}>
                  <TextInput
                    accessibilityLabel={`${item.code} ${t('checklist.ngRemarkInline')}`}
                    value={result?.remark || ''}
                    onChangeText={(text) => patchResult(item.checkpoint_id, { remark: text })}
                    placeholder={t('checklist.ngRemarkInline')}
                    placeholderTextColor={C.faint}
                    multiline
                    style={{
                      minHeight: 52, borderWidth: 1.5, borderRadius: 14, paddingHorizontal: 12, paddingVertical: 10,
                      borderColor: result?.remark?.trim() ? C.border : C.ng, backgroundColor: C.ngBg,
                      color: C.text, fontSize: 15, textAlignVertical: 'top',
                    }} />
                  {!result?.remark?.trim() ? (
                    <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontWeight: '800', fontSize: 12, marginTop: 5 }}>
                      {t('checklist.ngRemarkMissing')}
                    </Text>
                  ) : null}
                  <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.sm }}>
                    <View style={{ flex: 1 }}>
                      <GhostButton title={`${t('checklist.addPhoto')}${photoCount ? ` (${photoCount})` : ''}`} icon="camera"
                        onPress={() => router.push({ pathname: '/camera', params: { photoType: 'CHECKPOINT', checkpointId: item.checkpoint_id } })} />
                    </View>
                    <View style={{ flex: 1 }}>
                      <GhostButton title={t('voice.add')} icon="mic" danger
                        onPress={() => router.push({ pathname: '/checkpoint/[id]', params: { id: item.checkpoint_id, voice: '1' } })} />
                    </View>
                  </View>
                </View>
              ) : null}
            </Card>
          );
        }} />
      <View style={{ padding: S.md, borderTopWidth: 1, borderColor: C.border, backgroundColor: C.card }}>
        {saveBlocked && blockedHint ? (
          <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontWeight: '700', fontSize: 13, marginBottom: S.sm }}>
            {blockedHint}
          </Text>
        ) : null}
        <View style={{ flexDirection: 'row', gap: S.sm, alignItems: 'stretch' }}>
          <Pressable accessibilityRole="button"
            accessibilityLabel={pending.length ? `${t('checklist.nextPending')} (${pending.length})` : t('checklist.allMarked')}
            accessibilityState={{ disabled: !pending.length }}
            disabled={!pending.length} onPress={jumpToNextPending}
            style={({ pressed }) => ({
              minHeight: 58, paddingHorizontal: 14, borderRadius: 16, borderWidth: 1.5,
              borderColor: pending.length ? C.primary : C.border,
              backgroundColor: pressed ? C.surfaceMuted : C.card,
              flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6,
              opacity: pending.length ? 1 : 0.55,
            })}>
            <Icon name={pending.length ? 'arrowRight' : 'checkCircle'} size={18}
              color={pending.length ? C.primary : C.okDark} strokeWidth={2.2} />
            <Text style={{ color: pending.length ? C.primary : C.okDark, fontWeight: '900', fontSize: 14 }}>
              {pending.length ? `${t('checklist.nextPending')} (${pending.length})` : t('checklist.allMarked')}
            </Text>
          </Pressable>
          <View style={{ flex: 1 }}>
            <PrimaryButton title={t('checklist.saveContinue', { done, total: cps.length })} icon="arrowRight"
              onPress={saveAndContinue} loading={busy} disabled={saveBlocked} />
          </View>
        </View>
      </View>
    </Screen>
  );
}
