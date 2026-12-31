#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
NIFE_REPO = Path(os.environ.get("NIFE_REPO", REPO.parent / "nife")).resolve()
DIST = REPO / "dist/windows"
ROOT = r"C:\Nife Test"
TITLE = "Nife Installation Manager"

PAUSE_DOWNLOAD = {"suffix": None, "started": threading.Event(), "release": threading.Event()}


class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        suffix = PAUSE_DOWNLOAD["suffix"]
        if suffix and self.path.endswith(suffix):
            PAUSE_DOWNLOAD["started"].set()
            PAUSE_DOWNLOAD["release"].wait(timeout=15)
        super().do_GET()


def fixtures(site, base):
    catalog = json.loads((NIFE_REPO / "lib/catalog.json").read_text())
    catalog = [item for item in catalog if item["name"] in ("Math", "Vector")]
    releases = []
    commit = "0123456789abcdef" * 2 + "01234567"
    for version, case in (("1.0.0", "stable"), ("1.0.1", "nightly"),
                          ("1.0.2", "checksum"), ("1.0.3", "traversal"), ("1.0.4", "crc"),
                          ("1.0.5", "empty-catalog")):
        nightly = case == "nightly"
        tag = "nightly" if nightly else "v" + version
        lib = site / "DauphinDM/nife" / (commit if nightly else tag) / "lib"
        lib.mkdir(parents=True)
        (lib / "catalog.json").write_text(json.dumps([] if case == "empty-catalog" else catalog))
        archive = site / f"nife-{version}-windows-x64.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("bin/nifec.exe", "compiler-" + case)
            for item in catalog:
                z.writestr(f"share/nife/lib/{item['name']}.nife", item["name"] * 500,
                           compress_type=zipfile.ZIP_DEFLATED)
            if case == "traversal":
                z.writestr("../escaped.txt", "unsafe")
        if case == "crc":
            archive.write_bytes(archive.read_bytes().replace(b"compiler-crc", b"compiler-bad"))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        releases.append({
            "tag_name": tag, "name": tag, "prerelease": nightly, "draft": False,
            "target_commitish": "development", "published_at": "2026-01-01T00:00:00Z",
            "body": f"**Commit:** [{commit}]({base}/DauphinDM/nife/commit/{commit})" if nightly else "",
            "assets": [{"name": archive.name, "browser_download_url": base + "/" + archive.name,
                        "size": archive.stat().st_size,
                        "digest": "sha256:" + ("0" * 64 if case == "checksum" else digest)}],
        })
    api = site / "repos/DauphinDM/nife/releases"
    api.parent.mkdir(parents=True)
    api.write_text(json.dumps(releases))


def run_checked(*cmd, env, cwd, expected=0, stderr_contains=None):
    result = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True,
                            text=True, errors="replace", timeout=90)
    if result.returncode != expected:
        raise AssertionError(f"{cmd}: {result.returncode}\n{result.stdout}\n{result.stderr}")
    if stderr_contains is not None and stderr_contains not in result.stderr:
        raise AssertionError(
            f"{cmd}: stderr missing {stderr_contains!r}\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout


def tree_snapshot(path):
    return {
        str(item.relative_to(path)): (
            item.read_bytes() if item.is_file() else None,
            item.lstat().st_ino,
            item.lstat().st_mtime_ns,
        )
        for item in (path, *path.rglob("*"))
    }


def tree_files(path):
    return {str(item.relative_to(path)): item.read_bytes()
            for item in path.rglob("*") if item.is_file()}


def assert_compiler_installed(stable):
    assert (stable / ".installed/compiler").is_file()
    assert (stable / "bin/nifec.exe").read_bytes() == b"compiler-stable"


def assert_healed(cli, root, root_path, stable, baseline):
    assert (root_path / ".default").read_text().strip() == "1.0.0"
    assert (root_path / "bin/nifec.exe").read_bytes() == b"compiler-stable"
    assert_compiler_installed(stable)
    assert tree_files(stable) == baseline
    assert "1.0.0 (default)" in cli("--status", root)


def assert_no_staging(root):
    assert not list(root.glob(".nife-manager-tmp-*"))


def start_file_hold(helper, path, env, cwd):
    proc = subprocess.Popen(["wine", str(helper), path], env=env, cwd=cwd,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    line = proc.stdout.readline().strip()
    if line != "held":
        error = proc.stderr.read()
        proc.kill()
        proc.wait(timeout=10)
        raise AssertionError(f"hold helper failed: {line!r} {error!r}")
    return proc


def stop_file_hold(proc):
    try:
        proc.stdin.write("\n")
        proc.stdin.flush()
    except (BrokenPipeError, OSError):
        pass
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    returncode = proc.wait(timeout=30)
    error = proc.stderr.read()
    proc.stdout.close()
    proc.stderr.close()
    assert returncode == 0, f"hold helper exited {returncode}: {error!r}"


def heal_checks(cli, drive, run):
    match_root = drive / "Nife Heal Match"
    root = r"C:\Nife Heal Match"
    stable = match_root / "1.0.0"
    marker = match_root / ".default"
    compiler = match_root / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert marker.read_text().strip() == "1.0.0"
    assert compiler.read_bytes() == b"compiler-stable"
    assert_compiler_installed(stable)
    assert "1.0.0 (default)" in cli("--status", root)
    baseline = tree_files(stable)
    tree = tree_snapshot(stable)
    compiler_stat = compiler.stat()
    for args in (("--default", root, "1.0.0"),
                 ("--repair", root, "1.0.0"),
                 ("--install", root, "1.0.0", "compiler")):
        marker.unlink()
        assert not marker.exists()
        if args[0] == "--default":
            cli(*args)
            assert tree_snapshot(stable) == tree
        else:
            cli(*args)
        assert_healed(cli, root, match_root, stable, baseline)
        current = compiler.stat()
        assert current.st_ino == compiler_stat.st_ino
        assert current.st_mtime_ns == compiler_stat.st_mtime_ns

    foreign_root = drive / "Nife Heal Foreign"
    root = r"C:\Nife Heal Foreign"
    stable = foreign_root / "1.0.0"
    marker = foreign_root / ".default"
    compiler = foreign_root / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    marker.unlink()
    compiler.write_bytes(b"foreign-compiler")
    tree = tree_snapshot(stable)
    status = cli("--status", root)
    assert "1.0.0" in status and "1.0.0 (default)" not in status
    compiler_stat = compiler.stat()
    for args in (("--default", root, "1.0.0"), ("--repair", root, "1.0.0")):
        cli(*args, expected=1,
            stderr_contains="Refusing to overwrite an unmanaged compiler")
        assert compiler.read_bytes() == b"foreign-compiler"
        current = compiler.stat()
        assert current.st_ino == compiler_stat.st_ino
        assert current.st_mtime_ns == compiler_stat.st_mtime_ns
        assert not marker.exists()
        assert tree_snapshot(stable) == tree
        assert_compiler_installed(stable)
        assert cli("--status", root) == status
        assert_no_staging(foreign_root)

    same_size_root = drive / "Nife Heal Same Size"
    root = r"C:\Nife Heal Same Size"
    stable = same_size_root / "1.0.0"
    marker = same_size_root / ".default"
    compiler = same_size_root / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    marker.unlink()
    altered = b"Compiler-stable"
    assert len(altered) == len(b"compiler-stable")
    compiler.write_bytes(altered)
    tree = tree_snapshot(stable)
    compiler_stat = compiler.stat()
    status = cli("--status", root)
    assert "1.0.0" in status and "1.0.0 (default)" not in status
    for args in (("--default", root, "1.0.0"), ("--repair", root, "1.0.0")):
        cli(*args, expected=1,
            stderr_contains="Refusing to overwrite an unmanaged compiler")
        assert compiler.read_bytes() == altered
        current = compiler.stat()
        assert current.st_ino == compiler_stat.st_ino
        assert current.st_mtime_ns == compiler_stat.st_mtime_ns
        assert not marker.exists()
        assert tree_snapshot(stable) == tree
        assert_compiler_installed(stable)
        assert cli("--status", root) == status
        assert_no_staging(same_size_root)

    large_root = drive / "Nife Heal Large Compare"
    root = r"C:\Nife Heal Large Compare"
    stable = large_root / "1.0.0"
    marker = large_root / ".default"
    compiler = large_root / "bin/nifec.exe"
    version_compiler = stable / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    large = bytes((index * 31 + 7) & 0xFF for index in range(150 * 1024))
    version_compiler.write_bytes(large)
    compiler.write_bytes(large)
    marker.unlink()
    tree = tree_snapshot(stable)
    cli("--default", root, "1.0.0")
    assert marker.read_text().strip() == "1.0.0"
    assert compiler.read_bytes() == large
    assert version_compiler.read_bytes() == large
    assert (stable / ".installed/compiler").is_file()
    assert tree_snapshot(stable) == tree
    marker.unlink()
    altered = bytearray(large)
    altered[-17] ^= 0xFF
    altered = bytes(altered)
    assert len(altered) == len(large)
    compiler.write_bytes(altered)
    tree = tree_snapshot(stable)
    compiler_stat = compiler.stat()
    cli("--default", root, "1.0.0", expected=1,
        stderr_contains="Refusing to overwrite an unmanaged compiler")
    assert compiler.read_bytes() == altered
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert not marker.exists()
    assert tree_snapshot(stable) == tree
    assert (stable / ".installed/compiler").is_file()
    assert version_compiler.read_bytes() == large
    assert_no_staging(large_root)

    directory_root = drive / "Nife Heal Directory"
    root = r"C:\Nife Heal Directory"
    stable = directory_root / "1.0.0"
    marker = directory_root / ".default"
    compiler = directory_root / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    marker.unlink()
    compiler.unlink()
    compiler.mkdir()
    tree = tree_snapshot(stable)
    for args in (("--default", root, "1.0.0"), ("--repair", root, "1.0.0")):
        cli(*args, expected=1, stderr_contains="Unsafe default compiler destination")
        assert compiler.is_dir()
        assert not marker.exists()
        assert tree_snapshot(stable) == tree
        assert_compiler_installed(stable)
        assert_no_staging(directory_root)

    symlink_root = drive / "Nife Heal Symlink"
    root = r"C:\Nife Heal Symlink"
    stable = symlink_root / "1.0.0"
    marker = symlink_root / ".default"
    compiler = symlink_root / "bin/nifec.exe"
    link_helper = drive / "NifeReparseHelper.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_link.cpp", "-o", link_helper], check=True)
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    marker.unlink()
    compiler.unlink()
    run(link_helper, r"C:\Nife Heal Symlink\bin\nifec.exe",
        r"C:\Nife Heal Symlink\1.0.0\bin\nifec.exe")
    assert any(path.name.startswith("nifec.exe") for path in compiler.parent.iterdir())
    tree = tree_snapshot(stable)
    for args in (("--default", root, "1.0.0"), ("--repair", root, "1.0.0")):
        cli(*args, expected=1, stderr_contains="Unsafe default compiler destination")
        assert any(path.name.startswith("nifec.exe") for path in compiler.parent.iterdir())
        assert not marker.exists()
        assert tree_snapshot(stable) == tree
        assert_compiler_installed(stable)
        assert_no_staging(symlink_root)

    missing_root = drive / "Nife Heal Missing"
    root = r"C:\Nife Heal Missing"
    stable = missing_root / "1.0.0"
    marker = missing_root / ".default"
    compiler = missing_root / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    baseline = tree_files(stable)
    for args in (("--default", root, "1.0.0"), ("--repair", root, "1.0.0")):
        marker.unlink()
        compiler.unlink()
        assert not marker.exists() and not compiler.exists()
        cli(*args)
        assert_healed(cli, root, missing_root, stable, baseline)


def empty_marker_checks(cli, drive, env, cwd):
    for label, blank in (("Empty", b""), ("Whitespace", b" \t\r\n"),
                         ("FormFeed", b"\f"), ("VerticalTab", b"\v"),
                         ("FormFeedVerticalTab", b" \f\v\t")):
        name = "Nife Blank Marker " + label
        root_path = drive / name
        root = "C:\\" + name
        commands = (("--default", root, "1.0.0"),
                    ("--repair", root, "1.0.0"),
                    ("--install", root, "1.0.0", "compiler"))
        stable = root_path / "1.0.0"
        marker = root_path / ".default"
        compiler = root_path / "bin/nifec.exe"
        cli("--install", root, "1.0.0", "compiler")
        assert_compiler_installed(stable)
        baseline = tree_files(stable)

        marker.write_bytes(blank)
        compiler.write_bytes(b"foreign-compiler")
        tree = tree_snapshot(stable)
        compiler_stat = compiler.stat()
        marker_stat = marker.stat()
        status = cli("--status", root)
        assert "1.0.0" in status and "1.0.0 (default)" not in status
        for args in commands:
            cli(*args, expected=1,
                stderr_contains="Refusing to overwrite an unmanaged compiler")
            assert compiler.read_bytes() == b"foreign-compiler"
            current = compiler.stat()
            assert current.st_ino == compiler_stat.st_ino
            assert current.st_mtime_ns == compiler_stat.st_mtime_ns
            assert marker.read_bytes() == blank
            current_marker = marker.stat()
            assert current_marker.st_ino == marker_stat.st_ino
            assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
            assert tree_snapshot(stable) == tree
            assert_compiler_installed(stable)
            assert cli("--status", root) == status
            assert_no_staging(root_path)

        compiler.write_bytes(b"compiler-stable")
        for args in commands:
            marker.write_bytes(blank)
            before = compiler.stat()
            cli(*args)
            assert marker.read_bytes() == b"1.0.0\n"
            assert compiler.read_bytes() == b"compiler-stable"
            current = compiler.stat()
            assert current.st_ino == before.st_ino
            assert current.st_mtime_ns == before.st_mtime_ns
            assert_compiler_installed(stable)
            assert tree_files(stable) == baseline
            assert "1.0.0 (default)" in cli("--status", root)
            assert_no_staging(root_path)

        for args in commands:
            marker.write_bytes(blank)
            if compiler.exists():
                compiler.unlink()
            cli(*args)
            assert marker.read_bytes() == b"1.0.0\n"
            assert compiler.read_bytes() == b"compiler-stable"
            assert_compiler_installed(stable)
            assert tree_files(stable) == baseline
            assert "1.0.0 (default)" in cli("--status", root)
            assert_no_staging(root_path)

    for label, content in (("WhitespaceOverCap", b" " * 65537),
                           ("NonWhitespaceOverCap", b" " * 65536 + b"x")):
        name = "Nife Oversized Marker " + label
        root_path = drive / name
        root = "C:\\" + name
        commands = (("--default", root, "1.0.0"),
                    ("--repair", root, "1.0.0"),
                    ("--install", root, "1.0.0", "compiler"))
        stable = root_path / "1.0.0"
        marker = root_path / ".default"
        compiler = root_path / "bin/nifec.exe"
        cli("--install", root, "1.0.0", "compiler")
        assert_compiler_installed(stable)
        marker.write_bytes(content)
        compiler.write_bytes(b"foreign-compiler")
        tree = tree_snapshot(stable)
        compiler_stat = compiler.stat()
        marker_stat = marker.stat()
        status = cli("--status", root)
        assert "1.0.0" in status and "1.0.0 (default)" not in status
        for args in commands:
            cli(*args, expected=1, stderr_contains="Default marker is too large")
            assert compiler.read_bytes() == b"foreign-compiler"
            current = compiler.stat()
            assert current.st_ino == compiler_stat.st_ino
            assert current.st_mtime_ns == compiler_stat.st_mtime_ns
            assert marker.read_bytes() == content
            current_marker = marker.stat()
            assert current_marker.st_ino == marker_stat.st_ino
            assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
            assert tree_snapshot(stable) == tree
            assert_compiler_installed(stable)
            assert cli("--status", root) == status
            assert_no_staging(root_path)

    hold_helper = drive / "NifeHoldMarkerHelper.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_hold.cpp", "-o", hold_helper], check=True)
    locked_path = drive / "Nife Locked Marker"
    root = r"C:\Nife Locked Marker"
    commands = (("--default", root, "1.0.0"),
                ("--repair", root, "1.0.0"),
                ("--install", root, "1.0.0", "compiler"))
    stable = locked_path / "1.0.0"
    marker = locked_path / ".default"
    compiler = locked_path / "bin/nifec.exe"
    cli("--install", root, "1.0.0", "compiler")
    assert_compiler_installed(stable)
    marker.write_bytes(b" \t\r\n")
    compiler.write_bytes(b"foreign-compiler")
    tree = tree_snapshot(stable)
    compiler_stat = compiler.stat()
    marker_stat = marker.stat()
    proc = start_file_hold(hold_helper, root + "\\.default", env, cwd)
    try:
        for args in commands:
            cli(*args, expected=1, stderr_contains="Cannot read default marker")
            assert compiler.read_bytes() == b"foreign-compiler"
            current = compiler.stat()
            assert current.st_ino == compiler_stat.st_ino
            assert current.st_mtime_ns == compiler_stat.st_mtime_ns
            assert marker.read_bytes() == b" \t\r\n"
            current_marker = marker.stat()
            assert current_marker.st_ino == marker_stat.st_ino
            assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
            assert tree_snapshot(stable) == tree
            assert_compiler_installed(stable)
            assert_no_staging(locked_path)
    finally:
        stop_file_hold(proc)


def apply_cleanup_checks(cli, drive, run, env, cwd, manager):
    link_helper = drive / "NifeApplyReparseHelper.exe"
    hold_helper = drive / "NifeApplyHoldHelper.exe"
    registry_helper = drive / "NifeApplyRegistryHelper.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_link.cpp", "-o", link_helper], check=True)
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_hold.cpp", "-o", hold_helper], check=True)
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_registry.cpp", "-o", registry_helper,
                    "-ladvapi32"], check=True)
    missing_path = drive / "Nife Apply Marker Missing"
    missing_root = r"C:\Nife Apply Marker Missing"
    stable = missing_path / "1.0.0"
    marker = missing_path / ".default"
    compiler = missing_path / "bin/nifec.exe"
    cli("--install", missing_root, "1.0.0", "compiler,lib-vector")
    assert marker.read_text().strip() == "1.0.0"
    assert_compiler_installed(stable)
    marker.unlink()
    cli("--install", missing_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert not compiler.exists() and not compiler.is_dir()
    assert not (stable / "bin/nifec.exe").exists()
    assert not (stable / ".installed/compiler").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert "1.0.0 (default)" not in cli("--status", missing_root)
    assert_no_staging(missing_path)
    cli("--install", missing_root, "nightly", "compiler")
    assert marker.read_text().strip() == "nightly"
    assert compiler.read_bytes() == b"compiler-nightly"
    assert (missing_path / "nightly/.installed/compiler").is_file()
    assert "nightly (default)" in cli("--status", missing_root)
    assert_no_staging(missing_path)

    for label, blank in (("Empty", b""), ("Whitespace", b" \t\r\n"),
                         ("FormFeed", b"\f"), ("VerticalTab", b"\v"),
                         ("FormFeedVerticalTab", b" \f\v\t")):
        name = "Nife Apply Blank " + label
        root_path = drive / name
        root = "C:\\" + name
        stable = root_path / "1.0.0"
        marker = root_path / ".default"
        compiler = root_path / "bin/nifec.exe"
        cli("--install", root, "1.0.0", "compiler")
        assert_compiler_installed(stable)
        marker.write_bytes(blank)
        cli("--install", root, "1.0.0", "lib-math")
        assert marker.read_bytes() == blank
        assert not compiler.exists() and not compiler.is_dir()
        assert not (stable / "bin/nifec.exe").exists()
        assert not (stable / ".installed/compiler").exists()
        assert (stable / ".installed/lib-math").is_file()
        assert "1.0.0 (default)" not in cli("--status", root)
        assert_no_staging(root_path)
        cli("--install", root, "nightly", "compiler")
        assert marker.read_text().strip() == "nightly"
        assert compiler.read_bytes() == b"compiler-nightly"
        assert "nightly (default)" in cli("--status", root)
        assert_no_staging(root_path)

    owned_path = drive / "Nife Apply Owned"
    owned_root = r"C:\Nife Apply Owned"
    stable = owned_path / "1.0.0"
    marker = owned_path / ".default"
    compiler = owned_path / "bin/nifec.exe"
    cli("--install", owned_root, "1.0.0", "compiler")
    assert marker.read_text().strip() == "1.0.0"
    cli("--install", owned_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert not compiler.exists()
    assert not (stable / "bin/nifec.exe").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert_no_staging(owned_path)

    foreign_path = drive / "Nife Apply Foreign"
    foreign_root = r"C:\Nife Apply Foreign"
    stable = foreign_path / "1.0.0"
    marker = foreign_path / ".default"
    compiler = foreign_path / "bin/nifec.exe"
    cli("--install", foreign_root, "1.0.0", "compiler,lib-vector")
    marker.unlink()
    foreign = b"foreign-compiler"
    compiler.write_bytes(foreign)
    before = compiler.stat()
    cli("--install", foreign_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert compiler.read_bytes() == foreign
    current = compiler.stat()
    assert current.st_ino == before.st_ino
    assert current.st_mtime_ns == before.st_mtime_ns
    assert not (stable / "bin/nifec.exe").exists()
    assert not (stable / ".installed/compiler").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert_no_staging(foreign_path)

    directory_path = drive / "Nife Apply Directory"
    directory_root = r"C:\Nife Apply Directory"
    stable = directory_path / "1.0.0"
    marker = directory_path / ".default"
    compiler = directory_path / "bin/nifec.exe"
    cli("--install", directory_root, "1.0.0", "compiler")
    marker.unlink()
    compiler.unlink()
    compiler.mkdir()
    (compiler / "keep").write_bytes(b"keep")
    cli("--install", directory_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert compiler.is_dir() and (compiler / "keep").read_bytes() == b"keep"
    assert not (stable / "bin/nifec.exe").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert_no_staging(directory_path)

    reparse_path = drive / "Nife Apply Reparse"
    reparse_root = r"C:\Nife Apply Reparse"
    stable = reparse_path / "1.0.0"
    marker = reparse_path / ".default"
    compiler = reparse_path / "bin/nifec.exe"
    target = drive / "NifeApplyReparseTarget.exe"
    target.write_bytes(b"compiler-stable")
    cli("--install", reparse_root, "1.0.0", "compiler")
    marker.unlink()
    compiler.unlink()
    run(link_helper, r"C:\Nife Apply Reparse\bin\nifec.exe",
        r"C:\NifeApplyReparseTarget.exe")
    run(link_helper, "--check", r"C:\Nife Apply Reparse\bin\nifec.exe",
        r"C:\NifeApplyReparseTarget.exe")
    entries = sorted(path.name for path in compiler.parent.iterdir())
    cli("--install", reparse_root, "1.0.0", "lib-math")
    assert not marker.exists()
    run(link_helper, "--check", r"C:\Nife Apply Reparse\bin\nifec.exe",
        r"C:\NifeApplyReparseTarget.exe")
    assert sorted(path.name for path in compiler.parent.iterdir()) == entries
    assert target.read_bytes() == b"compiler-stable"
    assert not (stable / "bin/nifec.exe").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert_no_staging(reparse_path)

    other_path = drive / "Nife Apply Other Default"
    other_root = r"C:\Nife Apply Other Default"
    stable = other_path / "1.0.0"
    nightly = other_path / "nightly"
    marker = other_path / ".default"
    compiler = other_path / "bin/nifec.exe"
    cli("--install", other_root, "1.0.0", "compiler")
    cli("--install", other_root, "nightly", "compiler")
    cli("--default", other_root, "nightly")
    marker.unlink()
    cli("--install", other_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert not (stable / "bin/nifec.exe").exists()
    assert compiler.read_bytes() == b"compiler-nightly"
    assert (nightly / "bin/nifec.exe").read_bytes() == b"compiler-nightly"
    status = cli("--status", other_root)
    assert "nightly" in status
    assert "1.0.0 (default)" not in status
    assert_no_staging(other_path)

    named_path = drive / "Nife Apply Named Other"
    named_root = r"C:\Nife Apply Named Other"
    stable = named_path / "1.0.0"
    nightly = named_path / "nightly"
    marker = named_path / ".default"
    compiler = named_path / "bin/nifec.exe"
    cli("--install", named_root, "1.0.0", "compiler")
    cli("--install", named_root, "nightly", "compiler")
    cli("--default", named_root, "nightly")
    cli("--install", named_root, "1.0.0", "lib-math")
    assert marker.read_text().strip() == "nightly"
    assert not (stable / "bin/nifec.exe").exists()
    assert compiler.read_bytes() == b"compiler-nightly"
    assert (nightly / "bin/nifec.exe").read_bytes() == b"compiler-nightly"
    assert "nightly (default)" in cli("--status", named_root)
    assert_no_staging(named_path)

    absent_root_path = drive / "Nife Apply No Cleanup"
    absent_root = r"C:\Nife Apply No Cleanup"
    stable = absent_root_path / "1.0.0"
    marker = absent_root_path / ".default"
    compiler = absent_root_path / "bin/nifec.exe"
    compiler.parent.mkdir(parents=True)
    compiler.write_bytes(b"compiler-stable")
    before = compiler.stat()
    cli("--install", absent_root, "1.0.0", "lib-math")
    cli("--install", absent_root, "1.0.0", "lib-vector")
    assert not marker.exists()
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == before.st_ino
    assert current.st_mtime_ns == before.st_mtime_ns
    assert (stable / ".installed/lib-math").is_file()
    assert (stable / ".installed/lib-vector").is_file()
    assert_no_staging(absent_root_path)

    oversized_path = drive / "Nife Apply Marker Oversized"
    oversized_root = r"C:\Nife Apply Marker Oversized"
    stable = oversized_path / "1.0.0"
    marker = oversized_path / ".default"
    compiler = oversized_path / "bin/nifec.exe"
    cli("--install", oversized_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler_stat = compiler.stat()
    oversized = b" " * 65537
    marker.write_bytes(oversized)
    marker_stat = marker.stat()
    cli("--install", oversized_root, "1.0.0", "lib-math", expected=1,
        stderr_contains="Default marker is too large")
    assert marker.read_bytes() == oversized
    current_marker = marker.stat()
    assert current_marker.st_ino == marker_stat.st_ino
    assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
    assert tree_files(stable) == baseline
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert_no_staging(oversized_path)

    directory_marker_path = drive / "Nife Apply Marker Directory"
    directory_marker_root = r"C:\Nife Apply Marker Directory"
    stable = directory_marker_path / "1.0.0"
    marker = directory_marker_path / ".default"
    compiler = directory_marker_path / "bin/nifec.exe"
    cli("--install", directory_marker_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler_stat = compiler.stat()
    marker.unlink()
    marker.mkdir()
    (marker / "keep").write_bytes(b"keep")
    marker_stat = marker.stat()
    cli("--install", directory_marker_root, "1.0.0", "lib-math", expected=1,
        stderr_contains="Unsafe default compiler destination")
    assert marker.is_dir() and (marker / "keep").read_bytes() == b"keep"
    current_marker = marker.stat()
    assert current_marker.st_ino == marker_stat.st_ino
    assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
    assert tree_files(stable) == baseline
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert_no_staging(directory_marker_path)

    reparse_marker_path = drive / "Nife Apply Marker Reparse"
    reparse_marker_root = r"C:\Nife Apply Marker Reparse"
    stable = reparse_marker_path / "1.0.0"
    marker = reparse_marker_path / ".default"
    compiler = reparse_marker_path / "bin/nifec.exe"
    cli("--install", reparse_marker_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler_stat = compiler.stat()
    marker_target = drive / "NifeApplyMarkerTarget.txt"
    marker_target.write_bytes(b" \r\n")
    marker_target_win = r"C:\NifeApplyMarkerTarget.txt"
    marker.unlink()
    run(link_helper, r"C:\Nife Apply Marker Reparse\.default", marker_target_win)
    run(link_helper, "--check", r"C:\Nife Apply Marker Reparse\.default", marker_target_win)
    cli("--install", reparse_marker_root, "1.0.0", "lib-math", expected=1,
        stderr_contains="Unsafe default compiler destination")
    run(link_helper, "--check", r"C:\Nife Apply Marker Reparse\.default", marker_target_win)
    assert marker_target.read_bytes() == b" \r\n"
    assert tree_files(stable) == baseline
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert_no_staging(reparse_marker_path)

    marker_target.write_bytes(b"1.0.0\n")
    status = cli("--status", reparse_marker_root)
    assert "1.0.0" in status and "(default)" not in status, status
    for args in (("--default", reparse_marker_root, "1.0.0"),
                 ("--repair", reparse_marker_root, "1.0.0"),
                 ("--install", reparse_marker_root, "1.0.0", "compiler")):
        cli(*args, expected=1, stderr_contains="Unsafe default compiler destination")
        run(link_helper, "--check", r"C:\Nife Apply Marker Reparse\.default", marker_target_win)
        assert marker_target.read_bytes() == b"1.0.0\n"
        assert tree_files(stable) == baseline
        assert compiler.read_bytes() == b"compiler-stable"
        current = compiler.stat()
        assert current.st_ino == compiler_stat.st_ino
        assert current.st_mtime_ns == compiler_stat.st_mtime_ns
        assert_no_staging(reparse_marker_path)
    assert "(default)" not in cli("--status", reparse_marker_root)

    locked_marker_path = drive / "Nife Apply Marker Locked"
    locked_marker_root = r"C:\Nife Apply Marker Locked"
    stable = locked_marker_path / "1.0.0"
    marker = locked_marker_path / ".default"
    compiler = locked_marker_path / "bin/nifec.exe"
    cli("--install", locked_marker_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler_stat = compiler.stat()
    marker.write_bytes(b" \t\r\n")
    marker_stat = marker.stat()
    proc = start_file_hold(hold_helper, locked_marker_root + "\\.default", env, cwd)
    try:
        cli("--install", locked_marker_root, "1.0.0", "lib-math", expected=1,
            stderr_contains="Cannot read default marker")
        assert marker.read_bytes() == b" \t\r\n"
        current_marker = marker.stat()
        assert current_marker.st_ino == marker_stat.st_ino
        assert current_marker.st_mtime_ns == marker_stat.st_mtime_ns
        assert tree_files(stable) == baseline
        assert compiler.read_bytes() == b"compiler-stable"
        current = compiler.stat()
        assert current.st_ino == compiler_stat.st_ino
        assert current.st_mtime_ns == compiler_stat.st_mtime_ns
        assert_no_staging(locked_marker_path)
    finally:
        stop_file_hold(proc)

    race_path = drive / "Nife Apply Marker Race"
    race_root = r"C:\Nife Apply Marker Race"
    stable = race_path / "1.0.0"
    marker = race_path / ".default"
    compiler = race_path / "bin/nifec.exe"
    cli("--install", race_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler_stat = compiler.stat()
    marker.unlink()
    PAUSE_DOWNLOAD["suffix"] = "/nife-1.0.0-windows-x64.zip"
    PAUSE_DOWNLOAD["started"].clear()
    PAUSE_DOWNLOAD["release"].clear()
    proc = None
    try:
        proc = subprocess.Popen(["wine", str(manager), "--install", race_root, "1.0.0", "lib-math"],
                                env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, errors="replace")
        try:
            assert PAUSE_DOWNLOAD["started"].wait(timeout=10)
            marker.mkdir()
            (marker / "keep").write_bytes(b"keep")
        finally:
            PAUSE_DOWNLOAD["release"].set()
        stdout, stderr = proc.communicate(timeout=90)
    finally:
        PAUSE_DOWNLOAD["suffix"] = None
        PAUSE_DOWNLOAD["release"].set()
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    assert proc.returncode == 1, (proc.returncode, stdout, stderr)
    assert "Unsafe default compiler destination" in stderr, stderr
    assert marker.is_dir() and (marker / "keep").read_bytes() == b"keep"
    assert tree_files(stable) == baseline
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert_no_staging(race_path)

    registry_path = drive / "Nife Apply Registry Rollback"
    registry_root = r"C:\Nife Apply Registry Rollback"
    stable = registry_path / "1.0.0"
    marker = registry_path / ".default"
    compiler = registry_path / "bin/nifec.exe"
    cli("--install", registry_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    marker.unlink()
    compiler_stat = compiler.stat()
    registry_proc = subprocess.Popen(["wine", str(registry_helper), "--lock-hold"],
                                     env=env, cwd=cwd, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True)
    try:
        line = registry_proc.stdout.readline().strip()
        assert line == "locked", (line, registry_proc.stderr.read())
        cli("--install", registry_root, "1.0.0", "lib-math", expected=1,
            stderr_contains="Cannot open HKCU\\Environment")
    finally:
        try:
            registry_proc.stdin.write("\n")
            registry_proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        try:
            registry_proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        returncode = registry_proc.wait(timeout=30)
        registry_error = registry_proc.stderr.read()
        registry_proc.stdout.close()
        registry_proc.stderr.close()
    assert returncode == 0, f"registry helper exited {returncode}: {registry_error!r}"
    assert tree_files(stable) == baseline
    assert not marker.exists()
    assert compiler.read_bytes() == b"compiler-stable"
    current = compiler.stat()
    assert current.st_ino == compiler_stat.st_ino
    assert current.st_mtime_ns == compiler_stat.st_mtime_ns
    assert_no_staging(registry_path)
    cli("--install", registry_root, "1.0.0", "lib-math")
    assert not marker.exists()
    assert not compiler.exists()
    assert not (stable / "bin/nifec.exe").exists()
    assert not (stable / ".installed/compiler").exists()
    assert (stable / ".installed/lib-math").is_file()
    assert_no_staging(registry_path)

    if os.geteuid() != 0:
        rollback_path = drive / "Nife Apply Rollback"
        rollback_root = r"C:\Nife Apply Rollback"
        stable = rollback_path / "1.0.0"
        marker = rollback_path / ".default"
        compiler = rollback_path / "bin/nifec.exe"
        cli("--install", rollback_root, "1.0.0", "compiler")
        baseline = tree_files(stable)
        marker.unlink()
        before = compiler.stat()
        mode = compiler.parent.stat().st_mode
        compiler.parent.chmod(0o555)
        try:
            cli("--install", rollback_root, "1.0.0", "lib-math", expected=1,
                stderr_contains="Cannot move")
        finally:
            compiler.parent.chmod(mode)
        assert tree_files(stable) == baseline
        assert not marker.exists()
        assert compiler.read_bytes() == b"compiler-stable"
        current = compiler.stat()
        assert current.st_ino == before.st_ino
        assert current.st_mtime_ns == before.st_mtime_ns
        assert_no_staging(rollback_path)
        cli("--install", rollback_root, "1.0.0", "lib-math")
        assert not marker.exists()
        assert not compiler.exists()
        assert (stable / ".installed/lib-math").is_file()
        assert_no_staging(rollback_path)


def lifecycle(cli, drive, cli_root=ROOT):
    root = drive / "Nife Test"
    stable = root / "1.0.0"
    markers = stable / ".installed"
    libs = stable / "share/nife/lib"
    assert cli("--version").strip()
    listing = cli("--list")
    assert "1.0.0" in listing and "nightly" in listing, listing
    cli("--install", cli_root, "1.0.0", "compiler,lib-vector")
    assert "1.0.0 (default)" in cli("--status", cli_root)
    assert (root / ".default").read_text().strip() == "1.0.0"
    assert (root / "bin/nifec.exe").read_bytes() == b"compiler-stable"
    for name in ("Math", "Vector"):
        assert (markers / ("lib-" + name.lower())).is_file()
        assert (libs / (name + ".nife")).read_text() == name * 500
    assert (markers / "compiler").is_file()
    local = libs / "local.nife"
    local.write_bytes(b"local")
    local_id = local.stat().st_ino
    empty = stable / "custom/empty"
    empty.mkdir(parents=True)
    (libs / "Math.nife").unlink()
    cli("--repair", cli_root, "1.0.0")
    assert (libs / "Math.nife").read_text() == "Math" * 500
    assert local.read_bytes() == b"local" and empty.is_dir()
    assert local.stat().st_ino == local_id
    cli("--install", cli_root, "1.0.0", "compiler")
    assert local.read_bytes() == b"local" and empty.is_dir()
    for name in ("Math", "Vector"):
        assert not (markers / ("lib-" + name.lower())).exists()
        assert not (libs / (name + ".nife")).exists()
    conflict = libs / "MATH.nife"
    conflict.write_bytes(b"mine")
    cli("--install", cli_root, "1.0.0", "compiler,lib-vector", expected=1)
    assert conflict.read_bytes() == b"mine" and local.read_bytes() == b"local"
    assert not (markers / "lib-math").exists() and not (libs / "Vector.nife").exists()
    cli("--install", cli_root, "nightly", "compiler")
    for version, case in (("1.0.0", "stable"), ("nightly", "nightly")):
        cli("--default", cli_root, version)
        assert (root / ".default").read_text().strip() == version
        assert (root / "bin/nifec.exe").read_bytes() == ("compiler-" + case).encode()
    for version in ("1.0.2", "1.0.3", "1.0.4"):
        cli("--install", cli_root, version, "compiler", expected=1)
        assert not (root / version / ".installed/compiler").exists()
        assert not (root / version / "bin/nifec.exe").exists()
    cli("--install", cli_root, "1.0.5", "compiler", expected=1,
        stderr_contains="Invalid library catalog")
    assert not (root / "1.0.5").exists()
    assert_no_staging(root)
    assert not list(drive.rglob("escaped.txt"))
    cli("--uninstall", cli_root, "nightly")
    assert not (root / "nightly").exists()
    assert not (root / ".default").exists()
    assert not (root / "bin/nifec.exe").exists()


def uninstall_checks(cli, drive, run):
    heal_path = drive / "Nife Uninstall Heal"
    heal_root = r"C:\Nife Uninstall Heal"
    stable = heal_path / "1.0.0"
    marker = heal_path / ".default"
    compiler = heal_path / "bin/nifec.exe"
    cli("--install", heal_root, "1.0.0", "compiler")
    assert marker.read_text().strip() == "1.0.0"
    assert compiler.read_bytes() == b"compiler-stable"
    assert_compiler_installed(stable)
    marker.unlink()
    cli("--uninstall", heal_root, "1.0.0")
    assert not stable.exists() and not marker.exists() and not compiler.exists()
    assert_no_staging(heal_path)
    cli("--install", heal_root, "nightly", "compiler")
    nightly = heal_path / "nightly"
    assert marker.read_text().strip() == "nightly"
    assert compiler.read_bytes() == b"compiler-nightly"
    assert (nightly / ".installed/compiler").is_file()
    assert (nightly / "bin/nifec.exe").read_bytes() == b"compiler-nightly"
    assert "nightly (default)" in cli("--status", heal_root)
    assert_no_staging(heal_path)
    cli("--uninstall", heal_root, "nightly")
    assert not nightly.exists() and not marker.exists() and not compiler.exists()

    other_path = drive / "Nife Uninstall Other"
    other_root = r"C:\Nife Uninstall Other"
    stable = other_path / "1.0.0"
    nightly = other_path / "nightly"
    marker = other_path / ".default"
    compiler = other_path / "bin/nifec.exe"
    cli("--install", other_root, "1.0.0", "compiler")
    cli("--install", other_root, "nightly", "compiler")
    cli("--default", other_root, "nightly")
    cli("--uninstall", other_root, "1.0.0")
    assert not stable.exists() and nightly.is_dir()
    assert marker.read_text().strip() == "nightly"
    assert compiler.read_bytes() == b"compiler-nightly"
    assert "nightly (default)" in cli("--status", other_root)
    cli("--install", other_root, "1.0.0", "compiler")
    marker.unlink()
    cli("--uninstall", other_root, "1.0.0")
    assert not stable.exists() and nightly.is_dir()
    assert not marker.exists()
    assert compiler.read_bytes() == b"compiler-nightly"
    assert_no_staging(other_path)

    foreign_path = drive / "Nife Uninstall Foreign"
    foreign_root = r"C:\Nife Uninstall Foreign"
    stable = foreign_path / "1.0.0"
    marker = foreign_path / ".default"
    compiler = foreign_path / "bin/nifec.exe"
    cli("--install", foreign_root, "1.0.0", "compiler")
    marker.unlink()
    foreign = b"foreign-compile"
    assert len(foreign) == len(b"compiler-stable")
    compiler.write_bytes(foreign)
    before = compiler.stat()
    cli("--uninstall", foreign_root, "1.0.0")
    assert not stable.exists() and not marker.exists()
    assert compiler.read_bytes() == foreign
    current = compiler.stat()
    assert current.st_ino == before.st_ino
    assert current.st_mtime_ns == before.st_mtime_ns
    assert_no_staging(foreign_path)

    readonly_path = drive / "Nife Uninstall Readonly"
    readonly_root = r"C:\Nife Uninstall Readonly"
    stable = readonly_path / "1.0.0"
    marker = readonly_path / ".default"
    compiler = readonly_path / "bin/nifec.exe"
    cli("--install", readonly_root, "1.0.0", "compiler")
    local = stable / "custom/local.nife"
    local.parent.mkdir(parents=True)
    local.write_bytes(b"local")
    readonly = stable / "custom/readonly.txt"
    readonly.write_bytes(b"readonly")
    readonly.chmod(0o444)
    try:
        cli("--repair", readonly_root, "1.0.0")
        assert local.read_bytes() == b"local"
        assert readonly.read_bytes() == b"readonly"
        assert_compiler_installed(stable)
        assert_no_staging(readonly_path)
        cli("--uninstall", readonly_root, "1.0.0")
        assert not stable.exists() and not marker.exists() and not compiler.exists()
        assert_no_staging(readonly_path)
    finally:
        if readonly.parent.exists():
            readonly.chmod(0o644)

    directory_path = drive / "Nife Uninstall Directory"
    directory_root = r"C:\Nife Uninstall Directory"
    stable = directory_path / "1.0.0"
    marker = directory_path / ".default"
    compiler = directory_path / "bin/nifec.exe"
    cli("--install", directory_root, "1.0.0", "compiler")
    marker.unlink()
    compiler.unlink()
    compiler.mkdir()
    (compiler / "keep").write_bytes(b"keep")
    cli("--uninstall", directory_root, "1.0.0")
    assert not stable.exists() and not marker.exists()
    assert compiler.is_dir() and (compiler / "keep").read_bytes() == b"keep"
    assert_no_staging(directory_path)

    reparse_path = drive / "Nife Uninstall Reparse"
    reparse_root = r"C:\Nife Uninstall Reparse"
    stable = reparse_path / "1.0.0"
    marker = reparse_path / ".default"
    compiler = reparse_path / "bin/nifec.exe"
    link_helper = drive / "NifeUninstallReparseHelper.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_link.cpp", "-o", link_helper], check=True)
    target = drive / "NifeUninstallReparseTarget.exe"
    target.write_bytes(b"compiler-stable")
    cli("--install", reparse_root, "1.0.0", "compiler")
    marker.unlink()
    compiler.unlink()
    run(link_helper, r"C:\Nife Uninstall Reparse\bin\nifec.exe",
        r"C:\NifeUninstallReparseTarget.exe")
    run(link_helper, "--check", r"C:\Nife Uninstall Reparse\bin\nifec.exe",
        r"C:\NifeUninstallReparseTarget.exe")
    entries = sorted(path.name for path in compiler.parent.iterdir())
    assert any(name.startswith("nifec.exe") for name in entries)
    cli("--uninstall", reparse_root, "1.0.0")
    assert not stable.exists() and not marker.exists()
    run(link_helper, "--check", r"C:\Nife Uninstall Reparse\bin\nifec.exe",
        r"C:\NifeUninstallReparseTarget.exe")
    assert sorted(path.name for path in compiler.parent.iterdir()) == entries
    assert target.read_bytes() == b"compiler-stable"
    assert_no_staging(reparse_path)

    rollback_path = drive / "Nife Uninstall Rollback"
    rollback_root = r"C:\Nife Uninstall Rollback"
    stable = rollback_path / "1.0.0"
    marker = rollback_path / ".default"
    compiler = rollback_path / "bin/nifec.exe"
    cli("--install", rollback_root, "1.0.0", "compiler")
    baseline = tree_files(stable)
    compiler.unlink()
    compiler.mkdir()
    cli("--uninstall", rollback_root, "1.0.0", expected=1,
        stderr_contains="Unsafe default compiler destination")
    assert compiler.is_dir()
    assert marker.read_text().strip() == "1.0.0"
    assert tree_files(stable) == baseline
    assert "1.0.0 (default)" in cli("--status", rollback_root)
    assert_no_staging(rollback_path)

    removal_path = drive / "Nife Uninstall Remove Rollback"
    removal_root = r"C:\Nife Uninstall Remove Rollback"
    stable = removal_path / "1.0.0"
    marker = removal_path / ".default"
    compiler = removal_path / "bin/nifec.exe"
    cli("--install", removal_root, "1.0.0", "compiler")
    marker.unlink()
    baseline = tree_files(stable)
    before = compiler.stat()
    if os.geteuid() != 0:
        mode = compiler.parent.stat().st_mode
        compiler.parent.chmod(0o555)
        try:
            cli("--uninstall", removal_root, "1.0.0", expected=1,
                stderr_contains="Cannot move")
        finally:
            compiler.parent.chmod(mode)
        assert tree_files(stable) == baseline
        assert not marker.exists()
        assert compiler.read_bytes() == b"compiler-stable"
        current = compiler.stat()
        assert current.st_ino == before.st_ino
        assert current.st_mtime_ns == before.st_mtime_ns
        assert_no_staging(removal_path)
        cli("--uninstall", removal_root, "1.0.0")
        assert not stable.exists() and not compiler.exists()


def assert_worker_progress(operation, events):
    assert events, operation
    assert all(event["operation"] == operation for event in events), operation
    assert all(event["total"] == 300 for event in events), events
    percents = [event["done"] * 100 // event["total"] for event in events]
    assert percents[0] >= 0 and percents[-1] == 100, percents
    assert all(a <= b for a, b in zip(percents, percents[1:])), percents
    order = ["download", "verify", "extract", "install", "done"]
    phases = [event["phase"] for event in events]
    assert set(phases) == set(order), phases
    ranks = [order.index(phase) for phase in phases]
    assert ranks == sorted(ranks), phases
    grouped = {phase: [event for event in events if event["phase"] == phase] for phase in order}
    asset = "nife-1.0.0-windows-x64.zip"
    assert all(event["message"] == "Downloading " + asset for event in grouped["download"])
    assert all(event["message"] == "Verifying SHA-256" for event in grouped["verify"])
    assert all(event["message"] == "Installing 1.0.0" for event in grouped["install"])
    assert all(event["message"] == "Installed 1.0.0" for event in grouped["done"])
    assert all(event["done"] == 100 for event in grouped["verify"]), grouped["verify"]
    assert all(event["done"] == 200 for event in grouped["install"]), grouped["install"]
    assert all(event["done"] == 300 for event in grouped["done"]), grouped["done"]
    download = grouped["download"]
    assert len(download) >= 2, download
    assert download[0]["done"] == 0 and download[-1]["done"] == 100, download
    assert all(0 <= event["done"] <= 100 for event in download), download
    entries = ["bin/nifec.exe", "share/nife/lib/Math.nife", "share/nife/lib/Vector.nife"]
    extract = grouped["extract"]
    assert len(extract) == len(entries), extract
    assert all(event["message"].startswith("Extracting ") for event in extract), extract
    assert sorted(event["message"][len("Extracting "):] for event in extract) == sorted(entries), extract
    assert all(100 <= event["done"] <= 200 for event in extract), extract


def extended_root_checks(cli, drive):
    root = r"\\?\C:\Nife Extended"
    path = drive / "Nife Extended"
    try:
        cli("--install", root, "1.0.0", "compiler,lib-vector")
        stable = path / "1.0.0"
        assert (path / ".default").read_text().strip() == "1.0.0"
        assert (path / "bin/nifec.exe").read_bytes() == b"compiler-stable"
        assert_compiler_installed(stable)
        assert (stable / "share/nife/lib/Vector.nife").read_text() == "Vector" * 500
        assert "1.0.0 (default)" in cli("--status", root)
        nested = stable / "custom/nested/deep"
        nested.mkdir(parents=True)
        (nested / "local.txt").write_bytes(b"local")
        cli("--repair", root, "1.0.0")
        assert (nested / "local.txt").read_bytes() == b"local"
        assert_compiler_installed(stable)
        assert_no_staging(path)
        cli("--uninstall", root, "1.0.0")
        assert not stable.exists()
        assert not (path / ".default").exists() and not (path / "bin/nifec.exe").exists()
        assert_no_staging(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def worker_checks(run, manager, drive):
    tmp = drive / "probe"
    tmp.mkdir()
    dll = shutil.copy(manager.with_name("nifeinstall.dll"), tmp)
    probe = tmp / "probe.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-static", REPO / "tests/windows_manager_probe.cpp",
                    dll, "-o", probe], check=True)
    version = "1.0.0"
    root = r"C:\Worker Test"
    commands = ["snapshot", "refresh", "catalog", "install", "repair", "set_default", "snapshot",
                "uninstall"]
    requests = []
    for i, command in enumerate(commands, 1):
        request = {"id": i, "command": command}
        if command not in ("snapshot", "refresh"):
            request["version"] = version
        if command == "install":
            request["components"] = ["compiler", "lib-vector"]
        requests.append(json.dumps(request))
    replies = []
    progress = {}
    for line in run(probe, root, *requests).splitlines():
        message = json.loads(line)
        assert message["id"] == len(replies) + 1, message
        if message.get("event") == "progress":
            assert message["operation"] == commands[len(replies)], message
            assert message["phase"] and message["message"] and 0 <= message["done"] <= message["total"]
            progress.setdefault(message["operation"], []).append(message)
        else:
            assert message["ok"] is True, message
            replies.append(message["data"])
    for operation in ("install", "repair"):
        assert_worker_progress(operation, progress[operation])
    empty, refresh, catalog, installed, repaired, active, snapshot, removed = replies
    for state in (empty, removed):
        assert state["root"] == root and state["installed"] == [] and state["defaultVersion"] == ""
    releases = {item["id"]: item for item in refresh["releases"]}
    assert releases[version]["channel"] == "stable" and releases["nightly"]["channel"] == "nightly"
    assert catalog["version"] == version
    components = {item["id"]: item for item in catalog["components"]}
    assert "lib-math" in components["lib-vector"]["requires"]
    assert components["compiler"]["installed"] is False
    for state in (installed, repaired, active, snapshot):
        item, = state["installed"]
        assert item["id"] == version and item["channel"] == "stable"
        assert {"compiler", "lib-vector", "lib-math"} <= set(item["components"])
    for state in (repaired, active, snapshot):
        assert state["defaultVersion"] == version and state["installed"][0]["isDefault"] is True
    for path in (version, ".default", "bin/nifec.exe"):
        assert not (drive / "Worker Test" / path).exists()
    reply = run(probe, root, json.dumps({"id": 1, "command": "catalog", "version": "1.0.5"}))
    failed = json.loads(reply)
    assert failed["id"] == 1 and failed["ok"] is False, failed
    assert "Invalid library catalog" in failed["error"], failed
    assert "data" not in failed and "components" not in failed, failed
    long_segments = ("Long Segment " + "x" * 60, "y" * 80, "z" * 80)
    long_root = r"\\?\C:\Worker Extended Long" + "\\" + "\\".join(long_segments)
    extended_roots = (
        (r"\\?\C:\Worker Extended", drive / "Worker Extended", ()),
        (long_root, drive / "Worker Extended Long", long_segments),
    )
    for extended_root, extended_path, segments in extended_roots:
        try:
            reply = json.loads(run(probe, extended_root,
                                   json.dumps({"id": 1, "command": "snapshot"})))
            assert reply["id"] == 1 and reply["ok"] is True, reply
            state = reply["data"]
            assert state["root"] == extended_root, state
            assert state["installed"] == [] and state["defaultVersion"] == "", state
            assert extended_path.is_dir()
            if segments:
                assert extended_path.joinpath(*segments).is_dir()
        finally:
            shutil.rmtree(extended_path, ignore_errors=True)

    reparse_root_path = drive / "Worker Reparse Default"
    reparse_root = r"C:\Worker Reparse Default"
    marker = reparse_root_path / ".default"
    target = drive / "WorkerReparseDefaultTarget.txt"
    link_helper = drive / "NifeWorkerReparseHelper.exe"
    subprocess.run(["x86_64-w64-mingw32-g++", "-std=c++20", "-O2", "-static", "-municode",
                    REPO / "tests/windows_manager_link.cpp", "-o", link_helper], check=True)
    try:
        run(manager, "--install", reparse_root, "1.0.0", "compiler")
        assert marker.read_text().strip() == "1.0.0"
        target.write_bytes(b"1.0.0\n")
        marker.unlink()
        run(link_helper, r"C:\Worker Reparse Default\.default", r"C:\WorkerReparseDefaultTarget.txt")
        run(link_helper, "--check", r"C:\Worker Reparse Default\.default",
            r"C:\WorkerReparseDefaultTarget.txt")
        status = run(manager, "--status", reparse_root)
        assert "1.0.0" in status and "(default)" not in status, status
        reply = json.loads(run(probe, reparse_root, json.dumps({"id": 1, "command": "snapshot"})))
        assert reply["id"] == 1 and reply["ok"] is True, reply
        state = reply["data"]
        assert state["defaultVersion"] == "", state
        assert len(state["installed"]) == 1, state
        item, = state["installed"]
        assert item["id"] == "1.0.0" and item["isDefault"] is False, state
        run(link_helper, "--check", r"C:\Worker Reparse Default\.default",
            r"C:\WorkerReparseDefaultTarget.txt")
        assert target.read_bytes() == b"1.0.0\n"
    finally:
        shutil.rmtree(reparse_root_path, ignore_errors=True)
        target.unlink(missing_ok=True)


def setup_checks(run, setup, manager, drive, machine):
    hive = "HKLM" if machine else "HKCU"
    key = hive + r"\Software\Microsoft\Windows\CurrentVersion\Uninstall\NifeInstallationManager"
    run(setup, "--silent", "--no-launch", *(["--all-users"] if machine else []))
    if machine:
        folder = drive / "Program Files" / TITLE
        menu = drive / "ProgramData"
    else:
        folder, = drive.glob(f"users/*/AppData/Local/Programs/{TITLE}")
        menu = folder.parents[2] / "Roaming"
    link = menu / "Microsoft/Windows/Start Menu/Programs" / (TITLE + ".lnk")
    installed = folder / "NifeInstallationManager.exe"
    uninstall = folder / "Uninstall.exe"
    assert installed.read_bytes() == manager.read_bytes()
    siblings = [folder / name for name in ("NifeManagerApp.exe", "nifeinstall.dll", "neatui.dll",
                                           "app.ui.xml", "app.ui.css", "icon.png")]
    for path in siblings:
        assert path.read_bytes() == manager.with_name(path.name).read_bytes(), path
    assert uninstall.is_file() and link.is_file()
    values = run("reg", "query", key, "/reg:64")
    for value in (TITLE, "DisplayVersion", "Publisher", "InstallLocation", "DisplayIcon",
                  "UninstallString", "EstimatedSize", "Uninstall.exe", "ManagerPayload"):
        assert value in values, values
    assert "Neat1" in values, values
    run(uninstall, "--uninstall", "--silent")
    run("reg", "query", key, "/reg:64", expected=1)
    deadline = time.monotonic() + 10
    while uninstall.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not any(path.exists() for path in (installed, uninstall, link, *siblings))
    assert (drive / "Nife Test/1.0.0/bin/nifec.exe").read_bytes() == b"compiler-stable"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manager", type=Path, default=DIST / "NifeInstallationManager.exe")
    parser.add_argument("--setup", type=Path, default=DIST / "NifeInstallationManagerSetup.exe")
    args = parser.parse_args()
    manager = args.manager.resolve(strict=True)
    setup = args.setup.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        prefix = Path(tmp) / "wine"
        drive = prefix / "drive_c"
        site = Path(tmp) / "site"
        handler = partial(FixtureHandler, directory=site)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            fixtures(site, base)
            env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG="-all", WINEARCH="win64",
                       WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe=", NIFE_MANAGER_API_BASE=base,
                       NIFE_MANAGER_RAW_BASE=base)
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
                env.pop(key, None)

            run = partial(run_checked, "wine", env=env, cwd=tmp)
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                run("wineboot", "-i")
                cli = partial(run, manager)
                lifecycle(cli, drive)
                uninstall_checks(cli, drive, run)
                extended_root_checks(cli, drive)
                heal_checks(cli, drive, run)
                empty_marker_checks(cli, drive, env, tmp)
                apply_cleanup_checks(cli, drive, run, env, tmp, manager)
                worker_checks(run, manager, drive)
                for machine in (False, True):
                    setup_checks(run, setup, manager, drive, machine)
                cli("--uninstall", ROOT, "1.0.0")
                assert not (drive / "Nife Test/1.0.0").exists()
            finally:
                server.shutdown()
                thread.join()
                subprocess.run(["wineserver", "-k"], env=env, timeout=30)
                subprocess.run(["wineserver", "-w"], env=env, timeout=30, check=True)
    print("Windows manager and setup checks passed")


if __name__ == "__main__":
    main()
