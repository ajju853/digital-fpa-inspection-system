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
    // v2: trash glyph, never the misleading sync icon (Ajju 17:00 spec)
    expect(sheet).toContain('<Icon name="trash" size={18}');
    expect(sheet).not.toContain('<Icon name="sync"');
  });
  it('answer card shows source count, calm caption + compact feedback', () => {
    expect(sheet).toContain("'ai.sourceCount'");
    expect(sheet).toContain("'ai.sourceCountPlural'");
    // v2: no solid yellow safety banner; calm shield caption instead
    expect(sheet).toContain("t('ai.safetyCaption')");
    expect(sheet).toContain('<Icon name="firewall" size={14}'); // ShieldCheck geometry, semantic owner
    expect(sheet).not.toContain("t('ai.humanDecision')");
    // compact Yes/No outline pills, 48dp touch height (ui-audit guard)
    expect(sheet.match(/minHeight: 48, paddingHorizontal: 14/g)).toHaveLength(4);
    expect(sheet).toContain("t('ai.helpfulQ')");
    expect(sheet).toContain("t('ai.yes')");
    expect(sheet).toContain("t('ai.no')");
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
      'ai.sourceCount', 'ai.sourceCountPlural',
      'ai.scopeAll', 'ai.refusedBody', 'ai.editQuestion', 'ai.askShorter',
      'ai.askShorterHint', 'ai.safetyCaption', 'ai.helpfulQ', 'ai.yes',
      'ai.no', 'ai.composerNote'] as const) {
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

describe('sheet v2 polish (Ajju 2026-12-31 17:00 mockup, items 1-6)', () => {
  const icons = read('src/components/icons.tsx');
  const api = read('src/ai/aiApi.ts');
  it('1. trash glyph registered, clear keeps 48dp + label, live dot', () => {
    expect(icons).toContain('trash: [ // Trash2');
    expect(icons).toContain("d: 'M3 6h18'");
    expect(sheet).toContain("accessibilityLabel={t('ai.clearChat')}");
    expect(sheet).toContain("health.kind === 'enabled' ? (");
    expect(sheet).toContain('width: 6, height: 6');
    expect(sheet).toContain('backgroundColor: C.ok');
  });
  it('2. neutral chips with inline icons, no permanent lime fill', () => {
    expect(sheet).not.toContain('i === 0 ? C.primary');
    expect(sheet).not.toContain('i === 0 ? C.onPrimary');
    for (const icon of ['clipboard', 'history', 'gauge']) {
      expect(sheet).toContain(`icon: '${icon}' as const`);
      expect(icons).toContain(`${icon}: [`);
    }
    expect(sheet).toContain('backgroundColor: pressed ? C.surfaceMuted : C.card');
    expect(sheet).toContain('paddingRight: S.md'); // 360dp scroll breathing room
  });
  it('3. hairline divider + scope micro-pill when no locked context', () => {
    expect(sheet).toContain('height: 1, backgroundColor: C.border');
    expect(sheet).toContain('marginHorizontal: -S.md');
    expect(sheet).toContain('{!contextLine ? (');
    expect(sheet).toContain("t('ai.scopeAll')");
    expect(aiEn['ai.scopeAll']).toBe('Scope: All approved docs (role-based)');
  });
  it('4. high-contrast user bubble, tail radius, ephemeral timestamp', () => {
    expect(sheet).toContain("getActiveThemeMode() === 'daylight' ? '#121412' : C.card2");
    expect(sheet).toContain("color: '#FFFFFF'");
    expect(sheet).toContain('borderBottomRightRadius: 5');
    expect(sheet).toContain('borderTopLeftRadius: 18');
    expect(sheet).toContain('m.createdAt');
    expect(api).toContain('createdAt?: number');
    expect(api).toContain('createdAt: m.createdAt ?? Date.now()');
    // in-memory only: wiped with the session, never persisted
    expect(api).toContain('sessionMessages = []');
    expect(api).not.toMatch(/AsyncStorage|SecureStore|setJSON/);
  });
  it('5. calm refusal card: badge, model pill, recovery pills', () => {
    expect(sheet).toContain("? '#FFFBF2' : C.amberBg");
    expect(sheet).toContain("borderStyle: m.refused ? 'dashed' : 'solid'");
    expect(sheet).toContain('<Icon name="alertTriangle" size={15}');
    expect(sheet).not.toContain("?? 'gemma4:e2b'");
    expect(sheet).toContain("t('ai.refusedBody')");
    expect(sheet).toContain("t('ai.editQuestion')");
    expect(sheet).toContain('<Icon name="pencil" size={14}');
    expect(sheet).toContain('onPress={() => editQuestion(mi)}');
    expect(sheet).toContain('setInput(prev.text)');
    expect(sheet).toContain('inputRef.current?.focus()');
    expect(sheet).toContain("t('ai.askShorter')");
    expect(sheet).toContain("setInput(t('ai.askShorterHint'))");
    expect(aiEn['ai.safetyCaption'])
      .toBe("Final OK/NG decision is always the inspector's.");
  });
  it('6. docked composer footer, olive mic, micro-note', () => {
    expect(sheet).toContain("getActiveThemeMode() === 'daylight' ? '#FFFFFF' : C.card");
    expect(sheet).toContain('borderTopWidth: 1, borderTopColor: C.border');
    expect(sheet).toContain('backgroundColor: C.primaryTint'); // soft-olive mic
    expect(sheet).toContain("t('ai.composerNote')");
    expect(aiEn['ai.composerNote']).toBe(
      'Draft only · Verify against approved SOP · Session wiped on logout');
    expect(sheet).toContain('ref={inputRef}');
  });
  it('7. duplicate guard covers submit, send button and chip tap', () => {
    expect(sheet).toContain('if (!question || busyRef.current) return;');
    expect(sheet).toContain('busyRef.current = true; setBusy(true);');
    expect(sheet).toContain('onSubmitEditing={() => ask(input)}');
    expect(sheet).toContain('onPress={() => ask(input)}');
    expect(sheet).toContain('onPress={() => ask(chip.prompt)}');
    expect(sheet).toContain('const chipsDisabled = busy || calm');
  });
});
