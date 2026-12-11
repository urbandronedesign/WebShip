"""Foliage cut-out from the colour map's alpha: the decision, pure (no `unreal`), so Tests/test_foliage_alpha.py runs
under plain Python; materials.color_alpha applies it.

Why (Docs/VEGETATION.md, cause 3): M_WS_Foliage took its opacity mask from OpacityMap.R only. Twinmotion's
M_TMStdFoliage cuts its leaves out of the COLOUR map's alpha whenever UseOpacityMap is off (UseMask 1, UseOpacityMap 0:
209 of Serre_GRP01's 237 foliage instances in the .udatasmith), so those instances carry no OpacityMap and the
converted ones fall back to Twinmotion's 1x1 T_Generic_M (or WebShip's white placeholder): a constant mask, leaf cards
drawn as whole quads in UE and on the web, and the glTF exporter wrote their colour as JPEG without alpha.

The asset registry's HasAlphaChannel tag cannot decide it: it read "False" on every Serre colour map (it comes from the
platform data, absent headless), while the sources are BGRA8 with a real cut-out (palm 77 % of the texels below the clip).
So the alpha is measured on the source pixels, exported as TGA (materials.color_alpha).
"""

from __future__ import annotations

import struct

# opacity maps that carry no cut-out: Twinmotion's generic 1x1 defaults (copied to /Game/WebShip/TwinmotionGeneric by
# materials.detach_twinmotion) and WebShip's white placeholders (the master's own default)
GENERIC_OPACITY = ("T_Generic_", "T_WS_White")
# M_WS_Foliage's opacity mask clip (the engine default, and the 0.333 the export carries as alphaCutoff)
CLIP = 1.0 / 3.0
# below this share of texels under the clip, the alpha is not a cut-out (an opaque BGRA texture, a few stray texels)
MIN_CUT_SHARE = 0.001


def asset_name(path: str | None) -> str:
    """'/Game/A/T_X.T_X' -> 'T_X'."""
    if not path:
        return ""
    return str(path).rsplit("/", 1)[-1].split(".")[0]


def opacity_map_is_generic(path: str | None) -> bool:
    """True when the instance's effective OpacityMap holds no cut-out of its own (unset, or a generic default)."""
    name = asset_name(path)
    return not name or name.startswith(GENERIC_OPACITY)


def tga_alpha(data: bytes) -> dict:
    """Alpha statistics of a TGA (types 2 and 10: uncompressed / RLE true colour), as UE's TGA exporter writes them.
    -> {"w", "h", "bpp", "has_alpha": bool, "cut_share": share of texels below CLIP, "min", "max"}."""
    if len(data) < 18:
        raise ValueError("not a TGA: too short")
    idlen, cmtype, itype = data[0], data[1], data[2]
    w, h = struct.unpack("<HH", data[12:16])
    bpp = data[16]
    off = 18 + idlen + (struct.unpack("<H", data[5:7])[0] * ((data[7] + 7) // 8) if cmtype else 0)
    n = bpp // 8
    if itype == 2:
        px = data[off:off + w * h * n]
    elif itype == 10:
        out = bytearray()
        i, need = off, w * h * n
        while len(out) < need:
            c = data[i]; i += 1
            if c & 0x80:
                out += data[i:i + n] * ((c & 0x7F) + 1); i += n
            else:
                k = (c + 1) * n; out += data[i:i + k]; i += k
        px = bytes(out[:need])
    else:
        raise ValueError(f"TGA image type {itype} not read (2 or 10 expected)")
    if bpp != 32 or not w or not h:
        return {"w": w, "h": h, "bpp": bpp, "has_alpha": False, "cut_share": 0.0, "min": 255, "max": 255}
    a = px[3::4]
    hist = [0] * 256
    for v in range(256):           # bytes.count per value: fast in C even on a 2048^2 map
        hist[v] = a.count(v)
    cut = sum(hist[:int(CLIP * 255 + 0.5)])
    lo = next(v for v in range(256) if hist[v])
    hi = next(v for v in range(255, -1, -1) if hist[v])
    return {"w": w, "h": h, "bpp": bpp, "has_alpha": lo < 255, "cut_share": cut / (w * h), "min": lo, "max": hi}


def use_color_alpha(opacity_path: str | None, stats: dict | None) -> bool:
    """The UseColorAlpha value for one M_WS_Foliage instance: on when its OpacityMap is generic (no cut-out of its own)
    AND its colour map's alpha really cuts (stats from tga_alpha). A real OpacityMap (Twinmotion billboards, WebShip
    impostor cards) always wins: their colour maps' alpha is not authored as a mask."""
    if not opacity_map_is_generic(opacity_path) or not stats:
        return False
    return bool(stats.get("has_alpha")) and float(stats.get("cut_share", 0.0)) >= MIN_CUT_SHARE
