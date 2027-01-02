import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { downloadBlob } from '../api';
import { cleanMachineDisplayName } from '../displayLabels';
import { useAuth } from '../auth';
import {
  canConfigPatrol, canRunPatrol, canSkipPatrol,
} from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows,
  errText, useToast,
} from '../ui';
import {
  SLOT_LABELS, complianceLabel, fetchPatrolBoard, patrolCsv,
  setRunningStatus, skipPatrol, slotForWindow, slotPillClass,
  startPatrol, updatePatrolConfig, validatePatrolPolicy,
  type PatrolSlot, type RunningStatus,
} from '../patrol';

// 2-hourly Patrol matrix (Phase 4): machine x IST window for the
// active shift. Slots exist only for RUNNING machines; idle/off/
// unknown machines show no due work. Patrol inspections are
// inspection_kind=PATROL and never pollute FPA KPIs.

const RUNNING_OPTIONS: Exclude<RunningStatus, 'UNKNOWN'>[] = [
  'RUNNING', 'IDLE', 'OFF', 'MAINTENANCE',
];

export default function Patrol() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const [skipFor, setSkipFor] = useState<PatrolSlot | null>(null);
  const [skipReason, setSkipReason] = useState('');
  const [configOpen, setConfigOpen] = useState(false);
  const [configForm, setConfigForm] = useState({
    interval_minutes: '120', grace_minutes: '20',
    reminder_before_minutes: '15',
  });

  const board = useQuery({
    queryKey: ['patrol-board'], queryFn: fetchPatrolBoard,
    refetchInterval: 30000,
  });
  const invalidate = () => qc.invalidateQueries(
    { queryKey: ['patrol-board'] });

  const runningMut = useMutation({
    mutationFn: (v: { machineId: string;
                      status: Exclude<RunningStatus, 'UNKNOWN'> }) =>
      setRunningStatus(v.machineId, v.status),
    onSuccess: () => { invalidate(); toast('success', 'Machine status updated'); },
    onError: (e) => toast('error', errText(e)),
  });
  const startMut = useMutation({
    mutationFn: (slot: PatrolSlot) => startPatrol(slot.id),
    onSuccess: (slot) => {
      invalidate();
      toast('success', 'Patrol started');
      if (slot.inspection_id) {
        navigate(`/inspections/${slot.inspection_id}`);
      }
    },
    onError: (e) => toast('error', errText(e)),
  });
  const skipMut = useMutation({
    mutationFn: () => skipPatrol(skipFor!.id, skipReason.trim()),
    onSuccess: () => {
      invalidate(); setSkipFor(null); setSkipReason('');
      toast('success', 'Patrol slot skipped');
    },
    onError: (e) => toast('error', errText(e)),
  });
  const configMut = useMutation({
    mutationFn: () => updatePatrolConfig({
      interval_minutes: Number(configForm.interval_minutes),
      grace_minutes: Number(configForm.grace_minutes),
      reminder_before_minutes:
        Number(configForm.reminder_before_minutes),
    }),
    onSuccess: () => {
      invalidate(); setConfigOpen(false);
      toast('success', 'Patrol policy updated');
    },
    onError: (e) => toast('error', errText(e)),
  });

  const data = board.data;
  // Keep policy form synced with server config when it (re)loads.
  useEffect(() => {
    if (data && !configOpen) setConfigForm({
      interval_minutes: String(data.config.interval_minutes),
      grace_minutes: String(data.config.grace_minutes),
      reminder_before_minutes: String(data.config.reminder_before_minutes),
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.config.interval_minutes, data?.config.grace_minutes,
      data?.config.reminder_before_minutes]);
  const policyError = validatePatrolPolicy(configForm);
  const exportCsv = () => {
    if (!data) return;
    downloadBlob(new Blob([patrolCsv(data)],
      { type: 'text/csv;charset=utf-8' }), 'patrol-board.csv');
  };

  return (
    <div>
      <PageHead
        title="Patrol Inspection"
        sub="2-hourly IST patrol on running machines only. Patrol checks never count in FPA first-pass KPIs."
        actions={(
          <>
            <button type="button" className="btn" onClick={exportCsv}
              disabled={!data}>
              <Icon name="download" size={15} /> CSV (loaded board)
            </button>
            {canConfigPatrol(user) && (
              <button type="button" className="btn"
                disabled={!data}
                onClick={() => {
                  if (data) {
                    setConfigForm({
                      interval_minutes:
                        String(data.config.interval_minutes),
                      grace_minutes: String(data.config.grace_minutes),
                      reminder_before_minutes: String(
                        data.config.reminder_before_minutes),
                    });
                  }
                  setConfigOpen(true);
                }}>
                <Icon name="settings" size={15} /> Policy
              </button>
            )}
          </>
        )}
      />
      {board.isLoading && <SkeletonRows />}
      {board.isError && (
        <ErrorState error={board.error}
          onRetry={() => board.refetch()} />
      )}
      {data && (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <div className="row-actions" style={{
              display: 'flex', gap: 18, flexWrap: 'wrap',
              alignItems: 'center',
            }}>
              <span><Icon name="clock" size={15} />{' '}
                {data.active_shift
                  ? `Active shift: ${data.active_shift.name}`
                  : 'No active shift — no patrol slots generated'}
              </span>
              <span>Due: <b>{data.due_count}</b></span>
              <span>Missed: <b>{data.missed_count}</b></span>
              <span>Compliance: <b>{complianceLabel(data)}</b></span>
              <span className="pill pill-muted">
                {data.config.interval_minutes} min interval,{' '}
                {data.config.grace_minutes} min grace, remind{' '}
                {data.config.reminder_before_minutes} min before close
                {data.config.is_demo ? ' (DEMO policy)' : ''}
              </span>
            </div>
            <p style={{ color: 'var(--muted)', fontSize: 12.5,
                        marginTop: 8 }}>
              {data.disclaimer} Mark a machine RUNNING to generate
              its due slots; idle/off machines generate nothing.
            </p>
          </div>
          {data.columns.length === 0 ? (
            <EmptyState icon="clock" title="No active shift"
              hint="Patrol slots are generated only inside a configured IST shift." />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Machine</th><th>Area</th><th>Running</th>
                    {data.columns.map((c) => (
                      <th key={c.window_start}>{c.label_ist} IST</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.machines.map((m) => (
                    <tr key={m.machine_id}>
                      <td><b>{m.machine_code}</b>
                        <div style={{ color: 'var(--muted)',
                                      fontSize: 12 }}>
                          {cleanMachineDisplayName(m.machine_name, m.machine_code).name}
                        </div>
                      </td>
                      <td>{m.area_code ?? '—'}</td>
                      <td>
                        {canRunPatrol(user) ? (
                          <select className="input"
                            aria-label={`Running status ${m.machine_code}`}
                            value={m.running_status === 'UNKNOWN'
                              ? 'IDLE' : m.running_status}
                            onChange={(e) => runningMut.mutate({
                              machineId: m.machine_id,
                              status: e.target.value as
                                Exclude<RunningStatus, 'UNKNOWN'>,
                            })}>
                            {m.running_status === 'UNKNOWN' && (
                              <option value="IDLE">
                                UNKNOWN (not running)
                              </option>
                            )}
                            {RUNNING_OPTIONS.map((s) => (
                              <option key={s} value={s}>{s}</option>
                            ))}
                          </select>
                        ) : (
                          <span className="pill pill-muted">
                            {m.running_status}
                          </span>
                        )}
                      </td>
                      {data.columns.map((c) => {
                        const slot = slotForWindow(m, c.window_start);
                        if (!slot) {
                          return <td key={c.window_start}>—</td>;
                        }
                        return (
                          <td key={c.window_start}>
                            <span className={slotPillClass(slot.status)}>
                              {SLOT_LABELS[slot.status]}
                            </span>
                            {slot.status === 'DUE'
                              && canRunPatrol(user) && (
                              <div style={{ marginTop: 6,
                                            display: 'flex', gap: 6 }}>
                                <button type="button"
                                  className="btn btn-sm btn-primary"
                                  disabled={startMut.isPending}
                                  onClick={() => startMut.mutate(slot)}>
                                  Start
                                </button>
                                {canSkipPatrol(user) && (
                                  <button type="button"
                                    className="btn btn-sm"
                                    onClick={() => setSkipFor(slot)}>
                                    Skip
                                  </button>
                                )}
                              </div>
                            )}
                            {slot.status === 'IN_PROGRESS'
                              && slot.inspection_id && (
                              <div style={{ marginTop: 6 }}>
                                <button type="button" className="btn btn-sm"
                                  aria-label={`Open patrol inspection for ${m.machine_code}`}
                                  onClick={() => navigate(`/inspections/${slot.inspection_id}`)}>
                                  Open patrol</button>
                              </div>
                            )}
                            {slot.status === 'SKIPPED'
                              && slot.skip_reason && (
                              <div style={{ color: 'var(--muted)',
                                            fontSize: 12,
                                            marginTop: 4 }}>
                                {slot.skip_reason}
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {skipFor && (
        <Modal title={`Skip patrol — ${skipFor.machine_code ?? ''} ${skipFor.window_label_ist} IST`}
          onClose={() => setSkipFor(null)}>
          <div className="field">
            <label htmlFor="patrol-skip-reason">Reason (required)</label>
            <textarea id="patrol-skip-reason" className="input"
              value={skipReason}
              onChange={(e) => setSkipReason(e.target.value)}
              placeholder="Machine breakdown / no production run" />
          </div>
          <div className="row-actions" style={{ marginTop: 14,
                                                display: 'flex',
                                                gap: 8 }}>
            <button type="button" className="btn btn-primary"
              disabled={!skipReason.trim() || skipMut.isPending}
              onClick={() => skipMut.mutate()}>
              Skip slot
            </button>
            <button type="button" className="btn"
              onClick={() => setSkipFor(null)}>Cancel</button>
          </div>
        </Modal>
      )}
      {configOpen && (
        <Modal title="Patrol policy (Quality Manager)"
          onClose={() => setConfigOpen(false)}>
          {(['interval_minutes', 'grace_minutes',
             'reminder_before_minutes'] as const).map((key) => (
            <div className="field" key={key}>
              <label htmlFor={`patrol-${key}`}>
                {key.replace(/_/g, ' ')}
              </label>
              <input id={`patrol-${key}`} className="input"
                type="number" min={0}
                value={configForm[key]}
                onChange={(e) => setConfigForm({
                  ...configForm, [key]: e.target.value })} />
            </div>
          ))}
          <p style={{ color: 'var(--muted)', fontSize: 12.5 }}>
            Saving the DEMO defaults (120 / 20 / 15) keeps the policy
            marked DEMO until Quality confirms official values.
          </p>
          <div className="row-actions" style={{ marginTop: 14,
                                                display: 'flex',
                                                gap: 8 }}>
            {policyError && <p className="small" role="alert">{policyError}</p>}
            <button type="button" className="btn btn-primary"
              disabled={configMut.isPending || !data || !!policyError}
              onClick={() => configMut.mutate()}>
              Save policy
            </button>
            <button type="button" className="btn"
              onClick={() => setConfigOpen(false)}>Cancel</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
