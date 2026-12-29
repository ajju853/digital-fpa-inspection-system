import { describe, expect, it } from 'vitest';
import { isStoreReceiverOnly, navGroupsFor } from './permissions';
import type { User } from './types';

function user(roles: string[], permissions: string[]): User {
  return {
    id: 'u1', username: 'u', full_name: 'U', email: null,
    roles, permissions, must_change_password: false,
  } as User;
}

const store = user(['STORE_RECEIVER'],
  ['sqm:read', 'iqc:receive', 'iqc:release', 'parts:read']);
const qe = user(['QUALITY_ENGINEER'],
  ['sqm:read', 'parts:read', 'dashboard:read']);

import appSrc from './App.tsx?raw';
import cssSrc from './styles.css?raw';
import suppliersSrc from './pages/Suppliers.tsx?raw';
import supplierReportsSrc from './pages/SupplierReports.tsx?raw';
import iqcSrc from './pages/IncomingInspection.tsx?raw';
import reportsSrc from './pages/Reports.tsx?raw';

const PAGES: Record<string, string> = {
  './App.tsx': appSrc,
  './styles.css': cssSrc,
  './pages/Suppliers.tsx': suppliersSrc,
  './pages/SupplierReports.tsx': supplierReportsSrc,
  './pages/IncomingInspection.tsx': iqcSrc,
  './pages/Reports.tsx': reportsSrc,
};
const src = (p: string) => PAGES[p];

describe('GROUP H web nav/title/tokens', () => {
  it('store receiver nav hides Parts and Shop Floor TV', () => {
    expect(isStoreReceiverOnly(store)).toBe(true);
    expect(isStoreReceiverOnly(qe)).toBe(false);
    expect(isStoreReceiverOnly(user(['STORE_RECEIVER', 'QUALITY_ENGINEER'],
      ['parts:read']))).toBe(false);
    const labels = (u: User) => navGroupsFor(u)
      .flatMap((g) => g.items.map((i) => i.label));
    expect(labels(store)).not.toContain('Parts');
    expect(labels(store)).not.toContain('Shop Floor TV');
    expect(labels(store)).toContain('Suppliers / GRN');
    expect(labels(qe)).toContain('Parts');
    expect(labels(qe)).toContain('Shop Floor TV');
  });

  it('suppliers/reports title is longest-match and nav uses end', () => {
    const app = src('./App.tsx');
    // /suppliers/reports must not resolve to the Suppliers / GRN title.
    expect(app).toContain('.sort((a, b) => b[0].length - a[0].length)');
    expect(app).toContain(
      "end={n.to === '/suppliers' || n.to === '/suppliers/reports'}");
    expect(app).toContain('!isStoreReceiverOnly(u)}><Parts />');
  });

  it('per-row buttons are secondary, page CTAs stay primary', () => {
    const iqc = src('./pages/IncomingInspection.tsx');
    expect(iqc).not.toMatch(/btn-primary"[^>]*>\s*Start IQC/);
    expect(iqc).toContain('Submit IQC verdict');
    const reports = src('./pages/SupplierReports.tsx');
    expect(reports).not.toMatch(/btn-primary"[^>]*>\s*Close \(QM\)/);
    const centre = src('./pages/Reports.tsx');
    expect(centre).not.toContain('rgba(220,255,0');
    expect(centre).toContain('className="btn report-generate"');
  });

  it('surface-muted + danger tokens defined, no hardcoded SQM colors', () => {
    const css = src('./styles.css');
    expect(css.match(/--surface-muted:var\(--card-2\);/g)).toHaveLength(2);
    expect(css).toContain('--danger-fill:#D92D20');
    expect(css).toContain('--danger-fill:#B4232A');
    for (const page of ['./pages/Suppliers.tsx',
      './pages/SupplierReports.tsx', './pages/IncomingInspection.tsx',
      './pages/Reports.tsx']) {
      expect(src(page), page).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
    expect(src('./pages/SupplierReports.tsx'))
      .toContain("background: 'var(--surface-muted)'");
  });
});
