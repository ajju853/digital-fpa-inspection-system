/**
 * Obsidian & Acid-Lime foundation: palette/status tokens, Title-Case
 * status labels, borderless non-truncating StatusPill, floating dark
 * tab bar, segmented LanguageSelector, and the format.ts helpers
 * (roles, IST date groups, IST greeting). Pill text/tint pairs and
 * black-on-lime are checked at AA; white on lime must never pass.
 */
import * as fs from 'fs';
import * as path from 'path';
import { C, R, statusBg, statusLabel, statusTextColor } from '../src/theme';
import { dateGroupLabel, formatRoleLabel, formatRoles, greetingIST } from '../src/lib/format';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe('Obsidian & Acid-Lime palette', () => {
  it('uses the spec canvas, charcoal card, hairline, muted and lime primary', () => {
    expect(C.bg).toBe('#121412');
    expect(C.card).toBe('#1E201E');
    expect(C.border).toBe('#2E332E');
    expect(C.primary).toBe('#DCFF00');
    expect(C.nested).toBe('#FFFFFF');
    expect(C.ok).toBe('#16A34A');
    expect(C.ng).toBe('#FF3B30');
    expect(C.amber).toBe('#FBBF24');
    expect(R.hero).toBeGreaterThanOrEqual(28);
    expect(R.hero).toBeLessThanOrEqual(39);
    expect(R.card).toBeGreaterThanOrEqual(18);
    expect(R.card).toBeLessThanOrEqual(28);
  });
  it('small text variants meet AA on canvas and charcoal; lime carries black only', () => {
    expect(contrast(C.text, C.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.muted, C.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.muted, C.card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.faint, C.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.faint, C.card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.primaryDeep, C.bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.onPrimary, C.primary)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(C.onNested, C.nested)).toBeGreaterThanOrEqual(4.5);
    // White on lime is ~1.1:1 — the pairing is banned by design.
    expect(contrast('#FFFFFF', C.primary)).toBeLessThan(4.5);
  });
});

describe('statusLabel — Title Case, never raw enum', () => {
  it.each([
    ['APPROVED', 'Approved'], ['REJECTED', 'Rejected'], ['DRAFT', 'Draft'],
    ['UNDER_REVIEW', 'In Review'], ['QUEUED', 'Queued'], ['PENDING_SYNC', 'Queued'],
    ['OK', 'OK'], ['NG', 'NG'], ['CONFLICT', 'Conflict'],
    ['under_review', 'In Review'], [' pending_sync ', 'Queued'],
    ['SOME_FUTURE_STATUS', 'Some Future Status'],
  ])('%s -> %s', (input, expected) => expect(statusLabel(input)).toBe(expected));
  it('missing status reads Unknown', () => {
    expect(statusLabel(null)).toBe('Unknown');
    expect(statusLabel(undefined)).toBe('Unknown');
    expect(statusLabel('')).toBe('Unknown');
  });
  it('every pill text/tint pair meets AA', () => {
    for (const s of ['APPROVED', 'REJECTED', 'UNDER_REVIEW', 'QUEUED',
      'PENDING_SYNC', 'DRAFT', 'CONFLICT', 'WHATEVER', null]) {
      expect(contrast(statusTextColor(s), statusBg(s))).toBeGreaterThanOrEqual(4.5);
    }
  });
});

describe('formatRoleLabel / formatRoles', () => {
  it.each([
    ['ADMINISTRATOR', 'Administrator'], ['INSPECTOR', 'Inspector'],
    ['QUALITY_ENGINEER', 'Quality Engineer'], ['QUALITY_MANAGER', 'Quality Manager'],
    ['quality_engineer', 'Quality Engineer'],
  ])('%s -> %s', (input, expected) => expect(formatRoleLabel(input)).toBe(expected));
  it('empty role -> empty string (caller keeps its fallback)', () => {
    expect(formatRoleLabel(null)).toBe('');
    expect(formatRoleLabel('  ')).toBe('');
  });
  it('joins, dedupes and drops blanks', () => {
    expect(formatRoles(['INSPECTOR', 'QUALITY_ENGINEER']))
      .toBe('Inspector · Quality Engineer');
    expect(formatRoles(['INSPECTOR', 'inspector', '', null])).toBe('Inspector');
    expect(formatRoles([])).toBe('');
    expect(formatRoles(null)).toBe('');
  });
});

describe('dateGroupLabel — IST calendar days', () => {
  // 2026-12-27 10:00 IST.
  const now = '2026-12-27T04:30:00Z';
  it('Today / Yesterday by IST day, not UTC day', () => {
    expect(dateGroupLabel('2026-12-27T01:00:00Z', now)).toBe('Today');
    // 2026-12-26 19:00 UTC is already 27 Dec 00:30 in IST.
    expect(dateGroupLabel('2026-12-26T19:00:00Z', now)).toBe('Today');
    expect(dateGroupLabel('2026-12-25T19:00:00Z', now)).toBe('Yesterday');
    expect(dateGroupLabel('2026-12-26', now)).toBe('Yesterday');
    expect(dateGroupLabel('2026-12-27', now)).toBe('Today');
  });
  it('older dates and naive-UTC timestamps', () => {
    expect(dateGroupLabel('2026-12-20T04:30:00Z', now)).toBe('20 Dec 2026');
    expect(dateGroupLabel('2026-12-27 04:00:00', now)).toBe('Today');
  });
  it('invalid input', () => {
    expect(dateGroupLabel(null, now)).toBe('Unknown date');
    expect(dateGroupLabel('not-a-date', now)).toBe('Unknown date');
  });
});

describe('greetingIST — IST hour boundaries', () => {
  it.each([
    ['2026-12-26T18:30:00Z', 'Good morning'], // 00:00 IST
    ['2026-12-27T06:29:00Z', 'Good morning'], // 11:59 IST
    ['2026-12-27T06:30:00Z', 'Good afternoon'], // 12:00 IST
    ['2026-12-27T11:29:00Z', 'Good afternoon'], // 16:59 IST
    ['2026-12-27T11:30:00Z', 'Good evening'], // 17:00 IST
  ])('%s -> %s', (input, expected) => expect(greetingIST(input)).toBe(expected));
});

describe('component contracts (source)', () => {
  it('StatusPill is borderless, flexShrink 0, never truncates', () => {
    const ui = read('src/components/ui.tsx');
    const pill = ui.slice(ui.indexOf('export function StatusPill'), ui.indexOf('export function ProgressRing'));
    expect(pill).toContain('statusBg(status, mode)');
    expect(pill).not.toContain('numberOfLines');
    expect(ui).toMatch(/pill: \{[^}]*flexShrink: 0/);
    expect(ui).toMatch(/pillText: \{[^}]*flexShrink: 0/);
    expect(ui).not.toMatch(/pill: \{[^}]*borderWidth/);
  });
  it('typography weights are 700/600 only; touch targets preserved', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui).not.toContain("fontWeight: '800'");
    expect(ui).not.toContain("fontWeight: '900'");
    expect(ui).toContain('BUTTON_MIN_HEIGHT: Record<ButtonSize, number> = { default: 58, small: 44 }');
  });
  it('tab bar floats dark, lime active + centre orb, headers hidden, badge + titles kept', () => {
    const layout = read('app/(tabs)/_layout.tsx');
    expect(layout).toContain("position: 'absolute'");
    expect(layout).toContain('left: TAB_BAR_SIDE_GAP');
    expect(layout).toContain('borderRadius: 32');
    expect(layout).toContain('backgroundColor: C.tabBarBg'); // theme-aware; obsidian value rgba(30,32,30,0.92) in theme.ts
    expect(layout).toContain('tabBarActiveTintColor: C.accentText');
    expect(layout).toContain('color={C.onPrimary}'); // black QR glyph on the lime orb
    expect(layout).toContain('backdropFilter');
    expect(layout).toContain('headerShown: false');
    expect(layout).toContain('title: t(TITLE_KEYS[tab.name])');
    expect(layout).toContain('tabBarLabel: t(LABEL_KEYS[tab.name])');
    // Short Alerts tab label vs full Notifications screen title (i18n keys).
    expect(layout).toContain("notifications: 'tabs.alerts'");
    expect(layout).toContain("notifications: 'tabs.notifications'");
    expect(layout).toContain('tabBarBadge: unread');
    expect(layout).toContain('/notifications/unread-count');
    expect(layout).toContain('CentreScanButton');
  });
  it('LanguageSelector is a labelled segmented track with a lime thumb', () => {
    const sel = read('src/components/LanguageSelector.tsx');
    expect(sel).toContain('backgroundColor: C.card2');
    expect(sel).toContain("backgroundColor: selected ? C.primary : 'transparent'");
    expect(sel).toContain('भाषा');
    expect(sel).toContain('accessibilityRole="radio"');
    expect(sel).not.toContain('borderWidth');
  });
});
