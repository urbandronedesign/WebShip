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


def test_build_stops():
    cams = [cam("Camera 10", 3), cam("_work view", 9), cam("Camera 2", 2), cam("Terrasse", 4)]
    stops = tour.build_stops(cams, {"location": (500.0, 100.0, 92.0), "yaw": 90.0})
    assert [s["name"] for s in stops] == ["Start", "Camera 2", "Camera 10", "Terrasse"]     # "_" skipped, Start first
    assert [s["order"] for s in stops] == [0, 1, 2, 3]
    st = stops[0]
    # PlayerStart: capsule centre 92 cm over the floor -> eye 165 cm over it; yaw 90 = UE +Y = glTF +Z
    assert near(st["position"], (5.0, 1.65, 1.0)) and near(st["direction"], (0, 0, 1), 1e-4)
    assert stops[1]["fov"] == 60.0 and near(stops[1]["position"], (0.02, 1.6, 0.0))


def test_no_start_no_cameras():
    assert [s["name"] for s in tour.build_stops([cam("Camera 1")])] == ["Camera 1"]
    assert tour.build_stops([], None) == [] and tour.build_stops([cam("_x")], None) == []


def test_json_roundtrip():
    stops = tour.build_stops([cam("Camera 1")], {"location": (0.0, 0.0, 92.0), "yaw": 0.0})
    with tempfile.TemporaryDirectory() as d:
        tour._collect = lambda world: ([cam("Camera 1")], {"location": (0.0, 0.0, 92.0), "yaw": 0.0})
        r = tour.export(None, d)
        data = json.load(open(os.path.join(d, "tour.json"), encoding="utf-8"))
        assert r["count"] == 2 and data["frame"] == "gltf-metres" and data["stops"] == stops
        tour._collect = lambda world: ([], None)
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
