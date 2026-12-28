/** Second UI audit: safe-area, keyboard, status-bar, header titles. */
import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');

describe('second mobile UI audit fixes', () => {
  it('every stack route has a human header title', () => {
    const layout = read('app/_layout.tsx');
    for (const route of ['alerts', 'intelligence', 'machine-health', 'shift-handover',
      'defect-history', 'golden-compare', 'production-change']) {
      expect(layout).toContain(`name="${route}" options={{ title:`);
    }
    expect(layout).toContain('SafeAreaProvider');
  });

  it('tab bar respects bottom safe-area inset', () => {
    const tabs = read('app/(tabs)/_layout.tsx');
    expect(tabs).toContain('useSafeAreaInsets');
    expect(tabs).toContain('insets.bottom');
  });

  it('splash/success status bar is theme-aware like login (Daylight canvas is light)', () => {
    for (const f of ['app/index.tsx', 'app/success.tsx']) {
      expect(read(f)).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
    }
    // Login supports Daylight: white icons were invisible on the light canvas.
    expect(read('app/login.tsx')).toContain("<StatusBar style={isDaylight ? 'dark' : 'light'} />");
  });

  it('form screens avoid keyboard covering fields', () => {
    expect(read('src/components/ui.tsx')).toContain('KeyboardScreen');
    expect(read('src/components/ui.tsx')).toContain('keyboardShouldPersistTaps="handled"');
    expect(read('app/change-password.tsx')).toContain('<KeyboardScreen');
    expect(read('app/forgot-password.tsx')).toContain('<KeyboardScreen');
    expect(read('app/login.tsx')).toContain('keyboardShouldPersistTaps="handled"');
  });

  it('image preview height is responsive, not fixed pixels', () => {
    const preview = read('app/image-preview.tsx');
    expect(preview).toContain('useWindowDimensions');
    expect(preview).not.toContain('height: zoomed ? 720 : 480');
  });

  it('success/rejection cannot be swipe-back to submit', () => {
    const layout = read('app/_layout.tsx');
    expect(layout).toContain('name="success" options={{ headerShown: false, gestureEnabled: false }}');
    expect(layout).toContain('name="rejection" options={{ headerShown: false, gestureEnabled: false }}');
  });
});
