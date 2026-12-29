/** Screen 19 — Inspection summary with missing-items list.
 * Obsidian & Acid-Lime: lime stats hero (real counts + ready progress),
 * collapsible missing summary, grouped checklist card with Done/Fix ›
 * pills (incomplete rows tap straight to their screen), sticky submit. */
import React, { useEffect, useMemo, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useRouter } from 'expo-router';
import { api } from '../src/lib/api';
import { useApp } from '../src/lib/store';
import { Inspection } from '../src/lib/types';
import { Card, EmptyState, PrimaryButton, Screen, StatusPill, StickyFooter } from '../src/components/ui';
import { Icon } from '../src/components/icons';
import { C, FONT, R, S } from '../src/theme';
import { hardMissingItems, missingItems } from '../src/lib/completeness';
import { barcodePhotoStatus } from '../src/lib/barcodePhotos';
import { cleanMachineDisplayName } from '../src/lib/machines';
import { formatRevisionLabel } from '../src/lib/parts';

// Hero text is C.onPrimary (on lime); checklist card follows the live theme.

type ChecklistItem = {
  label: string; value: string; done: boolean;
  /** Route an incomplete row taps to (Fix ›). */
  href?: string;
  /** Server-generated value (Inspection no.) — neutral Auto pill, never
   * an amber user action, and excluded from the ready count. */
  auto?: boolean;
};

export default function Summary() {
  const { draft } = useApp(); const router = useRouter();
  const [server, setServer] = useState<Inspection | null>(null);
  const [missingOpen, setMissingOpen] = useState(false);
  useEffect(() => { if (draft?.serverId) api<Inspection>(`/inspections/${draft.serverId}`).then(setServer).catch(() => {}); }, [draft?.serverId]);
  // All derived state memoised on draft/server: toggling the missing
  // details (or any local state) no longer re-runs missingItems and
  // the checkpoint/photo scans. Submit blockers are unchanged.
  const derived = useMemo(() => {
    if (!draft) return null;
    let ok = 0; let ng = 0;
    for (const c of draft.checkpoints) {
      const v = draft.results[c.checkpoint_id]?.result_value;
      if (v === 'OK') ok += 1; else if (v === 'NG') ng += 1;
    }
    const pending = draft.checkpoints.length - ok - ng;
    // 0 checkpoints loaded is NOT done — pending === 0 alone marked an
    // empty 0/0/0 draft green Done.
    const hasCheckpoints = draft.checkpoints.length > 0;
    const missing = missingItems(draft);
    // Only items that actually block submit disable the button. Sync itself
    // resolves server creation / photo uploads (same filter as submit.tsx),
    // so a complete-but-offline draft can still reach Review & submit and
    // queue. Everything else missing => button greyed/disabled.
    // Shared hard-gate classification (completeness.ts): a
    // never-captured photo_required photo blocks here; a captured
    // but not-yet-uploaded one is sync-resolvable and does not.
    const submitBlockers = hardMissingItems(draft);
    const bcPhotos = barcodePhotoStatus(draft.photoUris);
    const cleanMachine = cleanMachineDisplayName(draft.machine?.name);
    const machineLabel = draft.machine
      ? [draft.machine.code, cleanMachine.name].filter(Boolean).join(' · ') || 'Machine'
      : '—';
    const revisionLabel = formatRevisionLabel(draft.revision?.revision_code);
    const uploadedPhotos = draft.photoUris.filter((p) => p.serverPhotoId).length;
    const checklist: ChecklistItem[] = [
      { label: 'Machine', value: machineLabel, done: !!draft.machine },
      { label: 'Part', value: draft.part ? [draft.part.part_number, revisionLabel].filter(Boolean).join(' · ') : '—', done: !!draft.part },
      { label: 'Batch / lot', value: draft.batchLot || 'Not entered', done: !!draft.batchLot, href: '/part-info' },
      { label: 'Barcodes', value: `${draft.barcodes.length} / 3 captured`, done: draft.barcodes.length >= 3, href: '/barcode/1' },
      { label: 'Barcode photos', value: `${bcPhotos.filter((s) => s.present).length} / 3 captured · ${bcPhotos.filter((s) => s.uploaded).length} uploaded`, done: bcPhotos.every((s) => s.present), href: '/barcode-photos' },
      { label: 'Checkpoints', value: hasCheckpoints ? `${ok} OK · ${ng} NG · ${pending} pending` : 'No checkpoints loaded yet', done: hasCheckpoints && pending === 0, href: '/checklist' },
      { label: 'Surface grade', value: draft.gradeId ? 'Selected' : 'Not selected', done: !!draft.gradeId, href: '/grades' },
      { label: 'Evidence photos', value: `${draft.photoUris.length} attached${uploadedPhotos ? ` · ${uploadedPhotos} uploaded` : ''}`, done: draft.photoUris.length > 0, href: '/camera' },
      { label: 'Inspection no.', value: server?.inspection_number || 'Assigned on submit', done: !!server?.inspection_number, auto: !server?.inspection_number },
    ];
    // Ready progress excludes the server-generated Inspection no. row.
    const requiredItems = checklist.filter((item) => item.label !== 'Inspection no.');
    return {
      ok, ng, pending, missing, submitBlockers,
      submitBlocked: submitBlockers.length > 0,
      machineLabel, checklist,
      readyCount: requiredItems.filter((item) => item.done).length,
      requiredCount: requiredItems.length,
    };
  }, [draft, server]);
  if (!draft || !derived) return <Screen><EmptyState icon="inspections" title="No active inspection" actionTitle="Go home" onAction={() => router.replace('/(tabs)')} /></Screen>;
  const { ok, ng, pending, missing, submitBlockers, submitBlocked, machineLabel, checklist, readyCount, requiredCount } = derived;
  const stat = (label: string, value: number) => (
    <View accessible accessibilityLabel={`${label}: ${value}`} style={{ flex: 1 }}>
      <Text style={{ color: C.onPrimary, fontSize: 30, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.5, fontVariant: ['tabular-nums'] }}>{value}</Text>
      <Text style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', opacity: 0.75 }}>{label}</Text>
    </View>);
  const pill = (item: ChecklistItem) => (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: item.auto ? C.slateBg : item.done ? C.okBg : C.amberBg, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 5, marginTop: 2 }}>
      {item.done && !item.auto ? <Icon name="check" size={12} color={C.okDark} /> : null}
      <Text style={{ color: item.auto ? C.slate : item.done ? C.okDark : C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>
        {item.auto ? 'Auto' : item.done ? 'Done' : 'Fix ›'}
      </Text>
    </View>);
  return (
    <Screen>
      <ScrollView contentContainerStyle={{ padding: S.md, paddingBottom: 24 }}>
        {/* Lime stats hero — real checkpoint counts from the draft. */}
        <View style={{ backgroundColor: C.primary, borderRadius: 28, paddingVertical: 14, paddingHorizontal: S.md }}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: S.sm }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ color: C.onPrimary, fontSize: 11, fontFamily: FONT.medium, fontWeight: '500', letterSpacing: 1.2, opacity: 0.7 }}>READY CHECK</Text>
              <Text style={{ color: C.onPrimary, fontSize: 19, fontFamily: FONT.heading, fontWeight: '700', letterSpacing: -0.4, lineHeight: 24, marginTop: 4 }} numberOfLines={1} ellipsizeMode="tail">
                {draft.machine ? machineLabel : 'Machine'}
              </Text>
            </View>
            <StatusPill status={draft.queuedSubmit ? 'QUEUED' : server?.status || 'DRAFT'} />
          </View>
          <View style={{ flexDirection: 'row', gap: S.md, marginTop: S.md }}>
            {stat('OK passed', ok)}{stat('NG found', ng)}{stat('Pending', pending)}
          </View>
          {/* Ready progress — required rows done, Inspection no. excluded. */}
          <View accessible accessibilityLabel={`${readyCount} of ${requiredCount} ready`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 12 }}>
            <View style={{ flex: 1, height: 5, borderRadius: 999, backgroundColor: 'rgba(18,20,18,0.14)', overflow: 'hidden' }}>
              <View style={{ width: `${requiredCount ? Math.round((readyCount / requiredCount) * 100) : 0}%`, height: '100%', borderRadius: 999, backgroundColor: '#121412' }} />
            </View>
            <Text style={{ color: C.onPrimary, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600', fontVariant: ['tabular-nums'] }}>{readyCount} / {requiredCount} ready</Text>
          </View>
        </View>
        {draft.queuedSubmit ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 12, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, padding: S.md }}><Icon name="clock" size={17} color={C.amberDark} /><Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 20 }}>Queued for sync — NOT approved until server confirms.</Text></View> : null}
        {/* Collapsible missing summary — one bar, exact bullets on tap. */}
        {missing.length ? (
          <View style={{ marginTop: 12, backgroundColor: C.amberBg, borderWidth: 1, borderColor: C.amber, borderRadius: R.ctrl, paddingHorizontal: S.md, paddingVertical: 10 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Icon name="alertTriangle" size={18} color={C.amberDark} />
              <Text style={{ color: C.amberDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1, lineHeight: 19 }}>
                {submitBlocked
                  ? `${submitBlockers.length} item${submitBlockers.length === 1 ? '' : 's'} missing before submit`
                  : 'Waiting to sync before submit'}
                {!draft.serverId || draft.queuedSubmit ? ' · offline' : ''}
              </Text>
              <Pressable accessibilityRole="button" accessibilityLabel={missingOpen ? 'Hide missing item details' : 'Show missing item details'}
                accessibilityState={{ expanded: missingOpen }} hitSlop={6} onPress={() => setMissingOpen((open) => !open)}
                style={({ pressed }) => ({ backgroundColor: C.card, borderWidth: 1, borderColor: C.amber, borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 5, opacity: pressed ? 0.75 : 1 })}>
                <Text style={{ color: C.amberDark, fontSize: 12, fontFamily: FONT.semibold, fontWeight: '600' }}>{missingOpen ? 'Details ▴' : 'Details ▾'}</Text>
              </Pressable>
            </View>
            {missingOpen ? missing.map((m) => <Text key={m} style={{ color: C.amberDark, marginTop: 6, lineHeight: 19 }}>• {m}</Text>) : null}
          </View>
        ) : <Card style={{ marginTop: 12, borderColor: C.ok, backgroundColor: C.okBg, flexDirection: 'row', alignItems: 'center', gap: 8 }}><Icon name="checkCircle" size={20} color={C.okDark} /><Text style={{ color: C.okDark, fontFamily: FONT.heading, fontWeight: '700', flex: 1 }}>Everything complete — ready to submit</Text></Card>}
        {/* Grouped checklist card — Done/Fix › pills from real draft state;
            incomplete rows tap straight to the screen that fixes them. */}
        <View style={{ marginTop: 12, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, borderRadius: 18, paddingHorizontal: S.md }}>
          {checklist.map((item, i) => {
            const tappable = !item.done && !item.auto && !!item.href;
            const row = (
              <>
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={{ color: C.muted, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12 }}>{item.label}</Text>
                  <Text style={{ color: C.text, fontFamily: FONT.heading, fontWeight: '700', fontSize: 14, lineHeight: 19, flex: 1, fontVariant: ['tabular-nums'] }} numberOfLines={1} ellipsizeMode="tail">{item.value}</Text>
                </View>
                {pill(item)}
              </>);
            const rowStyle = { flexDirection: 'row' as const, alignItems: 'flex-start' as const, gap: S.md, paddingVertical: 7, borderBottomWidth: i === checklist.length - 1 ? 0 : 1, borderBottomColor: C.border };
            return tappable ? (
              <Pressable key={item.label} accessibilityRole="button"
                accessibilityLabel={`${item.label}: ${item.value}, needs fix. Tap to open.`}
                onPress={() => router.push(item.href as never)}
                style={({ pressed }) => [rowStyle, { opacity: pressed ? 0.7 : 1 }]}>
                {row}
              </Pressable>
            ) : (
              <View key={item.label} accessible
                accessibilityLabel={`${item.label}: ${item.value}, ${item.auto ? 'assigned automatically on submit' : item.done ? 'done' : 'needs check'}`}
                style={rowStyle}>
                {row}
              </View>);
          })}
        </View>
      </ScrollView>
      {/* Sticky submit — always reachable, camera shortcut beside it. */}
      <StickyFooter>
        {submitBlocked ? <Text accessibilityLiveRegion="polite" style={{ color: C.amberDark, fontFamily: FONT.semibold, fontWeight: '600', fontSize: 12.5, textAlign: 'center', marginBottom: 8 }}>Tap any “Fix ›” row above to complete before submit.</Text> : null}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <View style={{ flex: 1, minWidth: 0 }}>
            {/* Greyed + disabled while missing items block submit; enabled
                only when complete (sync-resolvable items aside). */}
            <PrimaryButton title="Review & submit" icon="send" disabled={submitBlocked} onPress={() => router.push('/submit')} />
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="Capture photo" onPress={() => router.push('/camera')}
            style={({ pressed }) => ({ width: 48, height: 48, borderRadius: 24, backgroundColor: C.card, borderWidth: 1, borderColor: C.border, alignItems: 'center', justifyContent: 'center', flexShrink: 0, opacity: pressed ? 0.75 : 1 })}>
            <Icon name="camera" size={21} color={C.text} />
          </Pressable>
        </View>
      </StickyFooter>
    </Screen>
  );
}
