/** Universal responsive layout — one source of truth for every form
 * factor (320pt narrow Android → tablet → landscape).
 *
 * Pure `computeLayout` is unit-tested for the exact verification sizes;
 * hooks wrap it with live window dimensions + safe-area insets.
 * Screens must not hardcode tab-bar clearance (120/115) or breakpoints:
 * use `useLayout()` / `useTabBarInset()` so the floating tab bar, its
 * raised Scan orb and the home-indicator inset are accounted for once.
 */
import { useMemo } from 'react';
import { Platform, useWindowDimensions } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

/** Kill the browser UA :focus rectangle inside pill/bordered wrappers
 * on Expo Web (double black box). The wrapper/input border remains the
 * visible focus indication, so keyboard a11y is preserved. */
export const WEB_NO_OUTLINE: any = Platform?.OS === 'web'
  ? { outlineStyle: 'none', outlineWidth: 0 }
  : undefined;

/** Expo-web shell cap (phone UI centred on tablet/desktop web). */
export const WEB_SHELL_MAX_WIDTH = 560;
/** Native tablet content cap (lists/cards never stretch full-bleed). */
export const CONTENT_MAX_WIDTH = 760;
/** Floating tab bar geometry (app/(tabs)/_layout.tsx). */
export const TAB_BAR_HEIGHT = 78;
export const TAB_BAR_HEIGHT_SHORT = 64; // landscape / short-height
export const TAB_BAR_BOTTOM_GAP = 12;
export const TAB_BAR_SIDE_GAP = 14;
export const SCAN_ORB_SIZE = 54;
export const SCAN_ORB_SIZE_COMPACT = 48;
export const SCAN_ORB_OVERHANG = 19; // orb rises above the pill
/** Clearance between last scroll item and the orb's top edge. */
export const TAB_BAR_CLEARANCE = 11;

export type Breakpoint = 'narrow' | 'compact' | 'regular' | 'large' | 'tablet';

export interface Layout {
  width: number;
  height: number;
  fontScale: number;
  breakpoint: Breakpoint;
  isNarrow: boolean; // < 360 (320/340 Android)
  isCompact: boolean; // < 400
  isTablet: boolean; // >= 768
  isLandscape: boolean;
  isShortHeight: boolean; // < 500 (landscape phones)
  /** Screen edge padding. */
  gutter: number;
  /** Cap for centred content columns. */
  contentMaxWidth: number;
  tabBarHeight: number;
  tabLabelFontSize: number;
  scanOrbSize: number;
  /** Dense chrome (tab labels, pills) font-scale cap; body text scales freely. */
  chromeFontScaleCap: number;
}

export function computeLayout(width: number, height: number, fontScale = 1): Layout {
  const isTablet = width >= 768;
  const isLandscape = width > height;
  const isShortHeight = height < 500;
  const breakpoint: Breakpoint = isTablet
    ? 'tablet'
    : width < 360
      ? 'narrow'
      : width < 400
        ? 'compact'
        : width < 430
          ? 'regular'
          : 'large';
  const short = isShortHeight || isLandscape;
  return {
    width,
    height,
    fontScale,
    breakpoint,
    isNarrow: width < 360,
    isCompact: width < 400,
    isTablet,
    isLandscape,
    isShortHeight,
    gutter: isTablet ? 24 : width < 360 ? 12 : 16,
    contentMaxWidth: CONTENT_MAX_WIDTH,
    tabBarHeight: short ? TAB_BAR_HEIGHT_SHORT : TAB_BAR_HEIGHT,
    tabLabelFontSize: width < 360 ? 9 : 10,
    scanOrbSize: width < 360 || short ? SCAN_ORB_SIZE_COMPACT : SCAN_ORB_SIZE,
    chromeFontScaleCap: 1.3,
  };
}

/** Bottom padding a tab screen's scroll content needs so the last item
 * clears the floating pill + raised orb + home indicator.
 * Default phone: 78 + 12 + 19 + 11 = 120 (+ inset) — matches the
 * previously hardcoded 120, now derived. Landscape/short: 106. */
export function tabBarContentInset(bottomInset: number, layout?: Pick<Layout, 'tabBarHeight'>): number {
  const bar = layout?.tabBarHeight ?? TAB_BAR_HEIGHT;
  return bar + TAB_BAR_BOTTOM_GAP + SCAN_ORB_OVERHANG + TAB_BAR_CLEARANCE + Math.max(0, bottomInset);
}

export function useLayout(): Layout {
  const { width, height, fontScale } = useWindowDimensions();
  // Stable identity while dimensions are unchanged, so consumers can
  // depend on the layout object in memos/callbacks without invalidating
  // them on every unrelated re-render.
  return useMemo(
    () => computeLayout(width, height, fontScale),
    [width, height, fontScale],
  );
}

/** Scroll-content bottom padding for tab screens (see tabBarContentInset). */
export function useTabBarInset(): number {
  const layout = useLayout();
  const insets = useSafeAreaInsets();
  return tabBarContentInset(insets.bottom, layout);
}

/** KeyboardAvoidingView behavior per platform.
 * iOS: 'padding' (window does not resize).
 * Android: undefined — app.json sets softwareKeyboardLayoutMode
 * "resize", so the window itself shrinks; adding KAV padding/height on
 * top double-counts and makes forms jump/clip. Web: undefined. */
export function keyboardBehavior(platform: string): 'padding' | undefined {
  return platform === 'ios' ? 'padding' : undefined;
}
