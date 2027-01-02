/**
 * Operator Skill Matrix / ILUO (Module 2).
 * Operators x machines colour grid; missing row = level 0 /
 * Unassigned (No Data). QE/QM certify (four-eyes, backend-enforced),
 * evidence PDF upload (magic-byte validated server-side), QM-only
 * WARN/BLOCK policy toggle. DEMO policy carries an amber DEMO badge
 * until QM confirms. Administrator is view-only.
 */
import { useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, apiBlob, downloadBlob } from '../api';
import { useAuth } from '../auth';
import { canManageSkillPolicy, canManageSkills } from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows,
  errText, fmtDay, useToast,
} from '../ui';
import {
  LEVEL_LABEL, SKILL_LEVELS, cellFlagLabel, cellStyle,
  validateEvidenceFile,
  type SkillCell, type SkillLevel, type SkillMatrix as Matrix,
} from '../skills';

interface Selected {
  operator: Matrix['operators'][number];
  machine: Matrix['machines'][number];
  cell: SkillCell;
}

export default function SkillMatrix() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageSkills(user);
  const policyManage = canManageSkillPolicy(user);
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Selected | null>(null);
  const [level, setLevel] = useState<SkillLevel>('L');
  const [status, setStatus] = useState<'ACTIVE' | 'REVOKED'>('ACTIVE');
  const [expiresAt, setExpiresAt] = useState('');
  const evidenceInput = useRef<HTMLInputElement>(null);

  const matrix = useQuery({
    queryKey: ['skill-matrix'],
    queryFn: () => api<Matrix>('/skills/matrix'),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['skill-matrix'] });

  const certify = useMutation({
    mutationFn: (sel: Selected) => api('/skills/certifications', {
      method: 'PUT',
      body: {
        user_id: sel.operator.user_id,
        machine_id: sel.machine.machine_id,
        level, status,
        expires_at: expiresAt ? `${expiresAt}T23:59:59+05:30` : null,
      },
    }),
    onSuccess: () => {
      toast('success', 'Skill certification saved.');
      setSelected(null);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const uploadEvidence = useMutation({
    mutationFn: async ({ certId, file }: { certId: string; file: File }) => {
      const problem = validateEvidenceFile(file);
      if (problem) throw new Error(problem);
      const form = new FormData();
      form.append('file', file);
      return api(`/skills/certifications/${certId}/evidence`,
        { method: 'POST', formData: form });
    },
    onSuccess: () => {
      toast('success', 'Evidence PDF attached.');
      setSelected(null);
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const savePolicy = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api('/skills/policy', { method: 'PUT', body }),
    onSuccess: () => {
      toast('success', 'Skill policy saved (DEMO cleared).');
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });

  const exportFile = async (format: 'excel' | 'pdf') => {
    try {
      const { blob, filename } = await apiBlob(`/skills/export?format=${format}`);
      downloadBlob(blob, filename ?? `skill-matrix.${format === 'excel' ? 'xlsx' : 'pdf'}`);
    } catch (e) {
      toast('error', errText(e));
    }
  };

  const data = matrix.data;
  const cells = useMemo(() => {
    const map = new Map<string, SkillCell>();
    for (const c of data?.cells ?? []) map.set(`${c.user_id}:${c.machine_id}`, c);
    return map;
  }, [data]);
  const operators = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data?.operators ?? []).filter((o) =>
      !q || o.full_name.toLowerCase().includes(q)
      || o.username.toLowerCase().includes(q));
  }, [data, search]);
  const machines = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = (data?.machines ?? []).filter((m) =>
      !q || m.code.toLowerCase().includes(q)
      || m.name.toLowerCase().includes(q));
    return filtered.length > 0 ? filtered : (data?.machines ?? []);
  }, [data, search]);

  const openCell = (sel: Selected) => {
    if (!manage) return;
    setSelected(sel);
    setLevel(sel.cell.level);
    setStatus(sel.cell.status ?? 'ACTIVE');
    setExpiresAt(sel.cell.expires_at ? sel.cell.expires_at.slice(0, 10) : '');
  };

  return (
    <div>
      <PageHead
        title="Operator Skill Matrix"
        sub="ILUO levels per operator × machine · missing = 0 / Unassigned (No Data)"
        actions={(
          <>
            <button type="button" className="btn" onClick={() => exportFile('excel')}>
              <Icon name="download" size={15} /> Excel
            </button>
            <button type="button" className="btn" onClick={() => exportFile('pdf')}>
              <Icon name="download" size={15} /> PDF
            </button>
          </>
        )}
      />
      {matrix.isPending && <SkeletonRows rows={8} />}
      {matrix.isError && <ErrorState error={matrix.error} onRetry={() => matrix.refetch()} />}
      {data && (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
              <b>Enforcement</b>
              {data.policy.is_demo && (
                <span className="pill pill-warn" title="Proposed policy — Quality Manager must confirm">
                  DEMO
                </span>
              )}
              <span className="pill pill-muted">
                Minimum level {data.policy.min_independent_level}
              </span>
              <span className="pill pill-warn" title="Machines with fewer than 2 active U/O operators">
                Single-point risk: {data.single_point_risk.count} machine(s)
              </span>
              <span style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
                {(['WARN', 'BLOCK'] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    className={data.policy.enforcement_mode === mode ? 'btn btn-primary btn-sm' : 'btn btn-sm'}
                    aria-pressed={data.policy.enforcement_mode === mode}
                    disabled={!policyManage || savePolicy.isPending}
                    title={policyManage
                      ? `Set enforcement to ${mode}`
                      : 'Quality Manager only'}
                    onClick={() => savePolicy.mutate({ enforcement_mode: mode })}
                  >
                    {mode}
                  </button>
                ))}
                {policyManage && (
                  <select
                    className="input"
                    style={{ width: 'auto' }}
                    aria-label="Minimum independent level"
                    value={data.policy.min_independent_level}
                    disabled={savePolicy.isPending}
                    onChange={(e) => savePolicy.mutate({
                      min_independent_level: e.target.value,
                    })}
                  >
                    {SKILL_LEVELS.map((l) => (
                      <option key={l} value={l}>Min {l}</option>
                    ))}
                  </select>
                )}
              </span>
            </div>
            <p style={{ color: 'var(--muted)', marginTop: 8, fontSize: 13 }}>
              WARN: under-level operators may start FPA; the record is stamped
              and QE is notified. BLOCK: start is refused (409) unless a QE/QM
              temporary override (max 12h) covers the operator.
              {data.policy.is_demo
                ? ' This policy is a DEMO proposal until the Quality Manager confirms it.'
                : ''}
              {!manage ? ' Your role is view-only on skill decisions.' : ''}
            </p>
            {data.single_point_risk.machines.length > 0 && (
              <p style={{ fontSize: 13, marginTop: 4 }}>
                <b>Single-point risk:</b>{' '}
                {data.single_point_risk.machines
                  .map((m) => `${m.code} (${m.qualified_uo_count} U/O)`)
                  .join(' · ')}
              </p>
            )}
            <div className="field" style={{ marginTop: 12, maxWidth: 360 }}>
              <label htmlFor="skill-search">Search operator or machine</label>
              <input
                id="skill-search" className="input" value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="e.g. inspector or MLD-01"
              />
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 12 }}>
              {SKILL_LEVELS.map((l) => (
                <span key={l} className="pill pill-muted">{LEVEL_LABEL[l]}</span>
              ))}
            </div>
          </div>

          {operators.length === 0 ? (
            <EmptyState icon="users" title="No operators"
              hint="No active Inspector/QE/QM operators match. Skill levels are No Data until QE/QM certifies." />
          ) : (
            <div className="table-wrap">
              <table aria-label="Operator skill matrix">
                <thead>
                  <tr>
                    <th style={{ position: 'sticky', left: 0, background: 'var(--surface)', zIndex: 1 }}>
                      Operator
                    </th>
                    {machines.map((m) => (
                      <th key={m.machine_id} title={m.name}>{m.code}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {operators.map((op) => (
                    <tr key={op.user_id}>
                      <td style={{
                        position: 'sticky', left: 0, background: 'var(--surface)',
                        fontWeight: 600, whiteSpace: 'nowrap',
                      }}>
                        {op.full_name}
                        <div style={{ color: 'var(--muted)', fontWeight: 400, fontSize: 12 }}>
                          {op.username}
                        </div>
                      </td>
                      {machines.map((machine) => {
                        const cell = cells.get(`${op.user_id}:${machine.machine_id}`);
                        if (!cell) return <td key={machine.machine_id}>—</td>;
                        const flag = cellFlagLabel(cell);
                        return (
                          <td key={machine.machine_id}>
                            <button
                              type="button"
                              disabled={!manage}
                              onClick={() => openCell({ operator: op, machine, cell })}
                              title={`${op.full_name} · ${machine.code} · ${cell.level_label}`
                                + (flag ? ` · ${flag}` : '')
                                + (cell.expires_at ? ` · expires ${fmtDay(cell.expires_at)} IST` : '')
                                + (manage ? ' · click to certify' : '')}
                              aria-label={`${op.full_name} on ${machine.code}: level ${cell.level}${flag ? `, ${flag}` : ''}`}
                              style={{
                                ...cellStyle(cell),
                                minWidth: 44, padding: '6px 8px', borderRadius: 9,
                                fontWeight: 700, cursor: manage ? 'pointer' : 'default',
                              }}
                            >
                              {cell.level}
                              {flag === 'EXPIRING SOON' ? ' !' : ''}
                              {flag === 'EXPIRED' || flag === 'REVOKED' ? ' ✕' : ''}
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p style={{ color: 'var(--muted)', fontSize: 12, marginTop: 10 }}>
            Generated {data.generated_at_ist.replace('T', ' ').slice(0, 16)} IST ·
            en-IN · Expired/revoked certifications count as level 0.
          </p>
        </>
      )}

      {selected && (
        <Modal
          title={`${selected.operator.full_name} · ${selected.machine.code}`}
          onClose={() => setSelected(null)}
        >
          <p style={{ color: 'var(--muted)', fontSize: 13 }}>
            Current: {selected.cell.level_label}
            {cellFlagLabel(selected.cell) ? ` · ${cellFlagLabel(selected.cell)}` : ''}
            {selected.cell.expires_at
              ? ` · expires ${fmtDay(selected.cell.expires_at)} IST` : ''}
            {selected.cell.has_evidence ? ' · evidence attached' : ' · no evidence'}
            . Four-eyes: you cannot certify yourself (backend-enforced).
          </p>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="skill-level">ILUO level</label>
            <select id="skill-level" className="input" value={level}
              onChange={(e) => setLevel(e.target.value as SkillLevel)}>
              {SKILL_LEVELS.map((l) => (
                <option key={l} value={l}>{LEVEL_LABEL[l]}</option>
              ))}
            </select>
          </div>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="skill-status">Status</label>
            <select id="skill-status" className="input" value={status}
              onChange={(e) => setStatus(e.target.value as 'ACTIVE' | 'REVOKED')}>
              <option value="ACTIVE">ACTIVE</option>
              <option value="REVOKED">REVOKED</option>
            </select>
          </div>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="skill-expires">Expires (IST, optional — default validity applies)</label>
            <input id="skill-expires" className="input" type="date"
              value={expiresAt} onChange={(e) => setExpiresAt(e.target.value)} />
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 16, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary"
              disabled={certify.isPending}
              onClick={() => certify.mutate(selected)}>
              Save certification
            </button>
            {selected.cell.certification_id && (
              <>
                <input
                  ref={evidenceInput} type="file" accept="application/pdf"
                  style={{ display: 'none' }} aria-label="Evidence PDF"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file && selected.cell.certification_id) {
                      uploadEvidence.mutate({
                        certId: selected.cell.certification_id, file,
                      });
                    }
                    e.target.value = '';
                  }}
                />
                <button type="button" className="btn"
                  disabled={uploadEvidence.isPending}
                  onClick={() => evidenceInput.current?.click()}>
                  <Icon name="upload" size={15} /> Evidence PDF
                </button>
              </>
            )}
            <button type="button" className="btn" onClick={() => setSelected(null)}>
              Cancel
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
