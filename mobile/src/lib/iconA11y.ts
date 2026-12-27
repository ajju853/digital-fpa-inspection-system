/**
 * Accessibility props that hide a decorative icon from assistive tech.
 *
 * DEF-013: `accessibilityElementsHidden` (iOS) and
 * `importantForAccessibility` (Android) are native-only RN props.
 * react-native-svg's web build forwards unknown props straight to the
 * DOM <svg> element, so passing them on Expo Web makes React DOM warn
 * about unrecognised props. On web the equivalent is `aria-hidden`;
 * on native keep the original props so VoiceOver/TalkBack behaviour
 * is unchanged.
 */
export function decorativeIconA11yProps(platform: string) {
  return platform === 'web'
    ? ({ 'aria-hidden': true } as const)
    : ({
        accessibilityElementsHidden: true,
        importantForAccessibility: 'no' as const,
      } as const);
}
