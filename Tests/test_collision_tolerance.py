"""Collision simplification tolerances (webship/collision_export.py), no Unreal. Run with the engine Python:

    python Tests/test_collision_tolerance.py

The ladder of tolerances tried per asset starts at the requested one. It used to keep only the rungs <= the request
from (1, 0.3, 0.1) cm, so a coarser request (Serre_GRP01's "collision_tolerance_cm": 5) was never tried and every asset
was simplified at 1 cm; and the 2 cm deviation check would have rejected a 5 cm result anyway (deviation_max).
"""

import sys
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

from webship import collision_export as C  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


check("5 cm: tried first, then the finer rungs", C.tolerance_ladder(5.0) == [5.0, 1.0, 0.3, 0.1], C.tolerance_ladder(5.0))
check("1 cm (the default): the old ladder", C.tolerance_ladder(1.0) == [1.0, 0.3, 0.1], C.tolerance_ladder(1.0))
check("0.5 cm: no rung above the request", C.tolerance_ladder(0.5) == [0.5, 0.3, 0.1], C.tolerance_ladder(0.5))
check("0.05 cm: the request alone", C.tolerance_ladder(0.05) == [0.05], C.tolerance_ladder(0.05))
check("deviation at 1 cm stays 2 cm", C.deviation_max(1.0) == 2.0)
check("deviation at 5 cm grows with it (7.5 cm)", abs(C.deviation_max(5.0) - 7.5) < 1e-9, C.deviation_max(5.0))
check("a Blender plant (vegetation role tag) is a plant", C.vegetation_tagged(["webship-role-vegetation"]))
check("other role tags / none are not", not C.vegetation_tagged(["webship-role-glass", "WS"]) and not C.vegetation_tagged(None))
check("the tag is usd_intake's prefix + role", C.VEGETATION_TAG == "webship-role-" + "vegetation")

print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} failure(s)")
sys.exit(1 if failures else 0)
