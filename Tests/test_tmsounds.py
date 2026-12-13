"""Twinmotion sound emitters -> WAV + effects.json (webship/tmsounds.py, effects.attach_sounds / write_json), no Unreal.
Run with the engine Python:

    python Tests/test_tmsounds.py

A synthetic library cache (a cue .uasset without audio next to a SoundWave .uasset that embeds a RIFF/WAVE), then, when
this PC has Twinmotion's real cache and the Serre .tm files, a live check (skipped otherwise).
"""

import json
import os
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import effects, tmsounds  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def wav(seconds=0.5, rate=8000, ch=1):
    data = b"\x01\x00" * int(rate * seconds) * ch
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ch * 2, ch * 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def uasset(payload=b""):
    return b"\xc1\x83\x2a\x9e" + b"\x00" * 40 + b"RIFFjunk-not-a-wave" + b"\x00" * 9 + payload + b"\x00" * 30


HASH_C, HASH_W = "ABFC73F207662765", "6E2256D9F54176C2"
ASSET = f"/Game/Artifact/LibraryCloud/Sounds/Nature/SW_FountainA_Cue_{HASH_C}.SW_FountainA_Cue"
ASSET_B = "/Game/Artifact/LibraryCloud/Sounds/Nature/SW_CalmForestB_Cue_C363B5BE44208C50.SW_CalmForestB_Cue"
GUID_1, GUID_2, GUID_3 = "a" * 32, "b" * 32, "c" * 32

with tempfile.TemporaryDirectory() as td:
    lib = Path(td) / "Twinmotion" / "Library"
    folder = lib / "Artifact" / "LibraryCloud" / "Sounds" / "Nature"
    folder.mkdir(parents=True)
    w = wav(0.5, 8000, 1)
    (folder / f"SW_FountainA_{HASH_W}.uasset").write_bytes(uasset(w))
    # the cue names its wave (as the real one does); it has no audio itself
    (folder / f"SW_FountainA_Cue_{HASH_C}.uasset").write_bytes(b"\x00" * 20 + f"SW_FountainA_{HASH_W}".encode() + b"\x00" * 20)
    roots = [lib]

    check("safe_id", tmsounds.safe_id("Calm Forest-A!") == "Calm_Forest_A")
    check("sound_name", tmsounds.sound_name(ASSET) == "FountainA")
    got = tmsounds.resolve(ASSET, roots)
    check("resolve: the wave, not the cue", got is not None and got.name == f"SW_FountainA_{HASH_W}.uasset", str(got))
    check("resolve: not cached", tmsounds.resolve(ASSET_B, roots) is None)
    check("resolve: not a /Game path", tmsounds.resolve("nonsense", roots) is None)
    # no name in the cue: found by the base name in the folder
    (folder / f"SW_FountainA_Cue_{HASH_C}.uasset").write_bytes(b"\x00" * 50)
    check("resolve: by base name", tmsounds.resolve(ASSET, roots) is not None)

    out = Path(td) / "audio" / "x.wav"
    info = tmsounds.extract_wav(got, out)
    check("extract_wav: bytes identical", out.read_bytes() == w)
    check("extract_wav: info", info["channels"] == 1 and info["rate"] == 8000 and abs(info["seconds"] - 0.5) < 0.01, str(info))
    try:
        tmsounds.extract_wav(folder / f"SW_FountainA_Cue_{HASH_C}.uasset", Path(td) / "none.wav")
        check("extract_wav: no audio raises", False)
    except ValueError:
        check("extract_wav: no audio raises", True)

    pdir = Path(td) / "Proj"
    by_guid = {GUID_1: {"asset": ASSET, "name": "Fountain A"}, GUID_2: {"asset": ASSET, "name": "Fountain A"},
               GUID_3: {"asset": ASSET_B, "name": "Calm Forest B"}, "d" * 32: {"asset": "/Game/Library/Particles/Fire01/NS", "name": "x"}}
    rows = tmsounds.collect(None, by_guid, pdir / "WebShip" / "audio", roots)
    byid = {r["id"]: r for r in rows}
    check("collect: two distinct sounds (the particle ignored)", set(byid) == {"FountainA", "CalmForestB"}, str(list(byid)))
    check("collect: one file for two emitters", len(byid["FountainA"]["guids"]) == 2 and byid["FountainA"]["file"] == "audio/FountainA.wav")
    check("collect: wav written", (pdir / "WebShip" / "audio" / "FountainA.wav").read_bytes() == w)
    check("collect: missing flagged, no file", byid["CalmForestB"]["missing"] and byid["CalmForestB"]["file"] is None
          and "cache" in byid["CalmForestB"]["reason"])
    check("collect: only one wav on disk", [p.name for p in (pdir / "WebShip" / "audio").iterdir()] == ["FountainA.wav"])

    # effects: attach_sounds + write_json (anchors as effects._anchor makes them)
    def anchor(name, guid, asset, source, loc):
        return {"label": name, "guid": guid, "kind": "audio", "type": None, "name": name, "asset": asset, "source": source,
                "loc": loc, "rot": [0, 90, 0], "scale": 1.0, "actor": None}
    anchors = [anchor("Fountain A", GUID_1, ASSET, "tm", [100, 200, 300]),
               anchor("Calm Forest B", GUID_3, ASSET_B, "tm", [0, 0, 0]),
               anchor("Birds", GUID_2, None, "label", [0, 0, 0])]
    # settings by hand (what tmfile.sound_settings returns), since the synthetic .tm is not a real one
    rep = effects.attach_sounds(anchors, {}, str(pdir), roots)
    check("attach_sounds: report", rep["missing"] == [ASSET_B] and rep["no_asset"] == ["Birds"], str(rep["missing"]))
    anchors[0]["sound_settings"] = {"volume": 0.25, "radius_m": 273.817}
    path = effects.write_json(str(pdir), anchors)
    data = json.load(open(path, encoding="utf-8"))
    a0, a1, a2 = data["audio"]
    check("json: keys kept", {"name", "position", "asset"} <= set(a0))
    check("json: new keys", {"rotation_yaw", "sound", "file", "volume", "radius_m", "loop", "source"} <= set(a0), str(a0))
    check("json: values", a0["file"] == "audio/FountainA.wav" and a0["sound"] == "FountainA" and a0["volume"] == 0.25
          and a0["radius_m"] == 273.817 and a0["loop"] is True and a0["source"] == "tm" and a0["rotation_yaw"] == -90.0
          and a0["position"] == [1.0, 3.0, 2.0], str(a0))
    check("json: missing sound has file null and Nature default range", a1["file"] is None and a1["radius_m"] == 20.0
          and a1["volume"] == 1.0, str(a1))
    check("json: label fallback", a2["asset"] is None and a2["file"] is None and a2["source"] == "label" and a2["radius_m"] == 15.0
          and a2["sound"] == "Birds", str(a2))
    # idempotent
    effects.attach_sounds(anchors, {}, str(pdir), roots)
    check("attach_sounds idempotent", (pdir / "WebShip" / "audio" / "FountainA.wav").read_bytes() == w)

    # tm_path: source_tm first, then twinmotion.path; a missing file is None
    f = Path(td) / "a.tm"
    f.write_bytes(b"x")
    check("tm_path: source_tm", effects.tm_path({"source_tm": str(f)}) == str(f))
    check("tm_path: twinmotion.path", effects.tm_path({"twinmotion": {"path": str(f)}}) == str(f))
    check("tm_path: missing", effects.tm_path({"source_tm": str(f) + "x"}) is None)

# live: the real cache and the real .tm files
TM1 = Path(r"E:\zaki\WS VR Serre 2026\GRP01\groupe 1 13h29\Content\LE VRAI TRUC.tm")
TM3 = Path(r"E:\zaki\WS VR Serre 2026\GRP03\workshop rendu final groupe 3\Content\serre groupe 3 new avec eau etc.tm")
if tmsounds.library_roots() and TM1.is_file():
    from webship import tmfile
    a = {g: v for g, v in tmfile.anchors(TM1).items() if "/Sounds/" in v["asset"]}
    with tempfile.TemporaryDirectory() as td:
        rows = tmsounds.collect(TM1, a, td)
        by = {r["id"]: r for r in rows}
        check("live: 4 emitters, 3 sounds", len(a) == 4 and len(rows) == 3, str(list(by)))
        if not any(r["missing"] for r in rows):
            check("live: durations", abs(by["CalmForestA"]["seconds"] - 30.4) < 0.1 and abs(by["FountainA"]["seconds"] - 15.1) < 0.1
                  and abs(by["FarTalkingCrowd"]["seconds"] - 29.3) < 0.1, str({k: v["seconds"] for k, v in by.items()}))
            check("live: mono 44.1k", all(r["channels"] == 1 and r["rate"] == 44100 for r in rows))
        else:
            print("SKIP live durations: a sound is not in this PC's cache")
        try:
            st = tmfile.sound_settings(TM1)
        except Exception as e:  # noqa: BLE001
            st = {}
            print("SKIP live settings:", e)
        if st:
            vals = sorted((v["volume"], v["radius_m"]) for v in st.values())
            check("live: settings read (the edited forest, the defaults)", (0.25, 273.817) in vals and vals.count((1.0, 15.0)) == 3, str(vals))
    if TM3.is_file():
        a3 = {g: v for g, v in tmfile.anchors(TM3).items() if "/Sounds/" in v["asset"]}
        with tempfile.TemporaryDirectory() as td:
            rows = tmsounds.collect(TM3, a3, td)
            check("live: Calm Forest B reported missing, no raise", len(rows) == 1 and rows[0]["missing"] and rows[0]["file"] is None, str(rows))
else:
    print("SKIP live checks: no Twinmotion library cache or no test .tm on this PC")

print()
print("FAILED: " + ", ".join(failures) if failures else "all passed")
sys.exit(1 if failures else 0)
