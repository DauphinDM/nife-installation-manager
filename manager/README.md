# Nife Installation Manager UI

`manager/` is the single Installation Manager app for Linux and Windows. It is
built with Nife and the native `Neat` XML/CSS UI library; Linux renders through
GTK 3 (`libneatui.so`) and Windows through Win32/GDI (`neatui.dll`). It talks to
a platform `nifeinstall` helper and has no WebFrame import, `.nwap` pack, or
embedded browser.

## Architecture

| File | Role |
| --- | --- |
| `app.ui.xml`, `app.ui.css` | Native Neat layout and blue blocky theme. Dark by default; `.neat-theme-light` variables support `<ui theme="light">`. |
| `icon.png`, `icon.svg` | Canonical blocky cyan-to-blue Nife mark for the brand header and Linux/Windows packaging. |
| `src/main.nife` | Neat host window loop, `nifeinstall` C ABI calls, UI command generation, filter/event handling, progress/error handling, and action gating. |
| `src/manager_core.nife` | Pure Nife state machine, JSON protocol parsing, component grouping/filter matching, request builders, selection, and gating predicates. It has no Neat/native imports and is tested independently. |
| `packaging/linux/build_manager.py` | Uses `nifec`/`neatui` from a Nife checkout/build and builds `nifeinstall` from this repository; compiles the manager; stages helpers/UI into a portable app directory and validates no WebFrame artifact is present. |
| `packaging/windows/build_manager.py` | Builds the Windows `nifeinstall.dll`, wrapper/CLI `NifeInstallationManager.exe`, native `NifeManagerApp.exe`, `neatui.dll`, UI assets, and setup payload. |
| `tests/manager.py` | Deterministic app build/staging/ELF checks, UI/native layout checks, Linux + Wine pure-Nife core tests, packaging check, helper fixture integration, and optional Xvfb GUI smoke (skips without an isolated display). |
| `tests/manager_windows_ui.py` | Native Windows UI smoke for CI: launches the wrapper, waits for a catalog request, finds the `Nife.Neat.Native.1` window, closes it cleanly, and exercises the CLI lifecycle. |

`main.nife` builds every screen update as a host JSON command sent through
`Neat.SendBuffer` (`update`, `value`, batched `visible`, and `class`) and
correlates helper responses by request id. Helper async `progress` events drive
the 0..100 progress bar and update status text only while status is unlocked,
so pinned errors and operation results are not overwritten. Progress `done` and
`total` tokens are parsed as `i32` and converted with `MC.ProgressPercent`
using 64-bit scaling: `total <= 0` or `done <= 0` yields 0, `done >= total`
yields 100, and other values truncate to 0..99, so byte counts above 21,474,836
do not overflow. On Windows, helper `install` and `repair` progress is
operation-global with `total` 300: `download` 0..100, `verify` `100/300`,
`extract` 100..200, `install` `200/300`, `done` `300/300`; phase labels,
messages, and the helper ABI are unchanged (see
[plans/manager-windows-progress.md](../plans/manager-windows-progress.md)).
`refresh` and `uninstall` keep their `0/1` -> `1/1` progress, the Linux helper
is unchanged, and the UI still converts `done`/`total` through
`MC.ProgressPercent`. Errors appear in the native banner and status line.

On Windows, `NifeInstallationManager.exe` is a small wrapper/CLI with icon and
manifest. Launching it without CLI arguments starts `NifeManagerApp.exe` (the
same Neat manager sources) from the install directory with `neatui.dll`,
`nifeinstall.dll`, `app.ui.xml`, `app.ui.css`, and `icon.png` beside it.

The helper protocol used is `nifeinstall` ABI v1 (`native/installer/nifeinstall.h`):
`snapshot`, `refresh`, `catalog`, `install`, `repair`, `uninstall`,
`set_default`, and `open_folder`. Requests are `{"id":N,"command":"..."}` JSON
objects; responses carry `ok`, `data` or `error`; progress events carry
`operation`, `phase`, `done`, `total`, and `message`.

### Neat helper additions used by this app

`native/neat` gained general host-command capabilities required by this UI
(documented in `native/neat/README.md` and `tools/neat/README.md`):

- `value` updates `<progress>` (fraction for GTK `GtkProgressBar`, `PBM_SETPOS`
  on Win32) in addition to input/select/slider/checkbox/disabled.
- `update` text also updates `<checkbox>` labels.
- `class` and `visible` accept an optional `"ids"` array to target multiple
  nodes with a single rebuild; the manager batches row visibility changes so
  catalog/filter/refresh updates do not rebuild once per row.

`lib/Json.nife` gained general bounded helpers used by the host parser:
`IsValidRange`, `TryGetField`/`TryGetFieldBytes`/`TryGetFieldValidBytes`,
`ArrayLengthBytes`/`ArrayLengthValidBytes`,
`ArrayItemBytes`/`ArrayItemValidBytes`, and `DecodeStringBytes`. Existing
`Json` APIs and catalog counts are unchanged.

## UI controls and stable ids/actions

Root: `<ui title="Nife Installation Manager" width="1200" height="780"
theme="dark" name="nife-installation-manager">`.

| Id | Action / event | Purpose |
| --- | --- | --- |
| `refresh-releases` | `refresh-releases` | Send `snapshot` and `refresh` to reload installed versions and releases. |
| `release-0`..`release-7` | `select-release` click (id identifies slot) | Select a release card; host loads its `catalog`. |
| `component-filter` | `input` | ASCII case-insensitive filter over decoded component name/description JSON string content (including escaped `/`, `"`, `\`, and Unicode), updating visible rows and match note. |
| `comp-compiler`, `comp-libraries`, `comp-examples`, `comp-engine`, `comp-docs` | `change` (id identifies component) | Standard component selection. |
| `comp-lib-0`..`comp-lib-47` | `change` (id identifies component) | Library component selection (up to 48 catalog libraries), ordered by catalog group. |
| `select-all` | `select-all` | Select all valid components or clear all. |
| `install` | `install` | Primary button; label `Install`/`Apply changes`; sends `install` with selected component ids. |
| `repair` | `repair` | Sends `repair` for the selected installed release. |
| `uninstall` | `uninstall` | Two-click confirmation (`Click again to uninstall`, resets after ~4 s or another action); sends `uninstall`. |
| `set-default` | `set-default` | Sends `set_default` when the installed release has the compiler; hidden for installed releases without the compiler or the current default. First compiler installs are auto-selected as default on both platforms when `.default` is absent or holds no version id; Linux install/repair reclassifies `.default` freshly at publish and heals default links only when it names the applied release while preserving any concurrently changed default, and Windows install/repair and set-default heal a missing or regular empty/ASCII-whitespace-only `.default` (space, tab, CR, LF, form feed, vertical tab) when an existing compiler copy matches the target release, and restore a missing compiler copy. |
| `open-folder` | `open-folder` | Sends `open_folder` for the install root. |
| `banner-dismiss` | `dismiss-banner` | Hides the error banner. |

Display/status ids updated by the host: `release-slot-0`..`release-slot-7`
(containers; `selected` marks the current one), the `detail` text of each
`release-N` (`Default`/`Installed`), `release-title`, `release-meta`,
`release-notes` (Markdown flattened to a short paragraph: only real Markdown
markers are stripped — leading heading `#+` at line start, leading `>`
blockquotes, line-start `-`/`*`/`+` bullets followed by whitespace, paired
matching `*` or `_` runs (`*`/`**`/`***`/… and `_`/`__`/`___`/…), and paired
backtick code spans whose opening and closing backtick runs have equal width —
while inline punctuation such as `C#`, `2*3`, `2**3`, `a > b`, and unmatched
markers (including unmatched backtick runs) is preserved, `*` and `_` pairs
count only when the opening run is not preceded by an ASCII letter/digit (or
the same delimiter) and the closing run matches the opening width and is not
followed by an ASCII letter/digit (so `snake_case_name`, `foo_bar_baz`, paths,
URLs, and multiplication stay literal), emphasis closers skip paired code
spans so delimiters inside code do not close outer emphasis, and paired
backtick code keeps its content including `#`/`*`/`_`; notes over 260
bytes are truncated at the last space with `...`, or keep the retained prefix
with `...` when it has no space, dropping any incomplete trailing UTF-8 code
point; whitespace-only notes show the empty fallback), `releases-note`
(hidden/overflow count when releases exceed 8; hidden and cleared otherwise),
`root-path`, `banner`, `banner-text`, the display-only component group headings
(`comp-group-tools`, `comp-group-std-1`..`comp-group-std-4`,
`comp-group-lib-0`..`comp-group-lib-47`, plus the `Libraries` section heading
`comp-group-libs`), `components-count`, `components-note`, `status-text`, and
`progress` (`max="100"`). Category headings are plain `<text>` nodes, not
controls; `releases-note` is also a display-only `<text>` node.

State/gating rules:

- All requests and operations disable the action buttons, release cards, and
  component checkboxes while pending.
- Refresh preserves the selected release by id when it is still listed,
  regardless of slot changes, including when new releases would otherwise push
  it past slot 7; when it disappears, selection falls back to the default, an
  installed release, a stable release, then the first release. The 8 visible
  slots are filled by priority: previously selected release (on refresh),
  default release, installed releases, then remaining releases in helper
  order. Chosen releases are still displayed in helper order, and release
  flags/selection resolve among the chosen slots.
- Helper responses are validated before replacing active snapshot, release, or
  catalog documents; malformed snapshot/release responses preserve the prior
  loaded state and show an error. Snapshot responses require a string `root`,
  string-or-null `defaultVersion`, and installed entries with string `id` and
  string-array `components`; release entries require string `id`; catalog
  entries require string `id` and a catalog `version` matching the selected
  release id.
- Component `update` commands always include `detail`: catalog entries with a
  missing `description` send `detail` as an empty string, so reused component
  rows clear stale descriptions. A non-string `description` is rejected as an
  invalid catalog response.
- Catalog loading waits while a refresh or snapshot request is pending, ignores
  a catalog response for a different selected slot, and reloads the catalog
  after a failed or malformed/oversized refresh response or refresh-pair
  snapshot failure once the pair settles, so component gating recovers even when
  the previous catalog attempt failed. The retry uses the selected release,
  avoids overlapping or duplicate catalog requests, and keeps a failed
  snapshot/refresh error banner and status pinned across catalog retry and
  success.
- A failed or malformed snapshot/refresh response keeps its error banner and
  error status pinned across refresh progress events, the paired response, and
  catalog recovery; the catalog reload only restores component gating, while a
  later successful refresh or release selection clears the error. While no
  snapshot has loaded (`SnapshotLoaded` false, for example after an initial
  snapshot failure), selecting the same or a different release card keeps the
  pinned error banner and status locked instead of reporting `Ready`, still
  disarms and re-renders uninstall, and still retries a failed or missing
  catalog; Refresh remains the recovery path and a successful snapshot/release
  pair clears the lock and hides the banner. Once a snapshot is loaded,
  selecting a different release card clears a pinned error lock and hides its
  stale error banner immediately while the catalog request for the new release
  loads, so the status shows `Loading components...` without the old error; a
  failed catalog response for the new release shows its own error banner, and
  invalid or unavailable card clicks leave the pinned error unchanged. Clicking
  the already-selected release card clears a pinned error lock and banner and
  restores `Ready` when the catalog is healthy without sending a helper request;
  when the catalog failed or is missing for the selected release, it retries
  the catalog request for that release and keeps uninstall disarmed and
  re-rendered. A pinned operation success status is preserved instead of being
  replaced by `Ready`. Invalid, oversized, or apply-failed catalog responses
  also set status `Could not load components`. Dismissing the banner hides only
  the banner; the error status stays pinned until refresh or release selection
  resolves it. Operation success messages stay pinned with the old banner
  hidden across their catalog reload. An invalid, oversized, or apply-failed
  snapshot response after an operation keeps the prior snapshot, root, and
  catalog, sets the error banner and status `Could not read installed versions`,
  hides progress, and re-enables actions without reloading the catalog. Every
  snapshot failure branch re-renders the UI so progress and lock state do not
  stay stale.
- `install` requires a ready catalog and at least one selected component; its
  label is `Apply changes` when the selected release is installed.
- `repair`, `uninstall`, and `set-default` are hidden unless the selected release
  is installed; `set-default` is also hidden for the current default and for
  installed releases without the compiler. `progress` is shown only while an
  operation runs.
- Both helpers auto-select the first release that includes `compiler` as default
  when `.default` is absent or holds no version id (including a Windows regular
  empty/whitespace-only marker); library-only installs never create a default.
  Explicit `set_default` is idempotent. On Linux, install/repair (Apply)
  reclassifies `.default` fresh inside the rollback-protected publish callback
  after download/extract instead of using a pre-download capture: a valid
  nonblank marker naming the applied release heals default wiring via
  `setDefault` when `compiler` is retained or acquired (restoring a missing or
  misdirected managed `<root>/bin/nifec` link and an absent or root-managed
  `~/.local/bin/nifec` link) and clears default when `compiler` is removed; a
  valid nonblank marker naming another release preserves that marker and its
  root/user links untouched (removing `compiler` from a release while owned
  root/user links still target it fails closed with `Default marker changed
  during update.` and rolls back, and owned link inspection/read/resolution
  errors fail closed before compiler removal); missing/blank with `compiler` auto-defaults
  via `setDefault`, and missing/blank without `compiler` runs owned-link cleanup
  only when the old installed release had `compiler`, never overwriting another
  default; unsafe/unreadable/oversized markers fail closed
  (`Unsafe default compiler destination.`/`Cannot read default marker.`/
  `Default marker is too large.`/`Cannot inspect default marker: ...`) and roll
  back version tree, marker, links, and staging. Residual TOCTOU between the
  fresh re-read and default rename is accepted because Linux has no
  identity-locked marker staging. On Windows, a regular non-empty `.default`
  marker keeps the existing compiler replace path, while a missing marker or a regular `.default`
  whose contents are empty or only ASCII whitespace (space, tab, CR, LF, form
  feed, vertical tab, matching Linux) is treated as a missing marker
  conservatively for default ownership, auto-default, repair, and explicit
  `set_default`. Marker classification opens one regular non-reparse file handle
  and reads its contents there: genuine `ENOENT` maps to the missing-marker
  path, while open/read failures, locked/unreadable markers, markers larger than
  64 KiB, or marker identity/path changes before replacement fail closed with
  `Cannot read default marker`/`Default marker is too large`/`Default marker changed during update.` (or the existing
  unsafe-destination error) and never fall through to the normal replace path.
  Snapshot/status default discovery uses the same regular non-reparse marker
  classification, so missing, blank, unreadable, oversized, directory, or
  reparse `.default` markers report no default and reparse targets are never
  followed.
  In the conservative path, `<root>/bin/nifec.exe` is accepted only when it is
  a regular non-reparse file whose bytes exactly match the target release's
  `bin/nifec.exe`; then only `.default` is revalidated and restored to `<id>\n`
  without rewriting the existing copy. Different, foreign, or unreadable bytes
  fail with `Refusing to overwrite an unmanaged compiler`, preserving the
  compiler bytes, inode, mtime, marker bytes/state, and version tree;
  repair/apply rolls back and cleans staging, and a missing compiler copy is
  recreated with the marker. Default publishing is transactional with the
  version publish: an unrelated `<root>/bin/nifec` conflict (fails clearly with
  `Refusing to overwrite an unrelated compiler`), a Windows unmanaged compiler
  refusal, or other default failure rolls back the installed version and cleans
  staging, and unrelated user paths are not clobbered.
  Uninstall of the default clears `.default` and compiler links while leaving
  other compiler releases installed and non-default; removing `compiler` from
  the default release also clears it. Apply/modify that removes `compiler`
  from an installed release while `.default` is missing or only ASCII
  whitespace also clears only owned default artifacts using the same
  conservative rules: Windows moves `<root>/bin/nifec.exe` into staging
  and keeps it removed only when its regular non-reparse bytes match the old
  release compiler; Linux resolves and removes only root/user links targeting
  that release or its owned root link. Foreign/different/directory/reparse
  entries, links to other releases, external paths, and marker naming another
  default are preserved; missing/blank markers stay absent/blank, new installs
  and revisions without compiler skip cleanup, marker state/identity on Windows
  and fresh Linux marker reclassification inside the publish callback are
  revalidated immediately before cleanup (Linux non-blank marker changes fail
  closed with `Default marker changed during update.` when owned links still
  target the release being stripped, while markers retargeted to another
  default are preserved; unreadable/locked, oversized, directory, or reparse
  markers fail closed with `Cannot read default marker...`,
  `Default marker is too large.`, or `Unsafe default compiler destination.` on
  both platforms), and rollback restores the version
  tree, links or compiler entry, and staging on failure. When `.default` is missing,
  empty/ASCII-whitespace-only, or unreadable, uninstall clears only owned default
  artifacts pointing at the removed
  release: on Linux the root `bin/nifec` symlink only when its target chain
  resolves sequentially (expanding symlinks before applying `..`) into the
  removed version tree and `~/.local/bin/nifec` only when it points at that
  root link or the removed version, preserving links to other releases and
  external or unrelated paths; candidate root/user entries are moved into
  staging with `RENAME_NOREPLACE` before verification and restored without
  overwriting concurrent paths (or retained as backup with an error if
  restoration is impossible). Non-`ENOENT`/`ENOTDIR` user-link inspection
  errors fail and roll back the removed version and staged root link. On Windows the candidate `bin/nifec.exe` entry is
  moved into transaction staging before byte comparison with the removed
  release compiler; it is removed only when the moved entry is a regular
  non-reparse file byte-identical to that compiler, while foreign, different,
  directory, or reparse entries are restored without clobbering concurrent
  paths. A marker naming another default is left untouched; failed uninstall
  cleanup or default updates roll back the removed version and owned default
  files transactionally and clean staging.
- Two-click uninstall confirmation resets after ~4 seconds or on another valid
  action: refresh, release selection (including the already-selected card),
  select-all, component toggle, component filter input, install, repair,
  set-default, or open-folder. Malformed UI events do not reset it.
- `open-folder` requires loaded snapshot/root state.
- Dependencies listed by the catalog are expanded by `nifeinstall` on install;
  after every snapshot-changing operation, the host reloads `catalog` so
  installed flags and the selection reflect the helper's final state.
- A missing (HTTP 404) `lib/catalog.json` falls back to the legacy
  single-`libraries` catalog on both helpers for stable and nightly releases.
  Nightly still requires a pinned commit SHA, and malformed or empty catalog
  JSON remains an error (an HTTP 200 `[]` catalog is rejected, not treated as
  legacy).
- Each component's catalog `group` is parsed and stored; missing or empty groups
  fall back to `Toolchain` (compiler), `Libraries` (libraries), or `Extras`
  (other standard components). Standard rows keep their catalog group headings;
  library slots are stably grouped by first catalog appearance of each group,
  with catalog order preserved inside a group.
- Category headings show `Group - N of M selected`; library category headings
  sit under the `Libraries - N of M selected` section heading. Headings are
  display-only text: selection stays on component checkboxes and `select-all`.
- Component filtering matches name or description case-insensitively, persists
  across rerenders/release switches, and shows `Showing N of M components.` or
  `No components match the filter.` while the catalog is ready. Group headings
  are shown only for groups with a visible match and stay hidden if every
  component in the group is filtered out.
- The sidebar shows up to 8 releases; the current `lib/catalog.json` has 48
  libraries, fitting the 48 library rows. Releases beyond 8 and libraries
  beyond 48 are not rendered; overflow releases are indicated by
  `releases-note` (`Showing 8 of N releases. H hidden by the 8-slot UI
  limit.`), and libraries overflow through `components-note`. When a response
  has 8 or fewer releases the note is hidden and cleared. Grouping reorders
  display slots only; `comp-lib-N` selects the component in display slot N and
  install requests still send the stable catalog component ids (`compiler`,
  `lib-math`, ...).

## Build and run

Requirements: a sibling Nife source checkout (`../nife`, or `--nife-dir`/
`NIFE_REPO`), Linux with GTK 3 development packages and the `nifeinstall`
dependencies (`libcurl`, `libarchive`, GLib, json-c), CMake, and a C++20
compiler.

```sh
# Nife compiler and native Neat helper
cmake -S ../nife -B ../nife/build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
  -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON
cmake --build ../nife/build --target nifec neatui --parallel

# Linux installer helper from this repository
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target nifeinstall --parallel

# Portable Linux manager app directory
python3 packaging/linux/build_manager.py \
  --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
```

The manual run layout is:

```sh
helpers=/tmp/opencode/nife-manager-helpers
mkdir -p "$helpers"
cp ../nife/build/share/nife/native/linux-x64/libneatui.so "$helpers/"
cp build/share/nife/native/linux-x64/libnifeinstall.so "$helpers/"
../nife/build/nifec --target linux-x64 --lib-dir ../nife/lib \
  --native-dir "$helpers" -o /tmp/opencode/nife-installation-manager \
  manager/src/main.nife manager/src/manager_core.nife
/tmp/opencode/nife-installation-manager \
  manager/app.ui.xml manager/app.ui.css [root-override]
```

`Main` arguments are `[markupPath] [cssPath] [rootOverride]`, defaulting to
`app.ui.xml`, `app.ui.css` (with a `manager/app.ui.xml` +
`manager/app.ui.css` fallback when run from the repo root), and the helper's
normal root selection (`NIFE_INSTALL_ROOT`, `$XDG_DATA_HOME/nife`, or
`~/.local/share/nife`).

`packaging/linux/build_manager.py` writes
`dist/linux/nife-installation-manager/` containing the executable, `AppRun`,
desktop entry, icon, `app.ui.xml`, `app.ui.css`, `libneatui.so`, and
`libnifeinstall.so`. The script validates ELF helper exports, `$ORIGIN`
RUNPATH, required UI ids, and rejects WebFrame artifacts. `--output DIR`
selects another directory; the script refuses to overwrite a non-empty
directory unless it is a recognized previous manager appdir and rejects unsafe
paths or symlinks. An optional `--appimage OUT --appimagetool TOOL` path embeds
the portable directory using a caller-supplied pinned/cached `appimagetool`;
the script never downloads tools or assets.

## Tests

```sh
python3 tests/manager.py \
  --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
# optional: add --windows-native-dir DIR when a cross-built neatui.dll is available
```

The test validates the UI markup/CSS with `tools/neat/neat.py`, a native
`neat_doc` layout probe (hidden slots/containers, root size, required ids,
filter input), a host-command parser probe (batched `ids`, progress
`value`, update/checked/disabled fields), and a host-message behavior probe
using fake Neat/helper libraries and fixture helper responses (refresh
selection restoration, stale/wrong-version catalog rejection, missing
description detail clearing, invalid and oversized response recovery,
missing-snapshot selection lock), builds
the Linux app, verifies staged
helpers and that no `libnifeweb.so` is linked or staged, compiles/runs
`tests/apps/manager_core.nife` on Linux and under Wine, checks Windows
app compilation when a Windows `neatui.dll` directory is provided, runs the
packaging script, and exercises the real helper against local GitHub/tarball
fixtures. A GUI smoke runs only under an isolated `xvfb-run`; without it the
script prints a skip note (or returns 77 with `--require-gui`). It never opens a
window on the caller's live desktop. Windows CI runs
`tests/manager_windows_ui.py` for the native Win32 UI smoke.

## Current limits and platform status

- Linux and Windows share this UI and state machine; each platform has its own
  `nifeinstall` helper (`libnifeinstall.so` / `nifeinstall.dll`).
- The Windows GUI smoke runs in CI on a Windows runner; Linux GUI smoke stays
  optional behind isolated `xvfb-run`.
- No in-app cancellation: the helper ABI has no cancel command. Closing the
  window stops the worker and cancels downloads/extraction best-effort; no
  keyboard shortcut layer is implemented.
- Release parsing preserves helper order (GitHub API order) among the visible
  chosen releases; releases are not re-sorted in Nife. Selection for visible
  overflow slots prioritizes the previously selected release, the snapshot
  default, installed releases, then remaining helper order. There is no fixed
  total release cap beyond the bounded helper response. Installed-only
  releases absent from a successful refresh are not synthesized into the
  sidebar.
- `open_folder` relies on desktop integration; local fixture tests set
  `NIFE_MANAGER_NO_DESKTOP=1` and do not launch a file manager.
- Fixed 48 library rows cover the current 48-module catalog; larger future
  catalogs show the overflow note and only the first 48 libraries are
  selectable from the UI.
- Card selection styling uses Neat `class`, which rebuilds the native layout
  (one or two rebuilds per selection); visibility/filter changes are batched to
  one rebuild per show/hide group.
