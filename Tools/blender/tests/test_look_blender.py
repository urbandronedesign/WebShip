"""Blender-headless test of the look LUT bake (webship_export/look.py, Docs/PLAN_BLENDER_BAKE.md L1).

    blender -b -Y --factory-startup --python Tools/blender/tests/test_look_blender.py

Bakes the display LUT of the factory scene under Standard, AgX and Filmic and checks: Standard = the sRGB curve with
its clip at 1.0 on every node; the LUT against Blender's own transform on 2000 random colours (trilinear in shaper
space); AgX on a grey ramp against three.js's AgXToneMapping (a sanity check: three's is a fit of Blender's, through
a 2.2 power instead of the sRGB curve, so they agree to a few levels, not exactly); the look row validates; curves on
put the exposure into the LUT; the scene's settings come back. Prints WEBSHIP_LOOK_BLENDER_TEST PASS|FAIL.
"""
import os
import sys
import tempfile

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import look as L  # noqa: E402
from webship_export import sidecar as sc  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)
    else:
        print("ok  ", what)


def srgb(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def direct(scene, cols, tmp):
    """Blender's own transform of each colour (the same save_render path, 16-bit)."""
    n = len(cols)
    img = bpy.data.images.new("_t", n, 1, float_buffer=True, alpha=False)
    px = np.ones((n, 4), np.float32)
    px[:, :3] = cols
    img.pixels.foreach_set(px.ravel())
    st = scene.render.image_settings
    st.file_format, st.color_depth, st.color_mode = "PNG", "16", "RGB"
    dither, scene.render.dither_intensity = scene.render.dither_intensity, 0.0
    p = os.path.join(tmp, "_direct.png")
    img.save_render(p, scene=scene)
    scene.render.dither_intensity = dither
    r = bpy.data.images.load(p)
    r.colorspace_settings.name = "Non-Color"
    a = np.empty(n * 4, np.float32)
    r.pixels.foreach_get(a)
    bpy.data.images.remove(r)
    bpy.data.images.remove(img)
    return a.reshape(n, 4)[:, :3]


def three_agx(x):
    """three.js r186 AgXToneMapping (tonemapping_pars_fragment) then three's sRGB output encoding."""
    s2r = np.array([[0.6274040, 0.3292820, 0.0433136], [0.0690970, 0.9195400, 0.0113612],
                    [0.0163916, 0.0880132, 0.8955950]])
    inset = np.array([[0.856627153315983, 0.0951212405381588, 0.0482516061458583],
                      [0.137318972929847, 0.761241990602591, 0.101439036467562],
                      [0.11189821299995, 0.0767994186031903, 0.811302368396859]])
    outset = np.array([[1.1271005818144368, -0.11060664309660323, -0.016493938717834573],
                       [-0.1413297634984383, 1.157823702216272, -0.016493938717834257],
                       [-0.14132976349843826, -0.11060664309660294, 1.2519364065950405]])
    c = x @ s2r.T @ inset.T
    c = (np.log2(np.maximum(c, 1e-10)) + 12.47393) / (4.026069 + 12.47393)
    c = np.clip(c, 0, 1)
    c2, c4 = c * c, c ** 4
    c = 15.5 * c4 * c2 - 40.14 * c4 * c + 31.96 * c4 - 6.868 * c2 * c + 0.4298 * c2 + 0.1191 * c - 0.00232
    c = np.power(np.maximum(c @ outset.T, 0), 2.2)
    c = c @ np.linalg.inv(s2r).T
    return srgb(np.clip(c, 0, 1))


scene = bpy.context.scene
vs = scene.view_settings
tmp = tempfile.mkdtemp()
n = L.LUT_SIZE
rng = np.random.default_rng(7)
cols = np.exp2(rng.uniform(-12, 7, (2000, 3))).astype(np.float32)
vs.exposure = 0.75
keep = (scene.render.dither_intensity, scene.render.image_settings.file_format)

for vt in ("Standard", "AgX", "Filmic"):
    vs.view_transform = vt
    info = L.bake_lut(scene, tmp, name="lut_%s.png" % vt)
    check(info["size"] == n and not info["includes_exposure"], "%s: %d^3, exposure left out" % (vt, n))
    check(abs(vs.exposure - 0.75) < 1e-6 and (scene.render.dither_intensity, scene.render.image_settings.file_format)
          == keep, "%s: the scene's exposure, dither and file format are back" % vt)
    w, h, rows = L.read_png_rgb8(os.path.join(tmp, info["file"]))
    check((w, h) == (n * n, n), "%s: strip %dx%d" % (vt, w, h))
    vs.exposure = 0.0
    ref = direct(scene, cols, tmp)
    vs.exposure = 0.75
    got = np.array([L.lut_lookup(rows, n, c) for c in cols])
    e = np.abs(got - ref) * 255
    print("     %s LUT vs Blender: mean %.3f p99 %.3f max %.3f levels" % (vt, e.mean(), np.percentile(e, 99), e.max()))
    check(e.mean() < 0.3 and np.percentile(e, 99) < 1.5, "%s: LUT = Blender's transform (mean %.3f, p99 %.3f levels)"
          % (vt, e.mean(), np.percentile(e, 99)))
    if vt == "Standard":
        node = np.array([L.shaper_decode(i / (n - 1)) for i in range(n)])
        diag = np.array([[rows[i][(i + n * i) * 3 + k] for k in range(3)] for i in range(n)]) / 255.0
        de = np.abs(diag - srgb(node)[:, None]).max() * 255
        check(de <= 0.5 + 1e-6, "Standard: every grey node is the sRGB curve, clipped at 1.0 (%.3f levels)" % de)
        check(e.max() < 0.75, "Standard: everywhere within 0.75 level (%.3f)" % e.max())
    if vt == "AgX":
        g = np.exp2(np.linspace(-10, 6, 200))
        ours = np.array([L.lut_lookup(rows, n, (x, x, x)) for x in g])[:, 1]
        theirs = three_agx(np.stack([g, g, g], 1))[:, 1]
        d = np.abs(ours - theirs) * 255
        print("     AgX grey ramp vs three.js AgX: mean %.2f max %.2f levels" % (d.mean(), d.max()))
        check(d.mean() < 6 and d.max() < 15, "AgX: Blender's AgX near three.js's AgXToneMapping on a grey ramp "
              "(mean %.2f, max %.2f levels)" % (d.mean(), d.max()))

vs.view_transform = "Standard"
vs.use_curve_mapping = True
info = L.bake_lut(scene, tmp, name="lut_curve.png")
check(info["includes_exposure"], "curves on: the LUT carries the exposure")
row = L.look_row(scene, info)
check(sc.validate_look(row) == [], "the look row validates: %s" % sc.validate_look(row))
check(row["curve"] and len(row["curve"]["curves"]) == 4, "curve points written")
vs.use_curve_mapping = False
row = L.look_row(scene, None)
check(sc.validate_look(row) == [] and row["compositor"]["used"] in (True, False), "look row without a LUT validates")
for f in os.listdir(tmp):
    os.remove(os.path.join(tmp, f))
os.rmdir(tmp)

print("WEBSHIP_LOOK_BLENDER_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
