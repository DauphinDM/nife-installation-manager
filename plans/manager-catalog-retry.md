# Retry failed catalog loads after refresh failures

## Goal

Let a refresh-triggered catalog recovery retry when the previous catalog
request failed (`CatalogError`), restoring component gating without clearing a
pinned refresh error.

## Findings

- `MaybeRequestCatalog` returned unless `CatalogState == CatalogNone`. After a
  catalog failure (`CatalogError`), failed/malformed/oversized refresh responses
  called the helper but no catalog request was emitted.
- Successful snapshot/release apply already resets the catalog to `CatalogNone`,
  so the remaining blocked path is a refresh failure that arrives before a
  successful snapshot/release response (for example both paired responses fail).
- `FailRefreshResponse` and `HandleFailure(PendingRefresh)` set the refresh error
  lock/banner/status before calling `MaybeRequestCatalog`; catalog success only
  hides the banner/refreshes status when unlocked, so retrying the catalog must
  preserve `StatusLocked`/`StatusError` and `BannerShown`.

## Design

- Treat `CatalogNone` and `CatalogError` as retryable in
  `MaybeRequestCatalog` when no refresh or catalog request is pending.
- Reset catalog state before requesting from `CatalogError`; keep
  `CatalogLoading`/`CatalogReady` and pending catalog/refresh guards to prevent
  duplicate or overlapping requests.
- Start the catalog request for the selected release version. Because status is
  locked on a refresh failure, `StartCatalogRequest` does not overwrite the
  pinned error status or progress; catalog success also keeps the banner/status
  pinned. A failed catalog retry sets its own catalog error banner/status.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol, core validators/state, UI layout, packaging.

## Verification

- Host probe cases:
  - Force a real catalog failure to `CatalogError`; run refresh pairs whose
    refresh response fails (`ok:false` and invalid/oversized) with snapshot
    success and snapshot failure variants; assert one catalog request for the
    selected version, pinned refresh error banner/status, and no `Ready`.
  - Deliver a valid catalog response; assert `CatalogReady` and components
    restored while the refresh error remains pinned.
  - Duplicate refresh failure responses do not duplicate the catalog request;
    a failed catalog retry sets catalog error state/banner/status with no
    automatic retry loop, and a later refresh pair retries again.
  - Existing healthy-catalog refresh recovery, same-card recovery, and
    error-pinning cases remain covered.
- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`.

## Assumptions and risks

- Paired responses normally arrive in snapshot-then-refresh order; existing
  pending guards and stale-catalog rejection still apply for out-of-order
  responses.
- Catalog recovery only restores component gating; the refresh error stays
  pinned until a later successful refresh or release selection resolves it.
- Catalog retry failure replaces the pinned refresh error with the catalog
  error, matching existing catalog failure behavior.
