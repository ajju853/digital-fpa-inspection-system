import * as fs from 'fs';
import * as path from 'path';
import { formatCheckpointRow } from '../src/lib/checkpointLabel';
import { DAYLIGHT, OBSIDIAN, statusBg, statusColor, statusLabel, statusTextColor } from '../src/theme';

describe('formatCheckpointRow', () => {
  it('strips duplicate code + [UNAPPROVED] (the CP-01 double-code bug)', () => {
    expect(formatCheckpointRow('CP-01', 'DEMO Checkpoint CP-01 [UNAPPROVED]'))
      .toEqual({ code: 'CP-01', title: 'DEMO Checkpoint', isUnapproved: true });
    expect(formatCheckpointRow('CP-02', 'DEMO Checkpoint CP-02 [UNAPPROVED]'))
      .toEqual({ code: 'CP-02', title: 'DEMO Checkpoint', isUnapproved: true });
  });
  it('strips leading "CP-01 —" prefix and trailing "- CP-01" suffix', () => {
    expect(formatCheckpointRow('CP-01', 'CP-01 — Surface finish').title).toBe('Surface finish');
    expect(formatCheckpointRow('CP-01', 'Surface finish - CP-01').title).toBe('Surface finish');
    expect(formatCheckpointRow('CP-01', 'CP-01 — DEMO Checkpoint CP-01 [UNAPPROVED]'))
      .toEqual({ code: 'CP-01', title: 'DEMO Checkpoint', isUnapproved: true });
  });
  it('approved labels pass through untouched, isUnapproved false', () => {
    expect(formatCheckpointRow('CP-03', 'Weld bead uniformity'))
      .toEqual({ code: 'CP-03', title: 'Weld bead uniformity', isUnapproved: false });
  });
  it('empty-label fallback never returns blank title', () => {
    expect(formatCheckpointRow('CP-01', '[UNAPPROVED]').title).toBe('CP-01');
    expect(formatCheckpointRow('CP-01', 'CP-01 [UNAPPROVED]').title).toBe('CP-01');
    expect(formatCheckpointRow('CP-01', '').title).toBe('CP-01');
    expect(formatCheckpointRow('CP-01', '[UNAPPROVED]').isUnapproved).toBe(true);
  });
  it('does not strip a different checkpoint code inside the label', () => {
    expect(formatCheckpointRow('CP-01', 'Compare with CP-02 reference').title)
      .toBe('Compare with CP-02 reference');
  });
});

describe('NOT_CHECKED status tokens', () => {
  it("statusLabel('NOT_CHECKED') === 'Not checked'", () => {
    expect(statusLabel('NOT_CHECKED')).toBe('Not checked');
  });
  it('neutral slate/muted in both themes, never amber/green/red', () => {
    expect(statusColor('NOT_CHECKED', 'daylight')).toBe(DAYLIGHT.slate);
    expect(statusBg('NOT_CHECKED', 'daylight')).toBe(DAYLIGHT.slateBg);
    expect(statusTextColor('NOT_CHECKED', 'daylight')).toBe(DAYLIGHT.muted);
    expect(statusColor('NOT_CHECKED', 'obsidian')).toBe(OBSIDIAN.slate);
    expect(statusBg('NOT_CHECKED', 'obsidian')).toBe(OBSIDIAN.slateBg);
    expect(statusBg('NOT_CHECKED', 'daylight')).not.toBe(DAYLIGHT.amberBg);
  });
});

describe('detail checkpoints polish wiring', () => {
  const detail = fs.readFileSync(path.join(__dirname, '..', 'app', 'detail', '[id].tsx'), 'utf8');
  const ui = fs.readFileSync(path.join(__dirname, '..', 'src', 'components', 'ui.tsx'), 'utf8');
  const flow = fs.readFileSync(path.join(__dirname, '..', 'src/i18n/fragments/flow.ts'), 'utf8');
  it('uses parser, NOT_CHECKED pill, filters and progress from API counts', () => {
    expect(detail).toContain('formatCheckpointRow(item.code, item.label)');
    expect(detail).toContain("status={item.result_value || 'NOT_CHECKED'}");
    expect(detail).toContain("t('detail.checkedCount', { checked: checkedCount, total: enabled.length })");
    expect(flow).toContain('{checked} / {total} checked');
    expect(detail).toContain("t('detail.criteriaUnapproved')");
    expect(flow).toContain('Criteria unapproved');
    expect(detail).toContain("t('detail.amberTagNote')");
    expect(flow).toContain('Amber tag marks criteria awaiting QE/QM approval.');
    expect(detail).toContain("t('detail.noNgCheckpoints')");
    expect(flow).toContain('No NG checkpoints');
    expect(detail).not.toContain('{item.code} — {item.label}');
  });
  it('StatusPill carries 1px tinted border', () => {
    expect(ui).toContain('statusPillBorder(status, mode === \'daylight\')');
    expect(ui).toContain("'#BBF7D0'");
    expect(ui).toContain("'#FECACA'");
    expect(ui).toContain("'#FCD34D'");
    expect(ui).toContain("'#D5DBD3'");
  });
});
