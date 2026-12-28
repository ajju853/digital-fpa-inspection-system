/**
 * Change-Trigger FPA tab (Quality Intelligence):
 * - repeat-defect warning lookup for a machine (+ part) — warning only,
 *   never blocks an inspection, never pre-marks NG;
 * - record a production change (server applies configured trigger rules);
 * - pending FPA requirements with reasons + QE confirm/waive;
 * - trigger-rule configuration (QE/QM; shift-change defaults OFF).
 */
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { useAuth } from '../auth';
import { canConfigureIntelligence, canRecordProductionChange, canReviewInspections } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, SkeletonRows, errText, fmtDate, useToast,
} from '../ui';
import {
  CHANGE_TYPES, CHANGE_TYPE_LABEL, ChangeType, FpaRequirement,
  ProductionChangeInput, TriggerConfig, changeOutcomeMessage,
  fpaTriggersApi, primaryScope, requirementPill, requirementStatusLabel,
  resolutionLabel, validateProductionChange, warningHeadline,
} from '../fpaTriggers';
import { cleanMachineDisplayName, cleanPartDisplayName } from '../displayLabels';

interface MachineRow { id: string; code: string; name: string; is_active: boolean }
interface PartRow { id: string; part_number: string; name: string; is_active: boolean }

const newClientEventId = () =>
  `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

export default function FpaTriggersTab() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const canReview = canReviewInspections(user); // QE/QM; Admin view-only
  const canConfigure = canConfigureIntelligence(user); // QE/QM; Admin view-only
  const canRecord = canRecordProductionChange(user); // creators; pure Admin view-only

  const machinesQ = useQuery({
    queryKey: ['fpa-trigger-machines'],
    queryFn: () => api<{ data: MachineRow[] }>('/machines?page_size=200&is_active=true')
      .then((r) => (r.data ?? []).filter((m) => m.is_active !== false)),
  });
  const partsQ = useQuery({
    queryKey: ['fpa-trigger-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200')
      .then((r) => (r.data ?? []).filter((p) => p.is_active !== false)),
  });
  const requirementsQ = useQuery({
    queryKey: ['fpa-requirements'],
    queryFn: () => fpaTriggersApi.requirements(),
  });
  const configQ = useQuery({
    queryKey: ['change-trigger-config'],
    queryFn: () => fpaTriggersApi.triggerConfig(),
  });

  const [machineId, setMachineId] = useState('');
  const [partId, setPartId] = useState('');
  const [types, setTypes] = useState<ChangeType[]>(['MOULD']);
  const [values, setValues] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState('');
  const [waiving, setWaiving] = useState<FpaRequirement | null>(null);
  const [waiveRemarks, setWaiveRemarks] = useState('');
  const clientEventId = useRef(newClientEventId());

  const warningQ = useQuery({
    queryKey: ['repeat-defect-warning', machineId, partId],
    queryFn: () => fpaTriggersApi.warning(machineId, partId || undefined),
    enabled: !!machineId,
  });

  const recordMutation = useMutation({
    mutationFn: (input: ProductionChangeInput) => fpaTriggersApi.recordChange(input),
    onSuccess: (result) => {
      setOutcome(changeOutcomeMessage(result));
      clientEventId.current = newClientEventId();
      setValues({});
      qc.invalidateQueries({ queryKey: ['fpa-requirements'] });
    },
    onError: (e) => toast('error', errText(e)),
  });
  const reviewMutation = useMutation({
    mutationFn: ({ id, action, remarks }: {
      id: string; action: 'CONFIRM' | 'WAIVE'; remarks?: string;
    }) => fpaTriggersApi.review(id, action, remarks),
    onSuccess: (_r, vars) => {
      toast('success', vars.action === 'WAIVE' ? 'Requirement waived' : 'Requirement confirmed');
      setWaiving(null); setWaiveRemarks('');
      qc.invalidateQueries({ queryKey: ['fpa-requirements'] });
    },
    onError: (e) => toast('error', errText(e)),
  });
  const configMutation = useMutation({
    mutationFn: (cfg: TriggerConfig) => fpaTriggersApi.saveTriggerConfig(cfg),
    onSuccess: () => {
      toast('success', 'Trigger rules saved');
      qc.invalidateQueries({ queryKey: ['change-trigger-config'] });
    },
    onError: (e) => toast('error', errText(e)),
  });

  const setValue = (key: string, text: string) =>
    setValues((prev) => ({ ...prev, [key]: text }));
  const toggleType = (type: ChangeType) =>
    setTypes((prev) => prev.includes(type)
      ? prev.filter((t) => t !== type) : [...prev, type]);

  const submit = () => {
    const input: ProductionChangeInput = {
      client_event_id: clientEventId.current,
      machine_id: machineId,
      part_id: partId || null,
      change_types: types,
      previous_mould: values.previous_mould?.trim() || undefined,
      new_mould: values.new_mould?.trim() || undefined,
      previous_material: values.previous_material?.trim() || undefined,
      new_material: values.new_material?.trim() || undefined,
      previous_operator: values.previous_operator?.trim() || undefined,
      new_operator: values.new_operator?.trim() || undefined,
      previous_shift: values.previous_shift?.trim() || undefined,
      new_shift: values.new_shift?.trim() || undefined,
      operator_name: values.operator_name?.trim() || undefined,
      shift_name: values.shift_name?.trim() || undefined,
      reason: values.reason?.trim() || undefined,
      notes: values.notes?.trim() || undefined,
    };
    const validation = validateProductionChange(input);
    setErrors(validation);
    if (Object.keys(validation).length) return;
    setOutcome('');
    recordMutation.mutate(input);
  };

  const warning = warningQ.data;
  const scope = primaryScope(warning);
  const requirements = requirementsQ.data ?? [];
  const cfg = configQ.data;

  const valueFields: Partial<Record<ChangeType, [string, string, string, string]>> = {
    MOULD: ['previous_mould', 'Previous mould', 'new_mould', 'New mould *'],
    MATERIAL: ['previous_material', 'Previous material', 'new_material', 'New material *'],
    OPERATOR: ['previous_operator', 'Previous operator', 'new_operator', 'New operator *'],
    SHIFT: ['previous_shift', 'Previous shift', 'new_shift', 'New shift *'],
  };

  return (
    <div className="stack">
      {outcome && (
        <div className="banner banner-info" role="status">
          <Icon name="check" size={18} />
          <div>{outcome}</div>
        </div>
      )}

      {canRecord ? (<section className="card" aria-label="Record production change">
        <div className="card-head">
          <div>
            <h2>Record production change</h2>
            <div className="sub">
              The server applies the configured trigger rules. When FPA is required, a
              pending requirement is created and Inspector + Quality Engineer are
              notified in-app. Recording a change never approves an inspection.
            </div>
          </div>
        </div>
        <div className="toolbar" style={{ flexWrap: 'wrap', gap: 12 }}>
          <div className="field grow">
            <label htmlFor="fpa-machine">Machine *</label>
            <select id="fpa-machine" className="input" value={machineId}
              disabled={machinesQ.isLoading || machinesQ.isError || (machinesQ.data ?? []).length === 0}
              aria-invalid={!!errors.machine_id || machinesQ.isError}
              aria-describedby="fpa-machine-state"
              onChange={(e) => setMachineId(e.target.value)}>
              <option value="">{machinesQ.isLoading ? 'Loading machines…'
                : machinesQ.isError ? 'Machines could not be loaded'
                : (machinesQ.data ?? []).length === 0 ? 'No active machines available'
                : 'Select machine…'}</option>
              {(machinesQ.data ?? []).map((m) => (
                <option key={m.id} value={m.id}>{m.code} — {cleanMachineDisplayName(m.name, m.code).name}</option>
              ))}
            </select>
            <span id="fpa-machine-state">
              {machinesQ.isError
                ? <span className="err">Machine list failed to load — {errText(machinesQ.error)}{' '}
                    <button type="button" className="btn btn-sm" onClick={() => machinesQ.refetch()}>Retry</button></span>
                : !machinesQ.isLoading && (machinesQ.data ?? []).length === 0
                  ? <span className="hint">No active machines exist yet — add one under Machines first.</span>
                  : errors.machine_id ? <span className="err">{errors.machine_id}</span> : null}
            </span>
          </div>
          <div className="field grow">
            <label htmlFor="fpa-part">Part (optional)</label>
            <select id="fpa-part" className="input" value={partId}
              disabled={partsQ.isLoading || partsQ.isError}
              aria-invalid={partsQ.isError}
              aria-describedby="fpa-part-state"
              onChange={(e) => setPartId(e.target.value)}>
              <option value="">{partsQ.isLoading ? 'Loading parts…'
                : partsQ.isError ? 'Parts could not be loaded'
                : (partsQ.data ?? []).length === 0 ? 'No parts available (optional)'
                : 'No specific part'}</option>
              {(partsQ.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>{p.part_number} — {cleanPartDisplayName(p.name, p.part_number).name}</option>
              ))}
            </select>
            <span id="fpa-part-state">
              {partsQ.isError
                ? <span className="err">Part list failed to load — you can still record the change without a part, or{' '}
                    <button type="button" className="btn btn-sm" onClick={() => partsQ.refetch()}>Retry</button></span>
                : null}
            </span>
          </div>
        </div>

        {machineId && (
          <div className={`banner ${warning?.has_warning ? 'banner-warn' : 'banner-info'}`}
            role="note" style={{ marginTop: 16 }}>
            <Icon name={warning?.has_warning ? 'alertTriangle' : 'check'} size={18} />
            <div>
              <b>Repeat-defect warning — {warningQ.isLoading ? 'loading…' : warningHeadline(warning)}</b>
              {warningQ.isError
                ? `Previous-defect history could not be loaded. ${errText(warningQ.error)}`
                : scope?.has_previous_ng
                  ? scope.checkpoints.map((c) => (
                    <div key={c.checkpoint_id}>
                      Checkpoint {c.checkpoint_code ?? '—'}: {c.ng_count}× NG
                      {c.consecutive_ng >= 2 ? ` (${c.consecutive_ng} in a row)` : ''}
                      {' · last '}{fmtDate(c.last_ng_at)}
                      {c.last_inspector_name ? ` · ${c.last_inspector_name}` : ''}
                      {' · '}{resolutionLabel(c.resolution_state)}
                      {c.last_remark ? ` · “${c.last_remark}”` : ''}
                    </div>
                  ))
                  : `Last ${warning?.lookback_inspections ?? 5} inspections within `
                    + `${warning?.window_hours ?? 168}h checked. `}
              {' '}Warning only — it does not block an inspection and no checkpoint is pre-marked NG.
            </div>
          </div>
        )}

        <div className="field" style={{ marginTop: 8 }}>
          <label>What changed? *</label>
          <div className="chip-row" role="group" aria-label="Change types">
            {CHANGE_TYPES.map((type) => (
              <button type="button" key={type}
                className={`btn btn-sm ${types.includes(type) ? 'btn-selected' : ''}`}
                aria-pressed={types.includes(type)}
                onClick={() => toggleType(type)}>
                {CHANGE_TYPE_LABEL[type]}
              </button>
            ))}
          </div>
          {errors.change_types && <span className="err">{errors.change_types}</span>}
        </div>

        {types.map((type) => {
          const fields = valueFields[type];
          if (!fields) return null;
          const [prevKey, prevLabel, nextKey, nextLabel] = fields;
          return (
            <div className="toolbar" key={type} style={{ flexWrap: 'wrap', gap: 12, marginTop: 12 }}>
              <div className="field grow">
                <label htmlFor={`fpa-${prevKey}`}>{prevLabel}</label>
                <input id={`fpa-${prevKey}`} className="input" value={values[prevKey] ?? ''}
                  onChange={(e) => setValue(prevKey, e.target.value)} />
              </div>
              <div className="field grow">
                <label htmlFor={`fpa-${nextKey}`}>{nextLabel}</label>
                <input id={`fpa-${nextKey}`} className="input" value={values[nextKey] ?? ''}
                  onChange={(e) => setValue(nextKey, e.target.value)} />
                {errors[nextKey] && <span className="err">{errors[nextKey]}</span>}
              </div>
            </div>
          );
        })}
        <div className="toolbar" style={{ flexWrap: 'wrap', gap: 12, marginTop: 12 }}>
          <div className="field grow">
            <label htmlFor="fpa-operator">Operator name</label>
            <input id="fpa-operator" className="input" value={values.operator_name ?? ''}
              onChange={(e) => setValue('operator_name', e.target.value)} />
          </div>
          <div className="field grow">
            <label htmlFor="fpa-shift">Shift</label>
            <input id="fpa-shift" className="input" value={values.shift_name ?? ''}
              onChange={(e) => setValue('shift_name', e.target.value)} />
          </div>
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="fpa-reason">Reason *</label>
          <textarea id="fpa-reason" className="input" rows={2} value={values.reason ?? ''}
            onChange={(e) => setValue('reason', e.target.value)} />
          {errors.reason && <span className="err">{errors.reason}</span>}
        </div>
        <div style={{ marginTop: 16 }}>
          <button type="button" className="btn btn-primary" onClick={submit}
            disabled={recordMutation.isPending}>
            {recordMutation.isPending ? <span className="spinner" /> : <Icon name="check" size={16} />}
            Record production change
          </button>
        </div>
      </section>) : (
        <div className="banner banner-info" role="note"><Icon name="eye" size={18} />
          <div><b>Read-only for your role</b>
            Recording production changes is for Inspector / QE / QM. You can view pending
            requirements and trigger rules below.</div>
        </div>
      )}

      <section className="card" aria-label="Pending FPA requirements">
        <div className="card-head">
          <div>
            <h2>Pending FPA requirements</h2>
            <div className="sub">Open requirements with the reason each was raised.</div>
          </div>
          <div className="right">
            <button type="button" className="btn btn-sm"
              onClick={() => requirementsQ.refetch()}>
              <Icon name="sync" size={14} />Refresh
            </button>
          </div>
        </div>
        {requirementsQ.isLoading ? <SkeletonRows rows={3} />
          : requirementsQ.isError ? (
            <ErrorState error={requirementsQ.error} onRetry={() => requirementsQ.refetch()} />
          ) : !requirements.length ? (
            <EmptyState icon="check" title="No pending FPA requirements"
              hint="When a production change triggers FPA, the pending requirement appears here with its reason." />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Machine / part</th><th>Status</th><th>Why FPA is required</th>
                    <th>Change</th><th>Raised</th>{canReview && <th>QE review</th>}
                  </tr>
                </thead>
                <tbody>
                  {requirements.map((req) => (
                    <tr key={req.id}>
                      <td>
                        <div className="td-main mono">{req.machine_code ?? '—'}</div>
                        <div className="td-sub">{req.part_number ?? 'No specific part'}</div>
                      </td>
                      <td>
                        <span className={`pill ${requirementPill(req.status)}`}>
                          <i className="pill-dot" />{requirementStatusLabel(req.status)}
                        </span>
                      </td>
                      <td>{(req.reasons ?? []).join('; ')}</td>
                      <td>
                        <div>{(req.change_types ?? []).join(' + ')}</div>
                        <div className="td-sub">{req.change_reason ?? ''}</div>
                      </td>
                      <td>{fmtDate(req.created_at)}</td>
                      {canReview && (
                        <td>
                          <div className="row-actions">
                            <button type="button" className="btn btn-sm"
                              disabled={reviewMutation.isPending}
                              onClick={() => reviewMutation.mutate(
                                { id: req.id, action: 'CONFIRM' })}>
                              Confirm
                            </button>
                            <button type="button" className="btn btn-sm"
                              disabled={reviewMutation.isPending}
                              onClick={() => { setWaiving(req); setWaiveRemarks(''); }}>
                              Waive…
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </section>

      <section className="card" aria-label="Change trigger rules">
        <div className="card-head">
          <div>
            <h2>Trigger rules</h2>
            <div className="sub">
              {cfg
                ? `Config v${cfg.version}${cfg.is_demo ? ' · DEMO/proposed — Quality must confirm official rules' : ''}. `
                  + 'Shift-change trigger is configurable and defaults OFF.'
                : 'Loading trigger rules…'}
            </div>
          </div>
        </div>
        {configQ.isError ? (
          <ErrorState error={configQ.error} onRetry={() => configQ.refetch()} />
        ) : cfg ? (
          <div className="chip-row" role="group" aria-label="Trigger rules">
            {CHANGE_TYPES.map((type) => {
              const enabled = !!cfg.rules[type]?.enabled;
              return (
                <button type="button" key={type}
                  className={`btn btn-sm ${enabled ? 'btn-selected' : ''}`}
                  aria-pressed={enabled}
                  disabled={!canConfigure || configMutation.isPending}
                  title={canConfigure ? 'Toggle trigger rule'
                    : 'Only QE/QM/Admin can change trigger rules'}
                  onClick={() => configMutation.mutate({
                    ...cfg,
                    rules: { ...cfg.rules, [type]: { enabled: !enabled } },
                  })}>
                  {CHANGE_TYPE_LABEL[type]}: {enabled ? 'FPA required' : 'off'}
                </button>
              );
            })}
          </div>
        ) : <SkeletonRows rows={2} />}
        {!canConfigure && cfg && (
          <p className="muted" style={{ marginTop: 10 }}>
            Trigger rules are QE-configurable; your role can view them only.
          </p>
        )}
      </section>

      {waiving && (
        <Modal title="Waive FPA requirement" onClose={() => setWaiving(null)}>
          <p className="muted">
            Waiving keeps the change event and requirement in the audit trail;
            it does not approve or delete any inspection. Remarks are required.
          </p>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="fpa-waive-remarks">Remarks *</label>
            <textarea id="fpa-waive-remarks" className="input" rows={3}
              value={waiveRemarks} onChange={(e) => setWaiveRemarks(e.target.value)} />
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setWaiving(null)}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary"
              disabled={!waiveRemarks.trim() || reviewMutation.isPending}
              onClick={() => reviewMutation.mutate(
                { id: waiving.id, action: 'WAIVE', remarks: waiveRemarks })}>
              Waive requirement
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
