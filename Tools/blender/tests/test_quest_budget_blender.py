"""texel_density.plan_auto on synthetic placements (numpy: run in Blender's Python):

    blender -b --factory-startup --python Tools/blender/tests/test_quest_budget_blender.py --python-exit-code 1

The desktop tier at its knee, the Quest tier derived from it; with a Quest cap the floors cannot meet, the Quest floors
are halved (that tier only) until it fits, the desktop allocation untouched. Prints WEBSHIP_QUEST_BUDGET_TEST PASS|FAIL.
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import texel_density as T  # noqa: E402
from webship_export import light_bake as B  # noqa: E402

fails = []


def check(cond, what):
    print("ok  " if cond else "FAIL", what)
    if not cond:
        fails.append(what)


rng = np.random.default_rng(1)
rows = []
for i in range(60):                       # 60 surfaces seen from 1.5-5 m, some with light detail
    n = 128
    side = 2.0 if i % 3 else 6.0
    d = rng.uniform(1.5, 5.0, n)
    D = 1.0 / (d * T.DEFAULTS["theta_px"])
    C = 2.0 if i % 5 == 0 else 0.1
    rows.append({"w": (side * side / n) * (C + 0.1) * D, "x1": side * D, "chart": np.zeros(n, np.int64)})
band = [256] * len(rows)
floors = [128] * len(rows)
rs = T.levels(4, 4096)
tables = [T.error_np(r, rs) for r in rows]


def pack(res, side=2048):
    return B.pack_tiles(res, side)


def run(tiers):
    opts = dict(T.DEFAULTS, budget="auto", tiers=tiers)
    return T.plan_auto(rows, tables, [None] * len(rows), band, floors, 2048, opts, pack, pack(band)[1])


res, _, info = run(None)
d, q = info["tiers"]["desktop"], info["tiers"]["quest"]
check(not d["over_cap"] and not q["over_cap"] and q["texels"] <= d["texels"], "both tiers fit by default: %s / %s"
      % (d["resident_mb"], q["resident_mb"]))
check(all(a <= b for a, b in zip(info["res_quest"], res)), "Quest never over the desktop tile")
floor_mb = sum(f * f for f in floors) * T.bytes_per_texel() / 2 ** 20
tight = max(1.0, round(floor_mb * 0.4, 1))            # under what the floors alone need
res2, _, info2 = run({"quest": {"resident_mb": tight}})
q2 = info2["tiers"]["quest"]
check(res2 == res, "the desktop allocation is untouched by the Quest cap")
check(q2["floors_halved"] >= 1 and not q2["over_cap"] and q2["resident_mb"] <= tight + 1e-6,
      "the Quest floors halved to fit %.1f MB (floors alone %.1f): %s halvings, %.2f MB, stop %s"
      % (tight, floor_mb, q2["floors_halved"], q2["resident_mb"], q2["stop"]))
check(min(info2["res_quest"]) < min(floors), "Quest tiles under the old floors: %s" % min(info2["res_quest"]))

print("WEBSHIP_QUEST_BUDGET_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
