import { api } from './api';

// 2-hourly Patrol Inspection (Phase 4, backend /patrol). Slots exist
// only for RUNNING machines in the active IST shift; patrol runs as
// inspection_kind=PATROL so FPA KPIs stay pure. Backend RBAC is
// authoritative; helpers here are presentation mirrors for tests.

export type SlotStatus = 'UPCOMING' | 'DUE' | 'IN_PROGRESS'
  | 'COMPLETED_OK' | 'COMPLETED_NG' | 'MISSED' | 'SKIPPED';
export type RunningStatus = 'RUNNING' | 'IDLE' | 'OFF'
  | 'MAINTENANCE' | 'UNKNOWN';

export interface PatrolConfig {
  version: number; is_demo: boolean; interval_minutes: number;
  grace_minutes: number; reminder_before_minutes: number;
  shifts: { name: string; start: string; end: string }[];
  enabled_area_ids: string[]; excluded_machine_ids: string[];
  note: string | null; disclaimer: string;
}

export interface PatrolSlot {
  id: string; machine_id: string; machine_code: string | null;
  machine_name: string | null; area_id: string;
  area_code: string | null; shift_name: string;
  window_start: string; window_end: string; grace_end: string;
  window_label_ist: string; status: SlotStatus;
  inspection_id: string | null; started_by: string | null;
  started_at: string | null; completed_at: string | null;
  skip_reason: string | null; skipped_by: string | null;
  running_status: RunningStatus | null; version: number;
  duplicate?: boolean;
}

export interface PatrolBoardMachine {
  machine_id: string; machine_code: string; machine_name: string;
  area_id: string; area_code: string | null; is_active: boolean;
  running_status: RunningStatus; slots: PatrolSlot[];
}

export interface PatrolBoard {
  config: PatrolConfig;
  active_shift: { name: string; start: string; end: string } | null;
  columns: { window_start: string; window_end: string;
             label_ist: string }[];
  machines: PatrolBoardMachine[];
  summary: Record<string, number>;
  due_count: number; missed_count: number;
  compliance_rate: number | null; disclaimer: string;
  generated_at: string;
}

export const SLOT_LABELS: Record<SlotStatus, string> = {
  UPCOMING: 'Upcoming', DUE: 'Due now', IN_PROGRESS: 'In progress',
  COMPLETED_OK: 'Done OK', COMPLETED_NG: 'Done NG',
  MISSED: 'Missed', SKIPPED: 'Skipped',
};

export function slotPillClass(status: SlotStatus): string {
  switch (status) {
    case 'COMPLETED_OK': return 'pill pill-ok';
    case 'COMPLETED_NG': case 'MISSED': return 'pill pill-ng';
    case 'DUE': case 'IN_PROGRESS': return 'pill pill-warn';
    case 'UPCOMING': return 'pill pill-info';
    default: return 'pill pill-muted';
  }
}

/** Matrix cell for a machine at a column window (null = no slot:
 * machine not running in that window — idle/off/unknown). */
export function slotForWindow(
  machine: PatrolBoardMachine, windowStart: string,
): PatrolSlot | null {
  return machine.slots.find((s) => s.window_start === windowStart)
    ?? null;
}

export function complianceLabel(board: PatrolBoard): string {
  if (board.compliance_rate === null) return '—';
  return `${Math.round(board.compliance_rate * 100)}%`;
}

export function fetchPatrolBoard(): Promise<PatrolBoard> {
  return api<PatrolBoard>('/patrol/board');
}

export function setRunningStatus(
  machineId: string, status: Exclude<RunningStatus, 'UNKNOWN'>,
): Promise<{ machine_id: string; status: string }> {
  return api(`/patrol/machines/${machineId}/running-status`, {
    method: 'PUT', body: { status },
  });
}

export function startPatrol(
  slotId: string, partRevisionId?: string,
): Promise<PatrolSlot> {
  return api<PatrolSlot>(`/patrol/${slotId}/start`, {
    method: 'POST',
    body: partRevisionId ? { part_revision_id: partRevisionId } : {},
  });
}

export function skipPatrol(
  slotId: string, reason: string,
): Promise<PatrolSlot> {
  return api<PatrolSlot>(`/patrol/${slotId}/skip`, {
    method: 'POST', body: { reason },
  });
}

export function updatePatrolConfig(body: {
  interval_minutes: number; grace_minutes: number;
  reminder_before_minutes: number;
}): Promise<PatrolConfig> {
  return api<PatrolConfig>('/patrol/config', { method: 'PUT', body });
}

/** Formula-safe CSV of the matrix (leading =,+,-,@ escaped). */
export function patrolCsv(board: PatrolBoard): string {
  const esc = (v: string) => {
    const safe = /^[=+\-@]/.test(v) ? `'${v}` : v;
    return `"${safe.replace(/"/g, '""')}"`;
  };
  const head = ['Machine', 'Area', 'Running',
    ...board.columns.map((c) => c.label_ist)];
  const lines = [head.map(esc).join(',')];
  for (const m of board.machines) {
    const cells = board.columns.map((c) => {
      const slot = slotForWindow(m, c.window_start);
      return slot ? SLOT_LABELS[slot.status] : '—';
    });
    lines.push([m.machine_code, m.area_code ?? '', m.running_status,
      ...cells].map(esc).join(','));
  }
  return lines.join('\n');
}

export function validatePatrolPolicy(f:{interval_minutes:string;
  grace_minutes:string;reminder_before_minutes:string}):string|null{
  const iv=Number(f.interval_minutes),gr=Number(f.grace_minutes),
    rm=Number(f.reminder_before_minutes);
  if(![iv,gr,rm].every(Number.isFinite)) return 'Policy values must be numbers.';
  if(iv<15||iv>1440) return 'Interval must be 15–1440 minutes.';
  if(gr<0||gr>=iv) return 'Grace must be 0 or more and less than the interval.';
  if(rm<0||rm>=iv) return 'Reminder must be 0 or more and less than the interval.';
  return null;
}
