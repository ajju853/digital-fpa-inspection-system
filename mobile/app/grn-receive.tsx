/** Receive GRN (SQM Phase 1) — stack route, 5 tabs unchanged.
 * Store Receiver/QE/QM register a supplier delivery; the lot lands
 * PENDING_IQC fully quarantined (IQC decision is SQM-2, by someone
 * other than the receiver). Blocked vendors are flagged before
 * submit — only a QM waiver on the web/QM account can override.
 * Industrial 3-card layout (Supplier → Material → Batch) matching
 * part-info.tsx; API payload, RBAC and idempotency unchanged. */
import React, { useCallback, useRef, useState } from 'react';
import {
  KeyboardAvoidingView, Platform, Pressable, RefreshControl,
  ScrollView, Text, TextInput, View,
} from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canReceiveGrn } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, IconTile,
  PrimaryButton, Screen, ScreenHeader, Skeleton, StickyFooter,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { useTheme } from '../src/lib/themeContext';
import { WEB_NO_OUTLINE, keyboardBehavior } from '../src/lib/layout';
import { cleanPartDisplayName, currentRevision, formatRevisionLabel } from '../src/lib/parts';
import { safeErrorMessage } from '../src/lib/validate';
import {
  MATERIAL_CATEGORIES,
  createGrn, fetchParts, fetchSuppliers, grnFormValid,
  receivingBlocked,
  type MaterialCategory, type PartOption, type SupplierOption,
} from '../src/lib/sqm';
import { enumLabel } from '../src/i18n';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});
const PART_CAP = 8;

function Pill({ label, fg, bg, border }: {
  label: string; fg: string; bg: string; border: string;
}) {
  return (
    <View style={{
      height: 22, paddingHorizontal: 8, borderRadius: R.pill,
      backgroundColor: bg, borderWidth: 1, borderColor: border,
      alignItems: 'center', justifyContent: 'center', flexShrink: 0,
    }}>
      <Text maxFontSizeMultiplier={1.2} numberOfLines={1} style={{
        color: fg, fontSize: 10.5, fontFamily: FONT.semibold,
        fontWeight: '600', includeFontPadding: false,
      }}>{label}</Text>
    </View>
  );
}

function supplierPill(status: SupplierOption['approval_status']) {
  if (status === 'APPROVED') return { fg: C.okDark, bg: C.okBg, border: C.ok };
  if (status === 'CONDITIONAL' || status === 'PROBATION') {
    return { fg: C.amberDark, bg: C.amberBg, border: C.amber };
  }
  return { fg: C.ngDark, bg: C.ngBg, border: C.ng };
}

function SearchBar({ label, placeholder, value, onChange }: {
  label: string; placeholder: string; value: string;
  onChange: (v: string) => void;
}) {
  const { t } = useApp();
  const [focused, setFocused] = useState(false);
  return (
    <View style={{
      flexDirection: 'row', alignItems: 'center', gap: 8,
      backgroundColor: C.inputBg, borderRadius: 12,
      borderWidth: focused ? 1.5 : 1,
      borderColor: focused ? C.text : C.border,
      paddingHorizontal: 12, minHeight: 48,
    }}>
      <Icon name="search" size={18} color={C.muted} />
      <TextInput accessibilityLabel={label} value={value}
        onChangeText={onChange} placeholder={placeholder}
        placeholderTextColor={C.muted}
        onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
        style={[{
          flex: 1, minWidth: 0, color: C.text, fontSize: 15,
          fontFamily: FONT.body, paddingVertical: 12,
        }, WEB_NO_OUTLINE]} />
      {value ? (
        <Pressable accessibilityRole="button" hitSlop={8}
          accessibilityLabel={t('grn.clearSearch')}
          onPress={() => onChange('')}
          style={{ width: 32, height: 32, alignItems: 'center',
            justifyContent: 'center', flexShrink: 0 }}>
          <Icon name="x" size={17} color={C.muted} />
        </Pressable>
      ) : null}
    </View>
  );
}

function Radio({ selected, isDaylight }: {
  selected: boolean; isDaylight: boolean;
}) {
  return (
    <View style={{
      width: 20, height: 20, borderRadius: 10, borderWidth: 2,
      flexShrink: 0, alignItems: 'center', justifyContent: 'center',
      borderColor: selected ? (isDaylight ? C.obsidian : C.lime) : C.faint,
      backgroundColor: selected && isDaylight ? C.obsidian : 'transparent',
    }}>
      {selected ? (
        <View style={{ width: 8, height: 8, borderRadius: 4,
          backgroundColor: C.lime }} />
      ) : null}
    </View>
  );
}

function CardHead({ step, title, right }: {
  step: number; title: string; right?: React.ReactNode;
}) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8,
      marginBottom: 10 }}>
      <Text style={{
        flex: 1, color: C.muted, fontFamily: FONT.semibold,
        fontWeight: '600', letterSpacing: 1.1, textTransform: 'uppercase',
        ...text(11.5, 15),
      }}>{`${step} · ${title}`}</Text>
      {right ?? null}
    </View>
  );
}

export default function GrnReceive() {
  const { user, t } = useApp();
  const router = useRouter();
  const [refreshing, setRefreshing] = useState(false);
  const { isDaylight } = useTheme();
  const [suppliers, setSuppliers] = useState<SupplierOption[] | null>(null);
  const [parts, setParts] = useState<PartOption[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [supplierQuery, setSupplierQuery] = useState('');
  const [partQuery, setPartQuery] = useState('');
  const [supplierOpen, setSupplierOpen] = useState(true);
  const [form, setForm] = useState({
    supplier_id: '', part_id: '',
    material_category: 'RAW_MATERIAL' as MaterialCategory,
    supplier_batch_no: '', qty_received: '', unit: 'NOS',
    storage_bin: '', invoice_no: '', po_no: '', expiry_date: '',
  });

  const load = useCallback(async () => {
    if (!canReceiveGrn(user)) return; // role gate before any fetch
    try {
      const [s, p] = await Promise.all([fetchSuppliers(), fetchParts()]);
      setSuppliers(s); setParts(p); setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
    }
  }, [user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try { await load(); } finally { setRefreshing(false); }
  }, [load]);

  const supplier = suppliers?.find((s) => s.id === form.supplier_id);
  const part = parts.find((p) => p.id === form.part_id);
  const blocked = receivingBlocked(supplier);

  const filteredSuppliers = (suppliers ?? []).filter((s) =>
    `${s.supplier_code} ${s.legal_name}`.toLowerCase()
      .includes(supplierQuery.toLowerCase()));
  const filteredParts = parts.filter((p) =>
    `${p.part_number} ${cleanPartDisplayName(p.name).name}`.toLowerCase()
      .includes(partQuery.toLowerCase()));
  const shownParts = filteredParts.slice(0, PART_CAP);

  const stepState = [
    !!form.supplier_id,
    !!form.part_id,
    !!form.supplier_batch_no.trim() && Number(form.qty_received) > 0,
  ];
  const activeStep = stepState.findIndex((d) => !d);
  const steps = [t('grn.stepSupplier'), t('grn.stepMaterial'),
    t('grn.stepBatch')];

  // Stable per form payload: retry after a lost response replays
  // server-side instead of registering the delivery twice; editing
  // the form is a new intent and gets a fresh id.
  const grnEventRef = useRef<{ key: string; id: string } | null>(null);
  const submit = async () => {
    if (busy || blocked || !grnFormValid(form)) return;
    setBusy(true);
    try {
      const payloadKey = JSON.stringify(form);
      if (grnEventRef.current?.key !== payloadKey) {
        grnEventRef.current = {
          key: payloadKey,
          id: `mobile-${Date.now()}-${Math.random()
            .toString(36).slice(2, 10)}`,
        };
      }
      const grn = await createGrn({
        client_event_id: grnEventRef.current.id,
        supplier_id: form.supplier_id,
        invoice_no: form.invoice_no.trim() || undefined,
        po_no: form.po_no.trim() || undefined,
        lines: [{
          part_id: form.part_id,
          // Current revision of the selected part (never oldest).
          part_revision_id: currentRevision(part)?.id,
          material_category: form.material_category,
          supplier_batch_no: form.supplier_batch_no.trim(),
          qty_received: Number(form.qty_received),
          unit: form.unit.trim() || 'NOS',
          storage_bin: form.storage_bin.trim() || undefined,
          expiry_date: form.expiry_date.trim() || undefined,
        }],
      });
      grnEventRef.current = null;
      const lot = grn.batches?.[0];
      setDone(t('grn.doneReceived', { grn: grn.grn_number })
        + (lot ? t('grn.doneLot', { lot: lot.internal_lot_code }) : ''));
      setForm((f) => ({
        ...f, supplier_batch_no: '', qty_received: '',
        invoice_no: '', po_no: '', expiry_date: '',
      }));
    } catch (e: any) {
      showAlert(t('grn.couldNotReceive'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const ready = canReceiveGrn(user) && suppliers !== null
    && suppliers.length > 0;
  const summary = [
    supplier?.supplier_code, part?.part_number,
    form.qty_received.trim()
      ? `${form.qty_received.trim()} ${form.unit.trim() || 'NOS'}` : null,
  ].filter(Boolean).join(' · ');

  return (
    <Screen>
      <ScreenHeader title={t('grn.title')} subtitle={t('grn.subtitle')}
        right={(
          <Pill label={t('grn.iqcHold')} fg={C.amberDark} bg={C.amberBg}
            border={C.amber} />
        )} />
      <KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)}
        style={{ flex: 1 }}>
        <ScrollView keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          refreshControl={(
            <RefreshControl refreshing={refreshing}
              onRefresh={onRefresh} tintColor={C.muted} />
          )}
          contentContainerStyle={{ padding: S.md, paddingBottom: 24,
            gap: S.sm }}>
          {!canReceiveGrn(user) ? (
            <EmptyState icon="lock" title={t('grn.notEnabled')}
              hint={t('grn.notEnabledHint')} />
          ) : (
            <>
              {loadError ? (
                <ErrorBox message={loadError} onRetry={load} />
              ) : null}
              {suppliers === null && !loadError
                ? <Skeleton height={160} /> : null}
              {done ? (
                <Card style={{ borderRadius: 16 }}>
                  <Text style={{
                    color: C.text, fontFamily: FONT.semibold,
                    fontWeight: '600', ...text(15, 21),
                  }}>{done}</Text>
                </Card>
              ) : null}
              {suppliers !== null && suppliers.length === 0 ? (
                <Card style={{ borderRadius: 16, padding: 16 }}>
                  <IconTile name="part" size={52} iconSize={26} />
                  <Text style={{ color: C.text, marginTop: 12,
                    fontFamily: FONT.heading, fontWeight: '700',
                    ...text(17, 22) }}>{t('grn.noSuppliers')}</Text>
                  <Text style={{ color: C.muted, marginTop: 5,
                    ...text(13, 18) }}>{t('grn.noSuppliersHint')}</Text>
                  <View style={{ marginTop: 14, borderRadius: 12,
                    borderWidth: 1, borderColor: C.border,
                    backgroundColor: C.surfaceMuted, padding: 12,
                    gap: 10 }}>
                    {[t('grn.setupStep1'), t('grn.setupStep2')]
                      .map((step, i) => (
                        <View key={step} style={{
                          flexDirection: 'row', gap: 10,
                          alignItems: 'flex-start' }}>
                          <View style={{ width: 24, height: 24,
                            borderRadius: 12, flexShrink: 0,
                            backgroundColor: C.obsidian,
                            alignItems: 'center',
                            justifyContent: 'center' }}>
                            <Text style={{ color: C.lime,
                              fontFamily: FONT.heading,
                              fontWeight: '700',
                              ...text(12, 15) }}>{i + 1}</Text>
                          </View>
                          <Text style={{ flex: 1, minWidth: 0,
                            color: C.text, fontFamily: FONT.semibold,
                            fontWeight: '600',
                            ...text(13.5, 18) }}>{step}</Text>
                        </View>
                      ))}
                  </View>
                  <View style={{ marginTop: 16 }}>
                    <PrimaryButton title={t('grn.refreshSuppliers')}
                      icon="sync" loading={refreshing}
                      onPress={onRefresh} />
                  </View>
                  <View style={{ marginTop: 8 }}>
                    <GhostButton title={t('grn.backHome')} icon="home"
                      onPress={() => router.replace('/(tabs)')} />
                  </View>
                  <View style={{ flexDirection: 'row', gap: 8,
                    alignItems: 'flex-start', marginTop: 14,
                    borderRadius: 12, borderWidth: 1,
                    borderColor: C.amber, backgroundColor: C.amberBg,
                    paddingHorizontal: 11, paddingVertical: 9 }}>
                    <Icon name="info" size={15} color={C.amberDark} />
                    <Text style={{ flex: 1, minWidth: 0,
                      color: C.amberDark, ...text(12, 16) }}>
                      {t('grn.receiverOnlyStrip')}
                    </Text>
                  </View>
                </Card>
              ) : suppliers !== null ? (
                <>
                  {/* Step strip */}
                  <View style={{ flexDirection: 'row', gap: 6 }}>
                    {steps.map((label, i) => {
                      const isDone = stepState[i];
                      const isActive = i === activeStep;
                      return (
                        <View key={label} style={{
                          flex: 1, minHeight: 34, borderRadius: R.pill,
                          borderWidth: 1, alignItems: 'center',
                          justifyContent: 'center', paddingHorizontal: 6,
                          backgroundColor: isActive ? C.lime
                            : isDone ? C.obsidian : C.surfaceMuted,
                          borderColor: isActive ? C.lime
                            : isDone ? C.border : C.border,
                          flexDirection: 'row', gap: 4,
                        }}>
                          <Text maxFontSizeMultiplier={1.2} numberOfLines={1}
                            style={{
                              flexShrink: 1, minWidth: 0,
                              color: isActive ? C.obsidian
                                : isDone ? C.lime : C.muted,
                              fontFamily: FONT.semibold, fontWeight: '600',
                              ...text(12, 16),
                            }}>
                            {`${i + 1} · ${label}`}
                          </Text>
                          {isDone ? (
                            <Icon name="check" size={13} color={C.lime} />
                          ) : null}
                        </View>
                      );
                    })}
                  </View>

                  {/* Card 1 — Supplier */}
                  <Card style={{ borderRadius: 16, padding: 14 }}>
                    <CardHead step={1} title={t('grn.supplier')}
                      right={supplier && !supplierOpen ? (
                        <Pressable accessibilityRole="button" hitSlop={8}
                          accessibilityLabel={t('grn.change')}
                          onPress={() => setSupplierOpen(true)}
                          style={{
                            height: 36, paddingHorizontal: 12,
                            borderRadius: R.pill, borderWidth: 1,
                            borderColor: C.border,
                            backgroundColor: C.surfaceMuted,
                            alignItems: 'center', justifyContent: 'center',
                          }}>
                          <Text style={{ color: C.text,
                            fontFamily: FONT.semibold, fontWeight: '600',
                            ...text(12.5, 16) }}>{t('grn.change')}</Text>
                        </Pressable>
                      ) : null} />
                    {supplier && !supplierOpen ? (
                      <View style={{
                        flexDirection: 'row', alignItems: 'center', gap: 10,
                        backgroundColor: C.primaryTint, borderWidth: 1,
                        borderColor: C.border, borderRadius: 14,
                        paddingHorizontal: 12, paddingVertical: 10,
                      }}>
                        <View style={{
                          width: 34, height: 34, borderRadius: 10,
                          backgroundColor: C.obsidian, alignItems: 'center',
                          justifyContent: 'center', flexShrink: 0,
                        }}>
                          <Icon name="check" size={18} color={C.lime} />
                        </View>
                        <View style={{ flex: 1, minWidth: 0 }}>
                          <Text numberOfLines={1} style={{
                            color: C.text, fontFamily: FONT.heading,
                            fontWeight: '700', fontVariant: ['tabular-nums'],
                            ...text(14.5, 19),
                          }}>{supplier.supplier_code}</Text>
                          <Text numberOfLines={1} style={{
                            color: C.muted, ...text(12.5, 17),
                          }}>{supplier.legal_name}</Text>
                        </View>
                        <Pill
                          label={enumLabel(t, 'grn.supplierStatus', supplier.approval_status)}
                          {...supplierPill(supplier.approval_status)} />
                      </View>
                    ) : (
                      <>
                        <SearchBar
                          label={t('grn.searchLabel',
                            { label: t('grn.supplier').toLowerCase() })}
                          placeholder={t('grn.filterPlaceholder',
                            { label: t('grn.supplier').toLowerCase() })}
                          value={supplierQuery}
                          onChange={setSupplierQuery} />
                        <View style={{
                          marginTop: 10, borderWidth: 1,
                          borderColor: C.border, borderRadius: 14,
                          overflow: 'hidden',
                        }}>
                          {filteredSuppliers.slice(0, 30).map((s, i) => {
                            const selected = form.supplier_id === s.id;
                            return (
                              <Pressable key={s.id}
                                accessibilityRole="button"
                                accessibilityLabel={`${t('grn.supplier')} ${s.supplier_code} — ${s.legal_name}`}
                                accessibilityState={{ selected }}
                                onPress={() => {
                                  setForm({ ...form, supplier_id: s.id });
                                  setSupplierOpen(false);
                                }}
                                style={({ pressed }) => ({
                                  opacity: pressed ? 0.92 : 1,
                                })}>
                                <View style={{
                                  flexDirection: 'row', alignItems: 'center',
                                  gap: 10, minHeight: 54,
                                  paddingHorizontal: 12, paddingVertical: 8,
                                  backgroundColor: selected
                                    ? C.primaryTint : C.card,
                                  borderTopWidth: i === 0 ? 0 : 1,
                                  borderTopColor: C.border,
                                }}>
                                  <Radio selected={selected}
                                    isDaylight={isDaylight} />
                                  <View style={{ flex: 1, minWidth: 0 }}>
                                    <Text numberOfLines={1} style={{
                                      color: C.text,
                                      fontFamily: FONT.heading,
                                      fontWeight: '700',
                                      fontVariant: ['tabular-nums'],
                                      ...text(14, 18),
                                    }}>{s.supplier_code}</Text>
                                    <Text numberOfLines={1} style={{
                                      color: C.muted, ...text(12.5, 17),
                                    }}>{s.legal_name}</Text>
                                  </View>
                                  <Pill
                                    label={enumLabel(t, 'grn.supplierStatus', s.approval_status)}
                                    {...supplierPill(s.approval_status)} />
                                </View>
                              </Pressable>
                            );
                          })}
                          {filteredSuppliers.length === 0 ? (
                            <Text style={{ color: C.muted, padding: 12,
                              ...text(13, 17) }}>
                              {t('grn.noMatches',
                                { label: t('grn.supplier').toLowerCase() })}
                            </Text>
                          ) : null}
                        </View>
                      </>
                    )}
                    {blocked ? (
                      <View accessibilityLiveRegion="assertive" style={{
                        backgroundColor: C.ng, borderRadius: 10,
                        padding: 12, marginTop: 10,
                      }}>
                        <Text style={{
                          color: '#fff', fontFamily: FONT.heading,
                          fontWeight: '700', ...text(14, 19),
                        }}>
                          {t('grn.blockedBanner')}
                        </Text>
                      </View>
                    ) : null}
                  </Card>

                  {/* Card 2 — Part & category */}
                  <Card style={{ borderRadius: 16, padding: 14 }}>
                    <CardHead step={2} title={t('grn.partCategory')}
                      right={(
                        <Text style={{ color: C.muted,
                          fontFamily: FONT.semibold, fontWeight: '600',
                          letterSpacing: 0.8, textTransform: 'uppercase',
                          ...text(11, 15) }}>
                          {t('grn.partsCount', { count: parts.length })}
                        </Text>
                      )} />
                    <SearchBar
                      label={t('grn.searchLabel',
                        { label: t('grn.part').toLowerCase() })}
                      placeholder={t('grn.filterPlaceholder',
                        { label: t('grn.part').toLowerCase() })}
                      value={partQuery} onChange={setPartQuery} />
                    <View style={{
                      marginTop: 10, borderWidth: 1,
                      borderColor: C.border, borderRadius: 14,
                      overflow: 'hidden',
                    }}>
                      {shownParts.map((p, i) => {
                        const selected = form.part_id === p.id;
                        const clean = cleanPartDisplayName(p.name);
                        const rev = formatRevisionLabel(
                          currentRevision(p)?.revision_code);
                        return (
                          <Pressable key={p.id} accessibilityRole="button"
                            accessibilityLabel={`${t('grn.part')} ${p.part_number} — ${clean.name}`}
                            accessibilityState={{ selected }}
                            onPress={() => setForm(
                              { ...form, part_id: p.id })}
                            style={({ pressed }) => ({
                              opacity: pressed ? 0.92 : 1,
                            })}>
                            <View style={{
                              flexDirection: 'row', alignItems: 'center',
                              gap: 10, minHeight: 54,
                              paddingHorizontal: 12, paddingVertical: 8,
                              backgroundColor: selected
                                ? C.primaryTint : C.card,
                              borderTopWidth: i === 0 ? 0 : 1,
                              borderTopColor: C.border,
                            }}>
                              <Radio selected={selected}
                                isDaylight={isDaylight} />
                              <View style={{ flex: 1, minWidth: 0 }}>
                                <View style={{ flexDirection: 'row',
                                  alignItems: 'center', gap: 6 }}>
                                  <Text numberOfLines={1} style={{
                                    color: C.text, fontFamily: FONT.heading,
                                    fontWeight: '700', flexShrink: 1,
                                    fontVariant: ['tabular-nums'],
                                    ...text(14, 18),
                                  }}>{p.part_number}</Text>
                                  {clean.isUnapproved ? (
                                    <Pill label={t('partInfo.unapproved')}
                                      fg={C.amberDark} bg={C.amberBg}
                                      border={C.amber} />
                                  ) : null}
                                </View>
                                <Text numberOfLines={1} style={{
                                  color: C.muted, ...text(12.5, 17),
                                }}>{clean.name}</Text>
                              </View>
                              {rev ? (
                                <Pill label={rev} fg={C.lime}
                                  bg={C.obsidian} border={C.obsidian} />
                              ) : null}
                            </View>
                          </Pressable>
                        );
                      })}
                      {filteredParts.length === 0 ? (
                        <Text style={{ color: C.muted, padding: 12,
                          ...text(13, 17) }}>
                          {t('grn.noMatches',
                            { label: t('grn.part').toLowerCase() })}
                        </Text>
                      ) : null}
                    </View>
                    {filteredParts.length > shownParts.length ? (
                      <Text style={{ color: C.muted, marginTop: 8,
                        ...text(12.5, 17) }}>
                        {t('grn.showing', {
                          shown: shownParts.length,
                          total: filteredParts.length,
                        })}
                      </Text>
                    ) : null}
                    <Text style={{ color: C.muted, marginTop: 14,
                      marginBottom: 8, fontFamily: FONT.semibold,
                      fontWeight: '600', letterSpacing: 0.8,
                      textTransform: 'uppercase', ...text(11.5, 15) }}>
                      {t('grn.materialCategory')}
                    </Text>
                    <View style={{ flexDirection: 'row', flexWrap: 'wrap',
                      gap: 8 }}>
                      {MATERIAL_CATEGORIES.map((c) => {
                        const selected = form.material_category === c;
                        return (
                          <Pressable key={c} accessibilityRole="button"
                            accessibilityLabel={t('grn.categoryA11y',
                              { label: enumLabel(t, 'grn.category', c) })}
                            accessibilityState={{ selected }}
                            onPress={() => setForm(
                              { ...form, material_category: c })}
                            style={{
                              minHeight: 48, paddingHorizontal: 14,
                              borderRadius: R.pill, borderWidth: 1,
                              alignItems: 'center', justifyContent: 'center',
                              backgroundColor: selected
                                ? C.obsidian : C.surfaceMuted,
                              borderColor: selected
                                ? C.obsidian : C.border,
                            }}>
                            <Text maxFontSizeMultiplier={1.2}
                              numberOfLines={1} style={{
                                color: selected ? C.lime : C.muted,
                                fontFamily: FONT.semibold,
                                fontWeight: '600', ...text(13, 17),
                              }}>
                              {enumLabel(t, 'grn.category', c)}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                  </Card>

                  {/* Card 3 — Receipt & batch */}
                  <Card style={{ borderRadius: 16, padding: 14 }}>
                    <CardHead step={3} title={t('grn.receiptBatch')} />
                    <View style={{ flexDirection: 'row', gap: 10 }}>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.supplierBatch')}
                          value={form.supplier_batch_no}
                          onChangeText={(v: string) => setForm(
                            { ...form, supplier_batch_no: v })} />
                      </View>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.storageBin')}
                          value={form.storage_bin}
                          onChangeText={(v: string) => setForm(
                            { ...form, storage_bin: v })} />
                      </View>
                    </View>
                    <View style={{ flexDirection: 'row', gap: 10 }}>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.qtyReceived')}
                          keyboardType="numeric" value={form.qty_received}
                          onChangeText={(v: string) => setForm(
                            { ...form, qty_received: v })} />
                      </View>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.unit')} value={form.unit}
                          onChangeText={(v: string) => setForm(
                            { ...form, unit: v })} />
                      </View>
                    </View>
                    <View style={{ flexDirection: 'row', gap: 10 }}>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.invoiceNo')}
                          value={form.invoice_no}
                          onChangeText={(v: string) => setForm(
                            { ...form, invoice_no: v })} />
                      </View>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <Field label={t('grn.poNo')} value={form.po_no}
                          onChangeText={(v: string) => setForm(
                            { ...form, po_no: v })} />
                      </View>
                    </View>
                    <Field label={t('grn.expiryDate')}
                      value={form.expiry_date}
                      placeholder="YYYY-MM-DD"
                      onChangeText={(v: string) => setForm(
                        { ...form, expiry_date: v })} />
                  </Card>
                </>
              ) : null}
            </>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
      {ready ? (
        <StickyFooter>
          <View style={{ flexDirection: 'row', alignItems: 'center',
            gap: 8, marginBottom: 10 }}>
            <Text numberOfLines={1} style={{
              flex: 1, minWidth: 0, color: C.muted,
              fontFamily: FONT.semibold, fontWeight: '600',
              fontVariant: ['tabular-nums'], ...text(12.5, 17),
            }}>{summary || t('grn.subtitle')}</Text>
            <View style={{ width: 7, height: 7, borderRadius: 4,
              backgroundColor: C.amber, flexShrink: 0 }} />
            <Text numberOfLines={1} style={{
              color: C.amberDark, fontFamily: FONT.semibold,
              fontWeight: '600', flexShrink: 0, ...text(12.5, 17),
            }}>{t('grn.pendingIqc')}</Text>
          </View>
          <PrimaryButton title={t('grn.title')} loading={busy}
            disabled={!grnFormValid(form) || blocked} onPress={submit} />
        </StickyFooter>
      ) : null}
    </Screen>
  );
}
