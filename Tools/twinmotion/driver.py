"""Twinmotion export without a click (Docs/PLAN_PIPELINE.md, W3): operates Twinmotion's own Datasmith exporter
unattended, then PROVES the result. Engine Python 3.11, stdlib + ctypes only.

    python Tools/twinmotion/driver.py export <file.tm> <out_dir> [--version 2026.2] [--assisted] [--unattended]
    python Tools/twinmotion/driver.py probe          # Twinmotion windows of running instances (debugging)
    python Tools/twinmotion/driver.py calibrate      # a person, Twinmotion open: record the reference crops
    python Tools/twinmotion/driver.py validate       # check every profile in profiles/
    python Tools/twinmotion/driver.py selftest       # the Win32 helpers against a window of its own (no input)

Contract for the batch runner (W4):

    from driver import export     # Tools/twinmotion on sys.path
    export(tm_path, out_dir, timeout_s=3600, log=print) -> {"ok", "udatasmith", "reason", "assisted",
                                                           "screenshots", "timings", ...}

How (spike S1, the spec): Twinmotion has no API and its windows are opaque to UI Automation, so the driver
  1. copies the .tm into a work folder (the original is never opened), refuses to start beside a running Twinmotion;
  2. launches <exe> -OpenProject="<copy>" and runs the version's STEP TABLE (profiles/<version>.json: data, not code):
     waits on the log and on Twinmotion's own top-level windows (class UnrealWindow, by title), real mouse input for
     Twinmotion's Slate UI (posted clicks are ignored), Win32 messages only for the Windows Save dialog;
  3. handles the pop-ups listed in the profile's "known_dialogs" (missing images -> OK; a message box -> failure);
  4. proves the export: progress window gone + files stable + the .udatasmith's counts against the .tm inventory.
Safety: real input only into a Twinmotion window in front, never within 2 s of the user's own input (unless
unattended), the cursor put back; only the Twinmotion it started is killed, and only once the export is proven
(or, unattended, once it failed: the next job needs the machine).
"""

from __future__ import annotations

import argparse
import json
import mmap
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                                   # the toolkit / repo: Tools/, Plugins/
for p in (str(HERE), str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"), str(ROOT / "Tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pngio  # noqa: E402

DRIVER_VERSION = "1"
SCHEMA = "webship-tm-driver/1"
PROFILES = HERE / "profiles"
ACTIONS = ("wait_log", "wait_window", "wait_gone", "wait", "maximize", "click_rel", "hover", "glide", "key",
           "save_dialog")
INPUT_ACTIONS = ("click_rel", "hover", "glide", "key")
ANCHORS = ("top_left", "top_right", "bottom_left", "bottom_right", "center")
DIALOG_ACTIONS = ("click", "fail", "ignore")
PHASES = ("open", "export")
KEYS = {"escape": 0x1B, "enter": 0x0D, "tab": 0x09, "space": 0x20, "alt": 0x12}
USER_IDLE_MS = 2000                 # no real input within 2 s of the user's own
POLL_S = 0.5
TARGET_SETTLE_S = 2.0               # for Windows to draw Twinmotion over the window that covered it
DIALOG_RETRY_S = 60                 # wait this long for a click while someone uses the PC or a window covers a pop-up
DEFAULT_VERIFY = {"box": [24, 24], "tolerance": 18.0}


class DriverError(Exception):
    """A failed step: .reason goes into the result, .ui says whether assisted mode can take over, .soft whether an
    optional step may skip it (something did not appear; a pop-up failure or a dead Twinmotion is never soft)."""

    def __init__(self, reason: str, ui: bool = True, soft: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.ui = ui
        self.soft = soft            # "not there" (window, log line): an optional step may skip it


# ------------------------------------------------------------------------------------------------ profiles

def profile_path(version: str) -> Path:
    return PROFILES / f"{version}.json"


def load_profile(version: str | None = None, path: str | Path | None = None) -> dict:
    p = Path(path) if path else profile_path(version or "")
    if not p.is_file():
        known = sorted(x.stem for x in PROFILES.glob("*.json"))
        raise DriverError(f"no driver profile for Twinmotion {version} (known: {', '.join(known)})", ui=False)
    with open(p, encoding="utf-8-sig") as f:
        prof = json.load(f)
    errors = validate_profile(prof)
    if errors:
        raise DriverError(f"profile {p.name} is invalid: " + "; ".join(errors), ui=False)
    prof["_path"] = str(p)
    return prof


def _check_at(at, where: str, errors: list) -> None:
    if not isinstance(at, dict):
        errors.append(f"{where}: 'at' must be an object")
        return
    if "fx" in at or "fy" in at:
        for k in ("fx", "fy"):
            v = at.get(k)
            if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                errors.append(f"{where}: {k} must be a fraction 0..1")
        return
    if at.get("anchor") not in ANCHORS:
        errors.append(f"{where}: anchor must be one of {ANCHORS}")
    for k in ("x", "y"):
        if not isinstance(at.get(k), (int, float)):
            errors.append(f"{where}: {k} must be a number (pixels at ref_dpi_scale from the anchor)")


def validate_profile(prof: dict) -> list[str]:
    """Everything wrong with a profile, [] when it is usable."""
    errors: list[str] = []
    if not isinstance(prof, dict):
        return ["a profile is a JSON object"]
    if prof.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    if not re.fullmatch(r"20\d\d\.\d", str(prof.get("twinmotion_version", ""))):
        errors.append("twinmotion_version must look like 2025.2")
    if not isinstance(prof.get("calibrated"), bool):
        errors.append("calibrated must be true or false")
    if not prof.get("exe_names") or not all(isinstance(n, str) and n.lower().endswith(".exe") for n in prof["exe_names"]):
        errors.append("exe_names: a list of .exe names")
    if "{tm}" not in str(prof.get("launch_args", "")):
        errors.append("launch_args must contain {tm}")
    if not isinstance(prof.get("ref_dpi_scale"), (int, float)) or prof["ref_dpi_scale"] <= 0:
        errors.append("ref_dpi_scale must be > 0")
    logs = prof.get("log") or {}
    if not isinstance(logs.get("opened"), str):
        errors.append("log.opened (regex) is required")
    for k, v in logs.items():
        if v is not None:
            try:
                re.compile(v)
            except re.error as e:
                errors.append(f"log.{k}: bad regex ({e})")
    wins = prof.get("windows") or {}
    for k in ("main",):
        if k not in wins:
            errors.append(f"windows.{k} is required")
    for k, w in wins.items():
        try:
            re.compile(w.get("title", ""))
        except (re.error, AttributeError) as e:
            errors.append(f"windows.{k}: bad title regex ({e})")
    ids = set()
    for d in prof.get("known_dialogs", []):
        did = d.get("id")
        if not did or did in ids:
            errors.append(f"known_dialogs: missing or repeated id {did!r}")
        ids.add(did)
        try:
            re.compile(d.get("title", ""))
        except re.error as e:
            errors.append(f"known_dialogs.{did}: bad title regex ({e})")
        if d.get("action") not in DIALOG_ACTIONS:
            errors.append(f"known_dialogs.{did}: action must be one of {DIALOG_ACTIONS}")
        if d.get("action") == "click":
            _check_at(d.get("at"), f"known_dialogs.{did}", errors)
        if d.get("action") == "fail" and not d.get("reason"):
            errors.append(f"known_dialogs.{did}: a failing dialog needs a reason")
    steps = prof.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append("steps: a non-empty list")
        steps = []
    sids = set()
    for i, s in enumerate(steps):
        where = f"steps[{i}] ({s.get('id', '?')})"
        if not s.get("id") or s["id"] in sids:
            errors.append(f"{where}: missing or repeated id")
        sids.add(s.get("id"))
        a = s.get("action")
        if a not in ACTIONS:
            errors.append(f"{where}: action {a!r} must be one of {ACTIONS}")
            continue
        if s.get("phase") not in PHASES:
            errors.append(f"{where}: phase must be one of {PHASES}")
        t = s.get("timeout_s")
        if t is not None and t != "rest" and (not isinstance(t, (int, float)) or t <= 0):
            errors.append(f"{where}: timeout_s must be > 0 or \"rest\"")
        if a in ("wait_window", "wait_gone", "maximize", "click_rel", "hover", "glide", "save_dialog"):
            if s.get("window") not in wins:
                errors.append(f"{where}: window must name an entry of windows")
        if a == "wait_log" and s.get("pattern") not in logs:
            errors.append(f"{where}: pattern must name an entry of log")
        if a == "wait_log" and s.get("pattern") in logs and logs[s["pattern"]] is None:
            errors.append(f"{where}: log.{s['pattern']} is null")
        if a in ("click_rel", "hover"):
            _check_at(s.get("at"), where, errors)
        if a == "glide":
            if not s.get("path"):
                errors.append(f"{where}: glide needs a path")
            for j, at in enumerate(s.get("path", [])):
                _check_at(at, f"{where}.path[{j}]", errors)
        if a == "key" and str(s.get("key", "")).lower() not in KEYS:
            errors.append(f"{where}: key must be one of {sorted(KEYS)}")
        if a == "wait" and not isinstance(s.get("seconds"), (int, float)):
            errors.append(f"{where}: wait needs seconds")
        if a == "save_dialog":
            e = s.get("edit") or {}
            if not e.get("cls"):
                errors.append(f"{where}: save_dialog needs edit.cls")
            if not isinstance(s.get("ok_id"), int):
                errors.append(f"{where}: save_dialog needs ok_id")
        for did in (s.get("on_dialog") or {}):
            if did not in ids:
                errors.append(f"{where}: on_dialog names unknown dialog {did!r}")
        v = s.get("verify")
        if v is not None and (not isinstance(v, dict) or not isinstance(v.get("crop"), str)):
            errors.append(f"{where}: verify must be {{\"crop\": \"<file>\", ...}}")
    return errors


def point(rect, at: dict, scale: float = 1.0) -> tuple[int, int]:
    """Screen point of a profile coordinate in a window rect (left, top, right, bottom).
    {"fx", "fy"}: fractions of the window size. {"anchor", "x", "y"}: pixel offsets from a corner (or the centre),
    multiplied by `scale` (window DPI scale / the profile's ref_dpi_scale): Slate draws menus at a fixed size per DPI,
    so they keep their offset from the corner when the window grows."""
    l, t, r, b = rect
    w, h = r - l, b - t
    if "fx" in at:
        return int(round(l + at["fx"] * w)), int(round(t + at["fy"] * h))
    anchor = at.get("anchor", "top_left")
    ax = {"top_left": l, "bottom_left": l, "top_right": r, "bottom_right": r, "center": l + w / 2}[anchor]
    ay = {"top_left": t, "top_right": t, "bottom_left": b, "bottom_right": b, "center": t + h / 2}[anchor]
    return int(round(ax + at["x"] * scale)), int(round(ay + at["y"] * scale))


def glide_points(start, end, step_px: float = 6) -> list[tuple[int, int]]:
    """The intermediate cursor positions from start to end (end included, start not), at most step_px apart."""
    (x0, y0), (x1, y1) = start, end
    dist = max(abs(x1 - x0), abs(y1 - y0))
    n = max(1, int(-(-dist // max(1, step_px))))
    return [(int(round(x0 + (x1 - x0) * i / n)), int(round(y0 + (y1 - y0) * i / n))) for i in range(1, n + 1)]


def match_window(spec: dict, w: dict) -> bool:
    if spec.get("cls") and w.get("cls") != spec["cls"]:
        return False
    return re.search(spec.get("title", ""), w.get("title", "")) is not None


def known_dialog(prof: dict, w: dict) -> dict | None:
    for d in prof.get("known_dialogs", []):
        if match_window(d, w):
            return d
    return None


def dialog_decision(prof: dict, w: dict, step: dict | None) -> tuple[str, str | None, dict | None]:
    """What to do with a window: ("click" | "fail" | "ignore" | "expected" | "unknown", reason, dialog).
    A step's on_dialog overrides the table: {"<id>": "<reason>"} = fail with that reason, or "click" / "ignore"."""
    for spec in (prof.get("windows") or {}).values():
        if match_window(spec, w):
            return "expected", None, None
    d = known_dialog(prof, w)
    if d is None:
        return "unknown", None, None
    over = ((step or {}).get("on_dialog") or {}).get(d["id"])
    if over in ("click", "ignore"):
        return over, None, d
    if isinstance(over, str):
        return "fail", over, d
    return d["action"], d.get("reason"), d


def version_tuple(v) -> tuple:
    m = re.search(r"(20\d\d)\.(\d)", str(v or ""))
    return (int(m.group(1)), int(m.group(2))) if m else ()


# ------------------------------------------------------------------------------------------------ the proof

COUNT_TAGS = {"ActorMesh": "actor_meshes", "StaticMesh": "static_meshes", "Actor": "actors", "Camera": "cameras",
              "MaterialInstance": "materials", "Texture": "textures"}
LIGHT_TAGS = {"Light", "PointLight", "SpotLight", "DirectionalLight", "AreaLight", "LightmassPortal", "SkyLight"}
INV_LIGHTS = ("spot_light", "area_light")
INV_GEOMETRY = ("object", "plant", "tree", "people_posed", "tree_growth")
INV_MATERIALS = ("material_standard", "material_foliage", "material_glass", "material_emissive", "material_car_paint",
                 "material_fabric")


def export_counts(udatasmith: str | Path) -> dict:
    """The element counts the spike compared with the hand-made export (ActorMesh, StaticMesh, Actor, Light, Camera,
    MaterialInstance, Texture) + the asset files under <stem>_Assets."""
    import xml.etree.ElementTree as ET
    path = Path(udatasmith)
    counts = {v: 0 for v in COUNT_TAGS.values()}
    counts["lights"] = 0
    for _ev, el in ET.iterparse(path, events=("end",)):
        if el.tag in COUNT_TAGS:
            counts[COUNT_TAGS[el.tag]] += 1
        elif el.tag in LIGHT_TAGS:
            counts["lights"] += 1
    assets = path.parent / f"{path.stem}_Assets"
    counts["asset_files"] = sum(len(f) for _r, _d, f in os.walk(assets)) if assets.is_dir() else 0
    return counts


def prove(udatasmith: str | Path, inventory: dict | None = None, reference: dict | None = None,
          light_tol: int = 1) -> dict:
    """Is this export the scene? {"ok", "reason", "counts", "checks": [{"name", "ok", "severity", "detail"}]}.
    - check.check parses it (status fail = missing files, no Content/Twinmotion... -> FAIL);
    - against the .tm inventory (tmfile.inventory): geometry and materials present when the .tm has some; no light
      lost (Serre: 12 spot + 2 area in the .tm = 14 lights exported; more is a warning: light classes not yet named);
      an inventory read without Oodle (compressed objects undecoded) only warns;
    - against a reference (counts of an earlier proven export of the same .tm): equal, key by key."""
    from webship import check as wcheck
    checks: list[dict] = []

    def add(name, ok, detail, severity="fail"):
        checks.append({"name": name, "ok": bool(ok), "severity": severity if not ok else "info", "detail": detail})

    try:
        counts = export_counts(udatasmith)
        facts = wcheck.check(udatasmith, tm_inventory=inventory)
    except Exception as e:  # noqa: BLE001 - an unreadable export is a failed proof, not a crash
        return {"ok": False, "reason": f"the export does not parse: {type(e).__name__}: {e}", "counts": {},
                "checks": []}
    fails = [i["message"] for i in facts["issues"] if i["severity"] == "fail"]
    add("check", not fails, "; ".join(fails) or f"check status {facts['status']}")
    add("not empty", counts["static_meshes"] > 0 and counts["actor_meshes"] > 0,
        f"{counts['static_meshes']} meshes, {counts['actor_meshes']} placed")
    if inventory:
        kinds = inventory.get("kinds") or {}
        sev = "fail" if inventory.get("oodle", True) and not inventory.get("compressed_undecoded") else "warn"
        geo = sum(kinds.get(k, 0) for k in INV_GEOMETRY)
        if geo:
            add("geometry vs .tm", counts["actor_meshes"] > 0, f".tm {geo} objects, export {counts['actor_meshes']} placed", sev)
        mats = sum(kinds.get(k, 0) for k in INV_MATERIALS)
        if mats:
            add("materials vs .tm", counts["materials"] > 0, f".tm {mats} materials, export {counts['materials']}", sev)
        lights = sum(kinds.get(k, 0) for k in INV_LIGHTS)
        add("lights vs .tm", counts["lights"] >= lights - light_tol,
            f".tm {lights} lights (spot + area), export {counts['lights']}", sev)
        if counts["lights"] > lights + light_tol:
            add("lights over .tm", False, f"export {counts['lights']} lights, .tm names {lights}: light classes the "
                "inventory does not name yet", "warn")
    if reference:
        for k, v in sorted(reference.items()):
            if k in counts:
                add(f"reference {k}", counts[k] == v, f"export {counts[k]}, reference {v}")
    bad = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    reason = "; ".join(f"{c['name']}: {c['detail']}" for c in bad) if bad else \
        f"proven: {counts['actor_meshes']} actor meshes, {counts['static_meshes']} meshes, {counts['lights']} lights, " \
        f"{counts['materials']} materials, {counts['textures']} textures, {counts['asset_files']} asset files"
    return {"ok": not bad, "reason": reason, "counts": counts, "checks": checks, "check_status": facts["status"]}


def load_reference(path: str | Path | None) -> dict | None:
    """Reference counts: a JSON {"actor_meshes": 944, ...} (or a driver.json holding "counts"), or a .udatasmith."""
    if not path:
        return None
    p = Path(path)
    if p.suffix.lower() == ".udatasmith":
        return export_counts(p)
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    return data.get("counts", data) if isinstance(data, dict) else None


def export_signature(out_dir: Path, skip=("_driver",)) -> tuple[int, int]:
    """(files, bytes) of the export folder without the driver's own screenshots folder (tm_intake.folder_signature,
    the same tolerance for Twinmotion's vanishing scratch folders)."""
    try:
        from tm_intake import folder_signature
    except Exception:  # noqa: BLE001 - tm_intake needs the plugin's Python: same walk, local copy
        def folder_signature(folder):
            count = size = 0
            for root, _d, names in os.walk(folder):
                for n in names:
                    try:
                        size += os.stat(os.path.join(root, n)).st_size
                        count += 1
                    except OSError:
                        pass
            return count, size
    count = size = 0
    try:
        entries = list(os.scandir(out_dir))
    except OSError:
        return 0, 0
    for e in entries:
        if e.name in skip:
            continue
        try:
            if e.is_dir():
                c, s = folder_signature(Path(e.path))
                count, size = count + c, size + s
            else:
                size += e.stat().st_size
                count += 1
        except OSError:
            pass
    return count, size


# ------------------------------------------------------------------------------------------------ the run

class Run:
    """One export: the backend, the profile, the state shared by the steps."""

    def __init__(self, be, prof: dict, out_dir: Path, log, unattended: bool, assisted: bool = False,
                 deadline: float | None = None):
        self.be, self.prof, self.out_dir, self._log = be, prof, Path(out_dir), log
        self.shots_dir = self.out_dir / "_driver"
        self.unattended, self.assisted = unattended, assisted
        self.pids: list[int] = []
        self.launched_pid: int | None = None
        self.launch_time = be.now()
        self.deadline = deadline if deadline is not None else be.now() + 3600
        self.tm_copy: Path | None = None
        self.export_file: Path | None = None
        self.screenshots: list[str] = []
        self.timings: dict = {}
        self.events: list[dict] = []
        self.verified: dict = {}
        self.dialog_counts: dict = {}
        self.seen_unknown: set = set()
        self.last_injected_ms: int | None = None
        self.saved_cursor = None
        self.expected_cursor = None
        self.shot_n = 0
        self.last_pid_scan = 0.0
        self.export_clicked_at: float | None = None
        self.log_path = None

    # -- logging and pictures
    def say(self, msg: str) -> None:
        self._log(msg)

    def event(self, kind: str, **kw) -> None:
        self.events.append({"t": round(self.be.now() - self.launch_time, 2), "kind": kind, **kw})

    def shot(self, label: str, rect=None) -> str | None:
        """A PNG of rect (default: the main window, else every Twinmotion window's bounding box) into _driver/."""
        try:
            if rect is None:
                rect = self._main_rect()
            if rect is None:
                return None
            img = self.be.grab(rect)
            if not img or not img[0]:
                return None
            self.shots_dir.mkdir(parents=True, exist_ok=True)
            self.shot_n += 1
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", label)[:60]
            path = self.shots_dir / f"{self.shot_n:03d}_{safe}.png"
            pngio.write(path, *img)
            self.screenshots.append(str(path))
            return str(path)
        except Exception as e:  # noqa: BLE001 - a picture never fails a step
            self.say(f"  (screenshot {label} failed: {type(e).__name__}: {e})")
            return None

    def _main_rect(self):
        wins = self.tm_windows()
        if not wins:
            return None
        main = self.find_now("main", wins)
        if main:
            return main["rect"]
        xs = [w["rect"] for w in wins]
        return min(r[0] for r in xs), min(r[1] for r in xs), max(r[2] for r in xs), max(r[3] for r in xs)

    # -- windows
    def tm_windows(self) -> list[dict]:
        if self.be.now() - self.last_pid_scan > 10 or not self.pids:
            # every Twinmotion is ours: the driver refused to start beside another (or was told to attach to it)
            found = self.be.running_pids(self.prof["exe_names"])
            self.pids = sorted(set(self.pids) | set(found) | ({self.launched_pid} if self.launched_pid else set()))
            self.last_pid_scan = self.be.now()
        return self.be.windows(self.pids)

    def find_now(self, key: str, wins=None) -> dict | None:
        spec = self.prof["windows"][key]
        hits = [w for w in (wins if wins is not None else self.tm_windows()) if match_window(spec, w)]
        if not hits:
            return None
        return max(hits, key=lambda w: (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1]))

    def alive(self) -> bool:
        return any(self.be.alive(p) for p in self.pids or ([self.launched_pid] if self.launched_pid else []))

    def remaining(self) -> float:
        return self.deadline - self.be.now()

    # -- waiting, with the pop-ups handled on every turn
    def poll(self, step: dict | None) -> None:
        if (self.pids or self.launched_pid) and not self.alive():
            raise DriverError("Twinmotion exited (crash, licence sign-in closed, or killed)", ui=False)
        for w in self.tm_windows():
            what, reason, d = dialog_decision(self.prof, w, step)
            if what == "expected" or what == "ignore":
                continue
            if what == "unknown":
                key = (w["hwnd"], w["title"])
                if w["title"] and key not in self.seen_unknown:
                    self.seen_unknown.add(key)
                    self.say(f"  unknown Twinmotion window: {w['title']!r} ({w['cls']}); left alone")
                    self.event("unknown_window", title=w["title"], cls=w["cls"])
                    self.shot(f"unknown_{w['title']}", w["rect"])
                continue
            if what == "fail":
                self.shot(f"dialog_{d['id']}", w["rect"])
                raise DriverError(reason or f"Twinmotion showed {w['title']!r}")
            if what == "click":
                if self.assisted:
                    continue                        # the operator answers pop-ups in assisted mode
                self.answer_dialog(w, d)

    def answer_dialog(self, w: dict, d: dict) -> None:
        n = self.dialog_counts.get(d["id"], 0) + 1
        self.dialog_counts[d["id"]] = n
        if n > d.get("max_times", 5):
            raise DriverError(f"{d['id']}: shown more than {d.get('max_times', 5)} times")
        self.say(f"  pop-up {w['title']!r}: clicking its button ({n})")
        self.event("dialog", id=d["id"], n=n)
        scale = self.be.dpi_scale(w["hwnd"]) / self.prof["ref_dpi_scale"]
        x, y = point(w["rect"], d["at"], scale)
        self.shot(f"dialog_{d['id']}_before", w["rect"])
        # a pop-up while the scene loads: nothing else is under way, so someone at the PC (or a window in front) is worth
        # waiting for, and the person may press the button too
        end = self.be.now() + min(DIALOG_RETRY_S, max(0.0, self.remaining()))
        waiting = False
        while True:
            try:
                self.real_click(w["hwnd"], x, y)
                break
            except DriverError as e:
                if self.be.now() >= end:
                    raise
                if not waiting:
                    waiting = True
                    self.say(f"  not clicked yet ({e.reason}): trying again for {DIALOG_RETRY_S} s")
            self.be.sleep(1.0)
            self.expected_cursor = None             # the mouse may have moved since: only input in the last 2 s counts now
            if not self.be.exists(w["hwnd"]):
                self.say("  the pop-up was closed by someone else")
                return
            x, y = point(self.be.rect(w["hwnd"]), d["at"], scale)
        t_end = self.be.now() + d.get("gone_timeout_s", 15)
        while self.be.now() < t_end:
            if not self.be.exists(w["hwnd"]):
                return
            self.be.sleep(POLL_S)
        self.shot(f"dialog_{d['id']}_stuck", w["rect"])
        raise DriverError(f"{d['id']}: the pop-up stayed open after the click")

    def wait_until(self, cond, timeout: float, step: dict | None, interval: float = POLL_S) -> bool:
        """cond() until true (True) or the timeout, capped by the overall deadline (False); pop-ups handled each turn."""
        end = self.be.now() + min(timeout, max(0.0, self.remaining()))
        while True:
            self.poll(step)
            if cond():
                return True
            if self.be.now() >= end:
                return False
            self.be.sleep(min(interval, max(0.01, end - self.be.now())))

    # -- real input, with the safety checks
    def check_user_idle(self) -> None:
        if self.unattended:
            return
        last = self.be.last_input_ms()
        now = self.be.tick_ms()
        ours = self.last_injected_ms
        # our own SendInput / SetCursorPos count as input too: only input after ours is the user's
        if (ours is None or last > ours + 150) and now - last < USER_IDLE_MS:
            raise DriverError("the user is using the mouse or keyboard (input in the last 2 s): nothing clicked")
        if self.expected_cursor is not None and tuple(self.be.cursor()) != tuple(self.expected_cursor):
            raise DriverError("the mouse moved since the driver's last action (someone is at the PC): nothing clicked")

    def wait_user_idle(self) -> None:
        """Before a click with no menu open yet: someone at the PC is waited for, not a reason to give up."""
        end = self.be.now() + min(DIALOG_RETRY_S, max(0.0, self.remaining()))
        waiting = False
        while True:
            try:
                return self.check_user_idle()
            except DriverError:
                if self.be.now() >= end:
                    raise
            if not waiting:
                waiting = True
                self.say("  someone is using the mouse or keyboard: waiting for 2 quiet seconds (leave them alone, please)")
            self.be.sleep(POLL_S)
            self.expected_cursor = None             # it moved: only input in the last 2 s counts from here

    def ensure_front(self, hwnd: int) -> None:
        if not self.be.set_foreground(hwnd):
            fg = self.be.foreground()
            if self.be.window_pid(fg) not in self.pids:
                raise DriverError("Twinmotion could not be brought to the front (another window keeps the focus)")

    def check_target(self, x: int, y: int) -> None:
        # Windows reports the new foreground window before the one that covered it is redrawn behind it: give it a moment
        end = self.be.now() + TARGET_SETTLE_S
        while True:
            root = self.be.root_at(x, y)
            if not root or self.be.window_pid(root) in self.pids:
                return
            if self.be.now() >= end:
                raise DriverError(f"the point ({x},{y}) is not on a Twinmotion window: nothing clicked")
            self.be.sleep(0.1)

    def before_input(self, hwnd: int, x: int, y: int) -> None:
        self.check_user_idle()
        if self.saved_cursor is None:
            self.saved_cursor = self.be.cursor()
        self.ensure_front(hwnd)
        self.check_target(x, y)
        self.check_user_idle()                      # check_target may have waited: still nobody at the PC?

    def after_input(self) -> None:
        self.last_injected_ms = self.be.tick_ms()
        self.expected_cursor = self.be.cursor()

    def real_click(self, hwnd: int, x: int, y: int) -> None:
        self.before_input(hwnd, x, y)
        self.be.move(x, y)
        self.be.sleep(0.15)
        self.be.click()
        self.after_input()
        self.event("click", x=x, y=y)

    def restore_cursor(self) -> None:
        self.expected_cursor = None
        if self.saved_cursor is not None:
            try:
                self.be.move(*self.saved_cursor)
            except Exception:  # noqa: BLE001
                pass
            self.saved_cursor = None

    # -- reference crops
    def verify(self, step: dict, rect, x: int, y: int, scale: float) -> str:
        """"ok" | "mismatch" | "unverified" (no reference crop in the profile)."""
        v = step.get("verify")
        if not v:
            return "unverified"
        ref_path = Path(self.prof["_path"]).parent / v["crop"]
        if not ref_path.is_file():
            return "unverified"
        rw, rh, ref = pngio.read(ref_path)
        bw, bh = v.get("box", [rw, rh])
        s = scale / v.get("scale", 1.0) if v.get("scale") else 1.0
        w, h = max(1, int(round(bw * s))), max(1, int(round(bh * s)))
        img = self.be.grab((x - w // 2, y - h // 2, x - w // 2 + w, y - h // 2 + h))
        if not img:
            return "mismatch"
        gw, gh, got = img
        if (gw, gh) != (rw, rh):
            got = resize_nearest(gw, gh, got, rw, rh)
        diff = pngio.mean_abs_diff(got, ref)
        ok = diff <= v.get("tolerance", DEFAULT_VERIFY["tolerance"])
        self.event("verify", step=step["id"], diff=round(diff, 1), ok=ok)
        return "ok" if ok else "mismatch"


def resize_nearest(w: int, h: int, rgb: bytes, nw: int, nh: int) -> bytes:
    out = bytearray()
    for y in range(nh):
        sy = min(h - 1, y * h // nh)
        row = rgb[sy * w * 3:(sy + 1) * w * 3]
        for x in range(nw):
            sx = min(w - 1, x * w // nw) * 3
            out += row[sx:sx + 3]
    return bytes(out)


# ------------------------------------------------------------------------------------------------ the steps

def _timeout(run: Run, step: dict, default: float) -> float:
    t = step.get("timeout_s", default)
    return max(0.0, run.remaining()) if t == "rest" else float(t)


def _window_or_fail(run: Run, step: dict, timeout: float = 10) -> dict:
    found = {}

    def look():
        found["w"] = run.find_now(step["window"])
        return found["w"] is not None

    if not run.wait_until(look, timeout, step):
        raise DriverError(f"{step['id']}: window '{step['window']}' not found", soft=True)
    return found["w"]


def _scale(run: Run, w: dict) -> float:
    return run.be.dpi_scale(w["hwnd"]) / run.prof["ref_dpi_scale"]


def _same_path(a, b) -> bool:
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except (OSError, ValueError):
        return os.path.normcase(str(a)) == os.path.normcase(str(b))


def step_wait_log(run: Run, step: dict) -> str:
    rx = re.compile(run.prof["log"][step["pattern"]])
    hit = {}

    def look():
        text = run.be.read_log(run.log_path, run.launch_time) if run.log_path else ""
        ms = list(rx.finditer(text))
        if ms:
            hit["m"] = ms[-1]
            return True
        return False

    if not run.wait_until(look, _timeout(run, step, 600), step, interval=1.0):
        if step["pattern"] == "opened":
            raise DriverError("the project did not open (no 'opened' line in Twinmotion's log): Epic sign-in screen, "
                              "a newer-format file, or a dialog the driver does not know (see the screenshots)", ui=False)
        raise DriverError(f"{step['id']}: no '{step['pattern']}' line in Twinmotion's log", soft=True)
    m = hit["m"]
    if "path" in m.groupdict() and run.tm_copy is not None and not _same_path(m.group("path"), run.tm_copy):
        raise DriverError(f"Twinmotion opened another project ({Path(m.group('path')).name}), not the copy", ui=False)
    return "seen"


def step_wait_window(run: Run, step: dict) -> str:
    _window_or_fail(run, step, _timeout(run, step, 60))
    return "seen"


def step_wait_gone(run: Run, step: dict) -> str:
    settle = float(step.get("settle_s", 2))
    state = {"since": None}

    def gone():
        if run.find_now(step["window"]) is not None:
            state["since"] = None
            return False
        if state["since"] is None:
            state["since"] = run.be.now()
        return run.be.now() - state["since"] >= settle

    if not run.wait_until(gone, _timeout(run, step, 600), step):
        raise DriverError(f"{step['id']}: window '{step['window']}' still there after the timeout", soft=True)
    return "gone"


def step_wait(run: Run, step: dict) -> str:
    end = run.be.now() + float(step["seconds"])
    run.wait_until(lambda: run.be.now() >= end, float(step["seconds"]) + 1, step)
    return "waited"


def step_maximize(run: Run, step: dict) -> str:
    w = _window_or_fail(run, step)
    run.be.maximize(w["hwnd"])                # a window message: no input
    run.be.sleep(float(step.get("wait_s", 1)))
    return "maximised"


def _aim(run: Run, step: dict, at: dict) -> tuple[dict, int, int, float]:
    w = _window_or_fail(run, step)
    rect = run.be.rect(w["hwnd"]) if run.be.exists(w["hwnd"]) else w["rect"]
    scale = _scale(run, w)
    x, y = point(rect, at, scale)
    return w, x, y, scale


def _verified(run: Run, step: dict, w: dict, x: int, y: int, scale: float) -> str:
    """Wait for the reference crop to match (the UI may still be animating); "skip" for an optional step whose
    target is not there; DriverError for a required one."""
    if step.get("verify") and run.be.foreground() != w["hwnd"]:
        run.check_user_idle()
        run.ensure_front(w["hwnd"])                  # the crop is read off the screen: Twinmotion must be on it
        run.be.sleep(POLL_S)
    end = run.be.now() + float(step.get("verify_timeout_s", 5))
    while True:
        res = run.verify(step, w["rect"], x, y, scale)
        if res != "mismatch":
            run.verified[step["id"]] = res
            if res == "unverified":
                run.say(f"  {step['id']}: unverified (no reference crop in the profile)")
            return res
        if run.be.now() >= end:
            run.verified[step["id"]] = "mismatch"
            if step.get("optional"):
                return "skip"
            run.shot(f"{step['id']}_mismatch")
            raise DriverError(f"{step['id']}: the screen around ({x},{y}) does not look like the reference: "
                              "Twinmotion's UI moved (other version, scaling, layout): run calibrate")
        run.poll(step)
        run.be.sleep(POLL_S)


def step_click_rel(run: Run, step: dict, click: bool = True) -> str:
    if click:                                        # a hover follows an open menu: that one can't wait
        run.wait_user_idle()
    w, x, y, scale = _aim(run, step, step["at"])
    if _verified(run, step, w, x, y, scale) == "skip":
        return "skipped (target not there)"
    run.before_input(w["hwnd"], x, y)
    run.be.move(x, y)
    run.be.sleep(0.15)
    if click:
        run.be.click()
    run.after_input()
    run.event("click" if click else "hover", step=step["id"], x=x, y=y)
    run.be.sleep(step.get("dwell_ms", 300) / 1000)
    return f"{'clicked' if click else 'hovered'} ({x},{y})"


def step_hover(run: Run, step: dict) -> str:
    return step_click_rel(run, step, click=False)


def step_glide(run: Run, step: dict) -> str:
    w = _window_or_fail(run, step)
    scale = _scale(run, w)
    targets = [point(w["rect"], at, scale) for at in step["path"]]
    x, y = targets[-1]
    if _verified(run, step, w, x, y, scale) == "skip":
        return "skipped (target not there)"
    run.before_input(w["hwnd"], *targets[0])
    pos = run.be.cursor()
    for tx, ty in targets:
        for px, py in glide_points(pos, (tx, ty), step.get("step_px", 6)):
            run.check_target(px, py)
            run.be.move(px, py)
            run.be.sleep(step.get("step_ms", 12) / 1000)
        pos = (tx, ty)
    if step.get("click"):
        run.be.sleep(0.1)
        run.be.click()
    run.after_input()
    run.event("glide", step=step["id"], to=[x, y], click=bool(step.get("click")))
    run.be.sleep(step.get("dwell_ms", 300) / 1000)
    return f"glided to ({x},{y})" + (" and clicked" if step.get("click") else "")


def step_key(run: Run, step: dict) -> str:
    w = run.find_now("main")
    if not w:
        raise DriverError(f"{step['id']}: no Twinmotion main window")
    cx, cy = point(w["rect"], {"fx": 0.5, "fy": 0.5})
    run.before_input(w["hwnd"], cx, cy)
    run.be.key(KEYS[step["key"].lower()])
    run.after_input()
    run.event("key", step=step["id"], key=step["key"])
    run.be.sleep(step.get("dwell_ms", 300) / 1000)
    return f"key {step['key']}"


def step_save_dialog(run: Run, step: dict) -> str:
    """The Windows Save dialog: messages only (works without focus, no mouse)."""
    w = _window_or_fail(run, step, _timeout(run, step, 60))
    e = step["edit"]
    edit = run.be.find_child(w["hwnd"], e["cls"], e.get("parent_cls"), e.get("ctrl_id"))
    if not edit:
        run.shot("save_dialog_no_edit", w["rect"])
        raise DriverError("the Save dialog has no file-name box the driver knows (Edit in ComboBox, id 1001)")
    target = str(run.export_file)
    if not run.be.set_text(edit, target) or run.be.get_text(edit) != target:
        raise DriverError("could not type the file name into the Save dialog")
    run.shot("save_dialog_filled", w["rect"])
    run.export_clicked_at = run.be.now()
    run.be.command(w["hwnd"], step["ok_id"])
    run.event("save", file=target)
    end_t = float(step.get("gone_timeout_s", 30))
    if not run.wait_until(lambda: not run.be.exists(w["hwnd"]), end_t, step):
        run.shot("save_dialog_stuck", run.be.rect(w["hwnd"]))
        raise DriverError("the Save dialog stayed open (a confirmation or an error inside it: see the screenshot)")
    return f"saved as {Path(target).name}"


STEP_FUNCS = {"wait_log": step_wait_log, "wait_window": step_wait_window, "wait_gone": step_wait_gone,
              "wait": step_wait, "maximize": step_maximize, "click_rel": step_click_rel, "hover": step_hover,
              "glide": step_glide, "key": step_key, "save_dialog": step_save_dialog}


def run_steps(run: Run, phases=PHASES, only_waits: bool = False) -> None:
    """The profile's steps of these phases, in order. only_waits: the non-input steps (assisted mode)."""
    for step in run.prof["steps"]:
        if step["phase"] not in phases:
            continue
        if only_waits and (step["action"] in INPUT_ACTIONS or step["action"] in ("save_dialog", "maximize")):
            continue
        t0 = run.be.now()
        run.say(f"step {step['id']} ({step['action']})")
        if step["action"] in INPUT_ACTIONS:
            run.shot(f"{step['id']}_before")
        try:
            what = STEP_FUNCS[step["action"]](run, step)
        except DriverError as e:
            if step.get("optional") and e.soft and step["action"] not in INPUT_ACTIONS:
                run.say(f"  {step['id']}: optional, skipped ({e.reason})")
                run.timings[step["id"]] = round(run.be.now() - t0, 2)
                run.event("step", id=step["id"], result="skipped")
                continue
            run.timings[step["id"]] = round(run.be.now() - t0, 2)
            run.event("step", id=step["id"], result="failed", reason=e.reason)
            raise
        if step["action"] in INPUT_ACTIONS:
            run.shot(f"{step['id']}_after")
        run.timings[step["id"]] = round(run.be.now() - t0, 2)
        run.event("step", id=step["id"], result=what)
        run.say(f"  {what}")


# ------------------------------------------------------------------------------------------------ completion

def wait_for_files(run: Run, name: str, since: float, timeout: float, settle_s: float = 15) -> Path:
    """<out>/<name>.udatasmith written after `since`, the progress window gone, the folder unchanged for settle_s."""
    f = run.out_dir / f"{name}.udatasmith"
    state = {"sig": None, "since": None}

    def done():
        try:
            if not f.is_file() or f.stat().st_mtime < since - 5:
                return False
        except OSError:
            return False
        if "export_progress" in run.prof["windows"] and run.find_now("export_progress") is not None:
            state["since"] = None
            return False
        sig = export_signature(run.out_dir)
        if sig != state["sig"]:
            state["sig"], state["since"] = sig, run.be.now()
            return False
        return run.be.now() - state["since"] >= settle_s

    if not run.wait_until(done, timeout, None, interval=1.0):
        raise DriverError(f"no finished export {f.name} in the out folder after {int(timeout // 60)} min", ui=False)
    sig = state["sig"]
    run.say(f"export files stable: {sig[0]} files, {sig[1] / 2**20:.0f} MB")
    return f


def _finish_proof(run: Run, udatasmith: Path, inventory, reference) -> dict:
    t0 = run.be.now()
    pr = prove(udatasmith, inventory, reference)
    run.timings["proof"] = round(run.be.now() - t0, 2)
    for c in pr["checks"]:
        run.say(f"  proof {'ok  ' if c['ok'] else c['severity'].upper() + ' '} {c['name']}: {c['detail']}")
    return pr


# ------------------------------------------------------------------------------------------------ export()

def _settings() -> dict:
    try:
        from webship import machine
        return machine.load()
    except ImportError:
        return {}


def install_version(exe: str | Path) -> str:
    """The version of the Twinmotion this exe belongs to: the install's own version file, else its path. The Launcher
    updates an install in place, so the folder Twinmotion2026.2 can hold 2027.1 (AN-5090-1, 2026-12-22)."""
    parents = Path(exe).parents                          # <folder>/Twinmotion/Binaries/Win64/<exe>
    if len(parents) > 3:
        try:
            from webship import machine_report
            v = machine_report.twinmotion_folder_version(parents[3])
            if v:
                return v
        except ImportError:
            pass
    return str(exe)


def find_exe(settings: dict) -> str:
    if settings.get("twinmotion_exe"):
        return settings["twinmotion_exe"]
    from webship import tmfile
    return tmfile.twinmotion_command()[0]


def export(tm_path: str, out_dir: str, timeout_s: int = 3600, log=print, *, version: str | None = None,
           assisted: bool = False, fallback_assisted: bool = False, unattended: bool | None = None,
           attach: bool = False, reference: str | dict | None = None, backend=None, profile: dict | None = None,
           exe: str | None = None, work_root: str | None = None, inventory: dict | None | bool = True) -> dict:
    """Export a .tm to <out_dir>/<name>.udatasmith with Twinmotion's own exporter, proven. Never raises.

    version: the profile (default machine.json twinmotion_version). assisted: open the copy and let a person click
    (the driver still fills the Save dialog). fallback_assisted: switch to assisted when a UI step fails (attended
    runs only). unattended: no user-activity guard, kill Twinmotion on failure (default: machine.json role buildnode).
    attach: use the running Twinmotion and the project open in it (no copy, no launch, never killed).
    reference: counts of an earlier proven export (dict, JSON file or .udatasmith) that must match exactly.
    inventory: True = read the .tm with tmfile.inventory, a dict = that inventory, None/False = none.
    backend / profile / exe: injected by the tests (the fake desktop)."""
    t_start = time.time()
    result = {"ok": False, "udatasmith": None, "reason": "", "assisted": bool(assisted), "screenshots": [],
              "timings": {}, "driver": DRIVER_VERSION, "version": version, "profile_calibrated": None,
              "verified": {}, "counts": {}, "proof": None, "events": []}
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "_driver").mkdir(exist_ok=True)
    log_file = out / "_driver" / "driver.log"

    def say(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        log(msg)

    run = None
    work = None
    killed_ok = True
    try:
        settings = _settings() if (version is None or unattended is None or (exe is None and backend is None)) else {}
        version = version or settings.get("twinmotion_version") or "2026.2"
        result["version"] = version
        if unattended is None:
            unattended = settings.get("role") == "buildnode"
        prof = profile if profile is not None else load_profile(version)
        if profile is not None:
            errs = validate_profile(prof)
            if errs:
                raise DriverError("profile invalid: " + "; ".join(errs), ui=False)
            prof.setdefault("_path", str(PROFILES / f"{prof['twinmotion_version']}.json"))
        result["profile_calibrated"] = prof["calibrated"]
        if not prof["calibrated"]:
            say(f"WARNING: the Twinmotion {version} profile is NOT calibrated (positions copied from another version): "
                "steps without a reference crop click blind")
        if backend is None:
            from winbackend import WinBackend
            backend = WinBackend()
        be = backend
        name = _project_name(tm_path)
        run = Run(be, prof, out, say, unattended=bool(unattended), assisted=bool(assisted),
                  deadline=be.now() + timeout_s)
        run.export_file = out / f"{name}.udatasmith"
        run.log_path = _log_path()

        # -- preflight: never touch an existing export, never open a newer-format file, never run beside another TM
        tm = Path(tm_path)
        if not attach and not tm.is_file():
            raise DriverError(f"no such .tm file: {tm.name}", ui=False)
        if run.export_file.exists():
            raise DriverError(f"the out folder already holds {run.export_file.name}: give an empty folder", ui=False)
        (out / "Content").mkdir(exist_ok=True)           # the 'root folder of your Unreal Engine project' rule (S1)
        tm_ver = _tm_version(tm) if tm.is_file() else None
        if tm_ver and version_tuple(tm_ver) and version_tuple(tm_ver) > version_tuple(version):
            raise DriverError(f"the .tm was saved by Twinmotion {tm_ver}, newer than the driver's {version}", ui=False)
        if exe is None:
            exe = find_exe(settings)
        exe_ver = version_tuple(install_version(exe))
        if exe_ver and exe_ver != version_tuple(version):
            raise DriverError(f"Twinmotion found is {exe_ver[0]}.{exe_ver[1]} ({exe}), the profile is "
                              f"{version}: pin machine.json twinmotion_exe / twinmotion_version to one version", ui=False)
        inv = None
        if inventory is True and tm.is_file():
            try:
                from webship import tmfile
                inv = tmfile.inventory(tm)
            except Exception as e:  # noqa: BLE001 - the proof then has the export's own checks only
                say(f"  .tm inventory not read ({type(e).__name__}): proof without the .tm comparison")
        elif isinstance(inventory, dict):
            inv = inventory
        ref = load_reference(reference) if isinstance(reference, (str, Path)) else reference

        running = be.running_pids(prof["exe_names"])
        if running and not attach:
            raise DriverError(f"Twinmotion is already running (pid {', '.join(map(str, running))}): close it, or "
                              "pass attach to use it", ui=False)
        if attach and not running:
            raise DriverError("attach: no Twinmotion is running", ui=False)

        # -- the work copy, the launch
        if attach:
            run.pids = running
            run.launch_time = 0.0
            say(f"attached to Twinmotion pid {running} (its open project is exported; it is never killed)")
        else:
            t0 = be.now()
            work = Path(tempfile.mkdtemp(prefix="webship-tm-", dir=work_root))
            free = shutil.disk_usage(work).free
            if free < tm.stat().st_size * 1.5:
                raise DriverError("not enough free space for the work copy of the .tm", ui=False)
            run.tm_copy = work / tm.name
            shutil.copy2(tm, run.tm_copy)
            result["timings"]["copy"] = round(be.now() - t0, 2)
            say(f"work copy: {run.tm_copy} ({tm.stat().st_size / 2**20:.0f} MB)")
            n = copy_project_files(tm, work)
            if n:
                say(f"  with {n} image(s) the scene keeps next to its .tm")
            cmd = f'"{exe}" ' + prof["launch_args"].replace("{tm}", str(run.tm_copy))
            run.launch_time = be.now()
            run.launched_pid = be.launch(cmd)
            run.pids = [run.launched_pid]
            say(f"launched Twinmotion {version}, pid {run.launched_pid}")
            run.event("launch", pid=run.launched_pid)

        if assisted:
            udatasmith = _assisted(run, name, attach)
        else:
            try:
                t0 = be.now()
                if not attach:
                    run_steps(run, ("open",))
                    result["timings"]["open"] = round(be.now() - t0, 2)
                t1 = be.now()
                run_steps(run, ("export",))
                result["timings"]["ui_and_export"] = round(be.now() - t1, 2)
                run.restore_cursor()
                udatasmith = wait_for_files(run, name, run.export_clicked_at or t1, max(60.0, run.remaining()))
            except DriverError as e:
                run.restore_cursor()
                if not (fallback_assisted and e.ui and not unattended):
                    raise
                say(f"automatic export failed ({e.reason}): ASSISTED mode, a person finishes it")
                run.shot("fallback")
                run.assisted = True
                result["assisted"] = True
                result["fallback_reason"] = e.reason
                udatasmith = _assisted(run, name, attach=True)

        result["udatasmith"] = str(udatasmith)
        pr = _finish_proof(run, udatasmith, inv, ref)
        result["proof"] = pr
        result["counts"] = pr["counts"]
        result["ok"] = pr["ok"]
        result["reason"] = pr["reason"]
        if not pr["ok"]:
            run.shot("proof_failed")
    except DriverError as e:
        result["reason"] = e.reason
        if run:
            run.shot("failed")
    except Exception as e:  # noqa: BLE001 - the contract: never raise
        result["reason"] = f"driver error: {type(e).__name__}: {e}"
        say(traceback.format_exc())
        if run:
            run.shot("failed")
    finally:
        if run:
            run.restore_cursor()
            result["screenshots"] = run.screenshots
            result["timings"].update(run.timings)
            result["verified"] = run.verified
            result["events"] = run.events
            killed_ok = _end_twinmotion(run, result["ok"], say)
        if work and killed_ok:
            shutil.rmtree(work, ignore_errors=True)
        elif work:
            say(f"work copy kept (Twinmotion still has it open): {work}")
        result["timings"]["total"] = round(time.time() - t_start, 2)
    say(("PASS" if result["ok"] else "FAIL") + f" twinmotion export: {result['reason']}")
    try:
        (out / "_driver" / "driver.json").write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass
    return result


def _end_twinmotion(run: Run, ok: bool, say) -> bool:
    """Kill the Twinmotion the driver started once the export is proven (or, unattended, once it failed: the next job
    needs the machine). Never an attached one. True when nothing of ours still holds the work copy."""
    pid = run.launched_pid
    if not pid:
        return True
    if not run.be.alive(pid):
        return True
    if ok or run.unattended:
        say(f"closing Twinmotion pid {pid} (the one this driver started){'' if ok else ' after the failure'}")
        run.be.kill(pid)
        end = run.be.now() + 15
        while run.be.alive(pid) and run.be.now() < end:
            run.be.sleep(0.5)
        return not run.be.alive(pid)
    say(f"Twinmotion pid {pid} left open for you to look at (close it before the next export)")
    return False


def _assisted(run: Run, name: str, attach: bool) -> Path:
    """A person clicks; the driver puts the file path on the clipboard, says what to do, fills the Save dialog itself
    (messages only) and waits for the same proof."""
    run.assisted = True
    if not attach:
        run_steps(run, ("open",), only_waits=True)
    target = str(run.export_file)
    run.be.set_clipboard(target)
    msg = ("Twinmotion export (WebShip):\n\nIf Twinmotion shows \"Missing files\", press OK there first.\nThen: File > Export to Datasmith file > Optimized.\n"
           f"The Save window is filled in by WebShip (the path is also on the clipboard: Ctrl+V):\n{target}\n\n"
           "WebShip carries on alone once the export is written.")
    run.be.notify("WebShip: export from Twinmotion", msg)
    run.say("ASSISTED: " + msg.replace("\n", " "))
    run.event("assisted")
    start = run.be.now()
    filled = set()
    save_step = next((s for s in run.prof["steps"] if s["action"] == "save_dialog"), None)
    f = run.export_file

    def look():
        if save_step:
            w = run.find_now(save_step["window"])
            if w and w["hwnd"] not in filled:
                e = save_step["edit"]
                edit = run.be.find_child(w["hwnd"], e["cls"], e.get("parent_cls"), e.get("ctrl_id"))
                if edit and run.be.set_text(edit, target):
                    filled.add(w["hwnd"])
                    run.say("  Save dialog filled in; press Save")
                    run.event("assisted_fill")
        return f.is_file()

    if not run.wait_until(look, max(0.0, run.remaining()), None, interval=1.0):
        raise DriverError("assisted export: nothing written before the timeout", ui=False)
    return wait_for_files(run, name, start, max(60.0, run.remaining()))


def copy_project_files(tm: Path, dest: Path) -> int:
    """Copy the files a .tm refers to as <Project>/... (images next to it) beside the work copy, or Twinmotion opens the
    copy with a "Missing files" pop-up and exports without them. Only files that exist inside the .tm's own folder.
    Returns how many; a problem here only brings the pop-up back, which the driver answers."""
    done: set = set()
    try:
        root = tm.resolve().parent
        with tm.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            refs = {m.group(1) for m in re.finditer(rb"<Project>[/\\\\]([^\x00-\x1f<>|?*:\"]{1,240})", data)}
        for ref in refs:
            rel = ref.decode("utf-8", errors="ignore")
            while rel:                                   # the bytes after the path in the blob may look like text
                src = (root / rel).resolve()
                if src.is_file() and src.is_relative_to(root) and src != tm.resolve():
                    target = dest / src.relative_to(root)
                    if target not in done:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, target)
                        done.add(target)
                    break
                rel = rel[:-1]
    except (OSError, ValueError):
        pass
    return len(done)


def _project_name(tm_path) -> str:
    try:
        from webship import tmfile
        return tmfile.project_name_for(tm_path)
    except ImportError:
        stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(tm_path).stem).strip("_") or "Twinmotion"
        return (stem if stem[0].isalpha() else "TM_" + stem)[:20]


def _tm_version(tm: Path) -> str | None:
    try:
        from webship import tmfile
        return tmfile.tm_info(tm).get("version")
    except Exception:  # noqa: BLE001 - unknown version: no refusal on it
        return None


def _log_path():
    try:
        from webship import tmfile
        return tmfile.twinmotion_log()
    except ImportError:
        return Path(os.environ.get("LOCALAPPDATA", "")) / "Twinmotion" / "Saved" / "Logs" / "Twinmotion.log"


# ------------------------------------------------------------------------------------------------ probe, calibrate

def probe(be=None, log=print, versions=None) -> list[dict]:
    """Every running Twinmotion's top-level windows (no input). Exe names from every profile."""
    if be is None:
        from winbackend import WinBackend
        be = WinBackend()
    names = set()
    profs = []
    for p in sorted(PROFILES.glob("*.json")):
        try:
            prof = load_profile(path=p)
        except DriverError:
            continue
        profs.append(prof)
        names.update(prof["exe_names"])
    pids = be.running_pids(sorted(names))
    if not pids:
        log("no Twinmotion running")
        return []
    wins = be.windows(pids)
    fg = be.foreground()
    for w in wins:
        tags = []
        for prof in profs:
            what, _r, d = dialog_decision(prof, w, None)
            if what != "unknown":
                tags.append(f"{prof['twinmotion_version']}:{d['id'] if d else what}")
        log(f"pid {w['pid']} hwnd {w['hwnd']:#x} {w['cls']!r} {w['title']!r} rect {w['rect']} "
            f"dpi {be.dpi_scale(w['hwnd']):.2f}{' FOREGROUND' if w['hwnd'] == fg else ''} {' '.join(tags)}")
    text = be.read_log(_log_path(), 0)
    opened = re.findall(r'Project file successfully opened: "([^"]+)"', text)
    log(f"log: {_log_path()} ({len(text)} chars); last opened project: {opened[-1] if opened else 'none'}")
    return wins


def calibrate(version: str, box: int = 24, steps: list[str] | None = None, be=None, ask=input, log=print) -> int:
    """A person, Twinmotion open: for each step (and dialog) that clicks, bring Twinmotion to the state just before it,
    press Enter; the driver saves the crop around the target as the reference (profiles/<version>/<id>.png) and writes
    "verify" into the profile. Moves nothing. Returns the number of crops recorded."""
    if be is None:
        from winbackend import WinBackend
        be = WinBackend()
    path = profile_path(version)
    prof = load_profile(version)
    pids = be.running_pids(prof["exe_names"])
    if not pids:
        log("start Twinmotion first (with a project open)")
        return 0
    crops_dir = path.parent / version
    crops_dir.mkdir(exist_ok=True)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    done = 0
    for s in raw["steps"]:
        if s["action"] not in ("click_rel", "hover", "glide") or (steps and s["id"] not in steps):
            continue
        ans = ask(f"\n[{s['id']}] {s.get('note', '')}\n  Put Twinmotion in the state just BEFORE this step "
                  "(e.g. File menu open for export_item), keep the mouse away from the target, then Enter "
                  "(s = skip, q = quit): ").strip().lower()
        if ans == "q":
            break
        if ans == "s":
            continue
        wins = [w for w in be.windows(pids) if match_window(prof["windows"][s["window"]], w)]
        if not wins:
            log(f"  window {s['window']} not found: skipped")
            continue
        w = max(wins, key=lambda w: (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1]))
        scale = be.dpi_scale(w["hwnd"]) / prof["ref_dpi_scale"]
        at = s["path"][-1] if s["action"] == "glide" else s["at"]
        x, y = point(w["rect"], at, scale)
        img = be.grab((x - box // 2, y - box // 2, x - box // 2 + box, y - box // 2 + box))
        full = be.grab(w["rect"])
        if not img:
            log("  screen grab failed: skipped")
            continue
        pngio.write(crops_dir / f"{s['id']}.png", *img)
        if full:
            pngio.write(crops_dir / f"{s['id']}_window.png", *full)
        s["verify"] = {"crop": f"{version}/{s['id']}.png", "box": [box, box], "scale": round(scale, 3),
                       "tolerance": s.get("verify", {}).get("tolerance", DEFAULT_VERIFY["tolerance"])}
        done += 1
        log(f"  recorded {crops_dir / (s['id'] + '.png')} at ({x},{y})")
    path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(f"{done} reference crop(s) recorded in {path.name}. When every step is checked, set \"calibrated\": true.")
    return done


# ------------------------------------------------------------------------------------------------ selftest

def selftest(log=print) -> bool:
    """The Win32 helpers against a message box this process opens itself: enumeration, child lookup, WM_SETTEXT /
    WM_GETTEXT, WM_COMMAND, screen grab + PNG round trip, input-idle reading. No mouse or keyboard input."""
    import threading
    import uuid
    import winbackend as wb
    be = wb.WinBackend()
    title = f"WebShip driver selftest {uuid.uuid4().hex[:8]}"
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok = ok and bool(cond)
        log(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))

    th = threading.Thread(target=wb.user32.MessageBoxW, args=(None, "selftest text", title, 0), daemon=True)
    th.start()
    me = os.getpid()
    w = None
    for _ in range(50):
        w = next((x for x in be.windows([me]) if x["title"] == title), None)
        if w:
            break
        time.sleep(0.1)
    check("EnumWindows finds our #32770", w is not None and w["cls"] == "#32770", str(w and w["cls"]))
    if w:
        kids = be.children(w["hwnd"])
        check("EnumChildWindows + GetDlgCtrlID", any(k["cls"] == "Static" for k in kids),
              ", ".join(f"{k['cls']}#{k['id']}" for k in kids))
        static = be.find_child(w["hwnd"], "Static", "#32770", 65535) or be.find_child(w["hwnd"], "Static", None, None)
        check("WM_SETTEXT / WM_GETTEXT", static and be.set_text(static, "changed by selftest")
              and be.get_text(static) == "changed by selftest")
        img = be.grab(w["rect"])
        if img:
            w2, h2, rgb2 = pngio.decode(pngio.encode(*img))
            check("BitBlt grab + PNG round trip", (w2, h2, rgb2) == img, f"{img[0]}x{img[1]}")
        else:
            check("BitBlt grab", False)
        check("dpi scale", be.dpi_scale(w["hwnd"]) > 0, f"{be.dpi_scale(w['hwnd']):.2f}")
        be.command(w["hwnd"], 2)          # IDCANCEL closes an MB_OK box (as Esc)
        th.join(5)
        if th.is_alive():
            be.close(w["hwnd"])
            th.join(5)
        check("WM_COMMAND closes it", not th.is_alive())
    check("GetLastInputInfo / GetTickCount", be.tick_ms() - be.last_input_ms() >= 0,
          f"idle {be.tick_ms() - be.last_input_ms()} ms")
    check("GetCursorPos (read only)", isinstance(be.cursor(), tuple))
    check("file version", be.file_version(sys.executable) is not None, str(be.file_version(sys.executable)))
    log("PASS selftest" if ok else "FAIL selftest")
    return ok


# ------------------------------------------------------------------------------------------------ CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="export a .tm to <out_dir>/<name>.udatasmith, proven")
    e.add_argument("tm")
    e.add_argument("out_dir")
    e.add_argument("--version", help="Twinmotion profile (default: machine.json twinmotion_version)")
    e.add_argument("--assisted", action="store_true", help="a person clicks; the driver fills the Save dialog, proves")
    e.add_argument("--fallback-assisted", action="store_true", help="switch to assisted when a UI step fails")
    e.add_argument("--unattended", action="store_true", help="build node: no user-input guard, kill TM on failure")
    e.add_argument("--attach", action="store_true", help="use the running Twinmotion and its open project")
    e.add_argument("--timeout", type=int, default=3600)
    e.add_argument("--reference", help="counts that must match: JSON or a .udatasmith of a proven export")
    sub.add_parser("probe", help="list the Twinmotion windows of running instances")
    sub.add_parser("selftest", help="Win32 helpers against a window of its own (no input)")
    sub.add_parser("validate", help="validate every profile")
    c = sub.add_parser("calibrate", help="record reference crops with Twinmotion open (a person drives)")
    c.add_argument("--version", required=True)
    c.add_argument("--step", action="append")
    c.add_argument("--box", type=int, default=24)
    a = ap.parse_args(argv)
    if a.cmd == "export":
        r = export(a.tm, a.out_dir, a.timeout, version=a.version, assisted=a.assisted,
                   fallback_assisted=a.fallback_assisted, unattended=True if a.unattended else None, attach=a.attach,
                   reference=a.reference)
        print(json.dumps({k: v for k, v in r.items() if k != "events"}, indent=2, default=str))
        return 0 if r["ok"] else 1
    if a.cmd == "probe":
        probe()
        return 0
    if a.cmd == "selftest":
        return 0 if selftest() else 1
    if a.cmd == "validate":
        bad = 0
        for p in sorted(PROFILES.glob("*.json")):
            errs = validate_profile(json.loads(p.read_text(encoding="utf-8-sig")))
            print(("ok   " if not errs else "FAIL ") + p.name + ("" if not errs else ": " + "; ".join(errs)))
            bad += bool(errs)
        return 1 if bad else 0
    if a.cmd == "calibrate":
        return 0 if calibrate(a.version, a.box, a.step) else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
