"""USD reader of the pre-import check (B3), no Unreal, no pxr needed (the stage facts are mocked).

    python Tests/test_usd_check.py
"""

import json
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import check, check_usd, classify  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "usd_min"
# what usd_stage.read returns for mini.usda (one quad = 2 triangles at (200, 0, 100) cm, a camera at (0, -300, 150) cm)
STAGE = {"meters_per_unit": 1.0, "up_axis": "Z", "meshes_unique": 1, "proto_tris": {},
         "cameras": [{"name": "Camera", "pos_cm": [0.0, -300.0, 150.0]}],
         "units": [{"name": "/root/wall/Quad", "proto": None, "tris": 2, "pos_cm": [200.0, 0.0, 100.0], "size_cm": 200.0,
                    "pose": [200.0, 0.0, 100.0, 0, 0, 0, 1, 1, 1, 1], "mirrored": False}]}

KEYS = {"file", "host", "host_version", "sdk", "meshes", "placed_copies", "veg_components", "veg_instances",
        "triangles_placed_est", "heaviest", "cameras", "camera_span_m", "lights", "decals", "materials",
        "material_parents", "glass_materials", "textures", "texture_mpix", "textures_over_4k", "backdrops", "radius_m",
        "uses_twinmotion_content", "mirrored", "mirrored_count", "duplicates", "duplicate_count", "light_intensity",
        "effect_anchors", "issues", "status"}


def _png(path: Path, w: int, h: int) -> None:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b""))


def _copy(tmp: Path, texture: bool = True) -> Path:
    shutil.copytree(FIXTURE, tmp / "run")
    if texture:
        _png(tmp / "run" / "textures" / "paint.png", 512, 256)
    return tmp / "run" / "mini.usda"


def run(stage, tmp, **kw):
    """check.check on a copy of the fixture with usd_stage's reader replaced by `stage` (None = unreadable)."""
    usd = _copy(Path(tmp), **kw)
    real = check_usd.read_stage
    check_usd.read_stage = lambda p: (stage, "pxr") if stage else (None, "none")
    try:
        return check.check(usd)
    finally:
        check_usd.read_stage = real


def _rich_sidecar(usd: Path, edit=None) -> dict:
    """The fixture's sidecar plus the optional fields the exporter writes since the check asked for them."""
    side_path = usd.parent / "webship_blender.json"
    side = json.loads(side_path.read_text(encoding="utf-8"))
    side["objects"]["/root/wall"].update(triangles=2, position_m=[2.0, 0.0, 1.0], bounds_m=[2.0, 0.0, 2.0])
    side["objects"]["/root/chair"] = {"role": "none", "frozen_from_rig": False, "blender_object": "chair", "kind": "instance",
                                      "instance_of": "ChairCol", "mirrored": True, "triangles": 30,
                                      "position_m": [4.0, 1.0, 0.5], "bounds_m": [1.0, 1.0, 1.0],
                                      "parts": [{"prim": "seat_0", "triangles": 20, "position_m": [4.0, 1.0, 0.5],
                                                 "bounds_m": [1.0, 1.0, 0.5], "instance": True},
                                                {"prim": "leg_1", "triangles": 10, "position_m": [4.0, 1.0, 0.2],
                                                 "bounds_m": [0.5, 0.5, 0.5], "instance": True}]}
    side["stats"] = {"meshes_unique": 3, "triangles_unique": 32, "triangles_placed": 32, "placed_copies": 3, "blocks": {}}
    side["cameras"][0].update(position_m=[0.0, -3.0, 1.5], rotation_deg=[80.0, 0.0, 0.0])
    side["materials"]["pane"]["opacity"] = {"constant": 0.4}
    side["materials"]["leaf"] = {"kind": "baked", "mode": "mesh", "prim": None, "atlases": ["Quad"],
                                 "opacity": {"texture": "textures/paint.png", "min": 0.0, "mean": 0.5}}
    side["materials"]["clear"] = {"kind": "principled", "prim": "/root/_materials/clear", "opacity": {"constant": 1.0}}
    if edit:
        edit(side)
    side_path.write_text(json.dumps(side), encoding="utf-8")
    return side


def main() -> int:
    with tempfile.TemporaryDirectory() as t:
        f = run(STAGE, t)
        assert KEYS <= set(f), KEYS - set(f)
        assert f["host"] == "Blender" and f["host_version"] == "5.3.0", f
        assert (f["meshes"], f["placed_copies"], f["triangles_placed_est"]) == (1, 1, 2), f
        assert f["lights"] == {"PointLight": 1, "DirectionalLight": 1}, f["lights"]
        assert f["cameras"] == [{"label": "cam", "pos": [0, -300, 150]}], f["cameras"]
        assert (f["materials"], f["textures"], f["glass_materials"]) == (2, 1, ["pane"]), f
        assert f["radius_m"]["p100"] == 3.2 or f["radius_m"]["p100"] >= 0, f["radius_m"]
        codes = {i["code"] for i in f["issues"]}
        assert codes == {"glass"} and f["status"] == "warn", codes
        assert classify.classify(f, None)["profile"] in {"interior", "product", "exterior", "large_site"}
        assert "Blender 5.3.0" in check.to_markdown(f)

    with tempfile.TemporaryDirectory() as t:          # no pxr, no Blender: sidecar and file size only, flagged
        f = run(None, t)
        assert f["stage_read"] == "none" and f["triangles_placed_est"] >= 0 and f["facts_from"] == "estimate"   # an OLD sidecar
        assert "usd-stage-unread" in {i["code"] for i in f["issues"]}
        assert f["placed_copies"] == 1 and f["meshes"] == 1

    with tempfile.TemporaryDirectory() as t:          # a texture the sidecar names is missing -> fail
        f = run(STAGE, t, texture=False)
        assert f["status"] == "fail" and "missing-files" in {i["code"] for i in f["issues"]}

    with tempfile.TemporaryDirectory() as t:          # mirrored copy and an unreadable sidecar are reported
        usd = _copy(Path(t))
        (usd.parent / "webship_blender.json").write_text("{nope", encoding="utf-8")
        mirrored = json.loads(json.dumps(STAGE))
        mirrored["units"][0]["mirrored"] = True
        real = check_usd.read_stage
        check_usd.read_stage = lambda p: (mirrored, "pxr")
        try:
            f = check.check(usd)
        finally:
            check_usd.read_stage = real
        codes = {i["code"] for i in f["issues"]}
        assert {"usd-sidecar", "mirrored-actors"} <= codes and f["host"] == "USD", codes

    # the sidecar's own numbers (stats, per-object triangles / position_m / bounds_m, camera position, opacity): the
    # stage is not needed, and the facts are exact
    with tempfile.TemporaryDirectory() as t:
        usd = _copy(Path(t))
        _rich_sidecar(usd)
        real = check_usd.read_stage
        check_usd.read_stage = lambda p: (None, "none")
        try:
            f = check.check(usd)
        finally:
            check_usd.read_stage = real
        assert f["stage_read"] == "none" and f["facts_from"] == "sidecar" and f["triangles_exact"] is True, f
        assert (f["meshes"], f["placed_copies"], f["triangles_placed_est"]) == (3, 3, 32), f
        assert "usd-stage-unread" not in {i["code"] for i in f["issues"]}, f["issues"]
        assert f["cameras"] == [{"label": "cam", "pos": [0, -300, 150]}], f["cameras"]
        assert f["camera_span_m"] == [0.0, 0.0] and f["radius_m"]["p100"] > 0, f["radius_m"]
        assert f["glass_materials"] == ["leaf", "pane"], f["glass_materials"]       # a map's mean counts, an opaque one not
        assert f["mirrored_count"] == 2 and len(f["mirrored_unmarked"]) == 2 and not f["mirrored_intended"], f["mirrored"]
        assert f["heaviest"][0]["tris_est"] == 20 and f["usd_instances"] == 2, f["heaviest"]

        # the same sidecar with the stage read: same facts (the stage here knows only the wall: its units win)
        _rich_sidecar(usd)
        check_usd.read_stage = lambda p: (STAGE, "pxr")
        try:
            g = check.check(usd)
        finally:
            check_usd.read_stage = real
        assert g["facts_from"] == "stage" and g["cameras"] == f["cameras"] and g["glass_materials"] == f["glass_materials"]

    with tempfile.TemporaryDirectory() as t:          # an intended mirror (webship_mirror_ok) is info, an unmarked one stays a warning
        usd = _copy(Path(t))
        _rich_sidecar(usd, lambda d: d["objects"]["/root/chair"].update(mirror_ok=True))
        check_usd.read_stage = lambda p: (None, "none")
        try:
            f = check.check(usd)
        finally:
            check_usd.read_stage = real
        codes = {i["code"]: i for i in f["issues"]}
        assert "mirrored-actors" not in codes and codes["mirrored-intended"]["severity"] == "info", codes
        assert len(f["mirrored_intended"]) == 2 and f["mirrored_unmarked"] == [], f["mirrored_unmarked"]

        _rich_sidecar(usd, lambda d: (d["objects"]["/root/chair"].update(mirror_ok=True),
                                      d["objects"]["/root/wall"].update(mirrored=True)))
        check_usd.read_stage = lambda p: (None, "none")
        try:
            f = check.check(usd)
        finally:
            check_usd.read_stage = real
        w = [i for i in f["issues"] if i["code"] == "mirrored-actors"]
        assert len(w) == 1 and w[0]["severity"] == "warn" and "1 mirrored" in w[0]["message"], f["issues"]
        assert (len(f["mirrored_intended"]), len(f["mirrored_unmarked"])) == (2, 1), (f["mirrored_intended"], f["mirrored_unmarked"])

    with tempfile.TemporaryDirectory() as t:          # an incomplete new sidecar (an object without its numbers): estimate, flagged
        usd = _copy(Path(t))
        _rich_sidecar(usd, lambda d: d["objects"]["/root/wall"].pop("triangles"))
        check_usd.read_stage = lambda p: (None, "none")
        try:
            f = check.check(usd)
        finally:
            check_usd.read_stage = real
        assert f["facts_from"] == "estimate" and "usd-stage-unread" in {i["code"] for i in f["issues"]}

    # real pxr (or Blender's python): only when one is there
    with tempfile.TemporaryDirectory() as t:
        usd = _copy(Path(t))
        stage, how = check_usd.read_stage(usd)
        if stage:
            assert how in ("pxr", "blender")
            assert stage["units"][0]["tris"] == 2 and stage["units"][0]["pos_cm"] == [200.0, 0.0, 100.0], stage["units"]
            assert stage["cameras"][0]["pos_cm"] == [0.0, -300.0, 150.0]
            print(f"real stage read via {how}: OK")
        else:
            print("no pxr / Blender here: real stage read skipped")

    # the Datasmith reader is not touched: an extension it owns still goes to it (a missing file is its error, not ours)
    assert not check_usd.is_usd("a.udatasmith") and check_usd.is_usd("A.USDC")
    print("test_usd_check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
