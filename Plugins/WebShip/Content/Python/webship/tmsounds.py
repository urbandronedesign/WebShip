"""Twinmotion sound emitters -> WAV files + their settings (pure Python: no `unreal`, runs in Tests/test_tmsounds.py).

Twinmotion's Datasmith export drops a sound emitter: it arrives as an EMPTY actor tagged Twinmotion.ResourceID.<GUID>.
The .tm names the asset (tmfile.anchors: /Game/Artifact/LibraryCloud/Sounds/Nature/SW_FountainA_Cue_<hash>.SW_FountainA_Cue)
and holds the emitter's settings (tmfile.sound_settings). The audio itself is in Twinmotion's LOCAL library cache, a
cue (SW_<Base>_Cue_<hash>.uasset, no audio) next to the SoundWave (SW_<Base>_<hash>.uasset) which embeds the original
RIFF/WAVE. So a sound plays only if it was downloaded on this PC; one that is not is reported missing, never a failure.

    resolve(asset)                         -> Path of the SoundWave .uasset in the cache, or None
    extract_wav(uasset, out_wav)           -> {"seconds", "channels", "rate", "bits"}  (the embedded WAV, copied byte for byte)
    collect(tm_path, by_guid, out_dir)     -> [row]  one per DISTINCT sound; the WAV is written once, however many emitters

CONTRACT (the reader of effects.json is the web export; nothing here is committed: the WAVs are Epic's library sounds
and live in the project folder only):

    <Project>/WebShip/audio/<id>.wav       mono/stereo PCM as Twinmotion ships it, <id> = [A-Za-z0-9_] (FountainA)
    <Project>/WebShip/effects.json "audio": [{
        "name":         display name of the emitter ("Fountain A"),
        "position":     [x, y, z] glTF metres (same frame as the effects),
        "rotation_yaw": degrees about glTF +Y,
        "asset":        "/Game/Artifact/LibraryCloud/Sounds/..." or null (label fallback: no .tm),
        "sound":        display name of the sound ("FountainA"),
        "file":         "audio/<id>.wav" relative to <Project>/WebShip/, or null when the sound is not in the cache,
        "volume":       linear gain, 1.0 = as recorded (from the .tm when it could be read, else 1.0),
        "radius_m":     distance at which it is inaudible (from the .tm, else a per-category default),
        "loop":         true  (Twinmotion ambient sounds always loop),
        "source":       "tm" | "label" | "blender"   (where the asset came from; "blender" = a Speaker of a Blender intake)}]

Per-emitter settings are read from the sound object's own class block 1008 of the .tm: {1: 1 (flag), 2: 0, 3: range in
metres (15.0 by default), 4: volume (1.0 by default), 5: 0.0, 6: 1}. Measured on two projects: every untouched emitter
has 15.0 / 1.0 and an emitter the author changed shows its own values (273.8 / 0.25), so fields 3 and 4 are carried;
the unit of 3 is inferred (the default 15 is a believable range in metres), not documented.
"""

from __future__ import annotations

import os
import re
import struct
from pathlib import Path

DEFAULT_VOLUME = 1.0
DEFAULT_RADIUS_M = 15.0
CATEGORY_RADIUS_M = {"Nature": 20.0, "People": 15.0}     # used only when the .tm gave no range
MAX_RADIUS_M = 1000.0                                    # a range beyond this is a corrupt read, not a setting
AUDIO_DIR = "audio"                                      # under <Project>/WebShip/

_CUE_RE = re.compile(r"^SW_(?P<base>.+?)_Cue(?:_[0-9A-Fa-f]{16})?$")
_WAVE_NAME_RE = re.compile(rb"SW_[A-Za-z0-9_]+?_[0-9A-F]{16}")


def safe_id(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name or "").strip("_")
    return s or "sound"


def library_roots() -> list:
    """Twinmotion's local library roots: %LOCALAPPDATA%\\Twinmotion*\\Library (2026.2 may use another folder name)."""
    base = os.environ.get("LOCALAPPDATA")
    if not base or not os.path.isdir(base):
        return []
    out = []
    try:
        for d in sorted(Path(base).iterdir()):
            if d.name.lower().startswith("twinmotion") and (d / "Library").is_dir():
                out.append(d / "Library")
    except OSError:
        pass
    return out


def _split(asset_path: str):
    """'/Game/A/B/SW_X_Cue_H.SW_X_Cue' -> ('A/B', 'SW_X_Cue_H') or None."""
    m = re.match(r"^/Game/(.+)/([^/.]+)(?:\.[^/]*)?$", (asset_path or "").strip())
    return (m.group(1), m.group(2)) if m else None


def category(asset_path: str) -> str | None:
    m = re.search(r"/Sounds/([^/]+)/", asset_path or "")
    return m.group(1) if m else None


def _has_wav(p: Path) -> bool:
    try:
        return find_riff(p.read_bytes()) is not None
    except OSError:
        return False


def resolve(asset_path: str, roots: list | None = None) -> Path | None:
    """The cache file of the SoundWave behind a sound asset (a cue, or the wave itself), None when it is not cached.
    Looked up by the wave's package name read from the cue's bytes first, then by the base name in the same folder
    (SW_<Base>_<hash>.uasset, never the _Cue one)."""
    sp = _split(asset_path)
    if not sp:
        return None
    rel, stem = sp
    for root in (library_roots() if roots is None else roots):
        folder = Path(root) / rel.replace("/", os.sep)
        if not folder.is_dir():
            continue
        own = folder / (stem + ".uasset")
        m = _CUE_RE.match(stem)
        if not m:                                   # not a cue: the asset itself may be the wave
            if own.is_file() and _has_wav(own):
                return own
            continue
        if own.is_file():
            try:
                for n in _WAVE_NAME_RE.findall(own.read_bytes()):
                    name = n.decode("ascii")
                    if "_Cue_" in name:
                        continue
                    f = folder / (name + ".uasset")
                    if f.is_file() and _has_wav(f):
                        return f
            except OSError:
                pass
        base = m.group("base")
        for f in sorted(folder.glob(f"SW_{base}_*.uasset")):
            if "_Cue" in f.stem[len("SW_" + base):]:
                continue
            if re.fullmatch(r"SW_" + re.escape(base) + r"_[0-9A-Fa-f]{16}", f.stem) and _has_wav(f):
                return f
    return None


def find_riff(data: bytes) -> tuple | None:
    """(start, end) of the first embedded RIFF/WAVE whose declared length fits in the data, else None."""
    i = data.find(b"RIFF")
    while i != -1:
        if data[i + 8:i + 12] == b"WAVE" and i + 12 <= len(data):
            n = struct.unpack_from("<I", data, i + 4)[0] + 8
            if n >= 44 and i + n <= len(data):
                return i, i + n
        i = data.find(b"RIFF", i + 4)
    return None


def wav_info(wav: bytes) -> dict:
    """{"seconds", "channels", "rate", "bits"} from the fmt and data chunks of a RIFF/WAVE."""
    pos, ch, rate, bits, size = 12, 0, 0, 0, 0
    while pos + 8 <= len(wav):
        cid, n = wav[pos:pos + 4], struct.unpack_from("<I", wav, pos + 4)[0]
        if cid == b"fmt ":
            _fmt, ch, rate, _br, _ba, bits = struct.unpack_from("<HHIIHH", wav, pos + 8)
        elif cid == b"data":
            size = min(n, len(wav) - pos - 8)
            break
        pos += 8 + n + (n & 1)
    if not (ch and rate and bits):
        raise ValueError("the embedded WAV has no fmt chunk")
    return {"seconds": round(size / (rate * ch * bits / 8), 3), "channels": ch, "rate": rate, "bits": bits}


def extract_wav(uasset: str | Path, out_path: str | Path) -> dict:
    """Write the RIFF/WAVE embedded in a SoundWave .uasset to out_path. Raises ValueError when there is none."""
    data = Path(uasset).read_bytes()
    span = find_riff(data)
    if not span:
        raise ValueError(f"{Path(uasset).name}: no embedded WAV (a cue, or a compressed sound)")
    wav = data[span[0]:span[1]]
    info = wav_info(wav)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not (out.is_file() and out.stat().st_size == len(wav)):      # idempotent: a re-run keeps the file
        out.write_bytes(wav)
    return info


def sound_name(asset_path: str) -> str:
    """'.../SW_FountainA_Cue_ABFC73F207662765.SW_FountainA_Cue' -> 'FountainA'."""
    sp = _split(asset_path)
    stem = sp[1] if sp else ""
    m = _CUE_RE.match(stem)
    if m:
        return m.group("base")
    return re.sub(r"^(SW|BP)_", "", re.sub(r"_[0-9A-Fa-f]{16}$", "", stem))


def default_radius(asset: str | None) -> float:
    return CATEGORY_RADIUS_M.get(category(asset or "") or "", DEFAULT_RADIUS_M)


def collect(tm_path, anchors_by_guid: dict, out_dir: str | Path, roots: list | None = None) -> list:
    """One row per distinct sound asset of anchors_by_guid ({guid: {"asset", "name"}}; entries that are not a sound are
    ignored): {"asset", "id", "sound", "file": "audio/<id>.wav" | None, "missing": bool, "reason", "guids": [...],
    "seconds", "channels", "rate"}. out_dir = <Project>/WebShip/audio; the WAV is written once per sound. A sound that
    is not in the local cache (or has no embedded WAV) is flagged missing; nothing raises for it. tm_path is only
    informational here (the settings are read by tmfile.sound_settings)."""
    out_dir = Path(out_dir)
    rows: dict = {}
    ids: dict = {}                                   # id -> asset, so two assets never share a file
    for guid, info in sorted(anchors_by_guid.items()):
        asset = (info or {}).get("asset") or ""
        if "/Sounds/" not in asset:
            continue
        row = rows.get(asset)
        if row:
            row["guids"].append(guid)
            continue
        base = safe_id(sound_name(asset))
        sid, k = base, 2
        while ids.get(sid, asset) != asset:
            sid, k = f"{base}_{k}", k + 1
        ids[sid] = asset
        row = {"asset": asset, "id": sid, "sound": sound_name(asset), "file": None, "missing": True, "reason": "",
               "guids": [guid], "seconds": None, "channels": None, "rate": None}
        rows[asset] = row
        src = resolve(asset, roots)
        if src is None:
            row["reason"] = "not in the local Twinmotion library cache (download it in Twinmotion on this PC)"
            continue
        try:
            wi = extract_wav(src, out_dir / f"{sid}.wav")
        except (ValueError, OSError) as e:
            row["reason"] = str(e)
            continue
        row.update({"file": f"{AUDIO_DIR}/{sid}.wav", "missing": False, "seconds": wi["seconds"],
                    "channels": wi["channels"], "rate": wi["rate"]})
    return list(rows.values())


def audio_row(a: dict, sound: dict | None, position: list, yaw: float) -> dict:
    """The effects.json "audio" entry of an anchor `a` (effects._anchor dict) given its collected sound row (or None)
    and its settings a["sound_settings"] ({"volume", "radius_m"} from the .tm, or absent)."""
    st = a.get("sound_settings") or {}
    asset = a.get("asset")
    vol = st.get("volume")
    rad = st.get("radius_m")
    return {"name": a["name"], "position": position, "rotation_yaw": yaw, "asset": asset,
            "sound": (sound or {}).get("sound") or (sound_name(asset) if asset else a["name"]),
            "file": (sound or {}).get("file"),
            "volume": round(float(vol), 4) if isinstance(vol, (int, float)) else DEFAULT_VOLUME,
            "radius_m": round(float(rad), 3) if isinstance(rad, (int, float)) and 0 < rad <= MAX_RADIUS_M
            else default_radius(asset),
            "loop": True, "source": a.get("source") if a.get("source") in ("tm", "label", "blender") else "label"}
