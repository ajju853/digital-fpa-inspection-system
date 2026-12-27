/** Legacy /profile entry point (DEF-014).
 * The real profile screen lives at app/(tabs)/profile.tsx.
 * This file exists only because snapshot pushes cannot delete the
 * old root profile screen from the remote — overwriting it with a
 * redirect guarantees /profile always lands on the new tab screen
 * (with tab bar), never the old design. */
import { Redirect } from 'expo-router';

export default function ProfileRedirect() {
  return <Redirect href="/(tabs)/profile" />;
}
