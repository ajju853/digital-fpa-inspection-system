import { describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import DecisionRuleSetCard, {
  BARCODE_DUPLICATE_OPTIONS, BARCODE_INVALID_OPTIONS, GRADE_POLICY_OPTIONS,
  NG_POLICY_OPTIONS, REQUIRED_PHOTO_OPTIONS, parseRuleSet, patchRuleSetText,
} from './DecisionRuleSetCard';
import templatesSource from '../pages/Templates.tsx?raw';

const DEFAULT_TEXT = JSON.stringify({
  ng_policy: 'REVIEW',
  grade_policy: { A: 'REVIEW', B: 'REVIEW', C: 'REVIEW' },
  barcode_policy: { invalid_format: 'BLOCK', duplicate: 'WARN' },
  required_photo_policy: 'BLOCK',
  auto_close_approved: false,
  rules_configured: false,
}, null, 2);

function render(over: Partial<Parameters<typeof DecisionRuleSetCard>[0]> = {}): string {
  return renderToStaticMarkup(createElement(DecisionRuleSetCard, {
    ruleSetText: DEFAULT_TEXT,
    onChange: () => undefined,
    editable: true,
    saving: false,
    onSave: () => undefined,
    ...over,
  }));
}

describe('DecisionRuleSetCard enums + JSON sync', () => {
  it('uses the exact backend policy vocabularies', () => {
    expect(NG_POLICY_OPTIONS).toEqual(['REVIEW', 'REJECT']);
    expect(REQUIRED_PHOTO_OPTIONS).toEqual(['BLOCK', 'REVIEW']);
    expect(GRADE_POLICY_OPTIONS).toEqual(['PASS', 'REVIEW', 'REJECT']);
    expect(BARCODE_INVALID_OPTIONS).toEqual(['BLOCK', 'REVIEW']);
    expect(BARCODE_DUPLICATE_OPTIONS).toEqual(['WARN', 'REVIEW', 'REJECT']);
  });

  it('renders every visual control with the current values pressed/selected', () => {
    const html = render();
    for (const label of ['NG Checkpoint Policy', 'Missing Required Photo', 'Invalid Barcode Format',
      'Duplicate Barcode Scan', 'Grade A', 'Grade B', 'Grade C', 'Auto-close approved',
      'Rules configured', 'Visual', 'JSON', 'Save Rule Set']) {
      expect(html).toContain(label);
    }
    expect(html).toContain('aria-pressed="true"');
    // Grade selects carry all three exact options.
    expect(html.match(/<option value="PASS"/g)).toHaveLength(3);
    expect(html.match(/<option value="REJECT"/g)).toHaveLength(3);
  });

  it('visual edits serialize back into ruleSetText (rulesDirty source of truth)', () => {
    const next = patchRuleSetText(DEFAULT_TEXT, ['ng_policy'], 'REJECT');
    expect(JSON.parse(next).ng_policy).toBe('REJECT');
    expect(next).not.toBe(DEFAULT_TEXT); // != saved text => rulesDirty gates Publish
    const nested = patchRuleSetText(next, ['grade_policy', 'C'], 'PASS');
    expect(JSON.parse(nested).grade_policy).toEqual({ A: 'REVIEW', B: 'REVIEW', C: 'PASS' });
    const barcode = patchRuleSetText(nested, ['barcode_policy', 'duplicate'], 'REJECT');
    expect(JSON.parse(barcode).barcode_policy).toEqual({ invalid_format: 'BLOCK', duplicate: 'REJECT' });
  });

  it('preserves unknown/_meta keys and nested extras on visual edit', () => {
    const withMeta = JSON.stringify({
      ...JSON.parse(DEFAULT_TEXT),
      _meta: { note: 'qm annotation' },
      grade_policy: { A: 'PASS', B: 'REVIEW', C: 'REJECT', D: 'REVIEW' },
    }, null, 2);
    const next = JSON.parse(patchRuleSetText(withMeta, ['auto_close_approved'], true));
    expect(next._meta).toEqual({ note: 'qm annotation' });
    expect(next.grade_policy.D).toBe('REVIEW');
    expect(next.auto_close_approved).toBe(true);
  });
});

describe('DecisionRuleSetCard JSON validation gate', () => {
  it('rejects invalid JSON, unknown keys and bad enum values like the backend', () => {
    expect(parseRuleSet('{nope').ok).toBe(false);
    expect(parseRuleSet('[]').ok).toBe(false);
    const unknown = parseRuleSet(JSON.stringify({ ng_polciy: 'REVIEW' }));
    expect(unknown.ok).toBe(false);
    if (!unknown.ok) expect(unknown.error).toContain('ng_polciy');
    expect(parseRuleSet(JSON.stringify({ grade_policy: { A: 'APPROVE' } })).ok).toBe(false);
    expect(parseRuleSet(JSON.stringify({ barcode_policy: { bogus: 'WARN' } })).ok).toBe(false);
    expect(parseRuleSet(JSON.stringify({ rules_configured: 'yes' })).ok).toBe(false);
    expect(parseRuleSet(JSON.stringify({ _meta: 1, ng_policy: 'REJECT' })).ok).toBe(true);
  });

  it('invalid JSON starts in JSON mode with Visual switch + Save disabled', () => {
    const html = render({ ruleSetText: '{broken' });
    expect(html).toContain('Rule set JSON');
    expect(html).toContain('not valid JSON');
    expect(html).toMatch(/disabled=""[^>]*>Visual</);
    expect(html).toMatch(/disabled=""[^>]*>Save Rule Set</);
  });
  it('unknown keys block Visual + Save with inline error (underscore meta preserved)', () => {
    const html = render({ ruleSetText: JSON.stringify({ ng_policy: 'REVIEW', bogus_key: 1 }) });
    expect(html).toContain('Unknown rule_set keys: bogus_key');
    expect(html).toMatch(/disabled=""[^>]*>Visual</);
    expect(html).toMatch(/disabled=""[^>]*>Save Rule Set</);
    const meta = render({ ruleSetText: JSON.stringify({ ...JSON.parse(DEFAULT_TEXT), _meta: { note: 'x' } }) });
    expect(meta).not.toContain('Unknown rule_set keys');
  });
});

describe('DecisionRuleSetCard read-only + status badge', () => {
  it('read-only disables every control and shows the lock footer', () => {
    const html = render({ editable: false, readOnlyNote: 'Quality Manager edits & publishes draft' });
    expect(html).toContain('Read-only');
    expect(html).toContain('Quality Manager edits &amp; publishes draft');
    expect(html).not.toContain('Save Rule Set');
    // Segmented buttons, grade selects and toggles all disabled; only the
    // Visual/JSON view switch stays usable.
    const disabled = html.match(/disabled=""/g) ?? [];
    expect(disabled.length).toBeGreaterThanOrEqual(2 + 2 + 2 + 3 + 3 + 2);
  });

  it('badge is amber Placeholder defaults until rules_configured, then green Confirmed', () => {
    expect(render()).toContain('Placeholder defaults');
    const confirmed = patchRuleSetText(DEFAULT_TEXT, ['rules_configured'], true);
    const html = render({ ruleSetText: confirmed });
    expect(html).toContain('Confirmed');
    expect(html).not.toContain('Placeholder defaults');
  });

  it('Templates keeps rulesDirty gating Publish and wires the card to ruleSetText', () => {
    const src = templatesSource.replace(/\r\n/g, '\n');
    expect(src).toContain('<DecisionRuleSetCard');
    expect(src).toContain('ruleSetText={ruleSetText}');
    expect(src).toContain('onChange={setRuleSetText}');
    expect(src).toContain('disabled={publishVersion.isPending || dirty || rulesDirty}');
    expect(src).not.toContain('NG policy · grade policy · barcode policy (JSON)');
  });
});
