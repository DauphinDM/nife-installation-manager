import argparse
import ctypes as c
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


STABLE = "0.8.1"
LEGACY = "0.4.0"
COMMIT = "a" * 40
# Deliberately not alphabetical: helper output must preserve catalog.json order.
CATALOG = [
    {"name": "Vector", "group": "Geometry", "description": "Vectors", "requires": ["Math"]},
    {"name": "Math", "group": "Math", "description": "Math", "requires": []},
]

PAUSE_DOWNLOAD = {"suffix": None, "started": threading.Event(), "release": threading.Event()}


class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        suffix = PAUSE_DOWNLOAD["suffix"]
        if suffix and self.path.endswith(suffix):
            PAUSE_DOWNLOAD["started"].set()
            PAUSE_DOWNLOAD["release"].wait(timeout=10)
        super().do_GET()


def archive(prefix, content, bad_path=None, kind=tarfile.REGTYPE):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for path in ("bin/nifec", "share/nife/lib/Math.nife", "share/nife/lib/Vector.nife",
                     "share/nife/examples/demo.nife", "share/doc/nife/manual"):
            entry = tarfile.TarInfo(f"{prefix}/{path}")
            entry.size = len(content)
            entry.mode = 0o755 if path == "bin/nifec" else 0o644
            tar.addfile(entry, io.BytesIO(content))
        if bad_path:
            entry = tarfile.TarInfo(f"{prefix}/{bad_path}")
            entry.type = kind
            if kind != tarfile.REGTYPE:
                entry.linkname = "nifec"
            tar.addfile(entry)
    return buffer.getvalue()


def fixtures(web, base):
    repo = web / "DauphinDM/nife"
    index = web / "repos/DauphinDM/nife/releases"
    index.parent.mkdir(parents=True)
    releases = []
    for version, bad_path, kind in [
        (STABLE, None, tarfile.REGTYPE),
        ("nightly", None, tarfile.REGTYPE),
        (LEGACY, None, tarfile.REGTYPE),
        ("0.8.2", "../escaped", tarfile.REGTYPE),
        ("0.8.3", "bin/link", tarfile.SYMTYPE),
        ("0.8.4", "bin/hard", tarfile.LNKTYPE),
        ("0.8.5", "bin\\invalid", tarfile.REGTYPE),
    ]:
        nightly = version == "nightly"
        tag = "nightly" if nightly else f"v{version}"
        prefix = f"nife-{STABLE if nightly else version}-linux-x64"
        path = web / tag / f"{prefix}.tar.gz"
        path.parent.mkdir()
        payload = archive(prefix, version.encode(), bad_path, kind)
        path.write_bytes(payload)
        if version != LEGACY:
            catalog = repo / (COMMIT if nightly else tag) / "lib/catalog.json"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(json.dumps(CATALOG))
        asset = {"name": path.name, "browser_download_url": f"{base}/{tag}/{path.name}",
                 "size": len(payload), "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
        releases.append({"tag_name": tag, "name": tag, "draft": False, "prerelease": nightly,
                         "body": f"**Commit:** [{COMMIT}]({base}/commit/{COMMIT})" if nightly else "",
                         "target_commitish": "development", "published_at": "2026-01-01T00:00:00Z",
                         "assets": [asset]})
    index.write_text(json.dumps(releases))
    return web / f"v{STABLE}/nife-{STABLE}-linux-x64.tar.gz"


class Manager:
    def __init__(self, path, root=None):
        lib = c.CDLL(str(path.resolve()))
        handle, integer = c.c_uint64, c.c_int32
        for name, result, args in [
            ("abi_version", c.c_uint32, []),
            ("create", handle, [c.c_char_p]),
            ("send", integer, [handle, c.c_void_p, integer]),
            ("poll", integer, [handle, c.c_void_p, integer]),
            ("last_error", integer, [handle, c.c_void_p, integer]),
            ("destroy", None, [handle]),
        ]:
            fn = getattr(lib, "nifeinstall_" + name)
            fn.restype, fn.argtypes = result, args
            setattr(self, name, fn)
        assert self.abi_version() == 1
        self.handle = self.create(str(root).encode() if root is not None else None)
        assert self.handle
        self.seq = 0

    def request(self, command, version=None, fail=False, **fields):
        self.seq += 1
        if version:
            fields["version"] = version
        raw = json.dumps(dict(fields, command=command, id=self.seq)).encode()
        buf = c.create_string_buffer(262144)
        if self.send(self.handle, raw, len(raw)) < 0:
            self.last_error(self.handle, buf, len(buf))
            raise AssertionError(buf.value)
        progress = False
        capacity = 1
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            size = self.poll(self.handle, buf, capacity)
            if size == 0:
                time.sleep(0.005)
                continue
            if capacity == 1:
                assert size == -5, size
                capacity = len(buf)
                continue
            assert size == len(buf.value) and size > 0, size
            message = json.loads(buf.value)
            assert message["id"] == self.seq, message
            if message.get("event") == "progress":
                assert message["operation"] == command and message["phase"], message
                assert message["done"] >= 0 and message["total"] >= 0, message
                progress = True
                continue
            assert message["ok"] is not fail, message
            if fail:
                assert message["error"].strip(), message
                return message["error"]
            if command in ("install", "repair"):
                assert progress, command
            return message["data"]
        raise TimeoutError((command, version))


def paused_request(request, suffix, mutate, command, version, fail=False, **fields):
    PAUSE_DOWNLOAD["suffix"] = suffix
    PAUSE_DOWNLOAD["started"].clear()
    PAUSE_DOWNLOAD["release"].clear()
    result = {}

    def run():
        try:
            result["value"] = request(command, version, fail=fail, **fields)
        except BaseException as exc:
            result["exception"] = repr(exc)

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert PAUSE_DOWNLOAD["started"].wait(timeout=5)
        mutate()
    finally:
        PAUSE_DOWNLOAD["release"].set()
        worker.join(timeout=15)
        PAUSE_DOWNLOAD["suffix"] = None
    assert not worker.is_alive()
    assert "exception" not in result, result
    assert "value" in result, result
    return result["value"]


def exercise(request, home, asset, nightly_catalog):
    root = home / "data/nife"
    stable = root / STABLE
    compiler = stable / "bin/nifec"
    markers = stable / ".installed"
    libs = stable / "share/nife/lib"
    default = root / "bin/nifec"
    user_bin = home / ".local/bin/nifec"
    snapshot = request("snapshot")
    assert Path(snapshot["root"]) == root and not snapshot["installed"]
    releases = {r["id"]: r for r in request("refresh")["releases"]}
    assert releases[STABLE]["tag"] == f"v{STABLE}"
    assert releases["nightly"]["baseVersion"] == STABLE
    assert releases["nightly"]["commit"] == COMMIT
    catalog = request("catalog", STABLE)
    assert [item["id"] for item in catalog["components"]] == [
        "compiler", "lib-vector", "lib-math", "examples", "engine", "docs"
    ], catalog["components"]
    components = {item["id"]: item for item in catalog["components"]}
    assert not catalog["legacy"] and "lib-math" in components["lib-vector"]["requires"]
    assert components["lib-vector"]["group"] == "Geometry"
    assert components["lib-math"]["group"] == "Math"
    request("set_default", STABLE, fail=True)
    snapshot = request("install", STABLE, components=["compiler", "lib-vector"])
    assert snapshot["defaultVersion"] == STABLE, snapshot
    installed = {item["id"]: item for item in snapshot["installed"]}
    assert installed[STABLE]["isDefault"] is True, installed
    assert (root / ".default").read_text().strip() == STABLE
    assert {p.name for p in markers.iterdir()} == {"compiler", "lib-vector", "lib-math"}
    assert (libs / "Math.nife").is_file() and (libs / "Vector.nife").is_file()
    assert not (stable / "share/nife/examples/demo.nife").exists()
    assert os.access(compiler, os.X_OK)
    assert default.is_symlink() and default.samefile(compiler) and user_bin.samefile(compiler)
    snapshot = request("set_default", STABLE)
    assert snapshot["defaultVersion"] == STABLE
    installed = {item["id"]: item for item in snapshot["installed"]}
    assert installed[STABLE]["isDefault"] is True
    assert (root / ".default").read_text().strip() == STABLE
    assert default.samefile(compiler) and user_bin.samefile(compiler)
    if os.geteuid() != 0:
        for command, blocked in [("uninstall", stable), ("install", default.parent),
                                 ("uninstall", user_bin.parent), ("install", user_bin.parent)]:
            mode = blocked.stat().st_mode
            blocked.chmod(0o555)
            try:
                error = request(command, STABLE, fail=True, components=["lib-math"])
                assert "Permission denied" in error, error
            finally:
                blocked.chmod(mode)
            assert (root / ".default").read_text().strip() == STABLE
            assert default.samefile(compiler) and user_bin.samefile(compiler)
            assert compiler.read_bytes() == STABLE.encode() and (markers / "lib-vector").exists()
    local = libs / "local.nife"
    local.write_bytes(b"custom")
    local_id = local.stat().st_ino
    empty = stable / "local/empty"
    empty.mkdir(parents=True)
    link = stable / "bin/link"
    link.symlink_to(home)
    request("repair", STABLE, fail=True)
    assert link.is_symlink() and default.samefile(compiler)
    link.unlink()
    manual = stable / "share/doc/nife/manual"
    manual.parent.mkdir(parents=True)
    manual.write_bytes(b"notes")
    request("install", STABLE, components=["docs"], fail=True)
    assert manual.read_bytes() == b"notes" and default.samefile(compiler)
    assert (markers / "lib-vector").exists() and not (markers / "docs").exists()
    compiler.write_bytes(b"damaged")
    (libs / "Math.nife").unlink()
    request("repair", STABLE)
    assert compiler.read_bytes() == (libs / "Math.nife").read_bytes() == STABLE.encode()
    assert local.read_bytes() == b"custom" and manual.read_bytes() == b"notes" and empty.is_dir()
    assert local.stat().st_ino == local_id

    original = asset.read_bytes()
    asset.write_bytes(original[:4] + bytes([original[4] ^ 1]) + original[5:])
    error = request("install", STABLE, components=["compiler", "docs"], fail=True)
    assert any(word in error.lower() for word in ("digest", "sha", "checksum")), error
    asset.write_bytes(original)
    assert compiler.read_bytes() == STABLE.encode() and default.samefile(compiler)
    assert (libs / "Vector.nife").exists() and (markers / "lib-vector").exists()
    assert not (markers / "docs").exists()
    for version in ("0.8.2", "0.8.3", "0.8.4", "0.8.5"):
        request("install", version, components=["compiler"], fail=True)
        assert not (root / version).exists() and not list(home.rglob("escaped"))
    request("install", STABLE, components=["compiler"])
    assert not (libs / "Vector.nife").exists() and not (markers / "lib-vector").exists()
    assert not (libs / "Math.nife").exists() and not (markers / "lib-math").exists()
    assert local.read_bytes() == b"custom" and manual.read_bytes() == b"notes" and empty.is_dir()

    assert not request("catalog", "nightly")["legacy"]
    snapshot = request("install", "nightly", components=["compiler", "lib-math"])
    assert {item["id"] for item in snapshot["installed"]} == {STABLE, "nightly"}
    assert compiler.read_bytes() == STABLE.encode()
    request("set_default", "nightly")
    assert (root / ".default").read_text().strip() == "nightly"
    assert default.read_bytes() == user_bin.read_bytes() == b"nightly"
    request("uninstall", STABLE)
    assert not stable.exists() and default.read_bytes() == b"nightly"
    snapshot = request("uninstall", "nightly")
    assert not snapshot["defaultVersion"] and not snapshot["installed"]
    assert not (root / "nightly").exists() and not default.is_symlink()
    original_nightly_catalog = nightly_catalog.read_bytes()
    nightly_catalog.unlink()
    try:
        legacy_nightly = request("catalog", "nightly")
        assert legacy_nightly["legacy"]
        assert [item["id"] for item in legacy_nightly["components"]] == [
            "compiler", "libraries", "examples", "engine", "docs"
        ], legacy_nightly["components"]
        snapshot = request("install", "nightly", components=["compiler", "libraries"])
        assert snapshot["defaultVersion"] == "nightly", snapshot
        assert (root / ".default").read_text().strip() == "nightly"
        nightly_compiler = root / "nightly/bin/nifec"
        assert nightly_compiler.read_bytes() == b"nightly"
        assert default.samefile(nightly_compiler) and user_bin.samefile(nightly_compiler)
        assert (root / "nightly/share/nife/lib/Math.nife").is_file()
        assert (root / "nightly/share/nife/lib/Vector.nife").is_file()
        assert {p.name for p in (root / "nightly/.installed").iterdir()} == {
            "compiler", "libraries"
        }
        snapshot = request("uninstall", "nightly")
        assert not snapshot["defaultVersion"] and not snapshot["installed"]
        assert not (root / "nightly").exists() and not default.is_symlink()
        assert not user_bin.exists() and not user_bin.is_symlink()
    finally:
        nightly_catalog.write_bytes(original_nightly_catalog)
    legacy = request("catalog", LEGACY)
    assert [item["id"] for item in legacy["components"]] == [
        "compiler", "libraries", "examples", "docs"
    ], legacy["components"]
    assert legacy["legacy"] and "libraries" in {item["id"] for item in legacy["components"]}
    snapshot = request("install", LEGACY, components=["compiler", "libraries"])
    assert snapshot["defaultVersion"] == LEGACY, snapshot
    legacy_compiler = root / LEGACY / "bin/nifec"
    assert default.samefile(legacy_compiler) and user_bin.samefile(legacy_compiler)
    assert (root / LEGACY / "share/nife/lib/Math.nife").is_file()
    snapshot = request("uninstall", LEGACY)
    assert not snapshot["defaultVersion"] and not snapshot["installed"]
    assert not (root / ".default").exists() and not default.is_symlink()
    assert not user_bin.exists() and not user_bin.is_symlink()


def exercise_defaults(lib, home):
    extra_home = home.parent / "extra-home"
    extra_home.mkdir()
    saved = {key: os.environ.get(key) for key in ("HOME", "XDG_DATA_HOME")}
    os.environ.update(HOME=str(extra_home), XDG_DATA_HOME=str(extra_home / "data"))
    user_bin = extra_home / ".local/bin/nifec"
    try:
        lib_root = extra_home / "data/lib-only"
        manager = Manager(lib, root=lib_root)
        try:
            snapshot = manager.request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert all(not item["isDefault"] for item in snapshot["installed"])
            assert (lib_root / STABLE / ".installed/lib-math").is_file()
            assert not (lib_root / ".default").exists()
            assert not (lib_root / "bin").exists()
            assert not user_bin.exists() and not user_bin.is_symlink()
        finally:
            manager.destroy(manager.handle)

        conflict_root = extra_home / "data/conflict"
        (conflict_root / "bin").mkdir(parents=True)
        foreign = conflict_root / "bin/nifec"
        foreign.write_bytes(b"foreign")
        manager = Manager(lib, root=conflict_root)
        try:
            error = manager.request("install", STABLE, components=["compiler", "lib-vector"], fail=True)
            assert "unrelated compiler" in error.lower(), error
            snapshot = manager.request("snapshot")
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not (conflict_root / STABLE).exists()
            assert not (conflict_root / ".default").exists()
            assert foreign.read_bytes() == b"foreign"
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert not list(conflict_root.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        flow_root = extra_home / "data/default-flow"
        manager = Manager(lib, root=flow_root)
        try:
            request = manager.request
            snapshot = request("install", STABLE, components=["compiler", "lib-vector"])
            assert snapshot["defaultVersion"] == STABLE
            compiler = flow_root / STABLE / "bin/nifec"
            default = flow_root / "bin/nifec"
            assert default.samefile(compiler) and user_bin.samefile(compiler)
            snapshot = request("install", STABLE, components=["lib-math"])
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == ""
            assert "compiler" not in installed[STABLE]["components"]
            assert installed[STABLE]["isDefault"] is False
            assert not (flow_root / ".default").exists()
            assert not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert installed[STABLE]["isDefault"] is True
            assert default.samefile(compiler) and user_bin.samefile(compiler)
            snapshot = request("install", "nightly", components=["compiler"])
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == STABLE
            assert installed["nightly"]["isDefault"] is False
            snapshot = request("set_default", "nightly")
            assert snapshot["defaultVersion"] == "nightly"
            snapshot = request("uninstall", "nightly")
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == ""
            assert STABLE in installed and installed[STABLE]["isDefault"] is False
            assert not (flow_root / "nightly").exists()
            assert not (flow_root / ".default").exists()
            assert not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert compiler.read_bytes() == STABLE.encode()
        finally:
            manager.destroy(manager.handle)

        padded_root = extra_home / "data/default-padded-marker"
        manager = Manager(lib, root=padded_root)
        try:
            request = manager.request
            stable = padded_root / STABLE
            compiler = stable / "bin/nifec"
            default = padded_root / "bin/nifec"
            marker = padded_root / ".default"
            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert default.samefile(compiler) and user_bin.samefile(compiler)
            padded = f"{STABLE}{' ' * 300}".encode()
            assert 256 < len(padded) <= 65536
            marker.write_bytes(padded)
            snapshot = request("snapshot")
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == STABLE, snapshot
            assert installed[STABLE]["isDefault"] is True
            assert marker.read_bytes() == padded
            oversized = f"{STABLE}{' ' * 65536}".encode()
            assert len(oversized) > 65536
            marker.write_bytes(oversized)
            snapshot = request("snapshot")
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == "", snapshot
            assert installed[STABLE]["isDefault"] is False
            assert marker.read_bytes() == oversized
            marker.write_bytes(padded)
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"], snapshot
            assert not marker.exists()
            assert not stable.exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
        finally:
            manager.destroy(manager.handle)

        heal_root = extra_home / "data/default-heal"
        manager = Manager(lib, root=heal_root)
        try:
            request = manager.request
            stable = heal_root / STABLE
            compiler = stable / "bin/nifec"
            default = heal_root / "bin/nifec"
            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert default.samefile(compiler) and user_bin.samefile(compiler)
            default.unlink()
            user_bin.unlink()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            snapshot = request("repair", STABLE)
            assert snapshot["defaultVersion"] == STABLE
            assert (heal_root / ".default").read_text().strip() == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)

            snapshot = request("install", "nightly", components=["compiler"])
            nightly = heal_root / "nightly"
            nightly_compiler = nightly / "bin/nifec"
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert snapshot["defaultVersion"] == STABLE
            assert installed[STABLE]["isDefault"] is True
            assert installed["nightly"]["isDefault"] is False
            assert nightly_compiler.read_bytes() == b"nightly"
            default.unlink()
            default.symlink_to(nightly_compiler)
            user_bin.unlink()
            user_bin.symlink_to(nightly_compiler)
            assert default.samefile(nightly_compiler) and user_bin.samefile(nightly_compiler)
            snapshot = request("repair", STABLE)
            assert snapshot["defaultVersion"] == STABLE
            assert (heal_root / ".default").read_text().strip() == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert installed[STABLE]["isDefault"] is True
            assert installed["nightly"]["isDefault"] is False
            assert nightly_compiler.read_bytes() == b"nightly"
            assert (nightly / ".installed/compiler").is_file()
            default.unlink()
            user_bin.unlink()
            snapshot = request("repair", STABLE)
            assert snapshot["defaultVersion"] == STABLE
            assert (heal_root / ".default").read_text().strip() == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert installed[STABLE]["isDefault"] is True
            assert installed["nightly"]["isDefault"] is False
            assert nightly_compiler.read_bytes() == b"nightly"

            user_bin.unlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert (heal_root / ".default").read_text().strip() == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert installed[STABLE]["isDefault"] is True
            assert installed["nightly"]["isDefault"] is False
            assert compiler.read_bytes() == STABLE.encode()

            before_snapshot = request("snapshot")
            before_marker = (heal_root / ".default").read_bytes()
            before_markers = {path.name: path.read_bytes() for path in (stable / ".installed").iterdir()}
            before_files = {str(path.relative_to(stable)): path.read_bytes()
                            for path in stable.rglob("*") if path.is_file()}
            assert before_files["bin/nifec"] == STABLE.encode()
            assert (stable / ".installed/compiler").is_file()
            before_tree_inodes = {str(path.relative_to(stable)): path.lstat().st_ino
                                  for path in stable.rglob("*")}
            before_stable_inode = stable.lstat().st_ino
            assert user_bin.is_symlink()
            user_target = os.readlink(user_bin)
            default.unlink()
            default.write_bytes(b"foreign")
            error = request("repair", STABLE, fail=True)
            assert "unrelated compiler" in error.lower(), error
            after_snapshot = request("snapshot")
            assert after_snapshot["root"] == before_snapshot["root"]
            assert after_snapshot["defaultVersion"] == before_snapshot["defaultVersion"] == STABLE
            assert sorted(after_snapshot["installed"], key=lambda item: item["id"]) == sorted(
                before_snapshot["installed"], key=lambda item: item["id"]
            ), after_snapshot
            assert (heal_root / ".default").read_bytes() == before_marker
            assert (heal_root / ".default").read_text().strip() == STABLE
            assert {path.name: path.read_bytes() for path in (stable / ".installed").iterdir()} == before_markers
            assert {str(path.relative_to(stable)): path.read_bytes()
                    for path in stable.rglob("*") if path.is_file()} == before_files
            assert compiler.read_bytes() == STABLE.encode()
            assert {str(path.relative_to(stable)): path.lstat().st_ino
                    for path in stable.rglob("*")} == before_tree_inodes
            assert stable.lstat().st_ino == before_stable_inode
            assert not list(heal_root.glob(".nife-*"))
            assert not default.is_symlink() and default.read_bytes() == b"foreign"
            assert user_bin.is_symlink() and os.readlink(user_bin) == user_target
            default.unlink()
            default.symlink_to(compiler)
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.samefile(compiler)

            default.unlink()
            user_bin.unlink()
            user_bin.write_bytes(b"user-owned")
            snapshot = request("repair", STABLE)
            assert snapshot["defaultVersion"] == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert not user_bin.is_symlink() and user_bin.read_bytes() == b"user-owned"

            external = extra_home / "external-nifec"
            external.write_bytes(b"external")
            user_bin.unlink()
            user_bin.symlink_to(external)
            default.unlink()
            snapshot = request("repair", STABLE)
            assert snapshot["defaultVersion"] == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(external)
            assert external.read_bytes() == b"external"
        finally:
            manager.destroy(manager.handle)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def exercise_uninstall_marker_loss(lib, home):
    extra_home = home.parent / "uninstall-home"
    extra_home.mkdir()
    saved = {key: os.environ.get(key) for key in ("HOME", "XDG_DATA_HOME")}
    os.environ.update(HOME=str(extra_home), XDG_DATA_HOME=str(extra_home / "data"))
    user_bin = extra_home / ".local/bin/nifec"
    try:
        heal_root = extra_home / "data/uninstall-heal"
        manager = Manager(lib, root=heal_root)
        try:
            request = manager.request
            stable = heal_root / STABLE
            compiler = stable / "bin/nifec"
            default = heal_root / "bin/nifec"
            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            (heal_root / ".default").unlink()
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not (heal_root / ".default").exists()
            assert not stable.exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            snapshot = request("install", "nightly", components=["compiler"])
            nightly = heal_root / "nightly/bin/nifec"
            assert snapshot["defaultVersion"] == "nightly"
            assert (heal_root / ".default").read_text().strip() == "nightly"
            assert default.is_symlink() and default.samefile(nightly)
            assert user_bin.is_symlink() and user_bin.samefile(nightly)
            snapshot = request("uninstall", "nightly")
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not default.is_symlink() and not user_bin.exists()
        finally:
            manager.destroy(manager.handle)

        other_root = extra_home / "data/uninstall-other"
        manager = Manager(lib, root=other_root)
        try:
            request = manager.request
            stable = other_root / STABLE
            nightly = other_root / "nightly"
            default = other_root / "bin/nifec"
            marker = other_root / ".default"
            request("install", STABLE, components=["compiler"])
            request("install", "nightly", components=["compiler"])
            request("set_default", "nightly")
            assert marker.read_text().strip() == "nightly"
            assert default.samefile(nightly / "bin/nifec")
            assert user_bin.samefile(nightly / "bin/nifec")
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "nightly"
            assert marker.read_text().strip() == "nightly"
            assert default.samefile(nightly / "bin/nifec")
            assert user_bin.samefile(nightly / "bin/nifec")
            assert not stable.exists()

            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == "nightly"
            marker.unlink()
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == ""
            assert "nightly" in {item["id"] for item in snapshot["installed"]}
            assert not marker.exists()
            assert default.is_symlink() and default.samefile(nightly / "bin/nifec")
            assert user_bin.is_symlink() and user_bin.samefile(nightly / "bin/nifec")

            external = extra_home / "external-nifec"
            external.write_bytes(b"external")
            user_bin.unlink()
            user_bin.symlink_to(external)
            snapshot = request("uninstall", "nightly")
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not marker.exists()
            assert not nightly.exists()
            assert not default.exists() and not default.is_symlink()
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(external)
            assert external.read_bytes() == b"external"

            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert marker.read_text().strip() == STABLE
            assert default.is_symlink() and default.samefile(stable / "bin/nifec")
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(external)
            assert external.read_bytes() == b"external"
        finally:
            manager.destroy(manager.handle)

        user_bin.unlink(missing_ok=True)
        chain_root = extra_home / "data/uninstall-chain"
        manager = Manager(lib, root=chain_root)
        try:
            request = manager.request
            stable = chain_root / STABLE
            compiler = stable / "bin/nifec"
            default = chain_root / "bin/nifec"
            alias = chain_root / "bin/alias-nifec"
            request("install", STABLE, components=["compiler"])
            (chain_root / ".default").unlink()
            alias.symlink_to(f"../{STABLE}/bin/nifec")
            default.unlink()
            default.symlink_to(alias.name)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not (chain_root / ".default").exists()
            assert not stable.exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert not list(chain_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))

            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            alias.unlink()
            alias_dir = chain_root / "bin/alias-dir"
            alias_dir.symlink_to(f"../{STABLE}")
            (chain_root / ".default").unlink()
            default.unlink()
            default.symlink_to(f"{alias_dir.name}/bin/nifec")
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not (chain_root / ".default").exists()
            assert not stable.exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert not list(chain_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        dotdot_root = extra_home / "data/uninstall-dotdot"
        manager = Manager(lib, root=dotdot_root)
        try:
            request = manager.request
            stable = dotdot_root / STABLE
            compiler = stable / "bin/nifec"
            default = dotdot_root / "bin/nifec"
            alias = dotdot_root / "bin/alias"
            request("install", STABLE, components=["compiler"])
            external_base = extra_home / "outside/a/b"
            external_base.mkdir(parents=True)
            (extra_home / "outside/0.8.1/bin/nifec").parent.mkdir(parents=True)
            (extra_home / "outside/0.8.1/bin/nifec").write_bytes(b"external")
            alias.symlink_to(external_base)
            default.unlink()
            default.symlink_to(f"alias/../../{STABLE}/bin/nifec")
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            (dotdot_root / ".default").unlink()
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not stable.exists() and not (dotdot_root / ".default").exists()
            assert default.is_symlink()
            assert os.readlink(default) == f"alias/../../{STABLE}/bin/nifec"
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            assert (extra_home / "outside/0.8.1/bin/nifec").read_bytes() == b"external"
            assert not list(dotdot_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))

            snapshot = request("install", STABLE, components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            alias.unlink()
            alias.symlink_to(f"../{STABLE}/bin")
            default.unlink()
            default.symlink_to("alias/../bin/nifec")
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            (dotdot_root / ".default").unlink()
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not stable.exists() and not (dotdot_root / ".default").exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert not list(dotdot_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        foreign_root = extra_home / "data/uninstall-foreign-root"
        manager = Manager(lib, root=foreign_root)
        try:
            request = manager.request
            stable = foreign_root / STABLE
            default = foreign_root / "bin/nifec"
            request("install", STABLE, components=["compiler"])
            (foreign_root / ".default").unlink()
            default.unlink()
            default.write_bytes(b"foreign-root")
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not stable.exists() and not (foreign_root / ".default").exists()
            assert not default.is_symlink() and default.read_bytes() == b"foreign-root"
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            assert not list(foreign_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        user_bin.unlink(missing_ok=True)
        external_root = extra_home / "data/uninstall-external-chain"
        manager = Manager(lib, root=external_root)
        try:
            request = manager.request
            stable = external_root / STABLE
            default = external_root / "bin/nifec"
            request("install", STABLE, components=["compiler"])
            (external_root / ".default").unlink()
            external = extra_home / "external-target"
            external.write_bytes(b"external")
            external_link = external_root / "external-alias"
            external_link.symlink_to(external)
            default.unlink()
            default.symlink_to(external_link)
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not stable.exists() and not (external_root / ".default").exists()
            assert default.is_symlink() and os.readlink(default) == str(external_link)
            assert default.samefile(external)
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            assert user_bin.samefile(external)
            assert external.read_bytes() == b"external"
            assert not list(external_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        direct_root = extra_home / "data/uninstall-direct-user"
        manager = Manager(lib, root=direct_root)
        try:
            request = manager.request
            stable = direct_root / STABLE
            compiler = stable / "bin/nifec"
            default = direct_root / "bin/nifec"
            request("install", STABLE, components=["compiler"])
            (direct_root / ".default").unlink()
            user_bin.unlink()
            user_bin.symlink_to(compiler)
            if os.geteuid() != 0:
                mode = user_bin.parent.stat().st_mode
                user_bin.parent.chmod(0o000)
                try:
                    error = request("uninstall", STABLE, fail=True)
                    assert "Permission denied" in error, error
                finally:
                    user_bin.parent.chmod(mode)
                assert stable.is_dir() and compiler.read_bytes() == STABLE.encode()
                assert (stable / ".installed/compiler").is_file()
                assert default.is_symlink() and default.samefile(compiler)
                assert user_bin.is_symlink() and user_bin.samefile(compiler)
                assert not (direct_root / ".default").exists()
                assert not list(direct_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))
                mode = (direct_root / "bin").stat().st_mode
                (direct_root / "bin").chmod(0o555)
                try:
                    error = request("uninstall", STABLE, fail=True)
                    assert "Permission denied" in error, error
                finally:
                    (direct_root / "bin").chmod(mode)
                assert stable.is_dir() and compiler.read_bytes() == STABLE.encode()
                assert (stable / ".installed/compiler").is_file()
                assert default.is_symlink() and default.samefile(compiler)
                assert user_bin.is_symlink() and user_bin.samefile(compiler)
                assert not (direct_root / ".default").exists()
                assert not list(direct_root.glob(".nife-*"))
            snapshot = request("uninstall", STABLE)
            assert snapshot["defaultVersion"] == "" and not snapshot["installed"]
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
        finally:
            manager.destroy(manager.handle)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def exercise_apply_marker_loss(lib, home):
    extra_home = home.parent / "apply-home"
    extra_home.mkdir()
    saved = {key: os.environ.get(key) for key in ("HOME", "XDG_DATA_HOME")}
    os.environ.update(HOME=str(extra_home), XDG_DATA_HOME=str(extra_home / "data"))
    user_bin = extra_home / ".local/bin/nifec"
    try:
        absent_root = extra_home / "data/apply-absent"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=absent_root)
        try:
            request = manager.request
            stable = absent_root / STABLE
            compiler = stable / "bin/nifec"
            default = absent_root / "bin/nifec"
            snapshot = request("install", STABLE, components=["compiler", "lib-vector"])
            assert snapshot["defaultVersion"] == STABLE
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            (absent_root / ".default").unlink()
            snapshot = request("install", STABLE, components=["lib-vector"])
            assert snapshot["defaultVersion"] == ""
            installed = {item["id"]: item for item in snapshot["installed"]}
            assert installed[STABLE]["components"] == ["lib-math", "lib-vector"]
            assert installed[STABLE]["isDefault"] is False
            assert not (stable / "bin/nifec").exists()
            assert not (absent_root / ".default").exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.exists() and not user_bin.is_symlink()
            assert (stable / "share/nife/lib/Vector.nife").is_file()
            assert not list(absent_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
            snapshot = request("install", "nightly", components=["compiler"])
            nightly_compiler = absent_root / "nightly/bin/nifec"
            assert snapshot["defaultVersion"] == "nightly"
            assert (absent_root / ".default").read_text().strip() == "nightly"
            assert default.is_symlink() and default.samefile(nightly_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
            assert nightly_compiler.read_bytes() == b"nightly"
        finally:
            manager.destroy(manager.handle)

        for label, blank in (("Empty", b""), ("Whitespace", b" \t\r\n")):
            blank_root = extra_home / f"data/apply-blank-{label.lower()}"
            user_bin.unlink(missing_ok=True)
            manager = Manager(lib, root=blank_root)
            try:
                request = manager.request
                stable = blank_root / STABLE
                default = blank_root / "bin/nifec"
                marker = blank_root / ".default"
                request("install", STABLE, components=["compiler"])
                marker.write_bytes(blank)
                snapshot = request("install", STABLE, components=["lib-math"])
                assert snapshot["defaultVersion"] == ""
                assert marker.read_bytes() == blank
                assert not (stable / "bin/nifec").exists()
                assert not default.exists() and not default.is_symlink()
                assert not user_bin.exists() and not user_bin.is_symlink()
                assert not list(blank_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))
                snapshot = request("install", "nightly", components=["compiler"])
                nightly_compiler = blank_root / "nightly/bin/nifec"
                assert snapshot["defaultVersion"] == "nightly"
                assert marker.read_text().strip() == "nightly"
                assert default.is_symlink() and default.samefile(nightly_compiler)
                assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
            finally:
                manager.destroy(manager.handle)

        other_root = extra_home / "data/apply-other-release"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=other_root)
        try:
            request = manager.request
            stable = other_root / STABLE
            default = other_root / "bin/nifec"
            marker = other_root / ".default"
            request("install", STABLE, components=["compiler"])
            request("install", "nightly", components=["compiler"])
            request("set_default", "nightly")
            nightly_compiler = other_root / "nightly/bin/nifec"
            marker.unlink()
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert not (stable / "bin/nifec").exists()
            assert default.is_symlink() and default.samefile(nightly_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
            assert not list(other_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))

            request("install", STABLE, components=["compiler"])
            request("set_default", "nightly")
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == "nightly"
            assert marker.read_text().strip() == "nightly"
            assert not (stable / "bin/nifec").exists()
            assert default.is_symlink() and default.samefile(nightly_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
        finally:
            manager.destroy(manager.handle)

        external = extra_home / "external-compiler"
        external.write_bytes(b"external")
        foreign_root = extra_home / "data/apply-foreign"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=foreign_root)
        try:
            request = manager.request
            stable = foreign_root / STABLE
            default = foreign_root / "bin/nifec"
            marker = foreign_root / ".default"
            request("install", STABLE, components=["compiler"])
            marker.unlink()
            default.unlink()
            default.symlink_to(external)
            user_bin.unlink()
            user_bin.symlink_to(external)
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert not (stable / "bin/nifec").exists()
            assert default.is_symlink() and default.samefile(external)
            assert user_bin.is_symlink() and user_bin.samefile(external)
            assert external.read_bytes() == b"external"
            assert not list(foreign_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        foreign_file_root = extra_home / "data/apply-foreign-file"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=foreign_file_root)
        try:
            request = manager.request
            stable = foreign_file_root / STABLE
            default = foreign_file_root / "bin/nifec"
            marker = foreign_file_root / ".default"
            request("install", STABLE, components=["compiler"])
            marker.unlink()
            default.unlink()
            default.write_bytes(b"foreign-root")
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert not (stable / "bin/nifec").exists()
            assert not default.is_symlink() and default.read_bytes() == b"foreign-root"
            assert user_bin.is_symlink() and user_bin.samefile(default)
            assert not list(foreign_file_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        no_cleanup_root = extra_home / "data/apply-no-cleanup"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=no_cleanup_root)
        try:
            request = manager.request
            stable = no_cleanup_root / STABLE
            marker = no_cleanup_root / ".default"
            default = no_cleanup_root / "bin/nifec"
            default.parent.mkdir(parents=True)
            default.symlink_to(stable / "bin/nifec")
            user_bin.parent.mkdir(parents=True, exist_ok=True)
            user_bin.symlink_to(default)
            default_stat = default.lstat()
            user_stat = user_bin.lstat()
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert not (stable / "bin/nifec").exists()
            assert default.is_symlink() and os.readlink(default) == str(stable / "bin/nifec")
            current = default.lstat()
            assert current.st_ino == default_stat.st_ino
            assert current.st_mtime_ns == default_stat.st_mtime_ns
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            current = user_bin.lstat()
            assert current.st_ino == user_stat.st_ino
            assert current.st_mtime_ns == user_stat.st_mtime_ns
            assert not list(no_cleanup_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
            snapshot = request("install", STABLE, components=["lib-vector"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert (stable / ".installed/lib-math").is_file()
            assert (stable / ".installed/lib-vector").is_file()
            assert default.is_symlink() and os.readlink(default) == str(stable / "bin/nifec")
            current = default.lstat()
            assert current.st_ino == default_stat.st_ino
            assert current.st_mtime_ns == default_stat.st_mtime_ns
            assert user_bin.is_symlink() and os.readlink(user_bin) == str(default)
            current = user_bin.lstat()
            assert current.st_ino == user_stat.st_ino
            assert current.st_mtime_ns == user_stat.st_mtime_ns
            assert not list(no_cleanup_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        user_file_root = extra_home / "data/apply-foreign-user"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=user_file_root)
        try:
            request = manager.request
            stable = user_file_root / STABLE
            default = user_file_root / "bin/nifec"
            marker = user_file_root / ".default"
            request("install", STABLE, components=["compiler"])
            marker.unlink()
            user_bin.unlink()
            user_bin.write_bytes(b"user-owned")
            snapshot = request("install", STABLE, components=["lib-math"])
            assert snapshot["defaultVersion"] == ""
            assert not marker.exists()
            assert not (stable / "bin/nifec").exists()
            assert not default.exists() and not default.is_symlink()
            assert not user_bin.is_symlink() and user_bin.read_bytes() == b"user-owned"
            assert not list(user_file_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        race_root = extra_home / "data/apply-marker-race"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=race_root)
        try:
            request = manager.request
            stable = race_root / STABLE
            compiler = stable / "bin/nifec"
            default = race_root / "bin/nifec"
            marker = race_root / ".default"
            request("install", STABLE, components=["compiler"])
            marker.unlink()
            baseline = {str(path.relative_to(stable)): path.read_bytes()
                        for path in stable.rglob("*") if path.is_file()}
            PAUSE_DOWNLOAD["suffix"] = f"/v{STABLE}/nife-{STABLE}-linux-x64.tar.gz"
            PAUSE_DOWNLOAD["started"].clear()
            PAUSE_DOWNLOAD["release"].clear()
            result = {}

            def run_apply():
                try:
                    result["error"] = request("install", STABLE, fail=True, components=["lib-math"])
                except BaseException as exc:
                    result["exception"] = repr(exc)

            worker = threading.Thread(target=run_apply)
            worker.start()
            try:
                assert PAUSE_DOWNLOAD["started"].wait(timeout=5)
                marker.write_text("nightly\n")
            finally:
                PAUSE_DOWNLOAD["release"].set()
            worker.join(timeout=15)
            assert not worker.is_alive()
            PAUSE_DOWNLOAD["suffix"] = None
            assert "error" in result, result
            assert "Default marker changed during update" in result["error"], result
            assert marker.read_text() == "nightly\n"
            assert compiler.read_bytes() == STABLE.encode()
            assert (stable / ".installed/compiler").is_file()
            assert {str(path.relative_to(stable)): path.read_bytes()
                    for path in stable.rglob("*") if path.is_file()} == baseline
            assert default.is_symlink() and default.samefile(compiler)
            assert user_bin.is_symlink() and user_bin.samefile(compiler)
            assert not list(race_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            PAUSE_DOWNLOAD["suffix"] = None
            PAUSE_DOWNLOAD["release"].set()
            manager.destroy(manager.handle)

        if os.geteuid() != 0:
            rollback_root = extra_home / "data/apply-rollback"
            user_bin.unlink(missing_ok=True)
            manager = Manager(lib, root=rollback_root)
            try:
                request = manager.request
                stable = rollback_root / STABLE
                compiler = stable / "bin/nifec"
                default = rollback_root / "bin/nifec"
                marker = rollback_root / ".default"
                request("install", STABLE, components=["compiler"])
                marker.unlink()
                mode = user_bin.parent.stat().st_mode
                user_bin.parent.chmod(0o000)
                try:
                    error = request("install", STABLE, fail=True, components=["lib-math"])
                    assert "Permission denied" in error, error
                finally:
                    user_bin.parent.chmod(mode)
                assert compiler.read_bytes() == STABLE.encode()
                assert (stable / ".installed/compiler").is_file()
                assert not marker.exists()
                assert default.is_symlink() and default.samefile(compiler)
                assert user_bin.is_symlink() and user_bin.samefile(compiler)
                assert not list(rollback_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))

                mode = (rollback_root / "bin").stat().st_mode
                (rollback_root / "bin").chmod(0o555)
                try:
                    error = request("install", STABLE, fail=True, components=["lib-math"])
                    assert "Permission denied" in error, error
                finally:
                    (rollback_root / "bin").chmod(mode)
                assert compiler.read_bytes() == STABLE.encode()
                assert (stable / ".installed/compiler").is_file()
                assert not marker.exists()
                assert default.is_symlink() and default.samefile(compiler)
                assert user_bin.is_symlink() and user_bin.samefile(compiler)
                assert not list(rollback_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))

                snapshot = request("install", STABLE, components=["lib-math"])
                assert snapshot["defaultVersion"] == ""
                assert not marker.exists()
                assert not (stable / "bin/nifec").exists()
                assert not default.exists() and not default.is_symlink()
                assert not user_bin.exists() and not user_bin.is_symlink()
                assert not list(rollback_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))
            finally:
                manager.destroy(manager.handle)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def exercise_apply_revalidate(lib, home):
    extra_home = home.parent / "revalidate-home"
    extra_home.mkdir()
    saved = {key: os.environ.get(key) for key in ("HOME", "XDG_DATA_HOME")}
    os.environ.update(HOME=str(extra_home), XDG_DATA_HOME=str(extra_home / "data"))
    user_bin = extra_home / ".local/bin/nifec"
    stable_suffix = f"/v{STABLE}/nife-{STABLE}-linux-x64.tar.gz"
    nightly_suffix = f"/nightly/nife-{STABLE}-linux-x64.tar.gz"
    try:
        switch_root = extra_home / "data/apply-revalidate-switch"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=switch_root)
        try:
            request = manager.request
            stable = switch_root / STABLE
            nightly = switch_root / "nightly"
            stable_compiler = stable / "bin/nifec"
            nightly_compiler = nightly / "bin/nifec"
            default = switch_root / "bin/nifec"
            marker = switch_root / ".default"
            assert request("install", STABLE, components=["compiler"])["defaultVersion"] == STABLE
            snapshot = request("install", "nightly", components=["compiler"])
            assert snapshot["defaultVersion"] == STABLE
            assert marker.read_text() == f"{STABLE}\n"
            assert default.samefile(stable_compiler) and user_bin.samefile(stable_compiler)

            def switch_during_pause():
                marker.write_text("nightly\n")
                default.unlink()
                default.symlink_to(nightly_compiler)
                user_bin.unlink()
                user_bin.symlink_to(default)
                assert default.samefile(nightly_compiler) and user_bin.samefile(nightly_compiler)

            snapshot = paused_request(
                request, stable_suffix, switch_during_pause,
                "install", STABLE, components=["lib-math"]
            )
            assert snapshot["defaultVersion"] == "nightly"
            assert marker.read_text() == "nightly\n"
            assert default.is_symlink() and default.samefile(nightly_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
            assert (stable / ".installed/lib-math").is_file()
            assert not (stable / ".installed/compiler").exists()
            assert not (stable / "bin/nifec").exists()
            assert nightly_compiler.read_bytes() == b"nightly"
            assert not list(switch_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        restore_root = extra_home / "data/apply-revalidate-restore"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=restore_root)
        try:
            request = manager.request
            stable = restore_root / STABLE
            nightly = restore_root / "nightly"
            stable_compiler = stable / "bin/nifec"
            nightly_compiler = nightly / "bin/nifec"
            default = restore_root / "bin/nifec"
            marker = restore_root / ".default"
            assert request("install", STABLE, components=["compiler"])["defaultVersion"] == STABLE
            assert default.is_symlink() and default.samefile(stable_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(stable_compiler)
            marker.unlink()
            assert default.is_symlink() and default.samefile(stable_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(stable_compiler)

            def restore_during_pause():
                marker.write_text(f"{STABLE}\n")
                assert default.is_symlink() and default.samefile(stable_compiler)
                assert user_bin.is_symlink() and user_bin.samefile(stable_compiler)

            snapshot = paused_request(
                request, nightly_suffix, restore_during_pause,
                "install", "nightly", components=["compiler"]
            )
            assert snapshot["defaultVersion"] == STABLE
            assert marker.read_text() == f"{STABLE}\n"
            assert default.is_symlink() and default.samefile(stable_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(stable_compiler)
            assert stable_compiler.read_bytes() == STABLE.encode()
            assert nightly_compiler.read_bytes() == b"nightly"
            assert (nightly / ".installed/compiler").is_file()
            assert not list(restore_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        repair_root = extra_home / "data/apply-revalidate-repair"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=repair_root)
        try:
            request = manager.request
            stable = repair_root / STABLE
            nightly = repair_root / "nightly"
            stable_compiler = stable / "bin/nifec"
            nightly_compiler = nightly / "bin/nifec"
            default = repair_root / "bin/nifec"
            marker = repair_root / ".default"
            assert request("install", STABLE, components=["compiler"])["defaultVersion"] == STABLE
            assert request("install", "nightly", components=["compiler"])["defaultVersion"] == STABLE
            stable_compiler.write_bytes(b"damaged")

            def switch_for_repair():
                marker.write_text("nightly\n")
                default.unlink()
                default.symlink_to(nightly_compiler)
                user_bin.unlink()
                user_bin.symlink_to(nightly_compiler)
                assert default.samefile(nightly_compiler) and user_bin.samefile(nightly_compiler)

            snapshot = paused_request(
                request, stable_suffix, switch_for_repair, "repair", STABLE
            )
            assert snapshot["defaultVersion"] == "nightly"
            assert marker.read_text() == "nightly\n"
            assert default.is_symlink() and default.samefile(nightly_compiler)
            assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
            assert stable_compiler.read_bytes() == STABLE.encode()
            assert nightly_compiler.read_bytes() == b"nightly"
            assert (nightly / ".installed/compiler").is_file()
            assert not list(repair_root.glob(".nife-*"))
            assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        auto_root = extra_home / "data/apply-revalidate-auto"
        user_bin.unlink(missing_ok=True)
        manager = Manager(lib, root=auto_root)
        try:
            request = manager.request
            stable = auto_root / STABLE
            nightly = auto_root / "nightly"
            stable_compiler = stable / "bin/nifec"
            nightly_compiler = nightly / "bin/nifec"
            default = auto_root / "bin/nifec"
            marker = auto_root / ".default"
            assert request("install", STABLE, components=["compiler"])["defaultVersion"] == STABLE
            assert request("install", "nightly", components=["compiler"])["defaultVersion"] == STABLE
            assert default.samefile(stable_compiler) and user_bin.samefile(stable_compiler)
            for label, blank in (("missing", None), ("blank", b""), ("whitespace", b" \t\r\n")):
                if marker.is_dir() and not marker.is_symlink():
                    marker.rmdir()
                elif marker.exists() or marker.is_symlink():
                    marker.unlink()
                marker.write_text(f"{STABLE}\n")
                default.unlink(missing_ok=True)
                default.symlink_to(stable_compiler)
                user_bin.unlink(missing_ok=True)
                user_bin.symlink_to(default)
                assert marker.read_text() == f"{STABLE}\n"
                assert default.samefile(stable_compiler) and user_bin.samefile(stable_compiler)

                def mutate_auto_marker(blank=blank):
                    assert marker.read_text() == f"{STABLE}\n"
                    assert default.samefile(stable_compiler) and user_bin.samefile(stable_compiler)
                    if blank is None:
                        marker.unlink()
                    else:
                        marker.write_bytes(blank)

                snapshot = paused_request(
                    request, nightly_suffix, mutate_auto_marker,
                    "install", "nightly", components=["compiler"]
                )
                assert snapshot["defaultVersion"] == "nightly"
                assert marker.read_text() == "nightly\n"
                assert default.is_symlink() and default.samefile(nightly_compiler)
                assert user_bin.is_symlink() and user_bin.samefile(nightly_compiler)
                assert stable_compiler.read_bytes() == STABLE.encode()
                assert nightly_compiler.read_bytes() == b"nightly"
                assert not list(auto_root.glob(".nife-*"))
                assert not list(user_bin.parent.glob(".nife-*"))
        finally:
            manager.destroy(manager.handle)

        external_marker = extra_home / "bad-marker-target"
        external_marker.write_bytes(b"external")
        variants = [
            ("directory", "Unsafe default compiler destination"),
            ("symlink", "Unsafe default compiler destination"),
            ("oversized", "Default marker is too large"),
        ]
        if os.geteuid() != 0:
            variants.append(("unreadable", "Cannot read default marker"))
        for kind, expected in variants:
            bad_root = extra_home / f"data/apply-bad-{kind}"
            user_bin.unlink(missing_ok=True)
            manager = Manager(lib, root=bad_root)
            try:
                request = manager.request
                stable = bad_root / STABLE
                compiler = stable / "bin/nifec"
                default = bad_root / "bin/nifec"
                marker = bad_root / ".default"
                assert request("install", STABLE, components=["compiler"])["defaultVersion"] == STABLE
                assert default.is_symlink() and default.samefile(compiler)
                assert user_bin.is_symlink() and user_bin.samefile(compiler)
                modes = [
                    ("remove", "install", {"components": ["lib-math"]}),
                    ("repair", "repair", {}),
                ]
                for mode, command, fields in modes:
                    if marker.is_dir() and not marker.is_symlink():
                        marker.rmdir()
                    elif marker.exists() or marker.is_symlink():
                        marker.unlink()
                    marker.write_text(f"{STABLE}\n")
                    default.unlink(missing_ok=True)
                    default.symlink_to(compiler)
                    user_bin.unlink(missing_ok=True)
                    user_bin.symlink_to(default)
                    assert marker.read_text() == f"{STABLE}\n"
                    assert default.samefile(compiler) and user_bin.samefile(compiler)
                    baseline = {str(path.relative_to(stable)): path.read_bytes()
                                for path in stable.rglob("*") if path.is_file()}
                    baseline_inodes = {str(path.relative_to(stable)): path.lstat().st_ino
                                       for path in stable.rglob("*")}
                    stable_inode = stable.lstat().st_ino
                    bad = {}

                    def replace_marker():
                        if kind == "directory":
                            marker.unlink()
                            marker.mkdir()
                        elif kind == "symlink":
                            marker.unlink()
                            marker.symlink_to(external_marker)
                        elif kind == "oversized":
                            marker.write_bytes(b" " * 65537)
                        else:
                            marker.chmod(0o000)
                        status = marker.lstat()
                        bad["mode"] = status.st_mode
                        bad["ino"] = status.st_ino
                        bad["mtime"] = status.st_mtime_ns
                        if kind == "oversized":
                            bad["content"] = marker.read_bytes()
                        elif kind == "symlink":
                            bad["target"] = os.readlink(marker)

                    try:
                        error = paused_request(
                            request, stable_suffix, replace_marker,
                            command, STABLE, fail=True, **fields
                        )
                        assert expected in error, error
                        status = marker.lstat()
                        assert status.st_mode == bad["mode"]
                        assert status.st_ino == bad["ino"]
                        assert status.st_mtime_ns == bad["mtime"]
                        if kind == "directory":
                            assert marker.is_dir()
                        elif kind == "symlink":
                            assert marker.is_symlink() and os.readlink(marker) == bad["target"]
                        elif kind == "oversized":
                            assert marker.is_file() and marker.read_bytes() == bad["content"] == b" " * 65537
                        else:
                            assert marker.is_file()
                        assert compiler.read_bytes() == STABLE.encode()
                        assert (stable / ".installed/compiler").is_file()
                        assert compiler.lstat().st_ino == baseline_inodes["bin/nifec"]
                        assert stable.lstat().st_ino == stable_inode
                        assert {str(path.relative_to(stable)): path.read_bytes()
                                for path in stable.rglob("*") if path.is_file()} == baseline
                        assert {str(path.relative_to(stable)): path.lstat().st_ino
                                for path in stable.rglob("*")} == baseline_inodes
                        assert default.is_symlink() and default.samefile(compiler)
                        assert user_bin.is_symlink() and user_bin.samefile(compiler)
                        assert not list(bad_root.glob(".nife-*"))
                        assert not list(user_bin.parent.glob(".nife-*"))
                    finally:
                        if kind == "unreadable":
                            marker.chmod(0o644)
                    if kind == "unreadable":
                        assert marker.read_bytes() == f"{STABLE}\n".encode()
            finally:
                manager.destroy(manager.handle)
    finally:
        PAUSE_DOWNLOAD["suffix"] = None
        PAUSE_DOWNLOAD["release"].set()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lib", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        home, web = Path(tmp) / "home", Path(tmp) / "web"
        home.mkdir()
        handler = partial(FixtureHandler, directory=str(web))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            asset = fixtures(web, base)
            nightly_catalog = web / "DauphinDM/nife" / COMMIT / "lib/catalog.json"
            os.environ.pop("NIFE_INSTALL_ROOT", None)
            os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / "data"),
                              NIFE_MANAGER_API_BASE=base, NIFE_MANAGER_RAW_BASE=base,
                              NIFE_MANAGER_NO_DESKTOP="1", no_proxy="127.0.0.1")
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                manager = Manager(args.lib)
                try:
                    exercise(manager.request, home, asset, nightly_catalog)
                finally:
                    manager.destroy(manager.handle)
                exercise_defaults(args.lib, home)
                exercise_uninstall_marker_loss(args.lib, home)
                exercise_apply_marker_loss(args.lib, home)
                exercise_apply_revalidate(args.lib, home)
            finally:
                server.shutdown()
                thread.join()
    print("Linux installation manager tests passed")


if __name__ == "__main__":
    main()
