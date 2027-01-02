/**
 * Centralized translation system (pure logic, unit-tested).
 *
 * - Locales: en (default/canonical), hi, mr. Adding a language = add
 *   locales/<code>.ts + one entry in LOCALES + backend
 *   SUPPORTED_LANGUAGES. No other code changes.
 * - Missing key in a locale -> English fallback (never a raw key,
 *   never a crash). Unknown locale -> English.
 * - Checkpoint display text is resolved by canonical checkpoint code:
 *   backend Quality-managed translation (if any) wins; otherwise a
 *   still-unconfigured placeholder label is shown localized with its
 *   code; otherwise the canonical (English) label from the server is
 *   shown as-is. A configured English label is NEVER machine-invented
 *   into another language, and translated text is never stored in the
 *   draft/inspection record — switching language cannot change
 *   progress or results.
 * - Hindi/Marathi strings are ILLUSTRATIVE until the company Quality
 *   team reviews terminology (docs/MULTI-LANGUAGE.md).
 */
import { en } from './locales/en';
import { hi } from './locales/hi';
import { mr } from './locales/mr';
import { coreEn, coreHi, coreMr } from './fragments/core';
import { flowEn, flowHi, flowMr } from './fragments/flow';
import { qmsEn, qmsHi, qmsMr } from './fragments/qms';
import { sqmEn, sqmHi, sqmMr } from './fragments/sqm';
import { aiEn, aiHi, aiMr } from './fragments/ai';
import { dispatchEn, dispatchHi, dispatchMr } from './fragments/dispatch';
import { skillsEn, skillsHi, skillsMr } from './fragments/skills';
import { copqEn, copqHi, copqMr } from './fragments/copq';
import { complaintsEn, complaintsHi, complaintsMr } from './fragments/complaints';
import { moldsEn, moldsHi, moldsMr } from './fragments/molds';

/** Every UI string key: base locale file + per-screen-group fragments.
 * Full-app coverage: every screen reads through t() so switching
 * language re-renders the whole app, not just the checklist. */
export type TranslationKey =
  | keyof typeof en | keyof typeof coreEn | keyof typeof flowEn
  | keyof typeof qmsEn | keyof typeof sqmEn | keyof typeof aiEn
  | keyof typeof dispatchEn
  | keyof typeof skillsEn
  | keyof typeof copqEn
  | keyof typeof complaintsEn
  | keyof typeof moldsEn;
export type AnyLocaleStrings = Partial<Record<TranslationKey, string>>;

export type Locale = 'en' | 'hi' | 'mr';
export const DEFAULT_LOCALE: Locale = 'en';
export const LOCALES: Record<Locale, AnyLocaleStrings> = {



  en: { ...en, ...coreEn, ...flowEn, ...qmsEn, ...sqmEn, ...aiEn, ...dispatchEn, ...skillsEn, ...copqEn, ...complaintsEn, ...moldsEn },
  hi: { ...hi, ...coreHi, ...flowHi, ...qmsHi, ...sqmHi, ...aiHi, ...dispatchHi, ...skillsHi, ...copqHi, ...complaintsHi, ...moldsHi },
  mr: { ...mr, ...coreMr, ...flowMr, ...qmsMr, ...sqmMr, ...aiMr, ...dispatchMr, ...skillsMr, ...copqMr, ...complaintsMr, ...moldsMr },
};
export const LOCALE_OPTIONS: { code: Locale; labelKey: TranslationKey }[] = [
  { code: 'en', labelKey: 'language.en' },
  { code: 'hi', labelKey: 'language.hi' },
  { code: 'mr', labelKey: 'language.mr' },
];
/** Speech-recognition BCP-47 tag per UI locale. */
export const SPEECH_LOCALE: Record<Locale, string> = {
  en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN',
};

export function isLocale(value: unknown): value is Locale {
  return value === 'en' || value === 'hi' || value === 'mr';
}
export function normalizeLocale(value: unknown): Locale {
  return isLocale(value) ? value : DEFAULT_LOCALE;
}

export type TranslateParams = Record<string, string | number>;

/** Translate a key; missing locale entry falls back to English. */
export function translate(
  locale: Locale, key: TranslationKey, params?: TranslateParams,
  locales: Record<string, AnyLocaleStrings> = LOCALES,
): string {
  const template = locales[locale]?.[key] ?? locales[DEFAULT_LOCALE]?.[key] ?? key;
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (m, name) =>
    params[name] !== undefined ? String(params[name]) : m);
}

export type Translator = (key: TranslationKey, params?: TranslateParams) => string;

/** Localized label for a server enum value (`prefix.VALUE`). An
 * unknown/new server enum falls back to the raw value — never the
 * raw translation key (`grn.supplierStatus.NEW_STATE`) on screen. */
export function enumLabel(
  t: Translator, prefix: string, value: string,
): string {
  const key = `${prefix}.${value}`;
  return key in LOCALES.en ? t(key as TranslationKey) : value;
}
export function makeTranslator(locale: Locale): Translator {
  return (key, params) => translate(locale, key, params);
}

/** Localized display label for a canonical inspection status code.
 * Unknown codes are returned unchanged (never invented). */
export function statusLabelI18n(locale: Locale, status?: string | null): string {
  if (!status) return translate(locale, 'status.DRAFT');
  const key = `status.${status}` as TranslationKey;
  return key in LOCALES.en ? translate(locale, key) : status;
}

/** Backend checkpoint translation row (GET /i18n/checkpoint-translations). */
export interface CheckpointTranslation {
  checkpoint_id: string;
  checkpoint_code: string;
  language: string;
  label: string | null;
  instruction: string | null;
  acceptance_criteria: string | null;
  is_reviewed: boolean;
  has_translation: boolean;
  english_label: string | null;
}
export type CheckpointTranslationMap = Record<string, CheckpointTranslation>;

/** Seeded placeholder labels look like "Checkpoint CP-01 [QE TO CONFIGURE]". */
export function isPlaceholderLabel(label?: string | null): boolean {
  return !!label && /QE TO CONFIGURE|Quality to configure/i.test(label);
}

export interface CheckpointLike {
  checkpoint_id: string;
  code: string;
  label: string;
  instruction?: string | null;
}

/**
 * Display label for a checkpoint in `locale`. Resolution order:
 * 1. Quality-managed backend translation for this checkpoint+language.
 * 2. Unconfigured placeholder -> localized placeholder with code.
 * 3. Canonical server label (English fallback, shown verbatim).
 */
export function checkpointLabel(
  locale: Locale, cp: CheckpointLike,
  translations?: CheckpointTranslationMap | null,
): string {
  const row = locale !== DEFAULT_LOCALE ? translations?.[cp.checkpoint_id] : undefined;
  if (row?.label && row.language === locale) return row.label;
  if (isPlaceholderLabel(cp.label)) {
    return translate(locale, 'checkpoint.placeholderLabel', { code: cp.code });
  }
  return cp.label;
}

/** Display instruction, same resolution order as checkpointLabel. */
export function checkpointInstruction(
  locale: Locale, cp: CheckpointLike,
  translations?: CheckpointTranslationMap | null,
): string | null {
  const row = locale !== DEFAULT_LOCALE ? translations?.[cp.checkpoint_id] : undefined;
  if (row?.instruction && row.language === locale) return row.instruction;
  if (cp.instruction) return cp.instruction; // canonical, verbatim
  if (isPlaceholderLabel(cp.label)) {
    return translate(locale, 'checkpoint.placeholderInstruction');
  }
  return null;
}

/**
 * Language switching is a pure display concern: it returns the new
 * locale and MUST NOT touch draft/results. This helper makes that
 * contract explicit and testable — the draft object is returned
 * by reference, unmodified.
 */
export function switchLocalePreservingDraft<D>(
  draft: D, next: Locale,
): { locale: Locale; draft: D } {
  return { locale: normalizeLocale(next), draft };
}
