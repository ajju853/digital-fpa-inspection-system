import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(path.join(__dirname, '..', 'app/offline-drafts.tsx'), 'utf8');

describe('offline drafts polish (Screen 27)', () => {
  it('compact header: 38x38 back, subtitle, honest synced/pending pill', () => {
    expect(s).toContain('width: 38, height: 38, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain('Local vault & sync queue');
    expect(s).toContain("'Synced'");
    expect(s).toContain('`${pendingSync.total} pending`');
    expect(s).not.toContain('Offline drafts & sync');
  });
  it('obsidian vault hero with real 3-queue counters, no fake counts', () => {
    expect(s).toContain('Vault up to date');
    expect(s).toContain('Pending sync — not approved');
    expect(s).toContain("{ label: 'DRAFTS', value: pendingSync.drafts }");
    expect(s).toContain("{ label: 'OUTBOX', value: pendingSync.outbox }");
    expect(s).toContain("{ label: 'VOICE', value: pendingSync.voice }");
    expect(s).toContain("pending ? '#DCFF00' : '#232823'");
    expect(s).not.toContain('ALL SYNCED');
    expect(s).not.toContain('Sync All Now');
  });
  it('empty state is honest check, never wifi-off mixed signal', () => {
    expect(s).toContain('Device queue is clear');
    expect(s).toContain('name="checkCircle"');
    expect(s).not.toContain('wifiOff');
    expect(s).not.toContain('No local drafts');
    expect(s).toContain('READ-ONLY ROLE · VIEW MODE');
    expect(s).toContain('Scan machine QR');
  });
  it('policy note keeps unapproved rule in one line', () => {
    expect(s).toContain('unapproved');
    expect(s).toContain('until the server confirms');
  });
});
