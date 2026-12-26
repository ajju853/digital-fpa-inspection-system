/** Golden Sample overlay: control bounds + capture flow with mocked camera.
 * Visual aid only — no defect/dimensional judgement is tested or made. */
import {
  DEFAULT_OVERLAY, acceptGoldenCapture, captureGoldenEvidence, clampOverlay,
  normalizeRotation, overlayReducer, overlaySettingsPayload, overlayStyle,
} from '../src/lib/golden';

describe('overlay opacity bounds 10–90', () => {
  it('clamps below and above', () => {
    expect(clampOverlay({ ...DEFAULT_OVERLAY, opacityPercent: 0 }).opacityPercent).toBe(10);
    expect(clampOverlay({ ...DEFAULT_OVERLAY, opacityPercent: 100 }).opacityPercent).toBe(90);
    expect(clampOverlay({ ...DEFAULT_OVERLAY, opacityPercent: 55 }).opacityPercent).toBe(55);
  });
  it('stepper adjustments never leave 10–90', () => {
    let s = DEFAULT_OVERLAY;
    for (let i = 0; i < 20; i++) s = overlayReducer(s, { type: 'adjustOpacity', delta: 10 });
    expect(s.opacityPercent).toBe(90);
    for (let i = 0; i < 20; i++) s = overlayReducer(s, { type: 'adjustOpacity', delta: -10 });
    expect(s.opacityPercent).toBe(10);
  });
  it('style opacity is the percent as a fraction', () => {
    expect(overlayStyle({ ...DEFAULT_OVERLAY, opacityPercent: 30 }).opacity).toBe(0.3);
  });
});

describe('overlay zoom / rotation / position', () => {
  it('zoom clamps to 0.5–3', () => {
    expect(overlayReducer(DEFAULT_OVERLAY, { type: 'setZoom', value: 10 }).zoom).toBe(3);
    expect(overlayReducer(DEFAULT_OVERLAY, { type: 'setZoom', value: 0.1 }).zoom).toBe(0.5);
    let s = DEFAULT_OVERLAY;
    for (let i = 0; i < 30; i++) s = overlayReducer(s, { type: 'adjustZoom', delta: 0.1 });
    expect(s.zoom).toBe(3);
  });
  it('rotation normalises to -180..180', () => {
    expect(normalizeRotation(370)).toBe(10);
    expect(normalizeRotation(-190)).toBe(170);
    expect(overlayReducer(DEFAULT_OVERLAY, { type: 'rotate', deltaDeg: 200 }).rotationDeg).toBe(-160);
    expect(overlayStyle({ ...DEFAULT_OVERLAY, rotationDeg: 45 }).transform)
      .toContainEqual({ rotate: '45deg' });
  });
  it('position offsets clamp and reset restores defaults', () => {
    const moved = overlayReducer(DEFAULT_OVERLAY, { type: 'move', dx: 999, dy: -999 });
    expect(moved.offsetX).toBe(200);
    expect(moved.offsetY).toBe(-200);
    expect(overlayReducer(moved, { type: 'reset' })).toEqual(DEFAULT_OVERLAY);
  });
  it('payload records clamped settings for evidence traceability', () => {
    expect(overlaySettingsPayload({ opacityPercent: 95, zoom: 9, rotationDeg: 370, offsetX: 0, offsetY: 0 }))
      .toEqual({ opacity_percent: 90, zoom: 3, rotation_deg: 10, offset_x: 0, offset_y: 0 });
  });
});

describe('capture flow (mocked camera)', () => {
  it('uploads the original captured uri with the golden sample id', async () => {
    const takePicture = jest.fn(async () => ({ uri: 'file:///capture-original.jpg' }));
    const uploadEvidence = jest.fn(async (_args: any) => ({ id: 'ev1', golden_revision_number: 3 }));
    const result = await captureGoldenEvidence(
      { id: 'gs1' }, { ...DEFAULT_OVERLAY, opacityPercent: 40 },
      { takePicture, uploadEvidence });
    expect(takePicture).toHaveBeenCalledTimes(1);
    expect(uploadEvidence).toHaveBeenCalledWith({
      uri: 'file:///capture-original.jpg',
      goldenSampleId: 'gs1',
      overlay: { opacity_percent: 40, zoom: 1, rotation_deg: 0, offset_x: 0, offset_y: 0 },
    });
    expect(result).toEqual({
      status: 'captured', uri: 'file:///capture-original.jpg',
      evidenceId: 'ev1', goldenRevisionNumber: 3,
    });
  });
  it('cancelled capture uploads nothing', async () => {
    const uploadEvidence = jest.fn(async (_args: any) => ({ id: 'ev1', golden_revision_number: 1 }));
    const result = await captureGoldenEvidence(
      { id: 'gs1' }, DEFAULT_OVERLAY,
      { takePicture: async () => null, uploadEvidence });
    expect(result).toEqual({ status: 'cancelled' });
    expect(uploadEvidence).not.toHaveBeenCalled();
  });
  it('retake path: only the accepted uri is uploaded', async () => {
    const uploadEvidence = jest.fn(async (_args: any) => ({ id: 'ev2', golden_revision_number: 2 }));
    // First shot discarded by the screen (retake); accept uploads the second.
    const result = await acceptGoldenCapture(
      'file:///second-shot.jpg', { id: 'gs9' }, DEFAULT_OVERLAY, uploadEvidence);
    expect(uploadEvidence).toHaveBeenCalledTimes(1);
    expect(uploadEvidence.mock.calls[0][0].uri).toBe('file:///second-shot.jpg');
    expect(result.status).toBe('captured');
  });
});
