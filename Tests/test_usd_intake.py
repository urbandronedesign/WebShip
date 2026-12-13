"""The pure parts of webship/usd_intake.py (the Blender USD intake, Docs/PLAN_BLENDER.md B1), no Unreal. Run with the
engine Python:

    python Tests/test_usd_intake.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(ROOT / "Tools"))

from webship import usd_intake as ui  # noqa: E402


def quad(u0, v0, u1, v1, size_cm=100.0):
    """Two triangles: UV [u0,u1] x [v0,v1], a size_cm square in 3D."""
    s = size_cm
    return ([(u0, v0, u1, v0, u1, v1), (u0, v0, u1, v1, u0, v1)],
            [(0, 0, 0, s, 0, 0, s, s, 0), (0, 0, 0, s, s, 0, 0, s, 0)])


def test_name_and_paths():
    assert ui.name_for(r"C:\x\classroom.usdc") == "Classroom"
    assert ui.name_for("my scene-v2.usd") == "My_scene_v2"
    assert ui.name_for("---.usda") == "Scene"
    assert ui.default_paths("Classroom") == ("/Game/Maps/Classroom", "/Game/Blender/Classroom")


def test_folders():
    assert ui.folder_for([]) == "Blender"
    assert ui.folder_for(["classroom", "furniture", "chair"]) == "Blender/classroom/furniture/chair"
    assert ui.folder_for(["a/b", " "]) == "Blender/a_b/_"     # a slash would make another folder level


def test_unique_labels():
    assert ui.unique_labels(["chair", "desk", "chair", "chair"]) == ["chair", "desk", "chair_2", "chair_3"]
    # a generated name never collides with a real one
    assert ui.unique_labels(["a", "a", "a_2"]) == ["a", "a_3", "a_2"]


def test_actor_role():
    assert ui.actor_role(["PointLightComponent", "LightComponentBase", "SceneComponent"]) == "keep"
    assert ui.actor_role(["CineCameraComponent", "CameraComponent"]) == "keep"
    assert ui.actor_role(["SkeletalMeshComponent", "StaticMeshComponent"]) == "keep"
    assert ui.actor_role(["InstancedStaticMeshComponent", "StaticMeshComponent", "SceneComponent"]) == "flatten"
    assert ui.actor_role(["SceneComponent"]) == "drop"
    assert ui.actor_role([]) == "drop"


def test_uv0_state():
    uvs, pos = quad(0, 0, 1, 1)
    assert ui.uv0_state(uvs, pos) == "ok"
    assert ui.uv0_state([], []) == "none"
    # a Blender mesh with no UV map: every UV at (0, 0)
    z = [(0.0,) * 6] * 2
    assert ui.uv0_state(z, pos) == "collapsed"
    # mostly collapsed (3 of 4 real triangles flat): collapsed; one flat of four: ok
    uvs2, pos2 = quad(0, 0, 1, 1)
    assert ui.uv0_state(uvs2[:1] + z + [(0.5,) * 6], pos2 + pos2) == "collapsed"
    assert ui.uv0_state(uvs2 + uvs2[:1] + [(0.5,) * 6], pos2 + pos2) == "ok"
    # degenerate 3D triangles do not count: a flat UV on a zero-area triangle is not a missing UV map
    deg = (0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert ui.uv0_state(uvs2 + [(0.0,) * 6] * 3, pos2 + [deg] * 3) == "ok"
    assert ui.uv0_state([(float("nan"), 0, 1, 0, 1, 1)], pos[:1]) == "collapsed"


def test_lightmap_res():
    assert ui.lightmap_res(0) == 64
    assert ui.lightmap_res(1) == 64          # 16 texels
    assert ui.lightmap_res(100) == 128       # 160 -> nearest power of 2 (128 * 1.41 = 181 > 160)
    assert ui.lightmap_res(400) == 256       # 320
    assert ui.lightmap_res(1e6) == 1024      # capped
    assert ui.surface_m2(quad(0, 0, 1, 1, size_cm=100)[1]) == 1.0


def test_lightmap_channel():
    assert ui.lightmap_channel(0) == 1
    assert ui.lightmap_channel(1) == 1
    assert ui.lightmap_channel(2) == 2       # never over a second texture UV set


def test_replace_files():
    files = ui.replace_files(os.path.join("P", "Proj"), "/Game/Maps/Classroom", "/Game/Blender/Classroom")
    c = os.path.join("P", "Proj", "Content")
    assert files == [os.path.join(c, "Maps", "Classroom.umap"), os.path.join(c, "Maps", "Classroom_BuiltData.uasset"),
                     os.path.join(c, "Blender", "Classroom")], files
    for bad in (("/Game/Maps/X", "/Game"), ("/Game/Maps/X", "/Game/Blender"), ("/Engine/X", "/Game/Blender/X"),
                ("/Game/Maps/X", "/Game/TM/X")):
        try:
            ui.replace_files("P", *bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_proof_problems():
    saved = {"static_mesh_actors": 192, "lightmap_ready": 94}
    assert ui.proof_problems(saved, {"static_mesh_actors": 192, "lightmap_ready": 94, "mesh_components_left": 0}) == []
    # spike SB1: the map on disk was empty
    p = ui.proof_problems(saved, {"static_mesh_actors": 0, "lightmap_ready": 0})
    assert any("no StaticMeshActor" in x for x in p) and any("lightmap" in x for x in p), p
    assert ui.proof_problems(saved, {"static_mesh_actors": 190, "lightmap_ready": 94})
    assert ui.proof_problems(saved, {"static_mesh_actors": 192, "lightmap_ready": 94, "mesh_components_left": 3})
    assert ui.share(94, 96) == 0.9792 and ui.share(1, 0) == 0.0


def test_cli_blend_hook():
    """The .blend route (step 6): no Blender at the given path is a clear FileNotFoundError, never a silent fallback."""
    import blender_intake
    try:
        blender_intake.export_from_blender("scene.blend", "out", blender_exe="no-such-blender.exe")
    except FileNotFoundError as e:
        assert "Blender" in str(e)
    else:
        raise AssertionError("export_from_blender returned")


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
