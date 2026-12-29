#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT_DIR = Path(__file__).resolve().parent
SIDECARS = (
    "NifeManagerApp.exe", "nifeinstall.dll", "neatui.dll",
    "app.ui.xml", "app.ui.css", "icon.png",
)
REQUIRED_TOOLS = (
    "x86_64-w64-mingw32-g++",
    "x86_64-w64-mingw32-windres",
    "x86_64-w64-mingw32-strip",
)


class BuildError(RuntimeError):
    pass


def run(cmd: list[str], *, verbose: bool, what: str) -> None:
    if verbose:
        print("+ " + " ".join(cmd), flush=True)
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise BuildError(f"required program not found: {cmd[0]}") from exc
    stdout = proc.stdout.decode("utf-8", "replace")
    stderr = proc.stderr.decode("utf-8", "replace")
    if verbose:
        if stdout:
            print(stdout, end="", flush=True)
        if stderr:
            print(stderr, end="", file=sys.stderr, flush=True)
    if proc.returncode != 0:
        tail = "\n".join((stdout + "\n" + stderr).strip().splitlines()[-40:])
        raise BuildError(f"{what} failed with exit code {proc.returncode}\n{tail}")


def rc_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "\\\\").replace('"', '\\"')


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def check_inputs(manager: Path, icon: Path, version: str) -> None:
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]
    if missing:
        raise BuildError("missing required tools: " + ", ".join(missing))
    for path, label in (
        (SCRIPT_DIR / "setup.cpp", "setup.cpp"),
        (SCRIPT_DIR / "setup.manifest", "setup.manifest"),
        (icon, "icon"),
        (manager, "manager executable"),
    ):
        if not path.is_file():
            raise BuildError(f"{label} not found: {path}")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise BuildError(f"version must be semantic x.y.z: {version!r}")
    for path in (manager, *(manager.parent / name for name in SIDECARS)):
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise BuildError(f"missing, linked or empty manager payload: {path}")
        if path.suffix.lower() not in (".exe", ".dll"):
            continue
        with path.open("rb") as stream:
            header = stream.read(64)
            if len(header) < 64 or not header.startswith(b"MZ"):
                raise BuildError(f"invalid x64 PE file: {path}")
            stream.seek(int.from_bytes(header[60:64], "little"))
            if stream.read(6) != b"PE\0\0\x64\x86":
                raise BuildError(f"invalid x64 PE file: {path}")


def compress_payload(gen_dir: Path, payloads: list[Path]) -> tuple[list[Path], list[int]]:
    out_dir = gen_dir / "payload"
    out_dir.mkdir()
    compressed: list[Path] = []
    sizes: list[int] = []
    for index, source in enumerate(payloads):
        raw = source.read_bytes()
        sizes.append(len(raw))
        packed = zlib.compressobj(9, zlib.DEFLATED, -15)
        data = packed.compress(raw) + packed.flush()
        target = out_dir / f"{index}.deflate"
        target.write_bytes(data)
        compressed.append(target)
    return compressed, sizes


def generate_resources(gen_dir: Path, manager: Path, icon: Path, version: str,
                       packed: list[Path], sizes: list[int]) -> Path:
    parts = version.split(".")
    ver_tuple = ",".join(parts + ["0"])
    manifest_text = (SCRIPT_DIR / "setup.manifest").read_text(encoding="utf-8")
    manifest_text, updates = re.subn(
        r'(<assemblyIdentity[^>]*name="Nife\.InstallationManagerSetup"[^>]*version=")[^"]+(")',
        lambda m: m.group(1) + version + ".0" + m.group(2),
        manifest_text,
        count=1,
    )
    if updates != 1:
        raise BuildError("setup.manifest is missing the Nife.InstallationManagerSetup assemblyIdentity version")
    manifest_path = gen_dir / "setup.manifest"
    manifest_path.write_text(manifest_text, encoding="utf-8")
    if len(packed) != 1 + len(SIDECARS) or len(sizes) != len(packed):
        raise BuildError("setup payload list does not match its resource ids")
    header = "// Generated payload sizes; raw DEFLATE resources follow kPayloadNames order.\n"
    header += "constexpr unsigned int kPayloadSizes[] = {" + ", ".join(str(size) for size in sizes) + "};\n"
    (gen_dir / "setup_payload.h").write_text(header, encoding="ascii")
    sidecars = "\n".join(
        f'{101 + index} RCDATA "{rc_path(path)}"' for index, path in enumerate(packed[1:])
    )
    rc = f'''#include <windows.h>

1 ICON "{rc_path(icon)}"
1 24 "{rc_path(manifest_path)}"
100 RCDATA "{rc_path(packed[0])}"
{sidecars}

1 VERSIONINFO
FILEVERSION {ver_tuple}
PRODUCTVERSION {ver_tuple}
FILEFLAGSMASK 0x3fL
FILEFLAGS 0x0L
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
FILESUBTYPE 0x0L
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904b0"
    BEGIN
      VALUE "CompanyName", "Nife"
      VALUE "FileDescription", "Nife Installation Manager Setup"
      VALUE "FileVersion", "{version}"
      VALUE "InternalName", "NifeInstallationManagerSetup.exe"
      VALUE "LegalCopyright", "LicenseRef-Nife"
      VALUE "OriginalFilename", "NifeInstallationManagerSetup.exe"
      VALUE "ProductName", "Nife Installation Manager"
      VALUE "ProductVersion", "{version}"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
'''
    rc_path_out = gen_dir / "setup.rc"
    rc_path_out.write_text(rc, encoding="utf-8")
    return rc_path_out


def build(args: argparse.Namespace) -> Path:
    manager = Path(args.manager).expanduser().absolute()
    output = resolve_path(args.output)
    icon = resolve_path(args.icon)
    version = (args.version if args.version is not None
               else (REPO / "VERSION").read_text(encoding="utf-8").strip())
    check_inputs(manager, icon, version)
    payloads = [manager, *(manager.parent / name for name in SIDECARS)]
    if any(output == path.resolve() for path in payloads):
        raise BuildError(f"setup output would overwrite a manager payload: {output}")
    payload_size = sum(path.stat().st_size for path in payloads)

    temp_root = Path(tempfile.mkdtemp(
        prefix="nife-win-setup-",
        dir="/tmp/opencode" if Path("/tmp/opencode").is_dir() else None,
    ))
    try:
        gen_dir = temp_root / "gen"
        gen_dir.mkdir()
        packed, sizes = compress_payload(gen_dir, payloads)
        packed_size = sum(path.stat().st_size for path in packed)
        rc_file = generate_resources(gen_dir, manager, icon, version, packed, sizes)
        miniz = Path(args.miniz_dir).resolve() if args.miniz_dir else None
        if miniz is None:
            sys.path.insert(0, str(SCRIPT_DIR))
            from fetch_miniz import fetch_miniz
            miniz = fetch_miniz(temp_root)
        if not (miniz / "miniz.h").is_file() or not (miniz / "miniz_tinfl.c").is_file():
            raise BuildError(f"miniz headers not found in {miniz}")

        obj_dir = temp_root / "obj"
        obj_dir.mkdir()
        app_obj = obj_dir / "setup.o"
        res_obj = obj_dir / "resource.o"
        version_define = f'-DNIFE_MANAGER_VERSION=L"{version}"'

        run([
            "x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-Wall", "-Wextra",
            "-municode", "-mwindows", "-static", "-static-libgcc", "-static-libstdc++",
            "-DUNICODE", "-D_UNICODE", "-DWIN32_LEAN_AND_MEAN", "-DNOMINMAX",
            "-D_WIN32_WINNT=0x0601", version_define,
            "-I", str(gen_dir), "-I", str(miniz),
            "-c", str(SCRIPT_DIR / "setup.cpp"), "-o", str(app_obj),
        ], verbose=args.verbose, what="compile setup.cpp")
        run([
            "x86_64-w64-mingw32-windres", "--target=pe-x86-64", "-I", str(gen_dir),
            "-i", str(rc_file), "-o", str(res_obj),
        ], verbose=args.verbose, what="windres setup resources")

        tmp_exe = temp_root / "NifeInstallationManagerSetup.exe"
        run([
            "x86_64-w64-mingw32-g++", "-municode", "-mwindows",
            "-static", "-static-libgcc", "-static-libstdc++",
            "-o", str(tmp_exe), str(app_obj), str(res_obj),
            str(miniz / "miniz.c"), str(miniz / "miniz_tinfl.c"),
            "-lshell32", "-lole32", "-ladvapi32", "-luser32", "-lgdi32",
            "-lcomctl32", "-luuid",
        ], verbose=args.verbose, what="link NifeInstallationManagerSetup.exe")
        if not tmp_exe.is_file() or tmp_exe.stat().st_size <= packed_size:
            raise BuildError("NifeInstallationManagerSetup.exe was not produced correctly")
        run(["x86_64-w64-mingw32-strip", "--strip-all", str(tmp_exe)],
            verbose=args.verbose, what="strip NifeInstallationManagerSetup.exe")

        output.parent.mkdir(parents=True, exist_ok=True)
        staged = output.with_name(output.name + ".tmp")
        try:
            shutil.copy2(tmp_exe, staged)
            os.replace(staged, output)
        except OSError:
            try:
                staged.unlink()
            except OSError:
                pass
            raise
        print(f"Built {output}")
        print(f"  version: {version}, setup: {output.stat().st_size} bytes, "
              f"manager payload: {payload_size} bytes ({packed_size} compressed)")
        return output
    finally:
        if args.keep_temp:
            print(f"kept work directory: {temp_root}", file=sys.stderr)
        else:
            shutil.rmtree(temp_root, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Nife Installation Manager Setup")
    parser.add_argument("--manager", default=str(REPO / "dist" / "windows" / "NifeInstallationManager.exe"),
                        help="manager executable to embed (default: dist/windows/NifeInstallationManager.exe)")
    parser.add_argument("--output", default=str(REPO / "dist" / "windows" / "NifeInstallationManagerSetup.exe"),
                        help="output setup executable (default: dist/windows/NifeInstallationManagerSetup.exe)")
    parser.add_argument("--version", default=None,
                        help="setup/manager version (default: repository VERSION)")
    parser.add_argument("--icon", default=str(SCRIPT_DIR / "nife.ico"),
                        help="icon file (default: packaging/windows/nife.ico)")
    parser.add_argument("--miniz-dir", default=None,
                        help="miniz source directory (default: fetch into the build workspace)")
    parser.add_argument("--verbose", action="store_true", help="print commands and tool output")
    parser.add_argument("--keep-temp", action="store_true", help="keep temporary build files")
    args = parser.parse_args()
    try:
        build(args)
        return 0
    except (BuildError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
