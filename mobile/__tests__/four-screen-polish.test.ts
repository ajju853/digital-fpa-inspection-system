/** 4-screen mobile polish (Ajju 2026-12-31): Changeover / Receive
 * GRN / Incoming IQC / Supplier scorecard + shared PrimaryButton
 * and StatusPill. Source assertions + theme/i18n behaviour. */
import * as fs from 'fs';
import * as path from 'path';
import {
  statusBg, statusColor, statusLabel, statusTextColor,
} from '../src/theme';
import { makeTranslator } from '../src/i18n';

const read = (rel: string) => fs.readFileSync(
  path.join(__dirname, '..', rel), 'utf8').replace(/\r\n/g, '\n');
const changeover = read('app/changeover.tsx');
const grn = read('app/grn-receive.tsx');
const iqc = read('app/iqc.tsx');
const scorecard = read('app/supplier-scorecard.tsx');
const ui = read('src/components/ui.tsx');
const qms = read('src/i18n/fragments/qms.ts');
const sqm = read('src/i18n/fragments/sqm.ts');

describe('1. changeover card footer / route chip / header / tabs', () => {
  it('footer space-between, left gap10, right pinned flexShrink 0', () => {
    expect(changeover).toContain("justifyContent: 'space-between', gap: 10,");
    expect(changeover).toContain('alignItems: \'center\', gap: 10,\n                        flexShrink: 1, minWidth: 0');
    expect(changeover).toContain("alignItems: 'center', gap: 2,\n                        flexShrink: 0");
    expect(changeover).not.toContain('alignItems: \'center\', gap: 14, marginTop: 10');
    expect(changeover).toContain("{r.is_open ? t('changeover.resume')");
  });
  it('null from-part reads New setup, never a bare dash', () => {
    expect(changeover).toContain(
      "{r.from_part_number ?? t('changeover.newSetup')}");
    expect(qms).toContain("'changeover.newSetup': 'New setup'");
    expect(qms).toContain("'changeover.newSetup': 'नया सेटअप'");
    expect(qms).toContain("'changeover.newSetup': 'नवीन सेटअप'");
  });
  it('header title Changeover, subtitle 4-eyes, one line', () => {
    expect(qms).toContain("'changeover.title': 'Changeover'");
    expect(qms).toContain(
      "'changeover.subtitle': 'Barcode guard · 4-eyes sign-off'");
    expect(qms).toContain("'changeover.title': 'चेंजओवर'");
    expect(qms).toContain("'changeover.title': 'चेंजओव्हर'");
  });
  it('segmented tabs balanced, label shrinks, touch >= 44', () => {
    expect(changeover).toContain('minWidth: 0, minHeight: 44, borderRadius: 9');
    expect(changeover).toContain('style={{ flexShrink: 1, color: active');
  });
});

describe('2. StatusPill LINE_CLEARED + PrimaryButton 3-slot', () => {
  it('LINE_CLEARED is amber in-progress in both themes, never grey/green', () => {
    for (const mode of ['obsidian', 'daylight'] as const) {
      expect(statusColor('LINE_CLEARED', mode))
        .toBe(statusColor('UNDER_REVIEW', mode));
      expect(statusTextColor('LINE_CLEARED', mode))
        .toBe(statusTextColor('PENDING', mode));
      expect(statusBg('LINE_CLEARED', mode))
        .toBe(statusBg('SUBMITTED', mode));
      expect(statusColor('LINE_CLEARED', mode))
        .not.toBe(statusColor('DRAFT', mode));
      expect(statusColor('LINE_CLEARED', mode))
        .not.toBe(statusColor('APPROVED', mode));
    }
    expect(statusLabel('LINE_CLEARED')).toBe('Line clear · open');
    expect(ui).toContain(
      "code === 'LINE_CLEARED' ? t('changeover.lineClearOpen')");
    expect(qms).toContain(
      "'changeover.lineClearOpen': 'Line clear · open'");
  });
  it('default button: 28px left slot, centred 2-line title, orb right', () => {
    expect(ui).toContain('primaryLeftSlot: { width: 28,');
    expect(ui).toContain('primaryTextFlex: { flex: 1, minWidth: 0 }');
    expect(ui).toContain("justifyContent: 'space-between',");
    expect(ui).toContain('styles.primaryOrb');
    expect(ui).toContain('numberOfLines={2}');
    // Small variant stays centred with no orb slot.
    expect(ui).toContain(
      "primarySmall: { minHeight: 44, paddingHorizontal: S.md, borderRadius: R.pill, justifyContent: 'center' }");
  });
  it('header subtitle is one line beside the right pill', () => {
    expect(ui).toContain(
      '<Text numberOfLines={1} ellipsizeMode="tail" style={styles.headerSubtitle}>');
  });
});

describe('3. receive GRN empty state', () => {
  it('subtitle one-liner beside IQC HOLD', () => {
    expect(sqm).toContain(
      '"grn.subtitle": "Lots stay on hold pending IQC"');
    expect(grn).toContain("label={t('grn.iqcHold')}");
  });
  it('no-suppliers card: headline, 2 steps, refresh, back, strip', () => {
    expect(grn).toContain("t('grn.noSuppliers')");
    expect(grn).toContain("t('grn.noSuppliersHint')");
    expect(grn).toContain(
      "[t('grn.setupStep1'), t('grn.setupStep2')]");
    expect(sqm).toContain('QE/QM adds the supplier on Web → Suppliers / GRN');
    expect(sqm).toContain('Map ASL parts, then refresh here');
    expect(grn).toContain("title={t('grn.refreshSuppliers')}");
    expect(grn).toContain('<GhostButton title={t(\'grn.backHome\')}');
    expect(grn).toContain("router.replace('/(tabs)')");
    expect(grn).toContain("t('grn.receiverOnlyStrip')");
    expect(sqm).toContain(
      'Store Receiver: GRN only · IQC by a different inspector');
    expect(grn).toContain('<RefreshControl refreshing={refreshing}');
    expect(grn).toContain('onRefresh={onRefresh}');
    // Populated form untouched: submit + idempotency payload remain.
    expect(grn).toContain('createGrn({');
    expect(grn).toContain('grnFormValid(form)');
  });
});

describe('4. incoming IQC empty state', () => {
  it('subtitle + All caught up card + refresh + 4-eyes note', () => {
    expect(sqm).toContain('"iqc.subtitle": "Scan lot · inspect · verdict"');
    expect(iqc).toContain("t('iqc.allCaughtUp')");
    expect(sqm).toContain('"iqc.allCaughtUp": "All caught up"');
    expect(iqc).toContain('backgroundColor: C.okBg');
    expect(iqc).toContain("title={t('iqc.refresh')}");
    expect(iqc).toContain("t('iqc.fourEyesNote')");
    expect(iqc).toContain('<RefreshControl refreshing={refreshing}');
    // Populated list / QR untouched.
    expect(iqc).toContain("title={t('iqc.scanTitle')} icon=\"barcode\"");
    expect(iqc).toContain('fetchPendingBatches()');
  });
});

describe('5. supplier scorecard compact empties', () => {
  it('subtitle, no duplicate read-only pill, compact rows, footer', () => {
    expect(sqm).toContain(
      '"scorecard.subtitleDecided": "Decided IQC lots · read-only"');
    expect(scorecard).not.toContain("t('scorecard.readOnlyPill')");
    expect(scorecard).toContain('width: 40, height: 40, borderRadius: 12');
    expect(scorecard).toContain("flexDirection: 'row', alignItems: 'center', gap: 12,");
    expect(scorecard).toContain("t('scorecard.webManageStrip')");
    expect(sqm).toContain(
      'QE/QM manages suppliers & SCARs on the Web Portal');
    expect(scorecard).toContain("title={t('scorecard.refresh')}");
    expect(scorecard).toContain('<RefreshControl refreshing={refreshing}');
    // No Data honesty intact.
    expect(scorecard).toContain("t('scorecard.noDataStrip')");
    expect(scorecard).not.toContain('composite_score');
  });
});

describe('i18n: every new key resolves in en/hi/mr (no raw keys)', () => {
  const keys = [
    'changeover.title', 'changeover.subtitle', 'changeover.newSetup',
    'changeover.lineClearOpen', 'grn.subtitle', 'grn.setupStep1',
    'grn.setupStep2', 'grn.refreshSuppliers', 'grn.backHome',
    'grn.receiverOnlyStrip', 'iqc.subtitle', 'iqc.allCaughtUp',
    'iqc.refresh', 'iqc.fourEyesNote', 'scorecard.subtitleDecided',
    'scorecard.webManageStrip', 'scorecard.refresh',
  ] as const;
  it('hi/mr differ from en and never fall back to the key', () => {
    const en = makeTranslator('en');
    const hi = makeTranslator('hi');
    const mr = makeTranslator('mr');
    for (const k of keys) {
      expect(en(k)).not.toBe(k);
      expect(hi(k)).not.toBe(k);
      expect(mr(k)).not.toBe(k);
      expect(hi(k)).not.toBe(en(k));
      expect(mr(k)).not.toBe(en(k));
    }
  });
});

describe('overflow guards (narrow / HI-MR long labels)', () => {
  it('GRN step-strip label shrinks inside its flex pill', () => {
    expect(grn).toContain('flexShrink: 1, minWidth: 0,');
  });
  it('IQC chips cap at card width; part number truncates, pill stays', () => {
    expect(iqc).toContain("maxWidth: '100%',");
    expect(iqc).toContain(
      'color: C.text, flexShrink: 1,\n            minWidth: 0,');
  });
  it('changeover KPI label wraps inside its column', () => {
    expect(changeover).toContain('color: C.muted, flex: 1, minWidth: 0,');
  });
  it('scorecard tiles/title shrink, tier pill pinned', () => {
    expect(scorecard).toContain('flex: 1, minWidth: 0, borderRadius: 10');
    expect(scorecard).toContain('flexShrink: 0,\n                        borderRadius: 999');
  });
  it('PrimaryButton loading spinner is centred, not left-pinned', () => {
    expect(ui).toContain("loading ? { justifyContent: 'center' } : null");
  });
});
