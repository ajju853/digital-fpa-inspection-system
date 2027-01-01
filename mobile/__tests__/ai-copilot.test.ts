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
  const listeners = new Set<() => void>();

  const api = jest.fn();
  const apiStreamText = (path: string, opts: any = {}) => {
    const request = api(path, { method: 'POST', body: opts.body,
      timeoutMs: opts.timeoutMs, rawText: true });
    const streamed = Promise.resolve(request).then((raw: string) => {
      opts.onChunk?.(raw, raw); return raw;
    });
    if (!opts.signal) return streamed;
    return new Promise((resolve, reject) => {
      const onAbort = () => {
        const e: any = new Error('stopped');
        e.name = 'AbortError'; e.code = 'AI_ABORTED'; reject(e);
      };
      if (opts.signal.aborted) { onAbort(); return; }
      opts.signal.addEventListener('abort', onAbort, { once: true });
      streamed.then(resolve, reject);
    });
  };
  return {
    ApiError, api, apiStreamText,
    onBaseUrlChange: (fn: () => void) => {
      listeners.add(fn); return () => listeners.delete(fn);
    },
    __fireBaseChange: () => listeners.forEach((fn) => fn()),
  };
});

import { LOCALES, translate } from '../src/i18n';
import { aiEn, aiHi, aiMr } from '../src/i18n/fragments/ai';
import {
  appendAiMessage, askCopilot, citationSegments, classifyAiError,
  draftShiftBrief,
  drainSseFrames, fetchAiHealth, getAiSessionMessages,
  lockedStatTiles, parseChatSse,
  sanitizeAnswerCitations, shouldShowCopilotEntry, wipeAiSession,
} from '../src/ai/aiApi';
import { api } from '../src/lib/api';
import * as apiModule from '../src/lib/api';
const mockApi = api as unknown as jest.Mock;

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
    .replace(/\r\n/g, '\n');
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
  it('placeholders match EN in hi/mr for every key', () => {
    const ph = (v: string) => (v.match(/\{\w+\}/g) ?? []).sort();
    for (const k of keys) {
      expect(ph((aiHi as Record<string, string>)[k]))
        .toEqual(ph((aiEn as Record<string, string>)[k]));
      expect(ph((aiMr as Record<string, string>)[k]))
        .toEqual(ph((aiEn as Record<string, string>)[k]));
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
    const paths = [...src.matchAll(/api(?:StreamText)?(?:<[^>]+>)?\('([^']+)'/g)]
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

describe('audit fixes: context ids, backend stats, races, overflow', () => {
  beforeEach(() => { wipeAiSession(); mockApi.mockReset(); });
  it('maps backend _shift_stats keys to locked tiles', () => {
    const tiles = lockedStatTiles({
      window_hours: 12, inspections_submitted: 20, ok_approved: 15,
      ng_rejected: 2, pending_review: 3, open_holds: 1, patrol_due: 4,
    });
    expect(tiles.map((t) => [t.labelKey, t.value])).toEqual([
      ['ai.shiftStatTotal', 20], ['ai.shiftStatApproved', 15],
      ['ai.shiftStatRejected', 2], ['ai.shiftStatPendingReviews', 3],
      ['ai.shiftStatOpenHolds', 1], ['ai.shiftStatPatrolDue', 4],
    ]);
  });
  it('chat forwards full locked context (ids + codes)', async () => {
    mockApi.mockResolvedValue(
      'event: done\ndata: {"answer":"ok [SRC-1]","citations":'
      + '[{"tag":"SRC-1","title":"SOP"}],"refused":false}\n\n');
    await askCopilot({
      message: 'q', language: 'en',
      context: {
        machine_id: '123e4567-e89b-12d3-a456-426614174000',
        part_id: '123e4567-e89b-12d3-a456-426614174001',
        machine_code: 'M1', part_number: 'P1', revision_code: 'Rev B',
        checkpoint_code: 'CP-04',
        inspection_id: '123e4567-e89b-12d3-a456-426614174002',
      },
    });
    const body = mockApi.mock.calls[0][1].body;
    expect(body).toMatchObject({
      machine_id: '123e4567-e89b-12d3-a456-426614174000',
      part_id: '123e4567-e89b-12d3-a456-426614174001',
      machine_code: 'M1',
      part_number: 'P1', revision_code: 'Rev B',
      checkpoint_code: 'CP-04',
      inspection_id: '123e4567-e89b-12d3-a456-426614174002',
    });
    const checklist = read('app/checklist.tsx');
    expect(checklist).toContain('machine_id: draft.machine?.id');
    expect(checklist).toContain('part_id: draft.part?.id');
  });
  it('wipe during an in-flight health probe does not resurrect cache', async () => {
    let resolve!: (v: any) => void;
    mockApi.mockImplementationOnce(
      () => new Promise((r) => { resolve = r; }));
    const probe = fetchAiHealth(true);
    wipeAiSession(); // logout while probing
    resolve({ enabled: true, ollama: 'healthy' });
    await probe;
    mockApi.mockResolvedValue({ enabled: false, ollama: 'disabled' });
    // Cache was not repopulated: next call re-probes and sees disabled.
    await expect(fetchAiHealth()).resolves.toEqual({ kind: 'disabled' });
    expect(mockApi).toHaveBeenCalledTimes(2);
  });
  it('slow stale probe cannot overwrite a fresher forced probe', async () => {
    const resolvers: ((v: any) => void)[] = [];
    mockApi.mockImplementation(
      () => new Promise((r) => { resolvers.push(r); }));
    const stale = fetchAiHealth(true);
    const fresh = fetchAiHealth(true);
    resolvers[1]({ enabled: false, ollama: 'disabled' });
    await expect(fresh).resolves.toEqual({ kind: 'disabled' });
    resolvers[0]({ enabled: true, ollama: 'healthy' });
    await stale;
    await expect(fetchAiHealth()).resolves.toEqual({ kind: 'disabled' });
    expect(mockApi).toHaveBeenCalledTimes(2); // served from fresh cache
  });
  it('sheet scroll shrinks inside the 92% sheet; entry re-probes on close', () => {
    const src = read('src/ai/CopilotSheet.tsx');
    expect(src).toContain("style={{ flexShrink: 1, maxHeight: '100%' }}");
    expect(src).toContain('style={{ flexShrink: 1 }}');
    expect(src).toContain('fetchAiHealth(true).then(setHealth)');
    expect(src).toContain('epoch !== aiSessionEpoch()');
    // Failed question stays as its bubble only — never restored
    // into the input as a duplicate (ai-mobile-bugs.test.ts).
    expect(src).not.toContain('cur || question');
  });
  it('shift card: QE/QM gate, stale reset, offline copy, spinner tone', () => {
    const src = read('src/ai/ShiftBriefCard.tsx');
    expect(src).toContain(
      "hasAnyRole(user, ['QUALITY_ENGINEER', 'QUALITY_MANAGER'])");
    expect(src).toContain('}, [handoverId, lang]);');
    expect(src).toContain("shownError.kind === 'offline' ? t('ai.offlineTitle')");
    expect(src).toContain('color={brief ? C.text : C.onPrimary}');
    expect(src).toContain('{onCopyToHandover ? (');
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
  it('parses SSE with CRLF frame separators (Windows/proxy)', () => {
    const raw = 'event: token\r\ndata: {"token":"Check "}\r\n\r\n'
      + 'event: done\r\ndata: {"answer":"Check torque [SRC-1]",'
      + '"citations":[{"tag":"SRC-1","title":"SOP"}],"refused":false,'
      + '"interaction_id":"i2"}\r\n\r\n';
    const d = parseChatSse(raw);
    expect(d.answer).toContain('[SRC-1]');
    expect(d.interaction_id).toBe('i2');
  });
  it('feedback/shift-brief/health use backend field names', () => {
    const src = read('src/ai/aiApi.ts');
    expect(src).toContain('feedback: rating.toUpperCase()');
    expect(src).toContain('d?.brief ??');
    expect(src).toContain("d?.ollama ?? d?.status");
    expect(src).toContain('apiStreamText'); // true SSE streaming, not buffered
  });
});

describe('mobile home entry + shift payload + server-url reset', () => {
  beforeEach(() => { wipeAiSession(); mockApi.mockReset(); });
  it('Home mounts CopilotEntry (all roles, self-hides disabled)', () => {
    const home = read('app/(tabs)/index.tsx');
    expect(home).toContain(
      "import { CopilotEntry } from '../../src/ai/CopilotSheet'");
    expect(home).toContain('<CopilotEntry variant="banner" />');
    // Entry itself hides when AI_ENABLED=0 (zero dead buttons).
    expect(shouldShowCopilotEntry({ kind: 'disabled' })).toBe(false);
    const sheet = read('src/ai/CopilotSheet.tsx');
    expect(sheet).toContain('useFocusEffect');
    expect(sheet).toContain('fetchAiHealth(stale)');
  });
  it('shift-brief sends {hours:12, shift_label}, never handover_id', async () => {
    mockApi.mockResolvedValue({
      stats: {
        inspections_submitted: 20, ok_approved: 15, ng_rejected: 2,
        pending_review: 3, open_holds: 1, patrol_due: 4,
      },
      brief: 'draft', citations: [],
    });
    const brief = await draftShiftBrief({
      handoverId: 'h1', shiftLabel: 'Shift B', language: 'hi',
    });
    expect(mockApi.mock.calls[0][0]).toBe('/ai/draft/shift-brief');
    expect(mockApi.mock.calls[0][1].body).toEqual({
      hours: 12, shift_label: 'Shift B', language: 'hi',
    });
    // All 6 real backend stat keys render as locked tiles.
    expect(lockedStatTiles(brief.stats)).toHaveLength(6);
  });
  it('403 classifies forbidden; shift card hides on it', () => {
    expect(classifyAiError({ status: 403, code: 'FORBIDDEN' }))
      .toEqual({ kind: 'forbidden', code: 'FORBIDDEN' });
    const card = read('src/ai/ShiftBriefCard.tsx');
    expect(card).toContain("kind === 'forbidden'");
    expect(card).toContain('if (forbidden) return null;');
  });
  it('server URL change wipes cached AI health + history', async () => {
    mockApi.mockResolvedValue({ enabled: false, ollama: 'disabled' });
    await expect(fetchAiHealth()).resolves.toEqual({ kind: 'disabled' });
    appendAiMessage({ role: 'user', text: 'old server question' });
    (apiModule as any).__fireBaseChange(); // setBase() listener
    expect(getAiSessionMessages()).toEqual([]);
    mockApi.mockResolvedValue({ enabled: true, ollama: 'healthy' });
    // Cache cleared: re-probes new server instead of stale disabled.
    await expect(fetchAiHealth()).resolves.toMatchObject({ kind: 'enabled' });
    const apiSrc = read('src/lib/api.ts');
    expect(apiSrc).toContain('export function onBaseUrlChange');
    expect(apiSrc).toContain('baseChangeListeners.forEach');
  });
});


describe('evidence-first streaming (perceived instant)', () => {
  it('drainSseFrames yields complete frames, keeps partial tail', () => {
    const chunk = 'event: sources\ndata: {"citations":[]}\n\n'
      + 'event: token\ndata: {"token":"hal';
    const { frames, rest } = drainSseFrames(chunk);
    expect(frames).toEqual([{ event: 'sources', data: { citations: [] } }]);
    expect(rest).toContain('event: token');
  });
  it('onSources fires from the sources frame before done resolves', async () => {
    wipeAiSession(); mockApi.mockReset();
    mockApi.mockResolvedValue(
      'event: sources\ndata: {"citations":[{"tag":"SRC-1",'
      + '"title":"Gauge UAT-G-002"}]}\n\n'
      + 'event: done\ndata: {"answer":"ok [SRC-1]","citations":'
      + '[{"tag":"SRC-1","title":"Gauge UAT-G-002"}],"refused":false}\n\n');
    const seen: string[][] = [];
    const reply = await askCopilot({
      message: 'gauge status?', language: 'en',
      onSources: (c) => seen.push(c.map((x) => x.title)),
    });
    expect(seen).toEqual([['Gauge UAT-G-002']]);
    expect(reply.answer).toContain('[SRC-1]');
  });
});
