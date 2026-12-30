# Auto-default first compiler install on Linux

## Problem

Windows `apply` in `packaging/windows/manager_core.cpp` sets the default when
the root has no `.default` and the resulting install includes `compiler`.
The Linux helper only clears `.default` when the active release loses
`compiler`, so a first compiler install into an empty root stays `Installed`
with `Set default` visible until the user clicks it.

## Findings

- Windows condition: `current == release.id || (current.empty() &&
  selected.count(L"compiler"))`, applied through the same transaction as the
  version replacement; failure rolls back the installed version.
- Linux `native/installer/nifeinstall.cpp` exchanges/moves the staged tree in
  `publish`, then optionally calls `clearDefault`. `setDefault` already
  refuses an unrelated `root/bin/nifec` and updates `.default`,
  `root/bin/nifec`, and the user link, but overwrites `.default` without a
  backup and does not roll back later user-link failures.
- Existing Windows tests never assert the immediate default after first
  install; Linux tests call `set_default` explicitly and do not inspect the
  pre-default snapshot.

## Design

- Record the current `.default` marker before publishing install/repair.
- After publishing the version, in the same rollback-protected transaction:
  - clear default when the active release loses `compiler` (existing
    behavior);
  - set this release as default when no `.default` exists and the resulting
    component set includes `compiler`;
  - leave an existing default untouched otherwise. Library-only installs do
    not create `.default`.
- Make `setDefault` preflight bin/link/marker safety and back up the old
  marker, old root link, and user link state so failures restore the prior
  default before the outer `publish` rollback removes/restores the version.
- For an absent `~/.local/bin/nifec`, create the symlink directly with
  `create_symlink` so a racing path causes `EEXIST` and rolls back instead of
  being overwritten; keep staged atomic replacement only for an existing
  managed link pointing into the root.
- Reuse `publish` rollback for install, repair, and uninstall so a failed
  default publish never leaves the version installed.

## Tests

- `tests/installation_manager_linux.py`: assert returned snapshot
  `defaultVersion`, `isDefault`, `.default`, and both compiler links after a
  first compiler install; library-only install creates no default; explicit
  `set_default` is idempotent; default-loss-on-modify still clears; uninstall
  of the default clears it while another compiler release remains
  non-default; unrelated `root/bin/nifec` conflict fails and rolls back the
  installed version.
- `tests/windows_manager.py`: assert first compiler install immediately
  produces the default marker/status/compiler.
- `tests/manager.py` helper fixture: assert auto-default in the install
  snapshot.
- Update `plans/installation-manager.md` and `manager/README.md` to document
  shared auto-default semantics and transactional rollback.

## Scope

- Files: `native/installer/nifeinstall.cpp`,
  `tests/installation_manager_linux.py`, `tests/windows_manager.py`,
  `tests/manager.py`, `manager/README.md`,
  `plans/installation-manager.md`, this plan.
- Non-goals: Windows helper changes, UI changes, component model changes.
