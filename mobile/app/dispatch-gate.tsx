/** Dispatch & Label Verification Gate (Module 1) — stack route,
 * 5 tabs unchanged. Dock scanner: pick shipment, scan internal lot
 * + customer label, server verdict fail-closed. BLOCK shows a
 * full-width red HARD BLOCK card with the exact failing reason,
 * Notify QE / Open Hold shortcuts, and the last OK scan strip.
 * Offline never issues an optimistic DISPATCH OK. */
import React, { useCallback, useRef, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canVerifyDispatch, canViewDispatch } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  DispatchScan, DispatchSession, fetchDispatchSessions, fmtQty,
  isOfflineError, lastOkScan, parseCustomerLabel, scanDispatchBox,
} from '../src/lib/dispatch';
import type { TranslationKey } from '../src/i18n';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function DispatchGate() {
  const router = useRouter();
  const { user, t } = useApp();
  const insets = useSafeAreaInsets();
  const [sessions, setSessions] = useState<DispatchSession[] | null>(
    null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [lotCode, setLotCode] = useState('');
  const [label, setLabel] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<DispatchScan | null>(null);
  const eventId = useRef(
    `mobile-dsp-${Date.now().toString(36)}-`
    + Math.random().toString(36).slice(2, 12));

  const load = useCallback(async () => {
    if (!canViewDispatch(user)) return;
    try {
      const res = await fetchDispatchSessions();
      setSessions(res.data ?? []);
      setLoadError(null);
      setOffline(false);
      setSelectedId((prev) => prev
        ?? (res.data ?? []).find((s) => s.status !== 'CLOSED')?.id
        ?? null);
    } catch (e) {
      if (isOfflineError(e)) setOffline(true);
      setLoadError(safeErrorMessage(e));
    }
  }, [user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const selected = (sessions ?? [])
    .find((s) => s.id === selectedId) ?? null;
  const preview = parseCustomerLabel(label);
  const lastOk = lastOkScan(result?.session ?? selected);

  const verify = async () => {
    if (!selected || busy) return;
    setBusy(true);
    try {
      const scan = await scanDispatchBox(selected.id, {
        client_event_id: eventId.current,
        internal_lot_code: lotCode.trim(),
        customer_label_raw: label.trim(),
      });
      eventId.current = `mobile-dsp-${Date.now().toString(36)}-`
        + Math.random().toString(36).slice(2, 12);
      setResult(scan);
      setOffline(false);
      if (scan.session) {
        setSessions((prev) => (prev ?? []).map((s) =>
          s.id === scan.session!.id ? scan.session! : s));
      }
    } catch (e) {
      // Fail-closed offline: no verdict, no optimistic OK.
      if (isOfflineError(e)) {
        setOffline(true);
        setResult(null);
      } else {
        showAlert(t('dispatch.title'), safeErrorMessage(e));
      }
    } finally {
      setBusy(false);
    }
  };

  const statusText = (status: string) => {
    const key = `dispatch.status.${status}` as TranslationKey;
    return t(key) === key ? status : t(key);
  };

  return (
    <Screen>
      <ScreenHeader title={t('dispatch.title')}
        subtitle={t('dispatch.subtitle')} />
      <ScrollView
        contentContainerStyle={{
          padding: S.md, paddingBottom: insets.bottom + S.lg, gap: 12,
        }}
        keyboardShouldPersistTaps="handled">
        {!canViewDispatch(user) ? (
          <EmptyState icon="lock" title={t('dispatch.noAccess')} />
        ) : (
          <>
            {offline && (
              <View accessibilityRole="alert" style={{
                backgroundColor: C.amberBg, borderColor: C.amber,
                borderWidth: 1, borderRadius: 14, padding: 16,
              }}>
                <Text style={[text(18, 24), {
                  color: C.amberDark, fontFamily: FONT.heading,
                  fontWeight: '800',
                }]}>{t('dispatch.offlineTitle')}</Text>
                <Text style={[text(14, 20), { color: C.text }]}>
                  {t('dispatch.offlineBody')}</Text>
              </View>
            )}
            {loadError && !offline && (
              <ErrorBox message={loadError} onRetry={load} />)}
            <SectionTitle>{t('dispatch.pickSession')}</SectionTitle>
            {sessions === null ? <Skeleton />
              : sessions.length === 0 ? (
                <EmptyState icon="barcode"
                  title={t('dispatch.noSessions')}
                  hint={t('dispatch.noSessionsHint')} />)
              : sessions.map((s) => {
                const active = s.id === selectedId;
                return (
                  <Pressable key={s.id} accessibilityRole="button"
                    accessibilityState={{ selected: active }}
                    onPress={() => { setSelectedId(s.id);
                      setResult(null); }}
                    style={{
                      backgroundColor: C.card, borderRadius: 14,
                      borderWidth: 1,
                      borderColor: active ? C.primary : C.border,
                      padding: 14,
                    }}>
                    <Text style={[text(16, 22), {
                      color: C.text, fontFamily: FONT.heading,
                      fontWeight: '700',
                      fontVariant: ['tabular-nums'],
                    }]}>
                      {s.dispatch_no}
                      {s.is_demo ? `  ${t('dispatch.demo')}` : ''}
                      {'  ·  '}{statusText(s.status)}
                    </Text>
                    <Text style={[text(13, 18), { color: C.muted }]}>
                      {t('dispatch.sessionLine', {
                        customer: s.customer_name, dock: s.dock_code,
                        part: s.expected_part_number ?? '—',
                        rev: s.expected_revision_code ?? '—',
                      })}
                    </Text>
                    <Text style={[text(13, 18), {
                      color: C.muted, fontVariant: ['tabular-nums'],
                    }]}>
                      {t('dispatch.qtyLine', {
                        cleared: fmtQty(s.cleared_qty),
                        expected: fmtQty(s.expected_qty),
                      })}
                    </Text>
                  </Pressable>
                );
              })}

            {selected && canVerifyDispatch(user)
              && selected.status !== 'CLOSED' && (
              <Card>
                <Field label={t('dispatch.lotCode')} value={lotCode}
                  onChangeText={setLotCode} autoCapitalize="characters"
                  placeholder={t('dispatch.lotPlaceholder')} />
                <Field label={t('dispatch.label')} value={label}
                  onChangeText={setLabel} autoCapitalize="characters"
                  placeholder={t('dispatch.labelPlaceholder')} />
                <Text style={[text(12, 16), {
                  color: C.muted, fontVariant: ['tabular-nums'],
                }]}>
                  {t('dispatch.parsed', {
                    part: preview.part_no ?? '—',
                    rev: preview.rev ?? '—',
                    qty: preview.qty ?? '—',
                  })}
                </Text>
                <PrimaryButton
                  title={busy ? t('dispatch.verifying')
                    : t('dispatch.verify')}
                  onPress={verify} loading={busy} disabled={busy} />
              </Card>
            )}
            {selected && !canVerifyDispatch(user) && (
              <Text style={[text(13, 18), { color: C.muted }]}>
                {t('dispatch.noAccess')}</Text>
            )}

            {result?.verdict === 'OK' && (
              <View accessibilityRole="alert" style={{
                backgroundColor: C.okBg, borderColor: C.ok,
                borderWidth: 1, borderRadius: 14, padding: 16,
              }}>
                <Text style={[text(22, 28), {
                  color: C.okDark, fontFamily: FONT.heading,
                  fontWeight: '800',
                }]}>{t('dispatch.okTitle')}</Text>
                <Text style={[text(14, 20), { color: C.text }]}>
                  {t('dispatch.okBody', {
                    dispatchNo: result.session?.dispatch_no
                      ?? selected?.dispatch_no ?? '',
                    cleared: fmtQty(result.session?.cleared_qty),
                    expected: fmtQty(result.session?.expected_qty),
                  })}
                </Text>
              </View>
            )}
            {result?.verdict === 'BLOCK' && (
              <View accessibilityRole="alert" style={{
                backgroundColor: C.ng, borderRadius: 14, padding: 18,
              }}>
                <Text style={[text(26, 32), {
                  color: '#FFFFFF', fontFamily: FONT.heading,
                  fontWeight: '800',
                }]}>{t('dispatch.blockTitle')}</Text>
                <Text style={[text(15, 21), { color: '#FFFFFF' }]}>
                  {t('dispatch.blockBody')}</Text>
                {result.blocking_reasons.map((r) => (
                  <Text key={r.code} style={[text(15, 21), {
                    color: '#FFFFFF', fontWeight: '700',
                  }]}>
                    {r.code}: {r.message}
                  </Text>
                ))}
                <View style={{ flexDirection: 'row', gap: 10,
                  marginTop: 12, flexWrap: 'wrap' }}>
                  <GhostButton title={t('dispatch.notifyQe')}
                    onPress={() => showAlert(t('dispatch.notifyQe'),
                      t('dispatch.notifyQeBody'))} />
                  <GhostButton title={t('dispatch.openHold')}
                    onPress={() => router.push({
                      pathname: '/containment',
                      params: {
                        partId: selected?.expected_part_id ?? '',
                        partNumber:
                          selected?.expected_part_number ?? '',
                        partRevisionId:
                          selected?.expected_revision_id ?? '',
                        batchLot: result.internal_lot_code,
                      },
                    } as any)} />
                </View>
              </View>
            )}

            <Card>
              <Text style={[text(13, 18), {
                color: C.muted, fontVariant: ['tabular-nums'],
              }]}>
                {lastOk
                  ? t('dispatch.lastOk', {
                    lot: lastOk.internal_lot_code,
                    part: lastOk.parsed_part_no ?? '—',
                    rev: lastOk.parsed_rev ?? '—',
                    qty: lastOk.parsed_qty ?? '—',
                  })
                  : t('dispatch.noLastOk')}
              </Text>
              <GhostButton title={t('dispatch.refresh')}
                onPress={load} />
            </Card>
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
