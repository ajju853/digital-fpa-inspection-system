/**
 * Custom SVG stroke icon set (24×24 grid, 1.8 stroke, round caps/joins).
 * Replaces every emoji/glyph icon in the app. No icon font, no emoji.
 * Default colour is C.text (white on obsidian); on a lime fill pass
 * C.onPrimary (black) — lime only ever carries black glyphs.
 */
import React from 'react';
import { Platform } from 'react-native';
import Svg, { Circle, Path, Rect } from 'react-native-svg';
import { C } from '../theme';
import { decorativeIconA11yProps } from '../lib/iconA11y';

type Shape =
  | { d: string }
  | { c: [number, number, number] }
  | { r: [number, number, number, number, number] };

const ICONS = {
  home: [{ d: 'M3.5 10.8 12 3.5l8.5 7.3' }, { d: 'M5.5 9.3V20a.8.8 0 0 0 .8.8h11.4a.8.8 0 0 0 .8-.8V9.3' }, { d: 'M9.8 20.8v-5.6h4.4v5.6' }],
  list: [{ d: 'M8.5 6H21M8.5 12H21M8.5 18H21' }, { c: [4, 6, 1] }, { c: [4, 12, 1] }, { c: [4, 18, 1] }],
  history: [{ d: 'M3.6 12a8.4 8.4 0 1 1 2.4 5.9' }, { d: 'M3.2 8.2v4h4' }, { d: 'M12 8v4.2l3 1.8' }],
  clock: [{ c: [12, 12, 8.6] }, { d: 'M12 7.2V12l3.2 2' }],
  bell: [{ d: 'M18 15.8v-4.6a6 6 0 1 0-12 0v4.6L4.6 19h14.8L18 15.8Z' }, { d: 'M10.2 21a2 2 0 0 0 3.6 0' }],
  user: [{ c: [12, 8, 3.8] }, { d: 'M4.8 20.6a7.4 7.4 0 0 1 14.4 0' }],
  qr: [
    { r: [3.2, 3.2, 7, 7, 1.6] }, { r: [13.8, 3.2, 7, 7, 1.6] }, { r: [3.2, 13.8, 7, 7, 1.6] },
    { d: 'M6.7 6.7h.01M17.3 6.7h.01M6.7 17.3h.01' },
    { d: 'M13.8 13.8h3.2v3.2h-3.2zM20.8 13.8v.01M13.8 20.8h.01M17.4 17.4h3.4v3.4h-3.4z' },
  ],
  barcode: [{ d: 'M4 5v14M7.6 5v14M10.6 5v14M14.4 5v14M17.4 5v14M20.4 5v14' }],
  camera: [
    { d: 'M4 8h2.6l1.9-2.6h7L17.4 8H20a1.4 1.4 0 0 1 1.4 1.4v8.4A1.4 1.4 0 0 1 20 19.2H4a1.4 1.4 0 0 1-1.4-1.4V9.4A1.4 1.4 0 0 1 4 8Z' },
    { c: [12, 13.4, 3.4] },
  ],
  check: [{ d: 'M4.5 12.6 9.8 17.8 19.5 6.6' }],
  checkCircle: [{ c: [12, 12, 8.6] }, { d: 'm8.4 12.4 2.5 2.5 4.7-5.2' }],
  x: [{ d: 'M6 6l12 12M18 6 6 18' }],
  xCircle: [{ c: [12, 12, 8.6] }, { d: 'm9.4 9.4 5.2 5.2M14.6 9.4l-5.2 5.2' }],
  circle: [{ c: [12, 12, 8.6] }],
  factory: [{ d: 'M3 20.8V10.4l6 3.8v-3.8l6 3.8V5.6h6v15.2' }, { d: 'M3 20.8h18' }, { d: 'M7.2 17.4h.01M12 17.4h.01M16.8 17.4h.01' }],
  shield: [{ d: 'M12 3.2 19 5.7v5.2c0 4.7-2.9 8-7 9.9-4.1-1.9-7-5.2-7-9.9V5.7L12 3.2Z' }],
  shieldCheck: [
    { d: 'M12 3.2 19 5.7v5.2c0 4.7-2.9 8-7 9.9-4.1-1.9-7-5.2-7-9.9V5.7L12 3.2Z' },
    { d: 'm9.2 11.6 2 2 3.8-4.2' },
  ],
  chevronRight: [{ d: 'm9 5 7 7-7 7' }],
  chevronLeft: [{ d: 'm15 5-7 7 7 7' }],
  // Proper cog (toothed outline + hub) — the old circle-and-spokes read
  // as a sun/brightness icon at small sizes.
  gear: [
    { c: [12, 12, 3] },
    { d: 'M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z' },
  ],
  wifiOff: [
    { d: 'M2.8 9.2a14.5 14.5 0 0 1 4.8-3.1M21.2 9.2a14.5 14.5 0 0 0-8.3-3.8' },
    { d: 'M5.6 12.8a10 10 0 0 1 3.2-1.9M12.2 12c2.3 0 4.5.9 6.2 2.4' },
    { d: 'M8.8 16.2a5 5 0 0 1 6.4 0' }, { c: [12, 19.6, 0.9] }, { d: 'M3.2 3.2l17.6 17.6' },
  ],
  file: [{ d: 'M6 3h7.4L18.6 8.2V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z' }, { d: 'M13.2 3v5.4h5.4' }, { d: 'M8.6 13h6.8M8.6 16.6h4.4' }],
  alert: [{ d: 'M12 3.8 21.6 20a.7.7 0 0 1-.6 1H3a.7.7 0 0 1-.6-1L12 3.8Z' }, { d: 'M12 10v4.4' }, { c: [12, 17.4, 0.9] }],
  layers: [{ d: 'm12 3.2 8.8 4.8L12 12.8 3.2 8 12 3.2Z' }, { d: 'm3.6 12.8 8.4 4.6 8.4-4.6' }, { d: 'm3.6 16.8 8.4 4.6 8.4-4.6' }],
  search: [{ c: [11, 11, 6.8] }, { d: 'm20.4 20.4-4.3-4.3' }],
  arrowLeft: [{ d: 'M20 12H4.4M10.2 5.8 4 12l6.2 6.2' }],
  arrowRight: [{ d: 'M4 12h15.6M13.8 5.8 20 12l-6.2 6.2' }],
  arrowUpRight: [{ d: 'M6 18 18 6M9.5 6H18v8.5' }],
  lock: [{ r: [5, 10.8, 14, 9.6, 2] }, { d: 'M8.2 10.8V8a3.8 3.8 0 0 1 7.6 0v2.8' }, { c: [12, 15.6, 1.1] }],
  image: [{ r: [3.2, 5, 17.6, 14, 2] }, { c: [8.6, 10, 1.7] }, { d: 'm20.8 15.6-4.8-4.8-8.4 8.2' }],
  sync: [{ d: 'M20.2 12a8.2 8.2 0 1 1-2.4-5.8' }, { d: 'M20.4 3.4v4.2h-4.2' }],
  eye: [{ d: 'M2.6 12S6 5.6 12 5.6 21.4 12 21.4 12 18 18.4 12 18.4 2.6 12 2.6 12Z' }, { c: [12, 12, 3] }],
  eyeOff: [
    { d: 'M4 4l16 16' },
    { d: 'M9.9 6.2A9.6 9.6 0 0 1 12 6c6 0 9.4 6 9.4 6a17.4 17.4 0 0 1-3 3.6M6.1 8.4A16.8 16.8 0 0 0 2.6 12S6 18 12 18c1.2 0 2.3-.3 3.3-.7' },
  ],
  keyboard: [
    { r: [2.6, 6.2, 18.8, 11.6, 2] },
    { d: 'M6 10h.01M10 10h.01M14 10h.01M18 10h.01M6 13.6h.01M18 13.6h.01M9.4 13.6h5.2' },
  ],
  clipboard: [
    { r: [5.2, 4.6, 13.6, 16.8, 2] },
    { d: 'M9.4 4.6V3.4A1.2 1.2 0 0 1 10.6 2.2h2.8a1.2 1.2 0 0 1 1.2 1.2v1.2' },
    { d: 'M9 11.4h6M9 15.2h4' },
  ],
  send: [{ d: 'M21 3.4 10.6 13.8' }, { d: 'M21 3.4l-6.7 17.2-3.7-7.4L3.2 9.5 21 3.4Z' }],
  sliders: [{ d: 'M4 7.2h8.6M17.4 7.2H20M4 16.8h2.6M11.4 16.8H20' }, { c: [15, 7.2, 2.1] }, { c: [9, 16.8, 2.1] }],
  box: [{ d: 'M12 3.2 20 7.6v8.8L12 20.8 4 16.4V7.6L12 3.2Z' }, { d: 'M4.2 7.8 12 12l7.8-4.2M12 12v8.6' }],
  server: [{ r: [3.6, 4, 16.8, 6.4, 1.8] }, { r: [3.6, 13.6, 16.8, 6.4, 1.8] }, { d: 'M6.8 7.2h.01M6.8 16.8h.01' }],
  logout: [{ d: 'M14.5 4h3A1.7 1.7 0 0 1 19.2 5.7v12.6a1.7 1.7 0 0 1-1.7 1.7h-3' }, { d: 'M10.4 8.2 6.6 12l3.8 3.8M6.8 12h10' }],
  star: [{ d: 'm12 3.6 2.5 5.2 5.7.8-4.1 4 1 5.7-5.1-2.7-5.1 2.7 1-5.7-4.1-4 5.7-.8L12 3.6Z' }],
  pencil: [{ d: 'M4.5 19.5 5.6 15.9 16.8 4.7a2.1 2.1 0 0 1 3 3L8.6 18.9 4.5 19.5Z' }, { d: 'm14.8 6.7 3 3' }],
  mic: [
    { r: [9, 3, 6, 11, 3] },
    { d: 'M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7' },
  ],
} as const satisfies Record<string, readonly Shape[]>;

export type IconName = keyof typeof ICONS;

export function Icon({
  name, size = 24, color = C.text, strokeWidth = 1.8,
}: { name: IconName; size?: number; color?: string; strokeWidth?: number }) {
  const common = {
    stroke: color,
    strokeWidth,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    fill: 'none' as const,
  };
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" {...decorativeIconA11yProps(Platform.OS)}>
      {ICONS[name].map((s, i) => {
        if ('d' in s) return <Path key={i} d={s.d} {...common} />;
        if ('c' in s) return <Circle key={i} cx={s.c[0]} cy={s.c[1]} r={s.c[2]} {...common} />;
        return <Rect key={i} x={s.r[0]} y={s.r[1]} width={s.r[2]} height={s.r[3]} rx={s.r[4]} {...common} />;
      })}
    </Svg>
  );
}
