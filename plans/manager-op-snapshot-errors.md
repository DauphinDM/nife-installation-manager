# Handle invalid operation snapshot responses

## Goal

Make successful install/repair/uninstall/set-default responses with an invalid,
oversized, or unappliable snapshot show the snapshot error banner and status,
preserve prior loaded state, and leave the UI idle.

## Findings

- Operation success paths validate a returned snapshot after removing the
  pending request, but invalid/apply-failed branches leave the prior progress
  status and the oversized branch returns before `RenderAll`, leaving
  progress visible and actions disabled.
- Snapshot-only handling already sets `Could not read installed versions` for
  invalid, oversized, and apply-failed responses.
- Validated operation snapshot responses should never request the catalog on
  failure; the prior catalog remains ready.

## Design

- Route invalid, oversized, and apply-failed operation snapshot handling
  through one helper that shows the existing error banner text, sets status
  `Could not read installed versions`, locks status, and calls `RenderAll`.
- Keep the existing validation-before-copy order so invalid and oversized
  responses preserve `snapshotDoc`, root, releases, and catalog state. The
  helper never calls `MaybeRequestCatalog`; pending was already removed.
- Note: an apply failure is unreachable after `SnapshotResponseValid` because
  `ApplySnapshot` rechecks a subset of the same document/root conditions.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol, core validators, snapshot-only branch, UI layout.

## Verification

- Host probe operation cases: invalid response preserves prior snapshot/root/
  catalog, locks status, shows banner and latest status, hides progress,
  re-enables actions, and sends no helper request; oversized response does the
  same with the too-large banner; apply-failed message case is not injectable.
- Full `tests/manager.py` run covering builds, core tests, host probe,
  packaging, helper fixtures, and isolated GUI smoke.
