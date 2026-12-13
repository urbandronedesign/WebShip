"""Blender (USD) materials that are not opaque: glass, cut-outs and invisible helpers. Pure data + logic (no `unreal`),
so Tests/test_usd_glass.py runs under plain Python; check_usd.py (the pre-import list) and materials.py (the materials
step, usd_convert) both call decide(), so the check and the step name the SAME glass.

Unreal's USD importer makes every Blender material a MaterialInstanceConstant of a /USDCore UsdPreviewSurface master
(Translucent when the stage gives it an opacity). Window glass is then a generic translucent surface with none of what
the Twinmotion route gives glass (Docs/UE_TO_WEBXR.md "Glass (thin walls)": dielectric, Fresnel opacity, thin
two-sided panes, the viewer's extras.webship_glass). The sidecar (Tools/blender/webship_export/sidecar.py) says what
each material was in Blender, so each one is judged from its row:

  hidden  the opacity is ~0 everywhere (a constant under HIDDEN_OPACITY) and Blender did not call it glass: a Cycles
          helper (the Classroom's dayLight_portal: Transparent BSDF boxes over the windows that only guide the sky
          light). Drawn, it is an invisible translucent sheet that still costs overdraw and a glTF mesh: its actors
          are deleted.
  mask    the opacity comes from a map whose texels are mostly 0 or 1 (BINARY_SHARE of them under BINARY_LO or
          over BINARY_HI, MIN_CUT of them cut): a cut-out (wire mesh, torn paper, leaves), not glass ->
          M_WS_Masked (BLEND_MASKED). A map the reader could not open is not called a mask (it stays glass, and is
          listed as unread).
  glass   the row says glass (a Glass / Refraction BSDF or a Principled with transmission: `glass` true or
          `transmission` > TRANSMISSION_GLASS), or its opacity is under GLASS_BELOW (constant, or a map's mean): the
          check_usd rule -> M_WS_Glass, exactly as Twinmotion glass (materials.FAMILY).
  opaque  everything else: left on its USD material.

The parameter mapping (glass_params / mask_params) speaks the WebShip masters' interface (Twinmotion's names). A
textured tint follows Twinmotion: the colour map goes to ColorMap (M_WS_Glass multiplies it by TintColor for
Lightmass and GlassDiffuse); the viewer's marker carries TintColor only, so a textured tint reaches the viewer as white.
"""

from __future__ import annotations

import re
import struct
import zlib

HIDDEN_OPACITY = 0.01      # a constant opacity at or under this, not glass: invisible -> hidden
GLASS_BELOW = 0.99         # the check_usd rule: an opacity (constant or a map's mean) under this is transparent
TRANSMISSION_GLASS = 0.5   # a Principled transmission over this is glass (the exporter's own threshold)
BINARY_LO, BINARY_HI = 0.1, 0.9
BINARY_SHARE = 0.8         # share of the texels at 0 or 1 that makes an opacity map a mask (the Classroom's dustbin
                           # wire mesh, baked at 256 px: 86 %, the rest an even ramp of anti-aliased wire edges)
MIN_CUT = 0.01             # and at least this share actually cut (at 0): an all-white map is not a cut-out
KINDS = ("hidden", "mask", "glass", "opaque")


# ---- the opacity map's pixels (PNG, as Blender writes them) --------------------------------------------------------

def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def png_channel(data: bytes) -> tuple:
    """(width, height, values): the first channel of a PNG (grey or red) as 0..255 ints (16-bit: the high byte).
    Non-interlaced 8 / 16-bit grey, grey+alpha, RGB, RGBA. Raises ValueError on anything else."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    i, idat, w = 8, b"", None
    while i + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        body = data[i + 8:i + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
        i += 12 + n
    if w is None:
        raise ValueError("PNG without IHDR")
    chans = {0: 1, 2: 3, 4: 2, 6: 4}.get(ctype)
    if chans is None or depth not in (8, 16) or inter:
        raise ValueError(f"PNG colour type {ctype}, depth {depth}, interlace {inter} not read")
    bpp = chans * depth // 8
    stride = w * bpp
    raw = zlib.decompress(idat)
    prev = bytearray(stride)
    out = bytearray(w * h)
    pos = 0
    for y in range(h):
        f = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                line[x] = (line[x] + ((line[x - bpp] if x >= bpp else 0) + prev[x]) // 2) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                c = prev[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + _paeth(a, prev[x], c)) & 255
        out[y * w:(y + 1) * w] = line[0::bpp]
        prev = line
    return w, h, bytes(out)


def opacity_stats(values: bytes) -> dict:
    """{"binary_share", "cut_share", "mean", "min", "n"} of 0..255 values (BINARY_LO / BINARY_HI as fractions of 255)."""
    n = len(values)
    if not n:
        return {"binary_share": 0.0, "cut_share": 0.0, "mean": 1.0, "min": 1.0, "n": 0}
    hist = [values.count(v) for v in range(256)]
    lo, hi = int(BINARY_LO * 255), int(BINARY_HI * 255 + 0.999)
    binary = sum(hist[:lo + 1]) + sum(hist[hi:])
    return {"binary_share": round(binary / n, 4), "cut_share": round(sum(hist[:lo + 1]) / n, 4), "mean": round(sum(v * c for v, c in enumerate(hist)) / n / 255, 4),
            "min": round(next(v for v in range(256) if hist[v]) / 255, 4), "n": n}


def png_opacity_stats(path: str) -> dict | None:
    """opacity_stats of a PNG file, or None when it cannot be read."""
    try:
        with open(path, "rb") as f:
            return opacity_stats(png_channel(f.read())[2])
    except (OSError, ValueError, zlib.error, struct.error):
        return None


# ---- the decision --------------------------------------------------------------------------------------------------

def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def opacity_rows(row: dict, atlases: list | None = None, name: str | None = None) -> list:
    """Every opacity entry of a material: its own, its variants', and its atlases' (mesh-mode bakes)."""
    out = [r.get("opacity") for r in [row] + [v for v in row.get("variants") or [] if isinstance(v, dict)]]
    for a in atlases or []:
        if a.get("mesh") in (row.get("atlases") or []) and (name is None or name in (a.get("materials") or [name])):
            out.append(a.get("opacity"))
    return [o for o in out if isinstance(o, dict)]


def _value(op: dict) -> float:
    if op.get("constant") is not None:
        return _num(op["constant"], 1.0)
    return _num(op.get("mean"), 1.0)


def is_glass_flag(row: dict) -> bool:
    """Blender called it glass: a Glass / Refraction BSDF (baked rows: `glass`), or a transmission over the threshold."""
    return bool(row.get("glass")) or _num(row.get("transmission"), 0.0) > TRANSMISSION_GLASS


def decide(row: dict, stats=None, atlases: list | None = None, name: str | None = None) -> dict:
    """One sidecar material row -> {"kind": hidden|mask|glass|opaque, "why": str, "opacity": the lowest opacity,
    "unread": [opacity maps that could not be read]}. stats(texture rel path) -> opacity_stats or None."""
    ops = opacity_rows(row, atlases, name)
    legacy = (row.get("constants") or {}).get("opacity")
    if not ops and legacy is not None:
        ops = [{"constant": legacy}]
    low = min((_value(o) for o in ops), default=1.0)
    out = {"kind": "opaque", "why": "opaque", "opacity": round(low, 4), "unread": []}
    flagged = is_glass_flag(row)
    consts = [o for o in ops if o.get("constant") is not None]
    maps = [o for o in ops if o.get("constant") is None and o.get("texture")]
    if not flagged and ops and not maps and max(_num(o["constant"], 1.0) for o in consts) <= HIDDEN_OPACITY:
        out.update(kind="hidden", why=f"opacity {low:g} everywhere, not glass in Blender (a Cycles helper)")
        return out
    if maps and not flagged:
        seen = []
        for o in maps:
            s = stats(o["texture"]) if stats else None
            if s is None:
                out["unread"].append(o["texture"])
            seen.append(s)
        if seen and all(s is not None and s["binary_share"] >= BINARY_SHARE
                            and s.get("cut_share", 1.0) >= MIN_CUT for s in seen):
            share = min(s["binary_share"] for s in seen)
            out.update(kind="mask", why=f"opacity map {share:.0%} of texels at 0 or 1: a cut-out")
            return out
    if flagged:
        tr = row.get("transmission")
        out.update(kind="glass", why="glass in Blender" + (f" (transmission {_num(tr, 1.0):g})" if tr is not None else ""))
    elif low < GLASS_BELOW:
        out.update(kind="glass", why=f"opacity {low:g}" + (" (a map's mean)" if maps else ""))
    return out


def decide_all(materials: dict, stats=None, atlases: list | None = None) -> dict:
    """{material name: decide(row)} for a sidecar's materials."""
    return {n: decide(r, stats, atlases, n) for n, r in (materials or {}).items() if isinstance(r, dict)}


def names_of(decisions: dict, kind: str) -> list:
    return sorted(n for n, d in decisions.items() if d["kind"] == kind)


# ---- from the sidecar row to the Unreal instance -------------------------------------------------------------------

def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name or "")


def mi_leaf(mi_name: str) -> str:
    """The USD material prim a USD importer instance is named after: MI_<prim>[_<n>_TwoSided]."""
    m = re.fullmatch(r"MI_(.+?)(_\d+_TwoSided)?", mi_name or "")
    return m.group(1) if m else (mi_name or "")


def texture_asset_name(rel: str | None) -> str | None:
    """The Texture2D the USD importer makes of a sidecar texture path: T_<file stem>."""
    if not rel:
        return None
    stem = rel.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return "T_" + safe(stem)


def prim_index(materials: dict, atlases: list | None = None) -> dict:
    """{material prim leaf: (sidecar material name, the sub-row with that prim's own textures / constants / opacity)}:
    a row's own prim, its variants' prims (per-object variation) and its atlases' prims (mesh-mode bakes)."""
    out = {}
    for name, row in (materials or {}).items():
        if not isinstance(row, dict):
            continue
        if row.get("prim"):
            out[row["prim"].rsplit("/", 1)[-1]] = (name, row)
        elif not row.get("variants") and not row.get("atlases"):
            out[safe(name)] = (name, row)
        for v in row.get("variants") or []:
            if isinstance(v, dict) and v.get("prim"):
                out[v["prim"].rsplit("/", 1)[-1]] = (name, v)
        for a in atlases or []:
            if a.get("mesh") not in (row.get("atlases") or []):
                continue
            for p in a.get("prims") or []:
                leaf = p.rsplit("/", 1)[-1]
                if leaf.startswith(safe(name) + "__") or len(a.get("prims") or []) == 1:
                    out.setdefault(leaf, (name, a))
    return out


def _sub(sub: dict, row: dict, key: str) -> dict:
    """sub's dict `key` over the row's (a variant inherits nothing it does not carry, but a bare sub-row falls back)."""
    d = dict((row or {}).get(key) or {})
    d.update((sub or {}).get(key) or {})
    return d


def _rgb(v, default=(1.0, 1.0, 1.0)):
    try:
        r, g, b = [float(x) for x in list(v)[:3]]
        return (r, g, b)
    except (TypeError, ValueError):
        return default


def glass_params(sub: dict, row: dict | None = None) -> dict:
    """M_WS_Glass values for one instance: {"textures": {param: rel}, "scalars": {...}, "vectors": {...}}.
    Tint: the constant base colour, else white with the colour map on ColorMap (Twinmotion's textured tint). Opacity:
    a constant wins over a map (the exporter writes a constant partial opacity as a tiny tile only so Blender's USD
    writer follows it). Dielectric: the master's metallic is 0 whatever the row says."""
    row = row or {}
    tex, const = _sub(sub, row, "textures"), _sub(sub, row, "constants")
    op = (sub or {}).get("opacity") or row.get("opacity") or {}
    out = {"textures": {}, "scalars": {}, "vectors": {}}
    if tex.get("base_color"):
        out["textures"]["ColorMap"] = tex["base_color"]
    out["vectors"]["TintColor"] = _rgb(const.get("base_color")) if "base_color" in const else (1.0, 1.0, 1.0)
    if op.get("constant") is not None or not op.get("texture"):
        out["scalars"].update(OpacityAmount=_num(op.get("constant", const.get("opacity", 1.0)), 1.0), UseOpacityMap=0.0)
    else:
        out["textures"]["OpacityMap"] = op["texture"]
        out["scalars"].update(OpacityAmount=1.0, UseOpacityMap=1.0)
    if tex.get("roughness"):
        out["textures"]["RoughnessMap"] = tex["roughness"]
        out["scalars"]["RoughnessAmount"] = 1.0
    else:
        out["scalars"]["RoughnessAmount"] = _num(const.get("roughness"), 0.0)
    if tex.get("normal"):
        out["textures"]["NormalMap"] = tex["normal"]
    return out


def mask_params(sub: dict, row: dict | None = None) -> dict:
    """M_WS_Masked values for one cut-out instance (OpacityMap.R is the mask)."""
    row = row or {}
    tex, const = _sub(sub, row, "textures"), _sub(sub, row, "constants")
    op = (sub or {}).get("opacity") or row.get("opacity") or {}
    out = {"textures": {}, "scalars": {}, "vectors": {}}
    if tex.get("base_color"):
        out["textures"]["ColorMap"] = tex["base_color"]
        out["vectors"]["TintColor"] = (1.0, 1.0, 1.0)
    else:
        out["vectors"]["TintColor"] = _rgb(const.get("base_color"), (0.8, 0.8, 0.8))
    mask = op.get("texture") or tex.get("opacity")
    if mask:
        out["textures"]["OpacityMap"] = mask
    for ch, amount in (("roughness", "RoughnessAmount"), ("metallic", "MetallicAmount")):
        if tex.get(ch):
            out["textures"]["RoughnessMap" if ch == "roughness" else "MetallicMap"] = tex[ch]
            out["scalars"][amount] = 1.0
        else:
            out["scalars"][amount] = _num(const.get(ch), 1.0 if ch == "roughness" else 0.0)
    if tex.get("normal"):
        out["textures"]["NormalMap"] = tex["normal"]
    return out
