import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  activeCount, areasOf, buildPdfRequest, downloadMachineLabel, fetchQrHistory, fetchQrMachines,
  filterQrMachines, generateQrPdf, generatedByLabel, qrStatusMeta, selectionState,
  setRowsSelected, sortQrMachines, toggleSelected, type QrMachine,
} from './qrLabels';

const m = (over: Partial<QrMachine>): QrMachine => ({
  id: '1', code: 'MLD-01', name: 'Press', area_name: 'Moulding',
  is_active: true, has_active_qr: true, qr_status: 'ACTIVE', ...over,
});
const fleet: QrMachine[] = [
  m({ id: '1', code: 'MLD-01', name: 'Press 1', area_name: 'Moulding' }),
  m({ id: '2', code: 'MLD-02', name: 'Press 2', area_name: 'Moulding', has_active_qr: false, qr_status: 'NONE' }),
  m({ id: '3', code: 'ASM-01', name: 'Assembly 1', area_name: 'Assembly' }),
  m({ id: '4', code: 'OLD-01', name: 'Retired press', area_name: 'Moulding', is_active: false }),
];

describe('qr machine filtering', () => {
  it('hides inactive by default, includes them on toggle', () => {
    expect(filterQrMachines(fleet, { search: '', area: 'ALL', includeInactive: false }).map((x) => x.id))
      .toEqual(['1', '2', '3']);
    expect(filterQrMachines(fleet, { search: '', area: 'ALL', includeInactive: true })).toHaveLength(4);
  });
  it('filters by area and search across code/name/area', () => {
    expect(filterQrMachines(fleet, { search: '', area: 'Assembly', includeInactive: false }).map((x) => x.id))
      .toEqual(['3']);
    expect(filterQrMachines(fleet, { search: 'press 2', area: 'ALL', includeInactive: false }).map((x) => x.id))
      .toEqual(['2']);
    expect(filterQrMachines(fleet, { search: 'moulding', area: 'ALL', includeInactive: true })).toHaveLength(3);
    expect(areasOf(fleet)).toEqual(['Moulding', 'Assembly']); // plant order, MLD first
    expect(activeCount(fleet)).toBe(3);
  });
});

describe('qr selection', () => {
  it('toggles single rows without mutating the previous set', () => {
    const before = new Set(['1']);
    const after = toggleSelected(before, '2');
    expect([...after].sort()).toEqual(['1', '2']);
    expect([...before]).toEqual(['1']);
    expect([...toggleSelected(after, '1')]).toEqual(['2']);
  });
  it('select-all / clear applies to filtered rows only', () => {
    const filtered = fleet.slice(0, 2);
    const picked = setRowsSelected(new Set(['3']), filtered, true);
    expect([...picked].sort()).toEqual(['1', '2', '3']);
    expect([...setRowsSelected(picked, filtered, false)]).toEqual(['3']);
  });
  it('header state is all/some/none over filtered rows', () => {
    const filtered = fleet.slice(0, 2);
    expect(selectionState(filtered, new Set())).toBe('none');
    expect(selectionState(filtered, new Set(['1']))).toBe('some');
    expect(selectionState(filtered, new Set(['1', '2', '3']))).toBe('all');
    expect(selectionState([], new Set(['1']))).toBe('none');
  });
});

describe('qr status + pdf request shaping', () => {
  it('labels status from backend fields, inactive wins', () => {
    expect(qrStatusMeta(m({}))).toEqual({ label: 'QR active', cls: 'ok' });
    expect(qrStatusMeta(m({ has_active_qr: false, qr_status: 'NONE' }))).toEqual({ label: 'No QR yet', cls: 'warn' });
    // inactive is its own pill in the table; QR meta still reports QR state
    expect(qrStatusMeta(m({ is_active: false }))).toEqual({ label: 'QR active', cls: 'ok' });
    expect(qrStatusMeta(m({ is_active: false, has_active_qr: false, qr_status: 'NONE' })))
      .toEqual({ label: 'No QR yet', cls: 'warn' });
    expect(qrStatusMeta(m({ has_active_qr: false, qr_status: 'REVOKED' })).label).toBe('QR revoked');
  });
  it('generate-all omits machine_ids and never includes inactive', () => {
    expect(buildPdfRequest({ selectedIds: null, includeInactive: true, regenerate: false }))
      .toEqual({ include_inactive: false, regenerate: false });
    expect(buildPdfRequest({ selectedIds: null, includeInactive: false, regenerate: true }))
      .toEqual({ include_inactive: false, regenerate: true });
  });
  it('selected sends explicit ids and honours toggles', () => {
    expect(buildPdfRequest({ selectedIds: ['1', '4'], includeInactive: true, regenerate: true }))
      .toEqual({ machine_ids: ['1', '4'], include_inactive: true, regenerate: true });
  });
  it('generated-by tolerates string/object/null', () => {
    expect(generatedByLabel('qm01')).toBe('qm01');
    expect(generatedByLabel('123e4567-e89b-12d3-a456-426614174000', 'qm01')).toBe('qm01');
    expect(generatedByLabel('123e4567-e89b-12d3-a456-426614174000')).toBe('—');
    expect(generatedByLabel({ username: 'qm01' })).toBe('qm01');
    expect(generatedByLabel(null)).toBe('—');
  });
});

describe('qr labels API contract', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('list/history GET contract paths; pdf POSTs the shaped body as a blob', async () => {
    const seen: [string, string, unknown][] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      seen.push([url, init.method ?? 'GET', init.body]);
      return url.endsWith('.pdf') || url.endsWith('/qr-labels/pdf')
        ? new Response(new Blob(['%PDF']), { status: 200, headers: { 'Content-Disposition': 'attachment; filename="labels.pdf"' } })
        : new Response(JSON.stringify({ data: [] }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    await fetchQrMachines();
    const pdf = await generateQrPdf(buildPdfRequest({ selectedIds: ['1', '2'], includeInactive: false, regenerate: false }));
    const single = await downloadMachineLabel('m-42');
    await downloadMachineLabel('m-42', true);
    await fetchQrHistory();
    expect(seen[0][0]).toBe('/api/v1/qr-labels/machines');
    expect(seen[1]).toEqual(['/api/v1/qr-labels/pdf', 'POST',
      JSON.stringify({ machine_ids: ['1', '2'], include_inactive: false, regenerate: false })]);
    expect(seen[2][0]).toBe('/api/v1/qr-labels/machines/m-42/label.pdf');
    expect(seen[3][0]).toBe('/api/v1/qr-labels/machines/m-42/label.pdf?regenerate=true');
    expect(seen[4][0]).toBe('/api/v1/qr-labels/history');
    expect(pdf.filename).toBe('labels.pdf');
    expect(single.blob.size).toBeGreaterThan(0);
  });
});

describe('qr plant-order sort (MLD first)', () => {
  it('orders Moulding, Assembly, Firewall, then natural code order', () => {
    const rows = [
      m({ id: 'a', code: 'ASM-01', area_name: 'Assembly – Online Inspection' }),
      m({ id: 'f', code: 'FWL-01', area_name: 'Firewall Inspection' }),
      m({ id: 'm10', code: 'MLD-10', area_name: 'Moulding' }),
      m({ id: 'm2', code: 'MLD-02', area_name: 'Moulding' }),
    ];
    expect(sortQrMachines(rows).map((x) => x.code))
      .toEqual(['MLD-02', 'MLD-10', 'ASM-01', 'FWL-01']);
  });
  it('falls back to code prefix when area is missing', () => {
    const rows = [
      m({ id: 'a', code: 'ASM-01', area_name: null }),
      m({ id: 'm', code: 'MLD-01', area_name: null }),
    ];
    expect(sortQrMachines(rows).map((x) => x.code)).toEqual(['MLD-01', 'ASM-01']);
  });
});
