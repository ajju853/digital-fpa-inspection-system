import { useQuery } from '@tanstack/react-query';
import { api } from './api';
import type { CursorPage, Inspection } from './types';

/**
 * Single consistent source for the Quality Review count.
 *
 * Root cause of the "51 vs 100+" mismatch: the sidebar badge and the
 * queue chips each derived a "total" from the length of one
 * `limit=100` page of `/reviews/queue` (different query keys/caches:
 * `['review-queue-count']` vs `['review-queue', cursor]`), so the
 * number was really "rows on this page", capped at `100+`, and the
 * two caches could disagree while one was stale.
 *
 * Fix: one shared query (`['review-queue-count']`) that walks the
 * queue's keyset cursor to the end and counts every open record by
 * status. The sidebar badge and the queue chips read this exact
 * cached result, so they can never disagree, and the count is the
 * true total — never a page length. Same endpoint and same
 * `inspections:review` RBAC as the queue itself (Administrator has
 * no `inspections:review`, so the nav item and this query stay off).
 */
export interface ReviewCounts { all: number; rejected: number; review: number; }

export const REVIEW_COUNT_QUERY_KEY = ['review-queue-count'] as const;

type FetchPage = (cursor: string | null) => Promise<CursorPage<Inspection>>;

export async function countReviewQueue(fetchPage: FetchPage): Promise<ReviewCounts> {
  const counts: ReviewCounts = { all: 0, rejected: 0, review: 0 };
  let cursor: string | null = null;
  const seenCursors = new Set<string>();
  for (;;) {
    const page = await fetchPage(cursor);
    for (const row of page.data) {
      counts.all += 1;
      if (row.status === 'REJECTED') counts.rejected += 1;
      else if (row.status === 'UNDER_REVIEW') counts.review += 1;
    }
    if (!page.has_more || !page.next_cursor) return counts;
    // Guard against a repeating cursor looping forever; a repeated
    // cursor means the walk cannot advance, so stop with what we have
    // rather than hang the badge.
    if (seenCursors.has(page.next_cursor)) return counts;
    seenCursors.add(page.next_cursor);
    cursor = page.next_cursor;
  }
}

export function fetchReviewCounts(): Promise<ReviewCounts> {
  return countReviewQueue((cursor) => api<CursorPage<Inspection>>(
    `/reviews/queue?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`));
}

/** Shared badge + chip counts. `enabled` must mirror the
 *  `inspections:review` permission so Admin/Inspector never call it. */
export function useReviewCounts(enabled: boolean) {
  return useQuery({
    queryKey: REVIEW_COUNT_QUERY_KEY,
    queryFn: fetchReviewCounts,
    enabled,
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}
