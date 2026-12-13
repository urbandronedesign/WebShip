"""Pure-Python tests (no bpy) for the look LUT's shaper, strip layout, PNG writer / reader and CPU lookup
(webship_export/look.py, Docs/PLAN_BLENDER_BAKE.md L1).

    python Tools/blender/tests/test_look.py
"""
import importlib.util
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ws_look", os.path.join(HERE, "..", "webship_export", "look.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def srgb(x):
    x = min(max(x, 0.0), 1.0)
    return 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055


# --- shaper: the documented constants, a round trip, the clamps, and Standard's clip on a node
check((L.SHAPER_LO, L.SHAPER_HI, L.LUT_SIZE) == (-15.0, 9.0, 65), "shaper constants (look.js holds the same)")
for x in (3.1e-5, 0.001, 0.18, 1.0, 7.5, 500.0):
    check(abs(L.shaper_decode(L.shaper_encode(x)) / x - 1) < 1e-9, "shaper round trip at %g" % x)
check(L.shaper_encode(0.0) == 0.0 and L.shaper_encode(-1.0) == 0.0, "0 and negatives go to the first node")
check(L.shaper_encode(1e6) == 1.0, "over 512 clamps to the last node")
n = L.LUT_SIZE
k1 = L.shaper_encode(1.0) * (n - 1)
check(abs(k1 - round(k1)) < 1e-9, "1.0 (Standard's clip) is a lattice node: %.6f" % k1)
check(abs(L.shaper_encode(0.18) * 24 - (math.log2(0.18) + 15)) < 1e-9, "middle grey sits 12.47 stops over the bottom")

# --- the strip layout
lat = L.lattice(5)
check(len(lat) == 5 and len(lat[0]) == 25, "strip is N tall, N^2 wide")
check(lat[2][3 + 5 * 4] == (L.shaper_decode(3 / 4), L.shaper_decode(2 / 4), L.shaper_decode(4 / 4)),
      "pixel (x = r + N b, y = g) holds (r, g, b)")

# --- PNG round trip + a Standard LUT built here from the sRGB curve: the lookup matches the curve
rows = []
for g in range(n):
    row = bytearray()
    for x in range(n * n):
        r, b = x % n, x // n
        row += bytes(int(round(255 * srgb(L.shaper_decode(i / (n - 1))))) for i in (r, g, b))
    rows.append(row)
tmp = tempfile.mkdtemp()
p = os.path.join(tmp, "lut.png")
L.write_png_rgb8(p, rows)
w, h, back = L.read_png_rgb8(p)
check((w, h) == (n * n, n) and all(bytes(a) == bytes(b) for a, b in zip(rows, back)), "PNG round trip is exact")
worst = 0.0
for i in range(400):
    x = 2 ** (-14 + i * 16 / 399)
    got = L.lut_lookup(back, n, (x, x * 0.5, min(x * 2, 600)))
    for c, v in zip(got, (x, x * 0.5, min(x * 2, 600))):
        worst = max(worst, abs(c - srgb(v)) * 255)
check(worst < 0.75, "the Standard LUT reproduces the sRGB curve to %.3f 8-bit levels (< 0.75)" % worst)
check(L.lut_lookup(back, n, (5.0, 5.0, 5.0)) == [1.0, 1.0, 1.0], "over 1.0 Standard clips to white")
os.remove(p)
os.rmdir(tmp)

print("WEBSHIP_LOOK_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
