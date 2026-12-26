/**
 * Golden Sample overlay — pure state logic (no RN runtime, Jest-testable).
 *
 * The approved master photo is shown as a transparent overlay over the live
 * camera preview so the inspector can align the part by eye. This is a
 * VISUAL AID ONLY: no automated defect detection, no dimensional
 * measurement and no pass/fail judgement is made from the overlay.
 *
 * The captured photo is always the original camera image — the reference
 * is never composited into it (see captureGoldenEvidence).
 */

export interface GoldenSample {
  id: string;
  part_id: string;
  part_number: string | null;
  part_revision_id: string;
  part_revision_code: string | null;
  view_label: string;
  revision_number: number;
  reference_description: string | null;
  status: string;
  is_effective: boolean;
  effective_date: string | null;
  content_url: string;
  approved_by_name: string | null;
  approved_at: string | null;
  visual_aid_only: boolean;
}

export interface OverlayState {
  /** Reference opacity, percent. Hard bounds 10–90. */
  opacityPercent: number;
  /** Reference scale relative to the preview. Bounds 0.5–3. */
  zoom: number;
  /** Reference rotation, degrees. Normalised to -180..180. */
  rotationDeg: number;
  /** Reference offset from centre, points. Bounds ±200. */
  offsetX: number;
  offsetY: number;
}

export const OPACITY_MIN = 10;
export const OPACITY_MAX = 90;
export const ZOOM_MIN = 0.5;
export const ZOOM_MAX = 3;
export const OFFSET_MAX = 200;

export const DEFAULT_OVERLAY: OverlayState = {
  opacityPercent: 50, zoom: 1, rotationDeg: 0, offsetX: 0, offsetY: 0,
};

const clamp = (v: number, lo: number, hi: number) =>
  Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : lo;

export function normalizeRotation(deg: number): number {
  if (!Number.isFinite(deg)) return 0;
  let r = ((deg % 360) + 360) % 360;
  if (r > 180) r -= 360;
  return r;
}

/** Every control goes through here so bounds can never be violated. */
export function clampOverlay(s: OverlayState): OverlayState {
  return {
    opacityPercent: Math.round(clamp(s.opacityPercent, OPACITY_MIN, OPACITY_MAX)),
    zoom: Math.round(clamp(s.zoom, ZOOM_MIN, ZOOM_MAX) * 100) / 100,
    rotationDeg: Math.round(normalizeRotation(s.rotationDeg) * 10) / 10,
    offsetX: Math.round(clamp(s.offsetX, -OFFSET_MAX, OFFSET_MAX)),
    offsetY: Math.round(clamp(s.offsetY, -OFFSET_MAX, OFFSET_MAX)),
  };
}

export type OverlayAction =
  | { type: 'setOpacity'; value: number }
  | { type: 'adjustOpacity'; delta: number }
  | { type: 'setZoom'; value: number }
  | { type: 'adjustZoom'; delta: number }
  | { type: 'rotate'; deltaDeg: number }
  | { type: 'setRotation'; value: number }
  | { type: 'move'; dx: number; dy: number }
  | { type: 'reset' };

export function overlayReducer(state: OverlayState, action: OverlayAction): OverlayState {
  switch (action.type) {
    case 'setOpacity': return clampOverlay({ ...state, opacityPercent: action.value });
    case 'adjustOpacity': return clampOverlay({ ...state, opacityPercent: state.opacityPercent + action.delta });
    case 'setZoom': return clampOverlay({ ...state, zoom: action.value });
    case 'adjustZoom': return clampOverlay({ ...state, zoom: state.zoom + action.delta });
    case 'rotate': return clampOverlay({ ...state, rotationDeg: state.rotationDeg + action.deltaDeg });
    case 'setRotation': return clampOverlay({ ...state, rotationDeg: action.value });
    case 'move': return clampOverlay({ ...state, offsetX: state.offsetX + action.dx, offsetY: state.offsetY + action.dy });
    case 'reset': return { ...DEFAULT_OVERLAY };
    default: return state;
  }
}

/** RN transform + opacity for the reference Image over the preview. */
export function overlayStyle(s: OverlayState) {
  const c = clampOverlay(s);
  return {
    opacity: c.opacityPercent / 100,
    transform: [
      { translateX: c.offsetX },
      { translateY: c.offsetY },
      { scale: c.zoom },
      { rotate: `${c.rotationDeg}deg` },
    ],
  };
}

/** Settings recorded with the evidence (traceability, not a measurement). */
export function overlaySettingsPayload(s: OverlayState) {
  const c = clampOverlay(s);
  return {
    opacity_percent: c.opacityPercent,
    zoom: c.zoom,
    rotation_deg: c.rotationDeg,
    offset_x: c.offsetX,
    offset_y: c.offsetY,
  };
}

export interface GoldenCaptureDeps {
  /** Take a picture with the (mocked in tests) camera; returns file uri. */
  takePicture: () => Promise<{ uri: string } | null>;
  /** Upload the ORIGINAL capture as comparison evidence. */
  uploadEvidence: (args: {
    uri: string; goldenSampleId: string;
    overlay: ReturnType<typeof overlaySettingsPayload>;
  }) => Promise<{ id: string; golden_revision_number: number }>;
}

export type GoldenCaptureResult =
  | { status: 'captured'; uri: string; evidenceId: string; goldenRevisionNumber: number }
  | { status: 'cancelled' };

/**
 * Capture flow: shoot once, upload that exact uri unmodified. Retake is
 * simply calling again before accepting — nothing is uploaded until the
 * inspector accepts (the screen holds the uri and only calls upload on
 * "Use photo"; this helper is the accept path).
 */
export async function captureGoldenEvidence(
  sample: Pick<GoldenSample, 'id'>,
  overlay: OverlayState,
  deps: GoldenCaptureDeps,
): Promise<GoldenCaptureResult> {
  const pic = await deps.takePicture();
  if (!pic?.uri) return { status: 'cancelled' };
  const evidence = await deps.uploadEvidence({
    uri: pic.uri,
    goldenSampleId: sample.id,
    overlay: overlaySettingsPayload(overlay),
  });
  return {
    status: 'captured', uri: pic.uri,
    evidenceId: evidence.id,
    goldenRevisionNumber: evidence.golden_revision_number,
  };
}

/** Accept a previously captured (previewed) uri — retake discards it. */
export async function acceptGoldenCapture(
  uri: string,
  sample: Pick<GoldenSample, 'id'>,
  overlay: OverlayState,
  uploadEvidence: GoldenCaptureDeps['uploadEvidence'],
): Promise<GoldenCaptureResult> {
  const evidence = await uploadEvidence({
    uri, goldenSampleId: sample.id, overlay: overlaySettingsPayload(overlay),
  });
  return {
    status: 'captured', uri,
    evidenceId: evidence.id,
    goldenRevisionNumber: evidence.golden_revision_number,
  };
}
