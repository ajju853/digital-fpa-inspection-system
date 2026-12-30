// Pure UI validation / workflow rules, mirrored from the backend contract
// (backend remains the source of truth). Kept dependency-free so vitest can
// cover them without a DOM.

export interface CheckpointDraft {
  code: string;
  label: string;
  is_enabled: boolean;
  result_type: string;
  numeric_min: number | null;
  numeric_max: number | null;
}

/**
 * A checkpoint is an unconfigured placeholder purely by its label — matching
 * backend `checkpoint_is_configured`. A real checkpoint that Quality has
 * deliberately disabled is NOT a placeholder.
 */
export function isPlaceholderLabel(label: string | null | undefined): boolean {
  if (!label || !label.trim()) return true;
  return /QE TO CONFIGURE/i.test(label) || /^Checkpoint CP-/i.test(label.trim());
}

/** Errors that must block saving a checkpoint draft. Empty array = OK. */
export function checkpointSaveErrors(cps: CheckpointDraft[]): string[] {
  const errors: string[] = [];
  for (const c of cps) {
    if (!c.label.trim()) errors.push(`${c.code}: label is required.`);
    if (c.is_enabled && isPlaceholderLabel(c.label)) {
      errors.push(`${c.code}: placeholder [QE TO CONFIGURE] checkpoints must stay disabled until Quality configures a real label and criteria.`);
    }
    if (c.result_type === 'NUMERIC' && c.numeric_min !== null && c.numeric_max !== null && c.numeric_min > c.numeric_max) {
      errors.push(`${c.code}: numeric minimum must not exceed maximum.`);
    }
    if ((c.numeric_min !== null && Number.isNaN(c.numeric_min)) || (c.numeric_max !== null && Number.isNaN(c.numeric_max))) {
      errors.push(`${c.code}: numeric limits must be numbers.`);
    }
  }
  return errors;
}

export interface ReviewActionDef {
  action: string;
  label: string;
  cls: string;
  icon: string;
  needsComment: boolean;
  /** Inspection statuses from which the backend accepts this action. */
  from: string[];
}

export const REVIEW_ACTIONS: ReviewActionDef[] = [
  { action: 'APPROVE', label: 'Approve', cls: 'btn-ok', icon: 'check', needsComment: true, from: ['UNDER_REVIEW', 'REJECTED'] },
  { action: 'REJECT_CONFIRM', label: 'Confirm Rejection', cls: 'btn-ng', icon: 'x', needsComment: true, from: ['UNDER_REVIEW', 'REJECTED'] },
  { action: 'REQUEST_REVISION', label: 'Request Revision', cls: '', icon: 'sync', needsComment: true, from: ['REJECTED', 'UNDER_REVIEW'] },
  { action: 'ESCALATE', label: 'Escalate', cls: '', icon: 'alertTriangle', needsComment: true, from: ['REJECTED'] },
  { action: 'CLOSE', label: 'Close', cls: '', icon: 'shield', needsComment: true, from: ['APPROVED', 'REJECTED', 'UNDER_REVIEW'] },
  { action: 'COMMENT', label: 'Add Comment', cls: 'btn-ghost', icon: 'file', needsComment: true, from: ['DRAFT', 'PENDING', 'SUBMITTED', 'APPROVED', 'REJECTED', 'UNDER_REVIEW', 'CLOSED'] },
];

/**
 * Actions valid for this inspection status. Four-eyes: the inspector who
 * submitted may only comment — every decision action is withheld.
 */
export function allowedReviewActions(status: string, isOwnInspection: boolean): ReviewActionDef[] {
  return REVIEW_ACTIONS.filter(
    (a) => a.from.includes(status) && (!isOwnInspection || a.action === 'COMMENT'),
  );
}

export function reviewCommentError(action: string, comment: string): string | null {
  const def = REVIEW_ACTIONS.find((a) => a.action === action);
  if (def?.needsComment && !comment.trim()) return 'A comment is mandatory for this decision.';
  return null;
}

/** NG verdicts must carry a remark (backend enforces at submit; flag legacy rows). */
export function ngRemarkMissing(verdict: string | null, remark: string | null): boolean {
  return (verdict === 'NG' || verdict === 'FAIL') && !remark?.trim();
}

/** Trim report params, drop blanks, and reject an inverted date range. */
export function cleanReportParams(params: Record<string, string>): { values: Record<string, string>; error: string | null } {
  const values = Object.fromEntries(
    Object.entries(params).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v !== ''),
  );
  if (values.date_from && values.date_to && values.date_from > values.date_to) {
    return { values, error: 'Date from must not be after date to.' };
  }
  return { values, error: null };
}

/** Parse a settings field by declared type. Empty numeric input is an error, never 0. */
export function parseSettingValue(
  valueType: string,
  text: string,
): { value: unknown; error: string | null } {
  if (valueType === 'INT' || valueType === 'FLOAT') {
    if (!text.trim()) return { value: null, error: 'must not be empty' };
    const n = Number(text);
    if (Number.isNaN(n)) return { value: null, error: 'must be a number' };
    if (valueType === 'INT' && !Number.isInteger(n)) return { value: null, error: 'must be a whole number' };
    return { value: n, error: null };
  }
  if (valueType === 'BOOL') return { value: text === 'true', error: null };
  if (valueType === 'JSON') {
    try { return { value: JSON.parse(text), error: null }; }
    catch { return { value: null, error: 'is not valid JSON' }; }
  }
  return { value: text, error: null };
}

export const REFERENCE_PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export function referencePhotoError(file: { type: string; size: number }): string | null {
  if (!REFERENCE_PHOTO_TYPES.includes(file.type)) return 'Only JPEG, PNG or WebP reference photos are allowed.';
  if (file.size === 0) return 'That file is empty.';
  return null;
}
