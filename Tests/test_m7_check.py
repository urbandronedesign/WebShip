"""AutoPrep (M7) pre-import check + classification, no Unreal. Builds small Datasmith exports in a temp folder.

    python Tests/test_m7_check.py
"""

import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import check, classify  # noqa: E402


def _png(path: Path, w: int, h: int) -> None:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IEND", b""))


def _export(folder: Path, *, interior: bool, content: bool = True) -> Path:
    assets = folder / "s_Assets"
    assets.mkdir(parents=True)
    if content:
        (folder / "Content" / "Twinmotion").mkdir(parents=True)
    (assets / "wall.udsmesh").write_bytes(b"\0" * 200_000)
    (assets / "bush.udsmesh").write_bytes(b"\0" * 20_000)
    (assets / "huge.udsmesh").write_bytes(b"\0" * 150_000_000 if not interior else b"\0" * 1000)
    _png(assets / "t1.png", 8192, 4096)
    spread = 1500 if interior else 30000
    inst = "".join(f'<Transform tx="{i * spread / 600}" ty="{(i % 7) * 100}" tz="0" sx="1" sy="1" sz="1"/>'
                   for i in range(600 if not interior else 10))
    lights = "".join(f'<Light name="L{i}" label="Lamp{i}" type="PointLight"><Transform tx="{i * 100}" ty="0" tz="250"/></Light>'
                     for i in range(5)) if interior else ""
    walls = "".join(f'<ActorMesh name="w{i}" label="Wall"><mesh name="wall"/><Transform tx="{i * 300}" ty="{(i % 3) * 300}" tz="0" sx="1" sy="1" sz="1"/></ActorMesh>'
                    for i in range(20))
    xml = f"""<DatasmithUnrealScene><Version>0.24</Version><SDKVersion>5.6.1</SDKVersion><Host>Twinmotion</Host>
<Application Vendor="Epic Games Inc." ProductName="Twinmotion" ProductVersion="2025.2.0"/>
<StaticMesh name="wall" label="Wall"><file path="s_Assets/wall.udsmesh"/><Size a="1" x="300" y="20" z="280"/><LightmapUV value="-1"/></StaticMesh>
<StaticMesh name="bush" label="Bush"><file path="s_Assets/bush.udsmesh"/><Size a="1" x="80" y="80" z="90"/><LightmapUV value="-1"/></StaticMesh>
<StaticMesh name="huge" label="Mountain"><file path="s_Assets/huge.udsmesh"/><Size a="1" x="90000" y="80000" z="20000"/><LightmapUV value="-1"/></StaticMesh>
<Texture name="t1" label="T_Big" file="s_Assets/t1.png"/>
<MaterialInstance name="m1" label="Window_Glass" PathName="/Game/Twinmotion/Materials/M_TMStdGlass.M_TMStdGlass"/>
<MaterialInstance name="m2" label="Paint" PathName="/Game/Twinmotion/Materials/M_TMStdOpaque.M_TMStdOpaque"/>
{walls}
<ActorMesh name="mt" label="Mountain"><mesh name="huge"/><Transform tx="0" ty="200000" tz="0" sx="1" sy="1" sz="1"/></ActorMesh>
<ActorHierarchicalInstancedStaticMesh name="veg" label="Bushes"><mesh name="bush"/><Transform tx="0" ty="0" tz="0"/><Instances count="1">{inst}</Instances></ActorHierarchicalInstancedStaticMesh>
<Camera name="c1" label="Cam1"><Transform tx="300" ty="300" tz="160"/></Camera>
<Camera name="c2" label="Cam2"><Transform tx="900" ty="600" tz="160"/></Camera>
<DecalActor name="d1" label="Crack"><Transform tx="0" ty="0" tz="0"/></DecalActor>
{lights}
</DatasmithUnrealScene>"""
    path = folder / "s.udatasmith"
    path.write_text(xml, encoding="utf-8")
    return path


def test_exterior_export():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=False))
        codes = {i["code"] for i in f["issues"]}
        assert {"huge-meshes", "decals", "glass", "no-lights", "vegetation", "big-textures", "backdrops"} <= codes, codes
        assert f["veg_instances"] == 600 and f["placed_copies"] == 21 and len(f["cameras"]) == 2
        assert f["textures_over_4k"] == 1 and f["texture_mpix"] == round(8192 * 4096 / 1e6, 1)
        c = classify.classify(f, ceiling_ratio=0.0)
        assert c["profile"] == "exterior", c


def test_interior_export():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=True))
        assert f["lights"] == {"PointLight": 5}
        c = classify.classify(f, ceiling_ratio=1.0)
        assert c["profile"] == "interior" and not c["ask"], c


def test_mixed_ceiling_asks():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=True))
        assert classify.classify(f, ceiling_ratio=0.5)["ask"]


def test_missing_twinmotion_content_fails():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=False, content=False))
        assert f["status"] == "fail" and any(i["code"] == "no-twinmotion-content" for i in f["issues"])


def test_triangle_estimate_calibration():
    # Desert (2026-11-12): udsmesh bytes -> measured triangles, within ~40%
    for nbytes, tris in ((172_867_115, 8_380_418), (3_628_169, 128_000), (1_047_085, 14_131), (19_517, 159)):
        est = check.estimate_triangles(nbytes)
        assert 0.6 < est / tris < 1.4, (nbytes, est, tris)


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
