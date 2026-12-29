import * as fs from 'fs';
import * as path from 'path';
import { cleanMachineDisplayName, machineFpaSummary } from '../src/lib/machines';

const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

describe('cleanMachineDisplayName', () => {
  it('strips [PLANT TO CONFIRM NAME] and flags needsConfirm', () => {
    expect(cleanMachineDisplayName('ASM Machine 01 [PLANT TO CONFIRM NAME]'))
      .toEqual({ name: 'ASM Machine 01', needsConfirm: true });
    expect(cleanMachineDisplayName('[plant to confirm name] MLD Machine 02'))
      .toEqual({ name: 'MLD Machine 02', needsConfirm: true });
  });
  it('already-clean name passes through, needsConfirm false', () => {
    expect(cleanMachineDisplayName('FWL Machine 01'))
      .toEqual({ name: 'FWL Machine 01', needsConfirm: false });
  });
  it('safe on empty / null / placeholder-only', () => {
    expect(cleanMachineDisplayName('')).toEqual({ name: '', needsConfirm: false });
    expect(cleanMachineDisplayName(null)).toEqual({ name: '', needsConfirm: false });
    expect(cleanMachineDisplayName(undefined)).toEqual({ name: '', needsConfirm: false });
    expect(cleanMachineDisplayName('[PLANT TO CONFIRM NAME]'))
      .toEqual({ name: '[PLANT TO CONFIRM NAME]', needsConfirm: true });
  });
});

describe('machineFpaSummary — non-zero buckets only', () => {
  const machines = Array.from({ length: 7 }, (_, i) => ({ id: `m${i + 1}`, name: `ASM Machine 0${i + 1}` })) as any[];
  it('1 draft + 6 no recent, no invented zeros', () => {
    const latest = { m1: { id: 'i1', status: 'DRAFT', machine_id: 'm1', created_at: new Date().toISOString() } } as any;
    expect(machineFpaSummary(machines, latest)).toBe('1 draft · 6 no recent');
  });
  it('approved/rejected/review buckets from real statuses', () => {
    const now = new Date().toISOString();
    const latest = {
      m1: { id: 'i1', status: 'APPROVED', machine_id: 'm1', created_at: now },
      m2: { id: 'i2', status: 'REJECTED', machine_id: 'm2', created_at: now },
      m3: { id: 'i3', status: 'UNDER_REVIEW', machine_id: 'm3', created_at: now },
    } as any;
    expect(machineFpaSummary(machines, latest)).toBe('1 approved · 1 rejected · 1 review · 4 no recent');
  });
  it('empty list gives empty summary', () => {
    expect(machineFpaSummary([], {})).toBe('');
  });
});

describe('machines.tsx polish wiring', () => {
  const s = read('app/machines.tsx');
  it('header stations pill + summary row + honest footer note', () => {
    expect(s).toContain("t('machines.stations', { count: filtered.length })");
    // Localized summary buckets (same counting as machineFpaSummary,
    // unit-tested above; unknown statuses keep their canonical token).
    for (const bucket of ['summaryApproved', 'summaryRejected', 'summaryReview', 'summaryDraft', 'summaryNoRecent']) {
      expect(s).toContain(`t('machines.${bucket}', { count: counts.`);
    }
    expect(s).toContain("t('machines.amberDotNote')");
    expect(s).not.toContain('[PLANT TO CONFIRM NAME]');
  });
  it('sleeker CTA, zone tile, neutral pill, chevron', () => {
    expect(s).toContain('minHeight: 48, borderRadius: 999, backgroundColor: C.primary');
    expect(s).toContain('areaIcon({ code: item.area?.code ?? item.code');
    expect(s).toContain("statusKnown ? t('machines.noRecentFpa') : t('machines.unavailable')");
    expect(s).toContain('name="chevronRight"');
    expect(s).toContain('cleanMachineDisplayName(m.name)'); // precomputed into searchIndex
  });
  it('preserves pagination, area filter, status, role guard, pick', () => {
    expect(s).toContain('fetchAllPages');
    expect(s).toContain('filterMachinesForArea(all, areaId)');
    expect(s).toContain('machineFpaStatus(m.id, latestByMachine)'); // precomputed into fpaByMachine
    expect(s).toContain('if (!canInspect)');
    expect(s).toContain("router.push('/part-info')");
  });
});
