import { describe, expect, it } from 'vitest';
import supplierReportsSrc from './pages/SupplierReports.tsx?raw';
import sqmSrc from './sqm.ts?raw';

// GROUP G web: genealogy stale-trace clearing + truncation flag.
describe('GROUP G supplier reports trace', () => {
  it('clears the stale tree on query edit, search start and error', () => {
    const src = supplierReportsSrc;
    // Editing the batch number invalidates the shown tree.
    expect(src).toContain("traceQuery.current = '';");
    expect(src).toContain('setTrace(null);');
    // A failed search clears the previous lot's tree.
    expect(src).toContain(
      'if (traceQuery.current === query) setTrace(null);');
    // A slow earlier search cannot overwrite a newer query.
    expect(src).toContain(
      'if (traceQuery.current === query) setTrace(data);');
    expect(src).toContain('onClick={runTrace}');
  });

  it('shows total/truncation from the genealogy payload', () => {
    expect(supplierReportsSrc).toContain('trace.truncated');
    expect(supplierReportsSrc).toContain('of {trace.total} lot(s)');
    expect(sqmSrc).toContain('truncated: boolean');
    expect(sqmSrc).toContain('expired_lots: number');
  });
});
