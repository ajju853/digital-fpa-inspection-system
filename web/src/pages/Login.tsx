import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth';
import { homePath } from '../permissions';
import { Icon, Logo, PasswordField, areaIcon, errText } from '../ui';
import './login.css';

// Demo quick-fill exists only in dev builds: production bundles must not ship
// demo usernames/passwords (release gate: demo credentials removed/rotated).
const SHOW_DEMO = import.meta.env.DEV;
const PASSWORD_MIN_LENGTH = 12;
const DEMO = [
  { username: 'admin', label: 'Administrator', icon: 'settings' },
  { username: 'qm01', label: 'Quality Manager', icon: 'shield' },
  { username: 'qe01', label: 'Quality Engineer', icon: 'inspections' },
  { username: 'inspector01', label: 'Inspector', icon: 'profile' },
] as const;
const ZONES = [
  { code: 'MLD', name: 'Moulding', count: '29', sub: 'Injection presses' },
  { code: 'ASM', name: 'Assembly Online', count: '07', sub: 'In-line stations' },
  { code: 'FWL', name: 'Firewall Gate', count: '05', sub: 'Containment audit' },
];

type Mode = 'login' | 'change' | 'forgot' | 'reset';

function PasswordRules({ current, next, confirm }: { current?: string; next: string; confirm: string }) {
  const rules: [boolean, string][] = [
    [next.length >= PASSWORD_MIN_LENGTH && next.length <= 128, `${PASSWORD_MIN_LENGTH}–128 characters`],
    ...(current === undefined ? [] : [[next.length > 0 && next !== current, 'Different from current password']] as [boolean, string][]),
    [confirm.length > 0 && next === confirm, 'Both new passwords match'],
  ];
  return (
    <ul className="password-rules" aria-label="Password rules">
      {rules.map(([ok, label]) => (
        <li key={label} className={ok ? 'ok' : ''}>
          <Icon name={ok ? 'check' : 'clock'} size={13} /> {label}
          <span className="sr-only">{ok ? ' — met' : ' — not yet met'}</span>
        </li>
      ))}
    </ul>
  );
}

export default function Login() {
  const { user, login, logout, changePassword, forgotPassword, resetPassword } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const resetToken = params.get('reset_token') || params.get('token') || '';
  const [mode, setMode] = useState<Mode>(resetToken ? 'reset' : 'login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [currentPw, setCurrentPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState(resetToken);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Signed in but forced to change password: show the change form, never
  // drop the user into a portal where every API call fails.
  const mustChange = !!user?.must_change_password;
  if (user && !mustChange && mode === 'login') return <Navigate to={homePath(user)} replace />;

  const cardRef = useRef<HTMLDivElement>(null);
  const switchMode = (m: Mode, notice?: string) => {
    // Leaving reset must not leave the token in state or the URL.
    if (m !== 'reset') { setToken(''); if (params.has('reset_token') || params.has('token')) setParams({}, { replace: true }); }
    setMode(m); setError(null); setNotice(notice ?? null);
  };
  useEffect(() => {
    cardRef.current?.querySelector<HTMLElement>('input:not([disabled])')?.focus();
  }, [mode]);

  async function submitLogin(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) { setError('Enter your username and password.'); return; }
    setBusy(true); setError(null); setNotice(null);
    try {
      const u = await login(username.trim(), password);
      if (u.must_change_password) {
        setCurrentPw(password); setPassword('');
        switchMode('change', 'For security, set a new password before continuing.');
      } else {
        navigate(homePath(u), { replace: true });
      }
    } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

  async function submitChange(e: FormEvent) {
    e.preventDefault();
    if (newPw.length < PASSWORD_MIN_LENGTH || newPw.length > 128) { setError(`New password must be ${PASSWORD_MIN_LENGTH}–128 characters.`); return; }
    if (newPw === currentPw) { setError('New password must be different from the current password.'); return; }
    if (newPw !== confirmPw) { setError('Both new passwords must match.'); return; }
    setBusy(true); setError(null);
    try {
      await changePassword(currentPw, newPw);
      setCurrentPw(''); setNewPw(''); setConfirmPw('');
      switchMode('login', 'Password changed. Sign in with your new password.');
    } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

  async function submitForgot(e: FormEvent) {
    e.preventDefault();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { setError('Enter a valid account email.'); return; }
    setBusy(true); setError(null);
    try {
      await forgotPassword(email.trim());
      switchMode('reset', 'If an account exists for that email, a password reset token has been sent. Paste it below with a new password.');
    } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

  async function submitReset(e: FormEvent) {
    e.preventDefault();
    if (!token.trim()) { setError('Paste the reset token from your email.'); return; }
    if (newPw.length < PASSWORD_MIN_LENGTH || newPw.length > 128) { setError(`New password must be ${PASSWORD_MIN_LENGTH}–128 characters.`); return; }
    if (newPw !== confirmPw) { setError('Both new passwords must match.'); return; }
    setBusy(true); setError(null);
    try {
      await resetPassword(token.trim(), newPw);
      setToken(''); setNewPw(''); setConfirmPw('');
      setParams({}, { replace: true }); // drop the spent token from the URL
      switchMode('login', 'Password reset. Sign in with your new password.');
    } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

  const headings: Record<Mode, [string, string]> = {
    login: ['Sign in', 'Role loads automatically from the server — access is enforced strictly by policy, never self-selected.'],
    change: ['Change Password', 'Your account requires a password change before you can use the system.'],
    forgot: ['Request Reset Link', 'Enter your account email and we will send a reset token. Same response for any email — prevents enumeration.'],
    reset: ['Set New Password', 'Paste the reset token from your email and choose a new password.'],
  };
  const [title, sub] = headings[mustChange && mode === 'login' ? 'change' : mode];
  const effectiveMode: Mode = mustChange && mode === 'login' ? 'change' : mode;

  return (
    <div className="login-shell">
      <section className="login-hero">
        <div className="login-hero-top">
          <Logo size={42} />
          <div>
            <b>Digital FPA</b>
            <span>FIRST PIECE APPROVAL · QUALITY SUITE</span>
          </div>
        </div>
        <div className="login-brand-block">
          <span className="hero-eyebrow"><i className="hero-live-dot" /> LIVE SHOP-FLOOR GOVERNANCE</span>
          <h1>Digital FPA<br /><span className="lime-text">Quality Portal</span></h1>
          <p>End-to-end First Piece Approval across every production zone — verified barcodes, photo evidence, calibrated gauges, and instant manager visibility before parts reach dispatch.</p>
          <div className="hero-zones">
            {ZONES.map((z) => (
              <div className="hero-zone" key={z.code}>
                <div className="hero-zone-head">
                  <span className="hero-zone-icon"><Icon name={areaIcon({ code: z.code, name: z.name })} size={17} /></span>
                  <b>{z.count}</b>
                </div>
                <strong>{z.name}</strong>
                <span>{z.sub}</span>
              </div>
            ))}
          </div>
          <div className="hero-points">
            <span className="hero-point"><Icon name="check" size={13} /> <b>41</b> Stations</span>
            <span className="hero-point"><Icon name="template" size={13} /> <b>20</b> Checkpoints</span>
            <span className="hero-point"><Icon name="clock" size={13} /> <b>IST</b> Real-time</span>
          </div>
        </div>
        <div className="login-hero-foot">
          <span>Role-based access · Encrypted evidence · Immutable audit trail</span>
          <span>v1.0 · Offline-Ready LAN</span>
        </div>
      </section>

      <section className="login-side">
        <div ref={cardRef} className={`login-card ${effectiveMode === 'login' ? 'login-card-white' : 'login-card-dark'}`}>
          {effectiveMode !== 'login' && (
            <div className={`login-mode-eyebrow eyebrow-${effectiveMode}`}>
              {effectiveMode === 'change' ? 'Mode 1 · Required' : effectiveMode === 'forgot' ? 'Mode 2 · Forgot' : 'Mode 3 · Reset token'}
            </div>
          )}
          <h2>{title}</h2>
          <p className="sub">{sub}</p>
          {notice && <div className="login-notice" role="status"><Icon name="check" size={16} />{notice}</div>}
          {error && <div className="login-error" role="alert"><Icon name="alertTriangle" size={16} />{error}</div>}

          {effectiveMode === 'login' && (
            <form className="login-form" onSubmit={submitLogin} noValidate>
              <div className="field">
                <label htmlFor="username">Username</label>
                <div className="input-icon-wrap">
                  <Icon name="profile" size={17} />
                  <input id="username" className="input" autoComplete="username" required aria-required="true" placeholder="e.g. qe01"
                    value={username} onChange={(e) => setUsername(e.target.value)} />
                </div>
              </div>
              <PasswordField id="password" label="Password" value={password} onChange={setPassword} autoComplete="current-password" placeholder="••••••••••" />
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Signing in…</> : <>Sign in to Portal <span className="btn-arrow-circle" aria-hidden="true"><Icon name="arrowRight" size={16} /></span></>}
              </button>
              <button type="button" className="login-link" style={{ minHeight: 44 }} onClick={() => switchMode('forgot')}>Forgot password?</button>
            </form>
          )}

          {effectiveMode === 'change' && (
            <form className="login-form" onSubmit={submitChange} noValidate>
              <PasswordField id="current-password" label="Current password" value={currentPw} onChange={setCurrentPw} autoComplete="current-password" />
              <PasswordField id="new-password" label="New password" value={newPw} onChange={setNewPw} autoComplete="new-password" />
              <PasswordField id="confirm-password" label="Confirm new password" value={confirmPw} onChange={setConfirmPw} autoComplete="new-password" />
              <PasswordRules current={currentPw} next={newPw} confirm={confirmPw} />
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Changing password…</> : <>Update &amp; Continue <Icon name="check" size={15} /></>}
              </button>
              {mustChange && (
                <button type="button" className="login-link" style={{ minHeight: 44 }} onClick={async () => { await logout(); switchMode('login'); }}>
                  Sign out instead
                </button>
              )}
            </form>
          )}

          {effectiveMode === 'forgot' && (
            <form className="login-form" onSubmit={submitForgot} noValidate>
              <div className="field">
                <label htmlFor="reset-email">Account email</label>
                <input id="reset-email" className="input" type="email" autoComplete="email" required aria-required="true"
                  placeholder="you@company.example" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Sending reset token…</> : 'Send Reset Instructions'}
              </button>
              <button type="button" className="login-link" style={{ minHeight: 44 }} onClick={() => switchMode('login')}>Back to sign in</button>
            </form>
          )}

          {effectiveMode === 'reset' && (
            <form className="login-form" onSubmit={submitReset} noValidate>
              <div className="field">
                <label htmlFor="reset-token">Reset token</label>
                <input id="reset-token" className="input" autoComplete="one-time-code" required aria-required="true"
                  placeholder="Paste token from email" value={token} onChange={(e) => setToken(e.target.value)} />
              </div>
              <PasswordField id="reset-new-password" label="New password" value={newPw} onChange={setNewPw} autoComplete="new-password" />
              <PasswordField id="reset-confirm-password" label="Confirm new password" value={confirmPw} onChange={setConfirmPw} autoComplete="new-password" />
              <PasswordRules next={newPw} confirm={confirmPw} />
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Resetting password…</> : 'Apply New Password'}
              </button>
              <button type="button" className="login-link" style={{ minHeight: 44 }} onClick={() => switchMode('login')}>Back to sign in</button>
            </form>
          )}

          {SHOW_DEMO && effectiveMode === 'login' && (
          <div className="demo-box">
            <div className="demo-head"><b>DEV QUICK-FILL</b><span>DEV ONLY</span></div>
            <div className="demo-users">
              {DEMO.map((d) => (
                <button key={d.username} type="button" className="demo-user"
                  onClick={() => { setUsername(d.username); setPassword('ChangeMe@123'); setError(null); }}>
                  <span className="demo-user-icon"><Icon name={d.icon} size={15} /></span>
                  <span className="demo-user-text"><strong>{d.label}</strong><small>@{d.username}</small></span>
                </button>
              ))}
            </div>
            <p className="demo-foot">Tap a role to pre-fill username — never bundled in production.</p>
          </div>
          )}
        </div>
      </section>
    </div>
  );
}
