"""New WebShip project (one per Twinmotion scene): a minimal C++ project, set up for baked lighting, with WebShip and
the Datasmith import plugins enabled for the editor only. Plain Python (no `unreal`): runs from Tools/new-project.ps1
or the engine Python, before any editor exists for the project.

    python newproject.py <ParentDir> <Name> [--engine <Engine dir>] [--no-build]

Steps: copy Templates/Project (placeholders __NAME__, __GUID__), link the WebShip plugin (junction), compile the
editor target (Build.bat <Name>Editor Win64 Development). The Quest profile (config.apply_quest_profile) comes after.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import uuid
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3]          # .../Plugins/WebShip
TEMPLATE_DIR = PLUGIN_DIR / "Templates" / "Project"
DEFAULT_ENGINE = Path(r"C:\Program Files\Epic Games\UE_5.9\Engine")
NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,19}")      # a C++ module name; UBT dislikes long names


def create_project(parent: str | Path, name: str) -> Path:
    """Write the project files. Refuses a folder that already exists and isn't empty. Returns the .uproject path."""
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"project name must be a C++ identifier of at most 20 characters: {name!r}")
    project_dir = Path(parent) / name
    if project_dir.exists() and any(project_dir.iterdir()):
        raise FileExistsError(f"{project_dir} exists and isn't empty")
    guid = uuid.uuid4().hex.upper()
    for src in TEMPLATE_DIR.rglob("*"):
        if src.is_dir():
            continue
        rel = Path(str(src.relative_to(TEMPLATE_DIR)).replace("__NAME__", name))
        dst = project_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = src.read_text(encoding="utf-8").replace("__NAME__", name).replace("__GUID__", guid)
        dst.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    from webship import config as _config   # junction helper (no unreal import at module level)
    _config.ensure_plugin_junction(project_dir, PLUGIN_DIR)
    return project_dir / f"{name}.uproject"


TEMPLATE_NAME = "TP_WebXR_BP"


def template_dir(engine_dir: str | Path = DEFAULT_ENGINE) -> Path:
    """Where Install-WebShip.ps1 puts the WebXR (WebShip) template: <Engine>/../Templates/TP_WebXR_BP."""
    return Path(engine_dir).parent / "Templates" / TEMPLATE_NAME


def create_from_template(parent: str | Path, name: str, template: str | Path, fresh: bool = True) -> Path:
    """A project from the WebXR (WebShip) template, made as the Project Browser makes it (Config/TemplateDefs.ini of the
    template): Media/ and TemplateDefs.ini are not copied, <template>.uproject becomes <name>.uproject, and the template
    name is replaced by the project name inside .ini and .json files. Blueprint-only: nothing to compile. `fresh`
    False marks the first-run wizard done (a batch import does the import itself). Returns the .uproject path."""
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"project name must be a letter then letters, digits or _ (at most 20): {name!r}")
    template = Path(template)
    if not (template / f"{TEMPLATE_NAME}.uproject").is_file():
        raise FileNotFoundError(f"WebXR template not found in {template} (Tools/install/Install-WebShip.ps1 installs it)")
    project_dir = Path(parent) / name
    if project_dir.exists() and any(project_dir.iterdir()):
        raise FileExistsError(f"{project_dir} exists and isn't empty")
    pat = re.compile(re.escape(TEMPLATE_NAME).encode(), re.IGNORECASE)
    for src in template.rglob("*"):
        if src.is_dir():
            continue
        rel = src.relative_to(template).as_posix()
        if rel.split("/")[0] == "Media" or rel == "Config/TemplateDefs.ini" or rel == ".webship-version":
            continue
        if rel == f"{TEMPLATE_NAME}.uproject":
            rel = f"{name}.uproject"
        dst = project_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        dst.write_bytes(pat.sub(name.encode(), data) if src.suffix.lower() in (".ini", ".json") else data)
    if not fresh:
        marker = project_dir / "WebShip" / "template.json"
        if marker.is_file():
            import json
            d = json.loads(marker.read_text(encoding="utf-8"))
            d["fresh"] = False
            marker.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    return project_dir / f"{name}.uproject"


def build_editor(uproject: str | Path, engine_dir: str | Path = DEFAULT_ENGINE) -> int:
    """Compile <Name>Editor (Win64 Development) so the editor opens without asking. Returns the exit code."""
    uproject = Path(uproject)
    bat = Path(engine_dir) / "Build" / "BatchFiles" / "Build.bat"
    cmd = [str(bat), f"{uproject.stem}Editor", "Win64", "Development", f"-Project={uproject}", "-WaitMutex"]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd)


def _main(argv: list[str] | None = None) -> int:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # so "webship" imports outside the editor
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parent")
    ap.add_argument("name")
    ap.add_argument("--engine", default=str(DEFAULT_ENGINE))
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args(argv)
    uproject = create_project(args.parent, args.name)
    print(f"Created {uproject}")
    if args.no_build:
        return 0
    code = build_editor(uproject, args.engine)
    print("Editor build", "OK" if code == 0 else f"FAILED ({code})")
    return code


if __name__ == "__main__":
    raise SystemExit(_main())
