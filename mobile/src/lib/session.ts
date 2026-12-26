/** Session isolation — pure logic, unit-tested.
 * Shared-device safety: drafts/outbox belong to one user. A different user
 * logging in (e.g. previous token expired, no explicit logout) must never
 * see or sync the previous user's local data. */
export interface OwnedDraft { ownerId?: string }
export function draftsForUser<T extends OwnedDraft>(drafts: T[], userId: string | null | undefined): T[] {
  if (!userId) return [];
  return drafts.filter((d) => d.ownerId === userId);
}
/** True when local data must be wiped before this login session starts. */
export function isDifferentUser(previousUserId: string | null | undefined, nextUserId: string): boolean {
  return !!previousUserId && previousUserId !== nextUserId;
}
/** must_change_password: only the change-password screen is reachable. */
export function passwordChangeRedirect(user: { must_change_password?: boolean } | null, segment: string): string | null {
  if (user?.must_change_password && segment !== 'change-password') return '/change-password';
  return null;
}
