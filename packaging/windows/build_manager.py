#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).resolve().parent
VERSION = (REPO / "VERSION").read_text(encoding="utf-8").strip()
UI_DLLS = ("neatui.dll", "nifeinstall.dll")


def run(command: list[str], what: str) -> None:
    process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if process.returncode:
        raise SystemExit(f"{what} failed ({process.returncode})\n{process.stdout[-4000:]}\n{process.stderr[-4000:]}")


def validate_pe(path: Path, what: str) -> None:
    if not path.is_file():
        raise SystemExit(f"{what} not found: {path}")
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) < 64 or not header.startswith(b"MZ"):
            raise SystemExit(f"{what} is not a PE file: {path}")
        stream.seek(int.from_bytes(header[60:64], "little"))
        if stream.read(6) != b"PE\0\0\x64\x86":
            raise SystemExit(f"{what} is not an x64 PE file: {path}")


def copy_file(source: Path, destination: Path) -> None:
    staged = destination.with_name(destination.name + ".tmp")
    try:
        shutil.copy2(source, staged)
        os.replace(staged, destination)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def nife_repo(args: argparse.Namespace) -> Path:
    candidate = args.nife_dir or os.environ.get("NIFE_REPO") or (REPO.parent / "nife")
    root = Path(candidate).expanduser().resolve()
    if not (root / "lib").is_dir() or not (root / "CMakeLists.txt").is_file():
        raise SystemExit(f"not a Nife source checkout: {root} (use --nife-dir or NIFE_REPO)")
    return root


def build(output: Path, work: Path, version: str, nife_root: Path, build_dir: Path | None = None) -> None:
    compiler = shutil.which("x86_64-w64-mingw32-g++")
    windres = shutil.which("x86_64-w64-mingw32-windres")
    strip = shutil.which("x86_64-w64-mingw32-strip")
    if not compiler or not windres or not strip:
        raise SystemExit("MinGW-w64 compiler, windres and strip are required")
    sys.path.insert(0, str(SCRIPT))
    from fetch_miniz import fetch_miniz

    miniz = fetch_miniz(work)
    rc = work / "manager.rc"
    res = work / "manager-res.o"
    exe = work / "NifeInstallationManager.exe"
    manifest = work / "manager.manifest"
    manifest.write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
        '<assemblyIdentity version="1.0.0.0" processorArchitecture="*" name="Nife.InstallationManager" type="win32"/>'
        '<description>Nife Installation Manager</description>'
        '<dependency><dependentAssembly><assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" '
        'version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>'
        '</dependentAssembly></dependency><trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security>'
        '<requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges>'
        '</security></trustInfo><application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>'
        '<dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>'
        '</windowsSettings></application></assembly>', encoding="utf-8")
    parts = version.split(".")
    if len(parts) != 3 or not all(item.isdigit() for item in parts):
        raise SystemExit(f"invalid manager version: {version}")
    version_tuple = ",".join((*parts, "0"))
    manifest_path = str(manifest.resolve()).replace("\\", "\\\\")
    icon_path = str((SCRIPT / "nife.ico").resolve()).replace("\\", "\\\\")
    rc.write_text(
        f'#include <windows.h>\n1 ICON "{icon_path}"\n1 24 "{manifest_path}"\n'
        f'1 VERSIONINFO\nFILEVERSION {version_tuple}\nPRODUCTVERSION {version_tuple}\n'
        'FILEFLAGSMASK 0x3fL\nFILEFLAGS 0x0L\nFILEOS VOS_NT_WINDOWS32\nFILETYPE VFT_APP\nBEGIN\n'
        ' BLOCK "StringFileInfo" BEGIN BLOCK "040904b0" BEGIN\n'
        '  VALUE "CompanyName", "Nife"\n'
        '  VALUE "FileDescription", "Nife Installation Manager"\n'
        '  VALUE "InternalName", "NifeInstallationManager"\n'
        '  VALUE "OriginalFilename", "NifeInstallationManager.exe"\n'
        '  VALUE "ProductName", "Nife Installation Manager"\n'
        f'  VALUE "ProductVersion", "{version}"\n'
        f'  VALUE "FileVersion", "{version}"\n'
        ' END END\n BLOCK "VarFileInfo" BEGIN VALUE "Translation", 0x409, 1200 END\nEND\n',
        encoding="utf-8")
    common = ["-std=c++20", "-O2", "-Wall", "-Wextra", "-static",
              "-static-libgcc", "-static-libstdc++", "-DUNICODE", "-D_UNICODE",
              "-DWIN32_LEAN_AND_MEAN", "-DNOMINMAX", "-D_WIN32_WINNT=0x0601",
              f'-DNIFE_MANAGER_VERSION="{version}"', f"-I{miniz}", f"-I{SCRIPT}"]
    run([windres, "--target=pe-x86-64", "-i", str(rc), "-o", str(res)], "compile manager resources")
    helper = work / "nifeinstall.dll"
    core = [str(SCRIPT / "manager_core.cpp"), str(miniz / "miniz.c"), str(miniz / "miniz_tinfl.c"),
            str(miniz / "miniz_zip.c"), "-lwinhttp", "-lbcrypt", "-ladvapi32", "-lshell32",
            "-luser32", "-lole32"]
    run([compiler, *common, "-municode", "-mwindows", "-o", str(exe),
         str(SCRIPT / "manager_main.cpp"), str(res), *core], "build manager")
    run([compiler, *common, "-shared", "-DNIFE_MANAGER_DLL", "-o", str(helper), *core], "build manager helper")
    run([strip, "--strip-all", str(exe), str(helper)], "strip manager")
    validate_pe(exe, "manager executable")
    validate_pe(helper, "manager helper")
    if build_dir is None:
        build_dir = work / "tools"
        run(["cmake", "-S", str(nife_root), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release",
             "-DBUILD_TESTING=OFF", "-DNIFE_WEBFRAME_WINDOWS=required"], "configure manager tools")
        run(["cmake", "--build", str(build_dir), "--parallel", "2", "--target",
             "nifec", "nifeweb_windows"], "build manager tools")
    nifec = build_dir / "nifec"
    if not nifec.is_file():
        raise SystemExit(f"missing Nife compiler: {nifec} (pass --build-dir or build nifec)")
    neatui = build_dir / "share/nife/native/windows-x64/neatui.dll"
    if not neatui.is_file():
        raise SystemExit(f"missing Windows neatui.dll: {neatui}")
    validate_pe(neatui, "Windows Neat helper")
    project = REPO / "manager"
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        root = Path(tmp)
        app = root / "app"
        app.mkdir()
        stage = root / "native"
        stage.mkdir()
        shutil.copy2(neatui, stage / "neatui.dll")
        shutil.copy2(helper, stage / "nifeinstall.dll")
        ui = app / "NifeManagerApp.exe"
        run([str(nifec), "--target", "windows-x64", "--lib-dir", str(nife_root / "lib"),
             "--native-dir", str(stage), "-o", str(ui),
             str(project / "src/main.nife"), str(project / "src/manager_core.nife")],
            "build native manager app")
        validate_pe(ui, "native manager app")
        expected = {ui.name, *UI_DLLS}
        actual = {path.name for path in app.iterdir()}
        if actual != expected:
            raise SystemExit(
                f"unexpected native manager outputs: missing={sorted(expected - actual)}, "
                f"extra={sorted(actual - expected)}"
            )
        for name in UI_DLLS:
            if (app / name).read_bytes() != (stage / name).read_bytes():
                raise SystemExit(f"nifec staged an unexpected {name}")
        assets = ("app.ui.xml", "app.ui.css", "icon.png")
        for name in assets:
            source = project / name
            if not source.is_file() or source.stat().st_size == 0:
                raise SystemExit(f"missing manager asset: {source}")
        output.parent.mkdir(parents=True, exist_ok=True)
        # Safety net for Nife builds that did not strip the Windows Neat helper.
        run([strip, "--strip-unneeded", str(app / "neatui.dll")], "strip Windows Neat helper")
        for name in ("NifeManagerApp.exe", *UI_DLLS):
            copy_file(app / name, output.parent / name)
        for name in assets:
            copy_file(project / name, output.parent / name)
        copy_file(exe, output)
        validate_pe(output, "manager executable")
        validate_pe(output.parent / "NifeManagerApp.exe", "native manager app")
        validate_pe(output.parent / "nifeinstall.dll", "manager helper")
        validate_pe(output.parent / "neatui.dll", "Windows Neat helper")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Nife Installation Manager and Windows setup")
    parser.add_argument("--output", type=Path, default=REPO / "dist/windows/NifeInstallationManager.exe")
    parser.add_argument("--setup-output", type=Path, default=REPO / "dist/windows/NifeInstallationManagerSetup.exe")
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--nife-dir", type=Path, help="Nife source checkout (default: NIFE_REPO or ../nife)")
    parser.add_argument("--build-dir", type=Path,
                        help="Prebuilt Nife build with nifec and share/nife/native/windows-x64/neatui.dll")
    parser.add_argument("--keep-temp", action="store_true")
    args = parser.parse_args()
    base = Path("/tmp/opencode")
    base.mkdir(parents=True, exist_ok=True)
    work = args.work_dir.resolve() if args.work_dir else Path(tempfile.mkdtemp(prefix="nife-manager-build-", dir=base))
    work.mkdir(parents=True, exist_ok=True)
    try:
        nife_root = nife_repo(args)
        build(args.output.resolve(), work, args.version, nife_root,
              args.build_dir.resolve() if args.build_dir else None)
        sys.path.insert(0, str(SCRIPT))
        from fetch_miniz import fetch_miniz
        miniz = fetch_miniz(work)
        run([sys.executable, str(SCRIPT / "build_setup.py"), "--manager", str(args.output.resolve()),
             "--output", str(args.setup_output.resolve()), "--version", args.version,
             "--miniz-dir", str(miniz)], "build setup")
        print(f"Built {args.output.resolve()}")
        print(f"Built {args.setup_output.resolve()}")
        return 0
    finally:
        if args.work_dir is None and not args.keep_temp:
            shutil.rmtree(work, ignore_errors=True)
        elif args.work_dir is None:
            print(f"kept work directory: {work}")


if __name__ == "__main__":
    raise SystemExit(main())
