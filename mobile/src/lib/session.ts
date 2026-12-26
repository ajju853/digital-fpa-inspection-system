/** Session isolation — pure logic, unit-tested.
 * Shared-device safety: drafts/outbox belong to one user. A different user
 * logging in (e.g. previous token expired, no explicit logout) must never
 * see or sync the previous user's local data — and must never silently
 * destroy it either (FPA-QA-007). Instead of the old wipe-on-switch, the
 * previous user's work is QUARANTINED per owner (encrypted at rest like
 * drafts, invisible to the new session, excluded from its sync) and
 * restored when that user logs in again. The switch surfaces a warning
 * with counts. Explicit logout remains the only path that deletes local
 * work, and its pending-sync guard counts quarantined work too. */
export interface OwnedDraft { ownerId?: string }
export function draftsForUser<T extends OwnedDraft>(drafts: T[], userId: string | null | undefined): T[] {
  if (!userId) return [];
  return drafts.filter((d) => d.ownerId === userId);
}
/** True when the login is a different user than the cached previous one. */
export function isDifferentUser(previousUserId: string | null | undefined, nextUserId: string): boolean {
  return !!previousUserId && previousUserId !== nextUserId;
}
/** must_change_password: only the change-password screen is reachable. */
export function passwordChangeRedirect(user: { must_change_password?: boolean } | null, segment: string): string | null {
  if (user?.must_change_password && segment !== 'change-password') return '/change-password';
  return null;
}

// ------------------------------------------------------- quarantine (007)
export interface LocalWork<D, O, V> { drafts: D[]; outbox: O[]; voiceQueue: V[] }
export interface QuarantinedWork<D, O, V> extends LocalWork<D, O, V> {
  ownerId: string; quarantinedAt: number;
}
export interface WorkCounts { drafts: number; outbox: number; voice: number; total: number }
export const workCounts = <D, O, V>(w: LocalWork<D, O, V>): WorkCounts => ({
  drafts: w.drafts.length, outbox: w.outbox.length, voice: w.voiceQueue.length,
  total: w.drafts.length + w.outbox.length + w.voiceQueue.length,
});

interface LinkedOp { inspectionLocalId: string }
interface DraftLike extends OwnedDraft { localId: string }

function mergeBy<T>(base: T[], extra: T[], key: (t: T) => string): T[] {
  const seen = new Set(base.map(key));
  return [...base, ...extra.filter((t) => !seen.has(key(t)))];
}

/**
 * Transition local work to a (possibly different) user's session.
 * - Drafts owned by `nextUserId` stay active; their linked outbox/voice
 *   items stay with them.
 * - Everything else (previous user's drafts and linked items, plus
 *   orphan ops that belong to no active draft) is quarantined under its
 *   owner — never deleted, never visible to the new session.
 * - Any quarantined work belonging to `nextUserId` is restored into the
 *   active set (deduped; current copies win).
 * Returns the warning to surface when work was quarantined, else null.
 */
export function switchUserWork<
  D extends DraftLike, O extends LinkedOp & { id: string },
  V extends LinkedOp & { clientMutationId: string },
>(args: {
  previousUserId?: string | null;
  nextUserId: string;
  current: LocalWork<D, O, V>;
  quarantine: QuarantinedWork<D, O, V>[];
  now?: number;
}): {
  active: LocalWork<D, O, V>;
  quarantine: QuarantinedWork<D, O, V>[];
  warning: string | null;
  quarantined: WorkCounts;
  restored: WorkCounts;
} {
  const { previousUserId, nextUserId, current } = args;
  const now = args.now ?? Date.now();
  const ownerOf = (d: D) => d.ownerId ?? previousUserId ?? 'unknown-owner';

  const mine = current.drafts.filter((d) => ownerOf(d) === nextUserId);
  const foreign = current.drafts.filter((d) => ownerOf(d) !== nextUserId);
  const mineIds = new Set(mine.map((d) => d.localId));
  const foreignIds = new Set(foreign.map((d) => d.localId));
  // Ops/voice follow their draft; orphans (draft gone) belong to the
  // previous session and are quarantined with it, never synced by the
  // new user.
  const splitLinked = <T extends LinkedOp>(items: T[]) => ({
    active: items.filter((i) => mineIds.has(i.inspectionLocalId)),
    foreign: items.filter((i) => !mineIds.has(i.inspectionLocalId)),
  });
  const outbox = splitLinked(current.outbox);
  const voice = splitLinked(current.voiceQueue);

  // Group newly-quarantined work by owner. Linked items join their
  // draft's owner; orphans join the previous user (or unknown-owner).
  const draftOwner = new Map(foreign.map((d) => [d.localId, ownerOf(d)]));
  const orphanOwner = previousUserId && previousUserId !== nextUserId
    ? previousUserId : 'unknown-owner';
  const byOwner = new Map<string, LocalWork<D, O, V>>();
  const bucket = (owner: string) => {
    if (!byOwner.has(owner)) byOwner.set(owner, { drafts: [], outbox: [], voiceQueue: [] });
    return byOwner.get(owner) as LocalWork<D, O, V>;
  };
  for (const d of foreign) bucket(ownerOf(d)).drafts.push(d);
  for (const o of outbox.foreign) {
    bucket(draftOwner.get(o.inspectionLocalId) ?? orphanOwner).outbox.push(o);
  }
  for (const v of voice.foreign) {
    bucket(draftOwner.get(v.inspectionLocalId) ?? orphanOwner).voiceQueue.push(v);
  }
  void foreignIds;

  // Restore the next user's quarantined work; merge the rest.
  const restoredEntry = args.quarantine.find((q) => q.ownerId === nextUserId);
  const quarantine: QuarantinedWork<D, O, V>[] = args.quarantine
    .filter((q) => q.ownerId !== nextUserId)
    .map((q) => ({ ...q }));
  for (const [owner, work] of byOwner) {
    const existing = quarantine.find((q) => q.ownerId === owner);
    if (existing) {
      existing.drafts = mergeBy(work.drafts, existing.drafts, (d) => d.localId);
      existing.outbox = mergeBy(work.outbox, existing.outbox, (o) => o.id);
      existing.voiceQueue = mergeBy(
        work.voiceQueue, existing.voiceQueue, (v) => v.clientMutationId);
      existing.quarantinedAt = now;
    } else {
      quarantine.push({ ownerId: owner, quarantinedAt: now, ...work });
    }
  }

  const active: LocalWork<D, O, V> = {
    drafts: mergeBy(mine, restoredEntry?.drafts ?? [], (d) => d.localId),
    outbox: mergeBy(outbox.active, restoredEntry?.outbox ?? [], (o) => o.id),
    voiceQueue: mergeBy(
      voice.active, restoredEntry?.voiceQueue ?? [], (v) => v.clientMutationId),
  };
  const quarantined = workCounts({
    drafts: foreign, outbox: outbox.foreign, voiceQueue: voice.foreign,
  });
  const restored = restoredEntry
    ? workCounts(restoredEntry) : { drafts: 0, outbox: 0, voice: 0, total: 0 };
  const warning = quarantined.total > 0
    ? `A previous user left ${quarantined.drafts} draft(s), `
      + `${quarantined.outbox} queued sync item(s) and `
      + `${quarantined.voice} voice remark(s) on this device. They are `
      + 'preserved but hidden from your account and will not sync under '
      + 'it; that user can restore them by logging in again. Logging out '
      + 'and choosing discard would permanently delete them.'
    : null;
  return { active, quarantine, warning, quarantined, restored };
}

/** Flatten quarantined work for pending-sync accounting (logout guard). */
export function quarantinedWork<D, O, V>(
  quarantine: QuarantinedWork<D, O, V>[],
): LocalWork<D, O, V> {
  return {
    drafts: quarantine.flatMap((q) => q.drafts),
    outbox: quarantine.flatMap((q) => q.outbox),
    voiceQueue: quarantine.flatMap((q) => q.voiceQueue),
  };
}
