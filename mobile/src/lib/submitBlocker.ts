/** Direct fix action for the first submit blocker — a disabled Submit
 * button must never be a dead end; the footer offers the exact screen
 * that resolves the blocker. */
export interface BlockerAction { title: string; route: string; icon: string }
export function blockerAction(photoMissingTitles: string[], missing: string[]): BlockerAction | null {
  if (photoMissingTitles.length)
    return { title: 'Capture barcode photos', route: '/barcode-photos', icon: 'barcode' };
  const m = missing[0];
  if (!m) return null;
  if (/surface grade/i.test(m)) return { title: 'Select surface grade', route: '/grades', icon: 'grade' };
  if (/checkpoint|remark|gauge/i.test(m)) return { title: 'Complete checklist', route: '/checklist', icon: 'template' };
  if (/barcode|manual-entry reason/i.test(m)) return { title: 'Fix barcodes', route: '/barcode-verify', icon: 'barcode' };
  if (/evidence photo/i.test(m)) return { title: 'Capture evidence photo', route: '/camera', icon: 'camera' };
  if (/machine/i.test(m)) return { title: 'Select machine', route: '/machines', icon: 'inspections' };
  if (/part|batch|lot/i.test(m)) return { title: 'Complete part info', route: '/part-info', icon: 'inspections' };
  return { title: 'Back to summary', route: '/summary', icon: 'arrowLeft' };
}
