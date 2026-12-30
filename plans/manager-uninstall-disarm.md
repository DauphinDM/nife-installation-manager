# Disarm uninstall confirmation on remaining actions

## Goal

Make the two-click uninstall confirmation reset consistently after ~4 seconds
or any other valid action, per `manager/README.md` and
`plans/native-manager.md`.

## Findings

- Host actions refresh, select-all, install, repair, set-default, and
  open-folder call `DisarmUninstall`, and core release selection/apply paths
  also clear it.
- Component `change` events only call `ToggleComponent`, which never clears the
  armed state.
- Component filter `input` only calls `SetComponentFilter`, which never clears
  the armed state.
- Clicking the already-selected release returns early in both host
  `select-release` handling and core `SelectSlot` before disarming, so the
  confirmation stays armed and the next uninstall click acts as the second
  click.

## Design

- Clear `UninstallArmed` and `UninstallTicks` in core `ToggleComponent` and
  `SetComponentFilter` after validation succeeds, and in `SelectSlot` after
  `CanSelectRelease` succeeds but before the same-slot early return. Invalid or
  unavailable calls keep the prior state.
- Host `select-release` renders actions when `SelectSlot` reports no selection
  change so the same-slot disarm refreshes the uninstall label and `armed`
  class without reloading the catalog.
- Reject malformed component `change` values in the host (only boolean
  `true`/`false`) before calling core, matching the existing input/select ID and
  filter-string validation so malformed events cannot clear confirmation.
- Keep existing disarm call sites and the ~4 second tick expiry unchanged.

## Scope

- Files: `manager/src/manager_core.nife`, `manager/src/main.nife`,
  `tests/apps/manager_core.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, `plans/native-manager.md`, this plan.
- Non-goals: helper protocol, UI markup/styles, other confirmation flows.

## Verification

- Core tests arm via `ClickUninstall == 1`, exercise `ToggleComponent`,
  `SetComponentFilter`, and same-slot `SelectSlot` individually (asserting
  disarmed and zero ticks), then re-arm and assert `ClickUninstall == 2`; keep
  the expiry test.
- Host probe arms through the UI click event, sends real-format component
  change, filter input, and same-slot select-release events, and checks the
  state, latest `uninstall` label, armed class removal, and no helper request.
  Malformed events must leave confirmation armed; re-armed second click must
  send the uninstall command.
- Run `tests/apps/manager_core.nife` on Linux and Wine plus full
  `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife
  --build-dir /home/snobbledev/src/nife/build --helper-build-dir
  /home/snobbledev/src/nife-installation-manager/build`.
