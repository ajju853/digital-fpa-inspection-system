/**
 * E2E area 8/10 (mobile): advanced-feature edges not covered elsewhere —
 * en/hi/mr placeholder-parameter parity, golden overlay non-finite
 * clamping, voice queue exhaustion + manual retry.
 */
import { en } from '../src/i18n/locales/en';
import { hi } from '../src/i18n/locales/hi';
import { mr } from '../src/i18n/locales/mr';
import { translate } from '../src/i18n';
import { clampOverlay, overlaySettingsPayload } from '../src/lib/golden';
import {
  MAX_VOICE_ATTEMPTS, QueuedVoiceRemark, drainVoiceQueue,
  retryVoiceQueue,
} from '../src/voice/queue';

const paramsOf = (s: string) =>
  [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe('i18n en/hi/mr parity', () => {
  it('hi/mr have exactly the en keys, non-blank, same {params}', () => {
    expect(Object.keys(hi).sort()).toEqual(Object.keys(en).sort());
    expect(Object.keys(mr).sort()).toEqual(Object.keys(en).sort());
    for (const key of Object.keys(en) as (keyof typeof en)[]) {
      for (const locale of [hi, mr]) {
        const value = locale[key] ?? '';
        expect(value.trim().length).toBeGreaterThan(0);
        expect(paramsOf(value)).toEqual(paramsOf(en[key]));
      }
    }
  });

  it('OK/NG safety tokens survive in hi/mr; unknown params stay literal', () => {
    for (const locale of ['hi', 'mr'] as const) {
      expect(translate(locale, 'result.ok')).toBe('OK');
      expect(translate(locale, 'result.ng')).toBe('NG');
      expect(translate(locale, 'checklist.done', { done: 3 }))
        .toContain('{total}');
    }
  });
});

describe('golden overlay bounds', () => {
  it('NaN/Infinity controls clamp inside hard bounds', () => {
    const c = clampOverlay({
      opacityPercent: NaN, zoom: Infinity, rotationDeg: NaN,
      offsetX: -Infinity, offsetY: 9999,
    });
    expect(c.opacityPercent).toBeGreaterThanOrEqual(10);
    expect(c.opacityPercent).toBeLessThanOrEqual(90);
    expect(c.zoom).toBeLessThanOrEqual(3);
    expect(c.rotationDeg).toBe(0);
    expect(c.offsetX).toBeGreaterThanOrEqual(-200);
    expect(c.offsetY).toBe(200);
    const payload = overlaySettingsPayload(c);
    for (const v of Object.values(payload)) {
      expect(Number.isFinite(v)).toBe(true);
    }
  });

  it('rotation wraps across the ±180 seam', () => {
    expect(clampOverlay({
      opacityPercent: 50, zoom: 1, rotationDeg: 270,
      offsetX: 0, offsetY: 0,
    }).rotationDeg).toBe(-90);
    expect(clampOverlay({
      opacityPercent: 50, zoom: 1, rotationDeg: -270,
      offsetX: 0, offsetY: 0,
    }).rotationDeg).toBe(90);
  });
});

describe('voice queue exhaustion', () => {
  const item = (attempts: number): QueuedVoiceRemark => ({
    clientMutationId: 'adv-1', inspectionLocalId: 'local-1',
    inspectionServerId: 'server-1', checkpointId: 'cp-1',
    checkpointCode: 'CP-01', transcript: 'फ्लॅश आहे', language: 'mr',
    source: 'VOICE', attempts, createdAt: 1,
  });

  it('exhausted item is kept (never dropped) until manual retry', async () => {
    const send = jest.fn(async () => undefined);
    const drained = await drainVoiceQueue(
      [item(MAX_VOICE_ATTEMPTS)], send, () => 'server-1');
    expect(send).not.toHaveBeenCalled();
    expect(drained.sent).toBe(0);
    expect(drained.queue).toHaveLength(1);

    const retried = retryVoiceQueue(drained.queue);
    expect(retried[0].attempts).toBe(0);
    const second = await drainVoiceQueue(retried, send, () => 'server-1');
    expect(send).toHaveBeenCalledTimes(1);
    expect(second.sent).toBe(1);
    expect(second.queue).toHaveLength(0);
  });
});
