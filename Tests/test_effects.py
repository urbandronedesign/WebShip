"""Twinmotion effect anchors (webship/tmfile.py anchors/classify, webship/effects.py labels + effects.json), no Unreal.
Run with the engine Python:

    python Tests/test_effects.py

The .tm is a hand-made SQLite file with an ObjectBlobs table and blobs laid out as the F1-0 spike read them in Serre
(Docs/notes/twinmotion-particles-2026-12-11.md): "TMBL", the object guid, a length-prefixed ASCII asset path, then the
0x22-tagged length-prefixed display name. Only that much of the layout is known, so the reader is also held to a
malformed blob, a blob with no /Game/ path and a path glued to a printable tag byte.
"""

import json
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import effects, tmfile  # noqa: E402

CAT = effects.load_catalog()
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def blob(guid: str, asset: str | None, name: str, tail: bytes = b"") -> bytes:
    """TMBL + field 1 (tag 0x0a, len 0x10, the guid) + [asset path, length-prefixed] + 0x22 name + some binary."""
    b = b"TMBL" + b"\x0a\x10" + uuid.UUID(guid).bytes
    if asset is not None:
        a = asset.encode("ascii")
        b += b"\x12" + bytes([len(a)]) + a
    n = name.encode("utf-8")
    return b + b"\x22" + bytes([len(n)]) + n + tail + b"\x00\x01\x02" * 4


G_FALL = "1be23705-477b-7fa0-05fe-e8b55ce9f58b"
G_SOUND = "9c48f3d5-4430-8bd0-1667-13bbeaeff5fe"
G_GLUE = "2c24699b-0000-4000-8000-000000000001"
G_NOPATH = "2c24699b-0000-4000-8000-000000000002"
G_BAD = "2c24699b-0000-4000-8000-000000000003"
G_FOLDER = "2c24699b-0000-4000-8000-000000000004"
FALL = "/Game/Library/Particles/Waterfall01/NS_WaterFall01"
SOUND = "/Game/Artifact/LibraryCloud/Sounds/Nature/SW_FountainA_Cue_ABFC73F207662765.SW_FountainA_Cue"

with tempfile.TemporaryDirectory() as tmp:
    tm = Path(tmp) / "t.tm"
    con = sqlite3.connect(tm)
    con.execute("create table ObjectBlobs(guid text, part integer, data blob)")
    rows = [
        (G_FALL, 0, blob(G_FALL, FALL, "Waterfall")),
        (G_SOUND, 0, blob(G_SOUND, SOUND, "Fountain A")),
        # a path followed directly by a printable tag byte ('*' = 0x2a): no separator, the length prefix trims it
        (G_GLUE, 0, b"TMBL\x12" + bytes([len(FALL)]) + FALL.encode() + b"*\x05hello" + b"\x22\x05Fire!" + b"\x00" * 8),
        (G_NOPATH, 0, b"TMBL\x0a\x10" + b"\x00" * 16 + b"\x22\x04Lamp\x00\x01"),              # no /Game/ path: left out
        (G_BAD, 0, b"TMBL\x12\xff/Game/Library/Particles/Fire01"),                              # truncated, no name
        (G_FOLDER, 0, blob(G_FOLDER, "/Game/Library/Particles/NewThing01/NS_X", "New thing")),
    ]
    # the same object stored in two parts is joined (the second half of the name is only in part 1)
    whole = blob("3d000000-0000-4000-8000-000000000005", "/Game/Library/Particles/Steam/NS_Smoke", "Steam")
    rows += [("3d000000-0000-4000-8000-000000000005", 0, whole[:30]), ("3d000000-0000-4000-8000-000000000005", 1, whole[30:])]
    con.executemany("insert into ObjectBlobs values (?,?,?)", rows)
    con.commit()
    con.close()

    a = tmfile.anchors(tm)
    check("anchors: waterfall path + name", a.get(G_FALL.replace("-", "")) == {"asset": FALL, "name": "Waterfall"}, a.get(G_FALL.replace("-", "")))
    check("anchors: sound path + name", a.get(G_SOUND.replace("-", "")) == {"asset": SOUND, "name": "Fountain A"}, a.get(G_SOUND.replace("-", "")))
    g = a.get(G_GLUE.replace("-", ""), {})
    check("anchors: path glued to a tag byte is trimmed by its length prefix", g.get("asset") == FALL, g)
    check("anchors: blob without a /Game/ path is left out", G_NOPATH.replace("-", "") not in a)
    b = a.get(G_BAD.replace("-", ""), {})
    check("anchors: truncated blob does not raise and gives no name", b.get("name", "") == "", b)
    p = a.get("3d000000000040008000000000000005", {})
    check("anchors: parts are joined in order", p.get("asset") == "/Game/Library/Particles/Steam/NS_Smoke", p)
    check("anchors: keys are 32 lowercase hex", all(len(k) == 32 and k == k.lower() and "-" not in k for k in a))

    notsqlite = Path(tmp) / "x.tm"
    notsqlite.write_bytes(b"not a database")
    try:
        tmfile.anchors(notsqlite)
        check("anchors: a non-SQLite file raises", False)
    except Exception:
        check("anchors: a non-SQLite file raises", True)

# classify: the spike's folders
cases = {
    "/Game/Library/Particles/Waterfall01/NS_WaterFall01": ("particle", "waterfall"),
    "/Game/Library/Particles/Fire01/NS_Fire": ("particle", "fire"),
    "/Game/Library/Particles/Fire02/NS_Fire": ("particle", "fire"),
    "/Game/Library/Particles/Fire_CandleFlame/M_Candle": ("particle", "candle"),
    "/Game/Library/Particles/Fire_Ethanol/T_Flame": ("particle", "fire"),
    "/Game/Library/Particles/Fire_IndoorWood/NS_Wood": ("particle", "fire"),
    "/Game/Library/Particles/Smoke01_Red/NS_Smoke": ("particle", "smoke"),
    "/Game/Library/Particles/Smoke01/NS_Smoke": ("particle", "smoke"),
    "/Game/Library/Particles/SmokeStatic/M_Smoke": ("particle", "smoke"),
    "/Game/Library/Particles/Steam/NS_ChimneySmoke": ("particle", "steam"),
    "/Game/Library/Particles/WaterJet/BP_01": ("particle", "water_jet"),
    "/Game/Library/Particles/AnimatedWaterJet/BP_02": ("particle", "water_jet"),
    "/Game/Library/Particles/ShowerWater01/NS_Shower": ("particle", "water_jet"),
    "/Game/Library/Particles/DrippingWater01/NS_Drip": ("particle", "water_jet"),
    "/Game/Library/Particles/Fog01/NS_Fog": ("particle", "fog"),
    "/Game/Library/Particles/Fog02/NS_Fog": ("particle", "fog"),
    "/Game/Library/Particles/FogCards/Round": ("particle", "fog"),
    "/Game/Library/Particles/GroundFog/NS_Mist": ("particle", "fog"),
    "/Game/Library/Particles/Confetti/BP_Aces": ("particle", "confetti"),
    "/Game/Library/Particles/NewThing01/NS_X": ("particle", None),
    SOUND: ("audio", None),
    "/Game/Library/Props/SM_Chair": ("other", None),
}
bad = {p: (tmfile.classify(p, CAT)["kind"], tmfile.classify(p, CAT)["type"]) for p, want in cases.items()
       if (tmfile.classify(p, CAT)["kind"], tmfile.classify(p, CAT)["type"]) != want}
check("classify: every folder of the spike", not bad, bad)
check("classify: folder is reported", tmfile.classify(FALL, CAT)["folder"] == "Waterfall01")

# label fallback
check("label: Waterfall -> waterfall", effects.classify_label("Waterfall", CAT) == {"kind": "particle", "type": "waterfall", "entry": "waterfall"})
check("label: Waterfall_2 (pattern)", effects.classify_label("Waterfall_2", CAT)["type"] == "waterfall")
check("label: flame_1 is a card, not an actor label", effects.classify_label("flame_1", CAT)["kind"] == "none")
fc = effects.classify_label("flame_1", CAT, card=True)
check("label: flame_1 card -> fire (fire_card entry)", fc["type"] == "fire" and fc["entry"] == "fire_card", fc)
check("label: a card never matches an actor entry", effects.classify_label("Waterfall", CAT, card=True)["kind"] == "none")
fa = effects.classify_label("Fountain_A", CAT)
check("label: Fountain_A is audio, also the default fountain jet", fa["kind"] == "audio" and fa.get("also_type") == "fountain", fa)
check("label: Far_talking_crowd is audio only", effects.classify_label("Far_talking_crowd", CAT) == {"kind": "audio", "type": None})
check("label: a plain label is nothing", effects.classify_label("Chair_12", CAT)["kind"] == "none")
check("label: tree 'Leaves' stays a tree", effects.classify_label("Leaves", CAT)["kind"] == "none")

# the UE -> glTF frame, against lights_export / collision_export.to_gltf: (x, y, z)_ue cm -> (x, z, y) m
check("frame: to_gltf(100, 200, 300) == [1, 3, 2]", effects.to_gltf(100, 200, 300) == [1.0, 3.0, 2.0], effects.to_gltf(100, 200, 300))
src = (ROOT / "Plugins/WebShip/Content/Python/webship/collision_export.py").read_text(encoding="utf-8")
check("frame: collision_export.to_gltf is still (x, z, y) * 0.01", "return (x * CM_TO_M, z * CM_TO_M, y * CM_TO_M)" in src and "CM_TO_M = 0.01" in src)

# effects.json
with tempfile.TemporaryDirectory() as tmp:
    anchors = [
        {"label": "Waterfall", "guid": "g", "kind": "particle", "type": "waterfall", "name": "Waterfall", "asset": FALL,
         "source": "tm", "loc": [1300.0, 2600.0, 840.0], "rot": [0.0, 60.0, 0.0], "scale": 1.0, "niagara_present": True},
        {"label": "Fountain_A", "guid": "h", "kind": "audio", "type": None, "name": "Fountain A", "asset": SOUND,
         "source": "tm", "loc": [0.0, 500.0, 100.0], "rot": [0, 0, 0], "scale": 1.0},
        {"label": "flame_1", "guid": None, "kind": "particle", "type": "fire", "name": "flame_1", "asset": None,
         "source": "card", "loc": [10.0, 20.0, 30.0], "rot": [0, 0, 0], "scale": 1.0, "card": True},
    ]
    path = effects.write_json(tmp, anchors, CAT)
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    check("json: path is <project>/WebShip/effects.json", Path(path) == Path(tmp) / "WebShip" / "effects.json")
    check("json: frame + counts", d["frame"] == "gltf-metres" and len(d["effects"]) == 2 and len(d["audio"]) == 1, d)
    w = d["effects"][0]
    check("json: waterfall position (X, Z, Y)/100", w["position"] == [13.0, 8.4, 26.0], w["position"])
    check("json: yaw is negated (UE left-handed about Z -> glTF right-handed about Y)", w["rotation_yaw"] == -60.0, w["rotation_yaw"])
    check("json: params are the catalog defaults and niagara_present kept", w["params"]["rate"] == 900 and w["niagara_present"] is True, w)
    f = d["effects"][1]
    check("json: card fire takes the fire_card defaults", f["params"]["size_m"] == 0.22 and f["niagara_present"] is False, f)
    check("json: audio entry", (lambda a: a["name"] == "Fountain A" and a["position"] == [0.0, 1.0, 5.0] and a["asset"] == SOUND
          and a["file"] is None and a["loop"] is True)(d["audio"][0]), d["audio"][0])   # the old keys kept; tmsounds' are in Tests/test_tmsounds.py
    s = effects.summary(anchors)
    check("summary", s == {"anchors": 3, "by_type": {"waterfall": 1, "fire": 1}, "audio": 1}, s)

check("catalog: every entry has twinmotion_paths", all("twinmotion_paths" in e for e in CAT["entries"]))

# the Niagara library: plugin path in the catalog, a project override looked up first
check("catalog: every Niagara path is in the plugin library",
      all(e["unreal"]["niagara"].startswith(effects.PLUGIN_FX + "NS_") for e in CAT["entries"]))
check("systems: project override first, then the plugin",
      effects.system_candidates("/WebShip/FX/NS_Fire") == ["/Game/WebShip/FX/NS_Fire", "/WebShip/FX/NS_Fire"])
check("systems: a path outside the plugin library is used as is",
      effects.system_candidates("/Game/MyFX/NS_Torch") == ["/Game/MyFX/NS_Torch"])
fire = next(e for e in CAT["entries"] if e["id"] == "fire")["defaults"]
uv = effects.user_values(fire)
check("user values: colour + rate + size (m) + speed (m/s), as the catalog says",
      uv == {"User.Colour": ("color", (1.0, 0.45, 0.1, 1.0)), "User.SpawnRate": ("float", 60.0),
             "User.Size": ("float", 0.4), "User.Speed": ("float", 1.2)}, uv)
card = next(e for e in CAT["entries"] if e["id"] == "fire_card")["defaults"]
check("user values: the card fire carries its own smaller size", effects.user_values(card)["User.Size"] == ("float", 0.22))
check("user values: a malformed colour is left out, not guessed",
      "User.Colour" not in effects.user_values({"colour": [1, 0], "rate": 5}) and
      effects.user_values({"colour": [1, 0], "rate": 5}) == {"User.SpawnRate": ("float", 5.0)})
print("\nFAILED: " + ", ".join(failures) if failures else "\nAll passed.")
sys.exit(1 if failures else 0)
