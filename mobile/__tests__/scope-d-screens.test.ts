/** Scope D screens (2026-12-27): login-adjacent auth errors, settings
 * password change, offline sync state, intelligence/handover/health/
 * defect/production-change/detail/grades headers + lime restraint. */
import { readFileSync } from 'fs';
import { join } from 'path';

const root = join(__dirname, '..');
const read = (p: string) => readFileSync(join(root, p), 'utf8');

describe('auth 422 field errors are surfaced, not misattributed', () => {
  it('change-password shows new_password field error, 401/403 = current wrong', () => {
    const s = read('app/change-password.tsx');
    expect(s).toContain("fieldError(e, 'new_password')");
    expect(s).toContain('e?.status === 422'); // wrong-current fallback
  });
  it('change-password navigates only after must_change clears (guard race)', () => {
    const s = read('app/change-password.tsx');
    expect(s).toContain('changed && user && !user.must_change_password');
    expect(s).toContain('setChanged(true)');
  });
  it('forgot-password distinguishes weak new password from bad token', () => {
    const s = read('app/forgot-password.tsx');
    expect(s).toContain('New password rejected:');
    expect(s).toContain('That reset token is invalid or has expired');
  });
  it('settings change-password validates, surfaces field error, re-logs in', () => {
    const s = read('app/settings.tsx');
    expect(s).toContain('next === cur');
    expect(s).toContain('details?.fields?.new_password');
    expect(s).toContain('await login(user.username, changedTo)');
  });
});

describe('offline sync state', () => {
  const s = read('app/offline-drafts.tsx');
  it('vault synced is green with check, pending stays amber', () => {
    expect(s).toContain('pending ? C.amberBg : C.okBg');
    expect(s).toContain('name="checkCircle"');
    expect(s).toContain('Vault up to date');
  });
  it('Sync disabled when nothing pending', () => {
    expect(s).toContain('disabled={!pending || busy}');
  });
  it('back header present', () => {
    expect(s).toContain('accessibilityLabel="Go back"');
    expect(s).toContain('Local vault & sync queue');
  });
});

describe('scope D screens have in-page back headers (web deep-link safe)', () => {
  it.each([
    ['app/intelligence.tsx', 'title="Quality intelligence"'],
    ['app/shift-handover.tsx', 'title="Shift handover"'],
    ['app/machine-health.tsx', 'title="Machine health"'],
    ['app/defect-history.tsx', 'title="Defect history"'],
    ['app/production-change.tsx', 'title="Production change"'],
    ['app/detail/[id].tsx', 'title="Inspection detail"'],
  ])('%s renders ScreenHeader %s with stack header hidden', (f, title) => {
    const s = read(f);
    expect(s).toContain(`<ScreenHeader ${title} />`);
    expect(s).toContain('headerShown: false');
  });
});

describe('lime restraint + layout fixes', () => {
  it('detail readiness card: segmented tabs, NG louder than evidence', () => {
    const s = read('app/detail/[id].tsx');
    expect(s).toContain("backgroundColor: active ? (isDaylight ? '#121412' : '#DCFF00')");
    expect(s).not.toContain('color={n.dark ? C.primary');
    expect(s).not.toContain('backgroundColor: C.primary'); // evidence tile is calm neutral now
  });
  it('production chips: no lime text, machine search + show-all, short CTA', () => {
    const s = read('app/production-change.tsx');
    expect(s).not.toContain('? C.primary :');
    expect(s).toContain('visibleMachines');
    expect(s).toContain('Show all ${machineMatches.length} machines');
    expect(s).toContain('title="Record change"');
    expect(s).toContain('if (busy) return;');
  });
  it('health pill below code row so machine code never truncates', () => {
    const s = read('app/machine-health.tsx');
    expect(s.indexOf('item.machine_code')).toBeLessThan(s.indexOf('<CategoryPill category={item.category} />'));
    expect(s).toContain("alignSelf: 'flex-start'");
  });
  it('intelligence severity pills are a labelled 2x2 grid', () => {
    const s = read('app/intelligence.tsx');
    expect(s).toContain('ACTIVE ALERTS BY SEVERITY');
    expect(s).toContain("flexBasis: '47%'");
  });
  it('grades pill compact, hero-only lime, odd photo not stretched', () => {
    const s = read('app/grades.tsx');
    expect(s).toContain('minHeight: 36, borderRadius: 9');
    expect(s).not.toContain('height: 72');
    expect(s).not.toContain('color={C.primary}');
    expect(s).toContain("maxWidth: '48%'");
  });
  it('handover stats left-aligned, ack label centred with padding', () => {
    const s = read('app/shift-handover.tsx');
    expect(s).not.toContain("justifyContent: 'space-between' }}>\n              <Stat");
    expect(s).toContain("textAlign: 'center', lineHeight: 19");
  });
});
