import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from './api';

/* ---------- icons: unified monoline system (Iconography v1.0) ----------
 * One 24x24 Lucide-spec family, round caps/joins, optical stroke
 * (<=16px: 1.6 · 18-24px: 1.75 · >=28px: 1.6). Zero-dependency MIT
 * Lucide geometry + one custom glyph (moulding press). Acid-lime is an
 * action accent only: glyphs sit in calm tonal tiles, never neon
 * circles. Every key owns one meaning — no overloaded factory/award/zap. */
const PATHS = {
  dashboard: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /></>,
  home: <><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><path d="M9 22V12h6v10" /></>,
  history: <><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5M12 7v5l4 2" /></>,
  review: <><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /><path d="m9 12 2 2 4-4" /></>,
  shield: <path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" />,
  inspections: <><rect x="8" y="2" width="8" height="4" rx="1" /><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" /><path d="m9 14 2 2 4-4" /></>,
  clipboardList: <><rect x="8" y="2" width="8" height="4" rx="1" /><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M12 11h4M12 16h4M8 11h.01M8 16h.01" /></>,
  tv: <><rect x="2" y="7" width="20" height="14" rx="2" /><path d="m17 2-5 5-5-5" /></>,
  alerts: <><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" /></>,
  profile: <><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></>,
  settings: <><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" /><circle cx="12" cy="12" r="3" /></>,
  search: <><circle cx="11" cy="11" r="8" /><path d="m21 21-4.3-4.3" /></>,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  logout: <><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" /></>,
  /* Custom press: clamp platens, dual tie-bars, centre mould cavity. */
  moulding: <><path d="M3 4h18M3 20h18M6 4v16M18 4v16" /><rect x="9" y="9" width="6" height="6" rx="1" /><path d="M12 4v5M12 15v5" /></>,
  assembly: <><rect x="3" y="3" width="8" height="8" rx="2" /><path d="M7 11v4a2 2 0 0 0 2 2h4" /><rect x="13" y="13" width="8" height="8" rx="2" /></>,
  firewall: <><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /><path d="m9 12 2 2 4-4" /></>,
  area: <><path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z" /><path d="M2 22h20M10 6h4M10 10h4M10 14h4M10 18h4" /></>,
  machine: <><rect x="4" y="4" width="16" height="16" rx="2" /><rect x="9" y="9" width="6" height="6" /><path d="M9 2v2M15 2v2M9 20v2M15 20v2M2 9h2M2 15h2M20 9h2M20 15h2" /></>,
  part: <><path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z" /><path d="M12 22V12M3.3 7 12 12l8.7-5" /></>,
  goldenSample: <><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2" /><circle cx="12" cy="12" r="3.2" /><circle cx="12" cy="12" r="0.6" fill="currentColor" /></>,
  template: <><path d="M13 5h8M13 12h8M13 19h8" /><path d="m3 17 2 2 4-4M3 7l2 2 4-4" /></>,
  grade: <><path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z" /><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65M22 12.65l-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65" /></>,
  gauge: <><path d="m12 14 4-4" /><path d="M3.34 19a10 10 0 1 1 17.32 0" /></>,
  qr: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><path d="M14 14h3v3h-3zM21 14v.01M14 21v.01M18 18h3v3h-3z" /></>,
  barcode: <path d="M3 5v14M7.5 5v14M11 5v14M14.5 5v14M18 5v14M21 5v14" />,
  camera: <><path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z" /><circle cx="12" cy="13" r="3" /></>,
  image: <><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21" /></>,
  mic: <><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" /><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3" /></>,
  file: <><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" /><path d="M14 2v4a2 2 0 0 0 2 2h4M10 9H8M16 13H8M16 17H8" /></>,
  pencil: <><path d="M21.17 6.83a2.83 2.83 0 1 0-4-4L3.83 16.17a2 2 0 0 0-.5 1.08L2.5 21.5l4.25-.83a2 2 0 0 0 1.08-.5z" /><path d="m15 5 4 4" /></>,
  keyboard: <><rect x="2" y="6" width="20" height="12" rx="2" /><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M6 14h.01M18 14h.01M9 14h6" /></>,
  check: <path d="M20 6 9 17l-5-5" />,
  checkCircle: <><circle cx="12" cy="12" r="10" /><path d="m9 12 2 2 4-4" /></>,
  x: <path d="M18 6 6 18M6 6l12 12" />,
  xCircle: <><circle cx="12" cy="12" r="10" /><path d="m15 9-6 6M9 9l6 6" /></>,
  alertTriangle: <><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" /><path d="M12 9v4M12 17h.01" /></>,
  clock: <><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></>,
  eye: <><path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0" /><circle cx="12" cy="12" r="3" /></>,
  eyeOff: <><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10.3 6.5 10.3 7a13.16 13.16 0 0 1-3.2 3.5M6.61 6.61A13.53 13.53 0 0 0 1.7 12c.3.5 3.3 7 10.3 7 1.5 0 2.8-.3 4-.8M9.88 9.88a3 3 0 1 0 4.24 4.24" /><path d="m2 2 20 20" /></>,
  lock: <><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></>,
  analytics: <path d="M3 3v18h18M18 17V9M13 17V5M8 17v-3" />,
  copq: <><path d="M6 3h12M6 8h12M6 13h3" /><path d="M9 13c6.67 0 6.67-10 0-10" /><path d="m6 13 8.5 8" /></>,
  intelligence: <path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" />,
  handover: <path d="m16 3 4 4-4 4M20 7H4M8 21l-4-4 4-4M4 17h16" />,
  change4m: <><circle cx="5" cy="6" r="3" /><circle cx="19" cy="18" r="3" /><path d="M12 6h5a2 2 0 0 1 2 2v7M12 18H7a2 2 0 0 1-2-2V9" /></>,
  report: <><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" /><path d="M14 2v4a2 2 0 0 0 2 2h4M8 13h2M14 13h2M8 17h2M14 17h2" /></>,
  audit: <><path d="M14 2v4a2 2 0 0 0 2 2h4" /><path d="M4.26 19.1A2 2 0 0 0 6 20h6.5M6 2h8l6 6v3.5M14.5 21.5a4.5 4.5 0 1 1 5.5-5.5" /><path d="M17.5 13.5V16l2 1" /></>,
  users: <><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" /></>,
  wifiOff: <><path d="m2 2 20 20M8.5 16.5a5 5 0 0 1 7 0M2 8.82a15 15 0 0 1 4.17-2.65M10.66 5c4.01-.36 8.14.9 11.34 3.76M16.85 11.25a10 10 0 0 1 2.22 1.68M5 13a10 10 0 0 1 5.24-2.76" /><path d="M12 20h.01" /></>,
  sync: <><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" /><path d="M21 3v5h-5M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" /><path d="M8 16H3v5" /></>,
  upload: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></>,
  download: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" /></>,
  copy: <><rect x="8" y="8" width="14" height="14" rx="2" /><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" /></>,
  plus: <path d="M5 12h14M12 5v14" />,
  sliders: <path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4" />,
  send: <><path d="m22 2-7 20-4-9-9-4Z" /><path d="M22 2 11 13" /></>,
  arrowUpRight: <path d="M7 7h10v10M7 17 17 7" />,
  arrowRight: <path d="M5 12h14M12 5l7 7-7 7" />,
  arrowLeft: <path d="M19 12H5M12 19l-7-7 7-7" />,
  arrowUp: <path d="M12 19V5M5 12l7-7 7 7" />,
  arrowDown: <path d="M12 5v14M19 12l-7 7-7-7" />,
  chevronRight: <path d="m9 18 6-6-6-6" />,
  chevronLeft: <path d="m15 18-6-6 6-6" />,
  moreVertical: <><circle cx="12" cy="12" r="1" fill="currentColor" /><circle cx="12" cy="5" r="1" fill="currentColor" /><circle cx="12" cy="19" r="1" fill="currentColor" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" /></>,
  moon: <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />,
} satisfies Record<string, ReactNode>;
export type IconName = keyof typeof PATHS;
export const ICON_NAMES = Object.keys(PATHS) as IconName[];
/** Optical stroke hierarchy: micro and hero sizes run slightly lighter
 * so 14px and 40px renders carry the same visual weight. */
export function iconStrokeWidth(size: number): number {
  return size <= 16 || size >= 28 ? 1.6 : 1.75;
}
export function Icon({ name, size = 18, className }: { name: IconName | string; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={iconStrokeWidth(size)} strokeLinecap="round" strokeLinejoin="round"
      className={className} aria-hidden="true" focusable="false" data-icon={name}>
      {PATHS[name as IconName] ?? PATHS.dashboard}
    </svg>
  );
}
/** Distinct production-area glyph: backend code first, then name.
 * Moulding = custom press, Assembly = workflow, Firewall = shield-check,
 * anything else = neutral building (never a repeated factory). */
export function areaIcon(area: { code?: string | null; name?: string | null }): IconName {
  const key = `${area.code ?? ''} ${area.name ?? ''}`.toLowerCase();
  if (/mld|mould|mold/.test(key)) return 'moulding';
  if (/asm|assembl|online/.test(key)) return 'assembly';
  if (/fwl|firewall/.test(key)) return 'firewall';
  return 'area';
}
/** Calm tonal rounded-square container (36-40px, r=10-12px). Colour comes
 * from CSS tokens so daylight inverts the tile, never the semantics. */
export function IconTile({ name, size = 38, iconSize = 20, className }: {
  name: IconName | string; size?: number; iconSize?: number; className?: string;
}) {
  return (
    <span className={`icon-tile ${className ?? ''}`} style={{ width: size, height: size }} aria-hidden="true">
      <Icon name={name} size={iconSize} />
    </span>
  );
}
export function Logo({ size = 38 }: { size?: number }) {
  // Brand tile is one of only two solid acid-lime surfaces allowed.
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
            <Icon name={t.kind === 'success' ? 'check' : t.kind === 'error' ? 'alertTriangle' : 'alerts'} size={16} />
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
  SUBMITTED: { label: 'Submitted', cls: 'info', icon: 'send' },
  DRAFT: { label: 'Draft', cls: 'muted', icon: 'clipboardList' },
  CLOSED: { label: 'Closed', cls: 'muted', icon: 'check' },
  PUBLISHED: { label: 'Published', cls: 'ok', icon: 'check' },
  RETIRED: { label: 'Retired', cls: 'muted', icon: 'x' },
  COMPLETED: { label: 'Completed', cls: 'ok', icon: 'check' },
  FAILED: { label: 'Failed', cls: 'ng', icon: 'alertTriangle' },
  RUNNING: { label: 'Running', cls: 'info', icon: 'sync' },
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
export function EmptyState({ icon = 'clipboardList', title, hint, action }: { icon?: string; title: string; hint?: string; action?: ReactNode }) {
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
      <div className="empty-icon"><Icon name="alertTriangle" size={30} /></div>
      <h3>Couldn’t load this</h3><p>{errText(error)}</p>
      <button type="button" className="btn btn-primary" onClick={onRetry}><Icon name="sync" size={15} /> Retry</button>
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
    // Lock background scroll while open (same pattern as the nav
    // drawer and command search); restored on close/unmount.
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const node = ref.current;
    const focusables = () => Array.from(node?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])') ?? []);
    // First real field/action, never the header Close (X) button.
    const firstField = focusables().find((el) =>
      el.getAttribute('aria-label') !== 'Close'
      && !el.classList.contains('icon-btn'));
    (firstField ?? focusables()[0] ?? node)?.focus();
    const recapture = (e: FocusEvent) => {
      if (node && !node.contains(e.target as Node)) (firstField ?? node).focus();
    };
    document.addEventListener('focusin', recapture);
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
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('focusin', recapture); document.body.style.overflow = prevOverflow; previouslyFocused?.focus?.(); };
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

/* ---------- performance helpers ---------- */
/** Debounce a fast-changing value (search typing) so server-side
 * search fires once per pause, not once per keystroke. The raw value
 * still drives the input itself; only the query key uses this. */
export function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(t);
  }, [value, delayMs]);
  return debounced;
}

/** True when a capped page (e.g. page_size=200) hides rows. */
export function isTruncated(shown: number | undefined,
  total: number | undefined): boolean {
  return (total ?? 0) > (shown ?? 0);
}

/** Warn instead of silently truncating a capped list at 200 rows:
 * rows beyond the cap are invisible (and, for pending queues,
 * unactionable) until the user narrows the filter. Mirrors the
 * existing Parts/Machines/Users banners. */
export function TruncationBanner({ shown, total, label, hint }: {
  shown: number | undefined; total: number | undefined;
  label: string; hint: string;
}) {
  if (!isTruncated(shown, total)) return null;
  return (
    <div className="banner banner-warn" role="alert"
      style={{ marginBottom: 14 }}>
      <Icon name="alertTriangle" size={18} />
      <div><b>Showing first {shown} of {total} {label}</b>{hint}</div>
    </div>
  );
}
