/** GRN receive industrial polish: visible inputs, clean part names,
 * keyboard-safe sticky footer. API/RBAC/idempotency untouched. */
import * as fs from 'fs';
import * as path from 'path';
import { cleanPartDisplayName } from '../src/lib/parts';

const read = (p: string) => fs.readFileSync(
  path.join(__dirname, '..', p), 'utf8').replace(/\r\n/g, '\n');

describe('GRN receive polish', () => {
  const grn = read('app/grn-receive.tsx');
  const ui = read('src/components/ui.tsx');

  it('cleanPartDisplayName strips raw UNAPPROVED demo tag', () => {
    const clean = cleanPartDisplayName(
      'DEMO Part 1 [UNAPPROVED - synthetic demo data]');
    expect(clean.name).toBe('DEMO Part 1');
    expect(clean.isUnapproved).toBe(true);
    expect(grn).toContain('cleanPartDisplayName(p.name)');
    expect(grn).toContain("t('partInfo.unapproved')");
    expect(grn).not.toContain('[UNAPPROVED');
  });

  it('Field inputs are visible in Daylight and Obsidian', () => {
    expect(ui).toContain('backgroundColor: C.inputBg');
    expect(ui).toContain('borderColor: C.border');
    expect(ui).toContain('inputFocused: { borderColor: C.text');
    expect(ui).not.toContain('backgroundColor: C.nested, borderWidth: 1.5, borderColor: C.nested');
    expect(grn).toContain('WEB_NO_OUTLINE');
    expect(grn).toContain('backgroundColor: C.inputBg');
  });

  it('keyboard safety + sticky summary footer', () => {
    expect(grn).toContain('KeyboardAvoidingView');
    expect(grn).toContain('keyboardBehavior(Platform.OS)');
    expect(grn).toContain('keyboardShouldPersistTaps="handled"');
    expect(grn).toContain('keyboardDismissMode="on-drag"');
    expect(grn).toContain('<StickyFooter>');
    expect(grn).toContain("t('grn.pendingIqc')");
  });

  it('3-card structure, collapse, chips, blocked banner kept', () => {
    expect(grn).toContain("t('grn.iqcHold')");
    expect(grn).toContain('setSupplierOpen(false)');
    expect(grn).toContain("t('grn.change')");
    expect(grn).toContain('flexWrap: \'wrap\'');
    expect(grn).toContain("t('grn.blockedBanner')");
    expect(grn).toContain("t('grn.showing'");
  });

  it('API payload, RBAC and idempotency unchanged', () => {
    expect(grn).toContain('canReceiveGrn(user)');
    expect(grn).toContain('receivingBlocked(supplier)');
    // Stable per-payload idempotency id (retry replays, no duplicate GRN).
    expect(grn).toContain('client_event_id: grnEventRef.current.id');
    expect(grn).toContain('part_revision_id: currentRevision(part)?.id');
    expect(grn).toContain('grnFormValid(form)');
  });
});
