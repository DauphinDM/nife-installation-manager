#!/usr/bin/env python3
"""Native Neat manager UI smoke test for Windows."""
from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from windows_manager import DIST, TITLE, fixtures, lifecycle, run_checked

WINDOW_CLASS = "Nife.Neat.Native.1"
WM_CLOSE = 0x0010
STARTUP_TIMEOUT = 45
WINDOW_TIMEOUT = 30
EXIT_TIMEOUT = 30
MANAGER_FILES = (
    "NifeManagerApp.exe", "nifeinstall.dll", "neatui.dll",
    "app.ui.xml", "app.ui.css", "icon.png",
)


def user32_api():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.PostMessageW.restype = ctypes.c_int
    return user32


def wait_for(predicate, what: str, timeout: float, proc, requested: list[str]) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        if proc.poll() is not None:
            stdout, stderr = proc.communicate()
            raise AssertionError(
                f"{what}: manager exited with {proc.returncode}\n"
                f"stdout:\n{stdout}\nstderr:\n{stderr}\nrequests={requested!r}"
            )
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}; requests={requested!r}")


def check_ui(manager: Path, env: dict[str, str], requested: list[str], completed: list[str]) -> None:
    user32 = user32_api()
    proc = subprocess.Popen(
        [str(manager)], cwd=str(manager.parent), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    try:
        wait_for(
            lambda: any(path.split("?")[0].endswith("/lib/catalog.json") for path in completed),
            "catalog request", STARTUP_TIMEOUT, proc, requested,
        )
        deadline = time.monotonic() + WINDOW_TIMEOUT
        hwnd = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate()
                raise AssertionError(
                    f"manager exited with {proc.returncode} before showing a window\n"
                    f"stdout:\n{stdout}\nstderr:\n{stderr}"
                )
            hwnd = user32.FindWindowW(WINDOW_CLASS, TITLE)
            if hwnd:
                break
            time.sleep(0.05)
        if not hwnd:
            raise AssertionError(f"native Neat window not found; requests={requested!r}")
        archives = [path for path in requested if path.split("?")[0].lower().endswith(".zip")]
        if archives:
            raise AssertionError(f"manager downloaded archives during startup: {archives}")
        if not user32.PostMessageW(hwnd, WM_CLOSE, 0, 0):
            raise AssertionError("failed to post WM_CLOSE to native Neat window")
        try:
            stdout, stderr = proc.communicate(timeout=EXIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate(timeout=10)
            raise AssertionError(
                f"manager did not exit after WM_CLOSE\nstdout:\n{stdout}\nstderr:\n{stderr}"
            ) from None
        if proc.returncode != 0:
            raise AssertionError(
                f"manager exited with {proc.returncode}\nstdout:\n{stdout}\nstderr:\n{stderr}"
            )
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manager", nargs="?", type=Path, default=DIST / "NifeInstallationManager.exe")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("Windows native manager UI checks skipped (Windows only)")
        return 0
    manager = args.manager.resolve(strict=True)
    for name in MANAGER_FILES:
        sibling = manager.parent / name
        if not sibling.is_file():
            raise AssertionError(f"missing manager package file: {sibling}")
    requested: list[str] = []
    completed: list[str] = []

    class RecordingHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requested.append(self.path)
            try:
                super().do_GET()
            finally:
                completed.append(self.path)

        def log_message(self, format, *args):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        site = root / "site"
        install_root = root / "install-root"
        install_root.mkdir()
        handler = partial(RecordingHandler, directory=str(site))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            fixtures(site, base)
            env = dict(
                os.environ,
                NIFE_MANAGER_API_BASE=base,
                NIFE_MANAGER_RAW_BASE=base,
                NIFE_MANAGER_NO_DESKTOP="1",
                NIFE_INSTALL_ROOT=str(install_root),
                NO_PROXY="127.0.0.1,localhost",
                no_proxy="127.0.0.1,localhost",
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                check_ui(manager, env, requested, completed)
                tree = root / "lifecycle"
                tree.mkdir()

                def cli(*cmd, expected=0):
                    return run_checked(manager, *cmd, env=env, cwd=manager.parent, expected=expected)

                lifecycle(cli, tree, cli_root=str(tree / "Nife Test"))
            finally:
                server.shutdown()
                thread.join(timeout=10)
    print("Windows native manager UI checks passed")
    return 0


if __name__ == "__main__":
    main()
