# Hide stale pinned error banner when switching release cards

## Bug

After a pinned error (for example an invalid refresh response with the catalog
still ready), selecting a different valid release card clears `StatusLocked`
and `StatusError`, starts the catalog load, and sets status to
`Loading components...`, but the old error banner remains visible until the
catalog response arrives. The same-card path hides the banner immediately.

## Root cause

`select-release` same-card recovery calls `HideBanner` when clearing a locked
error (`main.nife`), but the different-card path calls `UnlockStatus` and
`MaybeRequestCatalog` without hiding the stale banner. `StartCatalogRequest`
sets status because the lock is cleared, leaving banner and status
inconsistent.

## Fix

In the valid different-release path, after `MC.SelectSlot` succeeds and before
`UnlockStatus`, call `HideBanner` when the previous state held a pinned error
(`StatusLocked && StatusError`), matching the same-card recovery rule. Then
unlock status, start the catalog request, and render as before.

- Invalid, unavailable, or click-while-pending paths are unchanged
  (`CanSelectRelease` rejects them before any state change).
- Same-card behavior is unchanged.
- Operation-success pin has `StatusError == false` and no visible banner, so it
  is not affected.
- A failed catalog response after switching still shows its new error banner
  through the existing failure branches.

## Scope

- Files: `manager/src/main.nife`,
  `tests/apps/manager_host_probe.nife`, `manager/README.md`, this plan.

## Verification

Host probe `TestDifferentCardClearsPinnedError`:

1. LoadInitial (selected slot 1, catalog ready). Pin an error via an invalid
   refresh response while the catalog stays ready.
2. Invalid (`release-9`) and unavailable (`release-7`) release clicks leave the
   pinned error, banner, selection, catalog, and probes unchanged.
3. Select different release `release-0`: immediately assert `BannerShown`
   false, latest banner command `visible:false`, `StatusLocked`/`StatusError`
   false, status `Loading components...`, `CatalogState == CatalogLoading`,
   `CatalogSlot == 0`, and one pending catalog request for `nightly`.
4. Valid catalog response for `nightly` ends `CatalogReady` slot 0, status
   `Ready`, banner hidden, no pending requests.
5. Fresh pinned error + switch + invalid catalog response shows the new error
   banner and status `Could not load components` with `CatalogError`.

Run full `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife
--build-dir /home/snobbledev/src/nife/build --helper-build-dir
/home/snobbledev/src/nife-installation-manager/build` (core untouched, so core
Linux/Wine cases are only regression checks).
