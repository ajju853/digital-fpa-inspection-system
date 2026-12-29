import * as fs from 'fs';
import * as path from 'path';
import { imagePropsEqual } from '../src/lib/authImage';

const read = (p: string) =>
  fs.readFileSync(path.join(__dirname, '..', p), 'utf8');

describe('imagePropsEqual — memo comparator for Auth/VaultImage', () => {
  it('bails out when inline style values are unchanged', () => {
    expect(imagePropsEqual(
      { uri: 'a', resizeMode: 'cover', style: { width: 56, height: 56 } },
      { uri: 'a', resizeMode: 'cover', style: { width: 56, height: 56 } },
    )).toBe(true);
  });

  it('re-renders on uri, style value (theme colour) or prop change', () => {
    const base = { uri: 'a', style: { backgroundColor: '#111' } };
    expect(imagePropsEqual(base, { ...base, uri: 'b' })).toBe(false);
    expect(imagePropsEqual(base,
      { uri: 'a', style: { backgroundColor: '#eee' } })).toBe(false);
    expect(imagePropsEqual(base,
      { ...base, accessibilityLabel: 'x' })).toBe(false);
    expect(imagePropsEqual(base,
      { uri: 'a', style: { backgroundColor: '#111', borderWidth: 1 } },
    )).toBe(false);
  });

  it('falls back to identity for non-flat styles and callbacks', () => {
    const style = [{ flex: 1 }];
    expect(imagePropsEqual({ uri: 'a', style }, { uri: 'a', style }))
      .toBe(true);
    expect(imagePropsEqual({ uri: 'a', style: [{ flex: 1 }] },
      { uri: 'a', style: [{ flex: 1 }] })).toBe(false);
    expect(imagePropsEqual({ uri: 'a', onLoad: () => {} },
      { uri: 'a', onLoad: () => {} })).toBe(false);
  });
});

describe('lists/images perf — tuning, memo, compression coverage', () => {
  it('AuthImage and VaultImage are memoised with the comparator', () => {
    expect(read('src/components/AuthImage.tsx'))
      .toContain('React.memo(AuthImageInner, imagePropsEqual)');
    expect(read('src/components/VaultImage.tsx'))
      .toContain('React.memo(VaultImageInner, imagePropsEqual)');
  });

  it('previously untuned FlatLists carry the standard tuning set', () => {
    for (const f of ['app/alerts.tsx', 'app/defect-history.tsx',
      'app/machine-health.tsx', 'app/offline-drafts.tsx']) {
      const s = read(f);
      expect(s).toContain('initialNumToRender={10}');
      expect(s).toContain('maxToRenderPerBatch={10} windowSize={7}');
      expect(s).toContain('updateCellsBatchingPeriod={50} removeClippedSubviews');
    }
    // Header holds the remarks TextInput: tuned, but no clipped
    // subviews (Android input blanking; same call as checklist).
    const handover = read('app/shift-handover.tsx');
    expect(handover).toContain('initialNumToRender={8}');
    // Only mention is the explanatory comment, never the prop.
    expect(handover.split('removeClippedSubviews')).toHaveLength(2);
  });

  it('every evidence-photo flow compresses except golden original', () => {
    for (const f of ['app/camera.tsx', 'app/ncr.tsx',
      'app/changeover.tsx', 'app/iqc.tsx']) {
      expect(read(f)).toContain('compressEvidencePhoto');
    }
    // Golden capture is evidence of the original, unmodified.
    expect(read('app/golden-compare.tsx'))
      .not.toContain('compressEvidencePhoto');
    const helper = read('src/lib/photoCompress.ts');
    expect(helper).toContain('catch { return uri; }');
  });
});
