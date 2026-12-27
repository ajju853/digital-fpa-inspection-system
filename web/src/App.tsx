import { Suspense, lazy, useEffect, useState, type ReactNode } from 'react';
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from './auth';
import { api } from './api';
import { can, canBulkImport, canQrLabels, canViewGauges, canViewGoldenSamples, canViewGrades, canViewIntelligence, homePath, isInspectorOnly, navGroupsFor, primaryRoleLabel } from './permissions';
import { Icon, Logo, initials } from './ui';
import CommandSearch from './CommandSearch';
import type { User } from './types';
import { useReviewCounts } from './reviewCount';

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
const ShopFloorTv = lazy(() => import('./pages/ShopFloorTv'));

function Guard({ allow, children }: { allow: (u: User) => boolean; children: ReactNode }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  // Forced password change: every API call would 403 — send the user to
  // the change-password form instead of a portal full of error states.
  if (user.must_change_password) return <Navigate to="/login" replace />;
  if (!allow(user)) {
    return (
      <div className="empty" role="alert">
        <div className="empty-icon"><Icon name="shield" size={30} /></div>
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
  ['/machines', 'Machines', '41 stations · QR identity'],
  ['/parts', 'Parts', 'Part numbers & revisions'],
  ['/golden-samples', 'Golden Samples', 'Master reference photos · visual aid only'],
  ['/templates', 'Templates & Checkpoints', '20-checkpoint FPA configuration'],
  ['/grades', 'Surface Grades', 'Grade A / B / C references'],
  ['/reports', 'Reports', 'R1–R10 · Excel & PDF'],
  ['/intelligence', 'Quality Intelligence', 'Repeat defects · Machine health · Handover'],
  ['/users', 'Users', 'Accounts & roles'],
  ['/audit', 'Audit Logs', 'Tamper-evident history'],
  ['/settings', 'Settings', 'System & quality policy'],
  ['/bulk-import', 'Bulk Import', 'Machines · Parts · Checkpoints from Excel'],
  ['/qr-labels', 'QR Labels', 'Print-ready machine QR labels'],
  ['/gauges', 'Gauge Calibration', 'Gauge master · Calibration validity · Expiry reports'],
  ['/notifications', 'Notifications', 'Your quality inbox'],
];

function Shell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  // Sign-out confirm modal (PDF p.16) — UI state only; the logout
  // call itself is unchanged and runs only on explicit confirm.
  const [confirmSignOut, setConfirmSignOut] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  // Drawer (<=1024px) closes on navigation and on Escape.
  useEffect(() => { setNavOpen(false); }, [location.pathname]);
  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setNavOpen(false); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [navOpen]);

  // Exact open-review total, shared cache with the queue chips
  // (see reviewCount.ts). Admin has no inspections:review -> off.
  const reviewQ = useReviewCounts(!!user && can(user, 'inspections:review'));
  const unreadQ = useQuery({
    queryKey: ['unread-count'],
    queryFn: () => api<{ unread_count: number }>('/notifications/unread-count'),
    enabled: !!user,
    staleTime: 30_000,
  });

  if (!user) return <Navigate to="/login" replace />;
  const title = TITLES.find(([p]) => location.pathname.startsWith(p));
  const reviewCount = reviewQ.data?.all ?? 0;
  const reviewBadge = reviewCount;
  const unread = unreadQ.data?.unread_count ?? 0;

  return (
    <div className="shell">
      <aside className={`sidebar ${navOpen ? 'open' : ''}`} aria-hidden={undefined}>
        <div className="brand">
          <Logo size={42} />
          <div>
            <div className="brand-name">Digital FPA</div>
            <div className="brand-sub">Inspection System</div>
          </div>
        </div>
        <nav className="nav" aria-label="Primary">
          {navGroupsFor(user).map((g) => (
            <div key={g.label} className="nav-group" role="group" aria-label={g.label}>
              <div className="nav-label">{g.label}</div>
              {g.items.map((n) => (
                <NavLink key={n.to} to={n.to} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
                  <Icon name={n.icon} size={18} />
                  {n.to === '/inspections' && isInspectorOnly(user) ? 'My Inspections' : n.label}
                  {n.badge === 'review' && reviewCount > 0 && <span className="nav-badge coral" aria-label={`${reviewBadge} awaiting review`}>{reviewBadge}</span>}
                  {n.badge === 'notifications' && unread > 0 && <span className="nav-badge sky" aria-label={`${unread} unread notifications`}>{unread}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="quality-card">
            <b><Icon name="shield" size={16} /> Quality First, Always</b>
            <p>Digital First Piece Approval — zero defects reach production.</p>
          </div>
        </div>
      </aside>

      {navOpen && <button type="button" className="nav-backdrop" aria-label="Close navigation"
        onClick={() => setNavOpen(false)} />}
      <div className="main">
        <header className="topbar">
          <button type="button" className="icon-btn nav-toggle" aria-label="Open navigation"
            aria-expanded={navOpen} onClick={() => setNavOpen(true)}>
            <Icon name="menu" size={19} />
          </button>
          <div className="topbar-title">{title?.[1] ?? 'Digital FPA'}<span>{title?.[2] ?? ''}</span></div>
          <span className={`live-pill ${unreadQ.isError ? 'live-pill-down' : ''}`}
            title={unreadQ.isError ? 'Connection to the server is interrupted' : 'Connected — data refreshes automatically'}>
            <i aria-hidden="true" />{unreadQ.isError ? 'Reconnecting' : 'Live'}
          </span>
          <div className="topbar-search"><CommandSearch user={user} /></div>
          <div className="topbar-right">
            <button type="button" className="icon-btn bell-btn" aria-label={`Notifications${unread ? `, ${unread} unread` : ''}`} onClick={() => navigate('/notifications')}>
              <Icon name="bell" size={19} />{unread > 0 && <span className="dot" aria-hidden="true" />}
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
        <main className="content" key={location.pathname}>{children}</main>
      </div>

      {confirmSignOut && (
        <div className="modal-backdrop" role="presentation"
          onClick={() => setConfirmSignOut(false)}
          onKeyDown={(e) => { if (e.key === 'Escape') setConfirmSignOut(false); }}>
          <div className="modal signout-modal" role="dialog" aria-modal="true"
            aria-labelledby="signout-title" onClick={(e) => e.stopPropagation()}>
            <div className="signout-eyebrow">Session</div>
            <h2 id="signout-title">Sign out of Digital FPA?</h2>
            <p>Your session on this device will end. Unsaved work in open forms may be lost.</p>
            <div className="signout-actions">
              <button type="button" className="btn btn-signout-confirm"
                onClick={async () => { await logout(); navigate('/login', { replace: true }); }}>
                Sign out
              </button>
              <button type="button" className="btn btn-stay" autoFocus
                onClick={() => setConfirmSignOut(false)}>
                Stay signed in
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const fallback = <div className="center-load"><span className="spinner" />Loading…</div>;

export default function App() {
  const { user } = useAuth();
  return (
    <Suspense fallback={fallback}>
      <Routes>
        <Route path="/login" element={<Login />} />
        {/* Shop-floor TV: full-screen read-only, outside Shell (no nav) */}
        <Route path="/tv" element={<Guard allow={() => true}><ShopFloorTv /></Guard>} />
        <Route path="/" element={<Navigate to={user ? homePath(user) : '/login'} replace />} />
        <Route path="/dashboard" element={<Shell><Guard allow={(u) => can(u, 'dashboard:read')}><Dashboard /></Guard></Shell>} />
        <Route path="/reviews" element={<Shell><Guard allow={(u) => can(u, 'inspections:review')}><ReviewQueue /></Guard></Shell>} />
        <Route path="/inspections" element={<Shell><Guard allow={(u) => can(u, 'inspections:read')}><Inspections /></Guard></Shell>} />
        <Route path="/inspections/:id" element={<Shell><Guard allow={(u) => can(u, 'inspections:read')}><InspectionDetail /></Guard></Shell>} />
        <Route path="/machines" element={<Shell><Guard allow={(u) => can(u, 'machines:read') && !isInspectorOnly(u)}><Machines /></Guard></Shell>} />
        <Route path="/parts" element={<Shell><Guard allow={(u) => can(u, 'parts:read') && !isInspectorOnly(u)}><Parts /></Guard></Shell>} />
        <Route path="/golden-samples" element={<Shell><Guard allow={(u) => canViewGoldenSamples(u)}><GoldenSamples /></Guard></Shell>} />
        <Route path="/templates" element={<Shell><Guard allow={(u) => can(u, 'templates:read')}><Templates /></Guard></Shell>} />
        <Route path="/grades" element={<Shell><Guard allow={(u) => canViewGrades(u)}><Grades /></Guard></Shell>} />
        <Route path="/reports" element={<Shell><Guard allow={(u) => can(u, 'reports:generate')}><Reports /></Guard></Shell>} />
        <Route path="/intelligence" element={<Shell><Guard allow={(u) => canViewIntelligence(u)}><QualityIntelligence /></Guard></Shell>} />
        <Route path="/users" element={<Shell><Guard allow={(u) => can(u, 'users:read')}><Users /></Guard></Shell>} />
        <Route path="/audit" element={<Shell><Guard allow={(u) => can(u, 'audit:read')}><Audit /></Guard></Shell>} />
        <Route path="/settings" element={<Shell><Guard allow={(u) => can(u, 'settings:read') || can(u, 'settings:manage')}><Settings /></Guard></Shell>} />
        <Route path="/bulk-import" element={<Shell><Guard allow={(u) => canBulkImport(u)}><BulkImport /></Guard></Shell>} />
        <Route path="/qr-labels" element={<Shell><Guard allow={(u) => canQrLabels(u)}><QrLabels /></Guard></Shell>} />
        <Route path="/gauges" element={<Shell><Guard allow={(u) => canViewGauges(u)}><Gauges /></Guard></Shell>} />
        <Route path="/notifications" element={<Shell><Notifications /></Shell>} />
        <Route path="*" element={<Navigate to={user ? homePath(user) : '/login'} replace />} />
      </Routes>
    </Suspense>
  );
}
