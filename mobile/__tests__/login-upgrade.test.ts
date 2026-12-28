/** Mobile Login Daylight upgrade: StatusBar theme fix, brand header,
 * single in-field icons, honest trust footer. Auth logic preserved. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const login = read('app/login.tsx');
const icons = read('src/components/icons.tsx');

describe('login upgrade', () => {
  it('StatusBar follows theme (dark icons on Daylight, light on Obsidian)', () => {
    expect(login).toContain("import { useTheme } from '../src/lib/themeContext'");
    expect(login).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
    expect(login).not.toContain('<StatusBar style="light" />');
  });

  it('brand header wordmark + SERVER pill with server glyph', () => {
    expect(login).toContain('Digital FPA');
    expect(login).toContain('QUALITY SYSTEM');
    expect(login).toContain('<Icon name="server"');
    expect(icons).toContain('server: [ // Server');
    expect(icons).toContain('info: [ // Info');
  });

  it('micro-tweaks: soft radial glows + compact SERVER pill (36 + hitSlop 6 = 48dp)', () => {
    expect(login).toContain('RadialGradient');
    expect(login).toContain('peakOpacity={isDaylight ? 0.12 : 0.06}');
    expect(login).toContain('peakOpacity={isDaylight ? 0.09 : 0.065}');
    expect(login).not.toContain("rgba(220,255,0,0.16)");
    expect(login).toContain('accessibilityLabel="Server settings" hitSlop={6}');
    expect(login).toContain('minHeight: 36');
  });

  it('headline lime period + automatic-role subtitle', () => {
    expect(login).toContain("isDaylight ? '#84CC16' : C.lime");
    expect(login).toContain('Sign in — role loads automatically from server.');
  });

  it('single in-field icons, clean labels, compact password tip', () => {
    expect(login).toContain('<Icon name="profile" size={20}');
    expect(login).toContain('<Icon name="lock" size={20}');
    expect(login).toContain('Min ${PASSWORD_MIN_LENGTH} characters · tap eye to view');
    expect(login).not.toContain('Your account password is at least');
  });

  it('gradient CTA + honest footer (real server label, no fake dot)', () => {
    expect(login).toContain('GRAD_HERO');
    expect(login).toContain('serverDisplayLabel(serverBase)');
    expect(login).toContain('Offline ready · Encrypted vault · v1.0');
    expect(login).not.toContain('10.17.175.201');
  });

  it('decorative glows are clipped (no horizontal document overflow on web)', () => {
    expect(login).toContain("[StyleSheet.absoluteFill, { overflow: 'hidden' }]");
  });

  it('form card polish: hint box always light on white card, sleeker proportions', () => {
    // C.nested is #FFFFFF in both themes, so no dark-tint branch on the hint.
    expect(login).toContain("backgroundColor: '#F2F7E4'");
    expect(login).toContain("borderColor: '#DCE8BC'");
    expect(login).toContain('<Icon name="info" size={16} color="#3F6212" />');
    expect(login).toContain('color: ON_WHITE_MUTED, fontSize: 12.5');
    expect(login).not.toContain('C.primaryTint');
    expect(login).not.toContain('C.primaryDeep');
    expect(login).toContain('minHeight: 52,');
    expect(login).toContain('minHeight: 54, borderRadius: 999');
    expect(login).toContain('width: 40, height: 40, borderRadius: 20');
    expect(login).toContain('borderRadius: 26, paddingHorizontal: 20');
  });

  it('micro-polish: Next jumps to password, tactile focus, footer contrast', () => {
    expect(login).toContain('const pwRef = useRef<TextInput>(null);');
    expect(login).toContain('onSubmitEditing={() => pwRef.current?.focus()}');
    expect(login).toContain('blurOnSubmit={false}');
    expect(login).toContain('<TextInput ref={pwRef} value={password}');
    expect(login).toContain("backgroundColor: focused ? '#FFFFFF' : INPUT_FILL");
    expect(login).toContain("borderColor: focused ? '#121412' : INPUT_BORDER");
    expect(login).toContain("shadowColor: '#DCFF00', shadowOpacity: 0.34, shadowRadius: 6");
    // Android Expo Go keyboard-dismiss guard: constant border, no
    // dynamic elevation/shadow toggle on Android, web-only outline.
    expect(login).toContain('borderWidth: 1.5');
    expect(login).toContain("focused && Platform.OS !== 'android'");
    expect(login).toContain('elevation: 0');
    expect(login).toContain("Platform.OS === 'web' ? { outlineStyle: 'none' as const }");
    expect(login).toContain('React.memo(function LoginBackdrop');
    expect(login).toContain("color={focus === 'user' ? C.onNested : C.onNestedMuted}");
    expect(login).toContain("color={focus === 'pw' ? C.onNested : C.onNestedMuted}");
    expect(login).toContain('color: C.muted, fontSize: 11.5');
  });

  it('auth logic preserved', () => {
    expect(login).toContain('login(username.trim(), password)');
    expect(login).toContain('userSwitchWarning');
    expect(login).toContain("router.push('/settings')");
    expect(login).toContain("router.push('/forgot-password')");
    expect(login).toContain('accessibilityLabel="Sign in"');
    expect(login).toContain('keyboardShouldPersistTaps="handled"');
  });
});
