"""Twinmotion project files (.tm) and SketchUp models (.skp) Twinmotion imports. Plain Python (no `unreal`).

A .tm is a SQLite database (Twinmotion 2025.2: tables ProjectInfo, ObjectBlobs, DataBlobs, Content...). The scene goes to
Unreal through Twinmotion's own Datasmith export; this module reads the project info (version, date, thumbnail), finds
and launches Twinmotion for a file, names the library item behind an effect anchor (anchors), and reads what the export
drops (inventory: weather, sun, camera looks, media, animated people...; Docs/TWINMOTION_FIDELITY.md).
"""

from __future__ import annotations

import re
import sqlite3
import struct
import subprocess
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"


def _connect_ro(path: str | Path) -> sqlite3.Connection:
    """Read-only SQLite on a file path given as a proper file: URI (Path.as_uri percent-encodes it), so a '?', '#' or
    '%' in a folder name cannot end the path early or be read as a URI parameter."""
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def tm_info(path: str | Path) -> dict:
    """{"path", "version", "file_version", "saved", "project_guid", "size_mb", "has_thumbnail"}. Read-only."""
    path = Path(path)
    with open(path, "rb") as f:
        if f.read(16) != SQLITE_MAGIC:
            # no path in the message: it travels into reports (tm_survey.json) and intake.json
            raise ValueError("not a Twinmotion 2023+ project (not a SQLite file)")
    con = _connect_ro(path)
    try:
        cols = [r[1] for r in con.execute("pragma table_info(ProjectInfo)")]
        if not cols:
            raise ValueError("no ProjectInfo table: not a Twinmotion project")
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
    con = _connect_ro(path)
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
    con = _connect_ro(path)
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


# ------------------------------------------------------------------------------------- scene inventory (fidelity)
# What Twinmotion authors that its Datasmith export drops (Docs/TWINMOTION_FIDELITY.md), read from the .tm. Layout
# measured on Serre_GRP01 (Twinmotion 2025.2, file_version 70, 5952 objects); nothing here is documented by Epic.
#
#   blob   = magic ("TMBL" object, "TMDA" data, "TMPR" project info) + one length byte + that many header bytes, a
#            protobuf message: field 1 file_version (70), 2 base_object_version (15), 3 compressed (0/1)
#   then   = varint total length; uncompressed: the body. Compressed: varint body size, then chunks of
#            (u32 compressed size, u32 size, Oodle Kraken data, magic 8C 06), 256 KiB each, until the size is reached
#   body   = 0x00 + varint length + a protobuf message (5945 of 5952 objects); else a UE binary archive (7 objects
#            starting F8 0D 59 00: the painted-grass instance data and one more), counted and not decoded
#   message: field 1 = {<class id>: {1000: base, <parent class id>: {...}, <class id>: {own fields}}}. The OUTER class
#            id is the object's type; its parents nest inside (1071 object > 1127 > 1001 node > 1000 base). Base 1000:
#            1 asset path (/Game/... of the library item), 2 {1: own guid}, 4 display name. Node 1001: 2 transform,
#            6 visible (0 = hidden: never exported; measured, every 6=0 object is missing from the .udatasmith).
#
# The settings Twinmotion keeps per media (Image1, Image2...) are SELF-DESCRIBING: each image lists property tracks
# (class 1114: 1 target object, 2 property NAME such as "mCloudsCoverage", 3 property id) whose value object (1112,
# reached through 1137 field 2) holds a typed value (_value). That is how the environment (weather, sun, time,
# location, exposure), the camera look (vignette, bloom, DOF, LUT), the ocean and the background are decoded BY NAME,
# without a schema: the scene's own Environment object (1027) stores the same values under bare field numbers.
# Without Oodle (no oo2core DLL found) the 31 compressed objects are counted as undecoded, never an error.

CLASSES = {
    1003: "people_posed", 1004: "scene_root", 1008: "sound", 1009: "background", 1010: "camera_settings",
    1011: "viewpoint", 1012: "clay_render", 1013: "group", 1015: "export_settings", 1016: "export_settings",
    1017: "export_settings", 1018: "export_settings", 1019: "export_settings", 1020: "export_settings",
    1027: "environment", 1028: "hdri", 1032: "area_light", 1033: "spot_light", 1034: "material_library",
    1036: "material_emissive", 1037: "material_standard", 1048: "material_foliage", 1054: "media_other",
    1062: "media_image", 1069: "tree", 1070: "people_animated", 1071: "object", 1076: "tree_growth", 1078: "plant",
    1079: "grass", 1084: "ocean", 1092: "particle", 1097: "media_object_list", 1098: "project_settings",
    1110: "media_pose_track", 1112: "media_value", 1114: "media_property_track", 1117: "water_volume",
    1141: "import_settings", 1144: "material_car_paint", 1145: "material_glass", 1150: "viewport",
    1151: "material_fabric", 1152: "texture", 1171: "render_style", 1806: "variant",
}
# the property-track targets worth decoding, by target class (the rest: viewport overlays, clay, render style)
TRACK_TARGETS = {"environment": "environment", "camera_settings": "camera", "ocean": "ocean", "background": "background",
                 "clay_render": "clay", "render_style": "style"}
WEATHER_KEYS = ("mWeather", "mCloudsCoverage", "mVCloudsEnabled", "mPrecipitationToggle", "mRainWetnessAdjust",
                "mSurfaceEffectsToggle", "mFogEnabled", "mFogDensity", "mFogHeight", "mWindEnabled", "mWindDirection",
                "mWindSpeedFactor", "mSeasonForVegetation", "mSeasonForWeather", "mGrowth")
SUN_KEYS = ("mDate", "mCoordinates", "mSunIntensity", "mSunUseTemperature", "mSunTemperature", "mSunSourceAngle",
            "mSunManualDirectionAzimuth", "mSunManualDirectionElevation", "mHDRIMode", "mSkyDomeHDRI",
            "mSkyDomeIntensity", "mSkyDomeAngle", "mBackdropHDRI", "mMoonIntensity", "mStarsIntensity")
EXPOSURE_KEYS = ("mAutoExposureToggle", "mAutoExposureBias", "mManualExposureBias", "mWhiteTemperature", "mWhiteTint",
                 "mLocalExposureStrength", "mGIIntensity", "mSkylightIntensityFactor")
CAMERA_KEYS = ("mFieldOfView", "mDofEnabled", "mDofAperture", "mDofFocusDistance", "mVignetteIntensity",
               "mConvolutionBloomIntensity", "mLensFlareIntensity", "mChromaticAberrationEnable", "mContrast",
               "mSaturation", "mSharpen", "mLutName", "mLutIntensity", "mUseCustom3DLut", "mPerspectiveCorrectionEnabled")
_ZERO_GUID = "0" * 32
# Limits on sizes read FROM the file (never trusted): Twinmotion writes Oodle chunks of 256 KiB (measured: every chunk
# of Serre's 16 multi-chunk objects), and its biggest object decompresses to 64 MiB (the painted grass); 1 GiB is a
# generous ceiling that still stops a corrupt size varint from asking for terabytes.
CHUNK_MAX = 256 * 1024
BODY_MAX = 1 << 30
OODLE_PAD = 64
PB_MAX_DEPTH = 48                  # deeper nesting is kept as bytes (Serre's deepest real message: 9 levels)


def _varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        if i >= len(b):
            raise ValueError("truncated varint")
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if not c & 0x80:
            return r, i
        if s > 63:
            raise ValueError("varint too long")


def pb_parse(b: bytes, depth: int = 0) -> list:
    """Schema-less protobuf: [(field, wire type, value)]. A length-delimited field becomes, in this order: a str when
    every byte is printable (property names, asset paths), a 32-hex guid when it is 16 other bytes (Twinmotion's guid
    fields), a nested list when it parses completely, else the bytes. The first rule can swallow a tiny message whose
    bytes happen to be printable ({12: 0.7} = b"e33s?"): _msg() re-parses such a str where a message is expected."""
    out, i, n = [], 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        fn, wt = key >> 3, key & 7
        if fn == 0:
            raise ValueError("field 0")
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            if i + 8 > n:
                raise ValueError("truncated fixed64")
            v = struct.unpack_from("<d", b, i)[0]
            i += 8
        elif wt == 5:
            if i + 4 > n:
                raise ValueError("truncated fixed32")
            v = struct.unpack_from("<f", b, i)[0]
            i += 4
        elif wt == 2:
            ln, i = _varint(b, i)
            if i + ln > n:
                raise ValueError("truncated field")
            raw = b[i:i + ln]
            i += ln
            v = _field_value(raw, depth)
        else:
            raise ValueError(f"wire type {wt}")
        out.append((fn, wt, v))
    return out


def _field_value(raw: bytes, depth: int):
    if not raw:
        return ""
    if all(32 <= c < 127 for c in raw) and len(raw) >= 2:
        return raw.decode("ascii")
    if len(raw) == 16:
        return ("guid", raw.hex())
    try:
        s = raw.decode("utf-8")
        if s.isprintable():
            return s                                  # accented names ("élément") are not ASCII
    except UnicodeDecodeError:
        pass
    if depth < PB_MAX_DEPTH and len(raw) < (4 << 20):           # a 40 KB thumbnail is tried and fails fast; never a big archive
        try:
            return pb_parse(raw, depth + 1)
        except (ValueError, struct.error):
            pass
    return bytes(raw)


def _msg(v) -> list:
    """v as a message: a list stays, a str that is really a printable message is re-parsed, anything else is []."""
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            return pb_parse(v.encode("utf-8"), 1)
        except (ValueError, struct.error):
            return []
    return []


def _get(msg, fn: int) -> list:
    return [v for f, _w, v in (msg or []) if f == fn]


def _one(msg, fn: int, default=None):
    vals = _get(msg, fn)
    return vals[0] if vals else default


def _guid(v) -> str | None:
    """A guid field is {1: ("guid", hex)}; the all-zero guid is None (an empty reference)."""
    for x in _get(_msg(v), 1) if not isinstance(v, tuple) else [v]:
        if isinstance(x, tuple) and x[0] == "guid":
            return None if x[1] == _ZERO_GUID else x[1]
    return None


# --- Oodle (compressed blobs). Twinmotion and UE ship oo2core_<n>_win64.dll next to their .NET automation tools; it is
# loaded from the user's own install at run time, never copied into WebShip.
def oodle_dll() -> str | None:
    """Path of an oo2core *win64 DLL, or None. WEBSHIP_OODLE_DLL names one ("none" turns decompression off, e.g. tests);
    else the installed Twinmotion (registry), then every Epic Games install folder next to it."""
    import glob
    import os
    env = os.environ.get("WEBSHIP_OODLE_DLL")
    if env is not None:
        return env if env.lower() != "none" and os.path.isfile(env) else None
    roots = []
    try:
        exe, _ = twinmotion_command()
        roots.append(Path(exe).resolve().parents[3])        # <root>/Twinmotion/Binaries/Win64/<exe>
    except Exception:  # noqa: BLE001 - no Twinmotion registered (or not Windows): try the usual install folder
        pass
    epic = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Epic Games"
    if epic.is_dir():
        roots += sorted(p for p in epic.iterdir() if p.is_dir())
    pats = ("Engine/Binaries/DotNET/AutomationTool/oo2core_*_win64.dll",
            "Engine/Binaries/DotNET/UnrealBuildTool/oo2core_*_win64.dll",
            "Engine/Platforms/*/Binaries/DotNET/AutomationTool/AutomationScripts/oo2core_*_win64.dll")
    for root in roots:
        for pat in pats:
            hits = sorted(glob.glob(str(root / pat)))
            if hits:
                return hits[-1]
    return None


class _Oodle:
    def __init__(self, dll: str | None):
        self.fn = None
        if not dll:
            return
        try:
            import ctypes
            f = ctypes.WinDLL(dll).OodleLZ_Decompress
            f.restype = ctypes.c_ssize_t
            f.argtypes = [ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_int,
                          ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int]
            self.fn, self.ct = f, ctypes
        except (OSError, AttributeError):
            self.fn = None

    def decompress(self, src: bytes, size: int) -> bytes:
        """fuzzSafe = 1 (5th argument): Oodle then validates the stream instead of trusting it, so a corrupt .tm
        returns an error (0) rather than writing out of bounds and killing the process natively, which no except
        could catch. The output buffer gets OODLE_PAD spare bytes: Oodle 2.9 documents that decoders need none, the
        pad only guards against an older DLL found on the machine. Failure = ValueError (counted "unparsed")."""
        if not 0 < size <= CHUNK_MAX:
            raise ValueError(f"chunk size {size} outside 1..{CHUNK_MAX}")
        out = self.ct.create_string_buffer(size + OODLE_PAD)
        n = self.fn(src, len(src), out, size, 1, 0, 0, None, 0, None, None, None, 0, 3)
        if n != size:
            raise ValueError(f"Oodle returned {n} of {size} bytes")
        return out.raw[:n]


def blob_body(data: bytes, oodle: "_Oodle | None" = None) -> tuple[str, bytes | None]:
    """("message", protobuf bytes) | ("binary", archive bytes) | ("compressed", None: no Oodle) for one stored blob."""
    data = bytes(data)
    if len(data) < 6:
        raise ValueError("blob too short")
    hl = data[4]
    header = pb_parse(data[5:5 + hl])
    i = 5 + hl
    total, i = _varint(data, i)
    if total > len(data) - i:
        raise ValueError("blob length past the end of the data")
    if _one(header, 3, 0):
        if oodle is None or oodle.fn is None:
            return "compressed", None
        size, i = _varint(data, i)
        if not 0 < size <= BODY_MAX:
            raise ValueError(f"body size {size} outside 1..{BODY_MAX}")
        body = bytearray()
        # every size comes from the file: each chunk must fit the data left and the body left, and make progress
        # (a 0-byte chunk would spin this loop forever, and tm-step has no timeout)
        while len(body) < size:
            if i + 8 > len(data):
                raise ValueError("chunk header past the end of the data")
            cs, us = struct.unpack_from("<II", data, i)
            i += 8
            if not 0 < cs <= len(data) - i or not 0 < us <= min(CHUNK_MAX, size - len(body)):
                raise ValueError(f"bad chunk sizes ({cs} compressed, {us} raw)")
            body += oodle.decompress(data[i:i + cs], us)
            i += cs
        body = bytes(body)
    else:
        body = data[i:i + total]
    if body[:1] == b"\x00":
        n, j = _varint(body, 1)
        return "message", body[j:j + n]
    return "binary", body


def _class(msg) -> tuple[int | None, list]:
    """(outer class id, its block) of an object message."""
    top = _msg(_one(msg, 1))
    for f, _w, v in top:
        if f >= 1000 and isinstance(v, list):
            return f, v
    return None, []


def _own(block, cid: int) -> list:
    return _msg(_one(block, cid, []))


def _resolution(v) -> list | None:
    # stored as two fixed32 ints that the float decoder reads as denormals (1920 -> 2.69e-42)
    m = _msg(v)
    try:
        return [struct.unpack("<I", struct.pack("<f", float(_one(m, k))))[0] for k in (1, 2)]
    except (TypeError, struct.error):
        return None


def _ticks(t: int) -> str:
    """FDateTime ticks (100 ns since 0001-01-01) -> ISO text. Twinmotion's sun date, local time of the location."""
    import datetime
    try:
        return (datetime.datetime(1, 1, 1) + datetime.timedelta(microseconds=int(t) // 10)).isoformat(timespec="seconds")
    except (OverflowError, ValueError):
        return str(t)


def _vec(m, keys=(1, 2, 3)) -> list:
    return [round(float(_one(m, k, 0.0)), 6) for k in keys]


def _value(v, names: dict) -> object:
    """A 1112 value message -> plain JSON value. The oneof field says the type (measured on Serre's 217 properties):
    2 / 22 reference (guid -> the referenced object's name), 3 bool, 4 enum, 10 int, 12 float, 14 str, 15 colour rgba,
    16 vector, 18 transform, 19 date (ticks), 20 coordinates (longitude, latitude, altitude), 21 bytes."""
    m = _msg(v)
    if not m:
        return None
    f, _w, x = m[0]
    if f == 3:
        return bool(x)
    if f in (4, 10):
        return int(x)
    if f == 12:
        return round(float(x), 6)
    if f == 14:
        return x if isinstance(x, str) else ""
    if f == 15:
        return _vec(_msg(x), (1, 2, 3, 4))
    if f == 16:
        return _vec(_msg(x))
    if f == 19:
        return _ticks(_one(_msg(x), 1, 0))
    if f == 20:
        lon, lat, alt = _vec(_msg(x))
        return {"longitude": lon, "latitude": lat, "altitude": alt}
    if f in (2, 22):
        g = _guid(x)
        # the guid too: two HDRI objects can share a name (Serre imports spiaggia_di_mondello_2k twice), and
        # tm_hdri must follow the reference to the right one
        return None if g is None else {"ref": names.get(g) or g, "guid": g}
    if f == 18:
        t = _msg(x)
        return {"rotation": _vec(_msg(_one(t, 1)), (1, 2, 3, 4)), "position": _vec(_msg(_one(t, 2))),
                "scale": _vec(_msg(_one(t, 3)))}
    if f == 21:
        return {"bytes": len(x) if isinstance(x, (bytes, str)) else 0}
    return {"field": f}


def _embedded(msg, depth: int = 0) -> str | None:
    """The first "Embedded:<sha1>" string anywhere in a message (Serre's 1028 block: {2: {1: {2: {1: ...}}}})."""
    for _f, _w, v in msg or []:
        if isinstance(v, str) and v.startswith("Embedded:"):
            return v
        if isinstance(v, list) and depth < 8:
            found = _embedded(v, depth + 1)
            if found:
                return found
    return None


def _library_category(asset: str) -> str | None:
    """'/Game/Artifact/LibraryCloud/Vegetation/Trees/...' -> 'Vegetation/Trees'; '/Game/Library/Particles/Fire01/...'
    -> 'Particles/Fire01'; a Twinmotion-internal path (/Game/Twinmotion/...) -> None."""
    m = re.match(r"/Game/(?:Artifact/)?(?:LibraryCloud|Library)/([^/.]+)/([^/.]+)", asset or "")
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _collapse(per_media: dict) -> object:
    """{media: value} -> the value when every media agrees, else {"by_media": {...}}."""
    vals = list(per_media.values())
    if all(v == vals[0] for v in vals):
        return vals[0]
    return {"by_media": dict(sorted(per_media.items()))}


def inventory(tm_path: str | Path, oodle: "_Oodle | None | bool" = True) -> dict:
    """What the .tm holds, by object class, with the settings the Datasmith export drops decoded by name. Read-only.
    oodle: True = find the DLL (oodle_dll), False/None = don't decompress, or an _Oodle. JSON-safe; holds no file
    path of the machine (import-settings objects carry the author's folders: they are only counted)."""
    if oodle is True:
        oodle = _Oodle(oodle_dll())
    elif oodle is False:
        oodle = None
    path = Path(tm_path)
    con = _connect_ro(path)
    try:
        rows = con.execute("select guid, part, data from ObjectBlobs order by guid, part").fetchall()
        tables = {r[0]: con.execute(f'select count(*) from "{r[0]}"').fetchone()[0]
                  for r in con.execute("select name from sqlite_master where type='table'").fetchall()}
    finally:
        con.close()
    joined: dict = {}
    for guid, _part, data in rows:
        key = (bytes(guid).hex() if isinstance(guid, (bytes, bytearray, memoryview)) and len(guid) == 16
               else str(guid if not isinstance(guid, (bytes, bytearray, memoryview)) else bytes(guid).decode("ascii", "ignore")))
        joined.setdefault(key.replace("-", "").lower(), bytearray()).extend(bytes(data or b""))

    objs: dict = {}            # guid -> (class id, block)
    stats = {"objects": len(joined), "decoded": 0, "binary": 0, "compressed_undecoded": 0, "unparsed": 0}
    for g, data in joined.items():
        try:
            kind, body = blob_body(bytes(data), oodle)
        except (ValueError, IndexError, struct.error, MemoryError):
            stats["unparsed"] += 1
            continue
        if kind == "compressed":
            stats["compressed_undecoded"] += 1
            continue
        if kind == "binary":
            stats["binary"] += 1
            continue
        try:
            cid, block = _class(pb_parse(body))
        except (ValueError, struct.error, MemoryError, RecursionError):
            stats["unparsed"] += 1
            continue
        objs[g] = (cid, block)
        stats["decoded"] += 1

    names, kinds, hidden, library = {}, {}, {}, {}
    for g, (cid, block) in objs.items():
        base = _own(block, 1000)
        n = _one(base, 4)
        names[g] = n if isinstance(n, str) else ""
        k = CLASSES.get(cid, f"class_{cid}")
        kinds[k] = kinds.get(k, 0) + 1
        node = _own(block, 1001)
        if node and _one(node, 6, 1) == 0 and k != "scene_root":
            hidden[k] = hidden.get(k, 0) + 1
        cat = _library_category(_one(base, 1) if isinstance(_one(base, 1), str) else "")
        if cat:
            library[cat] = library.get(cat, 0) + 1

    def kind_of(g):
        return CLASSES.get(objs[g][0], "") if g in objs else ""

    def asset_of(block):
        a = _one(_own(block, 1000), 1)
        return a if isinstance(a, str) else ""

    out = {"schema": "webship-tm-inventory/1", "tables": tables, **stats, "oodle": bool(oodle and oodle.fn),
           "kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
           "hidden": hidden, "library": dict(sorted(library.items()))}

    # people: animated ones export as an EMPTY Actor (layer Character); posed ones are static meshes and survive
    people = []
    for g, (cid, block) in objs.items():
        if CLASSES.get(cid) == "people_animated":
            own = _own(block, cid)
            people.append({"guid": g, "name": names[g], "asset": asset_of(block),
                           "params": {str(f): v for f, _w, v in own if isinstance(v, (int, float))}})
    out["people_animated"] = people
    out["people_posed"] = kinds.get("people_posed", 0)
    trees = {}
    for g, (cid, block) in objs.items():
        if CLASSES.get(cid) == "tree":
            trees[names[g]] = trees.get(names[g], 0) + 1
    out["vegetation"] = {"trees": trees, "plants": kinds.get("plant", 0), "grass_scatter": kinds.get("grass", 0),
                         "tree_growth_meshes": kinds.get("tree_growth", 0),
                         "tree_growth_hidden": hidden.get("tree_growth", 0)}
    out["vehicles"] = {c: n for c, n in library.items() if c.startswith("Vehicles/")}
    out["sounds"] = kinds.get("sound", 0)
    out["particles"] = kinds.get("particle", 0)
    out["hdri"] = sorted(names[g] for g, (cid, _b) in objs.items() if CLASSES.get(cid) == "hdri")
    # each HDRI's image is a data blob named by an "Embedded:<sha1>" string in its own block (tm_hdri decodes it)
    out["hdri_objects"] = sorted(({"guid": g, "name": names[g], "data": _embedded(_own(b, cid))}
                                  for g, (cid, b) in objs.items() if CLASSES.get(cid) == "hdri"),
                                 key=lambda o: (o["name"], o["guid"]))
    out["water_volumes"] = kinds.get("water_volume", 0)

    # media and their per-image settings (property tracks -> named values)
    values = {g: _one(_own(b, 1112), 2) for g, (cid, b) in objs.items() if CLASSES.get(cid) == "media_value"}

    def track_value(block):
        ref = _guid(_one(_own(block, 1137), 2))
        return values.get(ref) if ref else None

    per: dict = {}             # section -> prop -> media -> value
    media = []
    for g, (cid, block) in objs.items():
        if CLASSES.get(cid) not in ("media_image", "media_other"):
            continue
        mname = names[g] or g[:8]
        item = {"name": mname, "kind": "image" if CLASSES.get(cid) == "media_image" else "other", "guid": g,
                "resolution": _resolution(_one(_own(block, 1134), 2)), "tracks": 0}
        for ref in _get(_own(block, 1135), 1):
            tg = _guid(ref)
            if not tg or tg not in objs:
                continue
            tcid, tblock = objs[tg]
            tk = CLASSES.get(tcid)
            if tk == "media_pose_track":
                pose = _value(track_value(tblock), names)
                if isinstance(pose, dict) and "position" in pose:
                    item["pose"] = pose
            elif tk == "media_property_track":
                own = _own(tblock, 1114)
                target = _guid(_one(own, 1))
                prop = _one(own, 2)
                section = TRACK_TARGETS.get(kind_of(target))
                if section and isinstance(prop, str):
                    per.setdefault(section, {}).setdefault(prop, {})[mname] = _value(track_value(tblock), names)
            item["tracks"] += 1
        media.append(item)
    out["media"] = sorted(media, key=lambda m: m["name"])
    settings = {sec: {p: _collapse(v) for p, v in sorted(props.items())} for sec, props in per.items()}
    out["settings"] = settings
    env = settings.get("environment", {})
    out["weather"] = {k: env[k] for k in WEATHER_KEYS if k in env}
    out["sun"] = {k: env[k] for k in SUN_KEYS if k in env}
    out["exposure"] = {k: env[k] for k in EXPOSURE_KEYS if k in env}
    out["camera"] = {k: settings.get("camera", {})[k] for k in CAMERA_KEYS if k in settings.get("camera", {})}
    out["ocean"] = settings.get("ocean", {})
    # the scene's own environment (what the viewport shows, before any media): only the two fields matched by value
    # to the named media tracks (Serre: field 4 = mCoordinates, field 5 = mDate on every image that keeps the default)
    for g, (cid, block) in objs.items():
        if CLASSES.get(cid) == "environment":
            own = _own(block, cid)
            c = _msg(_one(own, 4))
            d = _one(_msg(_one(own, 5)), 1)
            scene = {}
            if c:
                lon, lat, alt = _vec(c)
                scene["mCoordinates"] = {"longitude": lon, "latitude": lat, "altitude": alt}
            if isinstance(d, int):
                scene["mDate"] = _ticks(d)
            out["scene_environment"] = scene
            break
    return out


def sound_settings(tm_path: str | Path, oodle: "_Oodle | None | bool" = True) -> dict:
    """{guid: {"volume": float, "radius_m": float}} of every sound emitter (class 1008) the .tm decodes. Block 1008 of the
    object: field 3 = range (default 15.0), field 4 = volume (default 1.0); measured on two projects (see tmsounds.py).
    {} when the blobs cannot be decompressed (no Oodle DLL): the caller uses its defaults. Read-only."""
    if oodle is True:
        oodle = _Oodle(oodle_dll())
    elif oodle is False:
        oodle = None
    con = _connect_ro(Path(tm_path))
    try:
        rows = con.execute("select guid, part, data from ObjectBlobs order by guid, part").fetchall()
    finally:
        con.close()
    joined: dict = {}
    for guid, _part, data in rows:
        key = (bytes(guid).hex() if isinstance(guid, (bytes, bytearray, memoryview)) and len(guid) == 16
               else str(guid if not isinstance(guid, (bytes, bytearray, memoryview)) else bytes(guid).decode("ascii", "ignore")))
        joined.setdefault(key.replace("-", "").lower(), bytearray()).extend(bytes(data or b""))
    out = {}
    for g, data in joined.items():
        try:
            kind, body = blob_body(bytes(data), oodle)
            if body is None or kind in ("compressed", "binary"):
                continue
            cid, block = _class(pb_parse(body))
            if CLASSES.get(cid) != "sound":
                continue
            own = _own(block, cid)
            rad, vol = _one(own, 3), _one(own, 4)
        except (ValueError, IndexError, struct.error, MemoryError, RecursionError):
            continue
        if isinstance(rad, (int, float)) and isinstance(vol, (int, float)):
            out[g] = {"volume": round(float(vol), 4), "radius_m": round(float(rad), 3)}
    return out


def inventory_summary(inv: dict) -> dict:
    """The part of inventory() kept in intake.json "twinmotion"."inventory": counts and the decoded settings, without
    the per-property dump (that stays in reports/tm_survey.json)."""
    keep = ("objects", "decoded", "binary", "compressed_undecoded", "unparsed", "oodle", "kinds", "hidden",
            "people_posed", "vegetation", "vehicles", "sounds", "particles", "hdri", "water_volumes", "weather", "sun",
            "exposure", "camera", "ocean", "scene_environment")
    out = {k: inv[k] for k in keep if k in inv}
    out["people_animated"] = [{"name": p["name"], "asset": p["asset"].rsplit("/", 1)[-1].split(".")[0]}
                              for p in inv.get("people_animated", [])]
    # the media_other objects (class 1054: same media base, no name, not decoded: videos or panoramas?) are only counted
    # the pose (UE cm + quaternion) stays: tour.py turns an image the export dropped into a tour stop
    out["media"] = [{"name": m["name"], "has_pose": "pose" in m,
                     **({"pose": {k: m["pose"][k] for k in ("position", "rotation") if k in m["pose"]}} if "pose" in m else {})}
                    for m in inv.get("media", []) if m["kind"] == "image"]
    out["media_other"] = sum(1 for m in inv.get("media", []) if m["kind"] != "image")
    return out
