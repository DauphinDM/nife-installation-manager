# Nife Installation Manager

<p align="center">
  <a href="https://github.com/DauphinDM/nife-installation-manager/releases/latest"><img src="https://img.shields.io/github/v/release/DauphinDM/nife-installation-manager?style=for-the-badge&logo=github&label=release" alt="Latest release"></a>
  <a href="https://github.com/DauphinDM/nife-installation-manager/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/DauphinDM/nife-installation-manager/ci.yml?branch=main&style=for-the-badge&label=CI" alt="CI status"></a>
  <a href="https://github.com/DauphinDM/nife-installation-manager/releases"><img src="https://img.shields.io/github/downloads/DauphinDM/nife-installation-manager/total?style=for-the-badge&logo=github&label=downloads" alt="Downloads"></a>
  <img src="https://img.shields.io/badge/platform-Linux%20x64%20%7C%20Windows%20x64-35b9ff?style=for-the-badge&logo=linux&logoColor=white" alt="Linux x64 and Windows x64">
  <a href="https://github.com/DauphinDM/nife"><img src="https://img.shields.io/badge/UI-Neat%20native-35b9ff?style=for-the-badge" alt="Native Neat UI"></a>
</p>

A small native desktop app for installing, updating, repairing, and removing
Nife toolchains. It reads releases, component catalogs, and archives live from
[DauphinDM/nife](https://github.com/DauphinDM/nife) on GitHub — no Nife builds
are bundled. The interface uses Nife's Neat toolkit: GTK 3 on Linux, Win32 on
Windows, with no browser engine.

| Dark | Light |
| --- | --- |
| ![Nife Installation Manager, dark theme](docs/screenshots/manager-dark.png) | ![Nife Installation Manager, light theme](docs/screenshots/manager-light.png) |

## Download

Grab the latest files from [Releases](https://github.com/DauphinDM/nife-installation-manager/releases/latest):

| Platform | Recommended | Portable |
| --- | --- | --- |
| Linux x64 (GTK 3) | `Nife-Installation-Manager-<version>-x86_64.AppImage` | `nife-installation-manager-<version>-linux-x64.tar.gz` |
| Windows x64 | `Nife-Installation-Manager-Setup-<version>.exe` | `Nife-Installation-Manager-<version>-windows-x64.zip` |

Every release also carries `SHA256SUMS`. The Windows setup installs per-user
and includes an uninstaller.

## Features

- **Releases rail** — every published Nife release, marked `Default` or
  `Installed`, with a short plain-text summary and notes.
- **Component picker** — toolchain parts and libraries with descriptions, live
  search, `Select all` / `Clear all`, and a selected count.
- **Only valid actions** — `Install` / `Apply changes`, `Set default`,
  `Repair`, and a two-click `Uninstall` appear only when they apply.
- **Safe installs** — downloads are checked against GitHub's SHA-256 digests and
  installed transactionally; repair and remove keep local changes.
- **Live status** — progress while an operation runs, and a dismissible banner
  for errors.
- **Dark and light** — square, blocky layout with the blue Nife mark and
  readable release notes flattened from Markdown.

## Build

Needs a sibling Nife checkout (`../nife`) and its build tools.

```sh
# Nife tools: compiler + Neat helpers
cmake -S ../nife -B ../nife/build -DCMAKE_BUILD_TYPE=Release -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON
cmake --build ../nife/build --target nifec neatui nifeweb_windows --parallel

# This repo's Linux installer helper
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target nifeinstall --parallel

# Linux app directory (+ optional AppImage)
python3 packaging/linux/build_manager.py --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build

# Windows manager + setup (MinGW + Wine on Linux)
python3 packaging/windows/build_manager.py --nife-dir ../nife --build-dir ../nife/build
```

## Test

```sh
python3 tests/installation_manager_linux.py --lib build/share/nife/native/linux-x64/libnifeinstall.so
python3 tests/manager.py --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
python3 tests/windows_manager.py --manager dist/windows/NifeInstallationManager.exe --setup dist/windows/NifeInstallationManagerSetup.exe
```

## Docs

| Document | Covers |
| --- | --- |
| [RELEASE_GUIDE.md](RELEASE_GUIDE.md) | Versioning, artifact names, build and publish steps, verification. |
| [manager/README.md](manager/README.md) | App structure, stable ids/actions, state rules, UI host commands. |
| [docs/ui-design.md](docs/ui-design.md) | Visual rules and the sizes/states to check after UI changes. |
| [docs/design-references.md](docs/design-references.md) | References behind the layout and interactions. |
| [docs/screenshots/README.md](docs/screenshots/README.md) | Screenshot notes. |

## Notes and limits

- Linux builds need GTK 3 on the target system; Windows builds are 64-bit.
  Builds are not code-signed.
- Listing and downloading releases needs access to `github.com` and
  `api.github.com`.
- No in-app cancel: close the window to stop an operation.
- Shows up to 8 releases and 48 libraries.

Source layout: `manager/` (UI and state), `native/installer/` (Linux helper),
`packaging/` (Linux and Windows builders), `tests/`.

Screenshots use fixture release metadata and a temporary install root.
