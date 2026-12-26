# API Pagination Conventions

Two styles exist (review finding: pagination drift). Both are supported;
aliases let clients use either naming without breaking existing callers.

## Page style — `{data, total, page, page_size}`

Master-data and admin lists: `GET /users`, `GET /machines`, `GET /parts`,
gauge lists/reports. Query: `page` (≥1, default 1), `page_size`
(1–200). `limit` is accepted as an alias for `page_size` on
`GET /machines`.

## Cursor style — `{data, next_cursor, has_more}`

High-volume/append-mostly lists: `GET /inspections`, `GET /audit-logs`,
notifications and intelligence lists. Query: `cursor` (opaque, from
`next_cursor`), `limit` (page size). Stable under concurrent inserts;
preferred for sync/mobile.

`GET /inspections` additionally accepts `page` + `page_size` for
register-style clients: when `page` is present it returns offset paging
with `total`, `page`, `page_size` populated (and `has_more`);
`page_size` alone acts as an alias for `limit`. Cursor mode is unchanged
when `page` is omitted.

## Rules for new endpoints

- Append-mostly or >10k rows: cursor style.
- Small bounded master data: page style.
- Never invent a third naming scheme; support the alias above if a
  client needs the other style.
