"""Pure-Python tests (no bpy) for the sidecar schema, role mapping and prim naming.

    python Tools/blender/tests/test_sidecar.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "ws_sidecar", os.path.join(HERE, "..", "webship_export", "sidecar.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- roles
check(sc.role_from_names(["Collection", "Vegetation_Trees"]) == "vegetation", "vegetation by name")
check(sc.role_from_names(["Props_Glass", "Hide_me"]) == "glass", "nearest collection wins")
check(sc.role_from_names(["Grabbable and glass"]) == "glass", "ROLES order inside one name (glass before grabbable)")
check(sc.role_from_names(["Furniture"]) == "none", "default none")
check(sc.role_from_names([]) == "none", "no collections -> none")
check(sc.normalize_role(" People ") == "people", "custom property is normalised")
check(sc.normalize_role("nonsense") is None, "unknown custom role ignored")

# --- prim names (Blender 5.x: [^A-Za-z0-9_] -> '_')
check(sc.safe_prim_name("Cube.001") == "Cube_001", "dot")
check(sc.safe_prim_name("my chair-2") == "my_chair_2", "space and dash")
check(sc.safe_prim_name("3dChair") == "_dChair", "leading digit replaced")
check(sc.safe_prim_name("3dChair", "prefix") == "_3dChair", "leading digit prefixed")
check(sc.prim_path("/root", ["A.1", "B"]) == "/root/A_1/B", "chain path")
check(sc.prim_path("/root", ["A"], "Mesh.002") == "/root/A/Mesh_002", "data prim")

# --- schema
good = sc.build_sidecar(
    blender="5.3.0", scene="S", units={"system": "METRIC", "scale_length": 1.0},
    exported_at="2026-12-13T00:00:00Z", usd="S.usdc",
    objects={"/root/Cube": {"role": "none", "frozen_from_rig": False}},
    lights={"sun": sc.light_entry("SUN", 3.0, (1, 1, 1), 0.5, None, "/root/sun/sun")},
    materials={"m": {"kind": "other"}},
    cameras=[{"name": "c", "active": True, "prim": "/root/c/c"}, {"name": "d", "active": False, "prim": None}],
    sounds=[{"name": "sp", "file": "audio/a.wav", "volume": 1.0, "distance_max": 10.0, "position": [0, 0, 1]}])
check(sc.validate_sidecar(good) == [], "valid sidecar passes: %s" % sc.validate_sidecar(good))
check(good["schema"] == 1, "schema 1")

bad = dict(good, schema=2)
check(any("schema" in e for e in sc.validate_sidecar(bad)), "wrong schema is caught")
bad = dict(good, objects={"x": {"role": "tree", "frozen_from_rig": 1}})
errs = sc.validate_sidecar(bad)
check(len(errs) >= 3, "bad prim key / role / bool caught: %s" % errs)
bad = dict(good, cameras=[{"name": "d", "active": False}, {"name": "c", "active": True}])
check(any("active camera" in e for e in sc.validate_sidecar(bad)), "active camera must be first")
bad = dict(good, materials={"m": {"kind": "baked"}})
check(any("kind" in e for e in sc.validate_sidecar(bad)), "material kind restricted for now")
bad = {k: v for k, v in good.items() if k != "units"}
check(any("units" in e for e in sc.validate_sidecar(bad)), "missing key caught")

print("WEBSHIP_SIDECAR_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
