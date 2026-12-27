import { useEffect, useState } from 'react';

/* Obsidian Lime v2 theme: 'obsidian' (dark, default) or 'daylight'
   (light content for bright shop-floor offices). Persisted per device
   in localStorage — no backend setting, no API/RBAC change. The TV
   wallboard is always obsidian regardless of the stored choice. */
export type ThemeName = 'obsidian' | 'daylight';
export const THEME_KEY = 'fpa-theme';

export function parseTheme(value: string | null | undefined): ThemeName {
  return value === 'daylight' ? 'daylight' : 'obsidian';
}

export function storedTheme(storage: Pick<Storage, 'getItem'> | undefined =
  typeof localStorage !== 'undefined' ? localStorage : undefined): ThemeName {
  try { return parseTheme(storage?.getItem(THEME_KEY)); } catch { return 'obsidian'; }
}

/** TV is a wallboard: it never follows the daylight preference. */
export function effectiveTheme(pathname: string, stored: ThemeName): ThemeName {
  return pathname === '/tv' || pathname.startsWith('/tv/') ? 'obsidian' : stored;
}

export function applyTheme(theme: ThemeName, root: HTMLElement = document.documentElement): void {
  root.dataset.theme = theme;
  root.style.colorScheme = theme === 'daylight' ? 'light' : 'dark';
}

export function saveTheme(theme: ThemeName): void {
  try { localStorage.setItem(THEME_KEY, theme); } catch { /* private mode: session-only */ }
  applyTheme(theme);
}

/** Call before first render so a daylight device never flashes dark. */
export function initTheme(): ThemeName {
  const theme = effectiveTheme(window.location.pathname, storedTheme());
  applyTheme(theme);
  return theme;
}


/** Live theme name: re-renders when Settings (or the TV route guard)
 * flips data-theme, so JS-drawn colours (recharts fills, KPI tints)
 * follow daylight instead of staying dark-theme pale on white. */
export function useThemeName(): ThemeName {
  const [theme, setTheme] = useState<ThemeName>(() =>
    parseTheme(typeof document !== 'undefined' ? document.documentElement.dataset.theme : undefined));
  useEffect(() => {
    const root = document.documentElement;
    const sync = () => setTheme(parseTheme(root.dataset.theme));
    sync();
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  return theme;
}

export interface ChartPalette {
  ok: string; ng: string; warn: string; primary: string; slate: string;
  axis: string; axisStrong: string; grid: string; cursor: string;
  tooltip: Record<string, string | number>; tooltipLabel: Record<string, string | number>;
}

/** Semantic chart colours per theme. Daylight values are darkened to
 * AA on white cards (the dark-theme #FBBF24/#EDEDED/#A6ABA6 series
 * were near-invisible in daylight); semantics never change. */
export function chartPalette(theme: ThemeName): ChartPalette {
  if (theme === 'daylight') {
    return {
      ok: '#15803D', ng: '#D92D20', warn: '#B45309', primary: '#121412', slate: '#5B605B',
      axis: '#4A4F4A', axisStrong: '#232723', grid: 'rgba(18,20,18,.12)', cursor: 'rgba(18,20,18,.35)',
      tooltip: { borderRadius: 12, border: '1px solid rgba(18,20,18,.3)', background: '#FFFFFF', boxShadow: '0 4px 14px -6px rgba(18,20,18,.25)', fontSize: 13, color: '#121412' },
      tooltipLabel: { color: '#121412', fontWeight: 700 },
    };
  }
  return {
    ok: '#22C55E', ng: '#FF3B30', warn: '#FBBF24', primary: '#EDEDED', slate: '#8A8F8A',
    axis: '#A6ABA6', axisStrong: '#D8DAD8', grid: 'rgba(255,255,255,.08)', cursor: 'rgba(255,255,255,.35)',
    tooltip: { borderRadius: 12, border: '1px solid rgba(255,255,255,.22)', background: '#1C1C1C', boxShadow: '0 4px 14px -6px rgba(0,0,0,.55)', fontSize: 13, color: '#F2F2F0' },
    tooltipLabel: { color: '#F2F2F0', fontWeight: 700 },
  };
}
