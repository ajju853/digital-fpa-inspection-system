/** Professional Icon System v1.0 guards (mobile): one 24x24 monoline
 * family at stroke 1.75, distinct manufacturing glyphs, areaIcon(),
 * no neon factory circles, no overloaded/legacy keys, no raw
 * check/warning Unicode glyphs in the UI. */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
function walk(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]);
}
const uiFiles = [...walk(path.join(MOBILE, 'app')), ...walk(path.join(MOBILE, 'src'))]
  .filter((f) => (f.endsWith('.tsx') || f.endsWith('.ts')) && !f.endsWith('components/icons.tsx'));
const uiSource = uiFiles.map((f) => fs.readFileSync(f, 'utf8')).join('\n');
const icons = read('src/components/icons.tsx');

const REQUIRED = [
  'moulding', 'assembly', 'firewall', 'machine', 'area', 'tv', 'gauge',
  'goldenSample', 'template', 'inspections', 'barcode', 'intelligence',
  'handover', 'change4m', 'report', 'audit', 'alertTriangle', 'arrowUpRight',
  'dashboard', 'home', 'history', 'review', 'alerts', 'profile', 'settings',
  'part', 'grade', 'qr', 'analytics', 'users', 'upload', 'download',
];

describe('unified icon registry', () => {
  it('is one 24x24 monoline family at stroke 1.75, round caps/joins', () => {
    expect(icons).toContain('ICON_STROKE_WIDTH = 1.75');
    expect(icons).toContain('viewBox="0 0 24 24"');
    expect(icons).toContain("strokeLinecap: 'round'");
    expect(icons).toContain("strokeLinejoin: 'round'");
    // DEF-013 decorative a11y props stay wired.
    expect(icons).toContain('decorativeIconA11yProps(Platform.OS)');
  });

  it('registers every spec key incl. custom moulding press', () => {
    for (const key of REQUIRED) {
      expect(icons).toMatch(new RegExp(`^  ${key}:`, 'm'));
    }
    expect(icons).toContain('CUSTOM press: platens, dual tie-bars, center mold cavity');
  });

  it('dead/legacy keys are gone (factory, alert, gear, bell, layers, box, list, shield, chevronLeft, star)', () => {
    // `server` is now a canonical glyph (login SERVER pill), not a legacy alias.
    const registry = icons.split('LEGACY_ALIASES')[0];
    for (const dead of ['factory', 'alert', 'gear', 'bell', 'layers', 'box', 'list', 'shield', 'chevronLeft', 'star']) {
      expect(registry).not.toMatch(new RegExp(`^  ${dead}:`, 'm'));
      expect(uiSource).not.toMatch(new RegExp(`["']${dead}["']`));
    }
  });

  it('no per-call stroke drift: only the Scan FAB keeps the spec 2.0', () => {
    const strokes = uiSource.match(/<Icon[^>]*strokeWidth=\{[^}]+\}/g) ?? [];
    expect(strokes).toEqual(['<Icon name="qr" size={26} color={C.onPrimary} strokeWidth={2}']);
  });
});

describe('areaIcon helper', () => {
  it('matches backend code first, then name, with neutral fallback', () => {
    expect(icons).toContain('export function areaIcon(');
    expect(icons).toContain('if (/mld|mould|mold/.test(key)) return \'moulding\';');
    expect(icons).toContain('if (/asm|assembl|online/.test(key)) return \'assembly\';');
    expect(icons).toContain('if (/fwl|firewall/.test(key)) return \'firewall\';');
    expect(icons).toContain("return 'area';");
  });

  it('home + areas render per-area glyphs in calm tonal tiles, no neon circles', () => {
    const home = read('app/(tabs)/index.tsx');
    const areas = read('app/areas.tsx');
    expect(home).toContain('<IconTile name={areaIcon(a)} size={40} iconSize={20} radius={12}');
    expect(areas).toContain('<Icon name={areaIcon(item)} size={22} color={C.neutralIcon} />');
    expect(areas).toContain('borderRadius: 12');
    expect(areas).not.toContain('index === 0 ? C.onPrimary');
    const ui = read('src/components/ui.tsx');
    expect(ui).toContain('borderRadius: radius ?? 12');
    expect(ui).not.toContain('radius ?? size / 2');
  });
});

describe('overloaded meanings fixed', () => {
  it('intelligence hub: machine / handover / change4m are distinct', () => {
    const s = read('app/intelligence.tsx');
    expect(s).toContain("icon: 'machine', title: t('intel.navMachineHealth')");
    expect(s).toContain("icon: 'handover', title: t('intel.navShiftHandover')");
    expect(s).toContain("icon: 'change4m', title: t('intel.navChange')");
  });

  it('machine-health + scan-qr use machine, not factory/shield', () => {
    expect(read('app/machine-health.tsx')).toContain('<IconTile name="machine"');
    const scan = read('app/(tabs)/scan.tsx');
    expect(scan).toContain("icon: 'machine'"); // Pick-machine fallback glyph
    expect(scan).toContain('<IconTile name="machine"');
    expect(scan).not.toContain('bg={C.primary}');
  });

  it('golden/grade/template semantics are wired where the screens exist', () => {
    expect(read('app/camera.tsx')).toContain('icon="goldenSample"');
    expect(read('app/grades.tsx')).toContain('<IconTile name="tv"'); // web-portal upload hint = Monitor
    expect(read('app/detail/[id].tsx')).toContain("icon: 'template'");
    expect(read('app/shift-handover.tsx')).toContain('icon="handover"');
  });

  it('shieldCheck survives only as the brand mark', () => {
    const uses = uiFiles.filter((f) => fs.readFileSync(f, 'utf8').includes('shieldCheck'))
      .map((f) => path.relative(MOBILE, f).replace(/\\/g, '/'))
      .filter((f) => f !== 'src/components/icons.tsx').sort();
    expect(uses).toEqual(['app/index.tsx', 'app/login.tsx', 'src/components/ui.tsx']);
  });
});

describe('raw glyphs replaced by Icon', () => {
  it('no raw check/warning glyphs anywhere in app/src UI code', () => {
    // i18n locale files carry a translator-review warning in a comment;
    // they are not rendered UI, so they are out of scope here.
    const rendered = uiFiles
      .filter((f) => !f.includes(`${path.sep}i18n${path.sep}`))
      .map((f) => fs.readFileSync(f, 'utf8')).join('\n');
    expect(rendered).not.toContain('✓');
    expect(rendered).not.toContain('⚠');
  });

  it('language/voice/chip selection renders <Icon name="check" size={13}>', () => {
    for (const rel of [
      'app/(tabs)/profile.tsx', 'app/settings.tsx',
      'src/components/LanguageSelector.tsx', 'src/components/VoiceRemarkPanel.tsx',
      'app/production-change.tsx',
    ]) {
      expect(read(rel)).toContain('<Icon name="check" size={13}');
    }
  });
});

describe('unknown/legacy icon names never crash', () => {
  it('Icon resolves legacy aliases and falls back instead of ICONS[name].map', () => {
    const src = read('src/components/icons.tsx');
    expect(src).toContain("gear: 'settings'");
    expect(src).toContain("layers: 'grade'");
    expect(src).toContain('?? ICONS.circle');
    expect(src).not.toContain('ICONS[name].map');
  });
});
