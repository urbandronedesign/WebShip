"""UE reference views (webship/refshots.py), the parts that run without Unreal. Run with the engine Python:

    python Tests/test_refshots.py

The tone map is held against the viewer's own JS twin (Tools/three/viewer/photo.js toneMapPixel): the same bytes for the
same linear pixel and exposure, so a UE capture through refshots.three_aces reads like a viewer shot.
"""

import math
import os
import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import refshots as R  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# frames: glTF (m, Y up) -> UE (cm, Z up), the inverse of collision_export.to_gltf
check("point", all(abs(a - b) < 1e-6 for a, b in zip(R.gltf_to_ue_point((133.6, 81.72, 248.79)), (13360.0, 24879.0, 8172.0))))
d = R.gltf_to_ue_dir((-0.9238795, 0.0, -0.3826834))
check("start direction", abs(d[0] + 0.9238795) < 1e-6 and abs(d[1] + 0.3826834) < 1e-6 and d[2] == 0.0)
pitch, yaw = R.dir_to_pitch_yaw(d)
check("start yaw 202.5 (intake start yaw)", abs((yaw % 360) - 202.5) < 1e-4 and abs(pitch) < 1e-9, f"{pitch} {yaw}")
pitch, _ = R.dir_to_pitch_yaw(R.gltf_to_ue_dir((-0.2, -0.45, -0.87)))
check("grass view looks down", -28 < pitch < -25, str(pitch))

# three's camera: 75 degrees vertical at 16:9
check("horizontal FOV", abs(R.horizontal_fov(75, 16 / 9) - 107.51) < 0.01, str(R.horizontal_fov(75, 16 / 9)))
check("square FOV unchanged", abs(R.horizontal_fov(90, 1) - 90) < 1e-9)

# tone map: photo.js toneMapPixel's bytes
for rgb, e, want in (((0.18, 0.18, 0.18), 1.0, (127, 127, 127)), ((0.05, 0.03, 0.01), 7.1295, (176, 141, 79)),
                     ((1.0, 0.5, 0.2), 7.1295, (254, 249, 240)), ((0.0, 0.0, 0.0), 1.0, (0, 0, 0))):
    got = R.three_aces(*rgb, e)
    check(f"ACES {rgb} x {e}", got == want, f"{got} != {want}")

# UE manual bias with the same scale on the way in as three's exposure / 0.6
b = R.ue_bias_for(7.1295)
check("UE bias", abs(2 ** b / (1 / R.LENS_ATTENUATION) - 7.1295 / 0.6) < 1e-9 and abs(b - 3.93) < 0.01, str(b))

# meter: the viewer's measureExposure on a flat 0.18 / k scene gives k; extremes left out
check("meter flat", abs(R.meter([0.018] * 1000) - 10.0) < 1e-9)
lum = [0.018] * 800 + [1e3] * 100 + [1e-5] * 100
check("meter ignores the 10 % tails", abs(R.meter(lum) - 10.0) < 1e-9, str(R.meter(lum)))
check("meter too few", R.meter([0.1] * 50) is None)
check("meter clamp", R.meter([100.0] * 200) == 0.25 and R.meter([1e-4] * 200) == 64.0)

# PNG: a reader's view of what png_rgb writes
with tempfile.TemporaryDirectory() as t:
    p = os.path.join(t, "x.png")
    px = bytes(range(2 * 3 * 3))
    R.png_rgb(p, 3, 2, px)
    data = open(p, "rb").read()
    check("PNG signature", data[:8] == b"\x89PNG\r\n\x1a\n")
    w, h, depth, ctype = struct.unpack(">IIBB", data[16:26])
    check("PNG header", (w, h, depth, ctype) == (3, 2, 8, 2))
    i = data.index(b"IDAT")
    n = struct.unpack(">I", data[i - 4:i])[0]
    raw = zlib.decompress(data[i + 4:i + 4 + n])
    check("PNG rows", raw == b"\x00" + px[:9] + b"\x00" + px[9:])

# views: the default (start) from collision.json, and a viewer dump folder
with tempfile.TemporaryDirectory() as t:
    os.makedirs(os.path.join(t, "WebShip", "three"))
    with open(os.path.join(t, "WebShip", "three", "collision.json"), "w") as f:
        f.write('{"start": {"floor_gltf": [133.6, 80.07, 248.79], "forward_gltf": [-0.92, 0, -0.38]}}')
    v = R.load_views(None, t)
    check("default start view", len(v) == 1 and v[0]["name"] == "start" and abs(v[0]["eye"][1] - 81.72) < 1e-9
          and v[0]["vfov"] == 75.0)
    os.makedirs(os.path.join(t, "dump", "palm"))
    with open(os.path.join(t, "dump", "palm", "cam.json"), "w") as f:
        f.write('{"eye": [135.5, 81.72, 243.5], "dir": [0.35, 0.55, -0.76], "vfov": 75, "aspect": 1.7778}')
    v = R.load_views(os.path.join(t, "dump"), t)
    check("views from a viewer dump", [x["name"] for x in v] == ["palm"] and v[0]["dir"][1] == 0.55)

print(f"{len(failures)} failure(s)" if failures else "all passed")
sys.exit(1 if failures else 0)
