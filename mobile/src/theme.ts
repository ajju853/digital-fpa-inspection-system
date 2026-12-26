/** Premium industrial design system — docs/UI-ROLE-MATRIX.md §1 */
export const C = {
  ink: '#0B1220', ink2: '#101A2E', card: '#141F36', card2: '#1A2742',
  border: 'rgba(148,163,184,0.18)', text: '#F1F5F9', muted: '#94A3B8', faint: '#64748B',
  indigo: '#4F46E5', violet: '#7C3AED', cyan: '#06B6D4', sky: '#0EA5E9',
  ok: '#10B981', okDark: '#065F46', ng: '#F43F5E', ngDark: '#881337',
  amber: '#F59E0B', orange: '#F97316', slate: '#64748B', white: '#FFFFFF',
};
export const GRAD = ['#4F46E5', '#7C3AED'] as const;
export const GRAD_HERO = ['#1E3A8A', '#4F46E5', '#7C3AED'] as const;
export const R = { card: 20, ctrl: 14, pill: 999 };
export const S = { xs: 6, sm: 10, md: 16, lg: 22, xl: 30 };
export function statusColor(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'APPROVED': case 'OK': return C.ok;
    case 'REJECTED': case 'NG': return C.ng;
    case 'UNDER_REVIEW': return C.amber;
    case 'DRAFT': return C.sky;
    case 'QUEUED': case 'PENDING_SYNC': return C.orange;
    default: return C.slate;
  }
}
export function statusLabel(status?: string | null): string {
  const s = (status || 'UNKNOWN').toUpperCase();
  return s.replace(/_/g, ' ');
}
