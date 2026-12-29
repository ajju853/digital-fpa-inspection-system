import { describe, expect, it } from 'vitest';
import detailSrc from './pages/InspectionDetail.tsx?raw';

// Static-source regression assertions for the inspection-detail page
// (no DOM in this suite, same pattern as ui-audit.test.ts).
describe('inspection detail: why-status box', () => {
  it('dedupes/trims backend reasons and wraps long reason text', () => {
    expect(detailSrc).toContain('new Set((r.status_reasons ?? [])');
    expect(detailSrc).toContain('.filter(Boolean)');
    expect(detailSrc).toContain('statusExplanation(r.status');
    expect(detailSrc).toContain("overflowWrap: 'anywhere'");
  });
});

describe('inspection detail: evidence photos', () => {
  it('handles blob load failure, broken images and unmount races', () => {
    expect(detailSrc).toContain('let cancelled = false');
    expect(detailSrc).toContain('URL.revokeObjectURL(objectUrl)');
    expect(detailSrc).toContain('onError={() => setFailed(true)}');
    expect(detailSrc).toContain('Photo unavailable');
  });

  it('opens full-size evidence and never shows a rounded 0 KB', () => {
    expect(detailSrc).toContain('target="_blank"');
    expect(detailSrc).toContain('Open full-size');
    expect(detailSrc).toContain('photo.size_bytes < 1024');
  });
});

describe('inspection detail: checkpoints and barcodes', () => {
  it('orders checkpoints by sort_order and falls back for blank values', () => {
    expect(detailSrc).toContain('a.sort_order ?? Number.MAX_SAFE_INTEGER');
    expect(detailSrc).toContain("c.result_value?.trim() || (c.numeric_value != null");
    expect(detailSrc).toContain('NG remark missing');
  });

  it('wraps barcode payloads, keeps the validation pill unshrunk, shows scan time', () => {
    expect(detailSrc).toContain('className="mono small" style={{ overflowWrap: \'anywhere\' }}>{b.value}');
    expect(detailSrc).toContain('b.scanned_at');
    expect(detailSrc).toContain("flex: '0 0 auto'");
  });

  it('never renders an impossible barcode count like 4 / 3', () => {
    expect(detailSrc).toContain("r.barcodes.length <= 3 ? ' / 3' : ''");
  });
});

describe('inspection detail: hooks order', () => {
  it('declares hold mutation before loading/error early returns', () => {
    const holdIdx = detailSrc.indexOf('const hold = useMutation');
    const loadingIdx = detailSrc.indexOf('if (q.isLoading)');
    expect(holdIdx).toBeGreaterThan(-1);
    expect(loadingIdx).toBeGreaterThan(holdIdx);
  });
});
