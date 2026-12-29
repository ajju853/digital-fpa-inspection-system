/**
 * E2E flow 5 regression (seeded role journeys, 390px Expo-web):
 * QM/QE/admin history rows truncated BOTH the inspection reference
 * ("FPA-DEMO-000…") and the status pill ("APPROV…") because the ref
 * Text and StatusPill both had flexShrink:1 in the same row. The pill
 * is now wrapped flexShrink:0 so the reference keeps the remaining
 * width (pill moved onto the machine line), and the machine/lot/date
 * line may wrap to 2 lines instead of ellipsizing away lot and date.
 */
import * as fs from 'fs';
import * as path from 'path';

const history = fs.readFileSync(
  path.join(__dirname, '..', 'app', '(tabs)', 'history.tsx'), 'utf8');
const core = fs.readFileSync(
  path.join(__dirname, '..', 'src/i18n/fragments/core.ts'), 'utf8');

describe('history row: reference + status never both truncate', () => {
  it('status pill is wrapped flexShrink:0 in inspection rows', () => {
    expect(history).toContain(
      "<View style={{ flexShrink: 0 }}><StatusPill status={item.status} /></View>");
  });
  it('status pill is wrapped flexShrink:0 in local-draft rows', () => {
    expect(history).toContain(
      "<View style={{ flexShrink: 0 }}><StatusPill status={d.queuedSubmit ? 'QUEUED' : 'DRAFT'} /></View>");
  });
  it('reference text owns its row (not sharing width with the pill)', () => {
    const refLine = history.split('\n').find((l) => l.includes('>{title}</Text>'));
    expect(refLine).toContain('numberOfLines={1}');
    expect(history).not.toContain('Draft · ${draftLabel');
    expect(refLine).not.toContain('flexShrink');
  });
  it('clean 2-line card: zone icon, subtitle, hairline footer', () => {
    expect(history).toContain('areaIcon({ code: item.machine?.code');
    expect(history).toContain('zoneLabel(item, t)');
    expect(history).toContain("t('history.resume') : t('history.view')");
    expect(core).toContain('Resume ›');
    expect(core).toContain('View ›');
    expect(history).toContain('TO CONFIRM');
  });
});
