"""Foliage cut-out from the colour map's alpha (webship/foliage_alpha.py), no Unreal. Run with the engine Python:

    python Tests/test_foliage_alpha.py

Values are Serre_GRP01 (2026-12-12): palm / banana / boxwood colour maps BGRA8 with 77 / 18 / 38 % of the texels below
the 1/3 clip, OpacityMap the generic T_Generic_M (209 Twinmotion foliage instances) or the white placeholder (7 grass
instances); 28 billboards with a real T_Billboard_Opacity; 47 WebShip impostor cards with T_Imp_*_M.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import foliage_alpha as A  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def tga(w, h, alphas, bpp=32, rle=False):
    """A TGA as UE's exporter writes it: BGRA texels, alpha per texel from `alphas` (cycled)."""
    n = bpp // 8
    px = [bytes([10, 20, 30] + ([alphas[i % len(alphas)]] if n == 4 else [])) for i in range(w * h)]
    head = struct.pack("<BBBHHBHHHHBB", 0, 0, 10 if rle else 2, 0, 0, 0, 0, 0, w, h, bpp, 8)
    if not rle:
        return head + b"".join(px)
    body = b""
    for p in px:                     # raw packets of one texel, plus one run packet to exercise both paths
        body += bytes([0]) + p
    return head + body


s = A.tga_alpha(tga(4, 4, [0, 255, 255, 255]))
check("uncompressed 32-bit: a quarter cut", s["has_alpha"] and abs(s["cut_share"] - 0.25) < 1e-9 and s["min"] == 0, s)
s = A.tga_alpha(tga(4, 4, [0, 255, 255, 255], rle=True))
check("RLE 32-bit reads the same", abs(s["cut_share"] - 0.25) < 1e-9, s)
run = struct.pack("<BBBHHBHHHHBB", 0, 0, 10, 0, 0, 0, 0, 0, 2, 2, 32, 8) + bytes([0x83, 1, 2, 3, 0])
s = A.tga_alpha(run)
check("RLE run packet: 4 texels at alpha 0", s["cut_share"] == 1.0 and s["max"] == 0, s)
s = A.tga_alpha(tga(4, 4, [255]))
check("opaque BGRA: no alpha", not s["has_alpha"] and s["cut_share"] == 0, s)
s = A.tga_alpha(tga(4, 4, [255], bpp=24))
check("24-bit: no alpha", not s["has_alpha"] and s["bpp"] == 24, s)
s = A.tga_alpha(tga(4, 4, [84, 85, 200, 255]))
check("the clip is 1/3: 84 cuts, 85 does not", abs(s["cut_share"] - 0.25) < 1e-9, s)
try:
    A.tga_alpha(b"\0" * 10)
    check("short data raises", False)
except ValueError:
    check("short data raises", True)

check("generic: T_Generic_M", A.opacity_map_is_generic("/Game/WebShip/TwinmotionGeneric/T_Generic_M.T_Generic_M"))
check("generic: white placeholder", A.opacity_map_is_generic("/Game/WebShip/Materials/T_WS_WhiteLinear.T_WS_WhiteLinear"))
check("generic: unset", A.opacity_map_is_generic(None) and A.opacity_map_is_generic(""))
check("not generic: billboard opacity", not A.opacity_map_is_generic("/Game/TM/x/T_Billboard_Opacity.T_Billboard_Opacity"))
check("not generic: impostor mask", not A.opacity_map_is_generic("/Game/WebShip/Impostors/T_Imp_Banana_plant_1_M.T_Imp_Banana_plant_1_M"))

palm = {"has_alpha": True, "cut_share": 0.7658}
check("palm on T_Generic_M: on", A.use_color_alpha("/Game/WebShip/TwinmotionGeneric/T_Generic_M.T_Generic_M", palm))
check("grass on the placeholder: on", A.use_color_alpha("/Game/WebShip/Materials/T_WS_WhiteLinear.T_WS_WhiteLinear",
                                                        {"has_alpha": True, "cut_share": 0.9083}))
check("billboard with its own opacity map: off", not A.use_color_alpha("/Game/TM/T_Billboard_Opacity.T_Billboard_Opacity", palm))
check("opaque colour map: off", not A.use_color_alpha(None, {"has_alpha": False, "cut_share": 0.0}))
check("a few stray texels: off", not A.use_color_alpha(None, {"has_alpha": True, "cut_share": 0.0001}))
check("unread texture: off", not A.use_color_alpha(None, None))

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
