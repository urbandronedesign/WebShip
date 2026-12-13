"""WebShip look: how Blender DISPLAYS the scene, carried to the three.js viewer (Docs/PLAN_BLENDER_BAKE.md 6d, L1).

Two things leave the export:

- the sidecar's `look` row (sidecar.validate_look): the view transform, look, exposure, gamma, display device, curve
  mapping (+ its points), white balance, film transparency and the compositor (used or not, its Glare nodes, the
  other node kinds listed as not reproduced);
- `look_lut.png` next to the USD: Blender's OWN display chain (view transform + look + white balance + curves + gamma
  + display, everything but exposure unless curves are on) sampled on a 65^3 lattice. Each lattice colour is a
  scene-linear value put through a log2 SHAPER; Blender turns the lattice into display values with
  `Image.save_render` (which applies the scene's colour management to a non-float file), so Standard, Filmic, AgX,
  any look and the curves come out exactly as Blender shows them, with no transform written twice.

The shaper (the same constants in the viewer, Tools/three/viewer/look.js):

    t = (log2(x) - LO) / (HI - LO), clamped to 0..1;   x = 2^(LO + t (HI - LO))
    LO = -15, HI = +9  (x from 3.1e-5 to 512: middle grey 0.18 = log2 -2.47, so 12.5 stops under it, 11.5 over)

Why these: 24 stops on 65 nodes is 0.375 stop a step, and log2(1.0) = 0 = LO + 40 steps, so Standard's clip at 1.0
falls ON a node (no blur of the shoulder by the interpolation); 11.5 stops over grey covers Filmic's white (+6.5) and
the part of AgX's range where its curve still moves (its log encoding reaches 2^12.5 absolute, but its display is
within 1/255 of white long before 512); 12.5 stops under grey reaches 0.1/255 in Standard, so the darkest node is
black on any 8-bit display. Why 65 and not 33 (measured on 4200 colours against Blender's own transform, Blender
5.3, in 8-bit levels, mean / 99th percentile / max): Standard 0.13 / 0.48 / 0.49 at 65 against 0.22 / 1.5 / 1.6 at
33; AgX 0.19 / 1.1 / 5.3 against 0.36 / 2.1 / 14.9; Filmic 0.20 / 1.1 / 6.7 against 0.48 / 3.6 / 12.9 (the maxima are
saturated colours at the gamut edge, where trilinear interpolation bends a hue). 65^3 is a 60-230 KB PNG and 1.1 MB
of RGBA8 texture, read with one texture fetch per pixel like 33^3.

The strip (PNG, 8-bit RGB, no colour profile): N^2 wide, N tall; pixel (x, y) is the node r = x mod N, b = x div N,
g = y (top row g = 0); its value is the display-encoded (sRGB curve applied, as Blender writes it) colour.
"""
import math
import os
import struct
import zlib

LUT_NAME = "look_lut.png"
LUT_SIZE = 65
SHAPER_LO = -15.0
SHAPER_HI = 9.0


# ---- shaper (pure; the viewer's twin is look.js shaperEncode / shaperDecode)
def shaper_encode(x):
    x = max(float(x), 2.0 ** SHAPER_LO)
    return min(1.0, max(0.0, (math.log2(x) - SHAPER_LO) / (SHAPER_HI - SHAPER_LO)))


def shaper_decode(t):
    return 2.0 ** (SHAPER_LO + float(t) * (SHAPER_HI - SHAPER_LO))


def shaper_dict():
    return {"kind": "log2", "lo": SHAPER_LO, "hi": SHAPER_HI}


def lattice(n=LUT_SIZE):
    """The scene-linear lattice as rows of the strip: a list of n rows (g), each n*n RGB triples (x = r + n b)."""
    v = [shaper_decode(i / (n - 1)) for i in range(n)]
    return [[(v[x % n], v[g], v[x // n]) for x in range(n * n)] for g in range(n)]


# ---- PNG (8-bit RGB, filter 0), pure Python: the bytes are exactly the LUT's, no encoder in between
def write_png_rgb8(path, rows):
    """rows: list of rows, each a bytes / bytearray of width*3 values."""
    h, w = len(rows), len(rows[0]) // 3
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def read_png_rgb8(path):
    """(w, h, rows) of an 8-bit RGB / RGBA PNG (non-interlaced; every filter type). For the tests and the export."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, w, h, bpp = 8, b"", None, None, 3
    while pos < len(data):
        ln, = struct.unpack(">I", data[pos:pos + 4])
        tag, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + ln]
        if tag == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype not in (2, 6) or inter:
                raise ValueError("only 8-bit RGB / RGBA, non-interlaced")
            bpp = 3 if ctype == 2 else 4
        elif tag == b"IDAT":
            idat += body
        pos += 12 + ln
    raw = zlib.decompress(idat)
    stride, rows, prev = w * bpp, [], bytearray(w * bpp)
    for y in range(h):
        ft, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 1:
                line[i] = (line[i] + a) & 255
            elif ft == 2:
                line[i] = (line[i] + b) & 255
            elif ft == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 255
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line if bpp == 3 else b"".join(line[j:j + 3] for j in range(0, stride, 4))))
        prev = line
    return w, h, rows


def lut_lookup(rows, n, rgb):
    """The LUT applied to one scene-linear colour on the CPU (trilinear in shaper space, as the GPU's 3D texture):
    display-encoded 0..1 values. rows: the strip's rows (read_png_rgb8)."""
    t = [shaper_encode(c) * (n - 1) for c in rgb]
    i0 = [min(int(math.floor(x)), n - 2) for x in t]
    f = [x - i for x, i in zip(t, i0)]
    out = [0.0, 0.0, 0.0]
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = (f[0] if dr else 1 - f[0]) * (f[1] if dg else 1 - f[1]) * (f[2] if db else 1 - f[2])
                if w == 0:
                    continue
                r, g, b = i0[0] + dr, i0[1] + dg, i0[2] + db
                px = (r + n * b) * 3
                for k in range(3):
                    out[k] += w * rows[g][px + k] / 255.0
    return out


# ---- what Blender says (bpy)
_SKIP_NODES = {"NodeFrame", "NodeReroute", "CompositorNodeRLayers", "NodeGroupInput", "NodeGroupOutput",
               "CompositorNodeComposite", "CompositorNodeViewer", "CompositorNodeOutputFile"}
_GLARE_KEYS = ("type", "quality", "threshold", "smoothness", "maximum", "strength", "saturation", "size", "mix",
               "streaks", "fade", "iterations")


def _sock_val(v):
    if isinstance(v, str):
        return v
    try:
        return [round(float(x), 6) for x in v]
    except TypeError:
        pass
    try:
        return round(float(v), 6)
    except (TypeError, ValueError):
        return str(v)


def _glare_row(node):
    """A Glare node's settings: Blender 5.x keeps them in input sockets, 4.x in node properties."""
    row = {"name": node.name, "muted": bool(node.mute)}
    for k in _GLARE_KEYS:
        sock = next((s for s in node.inputs if s.name.lower().replace(" ", "_") == k), None)
        if sock is not None and hasattr(sock, "default_value"):
            row[k] = _sock_val(sock.default_value)
            continue
        attr = {"type": "glare_type", "quality": "quality"}.get(k, k)
        if hasattr(node, attr):
            row[k] = _sock_val(getattr(node, attr))
    return row


def compositor_row(scene):
    """{"used", "tree", "glare": [...], "not_reproduced": [node kinds]}. Blender 5.x: scene.compositing_node_group
    (scene.use_nodes is gone / deprecated); 4.x: scene.node_tree + scene.use_nodes. "used": the render runs it
    (render.use_compositing and a tree that is on)."""
    tree = getattr(scene, "compositing_node_group", None) if hasattr(scene, "compositing_node_group") else None
    on = tree is not None
    if tree is None:
        tree = getattr(scene, "node_tree", None)
        on = tree is not None and bool(getattr(scene, "use_nodes", False))
    if tree is None:
        return {"used": False, "tree": None, "glare": [], "not_reproduced": []}
    used = on and bool(getattr(scene.render, "use_compositing", True))
    glare, other = [], set()
    for n in tree.nodes:
        if n.bl_idname == "CompositorNodeGlare":
            glare.append(_glare_row(n))
        elif n.bl_idname not in _SKIP_NODES and not n.mute:
            other.add(n.bl_idname)
    return {"used": used, "tree": tree.name, "glare": glare, "not_reproduced": sorted(other)}


def _curve_row(vs):
    cm = vs.curve_mapping
    return {"black_level": _sock_val(cm.black_level), "white_level": _sock_val(cm.white_level),
            "curves": [[[round(p.location[0], 6), round(p.location[1], 6)] for p in c.points] for c in cm.curves]}


def look_row(scene, lut=None):
    """The sidecar's `look` row for the scene (lut: bake_lut's result, or None when not baked)."""
    vs, ds = scene.view_settings, scene.display_settings
    row = {
        "view_transform": vs.view_transform,
        "look": vs.look,
        "exposure": round(float(vs.exposure), 6),
        "gamma": round(float(vs.gamma), 6),
        "display_device": ds.display_device,
        "use_curve_mapping": bool(vs.use_curve_mapping),
        "curve": _curve_row(vs) if vs.use_curve_mapping else None,
        "white_balance": None,
        "film_transparent": bool(scene.render.film_transparent),
        "compositor": compositor_row(scene),
        "lut": lut,
    }
    if getattr(vs, "use_white_balance", False):
        row["white_balance"] = {"temperature": round(float(vs.white_balance_temperature), 3),
                                "tint": round(float(vs.white_balance_tint), 3)}
    return row


def bake_lut(scene, out_dir, n=LUT_SIZE, name=LUT_NAME):
    """Blender's display chain on the lattice -> <out_dir>/<name>. Returns the sidecar's look.lut dict.

    The lattice goes in as a float image (scene linear), Image.save_render writes it as a 16-bit PNG through the
    scene's view settings (dither off), the result is read back and rounded to 8 bits. Exposure is left OUT (set to 0
    for the bake, the viewer multiplies by 2^exposure before the LUT) unless curve mapping is on: Blender applies the
    curves on scene-linear values before its exposure, so then the LUT carries the exposure (includes_exposure)."""
    import bpy
    import numpy as np
    vs, r = scene.view_settings, scene.render
    st = r.image_settings
    keep = {"exposure": vs.exposure, "dither": r.dither_intensity, "fmt": st.file_format, "depth": st.color_depth,
            "mode": st.color_mode}
    keep_cm = getattr(st, "color_management", None)
    with_exposure = bool(vs.use_curve_mapping)
    tmp = os.path.join(out_dir, "_look_lattice.png")
    img = out = None
    try:
        if not with_exposure:
            vs.exposure = 0.0
        r.dither_intensity = 0.0
        if keep_cm is not None:
            st.color_management = "FOLLOW_SCENE"
        st.file_format, st.color_depth, st.color_mode = "PNG", "16", "RGB"
        lat = np.array(lattice(n), np.float32)                     # (n, n*n, 3), top row first
        px = np.ones((n, n * n, 4), np.float32)
        px[..., :3] = lat[::-1]                                     # Blender's rows run bottom-up
        img = bpy.data.images.new("_ws_look_lattice", n * n, n, float_buffer=True, alpha=False)
        img.pixels.foreach_set(px.ravel())
        img.save_render(tmp, scene=scene)
        out = bpy.data.images.load(tmp)
        out.colorspace_settings.name = "Non-Color"
        got = np.empty(n * n * n * 4, np.float32)
        out.pixels.foreach_get(got)
        got = got.reshape(n, n * n, 4)[::-1, :, :3]
        q = np.clip(np.round(got * 255.0), 0, 255).astype(np.uint8)
        write_png_rgb8(os.path.join(out_dir, name), [q[y].tobytes() for y in range(n)])
        return {"file": name, "size": n, "shaper": shaper_dict(), "encoding": "srgb8",
                "layout": "x = r + N b, y = g (top row g = 0)", "includes_exposure": with_exposure,
                "input_space": img.colorspace_settings.name,
                "max_16bit_vs_8bit": round(float(np.abs(got - q / 255.0).max()), 6)}
    finally:
        vs.exposure = keep["exposure"]
        r.dither_intensity = keep["dither"]
        st.file_format, st.color_depth, st.color_mode = keep["fmt"], keep["depth"], keep["mode"]
        if keep_cm is not None:
            st.color_management = keep_cm
        for i in (img, out):
            if i is not None:
                bpy.data.images.remove(i)
        if os.path.exists(tmp):
            os.remove(tmp)
