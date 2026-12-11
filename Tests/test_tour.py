"""Tour stops (webship/tour.py) on synthetic cameras, no Unreal. Run with the engine Python:

    python Tests/test_tour.py

webship.tour imports collision_export (to_gltf), which imports unreal: a stub module stands in so the real function
is the one tested. The known pair is read from collision_export.to_gltf: UE (X, Y, Z) cm -> glTF (X, Z, Y) / 100 m,
e.g. (100, 200, 300) cm -> (1.0, 3.0, 2.0); and from _start: a PlayerStart at yaw 0 faces glTF (1, 0, 0).
"""

import json
import math
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))


class _Any:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, n):
        return _Any()

    def __call__(self, *a, **k):
        return _Any()


_stub = types.ModuleType("unreal")
_stub.__getattr__ = lambda n: _Any
sys.modules.setdefault("unreal", _stub)

from webship import collision_export, tour  # noqa: E402


def near(a, b, eps=1e-6):
    return all(abs(x - y) < eps for x, y in zip(a, b))


def test_frame_matches_collision_export():
    assert near(collision_export.to_gltf(100, 200, 300), (1.0, 3.0, 2.0))      # the known pair, read from the export
    s = tour.stop_from_ue("A", (100, 200, 300), (1, 0, 0))
    assert near(s["position"], (1.0, 3.0, 2.0))                                  # same point as the collision mesh
    assert near(s["direction"], (1, 0, 0))
    # +Y in UE (right, left-handed) is +Z in glTF; up (UE Z) is glTF Y
    assert near(tour.stop_from_ue("B", (0, 0, 0), (0, 5, 0))["direction"], (0, 0, 1))
    assert near(tour.stop_from_ue("C", (0, 0, 0), (0, 0, -2))["direction"], (0, -1, 0))
    d = tour.stop_from_ue("D", (0, 0, 0), (3, 4, 12))["direction"]
    assert abs(math.sqrt(sum(c * c for c in d)) - 1) < 1e-4                      # unit, whatever the input length


def test_order_key():
    labels = ["Camera 10", "Kitchen", "Camera 2", "Camera 1", "Atrium", "Camera_03"]
    assert sorted(labels, key=tour.order_key) == ["Camera 1", "Camera 2", "Camera_03", "Camera 10", "Atrium", "Kitchen"]


def cam(label, x=0.0, fov=60.0):
    return {"label": label, "location": (x, 0.0, 160.0), "forward": (1.0, 0.0, 0.0), "fov": fov}


def box(x, y, z, ex, ey, ez):
    """A mesh actor's (origin, extent) in cm, as zones._scene_boxes returns them (attributes x, y, z)."""
    return (types.SimpleNamespace(x=x, y=y, z=z), types.SimpleNamespace(x=ex, y=ey, z=ez))


def scene(floor_x=0.0):
    """20 mesh actors around (0, 0, 0): 19 props (50 cm half-size, 0-100 cm tall) and a floor box at z = -50..0 cm,
    1000 cm half-size, centred on floor_x. A camera at (floor_x, 0, 160) stands on it."""
    props = [box(-500 + 50 * i, 0.0, 50.0, 30.0, 30.0, 50.0) for i in range(19)]
    return props + [box(floor_x, 0.0, -25.0, 1000.0, 1000.0, 25.0)]


def test_camera_verdict():
    s = scene()
    assert tour.scene_verdict((300.0, 0.0, 160.0), s) is None                     # scene around, floor under the eye
    assert tour.scene_verdict((20000.0, 0.0, 160.0), s) == "no scene within 30 m"   # 200 m away: 0 objects
    assert tour.scene_verdict((1500.0, 0.0, 160.0), s) == "no floor within 6 m below"   # over the void, 19 objects near
    assert tour.scene_verdict((300.0, 0.0, 1000.0), s) == "no floor within 6 m below"  # 10 m above the floor
    play = {"min": [19000.0, -100.0], "max": [21000.0, 100.0]}
    assert tour.scene_verdict((20000.0, 0.0, 160.0), s + [box(20000.0, 0.0, -25.0, 1000.0, 1000.0, 25.0)], play) is None
    assert tour.scene_verdict((20000.0, 0.0, 160.0), s, play) == "no floor within 6 m below"   # in the play box, no floor


def test_build_stops_keeps_scene_cameras_in_order():
    s = scene()
    cams = [cam("Camera 10", 3), cam("_work view", 9), cam("Camera 2", 2), cam("Terrasse", 4),
            cam("Image1", 20000), cam("Camera 1", 5, 30.0)]
    stops, skipped = tour.build_stops(cams, {"location": (500.0, 100.0, 92.0), "yaw": 90.0}, s)
    # numbered labels first (1 < 2 < 10), then the rest; "_" skipped; Image1 (no scene) skipped, the others unchanged
    assert [st["name"] for st in stops] == ["Start", "Camera 1", "Camera 2", "Camera 10", "Terrasse"]
    assert [st["order"] for st in stops] == [0, 1, 2, 3, 4]
    assert skipped == [{"name": "Image1", "reason": "no scene within 30 m"}]
    st = stops[0]
    # PlayerStart: capsule centre 92 cm over the floor -> eye 165 cm over it; yaw 90 = UE +Y = glTF +Z
    assert near(st["position"], (5.0, 1.65, 1.0)) and near(st["direction"], (0, 0, 1), 1e-4)
    assert stops[1]["fov"] == 30.0 and near(stops[1]["position"], (0.05, 1.6, 0.0))
    assert stops[2]["fov"] == 60.0 and near(stops[2]["position"], (0.02, 1.6, 0.0))


def test_start_always_kept():
    stops, skipped = tour.build_stops([cam("Image1", 20000)], {"location": (0.0, 0.0, 92.0), "yaw": 0.0}, scene())
    assert [st["name"] for st in stops] == ["Start"] and skipped[0]["name"] == "Image1"
    assert tour.build_stops([], None, scene()) == ([], [])


def test_no_start_no_cameras():
    assert tour.build_stops([cam("Camera 1")], None, scene()) == ([cam_stop("Camera 1")], [])
    assert tour.build_stops([], None, scene()) == ([], []) and tour.build_stops([cam("_x")], None, scene()) == ([], [])


def cam_stop(name):
    s = tour.stop_from_ue(name, (0.0, 0.0, 160.0), (1.0, 0.0, 0.0), 60.0)
    s["order"] = 0
    return s


def test_json_roundtrip():
    stops, _ = tour.build_stops([cam("Camera 1")], {"location": (0.0, 0.0, 92.0), "yaw": 0.0}, scene())
    far = cam("Image1", 20000)
    with tempfile.TemporaryDirectory() as d:
        tour._collect = lambda world: ([cam("Camera 1"), far], {"location": (0.0, 0.0, 92.0), "yaw": 0.0}, scene(), None)
        r = tour.export(None, d)
        data = json.load(open(os.path.join(d, "tour.json"), encoding="utf-8"))
        assert r["count"] == 2 and data["frame"] == "gltf-metres" and data["stops"] == stops
        assert data["skipped"] == [{"name": "Image1", "reason": "no scene within 30 m"}] == r["skipped"]
        tour._collect = lambda world: ([], None, [], None)
        assert tour.export(None, d)["count"] == 0 and not os.path.exists(os.path.join(d, "tour.json"))   # no stale tour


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
