/**
 * Production change + change-trigger FPA.
 *
 * Record a mould / material / operator / shift change; the server applies
 * the configured trigger rules and, when required, creates a PENDING FPA
 * requirement and notifies Inspector + QE in-app. This screen never
 * decides the rule outcome itself and never claims an approval.
 * The pending-requirements work queue (with reasons) is shown below the
 * form; QE/QM can confirm or waive from here.
 * Obsidian & Acid-Lime: white form card, black/lime change-type pills,
 * lime CTA, dark pending-requirements queue.
 */
import React, { useCallback, useRef, useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, TextInput, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { Stack, useFocusEffect } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Machine, Part } from '../src/lib/types';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton, Screen,
  SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatDateTime } from '../src/lib/intelligence';
import {
  CHANGE_TYPES, CHANGE_TYPE_LABEL, ChangeType, FpaRequirement,
  ProductionChangeInput, changeOutcomeMessage, fetchFpaRequirements,
  isOpenRequirement, recordProductionChange, requirementStatusLabel,
  reviewFpaRequirement, validateProductionChange,
} from '../src/lib/fpaTriggers';

function newClientEventId(): string {
  return `mobile-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const VALUE_FIELDS: Partial<Record<ChangeType, {
  prev: keyof ProductionChangeInput; next: keyof ProductionChangeInput;
  prevLabel: string; nextLabel: string;
}>> = {
  MOULD: { prev: 'previous_mould', next: 'new_mould',
           prevLabel: 'Previous mould', nextLabel: 'New mould *' },
  MATERIAL: { prev: 'previous_material', next: 'new_material',
              prevLabel: 'Previous material', nextLabel: 'New material *' },
  OPERATOR: { prev: 'previous_operator', next: 'new_operator',
              prevLabel: 'Previous operator', nextLabel: 'New operator *' },
  SHIFT: { prev: 'previous_shift', next: 'new_shift',
           prevLabel: 'Previous shift', nextLabel: 'New shift *' },
};

/** Light-surface field for the white form card (same state/validation). */
function WhiteField({ label, error, ...props }: any) {
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={{ color: '#5A6577', fontSize: 12, fontWeight: '800', letterSpacing: 0.6, marginBottom: 6 }}>{label.toUpperCase()}</Text>
      <TextInput placeholderTextColor="#8A94A6" accessibilityLabel={label}
        style={{ minHeight: 52, borderRadius: 16, backgroundColor: '#EEF1F6', borderWidth: 1,
          borderColor: error ? C.ng : '#E5E9F2', paddingHorizontal: 14, paddingVertical: 12,
          color: '#14161A', fontSize: 15, ...(props.multiline ? { minHeight: 84, textAlignVertical: 'top' as const } : null) }}
        {...props} />
      {error ? <Text accessibilityLiveRegion="polite" style={{ color: '#B42318', fontSize: 13, fontWeight: '600', marginTop: 5 }}>{error}</Text> : null}
    </View>
  );
}

export default function ProductionChange() {
  const { user } = useApp();
  const canReview = (user?.permissions ?? []).includes('inspections:review');
  const [machines, setMachines] = useState<Machine[]>([]);
  const [parts, setParts] = useState<Part[]>([]);
  const [machine, setMachine] = useState<Machine | null>(null);
  const [part, setPart] = useState<Part | null>(null);
  const [types, setTypes] = useState<ChangeType[]>(['MOULD']);
  const [values, setValues] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState('');
  const [requirements, setRequirements] = useState<FpaRequirement[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [waiveFor, setWaiveFor] = useState<string | null>(null);
  const [waiveRemarks, setWaiveRemarks] = useState('');
  // One client_event_id per form instance: a double-tap / retry replays the
  // same event server-side instead of creating a duplicate requirement.
  const clientEventId = useRef(newClientEventId());

  const load = useCallback(async (refresh = false) => {
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const [machinePage, partPage, reqs] = await Promise.all([
        api<any>('/machines?page_size=200&is_active=true'),
        api<any>('/parts?page_size=200'),
        fetchFpaRequirements(),
      ]);
      setMachines((machinePage.data ?? []).filter((m: Machine) => m.is_active !== false));
      setParts((partPage.data ?? partPage ?? []).filter((p: Part) => p.is_active !== false));
      setRequirements(reqs);
    } catch (e: any) { setError(safeErrorMessage(e)); }
    finally { setLoading(false); setRefreshing(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const setValue = (key: string, text: string) =>
    setValues((prev) => ({ ...prev, [key]: text }));
  const toggleType = (type: ChangeType) =>
    setTypes((prev) => prev.includes(type)
      ? prev.filter((t) => t !== type) : [...prev, type]);

  const submit = async () => {
    const revision = part?.revisions?.find((r) => r.is_current) ?? part?.revisions?.[0];
    const input: ProductionChangeInput = {
      client_event_id: clientEventId.current,
      machine_id: machine?.id ?? '',
      part_id: part?.id ?? null,
      part_revision_id: revision?.id ?? null,
      change_types: types,
      previous_mould: values.previous_mould?.trim() || undefined,
      new_mould: values.new_mould?.trim() || undefined,
      previous_material: values.previous_material?.trim() || undefined,
      new_material: values.new_material?.trim() || undefined,
      previous_operator: values.previous_operator?.trim() || undefined,
      new_operator: values.new_operator?.trim() || undefined,
      previous_shift: values.previous_shift?.trim() || undefined,
      new_shift: values.new_shift?.trim() || undefined,
      operator_name: values.operator_name?.trim() || undefined,
      shift_name: values.shift_name?.trim() || undefined,
      reason: values.reason?.trim() || undefined,
      notes: values.notes?.trim() || undefined,
    };
    const validation = validateProductionChange(input);
    setErrors(validation);
    if (Object.keys(validation).length) {
      showAlert('Check the form', 'Some required change details are missing.');
      return;
    }
    setBusy(true); setOutcome('');
    try {
      const result = await recordProductionChange(input);
      setOutcome(changeOutcomeMessage(result));
      // Next form instance gets a fresh event id; the recorded one is done.
      clientEventId.current = newClientEventId();
      setValues({});
      setRequirements(await fetchFpaRequirements());
    } catch (e: any) {
      showAlert('Could not record change', safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const doReview = async (req: FpaRequirement, action: 'CONFIRM' | 'WAIVE') => {
    if (action === 'WAIVE' && !waiveRemarks.trim()) {
      showAlert('Remarks required', 'Waiving an FPA requirement needs remarks.');
      return;
    }
    try {
      const updated = await reviewFpaRequirement(
        req.id, action, action === 'WAIVE' ? waiveRemarks : undefined);
      setRequirements((prev) => prev
        .map((r) => (r.id === req.id ? { ...r, ...updated } : r))
        .filter((r) => isOpenRequirement(r)));
      setWaiveFor(null); setWaiveRemarks('');
    } catch (e: any) {
      showAlert('Review failed', e?.status === 403
        ? 'Only Quality Engineer / Quality Manager can review FPA requirements.'
        : safeErrorMessage(e));
    }
  };

  const chip = (selected: boolean) => ({
    borderRadius: R.pill, borderWidth: 1, paddingHorizontal: 14, maxWidth: '100%' as const,
    paddingVertical: 10, minHeight: 48, justifyContent: 'center' as const,
    backgroundColor: selected ? '#14161A' : '#EEF1F6',
    borderColor: selected ? '#14161A' : '#E5E9F2',
  });

  return (
    <Screen>
      <Stack.Screen options={{ title: 'Production change' }} />
      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ padding: S.md, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing}
          onRefresh={() => load(true)} tintColor={C.primary} />}>
        {/* Header already carries the title — no in-page duplicate. */}
        <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
          Record a mould, material, operator or shift change. If the configured
          trigger rules require it, a pending FPA requirement is created and
          Inspector + Quality Engineer are notified in-app. Shift-change
          trigger is configurable and defaults off.
        </Text>
        {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        {outcome ? (
          <Card style={{ marginBottom: S.md, borderLeftWidth: 5, borderLeftColor: C.ok,
                         backgroundColor: '#E6F7F3' }}>
            <Text style={{ color: '#14161A', fontWeight: '700', lineHeight: 20 }}>{outcome}</Text>
          </Card>
        ) : null}

        <View style={{ backgroundColor: '#FFFFFF', borderRadius: 28, padding: S.lg }}>
        <Text style={{ color: '#5A6577', fontSize: 12, fontWeight: '800', letterSpacing: 0.6, marginBottom: S.sm }}>MACHINE *</Text>
        {loading && !machines.length ? <Skeleton height={56} /> : (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.md }}>
            {machines.map((m) => (
              <Pressable key={m.id} accessibilityRole="button"
                accessibilityLabel={`Select machine ${m.code ?? m.name}`}
                accessibilityState={{ selected: machine?.id === m.id }}
                onPress={() => setMachine(m)} style={({ pressed }) => [chip(machine?.id === m.id), { opacity: pressed ? 0.8 : 1 }]}>
                <Text style={{ color: machine?.id === m.id ? C.primary : '#14161A',
                               fontWeight: '700', fontSize: 13 }}>
                  {m.code || m.name}
                </Text>
              </Pressable>
            ))}
          </View>
        )}
        {errors.machine_id ? (
          <Text style={{ color: '#B42318', fontWeight: '600', marginBottom: S.md }}>{errors.machine_id}</Text>
        ) : null}

        <Text style={{ color: '#5A6577', fontSize: 12, fontWeight: '800', letterSpacing: 0.6, marginBottom: S.sm }}>PART (OPTIONAL)</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.md }}>
          <Pressable accessibilityRole="button" accessibilityLabel="No specific part"
            accessibilityState={{ selected: !part }} onPress={() => setPart(null)}
            style={chip(!part)}>
            <Text style={{ color: !part ? C.primary : '#14161A', fontWeight: '700', fontSize: 13 }}>
              No specific part
            </Text>
          </Pressable>
          {parts.map((p) => (
            <Pressable key={p.id} accessibilityRole="button"
              accessibilityLabel={`Select part ${p.part_number}`}
              accessibilityState={{ selected: part?.id === p.id }}
              onPress={() => setPart(p)} style={chip(part?.id === p.id)}>
              <Text style={{ color: part?.id === p.id ? C.primary : '#14161A',
                             fontWeight: '700', fontSize: 13 }}>
                {p.part_number}
              </Text>
            </Pressable>
          ))}
        </View>

        <Text style={{ color: '#5A6577', fontSize: 12, fontWeight: '800', letterSpacing: 0.6, marginBottom: S.sm }}>CHANGE TYPE *</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.md }}>
          {CHANGE_TYPES.map((type) => (
            <Pressable key={type} accessibilityRole="button"
              accessibilityLabel={CHANGE_TYPE_LABEL[type]}
              accessibilityState={{ selected: types.includes(type) }}
              onPress={() => toggleType(type)} style={chip(types.includes(type))}>
              <Text style={{ color: types.includes(type) ? C.primary : '#14161A',
                             fontWeight: '700', fontSize: 13 }}>
                {CHANGE_TYPE_LABEL[type]}
              </Text>
            </Pressable>
          ))}
        </View>
        {errors.change_types ? (
          <Text style={{ color: '#B42318', fontWeight: '600', marginBottom: S.md }}>{errors.change_types}</Text>
        ) : null}

        {types.map((type) => {
          const fields = VALUE_FIELDS[type];
          if (!fields) return null;
          return (
            <View key={type}>
              <WhiteField label={fields.prevLabel} value={values[fields.prev] ?? ''}
                onChangeText={(t: string) => setValue(fields.prev, t)}
                autoCapitalize="characters" autoCorrect={false} />
              <WhiteField label={fields.nextLabel} value={values[fields.next] ?? ''}
                error={errors[fields.next]}
                onChangeText={(t: string) => setValue(fields.next, t)}
                autoCapitalize="characters" autoCorrect={false} />
            </View>
          );
        })}
        <WhiteField label="Operator name" value={values.operator_name ?? ''}
          onChangeText={(t: string) => setValue('operator_name', t)} autoCorrect={false} />
        <WhiteField label="Shift" value={values.shift_name ?? ''}
          onChangeText={(t: string) => setValue('shift_name', t)} autoCorrect={false} />
        <WhiteField label="Reason *" value={values.reason ?? ''} error={errors.reason}
          onChangeText={(t: string) => setValue('reason', t)} multiline />
        <WhiteField label="Notes" value={values.notes ?? ''}
          onChangeText={(t: string) => setValue('notes', t)} multiline />
        <PrimaryButton title="Record production change" icon="send"
          onPress={submit} loading={busy} />
        </View>
        <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19, marginTop: S.md }}>Waiving a triggered FPA requirement needs mandatory QE/QM remarks.</Text>

        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>
          Pending FPA requirements
        </SectionTitle>
        {loading && !requirements.length ? (
          <><Skeleton height={96} /><Skeleton height={96} /></>
        ) : !requirements.length ? (
          <EmptyState icon="checkCircle" title="No pending FPA requirements"
            hint="When a production change triggers FPA, the pending requirement appears here with its reason." />
        ) : requirements.map((req) => (
          <Card key={req.id} style={{ marginBottom: S.sm, borderLeftWidth: 5,
                                      borderLeftColor: C.amber }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Icon name="clipboard" size={20} color={C.amberDark} />
              <Text style={{ color: C.text, fontWeight: '800', fontSize: 15, flex: 1, lineHeight: 20 }} numberOfLines={2}>
                {req.machine_code ?? 'Machine'}
                {req.part_number ? ` · ${req.part_number}` : ''}
              </Text>
              <Text style={{ color: C.amberDark, fontWeight: '800', fontSize: 12, flexShrink: 1, textAlign: 'right' }} numberOfLines={2}>
                {requirementStatusLabel(req.status).toUpperCase()}
              </Text>
            </View>
            {(req.reasons ?? []).map((reason) => (
              <Text key={reason} style={{ color: C.text, marginTop: 4, lineHeight: 19 }}>
                {reason}
              </Text>
            ))}
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 18 }}>
              {(req.change_types ?? []).join(' + ')} change
              {req.change_occurred_at ? ` · ${formatDateTime(req.change_occurred_at)}` : ''}
              {req.change_reason ? `\nReason: ${req.change_reason}` : ''}
            </Text>
            {canReview && isOpenRequirement(req) ? (
              waiveFor === req.id ? (
                <View style={{ marginTop: S.md }}>
                  <Field label="Waive remarks *" value={waiveRemarks}
                    onChangeText={setWaiveRemarks} multiline />
                  <View style={{ flexDirection: 'row', gap: S.sm }}>
                    <View style={{ flex: 1 }}>
                      <PrimaryButton title="Waive requirement" icon="check"
                        onPress={() => doReview(req, 'WAIVE')} />
                    </View>
                    <View style={{ flex: 1 }}>
                      <GhostButton title="Cancel" icon="x"
                        onPress={() => { setWaiveFor(null); setWaiveRemarks(''); }} />
                    </View>
                  </View>
                </View>
              ) : (
                <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }}>
                  <View style={{ flex: 1 }}>
                    <PrimaryButton title="Confirm FPA" icon="shieldCheck"
                      onPress={() => doReview(req, 'CONFIRM')} />
                  </View>
                  <View style={{ flex: 1 }}>
                    <GhostButton title="Waive…" icon="x"
                      onPress={() => { setWaiveFor(req.id); setWaiveRemarks(''); }} />
                  </View>
                </View>
              )
            ) : null}
          </Card>
        ))}
      </ScrollView>
    </Screen>
  );
}
