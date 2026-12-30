# Include form feed and vertical tab in Windows whitespace marker classification

## Goal

Treat Windows `.default` markers containing only ASCII whitespace, including
form feed (`\f`) and vertical tab (`\v`), as blank so marker classification and
`defaultVersion()` match Linux and follow the existing conservative blank-marker
path.

## Findings and evidence

- `packaging/windows/manager_core.cpp:68-80` `trim_ws` strips only space, tab,
  CR, and LF.
- `packaging/windows/manager_core.cpp:558` classifies `.default` as `Blank`
  using `trim_ws(text).empty()`, so `\f`/`\v`-only markers classify `NonBlank`.
- `packaging/windows/manager_core.cpp:2497-2500` `Manager::defaultVersion()`
  also uses `trim_ws`, returning the `\f`/`\v` bytes as a non-empty default id.
- NonBlank markers skip the conservative ownership branch in `updateDefault`,
  so `--default`/repair normal path can overwrite a foreign `bin/nifec.exe`.
  Apply also sees a non-empty `current` and skips auto-default, healing, and
  marker-loss cleanup branches.
- Linux `native/installer/nifeinstall.cpp:385-387` treats
  `" \t\r\n\f\v"` as blank.
- `tests/windows_manager.py:327-328` blank marker matrix covers only `b""` and
  `b" \t\r\n"`; `:499` Apply cleanup blank matrix has the same two inputs.

## Design

- Extend `trim_ws` in `packaging/windows/manager_core.cpp` to also trim leading
  and trailing `L'\f'` and `L'\v'`. Both `inspect_marker` and
  `defaultVersion()` use `trim_ws`, so blank classification and default id
  parsing stay consistent.
- Shared `trim_ws` callers reviewed for impact: Win32 error message cleanup,
  install root normalization, PATH membership/update token cleanup, SHA-256
  digest trimming/validation, HTTP URL parsing, response snippet cleanup,
  release digest/commit metadata, catalog library name/requires, component
  selection keys, and snapshot metadata. All only trim boundary whitespace or
  validate stricter content afterward; accepting boundary `\f`/`\v` is low risk.
- Extend `empty_marker_checks` blank matrix with
  `("FormFeed", b"\f")`, `("VerticalTab", b"\v")`, and
  `("FormFeedVerticalTab", b" \f\v\t")`. Existing matrix already covers
  `--default`, `--repair`, and `--install` with foreign, byte-identical, and
  missing compilers, preserving bytes/inode/mtime/tree/staging/status.
- Extend the Apply marker-loss cleanup matrix (`apply_cleanup_checks`, same
  blank marker inputs) with the same three cases so `\f`/`\v` markers do not
  skip owned compiler cleanup.
- Update `manager/README.md`, `plans/installation-manager.md`, and this plan.

## Scope and non-goals

- Production: `packaging/windows/manager_core.cpp` only.
- Tests: `tests/windows_manager.py` only (the two existing blank marker
  matrices).
- No Linux helper, Windows setup, UI, ABI, progress, or non-blank marker
  behavior changes.

## Work packages

| WP | Owner | Files | Deliverable |
| --- | --- | --- | --- |
| WP1 | implementer | `packaging/windows/manager_core.cpp`, `tests/windows_manager.py` | Trim `\f`/`\v` in `trim_ws`; add blank marker matrix cases. |
| WP2 | conductor/verifier | none | Build Windows manager/setup, run Wine Windows tests and full `tests/manager.py`, review diff. |
| WP3 | scribe | `manager/README.md`, `plans/installation-manager.md`, this plan | Document whitespace definition and record verification. |

WP1 runs first; WP2 and WP3 follow after verification evidence.

## Verification commands

```sh
python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-whitespace-build
NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build
```

## Acceptance criteria

- Windows `trim_ws` treats `\f` and `\v` like other ASCII whitespace.
- `\f`, `\v`, and mixed whitespace-only markers are blank for `inspect_marker`,
  `defaultVersion()`, explicit `--default`, `--repair`, `--install`
  auto-default/heal, and Apply marker-loss cleanup.
- Foreign compiler refusal preserves compiler/marker bytes, inode, mtime, tree,
  status, and staging for the new marker inputs; matching compiler heals
  marker only; missing compiler is recreated.
- Windows manager/setup build, Wine `tests/windows_manager.py`, and full
  `tests/manager.py` pass.
- Existing non-blank marker and whitespace tests continue to pass.

## Verification result

- `python3 packaging/windows/build_manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --work-dir /tmp/opencode/manager-win-whitespace-build` exited 0 and built `dist/windows/NifeInstallationManager.exe` and `dist/windows/NifeInstallationManagerSetup.exe`.
- `NIFE_REPO=/home/snobbledev/src/nife python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe` passed (`Windows manager and setup checks passed`, ~19 min with the six added Wine cases), including `\f`, `\v`, and mixed whitespace-only markers in `empty_marker_checks` and `apply_cleanup_checks`; existing marker, cleanup, setup, and worker checks passed.
- `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /home/snobbledev/src/nife-installation-manager/build` passed (`manager: PASS`; GUI runtime skipped without isolated Xvfb display).
- `git diff --check` passed.

## Assumptions and risks

- ASCII whitespace definition matches Linux (`" \t\r\n\f\v"`); other Unicode
  whitespace remains non-blank, consistent with both helpers.
- Windows runtime verification stays under Wine; native Windows UAC/GUI is not
  exercised.
- Do not push or touch other worktrees.
