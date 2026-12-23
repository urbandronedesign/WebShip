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

from webship import check, classify, import_memory  # noqa: E402


def _png(path: Path, w: int, h: int) -> None:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IEND", b""))


def _export(folder: Path, *, interior: bool, content: bool = True, mirror: bool = False,
            duplicate: bool = False, lamp_intensities: tuple = ()) -> Path:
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
    # optional extras (defaults add nothing): a mirrored wall, a twin pair on one mesh, spot lamps with Intensity
    extra = ""
    if mirror:
        extra += ('<ActorMesh name="mirror" label="Mirrored Wall"><mesh name="wall"/>'
                  '<Transform tx="5000" ty="0" tz="0" sx="-1" sy="1" sz="1"/></ActorMesh>')
    if duplicate:
        extra += "".join(f'<ActorMesh name="{n}" label="{lab}"><mesh name="wall"/><Transform tx="7000.4" ty="0" tz="0" '
                         'sx="1" sy="1" sz="1" qx="0" qy="0" qz="0.7071068" qw="0.7071068"/></ActorMesh>'
                         for n, lab in (("d1", "Desk"), ("d2", "Desk copy")))
    extra += "".join(f'<Light name="S{i}" label="Spot{i}" type="SpotLight" enabled="1"><Transform tx="{i * 90}" ty="0" tz="300"/>'
                     f'<Intensity value="{v}"/><IntensityUnits value="Lumens"/></Light>'
                     for i, v in enumerate(lamp_intensities))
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
{extra}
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


def _trees_export(folder: Path) -> Path:
    """Trees and plants > Street trees (6 heavy meshes, one group each, as Twinmotion writes them) and 2 near ones."""
    assets = folder / "t_Assets"
    assets.mkdir()
    meshes, street, near = "", "", ""
    for i in range(8):
        (assets / f"g{i}.udsmesh").write_bytes(b"\0" * 20_000_000)
        meshes += f'<StaticMesh name="g{i}" label="Growth_1"><file path="t_Assets/g{i}.udsmesh"/><Size a="1" x="500" y="500" z="900"/></StaticMesh>'
        tree = (f'<Actor name="p{i}" label="Oriental_Planetree_A"><children><ActorMesh name="a{i}" label="Growth_1"><mesh name="g{i}"/>'
                f'<Transform tx="{i * 900}" ty="0" tz="0" sx="1" sy="1" sz="1"/></ActorMesh></children></Actor>')
        street, near = (street + tree, near) if i < 6 else (street, near + tree)
    path = folder / "t.udatasmith"
    path.write_text(f'''<DatasmithUnrealScene><Host>Twinmotion</Host>{meshes}<Actor name="t" label="Trees_and_plants"><children>
<Actor name="s" label="Street_trees__hide_for_speed_"><children>{street}</children></Actor>
<Actor name="n" label="Trees_near"><children>{near}</children></Actor></children></Actor></DatasmithUnrealScene>''', encoding="utf-8")
    return path


def test_memory_warning():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_trees_export(Path(d)))
    # the group to hide, not its parent and not one line per tree
    assert [(g["label"], g["meshes"]) for g in f["mesh_groups"][:2]] == [("Street trees hide for speed", 6), ("Trees near", 2)], f["mesh_groups"]
    need = import_memory.need_gb(f)
    assert abs(need - 8 * check.estimate_triangles(20_000_000) / 1e6) < 0.1 and need > import_memory.MIN_NEED_GB, need
    assert import_memory.warning(f, need * 2) is None
    text = import_memory.warning(f, need)              # just enough on paper: the estimate is rough, so it is said
    assert "Street trees hide for speed: 6 objects" in text and "hide" in text, text
    assert import_memory.warning({"mesh_triangles_est": 1e6, "mesh_groups": []}, 0.5) is None      # a small scene on a busy PC
    assert import_memory.warning({}, 1.0) is None      # facts without the estimate (USD): never a false alarm
    assert (import_memory.free_gb() or 1) > 0


def test_mirrored_and_duplicates():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=False, mirror=True, duplicate=True))
        codes = {i["code"] for i in f["issues"]}
        assert {"mirrored-actors", "coplanar-duplicates"} <= codes, codes
        assert f["mirrored_count"] == 1 and f["mirrored"] == ["Mirrored Wall"], f["mirrored"]
        assert f["duplicate_count"] == 1 and f["duplicates"] == [("Desk", "Desk copy")], f["duplicates"]
        md = check.to_markdown(f)
        assert "## Fix in the source" in md and "Desk copy" in md and "Mirrored Wall" in md


def test_clean_export_has_no_fix_section():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=False))
        assert f["mirrored_count"] == 0 and f["duplicate_count"] == 0, f
        assert not {"mirrored-actors", "coplanar-duplicates"} & {i["code"] for i in f["issues"]}
        assert "Fix in the source" not in check.to_markdown(f)


def test_lamp_units():
    with tempfile.TemporaryDirectory() as d:
        f = check.check(_export(Path(d), interior=True, lamp_intensities=(30, 600)))
        assert f["light_intensity"]["SpotLight"] == {"min": 30.0, "max": 600.0, "count": 2}, f["light_intensity"]
        assert "PointLight" not in f["light_intensity"]  # no <Intensity> child: ignored, not counted as 0
        issues = [i for i in f["issues"] if i["code"] == "lamp-units"]
        assert len(issues) == 1 and issues[0]["severity"] == "info" and not issues[0]["auto"], issues
        assert "SpotLight intensities range 30 to 600 (2 lamps)" in issues[0]["message"], issues[0]["message"]
        # a 2x spread is one unit system, not a finding
        f = check.check(_export(Path(d) / "even", interior=True, lamp_intensities=(300, 400)))
        assert not [i for i in f["issues"] if i["code"] == "lamp-units"]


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
