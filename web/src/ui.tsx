import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from './api';

/* ---------- icons (inline SVG, stroke style) ---------- */
const PATHS: Record<string, ReactNode> = {
  grid: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></>,
  shield: <><path d="M12 3l7 2.5V11c0 4.8-3 8.2-7 10-4-1.8-7-5.2-7-10V5.5z" /><path d="M9 11.5l2.2 2.2L15.5 9.5" /></>,
  clipboard: <><rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4.5V3h6v1.5M9 11h6M9 15h4" /></>,
  factory: <><path d="M3 21V10l6 4v-4l6 4V5h4v16z" /><path d="M7 17h2M12 17h2M17 17h1" /></>,
  box: <><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z" /><path d="M4 7.5l8 4.5 8-4.5M12 12v9" /></>,
  list: <><path d="M8 6h13M8 12h13M8 18h13" /><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01" strokeWidth="2.6" /></>,
  layers: <><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>,
  chart: <><path d="M4 20V10M10 20V4M16 20v-8M22 20H2" /></>,
  users: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20c.8-3.4 3.4-5 6.5-5s5.7 1.6 6.5 5M16 5.2a3.5 3.5 0 0 1 0 6.1M18.5 15.3c1.6.7 2.7 2.2 3.1 4.7" /></>,
  scroll: <><path d="M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6z" /><path d="M9 8h6M9 12h6M9 16h4" /></>,
  gear: <><circle cx="12" cy="12" r="3.2" /><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06A1.7 1.7 0 0 0 15 19.4a1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.51 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9c.23.6.86 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.51 1z" /></>,
  eyeOff: <><path d="M3 3l18 18" /><path d="M10.6 6.1A9.8 9.8 0 0 1 12 6c6.5 0 10 6 10 6a17.6 17.6 0 0 1-3.2 3.5M6.6 6.9A16.9 16.9 0 0 0 2 12s3.5 6 10 6a9.7 9.7 0 0 0 4.4-1" /><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" /></>,
  bell: <><path d="M18 16v-5a6 6 0 1 0-12 0v5l-2 3h16z" /><path d="M10 21a2.2 2.2 0 0 0 4 0" /></>,
  search: <><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.8-3.8" /></>,
  check: <path d="M4 12.5l5 5L20 6.5" />,
  x: <path d="M5 5l14 14M19 5L5 19" />,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.5 2" /></>,
  alert: <><path d="M12 3l10 17H2z" /><path d="M12 10v4M12 17.5h.01" strokeWidth="2.4" /></>,
  download: <><path d="M12 3v12M6.5 10L12 15.5 17.5 10M4 20h16" /></>,
  upload: <><path d="M12 15V3M6.5 8L12 2.5 17.5 8M4 20h16" /></>,
  copy: <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></>,
  qr: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><path d="M14 14h3v3h-3zM21 14v.01M14 21v.01M18 18h3v3h-3z" /></>,
  camera: <><path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z" /><circle cx="12" cy="14" r="3.5" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  refresh: <><path d="M20 12a8 8 0 1 1-2.3-5.6M20 3v4h-4" /></>,
  logout: <><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 8l-4 4 4 4M6 12h10" /></>,
  chevR: <path d="M9 5l7 7-7 7" />,
  chevL: <path d="M15 5l-7 7 7 7" />,
  eye: <><path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>,
  zap: <path d="M13 2L4 14h6l-1 8 9-12h-6z" />,
  award: <><circle cx="12" cy="9" r="6" /><path d="M8.5 14L7 22l5-3 5 3-1.5-8" /></>,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  dots: <><circle cx="12" cy="5" r="1.6" fill="currentColor" stroke="none" /><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none" /><circle cx="12" cy="19" r="1.6" fill="currentColor" stroke="none" /></>,
};
export function Icon({ name, size = 18, className }: { name: string; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">{PATHS[name] ?? PATHS.grid}</svg>
  );
}
export function Logo({ size = 38 }: { size?: number }) {
  // Obsidian Lime: acid-lime tile, black shield + check.
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#DCFF00" />
      <path fill="none" stroke="#0B0C0B" strokeWidth="2.2" strokeLinejoin="round"
        d="M16 5.5l7.5 2.7V15c0 5-3.2 8.6-7.5 10.6C11.7 23.6 8.5 20 8.5 15V8.2z" />
      <path fill="none" stroke="#0B0C0B" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" d="M12.3 15.8l2.7 2.7 4.8-5.6" />
    </svg>
  );
}

/* ---------- toasts ---------- */
interface Toast { id: number; kind: 'success' | 'error' | 'info'; text: string; }
const ToastCtx = createContext<(kind: Toast['kind'], text: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast['kind'], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, kind, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4600);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.kind}`} role={t.kind === 'error' ? 'alert' : undefined}>
            <Icon name={t.kind === 'success' ? 'check' : t.kind === 'error' ? 'alert' : 'bell'} size={16} />
            <span>{t.text}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
export function errText(e: unknown): string {
  if (e instanceof ApiError) {
    // Never leak internal API paths/instructions to the user.
    if (/password change required/i.test(e.message)) {
      return 'Your password must be changed before using the system. Sign out and sign in again to set a new password.';
    }
    const clean = e.message.replace(/;?\s*call\s+(GET|POST|PUT|PATCH|DELETE)\s+\S+/gi, '').trim();
    return e.requestId ? `${clean} (ref ${e.requestId.slice(0, 8)})` : clean;
  }
  return e instanceof Error ? e.message : 'Something went wrong. Please try again.';
}

/* Password input with show/hide eye toggle inside the field. */
export function PasswordField({ id, label, value, onChange, autoComplete, placeholder, hint }: {
  id: string; label: string; value: string; onChange: (v: string) => void;
  autoComplete?: string; placeholder?: string; hint?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="password-wrap">
        <input id={id} className="input" type={show ? 'text' : 'password'} autoComplete={autoComplete}
          required aria-required="true" placeholder={placeholder ?? 'Enter your password'}
          value={value} onChange={(e) => onChange(e.target.value)} />
        <button type="button" className="password-eye" aria-label={show ? 'Hide password' : 'Show password'}
          aria-pressed={show} onClick={() => setShow((s) => !s)}>
          <Icon name={show ? 'eyeOff' : 'eye'} size={18} />
        </button>
      </div>
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

/* ---------- status ---------- */
const STATUS_META: Record<string, { label: string; cls: string; icon: string }> = {
  APPROVED: { label: 'Approved', cls: 'ok', icon: 'check' },
  REJECTED: { label: 'Rejected', cls: 'ng', icon: 'x' },
  UNDER_REVIEW: { label: 'Under Review', cls: 'warn', icon: 'eye' },
  PENDING: { label: 'Pending', cls: 'warn', icon: 'clock' },
  SUBMITTED: { label: 'Submitted', cls: 'info', icon: 'zap' },
  DRAFT: { label: 'Draft', cls: 'muted', icon: 'clipboard' },
  CLOSED: { label: 'Closed', cls: 'muted', icon: 'check' },
  PUBLISHED: { label: 'Published', cls: 'ok', icon: 'check' },
  RETIRED: { label: 'Retired', cls: 'muted', icon: 'x' },
  COMPLETED: { label: 'Completed', cls: 'ok', icon: 'check' },
  FAILED: { label: 'Failed', cls: 'ng', icon: 'alert' },
  RUNNING: { label: 'Running', cls: 'info', icon: 'refresh' },
  QUEUED: { label: 'Queued', cls: 'warn', icon: 'clock' },
};
/** Backend enum -> Title Case label ("UNDER_INSPECTION" -> "Under
 * Inspection"); known acronyms stay upper-case. Display only — values
 * sent back to the API are never derived from this. */
const ACRONYMS = new Set(['FPA', 'NG', 'OK', 'QR', 'ID']);
export function titleCase(value: string | null | undefined): string {
  return (value ?? '').replace(/_/g, ' ').split(' ').filter(Boolean)
    .map((w) => (ACRONYMS.has(w.toUpperCase()) && w === w.toUpperCase()
      ? w : w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()))
    .join(' ');
}
export function StatusPill({ status }: { status: string }) {
  const m = STATUS_META[status] ?? { label: titleCase(status), cls: 'muted', icon: 'clock' };
  return <span className={`pill pill-${m.cls}`}><i className="pill-dot" />{m.label}</span>;
}
export function VerdictPill({ verdict }: { verdict: string | null }) {
  if (!verdict) return <span className="pill pill-muted"><i className="pill-dot" />Not recorded</span>;
  if (verdict === 'PASS' || verdict === 'OK') return <span className="pill pill-ok"><i className="pill-dot" />OK</span>;
  if (verdict === 'NG' || verdict === 'FAIL') return <span className="pill pill-ng"><i className="pill-dot" />NG</span>;
  return <span className="pill pill-info"><i className="pill-dot" />{titleCase(verdict)}</span>;
}

/* ---------- states ---------- */
export function SkeletonRows({ rows = 6 }: { rows?: number }) {
  return <div className="skeleton-wrap" role="status" aria-busy="true" aria-label="Loading">{Array.from({ length: rows }).map((_, i) => <div key={i} className="skeleton-row" style={{ animationDelay: `${i * 70}ms` }} />)}</div>;
}
export function SkeletonCards({ cards = 4 }: { cards?: number }) {
  return <div className="kpi-grid" role="status" aria-busy="true" aria-label="Loading">{Array.from({ length: cards }).map((_, i) => <div key={i} className="skeleton-card" style={{ animationDelay: `${i * 70}ms` }} />)}</div>;
}
export function EmptyState({ icon = 'clipboard', title, hint, action }: { icon?: string; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon name={icon} size={30} /></div>
      <h3>{title}</h3>{hint && <p>{hint}</p>}{action}
    </div>
  );
}
export function ErrorState({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div className="empty empty-error" role="alert">
      <div className="empty-icon"><Icon name="alert" size={30} /></div>
      <h3>Couldn’t load this</h3><p>{errText(error)}</p>
      <button type="button" className="btn btn-primary" onClick={onRetry}><Icon name="refresh" size={15} /> Retry</button>
    </div>
  );
}
export function PageHead({ title, sub, actions }: { title: string; sub?: string; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div><h1>{title}</h1>{sub && <p>{sub}</p>}</div>
      {actions && <div className="page-head-actions">{actions}</div>}
    </div>
  );
}

/* ---------- modal ---------- */
export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose); closeRef.current = onClose;
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const node = ref.current;
    const focusables = () => Array.from(node?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])') ?? []);
    (focusables()[0] ?? node)?.focus();
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') { e.preventDefault(); closeRef.current(); return; }
      if (e.key !== 'Tab') return;
      const items = focusables();
      if (items.length === 0) return;
      const first = items[0]; const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); previouslyFocused?.focus?.(); };
  }, []);
  return (
    <div className="modal-backdrop" onClick={onClose} role="presentation">
      <div ref={ref} tabIndex={-1} className={`modal ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head"><h2>{title}</h2><button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="x" size={18} /></button></div>
        {children}
      </div>
    </div>
  );
}

/* ---------- formatting ---------- */
// All dates render in Asia/Kolkata, DD/MM/YYYY (HH:mm where time is shown),
// via the central formatter in ./dates — never viewer-local time.
export { fmtDateIST as fmtDay, fmtDateTimeIST as fmtDate, fmtTimeIST as fmtTime } from './dates';
/**
 * Human reference for an inspection row. Drafts have no inspection number
 * yet — show machine + part instead of ever exposing the raw UUID.
 */
export function inspectionRefLabel(r: {
  inspection_number?: string | null; machine_code?: string | null;
  part_number?: string | null; status?: string | null;
}): string {
  if (r.inspection_number) return r.inspection_number;
  const bits = [r.machine_code, r.part_number].filter(Boolean);
  if (bits.length > 0) return bits.join(' · ');
  return r.status === 'DRAFT' ? 'Draft inspection' : 'Inspection';
}
export const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`);
export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return '—';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
export function ageLabel(hours: number | null): string {
  if (hours === null) return '—';
  if (hours < 1) return `${Math.round(hours * 60)} min`;
  if (hours < 48) return `${hours.toFixed(1)} h`;
  return `${(hours / 24).toFixed(1)} d`;
}
/**
 * Avatar initials: first letter/digit of the first two words.
 * Leading/extra spaces or punctuation must not eat a slot
 * ("  Quality  Manager" -> "QM", not "Q"); empty name -> "?".
 */
export function initials(name: string): string {
  const letters = name.split(/\s+/)
    .map((w) => w.match(/[\p{L}\p{N}]/u)?.[0])
    .filter((c): c is string => !!c)
    .slice(0, 2);
  return letters.length ? letters.join('').toUpperCase() : '?';
}
