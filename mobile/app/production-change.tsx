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
import { fetchAllPages } from '../src/lib/pagination';
import { useApp } from '../src/lib/store';
import { canRecordProductionChange, canReviewFpaRequirement } from '../src/lib/roles';
import { Machine, Part } from '../src/lib/types';
import { currentRevision } from '../src/lib/parts';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton, Screen,
  ScreenHeader, SectionTitle, Skeleton,
} from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { WEB_NO_OUTLINE } from '../src/lib/layout';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import { formatDateTime } from '../src/lib/intelligence';
import {
  CHANGE_TYPES, ChangeType, FpaRequirement, ProductionChangeInput,
  ProductionChangeResult, fetchFpaRequirements, isOpenRequirement,
  recordProductionChange, reviewFpaRequirement,
  validateProductionChange,
} from '../src/lib/fpaTriggers';
import type { TranslationKey, Translator } from '../src/i18n';

const CHANGE_TYPE_KEYS: Record<ChangeType, TranslationKey> = {
  MOULD: 'prodChange.type.MOULD', MATERIAL: 'prodChange.type.MATERIAL',
  OPERATOR: 'prodChange.type.OPERATOR', SHIFT: 'prodChange.type.SHIFT',
  PROCESS: 'prodChange.type.PROCESS', OTHER: 'prodChange.type.OTHER',
};
const REQ_STATUS_KEYS: Record<string, TranslationKey> = {
  PENDING: 'prodChange.reqStatus.PENDING',
  CONFIRMED: 'prodChange.reqStatus.CONFIRMED',
  FULFILLED: 'prodChange.reqStatus.FULFILLED',
  WAIVED: 'prodChange.reqStatus.WAIVED',
};
function reqStatusText(status: string | null | undefined,
                       t: Translator): string {
  const key = REQ_STATUS_KEYS[(status || '').toUpperCase()];
  return key ? t(key) : (status || t('qms.unknown'));
}
/** Localized outcome copy (mirrors lib changeOutcomeMessage;
 * never claims an approval). */
function outcomeText(result: ProductionChangeResult,
                     t: Translator): string {
  if (result.duplicate) return t('prodChange.outcomeDuplicate');
  if (result.requirement) {
    return t('prodChange.outcomeRequired', {
      machine: result.machine_code ?? t('prodChange.outcomeMachine'),
      part: result.part_number ? ` / ${result.part_number}` : '',
    });
  }
  switch (result.evaluation?.outcome) {
    case 'PENDING_REQUIREMENT_ALREADY_OPEN':
      return t('prodChange.outcomePendingOpen');
    case 'APPROVED_FPA_ALREADY_AFTER_CHANGE':
      return t('prodChange.outcomeApprovedExists');
    case 'NO_ENABLED_TRIGGER':
      return t('prodChange.outcomeNoTrigger');
    default:
      return t('prodChange.outcomeDefault');
  }
}
/** Localize known client validation messages; server text verbatim. */
const PROD_ERROR_KEYS: Record<string, TranslationKey> = {
  'Select a machine': 'prodChange.errSelectMachine',
  'Select at least one change type': 'prodChange.errSelectType',
  'New value is the same as previous — not a change':
    'prodChange.errSameValue',
  'Reason is required': 'prodChange.errReason',
  'New mould is required': 'prodChange.errNewMould',
  'New material is required': 'prodChange.errNewMaterial',
  'New operator is required': 'prodChange.errNewOperator',
  'New shift is required': 'prodChange.errNewShift',
  'New process is required': 'prodChange.errNewProcess',
  'New other is required': 'prodChange.errNewOther',
};
function prodErrorText(message: string | undefined,
                       t: Translator): string | undefined {
  if (!message) return message;
  const key = PROD_ERROR_KEYS[message];
  return key ? t(key) : message;
}

function newClientEventId(): string {
  return `mobile-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const VALUE_FIELDS: Partial<Record<ChangeType, {
  prev: keyof ProductionChangeInput; next: keyof ProductionChangeInput;
  prevLabel: TranslationKey; nextLabel: TranslationKey;
}>> = {
  MOULD: { prev: 'previous_mould', next: 'new_mould',
           prevLabel: 'prodChange.prevMould',
           nextLabel: 'prodChange.newMould' },
  MATERIAL: { prev: 'previous_material', next: 'new_material',
              prevLabel: 'prodChange.prevMaterial',
              nextLabel: 'prodChange.newMaterial' },
  OPERATOR: { prev: 'previous_operator', next: 'new_operator',
              prevLabel: 'prodChange.prevOperator',
              nextLabel: 'prodChange.newOperator' },
  SHIFT: { prev: 'previous_shift', next: 'new_shift',
           prevLabel: 'prodChange.prevShift',
           nextLabel: 'prodChange.newShift' },
  PROCESS: { prev: 'previous_process', next: 'new_process',
             prevLabel: 'prodChange.prevProcess',
             nextLabel: 'prodChange.newProcess' },
};

/** Light-surface field for the white form card (same state/validation). */
function WhiteField({ label, error, ...props }: any) {
  return (
    <View style={{ marginBottom: S.md }}>
      <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: 6 }}>{label.toUpperCase()}</Text>
      <TextInput placeholderTextColor={C.faint} accessibilityLabel={label}
        style={[{ minHeight: 52, borderRadius: 16, backgroundColor: C.inputBg, borderWidth: 1,
          borderColor: error ? C.ng : C.border, paddingHorizontal: 14, paddingVertical: 12,
          color: C.text, fontSize: 15, ...(props.multiline ? { minHeight: 84, textAlignVertical: 'top' as const } : null) }, WEB_NO_OUTLINE]}
        {...props} />
      {error ? <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontSize: 13, fontFamily: FONT.semibold, fontWeight: '600', marginTop: 5 }}>{error}</Text> : null}
    </View>
  );
}

export default function ProductionChange() {
  const { user, t } = useApp();
  const canReview = canReviewFpaRequirement(user); // QE/QM confirm/waive; Admin view-only
  const canRecord = canRecordProductionChange(user);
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
  const [machineQuery, setMachineQuery] = useState('');
  const [showAllMachines, setShowAllMachines] = useState(false);
  const [showAllParts, setShowAllParts] = useState(false);
  const [waiveRemarks, setWaiveRemarks] = useState('');
  // One client_event_id per form instance: a double-tap / retry replays the
  // same event server-side instead of creating a duplicate requirement.
  const clientEventId = useRef(newClientEventId());

  const load = useCallback(async (refresh = false) => {
    if (refresh) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      // Page-walked pickers: row 201+ must not vanish silently.
      const [machineRows, partRows, reqs] = await Promise.all([
        fetchAllPages<Machine>((page, pageSize) =>
          api<{ data: Machine[]; total?: number }>(
            `/machines?page=${page}&page_size=${pageSize}&is_active=true`)),
        fetchAllPages<Part>((page, pageSize) =>
          api<{ data: Part[]; total?: number }>(
            `/parts?page=${page}&page_size=${pageSize}`)),
        fetchFpaRequirements(),
      ]);
      setMachines(machineRows.filter((m: Machine) => m.is_active !== false));
      setParts(partRows.filter((p: Part) => p.is_active !== false));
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
    if (busy) return;
    const revision = currentRevision(part);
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
      previous_process: values.previous_process?.trim() || undefined,
      new_process: values.new_process?.trim() || undefined,
      operator_name: values.operator_name?.trim() || undefined,
      shift_name: values.shift_name?.trim() || undefined,
      reason: values.reason?.trim() || undefined,
      notes: values.notes?.trim() || undefined,
    };
    const validation = validateProductionChange(input);
    setErrors(validation);
    if (Object.keys(validation).length) {
      showAlert(t('prodChange.checkForm'),
        t('prodChange.missingDetails'));
      return;
    }
    setBusy(true); setOutcome('');
    try {
      const result = await recordProductionChange(input);
      setOutcome(outcomeText(result, t));
      // Next form instance gets a fresh event id; the recorded one is done.
      clientEventId.current = newClientEventId();
      setValues({});
      setRequirements(await fetchFpaRequirements());
    } catch (e: any) {
      showAlert(t('prodChange.couldNotRecord'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const doReview = async (req: FpaRequirement, action: 'CONFIRM' | 'WAIVE') => {
    if (action === 'WAIVE' && !waiveRemarks.trim()) {
      showAlert(t('prodChange.remarksRequired'),
        t('prodChange.waiveRemarksBody'));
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
      showAlert(t('prodChange.reviewFailed'), e?.status === 403
        ? t('prodChange.reviewForbidden') : safeErrorMessage(e));
    }
  };

  // Selected = black chip, white text + check (lime restraint: no wall
  // of lime text across machine/part/type chips on the white card).
  const chip = (selected: boolean) => ({
    borderRadius: R.pill, borderWidth: selected ? 1.5 : 1, paddingHorizontal: 14, maxWidth: '100%' as const,
    paddingVertical: 10, minHeight: 48, justifyContent: 'center' as const,
    flexDirection: 'row' as const, alignItems: 'center' as const, gap: 5,
    backgroundColor: selected ? C.text : C.card2,
    borderColor: selected ? C.text : C.border,
  });
  const chipText = (selected: boolean) => ({
    color: selected ? C.bg : C.text, fontFamily: FONT.semibold, fontWeight: '600' as const, fontSize: 13,
  });
  const machineMatches = machines.filter((m) =>
    !machineQuery.trim()
    || `${m.code ?? ''} ${m.name ?? ''}`.toLowerCase().includes(machineQuery.trim().toLowerCase()));
  const visibleParts = showAllParts ? parts : parts.filter((pt, i) => i < 8 || part?.id === pt.id);
  const visibleMachines = showAllMachines || machineQuery.trim()
    ? machineMatches
    : machineMatches.filter((m, i) => i < 12 || machine?.id === m.id);

  return (
    <Screen>
      <Stack.Screen options={{ headerShown: false }} />
      <ScreenHeader title={t('prodChange.title')} />
      <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingHorizontal: S.md, paddingTop: S.sm, paddingBottom: S.xl }}
        refreshControl={<RefreshControl refreshing={refreshing}
          onRefresh={() => load(true)} tintColor={C.muted} />}>
        {/* Header already carries the title — no in-page duplicate. */}
        <Text style={{ color: C.muted, marginBottom: S.md, lineHeight: 20 }}>
          {t('prodChange.intro')}
        </Text>
        {error ? <ErrorBox message={error} onRetry={() => load()} /> : null}
        {outcome ? (
          <Card style={{ marginBottom: S.md, borderLeftWidth: 5, borderLeftColor: C.ok,
                         backgroundColor: C.okBg }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20 }}>{outcome}</Text>
          </Card>
        ) : null}

        {canRecord ? (<View style={{ backgroundColor: C.card, borderRadius: 28, padding: S.lg }}>
        <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: S.sm }}>{t('prodChange.machineHeading')}</Text>
        {loading && !machines.length ? <Skeleton height={56} /> : (<>
          <WhiteField label={t('prodChange.searchMachine')} value={machineQuery} onChangeText={setMachineQuery}
            placeholder={t('prodChange.searchPlaceholder')} autoCapitalize="characters" autoCorrect={false} />
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.sm }}>
            {visibleMachines.map((m) => (
              <Pressable key={m.id} accessibilityRole="button"
                accessibilityLabel={t('prodChange.selectMachineA11y', { code: m.code ?? m.name ?? '' })}
                accessibilityState={{ selected: machine?.id === m.id }}
                onPress={() => setMachine(m)} style={({ pressed }) => [chip(machine?.id === m.id), { opacity: pressed ? 0.8 : 1 }]}>
                {machine?.id === m.id ? <Icon name="check" size={13} color={C.bg} /> : null}
                <Text style={chipText(machine?.id === m.id)}>{m.code || m.name}</Text>
              </Pressable>
            ))}
            {!visibleMachines.length ? (
              <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19 }}>{t('prodChange.noMachineMatch', { query: machineQuery })}</Text>
            ) : null}
          </View>
          {!machineQuery.trim() && machineMatches.length > 12 ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={showAllMachines ? t('prodChange.showFewerMachines') : t('prodChange.showAllMachines', { count: machineMatches.length })}
              accessibilityState={{ expanded: showAllMachines }}
              onPress={() => setShowAllMachines(!showAllMachines)}
              style={({ pressed }) => ({ minHeight: 48, justifyContent: 'center', alignSelf: 'flex-start', paddingHorizontal: 4, marginBottom: S.sm, opacity: pressed ? 0.7 : 1 })}>
              <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13.5 }}>
                {showAllMachines ? t('prodChange.showFewerMachines') : t('prodChange.showAllMachines', { count: machineMatches.length })}
              </Text>
            </Pressable>
          ) : <View style={{ height: S.sm }} />}
        </>)}
        {errors.machine_id ? (
          <Text style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', marginBottom: S.md }}>{prodErrorText(errors.machine_id, t)}</Text>
        ) : null}

        <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: S.sm }}>{t('prodChange.partHeading')}</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.md }}>
          <Pressable accessibilityRole="button" accessibilityLabel={t('prodChange.noSpecificPart')}
            accessibilityState={{ selected: !part }} onPress={() => setPart(null)}
            style={chip(!part)}>
            {!part ? <Icon name="check" size={13} color={C.bg} /> : null}
            <Text style={chipText(!part)}>{t('prodChange.noSpecificPart')}</Text>
          </Pressable>
          {visibleParts.map((p) => (
            <Pressable key={p.id} accessibilityRole="button"
              accessibilityLabel={t('prodChange.selectPartA11y', { part: p.part_number })}
              accessibilityState={{ selected: part?.id === p.id }}
              onPress={() => setPart(p)} style={chip(part?.id === p.id)}>
              {part?.id === p.id ? <Icon name="check" size={13} color={C.bg} /> : null}
              <Text style={chipText(part?.id === p.id)}>{p.part_number}</Text>
            </Pressable>
          ))}
        </View>
        {parts.length > 8 ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={showAllParts ? t('prodChange.showFewerParts') : t('prodChange.showAllParts', { count: parts.length })}
            accessibilityState={{ expanded: showAllParts }}
            onPress={() => setShowAllParts(!showAllParts)}
            style={({ pressed }) => ({ minHeight: 48, justifyContent: 'center', alignSelf: 'flex-start', paddingHorizontal: 4, marginBottom: S.sm, opacity: pressed ? 0.7 : 1 })}>
            <Text style={{ color: C.text, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13.5 }}>
              {showAllParts ? t('prodChange.showFewerParts') : t('prodChange.showAllParts', { count: parts.length })}
            </Text>
          </Pressable>
        ) : null}

        <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 0.6, marginBottom: S.sm }}>{t('prodChange.changeTypeHeading')}</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: S.sm, marginBottom: S.md }}>
          {CHANGE_TYPES.map((type) => (
            <Pressable key={type} accessibilityRole="button"
              accessibilityLabel={t(CHANGE_TYPE_KEYS[type])}
              accessibilityState={{ selected: types.includes(type) }}
              onPress={() => toggleType(type)} style={chip(types.includes(type))}>
              {types.includes(type) ? <Icon name="check" size={13} color={C.bg} /> : null}
              <Text style={chipText(types.includes(type))}>{t(CHANGE_TYPE_KEYS[type])}</Text>
            </Pressable>
          ))}
        </View>
        {errors.change_types ? (
          <Text style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', marginBottom: S.md }}>{prodErrorText(errors.change_types, t)}</Text>
        ) : null}

        {types.map((type) => {
          const fields = VALUE_FIELDS[type];
          if (!fields) return null;
          return (
            <View key={type}>
              <WhiteField label={t(fields.prevLabel)} value={values[fields.prev] ?? ''}
                onChangeText={(v: string) => setValue(fields.prev, v)}
                autoCapitalize="characters" autoCorrect={false} />
              <WhiteField label={t(fields.nextLabel)} value={values[fields.next] ?? ''}
                error={prodErrorText(errors[fields.next], t)}
                onChangeText={(v: string) => setValue(fields.next, v)}
                autoCapitalize="characters" autoCorrect={false} />
            </View>
          );
        })}
        <WhiteField label={t('prodChange.operatorName')} value={values.operator_name ?? ''}
          onChangeText={(v: string) => setValue('operator_name', v)} autoCorrect={false} />
        <WhiteField label={t('prodChange.shift')} value={values.shift_name ?? ''}
          onChangeText={(v: string) => setValue('shift_name', v)} autoCorrect={false} />
        <WhiteField label={t('prodChange.reasonRequired')} value={values.reason ?? ''}
          error={prodErrorText(errors.reason, t)}
          onChangeText={(v: string) => setValue('reason', v)} multiline />
        <WhiteField label={t('prodChange.notes')} value={values.notes ?? ''}
          onChangeText={(v: string) => setValue('notes', v)} multiline />
        <PrimaryButton title={t('prodChange.recordChange')} icon="send"
          onPress={submit} loading={busy} />
        </View>) : (
          <Card style={{ marginBottom: S.md }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', lineHeight: 20 }}>{t('prodChange.readOnlyTitle')}</Text>
            <Text style={{ color: C.muted, lineHeight: 20, marginTop: 4 }}>{t('prodChange.readOnlyBody')}</Text>
          </Card>
        )}
        <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19, marginTop: S.md }}>{t('prodChange.waiveNote')}</Text>

        <SectionTitle style={{ marginTop: S.lg, marginBottom: S.sm }}>
          {t('prodChange.pendingTitle')}
        </SectionTitle>
        {loading && !requirements.length ? (
          <><Skeleton height={96} /><Skeleton height={96} /></>
        ) : !requirements.length ? (
          <EmptyState icon="checkCircle"
            title={t('prodChange.emptyTitle')}
            hint={t('prodChange.emptyHint')} />
        ) : requirements.map((req) => (
          <Card key={req.id} style={{ marginBottom: S.sm, borderLeftWidth: 5,
                                      borderLeftColor: C.amber }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, flexWrap: 'wrap' }}>
              <Icon name="change4m" size={20} color={C.amberDark} />
              <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 15, flex: 1, lineHeight: 20 }} numberOfLines={2}>
                {req.machine_code ?? t('qms.machine')}
                {req.part_number ? ` · ${req.part_number}` : ''}
              </Text>
              <Text style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12, flexShrink: 1, textAlign: 'right' }} numberOfLines={2}>
                {reqStatusText(req.status, t).toUpperCase()}
              </Text>
            </View>
            {(req.reasons ?? []).map((reason) => (
              <Text key={reason} style={{ color: C.text, marginTop: 4, lineHeight: 19 }}>
                {reason}
              </Text>
            ))}
            <Text style={{ color: C.muted, fontSize: 13, marginTop: 4, lineHeight: 18 }}>
              {t('prodChange.changeLine',
                { types: (req.change_types ?? []).join(' + ') })}
              {req.change_occurred_at ? ` · ${formatDateTime(req.change_occurred_at)}` : ''}
              {req.change_reason
                ? `\n${t('prodChange.reasonLine',
                    { reason: req.change_reason })}` : ''}
            </Text>
            {canReview && isOpenRequirement(req) ? (
              waiveFor === req.id ? (
                <View style={{ marginTop: S.md }}>
                  <Field label={t('prodChange.waiveRemarks')} value={waiveRemarks}
                    onChangeText={setWaiveRemarks} multiline />
                  <View style={{ flexDirection: 'row', gap: S.sm }}>
                    <View style={{ flex: 1 }}>
                      <PrimaryButton title={t('prodChange.waiveRequirement')} icon="check"
                        onPress={() => doReview(req, 'WAIVE')} />
                    </View>
                    <View style={{ flex: 1 }}>
                      <GhostButton title={t('common.cancel')} icon="x"
                        onPress={() => { setWaiveFor(null); setWaiveRemarks(''); }} />
                    </View>
                  </View>
                </View>
              ) : (
                <View style={{ flexDirection: 'row', gap: S.sm, marginTop: S.md }}>
                  <View style={{ flex: 1 }}>
                    <PrimaryButton title={t('prodChange.confirmFpa')} icon="review"
                      onPress={() => doReview(req, 'CONFIRM')} />
                  </View>
                  <View style={{ flex: 1 }}>
                    <GhostButton title={t('prodChange.waive')} icon="x"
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
