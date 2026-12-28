import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  allowedEntities, canCommit, commitBlockedReason, commitImport, countsText, downloadImportErrors,
  downloadTemplate, entityLabel, fetchImportHistory, formatRowValues, importErrorText,
  normalizeCommitResult, normalizePreview, previewImport, uploadedByLabel, validateImportFile,
  type ImportPreview,
} from './bulkImport';
import { NAV, canBulkImport, canQrLabels } from './permissions';
import type { User } from './types';

const mk = (permissions: string[], roles: string[] = []): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});
const preview = (over: Partial<ImportPreview>): ImportPreview => ({
  job_id: 'job-1', entity_type: 'machines', total: 0, valid_count: 0,
  invalid_count: 0, duplicate_count: 0, existing_count: 0, rows: [], ...over,
});

describe('bulk import permissions', () => {
  it('upload entities are Administrator-only (matrix); QM view, QE/inspector none', () => {
    // Granular grant covers every entity.
    expect(allowedEntities(mk(['bulk_import:manage'], ['ADMINISTRATOR'])).map((e) => e.id))
      .toEqual(['machines', 'parts', 'checkpoints']);
    // Legacy per-entity bridge, Admin only.
    expect(allowedEntities(mk(['machines:manage'], ['ADMINISTRATOR'])).map((e) => e.id)).toEqual(['machines']);
    expect(allowedEntities(mk(['parts:manage', 'templates:manage'], ['ADMINISTRATOR'])).map((e) => e.id))
      .toEqual(['parts', 'checkpoints']);
    // Legacy manage grants held by QE/QM must NOT surface upload UI.
    expect(allowedEntities(mk(['parts:manage', 'templates:manage'], ['QUALITY_ENGINEER']))).toEqual([]);
    expect(allowedEntities(mk(['machines:manage', 'parts:manage', 'templates:manage'], ['QUALITY_MANAGER']))).toEqual([]);
    // Role alone never grants manage UI.
    expect(allowedEntities(mk([], ['ADMINISTRATOR']))).toEqual([]);
    expect(allowedEntities(mk(['machines:read', 'parts:read', 'templates:read']))).toEqual([]);
    expect(allowedEntities(null)).toEqual([]);
  });
  it('nav + guard helpers agree: QM view-only, QE none, Admin manage', () => {
    const qe = mk(['parts:manage', 'templates:manage'], ['QUALITY_ENGINEER']);
    expect(canBulkImport(qe)).toBe(false);
    expect(canQrLabels(qe)).toBe(false);
    expect(NAV.filter((n) => n.visible(qe)).map((n) => n.to)).not.toContain('/bulk-import');
    expect(NAV.filter((n) => n.visible(qe)).map((n) => n.to)).not.toContain('/qr-labels');
    const qm = mk(['qr_labels:read', 'bulk_import:read'], ['QUALITY_MANAGER']);
    expect(canQrLabels(qm)).toBe(true); // view-only page
    expect(canBulkImport(qm)).toBe(true); // history-only page
    expect(NAV.filter((n) => n.visible(qm)).map((n) => n.to))
      .toEqual(expect.arrayContaining(['/bulk-import', '/qr-labels']));
    const admin = mk(['qr_labels:manage', 'bulk_import:manage'], ['ADMINISTRATOR']);
    expect(canQrLabels(admin)).toBe(true);
    expect(canBulkImport(admin)).toBe(true);
    expect(canBulkImport(null)).toBe(false);
    expect(canQrLabels(null)).toBe(false);
  });
});

describe('import file guard', () => {
  it('accepts a normal xlsx, rejects other types / empty / oversized', () => {
    expect(validateImportFile({ name: 'machines.xlsx', size: 2048 })).toBeNull();
    expect(validateImportFile({ name: 'MACHINES.XLSX', size: 2048 })).toBeNull();
    expect(validateImportFile({ name: 'machines.csv', size: 2048 })).toMatch(/\.xlsx/);
    expect(validateImportFile({ name: 'machines.xlsx', size: 0 })).toMatch(/empty/);
    expect(validateImportFile({ name: 'machines.xlsx', size: 5 * 1024 * 1024 })).toBeNull();
    // backend cap is 5 MB, so 6 MB must be stopped client-side too
    expect(validateImportFile({ name: 'machines.xlsx', size: 6 * 1024 * 1024 })).toMatch(/too large/);
  });
});

describe('commit gating', () => {
  it('no preview -> cannot commit, with a reason', () => {
    expect(canCommit(null, 'create_only')).toBe(false);
    expect(commitBlockedReason(null, 'create_only')).toMatch(/Validate a file first/);
  });
  it('valid rows commit in either mode; invalid/duplicate rows do not block', () => {
    const p = preview({ total: 4, valid_count: 2, invalid_count: 1, duplicate_count: 1 });
    expect(canCommit(p, 'create_only')).toBe(true);
    expect(canCommit(p, 'create_or_update')).toBe(true);
    expect(commitBlockedReason(p, 'create_only')).toBeNull();
  });
  it('existing-only preview needs create_or_update', () => {
    const p = preview({ total: 3, existing_count: 3 });
    expect(canCommit(p, 'create_only')).toBe(false);
    expect(commitBlockedReason(p, 'create_only')).toMatch(/Create or update/);
    expect(canCommit(p, 'create_or_update')).toBe(true);
  });
  it('all-invalid preview cannot commit', () => {
    const p = preview({ total: 2, invalid_count: 2 });
    expect(canCommit(p, 'create_or_update')).toBe(false);
    expect(commitBlockedReason(p, 'create_or_update')).toMatch(/No importable rows/);
  });
});

describe('preview/history formatting', () => {
  it('formats row values, skipping blanks', () => {
    expect(formatRowValues({ code: 'MLD-30', name: 'Press', note: '', extra: null }))
      .toBe('code: MLD-30 · name: Press');
    expect(formatRowValues({})).toBe('—');
    // server-resolved area_id UUID must not leak into the preview
    expect(formatRowValues({ machine_code: 'MLD-30', production_area: 'MOULDING', area_id: 'uuid-1' }))
      .toBe('machine_code: MLD-30 · production_area: MOULDING');
  });
  it('normalises commit errors of either shape', () => {
    expect(importErrorText('boom')).toBe('boom');
    expect(importErrorText({ row_number: 7, message: 'bad code' })).toBe('Row 7: bad code');
    expect(importErrorText({ error: 'conflict' })).toBe('conflict');
    // real backend job.errors entry shape
    expect(importErrorText({ row_number: 3, key: 'MLD-30', errors: ['machine_code: duplicate in file'] }))
      .toBe('Row 3 (MLD-30): machine_code: duplicate in file');
  });
  it('counts / uploaded-by / entity labels tolerate backend shapes', () => {
    expect(countsText({ created: 3, skipped: 1 })).toBe('created 3 · skipped 1');
    // will_* projections are not shown alongside the real counts
    expect(countsText({ total: 4, valid: 2, invalid: 1, duplicate: 1, existing: 0,
      will_create: 2, will_update: 0, will_skip: 2 }))
      .toBe('total 4 · valid 2 · invalid 1 · duplicate 1 · existing 0');
    expect(countsText(null)).toBe('—');
    expect(uploadedByLabel('qe01')).toBe('qe01');
    // backend: uploaded_by is a UUID, username rides alongside
    expect(uploadedByLabel('123e4567-e89b-12d3-a456-426614174000', 'qe01')).toBe('qe01');
    expect(uploadedByLabel('123e4567-e89b-12d3-a456-426614174000')).toBe('—');
    expect(uploadedByLabel({ full_name: 'Quality Engineer' })).toBe('Quality Engineer');
    expect(uploadedByLabel(null)).toBe('—');
    expect(entityLabel('checkpoints')).toBe('Checkpoints');
    expect(entityLabel('unknown-thing')).toBe('unknown-thing');
  });
});

describe('backend response normalisation', () => {
  it('preview: nested counts + row.data become flat counts + row.values', () => {
    const p = normalizePreview({
      job_id: 'job-1', entity_type: 'machines', status: 'PREVIEW',
      counts: { total: 3, valid: 1, invalid: 1, duplicate: 0, existing: 1,
        will_create: 1, will_update: 0, will_skip: 2 },
      rows: [
        { row_number: 2, data: { machine_code: 'MLD-30' }, status: 'valid', errors: [] },
        { row_number: 3, data: { machine_code: '' }, status: 'invalid',
          errors: ['machine_code: required'] },
        { row_number: 4, data: { machine_code: 'MLD-31' }, status: 'existing', errors: [] },
      ],
    });
    expect(p).toMatchObject({ job_id: 'job-1', total: 3, valid_count: 1,
      invalid_count: 1, duplicate_count: 0, existing_count: 1 });
    expect(p.rows[0].values).toEqual({ machine_code: 'MLD-30' });
    expect(p.rows[1].errors).toEqual(['machine_code: required']);
    // the regression this guards: canCommit was always false on real data
    expect(canCommit(p, 'create_only')).toBe(true);
  });
  it('commit: nested summary becomes flat result, failed = invalid+duplicate', () => {
    const r = normalizeCommitResult({
      job_id: 'job-1', status: 'COMMITTED',
      counts: { total: 4, valid: 2, invalid: 1, duplicate: 1, existing: 0,
        created: 2, updated: 0, skipped: 2 },
      summary: { created: 2, updated: 0, skipped: 2, invalid: 1, duplicate: 1,
        existing: 0, total: 4, warnings: ['checkpoint X kept'] },
      errors: [{ row_number: 3, key: 'MLD-30', errors: ['duplicate in file'] }],
    });
    expect(r).toMatchObject({ created: 2, updated: 0, skipped: 2, failed: 2 });
    expect(r.errors).toHaveLength(2); // row error + warning both surfaced
  });
});

describe('bulk import API contract', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('preview posts multipart file + mode to the entity endpoint', async () => {
    const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
      expect(url).toBe('/api/v1/imports/parts/preview');
      expect(init.method).toBe('POST');
      const fd = init.body as FormData;
      expect((fd.get('file') as File).name).toBe('parts.xlsx');
      expect(fd.get('mode')).toBe('create_or_update');
      return new Response(JSON.stringify({
        job_id: 'job-1', entity_type: 'parts',
        counts: { total: 1, valid: 1, invalid: 0, duplicate: 0, existing: 0 },
        rows: [{ row_number: 2, data: { part_number: 'P-1' }, status: 'valid', errors: [] }],
      }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.stubGlobal('fetch', fetchMock);
    const file = new File(['x'], 'parts.xlsx');
    await expect(previewImport('parts', file, 'create_or_update'))
      .resolves.toMatchObject({ job_id: 'job-1', entity_type: 'parts', total: 1, valid_count: 1 });
  });

  it('commit posts only the job_id; template/history/errors hit contract paths', async () => {
    const seen: [string, string, unknown][] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      seen.push([url, init.method ?? 'GET', init.body]);
      const isBlob = url.endsWith('.xlsx') || url.includes('/templates/');
      return isBlob
        ? new Response(new Blob(['x']), { status: 200, headers: { 'Content-Disposition': 'attachment; filename="out.xlsx"' } })
        : new Response(JSON.stringify(url.endsWith('/history') ? { data: [] }
            : { job_id: 'job-1', summary: { created: 1, updated: 0, skipped: 0, invalid: 0, duplicate: 0 }, errors: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    await expect(commitImport('machines', 'job-1')).resolves.toMatchObject({ created: 1, failed: 0 });
    await downloadTemplate('checkpoints');
    await fetchImportHistory();
    const errors = await downloadImportErrors('job-9');
    expect(seen[0]).toEqual(['/api/v1/imports/machines/commit', 'POST', JSON.stringify({ job_id: 'job-1' })]);
    expect(seen[1][0]).toBe('/api/v1/imports/templates/checkpoints');
    expect(seen[2][0]).toBe('/api/v1/imports/history');
    expect(seen[3][0]).toBe('/api/v1/imports/job-9/errors.xlsx');
    expect(errors.filename).toBe('out.xlsx');
  });
});
