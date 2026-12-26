/** App state: auth (role-aware), active draft, outbox, sync engine. */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Platform } from 'react-native';
import { api, isNetworkError } from './api';
import { KEYS, getJSON, setJSON, tokens, wipeLocalData } from './storage';
import { Draft, Inspection, User } from './types';
import { OutboxOp, drain, enqueue, newId, newIdempotencyKey, pendingCount, recoverStuckSending, retryOp } from './outbox';
import { draftsForUser, isDifferentUser } from './session';
import { canInspect as canInspectFn, canReview } from './roles';
import {
  CheckpointTranslation, CheckpointTranslationMap, Locale, Translator,
  makeTranslator, normalizeLocale,
} from '../i18n';
import {
  QueuedVoiceRemark, drainVoiceQueue, enqueueVoiceRemark, retryVoiceQueue,
} from '../voice/queue';
import { VoiceSource } from '../voice/transcript';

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
  login: (u: string, p: string) => Promise<User>; logout: () => Promise<void>; refreshUser: () => Promise<void>;
  draft: Draft | null; setDraft: (d: Draft | null) => void; drafts: Draft[];
  outbox: OutboxOp[]; syncNow: () => Promise<{ sent: number; message: string }>;
  queueSubmit: (d: Draft) => void; retryOutboxOp: (id: string) => void;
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
  const outboxRef = useRef<OutboxOp[]>([]); outboxRef.current = outbox;
  const userRef = useRef<User | null>(null); userRef.current = user;

  useEffect(() => { (async () => {
    const [savedDrafts, savedOutbox, savedLang, savedUser, savedVoiceQueue] = await Promise.all([
      getJSON<Draft[]>(KEYS.drafts, []), getJSON<OutboxOp[]>(KEYS.outbox, []),
      getJSON<Locale>(KEYS.lang, 'en'), getJSON<User | null>(KEYS.userCache, null),
      getJSON<QueuedVoiceRemark[]>(KEYS.voiceQueue, [])]);
    setDrafts(savedDrafts); setOutbox(recoverStuckSending(savedOutbox));
    setLangState(normalizeLocale(savedLang)); setVoiceQueue(savedVoiceQueue);
    const t = await tokens.getAccess();
    if (t) {
      try { const me = await api<User>('/auth/me'); setUser(me); setJSON(KEYS.userCache, me); const mine = draftsForUser(savedDrafts, me.id); if (mine.length !== savedDrafts.length) { setDrafts(mine); setJSON(KEYS.drafts, mine); } }
      catch (e: any) { if (isNetworkError(e) && savedUser) setUser(savedUser); else await tokens.clear(); }
    }
    setReady(true);
  })(); }, []);

  const persistOutbox = useCallback((q: OutboxOp[]) => { setOutbox(q); setJSON(KEYS.outbox, q); }, []);
  const draftRef = useRef<Draft | null>(null); draftRef.current = draft;
  const draftsRef = useRef<Draft[]>([]); draftsRef.current = drafts;
  const setDraft = useCallback((d: Draft | null) => {
    // Clearing the active draft (after submit success/rejection) also removes
    // it from the resumable drafts list — a submitted inspection must not be
    // resumable/re-submittable from Offline drafts.
    const clearedId = d ? null : draftRef.current?.localId;
    const stamped: Draft | null = d && !d.ownerId && userRef.current ? { ...d, ownerId: userRef.current.id } : d;
    setDraftState(stamped);
    setDrafts((prev) => {
      const next = stamped ? [stamped, ...prev.filter((x) => x.localId !== stamped.localId)]
        : prev.filter((x) => x.localId !== clearedId);
      setJSON(KEYS.drafts, next); return next;
    });
  }, []);
  // Display-only switch: draft/results are never touched, so changing
  // language mid-inspection cannot lose progress or alter results.
  const setLang = useCallback((l: Locale) => {
    const next = normalizeLocale(l); setLangState(next); setJSON(KEYS.lang, next);
  }, []);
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
          setJSON(KEYS.cpTranslations, { ...cache, [lang]: map });
        }
      } catch { /* offline: keep cached translations / English fallback */ }
    })();
    return () => { cancelled = true; };
  }, [user, lang]);

  const persistVoiceQueue = useCallback((q: QueuedVoiceRemark[]) => {
    setVoiceQueue(q); setJSON(KEYS.voiceQueue, q);
  }, []);
  const voiceQueueRef = useRef<QueuedVoiceRemark[]>([]);
  voiceQueueRef.current = voiceQueue;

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
    persistVoiceQueue(enqueueVoiceRemark(voiceQueueRef.current, item));
    return 'queued';
  }, [persistVoiceQueue]);

  const login = useCallback(async (username: string, password: string) => {
    const d = await api<any>('/auth/login', { method: 'POST', auth: false, body: { username: username.trim(), password } });
    await tokens.save(d.access_token, d.refresh_token);
    const u: User = d.user ?? (await api<User>('/auth/me'));
    const prev = await getJSON<User | null>(KEYS.userCache, null);
    if (isDifferentUser(prev?.id, u.id)) { setDraftState(null); setDrafts([]); setOutbox([]); setVoiceQueue([]); await Promise.all([setJSON(KEYS.drafts, []), setJSON(KEYS.outbox, []), setJSON(KEYS.voiceQueue, [])]); }
    setUser(u); setJSON(KEYS.userCache, u); setOnline(true);
    return u;
  }, []);
  const refreshUser = useCallback(async () => { const me = await api<User>('/auth/me'); setUser(me); setJSON(KEYS.userCache, me); }, []);
  const logout = useCallback(async () => { await wipeLocalData(); setUser(null); setDraftState(null); setDrafts([]); setOutbox([]); setVoiceQueue([]); setCheckpointTranslations({}); }, []);

  const queueSubmit = useCallback((d: Draft) => {
    const op = { id: newId(), kind: 'submit_inspection' as const, inspectionLocalId: d.localId, idempotencyKey: d.idempotencyKey, payload: { serverId: d.serverId ?? null, version: d.version ?? null } };
    persistOutbox(enqueue(outboxRef.current, op));
    setDraft({ ...d, queuedSubmit: true, updatedAt: Date.now() });
  }, [persistOutbox, setDraft]);
  const retryOutboxOp = useCallback((id: string) => persistOutbox(retryOp(outboxRef.current, id)), [persistOutbox]);

  const syncNow = useCallback(async () => {
    // Voice remarks sync independently of the submit outbox.
    let voiceSent = 0;
    if (voiceQueueRef.current.length) {
      const draftsByLocal = new Map(
        [draftRef.current, ...draftsRef.current].filter(Boolean)
          .map((d: any) => [d.localId, d.serverId ?? null]));
      const drained = await drainVoiceQueue(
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
      persistVoiceQueue(drained.queue); voiceSent = drained.sent;
    }
    if (pendingCount(outboxRef.current) === 0) {
      return voiceSent
        ? { sent: voiceSent, message: `Synced ${voiceSent} voice remark(s).` }
        : { sent: 0, message: 'Nothing to sync.' };
    }
    // Backend requires device_id (QA-04): stable per-install id, persisted.
    let deviceId = await getJSON<string | null>(KEYS.deviceId, null);
    if (!deviceId) { deviceId = newId(); await setJSON(KEYS.deviceId, deviceId); }
    try { await api('/sync/sessions', { method: 'POST', body: { device_id: deviceId, platform: Platform.OS, operations_applied: 0 } }); } catch { /* session record best-effort */ }
    const exec = async (op: OutboxOp) => {
      const serverId = op.payload.serverId as string | null;
      if (!serverId) throw Object.assign(new Error('Draft not created on server yet — open draft and retry online.'), { status: 409 });
      if (op.kind !== 'submit_inspection') throw Object.assign(new Error(`Unsupported sync operation: ${op.kind}`), { status: 409 });
      if (op.kind === 'submit_inspection') {
        const cur = await api<Inspection>(`/inspections/${serverId}`);
        await api(`/inspections/${serverId}/submit`, { method: 'POST', idempotencyKey: op.idempotencyKey, body: { expected_version: cur.version } });
      }
    };
    const { queue, sent } = await drain(outboxRef.current, exec);
    persistOutbox(queue); setOnline(true);
    return { sent: sent + voiceSent, message: (sent + voiceSent) ? `Synced ${sent + voiceSent} item(s).` : 'Sync could not complete — items stay queued.' };
  }, [persistOutbox, persistVoiceQueue]);

  // Separation of duties (QA-01): ADMINISTRATOR cannot review inspections.
  const isReviewer = useMemo(() => canReview(user), [user]);
  const canInspect = useMemo(() => canInspectFn(user), [user]);
  const value: Ctx = { user, ready, lang, setLang, t, checkpointTranslations, voiceQueue, saveVoiceRemark, login, logout, refreshUser, draft, setDraft, drafts, outbox, syncNow, queueSubmit, retryOutboxOp, isReviewer, canInspect, online, setOnline };
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}
export { newId, newIdempotencyKey };
