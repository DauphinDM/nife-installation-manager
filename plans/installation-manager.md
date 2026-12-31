# Nife Installation Manager (Windows + Linux)

Status: active implementation plan. Branch base `development` after `fd23af2`.
Issues: #20 (this feature), #11 (WebFrame phase 2 IPC dependency).

## Goal and user-visible result

Replace the one-shot Windows installer experience with a persistent **Nife Installation Manager**:

- Windows gets a small setup program (`NifeInstallationManagerSetup.exe`) that installs `NifeInstallationManager.exe` either per-user or for all users, adds Start Menu/Apps & Features entries, and optionally launches the manager.
- Linux gets a **Nife.WebFrame app** (`NifeInstallationManager-<version>-x86_64.AppImage`) with a native manager helper, for users who do not want to use a terminal.
- Both managers list stable releases and the rolling nightly from GitHub Releases on launch (manual refresh/install only), download the platform toolchain archive, verify its SHA-256 from GitHub's asset `digest`, and let the user choose which libraries/components to install or modify. Existing installed versions under the chosen root are detected, kept, repaired, removed, or made default.
- Toolchains remain installed in per-version directories with deterministic `.installed/<component>` markers and `.default` metadata. Windows keeps the current per-user root default (`%LOCALAPPDATA%\Nife`); Linux defaults to `$XDG_DATA_HOME/nife` (or `~/.local/share/nife`).

No silent/background updates and no AUR publication. Old `NifeInstaller.exe` remains as the legacy offline installer/portable-ZIP build dependency until release packaging is simplified.

## Current findings

- GitHub Release API `GET https://api.github.com/repos/DauphinDM/nife/releases?per_page=100` returns stable tags, rolling `nightly` prerelease, asset URLs, sizes, and `digest: "sha256:<hex>"` for both current and historical assets.
- Stable Windows assets are `nife-<version>-windows-x64.zip` (tree relative to version root). Linux assets are `nife-<version>-linux-x64.tar.gz` (one top directory `nife-<version>-linux-x64/`). Nightly assets keep the base `VERSION` in their archive names while the release tag is `nightly`.
- Library metadata lives in the tagged `lib/catalog.json` (`raw.githubusercontent.com/DauphinDM/nife/<tag>/lib/catalog.json`); older releases without a catalog use one `libraries` bundle. Archived files classify deterministically by path: `bin/*` and `share/nife/native/*` = `compiler`; `share/nife/lib/<Name>.nife` = `lib-<lowercase>`; `share/nife/examples/*` + `share/nife/shaders/*` = `examples`; `engine/*` = `engine` (absent in 0.4.0); `share/doc/nife/*` = `docs`; unmatched files belong to `compiler`.
- Existing `packaging/windows/installer.cpp` has a polished dark Win32 UI, catalog/selection model, `.installed` markers, `.default` copy, and PATH registry logic; the new manager can reuse those styles/concepts but needs online metadata, async downloads/extraction, and installed-version discovery.
- WebFrame ABI v2 now provides bounded UTF-8 JS↔host messages while retaining v1 lifecycle/load behavior. The manager UI uses this transport; it is not a typed command or permissions system.
- `src/driver/driver.cpp` only accepts `.default` markers equal to the compiled `NIFE_VERSION`; nightly installs need the marker to name the installed directory (e.g. `nightly`) while keeping old stable behavior.
- Packaging: `build_linux.py` stages Linux tarballs/debs/RPMs/AppImage and builds with WebKitGTK 4.1 + GTK 3. MinGW static builds and Wine are available locally; Xvfb/xauth/xdotool exist in `/tmp/opencode/tgr-verify/x/usr/bin`; host has libcurl and zlib headers.

## Frozen contracts

### Release identity and metadata

- Version id: stable semver (e.g. `0.8.1`), or `nightly`.
- Stable tag `v<id>`; nightly tag `nightly`.
- Catalog ref: stable `v<id>`; nightly commit SHA parsed from release body (`**Commit:** [<40hex>](...)`), else release `target_commitish` if 40 hex, else `development`.
- Base version for asset selection: matched from asset filename `nife-(\d+\.\d+\.\d+)-<platform>...`; display metadata comes from release `name`/body.
- Environment overrides for tests: `NIFE_MANAGER_API_BASE` (default `https://api.github.com`), `NIFE_MANAGER_RAW_BASE` (default `https://raw.githubusercontent.com`), `NIFE_MANAGER_NO_DESKTOP=1` (Linux desktop integration off), Linux root override parameter or `NIFE_INSTALL_ROOT`.
- Assets: Windows `.zip`, Linux `.tar.gz`; require a `sha256:<64 hex>` digest from the release API and verify the downloaded bytes before extraction. Missing/mismatched digest is an error. TLS verification is never disabled; tests use localhost plain HTTP with override env vars.
- ZIP/tar extraction validates paths: reject absolute paths, `..` segments, backslashes in stored names, symlinks/hardlinks/devices, encrypted entries, and oversized entries. Windows ZIP supports stored + deflate (CRC32 checked); Linux tar.gz supports ustar/GNU longname/PAX path records.

### Install tree and components

- `<root>/<version-id>/` contains the toolchain files; `<root>/<version-id>/.installed/<component-id>` markers; `<root>/.default` stores the default version id.
- Windows default compiler: copy `<version>/bin/nifec.exe` to `<root>/bin/nifec.exe` and write `.default` (driver update makes marker version-directory lookup work for nightly/custom ids). A regular non-empty `.default` marker keeps the existing replace path. A regular `.default` marker whose contents are empty or only ASCII whitespace (`space`, `tab`, CR, LF, form feed, vertical tab, matching Linux) is treated as a missing marker conservatively for default ownership, auto-default, repair/apply, and explicit set-default; reparse/directory/unsafe marker checks and non-empty marker behavior (other than read-failure handling) are unchanged. Marker classification uses one opened regular non-reparse file handle and reads to EOF with a 64 KiB cap: genuine missing marker (`ERROR_FILE_NOT_FOUND`/`ERROR_PATH_NOT_FOUND`) and regular blank markers within the cap enter the conservative path, while open/read failures (including locked/unreadable markers), oversized markers, and marker identity/path changes before replacement fail closed without overwriting the compiler or marker (`Cannot read default marker...`/`Default marker is too large`/`Default marker changed during update.`, or `Unsafe default compiler destination` for unsafe handles). Snapshot/status default discovery uses the same regular non-reparse marker classification (`defaultVersion`/`isDefault`), so missing, blank, unreadable, oversized, directory, or reparse `.default` markers report no default without following reparse targets. Marker replacement moves the existing marker into transaction staging and verifies its file identity against the classified handle before publishing the new marker; missing-marker replacement requires the path still absent, so concurrent creation is not clobbered. When `.default` is missing or empty/whitespace-only and `<root>/bin/nifec.exe` exists, accept it only if it is a regular non-reparse file whose bytes exactly match the target release's `bin/nifec.exe`, then restore only `.default` (`<id>\n`) without rewriting the compiler copy; different, foreign, or unreadable bytes fail with `Refusing to overwrite an unmanaged compiler` and leave the compiler bytes/inode/mtime and marker bytes untouched (repair/apply rolls back the version publish and cleans staging). A missing compiler copy is recreated together with the marker. `updateDefault` with an empty id does not destructively clear a missing/blank marker with an existing compiler and validates marker identity before removal; uninstall relies on the marker-loss comparison path below and does not rewrite a blank marker. Uninstall with a marker naming the removed release clears the compiler copy and marker; with a missing/empty marker it moves `<root>/bin/nifec.exe` into transaction staging first, compares the moved entry via regular non-reparse handles against the moved release compiler, keeps it removed only when byte-identical, restores foreign/different/directory/reparse entries without overwriting concurrent paths (error/rollback retaining backup if restore is impossible), preserves any marker naming another default, and cleans staging on normal completion. Linux default compiler: symlink `<root>/bin/nifec` -> `<root>/<version>/bin/nifec`; also update `~/.local/bin/nifec` only when absent or already pointing into `<root>`. Linux install/repair (Apply) reclassifies `.default` fresh inside the rollback-protected publish callback after download/extract using strict states (valid nonblank version / missing or blank / unsafe-unreadable-oversized): valid naming the applied release heals via `setDefault` when retaining/acquiring `compiler` or clears via `clearDefault` when removing it; valid naming another release preserves that marker and its root/user links untouched (except removing `compiler` while owned links still target the release fails closed with `Default marker changed during update.`); missing/blank with `compiler` auto-defaults via `setDefault`, and missing/blank removing `compiler` runs owned cleanup only if the old release had `compiler`; non-regular, unreadable, oversized, or uninspectable markers fail closed and roll back version/marker/links/staging. Residual TOCTOU between fresh re-read and rename is accepted (no identity-locked Linux marker staging); uninstall/snapshot `readMarker` semantics stay unchanged (see `plans/manager-linux-default-revalidate.md`). Uninstall with a marker naming the removed release keeps the existing clear behavior; with a missing/empty marker it moves candidate root `bin/nifec` (when `bin` is a real directory) and `~/.local/bin/nifec` entries into staging with `RENAME_NOREPLACE` first, verifies the moved symlink target chain sequentially (expanding symlinks before applying `..`, including intermediate directory symlinks, with lexical fallback only after a missing prefix into the moved removed tree), treats only `ENOENT`/`ENOTDIR` as absent user link (other inspection errors fail and roll back), removes only targets resolving into the removed version tree or user links pointing at the moved owned root link, restores non-owned entries without overwriting concurrent paths (error/rollback retaining backup if restore is impossible), and preserves links to other releases, external/unrelated paths, and any marker naming another default.
- Default selection and healing on install/repair: when `.default` is absent or holds no version id (including a Windows regular empty/ASCII-whitespace-only marker) and the resulting install/repair includes `compiler`, both platforms set that release as default transactionally with the version publish (including Linux, matching Windows). Library-only installs do not create a default. On Linux, install/repair (Apply) of the active default release that retains or acquires `compiler` also re-ensures default compiler wiring idempotently via `setDefault`, restoring a missing/misdirected managed `<root>/bin/nifec` link and an absent/root-managed `~/.local/bin/nifec` link (Windows parity: `updateDefault` when `current == release.id`; a missing or Windows empty/whitespace-only `.default` with selected `compiler` heals through the conservative auto-default path); other existing defaults are preserved. An unrelated `<root>/bin/nifec` conflict fails clearly (`Refusing to overwrite an unrelated compiler`) and rolls back the version publish, as does any other default publish failure; unrelated user paths are not clobbered. Explicit set-default requires an installed compiler and is idempotent. Uninstall clears default when removing the default release while any other installed compiler releases remain non-default; modifying the default release to remove `compiler` also clears default. Apply/modify removing `compiler` from an installed release with a missing or empty/whitespace-only marker clears only conservatively owned default artifacts: Windows compares the staged `<root>/bin/nifec.exe` bytes against the old release compiler (kept in transaction staging) and removes only regular non-reparse byte-identical copies, while Linux removes only root/user symlinks resolving into that release or its owned root link; foreign/different/directory/reparse entries, other-release links, external paths, and markers naming another default are preserved, missing/blank markers stay absent/blank and are revalidated immediately before cleanup on Windows (identity checks) and Linux (fresh reclassification inside publish); on Windows changed non-blank markers fail closed and roll back, while on Linux valid non-blank markers retargeted to another default are preserved, a non-blank marker change while owned root/user links still target the stripped release fails closed, and owned link inspection/read/resolution errors fail closed before compiler removal; locked/unreadable, oversized, directory, or reparse markers fail closed and roll back on both platforms; new installs and old releases without `compiler` skip cleanup, and rollback restores the version tree, default entry, and staging (see `plans/manager-apply-default-cleanup.md`).
- Components: `compiler`, `lib-<lowercase>` per catalog entry (with dependencies), `examples`, `engine` (not for `0.4.0`), `docs`; legacy releases without catalog expose single `libraries`. `all` may be accepted by managers as shorthand for every component.
- Installing/modifying takes a complete desired component set; dependencies are expanded automatically. Removed installed components have their classified files deleted and markers removed; added/repaired components are written from the verified archive and marked. Uninstall removes the version directory and clears default if needed. Set-default requires an installed compiler. Repair re-extracts all installed components (including dependencies).
- Progress and errors are visible; partial work never writes markers before files; temp dirs are cleaned up. Windows helper `install`/`repair` progress is operation-global with `total` 300: `download` 0..100, `verify` `100/300`, `extract` 100..200, `install` `200/300`, `done` `300/300`; phase labels, messages, and the helper ABI are unchanged (see `plans/manager-windows-progress.md`). `refresh`/`uninstall` keep their `0/1` -> `1/1` progress, the Linux helper is unchanged, and the UI converts `done`/`total` through `MC.ProgressPercent`.

### WebFrame ABI v2 minimal IPC

- `nifeweb_abi_version()` returns `2`; existing v1 entry points keep signatures/semantics.
- Add exports (present in Linux helper and Windows stub):
  - `int32_t nifeweb_host_poll_message(uint64_t host, char *out, int32_t capacity)` — NUL-terminated UTF-8 JSON message bytes from JS, returns bytes excluding NUL (>0), 0 none, negative error (`-5` when capacity too small and message stays queued). Max message 65536 bytes.
  - `int32_t nifeweb_host_send_buffer(uint64_t host, const void *data, int32_t length)` — host -> JS message; data is UTF-8 string of `length` bytes (0..65536), delivered to page JS `window.nife.onmessage(message)`; returns 0 or negative.
- JS bridge injected at document start: `window.nife.send(message)` posts string to native; host send invokes `window.__nifeReceive(message)` which calls `window.nife.onmessage(message)` if set. `window.nife.onmessage` is assigned by the app. UI queue/limits are bounded; closing window unblocks waits. CSP/navigation policy stays restrictive (`connect-src 'none'`).
- `lib/WebFrame.nife` wraps ABI v2 (`Open` requires version 2) with `PollMessage(host, ref buffer, capacity)`, `SendBuffer(host, in buffer message, length)`, `MessageMaxSize() => 65536`, and updated comments/constants. Windows stub returns unsupported for new calls.

### Linux manager native helper C ABI (`native/installer/nifeinstall.h`)

```c
#define NIFEINSTALL_ABI_VERSION 1u
uint32_t nifeinstall_abi_version(void);
uint64_t nifeinstall_create(const char *root_override); // NULL/empty = env/default
int32_t nifeinstall_send(uint64_t h, const void *json, int32_t length); // queue request
int32_t nifeinstall_poll(uint64_t h, void *out, int32_t capacity); // NUL-terminated response/event, returns bytes excl NUL, 0 none, -5 stays queued
int32_t nifeinstall_last_error(uint64_t h, void *out, int32_t capacity);
void nifeinstall_destroy(uint64_t h);
```

- Helper owns a worker thread; commands/responses/events use one JSON object per message. Request: `{"id":N,"command":"...",...}`. Final response: `{"id":N,"ok":true,"data":{...}}` or `{"id":N,"ok":false,"error":"..."}`; async progress: `{"event":"progress","id":N,"operation":"install|refresh|repair","phase":"download|extract|install|remove|done","done":N,"total":M,"message":"..."}`. Buffer max 262144 bytes; `-5` keeps message queued (UI should retry with same/larger buffer; manager app allocates 262144).
- Commands:
  - `snapshot`: `{root, defaultVersion, installed:[{id, baseVersion, channel, components:[...], isDefault, meta:{...}}]}`
  - `refresh`: fetch release list; data `{releases:[{id, tag, version, channel, title, publishedAt, notes, prerelease, assetName, assetSize, digest, commit, baseVersion}]}`
  - `catalog` with `version`: data `{version, legacy, components:[{id,name,description,group,requires:[...],installed:bool}]}`
  - `install` with `version` + `components`: expand deps/download/verify/extract/apply; data `snapshot`
  - `repair` with `version`: data `snapshot`
  - `uninstall` with `version`: data `snapshot`
  - `set_default` with `version`: data `snapshot`
  - `open_folder`: launch `xdg-open` on root (or installed version dir); data `{}`
  - Errors include actionable text; worker cancellation/join on destroy.
- Linux helper implementation links libcurl (HTTPS/download) and zlib (gzip inflate), own SHA-256 and tar parser, no third-party JSON library (small parser/serializer). Desktop entry/icon integration for AppImage (`APPIMAGE` env) is best-effort and skipped by `NIFE_MANAGER_NO_DESKTOP`.

### Windows manager (`NifeInstallationManager.exe`) and setup

- Native static MinGW Win32 GUI (no .NET/Node/WebView2), style consistent with current installer (dark sidebar, version rows, component/library picker, footer actions, progress).
- CLI modes for automation/tests: `--version`, `--list`, `--status <root>`, `--install <root> <version> <components>`, `--repair <root> <version>`, `--uninstall <root> <version>`, `--default <root> <version>`, `--gui`. Exit 0/1, errors on stderr. GUI is default with no args. Same env overrides as above; optional `--api-base`/`--raw-base` flags not required if env handled.
- Network/worker operations happen off the UI thread; cancellation on close is best-effort; downloads use WinHTTP, ZIP inflate implemented in-project, SHA-256 implemented in-project. Root path edit + browse, open root, default compiler PATH registry behavior preserved, install root validation. Existing `.installed`/`.default` layouts are detected. Manager settings (last root) stored under `%LOCALAPPDATA%\NifeInstallationManager\config`.
- Setup (`NifeInstallationManagerSetup.exe`): custom native Win32 UI with "Install for me only" and "Install for all users" choices, install path shown, install progress, optional launch checkbox, and silent CLI (`--silent`, `--all-users`, `--install-dir <dir>`, `--no-launch`) for tests.
  - Per-user path default `%LOCALAPPDATA%\Programs\Nife Installation Manager`; all-users default `%ProgramFiles%\Nife Installation Manager`. Select install path accordingly.
  - Elevation: all-users mode relaunches elevated via `ShellExecuteExW("runas")` when not elevated; per-user never requires admin.
  - Installs `NifeInstallationManager.exe` + `Uninstall.exe` (copied setup/uninstaller supporting `--uninstall` / cleanup), Start Menu shortcut under user or common Programs, Apps & Features Uninstall key (HKCU or HKLM, 64-bit view) with DisplayName `Nife Installation Manager`, DisplayVersion, Publisher `Nife`, InstallLocation, DisplayIcon, UninstallString, EstimatedSize. Uninstall removes shortcut/registry/files safely and leaves toolchains untouched.
  - Setup embeds the built manager executable and icon; no network at setup time.

## Work packages

| WP | Owner role | Files (exclusive) | Deliverable / notes |
| --- | --- | --- | --- |
| WP-L1 | Linux backend implementer | `native/installer/nifeinstall.h`, `nifeinstall.cpp`, `nifeinstall.map`, `cmake/InstallationManager.cmake`, one include line in `CMakeLists.txt`, `src/driver/driver.cpp` default-marker lookup fix | Helper C ABI, worker protocol, releases/catalog fetch, downloads+digest, tar.gz extraction, install/repair/uninstall/default, desktop integration, marker lookup fix. Linux zlib/libcurl CMake detection. |
| WP-L2 | WebFrame implementer | `native/webframe/nifeweb.h`, `native/webframe/linux/nifeweb_linux.cpp`, `native/webframe/windows/nifeweb_windows_stub.cpp`, `lib/WebFrame.nife`, `tests/webframe.py` | ABI v2 message bridge, wrappers, stub, deterministic tests updated (including existing assertions). No ABI v1 regressions. |
| WP-L3 | Linux app + packaging implementer | new `manager/` (manager.nife, web assets, webframe.json, icon), `packaging/linux/build_manager.py`, `packaging/appimage/manager/` or generated staging assets | Nife.WebFrame app UI (dark sidebar/version list/component picker/progress/root path/actions), Nife host loop, pack build, AppImage build script `NifeInstallationManager-<VERSION>-x86_64.AppImage`. Uses frozen WP-L1/L2 APIs. |
| WP-L4 | Linux tests implementer | new `tests/installation_manager_linux.py` | Local fixture GitHub server + generated tar.gz toolchains; ctypes tests of helper ABI/protocol (refresh/catalog/install/repair/uninstall/default/dependency/checksum mismatch/path traversal/legacy 404 catalog), CLI-free AppImage smoke/build validation if available. No production edits. |
| WP-W1 | Windows core implementer | `packaging/windows/manager_core.h`, `manager_core.cpp`, `manager_cli_main.cpp` (core + CLI harness/library) | Releases API via WinHTTP, JSON parser, catalog fetch/legacy, SHA-256, ZIP reader/inflate/CRC, safe extraction, file classification, install/repair/uninstall/default/root config, CLI commands, callback progress. No GUI; testable MinGW static CLI under Wine. |
| WP-W2 | Windows setup implementer | `packaging/windows/setup.cpp`, `packaging/windows/setup.manifest`, `packaging/windows/build_setup.py` | Native setup/uninstaller UI + silent flags + elevation + shortcuts + Apps & Features registry; build script embeds manager exe via rc. Uses only Win32 + MinGW. Independent placeholder test allowed, final manager integration verified by conductor. |
| WP-W3 | Windows GUI + packaging implementer | `packaging/windows/manager_ui.cpp`, `manager_main.cpp`, `packaging/windows/build_manager.py` | Manager Win32 GUI + CLI dispatch using WP-W1 core; build script compiles static manager and setup (calling build_setup), outputs `dist/windows/NifeInstallationManager.exe` and `NifeInstallationManagerSetup.exe`. Starts after WP-W1 to compile against real core. |
| WP-W4 | Windows tests implementer | new `tests/windows_manager.py` | Local fixture server, CLI under Wine (list/status/install/repair/uninstall/default/checksum failure/safe zip), setup silent per-user/all-users install/uninstall checks, optional isolated GUI smoke if tools present. No production edits. |
| WP-R | Release/docs integrator (conductor or scribe) | `.github/workflows/release.yml`, `nightly.yml`, `packaging/README.md`, `packaging/windows/README.md`, `packaging/linux/README.md`, `plans/installation-manager.md`, `plans/webframe.md`, `README.md`, `CHANGELOG.md`, tests/CMake registration | Add manager artifacts to stable/nightly workflows and build deps, CTest/test docs, publish checksums/notes docs, issue updates. |

## Dependencies and waves

1. Wave 1 (parallel): WP-L1, WP-L2, WP-L3 (UI can be written against frozen contracts; compile after L1/L2 integrate), WP-L4, WP-W1, WP-W2. (Conductor integrates L2/L1 first as they land.)
2. Wave 2: WP-W3 after WP-W1 core exists; WP-W4 can draft in parallel once CLI contract frozen, run after WP-W3 build.
3. Wave 3: conductor integrates packages, builds all binaries, runs Linux helper/AppImage tests and Windows Wine tests + setup tests, fixes integration findings, runs one integrated review, docs/workflow updates (WP-R), pushes development, updates issue #20.
4. Also finish pending rich-pattern review fixes and array semantic integration on their existing branches in parallel without mixing package ownership.

## Verification commands and acceptance criteria

- Linux build: `cmake -S . -B /tmp/opencode/manager-linux-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON`; build `nifec`, `nifeweb`, `nifeweb-pack`, `nifeinstall`; `ctest` targeted unit tests.
- Linux helper: `python3 tests/installation_manager_linux.py ...` — local fixture server; all commands/progress/error/checksum/traversal/legacy tests pass; no network needed.
- WebFrame: `python3 tests/webframe.py --nifec <build>/nifec --nifeweb-pack <build>/nifeweb-pack --build-dir <build> --mode pack,abi,runtime --require-runtime` under isolated Xvfb; existing pack/ABI/security unchanged, new message roundtrip works.
- Linux manager app: build AppImage via `python3 packaging/linux/build_manager.py ...`; run isolated Xvfb smoke (pack loads, UI receives snapshot, can render installed/available list; optional local fixture server click test if automatable); check ELF deps do not bundle WebKit/Chromium/Node and AppImage launches with `APPIMAGE_EXTRACT_AND_RUN=1`.
- Windows build: `python3 packaging/windows/build_manager.py` under MinGW; outputs manager + setup; `python3 tests/windows_manager.py` with Wine and local fixture server covering CLI installs/modification/default/uninstall, checksum failure, corrupt/traversal zip rejection, setup silent per-user and all-users target dirs + registry/shortcut/uninstall. GUI smoke only in isolated Xvfb if available.
- Regression: existing `tests/windows_installer.py --no-gui` still passes legacy installer if retained; Nife compiler unit tests pass; added WebFrame tests pass.
- Acceptance: user can run Windows setup, choose per-user/all-users, launch Nife Installation Manager, see stable+nightly releases, install a release with selected libraries (dependencies included), switch default, repair/uninstall, and later refresh/install newer release with its matching libraries. Linux user can open the AppImage, view versions and libraries, install/update into default root without terminal, and launch compiler via the installed default.

## Current status

Default marker-loss follow-ups: Linux repair link healing, Windows missing-marker
compiler healing, and Linux/Windows marker-loss uninstall cleanup are documented
in `plans/manager-windows-default-heal.md` and
`plans/manager-uninstall-default-heal.md`. Apply/modify cleanup after
marker-loss compiler removal is documented in
`plans/manager-apply-default-cleanup.md`. Fresh Linux default marker
revalidation during install/repair publish is documented in
`plans/manager-linux-default-revalidate.md`. Windows `.default` whitespace
classification matches Linux by also trimming form feed and vertical tab, so
markers containing only those characters take the conservative blank-marker
path for default, repair, install, and apply cleanup; see
`plans/manager-windows-whitespace-marker.md`.

Native Neat manager follow-up: `manager-native/` adds a Linux-first native
GTK 3 Installation Manager using `Neat` XML/CSS and the existing
`libnifeinstall.so` helper, with `packaging/linux/build_native_manager.py` and
`tests/neat_manager.py`; see `plans/native-manager.md`. The WebFrame
`manager/` app, AppImage builder, and existing tests remain unchanged.

Implementation is integrated on `development` through `e429781` (see `plans/webframe-completion.md`); no manager assets or version tags have been published since `v0.8.1`. Full default Linux Release CTest passes 31/31 (1336.25 s, Wine + isolated Xvfb). Linux manager helper fixtures pass, a live GitHub download installed Nife `0.8.1` with `Ppm` and its `Graphics` dependency, and a fresh isolated-Xvfb click-through of the rebuilt `NifeManager-WF.AppImage` installed fixture release `0.8.1` through the shared UI. Windows builds `NifeInstallationManager.exe` plus `NifeManagerHost.exe` (shared Nife WebFrame host/UI), `manager.nwap`, `nifeinstall.dll`, `nifeweb.dll`, `WebView2Loader.dll`, and `WebView2-LICENSE.txt`; setup deploys both scopes. Native Windows CI run `50967441240` passed `webview2`, `manager-build`, and `manager` (`tests/manager_webview2.py`), and manager/setup lifecycle is checked under Wine. Native Windows UAC/interactive manager verification remains unverified.

Earlier status: manager/setup integration, Linux manager AppImage IPC click-through, Windows manager GUI fixture install under Wine, ABI v2 bridge checks, and full default CTest (28/28, 1318.78 s). Native Windows UAC/runtime remained unverified at that point.

## Assumptions and limits

- Manager uses the public GitHub Releases API without authentication; rate limit (60/hour/IP) is handled by showing the API error and retry; no token storage.
- Manager does not self-update; users install a newer manager via new setup when desired. Release notes link/display from GitHub metadata.
- No new CI runner needed; deterministic tests use local fixture HTTP servers. A separate public GitHub download/install smoke was run manually.
- Linux AppImage/system packages depend on system WebKitGTK 4.1/GTK 3, libcurl, libarchive, GLib, and json-c; these runtimes are not bundled in the AppImage.
- macOS and Windows native runtime verification remain out of scope; Windows behavior verified under Wine only.
