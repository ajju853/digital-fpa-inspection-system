/** Receive GRN (SQM Phase 1) — stack route, 5 tabs unchanged.
 * Store Receiver/QE/QM register a supplier delivery; the lot lands
 * PENDING_IQC fully quarantined (IQC decision is SQM-2, by someone
 * other than the receiver). Blocked vendors are flagged before
 * submit — only a QM waiver on the web/QM account can override. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { showAlert } from '../src/lib/alert';
import { useApp } from '../src/lib/store';
import { canReceiveGrn } from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, PrimaryButton, Screen,
  ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  MATERIAL_CATEGORIES,
  createGrn, fetchParts, fetchSuppliers, grnFormValid,
  receivingBlocked,
  type MaterialCategory, type PartOption, type SupplierOption,
} from '../src/lib/sqm';
import type { TranslationKey } from '../src/i18n';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

function Picker<T extends { id: string }>(props: {
  label: string; items: T[]; selectedId: string;
  render: (item: T) => string; onPick: (id: string) => void;
}) {
  const { t } = useApp();
  const [query, setQuery] = useState('');
  const filtered = props.items.filter((item) =>
    props.render(item).toLowerCase().includes(query.toLowerCase()));
  return (
    <View>
      <Field label={t('grn.searchLabel', { label: props.label.toLowerCase() })}
        value={query} onChangeText={setQuery}
        placeholder={t('grn.filterPlaceholder',
          { label: props.label.toLowerCase() })} />
      {filtered.slice(0, 30).map((item) => {
        const selected = props.selectedId === item.id;
        return (
          <Pressable key={item.id} accessibilityRole="button"
            accessibilityLabel={`${props.label} ${props.render(item)}`}
            accessibilityState={{ selected }}
            onPress={() => props.onPick(item.id)}
            style={{ minHeight: 48, justifyContent: 'center' }}>
            <Text style={{
              color: selected ? C.text : C.muted,
              fontFamily: FONT.semibold, fontWeight: '600',
              ...text(15, 19),
            }}>
              {selected ? t('grn.selectedItem', { item: props.render(item) })
                : props.render(item)}
            </Text>
          </Pressable>
        );
      })}
      {filtered.length === 0 ? (
        <Text style={{ color: C.muted, ...text(13, 17) }}>
          {t('grn.noMatches', { label: props.label.toLowerCase() })}
        </Text>
      ) : null}
    </View>
  );
}

export default function GrnReceive() {
  const { user, t } = useApp();
  const insets = useSafeAreaInsets();
  const [suppliers, setSuppliers] = useState<SupplierOption[] | null>(null);
  const [parts, setParts] = useState<PartOption[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [form, setForm] = useState({
    supplier_id: '', part_id: '',
    material_category: 'RAW_MATERIAL' as MaterialCategory,
    supplier_batch_no: '', qty_received: '', unit: 'NOS',
    storage_bin: '', invoice_no: '', po_no: '',
  });

  const load = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([fetchSuppliers(), fetchParts()]);
      setSuppliers(s); setParts(p); setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const supplier = suppliers?.find((s) => s.id === form.supplier_id);
  const blocked = receivingBlocked(supplier);

  const submit = async () => {
    setBusy(true);
    try {
      const grn = await createGrn({
        client_event_id: `mobile-${Date.now()}-${Math.random()
          .toString(36).slice(2, 10)}`,
        supplier_id: form.supplier_id,
        invoice_no: form.invoice_no.trim() || undefined,
        po_no: form.po_no.trim() || undefined,
        lines: [{
          part_id: form.part_id,
          material_category: form.material_category,
          supplier_batch_no: form.supplier_batch_no.trim(),
          qty_received: Number(form.qty_received),
          unit: form.unit.trim() || 'NOS',
          storage_bin: form.storage_bin.trim() || undefined,
        }],
      });
      const lot = grn.batches?.[0];
      setDone(t('grn.doneReceived', { grn: grn.grn_number })
        + (lot ? t('grn.doneLot', { lot: lot.internal_lot_code }) : ''));
      setForm((f) => ({
        ...f, supplier_batch_no: '', qty_received: '',
        invoice_no: '', po_no: '',
      }));
    } catch (e: any) {
      showAlert(t('grn.couldNotReceive'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  return (
    <Screen>
      <ScreenHeader title={t('grn.title')}
        subtitle={t('grn.subtitle')} />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
      }}>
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
              <Card>
                <Text style={{
                  color: C.text, fontFamily: FONT.semibold,
                  fontWeight: '600', ...text(15, 21),
                }}>{done}</Text>
              </Card>
            ) : null}
            {suppliers !== null && suppliers.length === 0 ? (
              <EmptyState icon="part" title={t('grn.noSuppliers')}
                hint={t('grn.noSuppliersHint')} />
            ) : suppliers !== null ? (
              <Card>
                <SectionTitle>{t('grn.deliveryDetails')}</SectionTitle>
                <Picker label={t('grn.supplier')} items={suppliers}
                  selectedId={form.supplier_id}
                  render={(s) => `${s.supplier_code} — ${s.legal_name} `
                    + `(${t(`grn.supplierStatus.${s.approval_status}` as TranslationKey)})`}
                  onPick={(id) => setForm({ ...form, supplier_id: id })} />
                {blocked ? (
                  <View accessibilityLiveRegion="assertive" style={{
                    backgroundColor: C.ng, borderRadius: 10,
                    padding: 12, marginVertical: 8,
                  }}>
                    <Text style={{
                      color: '#fff', fontFamily: FONT.heading,
                      fontWeight: '700', ...text(14, 19),
                    }}>
                      {t('grn.blockedBanner')}
                    </Text>
                  </View>
                ) : null}
                <Picker label={t('grn.part')} items={parts}
                  selectedId={form.part_id}
                  render={(p) => `${p.part_number} — ${p.name}`}
                  onPick={(id) => setForm({ ...form, part_id: id })} />
                <Text style={{ color: C.muted, marginTop: 8,
                  ...text(13, 17) }}>{t('grn.materialCategory')}</Text>
                {MATERIAL_CATEGORIES.map((c) => (
                  <Pressable key={c} accessibilityRole="button"
                    accessibilityLabel={t('grn.categoryA11y',
                      { label: t(`grn.category.${c}` as TranslationKey) })}
                    accessibilityState={{
                      selected: form.material_category === c }}
                    onPress={() => setForm(
                      { ...form, material_category: c })}
                    style={{ minHeight: 48, justifyContent: 'center' }}>
                    <Text style={{
                      color: form.material_category === c
                        ? C.text : C.muted,
                      fontFamily: FONT.semibold, fontWeight: '600',
                      ...text(15, 19),
                    }}>
                      {form.material_category === c
                        ? t('grn.selectedItem',
                            { item: t(`grn.category.${c}` as TranslationKey) })
                        : t(`grn.category.${c}` as TranslationKey)}
                    </Text>
                  </Pressable>
                ))}
                <Field label={t('grn.supplierBatch')}
                  value={form.supplier_batch_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, supplier_batch_no: v })} />
                <Field label={t('grn.qtyReceived')} keyboardType="numeric"
                  value={form.qty_received}
                  onChangeText={(v: string) => setForm(
                    { ...form, qty_received: v })} />
                <Field label={t('grn.unit')} value={form.unit}
                  onChangeText={(v: string) => setForm(
                    { ...form, unit: v })} />
                <Field label={t('grn.storageBin')} value={form.storage_bin}
                  onChangeText={(v: string) => setForm(
                    { ...form, storage_bin: v })} />
                <Field label={t('grn.invoiceNo')} value={form.invoice_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, invoice_no: v })} />
                <Field label={t('grn.poNo')} value={form.po_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, po_no: v })} />
                <PrimaryButton title={t('grn.title')} loading={busy}
                  disabled={!grnFormValid(form)} onPress={submit} />
              </Card>
            ) : null}
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
