import * as fs from 'fs';
import * as path from 'path';
import { canViewContainment } from '../src/lib/roles';

const user = (roles: string[], permissions: string[]) =>
  ({ id: 'u1', username: 'x', roles, permissions } as any);

describe('GROUP H mobile Home cards', () => {
  const home = fs.readFileSync(
    path.join(__dirname, '..', 'app/(tabs)/index.tsx'), 'utf8');
  const core = fs.readFileSync(
    path.join(__dirname, '..', 'src/i18n/fragments/core.ts'), 'utf8');

  it('exactly one Incoming IQC card (duplicates removed)', () => {
    expect(home.match(/accessibilityLabel=\{t\('home\.iqcA11y'\)\}/g))
      .toHaveLength(1);
    expect(core).toContain('Incoming inspection IQC');
    expect(home.match(/router\.push\('\/iqc'\)/g)).toHaveLength(1);
  });

  it('containment Home card exists and is role-gated', () => {
    expect(home).toContain('{canViewContainment(user) ? (');
    expect(home).toContain("accessibilityLabel={t('home.containmentA11y')}");
    expect(core).toContain('Containment quarantine holds');
    expect(home).toContain("router.push('/containment')");
    // Gate mirrors backend containment:read (Admin view-only included,
    // store receiver without the grant never sees the card).
    expect(canViewContainment(user(['INSPECTOR'], ['containment:read'])))
      .toBe(true);
    expect(canViewContainment(user(['ADMINISTRATOR'], ['containment:read'])))
      .toBe(true);
    expect(canViewContainment(user(['STORE_RECEIVER'], ['sqm:read'])))
      .toBe(false);
    expect(canViewContainment(null)).toBe(false);
  });
});
