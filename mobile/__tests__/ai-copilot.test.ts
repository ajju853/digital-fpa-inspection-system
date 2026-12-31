/**
 * AI Copilot mobile slice (blueprint p.06): i18n parity EN/HI/MR,
 * calm offline/503 classification, hidden-when-disabled entry,
 * ephemeral history wiped on logout, citation sanitizing, locked
 * SQL shift-brief tiles, and screen wiring. Pure logic + source
 * checks (Jest runs without the RN runtime in this repo).
 */
import * as fs from 'fs';
import * as path from 'path';

jest.mock('../src/lib/api', () => {
  class ApiError extends Error {
    status: number; code: string;
    constructor(status: number, code: string, message: string) {
      super(message); this.status = status; this.code = code;
    }
  }
  return { ApiError, api: jest.fn() };
});

import { LOCALES, translate } from '../src/i18n';
import { aiEn, aiHi, aiMr } from '../src/i18n/fragments/ai';
import {
  appendAiMessage, citationSegments, classifyAiError,
  getAiSessionMessages, lockedStatTiles, parseChatSse, sanitizeAnswerCitations,
  shouldShowCopilotEntry, wipeAiSession,
} from '../src/ai/aiApi';

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const DEVANAGARI = /[ऀ-ॿ]/;

describe('AI i18n parity (zero hardcoded labels)', () => {
  const keys = Object.keys(aiEn);
  it('has a real string catalog', () => {
    expect(keys.length).toBeGreaterThan(40);
  });
  it.each([['hi', aiHi], ['mr', aiMr]] as const)(
    '%s translates every ai.* key in Devanagari', (loc, dict) => {
      for (const k of keys) {
        const v = (dict as Record<string, string>)[k];
        expect(v).toBeTruthy();
        expect(DEVANAGARI.test(v)).toBe(true);
        expect(translate(loc, k as never)).toBe(v);
        expect(LOCALES[loc][k as never]).toBe(v);
      }
    });
  it('offline/refusal copy differs per language', () => {
    expect(translate('hi', 'ai.offlineTitle'))
      .not.toBe(translate('en', 'ai.offlineTitle'));
    expect(translate('mr', 'ai.noEvidence'))
      .not.toBe(translate('en', 'ai.noEvidence'));
  });
  it('sheet/card render no hardcoded JSX text', () => {
    for (const f of ['src/ai/CopilotSheet.tsx', 'src/ai/ShiftBriefCard.tsx']) {
      const src = read(f);
      // JSX text nodes with letters between > and < (labels must be t()).
      const hardcoded = src.match(/>\s*[A-Za-z][A-Za-z ]{2,}</g) ?? [];
      expect({ file: f, hardcoded }).toEqual({ file: f, hardcoded: [] });
      expect(src).toContain("t('ai.");
    }
  });
});

describe('calm failure classification (offline / 503 / disabled)', () => {
  it('maps network failure to offline', () => {
    expect(classifyAiError({ status: 0, code: 'NETWORK' }))
      .toEqual({ kind: 'offline', code: 'OFFLINE' });
  });
  it('maps AI_DISABLED 503 to disabled (entry hides)', () => {
    expect(classifyAiError({ status: 503, code: 'AI_DISABLED' }).kind)
      .toBe('disabled');
  });
  it('maps other 503 to unavailable with stable code only', () => {
    expect(classifyAiError({ status: 503, code: 'OLLAMA_UNREACHABLE' }))
      .toEqual({ kind: 'unavailable', code: 'OLLAMA_UNREACHABLE' });
  });
  it('maps 429 to rate_limited (question preserved by UI)', () => {
    expect(classifyAiError({ status: 429, code: 'RATE_LIMITED' }).kind)
      .toBe('rate_limited');
  });
});

describe('entry visibility (shop-floor rule)', () => {
  it('hidden while loading and when AI_ENABLED=0', () => {
    expect(shouldShowCopilotEntry({ kind: 'loading' })).toBe(false);
    expect(shouldShowCopilotEntry({ kind: 'disabled' })).toBe(false);
  });
  it('shown when enabled, offline or unavailable (calm sheet + retry)', () => {
    expect(shouldShowCopilotEntry({ kind: 'enabled' })).toBe(true);
    expect(shouldShowCopilotEntry({ kind: 'offline', code: 'OFFLINE' })).toBe(true);
    expect(shouldShowCopilotEntry({ kind: 'unavailable', code: 'X' })).toBe(true);
  });
});

describe('ephemeral session, wiped on logout', () => {
  it('history lives in memory only and wipe clears it', () => {
    wipeAiSession();
    appendAiMessage({ role: 'user', text: 'sink mark?' });
    appendAiMessage({ role: 'assistant', text: 'check SOP [SRC-1]' });
    expect(getAiSessionMessages()).toHaveLength(2);
    wipeAiSession();
    expect(getAiSessionMessages()).toEqual([]);
  });
  it('aiApi never persists to device storage', () => {
    const src = read('src/ai/aiApi.ts');
    expect(src).not.toMatch(/from '[^']*(storage|async-storage|secure-store)'/i);
    expect(src).not.toMatch(/AsyncStorage\.|SecureStore\.|setJSON\(/);
  });
  it('store logout and login both wipe the AI session', () => {
    const store = read('src/lib/store.tsx');
    expect(store).toContain("import { wipeAiSession } from '../ai/aiApi'");
    expect(store.match(/wipeAiSession\(\)/g)?.length).toBeGreaterThanOrEqual(2);
  });
});

describe('citation safety (output handling)', () => {
  const cites = [{ tag: 'SRC-1', title: 'Template Rev A' }];
  it('keeps verified tags, strips unverified ones', () => {
    expect(sanitizeAnswerCitations('Do X [SRC-1] and Y [SRC-99].', cites))
      .toBe('Do X [SRC-1] and Y .');
  });
  it('strips external URLs from model output', () => {
    expect(sanitizeAnswerCitations(
      'See http://evil.example.com/x and [SRC-1]', cites))
      .not.toContain('evil.example.com');
  });
  it('segments inline citations for chips', () => {
    expect(citationSegments('A [SRC-1] B')).toEqual([
      { text: 'A ' }, { text: '[SRC-1]', tag: 'SRC-1' }, { text: ' B' },
    ]);
  });
});

describe('locked SQL shift-brief tiles', () => {
  it('maps known integer stats to i18n labels, dedupes aliases', () => {
    const tiles = lockedStatTiles({
      ok_fpa: 12, ng_hold: 2, patrol_due: 3, patrols_due: 3,
      mystery_metric: 99,
    });
    expect(tiles.map((t) => [t.labelKey, t.value])).toEqual([
      ['ai.shiftStatOkFpa', 12],
      ['ai.shiftStatNgHold', 2],
      ['ai.shiftStatPatrolDue', 3],
    ]);
  });
  it('card copies draft prose only, never auto-saves/acks', () => {
    const src = read('src/ai/ShiftBriefCard.tsx');
    expect(src).toContain('onCopyToHandover');
    expect(src).not.toMatch(/acknowledgeHandover|api\(/);
  });
});

describe('API contract + wiring + tokens', () => {
  it('aiApi hits exactly the four blueprint endpoints', () => {
    const src = read('src/ai/aiApi.ts');
    const paths = [...src.matchAll(/api(?:<[^>]+>)?\('([^']+)'/g)]
      .map((m) => m[1]).sort();
    expect(paths).toEqual([
      '/ai/chat', '/ai/draft/shift-brief', '/ai/feedback', '/ai/health',
    ]);
    // No approve/reject/save endpoint in the AI client (human decides).
    expect(paths.join(' ')).not.toMatch(/approve|reject|save|\/ack/i);
  });
  it('checklist mounts the entry with locked context', () => {
    const src = read('app/checklist.tsx');
    expect(src).toContain('<CopilotEntry');
    expect(src).toContain('machine_code: draft.machine?.code');
  });
  it('shift handover mounts the brief card into editable remarks', () => {
    const src = read('app/shift-handover.tsx');
    expect(src).toContain('<ShiftBriefCard');
    expect(src).toContain('onCopyToHandover={(draftText) => setRemarks(draftText)}');
  });
  it('sheet uses hero/card/ctrl radii, KAV, >=48dp targets, lime+black', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).toContain('R.hero');
    expect(src).toContain('R.card');
    expect(src).toContain('R.ctrl');
    expect(src).toContain('KeyboardAvoidingView');
    expect(src).toContain('scrollEnabled');
    expect(src).toContain('minHeight: 48');
    expect(src).toContain('backgroundColor: C.primary');
    expect(src).toContain('color: C.onPrimary');
    expect(src).not.toMatch(/color: C\.white[^}]*backgroundColor: C\.primary/);
  });
});

describe('backend contract alignment (router.py field names)', () => {
  it('parses SSE meta/token/done frames from /ai/chat', () => {
    const raw = 'event: meta\ndata: {"refused":false,"model":"gemma3:12b","draft_only":true}\n\n'
      + 'event: token\ndata: {"token":"Check "}\n\n'
      + 'event: done\ndata: {"answer":"Check torque [SRC-1]","citations":[{"tag":"SRC-1","title":"SOP"}],"refused":false,"interaction_id":"i1","model":"gemma3:12b","draft_only":true}\n\n';
    const d = parseChatSse(raw);
    expect(d.answer).toContain('[SRC-1]');
    expect(d.interaction_id).toBe('i1');
    expect(d.citations).toHaveLength(1);
  });
  it('feedback/shift-brief/health use backend field names', () => {
    const src = read('src/ai/aiApi.ts');
    expect(src).toContain('feedback: rating.toUpperCase()');
    expect(src).toContain('d?.brief ??');
    expect(src).toContain("d?.ollama ?? d?.status");
    expect(src).toContain('rawText: true');
  });
});
