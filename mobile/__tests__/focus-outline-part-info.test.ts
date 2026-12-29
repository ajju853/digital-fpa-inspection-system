/** Double black focus outline (Expo Web UA :focus box) + Part Info
 * footer inputs: WEB_NO_OUTLINE on inner TextInputs, concise
 * placeholders, focus border state, a11y labels intact. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');

describe('WEB_NO_OUTLINE helper', () => {
  it('is web-only and kills the UA outline', () => {
    const layout = read('src/lib/layout.ts');
    expect(layout).toContain('export const WEB_NO_OUTLINE');
    expect(layout).toContain("Platform?.OS === 'web'");
    expect(layout).toContain("outlineStyle: 'none'");
    expect(layout).toContain('outlineWidth: 0');
  });

  it.each([
    'app/settings.tsx',
    'app/change-password.tsx',
    'app/forgot-password.tsx',
    'app/part-info.tsx',
    'src/components/ui.tsx',
    'app/checklist.tsx',
    'app/machines.tsx',
    'app/production-change.tsx',
    'app/shift-handover.tsx',
    'app/(tabs)/history.tsx',
    'app/(tabs)/pending.tsx',
    'app/barcode/[step].tsx',
  ])('%s applies WEB_NO_OUTLINE to its TextInput(s)', (file) => {
    const src = read(file);
    expect(src).toContain('WEB_NO_OUTLINE');
    const inputs = (src.match(/<TextInput/g) || []).length;
    const applied = (src.match(/WEB_NO_OUTLINE\]/g) || []).length;
    expect(applied).toBeGreaterThanOrEqual(inputs);
  });
});

describe('part-info footer inputs', () => {
  const src = read('app/part-info.tsx');
  const flow = read('src/i18n/fragments/flow.ts');

  it('material lot placeholder is concise, never the clipped long form', () => {
    expect(flow).toContain('"partInfo.materialLotPlaceholder": "MAT-YYYY-XXXX (optional)"');
    expect(flow).not.toContain('IQC accepted');
    expect(flow).toContain('"partInfo.batchLotPlaceholder": "e.g. LOT-2026-001"');
  });

  it('compact uppercase labels + a11y labels intact', () => {
    expect(src).toContain("t('partInfo.batchLotLabel')");
    expect(src).toContain("t('partInfo.materialLotLabel')");
    expect(src).toContain("accessibilityLabel={t('partInfo.batchLotA11y')}");
    expect(src).toContain("accessibilityLabel={t('partInfo.materialLotA11y')}");
    expect(flow).toContain('"partInfo.batchLotA11y": "Batch / lot number"');
    expect(flow).toContain('"partInfo.materialLotA11y": "Material lot code (optional)"');
  });

  it('focused border state with lotError priority', () => {
    expect(src).toContain("focusedField === 'batch'");
    expect(src).toContain("focusedField === 'material'");
    expect(src).toContain('borderColor: lotError ? C.ng');
  });
});
