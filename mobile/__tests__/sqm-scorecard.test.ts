jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { iqcQueue: 'fpa_iqc_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => undefined),
  tokens: { getAccess: jest.fn(async () => null) },
}));
import * as fs from 'fs';
import * as path from 'path';
import {
  decidedLotsKey, fmtMetric, moreLotsToRateKey, openScarsKey,
  ratingProgress, tierLabel,
} from '../src/lib/sqm';
import {
  canCloseScar, canConfigScorecard, canManageScar,
  canViewSqmReports,
} from '../src/lib/roles';

const mk = (roles: string[], permissions: string[]) =>
  ({ roles, permissions } as any);

describe('SQM Phase 3 mobile mirror', () => {
  it('reports QE/QM/Admin; config + SCAR close QM only', () => {
    const qe = mk(['QUALITY_ENGINEER'],
      ['sqm:read', 'sqm:reports', 'sqm:scar_manage']);
    const qm = mk(['QUALITY_MANAGER'],
      ['sqm:read', 'sqm:reports', 'sqm:scorecard_config',
       'sqm:scar_manage', 'sqm:scar_close']);
    const admin = mk(['ADMINISTRATOR'], ['sqm:read', 'sqm:reports']);
    const inspector = mk(['INSPECTOR'], ['sqm:read', 'iqc:inspect']);
    const store = mk(['STORE_RECEIVER'],
      ['sqm:read', 'iqc:receive', 'iqc:release']);
    expect(canViewSqmReports(qe)).toBe(true);
    expect(canViewSqmReports(admin)).toBe(true);
    expect(canViewSqmReports(inspector)).toBe(false);
    expect(canViewSqmReports(store)).toBe(false);
    expect(canConfigScorecard(qm)).toBe(true);
    expect(canConfigScorecard(qe)).toBe(false);
    expect(canManageScar(qe)).toBe(true);
    expect(canManageScar(admin)).toBe(false);
    expect(canCloseScar(qm)).toBe(true);
    expect(canCloseScar(qe)).toBe(false);
    expect(canCloseScar(inspector)).toBe(false);
  });
  it('null metrics are No Data, tiers honest', () => {
    expect(fmtMetric(null)).toBe('No Data');
    expect(fmtMetric(92)).toBe('92%');
    expect(fmtMetric(20000, '')).toBe('20000');
    expect(tierLabel('UNRATED')).toBe('Unrated');
    expect(tierLabel('CRITICAL')).toBe('Critical');
    expect(tierLabel('A')).toBe('Tier A');
  });
});

describe('supplier scorecard polish', () => {
  const s = fs.readFileSync(
    path.join(__dirname, '..', 'app/supplier-scorecard.tsx'), 'utf8');
  // English wording lives in the sqm i18n fragment; screen uses t('key').
  const sqmEn = fs.readFileSync(
    path.join(__dirname, '..', 'src/i18n/fragments/sqm.ts'), 'utf8');
  it('shared industrial header: 38 back, title/subtitle, VIEW pill', () => {
    expect(s).toContain('width: 38, height: 38, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain("t('scorecard.title')");
    expect(sqmEn).toContain('"scorecard.title": "Supplier scorecard"');
    expect(s).toContain("t('scorecard.subtitleDecided')");
    expect(sqmEn).toContain('"scorecard.subtitleDecided": "Decided IQC lots · read-only"');
    expect(s).toContain("t('scorecard.viewPill')");
    expect(sqmEn).toContain('"scorecard.viewPill": "VIEW"');
    expect(s).not.toContain('ScreenHeader');
  });
  it('obsidian 4-col hero counted from cards, CRITICAL red', () => {
    expect(s).toContain("{ label: t('scorecard.vendors'), value: rows.length");
    expect(sqmEn).toContain('"scorecard.vendors": "VENDORS"');
    expect(s).toContain("label: t('scorecard.tierAB')");
    expect(sqmEn).toContain('"scorecard.tierAB": "TIER A/B"');
    expect(s).toContain("c.tier === 'A' || c.tier === 'B'");
    expect(s).toContain("label: t('scorecard.critical')");
    expect(sqmEn).toContain('"scorecard.critical": "CRITICAL"');
    expect(s).toContain("color: '#FF7A70'");
    expect(s).toContain("label: t('scorecard.unrated')");
    expect(sqmEn).toContain('"scorecard.unrated": "UNRATED"');
    expect(s).toContain("isDaylight ? '#121412' : '#171A17'");
  });
  it('DEMO thresholds badge + exact No Data strip, no fake scores', () => {
    expect(s).toContain("t('scorecard.demoThresholds')");
    expect(sqmEn).toContain('"scorecard.demoThresholds": "DEMO thresholds"');
    expect(s).toContain('rows.some((c) => c.config_is_demo)');
    expect(s).toContain("t('scorecard.noDataStrip')");
    expect(sqmEn).toContain(
      '"scorecard.noDataStrip": "Decided IQC lots only · No Data = below minimum lots"');
    expect(s).toContain("t('scorecard.ratingProgress'");
    expect(sqmEn).toContain('"scorecard.ratingProgress": "Rating progress · Score: {score}"');
    expect(s).toContain('ratingProgress(c.decided_lots, c.min_lots)');
    expect(s).not.toContain("t('scorecard.scoreLine'");
    expect(s).not.toContain('composite_score');
  });
  it('framed empties: 0 Open SCARs, no duplicate read-only pill', () => {
    expect(s).toContain("title={t('scorecard.noScars')}");
    expect(sqmEn).toContain('"scorecard.noScars": "0 Open SCARs"');
    // Header VIEW pill says read-only once; empties must not repeat it.
    expect(s).not.toContain("t('scorecard.readOnlyPill')");
    expect(s).toContain("t('scorecard.webManageStrip')");
    expect(s).toContain("t('scorecard.noSuppliers')");
    expect(sqmEn).toContain('"scorecard.noSuppliers": "No suppliers yet"');
  });
  it('tier pills A green B lime C amber CRITICAL red UNRATED grey', () => {
    expect(s).toContain('bg: C.okBg, border: C.ok, fg: C.okDark');
    expect(s).toContain(
      'bg: C.primaryTint, border: C.primary, fg: C.primaryDeep');
    expect(s).toContain('bg: C.amberBg, border: C.amber, fg: C.amberDark');
    expect(s).toContain('bg: C.ngBg, border: C.ng, fg: C.ngDark');
    expect(s).toContain('bg: C.slateBg, border: C.border, fg: C.muted');
  });
  it('metric row Accept/Reject/PPM/SCAR on-time via fmtMetric', () => {
    expect(s).toContain("{ label: t('scorecard.metricAccept'), value: fmtMetric(c.acceptance_rate), tone: undefined as string | undefined }");
    expect(sqmEn).toContain('"scorecard.metricAccept": "Accept"');
    expect(s).toContain("{ label: t('scorecard.metricReject'), value: fmtMetric(c.rejection_rate), tone: undefined as string | undefined }");
    expect(sqmEn).toContain('"scorecard.metricReject": "Reject"');
    expect(s).toContain("{ label: t('scorecard.metricPpm'), value: fmtPpm(c.defect_ppm), tone: ppmTone(c.defect_ppm, c.tier) }");
    expect(s).not.toContain("fmtMetric(c.defect_ppm, '')");
    expect(s).toContain("new Intl.NumberFormat('en-IN'");
    expect(sqmEn).toContain('"scorecard.metricPpm": "PPM"');
    expect(s).toContain("label: t('scorecard.metricScarOnTime')");
    expect(sqmEn).toContain('"scorecard.metricScarOnTime": "SCAR on-time"');
    expect(s).toContain('value: fmtMetric(c.on_time_scar_pct)');
  });
});

describe('scorecard plural + min_lots progress helpers', () => {
  it('decided lots singular/plural 0/1/2+', () => {
    expect(decidedLotsKey(0)).toBe('scorecard.decidedLotMany');
    expect(decidedLotsKey(1)).toBe('scorecard.decidedLotOne');
    expect(decidedLotsKey(2)).toBe('scorecard.decidedLotMany');
  });
  it('open SCARs zero/one/many', () => {
    expect(openScarsKey(0)).toBe('scorecard.openScarsZero');
    expect(openScarsKey(1)).toBe('scorecard.openScarsOne');
    expect(openScarsKey(2)).toBe('scorecard.openScarsMany');
  });
  it('more lots to rate singular/plural', () => {
    expect(moreLotsToRateKey(1)).toBe('scorecard.moreLotToRateOne');
    expect(moreLotsToRateKey(4)).toBe('scorecard.moreLotToRateMany');
  });
  it('rating progress honest: ratio capped, remaining, missing min', () => {
    expect(ratingProgress(1, 5)).toEqual({ ratio: 0.2, remaining: 4 });
    expect(ratingProgress(4, 5)).toEqual({ ratio: 0.8, remaining: 1 });
    expect(ratingProgress(9, 5)).toEqual({ ratio: 1, remaining: 0 });
    expect(ratingProgress(1, undefined)).toBeNull();
    expect(ratingProgress(1, 0)).toBeNull();
  });
  it('2x2 grid, header split, count pills, hairline footer', () => {
    const src = fs.readFileSync(
      path.join(__dirname, '..', 'app/supplier-scorecard.tsx'), 'utf8');
    expect(src).toContain("flexDirection: 'row', flexWrap: 'wrap'");
    expect(src).toContain("flexBasis: '47%', flexGrow: 1");
    expect(src).toContain('{c.supplier_code}');
    expect(src).toContain("t('scorecard.demoTag')");
    expect(src).not.toContain('{c.supplier_code} · {c.supplier_name}');
    expect(src).toContain('count={rows.length}');
    expect(src).toContain("count={scars ? scars.length : '—'}");
    expect(src).toContain('borderTopWidth: 1, borderTopColor: C.border');
    expect(src).toContain("t('scorecard.minDecidedLots'");
    expect(src).not.toContain(".replace('SCAR(s)'");
  });
});
