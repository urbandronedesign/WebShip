"""Set up project for Quest: everything the Quest app and the Unreal web build need, in one go.

A project made from the WebXR template is Blueprint-only: enough for the WebXR (three.js) export, not for the two
Unreal builds, which need a C++ module. The button (menu.apply_quest_profile -> start) checks for Visual Studio, asks,
saves, writes <Project>/WebShip/setup.json, starts Tools/setup-project.ps1 in its own window and quits the editor (the
editor holds the project's modules, so it can't be open while they compile). The script waits for the editor to close,
runs this file with the engine's Python (run()) and opens the editor again; on_startup() says how it went.

run() is all or nothing: an editor refuses to open a project whose C++ module doesn't compile, so after any failure
the .uproject and Config/ are put back and what this run added (Source files, plugin link, template content) is removed.

setup.json: {"state": "starting" | "done" | "failed", "changes", "reason", "map", "seen"}.
add_code_module / run are pure (files + the build command): Tests/test_projectsetup.py.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))       # "webship" outside the editor

from webship import config as _config  # noqa: E402
from webship import newproject as _newproject  # noqa: E402
from webship import project as _project  # noqa: E402

NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
PLATFORMS = ("Android", "Wasm")


def state_path(project_dir: str | Path) -> Path:
    return Path(project_dir) / "WebShip" / "setup.json"


def read(project_dir: str | Path) -> dict | None:
    try:
        d = json.loads(state_path(project_dir).read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write(project_dir: str | Path, data: dict) -> None:
    p = state_path(project_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, p)


def problem(project: str | Path) -> str | None:
    """Why this project can't get a C++ module, or None."""
    uproject = _project.find_uproject(project)
    name = uproject.stem
    if _project.has_code_module(uproject):
        return None
    if not NAME_RE.fullmatch(name):
        return (f"The project's name, \"{name}\", can't be used for C++: only letters without accents, digits and _ , "
                "starting with a letter. Make a new project with such a name for the Quest app.")
    if _project.load_uproject(uproject).get("Modules"):
        return f"{uproject.name} lists a C++ module, but its Source folder is missing: put the Source folder back."
    return None


def add_code_module(project: str | Path) -> list[Path]:
    """Give a Blueprint-only project the minimal C++ module of Templates/Project. Returns the files written (none when
    it has a module already). Never writes over an existing file."""
    uproject = _project.find_uproject(project)
    if _project.has_code_module(uproject):
        return []
    why = problem(uproject)
    if why:
        raise RuntimeError(why)
    name, root, written = uproject.stem, uproject.parent, []
    todo = []
    for src in sorted((_newproject.TEMPLATE_DIR / "Source").rglob("*")):
        if src.is_file():
            dst = root / str(src.relative_to(_newproject.TEMPLATE_DIR)).replace("__NAME__", name)
            if dst.exists():
                raise RuntimeError(f"{dst} exists already: WebShip won't write over it. Move the Source folder away.")
            todo.append((src, dst))
    for src, dst in todo:
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = src.read_text(encoding="utf-8").replace("__NAME__", name).replace("__GUID__", uuid.uuid4().hex.upper())
        dst.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
        written.append(dst)
    data = _project.load_uproject(uproject)
    data["Modules"] = [{"Name": name, "Type": "Runtime", "LoadingPhase": "Default"}]
    _project.save_uproject(uproject, data)
    return written


def ensure_platforms(project: str | Path) -> list[str]:
    """Add Android and Wasm to TargetPlatforms (no list = every platform: nothing to do)."""
    data = _project.load_uproject(project)
    have = data.get("TargetPlatforms")
    missing = [p for p in PLATFORMS if have and p not in have]
    if missing:
        data["TargetPlatforms"] = have + missing
        _project.save_uproject(project, data)
    return missing


class _Undo:
    """What run() must put back: the .uproject and Config/ as they were, and the folders that did not exist."""

    def __init__(self, uproject: Path):
        self.uproject, self.root = uproject, uproject.parent
        self.backup = self.root / "Saved" / "WebShip" / "setup_backup"
        if self.backup.exists():
            shutil.rmtree(self.backup)
        self.backup.mkdir(parents=True)
        shutil.copy2(uproject, self.backup / uproject.name)
        self.had_config = (self.root / "Config").is_dir()
        if self.had_config:
            shutil.copytree(self.root / "Config", self.backup / "Config")
        self.content = {p.name for p in (self.root / "Content").iterdir()} if (self.root / "Content").is_dir() else set()
        self.link = self.root / "Plugins" / _config.XR_PLUGIN_NAME
        self.had_link = os.path.lexists(self.link)
        self.source: list[Path] = []

    def restore(self) -> None:
        shutil.copy2(self.backup / self.uproject.name, self.uproject)
        config = self.root / "Config"
        for p in [p for p in config.rglob("*") if p.is_file()]:              # files this run added
            if not (self.backup / "Config" / p.relative_to(config)).is_file():
                p.unlink()
        if self.had_config:
            shutil.copytree(self.backup / "Config", config, dirs_exist_ok=True)
        for p in self.source:
            p.unlink(missing_ok=True)
        for d in sorted({p.parent for p in self.source}, key=lambda d: len(d.parts), reverse=True):
            _rmdir_empty(d)
        if not self.had_link and os.path.lexists(self.link):
            os.rmdir(self.link)                    # a junction: removes the link, never what it points at
            _rmdir_empty(self.link.parent)
        packs = {*_config.XR_CONTENT_PACKS, *(dst for _src, dst in _config.WEB_WALK_CONTENT)}
        for name in {p.split("/")[0] for p in packs} - self.content:         # only the template packs, only if new
            shutil.rmtree(self.root / "Content" / name, ignore_errors=True)


def _rmdir_empty(d: Path) -> None:
    try:
        d.rmdir()
    except OSError:
        pass


def run(project: str | Path, engine_dir: str | Path, build=None) -> dict:
    """Write everything, compile, and put it all back on a failure. build(uproject, engine_dir) -> exit code (tests)."""
    uproject = _project.find_uproject(project)
    undo = _Undo(uproject)
    try:
        undo.source = add_code_module(uproject)
        changes = [f"Source/{uproject.stem}: C++ module"] if undo.source else []
        changes += [f".uproject: TargetPlatforms + {p}" for p in ensure_platforms(uproject)]
        changes += _config.apply_quest_profile(uproject, None, None, engine_dir)["changes"]
        changes += _config.apply_web_profile(uproject, engine_dir)["changes"]
        for c in changes:
            print(f"  {c}", flush=True)
        print("Compiling (a few minutes the first time) ...", flush=True)
        code = (build or _newproject.build_editor)(uproject, engine_dir)
        if code != 0:
            raise RuntimeError(f"the C++ code did not compile (code {code}): see the lines above in the WebShip window")
    except Exception:
        undo.restore()
        raise
    return {"changes": changes}


# ============================================================================================ in the editor

def start() -> bool:
    """Check, ask, save, start the run in its own window, quit the editor. False when nothing was started."""
    import unreal
    from webship import gpu_bake, menu
    project = menu._project_dir()
    title = "Set up for Quest"
    why = problem(project)
    if why:
        menu._say("warning", title, why, modal=True)
        return False
    if not gpu_bake.msvc_available():
        menu._say("warning", title, (
            "This needs Visual Studio 2022 with the \"Game development with C++\" workload, which isn't on this PC. "
            "Nothing was changed.\n\nThe WebXR export doesn't need it: it also runs in the headset's browser. Only the "
            "Quest app (APK) and the Unreal web build do."), modal=True)
        return False
    if not menu._ask(title, (
            "Only for the Quest app (APK) and the Unreal web build. The WebXR export doesn't need it.\n\n"
            "WebShip saves your work, CLOSES Unreal, adds what these two builds need, compiles in its own window (a few "
            "minutes), then opens Unreal again:\n\n"
            "- a small C++ module (Source folder)\n"
            "- the VR plugins (Windows + Android only)\n"
            "- the Android, Quest and web settings in Config\n"
            "- the VR and first-person template content\n\n"
            "If it fails, the project is put back as it was. Continue?")):
        return False
    if not menu._save_before_build():
        menu._say("info", title, "Nothing started: your changes were not saved.")
        return False
    here = menu._open_map_path()                      # opened again after; an unsaved map (/Temp/...) can't be
    write(project, {"state": "starting", "changes": [], "reason": "", "seen": False,
                    "map": here if here.startswith("/Game/") else None})
    menu._open_console(["setup-project.ps1", "-Project", menu._uproject()], "setting up the project, please wait")
    unreal.SystemLibrary.quit_editor()
    return True


def on_startup() -> bool:
    """init_unreal.py: say once how the set up went."""
    import unreal
    from webship import menu
    if unreal.SystemLibrary.is_unattended():
        return False
    project = menu._project_dir()
    d = read(project)
    if not d or d.get("seen") or d.get("state") not in ("done", "failed"):
        return False
    write(project, {**d, "seen": True})
    if d["state"] == "done":
        menu._say("success", "Set up for Quest", (
            "The project is ready for the Quest app and the Unreal web build.\n\n"
            "For the Quest app, next: Edit variants.json, then Set up VR (VR interaction tab)."), modal=True)
    else:
        menu._say("warning", "Set up for Quest", (
            f"It didn't work, and the project was put back as it was.\n\n{d.get('reason') or 'unknown reason'}\n\n"
            "The WebXR export still works."), modal=True)
    return True


def _main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Set up a project for the Quest app and the Unreal web build")
    ap.add_argument("project")
    ap.add_argument("--engine", default=str(_newproject.DEFAULT_ENGINE))
    args = ap.parse_args(argv)
    root = _project.find_uproject(args.project).parent
    old = read(root) or {}
    try:
        r = run(args.project, args.engine)
    except Exception as e:  # noqa: BLE001 - recorded for the editor, shown in the window
        write(root, {**old, "state": "failed", "reason": str(e), "changes": [], "seen": False})
        print(f"WEBSHIP_SETUP_PROJECT FAIL {e}\nThe project was put back as it was.", flush=True)
        return 1
    write(root, {**old, "state": "done", "reason": "", "changes": r["changes"], "seen": False})
    print("WEBSHIP_SETUP_PROJECT PASS", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
