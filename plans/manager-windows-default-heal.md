# Heal Windows default compiler after `.default` loss

## Problem

On Windows, `packaging/windows/manager_core.cpp:2118-2137` refuses to update
the default compiler whenever `<root>/bin/nifec.exe` exists without a regular
`<root>/.default` marker:

`path_exists(exe) && !path_is_file(marker)` -> `Refusing to overwrite an
unmanaged compiler`.

Repair/apply (`current.empty()` with selected `compiler`, lines 2363-2367) and
explicit `--default` (`setDefault`, lines 2395-2398) therefore fail after marker
loss even when the copy is the manager-written compiler. Linux accepts a
managed root link and heals a missing marker (`nifeinstall.cpp:522-533,745-750`).

## Design

- Keep marker-present behavior unchanged: an existing regular `.default`
  marker preserves the current managed overwrite path.
- When `.default` is absent but `bin/nifec.exe` exists, accept it only if
  `bin/nifec.exe` is a regular non-reparse file whose bytes exactly match the
  target release's `bin/nifec.exe` being set as default. Restore only the
  marker in this branch; do not replace the existing compiler file.
- If existing bytes differ, are unreadable, or match cannot be established,
  keep refusing with `Refusing to overwrite an unmanaged compiler: <exe>`.
  Leave the file, marker state, and version tree untouched; outer transaction
  rollback restores the version tree on repair/apply failure.
- Missing `bin/nifec.exe` continues through the normal copy path and heals
  both compiler copy and marker.
- Marker-present, reparse/directory checks, private helper ABI, UI, and default
  selection rules do not change.

## Work packages

1. Implementer (`packaging/windows/manager_core.cpp`): add exact byte compare
   and conservative marker-loss acceptance in `Transaction::updateDefault`.
2. Test implementer (`tests/windows_manager.py`): extend Wine CLI lifecycle:
   - marker loss + matching compiler -> `--default`, `--repair`, and
     `--install` apply heal marker; compiler bytes and installed tree remain.
   - marker loss + foreign compiler -> `--default` and `--repair` fail with
     refusal, foreign bytes remain, installed tree/status intact, no marker or
     staging directory remains.
   - marker loss + deleted compiler -> `--default` and `--repair` restore both.
3. Scribe: update `manager/README.md`, `plans/installation-manager.md`, this
   plan with verified behavior.
4. Conductor: build Windows manager/setup, run Wine Windows tests, run full
   manager tests, integrated review, commit.

## Verification

```
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-heal-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build
```

## Verification result

- Windows manager/setup build succeeded (`NifeInstallationManager.exe`, `NifeInstallationManagerSetup.exe`).
- Wine `tests/windows_manager.py` passed, including marker-loss heal and refusal cases.
- Full `tests/manager.py` passed.
- Integrated review finding fixed: marker-loss ownership check opens regular files
  with `FILE_FLAG_OPEN_REPARSE_POINT`, rejects reparse/directory/device handles, and
  holds the existing compiler handle through marker restore; build and both test
  suites reran and passed.
- Follow-up tests cover equal-length byte mismatch, >64 KiB multi-chunk comparison
  (exact match heals; one-byte tail change refused), directory at `bin/nifec.exe`,
  and a Windows API `CreateSymbolicLinkW` reparse point refused with
  `Unsafe default compiler destination` while preserving marker state, version
  tree, and staging cleanup. The Windows Wine tests and full manager tests reran
  and passed.
- Limits: Windows runtime verification stays under Wine; native Windows UAC/GUI not exercised.

## Assumptions and limits

- Byte equality with the target release compiler is sufficient ownership
  evidence for missing-marker recovery; identical replacement is harmless.
- Marker present continues to trust the marker even if the compiler bytes
  differ, matching existing behavior.
- Windows runtime verification stays under Wine; native Windows UAC/GUI not
  exercised. Do not push or touch the original checkout.
