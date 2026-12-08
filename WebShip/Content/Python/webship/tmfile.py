"""Twinmotion project files (.tm) and SketchUp models (.skp) Twinmotion imports. Plain Python (no `unreal`).

A .tm is a SQLite database (Twinmotion 2025.2: tables ProjectInfo, ObjectBlobs, DataBlobs, Content...). The scene
itself is in Twinmotion's own binary blobs, so WebShip doesn't read it: Twinmotion exports it to Datasmith. This
module only reads the project info (version, date, thumbnail) and finds/launches Twinmotion for a file.
"""

from __future__ import annotations

import re
import sqlite3
import subprocess
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"


def tm_info(path: str | Path) -> dict:
    """{"path", "version", "file_version", "saved", "project_guid", "size_mb", "has_thumbnail"}. Read-only."""
    path = Path(path)
    with open(path, "rb") as f:
        if f.read(16) != SQLITE_MAGIC:
            raise ValueError(f"{path} isn't a Twinmotion 2023+ project (not a SQLite file)")
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        cols = [r[1] for r in con.execute("pragma table_info(ProjectInfo)")]
        if not cols:
            raise ValueError(f"{path} has no ProjectInfo table: not a Twinmotion project")
        row = dict(zip(cols, con.execute("select * from ProjectInfo").fetchone()))
    finally:
        con.close()
    m = re.search(r"TM_(\d{4})_(\d)", row.get("file_version_description") or "")
    return {
        "path": str(path),
        "version": f"{m.group(1)}.{m.group(2)}" if m else row.get("file_version_description"),
        "file_version": row.get("file_version"),
        "saved": row.get("timestamp"),
        "project_guid": row.get("project_guid"),
        "size_mb": round(path.stat().st_size / 2**20, 1),
        "has_thumbnail": bool(row.get("thumbnail")),
    }


def save_thumbnail(path: str | Path, out: str | Path) -> bool:
    """Write the project's thumbnail image (as stored, usually JPEG/PNG) to `out`. False if there's none."""
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        row = con.execute("select thumbnail from ProjectInfo").fetchone()
    finally:
        con.close()
    if not row or not row[0]:
        return False
    Path(out).write_bytes(row[0])
    return True


def twinmotion_command() -> list[str]:
    """The command Windows uses to open .tm files (the installed Twinmotion), e.g. [exe, '-file="%1"']."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ".tm") as k:
        prog = winreg.QueryValue(k, None)
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog}\shell\open\command") as k:
        cmd = winreg.QueryValue(k, None)
    m = re.match(r'\s*"?([^"]+?\.exe)"?\s*(.*)$', cmd)
    if not m:
        raise RuntimeError(f"can't parse the .tm open command: {cmd}")
    return [m.group(1), m.group(2)]


def open_in_twinmotion(path: str | Path) -> subprocess.Popen:
    exe, args = twinmotion_command()
    if not Path(exe).is_file():
        raise FileNotFoundError(f"Twinmotion not found: {exe}")
    arg = args.replace("%1", str(Path(path).resolve())) if "%1" in args else f'-file="{Path(path).resolve()}"'
    # The registry argument is -file="<path>": pass it as one raw string so the quotes reach Twinmotion intact.
    return subprocess.Popen(f'"{exe}" {arg}')


def twinmotion_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq TwinmotionCookedEditor-Win64-Shipping.exe", "/NH"],
                         capture_output=True, text=True, errors="replace").stdout
    return "TwinmotionCookedEditor" in out


def open_project_in_twinmotion() -> str | None:
    """The project the running Twinmotion has open: the last "Project file successfully opened" line of its log
    (%LOCALAPPDATA%/Twinmotion/Saved/Logs/Twinmotion.log). None if Twinmotion isn't running or the log has none."""
    import os
    if not twinmotion_running():
        return None
    log = Path(os.environ.get("LOCALAPPDATA", "")) / "Twinmotion" / "Saved" / "Logs" / "Twinmotion.log"
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = re.findall(r'Project file successfully opened: "([^"]+\.tm)"', text)
    return found[-1] if found else None


def skp_info(path: str | Path) -> dict:
    """SketchUp model (.skp): the SketchUp version that saved it, read from the header (UTF-16 "{26.0.429}")."""
    p = Path(path)
    with p.open("rb") as f:
        head = f.read(200)
    text = head.decode("utf-16-le", errors="replace")
    if "SketchUp Model" not in text:
        raise ValueError(f"not a SketchUp model: {p}")
    m = re.search(r"\{(\d+)\.(\d+)\.(\d+)\}", text)
    major = int(m.group(1)) if m else 0
    return {"path": str(p.resolve()), "sketchup_version": m.group(0)[1:-1] if m else "?",
            "sketchup_year": 2000 + major if major >= 13 else None,
            "size_mb": round(p.stat().st_size / 2**20, 1)}


def twinmotion_sketchup_api() -> str | None:
    """Version of the SketchUp SDK bundled with the installed Twinmotion (SketchUpAPI.dll), e.g. "23.1.315"."""
    try:
        exe, _ = twinmotion_command()
    except OSError:
        return None
    dll = Path(exe).parent / "SketchUpAPI.dll"
    if not dll.is_file():
        return None
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"(Get-Item '{dll}').VersionInfo.FileVersion"],
                         capture_output=True, text=True, errors="replace").stdout.strip()
    return out or None


def open_twinmotion() -> subprocess.Popen:
    """Start Twinmotion on a new, empty project (for importing a model)."""
    exe, _ = twinmotion_command()
    if not Path(exe).is_file():
        raise FileNotFoundError(f"Twinmotion not found: {exe}")
    return subprocess.Popen([exe])


def twinmotion_log() -> Path:
    import os
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Twinmotion" / "Saved" / "Logs" / "Twinmotion.log"


def project_name_for(path: str | Path) -> str:
    """A valid project/module name from the .tm file name: letters/digits/underscore, starts with a letter, <= 20."""
    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(path).stem).strip("_") or "Twinmotion"
    if not stem[0].isalpha():
        stem = "TM_" + stem
    return stem[:20]
