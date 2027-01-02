/** PDF Ch12: alert tap -> seedha record. Mapping + role gates;
 * unknown entity = null (mark-read only, no crash). */
import * as fs from 'fs';
import * as path from 'path';
import { notificationTarget } from '../src/lib/notificationTarget';

const ID = '123e4567-e89b-12d3-a456-426614174000';
const user = (roles: string[], permissions: string[], id = 'u1'): any =>
  ({ id, username: 'u', roles, permissions });

const QE = user(['QUALITY_ENGINEER'], [
  'inspections:read', 'ncr:read', 'containment:read', 'patrol:read',
  'changeover:read', 'sqm:read', 'iqc:receive', 'iqc:inspect',
  'sqm:reports', 'quality_alerts:read',
]);
const INSPECTOR = user(['INSPECTOR'], [
  'inspections:read', 'ncr:read', 'containment:read', 'patrol:read',
  'changeover:read', 'sqm:read', 'iqc:inspect',
]);
const STORE = user(['STORE_RECEIVER'],
  ['sqm:read', 'iqc:receive', 'iqc:release']);
const ADMIN = user(['ADMINISTRATOR'], [
  'inspections:read', 'ncr:read', 'containment:read', 'patrol:read',
  'changeover:read', 'sqm:read', 'sqm:reports', 'quality_alerts:read',
]);

const n = (entity_type: string | null, entity_id: string | null = ID) =>
  ({ entity_type, entity_id });

describe('notification deep-link mapping', () => {
  it('inspection opens the record detail for readers', () => {
    expect(notificationTarget(n('inspection'), QE))
      .toEqual({ pathname: '/detail/[id]', params: { id: ID } });
    expect(notificationTarget(n('inspection'), INSPECTOR)?.pathname)
      .toBe('/detail/[id]');
  });

  it('Store (no inspections:read) gets mark-read only, no wall', () => {
    expect(notificationTarget(n('inspection'), STORE)).toBeNull();
    expect(notificationTarget(n('ncr_record'), STORE)).toBeNull();
    expect(notificationTarget(n('patrol_schedule'), STORE)).toBeNull();
  });

  it('queue entities map to their mobile screens with the id', () => {
    expect(notificationTarget(n('ncr_record'), QE))
      .toEqual({ pathname: '/ncr', params: { id: ID } });
    expect(notificationTarget(n('quarantine_record'), QE))
      .toEqual({ pathname: '/containment', params: { id: ID } });
    expect(notificationTarget(n('changeover_clearance'), QE))
      .toEqual({ pathname: '/changeover', params: { id: ID } });
    expect(notificationTarget(n('patrol_schedule'), QE))
      .toEqual({ pathname: '/patrol', params: { id: ID } });
    expect(notificationTarget(n('repeat_defect_alert'), QE)?.pathname)
      .toBe('/alerts');
    expect(notificationTarget(n('fpa_requirement'), QE)?.pathname)
      .toBe('/intelligence');
    expect(notificationTarget(n('shift_handover_record'), QE)?.pathname)
      .toBe('/shift-handover');
    expect(notificationTarget(n('supplier_scorecard'), QE)?.pathname)
      .toBe('/supplier-scorecard');
    expect(notificationTarget(n('supplier_scorecard'), INSPECTOR))
      .toBeNull(); // no sqm:reports
  });

  it('GRN/IQC respects receiver != inspector for Store', () => {
    expect(notificationTarget(n('grn_receipt'), STORE)?.pathname)
      .toBe('/grn-receive');
    expect(notificationTarget(n('material_batch'), STORE)?.pathname)
      .toBe('/grn-receive');
    expect(notificationTarget(n('iqc_inspection'), STORE)?.pathname)
      .toBe('/grn-receive'); // never the IQC inspect screen
    expect(notificationTarget(n('iqc_inspection'), INSPECTOR)?.pathname)
      .toBe('/iqc');
    expect(notificationTarget(n('iqc_inspection'), ADMIN)).toBeNull();
  });

  it('user entity about yourself opens profile, others do not', () => {
    const me = user(['INSPECTOR'], [], ID);
    expect(notificationTarget(n('user'), me))
      .toEqual({ pathname: '/(tabs)/profile' });
    expect(notificationTarget(n('user'), QE)).toBeNull();
  });

  it('unknown / unmapped / malformed = null, never throws', () => {
    for (const t of ['gauge', 'report_export', 'something_new', '', null]) {
      expect(notificationTarget(n(t as any), QE)).toBeNull();
    }
    expect(notificationTarget(n('inspection', null), QE)).toBeNull();
    expect(notificationTarget(n('inspection', '../../etc'), QE)).toBeNull();
    // List screens still open without a usable id.
    expect(notificationTarget(n('ncr_record', 'not-a-uuid'), QE))
      .toEqual({ pathname: '/ncr' });
    expect(notificationTarget(n('inspection'), null)).toBeNull();
    expect(notificationTarget(n('inspection'), undefined)).toBeNull();
  });

  it('notifications screen: tap marks read AND navigates', () => {
    const src = fs.readFileSync(
      path.join(__dirname, '..', 'app/(tabs)/notifications.tsx'), 'utf8');
    expect(src).toContain('notificationTarget(item, user)');
    expect(src).toContain('markRead(item.id, item.is_read)');
    expect(src).toContain('if (target) router.push(target as any)');
    const types = fs.readFileSync(
      path.join(__dirname, '..', 'src/lib/types.ts'), 'utf8');
    expect(types).toContain('entity_type?: string | null');
    expect(types).toContain('entity_id?: string | null');
  });
});
