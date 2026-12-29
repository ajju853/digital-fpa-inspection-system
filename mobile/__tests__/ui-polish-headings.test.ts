/**
 * UI polish regressions: duplicate in-page headings removed (nav header
 * already titles the screen), checklist footer fits 390px, compact
 * checkpoint rows / OK-NG targets, manual-entry reason only in manual
 * mode, compact grades empty state + red Grade C, summary Review &
 * submit disabled while missing items block submit. No bulk marking.
 */
import * as fs from 'fs';
import * as path from 'path';
import { shouldShowManualReason } from '../src/lib/barcodes';
import { hardMissingItems, missingItems } from '../src/lib/completeness';
import { GRADE_COLORS } from '../src/lib/grades';
import { C } from '../src/theme';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
// English wording lives in the i18n fragments; screens use t('key').
const i18nEn = ['src/i18n/fragments/core.ts', 'src/i18n/fragments/flow.ts',
  'src/i18n/fragments/qms.ts', 'src/i18n/fragments/sqm.ts',
  'src/i18n/locales/en.ts'].map(read).join('\n');

describe('duplicate headings removed, chips kept', () => {
  it('checklist: no "Checkpoints" body heading, progress chip stays', () => {
    const s = read('app/checklist.tsx');
    expect(s).not.toContain("t('checklist.title')");
    expect(s).toContain("t('checklist.done'");
    expect(s).toContain('<ProgressBar');
  });
  it('grades: "Surface grade references" not repeated in body', () => {
    const s = read('app/grades.tsx');
    expect(s).not.toContain('>Surface grade references<');
    expect(s).toContain("t('grades.subtitle')");
    expect(i18nEn).toContain('"grades.subtitle": "Official A / B / C reference standards"');
    expect(s).toContain("t('grades.referenceOnlyNote')");
    expect(i18nEn).toContain('"grades.referenceOnlyNote": "Reference only — backend decides final inspection status."');
  });
  it('summary: no "Summary" body heading, status chip row stays', () => {
    const s = read('app/summary.tsx');
    expect(s).not.toContain('>Summary<');
    expect(s).toContain('<StatusPill');
    expect(s).toContain("'DRAFT'");
  });
  it('barcode verify/photos: headings not duplicated under nav title', () => {
    expect(read('app/barcode-verify.tsx')).not.toContain('>Verify barcodes<');
    expect(read('app/barcode-photos.tsx')).not.toContain('>Barcode photos<');
  });
});

describe('checklist footer + compact rows', () => {
  it('Next pending compact/shrinkable, Save flexes with minWidth 0', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('flexShrink: 1');
    expect(s).toContain("flex: 1, minWidth: 0");
    expect(s).toContain("t('checklist.nextPending')");
    expect(s).toContain("t('checklist.saveContinue'");
    expect(s).not.toMatch(/mark all/i);
  });
  it('row padding/font reduced; OK/NG row targets stay >= 44px', () => {
    const s = read('app/checklist.tsx');
    expect(s).toContain('paddingVertical: 8, paddingHorizontal: 10');
    expect(s).toContain('fontSize: 14');
    const okng = read('src/components/okng.tsx');
    expect(okng).toContain('row ? 52'); // height
    expect(okng).toContain('width: row ? 60');
    expect(okng).toContain('okNgSelectionStyle'); // solid selected states
  });
});

describe('manual-entry reason only in manual mode', () => {
  it('visibility helper: hidden until manual mode', () => {
    expect(shouldShowManualReason(false)).toBe(false);
    expect(shouldShowManualReason(true)).toBe(true);
  });
  it('barcode step renders reason field only for a pending manual code', () => {
    const s = read('app/barcode/[step].tsx');
    // Not passed unconditionally into the scanner heading area.
    expect(s).not.toContain('belowHeading');
    expect(s).toContain('manualEntryNeedsReason');
    expect(s).toContain('setPendingManual(v.value)');
    const gate = s.indexOf('{pendingManual ? (');
    const field = s.indexOf("t('barcode.reasonA11y')");
    expect(i18nEn).toContain('"barcode.reasonA11y": "Manual-entry reason (required)"');
    expect(gate).toBeGreaterThan(-1);
    expect(field).toBeGreaterThan(gate); // field inside the manual-only card
    expect(s).toContain("disabled={!reason.trim()}");
    expect(s).toContain("t('barcode.saveManual')");
    expect(i18nEn).toContain('"barcode.saveManual": "Save manual code"');
  });
});

describe('grades empty state + Grade C red + segmented track', () => {
  it('balanced dashed gallery, segmented pill track', () => {
    const s = read('app/grades.tsx');
    expect(s).toContain("t('grades.photoSlot', { slot })");
    expect(i18nEn).toContain('"grades.photoSlot": "Photo slot {slot}"');
    expect(s).toContain("borderStyle: 'dashed'");
    expect(s).toContain('minHeight: 36, borderRadius: 9');
    expect(s).not.toContain('height: 72');
    expect(s).not.toContain('<EmptyState');
  });
  it('Grade C is red #FF3B30, distinct from amber B', () => {
    expect(GRADE_COLORS.C).toBe('#FF3B30');
    expect(GRADE_COLORS.C).not.toBe(GRADE_COLORS.B);
  });
});

describe('summary Review & submit disabled state', () => {
  it('button disabled while submit blockers remain, with hint', () => {
    const s = read('app/summary.tsx');
    expect(s).toContain('submitBlocked: submitBlockers.length > 0');
    expect(s).toContain("title={t('summary.reviewSubmit')}");
    expect(i18nEn).toContain('"summary.reviewSubmit": "Review & submit"');
    expect(s).toContain('disabled={submitBlocked}');
    expect(s).toContain("t('summary.tapFixNote')");
    expect(i18nEn).toContain('"summary.tapFixNote": "Tap any “Fix ›” row above to complete before submit."');
  });
  it('sync-resolvable items do not block (offline-complete can queue)', () => {
    const s = read('app/summary.tsx');
    // Shared hard-gate classification in completeness.ts (a
    // never-captured photo_required photo blocks; captured-not-
    // uploaded is sync-resolvable and does not).
    expect(s).toContain('hardMissingItems(draft)');
    // Logic check against the real completeness source: an otherwise
    // complete offline draft only misses the server-creation item.
    const photo = (t: string) => ({ uri: `file://${t}.jpg`, photo_type: t, serverPhotoId: 'p1' });
    const draft: any = {
      machine: {}, part: {}, revision: {}, batchLot: 'L1', gradeId: 'g1',
      barcodes: ['INTERNAL', 'EXTERNAL', 'BIN_CARD'].map((t) => ({ barcode_type: t, value: 'ABC12345', scan_source: 'SCAN' })),
      checkpoints: [], results: {},
      photoUris: [photo('BARCODE_INTERNAL'), photo('BARCODE_EXTERNAL'), photo('BARCODE_BIN_CARD')],
    };
    expect(missingItems(draft)).toEqual(['Not created on server yet (offline)']);
    // Sync-resolvable only: nothing hard blocks this offline draft.
    expect(hardMissingItems(draft)).toEqual([]);
    const incomplete = { ...draft, serverId: 's1', gradeId: undefined };
    expect(missingItems(incomplete)).toContain('Surface grade not selected');
    expect(hardMissingItems(incomplete)).toContain('Surface grade not selected');
    // photo_required checkpoint: never captured = hard block;
    // captured locally, awaiting upload = sync-resolvable.
    const photoReq = { ...draft, serverId: 's1',
      checkpoints: [{ checkpoint_id: 'c1', code: 'CP-01', is_enabled: true,
        is_required: true, photo_required: true }],
      results: { c1: { result_value: 'OK' } } };
    expect(hardMissingItems(photoReq).some(
      (m: string) => m.includes('(capture in checkpoint detail)'))).toBe(true);
    const captured = { ...photoReq, photoUris: [...photoReq.photoUris,
      { uri: 'file://cp1.jpg', photo_type: 'CHECKPOINT', checkpoint_id: 'c1' }] };
    expect(missingItems(captured).some(
      (m: string) => m.includes('photo not uploaded yet'))).toBe(true);
    expect(hardMissingItems(captured)).toEqual([]);
  });
  it('machine/value rows wrap cleanly with smaller value font', () => {
    const s = read('app/summary.tsx');
    expect(s).toContain("alignItems: 'flex-start'");
    expect(s).toContain('fontSize: 14, lineHeight: 19, flex: 1');
  });
});
