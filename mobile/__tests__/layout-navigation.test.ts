/** Universal responsive layout + safe-back (POP not handled) guards. */
jest.mock('react-native', () => ({ useWindowDimensions: () => ({ width: 390, height: 844, fontScale: 1 }) }));
jest.mock('react-native-safe-area-context', () => ({ useSafeAreaInsets: () => ({ top: 0, bottom: 0, left: 0, right: 0 }) }));

import { computeLayout, keyboardBehavior, tabBarContentInset } from '../src/lib/layout';
import { goBackOrHome } from '../src/lib/navigation';

describe('computeLayout verification sizes', () => {
  it.each([
    [320, 568, 'narrow'], [320, 640, 'narrow'], [360, 800, 'compact'],
    [390, 844, 'compact'], [412, 915, 'regular'], [768, 1024, 'tablet'],
  ] as const)('%sx%s is %s', (w, h, bp) => {
    const l = computeLayout(w, h);
    expect(l.breakpoint).toBe(bp);
    expect(l.isLandscape).toBe(false);
    expect(l.contentMaxWidth).toBe(760);
  });
  it('844x390 landscape phone is short-height with compact tab bar', () => {
    const l = computeLayout(844, 390);
    expect(l.isLandscape).toBe(true);
    expect(l.isShortHeight).toBe(true);
    expect(l.tabBarHeight).toBe(64);
    expect(l.scanOrbSize).toBe(48);
  });
  it('narrow 320 gets smaller gutter/labels/orb', () => {
    const l = computeLayout(320, 568);
    expect(l.isNarrow).toBe(true);
    expect(l.gutter).toBe(12);
    expect(l.tabLabelFontSize).toBe(9);
    expect(l.scanOrbSize).toBe(48);
  });
  it('tablet gutter is roomier', () => {
    expect(computeLayout(768, 1024).gutter).toBe(24);
    expect(computeLayout(768, 1024).isTablet).toBe(true);
  });
});

describe('tabBarContentInset', () => {
  it('default phone = 120 + inset (previous hardcoded value, now derived)', () => {
    expect(tabBarContentInset(0)).toBe(120);
    expect(tabBarContentInset(34)).toBe(154);
  });
  it('landscape/short bar needs less clearance', () => {
    expect(tabBarContentInset(0, computeLayout(844, 390))).toBe(106);
  });
  it('negative insets never shrink clearance', () => {
    expect(tabBarContentInset(-10)).toBe(120);
  });
});

describe('keyboardBehavior', () => {
  it('iOS pads, Android resize mode handles it, web none', () => {
    expect(keyboardBehavior('ios')).toBe('padding');
    expect(keyboardBehavior('android')).toBeUndefined();
    expect(keyboardBehavior('web')).toBeUndefined();
  });
});

describe('goBackOrHome (POP not handled guard)', () => {
  it('pops when history exists', () => {
    const r = { canGoBack: () => true, back: jest.fn(), replace: jest.fn() };
    goBackOrHome(r);
    expect(r.back).toHaveBeenCalledTimes(1);
    expect(r.replace).not.toHaveBeenCalled();
  });
  it('replaces to tabs when stack is empty (deep link/reload)', () => {
    const r = { canGoBack: () => false, back: jest.fn(), replace: jest.fn() };
    goBackOrHome(r);
    expect(r.back).not.toHaveBeenCalled();
    expect(r.replace).toHaveBeenCalledWith('/(tabs)');
  });
  it('honours a custom fallback and missing canGoBack', () => {
    const r = { back: jest.fn(), replace: jest.fn() };
    goBackOrHome(r, '/login');
    expect(r.replace).toHaveBeenCalledWith('/login');
  });
});

describe('back-navigation audit', () => {
  it('no screen calls router.back() directly — all go through goBackOrHome', () => {
    const fs = require('fs'); const path = require('path');
    const offenders: string[] = [];
    const walk = (dir: string) => {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (/\.tsx?$/.test(e.name) && !p.replace(/\\/g, '/').endsWith('lib/navigation.ts')) {
          if (fs.readFileSync(p, 'utf8').includes('router.back()')) offenders.push(p);
        }
      }
    };
    walk(path.join(__dirname, '..', 'app'));
    walk(path.join(__dirname, '..', 'src'));
    expect(offenders).toEqual([]);
  });
});

describe('real-device bug fixes', () => {
  it('server display label is host only, no scheme/api path', () => {
    const { serverDisplayLabel } = require('../src/lib/validate');
    expect(serverDisplayLabel('http://localhost:8001/api/v1')).toBe('localhost:8001');
    expect(serverDisplayLabel('https://fpa.example.com/api/v1')).toBe('fpa.example.com');
    expect(serverDisplayLabel('')).toBe('');
  });
  it('camera scrolls, viewfinder is height-responsive, footer is sticky', () => {
    const fs = require('fs'); const path = require('path');
    const s = fs.readFileSync(path.join(__dirname, '..', 'app/camera.tsx'), 'utf8');
    expect(s).toContain('<ScrollView');
    expect(s).toContain('layout.height * 0.4');
    expect(s).toContain('<StickyFooter>');
    expect(s).not.toContain('<FlatList');
  });
});
