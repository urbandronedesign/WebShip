"""Blender (USD) glass / cut-out / hidden decision and the WebShip glass parameters (webship/usd_glass.py), no Unreal.

    python Tests/test_usd_glass.py
"""

import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import usd_glass as g  # noqa: E402


def png(values: list, w: int, ctype: int = 0, filt: int = 1) -> bytes:
    """A w-wide 8-bit PNG of grey values (ctype 0) or RGB / RGBA with the value in every colour channel, rows filtered
    with `filt` (the reader must undo Sub / Up / Average / Paeth)."""
    chans = {0: 1, 2: 3, 6: 4}[ctype]
    h = len(values) // w
    raw = b""
    prev = bytes(w * chans)
    for y in range(h):
        line = bytearray()
        for v in values[y * w:(y + 1) * w]:
            line += bytes([v] * min(chans, 3)) + (b"\xff" if chans == 4 else b"")
        enc = bytearray(len(line))
        for x in range(len(line)):
            a = line[x - chans] if x >= chans else 0
            b = prev[x]
            c = prev[x - chans] if x >= chans else 0
            pred = {0: 0, 1: a, 2: b, 3: (a + b) // 2, 4: g._paeth(a, b, c)}[filt]
            enc[x] = (line[x] - pred) & 255
        raw += bytes([filt]) + bytes(enc)
        prev = bytes(line)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_png_reader():
    vals = [0, 255, 128, 7, 200, 13, 255, 0, 64, 32, 16, 8]
    for ctype in (0, 2, 6):
        for filt in range(5):
            w, h, got = g.png_channel(png(vals, 4, ctype, filt))
            assert (w, h, list(got)) == (4, 3, vals), (ctype, filt, list(got))
    try:
        g.png_channel(b"nope")
        raise AssertionError("not a PNG must raise")
    except ValueError:
        pass


def test_stats():
    s = g.opacity_stats(bytes([0] * 60 + [255] * 30 + [128] * 10))
    assert s["binary_share"] == 0.9 and s["cut_share"] == 0.6 and s["min"] == 0.0, s
    s = g.opacity_stats(bytes([51] * 64))         # a constant 0.2 tile (the exporter's glass tile)
    assert s["binary_share"] == 0.0 and abs(s["mean"] - 0.2) < 0.001, s
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "op.png"
        p.write_bytes(png([0, 255, 255, 255], 2))
        assert g.png_opacity_stats(str(p))["binary_share"] == 1.0
        assert g.png_opacity_stats(str(Path(t) / "missing.png")) is None


# the Classroom's five non-opaque rows (webship_blender.json, 2026-12-13), trimmed to what the decision reads
CLASSROOM = {
    "frostedGlass": {"kind": "baked", "prim": "/root/_materials/frostedGlass", "glass": True,
                     "textures": {"normal": "textures/fg_normal.png", "opacity": "textures/fg_opacity.png"},
                     "constants": {"base_color": [1.0, 1.0, 1.0], "roughness": 0.0, "metallic": 0.0},
                     "opacity": {"constant": 0.2}},
    "wallClock_Glass": {"kind": "baked", "prim": "/root/_materials/wallClock_Glass", "glass": True,
                        "textures": {"opacity": "textures/fg_opacity.png"},
                        "constants": {"base_color": [1.0, 1.0, 1.0], "roughness": 0.0}, "opacity": {"constant": 0.2}},
    "dayLight_portal": {"kind": "baked", "prim": None, "mode": "mesh", "atlases": ["Box321.002", "Plane"],
                        "opacity": {"constant": 0.0}},
    "dustBin_wireframe": {"kind": "baked", "prim": "/root/_materials/dustBin_wireframe",
                          "textures": {"base_color": "textures/db_base_color.png", "opacity": "textures/db_opacity.png"},
                          "constants": {"roughness": 0.14, "metallic": 0.0},
                          "opacity": {"texture": "textures/db_opacity.png", "min": 0.0, "mean": 0.2582}},
    "crinkledPaper_paper": {"kind": "baked", "prim": None, "textures": {},
                            "opacity": {"texture": "textures/cp_v2_opacity.png", "min": 0.0, "mean": 0.9457},
                            "variants": [{"prim": "/root/_materials/crinkledPaper_paper_v0",
                                          "textures": {"base_color": "textures/cp_v0_base_color.png",
                                                       "opacity": "textures/cp_v0_opacity.png",
                                                       "normal": "textures/cp_v0_normal.png"},
                                          "constants": {"roughness": 1.0, "metallic": 0.0},
                                          "opacity": {"texture": "textures/cp_v0_opacity.png", "min": 0.0, "mean": 0.9588}},
                                         {"prim": "/root/_materials/crinkledPaper_paper_v2", "textures": {},
                                          "opacity": {"texture": "textures/cp_v2_opacity.png", "min": 0.0, "mean": 0.9457}}]},
    "woodFloor": {"kind": "baked", "prim": "/root/_materials/woodFloor", "opacity": {"constant": 1.0}},
}
ATLASES = [{"mesh": "Box321.002", "materials": ["dayLight_portal"], "opacity": {"constant": 0.0},
            "prims": ["/root/_materials/dayLight_portal__Box321_002"]},
           {"mesh": "Plane", "materials": ["dayLight_portal"], "opacity": {"constant": 0.0},
            "prims": ["/root/_materials/dayLight_portal__Plane"]}]
# measured on the export's PNGs (usd_glass.png_opacity_stats)
STATS = {"textures/db_opacity.png": {"binary_share": 0.8601, "cut_share": 0.673, "mean": 0.2582, "min": 0.0},
         "textures/cp_v0_opacity.png": {"binary_share": 0.994, "cut_share": 0.04, "mean": 0.9588, "min": 0.0},
         "textures/cp_v2_opacity.png": {"binary_share": 0.9932, "cut_share": 0.05, "mean": 0.9457, "min": 0.0}}


def test_classroom_decisions():
    d = g.decide_all(CLASSROOM, STATS.get, ATLASES)
    assert g.names_of(d, "glass") == ["frostedGlass", "wallClock_Glass"], d
    assert g.names_of(d, "mask") == ["crinkledPaper_paper", "dustBin_wireframe"], d
    assert g.names_of(d, "hidden") == ["dayLight_portal"], d
    assert d["woodFloor"]["kind"] == "opaque"


def test_decision_rules():
    # the check_usd rule: an opacity under 0.99 (constant or a map's mean) is glass
    assert g.decide({"opacity": {"constant": 0.5}})["kind"] == "glass"
    assert g.decide({"opacity": {"constant": 0.995}})["kind"] == "opaque"
    assert g.decide({"constants": {"opacity": 0.3}})["kind"] == "glass"        # an old row: constants.opacity
    # transmission (Principled) and the bake's glass flag
    assert g.decide({"kind": "principled", "transmission": 1.0, "opacity": {"constant": 1.0}})["kind"] == "glass"
    assert g.decide({"kind": "principled", "transmission": 0.3, "opacity": {"constant": 1.0}})["kind"] == "opaque"
    # a glass flagged at opacity 0 stays glass (the floor raises it), never hidden
    assert g.decide({"glass": True, "opacity": {"constant": 0.0}})["kind"] == "glass"
    # a map that cannot be read is judged by its mean (glass), listed unread
    r = g.decide({"opacity": {"texture": "t/a.png", "min": 0.0, "mean": 0.5}}, lambda rel: None)
    assert r["kind"] == "glass" and r["unread"] == ["t/a.png"], r
    # a soft map (half its texels in between) is glass, an all-white map is not a cut-out
    soft = {"binary_share": 0.5, "cut_share": 0.2}
    assert g.decide({"opacity": {"texture": "a", "min": 0, "mean": 0.5}}, lambda rel: soft)["kind"] == "glass"
    white = {"binary_share": 1.0, "cut_share": 0.0}
    assert g.decide({"opacity": {"texture": "a", "min": 1, "mean": 0.98}}, lambda rel: white)["kind"] == "glass"
    # one variant soft, one binary: not a mask
    row = {"opacity": {"texture": "a", "min": 0, "mean": 0.5},
           "variants": [{"opacity": {"texture": "a", "min": 0, "mean": 0.5}}, {"opacity": {"texture": "b", "min": 0, "mean": 0.9}}]}
    st = {"a": {"binary_share": 0.95, "cut_share": 0.3}, "b": soft}
    assert g.decide(row, st.get)["kind"] == "glass"
    # a partly-transparent helper (opacity 0.5) is not hidden
    assert g.decide({"opacity": {"constant": 0.5}}, atlases=[])["kind"] == "glass"


def test_names():
    assert g.mi_leaf("MI_frostedGlass") == "frostedGlass"
    assert g.mi_leaf("MI_frostedGlass_0_TwoSided") == "frostedGlass"
    assert g.mi_leaf("MI_dayLight_portal__Box321_002_0_TwoSided") == "dayLight_portal__Box321_002"
    assert g.texture_asset_name("textures/frostedGlass_270e8be963_normal.png") == "T_frostedGlass_270e8be963_normal"
    assert g.texture_asset_name("textures/a.b-c.png") == "T_a_b_c" and g.texture_asset_name(None) is None
    idx = g.prim_index(CLASSROOM, ATLASES)
    assert idx["frostedGlass"][0] == "frostedGlass"
    assert idx["crinkledPaper_paper_v0"][0] == "crinkledPaper_paper" and "base_color" in idx["crinkledPaper_paper_v0"][1]["textures"]
    assert idx["dayLight_portal__Box321_002"][0] == "dayLight_portal" and idx["dayLight_portal__Plane"][0] == "dayLight_portal"
    assert "crinkledPaper_paper" not in idx and "dayLight_portal" not in idx     # no prim of their own


def test_glass_params():
    p = g.glass_params(CLASSROOM["frostedGlass"], CLASSROOM["frostedGlass"])
    assert p["vectors"]["TintColor"] == (1.0, 1.0, 1.0)
    # a constant opacity wins over the exporter's tile (the tile only makes Blender's USD writer follow it)
    assert p["scalars"]["OpacityAmount"] == 0.2 and p["scalars"]["UseOpacityMap"] == 0.0 and "OpacityMap" not in p["textures"]
    assert p["scalars"]["RoughnessAmount"] == 0.0 and p["textures"] == {"NormalMap": "textures/fg_normal.png"}
    assert "MetallicAmount" not in p["scalars"]                     # the master is a dielectric whatever the row says
    # a tinted, textured, rough glass: tint constant, colour map (Twinmotion's ColorMap x TintColor), roughness map
    row = {"textures": {"base_color": "t/c.png", "roughness": "t/r.png"}, "constants": {"base_color": [0.2, 0.5, 0.3]},
           "opacity": {"texture": "t/o.png", "min": 0.1, "mean": 0.4}}
    p = g.glass_params(row, row)
    assert p["textures"] == {"ColorMap": "t/c.png", "RoughnessMap": "t/r.png", "OpacityMap": "t/o.png"}, p
    assert p["vectors"]["TintColor"] == (0.2, 0.5, 0.3) and p["scalars"]["UseOpacityMap"] == 1.0
    assert p["scalars"]["OpacityAmount"] == 1.0 and p["scalars"]["RoughnessAmount"] == 1.0
    # a Principled glass with no constants: white, clear, the row's opacity
    p = g.glass_params({}, {"kind": "principled", "transmission": 1.0, "opacity": {"constant": 1.0}})
    assert p["vectors"]["TintColor"] == (1.0, 1.0, 1.0) and p["scalars"]["OpacityAmount"] == 1.0


def test_mask_params():
    v0 = CLASSROOM["crinkledPaper_paper"]["variants"][0]
    p = g.mask_params(v0, CLASSROOM["crinkledPaper_paper"])
    assert p["textures"] == {"ColorMap": "textures/cp_v0_base_color.png", "OpacityMap": "textures/cp_v0_opacity.png",
                             "NormalMap": "textures/cp_v0_normal.png"}, p
    assert p["scalars"] == {"RoughnessAmount": 1.0, "MetallicAmount": 0.0} and p["vectors"]["TintColor"] == (1.0, 1.0, 1.0)
    db = CLASSROOM["dustBin_wireframe"]
    p = g.mask_params(db, db)
    assert p["textures"]["OpacityMap"] == "textures/db_opacity.png" and p["scalars"]["RoughnessAmount"] == 0.14


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"WEBSHIP_USD_GLASS_TEST PASS ({len(tests)} groups)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
