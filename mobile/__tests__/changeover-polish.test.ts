import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(
  path.join(__dirname, '..', 'app/changeover.tsx'), 'utf8').replace(/\r\n/g, '\n');
const qms = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/qms.ts'), 'utf8').replace(/\r\n/g, '\n');

describe('changeover register polish', () => {
  it('industrial header: 38 back, title/subtitle, +Start if canCreate', () => {
    expect(s).toContain('width: 38, height: 38');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain('goBackOrHome(router)');
    expect(s).toContain("t('changeover.title')");
    expect(qms).toContain("'changeover.title': 'Changeover'");
    expect(s).toContain("t('changeover.subtitle')");
    expect(qms).toContain('Barcode guard · 4-eyes sign-off');
    expect(s).toContain('canCreate && !creating');
    expect(s).toContain("accessibilityLabel={t('changeover.startA11y')}");
    expect(qms).toContain('Start changeover');
    // ScreenHeader only in the deep-link role gate; the register
    // itself keeps the custom industrial header above.
    expect(s).toContain(
      "canViewChangeover(user)) return <Screen><ScreenHeader");
    expect(s.split('ScreenHeader').length - 1).toBe(2); // import+gate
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

describe('changeover detail polish (1-2-3-4)', () => {
  it('sequential card order, no inverted steps', () => {
    const i1 = s.indexOf("t('changeover.checksStepTitle')");
    const i2 = s.indexOf("t('changeover.scanStepTitle')");
    const i3 = s.indexOf("t('changeover.photosStepTitle')");
    const i4 = s.indexOf("t('changeover.signStepTitle')");
    expect(i1).toBeGreaterThan(-1);
    expect(i1).toBeLessThan(i2);
    expect(i2).toBeLessThan(i3);
    expect(i3).toBeLessThan(i4);
    expect(qms).toContain("'changeover.checksStepTitle': '1 · Line clear & setup checks'");
    expect(qms).toContain("'changeover.photosStepTitle': '3 · Proof photos'");
  });

  it('no clock icon, no duplicate Back-to-register GhostButton', () => {
    expect(s).not.toContain("'clock'");
    expect(s).not.toContain('title={t(\'changeover.backToRegister\')}');
    expect(s).toContain("t('changeover.register')");
    expect(s).toContain('accessibilityRole="checkbox"');
  });

  it('hero status pill + New run route, no em-dash leak', () => {
    expect(s).toContain("t('changeover.newRun'");
    expect(s).toContain("detail.status.replace(/_/g, ' ')");
    expect(qms).toContain("'changeover.newRun': 'New run → {to}'");
  });

  it('visible inputs + compact web barcode verify', () => {
    expect(s).toContain('WEB_NO_OUTLINE');
    expect(s).toContain('backgroundColor: C.inputBg');
    expect(s).toContain("Platform.OS === 'web'");
    expect(s).toContain("t('changeover.verify')");
    expect(s).toContain('placeholder="PART_NUMBER|REVISION_CODE"');
  });

  it('3-col proof tiles with REQ/OPT, sign-off chips not comma wall', () => {
    expect(s).toContain("'changeover.photoReq'");
    expect(s).toContain("'changeover.photoOpt'");
    expect(s).toContain("borderStyle: count ? 'solid' : 'dashed'");
    expect(s).not.toContain('stillNeeded');
    expect(s).toContain('detail.clear_blockers.map((b)');
    expect(s).toContain("t('changeover.readyCount'");
  });

  it('clear setup four-eyes gate unchanged, side-by-side actions', () => {
    expect(s).toContain('disabled={!detail.can_clear || isRequester');
    expect(s).toContain("flexDirection: 'row', gap: 8,\n                      marginTop: 12");
  });

  it('create pickers: search, radio rows, clean part names', () => {
    expect(s).toContain('cleanPartDisplayName(pt.name)');
    expect(s).toContain('accessibilityRole="radio"');
    expect(s).toContain("t('changeover.searchMasters')");
    expect(s).toContain("t('partInfo.unapproved')");
    expect(s).toContain('partOptions.slice(0, 8)');
  });
});
