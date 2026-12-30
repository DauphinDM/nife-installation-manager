# Clear owned default compiler on marker-loss uninstall

## Problem

Both helpers leave owned default compiler artifacts behind when `.default` is
missing and the default release is uninstalled:

- Linux `uninstall` only calls `clearDefault` when `activeVersion == version`
  (`native/installer/nifeinstall.cpp:700-711`); a missing or unreadable marker
  makes `active` false, so dangling `<root>/bin/nifec` and
  `~/.local/bin/nifec` links remain (`:600-613`).
- Windows `Manager::uninstall` only calls `updateDefault(root, L"")` when
  `defaultVersion() == id` (`packaging/windows/manager_core.cpp:2450-2460`);
  a missing marker leaves `<root>/bin/nifec.exe` orphaned, and the next
  install/set-default of a different compiler hits the marker-loss ownership
  refusal (`:2168-2197`), blocking recovery until manual deletion.

Marker-loss healing for repair/apply/default is already documented in
`plans/manager-windows-default-heal.md`; marker-loss uninstall was untested.

## Design

- Preserve existing marker-present behavior: when `.default` names the removed
  release, Linux keeps `clearDefault` and Windows keeps `updateDefault(root, "")`.
- A marker naming another default is left untouched and no links/copies of
  other releases are removed.
- When `.default` is missing or extracts empty:
  - Linux moves the root `bin/nifec` entry (only when `bin` is a real
    directory) and a present `~/.local/bin/nifec` entry into staging with
    `renameat2(..., RENAME_NOREPLACE)` before inspecting the moved entry. The
    moved symlink's raw target is resolved component-by-component relative to
    its original location, expanding symlinks before applying `..` and following
    intermediate directory symlinks (bounded 40 expansions, lexical fallback
    only after a missing prefix in the moved removed tree). It is owned when
    the target resolves into the removed `<root>/<version>` tree, or for the
    user link when it reaches the owned root link path. Only `ENOENT`/`ENOTDIR`
    count as an absent user link; other inspection errors fail the uninstall
    so staged root link and removed version roll back. Owned entries stay
    staged for commit cleanup; non-owned foreign/different entries are restored
    to the original path with `RENAME_NOREPLACE` without overwriting a
    concurrent path. Any failure rolls back staged owned entries, publishes
    back the removed version, and retains displaced foreign entries as backup
    with an error if restoration is impossible.
  - Windows moves `<root>/bin/nifec.exe` into transaction staging first via
    `replace(exe, {}, &backup)` (after checking `bin` is not a reparse point),
    then opens the moved entry and the moved release backup compiler with
    `open_regular_file` and compares bytes with `files_equal`. Byte-identical
    regular non-reparse copies stay staged and are deleted on commit; foreign,
    different, directory, reparse, or unreadable entries are restored to
    `<root>/bin/nifec.exe` without clobbering a concurrent path and the move
    record is dropped. If restoration fails, uninstall returns an error and the
    transaction rolls back the version move/backup, retaining the foreign
    entry in backup if needed.
- After owned marker-loss cleanup, installing another compiler release sees no
  `.default` and auto-defaults/links normally.
- No UI, helper ABI, or core protocol changes.

## Work packages

1. Implementer (`native/installer/nifeinstall.cpp`,
   `packaging/windows/manager_core.cpp`): conservative marker-loss uninstall
   cleanup with rollback for both helpers.
2. Test implementer (`tests/installation_manager_linux.py`,
   `tests/windows_manager.py`): marker-loss uninstall clears owned root/user
   links or root compiler copy; preserves another release's links/copies and
   external/foreign paths; marker naming another default untouched; reinstall
   another compiler auto-defaults; rollback preserves tree and cleans staging.
3. Scribe (`manager/README.md`, `plans/installation-manager.md`, this plan):
   update contracts and verification evidence.

## Verification

```
cmake -S . -B build-helper -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-helper --target nifeinstall --parallel
python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-uninstall-marker-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-uninstall-marker/build-helper
```

## Verification result

- Linux helper build succeeded (`build-helper/share/nife/native/linux-x64/libnifeinstall.so`);
  `python3 tests/installation_manager_linux.py --lib ...` passed including
  marker-loss uninstall, preserved other-release/external links, reinstall
  auto-default, direct user-link removal, marker naming another default, and
  permission-failure rollback with staging cleanup.
- Windows manager/setup build succeeded (`dist/windows/NifeInstallationManager.exe`,
  `dist/windows/NifeInstallationManagerSetup.exe`); Wine `tests/windows_manager.py`
  passed including marker-loss uninstall, nightly reinstall auto-default,
  persisted foreign bytes (inode/mtime unchanged), marker naming another default,
  unsafe-destination rollback, and chmod-blocked removal rollback with staging
  cleanup.
- Full `python3 tests/manager.py ...` passed (`manager: PASS`, GUI runtime skipped
  without isolated Xvfb display).
- Follow-up review hardening of `491a076`:
  - Linux symlink resolution now follows chains and intermediate directory
    symlinks with bounded lexical fallback, and root/user entries are moved
    into `RENAME_NOREPLACE` staging before verification with restore/backup
    semantics; tests cover file-symlink and directory-symlink chains, chained
    external symlinks, foreign regular root files, preserved external user
    links, direct user links, and permission rollback.
  - Windows now moves `bin/nifec.exe` into transaction staging before handle
    verification/comparison and restores mismatches without clobbering; tests
    cover equal/foreign bytes, directory, reparse, marker-other, and rollback
    cases with staging cleanup.
  - Reran helper build, Linux helper tests, Windows manager/setup build + Wine
    tests, and full `tests/manager.py`; all passed.
- Confirmation review hardening of `ec04b8e`:
  - Linux path resolution processes components sequentially, expanding symlinks
    before applying `..` and falling back to lexical handling only after a
    missing prefix; tests cover external `alias/..` preservation and owned
    `alias/..` clearing.
  - User-link inspection treats only `ENOENT`/`ENOTDIR` as absent; other errors
    fail and roll back staged root link/removed version; test covers an
    unreadable user-link parent directory rollback.
  - Windows reparse uninstall regression now uses a target with byte-identical
    compiler bytes and asserts the entry remains a reparse point whose resolved
    target and target bytes are unchanged with no marker/staging.
  - Reran Linux helper build + tests, Windows manager/setup build + Wine tests,
    and full `tests/manager.py`; all passed.
- Limits: Windows runtime verification remains under Wine; native Windows
  UAC/GUI not exercised. Marker-loss ownership is conservative (target-chain
  checks on Linux, exact byte equality on Windows), so unrelated paths are
  intentionally left for manual cleanup. Restore-impossible races report an
  error and retain the displaced entry as backup rather than overwriting a
  concurrent path. Do not push or touch the original checkout.
