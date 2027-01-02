/** UAT6: supplier scorecard + notifications polish.
 * Source assertions (screens pull RN/Expo, like sibling polish tests)
 * plus pure-logic mirrors for fmtPpm / punctuation / IST formatting. */
import * as fs from 'fs';
import * as path from 'path';

// Normalize CRLF/CR to LF: on a Windows checkout (autocrlf) sources
// arrive with \r\n and multi-line toContain assertions below (which
// embed \n) would fail on line endings alone, not on real changes.
const read = (p: string) =>
  fs.readFileSync(path.join(__dirname, '..', p), 'utf8')
    .replace(/\r\n?/g, '\n');
const scorecard = read('app/supplier-scorecard.tsx');
const notif = read('app/(tabs)/notifications.tsx');

describe('UAT6 scorecard', () => {
  it('VIEW pill never clips at 360px: pill/back flexShrink 0, title truncates', () => {
    expect(scorecard).toContain('width: 38, height: 38, borderRadius: 12, flexShrink: 0');
    // Pill container + its label.
    expect(scorecard).toMatch(/accessibilityLabel=\{t\('scorecard\.viewOnlyA11y'\)\}[\s\S]*?flexShrink: 0,/);
    expect(scorecard).toContain("accessibilityRole=\"header\" numberOfLines={1}");
    expect(scorecard).toContain('ellipsizeMode="tail"');
    expect(scorecard).toContain('<View style={{ flex: 1, minWidth: 0 }}>');
  });

  it('DEMO disclaimer: 1-line expandable amber banner, full text on tap', () => {
    expect(scorecard).toContain('const [disclaimerExpanded, setDisclaimerExpanded] = useState(false)');
    expect(scorecard).toContain('onPress={() => setDisclaimerExpanded((v) => !v)}');
    expect(scorecard).toContain('accessibilityState={{ expanded: disclaimerExpanded }}');
    expect(scorecard).toContain('numberOfLines={disclaimerExpanded ? undefined : 1}');
    expect(scorecard).toContain('backgroundColor: C.amberBg, borderWidth: 1,\n                  borderColor: C.amber');
    expect(scorecard).toContain('<Icon name="alertTriangle" size={15} color={C.amberDark} />');
    // Full disclaimer is in both the expanded text and the a11y label.
    expect(scorecard).toContain("disclaimer ? ` · ${disclaimer}` : ''");
    expect(scorecard).toContain("disclaimer ? `. ${disclaimer}` : ''");
  });

  it('non-demo stays a plain strip (card bg, info icon, full text)', () => {
    const plain = scorecard.slice(scorecard.indexOf(') : (\n              <View style={{'));
    expect(plain).toContain('backgroundColor: C.card, borderWidth: 1,');
    expect(plain).toContain('<Icon name="info" size={15} color={C.muted} />');
    expect(plain).toContain("{t('scorecard.noDataStrip')}");
    expect(plain).toContain('{disclaimer}');
  });

  it('fmtPpm: en-IN grouping, tabular, No Data preserved', () => {
    expect(scorecard).toContain("new Intl.NumberFormat('en-IN', {");
    expect(scorecard).toContain('maximumFractionDigits: 1');
    expect(scorecard).toContain("if (v === null || v === undefined || Number.isNaN(v)) return 'No Data';");
    expect(scorecard).toContain("value: fmtPpm(c.defect_ppm)");
    expect(scorecard).not.toContain("fmtMetric(c.defect_ppm, '')");
    // Mirror of the formatter: Indian grouping, 1dp kept.
    const fmt = (v: number) => new Intl.NumberFormat('en-IN', {
      maximumFractionDigits: 1,
    }).format(v);
    expect(fmt(20000)).toBe('20,000');
    expect(fmt(100000)).toBe('1,00,000');
    expect(fmt(0)).toBe('0');
    // Tabular numerals on metric values.
    expect(scorecard).toContain("fontVariant: ['tabular-nums']");
  });

  it('PPM tone: >0 amber, red only for CRITICAL tier, 0 neutral', () => {
    expect(scorecard).toContain("if (v > 0) return tier === 'CRITICAL' ? C.ngDark : C.amberDark;");
    expect(scorecard).toContain('return C.text;');
    expect(scorecard).toContain('tone: ppmTone(c.defect_ppm, c.tier)');
    expect(scorecard).toContain("color: m.tone ?? (m.value === 'No Data'");
  });

  it('SCAR plural + amber pill only when open > 0, overdue stays red', () => {
    expect(scorecard).toContain('t(openScarsKey(c.open_scars)');
    expect(scorecard).not.toContain(".replace('SCAR(s)'");
    expect(scorecard).toContain('{c.open_scars > 0 ? (');
    expect(scorecard).toContain('borderColor: C.amber, backgroundColor: C.amberBg,');
    expect(scorecard).toContain('<Icon name="alertTriangle" size={12} color={C.amberDark} />');
    expect(scorecard).toContain('{c.overdue_scars > 0 ? (');
    expect(scorecard).toContain('color: C.ngDark');
  });
});

describe('UAT6 notifications', () => {
  it('FPA-required checked before approved: red alertTriangle + ACTION, never green', () => {
    const requiredAt = notif.indexOf('action required|pending requirement');
    const approvedAt = notif.indexOf('if (/approv/.test(hay))');
    expect(requiredAt).toBeGreaterThan(-1);
    expect(approvedAt).toBeGreaterThan(requiredAt);
    expect(notif).toContain(
      "return { icon: 'alertTriangle', bg: C.ngBg, color: C.ngDark, accent: C.ng, action: true };");
    // The required branch itself carries no green tokens.
    const branch = notif.slice(notif.indexOf('function notificationVisual'), approvedAt);
    expect(branch).not.toContain('C.ok');
    expect(branch).not.toContain('checkCircle');
    // ACTION chip rendered only for action visuals, red semantics.
    expect(notif).toContain('{visual.action ? (');
    expect(notif).toContain('borderColor: C.ng, backgroundColor: C.ngBg');
    expect(notif).toContain(">{t('notif.action')}</Text>"); // Slice-E: localized
  });

  it('semantic 4px accent + unread dot; defaults are amber alerts', () => {
    expect(notif).toContain('width: 4, borderRadius: 2, backgroundColor: visual.accent');
    expect(notif).toContain('accent: C.ok, action: false');
    expect(notif).toContain('accent: C.amber, action: false');
    expect(notif).toContain("icon: 'alerts', bg: C.amberBg, color: C.amberDark");
    expect(notif).not.toContain("icon: 'alerts', bg: C.surfaceMuted");
    expect(notif).toContain('{!item.is_read ? (');
    expect(notif).toContain('width: 8, height: 8, borderRadius: 4, backgroundColor: visual.accent');
  });

  it('Updated HH:MM IST in Asia/Kolkata, unreadUpdated gone', () => {
    expect(notif).not.toContain('notif.unreadUpdated');
    expect(notif).toContain("timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit',");
    expect(notif).toContain("hourCycle: 'h23'");
    expect(notif).toContain('setUpdatedAt(new Date(lastFetchRef.current))');
    expect(notif).toContain(
      "t('notif.updatedAt', { time: updatedTimeFmt.format(updatedAt) })"); // Slice-E: localized
    // Mirror: 2026-12-29T16:33Z is 22:03 IST.
    const fmt = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit',
      hourCycle: 'h23',
    });
    expect(fmt.format(new Date('2026-12-29T16:33:00Z'))).toBe('22:03');
  });

  it('duplicate punctuation trimmed on title and body', () => {
    expect(notif).toContain('function cleanNotificationText');
    expect(notif).toContain('.replace(/([.!?])(?:\\s*\\1)+/g, \'$1\')');
    expect(notif).toContain('const title = cleanNotificationText(item.title);');
    expect(notif).toContain('{cleanNotificationText(item.body)}');
    const clean = (s: string) => s
      .replace(/([.!?])(?:\s*\1)+/g, '$1')
      .replace(/([,;:])\1+/g, '$1')
      .replace(/\s+([.!?,;:])/g, '$1')
      .replace(/\s{2,}/g, ' ')
      .trim();
    expect(clean('FPA approved..')).toBe('FPA approved.');
    expect(clean('Action needed!!  Review . .')).toBe('Action needed! Review.');
    expect(clean('Lot 12, ready')).toBe('Lot 12, ready');
  });

  it('API / mark-read behaviour untouched', () => {
    // Slice-E: cursor-walked fetch (was one default 25-row page).
    expect(notif).toContain('fetchAllCursorPages');
    expect(notif).toContain('/notifications?limit=100');
    expect(notif).toContain("api('/notifications/read-all', { method: 'POST' })");
    expect(scorecard).toContain('fetchScorecards(), fetchScars(),');
    expect(scorecard).toContain('canViewSqmReports(user)');
  });
});
