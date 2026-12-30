# Preserve refresh selection and guard response state

## Goal

Make Release Refresh reliable: keep the selected release when it still exists
after refresh, stop a refresh from attaching a stale catalog, and validate
helper responses before overwriting active documents.

## Findings

- `ApplyReleases` kept `SelectedSlot` by index whenever that slot was still
  valid. If a new release changed API order (for example 0.9.0 inserted at
  slot 0 while the selected release was nightly at slot 0), refresh silently
  switched selection to the new release. Reproduced with a core test: selected
  nightly at slot 0 became 0.9.0 at slot 0 after `ApplyReleases`.
- Refresh sends `snapshot` then `refresh`. The snapshot response can start a
  catalog request for the old selection while refresh is still pending; after
  refresh replaces the release list, that pending catalog can be applied to the
  new selection. `ApplyCatalog` also ignored the catalog `version`, and
  `MaybeRequestCatalog` only checked for an existing catalog request.
- Main copied helper responses into `snapshotDoc`, `releasesDoc`, and
  `catalogDoc` before validating them. An invalid releases response destroyed
  the previous release document while state still held spans into it; invalid
  snapshot responses wiped loaded snapshot state.

## Design

- Add core validators `ReleasesResponseValid`, `SnapshotResponseValid`, and
  `CatalogResponseValid`. Main validates the raw helper message before copying
  it into the active document and keeps prior document/state on invalid
  snapshot or releases responses.
- Capture the selected release id content before a refresh replaces
  `releasesDoc`; `ApplyReleases` always recomputes fallback selection
  (default, installed, stable, first), then main restores the previous release
  by id with `SelectReleaseByIdBytes` when it still exists. Added core helpers
  `DecodeSelectedReleaseId`, `FindReleaseSlotByIdBytes`,
  `SelectReleaseByIdBytes`, and `SpanContentEqualsBytes`.
- `MaybeRequestCatalog` waits while `PendingRefresh` is active. Refresh failure
  requests the catalog for the preserved selection after the failure banner is
  set. A catalog response whose pending slot no longer matches the selected
  slot is ignored and replaced if needed.
- `ApplyCatalog` requires a string `version` matching the selected release id,
  rejecting stale or malformed catalogs before mutating component slots.

## Work package

- Owner: single implementer (this session).
- Files: `manager/src/manager_core.nife`, `manager/src/main.nife`,
  `tests/apps/manager_core.nife`, `tests/manager.py`, `manager/README.md`,
  this plan note.
- Non-goals: helper ABI or native helper changes, synthesizing installed-only
  releases, cancellation, progress-event handling, version bump, packaging.

## Verification

- Build and run `tests/apps/manager_core.nife` via `nifec` on Linux and
  Windows (Wine when available).
- Build the manager app for Linux and Windows with `nifec` using the existing
  Nife build; run focused manager UI/source/build checks and helper fixture
  checks from `tests/manager.py` without opening a live desktop.
- Full CTest, AppImage, and live GUI checks are not required for this change;
  report anything skipped (no Xvfb available here).

## Assumptions and risks

- Release ids are plain strings as emitted by both helpers, so decoded previous
  id bytes compare directly with the JSON string content of refreshed releases.
- Catalog responses from both helpers include `version` equal to the requested
  release id; missing or mismatched versions are treated as invalid.
- Invalid responses preserve previously loaded state but still lock status with
  an error banner, matching existing failure behavior.

## Follow-up review fixes

- Validators now check response shapes deeply: snapshot requires string `root`,
  string-or-null `defaultVersion`, and object installed entries with non-empty
  string `id` and string-array `components`; releases require object items with
  non-empty string `id` and string-typed optional fields; catalogs require
  object items with non-empty string `id`, typed optional fields, and valid
  `requires` string arrays when present.
- Malformed or oversized refresh responses now set `Could not load releases`
  and trigger `MaybeRequestCatalog` (via `FailRefreshResponse`) instead of
  returning with catalog state stranded.
- Stale catalog responses reset a mismatched loading/ready catalog before
  requesting the catalog for the current selection.
- Added `tests/apps/manager_host_probe.nife` and `check_host_probe` in
  `tests/manager.py`: fake Neat/nifeinstall shared libraries capture UI commands
  and helper requests while fixture responses drive `HandleHelperMessage`
  through refresh selection restoration, deferred catalog loading, stale and
  wrong-version catalog rejection, and invalid/oversized snapshot, release,
  and catalog recovery. Replaced the earlier substring-only wiring assertions
  with this behavioral probe.
