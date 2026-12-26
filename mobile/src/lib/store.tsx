/** App state: auth (role-aware), active draft, outbox, sync engine. */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, isNetworkError } from './api';
import { KEYS, getJSON, setJSON, tokens, wipeLocalData } from './storage';
import { Draft, Inspection, User } from './types';
import { OutboxOp, drain, enqueue, newId, newIdempotencyKey, pendingCount, retryOp } from './outbox';

interface Ctx {
  user: User | null; ready: boolean; lang: 'en' | 'hi'; setLang: (l: 'en' | 'hi') => void;
  login: (u: string, p: string) => Promise<User>; logout: () => Promise<void>;
  draft: Draft | null; setDraft: (d: Draft | null) => void; drafts: Draft[];
  outbox: OutboxOp[]; syncNow: () => Promise<{ sent: number; message: string }>;
  queueSubmit: (d: Draft) => void; retryOutboxOp: (id: string) => void;
  isReviewer: boolean; online: boolean; setOnline: (b: boolean) => void;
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

  useEffect(() => { (async () => {
    const [savedDrafts, savedOutbox, savedLang, savedUser] = await Promise.all([
      getJSON<Draft[]>(KEYS.drafts, []), getJSON<OutboxOp[]>(KEYS.outbox, []),
      getJSON<'en' | 'hi'>(KEYS.lang, 'en'), getJSON<User | null>(KEYS.userCache, null)]);
    setDrafts(savedDrafts); setOutbox(savedOutbox); setLangState(savedLang);
    const t = await tokens.getAccess();
    if (t) {
      try { const me = await api<User>('/auth/me'); setUser(me); setJSON(KEYS.userCache, me); }
      catch (e: any) { if (isNetworkError(e) && savedUser) setUser(savedUser); else await tokens.clear(); }
    }
    setReady(true);
  })(); }, []);

  const persistOutbox = useCallback((q: OutboxOp[]) => { setOutbox(q); setJSON(KEYS.outbox, q); }, []);
  const setDraft = useCallback((d: Draft | null) => {
    setDraftState(d);
    setDrafts((prev) => {
      const next = d ? [d, ...prev.filter((x) => x.localId !== d.localId)] : prev;
      setJSON(KEYS.drafts, next); return next;
    });
  }, []);
  const setLang = useCallback((l: 'en' | 'hi') => { setLangState(l); setJSON(KEYS.lang, l); }, []);

  const login = useCallback(async (username: string, password: string) => {
    const d = await api<any>('/auth/login', { method: 'POST', auth: false, body: { username: username.trim(), password } });
    await tokens.save(d.access_token, d.refresh_token);
    const u: User = d.user ?? (await api<User>('/auth/me'));
    setUser(u); setJSON(KEYS.userCache, u); setOnline(true);
    return u;
  }, []);
  const logout = useCallback(async () => { await wipeLocalData(); setUser(null); setDraftState(null); setDrafts([]); setOutbox([]); }, []);

  const queueSubmit = useCallback((d: Draft) => {
    const op = { id: newId(), kind: 'submit_inspection' as const, inspectionLocalId: d.localId, idempotencyKey: d.idempotencyKey, payload: { serverId: d.serverId ?? null, version: d.version ?? null } };
    persistOutbox(enqueue(outboxRef.current, op));
    setDraft({ ...d, queuedSubmit: true, updatedAt: Date.now() });
  }, [persistOutbox, setDraft]);
  const retryOutboxOp = useCallback((id: string) => persistOutbox(retryOp(outboxRef.current, id)), [persistOutbox]);

  const syncNow = useCallback(async () => {
    if (pendingCount(outboxRef.current) === 0) return { sent: 0, message: 'Nothing to sync.' };
    try { await api('/sync/sessions', { method: 'POST', body: { device: 'mobile', pending: pendingCount(outboxRef.current) } }); } catch { /* session record best-effort */ }
    const exec = async (op: OutboxOp) => {
      const serverId = op.payload.serverId as string | null;
      if (!serverId) throw Object.assign(new Error('Draft not created on server yet — open draft and retry online.'), { status: 409 });
      if (op.kind === 'submit_inspection') {
        const cur = await api<Inspection>(`/inspections/${serverId}`);
        await api(`/inspections/${serverId}/submit`, { method: 'POST', idempotencyKey: op.idempotencyKey, body: { expected_version: cur.version } });
      }
    };
    const { queue, sent } = await drain(outboxRef.current, exec);
    persistOutbox(queue); setOnline(true);
    return { sent, message: sent ? `Synced ${sent} item(s).` : 'Sync could not complete — items stay queued.' };
  }, [persistOutbox]);

  const isReviewer = useMemo(() => !!user?.roles?.some((r) => /QUALITY_ENGINEER|QUALITY_MANAGER|ADMIN/i.test(r)), [user]);
  const value: Ctx = { user, ready, lang, setLang, login, logout, draft, setDraft, drafts, outbox, syncNow, queueSubmit, retryOutboxOp, isReviewer, online, setOnline };
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}
export { newId, newIdempotencyKey };
