import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth';
import { homePath } from '../permissions';
import { Icon, Logo, PasswordField, errText } from '../ui';
import './login.css';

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

/* Dashboard illustration for the hero panel — pure SVG, no external image. */
function HeroArt() {
  return (
    <div className="hero-art" aria-hidden="true">
      <div className="hero-art-panel">
        <svg viewBox="0 0 640 400" role="presentation">
          <defs>
            <linearGradient id="fpa-panel" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stopColor="#123B6B" /><stop offset=".55" stopColor="#0A2748" /><stop offset="1" stopColor="#06231F" />
            </linearGradient>
            <linearGradient id="fpa-line" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#38BDF8" /><stop offset="1" stopColor="#2DD4BF" />
            </linearGradient>
          </defs>
          <rect x="8" y="8" width="624" height="384" rx="22" fill="url(#fpa-panel)" stroke="rgba(94,200,220,.45)" strokeWidth="1.5" />
          {/* sidebar */}
          <rect x="8" y="8" width="64" height="384" rx="22" fill="rgba(4,18,36,.55)" />
          <path d="M40 34l13 4.6V49c0 8.6-5.6 14.6-13 17.2C32.6 63.6 27 57.6 27 49V38.6z" fill="none" stroke="#38BDF8" strokeWidth="2.4" />
          <path d="M34.5 50l4 4 7-8" fill="none" stroke="#2DD4BF" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
          {[96, 140, 184, 228, 340].map((y, i) => (
            <g key={y} stroke={i === 0 ? '#2DD4BF' : 'rgba(160,200,235,.6)'} strokeWidth="2" fill="none" strokeLinecap="round">
              <rect x="28" y={y} width="24" height="24" rx="6" />
              <path d={`M34 ${y + 9}h12M34 ${y + 15}h8`} />
            </g>
          ))}
          {/* top bar */}
          <rect x="96" y="30" width="150" height="14" rx="7" fill="rgba(190,225,250,.35)" />
          <rect x="540" y="28" width="68" height="20" rx="10" fill="rgba(45,212,191,.22)" stroke="rgba(45,212,191,.5)" />
          {/* chart card */}
          <rect x="96" y="66" width="236" height="150" rx="14" fill="rgba(10,42,80,.65)" stroke="rgba(94,200,220,.3)" />
          <rect x="116" y="86" width="90" height="11" rx="5.5" fill="rgba(190,225,250,.4)" />
          {[0, 1, 2].map((i) => <line key={i} x1="116" x2="312" y1={126 + i * 32} y2={126 + i * 32} stroke="rgba(148,190,233,.16)" />)}
          <polyline points="116,188 150,168 178,180 208,138 238,152 268,116 312,128" fill="none" stroke="url(#fpa-line)" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" />
          <circle cx="268" cy="116" r="5" fill="#2DD4BF" />
          {/* KPI cards */}
          <rect x="352" y="66" width="118" height="68" rx="14" fill="rgba(10,42,80,.65)" stroke="rgba(94,200,220,.3)" />
          <rect x="370" y="84" width="56" height="10" rx="5" fill="rgba(190,225,250,.4)" />
          <rect x="370" y="104" width="82" height="9" rx="4.5" fill="rgba(56,189,248,.25)" />
          <rect x="370" y="104" width="58" height="9" rx="4.5" fill="#38BDF8" />
          <rect x="490" y="66" width="118" height="68" rx="14" fill="rgba(10,42,80,.65)" stroke="rgba(94,200,220,.3)" />
          {[0, 1, 2].map((i) => (
            <g key={i}>
              <rect x="508" y={84 + i * 16} width="82" height="7" rx="3.5" fill="rgba(190,225,250,.22)" />
              <rect x="508" y={84 + i * 16} width={[64, 44, 74][i]} height="7" rx="3.5" fill={['#2DD4BF', '#F59E0B', '#38BDF8'][i]} />
            </g>
          ))}
          {/* barcode card */}
          <rect x="352" y="150" width="118" height="66" rx="14" fill="rgba(10,42,80,.65)" stroke="rgba(94,200,220,.3)" />
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <rect key={i} x={372 + i * 11} y="168" width={i % 3 === 0 ? 5 : 2.6} height="30" fill="rgba(220,240,255,.85)" />
          ))}
          {/* machine / conveyor sketch */}
          <rect x="96" y="236" width="512" height="128" rx="14" fill="rgba(8,34,64,.55)" stroke="rgba(94,200,220,.25)" />
          <g stroke="rgba(160,215,245,.9)" strokeWidth="2.4" fill="none" strokeLinecap="round" strokeLinejoin="round">
            <rect x="238" y="262" width="86" height="58" rx="8" fill="rgba(56,189,248,.14)" />
            <rect x="254" y="276" width="54" height="30" rx="5" />
            <path d="M262 262v-14h38v14M150 320h330M170 320v16M460 320v16" />
            {[190, 240, 290, 340, 390, 440].map((x) => <circle key={x} cx={x} cy="328" r="7" />)}
            <path d="M324 290c44 0 52-34 96-34" stroke="#2DD4BF" />
          </g>
          <circle cx="428" cy="256" r="6" fill="#2DD4BF" />
          <circle cx="150" cy="300" r="16" fill="none" stroke="#12B76A" strokeWidth="2.6" />
          <path d="M142 300l6 6 11-12" fill="none" stroke="#12B76A" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M470 200c40 6 58-18 96-30M470 210c38 16 52 44 92 58" fill="none" stroke="rgba(45,212,191,.65)" strokeWidth="2" />
          <circle cx="470" cy="205" r="5" fill="#2DD4BF" /><circle cx="470" cy="205" r="11" fill="rgba(45,212,191,.18)" />
          <circle cx="566" cy="170" r="4" fill="#2DD4BF" /><circle cx="562" cy="268" r="4" fill="#38BDF8" />
          <rect x="478" y="282" width="104" height="13" rx="6.5" fill="rgba(190,225,250,.3)" />
          <rect x="478" y="306" width="76" height="13" rx="6.5" fill="rgba(190,225,250,.18)" />
        </svg>
      </div>
      <div className="hero-chip hero-chip-check">
        <span className="chip-dot"><Icon name="check" size={14} /></span>
        <span className="chip-bars"><i style={{ width: 74 }} /><i style={{ width: 48 }} /></span>
      </div>
      <div className="hero-chip hero-chip-box">
        <Icon name="box" size={22} />
        <span className="chip-bars"><i style={{ width: 66 }} /><i style={{ width: 42 }} /></span>
      </div>
    </div>
  );
}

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
        <div className="login-brand">
          <Logo size={36} />
          <div>
            <div className="login-brand-name">Digital FPA <span className="login-version">v2.4 Enterprise</span></div>
            <div className="login-brand-sub">Inspection System</div>
          </div>
        </div>
        <HeroArt />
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
                <div className="input-icon-wrap">
                  <Icon name="users" size={17} />
                  <input id="username" className="input" autoComplete="username" required aria-required="true" placeholder="e.g. qe01"
                    value={username} onChange={(e) => setUsername(e.target.value)} />
                </div>
              </div>
              <PasswordField id="password" label="Password" value={password} onChange={setPassword} autoComplete="current-password" placeholder="••••••••••" />
              <button className="btn btn-primary login-btn" type="submit" disabled={busy} aria-busy={busy}>
                {busy ? <><span className="spinner" /> Signing in…</> : <>Sign in <span className="btn-arrow" aria-hidden="true">→</span></>}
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
