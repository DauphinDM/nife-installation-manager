# Keep installed, default, and selected releases visible on overflow

## Goal

Stop the manager from silently discarding releases beyond its 8 visible
sidebar slots. The helper returns every eligible release (currently 11 from
GitHub), so older installed, default, or selected releases must stay visible
and manageable, and the UI must report how many releases are hidden.

## Findings

- `manager/src/manager_core.nife` defines `MaxReleases = 8`.
  `ApplyReleases` copied only the first 8 response items and discarded the
  rest. `native/installer/nifeinstall.cpp` has no 8-release cap and preserves
  GitHub order.
- `main.nife` decoded the previously selected release id before refresh but
  applied it only after `ApplyReleases`. If that release moved past the old
  first-8 cutoff, it was already discarded and could not be restored.
- A release beyond the first 8 was never marked installed/default by
  `ApplyInstalled`, so it could not be selected, repaired, uninstalled, or set
  as default. The sidebar had no release-overflow note (only libraries had
  one).
- No tests covered more than 8 releases.

## Design

- Keep the visible slot cap at 8. `ApplyReleasesInternal` scans all release
  items in the response and chooses up to 8 by priority:
  1. the previously selected release id when supplied for refresh,
  2. the snapshot default release,
  3. installed releases in helper order,
  4. remaining releases in helper order (newest first).
- Sort the chosen release indices back into helper order before populating the
  8 slots, so display order and existing ordering promises are unchanged.
- Add `ApplyReleasesWithSelection` for refresh and keep `ApplyReleases` calling
  the same internal path with no previous selection. Main passes the decoded
  previous selected id into `ApplyReleasesWithSelection`, so a selected
  release pushed past slot 7 stays visible and selected; if it is absent,
  existing default/installed/stable/first fallback applies.
- After populating the chosen slots, `ApplyInstalled` marks installed/default/
  compiler flags on them as before. Snapshot flags are also inspected while
  ranking candidates, so hidden candidates can be prioritized correctly.
- Store `TotalReleaseCount` and `HiddenReleaseCount` in `State`; add
  `BuildReleaseOverflowToken` for `Showing 8 of N releases. H hidden by the
  8-slot UI limit.` The sidebar gains a hidden `releases-note` text below the
  release list; `main.nife` updates it and shows it when overflow > 0, and
  clears the text and hides it when overflow is 0 so refresh to <=8 releases
  leaves no stale count.
- No fixed total release cap is added; candidates are parsed from the bounded
  helper response, and only the 8 chosen indices are stored in a fixed array.

## Scope

- Files: `manager/src/manager_core.nife`, `manager/src/main.nife`,
  `manager/app.ui.xml`, `manager/app.ui.css`,
  `tests/apps/manager_core.nife`, `tests/apps/manager_host_probe.nife`,
  `tests/manager.py`, `manager/README.md`, this plan.
- Non-goals: helper ABI/protocol changes, increasing visible slots, sorting
  releases by version, synthesizing installed-only releases absent from a
  refresh, packaging.

## Verification

- Core tests: <=8 unchanged; 11 releases with older installed/default entries
  visible in helper order with flags and default selection; installed-only
  fallback selection; selected > default > installed > newest fill order;
  selected old slot 7 moving past index 8 stays visible/selected across
  `ApplyReleasesWithSelection`; overflow count reset on <=8; multiple
  installed/default releases over capacity deterministic.
- Host probe: initial 11-release refresh selects/renders older default and
  installed releases and shows `releases-note` overflow wording; refresh with
  a selected release pushed past the old cutoff preserves visibility and
  selection; subsequent <=8 refresh hides and clears the note and clears
  overflow count. Existing fixtures/counts remain intact.
- `tests/manager.py`: require `releases-note` as hidden display-only text,
  style `.releases-note`, include it in native layout probe, compile Windows
  app.
- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`
  including Linux + Wine core tests.

## Assumptions and risks

- Helper responses are FIFO in normal startup, so the snapshot document is
  available when refresh selects default/installed overflow priorities. If a
  refresh response were processed before the first snapshot, only the loaded
  snapshot state can influence priority.
- Release ids are plain JSON strings as emitted by both helpers; selection
  matching reuses the existing decoded-id byte comparison.
- Hidden releases beyond the 8 visible slots remain non-rendered by design;
  priority keeps selected/default/installed entries manageable, and the note
  reports the hidden count.
