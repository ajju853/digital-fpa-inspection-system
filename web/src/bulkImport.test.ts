import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  allowedEntities, canCommit, commitBlockedReason, commitImport, countsText, downloadImportErrors,
  downloadTemplate, entityLabel, fetchImportHistory, formatRowValues, importErrorText,
  previewImport, uploadedByLabel, validateImportFile, type ImportPreview,
} from './bulkImport';
import { NAV, canBulkImport, canQrLabels } from './permissions';
import type { User } from './types';

const mk = (permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles: [], permissions,
});
const preview = (over: Partial<ImportPreview>): ImportPreview => ({
  job_id: 'job-1', entity_type: 'machines', total: 0, valid_count: 0,
  invalid_count: 0, duplicate_count: 0, existing_count: 0, rows: [], ...over,
});

describe('bulk import permissions', () => {
  it('offers only entities the user may manage', () => {
    expect(allowedEntities(mk(['machines:manage'])).map((e) => e.id)).toEqual(['machines']);
    expect(allowedEntities(mk(['parts:manage', 'templates:manage'])).map((e) => e.id))
      .toEqual(['parts', 'checkpoints']);
    expect(allowedEntities(mk(['machines:read', 'parts:read', 'templates:read']))).toEqual([]);
    expect(allowedEntities(null)).toEqual([]);
  });
  it('nav + guard helpers agree', () => {
    const qe = mk(['parts:manage', 'templates:manage']);
    expect(canBulkImport(qe)).toBe(true);
    expect(canQrLabels(qe)).toBe(false); // QR labels need machines:manage
    expect(NAV.filter((n) => n.visible(qe)).map((n) => n.to)).toContain('/bulk-import');
    expect(NAV.filter((n) => n.visible(qe)).map((n) => n.to)).not.toContain('/qr-labels');
    const qm = mk(['machines:manage']);
    expect(canQrLabels(qm)).toBe(true);
    expect(NAV.filter((n) => n.visible(qm)).map((n) => n.to))
      .toEqual(expect.arrayContaining(['/bulk-import', '/qr-labels']));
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
    expect(validateImportFile({ name: 'machines.xlsx', size: 11 * 1024 * 1024 })).toMatch(/too large/);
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
  });
  it('normalises commit errors of either shape', () => {
    expect(importErrorText('boom')).toBe('boom');
    expect(importErrorText({ row_number: 7, message: 'bad code' })).toBe('Row 7: bad code');
    expect(importErrorText({ error: 'conflict' })).toBe('conflict');
  });
  it('counts / uploaded-by / entity labels tolerate backend shapes', () => {
    expect(countsText({ created: 3, skipped: 1 })).toBe('created 3 · skipped 1');
    expect(countsText(null)).toBe('—');
    expect(uploadedByLabel('qe01')).toBe('qe01');
    expect(uploadedByLabel({ full_name: 'Quality Engineer' })).toBe('Quality Engineer');
    expect(uploadedByLabel(null)).toBe('—');
    expect(entityLabel('checkpoints')).toBe('Checkpoints');
    expect(entityLabel('unknown-thing')).toBe('unknown-thing');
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
      return new Response(JSON.stringify(preview({ entity_type: 'parts' })),
        { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.stubGlobal('fetch', fetchMock);
    const file = new File(['x'], 'parts.xlsx');
    await expect(previewImport('parts', file, 'create_or_update'))
      .resolves.toMatchObject({ job_id: 'job-1', entity_type: 'parts' });
  });

  it('commit posts only the job_id; template/history/errors hit contract paths', async () => {
    const seen: [string, string, unknown][] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      seen.push([url, init.method ?? 'GET', init.body]);
      const isBlob = url.endsWith('.xlsx') || url.includes('/templates/');
      return isBlob
        ? new Response(new Blob(['x']), { status: 200, headers: { 'Content-Disposition': 'attachment; filename="out.xlsx"' } })
        : new Response(JSON.stringify(url.endsWith('/history') ? { data: [] }
            : { job_id: 'job-1', created: 1, updated: 0, skipped: 0, failed: 0, errors: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    await commitImport('machines', 'job-1');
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
