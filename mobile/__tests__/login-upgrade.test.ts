/** Mobile Login Daylight upgrade: StatusBar theme fix, brand header,
 * single in-field icons, honest trust footer. Auth logic preserved. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const login = read('app/login.tsx');
const icons = read('src/components/icons.tsx');

describe('login industrial redesign', () => {
  const layout = read('app/_layout.tsx');
  it('StatusBar follows theme', () => {
    expect(login).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
  });
  it('brand header + machined SERVER button, E-clip fix', () => {
    expect(login).toContain('width: 38, height: 38, borderRadius: 10');
    expect(login).toContain('<Icon name="server"');
    expect(icons).toContain('server: [ // Server');
    expect(login).toContain('minHeight: 34');
    expect(login).toContain('hitSlop={7}');
    expect(login).toContain("lineHeight: 16, paddingVertical: 2, includeFontPadding: false }}>{t('login.server')}");
  });
  it('one-line hero, eyebrow, subtitle', () => {
    expect(login).toContain("t('login.eyebrow')"); // OPERATOR & QUALITY SIGN-IN
    expect(login).toContain('fontSize: isNarrow ? 26 : 28');
    expect(login).toContain("isDaylight ? '#65A30D' : '#DCFF00'");
    expect(login).toContain("t('login.roleFromServer')");
    expect(login).not.toContain('Welcome{');
  });
  it('theme-native card: dark Obsidian, white Daylight, no white slab', () => {
    expect(login).toContain("card: '#181B18'");
    expect(login).toContain("card: '#FFFFFF'");
    expect(login).toContain("inputIdleBg: '#101210'");
    expect(login).toContain("t('login.shiftAccess')");
    expect(login).toContain("t('login.offlineVault')");
    expect(login).not.toContain('C.nested');
    expect(login).not.toContain('#F2F7E4');
  });
  it('inputs Android-safe: constant border, no Android elevation toggle, web outline', () => {
    expect(login).toContain('borderWidth: 1.5');
    expect(login).toContain("focused && Platform.OS !== 'android'");
    expect(login).toContain('elevation: 0');
    expect(login).toContain("Platform.OS === 'web' ? { outlineStyle: 'none' as const }");
    expect(login).toContain('minHeight: 48');
    expect(login).toContain('borderRadius: 10, paddingLeft: 12');
    expect(login).toContain("inputFocusBorder: '#DCFF00'");
    expect(login).toContain("textAlignVertical: 'center'");
  });
  it('Next jump + NEXT chip + inline min/forgot row', () => {
    expect(login).toContain('const pwRef = useRef<TextInput>(null);');
    expect(login).toContain('onSubmitEditing={() => pwRef.current?.focus()}');
    expect(login).toContain('blurOnSubmit={false}');
    expect(login).toContain("t('login.nextHint')"); // NEXT ↵ chip
    expect(login).toContain("t('shared.minChars', { min: PASSWORD_MIN_LENGTH })");
    expect(login).not.toContain('tap eye to view');
  });
  it('machined CTA, g descender clip fix', () => {
    expect(login).toContain("backgroundColor: '#DCFF00'");
    expect(login).toContain("borderColor: '#BFE300'");
    expect(login).toContain('minHeight: 50');
    expect(login).toContain('fontSize: 15.5, fontFamily: FONT.heading, lineHeight: 24, paddingVertical: 2, includeFontPadding: false');
    expect(login).toContain('width: 36, height: 36, borderRadius: 7');
    expect(login).not.toContain('GRAD_HERO');
    expect(login).not.toContain('fontWeight');
  });
  it('safe-area bottom + quiet footer with real server label', () => {
    expect(login).toContain('paddingBottom: Math.max(insets.bottom, 16) + 12');
    expect(login).toContain('paddingTop: insets.top + 16, paddingHorizontal: 18');
    expect(login).toContain('serverDisplayLabel(serverBase)');
    expect(login).toContain('v1.0 · IST');
    expect(login).not.toContain('10.17.175.201');
  });
  it('memoized CAD backdrop clipped', () => {
    expect(login).toContain('React.memo(function LoginBackdrop');
    expect(login).toContain("[StyleSheet.absoluteFill, { overflow: 'hidden' }]");
    // Grid fades via radial mask — no hard rectangular seam
    expect(login).toContain('<Mask id="loginGridMask">');
    expect(login).toContain('<G mask="url(#loginGridMask)">');
    expect(login).toContain('id="loginGridFade" cx="100%" cy="0%" r="85%"');
  });
  it('hero + card optically centered, no fixed hero margin', () => {
    expect(login).toContain("flex: 1, justifyContent: 'center', paddingVertical: 20");
    expect(login).not.toContain('marginTop: 26');
  });
  it('layout: no native useWindowDimensions subscription', () => {
    expect(layout).toContain('function WebShellFrame');
    expect(layout).toContain("Platform.OS === 'web'");
    const themed = layout.slice(layout.indexOf('function ThemedShell'));
    expect(themed).not.toContain('useWindowDimensions()');
  });
  it('auth logic preserved', () => {
    expect(login).toContain('login(username.trim(), password)');
    expect(login).toContain('userSwitchWarning');
    expect(login).toContain("router.replace('/(tabs)')");
    expect(login).toContain("router.push('/settings')");
    expect(login).toContain("router.push('/forgot-password')");
    expect(login).toContain("accessibilityLabel={t('login.signIn')}");
    expect(login).toContain('accessibilityRole="header"');
    expect(login).toContain('keyboardShouldPersistTaps="handled"');
  });
});
