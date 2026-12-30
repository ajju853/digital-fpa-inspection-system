/** UAT6 polish: containment hold cards + IQC pending lots.
 * Source-shape assertions (same style as containment.test.ts) plus
 * the real cleanPartDisplayName helper. No API/RBAC change. */
import * as fs from 'fs';
import * as path from 'path';
import { cleanPartDisplayName } from '../src/lib/parts';

const root = path.join(__dirname, '..');
const read = (p: string) => fs.readFileSync(path.join(root, p), 'utf8');
const containment = read('app/containment.tsx');
const iqc = read('app/iqc.tsx');
const i18n = [
  'src/i18n/fragments/qms.ts', 'src/i18n/fragments/sqm.ts',
  'src/i18n/fragments/flow.ts', 'src/i18n/locales/en.ts',
].map(read).join('\n');

describe('UAT6 containment hold cards', () => {
  it('lock icon tile: amber PARTIAL_RELEASE, red HOLD, no xCircle', () => {
    expect(containment).not.toContain('xCircle');
    expect(containment).toContain("=== 'PARTIAL_RELEASE'");
    expect(containment).toContain(
      'backgroundColor: partial ? C.amberBg : C.ngBg');
    expect(containment).toContain(
      'borderColor: partial ? C.amber : C.ng');
    expect(containment).toContain('<Icon name="lock" size={18}');
    expect(containment).toContain(
      'color={partial ? C.amberDark : C.ngDark}');
    // Status pill follows the same tone split.
    expect(containment).toContain(
      'backgroundColor: partial ? C.amberBg : C.ngBg,');
    expect(containment).toContain(
      'color: partial ? C.amberDark : C.ngDark,');
  });

  it('neutral hairline card + 4px left accent', () => {
    expect(containment).toContain('borderColor: C.border, borderWidth: 1,');
    expect(containment).toContain('borderLeftWidth: 4,');
    expect(containment).toContain(
      'borderLeftColor: partial ? C.amber : C.ng');
    // No full red card border anywhere.
    expect(containment).not.toContain('borderColor: C.ng, borderWidth: 1');
  });

  it('machine null falls back to Incoming IQC title + part number', () => {
    expect(containment).toContain(
      "t('iqc.title') + ' · ' + (h.part_number ?? '—')");
    expect(containment).toContain('h.machine_code');
    expect(i18n).toContain('"iqc.title": "Incoming IQC"');
  });

  it('2-col tonal info grid cells', () => {
    expect(containment).toContain('backgroundColor: C.surfaceMuted,');
    expect(containment).toContain(
      "const infoGridRow = (a: React.ReactNode, b: React.ReactNode)");
    expect(containment).toContain(
      "flexDirection: 'row', gap: 8, marginTop: 8");
    expect(containment).toContain(
      "detailRow(t('containment.heldBy'), h.held_by_name ?? '—')");
    expect(containment).toContain(
      "detailRow(t('containment.batchLot'), h.batch_lot)");
  });

  it('qty progress bar remaining/initial with progressbar a11y', () => {
    expect(containment).toContain(
      '(h.qty_remaining / h.qty_initial) * 100');
    expect(containment).toContain('accessibilityRole="progressbar"');
    expect(containment).toContain(
      'accessibilityValue={{ min: 0, max: h.qty_initial,');
    expect(containment).toContain('now: h.qty_remaining }}');
    expect(containment).toContain('width: `${qtyPct}%`');
    expect(containment).toContain(
      'backgroundColor: partial ? C.amber : C.ng');
  });

  it('move panel: bordered input + Cancel|Confirm side by side', () => {
    expect(containment).toContain(
      "import { WEB_NO_OUTLINE } from '../src/lib/layout';");
    expect(containment).toContain(
      'backgroundColor: C.inputBg, borderWidth: 1,');
    expect(containment).toContain('borderColor: C.border, borderRadius: 18');
    expect(containment).toContain('WEB_NO_OUTLINE]} />');
    expect(containment).toContain(
      "flexDirection: 'row', gap: 8, marginTop: S.md");
    const cancel = containment.indexOf("t('common.cancel')");
    const confirm = containment.indexOf("t('containment.moveHold')");
    expect(cancel).toBeGreaterThan(-1);
    expect(confirm).toBeGreaterThan(cancel);
    // Move/create API + RBAC calls untouched.
    expect(containment).toContain(
      'await moveHold(moveTarget.id, moveLocation.trim()');
    expect(containment).toContain('canMoveHold(user)');
    expect(containment).toContain('canReleaseHold(user)');
  });
});

describe('UAT6 IQC pending lots', () => {
  it('header N Pending pill: amber >0, green 0, neutral loading', () => {
    expect(iqc).toContain('right={pendingPill}');
    expect(iqc).toContain('const pendingCount = pending?.length ?? null;');
    expect(iqc).toContain(
      'backgroundColor: pendingCount === null ? C.surfaceMuted');
    expect(iqc).toContain(
      ': pendingCount > 0 ? C.amberBg : C.okBg,');
    expect(iqc).toContain(
      ': pendingCount > 0 ? C.amber : C.ok }');
    // Loading shows a dash, never a fake green zero.
    expect(iqc).toContain("count: pendingCount === null ? '—' : pendingCount");
    expect(iqc).toContain("t('offline.pendingCount'");
    expect(i18n).toContain("'offline.pendingCount': '{count} pending'");
  });

  it('cleanPartDisplayName strips the tag, flag stays honest', () => {
    const clean = cleanPartDisplayName(
      'Bracket [UNAPPROVED - synthetic demo data]');
    expect(clean).toEqual({ name: 'Bracket', isUnapproved: true });
    expect(cleanPartDisplayName('Bracket'))
      .toEqual({ name: 'Bracket', isUnapproved: false });
    expect(cleanPartDisplayName(null))
      .toEqual({ name: '', isUnapproved: false });
  });

  it('amber Unapproved pill in list card and detail header', () => {
    expect(iqc).toContain(
      "import { cleanPartDisplayName } from '../src/lib/parts';");
    expect(iqc).toContain('cleanPartDisplayName(b.part_name)');
    expect(iqc).toContain('{clean.isUnapproved ? unapprovedPill : null}');
    expect(iqc).toContain("t('partInfo.unapproved')");
    expect(i18n).toContain('"partInfo.unapproved": "Unapproved"');
    // Shared identity rows render in both places.
    expect(iqc).toContain('{lotIdentity(b)}');
    expect(iqc).toContain('{lotIdentity(batch)}');
    // Raw part_name never renders directly any more.
    expect(iqc).not.toContain('{b.part_name}');
    expect(iqc).not.toContain('{batch.part_name}');
  });

  it('card rows: mono lot + PENDING IQC, part + clean name, supplier', () => {
    expect(iqc).toContain('fontFamily: FONT.monoSemibold,');
    expect(iqc).toContain('{b.internal_lot_code}');
    expect(iqc).toContain("{t('status.PENDING') + ' IQC'}");
    expect(i18n).toContain("'status.PENDING': 'Pending'");
    expect(iqc).toContain('{b.part_number ?? \'—\'}');
    expect(iqc).toContain('{clean.name}');
    expect(iqc).toContain("{b.supplier_name ?? '—'}");
  });

  it('row4 chips qty / priority mode / COA checkCircle, footer Start IQC', () => {
    expect(iqc).toContain('{lotChips(b)}');
    expect(iqc).toContain("chip(`${b.qty_received} ${b.unit}`, 'neutral')");
    expect(iqc).toContain('chip(modeLabel(b.inspection_mode),');
    expect(iqc).toContain(
      "b.inspection_mode === 'TIGHTENED' ? 'amber' : 'neutral'");
    expect(iqc).toContain(
      "chip(t('iqc.coaAttached'), 'ok', 'checkCircle')");
    expect(iqc).toContain(
      "chip(t('iqc.coaMissing'), 'amber', 'alertTriangle')");
    expect(iqc).toContain("t('changeover.start') + ' IQC'");
    // E2E segregation: own-received lot shows notice, not Start.
    expect(iqc).toContain("ownLot ? t('iqc.ownReceivedLot')");
    expect(i18n).toContain("'changeover.start': 'Start'");
    expect(iqc).toContain('<Icon name="arrowRight" size={15}');
    expect(iqc).toContain('borderTopWidth: 1, borderTopColor: C.border');
    // Inspection flow untouched.
    expect(iqc).toContain('onPress={ownLot ? undefined');
    expect(iqc).toContain(': () => pickBatch(b)}');
    expect(iqc).toContain('canInspectIqc(user)');
  });

  it('SVG icons only, no emoji, theme tokens (Daylight + Obsidian)', () => {
    const emoji = /\p{Extended_Pictographic}/u;
    expect(emoji.test(containment)).toBe(false);
    expect(emoji.test(iqc)).toBe(false);
    // No hardcoded hex colours — C.* tokens flip with the theme.
    expect(containment).not.toMatch(/#[0-9A-Fa-f]{6}\b/);
    expect(iqc).not.toMatch(/#[0-9A-Fa-f]{6}\b/);
    expect(iqc).not.toContain("'#fff'");
    expect(containment).toContain('includeFontPadding: false');
    expect(iqc).toContain('includeFontPadding: false');
  });
});
