import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { useAuth } from '../auth';
import { canManageSettings, hasRole } from '../permissions';
import { useSearchParams } from 'react-router-dom';
import AiAdminTab from '../ai/AiAdminTab';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, errText, titleCase, useToast } from '../ui';
import type { Setting } from '../types';
import { parseSettingValue } from '../validation';
import { saveTheme, storedTheme, useThemeName, type ThemeName } from '../theme';

function humanizeKey(key: string): string {
  return key.split(/[._]/).filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

// Enum-like STRING settings get a select — a typo here (e.g. "WARM")
// would otherwise save silently and change policy behaviour.
const STRING_OPTIONS: Record<string, string[]> = {
  'barcode.duplicate_policy': ['WARN', 'REVIEW', 'BLOCK'],
};

function SettingRow({ setting, editable }: { setting: Setting; editable: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const isJson = setting.value_type === 'JSON' || (setting.value !== null && typeof setting.value === 'object');
  const [text, setText] = useState(() => (isJson ? JSON.stringify(setting.value, null, 2) : String(setting.value ?? '')));
  const [dirty, setDirty] = useState(false);
  const dirtyRef = useRef(false);
  const markDirty = () => { dirtyRef.current = true; setDirty(true); };
  useEffect(() => {
    // A refetch (e.g. after saving another row) must not wipe an in-progress edit.
    if (dirtyRef.current) return;
    setText(isJson ? JSON.stringify(setting.value, null, 2) : String(setting.value ?? ''));
    setDirty(false);
  }, [setting.value, isJson]);

  const save = useMutation({
    mutationFn: (value: unknown) => api(`/settings/${encodeURIComponent(setting.key)}`, { method: 'PATCH', body: { value } }),
    onSuccess: () => { toast('success', `${setting.key} updated`); dirtyRef.current = false; setDirty(false); qc.invalidateQueries({ queryKey: ['settings'] }); },
    onError: (e) => toast('error', errText(e)),
  });

  function submit() {
    const { value, error } = parseSettingValue(isJson && setting.value_type !== 'JSON' ? 'JSON' : setting.value_type, text);
    if (error) { toast('error', `${humanizeKey(setting.key)} ${error}.`); return; }
    // Backend contract: INT settings reject negatives; JSON settings
    // accept only an object/array (a bare number/null 422s server-side).
    if (setting.value_type === 'INT' && typeof value === 'number' && value < 0) {
      toast('error', `${humanizeKey(setting.key)} cannot be negative.`); return;
    }
    // gauges.reminder_window_days is stored JSON-typed but is an optional
    // day count (null = unconfigured): the backend accepts null / int>=0,
    // so the generic JSON-object guard must not block configuring it.
    if (setting.key === 'gauges.reminder_window_days') {
      if (value !== null && (!Number.isInteger(value) || (value as number) < 0)) {
        toast('error', `${humanizeKey(setting.key)} must be a whole number of days (0 or more), or null.`); return;
      }
    } else if (isJson && (value === null || typeof value !== 'object')) {
      toast('error', `${humanizeKey(setting.key)} must be a JSON object or array.`); return;
    }
    save.mutate(value);
  }
  function reset() {
    dirtyRef.current = false; setDirty(false);
    setText(isJson ? JSON.stringify(setting.value, null, 2) : String(setting.value ?? ''));
  }
  const label = humanizeKey(setting.key);
  const options = STRING_OPTIONS[setting.key];
  const selectOptions = options
    ? (options.includes(text) ? options : [text, ...options]) : null;

  return (
    <form
      onSubmit={(e) => { e.preventDefault(); if (editable && dirty && !save.isPending) submit(); }}
      style={{ border: '1px solid var(--border)', borderRadius: 15, padding: 17, marginBottom: 12, background: 'var(--surface)' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <span style={{ fontWeight: 700 }}>{label}</span>
        <span className="setting-key" style={{ overflowWrap: 'anywhere' }}>{setting.key}</span>
        <span className="tag">{setting.value_type}</span>
        {editable && dirty && (
          <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
            <button type="button" className="btn btn-sm" disabled={save.isPending} onClick={reset}>Discard</button>
            <button type="submit" className="btn btn-sm btn-primary" disabled={save.isPending}>
              {save.isPending ? 'Saving…' : 'Save'}
            </button>
          </span>
        )}
      </div>
      {setting.description && <p className="small muted" style={{ margin: '6px 0 11px' }}>{setting.description}</p>}
      {setting.value_type === 'BOOL' ? (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
          <span className="switch">
            <input type="checkbox" disabled={!editable} checked={text === 'true'}
              aria-label={`${label} (${setting.key})`}
              onChange={(e) => { setText(String(e.target.checked)); markDirty(); }} /><i />
          </span>
          <b>{text === 'true' ? 'On' : 'Off'}</b>
        </span>
      ) : isJson ? (
        <textarea className="input mono" rows={Math.min(10, Math.max(2, text.split('\n').length))}
          style={{ fontSize: 12.5, maxWidth: 'min(680px, 100%)', resize: 'vertical' }} disabled={!editable} value={text}
          onChange={(e) => { setText(e.target.value); markDirty(); }}
          aria-label={`${label} (${setting.key})`} spellCheck={false} />
      ) : selectOptions ? (
        <select className="input" style={{ maxWidth: 'min(420px, 100%)' }} disabled={!editable} value={text}
          aria-label={`${label} (${setting.key})`}
          onChange={(e) => { setText(e.target.value); markDirty(); }}>
          {selectOptions.map((o) => <option key={o} value={o}>{titleCase(o)}</option>)}
        </select>
      ) : (
        <input className="input" style={{ maxWidth: 'min(420px, 100%)' }} disabled={!editable} value={text}
          type={setting.value_type === 'INT' || setting.value_type === 'FLOAT' ? 'number' : 'text'}
          min={setting.value_type === 'INT' ? 0 : undefined}
          step={setting.value_type === 'INT' ? 1 : undefined}
          inputMode={setting.value_type === 'INT' ? 'numeric' : undefined}
          onChange={(e) => { setText(e.target.value); markDirty(); }}
          aria-label={`${label} (${setting.key})`} />
      )}
    </form>
  );
}

/* Per-device appearance (localStorage, not a backend setting): anyone who
   can open Settings may switch their own screen; RBAC/API untouched.
   The shop-floor TV wallboard always stays obsidian. */
function AppearanceCard() {
  const [theme, setTheme] = useState<ThemeName>(() => storedTheme());
  // Stay in sync when the shell topbar toggle flips the theme.
  const liveTheme = useThemeName();
  useEffect(() => { setTheme(liveTheme); }, [liveTheme]);
  const choose = (t: ThemeName) => { setTheme(t); saveTheme(t); };
  return (
    <div className="card" style={{ marginBottom: 20 }}>
      <div className="card-head">
        <div><h2>Appearance</h2>
          <div className="sub">This device only · saved automatically · shop-floor TV always stays dark</div></div>
      </div>
      <div className="chip-row" role="group" aria-label="Appearance theme">
        <button type="button" className={`chip ${theme === 'obsidian' ? 'active' : ''}`}
          aria-pressed={theme === 'obsidian'} onClick={() => choose('obsidian')}>Obsidian (dark)</button>
        <button type="button" className={`chip ${theme === 'daylight' ? 'active' : ''}`}
          aria-pressed={theme === 'daylight'} onClick={() => choose('daylight')}>Daylight (bright areas)</button>
      </div>
      <p className="small muted" style={{ margin: '12px 0 0' }}>
        Daylight raises content contrast for bright offices and shop-floor glare.
        Status colours (green OK · red NG · amber review · grey draft) are identical in both.
      </p>
    </div>
  );
}

export default function Settings() {
  const { user } = useAuth();
  const editable = canManageSettings(user); // Admin only; QM view
  const [searchParams, setSearchParams] = useSearchParams();
  // AI Copilot admin console: QM / Administrator only (blueprint p.5).
  const canAiAdmin = hasRole(user, 'QUALITY_MANAGER', 'ADMINISTRATOR');
  const tab = canAiAdmin && searchParams.get('tab') === 'ai' ? 'ai' : 'general';
  const q = useQuery({
    queryKey: ['settings'], queryFn: () => api<Setting[]>('/settings'),
    enabled: tab === 'general',
  });

  return (
    <>
      <PageHead title="Settings" sub={editable ? 'System, security and quality policy configuration' : 'Read-only for Quality Manager — Admin edits'} />
      {canAiAdmin && (
        <div className="tabs" role="tablist" aria-label="Settings sections" style={{ marginBottom: 20 }}
          onKeyDown={(e) => {
            if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) return;
            e.preventDefault();
            const next = e.key === 'Home' ? 'general'
              : e.key === 'End' ? 'ai'
              : tab === 'ai' ? 'general' : 'ai';
            setSearchParams(next === 'ai' ? { tab: 'ai' } : {});
            // Roving tabindex: focus follows the newly selected tab.
            requestAnimationFrame(() =>
              document.getElementById(`settings-tab-${next}`)?.focus());
          }}>
          <button type="button" role="tab" id="settings-tab-general"
            aria-selected={tab === 'general'} aria-controls="settings-panel"
            tabIndex={tab === 'general' ? 0 : -1}
            className={`tab ${tab === 'general' ? 'active' : ''}`}
            onClick={() => setSearchParams({})}>General</button>
          <button type="button" role="tab" id="settings-tab-ai"
            aria-selected={tab === 'ai'} aria-controls="settings-panel"
            tabIndex={tab === 'ai' ? 0 : -1}
            className={`tab ${tab === 'ai' ? 'active' : ''}`}
            onClick={() => setSearchParams({ tab: 'ai' })}>✦ AI Copilot</button>
        </div>
      )}
      <div role={canAiAdmin ? 'tabpanel' : undefined} id="settings-panel"
        aria-labelledby={canAiAdmin ? `settings-tab-${tab}` : undefined}>
      {tab === 'ai' ? <AiAdminTab /> : (<>
      <AppearanceCard />
      {!editable && (
        <div className="banner banner-info"><Icon name="shield" size={18} />
          <div><b>Read-only</b>Quality policy is visible here; changes need an Administrator and are audit-logged.</div>
        </div>
      )}
      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : (q.data ?? []).length === 0
          ? <EmptyState icon="settings" title="No settings" hint="Application settings are seeded by the backend." />
          : (q.data ?? []).map((s) => <SettingRow key={s.key} setting={s} editable={editable} />)}
      </>)}
      </div>
    </>
  );
}
