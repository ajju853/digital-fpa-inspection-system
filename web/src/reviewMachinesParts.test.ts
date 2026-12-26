import { describe, expect, it } from 'vitest';
import machinesSrc from './pages/Machines.tsx?raw';
import partsSrc from './pages/Parts.tsx?raw';
import reviewSrc from './pages/ReviewQueue.tsx?raw';

// Web group B audit (review queue / machines / parts): source-level
// guards in the same style as listFilters.test.ts / ui-audit.test.ts.
describe('machines QR payload hidden by default', () => {
  it('modal masks the payload until Reveal, and re-hides on open/close', () => {
    expect(machinesSrc).toContain('qrRevealed');
    expect(machinesSrc).toContain('FPA1:••••');
    expect(machinesSrc).toContain('Reveal payload');
    expect(machinesSrc).toContain('setQrRevealed(false)');
    // table itself never renders the raw payload
    expect(machinesSrc).not.toContain('<td className="mono">{m.qr_payload}');
  });
  it('overflow menu is clamped inside the viewport and truncates long codes', () => {
    expect(machinesSrc).toContain('window.innerWidth - 206');
    expect(machinesSrc).toContain("maxWidth: 'min(320px, calc(100vw - 16px))'");
    expect(machinesSrc).toContain("textOverflow: 'ellipsis'");
    expect(machinesSrc).toContain('menuTop(r.top, r.bottom, 96');
  });
  it('empty state distinguishes no machines from no filter matches', () => {
    expect(machinesSrc).toContain('No machines yet');
    expect(machinesSrc).toContain('No machines match');
    expect(machinesSrc).toContain('Clear filters');
  });
});

describe('parts empty states / actions column', () => {
  it('search with no hits is not reported as "No parts yet"', () => {
    expect(partsSrc).toContain('No parts match');
    expect(partsSrc).toContain('Clear search');
    expect(partsSrc).toContain('of ${q.data?.total ?? 0} parts');
  });
  it('Actions column only renders for managers (never an empty column)', () => {
    expect(partsSrc).toContain("{manage && <th style={{ textAlign: 'right' }}>Actions</th>}");
    expect(partsSrc).toContain('{manage && <td>');
  });
});

describe('review queue filters / empty state / pager', () => {
  it('selected machine stays visible when it leaves the loaded page options', () => {
    expect(reviewSrc).toContain('Selected machine (not on this page)');
  });
  it('filtered empty state offers Clear filters; pager hides when single page', () => {
    expect(reviewSrc).toContain("title={filtering ? 'No matches on this page'");
    expect(reviewSrc).toContain('(cursors.length > 1 || q.data?.has_more)');
  });
  it('status/area/machine/search filters all feed filterReviewRows', () => {
    expect(reviewSrc).toContain('filterReviewRows(q.data?.data ?? [], { status: filter, areaId, machineId, search })');
  });
});
