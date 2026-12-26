/**
 * E2E-style flow test with mock API executor:
 * login → QR validate → create → barcodes → checkpoints → submit,
 * plus offline submit queued then drained with same idempotency key.
 */
import { enqueue, drain, offlineDisplayStatus } from '../src/lib/outbox';
import { missingItems } from '../src/lib/completeness';

function mockApi() {
  const calls: { path: string; key?: string }[] = [];
  let version = 1; let online = true;
  const call = async (path: string, key?: string) => {
    if (!online) throw Object.assign(new Error('offline'), { status: 0 });
    calls.push({ path, key }); version += 1;
    if (path === '/auth/login') return { access_token: 'a', refresh_token: 'r', user: { roles: ['INSPECTOR'] } };
    if (path === '/machines/qr/validate') return { machine: { id: 'm1', name: 'MC-01' } };
    if (path === '/inspections') return { id: 'insp1', version, checkpoints: [{ checkpoint_id: 'c1', code: 'CP-01', is_enabled: true, is_required: true, sort_order: 1 }] };
    if (path.endsWith('/submit')) return { status: 'APPROVED', inspection_number: 'FPA-0001', version };
    return { version };
  };
  return { call, calls, setOnline: (b: boolean) => { online = b; } };
}

describe('inspection flow (mock API)', () => {
  it('happy path login→QR→barcode→checkpoint→submit', async () => {
    const api = mockApi(); const idem = 'idem_test_1';
    const login: any = await api.call('/auth/login'); expect(login.user.roles).toContain('INSPECTOR');
    const qr: any = await api.call('/machines/qr/validate'); expect(qr.machine.id).toBe('m1');
    const insp: any = await api.call('/inspections', idem); expect(insp.checkpoints).toHaveLength(1);
    await api.call(`/inspections/${insp.id}/barcodes`);
    await api.call(`/inspections/${insp.id}/checkpoints`);
    const draft: any = { machine: qr.machine, part: { id: 'p' }, revision: { id: 'r' }, batchLot: 'L1', serverId: insp.id, gradeId: 'g',
      barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' }, { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' }, { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' }],
      checkpoints: insp.checkpoints, results: { c1: { result_value: 'OK' } }, photoUris: ['BARCODE_INTERNAL','BARCODE_EXTERNAL','BARCODE_BIN_CARD'].map((t,i)=>({uri:`bc${i}`,photo_type:t,serverPhotoId:`bp${i}`})) };
    expect(missingItems(draft)).toEqual([]);
    const res: any = await api.call(`/inspections/${insp.id}/submit`, idem);
    expect(res.status).toBe('APPROVED');
    expect(api.calls.filter((c) => c.key === idem)).toHaveLength(2); // create+submit same key family
  });
  it('offline submit queues, never approved, drains on reconnect', async () => {
    const api = mockApi(); api.setOnline(false);
    let queue = enqueue([], { id: 'op1', kind: 'submit_inspection', inspectionLocalId: 'd1', idempotencyKey: 'idem_off', payload: { serverId: 'insp1' } }, 0);
    expect(offlineDisplayStatus(true)).toContain('NOT APPROVED');
    const exec = async (op: any) => { await api.call(`/inspections/${op.payload.serverId}/submit`, op.idempotencyKey); };
    let r = await drain(queue, exec, 100); expect(r.sent).toBe(0); queue = r.queue;
    api.setOnline(true);
    queue = queue.map((q) => ({ ...q, nextAttemptAt: 0 }));
    r = await drain(queue, exec, 200); expect(r.sent).toBe(1); expect(r.queue).toHaveLength(0);
  });
});
