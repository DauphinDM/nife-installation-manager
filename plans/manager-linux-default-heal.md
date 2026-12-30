# Heal Linux default compiler links on repair/apply

## Problem

Linux `repair` and `install` (Apply) do not restore default compiler links when
`.default` already names release X and X retains `compiler`.
`nifeinstall` only clears default when the active release loses `compiler` or
auto-defaults an empty root. If `root/bin/nifec` or `~/.local/bin/nifec` is
missing, broken, or points at another installed release, Repair/Apply reports
success while default wiring stays broken. The UI hides `Set default` for the
current default release, matching core `CanSetDefault`, so the user cannot
repair it from the UI. Windows parity always calls `updateDefault` when
`current == release.id`.

## Findings

- `native/installer/nifeinstall.cpp:745-750`: post-publish transition only
  clears default on compiler removal and sets default on empty root. Active
  release retaining/acquiring `compiler` is a no-op.
- `setDefault` (`native/installer/nifeinstall.cpp:522-591`) already validates
  installed/executable compiler, related root link or absence, safe marker,
  replaces the managed root link, updates an absent or root-managed user link,
  and refuses unrelated root links / unsafe markers. It does not clobber an
  unrelated user path (leaves it untouched).
- `publish` (`native/installer/nifeinstall.cpp:613-628`) runs the transition
  under rollback: `RENAME_NOREPLACE` publish moves the new tree into a fresh
  target and rolls back by moving it back to the staging path;
  `RENAME_EXCHANGE` swaps the old/new trees and rolls back by swapping again.
  A throwing `setDefault` therefore restores the prior version tree intact and
  surfaces the error. `setDefault` itself restores prior link/marker state on
  its own failure.
- Windows parity: `packaging/windows/manager_core.cpp:2363-2367` always calls
  `updateDefault` when `current == release.id`.

## Design

- In the post-publish transition, keep existing branches:
  - `active && !wanted.contains("compiler")`: clear default (existing).
  - `wanted.contains("compiler") && (active || activeVersion.empty())`:
    call `setDefault(root, version)` (heals active release and preserves
    auto-default on empty root).
  - Otherwise preserve the existing default.
- `setDefault` is idempotent: it restores a missing/misdirected managed root
  link and an absent/managed user link, rewrites `.default`, and respects
  no-clobber rules for unrelated root links/user files. A conflict throws
  `Refusing to overwrite an unrelated compiler`; `publish` rolls back the
  version publish and the error reaches the caller.
- No changes to Windows helper or UI.

## Work packages

1. Helper implementer: `native/installer/nifeinstall.cpp` only.
2. Test implementer: `tests/installation_manager_linux.py` only. Extend
   `exercise_defaults`/`flow_root` or add a flow covering:
   - Repair after deleting root and user links restores `.default`, snapshot
     `defaultVersion`, and both links to stable compiler.
   - Install nightly compiler, misdirect/delete root or user link, repair
     stable -> both links return to stable; nightly remains installed and
     non-default.
   - Delete user link then install/Apply stable with compiler retained ->
     user link restored.
   - Optional conflict/rollback: replace root link with unrelated regular file;
     repair fails with refusal, installed version/snapshot/files remain intact,
     no marker/link mutation.
3. Scribe: `manager/README.md`, `plans/installation-manager.md`, this plan.
   Document default healing on install/repair and conflict rollback.

## Verification

```
cmake -S . -B build-helper -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build-helper --target nifeinstall --parallel
python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-linux-heal/build-helper
```

## Assumptions and limits

- User link pointing outside the install root is unrelated and remains
  untouched (no-clobber); root link conflict fails clearly and rolls back.
- Error wording stays consistent with `setDefault`: `Refusing to overwrite an
  unrelated compiler`.
- Do not push or touch the original checkout; commit on the task branch only.
