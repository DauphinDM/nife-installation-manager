#!/usr/bin/env python3
"""Deterministic checks for the Neat Nife Installation Manager."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFE_REPO = Path(os.environ.get("NIFE_REPO", ROOT.parent / "nife")).resolve()
MANAGER_DIR = ROOT / "manager"
HELPERS = ("libneatui.so", "libnifeinstall.so")
FORBIDDEN = ("libnifeweb.so", "nifeweb.dll", ".nwap")

REQUIRED_IDS = (
    "refresh-releases", "select-all", "install", "repair", "uninstall",
    "set-default", "open-folder", "banner", "banner-text", "banner-dismiss",
    "release-title", "release-notes", "release-meta", "releases-note",
    "root-path", "comp-group-tools", "comp-group-libs", "status-text", "progress", "release-list",
    "components-count", "components-note", "components-scroll", "component-filter",
)
for _i in range(8):
    REQUIRED_IDS += (f"release-slot-{_i}", f"release-{_i}")
for _name in ("compiler", "libraries", "examples", "engine", "docs"):
    REQUIRED_IDS += (f"comp-slot-{_name}", f"comp-{_name}")
for _i in range(4):
    REQUIRED_IDS += (f"comp-group-std-{_i + 1}",)
for _i in range(48):
    REQUIRED_IDS += (f"comp-slot-lib-{_i}", f"comp-lib-{_i}", f"comp-group-lib-{_i}")

REQUIRED_ACTIONS = {
    "refresh-releases": "refresh-releases",
    "select-all": "select-all",
    "install": "install",
    "repair": "repair",
    "uninstall": "uninstall",
    "set-default": "set-default",
    "open-folder": "open-folder",
    "banner-dismiss": "dismiss-banner",
}
for _i in range(8):
    REQUIRED_ACTIONS[f"release-{_i}"] = "select-release"


def run(cmd, *, cwd=None, env=None, timeout=180, status=0):
    proc = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env,
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != status:
        raise AssertionError(
            f"{cmd} failed with {proc.returncode} (expected {status})\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc


def tool_exists(name: str) -> bool:
    return shutil.which(name) is not None


def find_helper(root: Path, name: str) -> Path:
    candidates = [
        root / "share" / "nife" / "native" / "linux-x64" / name,
        root / name,
        root / "native" / "neat" / name,
        root / "native" / "installer" / name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    matches = sorted(path for path in root.rglob(name) if path.is_file())
    if matches:
        return matches[0]
    raise AssertionError(f"missing Linux helper {name} under {root}")


def combine_helpers(nife_build: Path, helper_build: Path, work: Path) -> Path:
    out = work / "helpers"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(find_helper(nife_build, HELPERS[0]), out / HELPERS[0])
    shutil.copy2(find_helper(helper_build, HELPERS[1]), out / HELPERS[1])
    return out


def readelf_needed(path: Path) -> set[str] | None:
    if not tool_exists("readelf"):
        return None
    proc = run(["readelf", "-d", path])
    needed = set()
    for line in proc.stdout.splitlines():
        match = re.search(r"\(NEEDED\).*\[([^\]]+)\]", line)
        if match:
            needed.add(match.group(1))
    return needed


def readelf_runpaths(path: Path) -> list[str] | None:
    if not tool_exists("readelf"):
        return None
    proc = run(["readelf", "-d", path])
    paths: list[str] = []
    for line in proc.stdout.splitlines():
        match = re.search(r"\((?:RUNPATH|RPATH)\).*\[([^\]]*)\]", line)
        if match:
            paths.extend(part for part in match.group(1).split(":") if part)
    return paths


def undefined_symbols(path: Path) -> set[str] | None:
    if not tool_exists("nm"):
        return None
    proc = run(["nm", "-D", "--undefined-only", path])
    names = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            names.add(parts[-1].split("@")[0])
    return names


def check_no_forbidden(paths: list[Path], where: str) -> None:
    for path in paths:
        lower = path.name.lower()
        if any(token in lower for token in FORBIDDEN):
            raise AssertionError(f"forbidden WebFrame/asset file in {where}: {path.name}")


def check_elf_no_webframe(executable: Path, where: str) -> None:
    needed = readelf_needed(executable)
    if needed is not None:
        for name in needed:
            if "nifeweb" in name.lower() or "webframe" in name.lower():
                raise AssertionError(f"{where} links WebFrame library {name}")
        missing = [name for name in HELPERS if name not in needed]
        if missing:
            raise AssertionError(f"{where} missing DT_NEEDED helpers: {missing}")
        runpaths = readelf_runpaths(executable) or []
        if "$ORIGIN" not in runpaths:
            raise AssertionError(f"{where} RUNPATH lacks $ORIGIN: {runpaths}")
    data = executable.read_bytes().lower()
    if b"libnifeweb" in data or b"nifeweb.dll" in data:
        raise AssertionError(f"{where} references libnifeweb")
    undefined = undefined_symbols(executable)
    if undefined:
        for name in undefined:
            if "nifeweb" in name.lower():
                raise AssertionError(f"{where} has undefined WebFrame symbol {name}")


def build_manager_app(nifec: Path, native_dir: Path, out_dir: Path, target: str = "linux-x64") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    executable = out_dir / ("nife-installation-manager" if target == "linux-x64"
                            else "nife-installation-manager.exe")
    proc = run([
        nifec, "--target", target, "--lib-dir", NIFE_REPO / "lib", "--native-dir", native_dir,
        "-o", executable,
        MANAGER_DIR / "src" / "main.nife",
        MANAGER_DIR / "src" / "manager_core.nife",
    ], timeout=240)
    if not executable.is_file():
        raise AssertionError(f"nifec did not produce {executable}: {proc.stdout} {proc.stderr}")
    return executable


def check_sources() -> None:
    main_src = (MANAGER_DIR / "src" / "main.nife").read_text(encoding="utf-8")
    core_src = (MANAGER_DIR / "src" / "manager_core.nife").read_text(encoding="utf-8")
    for source_name, source in (("main.nife", main_src), ("manager_core.nife", core_src)):
        if re.search(r"^\s*using\s+WebFrame\s*;", source, re.M):
            raise AssertionError(f"{source_name} imports WebFrame")
        if "WebFrame." in source or ".nwap" in source:
            raise AssertionError(f"{source_name} references WebFrame/.nwap")
    if "using Neat;" not in main_src or "nifeinstall_send" not in main_src:
        raise AssertionError("main.nife must use Neat and the nifeinstall ABI")
    if "manager/app.ui.xml" not in main_src or "manager/app.ui.css" not in main_src:
        raise AssertionError("main.nife fallback UI paths must use manager/ assets")
    if "component-filter" not in main_src:
        raise AssertionError("main.nife must handle the component-filter input")
    vis_start = main_src.find("private bool AppendVisibilityItem")
    vis_end = main_src.find("private void SendVisibilityList", vis_start)
    if vis_start < 0 or vis_end <= vis_start:
        raise AssertionError("main.nife visibility builder not found")
    vis_block = main_src[vis_start:vis_end]
    if "AppendReleaseContainerId" not in vis_block or "AppendComponentContainerId" not in vis_block:
        raise AssertionError("visibility commands must target slot containers (release-slot-N/comp-slot-*)")
    if "AppendReleaseSlotId" in vis_block or "AppendComponentSlotId" in vis_block:
        raise AssertionError("visibility commands must not target controls instead of hidden slot containers")
    for removed in ("toggle-group", "ToggleComponentGroup", "CanToggleComponentGroup",
                    "ParseGroupHeadingSlotId", "SendDisableGroupHeading"):
        if removed in main_src or removed in core_src or removed in vis_block:
            raise AssertionError(f"category headings must be display-only; found {removed}")
    if "AppendGroupHeadingId" not in main_src or "SendGroupHeadingToken" not in main_src:
        raise AssertionError("main.nife must render category headings without controls")
    lock_start = main_src.find("private void RenderComponentLocks")
    lock_end = main_src.find("private void RenderReleaseLocks", lock_start)
    if lock_start < 0 or lock_end <= lock_start:
        raise AssertionError("main.nife component lock renderer not found")
    lock_block = main_src[lock_start:lock_end]
    if "SendDisableComponent" not in lock_block or "MC.ComponentsLocked" not in lock_block:
        raise AssertionError("component lock rendering must gate checkboxes through ComponentsLocked")
    vis_fn_start = main_src.find("private void UpdateComponentVisibility")
    vis_fn_end = main_src.find("private void ShowBannerToken", vis_fn_start)
    if vis_fn_start < 0 or vis_fn_end <= vis_fn_start:
        raise AssertionError("main.nife component visibility renderer not found")
    vis_fn = main_src[vis_fn_start:vis_fn_end]
    if "IsFirstVisibleInGroup" not in vis_fn or "AppendGroupHeadingVisibilityItem" not in vis_fn:
        raise AssertionError("component visibility must show the first visible heading per category")
    for helper in ("ComponentsLocked", "IsFirstVisibleInGroup", "BuildGroupHeadingToken",
                   "BuildLibrariesHeadingToken", "CountGroupComponents"):
        if f"public bool {helper}(" not in core_src and f"public i32 {helper}(" not in core_src and f"public void {helper}(" not in core_src:
            raise AssertionError(f"manager_core.nife is missing {helper}")
    for helper in ("IsValidRange", "TryGetField", "ArrayLengthBytes", "ArrayItemBytes",
                   "DecodeStringBytes"):
        json_src = (NIFE_REPO / "lib" / "Json.nife").read_text(encoding="utf-8")
        if f" {helper}(" not in json_src:
            raise AssertionError(f"lib/Json.nife is missing helper {helper}")


def check_ui_assets(work: Path) -> None:
    xml_path = MANAGER_DIR / "app.ui.xml"
    css_path = MANAGER_DIR / "app.ui.css"
    icon_path = MANAGER_DIR / "icon.png"
    for path in (xml_path, css_path, icon_path):
        if not path.is_file() or path.stat().st_size == 0:
            raise AssertionError(f"missing manager asset: {path.relative_to(ROOT)}")
    if not icon_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError("manager/icon.png is not a PNG")
    tree = ET.parse(xml_path)
    root = tree.getroot()
    if root.tag != "ui":
        raise AssertionError("app.ui.xml root must be <ui>")
    elements = {}
    for element in root.iter():
        node_id = element.attrib.get("id")
        if node_id:
            if node_id in elements:
                raise AssertionError(f"duplicate id in app.ui.xml: {node_id}")
            elements[node_id] = element
        if element.tag in ("webview", "webframe"):
            raise AssertionError("manager markup must not contain webview/webframe")
    missing = [node_id for node_id in REQUIRED_IDS if node_id not in elements]
    if missing:
        raise AssertionError(f"app.ui.xml missing required ids: {missing[:12]}")
    for node_id, action in REQUIRED_ACTIONS.items():
        actual = elements[node_id].attrib.get("action")
        if actual != action:
            raise AssertionError(f"{node_id} action is {actual!r}, expected {action!r}")
    for node_id in ("comp-compiler", "comp-lib-0", "comp-lib-47"):
        if elements[node_id].tag != "checkbox":
            raise AssertionError(f"{node_id} must be a checkbox")
    for node_id in ("comp-group-tools", "comp-group-std-1", "comp-group-lib-0",
                    "comp-group-lib-47", "comp-group-libs", "releases-note"):
        if elements[node_id].tag != "text":
            raise AssertionError(f"{node_id} must be a display-only text heading")
        if "hidden" not in elements[node_id].attrib.get("class", "").split():
            raise AssertionError(f"{node_id} must start hidden")
        for forbidden in ("action", "kind", "disabled"):
            if forbidden in elements[node_id].attrib:
                raise AssertionError(f"{node_id} must not carry {forbidden}")
    if elements["component-filter"].tag != "input":
        raise AssertionError("component-filter must be an input")
    if elements["component-filter"].attrib.get("type") != "search":
        raise AssertionError("component-filter must be a search input")
    if elements["component-filter"].attrib.get("placeholder") != "Filter components":
        raise AssertionError("component-filter must have the Filter components placeholder")
    if elements["progress"].tag != "progress" or elements["progress"].attrib.get("max") != "100":
        raise AssertionError("progress must be a 0..100 progress bar")
    css = css_path.read_text(encoding="utf-8")
    if ".hidden" not in css or "display: none" not in css:
        raise AssertionError("app.ui.css must define .hidden { display: none; }")
    if ".neat-theme-light" not in css:
        raise AssertionError("app.ui.css must include light theme variable overrides")
    if ".filter-input" not in css:
        raise AssertionError("app.ui.css must style .filter-input")
    if ".component-subgroup" not in css or ".component-group" not in css:
        raise AssertionError("app.ui.css must style category headings")
    if ".releases-note" not in css:
        raise AssertionError("app.ui.css must style .releases-note")
    if ".group-action" in css:
        raise AssertionError("app.ui.css must not keep unused button heading styles")
    preview = work / "ui-preview"
    run([sys.executable, NIFE_REPO / "tools" / "neat" / "neat.py", "build", xml_path,
         "--css", css_path, "-o", preview], timeout=60)
    run([sys.executable, NIFE_REPO / "tools" / "neat" / "neat.py", "build", xml_path,
         "--css", css_path, "-o", work / "ui-preview-strict"], timeout=60)


def check_native_doc_probe(work: Path) -> None:
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        print("manager: native doc probe skipped (no C++ compiler)")
        return
    source = work / "neat_doc_probe.cpp"
    source.write_text(
        '#include "neat_doc.h"\n'
        '#include <cstdio>\n'
        '#include <string>\n'
        'static bool inside(const neatu::Node &node) {\n'
        '  for (const auto &child : node.children) {\n'
        '    const auto &p = node.rect, &c = child->rect;\n'
        '    if (child->style.hidden) continue;\n'
        '    if (c.x + c.w > p.x + p.w - child->style.margin.r || (!node.style.scroll && c.y + c.h > p.y + p.h)) {\n'
        '      std::fprintf(stderr, "%s#%s leaves its parent\\n", child->tag.c_str(), child->id.c_str()); return false;\n'
        '    }\n'
        '    if (!inside(*child)) return false;\n'
        '  }\n'
        '  return true;\n'
        '}\n'
        'int main(int argc, char **argv) {\n'
        '  std::string error;\n'
        '  auto doc = neatu::loadDocument(argv[1], argv[2], error);\n'
        '  if (!doc) { std::fprintf(stderr, "%s\\n", error.c_str()); return 1; }\n'
        '  neatu::layoutDocument(*doc, 1200, 780);\n'
        '  if (!doc->root || doc->root->rect.w != 1200 || doc->root->rect.h != 780) return 2;\n'
        '  if (argc > 3 && doc->root->style.bg != argv[3]) return 6;\n'
        '  const char *ids[] = {"release-list", "release-0", "release-slot-0", "comp-compiler",\n'
        '    "comp-lib-0", "comp-lib-47", "comp-group-tools", "comp-group-libs",\n'
        '    "comp-group-std-1", "comp-group-lib-0", "comp-group-lib-47",\n'
        '    "component-filter", "progress", "install", "banner", "releases-note"};\n'
        '  for (int i = 0; i < 16; ++i) if (!neatu::findById(*doc, ids[i])) {\n'
        '    std::fprintf(stderr, "missing id %s\\n", ids[i]); return 3;\n'
        '  }\n'
        '  auto *releaseSlot = neatu::findById(*doc, "release-slot-0");\n'
        '  auto *standard = neatu::findById(*doc, "comp-slot-compiler");\n'
        '  auto *library = neatu::findById(*doc, "comp-slot-lib-0");\n'
        '  auto *toolsGroup = neatu::findById(*doc, "comp-group-tools");\n'
        '  auto *libsGroup = neatu::findById(*doc, "comp-group-libs");\n'
        '  auto *libGroup = neatu::findById(*doc, "comp-group-lib-0");\n'
        '  auto *banner = neatu::findById(*doc, "banner");\n'
        '  auto *releasesNote = neatu::findById(*doc, "releases-note");\n'
        '  if (!releaseSlot->style.hidden || standard->style.hidden || !library->style.hidden ||\n'
        '      !toolsGroup->style.hidden || !libsGroup->style.hidden || !libGroup->style.hidden ||\n'
        '      !banner->style.hidden || !releasesNote->style.hidden) return 4;\n'
        '  if (neatu::findById(*doc, "progress")->style.min_h <= 0) return 5;\n'
        '  auto *releaseButton = neatu::findById(*doc, "release-0");\n'
        '  if (!releaseButton || !releaseButton->parent || releaseButton->parent->id != "release-slot-0") return 7;\n'
        '  auto *libraryCheck = neatu::findById(*doc, "comp-lib-0");\n'
        '  if (!libraryCheck || !libraryCheck->parent || libraryCheck->parent->id != "comp-slot-lib-0") return 8;\n'
        '  auto *standardCheck = neatu::findById(*doc, "comp-compiler");\n'
        '  if (!standardCheck || !standardCheck->parent || standardCheck->parent->id != "comp-slot-compiler") return 9;\n'
        '  for (const char *id : {"release-slot-0", "comp-slot-lib-0", "comp-group-tools",\n'
        '      "comp-group-libs", "comp-group-lib-0", "uninstall", "repair", "set-default", "progress",\n'
        '      "releases-note"}) {\n'
        '    auto *node = neatu::findById(*doc, id);\n'
        '    node->has_hidden_override = true; node->hidden_override = false;\n'
        '  }\n'
        '  neatu::applyStyles(*doc);\n'
        '  for (auto [w, h] : {std::pair{920, 520}, {950, 1040}, {1200, 780}, {1900, 1040}}) {\n'
        '    neatu::layoutDocument(*doc, w, h);\n'
        '    if (!inside(*doc->root)) { std::fprintf(stderr, "overflow at %dx%d\\n", w, h); return 10; }\n'
        '  }\n'
        '  std::printf("neat-doc-probe: ok\\n");\n'
        '  return 0;\n'
        '}\n',
        encoding="utf-8",
    )
    probe = work / "neat_doc_probe"
    run([compiler, "-std=c++20", "-I", NIFE_REPO / "native" / "neat", source,
         NIFE_REPO / "native" / "neat" / "neat_doc.cpp", "-o", probe], timeout=120)
    proc = run([probe, MANAGER_DIR / "app.ui.xml", MANAGER_DIR / "app.ui.css", "#101722"], timeout=30)
    if "neat-doc-probe: ok" not in proc.stdout:
        raise AssertionError(f"native doc probe did not report ok: {proc.stdout} {proc.stderr}")
    light_xml = work / "app.light.ui.xml"
    light_xml.write_text(
        (MANAGER_DIR / "app.ui.xml").read_text(encoding="utf-8").replace('theme="dark"', 'theme="light"', 1),
        encoding="utf-8",
    )
    proc = run([probe, light_xml, MANAGER_DIR / "app.ui.css", "#f1f6fc"], timeout=30)
    if "neat-doc-probe: ok" not in proc.stdout:
        raise AssertionError(f"native doc light probe did not report ok: {proc.stdout} {proc.stderr}")
    cmd_source = work / "host_command_probe.cpp"
    cmd_source.write_text(r"""#include "neat_doc.h"
#include <cstdio>
#include <string>
int main() {
  neatu::HostCommand c;
  if (!neatu::parseHostCommand("{\"neat\":\"visible\",\"visible\":true,\"ids\":[\"comp-slot-lib-0\",\"comp-slot-lib-1\"]}", c)) return 1;
  if (c.kind != "visible" || !c.visible || c.ids.size() != 2 || c.ids[0] != "comp-slot-lib-0" || c.ids[1] != "comp-slot-lib-1") return 2;
  if (!neatu::parseHostCommand("{\"neat\":\"class\",\"ids\":[\"release-0\",\"release-1\"],\"add\":[\"selected\"]}", c)) return 3;
  if (c.kind != "class" || c.ids.size() != 2 || c.add_classes.size() != 1 || c.add_classes[0] != "selected") return 4;
  if (!neatu::parseHostCommand("{\"neat\":\"value\",\"id\":\"progress\",\"value\":42}", c)) return 5;
  if (c.kind != "value" || !c.has_value || c.value != "42") return 6;
  if (!neatu::parseHostCommand("{\"neat\":\"update\",\"id\":\"comp-compiler\",\"text\":\"Compiler\"}", c)) return 7;
  if (c.kind != "update" || !c.has_text || c.text != "Compiler") return 8;
  if (!neatu::parseHostCommand("{\"neat\":\"visible\",\"ids\":[\"ok\",\"bad id\",\"1bad\",\"\"],\"visible\":true}", c)) return 9;
  if (c.ids.size() != 1 || c.ids[0] != "ok") return 10;
  if (!neatu::parseHostCommand("{\"neat\":\"value\",\"id\":\"comp-compiler\",\"checked\":true,\"disabled\":false}", c)) return 11;
  if (!c.has_checked || !c.checked || !c.has_disabled || c.disabled) return 12;
  if (!neatu::parseHostCommand("{\"neat\":\"update\",\"id\":\"comp-group-lib-47\",\"text\":\"Math - 1 of 5 selected\"}", c)) return 13;
  if (c.kind != "update" || !c.has_text || c.text != "Math - 1 of 5 selected") return 14;
  if (!neatu::parseHostCommand("{\"neat\":\"visible\",\"visible\":false,\"ids\":[\"comp-group-libs\",\"comp-group-tools\",\"comp-group-lib-47\"]}", c)) return 15;
  if (c.kind != "visible" || c.visible || c.ids.size() != 3 || c.ids[2] != "comp-group-lib-47") return 16;
  std::printf("host-command-probe: ok\n");
  return 0;
}
""", encoding="utf-8")
    cmd_probe = work / "host_command_probe"
    run([compiler, "-std=c++20", "-I", NIFE_REPO / "native" / "neat", cmd_source,
         NIFE_REPO / "native" / "neat" / "neat_doc.cpp", "-o", cmd_probe], timeout=120)
    proc = run([cmd_probe], timeout=30)
    if "host-command-probe: ok" not in proc.stdout:
        raise AssertionError(f"host command parser probe did not report ok: {proc.stdout} {proc.stderr}")


def check_core_tests(nifec: Path, build_dir: Path, work: Path, args) -> None:
    core_sources = [ROOT / "tests" / "apps" / "manager_core.nife",
                    MANAGER_DIR / "src" / "manager_core.nife"]
    linux_bin = work / "core_test"
    run([nifec, "--target", "linux-x64", "--lib-dir", NIFE_REPO / "lib", "-o", linux_bin, *core_sources],
        timeout=180)
    proc = run([linux_bin], timeout=60)
    if "manager-core: ok" not in proc.stdout:
        raise AssertionError(f"Linux core test did not report ok: {proc.stdout} {proc.stderr}")
    print("manager: Linux core/state/protocol tests passed")

    windows_bin = work / "core_test.exe"
    run([nifec, "--target", "windows-x64", "--lib-dir", NIFE_REPO / "lib", "-o", windows_bin, *core_sources],
        timeout=180)
    if args.no_windows:
        print("manager: Windows core compile passed; Wine run skipped (--no-windows)")
        return
    wine = shutil.which("wine")
    if not wine:
        print("manager: Windows core compile passed; Wine unavailable, run skipped")
        return
    env = os.environ.copy()
    env["WINEDEBUG"] = "-all"
    proc = run([wine, windows_bin], env=env, timeout=90)
    if "manager-core: ok" not in proc.stdout:
        raise AssertionError(f"Windows core test did not report ok: {proc.stdout} {proc.stderr}")
    print("manager: Windows core test passed under Wine")


def check_host_probe(nifec: Path, work: Path) -> None:
    compiler = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        print("manager: host behavior probe skipped (no C compiler)")
        return
    base = work / "host-probe"
    native = base / "native"
    out = base / "out"
    native.mkdir(parents=True)
    out.mkdir(parents=True)
    neat_source = base / "neat_fake.c"
    neat_source.write_text(r"""#include <stdint.h>
#include <string.h>
#define MAX_MSGS 512
#define MSG_CAP 16384
static char messages[MAX_MSGS][MSG_CAP];
static int32_t lengths[MAX_MSGS];
static int32_t count = 0;
int32_t neatui_abi_version(void) { return 1; }
uint64_t neatui_host_create(const char *title, int32_t width, int32_t height, const char *markup, const char *css) { return 1; }
int32_t neatui_host_load(uint64_t host, const char *asset) { return 0; }
int32_t neatui_host_wait(uint64_t host, int32_t timeout_ms) { return 0; }
int32_t neatui_poll_event(uint64_t host, void *out, int32_t capacity) { return 0; }
int32_t neatui_host_poll_message(uint64_t host, void *out, int32_t capacity) { return 0; }
int32_t neatui_host_send_buffer(uint64_t host, const void *data, int32_t length) {
    if (!data || length < 0) return -1;
    if (count < MAX_MSGS && length < MSG_CAP) {
        memcpy(messages[count], data, (size_t)length);
        messages[count][length] = 0;
        lengths[count] = length;
        count += 1;
    }
    return 0;
}
int32_t neatui_last_error(uint64_t host, void *out, int32_t capacity) {
    if (out && capacity > 0) ((char *)out)[0] = 0;
    return 0;
}
int32_t neatui_metrics(uint64_t host, void *out, int32_t capacity) {
    if (out && capacity > 0) ((char *)out)[0] = 0;
    return 0;
}
void neatui_host_destroy(uint64_t host) {}
void probe_neat_reset(void) { count = 0; }
int32_t probe_neat_count(void) { return count; }
int32_t probe_neat_get(int32_t index, void *out, int32_t capacity) {
    if (index < 0 || index >= count || !out || capacity <= lengths[index]) return -1;
    memcpy(out, messages[index], (size_t)lengths[index]);
    ((char *)out)[lengths[index]] = 0;
    return lengths[index];
}
""", encoding="utf-8")
    nife_source = base / "nife_fake.c"
    nife_source.write_text(r"""#include <stdint.h>
#include <string.h>
#define MAX_REQS 64
#define REQ_CAP 8192
static char requests[MAX_REQS][REQ_CAP];
static int32_t req_lengths[MAX_REQS];
static int32_t req_count = 0;
uint32_t nifeinstall_abi_version(void) { return 1; }
uint64_t nifeinstall_create(const char *root) { return 1; }
int32_t nifeinstall_send(uint64_t handle, const void *json, int32_t length) {
    if (!json || length < 0) return -1;
    if (req_count < MAX_REQS && length < REQ_CAP) {
        memcpy(requests[req_count], json, (size_t)length);
        requests[req_count][length] = 0;
        req_lengths[req_count] = length;
        req_count += 1;
    }
    return 0;
}
int32_t nifeinstall_poll(uint64_t handle, void *out, int32_t capacity) {
    if (out && capacity > 0) ((char *)out)[0] = 0;
    return 0;
}
int32_t nifeinstall_last_error(uint64_t handle, void *out, int32_t capacity) {
    if (out && capacity > 0) ((char *)out)[0] = 0;
    return 0;
}
void nifeinstall_destroy(uint64_t handle) {}
void probe_nife_reset(void) { req_count = 0; }
int32_t probe_nife_count(void) { return req_count; }
int32_t probe_nife_get(int32_t index, void *out, int32_t capacity) {
    if (index < 0 || index >= req_count || !out || capacity <= req_lengths[index]) return -1;
    memcpy(out, requests[index], (size_t)req_lengths[index]);
    ((char *)out)[req_lengths[index]] = 0;
    return req_lengths[index];
}
""", encoding="utf-8")
    run([compiler, "-shared", "-fPIC", "-O2", "-o", native / "libneatui.so", neat_source], timeout=120)
    run([compiler, "-shared", "-fPIC", "-O2", "-o", native / "libnifeinstall.so", nife_source], timeout=120)
    main_src = (MANAGER_DIR / "src" / "main.nife").read_text(encoding="utf-8")
    marker = "public i32 Main() {"
    if marker not in main_src:
        raise AssertionError("main.nife Main entry point not found for host probe")
    probe_main = base / "main_host_probe.nife"
    probe_main.write_text(main_src.replace(marker, "public i32 ManagerMain() {", 1), encoding="utf-8")
    executable = out / "manager-host-probe"
    run([
        nifec, "--target", "linux-x64", "--lib-dir", NIFE_REPO / "lib", "--native-dir", native,
        "-o", executable, probe_main, MANAGER_DIR / "src" / "manager_core.nife",
        ROOT / "tests" / "apps" / "manager_host_probe.nife",
    ], timeout=240)
    proc = run([executable], timeout=60)
    if "manager-host-probe: ok" not in proc.stdout:
        raise AssertionError(f"manager host probe did not report ok: {proc.stdout} {proc.stderr}")
    print("manager: host message behavior probe passed")


def check_linux_build(nifec: Path, build_helpers: Path, work: Path) -> None:
    out = work / "linux-out"
    executable = build_manager_app(nifec, build_helpers, out, "linux-x64")
    for name in HELPERS:
        staged = out / name
        if not staged.is_file():
            raise AssertionError(f"nifec did not stage {name}")
        if staged.read_bytes() != (build_helpers / name).read_bytes():
            raise AssertionError(f"staged {name} differs from build helper")
    entries = sorted(path.name for path in out.iterdir())
    check_no_forbidden([out / name for name in entries], "nifec output")
    check_elf_no_webframe(executable, "manager executable")
    print("manager: Linux app build/staging passed")


def check_windows_build(nifec: Path, build_dir: Path, win_native: Path | None, work: Path) -> None:
    native = win_native
    if native is None:
        candidate = build_dir / "share" / "nife" / "native" / "windows-x64"
        if (candidate / "neatui.dll").is_file():
            native = candidate
    if native is None or not (native / "neatui.dll").is_file():
        print("manager: Windows app compile skipped (no Windows neatui.dll staged)")
        return
    out = work / "windows-out"
    out.mkdir(parents=True, exist_ok=True)
    executable = build_manager_app(nifec, native, out, "windows-x64")
    if not executable.is_file() or (executable.stat().st_size < 1024):
        raise AssertionError("Windows app.exe was not produced")
    if not (out / "neatui.dll").is_file():
        raise AssertionError("Windows app compile did not stage neatui.dll")
    staged_names = [p.name for p in out.iterdir()]
    check_no_forbidden(list(out.iterdir()), "Windows nifec output")
    if any("webframe" in name.lower() for name in staged_names):
        raise AssertionError(f"Windows app staged WebFrame files: {staged_names}")
    if b"nifeweb.dll" in executable.read_bytes().lower():
        raise AssertionError("Windows app.exe references nifeweb.dll")
    print("manager: Windows app compile/staging passed")


def check_packaging(nifec: Path, build_dir: Path, helper_dir: Path, work: Path) -> Path:
    out = work / "packaged-manager"
    script = ROOT / "packaging" / "linux" / "build_manager.py"
    run([sys.executable, script, "--nife-dir", NIFE_REPO, "--build-dir", build_dir,
         "--helper-dir", helper_dir, "--skip-build", "--output", out], timeout=300)
    required = [
        out / "AppRun",
        out / "app.ui.xml",
        out / "app.ui.css",
        out / "icon.png",
        out / "nife-installation-manager",
        out / HELPERS[0],
        out / HELPERS[1],
        out / "nife-installation-manager.desktop",
        out / "nife-installation-manager.png",
    ]
    for path in required:
        if not path.is_file():
            raise AssertionError(f"packaged app directory missing {path.name}")
    check_no_forbidden(list(out.rglob("*")), "packaged app directory")
    check_elf_no_webframe(out / "nife-installation-manager", "packaged manager")
    desktop = (out / "nife-installation-manager.desktop").read_text(encoding="utf-8")
    if "Name=Nife Installation Manager" not in desktop.splitlines():
        raise AssertionError("packaged desktop entry has the wrong Name")
    if "Icon=nife-installation-manager" not in desktop.splitlines():
        raise AssertionError("packaged desktop entry has the wrong Icon")
    keywords = [line for line in desktop.splitlines() if line.startswith("Keywords=")]
    if not keywords or "native" in keywords[0].lower():
        raise AssertionError(f"packaged desktop entry has stale keywords: {keywords}")
    if "NIFE_MANAGER_ICON=\"$HERE/nife-installation-manager.png\"" not in (out / "AppRun").read_text(encoding="utf-8"):
        raise AssertionError("AppRun must point at nife-installation-manager.png")
    run([sys.executable, script, "--nife-dir", NIFE_REPO, "--build-dir", build_dir,
         "--helper-dir", helper_dir, "--skip-build", "--output", out], timeout=300)
    unsafe = work / "unsafe-output-target"
    unsafe.mkdir()
    sentinel = unsafe / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script), "--nife-dir", str(NIFE_REPO), "--build-dir", str(build_dir),
         "--helper-dir", str(helper_dir), "--skip-build", "--output", str(unsafe)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode == 0:
        raise AssertionError("packaging script should refuse to replace a non-manager output directory")
    if not sentinel.is_file() or sentinel.read_text(encoding="utf-8") != "keep":
        raise AssertionError("packaging script modified an existing non-manager output directory")
    print("manager: packaging appdir passed")
    return out


def load_helper_module():
    spec = importlib.util.spec_from_file_location(
        "installation_manager_linux", ROOT / "tests" / "installation_manager_linux.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def check_helper_fixtures(helper: Path, work: Path) -> None:
    mod = load_helper_module()
    home = work / "helper-home"
    web = work / "helper-web"
    home.mkdir()
    handler = partial(SimpleHTTPRequestHandler, directory=str(web))
    saved = {key: os.environ.get(key) for key in (
        "HOME", "XDG_DATA_HOME", "NIFE_MANAGER_API_BASE", "NIFE_MANAGER_RAW_BASE",
        "NIFE_MANAGER_NO_DESKTOP", "NIFE_INSTALL_ROOT", "no_proxy",
    )}
    try:
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            mod.fixtures(web, base)
            os.environ.pop("NIFE_INSTALL_ROOT", None)
            os.environ.update(
                HOME=str(home), XDG_DATA_HOME=str(home / "data"),
                NIFE_MANAGER_API_BASE=base, NIFE_MANAGER_RAW_BASE=base,
                NIFE_MANAGER_NO_DESKTOP="1", no_proxy="127.0.0.1",
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                manager = mod.Manager(helper)
                try:
                    request = manager.request
                    snapshot = request("snapshot")
                    if Path(snapshot["root"]) != home / "data" / "nife" or snapshot["installed"]:
                        raise AssertionError(f"unexpected initial snapshot: {snapshot}")
                    error = request("set_default", mod.STABLE, fail=True)
                    if "compiler" not in error.lower():
                        raise AssertionError(f"unexpected set_default error: {error!r}")
                    releases = {item["id"]: item for item in request("refresh")["releases"]}
                    for key in (mod.STABLE, "nightly", mod.LEGACY):
                        if key not in releases:
                            raise AssertionError(f"fixture release missing: {key}")
                    catalog = request("catalog", mod.STABLE)
                    order = [item["id"] for item in catalog["components"]]
                    if order != ["compiler", "lib-vector", "lib-math", "examples", "engine", "docs"]:
                        raise AssertionError(f"catalog order not preserved: {order}")
                    components = {item["id"]: item for item in catalog["components"]}
                    if catalog["legacy"] or "lib-vector" not in components:
                        raise AssertionError("unexpected stable catalog")
                    if components["lib-vector"]["group"] != "Geometry" or components["lib-math"]["group"] != "Math":
                        raise AssertionError("catalog groups not preserved in order")
                    if "lib-math" not in components["lib-vector"]["requires"]:
                        raise AssertionError("fixture dependency missing in catalog")
                    legacy_catalog = request("catalog", mod.LEGACY)
                    legacy_order = [item["id"] for item in legacy_catalog["components"]]
                    if legacy_order != ["compiler", "libraries", "examples", "docs"]:
                        raise AssertionError(f"legacy catalog order mismatch: {legacy_order}")
                    snapshot = request("install", mod.STABLE, components=["compiler", "lib-vector"])
                    installed = {item["id"]: item for item in snapshot["installed"]}
                    if mod.STABLE not in installed:
                        raise AssertionError("installed stable release missing from snapshot")
                    expected = {"compiler", "lib-math", "lib-vector"}
                    if not expected.issubset(set(installed[mod.STABLE]["components"])):
                        raise AssertionError(f"dependencies not installed: {installed[mod.STABLE]}")
                    if snapshot["defaultVersion"] != mod.STABLE or not installed[mod.STABLE]["isDefault"]:
                        raise AssertionError(f"first compiler install did not set default: {snapshot}")
                    if request("set_default", mod.STABLE)["defaultVersion"] != mod.STABLE:
                        raise AssertionError("set_default did not update defaultVersion")
                    catalog = request("catalog", mod.STABLE)
                    installed_flags = {item["id"]: item["installed"] for item in catalog["components"]}
                    if not all(installed_flags.get(item) for item in expected):
                        raise AssertionError("catalog installed flags did not update")
                    snapshot = request("repair", mod.STABLE)
                    if mod.STABLE not in {item["id"] for item in snapshot["installed"]}:
                        raise AssertionError("repair dropped installed release")
                    snapshot = request("uninstall", mod.STABLE)
                    if snapshot["installed"] or snapshot["defaultVersion"]:
                        raise AssertionError(f"uninstall did not clear release/default: {snapshot}")
                finally:
                    manager.destroy(manager.handle)
            finally:
                server.shutdown()
                thread.join(timeout=5)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    print("manager: helper fixture integration passed")


def check_gui_optional(nifec: Path, helper_dir: Path, work: Path, args) -> int:
    xvfb = shutil.which("xvfb-run")
    if not xvfb:
        if args.require_gui:
            print("manager: GUI runtime skipped (no isolated xvfb-run; skip 77)")
            return 77
        print("manager: GUI runtime skipped (no isolated Xvfb display available)")
        return 0
    # Isolated Xvfb smoke with local fixtures; never uses the live desktop.
    mod = load_helper_module()
    home = work / "gui-home"
    web = work / "gui-web"
    home.mkdir()
    handler = partial(SimpleHTTPRequestHandler, directory=str(web))
    env = os.environ.copy()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        mod.fixtures(web, base)
        env.update({
            "HOME": str(home), "XDG_DATA_HOME": str(home / "data"),
            "NIFE_MANAGER_API_BASE": base, "NIFE_MANAGER_RAW_BASE": base,
            "NIFE_MANAGER_NO_DESKTOP": "1", "no_proxy": "127.0.0.1",
            "GDK_BACKEND": "x11",
        })
        for key in ("NIFE_INSTALL_ROOT", "WAYLAND_DISPLAY", "WAYLAND_SOCKET",
                    "MOZ_ENABLE_WAYLAND", "APPIMAGE", "NIFE_MANAGER_ICON"):
            env.pop(key, None)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            out = work / "gui-out"
            executable = build_manager_app(nifec, helper_dir, out, "linux-x64")
            shutil.copy2(MANAGER_DIR / "app.ui.xml", out / "app.ui.xml")
            shutil.copy2(MANAGER_DIR / "app.ui.css", out / "app.ui.css")
            shutil.copy2(MANAGER_DIR / "icon.png", out / "icon.png")
            cmd = [xvfb, "-a", str(executable), str(out / "app.ui.xml"), str(out / "app.ui.css")]
            proc = subprocess.Popen(cmd, cwd=str(out), env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, start_new_session=True)
            try:
                stdout, stderr = proc.communicate(timeout=6)
                raise AssertionError(
                    f"GUI smoke exited before interaction rc={proc.returncode}\nstdout:\n{stdout}\nstderr:\n{stderr}"
                )
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    stdout, stderr = proc.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    stdout, stderr = proc.communicate(timeout=3)
            except BaseException:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)
                raise
            if "manager:" in stderr:
                raise AssertionError(f"GUI smoke reported an error under Xvfb:\n{stderr}")
            print("manager: GUI runtime launched under isolated Xvfb (stopped after smoke interval)")
        finally:
            server.shutdown()
            thread.join(timeout=5)
    return 0


def main() -> int:
    global NIFE_REPO
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nife-dir", type=Path, default=NIFE_REPO)
    parser.add_argument("--nifec", type=Path, default=NIFE_REPO / "build" / "nifec")
    parser.add_argument("--build-dir", type=Path, default=NIFE_REPO / "build")
    parser.add_argument("--helper-build-dir", type=Path, default=ROOT / "build")
    parser.add_argument("--no-windows", action="store_true", help="skip Wine execution checks")
    parser.add_argument("--windows-native-dir", type=Path, default=None,
                        help="directory with cross-built neatui.dll for Windows app compile check")
    parser.add_argument("--require-gui", action="store_true",
                        help="return 77 if an isolated Xvfb GUI check is unavailable")
    args = parser.parse_args()
    default_nife = NIFE_REPO
    if args.nife_dir:
        NIFE_REPO = args.nife_dir.expanduser().resolve()
        if args.nifec == default_nife / "build" / "nifec":
            args.nifec = NIFE_REPO / "build" / "nifec"
        if args.build_dir == default_nife / "build":
            args.build_dir = NIFE_REPO / "build"
    if not args.nifec.is_file():
        raise AssertionError(f"nifec not found: {args.nifec}")
    build_dir = args.build_dir.expanduser().resolve()
    helper_build = args.helper_build_dir.expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix="nife-neat-manager-") as tmp:
        work = Path(tmp)
        helper_dir = combine_helpers(build_dir, helper_build, work)
        check_sources()
        check_ui_assets(work)
        check_native_doc_probe(work)
        print("manager: UI markup/CSS/native doc layout checks passed")
        check_linux_build(args.nifec, helper_dir, work)
        check_windows_build(args.nifec, build_dir, args.windows_native_dir, work)
        check_core_tests(args.nifec, build_dir, work, args)
        check_host_probe(args.nifec, work)
        packaged = check_packaging(args.nifec, build_dir, helper_dir, work)
        if not (packaged / "nife-installation-manager").is_file():
            raise AssertionError("packaging check did not produce the renamed manager appdir")
        check_helper_fixtures(helper_dir / "libnifeinstall.so", work)
        gui_rc = check_gui_optional(args.nifec, helper_dir, work, args)
        if gui_rc != 0:
            return gui_rc
    print("manager: PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
