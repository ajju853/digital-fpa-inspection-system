/** Skill Check (Module 2 ILUO) — stack route, 5 tabs unchanged.
 * Pick a machine, see your own ILUO verdict (expired warning in
 * red, expiring-soon amber), ranked backup operators O > U > L,
 * and request a QE temporary sign-off. Backend enforces WARN/BLOCK
 * on inspection create; this screen only mirrors the verdict. */
import React, { useCallback, useMemo, useState } from 'react';
import {
  ActivityIndicator, Pressable, ScrollView, Text, View,
} from 'react-native';
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { canCheckSkills } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, PrimaryButton, Screen,
  ScreenHeader, SectionTitle,
} from '../src/components/ui';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatDateIST } from '../src/lib/dates';
import {
  SkillCheck, fetchSkillCheck, isExpired, isExpiringSoon,
  rankBackups, requestTempSignoff, verdictTone,
} from '../src/lib/skills';
import type { Machine } from '../src/lib/types';
import type { TranslationKey } from '../src/i18n';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function SkillCheckScreen() {
  const { user, t } = useApp();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ machineId?: string }>();
  const [machines, setMachines] = useState<Machine[]>([]);
  const [search, setSearch] = useState('');
  const [machineId, setMachineId] = useState<string | null>(
    params.machineId ?? null);
  const [check, setCheck] = useState<SkillCheck | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [requesting, setRequesting] = useState(false);

  const loadMachines = useCallback(async () => {
    try {
      const page = await api<any>('/machines?page_size=200');
      const rows: Machine[] = page?.data ?? page ?? [];
      setMachines(rows.filter((m) => m.is_active !== false));
    } catch (e: any) {
      setError(safeErrorMessage(e));
    }
  }, []);

  const loadCheck = useCallback(async (mid: string) => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      setCheck(await fetchSkillCheck(user.id, mid));
    } catch (e: any) {
      setCheck(null);
      setError(safeErrorMessage(e));
    } finally {
      setLoading(false);
    }
  }, [user]);

  useFocusEffect(useCallback(() => {
    if (!canCheckSkills(user)) return;
    loadMachines();
    if (machineId) loadCheck(machineId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, loadMachines]));

  const visibleMachines = useMemo(() => {
    const q = search.trim().toLowerCase();
    return machines.filter((m) => !q
      || (m.code ?? '').toLowerCase().includes(q)
      || m.name.toLowerCase().includes(q));
  }, [machines, search]);

  const selectMachine = (mid: string) => {
    setMachineId(mid);
    loadCheck(mid);
  };

  const requestSignoff = async () => {
    if (!machineId) return;
    if (!reason.trim()) {
      showAlert(t('skills.requestSignoff'), t('skills.reasonRequired'));
      return;
    }
    setRequesting(true);
    try {
      await requestTempSignoff(machineId, reason);
      setReason('');
      showAlert(t('skills.requestSignoff'), t('skills.requestSent'));
    } catch (e: any) {
      showAlert(t('skills.requestFailed'), safeErrorMessage(e));
    } finally {
      setRequesting(false);
    }
  };

  if (!canCheckSkills(user)) {
    return (
      <Screen>
        <ScreenHeader title={t('skills.title')} subtitle={t('skills.subtitle')} />
        <EmptyState icon="lock" title={t('skills.noAccess')} />
      </Screen>
    );
  }

  const tone = check ? verdictTone(check.verdict) : 'warn';
  const toneColor = tone === 'ok' ? C.okDark : tone === 'ng' ? C.ngDark : C.amberDark;
  const toneBg = tone === 'ok' ? C.okBg : tone === 'ng' ? C.ngBg : C.amberBg;
  const backups = check ? rankBackups(check.backups) : [];

  return (
    <Screen>
      <ScreenHeader title={t('skills.title')} subtitle={t('skills.subtitle')} />
      <ScrollView
        contentContainerStyle={{
          padding: S.md, paddingBottom: insets.bottom + S.lg, gap: S.md,
        }}
        keyboardShouldPersistTaps="handled"
      >
        <SectionTitle>{t('skills.selectMachine')}</SectionTitle>
        <Field
          label={t('skills.searchMachine')}
          value={search}
          onChangeText={setSearch}
          autoCapitalize="none"
          accessibilityLabel={t('skills.searchMachine')}
        />
        {visibleMachines.length === 0 ? (
          <EmptyState icon="machine" title={t('skills.noMachines')} />
        ) : (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {visibleMachines.map((m) => {
              const active = m.id === machineId;
              return (
                <Pressable
                  key={m.id}
                  accessibilityRole="button"
                  accessibilityState={{ selected: active }}
                  accessibilityLabel={`${m.code ?? ''} ${m.name}`}
                  onPress={() => selectMachine(m.id)}
                  style={{
                    minHeight: 44, justifyContent: 'center',
                    paddingHorizontal: 14, borderRadius: 999,
                    borderWidth: 1,
                    borderColor: active ? C.primary : C.border,
                    backgroundColor: active ? C.primary : C.card,
                  }}
                >
                  <Text style={{
                    ...text(14, 18), fontFamily: FONT.semibold,
                    color: active ? C.onPrimary : C.text,
                  }}>
                    {m.code ?? m.name}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        )}

        {loading && (
          <View style={{ alignItems: 'center', padding: S.md }}>
            <ActivityIndicator color={C.primary} />
            <Text style={{ ...text(13, 18), color: C.muted, marginTop: 8 }}>
              {t('skills.loading')}
            </Text>
          </View>
        )}
        {error && !loading && (
          <ErrorBox message={error}
            onRetry={machineId ? () => loadCheck(machineId) : loadMachines} />
        )}

        {check && !loading && (
          <>
            <Card style={{ borderColor: toneColor, backgroundColor: toneBg }}>
              <Text style={{
                ...text(17, 23), fontFamily: FONT.heading, color: C.text,
              }}>
                {check.machine_code} · {check.machine_name}
              </Text>
              <Text style={{ ...text(14, 20), color: toneColor, marginTop: 6 }}>
                {t(`skills.verdict.${check.verdict}` as TranslationKey)}
              </Text>
              <Text style={{ ...text(14, 20), color: C.text, marginTop: 10 }}>
                {t('skills.yourLevel')}:{' '}
                {t(`skills.level.${check.level}` as TranslationKey)}
              </Text>
              <Text style={{ ...text(14, 20), color: C.text }}>
                {t('skills.requiredLevel')}:{' '}
                {t(`skills.level.${check.required_level}` as TranslationKey)}
              </Text>
              <Text style={{ ...text(13, 18), color: C.muted, marginTop: 6 }}>
                {check.certification?.expires_at
                  ? t('skills.expiresOn', {
                    date: formatDateIST(check.certification.expires_at),
                  })
                  : t('skills.noExpiry')}
              </Text>
              {check.policy_is_demo && (
                <Text style={{
                  ...text(12, 16), color: C.amberDark, marginTop: 8,
                  fontFamily: FONT.semibold,
                }}>
                  DEMO · {t('skills.demoPolicy')}
                </Text>
              )}
            </Card>

            {isExpired(check) && (
              <Card style={{ borderColor: C.ng, backgroundColor: C.ngBg }}>
                <Text style={{
                  ...text(15, 21), fontFamily: FONT.semibold, color: C.ngDark,
                }}>
                  {t('skills.expiredWarning')}
                </Text>
              </Card>
            )}
            {!isExpired(check) && isExpiringSoon(check) && (
              <Card style={{ borderColor: C.amber, backgroundColor: C.amberBg }}>
                <Text style={{
                  ...text(15, 21), fontFamily: FONT.semibold, color: C.amberDark,
                }}>
                  {t('skills.expiringSoon')}
                </Text>
              </Card>
            )}

            <SectionTitle>{t('skills.backupsTitle')}</SectionTitle>
            {backups.length === 0 ? (
              <EmptyState icon="users" title={t('skills.noBackups')} />
            ) : backups.map((b, idx) => (
              <Card key={b.user_id}>
                <Text style={{
                  ...text(15, 20), fontFamily: FONT.semibold, color: C.text,
                }}>
                  {idx + 1}. {b.full_name} · {b.level}
                </Text>
                <Text style={{ ...text(13, 18), color: C.muted }}>
                  {t(`skills.level.${b.level}` as TranslationKey)}
                  {b.expires_at
                    ? ` · ${t('skills.expiresOn', { date: formatDateIST(b.expires_at) })}`
                    : ''}
                </Text>
              </Card>
            ))}

            {check.verdict !== 'OK' && (
              <>
                <Field
                  label={t('skills.reasonLabel')}
                  value={reason}
                  onChangeText={setReason}
                  placeholder={t('skills.reasonPlaceholder')}
                  accessibilityLabel={t('skills.reasonLabel')}
                />
                <PrimaryButton
                  title={t('skills.requestSignoff')}
                  loading={requesting}
                  onPress={requestSignoff}
                />
              </>
            )}
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
