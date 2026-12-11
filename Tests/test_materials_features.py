"""Twinmotion material parameters -> glTF material features (webship/materials_features.py), no Unreal.
Run with the engine Python:

    python Tests/test_materials_features.py

Values are Serre_GRP01 (2026-12-11): UseClearCoat 0 on all 545 materials that carry it, ClearCoatAmount 0.75 /
ClearCoatRoughness 0.05 defaults, glass IndexOfRefraction 1.0 (ClearGlass01) and 1.52 (GlassSide), fabric
FuzzynessAmount 1.0.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import materials_features as F  # noqa: E402

failures = []
EMPTY = {"master": None, "scalars": {}, "vectors": {}}


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


r = F.features_for({"UseClearCoat": 0.0, "ClearCoatAmount": 0.75, "ClearCoatRoughness": 0.05}, "M_TMStdOpaque", "M_WS_Opaque")
check("opaque, UseClearCoat 0 (the Serre default): unchanged", r == EMPTY, r)
check("no params at all: unchanged", F.features_for({}, "M_TMStdOpaque", "M_WS_Opaque") == EMPTY)
check("foliage / emissive / decal / masked: unchanged even with UseClearCoat 1",
      all(F.features_for({"UseClearCoat": 1.0}, f, t) == EMPTY for f, t in
          (("M_TMStdFoliage", "M_WS_Foliage"), ("M_TMStdEmissive", "M_WS_Emissive"), ("M_TMStdDecal", "M_WS_Decal"),
           ("M_TMStdOpaque", "M_WS_Masked"))))

r = F.features_for({"UseClearCoat": 1.0, "ClearCoatAmount": 0.6, "ClearCoatRoughness": 0.1}, "M_TMStdOpaque", "M_WS_Opaque")
check("UseClearCoat 1 -> clearcoat master with the amounts",
      r["master"] == "M_WS_ClearCoat" and r["scalars"] == {"ClearCoatAmount": 0.6, "ClearCoatRoughness": 0.1}, r)
r = F.features_for({"UseClearCoat": 1.0}, "M_TMStdOpaque", "M_WS_Opaque")
check("UseClearCoat 1, amounts missing -> Twinmotion defaults 0.75 / 0.05", r["scalars"] == {"ClearCoatAmount": 0.75, "ClearCoatRoughness": 0.05}, r)
r = F.features_for({"UseClearCoat": 1.0, "ClearCoatAmount": 3.0, "ClearCoatRoughness": -1.0}, "M_TMStdOpaque", "M_WS_Opaque")
check("amounts clamp to 0..1", r["scalars"] == {"ClearCoatAmount": 1.0, "ClearCoatRoughness": 0.0}, r)
r = F.features_for({"UseClearCoat": 0.0}, "M_TMCarPaint", "M_WS_Opaque")
check("car paint is clear-coated by nature", r["master"] == "M_WS_ClearCoat" and r["scalars"]["ClearCoatAmount"] == 1.0, r)

r = F.features_for({"FuzzynessAmount": 1.0, "TintColor": (0.081597, 0.081597, 0.081597)}, "M_TMStdFabric", "M_WS_Opaque")
check("fabric -> cloth master, fuzz colour from the tint",
      r["master"] == "M_WS_Cloth" and r["scalars"] == {"ClothAmount": 1.0} and r["vectors"]["FuzzColor"] == (0.081597,) * 3 + (1.0,), r)
r = F.features_for({"FuzzynessAmount": 0.0}, "M_TMStdFabric", "M_WS_Opaque")
check("fabric with no fuzz stays opaque", r == EMPTY, r)
r = F.features_for({"UseClearCoat": 1.0, "FuzzynessAmount": 0.4}, "M_TMStdFabric", "M_WS_Opaque")
check("fabric wins over clear coat (one shading model per master)", r["master"] == "M_WS_Cloth" and r["scalars"] == {"ClothAmount": 0.4}, r)

r = F.features_for({"IndexOfRefraction": 1.52}, "M_TMStdThinTranslucentNEW", "M_WS_Glass")
check("glass: ior from Twinmotion, no master change", r == {"master": None, "scalars": {"IndexOfRefraction": 1.52}, "vectors": {}}, r)
check("glass ior 1.0 stays 1.0 (what the exporter wrote before)", F.features_for({"IndexOfRefraction": 1.0}, "M_TMStdTranslucentNEW", "M_WS_Glass")["scalars"] == {"IndexOfRefraction": 1.0})
check("glass without the parameter: 1.5, water 1.33",
      F.features_for({}, "M_StdTranslucentNEW", "M_WS_Glass")["scalars"]["IndexOfRefraction"] == 1.5
      and F.features_for({}, "M_TMWater", "M_WS_Glass")["scalars"]["IndexOfRefraction"] == 1.33)
check("glass ior clamps to 1..2.5", F.features_for({"IndexOfRefraction": 0.2}, "M_TMStdTranslucentNEW", "M_WS_Glass")["scalars"]["IndexOfRefraction"] == 1.0
      and F.features_for({"IndexOfRefraction": 9}, "M_TMStdTranslucentNEW", "M_WS_Glass")["scalars"]["IndexOfRefraction"] == 2.5)
check("every family named in the data is a Twinmotion master", all(f.startswith("M_TM") for f in
      list(F.CLEARCOAT_FAMILIES) + list(F.CLOTH_FAMILIES) + list(F.ALWAYS_CLEARCOAT) + list(F.GLASS_IOR)))

print("\nFAILED: " + ", ".join(failures) if failures else "\nAll passed.")
sys.exit(1 if failures else 0)
