import * as fs from 'fs';
import * as path from 'path';
import { formatDateTimeShortIST } from '../src/lib/dates';

const s = fs.readFileSync(path.join(__dirname, '..', 'app/(tabs)/pending.tsx'), 'utf8');

describe('review queue overhaul', () => {
  it('header count never truncates: fixed back, flex title, shrink-0 pill', () => {
    expect(s).toContain("`${items.length}+ open`");
    // Machined 38x38 rounded-square back (hitSlop keeps >=48 tap target),
    // left-aligned title + subtitle, amber dot count pill.
    expect(s).toContain('width: 38, height: 38, flexShrink: 0, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).not.toContain("lineHeight: 28, flex: 1, textAlign: 'center'");
    expect(s).toContain("'Awaiting quality decision'");
    expect(s).toContain('borderColor: hasOpen ? C.amber : C.border');
    expect(s).not.toContain('+ shown`');
  });
  it('compact read-only strip + machined segmented filter track with honest counts', () => {
    expect(s).toContain('Read-only queue');
    expect(s).toContain('QE / QM decide');
    expect(s).not.toContain('Read-only queue view — decisions are for');
    expect(s).toContain('>VIEW</Text>');
    expect(s).toContain('name="lock"');
    // Segmented track: daylight/obsidian surfaces, active inversion,
    // status dots, count chips from loaded rows only.
    expect(s).toContain("isDaylight ? '#E8ECE4' : '#101210'");
    expect(s).toContain("active ? (isDaylight ? '#121412' : '#DCFF00')");
    expect(s).toContain("dot: '#DC2626'");
    expect(s).toContain("dot: '#D97706'");
    expect(s).toContain("items.filter((i) => i.status === 'REJECTED').length");
    expect(s).toContain('from loaded rows');
    // Drafts pill sits on its own row above the track (never squeezes it).
    expect(s).toContain('{draftsPill}');
  });
  it('four-eyes banner once in header, filter chips client-side', () => {
    expect(s.match(/Four-eyes active/g)).toHaveLength(2); // label + visible
    expect(s).not.toContain('Four-eyes enforced: own inspections cannot be approved — another');
    expect(s).toContain("useState<'ALL' | 'REJECTED' | 'REVIEW'>('ALL')");
    expect(s).toContain("['UNDER_REVIEW', 'PENDING', 'SUBMITTED'].includes(i.status)");
    expect(s).toContain('Filter applies to loaded items');
    expect(s).toContain('Drafts & sync');
  });
  it('theme-cohesive card, DEMO pill, one-line compact meta', () => {
    expect(s).toContain('backgroundColor: C.card, borderColor: C.border, borderRadius: 20, padding: 14');
    expect(s).not.toContain('C.nested');
    expect(s).not.toContain('C.onNested');
    expect(s).toContain('isDemoInspector');
    expect(s).toContain('formatDateTimeShortIST(item.created_at)');
  });
  it('evidence chips + Detail one row, no black bricks', () => {
    expect(s).toContain("borderStyle: 'dashed'");
    expect(s).toContain('width: 36, height: 36');
    expect(s).toContain('Detail ›');
    expect(s).not.toContain('width: 56, height: 56');
    expect(s).not.toContain('Open detail" icon=');
  });
  it('compact comment, AA approve, Revision|Reject side-by-side, full a11y labels', () => {
    expect(s).toContain('minHeight: 54');
    expect(s).toContain('bg="#15803D" border="#15803D" color="#FFFFFF"');
    expect(s).toContain('title="Revision" accessibilityLabel="Request revision"');
    expect(s).toContain('title="Reject" accessibilityLabel="Confirm rejection"');
    expect(s).toContain("flexDirection: 'row', gap: 8");
  });
  it('preserves pagination, guards, expected_version, comment validation', () => {
    for (const needle of ['nextCursor', 'mergeCursorPage(prev, d.data ?? [])', 'inFlightRef',
      'decidedRef', 'idemRef', 'expected_version: item.version',
      "showAlert('Comment required'", 'AuthImage']) expect(s).toContain(needle);
  });
  it('formatDateTimeShortIST is IST compact', () => {
    expect(formatDateTimeShortIST('2026-01-17T15:39:00Z')).toBe('17 Jan · 21:09');
    expect(formatDateTimeShortIST(null)).toBe('');
    expect(formatDateTimeShortIST('garbage')).toBe('');
  });
});
