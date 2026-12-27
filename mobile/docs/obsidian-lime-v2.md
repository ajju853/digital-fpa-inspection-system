# Obsidian Lime v2 (mobile) — decisions

## Lime restraint
Acid-lime is limited to one hero, one primary CTA and the active nav per
screen. Secondary icons, outlines, timestamps and neutral badges use
`C.neutralIcon` (#A6ABA6) / `C.hairline` (rgba(255,255,255,0.12)).
Draft stays neutral grey, OK/Done emerald, pending/missing amber,
Grade C red. Zero counts (review queue, pending) render calm charcoal;
only counts above zero get the amber highlight. Selection states
(language, grade, revision, voice chip) and the scan brackets/line keep
lime as the single active-selection signal on their screens.

## Glow / surfaces
All `shadowRadius` values are <= 6 with tight elevation (<= 3); no
lime-coloured shadows. Canvas is pure #121412 (splash/adaptive icon
included), cards stay in the #1C1F1C-#1E211E family, muted text on dark
is #B0B5B0, white-card subtitles #4A4F4A. Hero vertical padding is 14.

## Fonts — token layer only (honest status)
Intended: Plus Jakarta Sans (headings), Roboto (body), Roboto Mono
(IDs/metrics, tabular), Noto Sans Devanagari (Hindi/Marathi), exposed as
`FONT` in `src/theme.ts` and applied in shared UI (headers, section
titles, buttons, labels, inputs). The `@expo-google-fonts/*` packages
are not in `package.json`/`package-lock.json` or the local npm cache,
and `expo-font` exists only as a nested transitive dependency, so
bundling real font files needs a registry fetch plus a native rebuild.
That was not done here to avoid breaking the offline/LAN build. Until
the font files are bundled and registered under exactly those family
names via `expo-font`, platforms fall back to system sans (Roboto on
Android). Never fetch fonts from a CDN at runtime.

## Daylight mode — token layer only (honest status)
`DAYLIGHT` + `resolveTheme()` in `src/theme.ts` define the audited
light palette. Screens still import the static `C` palette and many
StyleSheets are module-level, so a working toggle requires a
ThemeProvider/context refactor across screens. No fake settings toggle
is shown; Obsidian/Lime remains the only live theme until that refactor
is done and screenshot-verified screen by screen.
