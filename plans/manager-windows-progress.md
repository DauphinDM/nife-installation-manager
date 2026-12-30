# Normalize Windows helper progress to operation-global units

## Goal

Make Windows manager helper `install` and `repair` progress monotonic from 0
to 100 across download, verify, extract, install, and done without changing
phase names, messages, or the helper ABI. Linux progress stays untouched.

## Findings

- `packaging/windows/manager_core.cpp` emits phase-local values:
  - `download` uses `n / release.assetSize` (reaches 100%), then `verify`
    resets to `0 / 1`.
  - `extract` emits `(i + 1) / count` (resets to near 0%, reaches 100%), then
    `install` resets to `0 / 1`.
  - `done` emits `1 / 1` (100%).
  - Repair shares `apply` with install, so it has the same resets.
- The UI ignores `phase` and only converts `done`/`total` through
  `MC.ProgressPercent` (`manager/src/main.nife:883-899`,
  `manager/src/manager_core.nife:418-423`), so those resets move the bar
  backwards mid-operation.
- Linux (`native/installer/nifeinstall.cpp:947-969`) already emits
  operation-global steps (`0/3`, `1/3`, `2/3`, `3/3`).
- `tests/windows_manager.py` `worker_checks` only checks
  `0 <= done <= total` for progress events and only runs `install`, not
  `repair`.
- Other Windows emitters checked:
  - `refresh` emits `download 0/1` then `done 1/1` (monotonic 0..100).
  - `uninstall` emits `remove 0/1` then `done 1/1` (monotonic 0..100).
  - Download failures and cancellation (`Worker::progress` throwing
    `"Operation cancelled"` for non-`done` phases when stopped) do not emit a
    resetting progress event.
  - `verify 0/1` is the reset emitter and moves to operation-global units.
- The helper bridge retains the ABI, phase labels, and messages; the existing
  63-event queue limit and UI progress conversion are outside this fix.

## Design

Use total `300` for Windows install/repair progress, matching the suggested
operation-global scale:

- Add an overflow-safe scaled-ratio helper in
  `packaging/windows/manager_core.cpp` using 128-bit intermediate arithmetic:
  `total <= 0` or `done <= 0` returns 0; `done >= total` returns the scale;
  otherwise `done * scale / total`.
- `download`: emit `ratio(n, release.assetSize, 100)` over `300`. A zero
  `assetSize` stays at 0; byte counts at or above `assetSize` cap at 100.
  Starting `n = 0` emits 0.
- `verify`: emit `100 / 300`. Message stays `Verifying SHA-256`.
- `extract`: emit `100 + ratio(i + 1, count, 100)` over `300`, guarded for
  zero `count`; values stay in 100..200 and each successive update is
  non-decreasing. Messages stay `Extracting <name>`.
- `install`: emit `200 / 300`. Message stays `Installing <release>`.
- `done`: emit `300 / 300`. Message stays `Installed <release>`.
- `repair` goes through the same `apply` path, so it gets the same sequence.
- Keep refresh/uninstall/error/cancel behavior and all Linux code unchanged.

With UI `ProgressPercent`, the fixture sequence maps to non-decreasing
operation percentages: download 0..33%, verify 33%, extract 33..66%, install
66%, done 100%.

## Scope

- Production: `packaging/windows/manager_core.cpp` only.
- Tests: `tests/windows_manager.py` `worker_checks`:
  - Add a `repair` request for version `1.0.0` after the successful install and
    keep the existing state assertions/cleanup.
  - Keep `0 <= done <= total` and operation checks for every progress event.
  - For both `install` and `repair`, compute
    `done * 100 // total` per event and assert the sequence is non-decreasing,
    first value >= 0, final value == 100.
  - Assert phase sequence and messages stay unchanged:
    `download` -> `verify` -> `extract` -> `install` -> `done`, with
    `Downloading <asset>`, `Verifying SHA-256`, `Extracting ` prefix,
    `Installing 1.0.0`, `Installed 1.0.0`.
  - Assert download emits start/end granularity events and extract emits
    per-entry granularity events.
- Docs: `manager/README.md`, `plans/installation-manager.md`, this plan.
- Non-goals: UI changes, Linux helper changes, ABI/protocol changes, phase
  rename, message wording changes, refresh/uninstall progress redesign.

## Work packages

| WP | Owner | Files | Deliverable |
| --- | --- | --- | --- |
| WP1 | implementer | `packaging/windows/manager_core.cpp` | Normalize install/repair progress to total 300 with guards and helpers. |
| WP2 | implementer | `tests/windows_manager.py` | Extend `worker_checks` for monotonic install/repair progress, phases, messages, granularity. |
| WP3 | scribe | `manager/README.md`, `plans/installation-manager.md`, this plan | Document Windows operation-global progress and record verification. |
| WP4 | verifier | none | Build Windows manager/setup and run Wine + full manager tests. |
| WP5 | reviewer | none | Integrated diff review for monotonicity, guards, regressions, missing evidence. |

WP1, WP2, and WP3 draft changes are disjoint and can run in parallel. WP4
and WP5 run after integration; fixes return to the owning writer.

## Verification commands

```sh
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-progress-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build
```

## Acceptance criteria

- Windows install and repair progress events all satisfy
  `0 <= done <= total`; `done * 100 // total` is non-decreasing, starts >= 0,
  ends at 100.
- Download progress starts at 0, bounds at 100, never divides by zero, and
  retains multiple progress events for a chunked download.
- Extract first update is >= 100 and <= 200; all extract updates are <= 200 and
  non-decreasing; multiple entries produce multiple granularity events.
- Phase names and messages for download/verify/extract/install/done are
  unchanged; repair emits the same normalized sequence.
- Windows build succeeds, `tests/windows_manager.py` passes, and full
  `tests/manager.py` passes.
- Linux helper and UI files remain untouched.

## Verification result

- Windows build (`python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-progress-build`) exited 0 (~22s) and produced `dist/windows/NifeInstallationManager.exe` and `dist/windows/NifeInstallationManagerSetup.exe`.
- `NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe` passed (initial run ~369s), then passed again after assertions were tightened to check `total` 300 and exact `verify`/`install`/`done` `done` values for both `install` and `repair`.
- Full `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build` exited 0 (~11s): UI/native layout, Linux app staging, Windows app compile/staging, Linux core, Windows core under Wine, host probe, packaging, and helper fixtures passed; GUI runtime skipped (no isolated Xvfb display available).
- Integrated review found one test gap: `tests/windows_manager.py` did not assert `total` 300 or exact phase `done` values. Fixed in `tests/windows_manager.py` and reran the Windows test; it passed.
- Limits: Windows runtime verified under Wine only; native Windows UAC/GUI not exercised. Zero `assetSize` and over-`assetSize` clamp branches are guarded in code but not integration-tested. Linux helper and UI remained untouched. `git diff --check` clean.

## Assumptions and risks

- Total 300 is the chosen operation-global scale; the UI's existing integer
  `ProgressPercent` renders it monotonically without UI edits.
- A release with `assetSize <= 0` keeps download progress at 0 before the
  existing failure paths handle invalid metadata; no divide-by-zero.
- Download byte counts above `assetSize` cap at 100 so a mismatched response
  cannot move the bar backwards or past the download segment.
- Windows runtime verification remains under Wine; native Windows UAC/GUI is
  not exercised. Do not push or touch the original checkout.
