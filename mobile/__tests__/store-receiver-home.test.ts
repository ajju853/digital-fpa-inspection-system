import * as fs from 'fs';
import * as path from 'path';
import { can, canReceiveGrn } from '../src/lib/roles';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8').replace(/\r\n/g, '\n');
const store = { id: 's1', username: 'store01', roles: ['STORE_RECEIVER'], permissions: ['sqm:read', 'iqc:receive', 'iqc:release'] } as any;

describe('STORE_RECEIVER Home/History UX (no inspections:read)', () => {
  const home = read('app/(tabs)/index.tsx');
  const history = read('app/(tabs)/history.tsx');
  const scan = read('app/(tabs)/scan.tsx');

  it('store receiver lacks inspections:read but can receive GRN', () => {
    expect(can(store, 'inspections:read')).toBe(false);
    expect(canReceiveGrn(store)).toBe(true);
  });

  it('Home gates inspection + shop-floor fetches on inspections:read', () => {
    expect(home).toContain("const canReadInspections = can(user, 'inspections:read')");
    expect(home).toContain('if (!canReadInspections)');
    expect(home).toContain('setItems([]); setError(\'\')');
    // shop-floor only inside the canReadInspections branch
    expect(home.indexOf("if (canReadInspections) {\n      api<any>('/dashboard/shop-floor')")).toBeGreaterThan(-1);
    // areas only with machines:read when inspections are not readable
    expect(home).toContain('if (canReadMachines)');
    // in-flight key includes the permission so role switch never reuses
    expect(home).toContain('`${queueView}:${canReadInspections}`');
  });

  it('Home hides ring/orbs/hero/strip and red error for store receiver', () => {
    expect(home).toContain('{canReadInspections ? <View accessible accessibilityLabel={t(\'home.todayA11y\'');
    expect(home).toContain('{canReadInspections ? <View style={{ flexDirection: \'row\', justifyContent: \'space-between\'');
    expect(home).toContain('canReadInspections && hero');
    expect(home).toContain('{error && canReadInspections ?');
    expect(home).toContain('ListEmptyComponent={canReadInspections &&');
    // calm role workspace header instead of read-only prose
    expect(home).toContain('accessibilityLabel={roleLabel}');
    expect(home).toContain("t('home.receiveGrnSub')");
  });

  it('History never fetches inspections and shows calm notice', () => {
    expect(history).toContain("const canReadInspections = can(user, 'inspections:read')");
    expect(history).toContain('if (!canReadInspections) { setItems([]); setError(\'\');');
    expect(history).toContain('if (!canReadInspections) {');
    expect(history).not.toContain('Missing permission');
    expect(home).not.toContain('Missing permission');
  });

  it('Scan tab already shows clean blocked notice, no raw 403', () => {
    expect(scan).toContain('if (!canInspect)');
    expect(scan).toContain('EmptyState');
    expect(scan).not.toContain('Missing permission');
  });
});
