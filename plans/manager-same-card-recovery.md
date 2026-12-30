# Recover error state on same-card release selection

## Goal

Make clicking the already-selected release card a valid recovery action: clear
pinned error state, retry a failed or missing catalog, keep uninstall disarmed,
and preserve pinned operation success statuses.

## Findings

- `SelectSlot` disarms uninstall and returns false for the same slot, and the
  host `select-release` handler only re-rendered action labels before returning.
- A refresh/snapshot error or catalog error therefore stayed pinned after a
  same-card click: `StatusLocked` and the banner remained, status stayed on the
  error, and a failed catalog was never retried.
- `StatusLocked` covered both error pins and operation success pins, and banner
  visibility alone cannot distinguish them after `dismiss-banner`.
- Documented behavior says release selection clears pinned errors, and the
  uninstall-disarm contract includes the already-selected card.

## Design

- Add `State.StatusError` alongside `StatusLocked`: true only for error locks,
  cleared for operation/open-folder success locks and whenever status unlocks.
  Centralize lock updates in host helpers (`LockErrorStatus`,
  `LockSuccessStatus`, `UnlockStatus`).
- On a same-card `select-release` click (already disarmed and validated by
  `SelectSlot`):
  - Clear a pinned error lock and hide the banner. If the catalog is ready for
    the selected slot, render the full UI and finish idle status (`Ready`) with
    no helper request.
  - If the catalog is not ready for the selected slot (`CatalogError`, `None`,
    or wrong slot), reset the catalog state, request a fresh catalog through
    `MaybeRequestCatalog`, clear the error lock/banner, and re-render. Existing
    pending guards and `CanSelectRelease` prevent overlapping requests.
  - If no error is pinned and the catalog is healthy, keep the existing
    `RenderActions` path so only the uninstall label/class updates and no
    request or status change is sent. A pinned operation success status stays
    locked and untouched.
- Keep invalid or unavailable clicks unchanged, and keep `dismiss-banner` as a
  banner-only hide so the explicit `StatusError` flag still allows same-card
  recovery afterwards.

## Scope

- Files: `manager/src/manager_core.nife`, `manager/src/main.nife`,
  `tests/apps/manager_core.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol or ABI changes, UI markup/styles, changing refresh
  error pinning rules, changing operation-success pin behavior.

## Verification

- Host probe cases:
  1. Invalid refresh + catalog recovery leaves the error pinned; same-card click
     clears lock/banner, shows `Ready`, sends no helper request, and disarms/
     re-renders uninstall.
  2. Invalid catalog sets `CatalogError`; same-card click sends one fresh
     catalog request for the selected version, unlocks status, clears the
     banner, and a valid catalog response ends `Ready`/banner hidden.
  3. Healthy same-card click only disarms/re-renders labels/class and sends no
     request or status command.
  4. Operation success + catalog success keeps the pinned success status on a
     same-card click while still disarming/rendering.
  5. Same-card click while refresh or catalog recovery is pending does not send
     an overlapping request and leaves status/banner unchanged.
  6. Dismissing the banner keeps the error lock; same-card click still clears
     the lock and restores `Ready` without a helper request.
- Core tests assert the default `StatusError` state.
- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`,
  including Linux and Wine core tests and the host probe.
