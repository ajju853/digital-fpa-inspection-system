jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('expo-secure-store', () => ({
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'whenUnlockedThisDeviceOnly',
  getItemAsync: async () => null, setItemAsync: async () => {}, deleteItemAsync: async () => {},
}));
jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: { getItem: async () => null, setItem: async () => {}, multiRemove: async () => {} },
}));
import { C, DAYLIGHT, OBSIDIAN, applyThemeMode, parseThemeMode, statusBg, statusTextColor } from '../src/theme';
import { KEYS, isSensitiveKey } from '../src/lib/storage';

describe('daylight theme', () => {
  afterEach(() => applyThemeMode('obsidian'));
  it('parses with obsidian fallback', () => {
    expect(parseThemeMode('daylight')).toBe('daylight');
    expect(parseThemeMode('obsidian')).toBe('obsidian');
    expect(parseThemeMode(null)).toBe('obsidian');
    expect(parseThemeMode('junk')).toBe('obsidian');
  });
  it('theme key is non-sensitive (survives logout)', () => {
    expect(KEYS.theme).toBe('fpa_theme');
    expect(isSensitiveKey(KEYS.theme)).toBe(false);
  });
  it('daylight has every obsidian token', () => {
    expect(Object.keys(DAYLIGHT).sort()).toEqual(Object.keys(OBSIDIAN).sort());
  });
  it('never lime text on light surfaces', () => {
    expect(DAYLIGHT.accentText).not.toBe('#DCFF00');
    expect(DAYLIGHT.primaryDeep).not.toBe('#DCFF00');
    expect(DAYLIGHT.primary).toBe('#DCFF00'); // fill only, black text
    expect(DAYLIGHT.onPrimary).toBe('#121412');
  });
  it('daylight status text darkened AA variants', () => {
    expect(statusTextColor('APPROVED', 'daylight')).toBe('#15803D');
    expect(statusTextColor('REJECTED', 'daylight')).toBe('#B4232A'); // AA on ngBg/canvas
    expect(statusTextColor('UNDER_REVIEW', 'daylight')).toBe('#B45309');
    expect(statusBg('APPROVED', 'daylight')).toBe('#DCFCE7');
    expect(statusTextColor('APPROVED')).toBe(OBSIDIAN.okDark);
  });
  it('applyThemeMode swaps live palette and back', () => {
    applyThemeMode('daylight');
    expect(C.bg).toBe('#F4F6F2');
    expect(C.text).toBe('#121412');
    applyThemeMode('obsidian');
    expect(C.bg).toBe('#121412');
    expect(C.text).toBe('#FFFFFF');
  });
});
