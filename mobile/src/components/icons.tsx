/**
 * Unified professional icon system (Digital FPA Iconography v1.0).
 *
 * One monoline family for the whole mobile app: 24x24 viewBox, 2px live
 * inset, stroke 1.75, round caps/joins, geometry on the canonical Lucide
 * (MIT) spec — zero new dependencies, the existing <Icon name="..." />
 * wrapper and decorative a11y props (DEF-013) are preserved. The only
 * custom glyph is `moulding` (press platens + tie-bars + mold cavity);
 * every other key is the Lucide metaphor named in the spec, so a glyph
 * has exactly one job (no factory building for areas/machines/TV, no
 * medal for gauges, no bolt for intelligence, no raw check/warning
 * Unicode glyphs anywhere in the UI).
 *
 * Acid-Lime is an action accent, never icon wallpaper: glyphs render in
 * the caller's colour (neutral #A6ABA6 on dark tonal tiles by default
 * via IconTile; black only on a lime fill).
 */
import React from 'react';
import { Platform } from 'react-native';
import Svg, { Circle, Path, Rect } from 'react-native-svg';
import { C, getActiveThemeMode } from '../theme';
import { decorativeIconA11yProps } from '../lib/iconA11y';

type Shape =
  | { d: string }
  | { c: [number, number, number] }
  | { r: [number, number, number, number, number] };

/** The one optical stroke for the whole family (spec: 18-24px -> 1.75). */
export const ICON_STROKE_WIDTH = 1.75;

// ShieldCheck geometry is shared by exactly two semantic owners:
// `review` (Quality Review queue) and `firewall` (final protection
// gate) — plus the brand mark (`shieldCheck`) on splash/login.
const SHIELD_CHECK: readonly Shape[] = [
  { d: 'M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z' },
  { d: 'm9 12 2 2 4-4' },
];

const ICONS = {
  // --- Navigation -----------------------------------------------------
  dashboard: [ // LayoutGrid
    { r: [3, 3, 7, 7, 1] }, { r: [14, 3, 7, 7, 1] },
    { r: [14, 14, 7, 7, 1] }, { r: [3, 14, 7, 7, 1] },
  ],
  home: [ // Home
    { d: 'M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8' },
    { d: 'M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z' },
  ],
  history: [ // History
    { d: 'M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8' },
    { d: 'M3 3v5h5' }, { d: 'M12 7v5l4 2' },
  ],
  review: SHIELD_CHECK, // ShieldCheck — Quality Review queue
  inspections: [ // ClipboardCheck — inspections register
    { r: [8, 2, 8, 4, 1] },
    { d: 'M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2' },
    { d: 'm9 14 2 2 4-4' },
  ],
  tv: [ // Monitor — Shop Floor TV wallboard (never a factory)
    { r: [2, 3, 20, 14, 2] }, { d: 'M8 21h8M12 17v4' },
  ],
  alerts: [ // Bell
    { d: 'M10.268 21a2 2 0 0 0 3.464 0' },
    { d: 'M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326' },
  ],
  profile: [ // User
    { d: 'M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2' }, { c: [12, 7, 4] },
  ],
  settings: [ // Settings cog (toothed outline + hub)
    { c: [12, 12, 3] },
    { d: 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z' },
  ],
  search: [{ c: [11, 11, 8] }, { d: 'm21 21-4.3-4.3' }],
  menu: [{ d: 'M4 6h16M4 12h16M4 18h16' }],
  logout: [ // LogOut
    { d: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4' },
    { d: 'm16 17 5-5-5-5M21 12H9' },
  ],

  // --- Manufacturing zones & master data ------------------------------
  moulding: [ // CUSTOM press: platens, dual tie-bars, center mold cavity
    { r: [3, 3, 18, 3.5, 1] }, // top (fixed) platen
    { r: [3, 17.5, 18, 3.5, 1] }, // bottom (moving) platen / base
    { d: 'M6.5 6.5v11M17.5 6.5v11' }, // tie-bars
    { d: 'M12 6.5v2.5' }, // ram
    { r: [9, 9.5, 6, 5, 1] }, // mold cavity
  ],
  assembly: [ // Workflow — linked station blocks, online sequence
    { r: [3, 3, 6, 6, 1] }, { r: [15, 15, 6, 6, 1] },
    { d: 'M9 6h3a2 2 0 0 1 2 2v7' },
    { d: 'M15 18h-3a2 2 0 0 1-2-2V9' },
  ],
  firewall: SHIELD_CHECK, // ShieldCheck — final customer-protection gate
  machine: [ // Cpu — 41 machines are equipment, not buildings
    { r: [6, 6, 12, 12, 2] }, { r: [10, 10, 4, 4, 1] },
    { d: 'M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4' },
  ],
  part: [ // Box — parts & bill of materials
    { d: 'M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z' },
    { d: 'm3.3 7 8.7 5 8.7-5' }, { d: 'M12 22V12' },
  ],
  gauge: [ // Gauge — dial instrument (never a ribbon medal)
    { d: 'm12 14 4-4' }, { d: 'M3.34 19a10 10 0 1 1 17.32 0' },
  ],
  goldenSample: [ // ScanEye — visual reference (camera is for capture)
    { d: 'M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2' },
    { d: 'M7 12s2.5-3.5 5-3.5S17 12 17 12s-2.5 3.5-5 3.5S7 12 7 12Z' },
    { d: 'M12 12h.01' },
  ],
  template: [ // ListChecks — templates & 20 checkpoints
    { d: 'M3 17l2 2 4-4M3 7l2 2 4-4' }, { d: 'M13 6h8M13 12h8M13 18h8' },
  ],
  grade: [ // Layers — surface grades A / B / C strata
    { d: 'm12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z' },
    { d: 'm22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65' },
    { d: 'm22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65' },
  ],
  qr: [ // QrCode
    { r: [3, 3, 7, 7, 1] }, { r: [14, 3, 7, 7, 1] }, { r: [3, 14, 7, 7, 1] },
    { d: 'M14 14h3v3h-3zM21 14v.01M14 21v.01M17 17h4v4h-4z' },
    { d: 'M6.5 6.5h.01M17.5 6.5h.01M6.5 17.5h.01' },
  ],
  barcode: [ // ScanBarcode — INT / EXT / BIN capture points
    { d: 'M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2' },
    { d: 'M7 7v10M10.5 7v10M14 7v10M17 7v10' },
  ],
  area: [ // Building2 — neutral all-areas / plant fallback
    { d: 'M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z' },
    { d: 'M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2' },
    { d: 'M9 6h.01M12 6h.01M15 6h.01M9 10h.01M12 10h.01M15 10h.01M9 14h.01M12 14h.01M15 14h.01M10 22v-4h4v4' },
  ],

  // --- Evidence, status & actions -------------------------------------
  camera: [
    { d: 'M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z' },
    { c: [12, 13, 3] },
  ],
  image: [
    { r: [3, 3, 18, 18, 2] }, { c: [9, 9, 2] },
    { d: 'm21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21' },
  ],
  mic: [
    { d: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z' },
    { d: 'M19 10v2a7 7 0 0 1-14 0v-2M12 19v3' },
  ],
  file: [ // FileText
    { d: 'M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z' },
    { d: 'M14 2v4a2 2 0 0 0 2 2h4M10 9H8M16 13H8M16 17H8' },
  ],
  pencil: [
    { d: 'M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z' },
    { d: 'm15 5 4 4' },
  ],
  clipboard: [ // ClipboardList — drafts / checklist empty state
    { r: [8, 2, 8, 4, 1] },
    { d: 'M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2' },
    { d: 'M12 11h4M12 16h4M8 11h.01M8 16h.01' },
  ],
  keyboard: [
    { r: [2, 6, 20, 12, 2] },
    { d: 'M6 10h.01M10 10h.01M14 10h.01M18 10h.01M6 14h.01M18 14h.01M9 14h6' },
  ],
  zap: [ // Zap — scanner torch toggle for dim shop-floor bays
    { d: 'M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z' },
  ],
  check: [{ d: 'M20 6 9 17l-5-5' }],
  checkCircle: [ // CircleCheck
    { c: [12, 12, 10] }, { d: 'm9 12 2 2 4-4' },
  ],
  x: [{ d: 'M18 6 6 18M6 6l12 12' }],
  xCircle: [ // CircleX
    { c: [12, 12, 10] }, { d: 'm15 9-6 6M9 9l6 6' },
  ],
  alertTriangle: [ // AlertTriangle — replaces every raw warning glyph
    { d: 'm21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3' },
    { d: 'M12 9v4M12 17h.01' },
  ],
  clock: [{ c: [12, 12, 10] }, { d: 'M12 6v6l4 2' }],
  calendar: [ // Calendar — inspection date (never a duplicate clock)
    { r: [3, 4, 18, 18, 2] }, { d: 'M16 2v4M8 2v4M3 10h18' },
  ],
  eye: [
    { d: 'M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0' },
    { c: [12, 12, 3] },
  ],
  eyeOff: [
    { d: 'M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49M14.084 14.158a3 3 0 0 1-4.242-4.242M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143' },
    { d: 'm2 2 20 20' },
  ],
  lock: [
    { r: [3, 11, 18, 11, 2] }, { d: 'M7 11V7a5 5 0 0 1 10 0v4' },
  ],
  circle: [{ c: [12, 12, 10] }],
  info: [ // Info — compact hint tips
    { c: [12, 12, 10] }, { d: 'M12 16v-4M12 8h.01' },
  ],
  server: [ // Server — backend host / server settings
    { r: [2, 2, 20, 8, 2] }, { r: [2, 14, 20, 8, 2] },
    { d: 'M6 6h.01M6 18h.01' },
  ],
  shieldCheck: SHIELD_CHECK, // brand mark only (splash / login)

  // --- Intelligence, reports & sync -----------------------------------
  analytics: [ // BarChart3 — KPIs & defect trends
    { d: 'M3 3v16a2 2 0 0 0 2 2h16' }, { d: 'M18 17V9M13 17V5M8 17v-3' },
  ],
  intelligence: [ // Activity — live quality signals (never a bolt)
    { d: 'M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2' },
  ],
  handover: [ // ArrowLeftRight — shift handover A/B/C (never send)
    { d: 'M8 3 4 7l4 4M4 7h16M16 21l4-4-4-4M20 17H4' },
  ],
  change4m: [ // GitCompareArrows — 4M change trigger (never clipboard)
    { c: [5, 6, 3] }, { c: [19, 18, 3] },
    { d: 'M5 9v6a3 3 0 0 0 3 3h8' }, { d: 'm13 15 3 3-3 3' },
    { d: 'M19 15V9a3 3 0 0 0-3-3H8' }, { d: 'm11 9-3-3 3-3' },
  ],
  report: [ // FileSpreadsheet — reports / Excel / PDF exports
    { d: 'M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z' },
    { d: 'M14 2v4a2 2 0 0 0 2 2h4M8 13h8M8 17h8M12 13v8' },
  ],
  audit: [ // FileClock — audit logs & immutable timeline
    { d: 'M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h9' },
    { d: 'M14 2v4a2 2 0 0 0 2 2h4' },
    { c: [16, 16, 6] }, { d: 'M16 13v3l2 1' },
  ],
  users: [
    { d: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2' }, { c: [9, 7, 4] },
    { d: 'M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75' },
  ],
  wifiOff: [
    { d: 'M2 2l20 20M8.5 16.5a5 5 0 0 1 7 0M2 8.82a15 15 0 0 1 4.17-2.65M10.66 5c4.01-.36 8.14.9 11.34 3.76M16.85 11.25a10 10 0 0 1 2.22 1.68M5 13a10 10 0 0 1 5.24-2.76' },
    { d: 'M12 20h.01' },
  ],
  trash: [ // Trash2 — clear chat / delete (never the sync glyph)
    { d: 'M3 6h18' },
    { d: 'M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6' },
    { d: 'M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2' },
    { d: 'M10 11v6M14 11v6' },
  ],
  sync: [ // RefreshCw
    { d: 'M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8' },
    { d: 'M21 3v5h-5' },
    { d: 'M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16' },
    { d: 'M8 16H3v5' },
  ],
  upload: [
    { d: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12' },
  ],
  download: [
    { d: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3' },
  ],
  copy: [
    { r: [8, 8, 14, 14, 2] },
    { d: 'M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2' },
  ],
  plus: [{ d: 'M5 12h14M12 5v14' }],
  sliders: [ // SlidersHorizontal
    { d: 'M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3' },
    { d: 'M14 2v4M8 10v4M16 18v4' },
  ],
  send: [ // submitted / dispatch only
    { d: 'm22 2-7 20-4-9-9-4Z' }, { d: 'M22 2 11 13' },
  ],
  arrowUpRight: [{ d: 'M7 7h10v10M7 17 17 7' }],
  arrowRight: [{ d: 'M5 12h14M12 5l7 7-7 7' }],
  arrowLeft: [{ d: 'M19 12H5M12 19l-7-7 7-7' }],
  chevronRight: [{ d: 'm9 18 6-6-6-6' }],
  moreVertical: [{ d: 'M12 5h.01M12 12h.01M12 19h.01' }],
} as const satisfies Record<string, readonly Shape[]>;

export type IconName = keyof typeof ICONS;

/** Every key in the unified registry (shared naming with the web portal). */
export const ICON_NAMES = Object.keys(ICONS) as IconName[];

/**
 * Production-area glyph: match the backend code first, then the name
 * (spec helper). Moulding / Assembly / Firewall each get a distinct
 * glyph; anything unknown falls back to the neutral `area` building —
 * never the same cartoon factory repeated across zones.
 */
export function areaIcon(
  area: { code?: string | null; name?: string | null; area_code?: string | null; area_name?: string | null } | string | null | undefined,
): IconName {
  const key = (typeof area === 'string'
    ? area
    : `${area?.code ?? area?.area_code ?? ''} ${area?.name ?? area?.area_name ?? ''}`).toLowerCase();
  if (/mld|mould|mold/.test(key)) return 'moulding';
  if (/asm|assembl|online/.test(key)) return 'assembly';
  if (/fwl|firewall/.test(key)) return 'firewall';
  return 'area';
}

/** Pre-icon-system names still referenced by stale routes/bundles. */
const LEGACY_ALIASES: Record<string, IconName> = {
  alert: 'alertTriangle', bell: 'alerts', box: 'part',
  chevronLeft: 'arrowLeft', factory: 'area', gear: 'settings',
  layers: 'grade', list: 'template',
  shield: 'shieldCheck', star: 'checkCircle', user: 'profile',
};

type IconProps = { name: IconName; size?: number; color?: string; strokeWidth?: number };

/** Platform never changes at runtime: resolve the decorative a11y props
 * once instead of allocating a fresh object on every icon render. */
const DECORATIVE_A11Y = decorativeIconA11yProps(Platform.OS);
/** Shared stroke presentation for every glyph (spec: round caps/joins). */
const STROKE_PRESENTATION = {
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  fill: 'none' as const,
};

/**
 * Memoized glyph: list screens render dozens of icons, and a parent
 * re-render (search typing, sync state, scroll-driven state) must not
 * rebuild every Svg/Path subtree when nothing about the icon changed.
 * All props are primitives, so shallow memo is exact.
 *
 * The `gen` prop is the safety valve for the live-palette design: the
 * default colour reads the mutated global C, so a bare memo would keep
 * the old theme's colour for callers that omit `color`. Passing the
 * active theme mode through the (cheap, unmemoized) wrapper forces one
 * re-render on an Obsidian/Daylight flip — the same ancestor re-render
 * the inline-C design already relies on — and memo bails otherwise.
 */
export function Icon(props: IconProps) {
  return <IconMemo {...props} gen={getActiveThemeMode()} />;
}

const IconMemo = React.memo(function IconInner({
  name, size = 24, color = C.text, strokeWidth = ICON_STROKE_WIDTH,
}: IconProps & { gen: string }) {
  // Never crash on an unknown/legacy name (stale route or bundle):
  // resolve alias, else fall back to a neutral circle.
  const shapes = ICONS[name] ?? ICONS[LEGACY_ALIASES[name as string]] ?? ICONS.circle;
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" {...DECORATIVE_A11Y}>
      {shapes.map((s, i) => {
        if ('d' in s) return <Path key={i} d={s.d} stroke={color} strokeWidth={strokeWidth} {...STROKE_PRESENTATION} />;
        if ('c' in s) return <Circle key={i} cx={s.c[0]} cy={s.c[1]} r={s.c[2]} stroke={color} strokeWidth={strokeWidth} {...STROKE_PRESENTATION} />;
        return <Rect key={i} x={s.r[0]} y={s.r[1]} width={s.r[2]} height={s.r[3]} rx={s.r[4]} stroke={color} strokeWidth={strokeWidth} {...STROKE_PRESENTATION} />;
      })}
    </Svg>
  );
});
