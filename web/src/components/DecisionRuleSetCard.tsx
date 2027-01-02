import { useState } from 'react';
import { Icon } from '../ui';

/**
 * Visual Rule Builder for the template Decision Rule Set.
 *
 * `ruleSetText` stays the single source of truth (it is what Templates
 * PATCHes as `{ rule_set }` and what `rulesDirty` compares against the
 * saved version, so Publish stays blocked until saved). Visual controls
 * parse -> patch -> re-serialize that text, preserving unknown keys
 * (e.g. `_meta` annotations the backend allows) instead of dropping them.
 *
 * Enum vocabularies mirror backend/app/routers_master.py exactly
 * (_RULE_SET_POLICIES / _RULE_SET_GRADE_POLICIES /
 * _RULE_SET_BARCODE_POLICIES) so the QM can never type a policy value
 * the submit engine would silently ignore.
 */

export const NG_POLICY_OPTIONS = ['REVIEW', 'REJECT'] as const;
export const REQUIRED_PHOTO_OPTIONS = ['BLOCK', 'REVIEW'] as const;
export const GRADE_POLICY_OPTIONS = ['PASS', 'REVIEW', 'REJECT'] as const;
export const BARCODE_INVALID_OPTIONS = ['BLOCK', 'REVIEW'] as const;
export const BARCODE_DUPLICATE_OPTIONS = ['WARN', 'REVIEW', 'REJECT'] as const;

const KNOWN_KEYS = new Set([
  'ng_policy', 'grade_policy', 'barcode_policy',
  'required_photo_policy', 'auto_close_approved', 'rules_configured',
]);

/** Display defaults = backend DEFAULT_RULE_SET (models.py). Used only
 *  when a key is absent; nothing is written until the QM edits. */
export const RULE_SET_DEFAULTS: Record<string, unknown> = {
  ng_policy: 'REVIEW',
  grade_policy: { A: 'REVIEW', B: 'REVIEW', C: 'REVIEW' },
  barcode_policy: { invalid_format: 'BLOCK', duplicate: 'WARN' },
  required_photo_policy: 'BLOCK',
  auto_close_approved: false,
  rules_configured: false,
};

export type RuleSetParse =
  | { ok: true; value: Record<string, unknown> }
  | { ok: false; error: string };

function checkEnum(field: string, value: unknown, allowed: readonly string[]): string | null {
  return allowed.includes(value as string)
    ? null
    : `${field} must be one of ${allowed.join(', ')}`;
}

/** Parse + validate exactly like the backend PATCH gate: valid JSON
 *  object, no unknown keys (underscore-prefixed metadata allowed),
 *  exact policy enums, boolean toggles. */
export function parseRuleSet(text: string): RuleSetParse {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, error: 'Rule set is not valid JSON — fix it to switch back to Visual.' };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, error: 'Rule set must be a JSON object.' };
  }
  const value = parsed as Record<string, unknown>;
  const unknown = Object.keys(value).filter((k) => !KNOWN_KEYS.has(k) && !k.startsWith('_'));
  if (unknown.length > 0) {
    return { ok: false, error: `Unknown rule_set keys: ${unknown.join(', ')} — the backend rejects these.` };
  }
  const checks: (string | null)[] = [];
  if ('ng_policy' in value) checks.push(checkEnum('ng_policy', value.ng_policy, NG_POLICY_OPTIONS));
  if ('required_photo_policy' in value) {
    checks.push(checkEnum('required_photo_policy', value.required_photo_policy, REQUIRED_PHOTO_OPTIONS));
  }
  const grade = value.grade_policy;
  if (grade !== undefined) {
    if (!grade || typeof grade !== 'object' || Array.isArray(grade)) {
      checks.push('grade_policy must be an object');
    } else {
      for (const [g, v] of Object.entries(grade)) {
        checks.push(checkEnum(`grade_policy.${g}`, v, GRADE_POLICY_OPTIONS));
      }
    }
  }
  const barcode = value.barcode_policy;
  if (barcode !== undefined) {
    if (!barcode || typeof barcode !== 'object' || Array.isArray(barcode)) {
      checks.push('barcode_policy must be an object');
    } else {
      for (const [k, v] of Object.entries(barcode)) {
        if (k === 'invalid_format') checks.push(checkEnum('barcode_policy.invalid_format', v, BARCODE_INVALID_OPTIONS));
        else if (k === 'duplicate') checks.push(checkEnum('barcode_policy.duplicate', v, BARCODE_DUPLICATE_OPTIONS));
        else checks.push(`barcode_policy unknown key: ${k}`);
      }
    }
  }
  for (const field of ['auto_close_approved', 'rules_configured']) {
    if (field in value && typeof value[field] !== 'boolean') checks.push(`${field} must be a boolean`);
  }
  const error = checks.find(Boolean);
  return error ? { ok: false, error } : { ok: true, value };
}

/** Set one field (path length 1 or 2) and re-serialize, preserving
 *  every other key — including unknown/`_meta` keys — untouched. */
export function patchRuleSetText(
  text: string,
  path: [string] | [string, string],
  next: unknown,
): string {
  const parsed = parseRuleSet(text);
  const base: Record<string, unknown> = parsed.ok ? { ...parsed.value } : {};
  if (path.length === 1) {
    base[path[0]] = next;
  } else {
    const parent = base[path[0]];
    base[path[0]] = {
      ...(parent && typeof parent === 'object' && !Array.isArray(parent) ? parent : {}),
      [path[1]]: next,
    };
  }
  return JSON.stringify(base, null, 2);
}

function fieldValue(value: Record<string, unknown>, path: [string] | [string, string]): unknown {
  const read = (obj: Record<string, unknown>) => (path.length === 1
    ? obj[path[0]]
    : (obj[path[0]] as Record<string, unknown> | undefined)?.[path[1]]);
  return read(value) ?? read(RULE_SET_DEFAULTS);
}

const TONE: Record<string, { bg: string; fg: string; border: string }> = {
  PASS: { bg: 'var(--ok-bg)', fg: 'var(--ok)', border: 'var(--ok)' },
  REVIEW: { bg: 'var(--warn-bg)', fg: 'var(--warn)', border: 'var(--warn)' },
  WARN: { bg: 'var(--warn-bg)', fg: 'var(--warn)', border: 'var(--warn)' },
  REJECT: { bg: 'var(--ng-bg)', fg: 'var(--ng)', border: 'var(--ng)' },
  BLOCK: { bg: 'var(--ng-bg)', fg: 'var(--ng)', border: 'var(--ng)' },
};

function Segmented({ label, options, value, disabled, onPick }: {
  label: string;
  options: readonly string[];
  value: string;
  disabled: boolean;
  onPick: (v: string) => void;
}) {
  return (
    <div role="group" aria-label={label} style={{
      display: 'inline-flex', flexWrap: 'wrap', gap: 2, padding: 2,
      border: '1px solid var(--border)', borderRadius: 999, background: 'var(--surface2)',
      maxWidth: '100%',
    }}>
      {options.map((opt) => {
        const active = opt === value;
        const tone = TONE[opt];
        return (
          <button key={opt} type="button" disabled={disabled} aria-pressed={active}
            onClick={() => onPick(opt)}
            style={{
              minHeight: 44, padding: '6px 14px', borderRadius: 999, cursor: disabled ? 'not-allowed' : 'pointer',
              border: `1px solid ${active ? tone.border : 'transparent'}`,
              background: active ? tone.bg : 'transparent',
              color: active ? tone.fg : 'var(--muted)',
              fontWeight: active ? 800 : 600, fontSize: 12.5, letterSpacing: '.02em',
            }}>
            {opt}
          </button>
        );
      })}
    </div>
  );
}

function RuleRow({ title, hint, children }: {
  title: string; hint: string; children: React.ReactNode;
}) {
  return (
    <div style={{
      display: 'flex', flexWrap: 'wrap', gap: '8px 14px', alignItems: 'center',
      padding: '12px 14px',
    }}>
      <div style={{ flex: '1 1 180px', minWidth: 0 }}>
        <div style={{ fontWeight: 700, fontSize: 14 }}>{title}</div>
        <div className="small muted">{hint}</div>
      </div>
      {children}
    </div>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: 11, fontWeight: 800, letterSpacing: '.12em', textTransform: 'uppercase',
      color: 'var(--muted)', margin: '16px 0 8px',
    }}>{children}</div>
  );
}

export default function DecisionRuleSetCard({ ruleSetText, onChange, editable, readOnlyNote, saving, onSave }: {
  ruleSetText: string;
  onChange: (text: string) => void;
  editable: boolean;
  /** e.g. "Quality Manager edits & publishes draft" / "Published version is locked" */
  readOnlyNote?: string;
  saving: boolean;
  onSave: () => void;
}) {
  const parsed = parseRuleSet(ruleSetText);
  const [mode, setMode] = useState<'visual' | 'json'>(() => (parsed.ok ? 'visual' : 'json'));
  // Invalid/unknown-key text blocks Visual even if it arrives after mount
  // (e.g. switching template version while in Visual mode).
  const effectiveMode = parsed.ok ? mode : 'json';
  const value = parsed.ok ? parsed.value : {};
  const configured = fieldValue(value, ['rules_configured']) === true;
  const patch = (path: [string] | [string, string], next: unknown) => {
    if (editable) onChange(patchRuleSetText(ruleSetText, path, next));
  };
  const str = (path: [string] | [string, string]) => String(fieldValue(value, path) ?? '');

  const modeBtn = (m: 'visual' | 'json', label: string) => {
    const active = effectiveMode === m;
    const blocked = m === 'visual' && !parsed.ok;
    return (
      <button type="button" aria-pressed={active} disabled={blocked}
        title={blocked ? 'Fix the JSON errors below to switch back to Visual' : undefined}
        onClick={() => setMode(m)}
        style={{
          minHeight: 44, padding: '6px 16px', borderRadius: 999, border: '1px solid transparent',
          cursor: blocked ? 'not-allowed' : 'pointer',
          background: active ? '#121412' : 'transparent',
          color: active ? '#DCFF00' : 'var(--muted)',
          fontWeight: active ? 800 : 600, fontSize: 13, opacity: blocked ? 0.45 : 1,
        }}>
        {label}
      </button>
    );
  };

  const toggle = (path: [string], title: string, caption: string, warm = false) => {
    const on = fieldValue(value, path) === true;
    return (
      <label style={{
        flex: '1 1 200px', minWidth: 0, display: 'flex', gap: 12, alignItems: 'center',
        minHeight: 44, padding: '12px 14px', borderRadius: 14, cursor: editable ? 'pointer' : 'default',
        border: `1px solid ${warm && !on ? 'var(--warn)' : 'var(--border)'}`,
        background: warm && !on ? 'var(--warn-bg)' : 'var(--surface)',
      }}>
        <span style={{ flex: 1, minWidth: 0 }}>
          <span style={{ display: 'block', fontWeight: 700, fontSize: 14 }}>{title}</span>
          <span className="small muted">{caption}</span>
        </span>
        <span className="switch">
          <input type="checkbox" disabled={!editable} checked={on} aria-label={title}
            onChange={(e) => patch(path, e.target.checked)} /><i />
        </span>
      </label>
    );
  };

  return (
    <div className="card">
      <div className="card-head" style={{ flexWrap: 'wrap', gap: 10 }}>
        <div style={{ minWidth: 0 }}>
          <h2 style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            Decision Rule Set
            <span className={`pill ${configured ? 'pill-ok' : 'pill-warn'}`}>
              ● {configured ? 'Confirmed' : 'Placeholder defaults'}
            </span>
          </h2>
          <div className="sub">Controls submit outcome (APPROVED / UNDER_REVIEW / REJECTED) once published</div>
        </div>
        <div role="group" aria-label="Rule set editor mode" style={{
          marginLeft: 'auto', display: 'inline-flex', gap: 2, padding: 2,
          border: '1px solid var(--border)', borderRadius: 999, background: 'var(--surface2)',
        }}>
          {modeBtn('visual', 'Visual')}
          {modeBtn('json', 'JSON')}
        </div>
      </div>

      {effectiveMode === 'json' ? (
        <>
          <textarea className="input mono" disabled={!editable} spellCheck={false}
            aria-label="Rule set JSON" value={ruleSetText}
            onChange={(e) => onChange(e.target.value)}
            style={{ minHeight: 230, fontSize: 12.5, resize: 'vertical', scrollbarWidth: 'thin' }} />
          {!parsed.ok && (
            <p role="alert" className="small" style={{ color: 'var(--ng)', fontWeight: 650, margin: '10px 0 0' }}>
              {parsed.error}
            </p>
          )}
        </>
      ) : (
        <>
          <SectionLabel>Verdict &amp; evidence gates</SectionLabel>
          <div style={{ border: '1px solid var(--border)', borderRadius: 16, overflow: 'hidden' }}>
            <RuleRow title="NG Checkpoint Policy" hint="What happens when an optional checkpoint is marked NG">
              <Segmented label="NG Checkpoint Policy" options={NG_POLICY_OPTIONS}
                value={str(['ng_policy'])} disabled={!editable}
                onPick={(v) => patch(['ng_policy'], v)} />
            </RuleRow>
            <div style={{ borderTop: '1px solid var(--border)' }}>
              <RuleRow title="Missing Required Photo" hint="Action when mandatory inspection evidence is missing">
                <Segmented label="Missing Required Photo" options={REQUIRED_PHOTO_OPTIONS}
                  value={str(['required_photo_policy'])} disabled={!editable}
                  onPick={(v) => patch(['required_photo_policy'], v)} />
              </RuleRow>
            </div>
          </div>

          <SectionLabel>Surface grade policy</SectionLabel>
          <div style={{
            display: 'grid', gap: 10,
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(140px, 100%), 1fr))',
          }}>
            {(['A', 'B', 'C'] as const).map((grade) => (
              <div key={grade} style={{
                border: '1px solid var(--border)', borderRadius: 16, padding: 12, minWidth: 0,
                background: 'var(--surface)',
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                  <span aria-hidden="true" style={{
                    width: 26, height: 26, borderRadius: 8, display: 'grid', placeItems: 'center',
                    background: '#121412', color: grade === 'C' ? '#FF3B30' : '#DCFF00',
                    fontWeight: 800, fontSize: 13,
                  }}>{grade}</span>
                  <b style={{ fontSize: 14 }}>Grade {grade}</b>
                </div>
                <select className="input" disabled={!editable} aria-label={`Grade ${grade} policy`}
                  value={str(['grade_policy', grade])}
                  onChange={(e) => patch(['grade_policy', grade], e.target.value)}
                  style={{ minHeight: 44, width: '100%' }}>
                  {GRADE_POLICY_OPTIONS.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
                </select>
                <div className="small muted" style={{ marginTop: 8 }}>Options: PASS · REVIEW · REJECT</div>
              </div>
            ))}
          </div>

          <SectionLabel>Barcode guard</SectionLabel>
          <div style={{ border: '1px solid var(--border)', borderRadius: 16, overflow: 'hidden' }}>
            <RuleRow title="Invalid Barcode Format" hint="Scanned barcode does not match allowed pattern">
              <Segmented label="Invalid Barcode Format" options={BARCODE_INVALID_OPTIONS}
                value={str(['barcode_policy', 'invalid_format'])} disabled={!editable}
                onPick={(v) => patch(['barcode_policy', 'invalid_format'], v)} />
            </RuleRow>
            <div style={{ borderTop: '1px solid var(--border)' }}>
              <RuleRow title="Duplicate Barcode Scan" hint="Same barcode scanned again in the batch / shift">
                <Segmented label="Duplicate Barcode Scan" options={BARCODE_DUPLICATE_OPTIONS}
                  value={str(['barcode_policy', 'duplicate'])} disabled={!editable}
                  onPick={(v) => patch(['barcode_policy', 'duplicate'], v)} />
              </RuleRow>
            </div>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 14 }}>
            {toggle(['auto_close_approved'], 'Auto-close approved',
              fieldValue(value, ['auto_close_approved']) === true
                ? 'Approved inspections close automatically'
                : 'Keep manual QE close control')}
            {toggle(['rules_configured'], 'Rules configured',
              configured ? 'Quality has confirmed these rules' : 'Off = all submits route to Review', true)}
          </div>
        </>
      )}

      {editable && (
        <button type="button" className="btn btn-primary" style={{ marginTop: 14, minHeight: 44 }}
          disabled={saving || !parsed.ok} onClick={onSave}>
          {saving ? 'Saving…' : 'Save Rule Set'}
        </button>
      )}
      <div style={{
        display: 'flex', flexWrap: 'wrap', gap: '6px 12px', alignItems: 'center',
        marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)',
      }}>
        {!editable && (
          <>
            <span className="pill" style={{ background: 'var(--surface2)', color: 'var(--muted)' }}>
              <Icon name="lock" size={12} /> Read-only
            </span>
            {readOnlyNote && <span className="small muted">{readOnlyNote}</span>}
          </>
        )}
        <span className="small muted" style={{ marginLeft: 'auto' }}>
          Changes apply only after Publish · Synced with JSON
        </span>
      </div>
      <p className="small muted" style={{ marginBottom: 0 }}>
        Rules decide APPROVED vs UNDER_REVIEW vs REJECTED at submit. Changes apply only after this draft is published.
      </p>
    </div>
  );
}
