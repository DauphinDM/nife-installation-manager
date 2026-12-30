# Preserve refresh error state across paired responses and catalog recovery

## Goal

Keep refresh-pair errors visible until a later successful refresh or user action
resolves them, without losing the success status pinned across the catalog
reload after an operation.

## Findings

- Refresh sends `snapshot` and `refresh` together. A failed or invalid snapshot
  sets the error banner and `StatusLocked`, then a successful paired refresh
  clears `StatusLocked`, hides the banner, and reports `Ready` even though the
  snapshot remained stale.
- A failed or invalid refresh sets the error banner and locks status while the
  recovery catalog request loads. Catalog success hides the banner but leaves
  `StatusLocked` set, leaving a hidden error with a stuck error status.
- Operation success intentionally hides the old banner, sets a success status,
  and pins it with `StatusLocked` while reloading the catalog.

## Design

- Stop clearing `StatusLocked` on successful snapshot/refresh responses. A new
  refresh pair clears a prior error lock on its first successful response while
  the paired request is still pending; request startup also clears it.
- Only hide the error banner on snapshot/refresh/catalog success when status is
  not locked. Catalog recovery still applies components and reloads gating.
- Use the existing `StatusLocked` error/pin guard so operation success keeps its
  pinned status and hidden banner across the catalog reload; user actions that
  clear the lock (new refresh pair, release selection) still clear the error.
- Set the snapshot error status on invalid/oversized/apply-failed snapshot
  responses as well as helper `ok:false` failures.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol, core validators, packaging, UI layout.

## Verification

- Host probe cases: snapshot failure/invalid plus valid refresh and catalog
  success keeps banner and non-Ready locked status; invalid refresh plus catalog
  recovery keeps banner/status; valid refresh pair ends hidden banner and Ready;
  operation success plus catalog success keeps operation status and old banner
  hidden.
- Core Linux + Wine tests, host probe, and Windows compile checks via
  `tests/manager.py`. No live desktop UI check.

## Assumptions and risks

- Responses arrive in request order in normal use; locking guards mirrored
  responses in either order because success paths no longer clear a lock.
- Catalog recovery restores component gating only; it does not resolve a refresh
  error.

## Follow-up review fixes

- Progress events no longer clear `StatusLocked` or overwrite status text while
  locked; normal operation/refresh progress still updates status while unlocked.
- Catalog invalid, oversized, and apply-failed branches set status
  `Could not load components` alongside the error banner and lock.
- Host probe now injects real refresh progress frames before paired refresh
  responses, asserts the latest status-text command rather than cumulative
  presence, and covers oversized catalog failure.
