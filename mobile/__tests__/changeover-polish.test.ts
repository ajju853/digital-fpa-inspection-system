import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(
  path.join(__dirname, '..', 'app/changeover.tsx'), 'utf8');

describe('changeover register polish', () => {
  it('industrial header: 38 back, title/subtitle, +Start if canCreate', () => {
    expect(s).toContain('width: 38, height: 38');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain('goBackOrHome(router)');
    expect(s).toContain('Changeover clearance');
    expect(s).toContain('Barcode guard · four-eyes sign-off');
    expect(s).toContain('canCreate && !detail && !creating');
    expect(s).toContain('accessibilityLabel="Start changeover"');
    expect(s).not.toContain('ScreenHeader');
  });

  it('KPI + segmented counts are real, from loaded records', () => {
    expect(s).toContain("label: 'OPEN', value: counts.OPEN");
    expect(s).toContain("label: 'BLOCKED', value: counts.BLOCKED");
    expect(s).toContain("label: 'CLEARED', value: counts.CLEARED");
    expect(s).toContain('counts.BLOCKED ? C.ngDark : C.muted');
    expect(s).toContain('counts.CLEARED ? C.okDark : C.muted');
    // Disjoint buckets: Open excludes Blocked (is_open includes it).
    expect(s).toContain("r.is_open && r.status !== 'BLOCKED'");
    for (const label of ['All', 'Open', 'Blocked', 'Cleared']) {
      expect(s).toContain(`label: '${label}'`);
    }
    expect(s).toContain('counts[f.key]');
    expect(s).toContain('visible.map((r)');
  });

  it('cards: radius16, CO + machine + StatusPill, route Rev dedupe', () => {
    expect(s).toContain('borderRadius: 16, padding: 14');
    expect(s).toContain('{r.clearance_number}');
    expect(s).toContain('{r.machine_code ??');
    expect(s).toContain('<StatusPill status={r.status} />');
    expect(s).toContain('r.from_revision_code !== r.to_revision_code');
    expect(s).toContain('Rev {r.to_revision_code}');
    expect(s).toContain("backgroundColor: '#DCFF00'");
  });

  it('4-step progress from wizardStep + footer barcode/checks/action', () => {
    expect(s).toContain('const ws = wizardStep(r);');
    expect(s).toContain('STEP_TITLES.map((title, i)');
    expect(s).toContain('Barcode verified');
    expect(s).toContain('Barcode pending');
    expect(s).toContain('{checksDone}/{MANDATORY_CHECKS.length} checks');
    expect(s).toContain("{r.is_open ? 'Resume' : 'View'}");
  });

  it('wizard/scanner/photos/four-eyes flow untouched', () => {
    expect(s).toContain("from '../src/components/scanner'");
    expect(s).toContain('launchCameraAsync');
    expect(s).toContain('compressEvidencePhoto');
    expect(s).toContain('Wrong barcode');
    expect(s).toContain('canClearChangeover(user)');
    expect(s).toContain('isRequester');
    expect(s).toContain('Four-eyes: you requested this clearance');
  });
});
