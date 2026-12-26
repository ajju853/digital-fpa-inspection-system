import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth';
import { homePath } from '../permissions';
import { Icon, Logo, PasswordField, errText } from '../ui';

// Demo quick-fill exists only in dev builds: production bundles must not ship
// demo usernames/passwords (release gate: demo credentials removed/rotated).
const SHOW_DEMO = import.meta.env.DEV;
const DEMO = [
  { username: 'admin', label: 'Administrator' },
  { username: 'qm01', label: 'Quality Manager' },
  { username: 'qe01', label: 'Quality Engineer' },
  { username: 'inspector01', label: 'Inspector' },
];

type Mode = 'login' | 'change' | 'forgot' | 'reset';

function PasswordRules({ current, next, confirm }: { current?: string; next: string; confirm: string }) {
  const rules: [boolean, string][] = [
    [next.length >= 8 && next.length <= 128, '8–128 characters'],
    ...(current === undefined ? [] : [[next.length > 0 && next !== current, 'Different from current password']] as [boolean, string][]),
    [confirm.length > 0 && next === confirm, 'Both new passwords match'],
  ];
  return (
    <ul className="password-rules" aria-label="Password rules">
      {rules.map(([ok, label]) => (
        <li key={label} className={ok ? 'ok' : ''}>
          <Icon name={ok ? 'check' : 'clock'} size={13} /> {label}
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

  const switchMode = (m: Mode, notice?: string) => { setMode(m); setError(null); setNotice(notice ?? null); };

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
    if (newPw.length < 8 || newPw.length > 128) { setError('New password must be 8–128 characters.'); return; }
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
    if (newPw.length < 8 || newPw.length > 128) { setError('New password must be 8–128 characters.'); return; }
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
    login: ['Welcome back', 'Sign in to the quality portal. Your role decides what you see — no self-selected privileges.'],
    change: ['Set a new password', 'Your account requires a password change before you can use the system.'],
    forgot: ['Forgot password', 'Enter your account email and we will send a reset token.'],
    reset: ['Reset password', 'Paste the reset token from your email and choose a new password.'],
  };
  const [title, sub] = headings[mustChange && mode === 'login' ? 'change' : mode];
  const effectiveMode: Mode = mustChange && mode === 'login' ? 'change' : mode;

  return (
    <div className="login-shell">
      <section className="login-hero">
        <div className="brand" style={{ padding: 0 }}>
          <Logo size={46} />
          <div>
            <div className="brand-name" style={{ fontSize: 19 }}>Digital FPA</div>
            <div className="brand-sub">Inspection System</div>
          </div>
        </div>
        <h1>First Piece Approval,<br /><span className="grad-text">digital &amp; defect-proof.</span></h1>
        <p>Every machine, every checkpoint, every barcode — verified before production runs. Quality decisions with full evidence, in seconds.</p>
        <div className="hero-points">
          <span className="hero-point"><Icon name="check" size={15} /> 41 machines · 3 areas</span>
          <span className="hero-point"><Icon name="shield" size={15} /> Four-eyes review</span>
          <span className="hero-point"><Icon name="zap" size={15} /> Real-time quality dashboard</span>
        </div>
      </section>

      <section className="login-side">
        <div className="login-card">
          <h2>{title}</h2>
          <p className="sub">{sub}</p>
          {notice && <div className="login-notice" role="status"><Icon name="check" size={16} />{notice}</div>}
          {error && <div className="login-error" role="alert"><Icon name="alert" size={16} />{error}</div>}

          {effectiveMode === 'login' && (
            <form className="login-form" onSubmit={submitLogin} noValidate>
              <div className="field">
                <label htmlFor="username">Username</label>
                <input id="username" className="input" autoComplete="username" required aria-required="true" placeholder="e.g. qe01"
                  value={username} onChange={(e) => setUsername(e.target.value)} />
              </div>
              <PasswordField id="password" label="Password" value={password} onChange={setPassword} autoComplete="current-password" />
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Signing in…</> : <>Sign in <Icon name="chevR" size={16} /></>}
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
                {busy ? <><span className="spinner" /> Changing password…</> : 'Change password'}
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
                {busy ? <><span className="spinner" /> Sending reset token…</> : 'Send reset token'}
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
                {busy ? <><span className="spinner" /> Resetting password…</> : 'Reset password'}
              </button>
              <button type="button" className="login-link" style={{ minHeight: 44 }} onClick={() => switchMode('login')}>Back to sign in</button>
            </form>
          )}

          {SHOW_DEMO && effectiveMode === 'login' && (
          <div className="demo-box">
            <b>Demo accounts · tap to fill</b>
            <div className="demo-users">
              {DEMO.map((d) => (
                <button key={d.username} type="button" className="demo-user" style={{ minHeight: 40 }}
                  onClick={() => { setUsername(d.username); setPassword('ChangeMe@123'); setError(null); }}>
                  {d.label} · {d.username}
                </button>
              ))}
            </div>
            <p className="small muted" style={{ margin: '10px 0 0' }}>Dev build only — demo password is pre-filled on tap.</p>
          </div>
          )}
        </div>
      </section>
    </div>
  );
}
