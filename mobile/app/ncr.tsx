/** NCR + 8D/CAPA (Phase 3) — stack route, 5 tabs unchanged.
 * Floor flow: my assigned CAPA actions, mark done with photo
 * proof (offline-safe encrypted queue), open NCRs for context.
 * Full 8D/5-Why/D8 sign-off stays desktop-first on web.
 * Obsidian + Daylight via theme tokens; explicit lineHeight,
 * includeFontPadding false, insets.bottom safe area. */
import React, { useCallback, useState } from 'react';
import { Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { showAlert } from '../src/lib/alert';
import { compressEvidencePhoto } from '../src/lib/photoCompress';
import { useApp } from '../src/lib/store';
import {
  canUpdateOwnCapa, canVerifyNcr, canViewNcr,
} from '../src/lib/roles';
import {
  Card, EmptyState, ErrorBox, Field, GhostButton, PrimaryButton,
  Screen, ScreenHeader, Skeleton,
} from '../src/components/ui';
import { goBackOrHome } from '../src/lib/navigation';
import { useTheme } from '../src/lib/themeContext';
import { Icon } from '../src/components/icons';
import { C, FONT, S } from '../src/theme';
import { safeErrorMessage } from '../src/lib/validate';
import {
  CapaAction, NcrRecord, QueuedCompletion,
  completeActionOfflineSafe, completionProofError, fetchMyActions,
  fetchOpenNcrs, flushQueue, loadQueue,
} from '../src/lib/ncr';
import { statusLabelI18n } from '../src/i18n';
import type { TranslationKey, Translator } from '../src/i18n';

const ACTION_TYPE_KEYS: Record<string, TranslationKey> = {
  CONTAINMENT: 'ncr.actionType.CONTAINMENT',
  CORRECTION: 'ncr.actionType.CORRECTION',
  CORRECTIVE: 'ncr.actionType.CORRECTIVE',
  PREVENTIVE: 'ncr.actionType.PREVENTIVE',
};
function actionTypeText(type: string | null | undefined,
                        t: Translator): string {
  const key = ACTION_TYPE_KEYS[(type || '').toUpperCase()];
  return key ? t(key) : (type || t('ncr.actionFallback'));
}
const SEVERITY_KEYS: Record<string, TranslationKey> = {
  MINOR: 'ncr.severity.MINOR', MAJOR: 'ncr.severity.MAJOR',
  CRITICAL: 'ncr.severity.CRITICAL',
};
function severityText(severity: string | null | undefined,
                      t: Translator): string {
  const key = SEVERITY_KEYS[(severity || '').toUpperCase()];
  return key ? t(key) : (severity || t('qms.unknown'));
}
/** Localize known client proof messages; server text verbatim. */
function proofErrorText(message: string, t: Translator): string {
  if (message.startsWith('Corrective action requires a completion note')) {
    return t('ncr.proofNote');
  }
  if (message.startsWith('Corrective action requires a photo proof')) {
    return t('ncr.proofPhoto');
  }
  return message;
}

const text = (fontSize: number, lineHeight: number) => ({
  fontSize, lineHeight, includeFontPadding: false as const,
});

export default function Ncr() {
  const { user, t, lang } = useApp();
  const router = useRouter();
  const { isDaylight } = useTheme();
  const insets = useSafeAreaInsets();
  const [tab, setTab] = useState<'actions' | 'ncrs'>('actions');
  const [actions, setActions] = useState<CapaAction[] | null>(null);
  const [ncrs, setNcrs] = useState<NcrRecord[] | null>(null);
  const [queued, setQueued] = useState<QueuedCompletion[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [target, setTarget] = useState<CapaAction | null>(null);
  const [note, setNote] = useState('');
  const [photoUri, setPhotoUri] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!canViewNcr(user)) return;
    // Replay any offline completions first (idempotent server-side).
    // Explicit screen flush: own items + legacy unstamped ones;
    // another user's stamped items stay quarantined (global
    // auto-sync in the store flushes own items from anywhere).
    await flushQueue({ ownerId: user?.id, includeLegacy: true })
      .catch(() => {});
    setQueued((await loadQueue().catch(() => []))
      .filter((q) => !q.owner_id || q.owner_id === user?.id));
    try {
      const [mine, open] = await Promise.all([
        fetchMyActions(), fetchOpenNcrs(),
      ]);
      setActions(mine.data ?? []);
      setNcrs(open.data ?? []);
      setLoadError(null);
    } catch (e: any) {
      setLoadError(safeErrorMessage(e));
      // Keep actions/ncrs null on failed first load: KPI zeros and
      // empty states would claim 'nothing assigned' for an error.
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const pickPhoto = async () => {
    const r = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.9,
    });
    if (!r.canceled && r.assets[0]) {
      // Same 1600px evidence rule as inspection photos: proof is
      // queued encrypted offline, full-res originals bloat the queue.
      setPhotoUri(await compressEvidencePhoto(
        r.assets[0].uri, r.assets[0].width));
    }
  };

  const submitDone = async () => {
    if (!target) return;
    // CORRECTIVE: note + photo proof are mandatory (backend 422s
    // without them) — never queue a completion that cannot sync.
    const proofError = completionProofError(target, note, photoUri);
    if (proofError) {
      showAlert(t('ncr.proofRequired'), proofErrorText(proofError, t));
      return;
    }
    setBusy(true);
    try {
      const result = await completeActionOfflineSafe(
        target, note, photoUri, user?.id);
      showAlert(
        result.queued ? t('ncr.savedOffline') : t('ncr.markedDone'),
        result.queued ? t('ncr.queuedBody') : t('ncr.verifyBody'));
      setTarget(null); setNote(''); setPhotoUri(null);
      load();
    } catch (e: any) {
      showAlert(t('ncr.couldNotMarkDone'), safeErrorMessage(e));
    } finally { setBusy(false); }
  };

  const detailRow = (k: string, v: string) => (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between',
      gap: S.md, paddingVertical: 6 }}>
      <Text style={{ color: C.muted, fontFamily: FONT.semibold,
        fontWeight: '600', ...text(13, 18) }}>{k}</Text>
      <Text style={{ color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', flex: 1, textAlign: 'right',
        fontVariant: ['tabular-nums'], ...text(14, 19) }}
        numberOfLines={2}>{v || '—'}</Text>
    </View>
  );

  const myCount = actions?.length ?? 0;
  const attention = myCount + queued.length;
  const clear = actions !== null && attention === 0;
  const kpis = [
    { label: t('ncr.kpiMyActions'), value: actions === null ? '—' : String(myCount),
      amber: false },
    { label: t('ncr.kpiOpenNcrs'), value: ncrs === null ? '—' : String(ncrs.length), amber: false },
    { label: t('ncr.kpiQueued'), value: String(queued.length),
      amber: queued.length > 0 },
  ];
  const framedEmpty = (title: string, hint: string) => (
    <View accessible accessibilityLabel={`${title}. ${hint}`}
      style={{ backgroundColor: C.card, borderWidth: 1,
        borderColor: C.border, borderRadius: 16, paddingHorizontal: 20,
        paddingVertical: 28, alignItems: 'center' }}>
      <View style={{ width: 52, height: 52, borderRadius: 14,
        backgroundColor: C.okBg, borderWidth: 1, borderColor: C.ok,
        alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="checkCircle" size={26} color={C.okDark} />
      </View>
      <Text style={{ color: C.text, fontFamily: FONT.heading,
        fontWeight: '700', marginTop: 14, textAlign: 'center',
        ...text(16, 21) }}>{title}</Text>
      <Text style={{ color: C.muted, marginTop: 5, textAlign: 'center',
        ...text(12.5, 18) }}>{hint}</Text>
    </View>
  );

  // Deep-link role gate (home already hides the entry): a role
  // without read permission (e.g. Store Receiver) gets a blocked
  // state with a way home, not a 403 error + retry loop. Backend
  // RBAC remains authoritative.
  if (!canViewNcr(user)) return <Screen><ScreenHeader title={t('nav.ncr')} /><EmptyState icon="lock" title={t('shared.notEnabledTitle')} hint={t('shared.notEnabledHint')} actionTitle={t('checklist.goHome')} onAction={() => router.replace('/(tabs)')} /></Screen>;

  return (
    <Screen>
      {/* Shared industrial header: 38px back, title/subtitle, right
          Clear/count pill (assigned actions + queued completions). */}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10,
        paddingHorizontal: S.md, paddingTop: insets.top + 8,
        paddingBottom: 6 }}>
        <Pressable accessibilityRole="button" accessibilityLabel={t('qms.goBack')}
          hitSlop={6} onPress={() => goBackOrHome(router)}
          style={({ pressed }) => ({ width: 38, height: 38,
            borderRadius: 12, backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, alignItems: 'center',
            justifyContent: 'center', opacity: pressed ? 0.8 : 1 })}>
          <Icon name="arrowLeft" size={18} color={C.text} />
        </Pressable>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text accessibilityRole="header" numberOfLines={1}
            style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', letterSpacing: -0.35, ...text(19, 24) }}>
            NCR / 8D CAPA
          </Text>
          <Text numberOfLines={1}
            style={{ color: C.muted, ...text(10.5, 14) }}>
            {t('ncr.subtitle')}
          </Text>
        </View>
        <View accessible
          accessibilityLabel={clear
            ? t('ncr.clearA11y')
            : t('ncr.attentionA11y', { count: attention })}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 5,
            borderRadius: 999, borderWidth: 1, paddingHorizontal: 10,
            paddingVertical: 5, flexShrink: 0,
            backgroundColor: clear ? C.okBg : C.amberBg,
            borderColor: clear ? C.ok : C.amber }}>
          <View style={{ width: 6, height: 6, borderRadius: 3,
            backgroundColor: clear ? C.okDark : C.amberDark }} />
          <Text numberOfLines={1} maxFontSizeMultiplier={1.3}
            style={{ color: clear ? C.okDark : C.amberDark,
              fontFamily: FONT.semibold, fontWeight: '600',
              fontVariant: ['tabular-nums'], ...text(11.5, 15) }}>
            {clear ? t('ncr.clear')
              : t('ncr.openCount', { count: attention })}
          </Text>
        </View>
      </View>
      <ScrollView keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ padding: S.md, paddingTop: S.sm,
          paddingBottom: insets.bottom + S.xl }}>
        {/* KPI strip — real loaded counts; QUEUED goes amber only
            while completions wait to sync. */}
        <View style={{ flexDirection: 'row', gap: 8, marginBottom: 10 }}>
          {kpis.map((k) => (
            <View key={k.label} accessible
              accessibilityLabel={`${k.label.toLowerCase()} ${k.value}`}
              style={{ flex: 1, borderRadius: 12, borderWidth: 1,
                paddingHorizontal: 10, paddingVertical: 8,
                backgroundColor: k.amber ? C.amberBg : C.card,
                borderColor: k.amber ? C.amber : C.border }}>
              <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
                style={{ color: k.amber ? C.amberDark : C.muted,
                  fontFamily: FONT.mono, letterSpacing: 0.8,
                  ...text(9.5, 13) }}>{k.label}</Text>
              <Text style={{ color: k.amber ? C.amberDark : C.text,
                fontFamily: FONT.heading, fontWeight: '700',
                fontVariant: ['tabular-nums'], ...text(17, 22) }}>
                {k.value}
              </Text>
            </View>
          ))}
        </View>

        {/* Four-eyes badge — verification is never self-approval. */}
        <View accessible
          accessibilityLabel={t('ncr.fourEyesA11y')}
          style={{ flexDirection: 'row', gap: 8, alignItems: 'center',
            backgroundColor: C.card, borderWidth: 1,
            borderColor: C.border, borderRadius: 12,
            paddingHorizontal: 11, paddingVertical: 9,
            marginBottom: S.md }}>
          <View style={{ width: 28, height: 28, borderRadius: 8,
            backgroundColor: C.surfaceMuted, alignItems: 'center',
            justifyContent: 'center', flexShrink: 0 }}>
            <Icon name="review" size={15} color={C.neutralIcon} />
          </View>
          <Text numberOfLines={1}
            style={{ color: C.muted, flex: 1, ...text(13, 17) }}>
            <Text style={{ color: C.text, fontFamily: FONT.semibold,
              fontWeight: '600' }}>{t('ncr.fourEyes')}</Text>
            {t('ncr.fourEyesSub')}
          </Text>
          <View style={{ backgroundColor: '#121412', borderRadius: 6,
            paddingHorizontal: 7, paddingVertical: 3, flexShrink: 0,
            borderWidth: 1, borderColor: C.border }}>
            <Text maxFontSizeMultiplier={1.2}
              style={{ color: '#DCFF00', fontFamily: FONT.heading,
                fontWeight: '700', letterSpacing: 0.8, ...text(10, 13) }}>
              4-EYES
            </Text>
          </View>
        </View>

        {queued.length > 0 ? (
          <Card style={{ borderColor: C.amber, borderWidth: 1,
            marginBottom: S.md }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Icon name="clock" size={18} color={C.amber} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1, ...text(15, 20) }}>
                {t('ncr.waitingSync', { count: queued.length })}
              </Text>
            </View>
            <Text style={{ color: C.muted, marginTop: 6,
              ...text(12.5, 18) }}>
              {t('ncr.queuedHint')}
            </Text>
            {queued.map((q) => (
              <Text key={q.client_event_id}
                style={{ color: C.muted, marginTop: 4,
                  fontVariant: ['tabular-nums'], ...text(12.5, 18) }}>
                {t('ncr.queuedAt', {
                  number: q.ncr_number ?? 'NCR',
                  time: new Date(q.queued_at).toLocaleString() })}
                {q.last_error ? ` · ${q.last_error}` : ''}
              </Text>
            ))}
            <GhostButton title={t('qms.syncNow')} icon="sync" size="small"
              onPress={load} />
          </Card>
        ) : null}

        {/* Segmented: only the selected list renders. */}
        <View style={{ flexDirection: 'row', borderRadius: 12,
          backgroundColor: isDaylight ? '#E8ECE4' : '#101210',
          borderWidth: 1, borderColor: C.border, padding: 3, gap: 3,
          marginBottom: S.md }}>
          {([
            { key: 'actions', label: t('ncr.tabMyActions'),
              count: actions === null ? '—' : String(myCount) },
            { key: 'ncrs', label: t('ncr.tabOpenNcrs'),
              count: ncrs === null ? '—' : String(ncrs.length) },
          ] as const).map((tabItem) => {
            const active = tab === tabItem.key;
            return (
              <Pressable key={tabItem.key} accessibilityRole="button"
                accessibilityLabel={t('ncr.tabA11y', {
                  label: tabItem.label, count: tabItem.count })}
                accessibilityState={{ selected: active }} hitSlop={6}
                onPress={() => setTab(tabItem.key)}
                style={({ pressed }) => ({ flex: 1, minHeight: 38,
                  borderRadius: 9, flexDirection: 'row',
                  alignItems: 'center', justifyContent: 'center',
                  gap: 6, paddingHorizontal: 4,
                  backgroundColor: active
                    ? (isDaylight ? '#121412' : '#DCFF00')
                    : 'transparent',
                  opacity: pressed ? 0.85 : 1 })}>
                <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
                  style={{ color: active
                      ? (isDaylight ? '#FFFFFF' : '#121412') : C.muted,
                    fontFamily: FONT.semibold, fontWeight: '600',
                    ...text(13, 17) }}>{tabItem.label}</Text>
                <View style={{ borderRadius: 5, paddingHorizontal: 5,
                  paddingVertical: 1, flexShrink: 0,
                  backgroundColor: active
                    ? (isDaylight ? '#DCFF00' : '#121412')
                    : C.surfaceMuted }}>
                  <Text numberOfLines={1} maxFontSizeMultiplier={1.2}
                    style={{ color: active
                        ? (isDaylight ? '#121412' : '#DCFF00') : C.muted,
                      fontFamily: FONT.heading, fontWeight: '700',
                      fontVariant: ['tabular-nums'], ...text(11, 14) }}>
                    {tabItem.count}
                  </Text>
                </View>
              </Pressable>
            );
          })}
        </View>

        {tab === 'actions' ? (<>
        {loadError && actions === null ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : actions === null ? <Skeleton height={96} />
        : actions.length === 0
          ? framedEmpty(t('ncr.emptyActionsTitle'),
              t('ncr.emptyActionsHint'))
        : actions.map((a) => (
          <Card key={a.id} style={{ marginBottom: S.sm,
            borderColor: a.is_overdue ? C.ng : C.border,
            borderWidth: 1 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Icon name={a.is_overdue ? 'xCircle' : 'clipboard'}
                size={18} color={a.is_overdue ? C.ng : C.muted} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1,
                fontVariant: ['tabular-nums'], ...text(15, 20) }}>
                {a.ncr_number ?? 'NCR'} · {actionTypeText(a.action_type, t)}
              </Text>
              <Text style={{
                color: a.is_overdue ? C.ngDark : C.amberDark,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(12.5, 17) }}>
                {a.is_overdue ? t('ncr.overdue')
                  : statusLabelI18n(lang, a.status)}
              </Text>
            </View>
            <Text style={{ color: C.text, marginTop: 6,
              ...text(14, 20) }}>{a.description}</Text>
            {detailRow(t('ncr.dueDate'), a.due_date ?? '—')}
            {canUpdateOwnCapa(user) ? (
              <PrimaryButton title={t('ncr.markDone')} icon="checkCircle"
                size="small"
                onPress={() => {
                  setTarget(a); setNote(''); setPhotoUri(null);
                }} />
            ) : (
              <Text style={{ color: C.muted, marginTop: 6,
                ...text(12.5, 18) }}>
                {t('ncr.viewOnly')}
              </Text>
            )}
          </Card>
        ))}

        {target ? (
          <Card style={{ marginTop: S.md }}>
            <Text style={{ color: C.text, fontFamily: FONT.heading,
              fontWeight: '700', ...text(15, 20) }}>
              {t('ncr.completeTitle', {
                number: target.ncr_number ?? t('ncr.actionWord') })}
            </Text>
            <Text style={{ color: C.muted, marginTop: 4,
              ...text(13, 19) }}>{target.description}</Text>
            {target.action_type === 'CORRECTIVE' ? (
              <Text style={{ color: C.amberDark, marginTop: 6,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(13, 19) }}>
                {t('ncr.correctiveNote')}
              </Text>
            ) : null}
            <Field label={target.action_type === 'CORRECTIVE'
              ? t('ncr.completionNoteRequired')
              : t('ncr.completionNote')}
              value={note}
              onChangeText={setNote} multiline
              placeholder={t('ncr.notePlaceholder')} />
            <Pressable accessibilityRole="button"
              accessibilityLabel={target.action_type === 'CORRECTIVE'
                ? t('ncr.attachPhotoRequired') : t('ncr.attachPhoto')}
              onPress={pickPhoto}
              style={{ minHeight: 48, borderRadius: 999,
                borderWidth: 1,
                borderColor: target.action_type === 'CORRECTIVE'
                  && !photoUri ? C.amber : C.border,
                alignItems: 'center', justifyContent: 'center',
                flexDirection: 'row', gap: 8, marginBottom: S.md }}>
              <Icon name="camera" size={18} color={C.text} />
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', ...text(14, 19) }}>
                {photoUri ? t('ncr.photoAttached')
                  : target.action_type === 'CORRECTIVE'
                    ? t('ncr.attachPhotoStar') : t('ncr.attachPhoto')}
              </Text>
            </Pressable>
            <PrimaryButton title={t('ncr.markDone')} icon="checkCircle"
              loading={busy}
              disabled={!!completionProofError(
                target, note, photoUri)}
              onPress={submitDone} />
            <GhostButton title={t('common.cancel')} onPress={() => setTarget(null)} />
            <Text style={{ color: C.muted, marginTop: S.sm,
              ...text(12.5, 18) }}>
              {t('ncr.offlineHint')}
            </Text>
          </Card>
        ) : null}
        </>) : (<>
        {loadError && ncrs === null ? (
          <ErrorBox message={loadError} onRetry={load} />
        ) : ncrs === null ? <Skeleton height={96} />
        : ncrs.length === 0
          ? framedEmpty(t('ncr.emptyNcrsTitle'),
              t('ncr.emptyNcrsHint'))
        : ncrs.map((n) => (
          <Card key={n.id} style={{ marginBottom: S.sm }}>
            <View style={{ flexDirection: 'row', alignItems: 'center',
              gap: 8 }}>
              <Text style={{ color: C.text, fontFamily: FONT.heading,
                fontWeight: '700', flex: 1,
                fontVariant: ['tabular-nums'], ...text(15, 20) }}>
                {n.ncr_number}
              </Text>
              <Text style={{
                color: n.severity === 'CRITICAL' ? C.ngDark
                  : n.severity === 'MAJOR' ? C.amberDark : C.muted,
                fontFamily: FONT.heading, fontWeight: '700',
                ...text(12.5, 17) }}>
                {severityText(n.severity, t)}
              </Text>
            </View>
            <Text style={{ color: C.text, marginTop: 6,
              ...text(14, 20) }} numberOfLines={3}>
              {n.problem_statement}
            </Text>
            {detailRow(t('ncr.machinePart'),
              `${n.machine_code ?? '—'} · ${n.part_number ?? '—'}`)}
            {detailRow(t('ncr.stage'), n.requires_full_8d
              ? `${n.current_stage} · ${n.stage_label ?? ''}`
              : t('ncr.correctionOnly'))}
            {n.requires_full_8d
              ? detailRow(t('ncr.effectiveness'),
                  n.effectiveness_status)
              : null}
          </Card>
        ))}
        </>)}

        {/* Footer: full 8D stays desktop-first. */}
        <View style={{ flexDirection: 'row', gap: 8,
          alignItems: 'flex-start', backgroundColor: C.card,
          borderWidth: 1, borderColor: C.border, borderRadius: 12,
          paddingHorizontal: 11, paddingVertical: 9, marginTop: S.md }}>
          <Icon name="info" size={15} color={C.muted} />
          <Text style={{ flex: 1, color: C.muted, ...text(11.5, 16) }}>
            {t('ncr.footer')}{canVerifyNcr(user)
              ? t('ncr.footerVerify') : '.'}
          </Text>
        </View>
      </ScrollView>
    </Screen>
  );
}
