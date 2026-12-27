/**
 * Page-walk helper for {data,total,page,page_size} list endpoints.
 *
 * Journey screens (machine picker, part picker) used to fetch a
 * single page_size=200 page: once master data grows past 200 rows
 * the rest silently vanished from the picker (no error, no hint).
 * fetchAllPages walks until `total` rows are collected (or a short
 * page proves the end), de-duplicates by id in case rows shift
 * between pages, and refuses to loop forever on a broken server.
 */
export interface Page<T> {
  data: T[];
  total?: number;
  page?: number;
  page_size?: number;
}

export async function fetchAllPages<T extends { id: string }>(
  fetchPage: (page: number, pageSize: number) => Promise<Page<T> | T[]>,
  pageSize = 200,
  maxPages = 50,
): Promise<T[]> {
  const seen = new Set<string>();
  const out: T[] = [];
  for (let page = 1; page <= maxPages; page++) {
    const res = await fetchPage(page, pageSize);
    const rows: T[] = Array.isArray(res) ? res : (res.data ?? []);
    for (const row of rows) {
      if (row && typeof row.id === 'string') {
        if (seen.has(row.id)) continue;
        seen.add(row.id);
      }
      out.push(row);
    }
    const total = Array.isArray(res) ? undefined : res.total;
    if (rows.length < pageSize) break; // short page = last page
    if (typeof total === 'number' && out.length >= total) break;
    if (page === maxPages) {
      throw new Error(
        `List did not finish after ${maxPages} pages (${out.length} rows); ` +
        'refusing to show a silently truncated list.');
    }
  }
  return out;
}

/** Merge a cursor page into already-shown rows: appends only ids not
 * already present (rows can shift between pages), preserving order. */
export function mergeCursorPage<T extends { id: string }>(existing: T[], incoming: T[]): T[] {
  const seen = new Set(existing.map((r) => r.id));
  return [...existing, ...incoming.filter((r) => r && !seen.has(r.id))];
}
