# Golden Sample Photo Comparison

QE-managed master (reference) photos that an inspector overlays on the live
camera preview while capturing First Piece Approval evidence.

**Visual aid only.** The overlay helps the inspector align the part by eye.
It does **not** detect defects, measure dimensions, compare images
automatically, or decide pass/fail. Checkpoint verdicts and quality review
remain the only judgement path. No acceptance limits are stored on a golden
sample, and no view/angle names are invented by the system — Quality enters
the label it uses for each view.

## Workflow

1. **Upload (Quality Engineer / Quality Manager, web → Golden Samples):**
   master photo linked to part number + part revision + view/angle label,
   with a reference description and optional effective date. Uploads start
   as **DRAFT** with the next revision number for that
   part + part revision + view (unique per scope). Multiple views per part
   revision are supported; each view has its own revision history.
2. **Approve (QE/QM):** draft → **APPROVED** with approved-by / approved-at
   and effective date recorded. Approving supersedes the previously
   approved revision of the same view atomically (marked **SUPERSEDED** with
   superseded-by/at and reason). A future effective date is rejected at
   approval so supersession stays atomic — approve on the effective date.
   An approved sample can also be superseded manually without a replacement
   (no reference is then served for that view). Drafts can be edited or
   deleted; approved/superseded revisions are history and cannot be edited
   or deleted.
3. **Compare (Inspector, mobile → Camera → Golden sample overlay):** only
   the approved + effective sample for the inspection's part revision is
   served. The reference is shown transparently over the live preview with
   opacity 10–90%, zoom 0.5–3×, rotation, and position controls, plus reset.
   Capture → preview → **Retake** or **Use photo as evidence**.
4. **Evidence:** the captured photo is saved as the **original, unmodified**
   camera image (normal inspection evidence, photo type
   `GOLDEN_COMPARISON`). The reference is never composited into it; the two
   images are stored separately (`golden-samples/…` vs `inspections/…`).
   A link record stores inspection, machine, part, part revision, the exact
   golden sample id + revision number used, and the overlay settings, so
   the trail survives later supersession.

Inspectors cannot create, edit, approve, supersede, or delete golden
samples, and never receive drafts or superseded revisions — enforced by the
backend (existing `parts:manage` permission **plus** an explicit Quality
Engineer / Quality Manager role gate; the Administrator may view the
effective reference read-only, mirroring the separation-of-duties rule for
inspection approval). Every create/update/approve/supersede/delete and
evidence capture is written to the tamper-evident audit log.

File validation matches evidence photos: JPEG/PNG/WebP only, max 10 MB,
magic bytes must match the declared type, empty files rejected.

## Camera approach and limitations

- Uses the already-installed **expo-camera** (`CameraView` with overlay
  children) — no new native library, works in Expo Go / dev builds.
- **Live overlay is native-only** (Android/iOS), consistent with the
  existing camera screen. On web the reference is shown for side-by-side
  viewing and the capture comes from the photo picker; evidence upload and
  golden-revision recording work the same.
- Alignment controls are steppers (opacity/zoom/rotation/position), not
  pinch gestures — precise and glove-friendly, but not gesture-driven.
- The reference image is fetched with the inspector's auth token each time
  the screen opens; there is no offline cache of golden samples yet, so the
  overlay needs connectivity (normal evidence capture still works offline
  via the existing draft flow).
- Approval effective dates cannot be scheduled in the future (see above).

## API (`/api/v1`)

| Method | Path | Who |
|---|---|---|
| POST | `/parts/{part_id}/golden-samples` (multipart) | QE/QM |
| GET | `/parts/{part_id}/golden-samples` | parts:read (non-Quality: effective only) |
| GET | `/parts/{part_id}/golden-samples/effective?part_revision_id=` | parts:read |
| GET | `/golden-samples/{id}` · `/content` | parts:read (non-Quality: effective only) |
| GET | `/golden-samples/{id}/history` | QE/QM |
| PATCH / DELETE | `/golden-samples/{id}` (draft only) | QE/QM |
| POST | `/golden-samples/{id}/approve` · `/supersede` | QE/QM |
| POST | `/inspections/{id}/golden-comparison-evidence` (multipart) | evidence owner, DRAFT inspection |
| GET | `/inspections/{id}/golden-comparison-evidence` | inspections:read + visibility |

Tables: `golden_samples`, `golden_comparison_evidence`
(migration `9f3c1a7b2d4e`, non-destructive, revises `85e88a1a1c71`; other
in-flight migrations also revise that head, so a merge revision will be
needed when they land — all touch disjoint objects).

## Missing company inputs

- Real approved master photos per part number / revision / view (none are
  seeded or hardcoded; the feature is empty until Quality uploads them).
- The view/angle naming convention Quality wants to use.
- Who approves when QE and QM disagree, and any retention period for
  superseded master photos beyond the general record-retention target.
- Whether future-dated switch-overs are needed (currently approve on the
  effective date).
