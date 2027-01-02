import { useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient }
  from '@tanstack/react-query';
import { api, downloadBlob } from '../api';
import { useAuth } from '../auth';
import {
  canCloseNcr, canManageNcr, canUpdateOwnCapa, canVerifyNcr,
} from '../permissions';
import {
  EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, TruncationBanner,
  errText, fmtDate, useDebouncedValue, useToast,
} from '../ui';
import {
  SEVERITIES, STAGES, STAGE_LABELS, addAction, advanceStage,
  canVerifyAction, closeNcr, completeAction, completionProofError,
  createNcr, disciplineNote, escalateSeverity, fetchAssignees,
  fetchNcr, fetchNcrs, fiveWhyError, fiveWhyPayload, ncrCsv, nextStage, putFiveWhys,
  recordEffectiveness, severityLabel, severityPillClass,
  validateCreateNcr, verifyAction,
  type ActionType, type CapaAction, type NcrRecord, type Severity,
} from '../ncr';
import { cleanMachineDisplayName, cleanPartDisplayName, formatRevisionLabel } from '../displayLabels';
import NcrDraftCard, { mergeDraftWhys } from '../ai/NcrDraftCard';
import RepeatDefectRadar, { appendLessonsToDraft }
  from '../ai/RepeatDefectRadar';
import { deepLinkId, useDeepLinkHighlight } from '../ai/aiApi';

interface MachineRow { id: string; code: string; name: string }
interface PartRow { id: string; part_number: string; name: string }

const STATUS_FILTERS = ['ALL', 'OPEN', 'CLOSED'] as const;

function newEventId(): string {
  return globalThis.crypto?.randomUUID?.()
    ?? `evt-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function NcrCapa() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  // ?id= deep link (radar / SCAR / Copilot evidence): open detail +
  // highlight the row; ALL filter so a closed similar NCR is visible.
  const deepLinkNcrId = searchParams.get('id')
    ? deepLinkId(searchParams, 'id') : null;
  const [status, setStatus] = useState<string>(
    deepLinkNcrId ? 'ALL' : 'OPEN');
  const [severity, setSeverity] = useState<string>('ALL');
  const [search, setSearch] = useState('');
  const prefillInspection = searchParams.get('inspection_id');
  const prefillQuarantine = searchParams.get('quarantine_id');
  const [creating, setCreating] = useState(
    !!(prefillInspection || prefillQuarantine) && canManageNcr(user));
  // Deep link (e.g. Supplier Reports SCAR row -> CAPA / 8D).
  const [detailId, setDetailId] = useState<string | null>(deepLinkNcrId);
  const [form, setForm] = useState({
    machine_id: '', part_id: '', severity: 'MAJOR' as Severity,
    problem_statement: searchParams.get('problem') ?? '',
    owner_id: '', due_date: '',
  });
  // Radar lessons / Copilot draft notes land here ONLY. This field
  // is local draft scratch — it is never sent with createNcr, so AI
  // text can never silently pollute the submitted problem_statement.
  // The human copies anything relevant into the problem themselves.
  const [lessonsDraft, setLessonsDraft] = useState('');
  const closeCreate = () => { setCreating(false); setLessonsDraft(''); };

  const debouncedSearch = useDebouncedValue(search.trim());
  const list = useQuery({
    queryKey: ['ncr', status, severity, debouncedSearch],
    queryFn: () => fetchNcrs({
      status: status === 'ALL' ? undefined : status,
      severity: severity === 'ALL' ? undefined : severity,
      q: debouncedSearch || undefined,
    }),
    placeholderData: keepPreviousData,
  });
  const detail = useQuery({
    queryKey: ['ncr-detail', detailId],
    queryFn: () => fetchNcr(detailId!),
    enabled: !!detailId,
  });
  const machines = useQuery({
    queryKey: ['ncr-machines'],
    queryFn: () => api<{ data: MachineRow[] }>(
      '/machines?page_size=200&is_active=true'),
    enabled: creating,
  });
  const parts = useQuery({
    queryKey: ['ncr-parts'],
    queryFn: () => api<{ data: PartRow[] }>('/parts?page_size=200'),
    enabled: creating || !!detailId,
  });
  const assignees = useQuery({
    queryKey: ['ncr-assignees'],
    queryFn: fetchAssignees,
    enabled: canManageNcr(user) && (creating || !!detailId),
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ncr'] });
    qc.invalidateQueries({ queryKey: ['ncr-detail'] });
  };
  const run = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: () => { invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const act = (fn: () => Promise<unknown>, ok: string) =>
    run.mutateAsync(fn).then(() => toast('success', ok)).catch(() => {});

  const create = useMutation({
    mutationFn: () => createNcr({
      client_event_id: newEventId(),
      inspection_id: prefillInspection,
      quarantine_id: prefillQuarantine,
      machine_id: form.machine_id || null,
      part_id: form.part_id || null,
      severity: form.severity,
      problem_statement: form.problem_statement.trim(),
      owner_id: form.owner_id || null,
      due_date: form.due_date || null,
    }),
    onSuccess: (r) => {
      toast('success', `${r.ncr_number} raised — `
        + disciplineNote(r.severity));
      closeCreate(); invalidate(); setDetailId(r.id);
    },
    onError: (e) => toast('error', errText(e)),
  });
  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    const errors = validateCreateNcr({
      ...form,
      // Linked inspection/hold prefills machine+part server-side.
      machine_id: form.machine_id
        || (prefillInspection || prefillQuarantine ? 'linked' : ''),
      part_id: form.part_id
        || (prefillInspection || prefillQuarantine ? 'linked' : ''),
    });
    const first = Object.values(errors)[0];
    if (first) { toast('error', first); return; }
    create.mutate();
  };
  const exportCsv = () => {
    const rows = list.data?.data ?? [];
    downloadBlob(new Blob(['\ufeff', ncrCsv(rows)],
      { type: 'text/csv;charset=utf-8' }), 'ncr-register.csv');
  };

  const summary = list.data?.summary;
  const rows = list.data?.data ?? [];
  useDeepLinkHighlight(
    !!deepLinkNcrId && rows.some((r) => r.id === deepLinkNcrId),
    [rows.length]);
  const d = detail.data;

  return (
    <>
      <PageHead title="NCR / 8D CAPA"
        sub="Minor = correction only · Major/Critical = full 8D + 5-Why + effectiveness gate"
        actions={(
          <>
            <button type="button" className="btn" onClick={exportCsv}>
              <Icon name="download" size={15} /> CSV export (loaded page)
            </button>
            {canManageNcr(user) && (
              <button type="button" className="btn btn-primary"
                onClick={() => { setForm({ machine_id: '', part_id: '', severity: 'MAJOR', problem_statement: '', owner_id: '', due_date: '' }); setLessonsDraft(''); setCreating(true); }}>
                <Icon name="plus" size={15} /> Raise NCR
              </button>)}
          </>)} />

      <div className="kpi-grid kpi-grid-5">
        {[
          ['Open NCRs', summary?.open_ncrs, 'clipboardList'],
          ['Major / Critical open', summary?.open_major_critical,
            'alertTriangle'],
          ['Minor open', summary?.open_minor, 'pencil'],
          ['Overdue CAPAs', summary?.overdue_capas, 'clock'],
          ['Avg closure days', summary?.avg_closure_days, 'checkCircle'],
        ].map(([label, value, icon]) => (
          <div className="kpi" key={label as string}>
            <div className="kpi-icon">
              <Icon name={icon as string} size={20} /></div>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value num">{value ?? '—'}</div>
          </div>
        ))}
      </div>

      <div className="toolbar">
        <div className="chip-row" role="group" aria-label="NCR status">
          {STATUS_FILTERS.map((s) => (
            <button type="button" key={s} aria-pressed={status === s}
              className={`chip ${status === s ? 'active' : ''}`}
              onClick={() => setStatus(s)}>
              {s === 'ALL' ? 'All' : s === 'OPEN' ? 'Open' : 'Closed'}
            </button>
          ))}
        </div>
        <div className="chip-row" role="group" aria-label="Severity">
          {['ALL', ...SEVERITIES].map((s) => (
            <button type="button" key={s} aria-pressed={severity === s}
              className={`chip ${severity === s ? 'active' : ''}`}
              onClick={() => setSeverity(s)}>
              {s === 'ALL' ? 'All severities' : severityLabel(s)}
            </button>
          ))}
        </div>
        <div className="search-box grow"
          style={{ maxWidth: 320, marginLeft: 'auto' }}>
          <input className="input" placeholder="Search NCR no, problem…"
            aria-label="Search NCRs" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>

      <TruncationBanner shown={rows.length} total={list.data?.total}
        label="NCRs" hint="CSV exports this loaded page only — filter to narrow." />
      {list.isLoading ? <SkeletonRows rows={6} />
        : list.isError ? <ErrorState error={list.error}
            onRetry={() => list.refetch()} />
        : rows.length === 0 ? (
          <EmptyState icon="clipboardList"
            title={(status !== 'ALL' || severity !== 'ALL' || search.trim())
              ? 'No NCRs match these filters' : 'No NCRs'}
            hint="Non-conformance reports for this filter appear here." />)
        : (
          <div className="table-wrap"><table style={{ minWidth: 1080 }}>
            <thead><tr>
              <th>NCR</th><th>Severity</th><th>Stage</th>
              <th>Machine / Part</th><th>Problem</th><th>Owner</th>
              <th>Effectiveness</th><th>Status</th>
              <th aria-label="Actions" />
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} data-deeplink-id={r.id}
                  className={r.id === deepLinkNcrId
                    ? 'ai-deeplink-highlight' : undefined}>
                  <td className="td-main mono">{r.ncr_number}
                    {r.hold_tag_no && (
                      <div className="td-sub mono">{r.hold_tag_no}</div>)}
                  </td>
                  <td><span className={`pill ${severityPillClass(r.severity)}`}>
                    <i className="pill-dot" />{severityLabel(r.severity)}
                    </span></td>
                  <td className="mono">{r.requires_full_8d
                    ? `${r.current_stage} · ${r.stage_label ?? ''}`
                    : 'Correction'}</td>
                  <td><span className="mono">{r.machine_code ?? '—'}</span>
                    <div className="td-sub mono">{r.part_number ?? '—'}
                      {r.revision_code
                        ? ` · ${formatRevisionLabel(r.revision_code)}` : ''}</div></td>
                  <td>{r.problem_statement}
                    {r.is_overdue && (
                      <span className="pill pill-warn"
                        style={{ marginLeft: 6 }}>
                        <i className="pill-dot" />Overdue</span>)}</td>
                  <td>{r.owner_name ?? '—'}
                    <div className="td-sub">{fmtDate(r.created_at)}</div></td>
                  <td className="mono">{r.requires_full_8d
                    ? r.effectiveness_status : 'Not required'}</td>
                  <td>{r.status}</td>
                  <td><div className="row-actions">
                    <button type="button" className="btn btn-sm"
                      aria-label={`Open ${r.ncr_number}`}
                      onClick={() => setDetailId(r.id)}>
                      {r.requires_full_8d ? '8D' : 'Correction'}
                    </button>
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {creating && (
        <Modal title="Raise NCR" onClose={closeCreate}>
          <form onSubmit={submitCreate}>
            {(prefillInspection || prefillQuarantine) && (
              <p className="small muted">Linked record — machine and part are taken from it and locked.</p>)}
            {(machines.isLoading || parts.isLoading || assignees.isLoading) && <SkeletonRows rows={2} />}
            {machines.isError && <ErrorState error={machines.error} onRetry={() => machines.refetch()} />}
            {parts.isError && <ErrorState error={parts.error} onRetry={() => parts.refetch()} />}
            {assignees.isError && <p className="small" role="alert">Assignees couldn’t load — owner defaults to you.</p>}
            <div className="form-grid">
              <div className="field"><label htmlFor="ncr-machine">Machine</label>
                <select id="ncr-machine" className="input"
                  disabled={!!(prefillInspection || prefillQuarantine)}
                  value={form.machine_id}
                  onChange={(e) => setForm({ ...form, machine_id: e.target.value })}>
                  <option value="">Select machine…</option>
                  {(machines.data?.data ?? []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.code} — {cleanMachineDisplayName(m.name, m.code).name}</option>))}
                </select></div>
              <div className="field"><label htmlFor="ncr-part">Part</label>
                <select id="ncr-part" className="input" value={form.part_id}
                  disabled={!!(prefillInspection || prefillQuarantine)}
                  onChange={(e) => setForm({ ...form, part_id: e.target.value })}>
                  <option value="">Select part…</option>
                  {(parts.data?.data ?? []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.part_number} — {cleanPartDisplayName(p.name).name}</option>))}
                </select></div>
              <div className="field"><label htmlFor="ncr-severity">Severity</label>
                <select id="ncr-severity" className="input"
                  value={form.severity}
                  onChange={(e) => setForm({
                    ...form, severity: e.target.value as Severity })}>
                  {SEVERITIES.map((s) => (
                    <option key={s} value={s}>{severityLabel(s)}</option>))}
                </select>
                <span className="hint">{disciplineNote(form.severity)}</span>
              </div>
              <div className="field"><label htmlFor="ncr-owner">Owner</label>
                <select id="ncr-owner" className="input" value={form.owner_id}
                  onChange={(e) => setForm({ ...form, owner_id: e.target.value })}>
                  <option value="">Me</option>
                  {(assignees.data?.data ?? []).map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.full_name} ({a.roles.join(', ')})</option>))}
                </select></div>
              <div className="field"><label htmlFor="ncr-due">Due date</label>
                <input id="ncr-due" className="input" type="date"
                  value={form.due_date}
                  onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
              </div>
              <div className="field full">
                <label htmlFor="ncr-problem">Problem statement</label>
                <textarea id="ncr-problem" className="input" maxLength={4000}
                  value={form.problem_statement}
                  onChange={(e) => setForm({
                    ...form, problem_statement: e.target.value })} />
                <RepeatDefectRadar
                  problemText={form.problem_statement}
                  machineId={form.machine_id || null}
                  partId={form.part_id || null}
                  onOpenDefect={(d) => {
                    // Same page: close raise modal, open the similar
                    // NCR detail, reflect ?id= in the URL.
                    closeCreate();
                    if (d.ncrId) {
                      setDetailId(d.ncrId);
                      setSearchParams({ id: d.ncrId });
                    }
                  }}
                  onCopyLessons={(lessons) => {
                    const next = appendLessonsToDraft(
                      lessonsDraft, lessons);
                    if (next === lessonsDraft) return false;
                    setLessonsDraft(next);
                    return true;
                  }} />
                <label htmlFor="ncr-lessons-draft"
                  style={{ marginTop: 10 }}>
                  Lessons draft (not submitted)
                </label>
                <textarea id="ncr-lessons-draft" className="input"
                  data-ai-draft-target rows={4}
                  placeholder="Radar lessons and Copilot draft notes land here. Nothing in this box is sent when you raise the NCR — copy anything relevant into the problem statement yourself."
                  value={lessonsDraft}
                  onChange={(e) => setLessonsDraft(e.target.value)} />
                <span className="hint">
                  Draft scratch only — never included in the raised NCR.
                </span>
              </div>
            </div>
            <div className="row-actions" style={{ marginTop: 16 }}>
              <button type="submit" className="btn btn-primary"
                disabled={create.isPending}>Raise NCR</button>
              <button type="button" className="btn"
                onClick={closeCreate}>Cancel</button>
            </div>
          </form>
        </Modal>
      )}

      {detailId && (
        <Modal title={d ? `${d.ncr_number} — ${severityLabel(d.severity)}`
          : 'NCR detail'} onClose={() => setDetailId(null)} wide>
          {detail.isLoading ? <SkeletonRows rows={4} />
            : detail.isError ? <ErrorState error={detail.error}
                onRetry={() => detail.refetch()} />
            : d ? (
              <NcrDetail record={d} userId={user?.id ?? null}
                manage={canManageNcr(user)}
                verify={canVerifyNcr(user)}
                close={canCloseNcr(user)}
                updateOwn={canUpdateOwnCapa(user)}
                assignees={assignees.data?.data ?? []}
                busy={run.isPending} act={act} />
            ) : null}
        </Modal>
      )}

      {d && <PrintSheet record={d} />}
    </>
  );
}

function NcrDetail({ record: d, userId, manage, verify, close,
  updateOwn, assignees, busy, act }: {
  record: NcrRecord; userId: string | null; manage: boolean;
  verify: boolean; close: boolean; updateOwn: boolean;
  assignees: { id: string; full_name: string; roles: string[] }[];
  busy: boolean;
  act: (fn: () => Promise<unknown>, ok: string) => void;
}) {
  const [containment, setContainment] = useState(
    d.containment_summary ?? '');
  const [preventive, setPreventive] = useState(
    d.preventive_summary ?? '');
  const [whys, setWhys] = useState<string[]>(() => {
    const rows = ['', '', '', '', ''];
    (d.five_whys ?? []).forEach((w) => { rows[w.level - 1] = w.answer; });
    return rows;
  });
  const [actionForm, setActionForm] = useState({
    action_type: (d.requires_full_8d ? 'CORRECTIVE'
      : 'CORRECTION') as ActionType,
    description: '', owner_id: '', due_date: '',
  });
  const [effNote, setEffNote] = useState('');
  const [capaType, setCapaType] = useState('ALL');
  // Copilot Insert-as-Draft target in the detail view: local draft
  // scratch, never saved with containment/preventive/5-Why.
  const [draftNotes, setDraftNotes] = useState('');
  // Completion proof form: CORRECTIVE needs note + photo upload
  // (multipart) before the backend accepts DONE — never a bare
  // one-click "Mark done" for it.
  const [completing, setCompleting] = useState<{
    action: CapaAction; note: string; photo: File | null;
  } | null>(null);
  useEffect(() => {
    setContainment(d.containment_summary ?? '');
    setPreventive(d.preventive_summary ?? '');
  }, [d.id, d.containment_summary, d.preventive_summary]);

  const open = d.status === 'OPEN';
  const next = nextStage(d);
  const stageIdx = STAGES.indexOf(
    d.current_stage as typeof STAGES[number]);

  return (
    <div>
      <p className="small muted" style={{ marginTop: 0 }}>
        {disciplineNote(d.severity)} · {d.machine_code ?? '—'} ·{' '}
        {d.part_number ?? '—'}
        {d.hold_tag_no ? ` · Hold ${d.hold_tag_no}` : ''}
        {d.inspection_number ? ` · ${d.inspection_number}` : ''}
        {' '}· Owner {d.owner_name ?? '—'} · {d.status}
      </p>
      <p><strong>Problem:</strong> {d.problem_statement}</p>
      <div className="row-actions" style={{ margin: '8px 0' }}>
        <button type="button" className="btn btn-sm"
          aria-label={`Print 8D for ${d.ncr_number}`}
          onClick={() => window.print()}>
          <Icon name="download" size={14} /> Print 8D</button>
      </div>

      {d.requires_full_8d && (
        <div className="chip-row" aria-label="8D stepper"
          style={{ flexWrap: 'wrap', margin: '12px 0' }}>
          {STAGES.map((s, i) => (
            <span key={s}
              className={`chip ${i === stageIdx ? 'active' : ''}`}
              aria-current={i === stageIdx ? 'step' : undefined}
              style={i < stageIdx ? { opacity: 0.75 } : undefined}>
              {s} {STAGE_LABELS[s]}{i < stageIdx ? ' (done)' : ''}
            </span>
          ))}
        </div>
      )}

      {open && manage && (
        <div className="form-grid">
          <div className="field full">
            <label htmlFor="ncr-containment">D3 containment summary</label>
            <textarea id="ncr-containment" className="input"
              maxLength={4000} value={containment}
              onChange={(e) => setContainment(e.target.value)} />
          </div>
          <div className="field full">
            <label htmlFor="ncr-preventive">
              D7 preventive note (CP/SOP update)</label>
            <textarea id="ncr-preventive" className="input"
              maxLength={4000} value={preventive}
              onChange={(e) => setPreventive(e.target.value)} />
          </div>
        </div>
      )}
      {open && manage && (
        <div className="row-actions" style={{ margin: '10px 0' }}>
          {d.requires_full_8d && next && (
            <button type="button" className="btn btn-primary"
              disabled={busy}
              onClick={() => act(() => advanceStage(d.id, next, {
                containment_summary: containment.trim() || null,
                preventive_summary: preventive.trim() || null,
                expected_version: d.version,
              }), `Advanced to ${next} ${STAGE_LABELS[next]}`)}>
              Advance to {next} {STAGE_LABELS[next]}
            </button>)}
          <button type="button" className="btn" disabled={busy}
            onClick={() => act(() => advanceStage(d.id, d.current_stage, {
              containment_summary: containment.trim() || null,
              preventive_summary: preventive.trim() || null,
              expected_version: d.version,
            }), 'D3 / D7 saved')}>
            Save D3 / D7</button>
          {d.severity !== 'CRITICAL' && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => act(() => escalateSeverity(d.id,
                d.severity === 'MINOR' ? 'MAJOR' : 'CRITICAL',
                'Escalated from web portal'), 'Severity escalated')}>
              Escalate to {d.severity === 'MINOR'
                ? 'Major' : 'Critical'}
            </button>)}
          <button type="button" className="btn"
            onClick={() => window.print()}>
            <Icon name="download" size={14} /> Print 8D
          </button>
        </div>
      )}

      {d.requires_full_8d && open && manage && (
        <NcrDraftCard ncrId={d.id} ncrNumber={d.ncr_number}
          onCopyToForm={(draftWhys) => {
            // Editable form fields only — never auto-saves; the QE
            // reviews/edits and presses Save 5-Why themselves. Human
            // rows are never erased: fill only empty rows.
            const merged = mergeDraftWhys(whys, draftWhys);
            setWhys(merged.rows);
            return { filled: merged.filled, skipped: merged.skipped };
          }} />
      )}

      {open && manage && (
        <div className="field full" style={{ marginTop: 12 }}>
          <label htmlFor="ncr-draft-notes">
            AI draft notes (not saved)
          </label>
          <textarea id="ncr-draft-notes" className="input" rows={3}
            data-ai-draft-target
            placeholder="Copilot Insert-as-Draft lands here. Nothing in this box is saved — copy anything relevant into containment, preventive or 5-Why yourself."
            value={draftNotes}
            onChange={(e) => setDraftNotes(e.target.value)} />
        </div>
      )}

      {d.requires_full_8d && (
        <>
          <h3>5-Why root cause (min 3)</h3>
          {whys.map((answer, i) => (
            <div className="field" key={i} style={{ marginBottom: 8 }}>
              <label htmlFor={`why-${i + 1}`}>Why {i + 1}?</label>
              <input id={`why-${i + 1}`} className="input"
                maxLength={4000} value={answer}
                disabled={!open || !manage}
                onChange={(e) => setWhys(whys.map(
                  (w, j) => (j === i ? e.target.value : w)))} />
            </div>
          ))}
          {open && manage && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => {
                const err = fiveWhyError(whys);
                if (err) { window.alert(err); return; }
                act(() => putFiveWhys(d.id, fiveWhyPayload(whys)),
                  '5-Why saved');
              }}>
              Save 5-Why
            </button>)}
        </>
      )}

      <h3>CAPA actions</h3>
      <div className="chip-row" role="group" aria-label="CAPA type filter">
        {['ALL', 'CONTAINMENT', 'CORRECTION', 'CORRECTIVE', 'PREVENTIVE'].map((t) => (
          <button type="button" key={t} aria-pressed={capaType === t}
            className={`chip ${capaType === t ? 'active' : ''}`}
            onClick={() => setCapaType(t)}>{t === 'ALL' ? 'All types' : t}</button>
        ))}
      </div>
      {(d.actions ?? []).length === 0
        ? <p className="small muted">No actions yet.</p>
        : (
          <div className="table-wrap"><table style={{ minWidth: 760 }}>
            <thead><tr><th>Type</th><th>Action</th><th>Owner</th>
              <th>Due</th><th>Status</th><th aria-label="Actions" /></tr>
            </thead>
            <tbody>
              {(d.actions ?? []).filter((a) => capaType === 'ALL' || a.action_type === capaType).map((a) => (
                <tr key={a.id}>
                  <td className="mono">{a.action_type}</td>
                  <td>{a.description}
                    {a.evidence_photo_key && (
                      <div className="td-sub mono">
                        Photo proof · {a.evidence_sha256?.slice(0, 12)}…
                      </div>)}
                    {a.completion_note && (
                      <div className="td-sub">{a.completion_note}</div>)}
                  </td>
                  <td>{a.owner_name ?? '—'}</td>
                  <td className="mono">{a.due_date ?? '—'}
                    {a.is_overdue && (
                      <span className="pill pill-warn"
                        style={{ marginLeft: 6 }}>
                        <i className="pill-dot" />Overdue</span>)}</td>
                  <td>{a.status}
                    {a.verified_by_name && (
                      <div className="td-sub">
                        by {a.verified_by_name}</div>)}</td>
                  <td><div className="row-actions">
                    {open && updateOwn && a.owner_id === userId
                      && a.status !== 'DONE'
                      && a.status !== 'VERIFIED' && (
                      <button type="button" className="btn btn-sm"
                        disabled={busy}
                        onClick={() => setCompleting({
                          action: a, note: '', photo: null })}>
                        Mark done</button>)}
                    {open && canVerifyAction(userId, a, verify) && (
                      <>
                        <button type="button"
                          className="btn btn-sm btn-primary"
                          disabled={busy}
                          onClick={() => act(() => verifyAction(
                            a.id, 'VERIFIED'), 'Action verified')}>
                          Verify</button>
                        <button type="button" className="btn btn-sm"
                          disabled={busy}
                          onClick={() => act(() => verifyAction(
                            a.id, 'REJECTED', 'Rejected on web'),
                          'Sent back to owner')}>
                          Reject</button>
                      </>)}
                    {open && verify && a.status === 'DONE'
                      && a.owner_id === userId && (
                      <span className="small muted">
                        Four-eyes: another QE/QM verifies</span>)}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

      {open && completing && (() => {
        const corrective =
          completing.action.action_type === 'CORRECTIVE';
        const proofError = completionProofError(
          completing.action, completing.note, completing.photo);
        return (
          <form style={{ marginTop: 12 }} onSubmit={(e) => {
            e.preventDefault();
            if (proofError) return;
            act(() => completeAction(completing.action.id,
              completing.note, completing.photo)
              .then((r) => { setCompleting(null); return r; }),
            'Marked done');
          }}>
            <h4 style={{ margin: '0 0 8px' }}>
              Complete {completing.action.action_type} action
            </h4>
            <p className="small muted" style={{ marginTop: 0 }}>
              {completing.action.description}
              {corrective
                ? ' — corrective actions require a completion '
                  + 'note AND a photo proof before they can be '
                  + 'marked done.'
                : ' — note and photo proof are optional.'}
            </p>
            <div className="form-grid">
              <div className="field full">
                <label htmlFor="capa-completion-note">
                  Completion note{corrective ? ' *' : ''}</label>
                <textarea id="capa-completion-note" className="input"
                  maxLength={4000} value={completing.note}
                  placeholder="What was done, and how was it checked?"
                  onChange={(e) => setCompleting({
                    ...completing, note: e.target.value })} />
              </div>
              <div className="field full">
                <label htmlFor="capa-completion-photo">
                  Photo proof{corrective ? ' *' : ''}{' '}
                  (JPEG/PNG/WebP, max 10 MB)</label>
                <input id="capa-completion-photo" className="input"
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => setCompleting({
                    ...completing,
                    photo: e.target.files?.[0] ?? null })} />
              </div>
            </div>
            {proofError && (completing.note || completing.photo) && (
              <p className="small" role="alert">{proofError}</p>)}
            <div className="row-actions" style={{ marginTop: 10 }}>
              <button type="submit" className="btn btn-primary"
                disabled={busy || !!proofError}>
                Mark done</button>
              <button type="button" className="btn"
                onClick={() => setCompleting(null)}>Cancel</button>
            </div>
          </form>
        );
      })()}

      {open && manage && (
        <form style={{ marginTop: 12 }} onSubmit={(e) => {
          e.preventDefault();
          if (!actionForm.description.trim()) return;
          // Clear only on success — a failed add must keep the text.
          act(() => addAction(d.id, {
            action_type: actionForm.action_type,
            description: actionForm.description.trim(),
            owner_id: actionForm.owner_id || null,
            due_date: actionForm.due_date || null,
          }).then((r) => {
            setActionForm((f) => ({ ...f, description: '', due_date: '' }));
            return r;
          }), 'Action added');
        }}>
          <div className="form-grid">
            <div className="field"><label htmlFor="capa-type">Type</label>
              <select id="capa-type" className="input"
                value={actionForm.action_type}
                onChange={(e) => setActionForm({
                  ...actionForm,
                  action_type: e.target.value as ActionType })}>
                {(['CONTAINMENT', 'CORRECTION', 'CORRECTIVE',
                  'PREVENTIVE'] as ActionType[]).map((t) => (
                  <option key={t} value={t}>{t}</option>))}
              </select></div>
            <div className="field"><label htmlFor="capa-owner">Owner</label>
              <select id="capa-owner" className="input"
                value={actionForm.owner_id}
                onChange={(e) => setActionForm({
                  ...actionForm, owner_id: e.target.value })}>
                <option value="">Me</option>
                {assignees.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.full_name} ({a.roles.join(', ')})</option>))}
              </select></div>
            <div className="field"><label htmlFor="capa-due">Due</label>
              <input id="capa-due" className="input" type="date"
                value={actionForm.due_date}
                onChange={(e) => setActionForm({
                  ...actionForm, due_date: e.target.value })} /></div>
            <div className="field full">
              <label htmlFor="capa-desc">Description</label>
              <input id="capa-desc" className="input" maxLength={4000}
                value={actionForm.description}
                onChange={(e) => setActionForm({
                  ...actionForm, description: e.target.value })} />
            </div>
          </div>
          <button type="submit" className="btn" disabled={busy}
            style={{ marginTop: 10 }}>
            <Icon name="plus" size={14} /> Add action</button>
        </form>
      )}

      {d.requires_full_8d && (
        <>
          <h3>Effectiveness check — {d.effectiveness_status}</h3>
          {d.effectiveness_note && (
            <p className="small">{d.effectiveness_note}
              {d.effectiveness_checked_by_name
                ? ` — ${d.effectiveness_checked_by_name}` : ''}</p>)}
          {open && verify && d.owner_id !== userId && (
            <div className="row-actions">
              <input className="input" style={{ flex: 1 }}
                aria-label="Effectiveness note" maxLength={4000}
                placeholder="Evidence: shifts / qty checked, result…"
                value={effNote}
                onChange={(e) => setEffNote(e.target.value)} />
              <button type="button" className="btn btn-primary"
                disabled={busy || !effNote.trim()}
                onClick={() => act(() => recordEffectiveness(
                  d.id, 'PASS', effNote), 'Effectiveness PASS')}>
                Pass</button>
              <button type="button" className="btn"
                disabled={busy || !effNote.trim()}
                onClick={() => act(() => recordEffectiveness(
                  d.id, 'FAIL', effNote),
                'Effectiveness FAIL — back to D5')}>
                Fail</button>
            </div>)}
          {open && verify && d.owner_id === userId && (
            <p className="small muted">
              Four-eyes: another QE/QM records effectiveness.</p>)}
        </>
      )}

      <h3>Closure</h3>
      {(d.close_blockers ?? []).length > 0 ? (
        <ul className="small">
          {(d.close_blockers ?? []).map((b) => <li key={b}>{b}</li>)}
        </ul>
      ) : <p className="small">All severity gates met.</p>}
      {open && close && (
        <button type="button" className="btn btn-primary"
          disabled={busy || !d.can_close}
          onClick={() => act(() => closeNcr(d.id), 'NCR closed')}>
          Close {d.ncr_number} (QM sign-off)
        </button>)}
      {open && !close && (
        <p className="small muted">
          Closure is Quality Manager sign-off only.</p>)}
      {!open && (
        <p className="small muted">Closed by {d.closed_by_name ?? '—'}
          {d.closed_at ? ` · ${fmtDate(d.closed_at)}` : ''}
          {d.closure_note ? ` · ${d.closure_note}` : ''}</p>)}
    </div>
  );
}

function PrintSheet({ record: d }: { record: NcrRecord }) {
  return (
    <div className="print-sheet" aria-hidden="true">
      <h1>{d.ncr_number} — 8D Report ({severityLabel(d.severity)})</h1>
      <p>{disciplineNote(d.severity)}</p>
      <table><tbody>
        <tr><th>Machine / Part</th>
          <td>{d.machine_code ?? '—'} / {d.part_number ?? '—'}
            {d.revision_code ? ` ${formatRevisionLabel(d.revision_code)}` : ''}</td>
          <th>Status / Stage</th>
          <td>{d.status} / {d.current_stage} {d.stage_label ?? ''}</td></tr>
        <tr><th>Problem (D2)</th><td colSpan={3}>{d.problem_statement}</td></tr>
        <tr><th>Containment (D3)</th>
          <td colSpan={3}>{d.containment_summary ?? '—'}
            {d.hold_tag_no ? ` Hold ${d.hold_tag_no}` : ''}</td></tr>
        <tr><th>Preventive (D7)</th>
          <td colSpan={3}>{d.preventive_summary ?? '—'}</td></tr>
        <tr><th>Effectiveness (D6)</th>
          <td colSpan={3}>{d.effectiveness_status}
            {d.effectiveness_note ? ` — ${d.effectiveness_note}` : ''}
          </td></tr>
      </tbody></table>
      <h2>5-Why (D4)</h2>
      <table><tbody>
        {(d.five_whys ?? []).map((w) => (
          <tr key={w.id}><th>Why {w.level}</th><td>{w.answer}
            {w.is_root_cause ? ' (root cause)' : ''}</td></tr>))}
      </tbody></table>
      <h2>CAPA actions (D5)</h2>
      <table><thead><tr><th>Type</th><th>Action</th><th>Owner</th>
        <th>Due</th><th>Status</th></tr></thead>
        <tbody>
          {(d.actions ?? []).map((a) => (
            <tr key={a.id}><td>{a.action_type}</td>
              <td>{a.description}</td><td>{a.owner_name ?? '—'}</td>
              <td>{a.due_date ?? '—'}</td><td>{a.status}</td></tr>))}
        </tbody></table>
      <p>Owner {d.owner_name ?? '—'} · Closed by{' '}
        {d.closed_by_name ?? '—'} {d.closed_at ?? ''}</p>
    </div>
  );
}
