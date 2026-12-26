import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { useAuth } from '../auth';
import { can } from '../permissions';
import { EmptyState, ErrorState, Icon, PageHead, SkeletonRows, errText, useToast } from '../ui';
import type { Setting } from '../types';

function SettingRow({ setting, editable }: { setting: Setting; editable: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const isJson = setting.value_type === 'JSON' || (setting.value !== null && typeof setting.value === 'object');
  const [text, setText] = useState(() => (isJson ? JSON.stringify(setting.value, null, 2) : String(setting.value ?? '')));
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    setText(isJson ? JSON.stringify(setting.value, null, 2) : String(setting.value ?? ''));
    setDirty(false);
  }, [setting.value, isJson]);

  const save = useMutation({
    mutationFn: (value: unknown) => api(`/settings/${encodeURIComponent(setting.key)}`, { method: 'PATCH', body: { value } }),
    onSuccess: () => { toast('success', `${setting.key} updated`); setDirty(false); qc.invalidateQueries({ queryKey: ['settings'] }); },
    onError: (e) => toast('error', errText(e)),
  });

  function submit() {
    let value: unknown = text;
    if (setting.value_type === 'INT') {
      value = Number(text);
      if (!Number.isInteger(value)) { toast('error', `${setting.key} must be a whole number.`); return; }
    } else if (setting.value_type === 'FLOAT') {
      value = Number(text);
      if (Number.isNaN(value)) { toast('error', `${setting.key} must be a number.`); return; }
    } else if (setting.value_type === 'BOOL') {
      value = text === 'true';
    } else if (isJson) {
      try { value = JSON.parse(text); } catch { toast('error', `${setting.key} is not valid JSON.`); return; }
    }
    save.mutate(value);
  }

  return (
    <div style={{ border: '1px solid var(--border)', borderRadius: 15, padding: 17, marginBottom: 12, background: '#fff' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <span className="mono" style={{ fontWeight: 700 }}>{setting.key}</span>
        <span className="tag">{setting.value_type}</span>
        {editable && dirty && (
          <button className="btn btn-sm btn-primary" style={{ marginLeft: 'auto' }} disabled={save.isPending} onClick={submit}>
            {save.isPending ? 'Saving…' : 'Save'}
          </button>
        )}
      </div>
      {setting.description && <p className="small muted" style={{ margin: '6px 0 11px' }}>{setting.description}</p>}
      {setting.value_type === 'BOOL' ? (
        <span className="switch">
          <input type="checkbox" disabled={!editable} checked={text === 'true'} aria-label={setting.key}
            onChange={(e) => { setText(String(e.target.checked)); setDirty(true); }} /><i />
        </span>
      ) : isJson ? (
        <textarea className="input mono" style={{ minHeight: 92, fontSize: 12.5 }} disabled={!editable} value={text}
          onChange={(e) => { setText(e.target.value); setDirty(true); }} aria-label={setting.key} spellCheck={false} />
      ) : (
        <input className="input" style={{ maxWidth: 420 }} disabled={!editable} value={text}
          type={setting.value_type === 'INT' || setting.value_type === 'FLOAT' ? 'number' : 'text'}
          onChange={(e) => { setText(e.target.value); setDirty(true); }} aria-label={setting.key} />
      )}
    </div>
  );
}

export default function Settings() {
  const { user } = useAuth();
  const editable = can(user, 'settings:manage');
  const q = useQuery({ queryKey: ['settings'], queryFn: () => api<Setting[]>('/settings') });

  return (
    <>
      <PageHead title="Settings" sub={editable ? 'System, security and quality policy configuration' : 'Read-only for Quality Manager — Admin edits'} />
      {!editable && (
        <div className="banner banner-info"><Icon name="shield" size={18} />
          <div><b>Read-only</b>Quality policy is visible here; changes need an Administrator and are audit-logged.</div>
        </div>
      )}
      {q.isLoading ? <SkeletonRows rows={6} />
        : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} />
        : (q.data ?? []).length === 0
          ? <EmptyState icon="gear" title="No settings" hint="Application settings are seeded by the backend." />
          : (q.data ?? []).map((s) => <SettingRow key={s.key} setting={s} editable={editable} />)}
    </>
  );
}
