/**
 * Obsidian & Acid-Lime inspection flow (UI book pp.07–10): scan-qr,
 * part-info, barcode step/photos/verify, camera, checklist, checkpoint
 * detail, grades, golden compare, image preview.
 *
 * Locks the design contract (C tokens only, no hardcoded palette hex in
 * these screens, lime heroes / white form cards / dark rows / safety
 * OK-NG) and the gates that must survive the restyle (manual-reason
 * gate, 3-photo gate, checklist save gate, encrypted-vault camera).
 */
import * as fs from 'fs';
import * as path from 'path';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');

const SCREENS = [
  'app/(tabs)/scan.tsx', 'app/part-info.tsx', 'app/barcode/[step].tsx',
  'app/barcode-photos.tsx', 'app/barcode-verify.tsx', 'app/camera.tsx',
  'app/checklist.tsx', 'app/checkpoint/[id].tsx',
  // grades.tsx excluded: Screen 16 polish uses the fixed obsidian /
  // semantic A-B-C hex contract (same as detail/[id].tsx hero).
  'app/golden-compare.tsx', 'app/image-preview.tsx',
  'src/components/scanner.tsx', 'src/components/okng.tsx',
];

describe('obsidian inspection flow — tokens, not hex', () => {
  it('no hardcoded palette hex in the inspection-flow screens', () => {
    for (const rel of SCREENS) {
      expect(read(rel)).not.toMatch(/#[0-9A-Fa-f]{6}\b/);
    }
  });
  it('lime heroes carry black text (C.onPrimary), white cards C.onNested', () => {
    expect(read('app/part-info.tsx')).toContain("t('partInfo.selectedMachine')");
    expect(read('app/part-info.tsx')).toContain('backgroundColor: C.primary');
    // Part-info white form card → pinned StickyFooter (lot + CTA never
    // buried below 100 part rows); lime hero contract unchanged.
    expect(read('app/part-info.tsx')).toContain('<StickyFooter>');
    expect(read('app/barcode-photos.tsx')).toContain("t('barcodePhotos.mandatory')");
    expect(read('app/grades.tsx')).toContain("t('grades.selectedUpper')");
    for (const rel of ['app/part-info.tsx', 'app/barcode-photos.tsx', 'app/grades.tsx']) {
      expect(read(rel)).toContain('C.onPrimary');
    }
  });
});

describe('scanner + barcode gates', () => {
  it('lime corner brackets + scan line + dark manual fallback card', () => {
    const s = read('src/components/scanner.tsx');
    expect(s).toContain('borderColor: C.primary');
    expect(s).toContain('scan line');
    expect(s).toContain("t('scanner.cantScanManual')");
    expect(s).toContain("t('scanner.enterManually')");
  });
  it('barcode step: segmented lime progress, white manual card, black Save with lime orb, reason gate intact', () => {
    const s = read('app/barcode/[step].tsx');
    expect(s).toContain('backgroundColor: i <= idx ? C.primary : C.card2');
    expect(s).toContain('backgroundColor: C.nested');
    expect(s).toContain('<ManualBadge />');
    expect(s).toContain('backgroundColor: C.obsidian');
    expect(s).toContain('disabled={!reason.trim()}');
    expect(s).toContain('manualEntryNeedsReason');
  });
  it('barcode photos: required row is amber dashed (v2: missing=pending, never lime), Done pill green, checklist gate intact', () => {
    const s = read('app/barcode-photos.tsx');
    expect(s).toContain("borderStyle: s.present ? 'solid' : 'dashed'");
    expect(s).toContain('borderColor: s.uploaded ? C.ok : C.amber');
    expect(s).toContain('disabled={missing.length > 0}');
  });
  it('verify: white codes card, Valid only from server validation_status, MANUAL pill', () => {
    const s = read('app/barcode-verify.tsx');
    expect(s).toContain('backgroundColor: C.nested');
    expect(s).toContain('/VALID/i.test(b.validation_status)');
    expect(s).toContain('<ManualBadge />');
    expect(s).toContain('disabled={!allDone}');
  });
});

describe('camera + evidence', () => {
  it('encrypted-vault lime pill, white shutter with lime ring, vault logic untouched', () => {
    const s = read('app/camera.tsx');
    expect(s).toContain("t('camera.encryptedVault')");
    expect(s).toContain('backgroundColor: C.white');
    expect(s).toContain('borderColor: C.primary');
    expect(s).toContain('persistCapturedPhoto');
    expect(s).toContain('deleteRawPhotoCache');
  });
  it('golden compare: GOLDEN lime outline vs LIVE, visual-aid-only copy kept', () => {
    const s = read('app/golden-compare.tsx');
    expect(s).toContain("{t('golden.goldenBadge')}");
    expect(s).toContain("{t('golden.liveBadge')}");
    expect(s).toContain('borderColor: C.primary');
    expect(s).toContain("t('golden.visualAidBody')"); // …does not detect/decide…
    expect(s).toContain('acceptGoldenCapture');
  });
  it('image preview: dark evidence frame + metadata strip, allowlist kept', () => {
    const s = read('app/image-preview.tsx');
    expect(s).toContain('isAllowedPreviewUri');
    expect(s).toContain('backgroundColor: C.obsidian');
    expect(s).toContain("t('imagePreview.evidence')");
  });
});

describe('checklist + checkpoint safety semantics', () => {
  it('OK/NG: unselected charcoal pill, selected solid safety fill, glove targets', () => {
    const s = read('src/components/okng.tsx');
    expect(s).toContain('s.selected ? s.backgroundColor : C.surfaceMuted');
    expect(s).toContain('row ? 52');
    expect(s).toContain('width: row ? 60');
  });
  it('checklist: lime progress, NG red pill, save gate intact, no bulk marking', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('backgroundColor: C.ng');
    expect(s).toContain('disabled={saveBlocked}');
    expect(s).not.toMatch(/mark all/i);
  });
  it('checkpoint: neutral count pill (v2 lime restraint), Prev outline / Next lime via shared buttons', () => {
    const s = read('app/checkpoint/[id].tsx');
    expect(s).toContain('borderColor: C.hairline');
    expect(s).toContain("t('common.previous')");
    expect(s).toContain("t('common.next')");
    expect(s).toContain('checkpointNeedsGauge');
  });
});
