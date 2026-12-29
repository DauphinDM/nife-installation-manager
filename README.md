# Nife Installation Manager

Separate repository for the Nife Installation Manager: a native desktop app for
installing, updating, repairing, and removing Nife toolchains and component
sets from GitHub Releases.

This project is independent of the core Nife language repository. It consumes
a Nife checkout/toolchain to build its UI, but it is not built or packaged by
Nife release workflows. Release artifacts for Nife no longer include the
Installation Manager AppImage or Windows manager/setup.

## Screenshots

| Native manager — dark theme | Native manager — light theme |
| --- | --- |
| ![Native Nife Installation Manager with dark theme](docs/screenshots/native-manager-dark.png) | ![Native Nife Installation Manager with light theme](docs/screenshots/native-manager-light.png) |

![Legacy WebFrame manager UI](docs/screenshots/legacy-webframe-manager.png)

Screenshots use fixture release metadata and a temporary install root so no
local user data is shown. More detail lives in
[docs/screenshots/README.md](docs/screenshots/README.md).

## Components

- `manager-native/`: native Linux manager built with Nife + Neat (XML/CSS,
  GTK 3 rendering) and the Linux `nifeinstall` helper. No WebFrame or `.nwap`
  dependency.
- `manager/`: legacy Nife.WebFrame manager UI and host used by the Windows
  manager and optional AppImage build.
- `native/installer/`: Linux `libnifeinstall.so` helper (downloads, digest
  verification, extraction, transactional install/repair/remove/default).
- `packaging/linux/build_native_manager.py`: builds the native Neat manager
  portable app directory (and optional AppImage with a cached `appimagetool`).
- `packaging/linux/build_manager.py`: builds the legacy WebFrame manager
  AppImage.
- `packaging/windows/build_manager.py` + `build_setup.py`: builds
  `NifeInstallationManager.exe`, `NifeInstallationManagerSetup.exe`, and their
  sidecars with MinGW-w64.
- `tests/`: helper fixture tests, native-manager state/layout/build tests,
  Windows lifecycle/setup checks (Wine), and WebView2 smoke check.

## Requirements

- A sibling Nife checkout (default `../nife`, or `--nife-dir DIR`/`NIFE_REPO`).
- Linux: CMake, C++20 compiler, `pkg-config`, GTK 3 and WebKitGTK 4.1
  development packages, `libcurl`, `libarchive`, GLib, and `json-c`.
- Windows manager build: MinGW-w64 (`x86_64-w64-mingw32-g++`, `windres`,
  `strip`), Wine for lifecycle tests, and Linux `cmake` for the cross-built
  WebFrame/Neat tools.
- Tests use Python 3; `tests/neat_manager.py` also uses the Nife compiler and
  Neat helper from the Nife build tree.

## Build

Build the helper and Nife tools (example paths):

```sh
# New repo helper
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target nifeinstall --parallel

# Nife checkout: compiler, Neat helper, WebFrame helper/packer
cmake -S ../nife -B ../nife/build -DCMAKE_BUILD_TYPE=Release \
  -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON
cmake --build ../nife/build --target nifec neatui nifeweb nifeweb-pack --parallel
```

Native manager app directory:

```sh
python3 packaging/linux/build_native_manager.py \
  --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
```

Legacy WebFrame manager AppImage:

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

The Windows builder uses a prebuilt Nife Windows build directory if supplied
(expects `nifec`, `nifeweb-pack`, and `share/nife/native/windows-x64/nifeweb.dll`
+ `WebView2Loader.dll`/license). Otherwise it configures/builds those Nife
Windows targets under its temporary work directory.

## Tests

```sh
python3 tests/installation_manager_linux.py --lib build/share/nife/native/linux-x64/libnifeinstall.so
python3 tests/neat_manager.py \
  --nifec ../nife/build/nifec --build-dir ../nife/build --helper-build-dir build
python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
```

`tests/neat_manager.py` combines `libneatui.so` from the Nife build with
`libnifeinstall.so` from this repo. GUI runtime checks use isolated `xvfb-run`
when available and skip otherwise; tests never open the user's live desktop.

## Notes and limits

- Manager state/protocol, component selection, release slots (8), and
  library slots (48) are documented in `manager-native/README.md`.
- The native Neat manager is Linux-first because `nifeinstall` is Linux; its
  Windows backend compiles and is covered by compile/Wine core checks, but a
  native Windows helper is future work.
- The legacy Windows manager uses `Nife.WebFrame` ABI v3 and WebView2; the
  WebView2 runtime and loader are required on the target machine.
- See `plans/installation-manager.md`, `plans/native-manager.md`, and
  `plans/manager-file-preservation.md` for design history and verification
  records.
