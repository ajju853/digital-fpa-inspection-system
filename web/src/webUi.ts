// Pure helpers for the web UI improvement pass. Kept dependency-free so
// vitest covers them without a DOM.

/** Banner colour class for the inspection-detail "Why this status?" box. */
export function statusBannerClass(status: string): string {
  switch (status.toUpperCase()) {
    case 'APPROVED':
      return 'banner banner-ok';
    case 'REJECTED':
      return 'banner banner-ng';
    case 'UNDER_REVIEW':
    case 'PENDING':
      return 'banner banner-warn';
    case 'SUBMITTED':
    case 'CLOSED':
      return 'banner banner-info';
    default:
      return 'banner banner-muted';
  }
}

/** Human explanation when the backend recorded no status_reasons. */
export function statusExplanation(
  status: string,
  counts: { ok: number; ng: number; total: number },
): string {
  switch (status.toUpperCase()) {
    case 'APPROVED':
      // A reviewer can approve despite NG verdicts — never claim every
      // checkpoint passed when the counts say otherwise.
      if (counts.ng > 0) {
        return `Approved on review despite ${counts.ng} NG checkpoint${counts.ng === 1 ? '' : 's'} (${counts.ok} OK of ${counts.total}) — see History for the reviewer’s reason.`;
      }
      if (counts.total === 0) return 'Approved on review — see History for the reviewer’s reason.';
      if (counts.ok < counts.total)
        return `Approved on review (${counts.ok} OK of ${counts.total} checkpoints; the rest have no OK verdict) — see History for the reviewer's reason.`;
      return `All ${counts.total} checkpoints passed review (${counts.ok} OK, ${counts.ng} NG).`;
    case 'REJECTED':
      // Rejection can also be a reviewer decision with zero NG verdicts;
      // blaming a mandatory NG then would contradict the checkpoint list.
      if (counts.ng === 0) {
        return 'Rejected on review — no checkpoint is marked NG; see History for the reviewer’s reason.';
      }
      return `${counts.ng} checkpoint${counts.ng === 1 ? '' : 's'} marked NG — a mandatory NG rejects the inspection and sends it to the review queue.`;
    case 'UNDER_REVIEW':
      return counts.ng > 0
        ? `Awaiting a Quality Engineer decision in the review queue (${counts.ng} NG checkpoint${counts.ng === 1 ? '' : 's'} recorded).`
        : 'Awaiting a Quality Engineer decision in the review queue.';
    case 'PENDING':
      return 'Submitted and waiting to be picked up for review.';
    case 'SUBMITTED':
      return 'Submitted by the inspector; status is calculated by the backend.';
    case 'CLOSED':
      return 'Review finished and the record is closed.';
    case 'DRAFT':
      return 'Still being filled in by the inspector — not yet submitted.';
    default:
      return `Status ${status} calculated by the backend from checkpoint verdicts.`;
  }
}

/**
 * Next inspection to auto-open after a review decision: the first queued
 * row that is not the one just decided and not the reviewer's own
 * inspection (four-eyes rule). Returns null when the queue is clear.
 */
export function nextPendingReviewId(
  rows: { id: string; inspector_id?: string | null }[],
  currentId: string | undefined,
  reviewerId: string | undefined,
): string | null {
  const next = rows.find((r) => r.id !== currentId && r.inspector_id !== reviewerId);
  return next?.id ?? null;
}

/**
 * Decision actions after which the reviewer moves on to the next queued
 * record. Every action except COMMENT concludes this reviewer's work on
 * the record — including REQUEST_REVISION and ESCALATE, which (like
 * REJECT_CONFIRM) leave the record in the queue for its next step.
 */
export const AUTO_NEXT_REVIEW_ACTIONS = [
  'APPROVE', 'REJECT_CONFIRM', 'REQUEST_REVISION', 'ESCALATE', 'CLOSE',
] as const;

export function shouldAutoNextReview(action: string): boolean {
  return (AUTO_NEXT_REVIEW_ACTIONS as readonly string[]).includes(action);
}

/**
 * Outcome of scanning one queue page for the auto-next target.
 * `currentStillQueued` matters for honesty: REJECT_CONFIRM /
 * REQUEST_REVISION / ESCALATE keep the record in the queue, so "queue
 * clear" would be false when it is the only row left.
 */
export function nextReviewOutcome(
  rows: { id: string; inspector_id?: string | null }[],
  currentId: string | undefined,
  reviewerId: string | undefined,
): { nextId: string | null; currentStillQueued: boolean } {
  return {
    nextId: nextPendingReviewId(rows, currentId, reviewerId),
    currentStillQueued: rows.some((r) => r.id === currentId),
  };
}

/** Primary alert action stays visible; the rest go in the overflow menu. */
export function splitAlertActions<T extends string>(actions: T[]): { primary: T | null; overflow: T[] } {
  if (actions.length === 0) return { primary: null, overflow: [] };
  const preferred: T[] = ['resolve', 'acknowledge', 'close', 'escalate'] as T[];
  const primary = preferred.find((a) => actions.includes(a)) ?? actions[0];
  return { primary, overflow: actions.filter((a) => a !== primary) };
}

/** Readable area label: name first, code only as a fallback. */
export function areaLabel(areaName?: string | null, areaCode?: string | null): string {
  return areaName?.trim() || areaCode?.trim() || '—';
}

/**
 * Top (px, fixed positioning) for a ⋯ overflow menu anchored to a button:
 * below the button normally, flipped above it when the menu would run
 * past the viewport bottom (scrolling closes these menus, so a clipped
 * menu's last item — e.g. Deactivate — would be unreachable).
 */
export function menuTop(
  buttonTop: number, buttonBottom: number, menuHeight: number, viewportHeight: number,
): number {
  const below = buttonBottom + 6;
  if (below + menuHeight <= viewportHeight - 8) return below;
  return Math.max(8, buttonTop - menuHeight - 6);
}

/** Top 10 + Other, cumulative recomputed over the full total. */
export function paretoTop10<T extends {checkpoint_code:string;ng_count:number}>(
  rows:T[]): {code:string;NG:number;Cumulative:number}[] {
  const sorted=[...rows].sort((a,b)=>b.ng_count-a.ng_count);
  const total=sorted.reduce((a,r)=>a+r.ng_count,0);
  const top=sorted.slice(0,10).map((r)=>({code:r.checkpoint_code,NG:r.ng_count}));
  const rest=sorted.slice(10).reduce((a,r)=>a+r.ng_count,0);
  if(rest>0) top.push({code:'Other',NG:rest});
  let run=0;
  return top.map((r)=>{run+=r.NG;return {...r,Cumulative:total?Math.round(run/total*100):0};});
}
