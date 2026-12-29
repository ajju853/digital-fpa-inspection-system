import * as fs from 'fs';
import * as path from 'path';
import { formatDateWithYearIST, greetingDisplayName } from '../src/lib/format';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const home = read('app/(tabs)/index.tsx');
const icons = read('src/components/icons.tsx');
const core = read('src/i18n/fragments/core.ts');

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

describe('hub hero polish — header, ring, orbs, obsidian hero, admin bar', () => {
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
    expect(home).toContain("accessibilityLabel={isOffline ? t('home.offline') : t('home.live')}");
    expect(core).toContain('"home.offline": "Offline"');
    expect(core).toContain('"home.live": "Live"');
  });

  it('orbs trimmed 56 -> 48, filter behaviour preserved', () => {
    expect(home).toContain('width: 48, height: 48, borderRadius: 24');
    expect(home).not.toContain('width: 56, height: 56');
    expect(home).toContain('const ORBS');
    expect(home).toContain('onPress={() => setFilter(o.value)}');
  });

  it('hero: obsidian card, status dot pill, lime only on arrow action', () => {
    expect(home).toContain("t('home.latestInspection')");
    expect(core).toContain('Latest inspection');
    expect(home).toContain('statusLabelI18n(lang, hero.status).toUpperCase()');
    expect(home).toContain("themeMode === 'daylight' ? '#121412' : '#171A17'");
    expect(home).toContain('borderRadius: 18');
    // Status-honest tones: grey Draft, green Approved, red Rejected, amber review.
    expect(home).toContain("st === 'APPROVED' ? '#4ADE80'");
    expect(home).toContain("st === 'REJECTED' ? '#FF8A80'");
    expect(home).toContain("'#FBBF24'");
    expect(home).toContain("'#9CA39C'; // DRAFT / CLOSED");
    // Acid-lime reserved for the 38x38 arrow button, obsidian icon on it.
    expect(home).toContain("width: 38, height: 38, borderRadius: 12, backgroundColor: '#DCFF00'");
    expect(home).toContain('<Icon name="arrowRight" size={18} color="#121412" />');
    // No full-lime hero background anymore.
    expect(home).not.toContain('backgroundColor: C.primary, borderRadius: R.hero');
    expect(home).toContain("replace(/\\s+inspection\\s*$/i, '')");
    expect(home).not.toContain('} Run`');
  });

  it('hero meta strip never duplicates Status/Machine/Area from the header', () => {
    expect(home).not.toContain("label: 'Status'");
    expect(home).not.toContain("label: 'Machine'");
    expect(home).not.toContain("label: 'Area'");
    expect(home).not.toContain('bentoRows');
    // Only new data: Part/Rev, Inspector, Date — omitted when absent.
    expect(home).toContain("t('home.partRevLabel', { rev: revLabel.toUpperCase() })");
    expect(core).toContain('PART · {rev}');
    expect(home).toContain("label: t('home.inspector')");
    expect(core).toContain('INSPECTOR');
    expect(home).toContain("label: t('home.dateIst')");
    expect(core).toContain('DATE (IST)');
    expect(home).toContain('formatDateWithYearIST(hero.created_at)');
    // Revision dedupe: never "Rev Rev A".
    expect(home).toContain("/^rev\\b/i.test(revRaw) ? revRaw : t('home.rev', { rev: revRaw })");
    expect(core).toContain('Rev {rev}');
  });

  it('batch_lot renders even when area_name is present', () => {
    // Bottom bar is gated on stats/batch only — not on area absence.
    expect(home).toContain('{heroStats || hero.batch_lot ? (');
    expect(home).toContain("{t('home.batchLot')}");
    expect(core).toContain('Batch/Lot ');
    expect(home).toContain("{t('home.open')}");
    expect(core).toContain('OPEN ›');
    expect(home).not.toContain("label: 'Batch lot'");
  });

  it('admin notice is a compact read-only bar with ADMIN badge', () => {
    expect(home).toContain("t('home.readOnly')");
    expect(core).toContain('Read-only on mobile');
    expect(home).toContain("isAdminOnly(user) ? t('home.readOnlyAdmin') : t('home.readOnlyRole')");
    expect(core).toContain('Users & settings are on the web portal.');
    expect(core).toContain('Creation is disabled for your role.');
    expect(home).toContain("isAdminOnly(user) ? t('home.adminBadge') : t('home.viewOnlyBadge')");
    expect(core).toContain('"home.adminBadge": "ADMIN"');
    expect(core).toContain('VIEW ONLY');
    expect(home).toContain('<Icon name="lock" size={17}');
    expect(home).not.toContain('Administrator account: user & system management is on the web portal. Inspection creation is for');
  });

  it('feeds, reviewCount and a11y labels preserved', () => {
    expect(home).toContain("api<any>('/inspections?limit=50')");
    expect(home).toContain("api<any>('/dashboard/shop-floor')");
    expect(home).toContain("api<any>('/reviews/queue')");
    expect(home).toContain("accessibilityLabel={t('shared.scanMachineQr')}");
    expect(core).toContain('Scan machine QR');
    expect(home).toContain("t('home.scanTitle')");
    expect(core).toContain('Scan Machine QR');
    expect(home).toContain("t('shared.reviewQueue')");
    expect(core).toContain('Review queue');
  });
});
