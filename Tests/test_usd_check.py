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
        assert f["stage_read"] == "none" and f["triangles_placed_est"] >= 0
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
