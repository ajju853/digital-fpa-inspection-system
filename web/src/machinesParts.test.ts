import { describe, expect, it } from 'vitest';
import machinesSrc from './pages/Machines.tsx?raw';
import partsSrc from './pages/Parts.tsx?raw';

// Area 6/20 web Machines/Parts UI guards (source-level, same style as
// listFilters.test.ts — no DOM available, no new deps).
describe('machines QR payload hidden + permission-gated', () => {
  it('reveal/copy/label are machines:manage only (label PDF endpoint 403s otherwise)', () => {
    expect(machinesSrc).toContain('{manage && qrFor.qr_payload && (');
    expect(machinesSrc).toContain('qrRevealed && manage ? qrFor.qr_payload');
    expect(machinesSrc).toContain("{manage && <button type=\"button\" className=\"btn\" disabled={!qrFor.qr_payload} onClick={() => copyPayload(qrFor)}>");
    expect(machinesSrc).not.toContain('<th>QR Payload</th>');
  });
  it('copy/label disabled without a payload; label download is single-flight', () => {
    expect(machinesSrc).toContain('disabled={!m.qr_payload}');
    expect(machinesSrc).toContain('labelBusy === m.id');
    expect(machinesSrc).toContain('if (labelBusy) return;');
  });
});

describe('machines form', () => {
  it('required + backend max lengths (code 32, name 128), area placeholder', () => {
    expect(machinesSrc).toContain('required maxLength={32}');
    expect(machinesSrc).toContain('required maxLength={128}');
    expect(machinesSrc).toContain("areas.data?.length ? 'Select area…'");
    expect(machinesSrc).toContain('Code cannot be changed after creation.');
  });
  it('pending submit is guarded and description is trimmed to null', () => {
    expect(machinesSrc).toContain('if (save.isPending) return;');
    expect(machinesSrc).toContain('description: form.description.trim() || null');
    expect(machinesSrc).not.toContain('description: form.description || null');
  });
});

describe('parts overflow menu + table', () => {
  it('Edit/Activate/Deactivate live in the ⋯ menu, Revision stays visible', () => {
    expect(partsSrc).toContain('aria-label={`More actions for ${p.part_number}`}');
    expect(partsSrc).toContain('role="menu"');
    expect(partsSrc).toContain('Edit {menu.part.part_number}');
    expect(partsSrc).toContain("menu.part.is_active ? 'Deactivate' : 'Activate'");
    expect(partsSrc).toContain('{menu && manage && (');
    expect(partsSrc).toContain('menuTop(r.top, r.bottom, 96');
    expect(partsSrc).toContain('window.innerWidth - 206');
  });
  it('revision tags are current-first and capped with a +N more tag', () => {
    expect(partsSrc).toContain('sorted.slice(0, 4)');
    expect(partsSrc).toContain('+{sorted.length - 4} more');
    expect(partsSrc).toContain('Number(b.is_current) - Number(a.is_current)');
  });
  it('search covers description and revision codes', () => {
    expect(partsSrc).toContain('p.revisions.map((r) => r.revision_code)');
  });
});

describe('parts forms', () => {
  it('open helpers reset stale form/revision state', () => {
    expect(partsSrc).toContain('const openNew = () =>');
    expect(partsSrc).toContain('const openRev = (part: Part) => { setRev({ revision_code:');
    expect(partsSrc).not.toContain('onClick={() => setRevFor(p)}');
    expect(partsSrc).not.toContain("onClick={() => setEditing('new')}");
  });
  it('required + backend max lengths (part 64, name 255, revision 32)', () => {
    expect(partsSrc).toContain('required maxLength={64}');
    expect(partsSrc).toContain('required maxLength={255}');
    expect(partsSrc).toContain('required maxLength={32}');
    expect(partsSrc).toContain('Part number cannot be changed after creation.');
  });
  it('pending submits guarded, optional text trimmed, switch labelled', () => {
    expect(partsSrc).toContain('if (save.isPending) return;');
    expect(partsSrc).toContain('if (addRev.isPending) return;');
    expect(partsSrc).toContain('notes: rev.notes.trim() || null');
    expect(partsSrc).toContain('htmlFor="rev-current"');
  });
});
