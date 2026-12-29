/** Screen 9 — Part information → POST /inspections (Idempotency-Key) */
import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Platform, Pressable, Text, TextInput, View } from 'react-native';
import { showAlert } from '../src/lib/alert';
import { useRouter } from 'expo-router';
import { api, isNetworkError } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Checkpoint, Inspection, Part, PartRevision } from '../src/lib/types';
import { EmptyState, ErrorBox, PrimaryButton, Screen, SectionTitle, Skeleton, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { safeErrorMessage, validateBatchLot } from '../src/lib/validate';
import { RepeatDefectWarningPanel } from '../src/components/repeat-defect-warning';
import { KEYS, getJSON, setJSON } from '../src/lib/storage';
import { createIdempotencyKey, ensureClientIds } from '../src/lib/offlineSync';
import { fetchAllPages } from '../src/lib/pagination';
import { cleanMachineDisplayName } from '../src/lib/machines';
import { cleanPartDisplayName, formatRevisionLabel } from '../src/lib/parts';
import { keyboardBehavior } from '../src/lib/layout';
import { useTheme } from '../src/lib/themeContext';
import { ReleaseGate, fetchReleaseGate } from '../src/lib/fpaTriggers';
import { fetchBatchByLotCode, parseLotCode } from '../src/lib/sqm';
import { ReleaseGateBadge } from '../src/components/release-gate-badge';

const keyExtractor = (p: Part) => p.id;

/** Memoised row: typing in search or batch/lot re-renders only rows
 * whose selection/first/last state actually changed, not all ~100. */
const PartRow = memo(function PartRow({ item, first, last, selected, clean, selectedRevisionId, isDaylight, onPickPart, onPickRevision }: {
  item: Part; first: boolean; last: boolean; selected: boolean;
  clean: { name: string; isUnapproved: boolean };
  selectedRevisionId?: string; isDaylight: boolean;
  onPickPart: (p: Part) => void;
  onPickRevision: (p: Part, r: PartRevision) => void;
}) {
  const revisions = item.revisions ?? [];
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Select part ${item.part_number}, ${clean.name}`} accessibilityState={{ selected }} onPress={() => onPickPart(item)}
      style={({ pressed }) => ({ minHeight: 48, opacity: pressed ? 0.92 : 1 })}>
      <View style={{
        backgroundColor: selected ? C.primaryTint : C.card,
        borderWidth: 1, borderColor: C.border,
        borderTopWidth: first ? 1 : 0, borderBottomWidth: 1,
        borderTopLeftRadius: first ? 18 : 0, borderTopRightRadius: first ? 18 : 0,
        borderBottomLeftRadius: last ? 18 : 0, borderBottomRightRadius: last ? 18 : 0,
        paddingHorizontal: 12, paddingVertical: 10,
      }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <View style={{ width: 18, height: 18, borderRadius: 9, borderWidth: 2, flexShrink: 0,
            borderColor: selected ? (isDaylight ? C.obsidian : C.lime) : C.faint,
            backgroundColor: selected && isDaylight ? C.obsidian : 'transparent',
            alignItems: 'center', justifyContent: 'center' }}>
            {selected ? <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: C.lime }} /> : null}
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 13.5, fontVariant: ['tabular-nums'], flexShrink: 1 }} numberOfLines={1} ellipsizeMode="tail">{item.part_number}</Text>
              {clean.isUnapproved ? (
                <View style={{ height: 18, paddingHorizontal: 6, borderRadius: R.pill, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                  <Text maxFontSizeMultiplier={1.2} style={{ color: C.amberDark, fontSize: 9, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>Unapproved</Text>
                </View>) : null}
            </View>
            <Text style={{ color: C.muted, fontSize: 11.5, marginTop: 1, lineHeight: 15 }} numberOfLines={1} ellipsizeMode="tail">{clean.name}</Text>
            {revisions.length > 1 ? (
              <View style={{ flexDirection: 'row', gap: 6, marginTop: 7, flexWrap: 'wrap' }}>
                {revisions.map((r) => {
                  const revSelected = selectedRevisionId === r.id;
                  return (
                    <Pressable key={r.id} accessibilityRole="button" hitSlop={8}
                      accessibilityLabel={`Select revision ${formatRevisionLabel(r.revision_code)}${r.is_current ? ', current' : ''} for part ${item.part_number}`}
                      accessibilityState={{ selected: revSelected }}
                      onPress={() => onPickRevision(item, r)}
                      style={{ height: 26, justifyContent: 'center', paddingHorizontal: 10, borderRadius: R.pill, borderWidth: 1,
                        backgroundColor: revSelected ? C.obsidian : C.surfaceMuted,
                        borderColor: revSelected ? C.obsidian : C.border }}>
                      <Text style={{ color: revSelected ? C.lime : C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11, includeFontPadding: false }} numberOfLines={1}>
                        {formatRevisionLabel(r.revision_code)}{r.is_current ? ' · current' : ''}
                      </Text>
                    </Pressable>);
                })}
              </View>) : null}
          </View>
          {revisions.length === 1 ? (() => {
            const r = revisions[0];
            const revSelected = selectedRevisionId === r.id;
            return (
              <Pressable accessibilityRole="button" hitSlop={8}
                accessibilityLabel={`Select revision ${formatRevisionLabel(r.revision_code)}${r.is_current ? ', current' : ''} for part ${item.part_number}`}
                accessibilityState={{ selected: revSelected }}
                onPress={() => onPickRevision(item, r)}
                style={{ height: 26, justifyContent: 'center', paddingHorizontal: 10, borderRadius: R.pill, borderWidth: 1, flexShrink: 0,
                  backgroundColor: revSelected ? C.obsidian : C.surfaceMuted,
                  borderColor: revSelected ? C.obsidian : C.border }}>
                <Text style={{ color: revSelected ? C.lime : C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 11, includeFontPadding: false }} numberOfLines={1}>
                  {formatRevisionLabel(r.revision_code)}
                </Text>
              </Pressable>);
          })() : null}
        </View>
      </View>
    </Pressable>);
});

export default function PartInfo() {
  const { draft, setDraft } = useApp(); const router = useRouter(); const { isDaylight } = useTheme();
  const [parts, setParts] = useState<Part[]>([]); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [lotError, setLotError] = useState('');
  const [q, setQ] = useState('');
  const [gate, setGate] = useState<ReleaseGate | null>(null);
  const [lotCode, setLotCode] = useState('');
  const loadParts = () => {
    setLoading(true); setError('');
    // Server returns inactive parts too — never offer them for a new FPA.
    // The list is cached (encrypted) so part selection still works offline;
    // the inspection itself is created on the server at sync time.
    // Walk every page: page_size=200 alone silently hid parts
    // beyond the first 200 (and cached the truncated list offline).
    fetchAllPages<Part>((page, pageSize) =>
      api<any>(`/parts?page=${page}&page_size=${pageSize}`)).then(async (all) => {
      const active = all.filter((x: Part) => x.is_active !== false);
      setParts(active);
      try { await setJSON(KEYS.partsCache, active); }
      catch (e: any) { setError(`Parts could not be cached for offline use: ${e?.message ?? e}`); }
    }).catch(async (e) => {
      const cached = await getJSON<Part[]>(KEYS.partsCache, []);
      if (cached.length) { setParts(cached); setError('Offline — showing cached parts. The inspection will be created on the server when you sync; it is NOT approved offline.'); }
      else setError(safeErrorMessage(e));
    }).finally(() => setLoading(false));
  };
  useEffect(loadParts, []);
  // FPA validity / release-gate badge for the selected machine (+ part
  // once chosen). Server-evaluated; failure hides the badge only.
  const gateMachineId = draft?.machine?.id;
  const gatePartId = draft?.part?.id ?? null;
  useEffect(() => {
    let cancelled = false;
    if (!gateMachineId) { setGate(null); return; }
    fetchReleaseGate(gateMachineId, gatePartId, { partRevisionId: draft?.revision?.id ?? null })
      .then((g) => { if (!cancelled) setGate(g); })
      .catch(() => { if (!cancelled) setGate(null); });
    return () => { cancelled = true; };
  }, [gateMachineId, gatePartId, draft?.revision?.id]);
  // Client-side search over the loaded (or cached) parts — 100 rows is
  // too many to scroll; zero API change, works offline too. The index
  // (cleaned name + lowercase haystack) is built once per parts load,
  // so a search keystroke no longer re-cleans/re-lowercases every part.
  const searchIndex = useMemo(() => {
    const index = new Map<string, { haystack: string; clean: { name: string; isUnapproved: boolean } }>();
    for (const p of parts) {
      const clean = cleanPartDisplayName(p.name);
      index.set(p.id, { haystack: `${p.part_number} ${clean.name}`.toLowerCase(), clean });
    }
    return index;
  }, [parts]);
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return parts;
    return parts.filter((p) => searchIndex.get(p.id)?.haystack.includes(needle));
  }, [parts, q, searchIndex]);
  // Latest-draft ref so the stable row callbacks below never write a
  // stale draft (e.g. clobbering batch/lot typed after the row mounted).
  const draftRef = useRef(draft); draftRef.current = draft;
  const pickPart = useCallback((p: Part) => {
    const base = draftRef.current;
    if (!base) return;
    const rev = p.revisions?.find((r) => r.is_current) ?? p.revisions?.[0];
    setDraft({ ...base, part: p, revision: rev, updatedAt: Date.now() });
  }, [setDraft]);
  const pickRevision = useCallback((p: Part, r: PartRevision) => {
    const base = draftRef.current;
    if (!base) return;
    setDraft({ ...base, part: p, revision: r });
  }, [setDraft]);
  const selectedPartId = draft?.part?.id;
  const selectedRevisionId = draft?.revision?.id;
  const filteredLength = filtered.length;
  const renderItem = useCallback(({ item, index }: { item: Part; index: number }) => (
    <PartRow item={item} first={index === 0} last={index === filteredLength - 1}
      selected={selectedPartId === item.id}
      clean={searchIndex.get(item.id)?.clean ?? cleanPartDisplayName(item.name)}
      selectedRevisionId={selectedRevisionId} isDaylight={isDaylight}
      onPickPart={pickPart} onPickRevision={pickRevision} />
  ), [filteredLength, selectedPartId, searchIndex, selectedRevisionId, isDaylight, pickPart, pickRevision]);
  if (!draft?.machine) return <Screen><EmptyState style={{ flex: 1, justifyContent: 'center' }} icon="machine" title="No machine selected" hint="Scan a machine QR or pick a machine first." actionTitle="Scan machine QR" onAction={() => router.replace('/(tabs)/scan')} /></Screen>;
  const cleanMachine = cleanMachineDisplayName(draft.machine.name);
  const areaName = draft.machine.area?.name || draft.machine.area_name;
  const heroSubtitle = [draft.machine.code ? cleanMachine.name : null, areaName].filter(Boolean).join(' · ');
  const proceed = async () => {
    if (!draft.part || !draft.revision) return showAlert('Select a part', 'Choose the part being produced.');
    const lot = validateBatchLot(draft.batchLot);
    if (!lot.ok) return setLotError(lot.error!);
    setLotError(''); setBusy(true);
    // SQM-2: optional active material lot link. The lot must be IQC
    // ACCEPTED/RELEASED for this part — server 409s unapproved or
    // expired lots (RAW_MATERIAL_*), this pre-check only explains.
    let materialBatchId: string | null = null;
    let internalLotCode: string | null = null;
    if (lotCode.trim()) {
      const parsed = parseLotCode(lotCode);
      if (!parsed) {
        setBusy(false);
        return setLotError('Material lot must be a MAT-YYYY-XXXX lot code.');
      }
      try {
        const batch = await fetchBatchByLotCode(parsed);
        if (!batch) {
          setBusy(false);
          return setLotError(`Lot ${parsed} not found.`);
        }
        if (batch.part_id !== draft.part.id) {
          setBusy(false);
          return setLotError(`Lot ${parsed} belongs to a different part.`);
        }
        if (batch.expired) {
          setBusy(false);
          return setLotError(`Lot ${parsed} is expired — production blocked.`);
        }
        if (!['ACCEPTED', 'RELEASED'].includes(batch.iqc_status)) {
          setBusy(false);
          return setLotError(`Lot ${parsed} is ${batch.iqc_status} — only IQC ACCEPTED lots can go to production.`);
        }
        materialBatchId = batch.id;
        internalLotCode = batch.internal_lot_code;
      } catch (e: any) {
        if (!isNetworkError(e)) {
          setBusy(false);
          return setLotError(safeErrorMessage(e));
        }
        // Offline: keep the typed lot code; sync resolves/blocks
        // server-side — never silently approved offline.
        internalLotCode = parsed;
      }
    }
    // Stable client UUID persisted before the call: an offline create
    // retried at sync time returns the same server inspection instead of
    // duplicating it. Distinct create key — submit uses its own.
    const prepared = ensureClientIds({ ...draft, batchLot: lot.value || internalLotCode || draft.batchLot, materialBatchId, internalLotCode, updatedAt: Date.now() });
    setDraft(prepared);
    // Already created on the server (patrol start, or a resumed
    // draft): NEVER POST /inspections again — that would create a
    // duplicate FPA and orphan the original (patrol linkage lost).
    // Machine/part/revision are fixed at create; only batch/material
    // lot can change here, via PATCH. A part change is refused
    // loudly instead of being silently ignored.
    if (prepared.serverId) {
      // No lot code re-entered: keep any existing material-lot link
      // (prepared above nulls it) and omit material_batch_id from
      // the PATCH so the server link is untouched, matching sync.
      if (!lotCode.trim()) {
        prepared.materialBatchId = draft.materialBatchId ?? null;
        prepared.internalLotCode = draft.internalLotCode ?? null;
        setDraft(prepared);
      }
      try {
        const server = await api<Inspection>(
          `/inspections/${prepared.serverId}`);
        if (server.part_revision_id
          && server.part_revision_id !== prepared.revision!.id) {
          showAlert('Part cannot be changed',
            'This inspection already exists on the server for a '
            + 'different part/revision. Re-select the original part, '
            + 'or discard this draft and start a new inspection.');
          setBusy(false);
          return;
        }
        const patched = await api<Inspection>(
          `/inspections/${prepared.serverId}`, {
            method: 'PATCH',
            body: {
              batch_lot: lot.value || internalLotCode || null,
              ...(lotCode.trim()
                ? { material_batch_id: materialBatchId } : {}),
              surface_grade_id: prepared.gradeId
                ?? server.surface_grade_id ?? null,
              expected_version: server.version,
            },
          });
        setDraft({ ...prepared, version: patched.version,
          updatedAt: Date.now() });
        router.push({ pathname: '/barcode/[step]',
          params: { step: '1' } });
      } catch (e: any) {
        if (isNetworkError(e)) {
          showAlert('Offline — draft saved on this device',
            'Batch/lot is saved locally and will sync to the '
            + 'existing server inspection when connection returns. '
            + 'It is NOT approved offline.',
            [{ text: 'Continue offline', onPress: () => router.push({ pathname: '/barcode/[step]', params: { step: '1' } }) },
             { text: 'Stay here', style: 'cancel' }]);
        } else showAlert('Could not update inspection',
          safeErrorMessage(e));
      } finally { setBusy(false); }
      return;
    }
    try {
      const insp = await api<Inspection>('/inspections', {
        method: 'POST', idempotencyKey: createIdempotencyKey(prepared),
        body: { id: prepared.clientInspectionId, machine_id: prepared.machine!.id, part_revision_id: prepared.revision!.id, batch_lot: lot.value || internalLotCode, material_batch_id: materialBatchId },
      });
      const cps: Checkpoint[] = (insp.checkpoints ?? []).filter((c) => c.is_enabled).sort((a, b) => a.sort_order - b.sort_order);
      setDraft({ ...prepared, serverId: insp.id, version: insp.version, checkpoints: cps.length ? cps : prepared.checkpoints, updatedAt: Date.now() });
      router.push({ pathname: '/barcode/[step]', params: { step: '1' } });
    } catch (e: any) {
      if (isNetworkError(e)) {
        // Offline-created inspection: keep working locally (barcodes,
        // photos, grade). Sync creates it on the server, pushes every
        // local change, then submits — never approved offline.
        showAlert('Offline — draft saved on this device',
          'Continue capturing barcodes and photos. When connection returns, Sync creates this inspection on the server and uploads everything. It is NOT approved offline.',
          [{ text: 'Continue offline', onPress: () => router.push({ pathname: '/barcode/[step]', params: { step: '1' } }) },
           { text: 'Stay here', style: 'cancel' }]);
      } else showAlert('Could not create inspection', safeErrorMessage(e));
    } finally { setBusy(false); }
  };
  return (
    <Screen><KeyboardAvoidingView behavior={keyboardBehavior(Platform.OS)} style={{ flex: 1 }}>
    <FlatList data={filtered} keyExtractor={keyExtractor} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      initialNumToRender={12} maxToRenderPerBatch={10} windowSize={7} updateCellsBatchingPeriod={50} removeClippedSubviews
      contentContainerStyle={{ padding: S.md, paddingBottom: S.md }}
      ListHeaderComponent={<>
        {/* Selected-machine hero — acid-lime, black text, black check orb.
            Headline is the machine code alone (no orphan "01" wrap). */}
        <View style={{ marginBottom: S.sm, backgroundColor: C.primary, borderRadius: R.hero, paddingVertical: 12, paddingHorizontal: S.md, flexDirection: 'row', alignItems: 'center', gap: S.md }}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={{ color: C.onPrimary, opacity: 0.68, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2 }}>SELECTED MACHINE</Text>
            <Text style={{ color: C.onPrimary, fontSize: 20, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.3, marginTop: 2, lineHeight: 24, fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{draft.machine.code || cleanMachine.name}</Text>
            {heroSubtitle ? <Text style={{ color: C.onPrimary, opacity: 0.72, marginTop: 1, lineHeight: 17, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }} numberOfLines={1} ellipsizeMode="tail">{heroSubtitle}</Text> : null}
          </View>
          <View style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: C.obsidian, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
            <Icon name="check" size={18} color={C.lime} />
          </View>
        </View>
        {gate ? (
          <View style={{ marginBottom: S.sm }}>
            <ReleaseGateBadge gate={gate} />
          </View>
        ) : null}
        <RepeatDefectWarningPanel machineId={draft.machine.id} machineCode={draft.machine.code}
          partId={draft.part?.id ?? null} partRevisionId={draft.revision?.id ?? null} />
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: S.md, marginBottom: S.sm }}>
          <SectionTitle>Select part</SectionTitle>
          <Text style={{ color: C.muted, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'], flexShrink: 0 }} numberOfLines={1}>{`${filtered.length} active parts`}</Text>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 12, paddingHorizontal: 12, minHeight: 44, marginBottom: S.sm }}>
          <Icon name="search" size={18} color={C.muted} />
          <TextInput accessibilityLabel="Search parts by part number or name" value={q} onChangeText={setQ}
            placeholder="Search part number or name…" placeholderTextColor={C.faint}
            autoCapitalize="none" autoCorrect={false} returnKeyType="search"
            style={{ flex: 1, color: C.text, fontSize: 14.5, minHeight: 44, paddingVertical: 0 }} />
          {q ? (
            <Pressable accessibilityRole="button" accessibilityLabel="Clear search" onPress={() => setQ('')} hitSlop={6}
              style={({ pressed }) => ({ minHeight: 44, minWidth: 36, alignItems: 'center', justifyContent: 'center', marginRight: -6, opacity: pressed ? 0.8 : 1 })}>
              <Icon name="x" size={17} color={C.muted} />
            </Pressable>) : null}
        </View>
        {error ? <ErrorBox message={error} onRetry={loadParts} /> : null}
      </>}
      ListEmptyComponent={loading ? <><Skeleton height={58} /><Skeleton height={58} /></> : error && !parts.length ? null
        : q.trim() ? <EmptyState icon="search" title="No parts match" hint={`Nothing matches “${q.trim()}”. Try another part number or name.`} />
        : <EmptyState icon="part" title="No parts available" hint="Parts are managed by QE/QM on the web portal." />}
      renderItem={renderItem} />
    {/* Batch/lot + CTA pinned: never buried below 100 part rows. */}
    <StickyFooter>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: S.sm, marginBottom: 8 }}>
        <Text style={{ color: draft.part ? C.text : C.muted, fontSize: 13.5, fontFamily: FONT.heading, fontWeight: '700', fontVariant: ['tabular-nums'], flex: 1, minWidth: 0 }} numberOfLines={1} ellipsizeMode="tail">
          {draft.part ? draft.part.part_number : 'Select a part above'}
        </Text>
        {draft.revision ? <View style={{ backgroundColor: C.obsidian, borderRadius: R.pill, paddingHorizontal: 10, height: 26, alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
          <Text maxFontSizeMultiplier={1.3} style={{ color: C.lime, fontSize: 11, fontFamily: FONT.semibold, fontWeight: '600', includeFontPadding: false }}>{formatRevisionLabel(draft.revision.revision_code)}</Text>
        </View> : null}
      </View>
      <TextInput accessibilityLabel="Batch / lot number" value={draft.batchLot}
        onChangeText={(t: string) => setDraft({ ...draft, batchLot: t })}
        placeholder="Batch / lot (e.g. LOT-2026-001)" placeholderTextColor={C.faint} autoCapitalize="characters" autoCorrect={false}
        style={{ backgroundColor: C.inputBg, borderWidth: 1, borderColor: lotError ? C.ng : C.border, borderRadius: 12, color: C.text, fontSize: 15, fontVariant: ['tabular-nums'], paddingHorizontal: 14, minHeight: 44, marginBottom: 8 }} />
      <TextInput accessibilityLabel="Material lot code (optional)" value={lotCode}
        onChangeText={setLotCode}
        placeholder="Material lot MAT-YYYY-XXXX (optional, IQC accepted)" placeholderTextColor={C.faint} autoCapitalize="characters" autoCorrect={false}
        style={{ backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border, borderRadius: 12, color: C.text, fontSize: 15, fontVariant: ['tabular-nums'], paddingHorizontal: 14, minHeight: 44, marginBottom: 8 }} />
      {lotError ? <Text accessibilityLiveRegion="polite" style={{ color: C.ngDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 13, marginBottom: 8 }}>{lotError}</Text> : null}
      <PrimaryButton title="Continue to barcode scan" icon="barcode" onPress={proceed} loading={busy} disabled={!draft.part || !draft.revision} />
    </StickyFooter>
    </KeyboardAvoidingView></Screen>
  );
}
