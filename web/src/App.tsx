import { Component, Suspense, lazy, useEffect, useRef, useState, type ReactNode } from 'react';
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from './auth';
import { api } from './api';
import { can, canAny, canBulkImport, canQrLabels, canViewContainment, canViewGauges, canViewNcr, canViewPatrol, canViewChangeover, canViewSuppliers, canViewIqc, canViewSqmReports, canViewGoldenSamples, canViewGrades, canViewIntelligence, canViewReports, canViewReviewQueue, canViewSopVault, canViewDispatch, homePath, isInspectorOnly, isStoreReceiverOnly, navGroupsFor, primaryRoleLabel, canViewSkillMatrix, canViewCopq, canViewComplaints, canViewMolds } from './permissions';
import { Icon, Logo, Modal, initials } from './ui';
import CommandSearch from './CommandSearch';
import CopilotDrawer, { AiCopilotTrigger } from './ai/CopilotDrawer';
import { useAiHealth } from './ai/aiApi';
import type { User } from './types';
import { useReviewCounts } from './reviewCount';
import { applyTheme, effectiveTheme, saveTheme, storedTheme, useThemeName } from './theme';

const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Inspections = lazy(() => import('./pages/Inspections'));
const InspectionDetail = lazy(() => import('./pages/InspectionDetail'));
const ReviewQueue = lazy(() => import('./pages/ReviewQueue'));
const Machines = lazy(() => import('./pages/Machines'));
const Parts = lazy(() => import('./pages/Parts'));
const Templates = lazy(() => import('./pages/Templates'));
const GoldenSamples = lazy(() => import('./pages/GoldenSamples'));
const Grades = lazy(() => import('./pages/Grades'));
const Reports = lazy(() => import('./pages/Reports'));
const QualityIntelligence = lazy(() => import('./pages/QualityIntelligence'));
const Users = lazy(() => import('./pages/Users'));
const Audit = lazy(() => import('./pages/Audit'));
const Settings = lazy(() => import('./pages/Settings'));
const Notifications = lazy(() => import('./pages/Notifications'));
const BulkImport = lazy(() => import('./pages/BulkImport'));
const QrLabels = lazy(() => import('./pages/QrLabels'));
const Gauges = lazy(() => import('./pages/Gauges'));
const Molds = lazy(() => import('./pages/Molds'));
const ShopFloorTv = lazy(() => import('./pages/ShopFloorTv'));
const Containment = lazy(() => import('./pages/Containment'));
const NcrCapa = lazy(() => import('./pages/NcrCapa'));
const Complaints = lazy(() => import('./pages/Complaints'));
const Patrol = lazy(() => import('./pages/Patrol'));
const Changeover = lazy(() => import('./pages/Changeover'));
const Suppliers = lazy(() => import('./pages/Suppliers'));
const IncomingInspection = lazy(() => import('./pages/IncomingInspection'));
const SupplierReports = lazy(() => import('./pages/SupplierReports'));
const SopVault = lazy(() => import('./pages/SopVault'));
const DispatchGate = lazy(() => import('./pages/DispatchGate'));
const SkillMatrix = lazy(() => import('./pages/SkillMatrix'));
const Copq = lazy(() => import('./pages/Copq'));

/** Last-resort render-error fallback: a crashed page must never
 * white-screen the portal. Keyed by pathname in App so navigating
 * away clears it; Reload re-mounts the whole app. */
export class ErrorBoundary extends Component<
  { children: ReactNode }, { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: unknown) { console.error('Web render error', error); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="error-boundary" role="alert">
        <div className="empty-icon"><Icon name="alertTriangle" size={30} /></div>
        <h1>This page hit a problem</h1>
        <p>The rest of the portal is unaffected. Reload the page, or go back to your home screen and try again. If it keeps happening, tell Quality IT which page you were on.</p>
        <div className="row-actions">
          <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
            <Icon name="sync" size={15} /> Reload page
          </button>
          <a className="btn" href="/">Go to my home</a>
        </div>
      </div>
    );
  }
}

/** Every route change starts at the top (the shell keeps one window
 * scroller; without this a long page left the next page mid-scroll). */
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
}

function Guard({ allow, children }: { allow: (u: User) => boolean; children: ReactNode }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  // Forced password change: every API call would 403 — send the user to
  // the change-password form instead of a portal full of error states.
  if (user.must_change_password) return <Navigate to="/login" replace />;
  if (!allow(user)) {
    return (
      <div className="empty" role="alert">
        <div className="empty-icon"><Icon name="lock" size={30} /></div>
        <h3>No access to this section</h3>
        <p>Your role ({primaryRoleLabel(user)}) does not include this area. The backend enforces the same rule — hiding is only for clarity.</p>
        <NavLink className="btn btn-primary" to={homePath(user)}>Go to my home</NavLink>
      </div>
    );
  }
  return <>{children}</>;
}

const TITLES: [string, string, string][] = [
  ['/dashboard', 'Quality Dashboard', 'Monitor · Analyse · Ensure quality'],
  ['/reviews', 'Quality Review', 'Decide with full evidence'],
  ['/inspections', 'Inspections', 'First Piece Approval register'],
  ['/containment', 'Containment / Quarantine', 'NG hold · Custody ledger · Four-eyes release'],
  ['/ncr', 'NCR / 8D CAPA', 'Severity-based · 5-Why · Effectiveness gate'],
  ['/complaints', 'Customer Complaints & Debit Notes', 'D3/D4/D6/D8 SLA · Linked 8D · QM four-eyes debit note'],
  ['/patrol', 'Patrol Inspection', '2-hourly IST · Running machines only'],
  ['/changeover', 'Changeover Clearance', 'Anti-mix barcode guard · Four-eyes sign-off'],
  ['/suppliers', 'Suppliers / GRN', 'Approved Supplier List · Store receiving · Pending IQC lots'],
  ['/iqc', 'Incoming Inspection (IQC)', 'Pending GRNs · Active IQC · Batch register · Release gate'],
  ['/suppliers/reports', 'Supplier Reports', 'Scorecard · SCAR · Genealogy · S1–S4'],
  ['/machines', 'Machines', 'Stations · QR identity'],
  ['/parts', 'Parts', 'Part numbers & revisions'],
  ['/golden-samples', 'Golden Samples', 'Master reference photos · visual aid only'],
  ['/templates', 'Templates & Checkpoints', 'FPA checkpoint configuration'],
  ['/grades', 'Surface Grades', 'Grade A / B / C references'],
  ['/reports', 'Reports', 'R1–R10 · Excel & PDF'],
  ['/intelligence', 'Quality Intelligence', 'Repeat defects · Machine health · Handover'],
  ['/users', 'Users', 'Accounts & roles'],
  ['/audit', 'Audit Logs', 'Tamper-evident history'],
  ['/settings', 'Settings', 'System & quality policy'],
  ['/bulk-import', 'Bulk Import', 'Machines · Parts · Checkpoints from Excel'],
  ['/qr-labels', 'QR Labels', 'Print-ready machine QR labels'],
  ['/gauges', 'Gauge Calibration', 'Gauge master · Calibration validity · Expiry reports'],
  ['/molds', 'Mold Life & PM', 'Shot-count PM · Lifetime wear · Release lock'],
  ['/notifications', 'Notifications', 'Your quality inbox'],
  ['/sop-vault', 'SOP Vault', 'Controlled SOP PDFs · QM approve & swap rev'],
  ['/dispatch-gate', 'Dispatch Gate', 'Label verification · Fail-closed · QM waiver'],
  ['/skill-matrix', 'Operator Skill Matrix', 'ILUO levels · Expiry · Single-point risk'],
  ['/copq', 'COPQ Cockpit', 'Cost of poor quality · ₹ Pareto · UNPRICED honest'],
];

// Last shell route, module-level: Shell remounts per route, so a ref
// would reset; this survives remounts but resets on full reload.
let lastShellPath: string | null = null;

function Shell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  // Daylight is per-device, not a settings permission: the toggle lives
  // in the shell so Inspectors/QEs (no settings:read, bright shop
  // floor) can switch too. Settings keeps the same control.
  const theme = useThemeName();
  const navigate = useNavigate();
  const location = useLocation();
  // Sign-out confirm modal (PDF p.16) — UI state only; the logout
  // call itself is unchanged and runs only on explicit confirm.
  const [confirmSignOut, setConfirmSignOut] = useState(false);
  // AI Copilot drawer (draft-only). Health gate hides every trigger
  // when AI_ENABLED is off; mounted in Shell only, so /tv makes zero
  // AI calls.
  const { aiEnabled, health: aiHealth } = useAiHealth(!!user);
  const [aiOpen, setAiOpen] = useState(false);
  const [aiQuery, setAiQuery] = useState('');
  const [aiQueryKey, setAiQueryKey] = useState(0);
  const openAi = (query = '') => {
    if (query) { setAiQuery(query); setAiQueryKey((k) => k + 1); }
    setAiOpen(true);
  };
  const [navOpen, setNavOpen] = useState(false);
  const navToggleRef = useRef<HTMLButtonElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  // Route change: move focus to main so keyboard/screen-reader users
  // start at the new page content, not on the (now stale) nav link.
  // Comparing against the last shell path keeps initial load — and
  // StrictMode's double effect — from stealing focus, so the skip
  // link stays the first Tab stop.
  useEffect(() => {
    const changed = lastShellPath !== null && lastShellPath !== location.pathname;
    lastShellPath = location.pathname;
    if (!changed) return;
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [location.pathname]);
  // Drawer (<=1024px) closes on navigation and on Escape; while open the
  // page behind it must not scroll, focus is trapped inside the drawer,
  // and closing returns focus to the hamburger so keyboard users are
  // not dropped at the top of the page.
  useEffect(() => { setNavOpen(false); }, [location.pathname]);
  // Sign-out confirm: lock background scroll while open (same pattern
  // as Modal / nav drawer / command search); restored on close.
  useEffect(() => {
    if (!confirmSignOut) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = prevOverflow; };
  }, [confirmSignOut]);
  useEffect(() => {
    if (!navOpen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const drawer = sidebarRef.current;
    const focusables = () => Array.from(drawer?.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])') ?? [])
      .filter((el) => el.offsetParent !== null || el === document.activeElement);
    // Land on the close button: first stop, obvious way out.
    requestAnimationFrame(() => {
      drawer?.querySelector<HTMLElement>('.nav-close')?.focus();
    });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setNavOpen(false); navToggleRef.current?.focus(); return; }
      if (e.key !== 'Tab') return;
      const items = focusables();
      if (items.length === 0) return;
      const first = items[0]; const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!drawer?.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener('keydown', onKey);
    };
  }, [navOpen]);

  // Exact open-review total, shared cache with the queue chips
  // (see reviewCount.ts). Shown to reviewers and read-only Admin alike.
  const reviewQ = useReviewCounts(!!user && canViewReviewQueue(user));
  const unreadQ = useQuery({
    queryKey: ['unread-count'],
    queryFn: () => api<{ unread_count: number }>('/notifications/unread-count'),
    enabled: !!user,
    staleTime: 30_000,
  });

  if (!user) return <Navigate to="/login" replace />;
  const title = TITLES.filter(([p]) => location.pathname.startsWith(p))
    .sort((a, b) => b[0].length - a[0].length)[0];
  const reviewCount = reviewQ.data?.all ?? 0;
  const reviewBadge = reviewCount;
  const unread = unreadQ.data?.unread_count ?? 0;

  return (
    <div className="shell">
      <a className="skip-link" href="#main-content"
        onClick={(e) => { e.preventDefault(); mainRef.current?.focus(); }}>
        Skip to main content
      </a>
      <aside id="primary-nav" ref={sidebarRef} className={`sidebar ${navOpen ? 'open' : ''}`}>
        <div className="brand">
          <Logo size={42} />
          <div className="brand-text">
            <div className="brand-name">Digital FPA</div>
            <div className="brand-sub">Inspection System</div>
          </div>
          <button type="button" className="icon-btn nav-close" aria-label="Close navigation"
            onClick={() => { setNavOpen(false); navToggleRef.current?.focus(); }}>
            <Icon name="x" size={18} />
          </button>
        </div>
        <nav className="nav" aria-label="Primary">
          {navGroupsFor(user).map((g) => (
            <div key={g.label} className="nav-group" role="group" aria-label={g.label}>
              <div className="nav-label">{g.label}</div>
              {g.items.map((n) => (
                <NavLink key={n.to} to={n.to} end={n.to === '/suppliers' || n.to === '/suppliers/reports'} title={n.to === '/inspections' && isInspectorOnly(user) ? 'My Inspections' : n.label}
                  className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
                  <Icon name={n.icon} size={18} />
                  <span className="nav-item-label">{n.to === '/inspections' && isInspectorOnly(user) ? 'My Inspections' : n.label}</span>
                  {n.badge === 'review' && reviewCount > 0 && <span className="nav-badge coral" aria-label={`${reviewBadge} awaiting review`}>{reviewBadge}</span>}
                  {n.badge === 'notifications' && unread > 0 && <span className="nav-badge sky" aria-label={`${unread} unread notifications`}>{unread}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          {aiEnabled && (
            <div style={{ marginBottom: 12 }}>
              <AiCopilotTrigger onOpen={() => openAi()} />
            </div>
          )}
          <div className="quality-card">
            <b><Icon name="review" size={16} /> Quality First, Always</b>
            <p>Digital First Piece Approval — zero defects reach production.</p>
          </div>
        </div>
      </aside>

      {navOpen && <button type="button" className="nav-backdrop" aria-label="Close navigation"
        onClick={() => { setNavOpen(false); navToggleRef.current?.focus(); }} />}
      <div className="main">
        <header className="topbar">
          <button type="button" ref={navToggleRef} className="icon-btn nav-toggle" aria-label="Open navigation"
            aria-expanded={navOpen} aria-controls="primary-nav" onClick={() => setNavOpen(true)}>
            <Icon name="menu" size={19} />
          </button>
          <div className="topbar-title" title={title ? `${title[1]} — ${title[2]}` : 'Digital FPA'}>{title?.[1] ?? 'Digital FPA'}<span>{title?.[2] ?? ''}</span></div>
          <span className={`live-pill ${unreadQ.isError ? 'live-pill-down' : ''}`}
            title={unreadQ.isError ? 'Connection to the server is interrupted' : 'Connected — data refreshes automatically'}>
            <i aria-hidden="true" />{unreadQ.isError ? 'Reconnecting' : 'Live'}
          </span>
          <div className="topbar-search">
            <CommandSearch user={user} aiEnabled={aiEnabled}
              onAskAi={(q) => openAi(q)} />
          </div>
          <div className="topbar-right">
            <button type="button" className="icon-btn theme-btn"
              aria-label={theme === 'daylight' ? 'Switch to Obsidian (dark)' : 'Switch to Daylight (bright areas)'}
              aria-pressed={theme === 'daylight'}
              title={theme === 'daylight' ? 'Obsidian (dark)' : 'Daylight (bright areas)'}
              onClick={() => saveTheme(theme === 'daylight' ? 'obsidian' : 'daylight')}>
              <Icon name={theme === 'daylight' ? 'moon' : 'sun'} size={19} />
            </button>
            <button type="button" className="icon-btn bell-btn" aria-label={`Notifications${unread ? `, ${unread} unread` : ''}`} onClick={() => navigate('/notifications')}>
              <Icon name="alerts" size={19} />{unread > 0 && <span className="dot" aria-hidden="true" />}
            </button>
            <div className="user-chip" title={`${user.full_name} · ${primaryRoleLabel(user)}`}>
              <span className="avatar" aria-hidden="true">{initials(user.full_name)}</span>
              <span><b>{user.full_name}</b><span>{primaryRoleLabel(user)}</span></span>
            </div>
            <button type="button" className="icon-btn signout-btn" aria-label="Sign out" title="Sign out"
              aria-haspopup="dialog" onClick={() => setConfirmSignOut(true)}>
              <Icon name="logout" size={18} /><span className="signout-label">Sign out</span>
            </button>
          </div>
        </header>
        <main id="main-content" ref={mainRef} tabIndex={-1} className="content" key={location.pathname}>{children}</main>
      </div>

      {/* Drawer stays mounted even if health flips off mid-question:
          unmounting on !aiEnabled destroyed the typed question and
          answer. Triggers/cmdk above hide on !aiEnabled (flag +
          healthy); the closed drawer makes no AI calls. */}
      <CopilotDrawer open={aiOpen} onClose={() => setAiOpen(false)}
          health={aiHealth}
          scopeLabel={`Grounded: ${title?.[1] ?? 'Digital FPA'} · role-scoped${
            aiHealth?.scopeDocs != null ? ` · ${aiHealth.scopeDocs} current docs` : ' current docs'}`}
          context={{
            route: location.pathname,
            inspection_id: location.pathname.startsWith('/inspections/')
              ? location.pathname.split('/')[2] : null,
            ncr_id: new URLSearchParams(location.search).get('id')
              && location.pathname.startsWith('/ncr')
              ? new URLSearchParams(location.search).get('id') : null,
            machine_code: new URLSearchParams(location.search).get('machine'),
            part_number: new URLSearchParams(location.search).get('part'),
          }}
        initialQuery={aiQuery} initialQueryKey={aiQueryKey} />

      {confirmSignOut && (
        <Modal title="Sign out of Digital FPA?" onClose={() => setConfirmSignOut(false)}>
          <div className="signout-eyebrow">Session</div>
          <p>Your session on this device will end. Unsaved work in open forms may be lost.</p>
          <div className="signout-actions">
            <button type="button" className="btn btn-stay"
              onClick={() => setConfirmSignOut(false)}>
              Stay signed in
            </button>
            <button type="button" className="btn btn-signout-confirm"
              onClick={async () => { await logout(); navigate('/login', { replace: true }); }}>
              Sign out
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

const fallback = <div className="center-load"><span className="spinner" />Loading…</div>;

export default function App() {
  const { user } = useAuth();
  const location = useLocation();
  // Daylight is a per-device preference; the TV wallboard stays obsidian.
  useEffect(() => {
    applyTheme(effectiveTheme(location.pathname, storedTheme()));
  }, [location.pathname]);
  // Document title follows the route (tab/history/screen-reader context).
  useEffect(() => {
    const p = location.pathname;
    const page = p.startsWith('/login') ? 'Sign in'
      : p.startsWith('/tv') ? 'Shop Floor TV'
        : TITLES.filter(([path]) => p.startsWith(path))
            .sort((a, b) => b[0].length - a[0].length)[0]?.[1];
    document.title = page ? `${page} · Digital FPA` : 'Digital FPA — Inspection Portal';
  }, [location.pathname]);
  return (
    <ErrorBoundary key={location.pathname}>
    <ScrollToTop />
    <Suspense fallback={fallback}>
      <Routes>
        <Route path="/login" element={<Login />} />
        {/* Factory TV wallboard: full-screen read-only, outside Shell
            (no nav) and NO login (Ajju explicit) — Guard would bounce
            an unauthenticated TV to /login. It reads only the
            allowlist-sanitized public feed (zero PII). */}
        <Route path="/tv" element={<ShopFloorTv />} />
        <Route path="/" element={<Navigate to={user ? homePath(user) : '/login'} replace />} />
        <Route path="/dashboard" element={<Shell><Guard allow={(u) => can(u, 'dashboard:read')}><Dashboard /></Guard></Shell>} />
        <Route path="/reviews" element={<Shell><Guard allow={(u) => canViewReviewQueue(u)}><ReviewQueue /></Guard></Shell>} />
        <Route path="/inspections" element={<Shell><Guard allow={(u) => can(u, 'inspections:read')}><Inspections /></Guard></Shell>} />
        <Route path="/inspections/:id" element={<Shell><Guard allow={(u) => can(u, 'inspections:read')}><InspectionDetail /></Guard></Shell>} />
        <Route path="/containment" element={<Shell><Guard allow={(u) => canViewContainment(u)}><Containment /></Guard></Shell>} />
        <Route path="/ncr" element={<Shell><Guard allow={(u) => canViewNcr(u)}><NcrCapa /></Guard></Shell>} />
        <Route path="/complaints" element={<Shell><Guard allow={(u) => canViewComplaints(u)}><Complaints /></Guard></Shell>} />
        <Route path="/patrol" element={<Shell><Guard allow={(u) => canViewPatrol(u)}><Patrol /></Guard></Shell>} />
        <Route path="/changeover" element={<Shell><Guard allow={(u) => canViewChangeover(u)}><Changeover /></Guard></Shell>} />
        <Route path="/suppliers" element={<Shell><Guard allow={(u) => canViewSuppliers(u)}><Suppliers /></Guard></Shell>} />
        <Route path="/iqc" element={<Shell><Guard allow={(u) => canViewIqc(u)}><IncomingInspection /></Guard></Shell>} />
        <Route path="/suppliers/reports" element={<Shell><Guard allow={(u) => canViewSqmReports(u)}><SupplierReports /></Guard></Shell>} />
        <Route path="/machines" element={<Shell><Guard allow={(u) => can(u, 'machines:read') && !isInspectorOnly(u)}><Machines /></Guard></Shell>} />
        <Route path="/parts" element={<Shell><Guard allow={(u) => can(u, 'parts:read') && !isInspectorOnly(u) && !isStoreReceiverOnly(u)}><Parts /></Guard></Shell>} />
        <Route path="/golden-samples" element={<Shell><Guard allow={(u) => canViewGoldenSamples(u)}><GoldenSamples /></Guard></Shell>} />
        <Route path="/templates" element={<Shell><Guard allow={(u) => can(u, 'templates:read') && !isInspectorOnly(u)}><Templates /></Guard></Shell>} />
        <Route path="/grades" element={<Shell><Guard allow={(u) => canViewGrades(u)}><Grades /></Guard></Shell>} />
        <Route path="/reports" element={<Shell><Guard allow={(u) => canViewReports(u)}><Reports /></Guard></Shell>} />
        <Route path="/intelligence" element={<Shell><Guard allow={(u) => canViewIntelligence(u)}><QualityIntelligence /></Guard></Shell>} />
        <Route path="/users" element={<Shell><Guard allow={(u) => can(u, 'users:read') && !isInspectorOnly(u)}><Users /></Guard></Shell>} />
        <Route path="/audit" element={<Shell><Guard allow={(u) => can(u, 'audit:read') && !isInspectorOnly(u)}><Audit /></Guard></Shell>} />
        <Route path="/settings" element={<Shell><Guard allow={(u) => canAny(u, ['settings:read', 'settings:manage']) && !isInspectorOnly(u)}><Settings /></Guard></Shell>} />
        <Route path="/bulk-import" element={<Shell><Guard allow={(u) => canBulkImport(u)}><BulkImport /></Guard></Shell>} />
        <Route path="/qr-labels" element={<Shell><Guard allow={(u) => canQrLabels(u)}><QrLabels /></Guard></Shell>} />
        <Route path="/gauges" element={<Shell><Guard allow={(u) => canViewGauges(u)}><Gauges /></Guard></Shell>} />
        <Route path="/molds" element={<Shell><Guard allow={(u) => canViewMolds(u)}><Molds /></Guard></Shell>} />
        <Route path="/notifications" element={<Shell><Guard allow={() => true}><Notifications /></Guard></Shell>} />
        <Route path="/sop-vault" element={<Shell><Guard allow={(u) => canViewSopVault(u)}><SopVault /></Guard></Shell>} />
        <Route path="/dispatch-gate" element={<Shell><Guard allow={(u) => canViewDispatch(u)}><DispatchGate /></Guard></Shell>} />
        <Route path="/skill-matrix" element={<Shell><Guard allow={(u) => canViewSkillMatrix(u)}><SkillMatrix /></Guard></Shell>} />
        <Route path="/copq" element={<Shell><Guard allow={(u) => canViewCopq(u)}><Copq /></Guard></Shell>} />
        <Route path="*" element={<Navigate to={user ? homePath(user) : '/login'} replace />} />
      </Routes>
    </Suspense>
    </ErrorBoundary>
  );
}
