import { describe, expect, it } from 'vitest';
import { isTruncated } from './ui';
import usersSrc from './pages/Users.tsx?raw';
import suppliersSrc from './pages/Suppliers.tsx?raw';
import iqcSrc from './pages/IncomingInspection.tsx?raw';
import reportsSrc from './pages/SupplierReports.tsx?raw';
import auditSrc from './pages/Audit.tsx?raw';
import containmentSrc from './pages/Containment.tsx?raw';
import ncrSrc from './pages/NcrCapa.tsx?raw';
import gaugesSrc from './pages/Gauges.tsx?raw';
import qiSrc from './pages/QualityIntelligence.tsx?raw';

describe('isTruncated (200-row cap visibility)', () => {
  it('flags only when total exceeds the loaded page', () => {
    expect(isTruncated(200, 201)).toBe(true);
    expect(isTruncated(200, 200)).toBe(false);
    expect(isTruncated(41, 41)).toBe(false);
    expect(isTruncated(undefined, undefined)).toBe(false);
    expect(isTruncated(0, 5)).toBe(true);
  });
});

describe('server search is debounced, not per-keystroke', () => {
  const pages: [string, string][] = [
    ['Users', usersSrc], ['Suppliers', suppliersSrc],
    ['IncomingInspection', iqcSrc], ['Audit', auditSrc],
    ['Containment', containmentSrc], ['NcrCapa', ncrSrc],
    ['Gauges', gaugesSrc],
  ];
  it.each(pages)('%s queries on the debounced term', (_name, src) => {
    expect(src).toContain('useDebouncedValue(search');
    expect(src).toContain('debouncedSearch');
  });
  it('list pages keep previous data (no skeleton flash)', () => {
    for (const src of [usersSrc, suppliersSrc, iqcSrc, auditSrc]) {
      expect(src).toContain('placeholderData: keepPreviousData');
    }
  });
});

describe('capped SQM lists warn instead of truncating silently', () => {
  it('suppliers + GRNs, IQC tabs and SCARs show TruncationBanner', () => {
    expect(suppliersSrc).toContain('label="suppliers"');
    expect(suppliersSrc).toContain('label="GRNs"');
    expect(iqcSrc).toContain('label="pending lots"');
    expect(iqcSrc).toContain('label="active IQC inspections"');
    expect(iqcSrc).toContain('label="lots"');
    expect(reportsSrc).toContain('label="SCARs"');
  });
});

describe('code-splitting', () => {
  it('FpaTriggersTab is lazy (tab-only chunk)', () => {
    expect(qiSrc).toContain("lazy(() => import('./FpaTriggersTab'))");
    expect(qiSrc).not.toContain("from './FpaTriggersTab'");
  });
});
