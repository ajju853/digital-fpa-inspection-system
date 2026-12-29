import { describe, expect, it } from 'vitest';
import usersSrc from './pages/Users.tsx?raw';
import settingsSrc from './pages/Settings.tsx?raw';
import appSrc from './App.tsx?raw';
import cssSrc from './styles.css?raw';

describe('Users page (area 11)', () => {
  it('avatar initials are decorative (name sits beside them)', () => {
    expect(usersSrc).toContain('className="avatar" aria-hidden="true"');
    expect(appSrc).toContain('className="avatar" aria-hidden="true"');
  });
  it('own roles button disabled (backend 409 separation of duties)', () => {
    expect(usersSrc).toContain('disabled={u.id === me?.id}');
    expect(usersSrc).toContain('You cannot change your own roles');
  });
  it('deactivated users can be reactivated, search hits the server', () => {
    expect(usersSrc).toContain('Reactivate');
    expect(usersSrc).toContain("body: { is_active: true }");
    expect(usersSrc).toContain("q: debouncedSearch || undefined");
    expect(usersSrc).toContain("queryKey: ['users', debouncedSearch]");
  });
  it('create form: required/length attrs + show-hide password field', () => {
    expect(usersSrc).toContain('minLength={3} maxLength={64}');
    expect(usersSrc).toContain('<PasswordField id="user-password"');
    expect(usersSrc).toContain('Loading roles…');
  });
  it('role cards are informative without raw permission strings', () => {
    // Ajju decision: no raw permission strings/counts on the Users page.
    expect(usersSrc).toContain('Access is enforced by the server for this role.');
    expect(usersSrc).not.toContain('r.permissions.map');
  });
});

describe('Settings page (area 11)', () => {
  it('BOOL switch shows On/Off text, not just a toggle', () => {
    expect(settingsSrc).toContain("text === 'true' ? 'On' : 'Off'");
  });
  it('enum-like string setting is a select; INT is bounded', () => {
    expect(settingsSrc).toContain("'barcode.duplicate_policy': ['WARN', 'REVIEW', 'BLOCK']");
    expect(settingsSrc).toContain("min={setting.value_type === 'INT' ? 0 : undefined}");
    expect(settingsSrc).toContain('cannot be negative');
  });
  it('dirty row can be discarded; Enter saves via the row form', () => {
    expect(settingsSrc).toContain('>Discard</button>');
    expect(settingsSrc).toContain('onSubmit={(e) => { e.preventDefault();');
  });
});

describe('sidebar groups on mobile (area 11)', () => {
  it('nav groups are display:contents so items flow in the nav strip', () => {
    // Verified existing rule: group divs must not stack as columns in
    // the mobile horizontal scroller (or break the desktop column).
    expect(cssSrc).toContain('.nav-group{display:contents}');
  });
  it('groups render with accessible labels', () => {
    expect(appSrc).toContain('className="nav-group" role="group" aria-label={g.label}');
  });
});
