import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(
  path.join(__dirname, '..', 'app/(tabs)/pending.tsx'), 'utf8');
const core = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/core.ts'), 'utf8');

describe('QE slice2 review queue', () => {
  it('mobile QE can escalate REJECTED and close queued records', () => {
    expect(s).toContain("item.status === 'REJECTED'");
    expect(s).toContain("onReview(item, 'ESCALATE', commentValue)");
    expect(s).toContain("onReview(item, 'CLOSE', commentValue)");
    // Labels exist in all three locales.
    expect(core.match(/"pending\.escalate":/g)).toHaveLength(3);
    expect(core.match(/"pending\.closeRecord":/g)).toHaveLength(3);
  });

  it('stay-queued decisions reload server truth, not hide the card', () => {
    expect(s).toContain("action === 'APPROVE' || action === 'CLOSE'");
    expect(s).toContain('void load({ force: true })');
    // Fresh load re-arms decided records (no silent no-op tap).
    expect(s).toContain('decidedRef.current.clear()');
  });

  it('idempotency key retired after a landed decision', () => {
    expect(s).toContain('delete idemRef.current[key]');
    expect(s).toContain('IDEMPOTENCY_KEY_REUSE');
  });
});
