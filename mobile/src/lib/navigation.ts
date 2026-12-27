/** Safe back navigation.
 *
 * `router.back()` with an empty stack (deep link, web reload, direct
 * route entry, notification open) throws the expo-router warning
 * "The action 'POP' was not handled by any navigator" and leaves the
 * user stuck. Every back affordance must go through here: pop when
 * there is history, otherwise replace to a known home route.
 */
export interface BackRouter {
  canGoBack?: () => boolean;
  back: () => void;
  replace: (href: any) => void;
}

export const HOME_ROUTE = '/(tabs)';

export function goBackOrHome(router: BackRouter, fallback: string = HOME_ROUTE): void {
  if (router.canGoBack?.()) router.back();
  else router.replace(fallback as any);
}
