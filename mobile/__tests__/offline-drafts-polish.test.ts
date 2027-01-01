import * as fs from 'fs';
import * as path from 'path';

const s = fs.readFileSync(path.join(__dirname, '..', 'app/offline-drafts.tsx'), 'utf8');

describe('offline drafts polish (Screen 27)', () => {
  it('compact header: 38x38 back, subtitle, honest synced/pending pill', () => {
    expect(s).toContain('width: 38, height: 38, borderRadius: 12');
    expect(s).toContain('hitSlop={6}');
    expect(s).toContain("t('offline.subtitle')"); // 'Local vault & sync queue'
    expect(s).toContain("t('offline.synced')");
    expect(s).toContain("t('offline.pendingCount', { count: pendingSync.total })");
    expect(s).not.toContain("t('shared.offlineDraftsSync')");
  });
  it('obsidian vault hero with real 3-queue counters, no fake counts', () => {
    expect(s).toContain("t('offline.heroUpToDate')"); // 'Vault up to date'
    expect(s).toContain("t('offline.heroPending')"); // 'Pending sync — not approved'
    expect(s).toContain("{ label: t('offline.counterDrafts'), value: pendingSync.drafts }");
    expect(s).toContain("{ label: t('offline.counterOutbox'), value: pendingSync.outbox }");
    expect(s).toContain("{ label: t('offline.counterVoice'), value: pendingSync.voice }");
    expect(s).toContain("pending ? '#DCFF00' : '#232823'");
    expect(s).not.toContain('ALL SYNCED');
    expect(s).not.toContain('Sync All Now');
  });
  it('empty state is honest check, never wifi-off mixed signal', () => {
    expect(s).toContain("t('offline.emptyTitle')"); // 'Device queue is clear'
    // All-clear check only when nothing pending; pending shows clock.
    expect(s).toContain("pending ? 'clock' : 'checkCircle'");
    expect(s).toContain('offline.emptyPendingTitle');
    expect(s).not.toContain('wifiOff');
    expect(s).not.toContain('No local drafts');
    expect(s).toContain("t('offline.readOnly')"); // 'READ-ONLY ROLE · VIEW MODE'
    expect(s).toContain("t('offline.scanQr')"); // 'Scan machine QR'
  });
  it('policy note keeps unapproved rule in one line', () => {
    expect(s).toContain("t('offline.noteBold')"); // bold 'unapproved'
    expect(s).toContain("t('offline.noteAfter')"); // ' until the server confirms.'
  });
});
