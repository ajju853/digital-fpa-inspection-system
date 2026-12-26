/**
 * FPA-QA-007 regression tests: different-user login must not silently
 * wipe unsynced drafts. Per-user quarantine preserves the previous
 * user's work (hidden from the new session), surfaces a warning with
 * counts, and restores it when that user logs in again.
 */
import {
  QuarantinedWork, quarantinedWork, switchUserWork,
} from '../src/lib/session';
import { Draft } from '../src/lib/types';
import { OutboxOp } from '../src/lib/outbox';
import { QueuedVoiceRemark } from '../src/voice/queue';

const draft = (localId: string, ownerId: string): Draft => ({
  localId, ownerId, batchLot: '', barcodes: [], checkpoints: [], results: {},
  photoUris: [], idempotencyKey: `k-${localId}`, updatedAt: 1, queuedSubmit: true,
});
const op = (id: string, inspectionLocalId: string): OutboxOp => ({
  id, kind: 'submit_inspection', inspectionLocalId,
  idempotencyKey: `idem-${id}`, payload: {}, state: 'queued',
  attempts: 0, nextAttemptAt: 0, createdAt: 0,
});
const voice = (clientMutationId: string, inspectionLocalId: string): QueuedVoiceRemark => ({
  clientMutationId, inspectionLocalId, inspectionServerId: null,
  checkpointId: 'cp1', checkpointCode: 'CP01', transcript: 'note',
  language: 'en', source: 'MANUAL', attempts: 0, createdAt: 1,
});

describe('FPA-QA-007: user-switch quarantine', () => {
  it('User B login quarantines User A unsynced work with a warning', () => {
    const result = switchUserWork({
      previousUserId: 'user-a', nextUserId: 'user-b',
      current: {
        drafts: [draft('a1', 'user-a'), draft('a2', 'user-a')],
        outbox: [op('op1', 'a1')],
        voiceQueue: [voice('v1', 'a2')],
      },
      quarantine: [], now: 100,
    });
    // B sees nothing of A's; nothing was destroyed.
    expect(result.active).toEqual({ drafts: [], outbox: [], voiceQueue: [] });
    expect(result.quarantine).toHaveLength(1);
    expect(result.quarantine[0].ownerId).toBe('user-a');
    expect(result.quarantine[0].drafts.map((d) => d.localId)).toEqual(['a1', 'a2']);
    expect(result.quarantine[0].outbox).toHaveLength(1);
    expect(result.quarantine[0].voiceQueue).toHaveLength(1);
    expect(result.quarantined).toEqual({ drafts: 2, outbox: 1, voice: 1, total: 4 });
    expect(result.warning).toMatch(/2 draft\(s\).*1 queued sync item\(s\).*1 voice remark\(s\)/);
    expect(result.warning).toMatch(/preserved but hidden/);
  });

  it('User A logging back in restores quarantined work; B work quarantines', () => {
    const quarantine: QuarantinedWork<Draft, OutboxOp, QueuedVoiceRemark>[] = [{
      ownerId: 'user-a', quarantinedAt: 100,
      drafts: [draft('a1', 'user-a')], outbox: [op('op1', 'a1')],
      voiceQueue: [voice('v1', 'a1')],
    }];
    const result = switchUserWork({
      previousUserId: 'user-b', nextUserId: 'user-a',
      current: {
        drafts: [draft('b1', 'user-b')], outbox: [], voiceQueue: [],
      },
      quarantine, now: 200,
    });
    expect(result.active.drafts.map((d) => d.localId)).toEqual(['a1']);
    expect(result.active.outbox.map((o) => o.id)).toEqual(['op1']);
    expect(result.active.voiceQueue.map((v) => v.clientMutationId)).toEqual(['v1']);
    expect(result.restored.total).toBe(3);
    expect(result.quarantine.map((q) => q.ownerId)).toEqual(['user-b']);
    expect(result.quarantine[0].drafts.map((d) => d.localId)).toEqual(['b1']);
  });

  it('same-user login keeps active work and restores own quarantine, no warning', () => {
    const result = switchUserWork({
      previousUserId: 'user-a', nextUserId: 'user-a',
      current: {
        drafts: [draft('a1', 'user-a')], outbox: [op('op1', 'a1')], voiceQueue: [],
      },
      quarantine: [{
        ownerId: 'user-a', quarantinedAt: 1,
        drafts: [draft('a0', 'user-a')], outbox: [], voiceQueue: [],
      }],
    });
    expect(result.active.drafts.map((d) => d.localId)).toEqual(['a1', 'a0']);
    expect(result.quarantine).toEqual([]);
    expect(result.warning).toBeNull();
  });

  it('orphan ops and unowned drafts are quarantined, never synced by B', () => {
    const unowned = { ...draft('x1', 'user-a'), ownerId: undefined };
    const result = switchUserWork({
      previousUserId: 'user-a', nextUserId: 'user-b',
      current: {
        drafts: [unowned, draft('b1', 'user-b')],
        outbox: [op('op-orphan', 'gone'), op('op-b', 'b1')],
        voiceQueue: [voice('v-orphan', 'gone')],
      },
      quarantine: [],
    });
    expect(result.active.drafts.map((d) => d.localId)).toEqual(['b1']);
    expect(result.active.outbox.map((o) => o.id)).toEqual(['op-b']);
    const flat = quarantinedWork(result.quarantine);
    expect(flat.drafts.map((d) => d.localId)).toEqual(['x1']);
    expect(flat.outbox.map((o) => o.id)).toEqual(['op-orphan']);
    expect(flat.voiceQueue.map((v) => v.clientMutationId)).toEqual(['v-orphan']);
    expect(result.quarantine[0].ownerId).toBe('user-a');
  });

  it('nothing pending: no warning, empty quarantine', () => {
    const result = switchUserWork({
      previousUserId: 'user-a', nextUserId: 'user-b',
      current: { drafts: [], outbox: [], voiceQueue: [] }, quarantine: [],
    });
    expect(result.warning).toBeNull();
    expect(result.quarantine).toEqual([]);
    expect(result.active.drafts).toEqual([]);
  });
});
