import { describe, expect, it } from 'vitest';
import {
  cleanMachineDisplayName, cleanPartDisplayName, formatCheckpointRow, formatRevisionLabel,
} from './displayLabels';
import appSrc from './App.tsx?raw';
import machinesSrc from './pages/Machines.tsx?raw';
import detailSrc from './pages/InspectionDetail.tsx?raw';
import cmdSrc from './CommandSearch.tsx?raw';
import templatesSrc from './pages/Templates.tsx?raw';

describe('cleanMachineDisplayName', () => {
  it('strips the plant placeholder and flags it', () => {
    expect(cleanMachineDisplayName('Moulding Machine 1 [PLANT TO CONFIRM NAME]'))
      .toEqual({ name: 'Moulding Machine 1', needsConfirm: true });
    expect(cleanMachineDisplayName('Press 4')).toEqual({ name: 'Press 4', needsConfirm: false });
  });
  it('never renders blank', () => {
    expect(cleanMachineDisplayName('[PLANT TO CONFIRM NAME]', 'MLD-01').name).toBe('MLD-01');
    expect(cleanMachineDisplayName('').name).not.toBe('');
    expect(cleanMachineDisplayName(null).name).not.toBe('');
    expect(cleanMachineDisplayName(undefined).needsConfirm).toBe(false);
  });
});

describe('cleanPartDisplayName', () => {
  it('strips the unapproved demo tag and flags it', () => {
    expect(cleanPartDisplayName('Demo Cover [UNAPPROVED - synthetic demo data]'))
      .toEqual({ name: 'Demo Cover', isUnapproved: true });
    expect(cleanPartDisplayName('Cover')).toEqual({ name: 'Cover', isUnapproved: false });
  });
  it('never renders blank', () => {
    expect(cleanPartDisplayName('[UNAPPROVED - synthetic demo data]').name).toBe('—');
    expect(cleanPartDisplayName(null).name).toBe('—');
  });
});

describe('formatCheckpointRow', () => {
  it('strips [UNAPPROVED] and the duplicate code', () => {
    expect(formatCheckpointRow('CP-01', 'DEMO Checkpoint CP-01 [UNAPPROVED]'))
      .toEqual({ code: 'CP-01', title: 'DEMO Checkpoint', isUnapproved: true });
  });
  it('keeps approved labels intact', () => {
    expect(formatCheckpointRow('CP-02', 'Surface finish'))
      .toEqual({ code: 'CP-02', title: 'Surface finish', isUnapproved: false });
  });
  it('never renders a blank title', () => {
    expect(formatCheckpointRow('CP-03', '[UNAPPROVED]').title).toBe('CP-03');
    expect(formatCheckpointRow('', '').title).toBe('Checkpoint');
    expect(formatCheckpointRow(null, null).title).toBe('Checkpoint');
  });
});

describe('formatRevisionLabel', () => {
  it('never duplicates the Rev prefix (seed revision_code is "Rev A")', () => {
    expect(formatRevisionLabel('Rev A')).toBe('Rev A');
    expect(formatRevisionLabel('rev B')).toBe('rev B');
    expect(formatRevisionLabel('A')).toBe('Rev A');
    expect(formatRevisionLabel('  A  ')).toBe('Rev A');
  });
  it('is empty-safe', () => {
    expect(formatRevisionLabel('')).toBe('—');
    expect(formatRevisionLabel('   ')).toBe('—');
    expect(formatRevisionLabel(null)).toBe('—');
    expect(formatRevisionLabel(undefined)).toBe('—');
  });
});

describe('placeholder leaks are cleaned at the verified sites', () => {
  it('Machines / InspectionDetail / CommandSearch use the helpers', () => {
    expect(machinesSrc).toContain('cleanMachineDisplayName');
    expect(detailSrc).toContain('cleanMachineDisplayName');
    expect(detailSrc).toContain('cleanPartDisplayName');
    expect(detailSrc).toContain('formatCheckpointRow');
    expect(cmdSrc).toContain('cleanMachineDisplayName');
    // Raw name/label renders that leaked the brackets are gone.
    expect(machinesSrc).not.toContain('title={m.name}>{m.name}');
    expect(detailSrc).not.toContain('{c.label ?? c.code}');
    expect(cmdSrc).not.toContain('sub: [m.name,');
  });
  it('QE template editor keeps the raw label for configuration', () => {
    expect(templatesSrc).not.toContain('displayLabels');
    expect(templatesSrc).toContain('value={c.label}');
  });
});

describe('App shell fixes', () => {
  it('/notifications is Guard-wrapped (must_change_password) for all roles', () => {
    const line = appSrc.split('\n').find((l) => l.includes('path="/notifications"')) ?? '';
    expect(line).toContain('<Shell><Guard allow={() => true}><Notifications /></Guard></Shell>');
  });
  it('no hardcoded stale counts in shell subtitles', () => {
    expect(appSrc).not.toContain('41 stations');
    expect(appSrc).not.toContain('20-checkpoint');
  });
  it('sign-out confirm locks body scroll like the other modals', () => {
    expect(appSrc).toContain('if (!confirmSignOut) return;');
    expect(appSrc).toContain("document.body.style.overflow = 'hidden';");
  });
});
