# UI Research & Premium Redesign — Digital FPA Inspection System

Date: 2026-12-26 · Trigger: Ajju ko current UI pasand nahi aaya; premium
standard, end-to-end redesign manga, reference benchmark
(`docs/evidence/reference-ui-benchmark.png`) se far premium, app "makkhan ki
tarah" smooth.

## 1. Current UI audit (kyun pasand nahi aaya)

Screenshots (`mobile/screenshots/`, `web/screenshots/`) dekh kar diagnosis:

| Problem | Evidence | Effect |
|---|---|---|
| Dark navy har screen par | Mobile home/checklist poori dark | Reference light/clean hai; factory glare me dark mushkil, "gaming app" feel |
| Emoji icons | 🏭 👋 🔔 👤 🛡️ tab bar, cards, logo | Unprofessional, platform-wise alag render, premium feel khatm |
| Purple→violet gradient pill buttons | Scan QR, Browse areas, Save & continue | Generic AI-template look; brand identity nahi |
| Oversized pill CTAs, flat cards | Home | Hierarchy weak, density low, data kam dikhta hai |
| Empty states me bada emoji + khaali screen | Checklist 0/0 | Adhoora product lagta hai |
| Web purple gradient sidebar/KPI glow | Dashboard | Generic SaaS template, industrial trust nahi |

## 2. Research findings

### 2.1 Shop-floor / manufacturing UX
- Inspector gloves pehenta hai, lighting harsh hoti hai, connectivity
  intermittent — isliye oversized touch targets, generous padding, high
  contrast, precision gestures nahi, typing minimal (scan/photo/choice
  first). Standard 44–48px target floor par kam padta hai; primary CTA
  full-width, OK/NG extra-large. [1][2]
- Status 3-feet distance se readable ho: green normal / amber caution /
  red error consistent, colour ke saath hamesha text+icon. [3][4]
- Inspection record ki chain (inspection → checkpoint → defect → evidence)
  UI me dikhni chahiye; photo defect ke andar se liya jaye taaki orphan
  evidence na bane; offline/duplicate/missing-photo states record ko
  protect karein, dusri truth na banayein. [5]
- Data density: phone par table nahi, card pattern — primary key bold,
  3 vital attributes, progressive disclosure. [1]

### 2.2 Premium product UI (Linear/Stripe-level polish, copy nahi)
- Quiet by default: 80–90% neutrals, brand colour <5% pixels, sirf
  interactive/active cheezon par. Gradient soup aur pill buttons premium
  product surfaces par nahi hote; radius buttons 8–16, cards 12–20. [6][7]
- Typography hi structure hai: ek workhorse sans (Inter/system), 4–5 sizes,
  3 weights, tight letter-spacing headings, tabular numerals numbers/IDs
  ke liye, mono sirf codes/barcodes. [6][7][8]
- Spacing 4/8 grid par disciplined; whitespace luxury hai; hairline 1px
  borders, tight low-spread shadows. [6][8]
- Motion: micro-feedback 50–100ms, transitions 150–250ms ease-out, sirf
  state samjhane ke liye; performance hi aesthetic hai (fast load, stable
  layout = premium feel). [7][8]
- Ek accent, restraint ke saath; high contrast decisive ink-on-light. [8]

### 2.3 Accessibility baseline
- Touch target min 48×48dp (Android/Material 3), targets ke beech 8dp,
  body text ≥14sp, contrast text 4.5:1, large text/UI 3:1 (WCAG AA),
  har control par label, colour/motion akela signal kabhi nahi,
  reduced-motion respect, 60fps animation target. [9][10]

## 3. Design direction — "Precision Industrial Light"

Reference benchmark light + royal blue + clean hai; usi family me, lekin
zyada refined, zyada data-dense, asli SVG iconography ke saath.

### Tokens (mobile `theme.ts` + web CSS variables, ek hi system)
| Token | Value | Use |
|---|---|---|
| bg | `#EDF1F7` | App background (light) |
| surface/card | `#FFFFFF` | Cards, sheets |
| ink | `#0A1B33` | Primary text, dark hero base |
| muted | `#54677F` | Secondary text (AA on white) |
| faint | `#7C8DA6` | Captions, inactive |
| border | `#D9E2EE` | Hairlines |
| primary | `#0B5CE6` | CTA, active, links |
| gradient | `#0B5CE6 → #0096C7` | Primary CTA, hero accents |
| hero | `#07182E → #0B3B7A` | Login/splash/home header/success panels |
| accent teal | `#00A88F` | Progress, positive highlights |
| OK | `#079455` | OK / Approved |
| NG | `#E5484D` | NG / Rejected |
| warn | `#DC8A03` | Under review / pending attention |
| sky | `#0284C7` | Info / draft |

### Rules
- **Light-first body, dark navy hero moments** (login, splash, home
  header, success) — contrast se premium feel, glare me readability.
- **Emoji icons khatm** — custom SVG stroke icon set (1.8px stroke, round
  caps), mobile + web consistent.
- Radius: cards 20 (mobile) / 16–18 (web), controls 16 / 11–12, pill sirf
  chips/status pills. Primary CTA height 58 mobile.
- OK/NG: min 64–76px targets, colour + icon + label, selected state solid,
  unselected soft tint — glove-friendly. [1][2]
- Type scale: display 28–32/800 tight, title 20/750, body 15–16,
  caption 12–12.5, micro-label 11 uppercase tracked (sparingly).
- Spacing 4/8 grid; section gap 24; card padding 16–20.
- Motion 150–240ms ease-out, press scale 0.98, skeleton shimmer lists ke
  liye, page fade/slide; reduced-motion respect. Virtualized lists,
  optimistic UI sirf jahan backend-confirmation critical nahi.
- Role-wise UI saaf: Inspector (scan-first home), QE (review queue),
  QM (dashboard), Admin (master data) — `docs/UI-ROLE-MATRIX.md` follow.
- Status hamesha dot + text pill; Grade A/B/C reference only, auto-decision
  kabhi nahi (quality rules invent nahi).

## 4. Implementation plan
1. Mobile: `theme.ts` tokens, `components/icons.tsx` SVG set,
   `components/ui.tsx` + `okng.tsx` redesign, layouts (light headers, white
   tab bar), saare 28 screens polish — logic/API untouched.
2. Web: `styles.css` tokens/components, sidebar/KPI/table/login refine,
   hardcoded purple/emoji align — logic untouched.
3. Verify: mobile `tsc` + Jest, web tests + build; naye screenshots
   (mobile 390×844 Expo web export, web headless) purane replace.
4. Commit + GitHub push (connector), PR #1 update, merge nahi.

## Sources
1. Mobile-First Manufacturing: Designing for the Engineer on the Shop Floor — https://ferdaustech.framer.website/blog/mobile-first-manufacturing
2. Field Data Capture With No Signal and No Spare Hands — https://www.ileafsolutions.com/insights/field-data-capture-where-there-is-no-signal-and-no-spare-hands
3. UI/UX Design for Manufacturing (ZTABS) — https://ztabs.co/services/ui-ux-design-for-manufacturing
4. Top UI/UX Design Best Practices for Manufacturing — https://varenyaz.com/top-7-ui-ux-design-best-practices-for-manufacturing/
5. Inspection App UX: From Defect Capture to Report (ANODA) — https://www.anoda.mobi/ux-blog/quality-inspection-app-ux
6. SaaS Design System (Stripe/Linear/Vercel lineage) — http://mcpbeat.com/skills/cloudflare/frontend-design-saas/
7. Product Design Craft (Linear/Stripe/Superhuman DNA) — https://skillmd.com/skills/mnttnm/product-design-craft
8. Modern UI Patterns & 2026 Aesthetic Baseline — https://github.com/kevinchamplin/claude-skills/blob/HEAD/ux-designer/references/23-modern-ui-patterns-2026.md
9. Mobile App Accessibility checklist (WCAG/Material 3) — https://www.floow.design/blog/mobile-app-accessibility
10. Android Material 3 UX guidance summary — https://github.com/tstapler/dotfiles/blob/HEAD/.claude/skills/ui-android-ux-design/SKILL.md
