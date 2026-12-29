/** 2-hourly Patrol Inspection (Phase 4) — API + pure helpers.
 * Slots exist only for RUNNING machines in the active IST shift;
 * patrol runs as inspection_kind=PATROL (FPA KPIs stay pure).
 * Backend RBAC authoritative; Inspector can never skip. */
import { api } from './api';

export type SlotStatus = 'UPCOMING' | 'DUE' | 'IN_PROGRESS'
  | 'COMPLETED_OK' | 'COMPLETED_NG' | 'MISSED' | 'SKIPPED';

export interface PatrolSlot {
  id: string; machine_id: string; machine_code: string | null;
  machine_name: string | null; area_code: string | null;
  shift_name: string; window_start: string; window_end: string;
  grace_end: string; window_label_ist: string; status: SlotStatus;
  inspection_id: string | null; skip_reason: string | null;
  running_status: string | null; duplicate?: boolean;
}

export interface MyDue {
  items: PatrolSlot[]; due_count: number; missed_count: number;
  upcoming_count: number; active_shift: string | null;
  disclaimer: string;
}

export const SLOT_LABELS: Record<SlotStatus, string> = {
  UPCOMING: 'Upcoming', DUE: 'Due now', IN_PROGRESS: 'In progress',
  COMPLETED_OK: 'Done OK', COMPLETED_NG: 'Done NG',
  MISSED: 'Missed', SKIPPED: 'Skipped',
};

/** Minutes until window close (negative = in grace / overdue). */
export function minutesToClose(
  slot: Pick<PatrolSlot, 'window_end'>, now = Date.now(),
): number {
  return Math.round((Date.parse(slot.window_end) - now) / 60000);
}

export function countdownLabel(
  slot: Pick<PatrolSlot, 'status' | 'window_end' | 'grace_end'>,
  now = Date.now(),
): string {
  if (slot.status === 'MISSED') return 'Missed — escalated to QE/QM';
  if (slot.status === 'UPCOMING') return 'Upcoming window';
  const mins = minutesToClose(slot, now);
  if (mins > 0) return `Closes in ${mins} min`;
  const graceMins = Math.round(
    (Date.parse(slot.grace_end) - now) / 60000);
  return graceMins > 0
    ? `Grace period — ${graceMins} min left`
    : 'Past grace period';
}

export function sortMyDue(items: PatrolSlot[]): PatrolSlot[] {
  const rank: Record<SlotStatus, number> = {
    DUE: 0, IN_PROGRESS: 1, MISSED: 2, UPCOMING: 3,
    COMPLETED_OK: 4, COMPLETED_NG: 4, SKIPPED: 5,
  };
  return [...items].sort((a, b) =>
    rank[a.status] - rank[b.status]
    || a.window_start.localeCompare(b.window_start));
}

export const fetchMyDue = () => api<MyDue>('/patrol/my-due');

export const startPatrol = (slotId: string) =>
  api<PatrolSlot>(`/patrol/${slotId}/start`,
    { method: 'POST', body: {} });

export const skipPatrol = (slotId: string, reason: string) =>
  api<PatrolSlot>(`/patrol/${slotId}/skip`,
    { method: 'POST', body: { reason } });

export const setRunningStatus = (
  machineId: string, status: 'RUNNING' | 'IDLE' | 'OFF'
    | 'MAINTENANCE',
) => api(`/patrol/machines/${machineId}/running-status`,
  { method: 'PUT', body: { status } });
