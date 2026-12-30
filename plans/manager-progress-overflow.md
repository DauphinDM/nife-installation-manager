# Fix manager progress byte overflow

## Goal

Make helper `progress` events report the correct 0..100 percentage when
`done`/`total` are byte counts up to the Windows helper's 256 MiB cap, instead
of overflowing signed `i32` and wrapping the bar value.

## Findings

- `HandleProgress` in `manager/src/main.nife` parsed `done` and `total` as
  `i32` and computed `(done * 100) / total`, which overflows signed `i32` once
  `done > 21,474,836` (~20.5 MiB). Toolchain downloads reach tens of MiB.
- Existing semantics were: `total > 0` required; `done >= total` -> 100;
  `done > 0` -> truncating integer division; otherwise 0. Negative or zero
  totals and non-positive `done` therefore reported 0.
- The Linux helper reports small steps, so existing tests did not reach the
  overflow threshold.

## Design

- Add pure `MC.ProgressPercent(i32 done, i32 total)` in
  `manager/src/manager_core.nife`: return 0 for `total <= 0` or `done <= 0`,
  100 for `done >= total`, otherwise compute `(((done as i64) * 100) /
  (total as i64)) as i32`, giving floor/truncation in 0..99. `i32` parsing and
  its 2,147,483,647 cap stay unchanged in `ParseIntToken`.
- Call the helper from `HandleProgress`; keep `SendProgress` and the progress
  bar UI unchanged.
- Leave the helper protocol, ABI, and toolchain helpers untouched.

## Scope

- Files: `manager/src/manager_core.nife`, `manager/src/main.nife`,
  `tests/apps/manager_core.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol/ABI changes, progress bar markup/styles, status
  message handling, changing the `i32` parse cap.

## Verification

- Core tests cover the helper directly: small 0/1 and 1/1, zero/negative
  totals, negative `done`, truncation, boundary counts around `21,474,836`,
  `done >= total`, and `i32` max.
- Host probe sends synthetic progress events through `HandleHelperMessage` and
  asserts the latest progress command value: `24000000/25000000` -> 96,
  `21474837/25000000` -> 85, `21474837/21474838` -> 99,
  `21474837/21474837` -> 100, `5/0` -> 0, `0/1` -> 0, `1/1` -> 100, and
  negative `done`/`total` -> 0.
- Run `tests/apps/manager_core.nife` on Linux and Wine via
  `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife
  --build-dir /home/snobbledev/src/nife/build --helper-build-dir
  /home/snobbledev/src/nife-installation-manager/build`, which also builds and
  runs the host probe and the rest of the manager checks.
