/** Mold shots (Module 5) — stack route, 5 tabs unchanged.
 * Auto-suggests the mounted mold, shift shot input with projected
 * PM %, Venting/Flash/OK tags, photo, offline encrypted queue. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canLogMoldShots } from '../src/lib/roles';
import { goBackOrHome } from '../src/lib/navigation';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { C, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  fetchMolds, flushMoldQueue, istToday, loadMoldQueue,
  logShotsOfflineSafe, partsProduced, projectedPmPercent, suggestMold,
  type Mold, type ObservationTag,
} from '../src/lib/molds';

const TAGS: ObservationTag[] = ['VENTING', 'FLASH', 'OK'];
const SHIFTS = ['A', 'B', 'C'];

export default function MoldShots() {
  const { user, t } = useApp();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [molds, setMolds] = useState<Mold[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [shots, setShots] = useState('');
  const [shift, setShift] = useState('A');
  const [tag, setTag] = useState<ObservationTag>('OK');
  const [photoUri, setPhotoUri] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await fetchMolds();
      setMolds(rows);
      setSelectedId((prev) => prev ?? suggestMold(rows)?.id ?? null);
      setError(null);
    } catch (e: any) {
      setError(safeErrorMessage(e));
    }
    setQueued((await loadMoldQueue().catch(() => [])).length);
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const mold = molds?.find((m) => m.id === selectedId) ?? null;
  const delta = Number(shots) || 0;
  const projected = mold ? projectedPmPercent(mold, delta) : null;
  const fmt = (n: number) => n.toLocaleString('en-IN');

  const pickPhoto = async () => {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    const r = perm.granted
      ? await ImagePicker.launchCameraAsync({ quality: 0.85 })
      : await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'], quality: 0.9,
      });
    if (!r.canceled && r.assets?.[0]?.uri) setPhotoUri(r.assets[0].uri);
  };

  const submit = async () => {
    if (!mold || busy) return;
    if (!Number.isInteger(delta) || delta <= 0) {
      showAlert(t('molds.title'), t('molds.invalidShots'));
      return;
    }
    setBusy(true);
    try {
      const res = await logShotsOfflineSafe({
        owner_id: user?.id ?? null,
        mold_id: mold.id, mold_code: mold.mold_code,
        machine_id: mold.mounted_machine_id,
        shift_date: istToday(), shift_code: shift,
        delta_shots: delta, observation_tag: tag,
      }, photoUri);
      showAlert(t('molds.title'),
        res.queued ? t('molds.queuedOffline') : t('molds.logged'));
      setShots(''); setPhotoUri(null);
      await load();
    } catch (e: any) {
      showAlert(t('molds.title'), safeErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const sync = async () => {
    setBusy(true);
    try {
      await flushMoldQueue(user?.id ?? null);
      await load();
    } finally {
      setBusy(false);
    }
  };

  if (!canLogMoldShots(user)) {
    return (
      <Screen>
        <ScreenHeader title={t('molds.title')} subtitle={t('molds.subtitle')} />
        <EmptyState icon="lock" title={t('molds.noAccess')} hint="" />
        <GhostButton title={t('qms.goBack')} onPress={() => goBackOrHome(router)} />
      </Screen>
    );
  }

  return (
    <Screen>
      <ScreenHeader title={t('molds.title')} subtitle={t('molds.subtitle')} />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + S.xl, gap: S.md,
      }}>
        <GhostButton title={t('qms.goBack')} onPress={() => goBackOrHome(router)} />
        {queued > 0 && (
          <Card>
            <Text style={{ color: C.text }}>
              {t('molds.queuedCount', { count: queued })}
            </Text>
            <PrimaryButton title={t('molds.syncNow')} onPress={sync}
              loading={busy} size="small" />
          </Card>
        )}
        {error ? <ErrorBox message={error} onRetry={load} /> : null}
        {molds === null && !error ? <Skeleton />
          : !mold ? (
            <EmptyState icon="machine" title={t('molds.noMold')}
              hint={t('molds.noMoldHint')} />
          ) : (
            <>
              <SectionTitle>{t('molds.mountedMold')}</SectionTitle>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {(molds ?? []).filter((m) => m.status !== 'RETIRED').map((m) => (
                  <Pressable key={m.id} onPress={() => setSelectedId(m.id)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: m.id === mold.id }}
                    style={{
                      paddingHorizontal: 14, paddingVertical: 10,
                      borderRadius: 999, borderWidth: 1,
                      borderColor: m.id === mold.id ? C.lime : C.border,
                      backgroundColor: m.id === mold.id ? C.lime : 'transparent',
                    }}>
                    <Text style={{
                      color: m.id === mold.id ? '#0B0C0B' : C.text,
                      fontWeight: '700',
                    }}>
                      {m.mold_code}
                      {m.mounted_machine_code ? ` · ${m.mounted_machine_code}` : ''}
                    </Text>
                  </Pressable>
                ))}
              </View>
              <Card>
                <Text style={{ color: C.text, fontWeight: '700' }}>
                  {mold.mold_code}
                  {mold.mounted_machine_code
                    ? ` · ${mold.mounted_machine_code}` : ''}
                  {` · ${mold.status}`}
                </Text>
                <Text style={{ color: C.muted }}>
                  {t('molds.sincePm', {
                    count: mold.shots_since_pm === null
                      ? 'No Data' : fmt(mold.shots_since_pm),
                  })}
                </Text>
                <Text style={{ color: C.muted }}>
                  {mold.total_shots === null
                    ? t('molds.totalUninitialized')
                    : t('molds.totalShots', { count: fmt(mold.total_shots) })}
                </Text>
              </Card>

              <Field label={t('molds.shiftShots')} value={shots}
                onChangeText={setShots} keyboardType="number-pad"
                placeholder="1200" />
              <Text style={{
                color: projected !== null && projected >= 100
                  ? C.ng : C.muted,
              }}>
                {projected === null
                  ? t('molds.projectedNoData')
                  : t('molds.projected', { percent: projected })}
                {delta > 0
                  ? ` · ${t('molds.partsProduced', {
                    count: fmt(partsProduced(delta, mold.cavity_count)),
                    cavities: mold.cavity_count,
                  })}` : ''}
              </Text>

              <SectionTitle>{t('molds.shiftCode')}</SectionTitle>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                {SHIFTS.map((s) => (
                  <Pressable key={s} onPress={() => setShift(s)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: shift === s }}
                    style={{
                      paddingHorizontal: 18, paddingVertical: 10,
                      borderRadius: 999, borderWidth: 1,
                      borderColor: shift === s ? C.lime : C.border,
                      backgroundColor: shift === s ? C.lime : 'transparent',
                    }}>
                    <Text style={{
                      color: shift === s ? '#0B0C0B' : C.text,
                      fontWeight: '700',
                    }}>{s}</Text>
                  </Pressable>
                ))}
              </View>

              <SectionTitle>{t('molds.tag')}</SectionTitle>
              <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
                {TAGS.map((tg) => (
                  <Pressable key={tg} onPress={() => setTag(tg)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: tag === tg }}
                    style={{
                      paddingHorizontal: 16, paddingVertical: 10,
                      borderRadius: 999, borderWidth: 1,
                      borderColor: tag === tg ? C.lime : C.border,
                      backgroundColor: tag === tg ? C.lime : 'transparent',
                    }}>
                    <Text style={{
                      color: tag === tg ? '#0B0C0B' : C.text,
                      fontWeight: '700',
                    }}>{t(`molds.tag.${tg}` as any)}</Text>
                  </Pressable>
                ))}
              </View>

              <GhostButton
                title={photoUri ? t('molds.photoAttached') : t('molds.addPhoto')}
                icon="camera" onPress={pickPhoto} />
              <PrimaryButton title={t('molds.submit')} onPress={submit}
                loading={busy} disabled={delta <= 0} />
              <GhostButton title={t('molds.refresh')} onPress={load} />
            </>
          )}
      </ScrollView>
    </Screen>
  );
}
