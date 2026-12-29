/** Inspection summary polish (2026-12-28): false "Done" on empty
 * checkpoints, clean machine/revision labels, Auto inspection no.,
 * hero ready progress, collapsible missing bar, tappable Fix › rows,
 * sticky submit footer. Source-asserted like the other polish suites. */
import { readFileSync } from 'fs';
import { join } from 'path';

const root = join(__dirname, '..');
const read = (p: string) => readFileSync(join(root, p), 'utf8');
// English wording now lives in the i18n fragments/locales; screens
// reference it via t('key'). Assert both so neither can drift alone.
const i18nEn = ['src/i18n/fragments/core.ts', 'src/i18n/fragments/flow.ts',
  'src/i18n/fragments/qms.ts', 'src/i18n/fragments/sqm.ts',
  'src/i18n/locales/en.ts'].map(read).join('\n');
const s = read('app/summary.tsx');

describe('summary false Done bug', () => {
  it('0 checkpoints loaded is never Done', () => {
    expect(s).toContain('const hasCheckpoints = draft.checkpoints.length > 0');
    expect(s).toContain('done: hasCheckpoints && pending === 0');
    expect(s).not.toContain('done: pending === 0');
    expect(s).toContain("t('summary.noCheckpointsLoaded')");
    expect(i18nEn).toContain('"summary.noCheckpointsLoaded": "No checkpoints loaded yet"');
  });
});

describe('summary clean labels + Auto inspection no.', () => {
  it('machine name cleaned on hero and row, revision label deduped', () => {
    expect(s).toContain("import { cleanMachineDisplayName } from '../src/lib/machines'");
    expect(s).toContain('cleanMachineDisplayName(draft.machine?.name)');
    expect(s).toContain("import { formatRevisionLabel } from '../src/lib/parts'");
    expect(s).toContain('formatRevisionLabel(draft.revision?.revision_code)');
    expect(s).not.toContain('Rev ${draft.revision');
  });
  it('inspection no. is neutral Auto, assigned on submit', () => {
    expect(s).toContain("t('summary.assignedOnSubmit')");
    expect(i18nEn).toContain('"summary.assignedOnSubmit": "Assigned on submit"');
    expect(s).toContain('auto: !server?.inspection_number');
    expect(s).toContain("item.auto ? t('summary.auto')");
    expect(i18nEn).toContain('"summary.auto": "Auto"');
    expect(s).toContain('item.auto ? C.slateBg');
  });
});

describe('summary hero progress + collapsible missing', () => {
  it('ready count excludes Inspection no. row', () => {
    // Excluded by stable row id, never by localized label text.
    expect(s).toContain("checklist.filter((item) => item.id !== 'inspectionNo')");
    expect(s).toContain("label: t('summary.inspectionNo')");
    expect(i18nEn).toContain('"summary.inspectionNo": "Inspection no."');
    expect(s).toContain("t('summary.readyCount', { ready: readyCount, required: requiredCount })");
    expect(i18nEn).toContain('"summary.readyCount": "{ready} / {required} ready"');
    expect(s).toContain("backgroundColor: 'rgba(18,20,18,0.14)'");
  });
  it('missing bar collapsed by default with Details toggle + exact bullets', () => {
    expect(s).toContain('const [missingOpen, setMissingOpen] = useState(false)');
    expect(s).toContain("'summary.itemsMissingOne'");
    expect(s).toContain("'summary.itemsMissingMany'");
    expect(i18nEn).toContain('"summary.itemsMissingOne": "{count} item missing before submit"');
    expect(i18nEn).toContain('"summary.itemsMissingMany": "{count} items missing before submit"');
    expect(s).toContain('missingOpen ? missing.map');
    expect(s).toContain("t('summary.everythingComplete')");
    expect(i18nEn).toContain('"summary.everythingComplete": "Everything complete — ready to submit"');
  });
});

describe('summary Fix rows + sticky footer', () => {
  it('every incomplete row routes to its fixing screen', () => {
    for (const href of ["href: '/part-info'", "href: '/barcode/1'", "href: '/barcode-photos'",
      "href: '/checklist'", "href: '/grades'", "href: '/camera'"]) {
      expect(s).toContain(href);
    }
    expect(s).toContain("t('summary.fix')");
    expect(i18nEn).toContain('"summary.fix": "Fix ›"');
    expect(s).toContain('router.push(item.href');
  });
  it('redundant stacked fallback buttons removed', () => {
    expect(s).not.toContain('Back to checklist');
    expect(s).not.toContain("t('checkpoint.backToChecklist')");
    expect(s).not.toContain('Select surface grade');
    expect(s).not.toContain("t('grades.selectGradeTitle')");
    expect(s).not.toContain('Capture missing barcode photos');
    expect(s).not.toContain('Capture more photos');
  });
  it('Review & submit + camera shortcut live in StickyFooter', () => {
    expect(s).toContain('<StickyFooter>');
    expect(s).toContain("title={t('summary.reviewSubmit')}");
    expect(i18nEn).toContain('"summary.reviewSubmit": "Review & submit"');
    expect(s).toContain('disabled={submitBlocked}');
    expect(s).toContain("accessibilityLabel={t('camera.capture')}");
    expect(i18nEn).toContain("'camera.capture': 'Capture photo'");
    expect(s).toContain("t('summary.tapFixNote')");
    expect(i18nEn).toContain('"summary.tapFixNote": "Tap any “Fix ›” row above to complete before submit."');
  });
  it('preserve: missingItems, submitBlockers, barcodePhotoStatus, queued banner, server lookup', () => {
    expect(s).toContain('missingItems(draft)');
    // Hard gate shared with submit.tsx: sync-resolvable items aside,
    // a never-captured photo_required photo still blocks.
    expect(s).toContain('const submitBlockers = hardMissingItems(draft)');
    expect(s).toContain('barcodePhotoStatus(draft.photoUris)');
    expect(s).toContain("t('summary.queuedNote')");
    expect(i18nEn).toContain('"summary.queuedNote": "Queued for sync — NOT approved until server confirms."');
    expect(s).toContain('api<Inspection>(`/inspections/${draft.serverId}`)');
  });
});
