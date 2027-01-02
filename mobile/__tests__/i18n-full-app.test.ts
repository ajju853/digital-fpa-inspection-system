/**
 * Full-app language coverage: every English UI string key must have a
 * Hindi AND Marathi translation (no silent English fallback), and the
 * translator must actually return Devanagari for hi/mr.
 */
import { LOCALES, translate, TranslationKey } from '../src/i18n';

const enKeys = Object.keys(LOCALES.en) as TranslationKey[];
const DEVANAGARI = /[ऀ-ॿ]/;
// Keys whose value is legitimately identical across languages
// (language names, OK/NG safety tokens, brand-ish short labels).
const SAME_OK = new Set([
  'language.en', 'language.hi', 'language.mr', 'result.ok', 'result.ng',
  'home.adminBadge', 'alerts.qi', 'changeover.rev', 'camera.vaultBadge', 'nav.ncr',
  'profile.menuGradeHint', 'profile.versionFooter',
  'copq.viewPill', 'copq.demoCosts',
]);

describe('full-app i18n coverage', () => {
  it('has a substantial string catalog', () => {
    expect(enKeys.length).toBeGreaterThan(400);
  });

  it.each(['hi', 'mr'] as const)('%s translates every key', (loc) => {
    const missing = enKeys.filter((k) => !LOCALES[loc][k]);
    expect(missing).toEqual([]);
  });

  it.each(['hi', 'mr'] as const)('%s values are Devanagari (except tokens)', (loc) => {
    const bad = enKeys.filter((k) => {
      if (SAME_OK.has(k)) return false;
      const v = LOCALES[loc][k] ?? '';
      // Values that are pure placeholders/numbers/codes need no script.
      const stripped = v.replace(/\{[^}]+\}/g, '').replace(/[^A-Za-z]/g, '');
      if (stripped.length <= 2) return false;
      return !DEVANAGARI.test(v);
    });
    expect(bad).toEqual([]);
  });

  it('translate returns Hindi/Marathi, not English', () => {
    expect(translate('hi', 'checklist.title')).not.toBe(translate('en', 'checklist.title'));
    expect(translate('mr', 'checklist.title')).not.toBe(translate('en', 'checklist.title'));
  });
});
