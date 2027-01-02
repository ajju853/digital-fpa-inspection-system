/** App state: auth (role-aware), active draft, outbox, sync engine. */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AppState, Platform } from 'react-native';
import { api, isNetworkError, logoutSession, uploadPhoto } from './api';
import { KEYS, getJSON, setJSON, tokens } from './storage';
import { Draft, Inspection, User } from './types';
import { OutboxOp, drain, enqueue, newId, newIdempotencyKey, pendingCount, recoverStuckSending, resetNetworkFailedOps, retryOp, applySyncedSubmitCleanup } from './outbox';
import {
  SyncResult, createSyncLock, draftFingerprint, ensureClientIds,
  mergeSyncProgress, submitIdempotencyKey, syncDraftInspection,
} from './offlineSync';
import {
  PendingSyncSummary, draftNeedsSync, guardedLogout, pendingSyncSummary,
  shouldAutoSync,
} from './pendingSync';
import {
  QuarantinedWork, isDifferentUser, quarantinedWork, switchUserWork,
} from './session';
import { deleteVaultPhoto, migrateDraftPhotos } from './photoVault';
import { canInspect as canInspectFn, canReview } from './roles';
import {
  CheckpointTranslation, CheckpointTranslationMap, Locale, Translator,
  makeTranslator, normalizeLocale,
} from '../i18n';
import {
  QueuedVoiceRemark, drainVoiceQueue, enqueueVoiceRemark, retryVoiceQueue,
} from '../voice/queue';
import { VoiceSource } from '../voice/transcript';
import { applyLocaleFonts } from '../theme';
import { flushQueue as flushNcrQueue } from './ncr';
import { flushIqcQueue } from './sqm';
import { flushEvidenceQueue } from './complaints';
import { wipeAiSession } from '../ai/aiApi';

export interface SaveVoiceRemarkArgs {
  inspectionLocalId: string; inspectionServerId?: string | null;
  checkpointId: string; checkpointCode: string;
  transcript: string; language: Locale; source: VoiceSource;
}

interface Ctx {
  user: User | null; ready: boolean; lang: Locale; setLang: (l: Locale) => void;
  t: Translator; checkpointTranslations: CheckpointTranslationMap;
  voiceQueue: QueuedVoiceRemark[];
  saveVoiceRemark: (a: SaveVoiceRemarkArgs) => Promise<'saved' | 'queued'>;
  /** Different-user login quarantines the previous user's local work
   * per-owner (never silently wipes it, FPA-QA-007) and returns a
   * userSwitchWarning with counts for the UI to surface. */
  login: (u: string, p: string) => Promise<User & { userSwitchWarning?: string | null }>;
  /** Throws PendingSyncError (with counts) when unsynced drafts/outbox/
   * voice items exist, unless opts.force is an explicit user-confirmed
   * discard. Server refresh-family revocation always runs first. */
  logout: (opts?: { force?: boolean }) => Promise<void>;
  refreshUser: () => Promise<void>;
  draft: Draft | null; setDraft: (d: Draft | null) => void; drafts: Draft[];
  outbox: OutboxOp[];
  syncNow: () => Promise<{ sent: number; message: string; conflicts: number }>;
  queueSubmit: (d: Draft) => void; retryOutboxOp: (id: string) => void;
  /** Online submit through the same complete sync sequence as offline
   * (create → checkpoints → barcodes → grade → photos → submit). */
  submitDraft: (d: Draft) => Promise<SyncResult>;
  discardDraft: (localId: string) => void;
  /** Last local-persistence failure, surfaced for UI banners. Storage
   * errors are never silently swallowed (see storage.setJSON). */
  storageError: string | null; clearStorageError: () => void;
  pendingSync: PendingSyncSummary;
  isReviewer: boolean; canInspect: boolean; online: boolean; setOnline: (b: boolean) => void;
}
const AppCtx = createContext<Ctx>(null as any);
export const useApp = () => useContext(AppCtx);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [lang, setLangState] = useState<Locale>('en');
  const [checkpointTranslations, setCheckpointTranslations] = useState<CheckpointTranslationMap>({});
  const [voiceQueue, setVoiceQueue] = useState<QueuedVoiceRemark[]>([]);
  const [draft, setDraftState] = useState<Draft | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [outbox, setOutbox] = useState<OutboxOp[]>([]);
  const [online, setOnline] = useState(true);
  // NCR/IQC offline queues live only in encrypted storage (no React
  // state); their counts feed the logout guard + pending summary so
  // logout never wipes them silently. Refreshed on boot, on the
  // auto-sync tick, and read fresh inside logout().
  const [queueCounts, setQueueCounts] = useState({ ncr: 0, iqc: 0 });
  const refreshQueueCounts = useCallback(async () => {
    const [ncr, iqc] = await Promise.all([
      getJSON<unknown[]>(KEYS.ncrQueue, []).catch(() => []),
      getJSON<unknown[]>(KEYS.iqcQueue, []).catch(() => []),
    ]);
    setQueueCounts({ ncr: ncr.length, iqc: iqc.length });
    return { ncr, iqc };
  }, []);
  const [storageError, setStorageError] = useState<string | null>(null);
  const outboxRef = useRef<OutboxOp[]>([]); outboxRef.current = outbox;
  const userRef = useRef<User | null>(null); userRef.current = user;
  const draftRef = useRef<Draft | null>(null); draftRef.current = draft;
  const draftsRef = useRef<Draft[]>([]); draftsRef.current = drafts;
  const voiceQueueRef = useRef<QueuedVoiceRemark[]>([]);
  voiceQueueRef.current = voiceQueue;
  const syncingRef = useRef<Promise<{ sent: number; message: string; conflicts: number }> | null>(null);
  // Serializes syncNow / submitDraft / logout so they can never overlap
  // (double-push of one draft, or a wipe racing an in-flight sync whose
  // progress would resurrect wiped work). Sync tasks capture the logout
  // epoch at call time; a task queued before a logout aborts instead of
  // running after the wipe.
  const syncLockRef = useRef(createSyncLock());
  const logoutInProgressRef = useRef(false);
  const logoutEpochRef = useRef(0);

  /** Persist with error surfacing: a failed write sets storageError for
   * the UI banner instead of pretending the data was saved. */
  const persist = useCallback(async (key: string, value: unknown): Promise<boolean> => {
    try { await setJSON(key, value); setStorageError(null); return true; }
    catch (e: any) { setStorageError(String(e?.message ?? 'Could not save data on this device.')); return false; }
  }, []);
  const clearStorageError = useCallback(() => setStorageError(null), []);

  // FPA-QA-007 quarantine: another user's drafts/outbox/voice work is
  // preserved per-owner in encrypted storage (KEYS.quarantine), hidden
  // from this session and excluded from its sync, and restored when
  // that user logs in again. It is counted by the logout guard and
  // only deleted on an explicit force-confirmed logout wipe.
  type Quarantine = QuarantinedWork<Draft, OutboxOp, QueuedVoiceRemark>[];
  const quarantineRef = useRef<Quarantine>([]);
  const [quarantine, setQuarantine] = useState<Quarantine>([]);
  // apply* return the persist promise (never rejects; false = write
  // failed and storageError is set) so sync progress can await real
  // on-device persistence instead of assuming it landed.
  const applyDrafts = useCallback((next: Draft[]): Promise<boolean> => {
    draftsRef.current = next; setDrafts(next);
    return persist(KEYS.drafts, next);
  }, [persist]);
  const applyOutbox = useCallback((q: OutboxOp[]): Promise<boolean> => {
    outboxRef.current = q; setOutbox(q); return persist(KEYS.outbox, q);
  }, [persist]);
  const applyVoiceQueue = useCallback((q: QueuedVoiceRemark[]): Promise<boolean> => {
    voiceQueueRef.current = q; setVoiceQueue(q); return persist(KEYS.voiceQueue, q);
  }, [persist]);

  useEffect(() => { (async () => {
    // IMP-09: boot must always reach ready — a storage/auth failure must
    // never leave the app stuck on the splash/loading state.
    try {
    // Access-token read (SecureStore/keystore) runs in parallel with
    // the AsyncStorage records instead of after them — boot latency is
    // the slowest single read, not their sum. getAccess never throws.
    const [savedDrafts, savedOutbox, savedLang, savedUser, savedVoiceQueue,
      savedQuarantine, accessToken] = await Promise.all([
      getJSON<Draft[]>(KEYS.drafts, []), getJSON<OutboxOp[]>(KEYS.outbox, []),
      getJSON<Locale>(KEYS.lang, 'en'), getJSON<User | null>(KEYS.userCache, null),
      getJSON<QueuedVoiceRemark[]>(KEYS.voiceQueue, []),
      getJSON<Quarantine>(KEYS.quarantine, []),
      tokens.getAccess()]);
    applyLocaleFonts(normalizeLocale(savedLang)); setLangState(normalizeLocale(savedLang));
    let current = {
      drafts: savedDrafts, outbox: recoverStuckSending(savedOutbox),
      voiceQueue: savedVoiceQueue,
    };
    let nextQuarantine = savedQuarantine;
    let me: User | null = null;
    if (accessToken) {
      // Fast 5s timeout (IMP-09): a hung/slow server must not block
      // startup; abort surfaces as a network error, so the offline
      // cached-user fallback below still applies.
      try { me = await api<User>('/auth/me', { timeoutMs: 5000 }); }
      catch (e: any) {
        if (isNetworkError(e) && savedUser) me = savedUser;
        // Only an auth/server rejection clears tokens — a network
        // failure/timeout with no cached user keeps them for next boot.
        else if (!isNetworkError(e)) await tokens.clear();
      }
    }
    if (me) {
      // Session isolation (FPA-QA-007): foreign work quarantines,
      // this user's quarantined work restores — nothing is wiped.
      const switched = switchUserWork({
        previousUserId: savedUser?.id, nextUserId: me.id,
        current, quarantine: nextQuarantine,
      });
      current = switched.active; nextQuarantine = switched.quarantine;
      if (switched.warning) setStorageError(switched.warning);
      setUser(me); void persist(KEYS.userCache, me);
    }
    // Legacy plaintext cache photos -> encrypted vault (FPA-QA-018).
    try {
      const migratedActive = await migrateDraftPhotos(current.drafts);
      current = { ...current, drafts: migratedActive.drafts };
      const migratedQuarantine: Quarantine = [];
      let missing = migratedActive.missing.length;
      let migrationErrors = migratedActive.errors.length;
      for (const entry of nextQuarantine) {
        const m = await migrateDraftPhotos(entry.drafts);
        missing += m.missing.length;
        migrationErrors += m.errors.length;
        migratedQuarantine.push({ ...entry, drafts: m.drafts });
      }
      nextQuarantine = migratedQuarantine;
      if (missing) {
        setStorageError(`${missing} captured photo file(s) are missing `
          + 'from this device (purged before they could be secured). '
          + 'Open the draft and retake them.');
      } else if (migrationErrors) {
        setStorageError(`${migrationErrors} captured photo(s) could not `
          + 'be moved into secure storage on this device (storage may be '
          + 'full). They are kept on the draft; free up space and reopen '
          + 'the app to retry.');
      }
    } catch (e: any) {
      setStorageError(`Photo migration failed: ${e?.message ?? e}`);
    }
    draftsRef.current = current.drafts; setDrafts(current.drafts);
    outboxRef.current = current.outbox; setOutbox(current.outbox);
    voiceQueueRef.current = current.voiceQueue; setVoiceQueue(current.voiceQueue);
    quarantineRef.current = nextQuarantine; setQuarantine(nextQuarantine);
    void persist(KEYS.drafts, current.drafts);
    void persist(KEYS.outbox, current.outbox);
    void persist(KEYS.voiceQueue, current.voiceQueue);
    void persist(KEYS.quarantine, nextQuarantine);
    } catch (e: any) {
      // Local data on disk is left untouched (no persist ran past the
      // failure point that could overwrite it with empty state).
      setStorageError(`Could not finish loading local data on this device: ${e?.message ?? e}`);
    } finally {
      void refreshQueueCounts();
      setReady(true);
    }
  })(); }, [persist, refreshQueueCounts]);

  const setDraft = useCallback((d: Draft | null) => {
    // Clearing the active draft (after submit success/rejection) also removes
    // it from the resumable drafts list — a submitted inspection must not be
    // resumable/re-submittable from Offline drafts.
    const clearedId = d ? null : draftRef.current?.localId;
    const stamped: Draft | null = d && !d.ownerId && userRef.current ? { ...d, ownerId: userRef.current.id } : d;
    draftRef.current = stamped; setDraftState(stamped);
    const next = stamped
      ? [stamped, ...draftsRef.current.filter((x) => x.localId !== stamped.localId)]
      : draftsRef.current.filter((x) => x.localId !== clearedId);
    applyDrafts(next);
  }, [applyDrafts]);

  /** Replace one draft in the list (sync progress) without touching
   * others. Resolves false when the on-device write failed. */
  // Fingerprint of the last sync-progress snapshot per draft: if the
  // stored draft's content moved away from that baseline, the user
  // edited during sync and those edits must merge over the next
  // progress snapshot instead of being reverted by it. Server-side
  // canonicalisation (progress differs from baseline, stored draft
  // does not) is not a user edit and passes through untouched.
  const progressBaselineRef = useRef(new Map<string, string>());
  const updateDraft = useCallback(async (d: Draft): Promise<boolean> => {
    const current = draftsRef.current.find((x) => x.localId === d.localId);
    const baseline = progressBaselineRef.current.get(d.localId);
    const incomingFp = draftFingerprint(d);
    const merged = current && baseline !== undefined
      && draftFingerprint(current) !== baseline
      && draftFingerprint(current) !== incomingFp
      ? mergeSyncProgress(current, d) : d;
    progressBaselineRef.current.set(d.localId, incomingFp);
    const stamped = !merged.ownerId && userRef.current ? { ...merged, ownerId: userRef.current.id } : merged;
    if (draftRef.current?.localId === stamped.localId) {
      draftRef.current = stamped; setDraftState(stamped);
    }
    let ok = await applyDrafts(
      [stamped, ...draftsRef.current.filter((x) => x.localId !== stamped.localId)]);
    // Stamp the server id onto voice remarks queued while this inspection
    // was offline-created, so they still sync after the submitted draft
    // leaves the drafts list.
    if (stamped.serverId && voiceQueueRef.current.some(
      (v) => v.inspectionLocalId === stamped.localId && !v.inspectionServerId)) {
      ok = await applyVoiceQueue(voiceQueueRef.current.map((v) => (
        v.inspectionLocalId === stamped.localId && !v.inspectionServerId
          ? { ...v, inspectionServerId: stamped.serverId as string } : v))) && ok;
    }
    return ok;
  }, [applyDrafts, applyVoiceQueue]);
  /** onProgress for syncDraftInspection: progress (client UUIDs, server
   * id, photo ids, fingerprint) must be PERSISTED before the next
   * network step, or an app kill mid-sync duplicates the inspection /
   * loses the submitted fingerprint. A failed write aborts the sync
   * before it can create server state this device cannot resume. */
  const syncProgress = useCallback(async (d: Draft): Promise<void> => {
    if (!await updateDraft(d)) {
      throw new Error('Could not save sync progress on this device — '
        + 'sync stopped before creating server state that could not be '
        + 'resumed. Free up storage and sync again.');
    }
  }, [updateDraft]);
  const removeDrafts = useCallback((localIds: string[]) => {
    if (draftRef.current && localIds.includes(draftRef.current.localId)) {
      draftRef.current = null; setDraftState(null);
    }
    applyDrafts(draftsRef.current.filter((d) => !localIds.includes(d.localId)));
  }, [applyDrafts]);

  // Display-only switch: draft/results are never touched, so changing
  // language mid-inspection cannot lose progress or alter results.
  const setLang = useCallback((l: Locale) => {
    const next = normalizeLocale(l); applyLocaleFonts(next); setLangState(next); void persist(KEYS.lang, next);
  }, [persist]);
  const t = useMemo<Translator>(() => makeTranslator(lang), [lang]);

  // Quality-managed checkpoint translations for the UI language.
  // Cached on device for offline use; missing rows fall back to the
  // canonical English label in checkpointLabel(). English needs none.
  useEffect(() => {
    if (!user || lang === 'en') { setCheckpointTranslations({}); return; }
    let cancelled = false;
    (async () => {
      const cache = await getJSON<Record<string, CheckpointTranslationMap>>(
        KEYS.cpTranslations, {});
      if (!cancelled && cache[lang]) setCheckpointTranslations(cache[lang]);
      try {
        const d = await api<any>(`/i18n/checkpoint-translations?language=${lang}`);
        const map: CheckpointTranslationMap = {};
        for (const row of (d.data ?? []) as CheckpointTranslation[]) {
          if (row.has_translation) map[row.checkpoint_id] = row;
        }
        if (!cancelled) {
          setCheckpointTranslations(map);
          void persist(KEYS.cpTranslations, { ...cache, [lang]: map });
        }
      } catch { /* offline: keep cached translations / English fallback */ }
    })();
    return () => { cancelled = true; };
  }, [user, lang, persist]);

  /** Save a reviewed voice/manual remark transcript. Online + server
   * inspection -> POST now; offline / no server id yet -> queued for
   * sync (idempotent via client_mutation_id). The caller also writes
   * the transcript into the draft checkpoint remark immediately. */
  const saveVoiceRemark = useCallback(async (
    a: SaveVoiceRemarkArgs,
  ): Promise<'saved' | 'queued'> => {
    const item: QueuedVoiceRemark = {
      clientMutationId: newIdempotencyKey(),
      inspectionLocalId: a.inspectionLocalId,
      inspectionServerId: a.inspectionServerId ?? null,
      checkpointId: a.checkpointId, checkpointCode: a.checkpointCode,
      transcript: a.transcript, language: a.language, source: a.source,
      attempts: 0, createdAt: Date.now(),
    };
    if (item.inspectionServerId) {
      try {
        await api(`/inspections/${item.inspectionServerId}/voice-remarks`, {
          method: 'POST',
          body: {
            checkpoint_id: item.checkpointId, transcript: item.transcript,
            language_code: item.language, source: item.source,
            client_mutation_id: item.clientMutationId,
            client_created_at: new Date(item.createdAt).toISOString(),
          },
        });
        return 'saved';
      } catch (e: any) {
        // Queue only transient failures; a 4xx (validation/authz/state)
        // would fail forever, so surface it to the inspector instead.
        if (!(isNetworkError(e) || (e?.status ?? 0) >= 500)) throw e;
      }
    }
    applyVoiceQueue(enqueueVoiceRemark(voiceQueueRef.current, item));
    return 'queued';
  }, [applyVoiceQueue]);

  const login = useCallback(async (username: string, password: string) => {
    wipeAiSession(); // a new session never inherits AI chat/health state
    const d = await api<any>('/auth/login', { method: 'POST', auth: false, body: { username: username.trim(), password } });
    await tokens.save(d.access_token, d.refresh_token);
    let me: User;
    try {
      me = d.user ?? (await api<User>('/auth/me'));
    } catch (e) {
      await tokens.clear();
      throw e;
    }
    const prev = await getJSON<User | null>(KEYS.userCache, null);
    // FPA-QA-007: a different user must never inherit the previous
    // user's work, and that work must never be silently wiped either.
    // Quarantine it per-owner (restored on their next login), restore
    // this user's quarantined work, and surface a warning with counts.
    // Same-user login also restores any quarantine left for them.
    const switched = switchUserWork({
      previousUserId: prev?.id, nextUserId: me.id,
      current: {
        drafts: draftsRef.current, outbox: outboxRef.current,
        voiceQueue: voiceQueueRef.current,
      },
      quarantine: quarantineRef.current,
    });
    try {
      await Promise.all([
        setJSON(KEYS.drafts, switched.active.drafts),
        setJSON(KEYS.outbox, switched.active.outbox),
        setJSON(KEYS.voiceQueue, switched.active.voiceQueue),
        setJSON(KEYS.quarantine, switched.quarantine),
      ]);
    } catch (e) {
      // Fail loudly rather than leak previous work into this session
      // or lose it: new tokens are dropped, local work untouched.
      await tokens.clear();
      throw e;
    }
    if (isDifferentUser(prev?.id, me.id)) {
      draftRef.current = null; setDraftState(null);
    }
    draftsRef.current = switched.active.drafts; setDrafts(switched.active.drafts);
    outboxRef.current = switched.active.outbox; setOutbox(switched.active.outbox);
    voiceQueueRef.current = switched.active.voiceQueue;
    setVoiceQueue(switched.active.voiceQueue);
    quarantineRef.current = switched.quarantine; setQuarantine(switched.quarantine);
    if (switched.warning) setStorageError(switched.warning);
    setUser(me); void persist(KEYS.userCache, me); setOnline(true);
    return { ...me, userSwitchWarning: switched.warning };
  }, [persist]);
  const refreshUser = useCallback(async () => { const me = await api<User>('/auth/me'); setUser(me); void persist(KEYS.userCache, me); }, [persist]);

  const pendingSync = useMemo(() => {
    const q = quarantinedWork(quarantine);
    return pendingSyncSummary({
      drafts: [...drafts, ...q.drafts],
      outbox: [...outbox, ...q.outbox],
      voiceQueue: [...voiceQueue, ...q.voiceQueue],
      ncrQueue: Array.from({ length: queueCounts.ncr }),
      iqcQueue: Array.from({ length: queueCounts.iqc }),
    });
  }, [drafts, outbox, voiceQueue, quarantine, queueCounts]);

  // Logout guard: wipeLocalData deletes unsynced drafts/outbox/voice queue
  // and the encryption key, so pending sync blocks logout until the user
  // syncs or explicitly confirms discarding (opts.force from a dialog
  // that showed the counts). logoutSession still revokes the refresh
  // family server-side first, then wipes, even if the server is unreachable.
  const logout = useCallback(async (opts?: { force?: boolean }) => {
    // Hold the sync lock for the whole guard+wipe: an in-flight sync
    // finishes first (summary then reflects it), and sync tasks queued
    // behind this logout abort on the epoch check instead of
    // resurrecting wiped drafts / the encryption key afterwards.
    logoutEpochRef.current += 1;
    logoutInProgressRef.current = true;
    try {
      await syncLockRef.current.run(async () => {
    const q = quarantinedWork(quarantineRef.current);
    // Fresh read: NCR/IQC items queued since the last count refresh
    // must block (or be named in) the discard confirmation too.
    const queues = await refreshQueueCounts().catch(
      () => ({ ncr: [], iqc: [] }));
    const summary = pendingSyncSummary({
      drafts: [...draftsRef.current, ...q.drafts],
      outbox: [...outboxRef.current, ...q.outbox],
      voiceQueue: [...voiceQueueRef.current, ...q.voiceQueue],
      ncrQueue: queues.ncr, iqcQueue: queues.iqc,
    });
    let wipeError: unknown = null;
    // Throws PendingSyncError before touching the session when unsynced
    // work exists and discard was not explicitly confirmed.
    await guardedLogout(summary, !!opts?.force, async () => {
      try { await logoutSession(); } catch (e) { wipeError = e; }
    });
    quarantineRef.current = []; setQuarantine([]);
    setQueueCounts({ ncr: 0, iqc: 0 });
    wipeAiSession(); // ephemeral AI chat never survives logout (shared tablet)
    setUser(null); draftRef.current = null; setDraftState(null);
    draftsRef.current = []; setDrafts([]);
    outboxRef.current = []; setOutbox([]);
    voiceQueueRef.current = []; setVoiceQueue([]);
    setCheckpointTranslations({}); setStorageError(null);
    if (wipeError) throw wipeError;
      });
    } finally {
      logoutInProgressRef.current = false;
    }
  }, [refreshQueueCounts]);

  const queueSubmit = useCallback((input: Draft) => {
    // Prefer the latest stored draft: sync progress (server id, uploaded
    // photo ids) may be newer than the caller's closure copy, and queuing
    // must never roll that progress back.
    const d = draftsRef.current.find((x) => x.localId === input.localId) ?? input;
    // Stable client UUIDs first, so the eventual create/photo-create
    // retries are idempotent; distinct submit key (backend rejects
    // reusing the create key on the submit endpoint).
    const prepared = { ...ensureClientIds(d), queuedSubmit: true, syncConflict: undefined, updatedAt: Date.now() };
    const key = submitIdempotencyKey(prepared);
    const existing = outboxRef.current.find((q) => q.idempotencyKey === key);
    if (existing) {
      // Re-tap after a conflict/failure re-queues the same op (dedupe).
      if (existing.state === 'conflict' || existing.state === 'failed') {
        applyOutbox(retryOp(outboxRef.current, existing.id));
      }
    } else {
      applyOutbox(enqueue(outboxRef.current, {
        id: newId(), kind: 'submit_inspection' as const,
        inspectionLocalId: prepared.localId, idempotencyKey: key,
        payload: {
          serverId: prepared.serverId ?? null, version: prepared.version ?? null,
          clientInspectionId: prepared.clientInspectionId,
        },
      }));
    }
    void updateDraft(prepared);
  }, [applyOutbox, updateDraft]);
  const retryOutboxOp = useCallback((id: string) => applyOutbox(retryOp(outboxRef.current, id)), [applyOutbox]);

  const discardDraft = useCallback((localId: string) => {
    // Explicit user discard (conflict resolution): draft + its queued ops
    // + its voice remarks go together, nothing half-deleted. Vault
    // photo files are deleted too (FPA-QA-018).
    const discarded = draftsRef.current.find((d) => d.localId === localId);
    for (const photo of discarded?.photoUris ?? []) {
      void deleteVaultPhoto(photo.uri).catch(() => {});
    }
    applyOutbox(outboxRef.current.filter((q) => q.inspectionLocalId !== localId));
    applyVoiceQueue(voiceQueueRef.current.filter((v) => v.inspectionLocalId !== localId));
    removeDrafts([localId]);
  }, [applyOutbox, applyVoiceQueue, removeDrafts]);

  const submitDraft = useCallback(async (input: Draft): Promise<SyncResult> => {
    const epoch = logoutEpochRef.current;
    return syncLockRef.current.run(async (): Promise<SyncResult> => {
    if (epoch !== logoutEpochRef.current || logoutInProgressRef.current) {
      throw new Error('Logout in progress — submit cancelled; '
        + 'the draft was not synced.');
    }
    const d = draftsRef.current.find((x) => x.localId === input.localId) ?? input;
    let result: SyncResult;
    try {
      result = await syncDraftInspection(d, {
        api, uploadPhoto, onProgress: syncProgress,
      }, { submit: true });
    } catch (e: any) {
      if (e?.status === 409) {
        // Surface the conflict on the retained draft, never drop it.
        const local = draftsRef.current.find((x) => x.localId === d.localId);
        if (local) void updateDraft({ ...local, syncConflict: String(e?.message ?? 'Sync conflict — review this draft.') });
      }
      throw e;
    }
    setOnline(true);
    // Server confirmed: the draft leaves the resumable list immediately.
    removeDrafts([result.draft.localId]);
    return result;
    });
  }, [syncProgress, updateDraft, removeDrafts]);

  const syncNow = useCallback(() => {
    if (syncingRef.current) return syncingRef.current;
    const epoch = logoutEpochRef.current;
    const run = syncLockRef.current.run(
      async (): Promise<{ sent: number; message: string; conflicts: number }> => {
      if (epoch !== logoutEpochRef.current || logoutInProgressRef.current) {
        return {
          sent: 0, conflicts: 0,
          message: 'Logout in progress — sync cancelled.',
        };
      }
      let sent = 0; let conflicts = 0; let sawNetworkError = false;

      // Recovery: a queuedSubmit draft whose op was lost (e.g. outbox
      // persistence failed) gets its op back before draining.
      for (const d of draftsRef.current) {
        if (d.queuedSubmit
          && !outboxRef.current.some((q) => q.inspectionLocalId === d.localId
            && q.kind === 'submit_inspection')) {
          queueSubmit(d);
        }
      }

      if (pendingCount(outboxRef.current) > 0) {
        // Backend requires device_id (QA-04): stable per-install id, persisted.
        let deviceId = await getJSON<string | null>(KEYS.deviceId, null);
        if (!deviceId) { deviceId = newId(); await persist(KEYS.deviceId, deviceId); }
        try { await api('/sync/sessions', { method: 'POST', body: { device_id: deviceId, platform: Platform.OS, operations_applied: 0 } }); } catch { /* session record best-effort */ }
        const exec = async (op: OutboxOp) => {
          const local = draftsRef.current.find((x) => x.localId === op.inspectionLocalId)
            ?? (draftRef.current?.localId === op.inspectionLocalId ? draftRef.current : null);
          if (!local) {
            // Legacy op without a local draft: submit-only if it carries a
            // server id; otherwise a surfaced conflict, never a silent drop.
            const serverId = op.payload.serverId as string | null;
            if (!serverId) {
              throw Object.assign(new Error('Queued submission has no local draft and no server inspection — it cannot be synced and needs manual review.'), { status: 409 });
            }
            const cur = await api<Inspection>(`/inspections/${serverId}`);
            // SEC-FPA-003: never submit whatever the server currently
            // holds just because a stale queued op exists. Without the
            // local draft there is no content to compare, so only the
            // exact version captured when the submit was queued may be
            // submitted; anything else is a surfaced conflict.
            const queuedVersion = op.payload.version as number | null;
            if (cur.status !== 'DRAFT' || queuedVersion == null
              || cur.version !== queuedVersion) {
              throw Object.assign(new Error(
                'Queued submission no longer matches the server record '
                + `(server is ${cur.status} v${cur.version}, queued for `
                + `${queuedVersion == null ? 'an unknown version' : `v${queuedVersion}`}). `
                + 'It was NOT submitted — review the inspection before resubmitting.'),
              { status: 409 });
            }
            const key = op.idempotencyKey.endsWith(':submit')
              ? op.idempotencyKey : `${op.idempotencyKey}:submit`;
            await api(`/inspections/${serverId}/submit`, { method: 'POST', idempotencyKey: key, body: { expected_version: queuedVersion } });
            return;
          }
          // Complete flow: create (if needed) → checkpoints → barcodes →
          // grade → photos → submit. A 409 propagates and drain() marks
          // the op conflict; the draft stays on device.
          await syncDraftInspection(local, {
            api, uploadPhoto, onProgress: syncProgress,
          }, { submit: op.kind === 'submit_inspection' });
        };
        const before = outboxRef.current;
        const { queue, sent: drainSent } = await drain(before, exec);
        applyOutbox(queue); sent += drainSent;
        if (drainSent) setOnline(true);
        // Surface conflict/failed ops on their drafts (kept, not lost).
        for (const op of queue) {
          if (op.state === 'conflict' || op.state === 'failed') {
            conflicts += 1;
            const local = draftsRef.current.find((x) => x.localId === op.inspectionLocalId);
            if (local && local.syncConflict !== op.lastError) {
              void updateDraft({ ...local, syncConflict: op.lastError ?? 'Sync conflict — review this draft.' });
            }
          }
          if (op.lastError && /Cannot reach server|no connection/i.test(op.lastError)) sawNetworkError = true;
        }
        // Server-confirmed submits leave the resumable list.
        const cleaned = applySyncedSubmitCleanup(
          draftsRef.current, draftRef.current?.localId ?? null, before, queue);
        if (cleaned.removedLocalIds.length) {
          if (!cleaned.activeLocalId && draftRef.current) {
            draftRef.current = null; setDraftState(null);
          }
          applyDrafts(cleaned.drafts);
        }
      }

      // Drafts that were never queued for submit but hold unsynced content
      // (offline-created, local-only photos, edits since last push) are
      // pushed now WITHOUT submitting — Sync now means the server gets
      // everything the device has.
      for (const d of [...draftsRef.current]) {
        if (d.queuedSubmit || !draftNeedsSync(d)) continue;
        if (!d.machine?.id || !d.revision?.id) continue; // not started enough to create
        if (outboxRef.current.some((q) => q.inspectionLocalId === d.localId)) continue;
        try {
          await syncDraftInspection(d, {
            api, uploadPhoto, onProgress: syncProgress,
          }, { submit: false });
          sent += 1; setOnline(true);
        } catch (e: any) {
          if (isNetworkError(e)) { sawNetworkError = true; break; }
          if (e?.status === 409) {
            conflicts += 1;
            const local = draftsRef.current.find((x) => x.localId === d.localId);
            if (local) void updateDraft({ ...local, syncConflict: String(e?.message ?? 'Sync conflict — review this draft.') });
            continue;
          }
          // Other server rejections (422 etc.) stay visible on the draft.
          const local = draftsRef.current.find((x) => x.localId === d.localId);
          if (local) void updateDraft({ ...local, syncConflict: String(e?.message ?? 'Sync failed — review this draft.') });
        }
      }

      // Voice remarks last, so inspections created by this sync resolve
      // their server id for remarks queued while offline-created.
      if (voiceQueueRef.current.length) {
        const draftsByLocal = new Map(
          draftsRef.current.map((d) => [d.localId, d.serverId ?? null]));
        const drainedVoice = await drainVoiceQueue(
          retryVoiceQueue(voiceQueueRef.current),
          async (item) => {
            await api(`/inspections/${item.inspectionServerId}/voice-remarks`, {
              method: 'POST',
              body: {
                checkpoint_id: item.checkpointId, transcript: item.transcript,
                language_code: item.language, source: item.source,
                client_mutation_id: item.clientMutationId,
                client_created_at: new Date(item.createdAt).toISOString(),
              },
            });
          },
          (item) => draftsByLocal.get(item.inspectionLocalId) ?? null);
        applyVoiceQueue(drainedVoice.queue); sent += drainedVoice.sent;
      }

      if (sawNetworkError) setOnline(false);
      const remaining = pendingSyncSummary({
        drafts: draftsRef.current, outbox: outboxRef.current,
        voiceQueue: voiceQueueRef.current,
        ncrQueue: Array.from({ length: queueCounts.ncr }),
        iqcQueue: Array.from({ length: queueCounts.iqc }),
      });
      const message = conflicts
        ? `Sync finished with ${conflicts} conflict(s) — affected drafts are kept on this device for review.`
        : sent
          ? `Synced ${sent} item(s).${remaining.hasPending ? ` ${remaining.total} item(s) still pending.` : ''}`
          : remaining.hasPending
            ? 'Sync could not complete — items stay queued on this device.'
            : 'Nothing to sync.';
      return { sent, message, conflicts };
      });
    syncingRef.current = run;
    run.finally(() => { if (syncingRef.current === run) syncingRef.current = null; }).catch(() => {});
    return run;
  }, [applyDrafts, applyOutbox, applyVoiceQueue, persist, queueSubmit, syncProgress, updateDraft, queueCounts]);

  // Auto-sync (offline queue): queued submits / voice remarks sync
  // without the inspector hunting for the Sync button — on login/boot
  // with pending work, when the app returns to the foreground, when
  // the browser reports connectivity back (web), and on a 30s retry
  // timer while anything stays queued (covers native connectivity
  // returning while the app sits open; no NetInfo dependency).
  // syncNow dedupes concurrent runs and holds the sync lock, and the
  // predicate only fires for explicitly queued work — never for a
  // merely-edited in-progress draft, and never for another user's
  // quarantined work (refs hold only this session's active queues).
  useEffect(() => {
    if (!ready || !user) return;
    const ownerId = user.id;
    const attempt = () => {
      if (logoutInProgressRef.current) return;
      void refreshQueueCounts();
      // Connectivity may be back (foreground / online event / timer):
      // revive network-parked outbox ops before draining.
      const revived = resetNetworkFailedOps(outboxRef.current);
      if (revived.some((op, i) => op !== outboxRef.current[i])) {
        applyOutbox(revived);
      }
      if (shouldAutoSync({
        drafts: draftsRef.current, outbox: outboxRef.current,
        voiceQueue: voiceQueueRef.current,
      })) void syncNow().catch(() => { /* stays queued; timer retries */ });
      // NCR CAPA completions + IQC submissions queued offline sync
      // globally too — not only when their screens regain focus.
      // Owner-scoped (quarantine): only this user's stamped items
      // flush, never another user's or legacy unstamped items, and
      // the flush stops if the session changes mid-run. Failed
      // (deterministic 4xx) NCR items are not retried on the timer;
      // the NCR screen's explicit flush retries those.
      const isCurrent = () => !logoutInProgressRef.current
        && userRef.current?.id === ownerId;
      void flushNcrQueue({ ownerId, skipFailed: true, isCurrent })
        .catch(() => { /* stays queued; timer retries */ });
      void flushIqcQueue({ ownerId, isCurrent })
        .catch(() => { /* stays queued; timer retries */ });
      void flushEvidenceQueue({ ownerId, skipFailed: true, isCurrent })
        .catch(() => { /* stays queued; timer retries */ });
    };
    attempt();
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') attempt();
    });
    const timer = setInterval(attempt, 30000);
    const onOnline = () => attempt();
    if (Platform.OS === 'web' && typeof window !== 'undefined'
      && typeof window.addEventListener === 'function') {
      window.addEventListener('online', onOnline);
    }
    return () => {
      sub.remove(); clearInterval(timer);
      if (Platform.OS === 'web' && typeof window !== 'undefined'
        && typeof window.removeEventListener === 'function') {
        window.removeEventListener('online', onOnline);
      }
    };
  }, [ready, user, syncNow, refreshQueueCounts, applyOutbox]);

  // Separation of duties (QA-01): ADMINISTRATOR cannot review inspections.
  const isReviewer = useMemo(() => canReview(user), [user]);
  const canInspect = useMemo(() => canInspectFn(user), [user]);
  // Memoised context value: every callback above is useCallback-stable,
  // so the value identity now changes only when a state field actually
  // changes. Previously a fresh object per provider render (theme
  // switch re-rendering the shell, no-op setOnline/setStorageError)
  // re-rendered all ~44 useApp() consumers, incl. mounted tab screens.
  const value = useMemo<Ctx>(() => ({
    user, ready, lang, setLang, t, checkpointTranslations, voiceQueue,
    saveVoiceRemark, login, logout, refreshUser, draft, setDraft, drafts,
    outbox, syncNow, queueSubmit, retryOutboxOp, submitDraft, discardDraft,
    storageError, clearStorageError, pendingSync, isReviewer, canInspect,
    online, setOnline,
  }), [user, ready, lang, setLang, t, checkpointTranslations, voiceQueue,
    saveVoiceRemark, login, logout, refreshUser, draft, setDraft, drafts,
    outbox, syncNow, queueSubmit, retryOutboxOp, submitDraft, discardDraft,
    storageError, clearStorageError, pendingSync, isReviewer, canInspect,
    online]);
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}
export { newId, newIdempotencyKey };
export { PendingSyncError } from './pendingSync';
