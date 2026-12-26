import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth';
import { homePath } from '../permissions';
import { Icon, Logo, errText } from '../ui';

// Demo quick-fill exists only in dev builds: production bundles must not ship
// demo usernames/passwords (release gate: demo credentials removed/rotated).
const SHOW_DEMO = import.meta.env.DEV;
const DEMO = [
  { username: 'admin', label: 'Administrator' },
  { username: 'qm01', label: 'Quality Manager' },
  { username: 'qe01', label: 'Quality Engineer' },
  { username: 'inspector01', label: 'Inspector' },
];

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={homePath(user)} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) { setError('Enter your username and password.'); return; }
    setBusy(true); setError(null);
    try {
      const u = await login(username.trim(), password);
      navigate(homePath(u), { replace: true });
    } catch (err) { setError(errText(err)); } finally { setBusy(false); }
  }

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
          <h2>Welcome back</h2>
          <p className="sub">Sign in to the quality portal. Your role decides what you see — no self-selected privileges.</p>
          <form className="login-form" onSubmit={submit} noValidate>
            {error && <div className="login-error" role="alert"><Icon name="alert" size={16} />{error}</div>}
            <div className="field">
              <label htmlFor="username">Username</label>
              <input id="username" className="input" autoComplete="username" required aria-required="true" placeholder="e.g. qe01"
                value={username} onChange={(e) => setUsername(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input id="password" className="input" type="password" autoComplete="current-password" required aria-required="true" placeholder="••••••••••"
                value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <button className="btn btn-primary login-btn" type="submit" disabled={busy}>
              {busy ? <span className="spinner" /> : <>Sign in <Icon name="chevR" size={16} /></>}
            </button>
          </form>
          {SHOW_DEMO && (
          <div className="demo-box">
            <b>Demo accounts · tap to fill</b>
            <div className="demo-users">
              {DEMO.map((d) => (
                <button key={d.username} type="button" className="demo-user"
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
