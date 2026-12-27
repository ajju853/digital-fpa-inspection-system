import * as fs from 'fs';
import * as path from 'path';
import { formatDateWithYearIST, greetingDisplayName } from '../src/lib/format';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const home = read('app/(tabs)/index.tsx');
const icons = read('src/components/icons.tsx');

describe('hub hero polish — greeting role de-duplication', () => {
  it('never repeats Quality Engineer / Quality Manager', () => {
    expect(greetingDisplayName('Demo Quality Engineer', 'qe01', 'Quality Engineer')).toBe('Demo QE');
    expect(greetingDisplayName('Demo Quality Manager', 'qm01', 'Quality Manager')).toBe('Demo QM');
    expect(greetingDisplayName('demo quality engineer', 'qe01', 'Quality Engineer')).toBe('demo QE');
  });

  it('keeps the role suffix when the name does not embed it', () => {
    expect(greetingDisplayName('Rohan Kadam', 'rk', 'Inspector')).toBe('Rohan Kadam · Inspector');
    expect(greetingDisplayName('', 'inspector01', 'Inspector')).toBe('inspector01 · Inspector');
    expect(greetingDisplayName('Rohan Kadam', 'rk', '')).toBe('Rohan Kadam');
    expect(greetingDisplayName(null, null, null)).toBe('—');
  });

  it('hero date renders with year in IST', () => {
    expect(formatDateWithYearIST('2026-12-27T10:00:00Z')).toBe('27 Dec 2026');
    expect(formatDateWithYearIST(null)).toBe('');
    expect(formatDateWithYearIST('not-a-date')).toBe('');
  });
});

describe('hub hero polish — header, ring, orbs, hero, bento', () => {
  it('calendar glyph is canonical Lucide geometry', () => {
    expect(icons).toContain('calendar: [');
    expect(icons).toContain('{ r: [3, 4, 18, 18, 2] }');
    expect(icons).toContain("'M16 2v4M8 2v4M3 10h18'");
  });

  it('left-aligned header, no dead spacer, airy 58px ring', () => {
    expect(home).not.toContain('width: 64');
    expect(home).toContain('greetingDisplayName(user?.full_name, user?.username, roleLabel)');
    expect(home).toContain('const ringR = 24');
    expect(home).toContain('width={58} height={58}');
    expect(home).toContain('strokeWidth={4.2}');
    expect(home).toContain('fontSize: 12.5');
    expect(home).toContain('fontSize: 7.5');
    // Live/Offline pill preserved beside the greeting.
    expect(home).toContain("accessibilityLabel={isOffline ? 'Offline' : 'Live'}");
  });

  it('orbs trimmed 56 -> 48, filter behaviour preserved', () => {
    expect(home).toContain('width: 48, height: 48, borderRadius: 24');
    expect(home).not.toContain('width: 56, height: 56');
    expect(home).toContain('const ORBS');
    expect(home).toContain('onPress={() => setFilter(o.value)}');
  });

  it('hero: eyebrow + status chip + 1-line machine/area title, no orphan Run', () => {
    expect(home).toContain("'Latest inspection'");
    expect(home).toContain('statusLabel(hero.status).toUpperCase()');
    expect(home).toContain('backgroundColor: C.obsidian');
    expect(home).toContain('color: C.primary, fontSize: 9');
    expect(home).toContain('`${heroMachine} · ${shortArea}`');
    expect(home).toContain("replace(/\\s+inspection\\s*$/i, '')");
    expect(home).not.toContain('} Run`');
    expect(home).toContain('width: 38, height: 38, borderRadius: 19');
  });

  it('bento: 4 distinct icons, compact 1-line cells', () => {
    expect(home).toContain("norm(hero.status) === 'DRAFT' ? 'clipboard'");
    expect(home).toContain("icon: 'machine' as IconName");
    expect(home).toContain('areaIcon({ name: hero.area_name, code: heroMachine })');
    expect(home).toContain("icon: 'calendar' as IconName");
    expect(home).toContain('formatDateWithYearIST(hero.created_at)');
    expect(home).toContain('paddingVertical: 10, paddingHorizontal: 11, minHeight: 64');
    expect(home).not.toContain("icon: 'area' as IconName, iconColor: C.onNested, label: 'Area'");
  });

  it('feeds, reviewCount and a11y labels preserved', () => {
    expect(home).toContain("api<any>('/inspections?limit=50')");
    expect(home).toContain("api<any>('/dashboard/shop-floor')");
    expect(home).toContain("api<any>('/reviews/queue')");
    expect(home).toContain('accessibilityLabel="Scan machine QR"');
    expect(home).toContain('Scan Machine QR');
    expect(home).toContain('Review queue');
  });
});
