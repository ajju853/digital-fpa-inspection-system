/**
 * Page-walk helper for {data,total,page,page_size} list endpoints.
 *
 * Journey screens (machine picker, part picker) used to fetch a
 * single page_size=200 page: once master data grows past 200 rows
 * the rest silently vanished from the picker (no error, no hint).
 * fetchAllPages walks until `total` rows are collected (or a short
 * page proves the end), de-duplicates by id in case rows shift
 * between pages, and refuses to loop forever on a broken server.
 *
 * Performance: once the first page reports `total`, the remaining
 * pages are fetched in parallel batches (bounded concurrency)
 * instead of one round-trip per page — a 1000-row master list was
 * 5 sequential requests on a shop-floor connection. Order and
 * de-duplication are identical to the sequential walk: batch results
 * are merged in page order. Without a `total` the walk stays
 * sequential, since only a short page can prove the end. If rows
 * shift between pages so de-duplication leaves us short of `total`
 * after the computed last page, the walk continues page-by-page
 * (still bounded by maxPages) rather than truncating silently.
 */
export interface Page<T> {
  data: T[];
  total?: number;
  page?: number;
  page_size?: number;
}

const PAGE_CONCURRENCY = 4;

export async function fetchAllPages<T extends { id: string }>(
  fetchPage: (page: number, pageSize: number) => Promise<Page<T> | T[]>,
  pageSize = 200,
  maxPages = 50,
): Promise<T[]> {
  if (maxPages < 1) return [];
  const seen = new Set<string>();
  const out: T[] = [];
  let total: number | undefined;
  let lastPageRows = pageSize; // assume full until a page proves short
  let nextPage = 1;

  const collect = (res: Page<T> | T[]): void => {
    const rows: T[] = Array.isArray(res) ? res : (res.data ?? []);
    lastPageRows = rows.length;
    if (!Array.isArray(res) && typeof res.total === 'number') total = res.total;
    for (const row of rows) {
      if (row && typeof row.id === 'string') {
        if (seen.has(row.id)) continue;
        seen.add(row.id);
      }
      out.push(row);
    }
  };

  for (;;) {
    if (nextPage > 1) {
      if (lastPageRows < pageSize) break; // short page = last page
      if (typeof total === 'number' && out.length >= total) break;
      if (nextPage > maxPages) {
        throw new Error(
          `List did not finish after ${maxPages} pages (${out.length} rows); ` +
          'refusing to show a silently truncated list.');
      }
    }
    // Batch size: with a known total, fetch the computed remaining
    // pages in parallel; otherwise (or when shifted rows left us
    // short past the computed end) one page at a time.
    let batch = 1;
    if (nextPage > 1 && typeof total === 'number') {
      const computedLast = Math.ceil(total / pageSize);
      batch = Math.max(1, Math.min(PAGE_CONCURRENCY, computedLast - nextPage + 1));
    }
    batch = Math.min(batch, maxPages - nextPage + 1);
    const pages = Array.from({ length: batch }, (_, i) => nextPage + i);
    const results = await Promise.all(pages.map((p) => fetchPage(p, pageSize)));
    for (const res of results) collect(res);
    nextPage += batch;
  }
  return out;
}

/** Merge a cursor page into already-shown rows: appends only ids not
 * already present (rows can shift between pages), preserving order. */
export function mergeCursorPage<T extends { id: string }>(existing: T[], incoming: T[]): T[] {
  const seen = new Set(existing.map((r) => r.id));
  return [...existing, ...incoming.filter((r) => r && !seen.has(r.id))];
}

/** Walk a keyset-cursor list ({data,next_cursor,has_more}) to the
 * end, de-duplicating by id. Bounded: a server that keeps handing
 * back the same cursor (or endless pages) stops at maxPages /
 * the repeated cursor instead of looping forever. Slice-E audit:
 * notifications fetched one default page (25) with no cursor
 * walk, so older notifications — and the true unread count —
 * silently vanished. */
export async function fetchAllCursorPages<T extends { id: string }>(
  fetchPage: (cursor: string | null) => Promise<
    { data: T[]; next_cursor?: string | null; has_more?: boolean } | T[]>,
  maxPages = 20,
): Promise<T[]> {
  let out: T[] = [];
  let cursor: string | null = null;
  const seenCursors = new Set<string>();
  for (let page = 0; page < maxPages; page += 1) {
    const res = await fetchPage(cursor);
    const rows: T[] = Array.isArray(res) ? res : (res.data ?? []);
    out = mergeCursorPage(out, rows);
    if (Array.isArray(res) || !res.has_more || !res.next_cursor
      || rows.length === 0) break;
    if (seenCursors.has(res.next_cursor)) break; // broken server guard
    seenCursors.add(res.next_cursor);
    cursor = res.next_cursor;
  }
  return out;
}
