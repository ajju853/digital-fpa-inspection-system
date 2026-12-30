import * as fs from 'fs';
import * as path from 'path';
import { OBSIDIAN, DAYLIGHT } from '../src/theme';

const read = (p: string) =>
  fs.readFileSync(path.join(__dirname, '..', p), 'utf8').replace(/\r\n/g, '\n');

function luminance(hex: string): number {
  const c = hex.replace('#', '');
  const rgb = [0, 2, 4].map((i) => parseInt(c.slice(i, i + 2), 16) / 255);
  const lin = rgb.map((v) => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)));
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}
function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe('UAT6 shared Field (theme input surface)', () => {
  const ui = read('src/components/ui.tsx');

  it('input uses inputBg, 1px C.border, C.text (not nested/onNested)', () => {
    expect(ui).toContain('backgroundColor: C.inputBg, borderWidth: 1, borderColor: C.border');
    expect(ui).toContain('color: C.text, fontFamily: FONT.body');
    expect(ui).not.toContain('backgroundColor: C.nested');
    expect(ui).not.toContain('color: C.onNested,');
  });

  it('focus border is C.text at 1.5px', () => {
    expect(ui).toContain('inputFocused: { borderColor: C.text, borderWidth: 1.5 }');
  });

  it('placeholder is C.muted in Field and PasswordField, eye muted when hidden', () => {
    expect(ui.match(/placeholderTextColor=\{C\.muted\}/g)).toHaveLength(2);
    expect(ui).not.toContain('placeholderTextColor={C.onNestedMuted}');
    expect(ui).toContain("color={show ? C.text : C.muted}");
  });

  it('WEB_NO_OUTLINE retained on both inputs', () => {
    expect(ui.match(/WEB_NO_OUTLINE/g)?.length).toBeGreaterThanOrEqual(3); // import + Field + PasswordField
    expect(ui).toContain('props.multiline ? styles.inputMultiline : null, WEB_NO_OUTLINE');
    expect(ui).toContain('styles.inputPassword, WEB_NO_OUTLINE');
  });

  it.each([
    ['obsidian', OBSIDIAN],
    ['daylight', DAYLIGHT],
  ] as const)('%s: text and muted placeholder >=4.5:1 on inputBg', (_name, palette) => {
    expect(contrast(palette.text, palette.inputBg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(palette.muted, palette.inputBg)).toBeGreaterThanOrEqual(4.5);
  });
});
