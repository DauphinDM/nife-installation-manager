# Revalidate Linux default marker freshly inside publish callback

## Goal

Linux install/repair (Apply) must not overwrite or erase a default selected by
another process while download/extract is running, and must fail closed on an
unsafe, unreadable, or oversized `.default` marker. Explicit set-default,
uninstall, snapshot, and existing rollback/transaction semantics stay intact.

## Findings

- `native/installer/nifeinstall.cpp` captured `activeVersion = readMarker(...)`
  and `active = activeVersion == version` before download (around lines
  925-928) and reused both inside the post-publish callback (around lines
  975-984).
- Concrete races:
  - STABLE default; modifying STABLE to remove `compiler` while another process
    switches default/links to nightly -> stale `active == true` calls
    `clearDefault` and deletes nightly marker/root/user links.
  - Missing marker at start; installing/repairing with `compiler` while another
    process restores STABLE default -> stale `activeVersion.empty()` calls
    `setDefault(version)` and overwrites STABLE marker/links.
  - Repairing STABLE while default switches to nightly -> stale `active` calls
    `setDefault(STABLE)` and clobbers nightly.
- `readMarker` collapses missing, blank, unreadable, oversized, and unsafe
  markers to empty. `requireMissingOrBlankMarker` only revalidated the Apply
  marker-loss cleanup branch and did not provide fresh state for choose-default
  / heal / clear-default.
- Windows Apply captures `current` just after download/extract before publish
  and uses fresh marker inspection for marker-loss cleanup.

## Design

1. Replace `requireMissingOrBlankMarker` with strict fresh marker inspection
   returning states Missing, Blank, Valid(value), Error(message), Unsafe.
   - Missing: `ENOENT`/`ENOTDIR` or non-existent status.
   - Unsafe: any non-regular entry (symlink, directory, FIFO, device, etc.),
     reported as `Unsafe default compiler destination.`.
   - Error: inspection failure (`Cannot inspect default marker: ...`), open/read
     failure (`Cannot read default marker.`), or content over 64 KiB
     (`Default marker is too large.`).
   - Blank: only ASCII whitespace.
   - Valid: first whitespace-delimited token, matching existing `readMarker`
     marker parsing.
2. Remove the pre-download default capture from Apply/default handling. Inside
   `publish`'s rollback-protected callback, inspect `.default` fresh:
   - Error/Unsafe: throw the clear error; publish rollback restores version
     tree, marker, links, and staging cleanup runs.
   - Valid current == version: if wanted contains `compiler`, call
     `setDefault(root, version)` (idempotent heal/repair parity); otherwise call
     `clearDefault(root, stage.path)`.
   - Valid current != version: leave marker and current default links
     untouched. If wanted removes `compiler` from an installed release while
     owned root/user links still target that release (marker-loss race where
     marker became nonblank without retargeting links), fail closed with
     `Default marker changed during update.` so rollback restores the release
     instead of leaving dangling links or clobbering the marker. Owned
     root/user link inspection, read, and resolution errors also fail closed
     with clear errors before compiler removal instead of skipping the guard.
   - Missing/Blank: if wanted contains `compiler`, call
     `setDefault(root, version)` (auto-default); if wanted lacks `compiler` and
     the old installed release had `compiler`, run existing owned cleanup
     `clearOwnedDefaultLinks(root, version)`; never overwrite another default.
3. Residual TOCTOU between fresh re-read and rename is accepted and documented:
   Linux has no identity-locked marker staging comparable to Windows; ownership
   cleanup itself remains conservative and race-safe.
4. Keep uninstall/snapshot `readMarker` semantics unchanged, including
   uninstall marker-loss cleanup and preservation of markers naming another
   default.

## Work packages

1. Implementer: edit `native/installer/nifeinstall.cpp` (strict marker
   classifier, fresh publish callback logic, targeted race guard) and
   `tests/installation_manager_linux.py` (delayed-download tests for failures
   1-3, marker reclassification fail-closed variants, preserve existing tests).
2. Conductor: build helper, run Linux helper tests, run full `tests/manager.py`,
   review diff, run integrated review if needed.
3. Scribe: update `manager/README.md`, `plans/installation-manager.md`, and this
   plan with verified results/limits.

## Verification commands

```sh
cmake --build build-helper --target nifeinstall --parallel
python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-linux-revalidate/build-helper
```

## Acceptance criteria

- Tests 1-3 pass with concurrent `.default`/link mutations during PAUSE_DOWNLOAD.
- Unsafe (directory/symlink), oversized, and unreadable marker (when non-root)
  mutated during pause fail closed with appropriate error, restore version tree
  and marker, preserve default links, and clean staging.
- Existing marker-loss race test (marker changed nonblank during removal cleanup)
  still fails with `Default marker changed during update.`.
- Existing default heal, auto-default, uninstall, rollback, and full manager
  tests pass.
- Docs/plan match verified behavior.

## Verification result

- `cmake --build build-helper --target nifeinstall --parallel` succeeded
  (`ninja: no work to do` after initial build).
- `python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so`
  passed (`Linux installation manager tests passed`), including the new
  delayed-download default switch, missing-marker restore, repair switch,
  directory/symlink/oversized/unreadable fail-closed rollback checks across both
  compiler-removal cleanup and compiler-retaining repair, missing/blank/whitespace
  mid-download auto-default checks, and all existing
  heal/auto-default/apply-cleanup/marker-loss-race/uninstall tests.
- `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-linux-revalidate/build-helper`
  passed (`manager: PASS`; GUI runtime skipped without isolated Xvfb display).
- `git diff --check` passed.

## Assumptions and risks

- Linux residual TOCTOU between callback re-read and `setDefault`/`clearDefault`
  rename is documented/accepted per task scope.
- Marker nonblank parsing keeps `readMarker` token semantics; marker bytes are
  preserved unless the operation intentionally sets/clears default.
- Uninstall/snapshot marker handling is not tightened to avoid changing
  documented uninstall semantics.
- Full verification uses local fixtures and `tests/manager.py`; no real desktop
  or network smoke required.
