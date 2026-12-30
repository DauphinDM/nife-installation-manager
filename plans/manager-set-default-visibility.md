# Hide Set as default for installed releases without the compiler

## Goal

Stop the manager from showing a visible, disabled `Set as default` action when
the selected release is installed but has no `compiler` component. The action
is inapplicable for such releases and must be hidden, matching the UI contract
that inapplicable actions are hidden rather than greyed out.

## Findings

- `manager/src/main.nife` derives `set-default` visibility from
  `installed && !IsDefault` only. It ignores `HasCompiler`.
- `MC.CanSetDefault` in `manager/src/manager_core.nife` already requires
  `HelperReady`, no pending request, an installed release with `HasCompiler`,
  and not `IsDefault`; it disables the button correctly but cannot hide it.
- A compilerless installed release is reachable by installing only libraries
  (`nifeinstall` allows a library-only desired set), or by modifying the
  default release and unticking `Compiler` (which also clears default).
- Existing core tests cover only a default compiler release; no host test
  checks action visibility for an installed compilerless release.
- `docs/ui-design.md` says inapplicable actions are hidden, not greyed out;
  `manager/README.md` says `set_default` applies to installed releases with the
  compiler.

## Design

- In `RenderActions`, change `set-default` visibility to
  `installed && s.Releases[s.SelectedSlot].HasCompiler && !s.Releases[s.SelectedSlot].IsDefault`.
  Keep `installed` first for short-circuit safety on an invalid selection.
- Leave disabled state driven by `!MC.CanSetDefault(s)`. Visibility must not use
  `CanSetDefault` because a pending `set-default` operation would hide the
  `Setting...` label.
- Clarify in `manager/README.md` that `Set as default` is hidden for the
  current default and for installed releases without the compiler.
- Add core coverage for a non-default installed release with only `lib-math`
  (`Installed`, no `HasCompiler`, `CanSetDefault` false, `CanRepair` and
  `CanUninstall` true), then add `compiler` and verify `HasCompiler` and
  `CanSetDefault` become true.
- Add host-probe coverage that refreshes and loads a catalog for three cases:
  no-default compilerless installed release (hidden and disabled, repair and
  uninstall visible), non-default compiler installed release (visible and
  enabled), and current default release (hidden).

## Scope

- Files: `manager/src/main.nife`, `manager/README.md`,
  `tests/apps/manager_core.nife`, `tests/apps/manager_host_probe.nife`,
  this plan.
- Non-goals: `CanSetDefault` changes, helper ABI/protocol changes, install
  validation changes, UI markup changes, packaging changes.

## Verification

- Core tests: compile and run Linux core test; Windows core test under Wine.
- Host probe: runs as part of `tests/manager.py`.
- Full check: `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`.
