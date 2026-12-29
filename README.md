# Nife Installation Manager

One desktop manager for installing, updating, repairing, and removing Nife
toolchains and component sets from GitHub Releases. The same native Neat UI
runs on Linux (GTK 3) and Windows (Win32) without an embedded browser or asset
pack.

This project is independent of the core Nife language repository. It consumes
a Nife checkout/toolchain to build its UI, but it is not built or packaged by
Nife release workflows.

## Screenshots

| Dark theme | Light theme |
| --- | --- |
| ![Nife Installation Manager dark theme](docs/screenshots/manager-dark.png) | ![Nife Installation Manager light theme](docs/screenshots/manager-light.png) |

Screenshots use fixture release metadata and a temporary install root so no
local user data is shown. See [docs/screenshots/README.md](docs/screenshots/README.md),
[docs/design-references.md](docs/design-references.md), and [docs/ui-design.md](docs/ui-design.md).

## Releases

Tagged releases (`vX.Y.Z`) attach a portable Linux app directory tarball, a
Linux AppImage, a Windows manager ZIP, a Windows setup executable, and
`SHA256SUMS`. Release steps live in [RELEASE_GUIDE.md](RELEASE_GUIDE.md).

## Components

- `manager/`: the single Installation Manager UI, state machine, and assets:
  Neat XML/CSS (`app.ui.xml`, `app.ui.css`), `src/main.nife`,
  `src/manager_core.nife`, and the blocky blue Nife mark (`icon.png`,
  `icon.svg`).
- `native/installer/`: Linux `libnifeinstall.so` helper (downloads, digest
  verification, extraction, transactional install/repair/remove/default).
- `packaging/windows/manager_core.cpp`: Windows `nifeinstall.dll` helper and
  CLI core; `manager_main.cpp` is the small `NifeInstallationManager.exe`
  wrapper that launches the native manager.
- `packaging/linux/build_manager.py`: builds the portable Linux app directory
  and optional AppImage from `manager/`.
- `packaging/windows/build_manager.py` + `build_setup.py`: builds the native
  Windows manager (`NifeManagerApp.exe`), wrapper/CLI (`NifeInstallationManager.exe`),
  helpers (`neatui.dll`, `nifeinstall.dll`), UI assets, and
  `NifeInstallationManagerSetup.exe`.
- `tests/`: Linux helper fixtures, native manager UI/packaging tests, Windows
  Wine lifecycle/setup checks, and native Windows UI smoke.

## Requirements

- A sibling Nife checkout (default `../nife`, or `--nife-dir DIR`/`NIFE_REPO`).
- Linux: CMake, C++20 compiler, `pkg-config`, GTK 3 development packages,
  WebKitGTK 4.1 development packages for the Nife helper build, `libcurl`,
  `libarchive`, GLib, and `json-c`.
- Windows manager build: MinGW-w64 (`x86_64-w64-mingw32-g++`, `windres`,
  `strip`), Wine for lifecycle tests, and Linux `cmake` for the cross-built
  Nife compiler/`neatui.dll`.
- Tests use Python 3; `tests/manager.py` also uses the Nife compiler and Neat
  helper from the Nife build tree.

## Build

Build the Linux helper and Nife tools (example paths):

```sh
# Linux installer helper from this repository
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target nifeinstall --parallel

# Nife checkout: compiler and Neat helper
cmake -S ../nife -B ../nife/build -DCMAKE_BUILD_TYPE=Release \
  -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON
cmake --build ../nife/build --target nifec neatui --parallel
```

Linux manager app directory (optional `--appimage OUT --appimagetool TOOL`):

```sh
python3 packaging/linux/build_manager.py \
  --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
```

Windows manager and setup (from Linux with MinGW + Wine):

```sh
python3 packaging/windows/build_manager.py --nife-dir ../nife --build-dir ../nife/build
python3 tests/windows_manager.py \
  --manager dist/windows/NifeInstallationManager.exe \
  --setup dist/windows/NifeInstallationManagerSetup.exe
```

The Windows builder uses a prebuilt Nife build directory if supplied (expects
`nifec` and `share/nife/native/windows-x64/neatui.dll`). Otherwise it
configures/builds the cross Windows `neatui.dll` under its temporary work
directory.

## Tests

```sh
python3 tests/installation_manager_linux.py --lib build/share/nife/native/linux-x64/libnifeinstall.so
python3 tests/manager.py \
  --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
python3 tests/windows_manager.py \
  --manager dist/windows/NifeInstallationManager.exe \
  --setup dist/windows/NifeInstallationManagerSetup.exe
```

`tests/manager.py` combines `libneatui.so` from the Nife build with
`libnifeinstall.so` from this repo. GUI runtime checks use isolated `xvfb-run`
when available and skip otherwise; CI also runs a native Windows UI smoke
against the same Neat manager.

## Notes and limits

- Manager state/protocol, component filtering/selection, release slots (8),
  and library slots (48) are documented in `manager/README.md`.
- Linux and Windows use the same manager sources and UI; each platform has its
  own `nifeinstall` helper implementation.
- No in-app cancellation: the helper ABI has no cancel command. Closing the
  window stops the helper and cancels downloads/extraction best-effort.
- See `plans/single-manager.md` and `docs/design-references.md` for the
  consolidation design and UX references.
