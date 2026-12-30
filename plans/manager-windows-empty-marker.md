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

- In `Transaction::updateDefault`, classify `.default` from one opened regular
  non-reparse file handle (`FILE_FLAG_OPEN_REPARSE_POINT`), validating
  directory/reparse/device/disk attributes via `GetFileInformationByHandle`.
  Read the handle to EOF with a 64 KiB cap and treat it as blank only when its
  contents trim to empty. Preserve the existing reparse/directory/unsafe
  destination checks and non-empty marker behavior.
- Distinguish genuine missing markers (`ERROR_FILE_NOT_FOUND`/
  `ERROR_PATH_NOT_FOUND`) into the same conservative branch. Open/read failures
  (locked/unreadable marker), oversized markers, and unsafe handle types fail
  closed (`Cannot read default marker...`, `Default marker is too large`, or
  `Unsafe default compiler destination`) instead of falling through to the
  normal replace path. Fix `read_text_file` to propagate `ReadFile` failures
  and reject >64 KiB files instead of returning truncated/unverified contents
  (config, marker, metadata callers all benefit).
- Marker writes/removals revalidate the classified marker identity through the
  held handle and re-open the path before moving it into transaction staging,
  then verify the staged backup identity before publishing the replacement.
  Missing-marker replacement requires the destination still absent; concurrent
  changes fail closed and transaction rollback restores prior moves/staging.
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

Extend `tests/windows_manager.py` with `empty_marker_checks(cli, drive, env, cwd)` for
both empty (`b""`) and whitespace-only (`b" \t\r\n"`) markers across
`--default`, `--repair`, and `--install`:

- Foreign compiler: exit 1, error `Refusing to overwrite an unmanaged compiler`,
  foreign bytes/inode/mtime and marker bytes/inode/mtime unchanged, version tree
  and status intact, no staging leftovers.
- Byte-identical compiler: succeeds, marker restored to `1.0.0\n`, root compiler
  inode/bytes/mtime preserved (marker-only heal), version files intact.
- Missing compiler: succeeds, compiler recreated with expected bytes, marker
  restored, version files intact, no staging leftovers.
- Oversized markers (>64 KiB whitespace-only and whitespace with non-whitespace
  beyond the cap) with foreign compiler: all three commands fail with
  `Default marker is too large`, preserving foreign bytes/inode/mtime, marker
  bytes/inode/mtime, version tree, and staging cleanup.
- Locked/unreadable marker via Windows API fixture (`tests/windows_manager_hold.cpp`
  opens marker with share mode 0) with blank marker and foreign compiler: all
  three commands fail with `Cannot read default marker`, preserving foreign and
  marker bytes/inode/mtime, version tree, and staging cleanup. (Wine does not
  enforce byte-range locks on `ReadFile`, so the read-failure branch is covered
  by code inspection/oversized-read tests rather than a Wine lock test.)
- Existing non-empty marker heal/refusal tests and marker-loss uninstall tests
  continue to pass.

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
- Follow-up review fixes (`7737cee` + this commit): handle-based marker classification, fail-closed open/read/oversized handling, identity-validated marker staging/replacement, bounded `read_text_file`, Windows hold helper tests, and README table wording aligned. Rebuilt Windows manager/setup; reran Wine `tests/windows_manager.py` (passed `Windows manager and setup checks passed`, including >64 KiB whitespace/non-whitespace markers and share-denied locked marker tests) and full `tests/manager.py` (passed `manager: PASS`; GUI runtime skipped without isolated Xvfb display).
- Existing non-empty marker heal/refusal tests and marker-loss uninstall tests continued to pass.
- Limits: Windows runtime verification stays under Wine; native Windows UAC/GUI not exercised. Wine does not enforce byte-range locks on `ReadFile`, so the read-failure branch uses oversized-read coverage and code inspection; locked-marker coverage uses Windows share-mode denial. Do not push or touch the original checkout.

## Follow-up review hardening

- Review of `7737cee` found two race/read risks and one README inconsistency:
  1. Marker classification used separate `path_is_file`/`read_text_file`/replace
     path lookups; a marker deleted or locked between checks could be
     misclassified as non-blank and fall into the normal overwrite path.
  2. `read_text_file` returned true on `ReadFile` failure and silently stopped at
     64 KiB, so unreadable or oversized markers could be misclassified as blank.
  3. README table said first compiler auto-selects only when no `.default`
     exists.
- Fixed by handle-based marker classification, fail-closed open/read/oversized
  handling, identity-revalidated marker replacement/removal, bounded
  `read_text_file` error propagation, Windows hold helper tests, and README
  wording aligned at `manager/README.md:84`.

## Assumptions and limits

- Only regular markers whose contents read from the classified handle trim to
  empty within the 64 KiB cap are treated as missing; unreadable, locked,
  oversized, or non-empty markers fail closed or keep existing non-empty replace
  behavior.
- Byte equality with the target release compiler remains the conservative
  ownership evidence for blank/missing marker healing.
- Windows runtime verification runs under Wine; native Windows UAC/GUI is not
  exercised. Do not push or touch the original checkout.
