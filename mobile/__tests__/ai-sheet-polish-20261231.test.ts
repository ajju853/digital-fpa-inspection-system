/** Mobile AI Copilot polish (8 fixes): source + i18n checks. */
import * as fs from 'fs';
import * as path from 'path';
import { aiEn, aiHi, aiMr } from '../src/i18n/fragments/ai';

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8').replace(/\r\n?/g, '\n');
const sheet = read('src/ai/CopilotSheet.tsx');
const home = read('app/(tabs)/index.tsx');

describe('mobile AI sheet polish', () => {
  it('no stray tinted spaces around citation tags', () => {
    expect(sheet).not.toContain('{` ${seg.text} `}');
    expect(sheet).toContain("{' '}<Text style={{");
  });
  it('calm 1px top border + themed grab handle', () => {
    expect(sheet).toContain('borderTopWidth: 1');
    expect(sheet).toContain('borderTopColor: C.border');
    expect(sheet).not.toContain('borderTopColor: C.primary');
    expect(sheet).toContain("'#C5CBC3' : '#4A4F4A'");
  });
  it('DRAFT inline beside title, concise subtitle copy', () => {
    expect(aiEn['ai.localAssistant']).toBe('On-prem');
    expect(aiEn['ai.currentDocs']).toBe('{count} current docs');
    // header DraftPill + banner + pill entry = 3, none inside answer card
    expect(sheet.match(/<DraftPill \/>/g)).toHaveLength(3);
  });
  it('chips in one horizontal row, clear is header icon only', () => {
    expect(sheet).toContain('horizontal showsHorizontalScrollIndicator={false}');
    expect(sheet.match(/ai\.clearChat/g)).toHaveLength(1);
    expect(sheet).toContain('<Icon name="sync" size={18}');
  });
  it('answer card shows source count, disclaimer strip + 50/50 feedback', () => {
    expect(sheet).toContain("'ai.sourceCount'");
    expect(sheet).toContain("'ai.sourceCountPlural'");
    expect(sheet).toContain('backgroundColor: C.amberBg');
    expect(sheet.match(/flex: 1, minHeight: 48/g)).toHaveLength(2);
  });
  it('composer placeholder 1-line, disabled send neutral', () => {
    expect(aiEn['ai.askPlaceholder']).toBe('Ask SOP or defects...');
    expect(sheet).toContain('? C.surfaceMuted : C.primary');
    expect(sheet).toContain('? C.faint : C.onPrimary');
  });
  it('home banner variant, pill stays default for checklist', () => {
    expect(home).toContain('<CopilotEntry variant="banner" />');
    expect(sheet).toContain("variant = 'pill'");
    expect(sheet).toContain("t('ai.entryBanner')");
    expect(sheet).toContain("t('ai.entryBannerSub')");
    expect(read('app/checklist.tsx')).not.toContain('variant="banner"');
  });
  it('feedback failure never shows false thank-you (stale reply 404)', () => {
    // Awaited, not fire-and-forget optimistic success.
    expect(sheet).toContain('await sendAiFeedback(m.interactionId, rating)');
    expect(sheet).not.toContain('sendAiFeedback(m.interactionId, rating).catch');
    expect(sheet).toContain("[m.id]: 'pending'");
    expect(sheet).toContain("[m.id]: 'sent'");
    expect(sheet).toContain("[m.id]: 'error'");
    // Thanks renders only on confirmed success; error warns + buttons return.
    expect(sheet).toContain("feedback[m.id] === 'sent'");
    expect(sheet).toContain("feedback[m.id] === 'error'");
    expect(sheet).toContain("t('ai.feedbackFailed')");
    expect(sheet.match(/disabled=\{feedback\[m\.id\] === 'pending'\}/g)).toHaveLength(2);
    for (const dict of [aiEn, aiHi, aiMr]) {
      expect(dict['ai.feedbackFailed']).toBeTruthy();
    }
  });
  it('new labels present EN/HI/MR', () => {
    for (const k of ['ai.entryBanner', 'ai.entryBannerSub',
      'ai.sourceCount', 'ai.sourceCountPlural'] as const) {
      expect(aiEn[k]).toBeTruthy();
      expect(aiHi[k]).toBeTruthy();
      expect(aiMr[k]).toBeTruthy();
    }
  });
});

describe('sheet v2 duplicate guard', () => {
  const api = read('src/ai/aiApi.ts');
  it('only one sheet owns the screen', () => {
    expect(sheet).toContain('activeSheetId');
    expect(sheet).toContain('visible && isActiveSheet');
  });
  it('identical in-flight question shares one generation', () => {
    expect(api).toContain('askInFlight');
    expect(api).toContain('if (existing) return existing');
  });
  it('duplicate interaction / consecutive bubble appends once', () => {
    expect(api).toContain('x.interactionId === m.interactionId');
    expect(api).toContain('last.role === m.role');
  });
});
