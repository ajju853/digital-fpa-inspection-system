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
  CATEGORY_LABELS, MATERIAL_CATEGORIES, STATUS_LABELS,
  createGrn, fetchParts, fetchSuppliers, grnFormValid,
  receivingBlocked,
  type MaterialCategory, type PartOption, type SupplierOption,
} from '../src/lib/sqm';

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

function Picker<T extends { id: string }>(props: {
  label: string; items: T[]; selectedId: string;
  render: (item: T) => string; onPick: (id: string) => void;
}) {
  const [query, setQuery] = useState('');
  const filtered = props.items.filter((item) =>
    props.render(item).toLowerCase().includes(query.toLowerCase()));
  return (
    <View>
      <Field label={`Search ${props.label.toLowerCase()}`}
        value={query} onChangeText={setQuery}
        placeholder={`Type to filter ${props.label.toLowerCase()}…`} />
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
              {selected ? 'Selected: ' : ''}{props.render(item)}
            </Text>
          </Pressable>
        );
      })}
      {filtered.length === 0 ? (
        <Text style={{ color: C.muted, ...text(13, 17) }}>
          No {props.label.toLowerCase()} matches.
        </Text>
      ) : null}
    </View>
  );
}

export default function GrnReceive() {
  const { user } = useApp();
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
      setDone(`${grn.grn_number} received`
        + (lot ? ` — lot ${lot.internal_lot_code} is PENDING IQC `
          + '(quarantined, do not use). Print the lot label from '
          + 'the web Suppliers page.' : ''));
      setForm((f) => ({
        ...f, supplier_batch_no: '', qty_received: '',
        invoice_no: '', po_no: '',
      }));
    } catch (e: any) {
      showAlert('Could not receive GRN', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  return (
    <Screen>
      <ScreenHeader title="Receive GRN"
        subtitle="Supplier material · lot stays quarantined pending IQC" />
      <ScrollView contentContainerStyle={{
        padding: S.md, paddingBottom: insets.bottom + 24, gap: S.sm,
      }}>
        {!canReceiveGrn(user) ? (
          <EmptyState icon="lock" title="Receiving not enabled"
            hint="GRN receiving is for Store Receiver / QE / QM. Inspectors view lots but never receive — the receiver cannot decide IQC." />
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
              <EmptyState icon="part" title="No suppliers yet"
                hint="Quality must add suppliers and ASL part mappings on the web portal before receiving." />
            ) : suppliers !== null ? (
              <Card>
                <SectionTitle>Delivery details</SectionTitle>
                <Picker label="Supplier" items={suppliers}
                  selectedId={form.supplier_id}
                  render={(s) => `${s.supplier_code} — ${s.legal_name} `
                    + `(${STATUS_LABELS[s.approval_status]})`}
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
                      ✕ VENDOR NOT APPROVED — receiving is paused. This GRN
                      will be rejected unless the Quality Manager
                      grants an audited waiver.
                    </Text>
                  </View>
                ) : null}
                <Picker label="Part" items={parts}
                  selectedId={form.part_id}
                  render={(p) => `${p.part_number} — ${p.name}`}
                  onPick={(id) => setForm({ ...form, part_id: id })} />
                <Text style={{ color: C.muted, marginTop: 8,
                  ...text(13, 17) }}>Material category</Text>
                {MATERIAL_CATEGORIES.map((c) => (
                  <Pressable key={c} accessibilityRole="button"
                    accessibilityLabel={`Category ${CATEGORY_LABELS[c]}`}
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
                      {form.material_category === c ? 'Selected: ' : ''}
                      {CATEGORY_LABELS[c]}
                    </Text>
                  </Pressable>
                ))}
                <Field label="Supplier batch no *"
                  value={form.supplier_batch_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, supplier_batch_no: v })} />
                <Field label="Quantity received *" keyboardType="numeric"
                  value={form.qty_received}
                  onChangeText={(v: string) => setForm(
                    { ...form, qty_received: v })} />
                <Field label="Unit" value={form.unit}
                  onChangeText={(v: string) => setForm(
                    { ...form, unit: v })} />
                <Field label="Storage bin" value={form.storage_bin}
                  onChangeText={(v: string) => setForm(
                    { ...form, storage_bin: v })} />
                <Field label="Invoice no" value={form.invoice_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, invoice_no: v })} />
                <Field label="PO no" value={form.po_no}
                  onChangeText={(v: string) => setForm(
                    { ...form, po_no: v })} />
                <PrimaryButton title="Receive GRN" loading={busy}
                  disabled={!grnFormValid(form)} onPress={submit} />
              </Card>
            ) : null}
          </>
        )}
      </ScrollView>
    </Screen>
  );
}
