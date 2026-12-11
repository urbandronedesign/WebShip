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


# ------------------------------------------------------------------------------------------------ effect anchors
# Twinmotion exports a particle effect AND a sound emitter as an empty Actor tagged "Twinmotion.ResourceID.<GUID>"
# (Docs/notes/twinmotion-particles-2026-12-11.md). The .tm names the library item behind each GUID: table
# ObjectBlobs(guid, part, data), guid = the ResourceID as a hyphenated lowercase UUID in plain byte order. Each blob is
# "TMBL" + protobuf-like fields; two things are readable without a schema: the UE asset path as ASCII (/Game/...,
# preceded by its one-byte length) and the display name (tag byte 0x22, one-byte length). Measured on Serre only, so
# every read is tolerant: a blob that doesn't fit is skipped, never an error.

_PATH_RE = re.compile(rb"/Game/[A-Za-z0-9_./-]+")
_LIB_MARKS = (b"/Library/Particles/", b"/Sounds/")


def _asset_path(data: bytes) -> tuple[str, int] | None:
    """(asset path, end offset) of the best /Game/ path in a blob, else None. A path under Library/Particles or
    Sounds wins over any other (a blob can also reference a mesh or texture). The byte before a protobuf string is
    its length: it trims a path glued to the next field's tag when that tag is a printable byte ('*', ':', 'B'...)."""
    best = None
    for m in _PATH_RE.finditer(data):
        raw = m.group(0)
        n = data[m.start() - 1] if m.start() else 0
        if 6 <= n < len(raw) <= n + 3:        # only a short glued tail: never cut a path on a coincidental byte
            raw = raw[:n]
        cand = (raw, m.start() + len(raw))
        if any(k in raw for k in _LIB_MARKS):
            best = cand
            break
        best = best or cand
    return (best[0].decode("ascii"), best[1]) if best else None


def _display_name(data: bytes, after: int) -> str:
    """The 0x22-tagged length-prefixed string: the one right after the asset path when there is one (Serre), else the
    first plausible one (printable, has a letter). 0x22 also occurs inside binary fields, hence the checks."""
    def read(i):
        if i + 2 > len(data) or data[i] != 0x22:
            return None
        n = data[i + 1]
        raw = data[i + 2:i + 2 + n]
        if not raw or len(raw) < n:
            return None
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return s if s.isprintable() and any(c.isalpha() for c in s) else None
    s = read(after)
    if s:
        return s
    for i in range(len(data)):
        s = read(i)
        if s:
            return s
    return ""


def anchors(tm_path: str | Path) -> dict:
    """{guid (32 lowercase hex, no hyphens): {"asset": "/Game/...", "name": display name}} for every object blob that
    names a UE asset. Blobs without a /Game/ path (groups, lights, meshes...) are left out. Read-only, stdlib sqlite3.
    A blob stored in several parts is joined in part order."""
    path = Path(tm_path)
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute("select guid, part, data from ObjectBlobs order by guid, part").fetchall()
    finally:
        con.close()
    blobs: dict[str, bytearray] = {}
    for guid, _part, data in rows:
        if isinstance(guid, (bytes, bytearray, memoryview)):
            key = bytes(guid).hex() if len(guid) == 16 else bytes(guid).decode("ascii", "ignore")
        else:
            key = str(guid)
        key = key.replace("-", "").lower()
        if data is not None:
            blobs.setdefault(key, bytearray()).extend(bytes(data))
    out = {}
    for key, data in blobs.items():
        found = _asset_path(bytes(data))
        if found:
            out[key] = {"asset": found[0], "name": _display_name(bytes(data), found[1])}
    return out


def _fold(s: str) -> str:
    return s.lower()


def classify(asset_path: str, catalog: dict) -> dict:
    """{"kind": "particle" | "audio" | "other", "type": catalog type or None, "folder": folder under
    /Game/Library/Particles/ or None}. Particles: the folder is matched (case-insensitive fnmatch) against each catalog
    entry's "twinmotion_paths"; a Library/Particles folder no entry lists is kind "particle" with type None (the
    caller falls back to the label or reports it). Sounds: any path with a /Sounds/ segment."""
    import fnmatch
    p = asset_path or ""
    m = re.search(r"/Library/Particles/([^/]+)/", p)
    if m:
        folder = m.group(1)
        for e in catalog.get("entries", []):
            if any(fnmatch.fnmatchcase(_fold(folder), _fold(pat)) for pat in e.get("twinmotion_paths", [])):
                return {"kind": "particle", "type": e["type"], "folder": folder}
        return {"kind": "particle", "type": None, "folder": folder}
    if "/Sounds/" in p:
        return {"kind": "audio", "type": None, "folder": None}
    return {"kind": "other", "type": None, "folder": None}
