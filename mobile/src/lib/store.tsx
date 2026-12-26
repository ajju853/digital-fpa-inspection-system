/** App state: auth (role-aware), active draft, outbox, sync engine. */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Platform } from 'react-native';
import { api, isNetworkError } from './api';
import { KEYS, getJSON, setJSON, tokens, wipeLocalData } from './storage';
import { Draft, Inspection, User } from './types';
import { OutboxOp, drain, enqueue, newId, newIdempotencyKey, pendingCount, recoverStuckSending, retryOp } from './outbox';
import { draftsForUser, isDifferentUser } from './session';
import { canInspect as canInspectFn, canReview } from './roles';

interface Ctx {
  user: User | null; ready: boolean; lang: 'en' | 'hi'; setLang: (l: 'en' | 'hi') => void;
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
  const [lang, setLangState] = useState<'en' | 'hi'>('en');
  const [draft, setDraftState] = useState<Draft | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [outbox, setOutbox] = useState<OutboxOp[]>([]);
  const [online, setOnline] = useState(true);
  const outboxRef = useRef<OutboxOp[]>([]); outboxRef.current = outbox;
  const userRef = useRef<User | null>(null); userRef.current = user;

  useEffect(() => { (async () => {
    const [savedDrafts, savedOutbox, savedLang, savedUser] = await Promise.all([
      getJSON<Draft[]>(KEYS.drafts, []), getJSON<OutboxOp[]>(KEYS.outbox, []),
      getJSON<'en' | 'hi'>(KEYS.lang, 'en'), getJSON<User | null>(KEYS.userCache, null)]);
    setDrafts(savedDrafts); setOutbox(recoverStuckSending(savedOutbox)); setLangState(savedLang);
    const t = await tokens.getAccess();
    if (t) {
      try { const me = await api<User>('/auth/me'); setUser(me); setJSON(KEYS.userCache, me); const mine = draftsForUser(savedDrafts, me.id); if (mine.length !== savedDrafts.length) { setDrafts(mine); setJSON(KEYS.drafts, mine); } }
      catch (e: any) { if (isNetworkError(e) && savedUser) setUser(savedUser); else await tokens.clear(); }
    }
    setReady(true);
  })(); }, []);

  const persistOutbox = useCallback((q: OutboxOp[]) => { setOutbox(q); setJSON(KEYS.outbox, q); }, []);
  const draftRef = useRef<Draft | null>(null); draftRef.current = draft;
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
  const setLang = useCallback((l: 'en' | 'hi') => { setLangState(l); setJSON(KEYS.lang, l); }, []);

  const login = useCallback(async (username: string, password: string) => {
    const d = await api<any>('/auth/login', { method: 'POST', auth: false, body: { username: username.trim(), password } });
    await tokens.save(d.access_token, d.refresh_token);
    const u: User = d.user ?? (await api<User>('/auth/me'));
    const prev = await getJSON<User | null>(KEYS.userCache, null);
    if (isDifferentUser(prev?.id, u.id)) { setDraftState(null); setDrafts([]); setOutbox([]); await Promise.all([setJSON(KEYS.drafts, []), setJSON(KEYS.outbox, [])]); }
    setUser(u); setJSON(KEYS.userCache, u); setOnline(true);
    return u;
  }, []);
  const refreshUser = useCallback(async () => { const me = await api<User>('/auth/me'); setUser(me); setJSON(KEYS.userCache, me); }, []);
  const logout = useCallback(async () => { await wipeLocalData(); setUser(null); setDraftState(null); setDrafts([]); setOutbox([]); }, []);

  const queueSubmit = useCallback((d: Draft) => {
    const op = { id: newId(), kind: 'submit_inspection' as const, inspectionLocalId: d.localId, idempotencyKey: d.idempotencyKey, payload: { serverId: d.serverId ?? null, version: d.version ?? null } };
    persistOutbox(enqueue(outboxRef.current, op));
    setDraft({ ...d, queuedSubmit: true, updatedAt: Date.now() });
  }, [persistOutbox, setDraft]);
  const retryOutboxOp = useCallback((id: string) => persistOutbox(retryOp(outboxRef.current, id)), [persistOutbox]);

  const syncNow = useCallback(async () => {
    if (pendingCount(outboxRef.current) === 0) return { sent: 0, message: 'Nothing to sync.' };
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
    return { sent, message: sent ? `Synced ${sent} item(s).` : 'Sync could not complete — items stay queued.' };
  }, [persistOutbox]);

  // Separation of duties (QA-01): ADMINISTRATOR cannot review inspections.
  const isReviewer = useMemo(() => canReview(user), [user]);
  const canInspect = useMemo(() => canInspectFn(user), [user]);
  const value: Ctx = { user, ready, lang, setLang, login, logout, refreshUser, draft, setDraft, drafts, outbox, syncNow, queueSubmit, retryOutboxOp, isReviewer, canInspect, online, setOnline };
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}
export { newId, newIdempotencyKey };
