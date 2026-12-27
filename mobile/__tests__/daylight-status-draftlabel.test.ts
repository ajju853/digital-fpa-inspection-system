import * as fs from 'fs';
import * as path from 'path';
import { DAYLIGHT, statusBg, statusColor, statusTextColor } from '../src/theme';
import { cleanMachineName, compactDraftLabel, draftLabel } from '../src/lib/draftLabel';
import { formatDateShortIST } from '../src/lib/dates';

describe('Daylight status pills (PENDING/SUBMITTED amber, never slate)', () => {
  it('PENDING daylight returns amber tokens', () => {
    expect(statusColor('PENDING', 'daylight')).toBe(DAYLIGHT.amber);
    expect(statusTextColor('PENDING', 'daylight')).toBe(DAYLIGHT.amberDark);
    expect(statusBg('PENDING', 'daylight')).toBe(DAYLIGHT.amberBg);
  });
  it('SUBMITTED daylight returns amber tokens', () => {
    expect(statusColor('SUBMITTED', 'daylight')).toBe(DAYLIGHT.amber);
    expect(statusBg('SUBMITTED', 'daylight')).toBe(DAYLIGHT.amberBg);
  });
  it('DRAFT stays neutral grey, APPROVED green tint, REJECTED red tint in daylight', () => {
    expect(statusBg('DRAFT', 'daylight')).toBe(DAYLIGHT.slateBg);
    expect(statusBg('APPROVED', 'daylight')).toBe(DAYLIGHT.okBg);
    expect(statusBg('REJECTED', 'daylight')).toBe(DAYLIGHT.ngBg);
    expect(statusBg('PENDING', 'daylight')).not.toBe(DAYLIGHT.slateBg);
  });
  it('StatusPill passes active theme mode from useTheme', () => {
    const ui = fs.readFileSync(path.join(__dirname, '..', 'src', 'components', 'ui.tsx'), 'utf8');
    expect(ui).toContain("import { useTheme } from '../lib/themeContext'");
    expect(ui).toContain('const { mode } = useTheme();');
    expect(ui).toContain('statusColor(status, mode)');
    expect(ui).toContain('statusBg(status, mode)');
    expect(ui).toContain('statusTextColor(status, mode)');
    expect(ui).toContain('maxFontSizeMultiplier={1.25}');
  });
});

describe('compactDraftLabel strips plant placeholder', () => {
  it('prefers machine code + part', () => {
    expect(compactDraftLabel({ machine: { code: 'ASM-01', name: 'ASM Machine 01 [PLANT TO CONFIRM NAME]' }, part: { part_number: 'DEMO-PN-0006' } }))
      .toBe('ASM-01 · DEMO-PN-0006');
    expect(compactDraftLabel({ machine: { code: 'MLD-02', name: 'MLD Machine 02 [PLANT TO CONFIRM NAME]' }, part_number: 'DEMO-PN-0078' }))
      .toBe('MLD-02 · DEMO-PN-0078');
  });
  it('falls back to cleaned name, never placeholder or UUID', () => {
    expect(cleanMachineName('FWL Machine 01 [PLANT TO CONFIRM NAME]')).toBe('FWL Machine 01');
    expect(compactDraftLabel({ machine_name: 'FWL Machine 01 [PLANT TO CONFIRM NAME]', part_number: 'DEMO-PN-0099' }))
      .toBe('FWL Machine 01 · DEMO-PN-0099');
    expect(draftLabel({ machine_name: 'ASM Machine 01 [PLANT TO CONFIRM NAME]', part_number: 'DEMO-PN-0006' }))
      .toBe('ASM Machine 01 · DEMO-PN-0006');
    expect(draftLabel({ machine: { code: 'ASM-01' }, part_number: 'DEMO-PN-0006' }, true))
      .toBe('ASM-01 · DEMO-PN-0006');
  });
});

describe('formatDateShortIST', () => {
  it('compact IST date, empty for invalid', () => {
    expect(formatDateShortIST('2026-12-27T10:00:00Z')).toBe('27 Dec');
    expect(formatDateShortIST(null)).toBe('');
    expect(formatDateShortIST('garbage')).toBe('');
  });
});
