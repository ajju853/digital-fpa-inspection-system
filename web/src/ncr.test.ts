import { describe, expect, it, vi } from 'vitest';
import pageSrc from './pages/NcrCapa.tsx?raw';

vi.mock('./api', () => ({ api: vi.fn(), qs: () => '' }));

import { api } from './api';
import {
  canVerifyAction, completeAction, completionProofError, csvCell,
  disciplineNote, ncrCsv, nextStage, severityLabel,
  severityPillClass, validateCreateNcr, type NcrRecord,
} from './ncr';
import {
  canCloseNcr, canManageNcr, canUpdateOwnCapa, canVerifyNcr,
  canViewNcr,
} from './permissions';
import type { User } from './types';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null,
  employee_id: null, is_active: true, must_change_password: false,
  roles, permissions,
});

describe('ncr severity discipline', () => {
  it('minor is correction-only, major/critical full 8D', () => {
    expect(disciplineNote('MINOR')).toContain('no full 8D');
    expect(disciplineNote('MAJOR')).toContain('full 8D');
    expect(disciplineNote('CRITICAL')).toContain('effectiveness PASS');
    expect(severityLabel('CRITICAL')).toBe('Critical');
    expect(severityPillClass('CRITICAL')).toBe('pill-ng');
    expect(severityPillClass('MAJOR')).toBe('pill-warn');
    expect(severityPillClass('MINOR')).toBe('pill-muted');
  });

  it('stage advance is one step, D8 is last', () => {
    expect(nextStage({ current_stage: 'D1' })).toBe('D2');
    expect(nextStage({ current_stage: 'D7' })).toBe('D8');
    expect(nextStage({ current_stage: 'D8' })).toBeNull();
  });

  it('create validation', () => {
    expect(validateCreateNcr({
      machine_id: 'm', part_id: 'p', severity: 'MINOR',
      problem_statement: 'x',
    })).toEqual({});
    expect(validateCreateNcr({ severity: 'LOW' }).severity)
      .toContain('Minor, Major or Critical');
    expect(validateCreateNcr({
      machine_id: 'm', part_id: 'p', severity: 'MAJOR',
      problem_statement: ' ',
    }).problem_statement).toContain('required');
  });

  it('four-eyes: owner never verifies own action', () => {
    const action = { owner_id: 'u1', status: 'DONE' as const };
    expect(canVerifyAction('u1', action, true)).toBe(false);
    expect(canVerifyAction('u2', action, true)).toBe(true);
    expect(canVerifyAction('u2', action, false)).toBe(false);
    expect(canVerifyAction('u2',
      { owner_id: 'u1', status: 'OPEN' as const }, true)).toBe(false);
  });
});

describe('ncr RBAC mirror', () => {
  const inspector = mk(['INSPECTOR'],
    ['ncr:read', 'ncr:update_own']);
  const qe = mk(['QUALITY_ENGINEER'],
    ['ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify']);
  const qm = mk(['QUALITY_MANAGER'],
    ['ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify',
     'ncr:close']);
  const admin = mk(['ADMINISTRATOR'], ['ncr:read']);

  it('admin view-only, inspector cannot verify/close, QM closes', () => {
    expect(canViewNcr(admin)).toBe(true);
    expect(canManageNcr(admin)).toBe(false);
    expect(canVerifyNcr(admin)).toBe(false);
    expect(canCloseNcr(admin)).toBe(false);
    expect(canUpdateOwnCapa(inspector)).toBe(true);
    expect(canVerifyNcr(inspector)).toBe(false);
    expect(canCloseNcr(inspector)).toBe(false);
    expect(canManageNcr(qe)).toBe(true);
    expect(canVerifyNcr(qe)).toBe(true);
    expect(canCloseNcr(qe)).toBe(false);
    expect(canCloseNcr(qm)).toBe(true);
    // Stray grants on a pure Admin still never verify/close.
    const stray = mk(['ADMINISTRATOR'],
      ['ncr:read', 'ncr:verify', 'ncr:close']);
    expect(canVerifyNcr(stray)).toBe(false);
    expect(canCloseNcr(stray)).toBe(false);
  });
});

describe('CORRECTIVE completion proof (note + photo multipart)', () => {
  const corrective = {
    action_type: 'CORRECTIVE' as const,
    completion_note: null, evidence_photo_key: null,
  };
  const photo = new File(['jpeg-bytes'], 'proof.jpg',
    { type: 'image/jpeg' });

  it('requires BOTH note and photo for CORRECTIVE only', () => {
    expect(completionProofError(corrective, '', null))
      .toContain('completion note');
    expect(completionProofError(corrective, 'fixed', null))
      .toContain('photo proof');
    expect(completionProofError(corrective, ' ', photo))
      .toContain('completion note');
    expect(completionProofError(corrective, 'fixed', photo))
      .toBeNull();
    // Existing proof on the action satisfies the backend rule.
    expect(completionProofError({
      ...corrective, completion_note: 'done earlier',
      evidence_photo_key: 'ncr-evidence/x.jpg',
    }, '', null)).toBeNull();
    // Non-CORRECTIVE stays optional.
    expect(completionProofError({
      action_type: 'CORRECTION', completion_note: null,
      evidence_photo_key: null,
    }, '', null)).toBeNull();
    // Wrong type / oversize rejected before upload.
    expect(completionProofError(corrective, 'fixed',
      new File(['x'], 'proof.pdf', { type: 'application/pdf' })))
      .toContain('JPEG, PNG or WebP');
  });

  it('uploads note+photo as multipart file/completion_note', async () => {
    vi.mocked(api).mockClear();
    await completeAction('act-1', '  jig replaced  ', photo);
    expect(api).toHaveBeenCalledTimes(1);
    const [path, opts] = vi.mocked(api).mock.calls[0] as any[];
    expect(path).toBe('/ncr/actions/act-1/complete');
    expect(opts.method).toBe('POST');
    expect(opts.body).toBeUndefined();
    expect(opts.formData).toBeInstanceOf(FormData);
    expect(opts.formData.get('completion_note'))
      .toBe('jig replaced');
    const sent = opts.formData.get('file') as File;
    expect(sent.name).toBe('proof.jpg');
    expect(sent.type).toBe('image/jpeg');
  });

  it('without a photo sends JSON (non-CORRECTIVE path)', async () => {
    vi.mocked(api).mockClear();
    await completeAction('act-2', 'sorted');
    const [, opts] = vi.mocked(api).mock.calls[0] as any[];
    expect(opts.formData).toBeUndefined();
    expect(opts.body).toEqual({ completion_note: 'sorted' });
  });

  it('page collects note+photo instead of bare Mark done', () => {
    expect(pageSrc).toContain('completionProofError');
    expect(pageSrc).toContain('capa-completion-note');
    expect(pageSrc).toContain('capa-completion-photo');
    expect(pageSrc).toContain(
      'accept="image/jpeg,image/png,image/webp"');
    expect(pageSrc).not.toContain('completeAction(a.id)');
  });
});

describe('csv formula safety', () => {
  it('prefixes formula starts incl. whitespace/control smuggling', () => {
    expect(csvCell('=2+2')).toBe("'=2+2");
    expect(csvCell('  @SUM(A1)')).toBe("'  @SUM(A1)");
    expect(csvCell('+cmd')).toBe("'+cmd");
    expect(csvCell('-2')).toBe("'-2");
    expect(csvCell('|calc')).toBe("'|calc");
    expect(csvCell('%2')).toBe("'%2");
    expect(csvCell('\t=2')).toBe("'\t=2");
    expect(csvCell('normal')).toBe('normal');
    expect(csvCell('a,"b"')).toBe('"a,""b"""');
    expect(csvCell(null)).toBe('');
  });

  it('register export escapes problem statement formulas', () => {
    const row = {
      ncr_number: 'NCR-2026-0001', severity: 'MAJOR',
      status: 'OPEN', current_stage: 'D4', machine_code: 'M1',
      part_number: 'P1', revision_code: 'A',
      problem_statement: '=HYPERLINK("evil")', owner_name: 'QE',
      due_date: null, effectiveness_status: 'NOT_CHECKED',
      hold_tag_no: null, inspection_number: null,
      created_at: '2026-12-28T00:00:00Z', closed_at: null,
    } as unknown as NcrRecord;
    const csv = ncrCsv([row]);
    expect(csv).toContain('NCR,Severity,Status');
    expect(csv).toContain('"\'=HYPERLINK(""evil"")"');
    expect(csv).not.toContain(',=HYPERLINK');
  });

  it('page has stepper, 5-why, CAPA table, print sheet', () => {
    const src = pageSrc;
    expect(src).toContain('8D stepper');
    expect(src).toContain('5-Why root cause');
    expect(src).toContain('CAPA actions');
    expect(src).toContain('Print 8D');
    expect(src).toContain('print-sheet');
    expect(src).toContain('ncrCsv');
    expect(src).toContain('close_blockers');
  });
});
