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
