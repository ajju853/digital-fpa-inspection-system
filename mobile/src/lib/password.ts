/** Password rules shown next to password fields. Mirrors the backend
 * schema (new_password: min 8, max 128) — display only, the server
 * remains the authority. No API change. */
export const PASSWORD_MIN_LENGTH = 12; // backend SEC-FPA-005 min 12
export const PASSWORD_MAX_LENGTH = 128;

export interface PasswordRule {
  id: string;
  label: string;
  met: boolean;
}

export function passwordRules(next: string, current?: string, confirm?: string): PasswordRule[] {
  const rules: PasswordRule[] = [
    {
      id: 'length',
      label: `At least ${PASSWORD_MIN_LENGTH} characters`,
      met: next.length >= PASSWORD_MIN_LENGTH && next.length <= PASSWORD_MAX_LENGTH,
    },
  ];
  if (current !== undefined) {
    rules.push({
      id: 'different',
      label: 'Different from current password',
      met: next.length > 0 && next !== current,
    });
  }
  if (confirm !== undefined) {
    rules.push({
      id: 'match',
      label: 'Both new passwords match',
      met: next.length > 0 && next === confirm,
    });
  }
  return rules;
}

export function passwordRulesMet(next: string, current?: string, confirm?: string): boolean {
  return passwordRules(next, current, confirm).every((r) => r.met);
}
