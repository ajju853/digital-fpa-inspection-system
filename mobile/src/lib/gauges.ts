/**
 * Gauge Calibration Tracker — mobile logic.
 * The backend is the enforcement point (expired/inactive gauges are
 * blocked on measurement save with no inspector bypass); this module
 * only mirrors the derived status so the UI can block early with the
 * same message and never offer an unusable gauge as selectable.
 */
export const CALIBRATION_EXPIRED_MESSAGE =
  'Calibration Expired — This gauge cannot be used for this inspection.';

/** Optional translator (i18n t) so status/block text localizes;
 * omitted in unit tests / non-UI callers, English defaults apply. */
export type GaugeTranslator = (
  key: 'flow.gauge.blockSelect' | 'flow.gauge.blockExpired'
    | 'flow.gauge.blockInactive' | 'flow.gauge.blockNoRecord'
    | 'flow.gauge.statusValid' | 'flow.gauge.statusValidDue'
    | 'flow.gauge.statusExpired' | 'flow.gauge.statusExpiredDue'
    | 'flow.gauge.statusInactive' | 'flow.gauge.statusNoRecord',
  vars?: Record<string, string | number>) => string;

export type CalibrationStatus = 'VALID' | 'EXPIRED' | 'INACTIVE' | 'NO_CALIBRATION';

export interface Gauge {
  id: string;
  code: string;
  name: string;
  gauge_type: string;
  serial_number?: string | null;
  range_min?: number | null;
  range_max?: number | null;
  range_unit?: string | null;
  resolution?: number | null;
  resolution_unit?: string | null;
  certificate_number?: string | null;
  last_calibration_date?: string | null;
  calibration_due_date?: string | null;
  calibration_status: CalibrationStatus;
  days_until_due?: number | null;
  is_active: boolean;
  usable: boolean;
}

/** Checkpoint snapshot config set by Quality Engineering (backend). */
export function checkpointNeedsGauge(cp: any): boolean {
  return !!(cp?.snapshot?.config?.gauge_required ?? cp?.config?.gauge_required);
}

export function approvedGaugeTypes(cp: any): string[] {
  const types = cp?.snapshot?.config?.gauge_types ?? cp?.config?.gauge_types;
  return Array.isArray(types) ? types.map(String) : [];
}

export function isGaugeUsable(g: Gauge | null | undefined): boolean {
  return !!g && g.is_active && g.calibration_status === 'VALID' && g.usable !== false;
}

/** Blocking message for an unusable gauge, or null when usable. */
export function gaugeBlockMessage(
  g: Gauge | null | undefined, t?: GaugeTranslator,
): string | null {
  if (!g) return t ? t('flow.gauge.blockSelect')
    : 'Select or scan a calibrated gauge for this checkpoint.';
  if (g.calibration_status === 'EXPIRED') {
    return t ? t('flow.gauge.blockExpired')
      : CALIBRATION_EXPIRED_MESSAGE;
  }
  if (g.calibration_status === 'INACTIVE' || !g.is_active)
    return t ? t('flow.gauge.blockInactive', { code: g.code })
      : `Gauge ${g.code} is inactive and cannot be used for this inspection.`;
  if (g.calibration_status === 'NO_CALIBRATION')
    return t ? t('flow.gauge.blockNoRecord', { code: g.code })
      : `Gauge ${g.code} has no calibration record and cannot be used for this inspection.`;
  return null;
}

export function gaugeStatusLabel(
  g: Gauge, t?: GaugeTranslator,
): string {
  switch (g.calibration_status) {
    case 'VALID':
      if (g.calibration_due_date) {
        return t ? t('flow.gauge.statusValidDue',
          { date: g.calibration_due_date })
          : `Valid · due ${g.calibration_due_date}`;
      }
      return t ? t('flow.gauge.statusValid') : 'Valid';
    case 'EXPIRED':
      if (g.calibration_due_date) {
        return t ? t('flow.gauge.statusExpiredDue',
          { date: g.calibration_due_date })
          : `Expired · was due ${g.calibration_due_date}`;
      }
      return t ? t('flow.gauge.statusExpired') : 'Expired';
    case 'INACTIVE':
      return t ? t('flow.gauge.statusInactive') : 'Inactive';
    default:
      return t ? t('flow.gauge.statusNoRecord')
        : 'No calibration record';
  }
}

export function gaugeRangeLabel(g: Gauge): string {
  if (g.range_min == null && g.range_max == null) return g.gauge_type;
  return `${g.gauge_type} · ${g.range_min ?? '—'}–${g.range_max ?? '—'} ${g.range_unit ?? ''}`.trim();
}

/** Gauges offered for a checkpoint: approved types first-class, usable
 * gauges before blocked ones (blocked stay visible with the reason so
 * the inspector understands why their gauge cannot be used). */
export function gaugesForCheckpoint(gauges: Gauge[], cp: any): Gauge[] {
  const approved = approvedGaugeTypes(cp).map((t) => t.toLowerCase());
  const typeOk = (g: Gauge) =>
    approved.length === 0 || approved.includes(g.gauge_type.toLowerCase());
  return [...gauges].sort((a, b) => {
    const rank = (g: Gauge) => (typeOk(g) ? 0 : 2) + (isGaugeUsable(g) ? 0 : 1);
    return rank(a) - rank(b) || a.code.localeCompare(b.code);
  });
}

export function gaugeTypeApproved(g: Gauge, cp: any): boolean {
  const approved = approvedGaugeTypes(cp).map((t) => t.toLowerCase());
  return approved.length === 0 || approved.includes(g.gauge_type.toLowerCase());
}
