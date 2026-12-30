# Treat Windows empty/whitespace `.default` markers as missing conservatively

## Problem

`packaging/windows/manager_core.cpp:2339-2342` trims `.default` contents, so an
empty or whitespace-only regular marker reports no default version. Snapshot
shows the installed compiler as non-default, install/repair auto-defaults a
selected compiler, and explicit set-default calls `Transaction::updateDefault`.

The ownership guard in `updateDefault` only runs when `!path_is_file(marker)`
(`:2186`). A regular empty/whitespace-only marker passes `path_is_file`, skips
the conservative byte-comparison branch, and falls into the normal replace path
which overwrites an existing foreign `<root>/bin/nifec.exe`. The missing-marker
path already refuses foreign compiler bytes with `Refusing to overwrite an
unmanaged compiler`; the contract documents foreign compiler protection.

Reachable flow: installed compiler release, truncated/empty `.default`, foreign
`<root>/bin/nifec.exe`; UI/status shows no default; Set default or
repair/apply destructively overwrites the foreign compiler.

## Design

- In `Transaction::updateDefault`, read a regular `.default` marker and treat
  it as a blank marker only when its contents trim to empty. Preserve non-empty
  marker behavior and the existing reparse/directory/unsafe destination checks
  unchanged.
- For blank markers, use the conservative missing-marker ownership path:
  - Existing `<root>/bin/nifec.exe` matching target release compiler bytes
    exactly: restore only `.default` to `<id>\n`; leave compiler bytes, inode,
    and mtime untouched.
  - Missing `<root>/bin/nifec.exe`: recreate the compiler copy and restore the
    marker through the normal path.
  - Foreign, different, unreadable, directory, or reparse compiler entries:
    fail with `Refusing to overwrite an unmanaged compiler` (or the existing
    `Unsafe default compiler destination` for directory/reparse entries),
    preserving foreign bytes/inode/mtime, marker bytes, and version tree.
    Transaction rollback restores the version publish and cleans staging.
- Apply the behavior to explicit `--default`, `--repair`, and `--install`
  auto-default/active-default paths because they share `updateDefault`.
- Do not route blank markers into destructive `updateDefault(root, L"")`
  clearing: `defaultVersion()` reports empty, uninstall keeps its existing
  conservative marker-loss byte-compare path, and `updateDefault` with an empty
  id refuses a blank marker with an existing compiler instead of clearing it.
- No UI, ABI, Linux helper, or non-empty marker behavior changes.

## Tests

Extend `tests/windows_manager.py` with `empty_marker_checks(cli, drive)` for
both empty (`b""`) and whitespace-only (`b" \t\r\n"`) markers across
`--default`, `--repair`, and `--install`:

- Foreign compiler: exit 1, error `Refusing to overwrite an unmanaged compiler`,
  foreign bytes/inode/mtime and marker bytes/inode/mtime unchanged, version tree
  and status intact, no staging leftovers.
- Byte-identical compiler: succeeds, marker restored to `1.0.0\n`, root compiler
  inode/bytes/mtime preserved (marker-only heal), version files intact.
- Missing compiler: succeeds, compiler recreated with expected bytes, marker
  restored, version files intact, no staging leftovers.
- Existing non-empty marker heal/refusal tests continue to pass.

## Work packages

1. Implementer: `packaging/windows/manager_core.cpp` conservative blank-marker
   handling and empty-id guard.
2. Test implementer: `tests/windows_manager.py` empty/whitespace marker matrix.
3. Scribe: `manager/README.md`, `plans/installation-manager.md`, this plan.
4. Verifier: rebuild Windows manager/setup, run Wine Windows tests and full
   `tests/manager.py`; record commands and results here.

## Verification commands

```sh
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-empty-marker-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build
```

## Verification result

- Windows manager/setup build succeeded: `dist/windows/NifeInstallationManager.exe`
  and `dist/windows/NifeInstallationManagerSetup.exe`.
- `NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe` passed (`Windows manager and setup checks passed`), including the empty and whitespace-only marker matrix for `--default`, `--repair`, and `--install` with foreign, byte-identical, and missing compiler files.
- Full `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build` passed (`manager: PASS`; GUI runtime skipped without isolated Xvfb display).
- Existing non-empty marker heal/refusal tests and marker-loss uninstall tests continued to pass.
- Limits: Windows runtime verification stays under Wine; native Windows UAC/GUI not exercised. Do not push or touch the original checkout.

## Assumptions and limits

- Only regular markers whose decoded contents trim to empty are treated as
  missing; unreadable markers and non-empty markers keep existing behavior.
- Byte equality with the target release compiler remains the conservative
  ownership evidence for blank/missing marker healing.
- Windows runtime verification runs under Wine; native Windows UAC/GUI is not
  exercised. Do not push or touch the original checkout.
