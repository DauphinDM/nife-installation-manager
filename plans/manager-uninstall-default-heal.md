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
  - Linux removes `<root>/bin/nifec` only if it is a symlink whose target
    resolves into the removed `<root>/<version>` tree, and removes
    `~/.local/bin/nifec` only if it points at that owned root link or directly
    into the removed version tree. Links to another installed release,
    external/unrelated symlinks, regular files, and the marker itself are
    preserved. The root link is staged for rollback before the user link is
    removed; publish failure restores the removed version.
  - Windows removes `<root>/bin/nifec.exe` only if `bin` and the file are not
    reparse points and `open_regular_file`/`files_equal` confirm the file is
    byte-identical to the compiler inside the moved version backup. Foreign,
    different, directory, reparse, or unreadable copies are preserved and
    uninstall still succeeds. Removal uses the existing `Transaction` move
    log; failures restore the version and compiler copy, and staging is removed.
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
- Limits: Windows runtime verification remains under Wine; native Windows
  UAC/GUI not exercised. Marker-loss ownership is conservative (lexical symlink
  target checks on Linux, exact byte equality on Windows), so unrelated paths
  are intentionally left for manual cleanup. Do not push or touch the original
  checkout.
