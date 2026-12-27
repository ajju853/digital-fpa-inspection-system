import { describe, expect, it } from 'vitest';
import { countReviewQueue } from './reviewCount';
import type { CursorPage, Inspection } from './types';
import appSrc from './App.tsx?raw';
import queueSrc from './pages/ReviewQueue.tsx?raw';

const row = (status: string) => ({ status } as Inspection);
const page = (statuses: string[], next: string | null): CursorPage<Inspection> => ({
  data: statuses.map(row), next_cursor: next, has_more: next !== null,
});

describe('review count truth (single consistent source)', () => {
  it('walks every cursor page instead of reporting one page length (100+)', async () => {
    const pages: Record<string, CursorPage<Inspection>> = {
      '': page(Array(100).fill('REJECTED'), 'c2'),
      c2: page([...Array(30).fill('REJECTED'), ...Array(21).fill('UNDER_REVIEW')], null),
    };
    const counts = await countReviewQueue(async (c) => pages[c ?? '']);
    expect(counts).toEqual({ all: 151, rejected: 130, review: 21 });
  });
  it('stops on a repeating cursor instead of looping forever', async () => {
    const counts = await countReviewQueue(async () => page(['REJECTED'], 'same'));
    expect(counts.all).toBe(2);
  });
  it('sidebar badge and queue chips share the one cached query', () => {
    expect(appSrc).toContain('useReviewCounts(!!user && can(user, \'inspections:review\'))');
    expect(queueSrc).toContain('useReviewCounts(true)');
    expect(appSrc).not.toContain("'/reviews/queue?limit=100'");
    expect(queueSrc).not.toContain("has_more ? '+'");
  });
});
