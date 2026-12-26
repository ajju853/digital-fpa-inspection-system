# Multi-Language (English / Hindi / Marathi)

Status: implemented for the inspection flow (checklist, checkpoint
detail, camera, settings, OK/NG, status/validation/voice strings).
Other screens remain English until their strings are moved into the
locale files — the system below is how that is done incrementally.

> ⚠ **Illustrative translations:** all Hindi/Marathi wording in
> `mobile/src/i18n/locales/hi.ts` / `mr.ts` and any unreviewed
> checkpoint translation (`is_reviewed=false`) must be reviewed by
> the company Quality team before production use. No checkpoint
> names, limits or acceptance criteria are invented anywhere in this
> feature.

## Design invariants

- **One canonical checkpoint per code** (CP-01…CP-20). There are no
  per-language checkpoints.
- **Translated text is display-only.** It is never stored in
  inspection records, checkpoint snapshots or drafts, so history is
  consistent in every language and switching language mid-inspection
  cannot change progress or results (the draft object is untouched by
  `setLang`; covered by tests).
- **OK/NG tokens stay OK/NG in every language**, with the localized
  word alongside (e.g. `OK — ठीक है`), never instead of the token.
- **Missing translation → English fallback**, never a raw key or a
  crash. A Quality-configured English checkpoint label is shown
  verbatim until Quality provides a translation — it is never
  machine-invented into Hindi/Marathi.
- Until Quality configures real checkpoint names, the seeded
  placeholder (`Checkpoint CP-01 [QE TO CONFIGURE]`) is shown as a
  localized placeholder carrying the canonical code.

## Mobile

- `mobile/src/i18n/locales/en.ts` — canonical strings, source of
  truth for keys. `hi.ts` / `mr.ts` — illustrative translations
  (currently covering every key; a test enforces key parity).
- `mobile/src/i18n/index.ts` — `translate()` with interpolation +
  English fallback, `checkpointLabel()` / `checkpointInstruction()`
  resolution by canonical checkpoint code:
  1. Quality-managed backend translation for that checkpoint+language,
  2. localized placeholder (unconfigured checkpoints only),
  3. canonical server label (English fallback).
- Language selector (`src/components/LanguageSelector.tsx`) in
  Settings, the checklist header and checkpoint detail — switchable
  mid-inspection. Choice persists on device (`fpa_lang`); default
  English. Backend checkpoint translations are fetched per language
  and cached on device for offline use.
- **Adding a language:** add `locales/<code>.ts`, register it in
  `src/i18n/index.ts` (`Locale`, `LOCALES`, `LOCALE_OPTIONS`,
  `SPEECH_LOCALE`), add the code to backend `SUPPORTED_LANGUAGES`,
  and let Quality enter checkpoint translations. No schema change.

## Backend

- `checkpoint_translations` table (migration `f1a2b3c4d5e6`):
  `(checkpoint_id, language_code)` unique; label / instruction /
  acceptance_criteria; `is_reviewed` (Quality review flag);
  `updated_by`. Non-destructive migration.
- Endpoints:
  - `GET /api/v1/i18n/languages` — supported languages + voice
    audio-policy flag.
  - `GET /api/v1/i18n/checkpoint-translations?language=hi|mr|en` —
    every active checkpoint with canonical code, translation or
    `null` (client falls back), and canonical English label.
    Any authenticated user (display data).
  - `PUT /api/v1/i18n/checkpoint-translations/{checkpoint_id}/{language}`
    — upsert; requires `templates:manage` (Quality Engineer /
    Quality Manager / Administrator). English is canonical and is
    rejected here (edit it via the inspection template). Audit-logged.
- No new permission codes were added, so no role/seed migration is
  needed.

## Missing company inputs

1. Quality review/approval of Hindi/Marathi UI terminology.
2. Real checkpoint names/instructions/acceptance criteria (still
   `QE TO CONFIGURE` placeholders) and their approved hi/mr
   translations, entered via the PUT endpoint with
   `is_reviewed=true`.
3. Decision on translating the remaining screens (home, history,
   summary, submit, profile…) — mechanical once terminology is
   approved: move strings into locale files screen by screen.
