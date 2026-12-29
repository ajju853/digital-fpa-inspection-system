import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(
  path.join(__dirname, '..', 'app/changeover.tsx'), 'utf8');
const qms = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/qms.ts'), 'utf8');

describe('changeover register polish', () => {
  it('industrial header: 38 back, title/subtitle, +Start if canCreate', () => {
    expect(s).toContain('width: 38, height: 38');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain('goBackOrHome(router)');
    expect(s).toContain("t('changeover.title')");
    expect(qms).toContain('Changeover clearance');
    expect(s).toContain("t('changeover.subtitle')");
    expect(qms).toContain('Barcode guard · four-eyes sign-off');
    expect(s).toContain('canCreate && !detail && !creating');
    expect(s).toContain("accessibilityLabel={t('changeover.startA11y')}");
    expect(qms).toContain('Start changeover');
    expect(s).not.toContain('ScreenHeader');
  });

  it('KPI + segmented counts are real, from loaded records', () => {
    expect(s).toContain("label: t('changeover.kpiOpen'), value: counts.OPEN");
    expect(s).toContain("label: t('changeover.kpiBlocked'), value: counts.BLOCKED");
    expect(s).toContain("label: t('changeover.kpiCleared'), value: counts.CLEARED");
    expect(qms).toContain("'changeover.kpiOpen': 'OPEN'");
    expect(qms).toContain("'changeover.kpiBlocked': 'BLOCKED'");
    expect(qms).toContain("'changeover.kpiCleared': 'CLEARED'");
    expect(s).toContain('counts.BLOCKED ? C.ngDark : C.muted');
    expect(s).toContain('counts.CLEARED ? C.okDark : C.muted');
    // Disjoint buckets: Open excludes Blocked (is_open includes it).
    expect(s).toContain("r.is_open && r.status !== 'BLOCKED'");
    for (const key of ['filterAll', 'filterOpen', 'filterBlocked', 'filterCleared']) {
      expect(s).toContain(`label: t('changeover.${key}')`);
    }
    for (const label of ['All', 'Open', 'Blocked', 'Cleared']) {
      expect(qms).toContain(`': '${label}'`);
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
    expect(s).toContain("t('changeover.rev',");
    expect(s).toContain('{ code: r.to_revision_code }');
    expect(qms).toContain('Rev {code}');
    expect(s).toContain("backgroundColor: '#DCFF00'");
  });

  it('4-step progress from wizardStep + footer barcode/checks/action', () => {
    expect(s).toContain('const ws = wizardStep(r);');
    expect(s).toContain('STEP_TITLE_KEYS.map((title, i)');
    expect(s).toContain("'changeover.step1'");
    expect(s).toContain("'changeover.step4'");
    expect(qms).toContain('Clear old');
    expect(qms).toContain('4-eyes sign');
    expect(s).toContain("t('changeover.barcodeVerified')");
    expect(qms).toContain('Barcode verified');
    expect(s).toContain("t('changeover.barcodePending')");
    expect(qms).toContain('Barcode pending');
    expect(s).toContain("t('changeover.checksCount', {");
    expect(s).toContain('done: checksDone,');
    expect(s).toContain('total: MANDATORY_CHECKS.length');
    expect(qms).toContain('{done}/{total} checks');
    expect(s).toContain("{r.is_open ? t('changeover.resume')");
    expect(s).toContain(": t('changeover.view')}");
    expect(qms).toContain("'changeover.resume': 'Resume'");
    expect(qms).toContain("'changeover.view': 'View'");
  });

  it('wizard/scanner/photos/four-eyes flow untouched', () => {
    expect(s).toContain("from '../src/components/scanner'");
    expect(s).toContain('launchCameraAsync');
    expect(s).toContain('compressEvidencePhoto');
    expect(s).toContain("t('changeover.wrongBarcode')");
    expect(qms).toContain('Wrong barcode');
    expect(s).toContain('canClearChangeover(user)');
    expect(s).toContain('isRequester');
    expect(s).toContain("t('changeover.requesterNote')");
    expect(qms).toContain('Four-eyes: you requested this clearance');
  });
});
