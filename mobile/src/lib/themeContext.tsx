import React, { createContext, useContext, useEffect, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { KEYS } from './storage';
import { C, ThemeMode, applyThemeMode, parseThemeMode, resolveTheme } from '../theme';

interface ThemeCtx {
  mode: ThemeMode;
  colors: typeof C;
  isDaylight: boolean;
  setMode: (m: ThemeMode) => void;
}
const Ctx = createContext<ThemeCtx>({
  mode: 'obsidian', colors: C, isDaylight: false, setMode: () => {},
});
export const useTheme = () => useContext(Ctx);

/** Per-device Appearance (Obsidian default / Daylight). Persisted in
 * plaintext AsyncStorage (KEYS.theme, non-sensitive: survives logout,
 * applies pre-login). Hydration is non-blocking — splash never waits. */
export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>('obsidian');
  useEffect(() => {
    AsyncStorage.getItem(KEYS.theme)
      .then((v) => setModeState(parseThemeMode(v)))
      .catch(() => { /* keep obsidian */ });
  }, []);
  // Swap live palette before children render so inline C.* styles follow.
  applyThemeMode(mode);
  const setMode = (m: ThemeMode) => {
    setModeState(m);
    AsyncStorage.setItem(KEYS.theme, m).catch(() => { /* session-only */ });
  };
  return (
    <Ctx.Provider value={{ mode, colors: resolveTheme(mode) as typeof C, isDaylight: mode === 'daylight', setMode }}>
      {children}
    </Ctx.Provider>
  );
}
