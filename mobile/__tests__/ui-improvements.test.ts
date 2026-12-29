/**
 * Expo UI improvements (Ajju 2026-12-26): bottom tabs with centre Scan,
 * drafts inside History, distinct Grade C, amber MANUAL badge, labelled Edit
 * re-scan, eye-inside password fields + visible rules, smaller buttons
 * on alerts/empty states. No API or theme change; no bulk marking.
 */
import * as fs from 'fs';
import * as path from 'path';
import { BOTTOM_TABS, HIDDEN_TAB_ROUTES } from '../src/lib/tabs';
import { GRADE_COLORS, gradeColor } from '../src/lib/grades';
import { PASSWORD_MIN_LENGTH, passwordRules, passwordRulesMet } from '../src/lib/password';
import { C } from '../src/theme';

const MOBILE = path.join(__dirname, '..');
const read = (rel: string) => fs.readFileSync(path.join(MOBILE, rel), 'utf8');
// English wording lives in the i18n fragments; screens use t('key').
const i18nEn = ['src/i18n/fragments/core.ts', 'src/i18n/fragments/flow.ts',
  'src/i18n/fragments/qms.ts', 'src/i18n/fragments/sqm.ts',
  'src/i18n/locales/en.ts'].map(read).join('\n');

describe('bottom tabs: Home, History, Scan (centre), Alerts, Profile', () => {
  it('order and centre flag are exact', () => {
    expect(BOTTOM_TABS.map((t) => t.title)).toEqual(['Home', 'History', 'Scan', 'Alerts', 'Profile']);
    expect(BOTTOM_TABS[2].centre).toBe(true);
    expect(BOTTOM_TABS.filter((t) => t.centre)).toHaveLength(1);
  });
  it('pending/review is hidden from the tab bar but route exists', () => {
    expect(HIDDEN_TAB_ROUTES).toContain('pending');
    const layout = read('app/(tabs)/_layout.tsx');
    expect(layout).toContain('href: null');
    expect(layout).toContain('CentreScanButton');
    expect(fs.existsSync(path.join(MOBILE, 'app/(tabs)/scan.tsx'))).toBe(true);
    expect(fs.existsSync(path.join(MOBILE, 'app/(tabs)/pending.tsx'))).toBe(true);
  });
  it('alerts tab keeps the unread badge', () => {
    expect(read('app/(tabs)/_layout.tsx')).toContain('tabBarBadge');
  });
});

describe('drafts live inside History', () => {
  it('history shows device drafts with resume + sync queue entry', () => {
    const s = read('app/(tabs)/history.tsx');
    expect(s).toContain("t('history.draftsOnDevice'");
    expect(s).toContain("t('history.draftsA11y'");
    expect(i18nEn).toContain('"history.draftsOnDevice": "Drafts on this device ({count})');
    expect(s).toContain("router.push('/offline-drafts')");
    // Queued draft status stays PENDING SYNC — NOT APPROVED (never
    // APPROVED offline), now via t() instead of offlineDisplayStatus().
    expect(s).toContain("d.queuedSubmit ? t('history.pendingSyncUpper') : t('history.draftLocal')");
    expect(i18nEn).toContain('"history.pendingSyncUpper": "PENDING SYNC — NOT APPROVED"');
    expect(i18nEn).toContain('"history.draftLocal": "DRAFT (LOCAL)"');
    expect(s).toContain("t('tabs.history')");
    expect(i18nEn).toContain('"tabs.history": "History"');
  });
});

describe('grade colours / MANUAL badge / re-scan', () => {
  it('Grade C is distinct from Grade B amber and from NG red', () => {
    expect(GRADE_COLORS.C).not.toBe(GRADE_COLORS.B);
    expect(GRADE_COLORS.C).not.toBe(C.amberDark);
    expect(GRADE_COLORS.C).not.toBe(C.ngDark);
    expect(gradeColor('c')).toBe(GRADE_COLORS.C);
    expect(read('app/grades.tsx')).toContain("from '../src/lib/grades'");
  });
  it('amber MANUAL badge exists and is used on verify + step screens', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui).toContain('export function ManualBadge');
    expect(ui).toContain('C.amberBg');
    expect(ui).toContain("{t('ui.manual')}");
    expect(i18nEn).toContain('"ui.manual": "MANUAL"');
    expect(read('app/barcode-verify.tsx')).toContain('<ManualBadge />');
    expect(read('app/barcode/[step].tsx')).toContain('<ManualBadge />');
  });
  it('re-scan has a visible Edit label + pencil icon and accessibility label', () => {
    const s = read('app/barcode-verify.tsx');
    expect(s).toContain("accessibilityLabel={b ? t('barcodeVerify.editA11y'");
    expect(i18nEn).toContain('"barcodeVerify.editA11y": "Edit {title} barcode"');
    expect(s).toContain("{t('barcodeVerify.edit')}");
    expect(i18nEn).toContain('"barcodeVerify.edit": "Edit"');
    expect(s).toContain('name="pencil"');
    expect(s).not.toContain("title={b ? 'Re-scan'");
    // (t('barcode.rescan') remains the validation-alert cancel action;
    // only the row button must not be titled Re-scan.)
    expect(s).not.toContain("title={b ? t('barcode.rescan')");
    expect(s).not.toContain("title={b ? 'Re-scan' : 'Scan now'}");
  });
  it('area names get 3 lines on home tiles and areas list', () => {
    expect(read('app/(tabs)/index.tsx')).toContain('numberOfLines={3}');
    expect(read('app/areas.tsx')).toContain('numberOfLines={3}');
  });
});

describe('password eye inside field + visible rules', () => {
  it('rules mirror backend min length and evaluate live', () => {
    expect(PASSWORD_MIN_LENGTH).toBe(12); // backend SEC-FPA-005
    expect(passwordRules('short').find((r) => r.id === 'length')?.met).toBe(false);
    expect(passwordRulesMet('LongEnough12', 'OldPass1234', 'LongEnough12')).toBe(true);
    expect(passwordRulesMet('SamePass1234', 'SamePass1234', 'SamePass1234')).toBe(false);
    expect(passwordRulesMet('LongEnough12', 'OldPass1234', 'Different123')).toBe(false);
  });
  it('PasswordField puts the eye inside and renders rules', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui).toContain('export function PasswordField');
    expect(ui).toContain("position: 'absolute', right: 6");
    expect(ui).toContain("t('ui.passwordRules')");
    expect(i18nEn).toContain('"ui.passwordRules": "Password rules"');
  });
  it('login has in-field eye toggle; change-password and settings use PasswordField', () => {
    // Login uses its reference-design field: lock icon + eye toggle inside.
    expect(read('app/login.tsx')).toContain("accessibilityLabel={showPw ? t('login.hidePassword') : t('login.showPassword')}");
    expect(i18nEn).toContain('"login.hidePassword": "Hide password"');
    expect(i18nEn).toContain('"login.showPassword": "Show password"');
    expect(read('app/login.tsx')).toContain('secureTextEntry={!showPw}');
    expect(read('app/login.tsx')).not.toContain('Show password</Text>');
    expect(read('app/change-password.tsx')).toContain('rules={passwordRules(next, current, confirm)}');
    expect(read('app/settings.tsx')).toContain('rules={rules}');
  });
});

describe('smaller buttons on alerts and empty states', () => {
  it('small variant keeps a >=44px touch target', () => {
    const ui = read('src/components/ui.tsx');
    expect(ui).toContain("BUTTON_MIN_HEIGHT: Record<ButtonSize, number> = { default: 58, small: 44 }");
    expect(ui).toContain('primarySmall: { minHeight: 44');
    expect(ui).toContain('ghostSmall: { minHeight: 44');
  });
  it('empty-state action uses the small variant; alert ack is the inverted theme CTA', () => {
    expect(read('src/components/ui.tsx')).toContain('<PrimaryButton size="small" title={actionTitle}');
    const alerts = read('app/alerts.tsx');
    // WAVE2: inverted C.text Acknowledge on the C.card severity card (both themes).
    expect(alerts).toContain("accessibilityLabel={t('alerts.acknowledgeA11y')}");
    expect(i18nEn).toContain('"alerts.acknowledgeA11y": "Acknowledge alert"');
    expect(alerts).toContain('backgroundColor: C.text');
    expect(alerts).toContain('<GhostButton size="small" title={t(\'common.cancel\')}');
    expect(i18nEn).toContain("'common.cancel': 'Cancel'");
  });
});

describe('guardrails unchanged', () => {
  it('no bulk marking; save gate still disabled while blocked', () => {
    expect(read('app/checklist.tsx')).not.toMatch(/mark all/i);
    expect(read('app/checklist.tsx')).toContain('disabled={saveBlocked}');
    expect(read('app/checklist.tsx')).toContain('nextPending');
  });
});
