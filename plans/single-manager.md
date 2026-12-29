# Single cross-platform Installation Manager

## Goal

One manager codebase and UI for Linux and Windows: the native Neat manager
(`manager/`), with platform installer helpers and OS packaging. Remove the
legacy WebFrame manager UI and its WebView2 runtime path.

## Research references

- GNOME Software goals: one clear place to view installed releases, install,
  update, remove, and find components; avoid blanking the UI during operations.
  <https://wiki.gnome.org/Design/Apps/Software>
- KDE Discover/Muon Discover: list-detail browsing, simple command structure
  (install, remove, refresh, search), common installed/status language, and
  grouping/filtering for larger catalogs.
  <https://community.kde.org/KDE_Visual_Design_Group/Muon_Discover>
- Visual Studio Installer: workload/component checklist with a persistent
  selected summary and bottom action bar for install/modify.
  <https://learn.microsoft.com/en-us/visualstudio/install/modify-visual-studio>
- Desktop destructive-action guidance: confirm uninstall once, keep the
  consequence explicit, and never bury destructive actions next to the primary
  action without separation.

Concrete UI changes from references:

- Keep the single sidebar release list + detail pane + persistent footer action
  bar (list-detail and simple command structure).
- Add component filtering (`component-filter`) so the 48-library catalog is
  usable without scrolling the whole flat list; show match count and empty
  filter state, while keeping the selected/total summary.
- Keep release state badges and installed/default indicators consistent.
- Square/blocky blue visual language already applied; remove duplicate legacy
  screenshot and "native vs legacy" wording.

## Architecture decision

- `manager/` is the only manager app: Neat XML/CSS UI in `src/main.nife` and
  `src/manager_core.nife`.
- Linux helper: `native/installer/libnifeinstall.so`.
- Windows helper: existing Win32 `nifeinstall.dll` built from
  `packaging/windows/manager_core.cpp`.
- Windows `NifeInstallationManager.exe` is a small wrapper/CLI with icon and
  manifest, launching `NifeManagerApp.exe` (the same native Neat manager built
  with `nifec --target windows-x64`, with `neatui.dll`, `nifeinstall.dll`,
  `app.ui.xml`, `app.ui.css`, `icon.png` beside it).
- Delete legacy `manager/web`, `manager/manager.nife`, `manager/webframe.json`,
  `tests/manager_webview2.py`, legacy Linux WebFrame AppImage builder, and
  `NifeManagerHost.exe`/`manager.nwap`/WebView2 sidecars.

## Work packages

1. **Conductor: layout + removal**
   - Move `manager-native/` contents into `manager/`; keep `manager/icon.png`
     and add `manager/icon.svg`.
   - Delete legacy WebFrame manager files; rename
     `packaging/linux/build_native_manager.py` to
     `packaging/linux/build_manager.py`; delete legacy Linux builder.
   - Rename `tests/neat_manager.py` to `tests/manager.py`.

2. **WP-UI (implementer): manager UI + filter**
   - Own `manager/app.ui.xml`, `manager/app.ui.css`, `manager/src/*.nife`,
     `tests/manager.py`, `tests/apps/native_manager_core.nife`.
   - Add component search field filtering name/description (case-insensitive),
     match count, empty result note; keep existing actions and blue blocky look.
   - Update tests for filter, renamed paths, and Linux packaging output name
     `nife-installation-manager`.

3. **WP-WIN (implementer): Windows single-manager packaging**
   - Own `packaging/windows/*`, `tests/windows_manager.py`,
     `tests/manager_windows_ui.py`.
   - Build `NifeManagerApp.exe` from `manager/src` with Nifec + `neatui.dll` +
     `nifeinstall.dll`; update wrapper launch, setup payload/registry, setup
     build validation, Wine tests, and Windows native UI smoke.
   - Remove all `nifeweb.dll`, `manager.nwap`, WebView2 loader/license payload
     references from manager packaging.

4. **Conductor: CI + docs + verification**
   - Update `.github/workflows/ci.yml` artifact paths and Windows UI job.
   - Update README/manager README/docs/design references; remove legacy
     screenshot; refresh screenshots.
   - Run Linux helper tests, manager tests, Windows packaging/Wine tests,
     native Windows UI CI, and inspect final repo references.

## Acceptance

- No `manager/web`, WebFrame manager host, `manager.nwap`, or WebView2 manager
  sidecars remain in manager repository.
- Linux and Windows use the same `manager/` sources/UI; Windows artifact has
  `NifeInstallationManager.exe`, `NifeManagerApp.exe`, `neatui.dll`,
  `nifeinstall.dll`, `app.ui.xml`, `app.ui.css`, `icon.png`.
- `python3 tests/installation_manager_linux.py --lib build/share/nife/native/linux-x64/libnifeinstall.so` passes.
- `python3 tests/manager.py --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build` passes.
- `python3 packaging/windows/build_manager.py --nife-dir ../nife` succeeds and
  `python3 tests/windows_manager.py` passes; Windows CI native UI smoke passes.
