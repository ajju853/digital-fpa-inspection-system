import { describe, expect, it } from 'vitest';
import { filterReviewRows } from './listFilters';
import { nextReviewOutcome, shouldAutoNextReview } from './webUi';
import type { Inspection } from './types';
import cssSrc from './styles.css?raw';
import queueSrc from './pages/ReviewQueue.tsx?raw';
import detailSrc from './pages/InspectionDetail.tsx?raw';

const insp = (over: Partial<Inspection>): Inspection => ({
  id: 'i1', inspection_number: 'FPA-1', status: 'REJECTED', version: 1, revision_number: 1,
  machine_id: 'm1', area_id: 'a1', part_revision_id: 'pr1', template_version_id: 't1',
  inspector_id: 'u1', surface_grade_id: null, grade_note: null, batch_lot: 'LOT-7',
  status_reasons: [], submitted_at: null, created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
  machine: { id: 'm1', code: 'MLD-01', name: 'Moulding 1' },
  part: { id: 'p1', part_number: 'PN-9', name: 'Cover', revision_code: 'A', part_revision_id: 'pr1' },
  inspector: { id: 'u1', full_name: 'Insp One', username: 'insp1' },
  checkpoints: [], barcodes: [], photos: [], reviews: [], ...over,
});
const base = { status: 'ALL' as const, areaId: '', machineId: '', search: '' };

describe('review queue search (tokenised, cross-field)', () => {
  const rows = [
    insp({}),
    insp({
      id: 'i2', inspection_number: 'FPA-2', status: 'UNDER_REVIEW', area_id: 'a2', machine_id: 'm2',
      machine: { id: 'm2', code: 'ASM-01', name: 'Assembly 1' },
      part: { id: 'p2', part_number: 'PN-2', name: 'Bracket', revision_code: 'B', part_revision_id: 'pr2' },
      inspector: { id: 'u2', full_name: 'Two Person', username: 'two2' },
    }),
  ];
  it('matches multi-token phrases spanning fields', () => {
    expect(filterReviewRows(rows, { ...base, search: 'MLD-01 cover' }).map((r) => r.id)).toEqual(['i1']);
    expect(filterReviewRows(rows, { ...base, search: 'asm bracket' }).map((r) => r.id)).toEqual(['i2']);
    expect(filterReviewRows(rows, { ...base, search: 'MLD-01 bracket' })).toHaveLength(0);
  });
  it('searches inspector username and status words', () => {
    expect(filterReviewRows(rows, { ...base, search: 'insp1' }).map((r) => r.id)).toEqual(['i1']);
    expect(filterReviewRows(rows, { ...base, search: 'under review' }).map((r) => r.id)).toEqual(['i2']);
    expect(filterReviewRows(rows, { ...base, search: 'rejected' }).map((r) => r.id)).toEqual(['i1']);
  });
  it('changing any filter returns to the first page', () => {
    // Wrappers reset the cursor stack; every control uses them.
    expect(queueSrc).toContain('const setFilter = (v:');
    expect(queueSrc).toContain('setCursors([null])');
    expect(queueSrc).not.toContain('const [filter, setFilter] = useState');
  });
  it('chip counts are exact shared totals, never page-local 100+', () => {
    expect(queueSrc).toContain('useReviewCounts(true)');
    expect(queueSrc).toContain("Rejected · {counts ? counts.rejected : '…'}");
    expect(queueSrc).not.toContain("has_more ? '+'");
  });
  it('waiting pill is never red/x (no invented SLA tint)', () => {
    expect(queueSrc).not.toContain("ageH > 24 ? 'pill-ng'");
    expect(queueSrc).toContain("ageH > 8 ? 'pill-warn' : 'pill-muted'");
  });
});

describe('auto-next after a review decision', () => {
  it('every decision action moves on; COMMENT stays', () => {
    for (const a of ['APPROVE', 'REJECT_CONFIRM', 'REQUEST_REVISION', 'ESCALATE', 'CLOSE']) {
      expect(shouldAutoNextReview(a)).toBe(true);
    }
    expect(shouldAutoNextReview('COMMENT')).toBe(false);
  });
  it('never reports queue-clear while the decided record stays queued', () => {
    // REJECT_CONFIRM / REQUEST_REVISION / ESCALATE keep the record in
    // the queue; as the only row it must not read as "queue clear".
    expect(nextReviewOutcome([{ id: 'a', inspector_id: 'other' }], 'a', 'me'))
      .toEqual({ nextId: null, currentStillQueued: true });
    expect(nextReviewOutcome([], 'a', 'me'))
      .toEqual({ nextId: null, currentStillQueued: false });
    expect(nextReviewOutcome(
      [{ id: 'a', inspector_id: 'other' }, { id: 'b', inspector_id: 'me' }, { id: 'c', inspector_id: 'other' }],
      'a', 'me')).toEqual({ nextId: 'c', currentStillQueued: true });
  });
  it('detail scans queue pages and keeps the honest toast', () => {
    expect(detailSrc).toContain('shouldAutoNextReview(action)');
    expect(detailSrc).toContain('nextReviewOutcome(queue.data, id, user?.id)');
    expect(detailSrc).toContain('this record stays in the queue');
    expect(detailSrc).toContain('cursor=${encodeURIComponent(cursor)}');
  });
  it('next record starts on checkpoints, scrolled to top', () => {
    expect(detailSrc).toContain("setTab('checkpoints'); setComment(''); setPendingAction(null);");
    expect(detailSrc).toContain('window.scrollTo({ top: 0 })');
  });
  it('back link returns reviewers to the queue', () => {
    expect(queueSrc).toContain("state: { from: '/reviews' }");
    expect(detailSrc).toContain("fromReviews ? '/reviews' : '/inspections'");
    expect(detailSrc).toContain("fromReviews ? 'Review Queue' : 'Inspections'");
  });
});

describe('sticky panel + menu clipping', () => {
  it('sticky disables where .grid-main collapses (1400px), no nested scroll trap', () => {
    expect(cssSrc).toContain('@media(max-width:1400px){.grid-main{grid-template-columns:1fr}}');
    expect(cssSrc).toContain(
      '@media(max-width:1400px){.sticky-panel{position:static;max-height:none;overflow:visible}}');
  });
  it('overflow menus are capped to the viewport and scroll internally', () => {
    expect(cssSrc).toContain('max-width:min(320px,calc(100vw - 16px))');
    expect(cssSrc).toContain('max-height:calc(100vh - 16px);overflow-y:auto');
  });
  it('filter selects cannot overflow a narrow toolbar', () => {
    expect(cssSrc).toContain('.filter-select{width:auto;min-width:min(180px,100%);max-width:min(260px,100%)');
  });
});
