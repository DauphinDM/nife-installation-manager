# Clean owned default compiler when Apply removes compiler after marker loss

## Problem

Modify/Apply that removes `compiler` after `.default` loss leaves owned default
artifacts, which can block later installs/default selection:

- Windows `apply` only updates the default when `current == release.id` or
  `current.empty() && selected compiler`
  (`packaging/windows/manager_core.cpp:2633-2637`). With a missing/blank
  marker, `current` is empty, so library-only Apply or compiler removal skips
  cleanup and leaves `<root>/bin/nifec.exe` behind. A later install of another
  compiler hits `Refusing to overwrite an unmanaged compiler`.
- Linux Apply only clears the default when the marker names the active release
  (`native/installer/nifeinstall.cpp:913-915,962-968`). Missing/blank markers
  skip cleanup when compiler is removed, leaving owned `<root>/bin/nifec` and
  `~/.local/bin/nifec` links behind.
- Both helpers already have conservative marker-loss ownership checks for
  uninstall: Windows `removeOwnedDefaultCompiler` (`:2384-2407`) compares staged
  `bin/nifec.exe` bytes against the removed release compiler; Linux
  `clearOwnedDefaultLinks` (`:750-828`) resolves moved symlinks and removes only
  owned entries.

## Design

### Windows (`packaging/windows/manager_core.cpp`)

- In `apply`, capture whether the existing managed release has an installed
  `compiler` marker before replacing the tree.
- When replacing a release that previously had `compiler`, the resulting
  selection lacks `compiler`, and `.default` is missing/blank (`current.empty()`):
  - Use the existing `Transaction::replace` backup path to keep the old release
    tree until transaction commit.
  - Re-inspect `.default` immediately before cleanup: require missing (path
    still absent) or blank with matching regular-file identity; a marker that
    changed to non-blank or swapped fails closed with `Default marker changed
    during update.` and rolls back the version publish.
  - Call the existing conservative `removeOwnedDefaultCompiler(root, backup)`:
    it moves `<root>/bin/nifec.exe` into transaction staging, compares it via
    regular non-reparse handles against the OLD release's compiler, keeps it
    staged for commit deletion only when byte-identical, and restores foreign,
    different, directory, reparse, or unreadable entries without overwriting
    concurrent paths.
  - Marker is never created or rewritten in this branch; absent/blank remains
    absent/blank, and non-blank markers naming another default preserve skip
    because `current` is non-empty and not the release id.
  - Existing marker-present active-clear path (`updateDefault(root, L"")`) and
    auto-default path remain unchanged.
  - Rollback restores version tree, staged compiler entry, and staging cleanup
    through `Transaction` on failure.
- New installs (no old version) and old versions without `compiler` skip
  cleanup.

### Linux (`native/installer/nifeinstall.cpp`)

- In `execute`, retain `existing` old component markers and `activeVersion`
  parsed from `.default` (`readMarker` returns empty for missing, blank, or
  whitespace-only markers).
- Add a post-publish transition branch for: replacing an installed release that
  previously had `compiler`, desired `wanted` lacks `compiler`, and
  `activeVersion.empty()` (no valid active default).
  - Call the existing `clearOwnedDefaultLinks(root, version, stage.path)` from
    inside `publish`'s rollback-protected callback. Ownership is based on the
    target release path `<root>/<version>`, which is the same before/after
    `RENAME_EXCHANGE`; resolution handles missing target compiler files via
    lexical fallback and preserves links to other releases, external paths,
    foreign files/symlinks, and marker bytes.
  - Existing `active && !wanted.contains("compiler")` clear path remains
    unchanged; marker naming another default keeps `activeVersion` non-empty and
    is untouched.
  - `publish` swaps the tree back and `Stage` cleans staging if cleanup throws;
    `clearOwnedDefaultLinks` restores moved links on failure.

### Tests

- `tests/windows_manager.py`: install release with compiler; unlink `.default`
  (and separate blank/whitespace marker variant); reinstall same release
  library-only -> `bin/nifec.exe` removed, marker stays absent/blank, new tree
  lacks compiler, staging cleaned; then install different compiler release
  auto-defaults. Foreign/different compiler bytes preserved on library-only
  modify with no marker created and version tree updated. Preserve marker
  naming another default. Add rollback check if feasible.
- `tests/installation_manager_linux.py`: install stable compiler; unlink
  `.default` (and blank/whitespace variant); reinstall stable library-only ->
  owned root/user links removed, foreign/external links/files preserved, no
  `.default`, no staging; then install nightly compiler auto-defaults.
  Preserve other-release link and marker naming other default. Keep existing
  marker-present modify/uninstall/heal tests passing. Add rollback check if
  feasible.

### Docs

- Update `manager/README.md`, `plans/installation-manager.md`, and this plan with
  verified behavior and evidence.

## Work packages

1. Implementer: `packaging/windows/manager_core.cpp` apply marker-loss cleanup.
2. Implementer: `native/installer/nifeinstall.cpp` apply marker-loss cleanup.
3. Test implementer: `tests/windows_manager.py`,
   `tests/installation_manager_linux.py`.
4. Scribe: `manager/README.md`, `plans/installation-manager.md`, this plan.
5. Conductor: build both helpers, run Windows/Linux/full manager suites,
   integrated review, commit.

## Verification commands

```sh
cmake --build build-helper --target nifeinstall --parallel
python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-apply-cleanup-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-apply-cleanup/build-helper
```

## Verification result

- Linux helper build succeeded:
  `cmake -S . -B build-helper -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build-helper --target nifeinstall --parallel`
  produced `build-helper/share/nife/native/linux-x64/libnifeinstall.so`.
- `python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so`
  passed, including marker-absent and blank/whitespace Apply cleanup, reinstall
  auto-default, other-release and foreign/external link/file preservation,
  marker naming another default, and permission-failure rollback with staging
  cleanup.
- Windows manager/setup build succeeded:
  `python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-apply-cleanup-build`
  produced `dist/windows/NifeInstallationManager.exe` and
  `dist/windows/NifeInstallationManagerSetup.exe`.
- `NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe`
  passed (`Windows manager and setup checks passed`), including missing/blank
  marker Apply cleanup, nightly reinstall auto-default, foreign/different/
  directory/reparse preservation, marker naming another default, marker-present
  clear, no-cleanup for new installs/old releases without compiler, and
  permission-failure rollback with staging cleanup.
- Full `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-apply-cleanup/build-helper`
  passed (`manager: PASS`; GUI runtime skipped without isolated Xvfb display).
- Integrated review finding fixed: Windows Apply now re-inspects `.default`
  immediately before marker-loss cleanup, requires missing/blank with matching
  regular-file identity, and fails closed (`Default marker changed during
  update.`) if the marker changed to non-blank or was swapped; rebuilt Windows
  manager/setup, reran Wine `tests/windows_manager.py` (passed), helper fixture
  integration/full `tests/manager.py` (passed) and Linux helper tests (passed).
- Conductor review follow-up verified: rebuilt Linux helper (`nifeinstall`) and
  Windows manager/setup; `python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so`
  passed including no-cleanup guard and delayed-download marker-change race;
  `NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe`
  passed including oversized/directory/reparse/locked marker failures,
  becoming-directory race, and Wine-enforced registry ACL post-cleanup commit
  rollback; full `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-apply-cleanup/build-helper`
  passed (`manager: PASS`; GUI runtime skipped without isolated Xvfb display).

## Conductor review follow-up

1. Windows Apply marker re-inspection now has explicit `Error` and `Unsafe`
   failure branches (`Cannot read default marker...`/`Default marker is too
   large.`/`Unsafe default compiler destination.`), so locked, oversized,
   directory, reparse, or unreadable markers roll back the version publish and
   staged entries. Tests cover oversized, directory, reparse, locked and a
   marker changed to a directory during update.
2. Linux Apply reclassifies `.default` inside the publish callback before
   marker-loss cleanup: missing/blank within cap proceeds; non-blank fails
   `Default marker changed during update.`; unsafe or unreadable/oversized
   fails closed. A delayed-download test mutates the marker to a non-blank
   default during Apply and asserts rollback/preservation.
3. Linux `clearOwnedDefaultLinks` now stages root backups in their own
   `Stage(root)` and relinquishes that path on retention failure instead of
   clearing `rootStaged` while the backup remains under the caller's staging
   tree (removes `retainRootEntry`).
4. Linux no-cleanup coverage added for a fresh library-only install and a
   modify whose old release lacked `compiler` while root/user links exist:
   marker, links, inode/mtime, and foreign targets stay untouched.
5. Windows post-cleanup commit failure test added using a small test helper
   that denies `HKCU\Environment` `KEY_SET_VALUE` via Wine-enforced registry
   DACL, forcing `ensure_path_registry` failure after owned compiler cleanup;
   asserts version tree, compiler bytes/inode/mtime, marker absence, and
   staging cleanup, then confirms retry succeeds after unlock.

## Assumptions and limits

- Marker missing/empty/whitespace-only means no valid default; marker naming
  another default or default release itself keeps existing behavior.
- Ownership is conservative: byte equality to the old release compiler on
  Windows and resolved target path/owned user link on Linux. Foreign/unknown
  entries are preserved for manual cleanup.
- Windows verification stays under Wine; native Windows runtime not exercised.
- Rollback failure is exercised during cleanup (permission-denied move) and
  after successful cleanup (Wine-enforced registry DACL making path registry
  update fail). Linux root-link retention-failure path is implemented by
  relinquishing its own `Stage(root)` backup path; a deterministic race test
  forcing restore and retention failure is not included.
- Linux marker classification treats non-regular markers (including symlink
  and directory), unreadable files, and markers over 64 KiB as fail-closed at
  the Apply cleanup callback; snapshot/uninstall readMarker behavior is
  unchanged. Apply now reclassifies `.default` fresh for all default
  transitions inside the publish callback; see
  `plans/manager-linux-default-revalidate.md`.
- Do not push or touch the original checkout; commit on task branch.
