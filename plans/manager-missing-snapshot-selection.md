# Keep snapshot error pinned on release selection without a loaded snapshot

## Goal

Prevent release selection from clearing a pinned snapshot error, hiding its
banner, or reporting `Ready` when the initial snapshot is still unavailable
(`SnapshotLoaded == false`). Selection must still disarm/re-render uninstall
and retry a missing catalog; Refresh remains the recovery path.

## Findings

- `HandleUiMessage` select-release clears the error lock/banner on same-card
  and different-card clicks without checking `SnapshotLoaded`.
- When the initial snapshot request fails while the startup refresh/catalog
  still succeed, state has `SnapshotLoaded == false`, releases and a ready
  catalog, plus the pinned snapshot error. A release click then unlocks
  status, hides the banner, and same-card selection reports `Ready` even
  though installed state and root are unavailable.
- Refresh pairs still recover normally: successful snapshot/release handlers
  unlock when the paired request is pending and hide the banner once unlocked.

## Change

- Guard same-card error unlock/hide with `s.SnapshotLoaded`; keep the existing
  catalog retry and `RenderActions` disarm/label path when the snapshot is
  missing.
- Guard different-card error unlock/hide with `s.SnapshotLoaded`; keep
  catalog retry and re-render.
- Do not add selection-triggered snapshot retries; keep pending/catalog
  interactions unchanged and leave Refresh as recovery.
- Add host-probe cases for initial snapshot failure (malformed and `ok:false`)
  followed by successful refresh/catalog, same-card healthy and missing-catalog
  selection, different-card selection, uninstall disarm/labels, banner/lock
  persistence, no snapshot/root overwrite, catalog retry, and Refresh recovery.
- Update `manager/README.md` state/gating rules.

## Ownership

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol/ABI, core state machine, UI markup/styles,
  automatic snapshot retry on selection.

## Verification

- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`
  (includes host probe, core tests, Linux/Wine checks where available).
- Existing same-card recovery tests with a loaded snapshot must keep passing.

## Assumptions

- Initial snapshot failure reaches the selection handler only after its
  pending request settles; an omitted snapshot response leaves `PendingSnapshot`
  active and selection already refuses overlap via `CanSelectRelease`.
- An error lock with `SnapshotLoaded == false` is treated as unavailable
  installed state regardless of which card is clicked.
