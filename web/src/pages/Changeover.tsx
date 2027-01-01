import { useState, type ChangeEvent } from 'react';
import {
  keepPreviousData, useMutation, useQuery, useQueryClient,
} from '@tanstack/react-query';
import { api } from '../api';
import { cleanMachineDisplayName } from '../displayLabels';
import { useAuth } from '../auth';
import {
  canClearChangeover, canCreateChangeover,
} from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, TruncationBanner,
  errText, fmtDate, useToast,
} from '../ui';
import {
  CHECK_LABELS, MANDATORY_CHECKS, blockerLabel, blockChangeover,
  clearChangeover, createChangeover, fetchChangeovers, patchChecks,
  statusPillClass, unblockChangeover, uploadChangeoverPhoto,
  verifyBarcode,
  type ChangeoverRecord, type CheckKey, type PhotoKind,
} from '../changeover';

// Changeover Clearance register (Phase 4): old part to new part line
// verification. Anti-mix barcode guard, 5 mandatory checks,
// EMPTY_LINE + NEW_LABEL proof photos, four-eyes QE/QM clear.
// Clearing raises an FPA requirement — it never approves first piece.

interface MachineRow { id: string; code: string; name: string }
interface PartRow {
  id: string; part_number: string; name: string;
  revisions?: { id: string; revision_code: string }[];
}

const PHOTO_KINDS: PhotoKind[] = [
  'EMPTY_LINE', 'NEW_LABEL', 'TOOL_SETUP',
];
const STATUS_FILTERS = ['ALL', 'DRAFT', 'LINE_CLEARED',
  'SETUP_VERIFIED', 'CLEARED', 'BLOCKED', 'CANCELLED'] as const;

function newEventId(): string {
  return globalThis.crypto?.randomUUID?.()
    ?? `evt-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function Changeover() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [status, setStatus] = useState<string>('ALL');
  const [creating, setCreating] = useState(false);
  const [detail, setDetail] = useState<ChangeoverRecord | null>(null);
  const [barcode, setBarcode] = useState('');
  const [blockReason, setBlockReason] = useState('');
  const [form, setForm] = useState({
    machine_id: '', from_part_id: '', from_part_rev_id: '',
    to_part_id: '', to_part_rev_id: '',
  });

  const list = useQuery({
    queryKey: ['changeovers', status],
    queryFn: () => fetchChangeovers({
      status: status === 'ALL' ? undefined : status,
    }),
    placeholderData: keepPreviousData,
    refetchInterval: 30000,
  });
  const machines = useQuery({
    queryKey: ['changeover-machines'],
    queryFn: () => api<{ data: MachineRow[] }>(
      '/machines?page_size=200&is_active=true'),
    enabled: creating,
  });
  const parts = useQuery({
    queryKey: ['changeover-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200'),
    enabled: creating,
  });
  const invalidate = () => qc.invalidateQueries(
    { queryKey: ['changeovers'] });
  const refreshDetail = (record: ChangeoverRecord) => {
    setDetail(record); invalidate();
  };

  const createMut = useMutation({
    mutationFn: () => createChangeover({
      client_event_id: newEventId(),
      machine_id: form.machine_id,
      from_part_id: form.from_part_id || null,
      from_part_rev_id: form.from_part_rev_id || null,
      to_part_id: form.to_part_id,
      to_part_rev_id: form.to_part_rev_id,
    }),
    onSuccess: (record) => {
      setCreating(false); refreshDetail(record);
      toast('success', `${record.clearance_number} started`);
    },
    onError: (e) => toast('error', errText(e)),
  });
  const barcodeMut = useMutation({
    mutationFn: () => verifyBarcode(detail!.id, barcode.trim()),
    onSuccess: (record) => {
      refreshDetail(record); setBarcode('');
      toast('success', 'New-part barcode verified');
    },
    onError: (e) => toast('error', errText(e)),
  });
  const checksMut = useMutation({
    mutationFn: (checks: Partial<Record<CheckKey, boolean>>) =>
      patchChecks(detail!.id, checks),
    onSuccess: refreshDetail,
    onError: (e) => toast('error', errText(e)),
  });
  const photoMut = useMutation({
    mutationFn: (v: { kind: PhotoKind; file: File }) =>
      uploadChangeoverPhoto(detail!.id, v.kind, v.file),
    onSuccess: (record) => {
      refreshDetail(record); toast('success', 'Proof photo uploaded');
    },
    onError: (e) => toast('error', errText(e)),
  });
  const clearMut = useMutation({
    mutationFn: () => clearChangeover(detail!.id),
    onSuccess: (record) => {
      refreshDetail(record);
      toast('success',
        `${record.clearance_number} cleared — FPA required before release`);
    },
    onError: (e) => toast('error', errText(e)),
  });
  const unblockMut = useMutation({
    mutationFn: () => unblockChangeover(detail!.id),
    onSuccess: (record) => {
      refreshDetail(record); toast('success', 'Changeover unblocked');
    },
    onError: (e) => toast('error', errText(e)),
  });
  const blockMut = useMutation({
    mutationFn: () => blockChangeover(detail!.id, blockReason.trim()),
    onSuccess: (record) => {
      refreshDetail(record); setBlockReason('');
      toast('success', 'Changeover blocked');
    },
    onError: (e) => toast('error', errText(e)),
  });

  const partOptions = parts.data?.data ?? [];
  const revisionsOf = (partId: string) =>
    partOptions.find((p) => p.id === partId)?.revisions ?? [];
  const onPhoto = (kind: PhotoKind) =>
    (e: ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (file) photoMut.mutate({ kind, file });
      e.target.value = '';
    };
  const isRequester = !!detail && !!user
    && detail.requested_by === user.id;

  return (
    <div>
      <PageHead
        title="Changeover Clearance"
        sub="Old part to new part line verification: barcode guard, 5 checks, proof photos, four-eyes sign-off."
        actions={canCreateChangeover(user) ? (
          <button type="button" className="btn btn-primary"
            onClick={() => { setForm({ machine_id: '', from_part_id: '', from_part_rev_id: '', to_part_id: '', to_part_rev_id: '' }); setCreating(true); }}>
            <Icon name="plus" size={15} /> Start changeover
          </button>
        ) : undefined}
      />
      <div className="row-actions" style={{
        display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 14,
      }}>
        {STATUS_FILTERS.map((s) => (
          <button key={s} type="button" aria-pressed={status === s}
            className={`btn btn-sm${status === s ? ' btn-primary' : ''}`}
            onClick={() => setStatus(s)}>
            {s.replace(/_/g, ' ')}
          </button>
        ))}
        {list.data && (
          <span className="pill pill-warn" style={{ marginLeft: 8 }}>
            Open {list.data.summary.open} · Blocked{' '}
            {list.data.summary.blocked}
          </span>
        )}
      </div>
      {list.isLoading && <SkeletonRows />}
      {list.isError && (
        <ErrorState error={list.error}
          onRetry={() => list.refetch()} />
      )}
      <TruncationBanner shown={list.data?.data.length}
        total={list.data?.total} label="changeovers"
        hint="Filter by status to narrow the register." />
      {list.data && list.data.data.length === 0 && (
        <EmptyState icon="shield"
          title={status === 'ALL' ? 'No changeovers'
            : `No ${status.replace(/_/g, ' ').toLowerCase()} changeovers`}
          hint={status === 'ALL'
            ? 'Start a clearance when a machine switches part.'
            : 'No clearance matches this status filter.'} />
      )}
      {list.data && list.data.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Clearance</th><th>Machine</th><th>Old part</th>
                <th>New part</th><th>Status</th><th>Barcode</th>
                <th>Started</th><th />
              </tr>
            </thead>
            <tbody>
              {list.data.data.map((r) => (
                <tr key={r.id}>
                  <td><b>{r.clearance_number}</b></td>
                  <td>{r.machine_code ?? '—'}</td>
                  <td>{r.from_part_number ?? '—'}
                    {r.from_revision_code
                      ? ` (${r.from_revision_code})` : ''}</td>
                  <td>{r.to_part_number ?? '—'}
                    {r.to_revision_code
                      ? ` (${r.to_revision_code})` : ''}</td>
                  <td><span className={statusPillClass(r.status)}>
                    {r.status.replace(/_/g, ' ')}</span></td>
                  <td>{r.barcode_match_ok
                    ? <span className="pill pill-ok">Verified</span>
                    : <span className="pill pill-muted">Pending</span>}
                  </td>
                  <td>{fmtDate(r.created_at)}</td>
                  <td>
                    <button type="button" className="btn btn-sm"
                      aria-label={`Open changeover ${r.clearance_number}`}
                      onClick={() => { setDetail(r); setBarcode(''); setBlockReason(''); }}>
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <Modal title="Start changeover clearance"
          onClose={() => setCreating(false)}>
          {(machines.isLoading || parts.isLoading) && <SkeletonRows rows={2} />}
          {machines.isError && <ErrorState error={machines.error} onRetry={() => machines.refetch()} />}
          {parts.isError && <ErrorState error={parts.error} onRetry={() => parts.refetch()} />}
          <div className="field">
            <label htmlFor="co-machine">Machine</label>
            <select id="co-machine" className="input"
              value={form.machine_id}
              onChange={(e) => setForm({
                ...form, machine_id: e.target.value })}>
              <option value="">Select machine</option>
              {(machines.data?.data ?? []).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.code} — {cleanMachineDisplayName(m.name, m.code).name}
                </option>
              ))}
            </select>
          </div>
          {(['from', 'to'] as const).map((side) => (
            <div key={side} style={{ display: 'grid',
                                     gridTemplateColumns: 'repeat(2,minmax(0,1fr))',
                                     gap: 10 }}>
              <div className="field">
                <label htmlFor={`co-${side}-part`}>
                  {side === 'from' ? 'Old part' : 'New part'}
                </label>
                <select id={`co-${side}-part`} className="input"
                  value={form[`${side}_part_id`]}
                  onChange={(e) => setForm({
                    ...form,
                    [`${side}_part_id`]: e.target.value,
                    [`${side}_part_rev_id`]: '',
                  })}>
                  <option value="">Select part</option>
                  {partOptions.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.part_number}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor={`co-${side}-rev`}>Revision</label>
                <select id={`co-${side}-rev`} className="input"
                  value={form[`${side}_part_rev_id`]}
                  onChange={(e) => setForm({
                    ...form,
                    [`${side}_part_rev_id`]: e.target.value,
                  })}>
                  <option value="">Select revision</option>
                  {revisionsOf(form[`${side}_part_id`]).map((rev) => (
                    <option key={rev.id} value={rev.id}>
                      {rev.revision_code}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ))}
          <div className="row-actions" style={{ marginTop: 14,
                                                display: 'flex',
                                                gap: 8 }}>
            <button type="button" className="btn btn-primary"
              disabled={!form.machine_id || !form.to_part_id
                || !form.to_part_rev_id || createMut.isPending
                || machines.isLoading || parts.isLoading}
              onClick={() => createMut.mutate()}>
              Start clearance
            </button>
            <button type="button" className="btn"
              onClick={() => setCreating(false)}>Cancel</button>
          </div>
        </Modal>
      )}

      {detail && (
        <Modal wide
          title={`${detail.clearance_number} — ${detail.machine_code ?? ''}`}
          onClose={() => setDetail(null)}>
          <div style={{ display: 'grid',
                        gridTemplateColumns: 'repeat(2,minmax(0,1fr))', gap: 12,
                        marginBottom: 14 }}>
            <div className="card">
              <b>Old part</b>
              <div>{detail.from_part_number ?? '—'}
                {detail.from_revision_code
                  ? ` (${detail.from_revision_code})` : ''}</div>
            </div>
            <div className="card">
              <b>New part</b>
              <div>{detail.to_part_number ?? '—'}
                {detail.to_revision_code
                  ? ` (${detail.to_revision_code})` : ''}</div>
            </div>
          </div>
          <p>
            <span className={statusPillClass(detail.status)}>
              {detail.status.replace(/_/g, ' ')}
            </span>{' '}
            {detail.fpa_requirement_id && (
              <span className="pill pill-warn">
                FPA requirement raised
              </span>
            )}
            {detail.block_reason && (
              <span className="pill pill-ng">
                Blocked: {detail.block_reason}
              </span>
            )}
          </p>

          {detail.is_open && detail.status !== 'BLOCKED' && canCreateChangeover(user) && (
            <>
              <h3>1. Scan new-part barcode</h3>
              <p style={{ color: 'var(--muted)', fontSize: 12.5 }}>
                Label format PART_NUMBER|REVISION_CODE. Old-part,
                duplicate, unregistered and wrong-revision barcodes
                are rejected and audited.
              </p>
              <div style={{ display: 'flex', gap: 8 }}>
                <input className="input" value={barcode}
                  aria-label="New part barcode"
                  placeholder={`${detail.to_part_number ?? 'PART'}|${detail.to_revision_code ?? 'REV'}`}
                  onChange={(e) => setBarcode(e.target.value)} />
                <button type="button" className="btn btn-primary"
                  disabled={!barcode.trim() || barcodeMut.isPending}
                  onClick={() => barcodeMut.mutate()}>
                  Verify
                </button>
              </div>
              {detail.barcode_match_ok && (
                <p className="pill pill-ok" style={{ marginTop: 8 }}>
                  Barcode verified: {detail.scanned_new_barcode}
                </p>
              )}

              <h3 style={{ marginTop: 18 }}>2. Mandatory checks</h3>
              {MANDATORY_CHECKS.map((key) => (
                <label key={key} style={{ display: 'flex', gap: 8,
                                          alignItems: 'center',
                                          padding: '6px 0' }}>
                  <input type="checkbox" checked={detail.checks[key]}
                    onChange={(e) => checksMut.mutate({
                      [key]: e.target.checked })} />
                  {CHECK_LABELS[key]}
                </label>
              ))}

              <h3 style={{ marginTop: 18 }}>3. Proof photos</h3>
              <div style={{ display: 'flex', gap: 14,
                            flexWrap: 'wrap' }}>
                {PHOTO_KINDS.map((kind) => {
                  const count = detail.photos.filter(
                    (p) => p.photo_kind === kind).length;
                  return (
                    <label key={kind} className="btn">
                      <Icon name="camera" size={15} />
                      {kind.replace(/_/g, ' ')}
                      {count ? ` (${count})` : ''}
                      <input type="file" accept="image/*"
                        style={{ display: 'none' }}
                        onChange={onPhoto(kind)} />
                    </label>
                  );
                })}
              </div>
            </>
          )}

          {detail.status === 'BLOCKED' && (
            <p className="banner banner-warn" role="alert">
              Blocked — barcode, checks and photos are locked until a
              QE/QM unblocks this clearance.</p>)}
          {detail.is_open && (
            <>
              <h3 style={{ marginTop: 18 }}>4. Four-eyes sign-off</h3>
              {detail.clear_blockers.length > 0 ? (
                <p style={{ color: 'var(--muted)', fontSize: 13 }}>
                  Still needed:{' '}
                  {detail.clear_blockers.map(blockerLabel).join(', ')}
                </p>
              ) : (
                <p style={{ color: 'var(--muted)', fontSize: 13 }}>
                  All gates met. A QE/QM other than the requester
                  must clear.
                </p>
              )}
              {canClearChangeover(user) && (
                <div style={{ display: 'flex', gap: 8,
                              flexWrap: 'wrap', alignItems: 'center' }}>
                  <button type="button" className="btn btn-ok"
                    disabled={!detail.can_clear || isRequester
                      || clearMut.isPending}
                    title={isRequester
                      ? 'Four-eyes: requester cannot clear'
                      : undefined}
                    onClick={() => clearMut.mutate()}>
                    <Icon name="check" size={15} /> Clear setup
                  </button>
                  {detail.status === 'BLOCKED' && (
                    <button type="button" className="btn"
                      disabled={unblockMut.isPending}
                      onClick={() => unblockMut.mutate()}>
                      Unblock
                    </button>
                  )}
                  <input className="input" style={{ maxWidth: 260 }}
                    value={blockReason}
                    aria-label="Block reason"
                    placeholder="Block reason"
                    onChange={(e) => setBlockReason(e.target.value)} />
                  <button type="button" className="btn btn-ng"
                    disabled={!blockReason.trim() || blockMut.isPending}
                    onClick={() => blockMut.mutate()}>
                    Block line
                  </button>
                </div>
              )}
              {!canClearChangeover(user) && (
                <p style={{ color: 'var(--muted)', fontSize: 13 }}>
                  Inspector/Admin cannot clear — QE/QM sign-off
                  required.
                </p>
              )}
            </>
          )}
        </Modal>
      )}
    </div>
  );
}
