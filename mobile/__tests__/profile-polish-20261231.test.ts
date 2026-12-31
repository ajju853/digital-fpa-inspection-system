import * as fs from 'fs';
import * as path from 'path';

const read = (f: string) =>
  fs.readFileSync(path.join(__dirname, '..', f), 'utf8').replace(/\r\n?/g, '\n');
const profile = read('app/(tabs)/profile.tsx');
const core = read('src/i18n/fragments/core.ts');

describe('Machine Pass / Profile industrial polish', () => {
  it('header is left-aligned with subtitle + online pill', () => {
    expect(profile).toContain("t('profile.subtitle')");
    expect(profile).toContain("t('profile.onlineBadge')");
    expect(profile).toContain("t('profile.offlineBadge')");
    expect(profile).not.toContain("textAlign: 'center' }}>\n        {t('profile.title')}");
  });

  it('ACTIVE pill sits on eyebrow row and full name gets 2 lines', () => {
    const eyebrow = profile.indexOf("t('profile.operatorPass')");
    const active = profile.indexOf("t('profile.activeBadge')");
    const name = profile.indexOf('{displayName}');
    expect(eyebrow).toBeGreaterThan(-1);
    expect(active).toBeGreaterThan(eyebrow);
    expect(name).toBeGreaterThan(active);
    expect(profile).toContain('numberOfLines={2} ellipsizeMode="tail">{displayName}');
  });

  it('lime QR card: Not linked on eyebrow, translucent tile, FONT.body, lime arrow orb', () => {
    const trace = profile.indexOf("t('profile.traceability')");
    const notLinked = profile.indexOf("t('profile.notLinked')");
    const machineQr = profile.indexOf("t('profile.machineQr')");
    expect(notLinked).toBeGreaterThan(trace);
    expect(machineQr).toBeGreaterThan(notLinked);
    expect(profile).toContain("backgroundColor: 'rgba(255,255,255,0.52)'");
    expect(profile).toContain('borderRadius: 14');
    expect(profile).toContain("fontFamily: FONT.body, lineHeight: 18, marginTop: 2");
    expect(profile).toContain('backgroundColor: C.primary, alignItems');
  });

  it('admin explainer + language note use FONT.body (no serif fallback)', () => {
    expect(profile).toContain("fontSize: 13, fontFamily: FONT.body, lineHeight: 18");
    expect(profile).toContain("fontSize: 11.5, fontFamily: FONT.body, lineHeight: 16");
  });

  it('grouped KPI bar with hairlines + sync badge', () => {
    expect(profile).toContain("t('profile.allSyncedBadge')");
    expect(profile).toContain("t('profile.pendingSyncBadge'");
    expect(profile).toContain('borderRadius: 16, overflow:');
    expect(profile.match(/width: 1, backgroundColor: C\.border, marginVertical: 10/g)).toHaveLength(2);
  });

  it('menu rows have 32px tonal tiles + right hints', () => {
    expect(profile).toContain('width: 32, height: 32, borderRadius: 9');
    expect(profile).toContain("hintKey: 'profile.menuSettingsHint'");
    expect(profile).toContain("hintKey: 'profile.menuGradeHint'");
    expect(profile).toContain("t('profile.menuSynced')");
  });

  it('menu icons are one straight-line monoline style, one size/stroke', () => {
    // Dense arc glyphs (cog/wifi-off/layers) rendered tiny/emoji-like
    // on Android; all three rows now share simple line glyphs.
    expect(profile).toContain("{ icon: 'sliders', labelKey: 'settings.title'");
    expect(profile).toContain("{ icon: 'clipboard', labelKey: 'offline.title'");
    expect(profile).toContain("{ icon: 'template', labelKey: 'profile.menuGradeRefs'");
    expect(profile).not.toContain("{ icon: 'settings'");
    expect(profile).not.toContain("{ icon: 'wifiOff'");
    expect(profile).not.toContain("{ icon: 'grade'");
    expect(profile).toContain('<Icon name={icon} size={20} color={C.neutralIcon} />');
  });

  it('logout + version footer', () => {
    expect(profile).toContain('minHeight: 52');
    expect(profile).toContain("t('profile.versionFooter')");
    expect(profile).toContain('fontFamily: FONT.mono');
    // bottom content clears the floating tab bar when scrolled to end
    expect(profile).toContain('paddingBottom: tabBarInset');
  });

  it('offline menu row uses short 1-line label (equal menu row heights)', () => {
    expect(profile).toContain("labelKey: 'offline.title'");
    expect(profile).not.toContain("labelKey: 'shared.offlineDraftsSync'");
  });

  it('new i18n keys exist in EN/HI/MR (3 each)', () => {
    for (const k of ['profile.subtitle', 'profile.onlineBadge', 'profile.offlineBadge',
      'profile.allSyncedBadge', 'profile.pendingSyncBadge', 'profile.menuSettingsHint',
      'profile.menuSynced', 'profile.menuGradeHint', 'profile.versionFooter']) {
      expect(core.split(`"${k}"`).length - 1).toBe(3);
    }
    expect(core).toContain('Scan a machine QR to link this pass for fast traceability.');
  });
});
