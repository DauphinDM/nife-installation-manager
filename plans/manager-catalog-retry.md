# Retry failed catalog loads after refresh failures

## Goal

Let a refresh-triggered catalog recovery retry when the previous catalog
request failed (`CatalogError`), restoring component gating without clearing a
pinned refresh error or overlapping/orphaning catalog requests.

## Findings

- `MaybeRequestCatalog` returned unless `CatalogState == CatalogNone`. After a
  catalog failure (`CatalogError`), failed/malformed/oversized refresh responses
  called the helper but no catalog request was emitted.
- Successful snapshot/release apply already resets the catalog to `CatalogNone`,
  so a refresh failure that arrives before a successful snapshot/release
  response was the blocked path (for example both paired responses fail or
  refresh failure arrives first while the snapshot is still pending).
- Starting a catalog retry while a snapshot request was still pending could
  orphan it: a later snapshot success resets the catalog, causing the pending
  catalog response to be rejected as stale and a second request to be sent.
- `FailRefreshResponse` and `HandleFailure(PendingRefresh)` set the refresh error
  lock/banner/status before calling `MaybeRequestCatalog`; catalog success only
  hides the banner/refreshes status when unlocked, so retrying the catalog must
  preserve `StatusLocked`/`StatusError` and `BannerShown`.

## Design

- Treat `CatalogNone` and `CatalogError` as retryable in `MaybeRequestCatalog`
  only when no refresh, snapshot, or catalog request is pending.
- Reset catalog state before requesting from `CatalogError`; keep
  `CatalogLoading`/`CatalogReady` and pending refresh/snapshot/catalog guards to
  prevent duplicate, overlapping, or orphaned requests.
- Call `MaybeRequestCatalog` from refresh failure paths, snapshot success, and
  refresh success. For refresh-pair snapshot failures, `FailSnapshotResponse`
  and `HandleFailure(PendingSnapshot)` also call it after their error state is
  set so both-fail orderings recover once the paired refresh has settled.
  Operation snapshot failures keep the existing no-catalog-reload behavior.
- Start the catalog request for the selected release version. Because status is
  locked on a refresh/snapshot failure, `StartCatalogRequest` does not overwrite
  the pinned error status or progress; catalog success also keeps the
  banner/status pinned. A failed catalog retry sets its own catalog
  error banner/status.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol, core validators/state, UI layout, packaging.

## Verification

- Host probe cases:
  - Force a real catalog failure to `CatalogError`; run refresh pairs whose
    refresh response fails (`ok:false`, invalid, and oversized) with both
    snapshot-success and snapshot-failure variants; assert one catalog request
    for the selected version, pinned refresh error banner/status, and no
    `Ready`.
  - Refresh failure arrives before the snapshot response: snapshot success
    emits exactly one catalog request (no orphan/duplicate) and succeeds;
    snapshot failure emits one catalog retry and pins the snapshot error.
  - Both success, both failure, and mixed refresh-success/snapshot orderings
    each emit exactly one catalog request after the pair settles, with no
    overlapping pending catalog request and the correct unlocked or pinned state.
  - Latest `banner-text` payloads are asserted before catalog success; probes
    are reset before catalog success to confirm no new banner text/hide or
    status (including `Ready`) is sent while a pinned error remains.
  - Latest Nife request (`NifeLastHas`) is asserted for command/version on every
    retry cycle, including after a catalog retry failure; duplicate refresh
    failure responses do not duplicate the catalog request.
  - Existing healthy-catalog refresh recovery, same-card recovery, and
    error-pinning cases remain covered.
- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`,
  including Linux and Wine core tests and the host probe.

## Assumptions and risks

- Paired responses may arrive out of order; guarding both pending refresh and
  pending snapshot ensures the catalog reload happens after the pair settles.
- Catalog recovery only restores component gating; the snapshot/refresh error
  stays pinned until a later successful refresh or release selection resolves
  it.
- Catalog retry failure replaces the pinned refresh error with the catalog
  error, matching existing catalog failure behavior.
