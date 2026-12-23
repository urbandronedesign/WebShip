"""The Prepare button: every step from plan to bakereport, started from the open editor (Docs/PLAN_PREPARE_IN_UNREAL.md).

The steps run headless and write the map, so the editor must be closed. start() asks once, saves, writes
<Project>/WebShip/prepare.json, starts Tools/prepare.ps1 in its own window and quits the editor. prepare.ps1 waits for
the editor to close, runs tm-step.ps1 -Step all (the same steps, the same checks: nothing is reimplemented), records
each step in prepare.json and opens the editor again, after a failure too. on_startup() then says how it went, and
resume() goes on from the step that failed.

prepare.json: {"state": "starting" | "running" | "done" | "failed", "map", "quality", "from", "pid", "started",
"finished", "step", "steps": [{"name", "state", "minutes"}], "reason", "seen"}. Written by this module before the run and
by prepare.ps1 during it, never by both at once.

read / view / problems are pure (files only): Tests/test_prepare.py.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import time

STEPS = ("plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "start", "vr", "ship", "bake",
         "bakereport")
LABELS = {"plan": "Plan", "optimize": "Optimize", "materials": "Materials", "impostors": "Plants", "lighting": "Lighting",
          "audit": "Bake audit", "effects": "Effects", "start": "Start point", "vr": "VR", "ship": "Optimized copy",
          "bake": "Light bake", "bakereport": "Bake report", "testbake": "Test bake", "testbake_gate": "Test bake check",
          "": "Before the first step"}
QUALITIES = ("Preview", "Medium", "High", "Production")
MIN_FREE_GB = 20
START_GRACE_S = 120            # "starting" with no pid yet: the window needs a moment


def path(project_dir: str) -> str:
    return os.path.join(project_dir, "WebShip", "prepare.json")


def log_path(project_dir: str) -> str:
    return os.path.join(project_dir, "WebShip", "reports", "prepare.log")


def read(project_dir: str) -> dict | None:
    try:
        with open(path(project_dir), encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write(project_dir: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path(project_dir)), exist_ok=True)
    tmp = path(project_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path(project_dir))


def pid_alive(pid) -> bool:
    """Is this process running? (Windows; no psutil in the engine's Python.)"""
    if not pid:
        return False
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))            # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259                 # STILL_ACTIVE


def view(d: dict | None, alive=pid_alive, now: float | None = None) -> dict:
    """What the panel shows: {"state": none | running | done | failed, "step", "reason", "resume": step or None}.
    A run whose window was closed (or a PC that restarted) is a failure at the step it was on."""
    if not d:
        return {"state": "none", "step": "", "reason": "", "resume": None}
    state, step, reason = d.get("state"), d.get("step") or "", d.get("reason") or ""
    if state in ("starting", "running"):
        now = time.time() if now is None else now
        waiting = state == "starting" and not d.get("pid") and now - float(d.get("started_s") or 0) < START_GRACE_S
        if waiting or alive(d.get("pid")):
            return {"state": "running", "step": step, "reason": "", "resume": None}
        state, reason = "failed", "it was interrupted (its window was closed, or the PC stopped)"
    if state == "failed":
        return {"state": "failed", "step": step, "reason": reason, "resume": step or d.get("from") or STEPS[0]}
    return {"state": "done", "step": "", "reason": "", "resume": None}


def problems(project_dir: str, intake: dict, map_file: str | None, free_gb: float | None = None) -> str | None:
    """Why Prepare can't start, or None."""
    if not intake.get("map") or not map_file or not os.path.isfile(map_file):
        return "No scene in this project yet: import the Datasmith file first (step 1)."
    if free_gb is None:
        free_gb = shutil.disk_usage(project_dir).free / 2**30
    if free_gb < MIN_FREE_GB:
        return f"Only {free_gb:.0f} GB free on this disk: Prepare needs at least {MIN_FREE_GB} GB."
    return None


def map_file(project_dir: str, map_path: str | None) -> str | None:
    if not (map_path or "").startswith("/Game/"):
        return None
    return os.path.join(project_dir, "Content", *map_path[len("/Game/"):].split("/")) + ".umap"


def summary(d: dict) -> str:
    mins = sum(float(s.get("minutes") or 0) for s in d.get("steps") or [])
    return f"{mins:.0f} min"


# ============================================================================================ in the editor

def start(quality: str, from_step: str | None = None) -> bool:
    """Ask, save, start the run in its own window, quit the editor. False when nothing was started."""
    import unreal
    from webship import area as _area
    from webship import intake as _intake
    from webship import menu
    project = menu._project_dir()
    data = _intake.load_intake()
    why = problems(project, data, map_file(project, data.get("map")))
    if why:
        menu._say("warning", "Prepare", why)
        return False
    if view(read(project))["state"] == "running":
        menu._say("warning", "Prepare", "Prepare is already running for this project, in its own window.")
        return False
    if quality not in QUALITIES:
        quality = "Production"
    again = not from_step and _area.locked(data)
    text = ((f"Go on from the step \"{LABELS.get(from_step, from_step)}\"?\n\n" if from_step else
             "This scene is already prepared. Run every step again?\n\n" if again else
             "Prepare this scene for the web and the headset?\n\n")
            + f"Best-quality area: {_area.describe(data.get('zones'))}\nLight bake: {quality}\n\n"
            "WebShip saves your work, CLOSES Unreal, prepares the scene and bakes the light in its own window, then "
            "opens Unreal again and tells you how it went. A large scene takes 30 minutes or more. Don't open this "
            "project while it runs.")
    if not menu._ask("Prepare the scene", text):
        return False
    if not menu._save_before_build():
        menu._say("info", "Prepare", "Nothing started: your changes were not saved.")
        return False
    data = _intake.load_intake()                      # the save dialog may have run something: read it again
    data.setdefault("lighting", {})["bake_quality"] = quality          # the key tm-step's bake reads
    _intake.save_intake(data)
    write(project, {"state": "starting", "map": data["map"], "quality": quality, "from": from_step or STEPS[0],
                    "pid": None, "started": time.strftime("%Y-%m-%d %H:%M"), "started_s": round(time.time()),
                    "finished": None, "step": "", "steps": [], "reason": "", "seen": False})
    menu._open_console(["prepare.ps1", "-Project", menu._uproject()], "preparing the scene, please wait")
    unreal.SystemLibrary.quit_editor()
    return True


def resume(quality: str) -> bool:
    from webship import menu
    v = view(read(menu._project_dir()))
    if v["state"] != "failed":
        menu._say("info", "Prepare", "There is nothing to resume.")
        return False
    return start(quality, None if v["resume"] == STEPS[0] else v["resume"])


def on_startup() -> bool:
    """init_unreal.py: a run ended while the editor was closed: open the panel on the Start tab and say how it went."""
    import unreal
    from webship import menu
    if unreal.SystemLibrary.is_unattended():          # the bake's own editor session, during the run: no dialog there
        return False
    project = menu._project_dir()
    d = read(project)
    v = view(d)
    if v["state"] == "none" or (d or {}).get("seen"):
        return False
    if v["state"] == "running":
        menu._say("warning", "Prepare", f"This scene is still being prepared (step: {LABELS.get(v['step'], v['step'])})."
                  "\n\nClose this editor now and wait: WebShip opens it again when it is done.", modal=True)
        return True
    if d["state"] != v["state"]:                      # interrupted: record it, so Resume starts from the right step
        d.update(state=v["state"], reason=v["reason"])
    d["seen"] = True
    write(project, d)
    try:
        menu.open_panel()
    except Exception as e:  # noqa: BLE001 - the message matters more than the panel
        unreal.log_warning(f"WebShip: panel not opened after Prepare ({e!r})")
    if v["state"] == "done":
        menu._say("success", "Prepare", f"The scene is ready ({summary(d)}). Next, in the WebShip panel: check the look, "
                  "then export for the web.")
    else:
        menu._say("warning", "Prepare", f"Prepare stopped at the step \"{LABELS.get(v['step'], v['step'])}\":\n\n"
                  f"{v['reason']}\n\nFix it, then press Resume on the Start tab. Details: WebShip/reports.", modal=True)
    return True
