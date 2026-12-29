# Release guide

How the Nife Installation Manager is versioned, built, tested, and published.
Everything here comes from this repository's scripts and workflows.

## Project release configuration

- Repository: `DauphinDM/nife-installation-manager` (public), default and only
  branch `main`.
- Version file: `VERSION` (`X.Y.Z`). Release tags use `vX.Y.Z`.
- Versioning: increment the patch for fixes, the minor for new features.
  `VERSION` is baked into the Linux desktop entry and the Windows file
  versions, so it must change before building release artifacts.
- CI: `.github/workflows/ci.yml` runs on pushes to `main` and on pull requests.
  Jobs: `linux-native`, `windows-manager-build`, `windows-ui`. CI has no
  release job and never publishes artifacts.
- Release builds and publication are manual from a Linux x86_64 machine with
  this repository and a sibling Nife checkout (`../nife`, or `--nife-dir`).
- The manager consumes the Nife compiler and Neat helper from that checkout.
  Record the Nife commit (`git -C ../nife rev-parse --short HEAD`) in the
  release notes; manager CI builds against Nife `development`.

## Supported release types

Only stable releases are supported. There is no nightly, beta, or release
candidate pipeline in this repository.

| Type | Version / tag | Branch | GitHub release | Automation |
| --- | --- | --- | --- | --- |
| Stable | `X.Y.Z` / `vX.Y.Z` | `main` | Latest release, not a pre-release | Manual: CI checks, local builds, `sha256sum`, `gh release create` |

Tags must point at `main`. Never move or reuse a published tag.

## Build requirements

- Linux tools: CMake, a C++20 compiler, `pkg-config`, GTK 3 and WebKitGTK 4.1
  development packages, `libarchive`, `json-c`, `libcurl`, GLib, Python 3,
  `xvfb-run` (package `xvfb`) for the GUI smoke.
- Cross build: `x86_64-w64-mingw32-g++`, `windres`, `strip`, and Wine
  (`wine`, `wineboot`, `wineserver`) for the Windows tests.
- `gh` authenticated with write access to the repository, and `git`.
- `appimagetool` 1.9.1 cached locally. `packaging/linux/build_manager.py`
  never downloads it; it checks for
  `sha256 ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0`
  (the same pinned tool Nife's packaging uses).

## Release procedure

Run from the repository root after CI on `main` is green.

1. **Prepare the version.** Set `VERSION` to the new `X.Y.Z`, update any
   docs or screenshots that show the version, and commit on a branch with a
   pull request (or directly on `main` only if branch rules allow). Merge so
   `main` CI passes.

2. **Build the Nife tools and the Linux helper.**

   ```sh
   cmake -S ../nife -B ../nife/build -DCMAKE_BUILD_TYPE=Release \
     -DBUILD_TESTING=OFF -DNIFE_WEBFRAME_REQUIRE_WEBKITGTK=ON
   cmake --build ../nife/build --target nifec neatui nifeweb_windows --parallel

   cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
   cmake --build build --target nifeinstall --parallel
   ```

3. **Run the tests.**

   ```sh
   python3 tests/installation_manager_linux.py \
     --lib build/share/nife/native/linux-x64/libnifeinstall.so
   python3 tests/manager.py \
     --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build
   ```

4. **Build the Linux artifacts** into `dist/release/<tag>/`.

   ```sh
   mkdir -p dist/release/vX.Y.Z
   python3 packaging/linux/build_manager.py \
     --nife-dir ../nife --build-dir ../nife/build --helper-build-dir build \
     --skip-build --output dist/linux/nife-installation-manager \
     --appimage dist/release/vX.Y.Z/Nife-Installation-Manager-X.Y.Z-x86_64.AppImage \
     --appimagetool /path/to/appimagetool-x86_64.AppImage

   tar -C dist/linux -czf dist/release/vX.Y.Z/nife-installation-manager-X.Y.Z-linux-x64.tar.gz \
     nife-installation-manager
   ```

   `--skip-build` uses the artifacts from step 2. The AppImage embeds the app
   directory; the tarball is the same portable directory (`AppRun`, desktop
   entry, icon, executable, UI files, `libneatui.so`, `libnifeinstall.so`)
   that can be run in place.

5. **Build and test the Windows artifacts.**

   ```sh
   WIN=/tmp/opencode/manager-win-X.Y.Z
   python3 packaging/windows/build_manager.py \
     --nife-dir ../nife --build-dir ../nife/build --version X.Y.Z \
     --output "$WIN/NifeInstallationManager.exe" \
     --setup-output "$WIN/NifeInstallationManagerSetup.exe" \
     --work-dir "$WIN/work"
   python3 tests/windows_manager.py --manager "$WIN/NifeInstallationManager.exe" \
     --setup "$WIN/NifeInstallationManagerSetup.exe"
   cp "$WIN/NifeInstallationManagerSetup.exe" dist/release/vX.Y.Z/Nife-Installation-Manager-Setup-X.Y.Z.exe

   zip -j -q dist/release/vX.Y.Z/Nife-Installation-Manager-X.Y.Z-windows-x64.zip \
     "$WIN/NifeInstallationManager.exe" "$WIN/NifeManagerApp.exe" "$WIN/nifeinstall.dll" \
     "$WIN/neatui.dll" "$WIN/app.ui.xml" "$WIN/app.ui.css" "$WIN/icon.png"
   ```

   The zip holds those seven files at its root. `tests/windows_manager.py`
   expects `NifeInstallationManager.exe` and its sibling files in one
   directory, which the build output directory already is. The setup embeds
   its payload raw-DEFLATE compressed, and `neatui.dll` is stripped by Nife's
   build (and again by the manager packager if needed).

6. **Checksums.**

   ```sh
   (cd dist/release/vX.Y.Z && sha256sum \
     Nife-Installation-Manager-X.Y.Z-x86_64.AppImage \
     nife-installation-manager-X.Y.Z-linux-x64.tar.gz \
     Nife-Installation-Manager-X.Y.Z-windows-x64.zip \
     Nife-Installation-Manager-Setup-X.Y.Z.exe > SHA256SUMS)
   ```

7. **Tag and publish.**

   ```sh
   git switch main && git pull --ff-only
   git tag -a vX.Y.Z -m "Nife Installation Manager X.Y.Z"
   git push origin vX.Y.Z
   gh release create vX.Y.Z dist/release/vX.Y.Z/* \
     --title "Nife Installation Manager X.Y.Z" \
     --notes-file /tmp/opencode/release-notes-X.Y.Z.md
   ```

   Do not pass `--prerelease` for stable releases. Release notes are written
   by hand from the commit history since the previous tag; there is no
   changelog file in this repository.

## Release artifacts

| File | Contents |
| --- | --- |
| `nife-installation-manager-X.Y.Z-linux-x64.tar.gz` | Portable Linux app directory `nife-installation-manager/` for x86_64, GTK 3. |
| `Nife-Installation-Manager-X.Y.Z-x86_64.AppImage` | Single-file Linux build of the same app directory. |
| `Nife-Installation-Manager-X.Y.Z-windows-x64.zip` | `NifeInstallationManager.exe`, `NifeManagerApp.exe`, `nifeinstall.dll`, `neatui.dll`, `app.ui.xml`, `app.ui.css`, `icon.png`. |
| `Nife-Installation-Manager-Setup-X.Y.Z.exe` | Per-user Windows installer with the same files and uninstaller. |
| `SHA256SUMS` | SHA-256 digests of the files above. |

GitHub also adds source archives for the tag. No Linux package (deb, rpm,
Arch) or auto-update feed exists for this repository.

## Verification

- `gh run list --branch main -L 1` shows a successful `CI` run for the release
  commit, including `linux-native`, `windows-manager-build`, and `windows-ui`.
- `git ls-remote --tags origin vX.Y.Z` resolves to the release commit.
- `gh release view vX.Y.Z --json tagName,isDraft,isPrerelease,assets` reports a
  published, non-prerelease release whose assets match the table above.
- `sha256sum -c SHA256SUMS` passes in the downloaded assets directory (rename
  files back if a browser added suffixes).
- Launch smoke: run the AppImage or `AppRun` once on a desktop session and the
  `.exe` or setup on Windows; the manager opens, lists releases, and loads
  components.

## Known limits

- Linux builds require GTK 3 on the target system; no GTK libraries are
  bundled in the tarball or AppImage.
- The Windows `neatui.dll` is built with optional WebView2 embedding support,
  but the manager never uses `<webview>`, so no WebView2 runtime is required.
- The Linux and Windows builds are not code-signed.
