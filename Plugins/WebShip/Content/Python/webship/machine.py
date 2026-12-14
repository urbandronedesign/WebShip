"""This machine's WebShip settings: %ProgramData%\\WebShip\\machine.json (written by Tools\\install\\Install-WebShip.ps1).

One file holds every machine-specific path, so no script carries a default that only fits one PC (Docs/PLAN_PIPELINE.md,
section 3). Every key is optional: a missing file or key falls back to DEFAULTS, and a toolkit found next to the plugin
(the repo / toolkit layout) still works without any machine.json.

    {
      "role": "workstation" | "buildnode",
      "webship_root": "C:\\\\WebShip",                       # the toolkit: Tools\\, Docs\\, Plugins\\
      "engine_dir": "C:\\\\Program Files\\\\Epic Games\\\\UE_5.9\\\\Engine",
      "twinmotion_exe": "...\\\\TwinmotionCookedEditor-Win64-Shipping.exe",
      "twinmotion_version": "2026.2",
      "blender_exe": "C:\\\\Program Files\\\\Blender Foundation\\\\Blender 5.3\\\\blender.exe",   # Blender 4.2+ for .blend scenes
      "projects_root": "C:\\\\WebShipProjects",              # new projects go here
      "data_root": "C:\\\\WebShipData",                      # inbox\\ jobs\\ out\\ machines\\ (a NAS share works too)
      "max_editors": 2,                                   # headless editors at once (RAM)
      "gpus": 1,                                          # bakes at once (one per GPU)
      "webhook_url": null                                 # batch notifications (decision D7: none)
    }

WEBSHIP_MACHINE=<path> points at another file (tests, a second configuration). Pure Python: no unreal import.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

SCHEMA = 1
ENGINE_DEFAULT = r"C:\Program Files\Epic Games\UE_5.9\Engine"
DEFAULTS: dict = {
    "schema": SCHEMA,
    "role": "workstation",
    "webship_root": None,             # None: found from the plugin's own location (see webship_root())
    "engine_dir": ENGINE_DEFAULT,
    "twinmotion_exe": None,           # None: the .tm file association (tmfile.twinmotion_command)
    "twinmotion_version": "2026.2",
    "blender_exe": None,              # None: the newest Blender 4.2+ in Program Files (find_blender)
    "projects_root": r"C:\WebShipProjects",
    "data_root": r"C:\WebShipData",
    "max_editors": 2,
    "gpus": 1,
    "webhook_url": None,
}
ROLES = ("workstation", "buildnode")
DATA_DIRS = ("inbox", "jobs", "out", "machines")


def path() -> Path:
    """Where this machine's settings live."""
    env = os.environ.get("WEBSHIP_MACHINE")
    if env:
        return Path(env)
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "WebShip" / "machine.json"


def load(file: str | Path | None = None) -> dict:
    """The settings, DEFAULTS filled in. A file that exists but does not parse raises (a broken machine.json must
    not silently become the defaults: a batch would then write to the wrong disk)."""
    p = Path(file) if file else path()
    data = dict(DEFAULTS)
    if p.is_file():
        with open(p, encoding="utf-8-sig") as f:          # -sig: tolerate a BOM written by PowerShell
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError(f"{p}: expected a JSON object")
        unknown = sorted(set(raw) - set(DEFAULTS))
        if unknown:
            raise ValueError(f"{p}: unknown keys {unknown} (known: {sorted(DEFAULTS)})")
        data.update({k: v for k, v in raw.items() if v is not None})     # null = the default
    validate(data)
    return data


def validate(data: dict) -> None:
    if data["role"] not in ROLES:
        raise ValueError(f"machine.json role must be one of {ROLES}, not {data['role']!r}")
    for k in ("max_editors", "gpus"):
        if not isinstance(data[k], int) or data[k] < 1:
            raise ValueError(f"machine.json {k} must be a whole number >= 1, not {data[k]!r}")


def save(data: dict, file: str | Path | None = None) -> Path:
    """Write the settings (UTF-8, no BOM: Node and Python read it too)."""
    full = dict(DEFAULTS)
    full.update(data)
    validate(full)
    p = Path(file) if file else path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(full, f, indent=2)
        f.write("\n")
    return p


def engine_python(engine_dir: str | Path) -> Path:
    """The engine's own python.exe. Its folder moved in the 5.9 hotfix (CL 61469031, 2026-12-14): Python 3.11 lived in
    Binaries/ThirdParty/Python3/Win64, Python 3.13 lives in Binaries/ThirdParty/Python3/3.13/Win64 (the old folder keeps
    only stale __pycache__). The old place, then the newest versioned folder; the old path when neither exists, so a
    "missing" message names a real place to look. Same rule as Get-EnginePython in Tools/install/machine.ps1."""
    base = Path(engine_dir) / "Binaries" / "ThirdParty" / "Python3"
    flat = base / "Win64" / "python.exe"
    if flat.is_file():
        return flat
    try:
        vers = [d for d in base.iterdir() if d.is_dir() and re.fullmatch(r"\d+(\.\d+)+", d.name)]
    except OSError:
        return flat
    for d in sorted(vers, key=lambda d: tuple(int(x) for x in d.name.split(".")), reverse=True):
        if (d / "Win64" / "python.exe").is_file():
            return d / "Win64" / "python.exe"
    return flat


BLENDER_MIN = (4, 2)                  # the extension format and the USD exporter the add-on needs (Docs/PLAN_BLENDER.md BD4)


def blender_version(exe: str | Path) -> tuple[int, int] | None:
    """(major, minor) of the Blender installed in <...>\\Blender X.Y\\blender.exe, from the folder name (no process
    started); None when the folder does not say."""
    m = re.search(r"Blender\s+(\d+)\.(\d+)", str(Path(exe).parent.name))
    return (int(m.group(1)), int(m.group(2))) if m else None


def blender_installs(roots: list[str] | None = None) -> list[dict]:
    """Every Blender in the standard folders (<ProgramFiles>\\Blender Foundation\\Blender X.Y), newest first:
    [{"exe", "version": (4, 2)}]. roots: a test hook standing for the Program Files folders."""
    if roots is None:
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", "")]
    found: dict[str, dict] = {}
    for r in roots:
        if not r:
            continue
        for exe in Path(r).glob("Blender Foundation/Blender */blender.exe"):
            v = blender_version(exe)
            if v:
                found[os.path.normcase(str(exe))] = {"exe": str(exe), "version": v}
    return sorted(found.values(), key=lambda d: d["version"], reverse=True)


def find_blender(settings: dict | None = None, roots: list[str] | None = None) -> dict | None:
    """The Blender to run headless: machine.json blender_exe when it is a file, else the newest 4.2+ in the standard
    folder. {"exe", "version" (maj, min) or None, "source": "machine.json" | "program files"}; None when there is none."""
    s = settings if settings is not None else load()
    hint = s.get("blender_exe")
    if hint and Path(hint).is_file():
        return {"exe": str(hint), "version": blender_version(hint), "source": "machine.json"}
    for b in blender_installs(roots):
        if b["version"] >= BLENDER_MIN:
            return {**b, "source": "program files"}
    return None


def _is_toolkit(root: Path) -> bool:
    return (root / "Tools" / "webship.ps1").is_file()


def webship_root(settings: dict | None = None, plugin_file: str | None = None) -> str:
    """The toolkit folder (Tools/, Docs/). machine.json wins; else the folder the plugin sits in (repo / toolkit
    layout, through a junction: resolved). Raises with what to do when neither has Tools/webship.ps1."""
    s = settings if settings is not None else load()
    if s.get("webship_root"):
        root = Path(s["webship_root"])
        if _is_toolkit(root):
            return str(root)
        raise RuntimeError(f"machine.json webship_root {root} has no Tools\\webship.ps1: reinstall the toolkit or fix {path()}")
    here = os.path.realpath(plugin_file or __file__)        # <root>/Plugins/WebShip/Content/Python/webship/<file>
    root = Path(os.path.normpath(os.path.join(os.path.dirname(here), *[".."] * 5)))
    if _is_toolkit(root):
        return str(root)
    raise RuntimeError("WebShip toolkit not found: run Tools\\install\\Install-WebShip.ps1 (it writes webship_root to "
                       f"{path()}), or put the plugin in <toolkit>\\Plugins\\WebShip")


def data_dir(name: str, settings: dict | None = None) -> Path:
    """<data_root>/<name> for name in DATA_DIRS."""
    if name not in DATA_DIRS:
        raise ValueError(f"unknown data folder {name!r} (known: {DATA_DIRS})")
    s = settings if settings is not None else load()
    return Path(s["data_root"]) / name


def _main(argv: list[str]) -> int:
    """python machine.py set key=value ...   merge the keys into machine.json (what Install-WebShip.ps1 calls)
    python machine.py show                print the settings as they load (the file + DEFAULTS)
    "null" clears a key (back to its default); max_editors and gpus are numbers."""
    if argv and argv[0] == "show":
        print(json.dumps(load(), indent=2))
        return 0
    if argv and argv[0] == "set" and len(argv) > 1:
        p = path()
        cur: dict = {}
        if p.is_file():
            with open(p, encoding="utf-8-sig") as f:
                cur = json.load(f)
        for kv in argv[1:]:
            k, sep, v = kv.partition("=")
            if not sep or k not in DEFAULTS or k == "schema":
                print(f"machine.py: not a setting: {kv!r} (known: {sorted(DEFAULTS)})")
                return 2
            cur[k] = None if v == "null" else (int(v) if k in ("max_editors", "gpus") else v)
        out = save({k: v for k, v in cur.items() if v is not None})
        print(f"WEBSHIP_MACHINE written {out}")
        return 0
    print(_main.__doc__)
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
