import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { useAuth } from '../auth';
import { canManageTemplates, canPublishTemplates } from '../permissions';
import {
  EmptyState, ErrorState, Icon, PageHead, SkeletonRows, StatusPill, errText, titleCase, useToast,
} from '../ui';
import type { CheckpointVersion, Template, TemplateVersion } from '../types';
import { CHECKPOINT_RESULT_TYPES, checkpointSaveErrors, isPlaceholderLabel, parseCsvList, parseRuleSetJson } from '../validation';

const RESULT_TYPES = [...CHECKPOINT_RESULT_TYPES];
// Placeholder is a property of the label only: a configured checkpoint that
// Quality deliberately disabled is not "[QE TO CONFIGURE]".
const isPlaceholder = (c: CheckpointVersion) => isPlaceholderLabel(c.label);

/** Banner copy must match reality: disabled placeholders are hidden
 * from inspectors, but an ENABLED placeholder is live on the
 * checklist — warn to configure it, never claim it stays disabled. */
export function placeholderBannerText(
  placeholders: number, enabledPlaceholders: number,
): string {
  if (enabledPlaceholders > 0) {
    return `${enabledPlaceholders} of ${placeholders} placeholder checkpoint(s) are currently enabled — replace labels, criteria and rules before publishing.`;
  }
  return 'Placeholder checkpoints stay disabled and are never shown as required to inspectors until Quality configures real labels, criteria and rules.';
}

export default function Templates() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageTemplates(user); // QM only; QE/Admin view
  const publish = canPublishTemplates(user); // QM only

  const templates = useQuery({ queryKey: ['templates'], queryFn: () => api<Template[]>('/inspection-templates') });
  const [templateId, setTemplateId] = useState<string | null>(null);
  const template = useMemo(() => {
    const list = templates.data ?? [];
    // Default to the real Global template, never whichever row the API
    // returns first (demo DBs list DEMO-FPA first, which made the
    // placeholder demo look like the live configuration).
    return list.find((t) => t.id === templateId)
      ?? list.find((t) => t.code === 'GLOBAL-FPA')
      ?? list.find((t) => !/demo/i.test(`${t.code} ${t.name}`))
      ?? list[0] ?? null;
  }, [templates.data, templateId]);

  const versions = useQuery({
    queryKey: ['template-versions', template?.id],
    queryFn: () => api<TemplateVersion[]>(`/inspection-templates/${template!.id}/versions`),
    enabled: !!template,
  });
  const [versionId, setVersionId] = useState<string | null>(null);
  const version = useMemo(() => {
    const list = versions.data ?? [];
    return list.find((v) => v.id === versionId)
      ?? list.find((v) => v.status === 'DRAFT')
      ?? (template?.published_version ? list.find((v) => v.id === template.published_version!.id) : undefined)
      ?? list[0] ?? template?.published_version ?? null;
  }, [versions.data, versionId, template]);

  const [draftCps, setDraftCps] = useState<CheckpointVersion[]>([]);
  const [ruleSetText, setRuleSetText] = useState('');
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    if (version) {
      setDraftCps([...version.checkpoints].sort((a, b) => a.sort_order - b.sort_order).map((c) => ({ ...c })));
      setRuleSetText(JSON.stringify(version.rule_set ?? {}, null, 2));
      setDirty(false);
    }
  }, [version?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const editable = manage && version?.status === 'DRAFT';
  const rulesDirty = !!version && ruleSetText !== JSON.stringify(version.rule_set ?? {}, null, 2);
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['templates'] });
    qc.invalidateQueries({ queryKey: ['template-versions', template?.id] });
  };

  const createDraft = useMutation({
    mutationFn: () => api<TemplateVersion>(`/inspection-templates/${template!.id}/versions`, { method: 'POST', body: {} }),
    onSuccess: (v) => { toast('success', `Draft version ${v.version_number} created`); setVersionId(v.id); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const saveCheckpoints = useMutation({
    mutationFn: () => {
      const errors = checkpointSaveErrors(draftCps);
      if (errors.length > 0) throw new Error(errors[0]);
      return api(`/template-versions/${version!.id}/checkpoints`, {
      method: 'PUT',
      body: {
        checkpoints: draftCps.map((c, i) => ({
          checkpoint_id: c.checkpoint_id, label: c.label, instruction: c.instruction,
          acceptance_criteria: c.acceptance_criteria, result_type: c.result_type,
          is_required: c.is_required, is_enabled: c.is_enabled, sort_order: i + 1,
          numeric_min: c.numeric_min, numeric_max: c.numeric_max, unit: c.unit,
          select_options: c.select_options, ng_values: c.ng_values,
          photo_required: c.photo_required, config: c.config ?? {},
        })),
      },
      });
    },
    onSuccess: () => { toast('success', 'Checkpoints saved to draft'); setDirty(false); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const saveRules = useMutation({
    mutationFn: (rule_set: Record<string, unknown>) => api(`/template-versions/${version!.id}`, { method: 'PATCH', body: { rule_set } }),
    onSuccess: () => { toast('success', 'Decision rule set saved'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const publishVersion = useMutation({
    mutationFn: () => api(`/template-versions/${version!.id}/publish`, { method: 'POST', body: {} }),
    onSuccess: () => { toast('success', `Version ${version!.version_number} published — inspectors now use it`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const retireVersion = useMutation({
    mutationFn: () => api(`/template-versions/${version!.id}/retire`, { method: 'POST', body: {} }),
    onSuccess: () => { toast('success', 'Version retired'); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  function patchCp(idx: number, patch: Partial<CheckpointVersion>) {
    setDraftCps((list) => list.map((c, i) => (i === idx ? { ...c, ...patch } : c)));
    setDirty(true);
  }
  function saveRuleSet() {
    const { value, error } = parseRuleSetJson(ruleSetText);
    if (error || !value) { toast('error', `${error} Fix it before saving.`); return; }
    saveRules.mutate(value);
  }
  const guardDirty = () => !(dirty || rulesDirty)
    || window.confirm('Unsaved checkpoint / rule-set changes will be lost. Switch anyway?');

  if (templates.isLoading) return <><PageHead title="Templates & Checkpoints" /><SkeletonRows rows={6} /></>;
  if (templates.isError) return <ErrorState error={templates.error} onRetry={() => templates.refetch()} />;
  if (!template) return <EmptyState icon="template" title="No templates" hint="The global FPA template is seeded by the backend." />;

  const placeholders = draftCps.filter(isPlaceholder).length;
  const enabledPlaceholders = draftCps
    .filter((c) => isPlaceholder(c) && c.is_enabled).length;
  const enabled = draftCps.filter((c) => c.is_enabled).length;

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Templates & Checkpoints"
        sub="Configure the 20 FPA checkpoints and decision rules. QM drafts and publishes; QE/Admin view-only."
        actions={manage ? (
          <button type="button" className="btn btn-primary" disabled={createDraft.isPending} onClick={() => createDraft.mutate()}>
            <Icon name="plus" size={15} /> {createDraft.isPending ? 'Creating…' : 'New Draft Version'}
          </button>) : undefined} />

      <div className="toolbar templates-toolbar">
        <select className="input select-wide" style={{ width: 'auto', minWidth: 'min(340px, 100%)', maxWidth: '100%' }} value={template.id} aria-label="Template"
          onChange={(e) => { if (!guardDirty()) { e.target.value = template.id; return; } setTemplateId(e.target.value); setVersionId(null); }}>
          {(templates.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name} ({t.code})</option>)}
        </select>
        <div className="chip-row">
          {(versions.data ?? []).map((v) => (
            <button type="button" key={v.id} aria-pressed={version?.id === v.id} className={`chip ${version?.id === v.id ? 'active' : ''}`} onClick={() => { if (version?.id !== v.id && guardDirty()) setVersionId(v.id); }}>
              v{v.version_number} · {titleCase(v.status)}
            </button>
          ))}
          {versions.isLoading && <span className="muted small">Loading versions…</span>}
        </div>
        {version && <span className="templates-status" style={{ marginLeft: 'auto' }}><StatusPill status={version.status} /></span>}
      </div>

      {versions.isError && <ErrorState error={versions.error} onRetry={() => versions.refetch()} />}
      {placeholders > 0 && (
        <div className="banner banner-warn"><Icon name="alertTriangle" size={18} />
          <div><b>{placeholders} checkpoint(s) marked [QE TO CONFIGURE]</b>
            {placeholderBannerText(placeholders, enabledPlaceholders)}</div>
        </div>
      )}
      {version && version.status !== 'DRAFT' && (
        <div className="banner banner-info"><Icon name="shield" size={18} />
          <div><b>{version.status === 'PUBLISHED' ? 'Published version is locked' : 'Retired version is read-only'}</b>
            {manage ? 'Create a new draft version to make changes — published history never mutates.' : 'Ask the Quality Manager to draft changes.'}</div>
        </div>
      )}

      <div className="grid-main">
        <div className="card">
          <div className="card-head">
            <div><h2>Checkpoints</h2><div className="sub">{enabled} enabled of {draftCps.length} · order = inspection sequence</div></div>
            {editable && (
              <button type="button" className="btn btn-primary right" disabled={!dirty || saveCheckpoints.isPending} onClick={() => saveCheckpoints.mutate()}>
                {saveCheckpoints.isPending ? 'Saving…' : dirty ? 'Save Checkpoints' : 'Saved'}
              </button>
            )}
          </div>
          {versions.isLoading ? <SkeletonRows rows={6} /> : draftCps.length === 0
            ? <EmptyState icon="template" title="No checkpoints in this version" hint="Draft versions inherit the 20 checkpoint slots from the published template." />
            : draftCps.map((c, i) => (
              <div key={c.checkpoint_id} style={{
                border: '1px solid var(--border)', borderRadius: 15, padding: 15, marginBottom: 11,
                background: c.is_enabled ? 'var(--surface)' : 'var(--surface2)', opacity: c.is_enabled ? 1 : 0.78,
              }}>
                <div style={{ display: 'flex', gap: 11, alignItems: 'center', flexWrap: 'wrap' }}>
                  <span className="feed-dot muted" style={{ width: 34, height: 34, fontWeight: 800, fontSize: 12.5 }}>{i + 1}</span>
                  <span className="tag mono">{c.code}</span>
                  {isPlaceholder(c) && <span className="pill pill-warn">[QE TO CONFIGURE]</span>}
                  <span style={{ marginLeft: 'auto', display: 'flex', gap: '8px 14px', alignItems: 'center', flexWrap: 'wrap' }}>
                    <label className="small" style={{ display: 'flex', gap: 7, alignItems: 'center', fontWeight: 650 }}>Enabled
                      <span className="switch"><input type="checkbox"
                        disabled={!editable || (isPlaceholder(c) && !c.is_enabled)}
                        title={isPlaceholder(c) ? 'Configure a real label before enabling this checkpoint' : undefined}
                        checked={c.is_enabled}
                        onChange={(e) => patchCp(i, { is_enabled: e.target.checked })} aria-label={`Enable ${c.code}`} /><i /></span><span className={`switch-state ${c.is_enabled ? 'on' : ''}`} aria-hidden="true">{c.is_enabled ? 'ON' : 'OFF'}</span></label>
                    <label className="small" style={{ display: 'flex', gap: 7, alignItems: 'center', fontWeight: 650 }}>Required
                      <span className="switch"><input type="checkbox" disabled={!editable} checked={c.is_required}
                        onChange={(e) => patchCp(i, { is_required: e.target.checked })} aria-label={`Require ${c.code}`} /><i /></span><span className={`switch-state ${c.is_required ? 'on' : ''}`} aria-hidden="true">{c.is_required ? 'ON' : 'OFF'}</span></label>
                    <label className="small" style={{ display: 'flex', gap: 7, alignItems: 'center', fontWeight: 650 }}>Photo
                      <span className="switch"><input type="checkbox" disabled={!editable} checked={c.photo_required}
                        onChange={(e) => patchCp(i, { photo_required: e.target.checked })} aria-label={`Photo required ${c.code}`} /><i /></span><span className={`switch-state ${c.photo_required ? 'on' : ''}`} aria-hidden="true">{c.photo_required ? 'ON' : 'OFF'}</span></label>
                  </span>
                </div>
                <div className="form-grid" style={{ marginTop: 12 }}>
                  <div className="field"><label htmlFor={`cp-label-${i}`}>Label</label>
                    <input id={`cp-label-${i}`} className="input" disabled={!editable} value={c.label} onChange={(e) => patchCp(i, { label: e.target.value })} /></div>
                  <div className="field"><label htmlFor={`cp-type-${i}`}>Result type</label>
                    <select id={`cp-type-${i}`} className="input" disabled={!editable} value={c.result_type} onChange={(e) => patchCp(i, { result_type: e.target.value })}>
                      {RESULT_TYPES.map((t) => <option key={t} value={t}>{titleCase(t).replace(' ', ' / ')}</option>)}
                    </select></div>
                  {/* Long QE text must wrap and stay readable — single-line
                      inputs hid everything past ~30 chars at phone width. */}
                  <div className="field full"><label htmlFor={`cp-instruction-${i}`}>Instruction</label>
                    <textarea id={`cp-instruction-${i}`} className="input" rows={2} disabled={!editable} value={c.instruction ?? ''} placeholder="What the inspector checks"
                      style={{ resize: 'vertical', overflowWrap: 'anywhere' }}
                      onChange={(e) => patchCp(i, { instruction: e.target.value || null })} /></div>
                  <div className="field full"><label htmlFor={`cp-criteria-${i}`}>Acceptance criteria</label>
                    <textarea id={`cp-criteria-${i}`} className="input" rows={2} disabled={!editable} value={c.acceptance_criteria ?? ''} placeholder="OK vs NG boundary"
                      style={{ resize: 'vertical', overflowWrap: 'anywhere' }}
                      onChange={(e) => patchCp(i, { acceptance_criteria: e.target.value || null })} /></div>
                  {c.result_type === 'NUMERIC' && (
                    <>
                      <div className="field"><label htmlFor={`cp-min-${i}`}>Min</label>
                        <input id={`cp-min-${i}`} className="input num" type="number" disabled={!editable} value={c.numeric_min ?? ''}
                          onChange={(e) => patchCp(i, { numeric_min: e.target.value === '' ? null : Number(e.target.value) })} /></div>
                      <div className="field"><label>Max / Unit</label>
                        <span style={{ display: 'flex', gap: 8 }}>
                          <input id={`cp-max-${i}`} aria-label={`${c.code} maximum`} className="input num" type="number" disabled={!editable} value={c.numeric_max ?? ''}
                            onChange={(e) => patchCp(i, { numeric_max: e.target.value === '' ? null : Number(e.target.value) })} />
                          <input aria-label={`${c.code} unit`} className="input" style={{ maxWidth: 90 }} disabled={!editable} value={c.unit ?? ''} placeholder="mm"
                            onChange={(e) => patchCp(i, { unit: e.target.value || null })} />
                        </span></div>
                    </>
                  )}
                  {c.result_type === 'SELECT' && (
                    <>
                      <div className="field"><label htmlFor={`cp-opts-${i}`}>Options (comma-separated)</label>
                        <input id={`cp-opts-${i}`} className="input" disabled={!editable}
                          value={(c.select_options ?? []).map(String).join(', ')} placeholder="OK, Minor, Major"
                          onChange={(e) => patchCp(i, { select_options: parseCsvList(e.target.value) })} /></div>
                      <div className="field"><label htmlFor={`cp-ng-${i}`}>NG values (comma-separated)</label>
                        <input id={`cp-ng-${i}`} className="input" disabled={!editable}
                          value={(c.ng_values ?? []).map(String).join(', ')} placeholder="Major"
                          onChange={(e) => patchCp(i, { ng_values: parseCsvList(e.target.value) })} /></div>
                    </>
                  )}
                </div>
              </div>
            ))}
          {editable && draftCps.length > 0 && (
            <div className="templates-savebar">
              <span className="save-state" role="status">
                {saveCheckpoints.isPending ? 'Saving checkpoints…'
                  : dirty ? 'Unsaved checkpoint changes' : 'All checkpoint changes saved'}
              </span>
              <button type="button" className="btn btn-primary" disabled={!dirty || saveCheckpoints.isPending}
                onClick={() => saveCheckpoints.mutate()}>
                {saveCheckpoints.isPending ? <><span className="spinner" /> Saving…</> : dirty ? 'Save Checkpoints' : 'Saved'}
              </button>
            </div>
          )}
        </div>

        <div className="stack templates-side">
          <div className="card">
            <div className="card-head"><div><h2>Version Control</h2><div className="sub">Publish is Quality Manager only</div></div></div>
            {version && (
              <>
                <div className="mini-row"><span>Version</span><b className="num" style={{ marginLeft: 'auto' }}>v{version.version_number}</b></div>
                <div className="mini-row"><span>Status</span><span style={{ marginLeft: 'auto' }}><StatusPill status={version.status} /></span></div>
                <div className="mini-row"><span>Rule set version</span><b className="num" style={{ marginLeft: 'auto' }}>{version.rule_set_version}</b></div>
                <div className="review-actions" style={{ marginTop: 16 }}>
                  {publish && version.status === 'DRAFT' && (
                    <button type="button" className="btn btn-ok" disabled={publishVersion.isPending || dirty || rulesDirty}
                      title={dirty || rulesDirty ? 'Save checkpoints and rule set before publishing' : undefined}
                      onClick={() => { if (window.confirm(`Publish version ${version.version_number}? Inspectors will use it immediately.`)) publishVersion.mutate(); }}>
                      <Icon name="check" size={15} /> {publishVersion.isPending ? 'Publishing…' : 'Publish Version'}
                    </button>
                  )}
                  {publish && version.status === 'DRAFT' && (dirty || rulesDirty) && (
                    <p className="muted small" style={{ margin: 0 }}>Unsaved changes — save checkpoints / rule set before publishing, otherwise the old saved draft would go live.</p>
                  )}
                  {publish && version.status === 'PUBLISHED' && (
                    <button type="button" className="btn btn-ng" disabled={retireVersion.isPending}
                      onClick={() => { if (window.confirm('Retire this published version? No published version will remain for this template until a new draft is published — inspectors cannot start inspections against it.')) retireVersion.mutate(); }}>
                      <Icon name="x" size={15} /> Retire Version
                    </button>
                  )}
                  {!publish && <p className="muted small" style={{ margin: 0 }}>Read-only for your role — drafting and publishing need the Quality Manager.</p>}
                </div>
              </>
            )}
          </div>
          <div className="card">
            <div className="card-head"><div><h2>Decision Rule Set</h2><div className="sub">NG policy · grade policy · barcode policy (JSON)</div></div></div>
            <textarea className="input mono" style={{ minHeight: 230, fontSize: 12.5 }} disabled={!editable}
              value={ruleSetText} onChange={(e) => setRuleSetText(e.target.value)} aria-label="Rule set JSON" spellCheck={false} />
            {editable && (
              <button type="button" className="btn btn-primary" style={{ marginTop: 13 }} disabled={saveRules.isPending} onClick={saveRuleSet}>
                {saveRules.isPending ? 'Saving…' : 'Save Rule Set'}
              </button>
            )}
            <p className="small muted" style={{ marginBottom: 0 }}>Rules decide APPROVED vs UNDER_REVIEW vs REJECTED at submit. Changes apply only after this draft is published.</p>
          </div>
        </div>
      </div>
    </>
  );
}
