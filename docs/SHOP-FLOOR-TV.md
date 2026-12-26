# Live Shop Floor TV Display

Read-only full-screen (16:9) status board for the shop floor.

## Route & usage
- Web: `/tv` (outside the portal shell — no sidebar/navigation/edit controls).
  Any authenticated role may open it; unauthenticated visitors go to login.
- URL options: `/tv?refresh=15&rotate=20&area=MOULDING`
  - `refresh` — poll interval seconds (default 15, clamped 5–300).
  - `rotate` — seconds per view, cycling All Areas → each area (off by default).
  - `area` — initial area filter (`MOULDING` / `ASSEMBLY_ONLINE` / `FIREWALL`).
- Area filter chips and the rotation toggle are display controls only.

## API
`GET /api/v1/dashboard/shop-floor?recent_ng_limit=10` (authenticated, all roles).
Returns server timestamp, all machines grouped by area (Moulding 29 /
Assembly–Online 7 / Firewall 5 as seeded) with current status = latest
inspection per machine (APPROVED green, REJECTED red, PENDING/UNDER_REVIEW/
UNDER_INSPECTION amber, NONE/CLOSED/INACTIVE grey; SUBMITTED counts as
PENDING, DRAFT as UNDER_INSPECTION), machine counts (sum = machine total),
inspection-record counts by raw status, area-wise counts, machines under
inspection, recent NG checkpoints (submitted inspections only),
repeat-defect machines from open Quality Intelligence repeat-defect alerts,
and expired-gauge / pending change-triggered FPA sections.
All figures are computed from DB records — nothing hardcoded.
Payload contains codes/statuses/counts/timestamps only: no personal data,
no remarks, no barcodes, no inspection photos.

### Gauge / change-trigger sections
Integrated with the parallel features when present: expired gauges =
active gauges whose `calibration_due_date` is before today (UTC; valid
through the due date, matching `app/gauge_service.py`), and pending
change-triggered FPA = open (`PENDING`/`CONFIRMED`) `fpa_requirements`
with machine/area codes only. If either module/table is absent the
section degrades to `{available: false, count: 0, items: []}` instead of
failing the feed — items are never fabricated.

## Live-update mechanism: polling (chosen deliberately)
There is no WebSocket/SSE infrastructure in the backend or web portal, and
auth is Bearer-header-only with tokens held in memory. Browser
`EventSource`/WebSocket cannot send an Authorization header, so SSE/WS
would require putting the access token in the URL (leaks into logs/history)
or a new cookie-auth surface — not acceptable for a display board.
Polling reuses the existing authenticated API (including single-flight
token refresh), is proxy-friendly, and at 15s for one TV per area is
negligible load. The client schedules each poll after the previous one
settles, backs off exponentially on failure (×2 per failure, capped
120s), shows LIVE / Reconnecting / STALE connection state, displays the
server last-updated timestamp, and shows a red STALE DATA banner when no
successful update lands within 2.5 refresh intervals.
