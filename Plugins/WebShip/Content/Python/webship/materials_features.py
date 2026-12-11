"""Twinmotion material parameters -> the glTF material features the UE glTF exporter can carry. Pure data + logic
(no `unreal`), so Tests/test_materials_features.py runs under plain Python; materials.py applies the result.

What the exporter writes, from the engine source (Plugins/Enterprise/GLTFExporter, UE 5.9):
  * KHR_materials_clearcoat only for MSM_ClearCoat (GLTFMaterialUtilities.cpp GetRichestShadingModel; the factor
    comes from MP_CustomData0, the roughness from MP_CustomData1: GLTFDelayedMaterialTasks.cpp, TryGetClearCoatRoughness).
  * KHR_materials_sheen only for MSM_Cloth (GLTFCoreUtilities.cpp: MSM_Cloth -> Sheen); sheen colour = MP_SubsurfaceColor,
    the cloth amount = MP_CustomData0 (TryGetFuzzColorAndCloth). UE's defaults there are white / 1.
  * KHR_materials_ior for BLEND materials: RefractionMethod RM_IndexOfRefraction + a non-default MP_Refraction, else it
    writes ior 1.0 ("UE takes Refraction as IOR 1.0 (Air)").
  * KHR_materials_transmission ONLY for MSM_ThinTranslucent AND bExportThinTranslucentMaterials (default false). The
    translucent WebShip glass stays an alpha-blend material; real transmission needs a ThinTranslucent master plus that
    export option, which is not set up (see Docs/THREE_VIEWER.md, glass).
  * KHR_materials_emissive_strength: the emissive constant's largest channel when it is above 1 (TryGetEmissive).
"""

from __future__ import annotations

CLEARCOAT_MASTER = "M_WS_ClearCoat"
CLOTH_MASTER = "M_WS_Cloth"

# Twinmotion master (root name) -> default clear coat (amount, roughness) even when UseClearCoat is off. Car paint IS a
# clear-coated finish (the old EXTRA entry faked it with MetallicAmount 0.6). Empty this dict to keep car paint as it was.
ALWAYS_CLEARCOAT = {"M_TMCarPaint": (1.0, 0.05)}
# Masters that may switch to the clear-coat master when UseClearCoat > 0.5 (the opaque family only: foliage, decals,
# emissive and glass keep their own masters). Serre_GRP01 (2026-12-11): UseClearCoat is on 545 materials, with the
# value 0 on every one (ClearCoatAmount 0.75 / ClearCoatRoughness 0.05 are only the unused defaults), so this fires
# when an artist switches it on in Twinmotion, not on a stock export.
CLEARCOAT_FAMILIES = ("M_TMStdOpaque", "M_TMStdFabric", "M_TMPosedHumanCharacters", "M_TMStdTire")
# Twinmotion fabric: FuzzynessAmount (default 1) -> the Cloth shading model (sheen)
CLOTH_FAMILIES = ("M_TMStdFabric",)
# glass families -> index of refraction when the instance has no IndexOfRefraction (water 1.33, glass 1.5)
GLASS_IOR = {"M_TMWater": 1.33}
DEFAULT_GLASS_IOR = 1.5
IOR_RANGE = (1.0, 2.5)      # KHR_materials_ior allows >= 1; stay inside what a real material has

# parameter names read besides the ones materials.SCALARS / VECTORS already carry
FEATURE_SCALARS = ("UseClearCoat", "ClearCoatAmount", "ClearCoatRoughness", "FuzzynessAmount", "IndexOfRefraction")


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def features_for(params: dict, family: str, target: str) -> dict:
    """params: the instance's effective Twinmotion values by name (floats; TintColor as an (r, g, b[, a]) sequence).
    family: the Twinmotion master root name; target: the WebShip master convert() already chose.
    Returns {"master": str | None, "scalars": {}, "vectors": {}}: master None = keep `target`; scalars / vectors are set
    on the instance after the parent. A material with none of these features returns the empty answer."""
    out = {"master": None, "scalars": {}, "vectors": {}}
    p = params or {}

    if target == "M_WS_Glass":
        ior = p.get("IndexOfRefraction")
        ior = GLASS_IOR.get(family, DEFAULT_GLASS_IOR) if ior is None else float(ior)
        out["scalars"]["IndexOfRefraction"] = _clamp(ior, *IOR_RANGE)
        return out

    if family in CLOTH_FAMILIES and target == "M_WS_Opaque":
        fuzz = float(p.get("FuzzynessAmount", 1.0))
        if fuzz > 0.0:
            tint = tuple(p.get("TintColor") or (1.0, 1.0, 1.0))[:3]
            out["master"] = CLOTH_MASTER
            out["scalars"]["ClothAmount"] = _clamp(fuzz, 0.0, 1.0)
            out["vectors"]["FuzzColor"] = (tint[0], tint[1], tint[2], 1.0)
            return out

    if target == "M_WS_Opaque":
        if family in ALWAYS_CLEARCOAT:
            amount, rough = ALWAYS_CLEARCOAT[family]
            amount = float(p.get("ClearCoatAmount", amount))
            rough = float(p.get("ClearCoatRoughness", rough))
        elif family in CLEARCOAT_FAMILIES and float(p.get("UseClearCoat", 0.0)) > 0.5:
            amount = float(p.get("ClearCoatAmount", 0.75))
            rough = float(p.get("ClearCoatRoughness", 0.05))
        else:
            return out
        out["master"] = CLEARCOAT_MASTER
        out["scalars"]["ClearCoatAmount"] = _clamp(amount, 0.0, 1.0)
        out["scalars"]["ClearCoatRoughness"] = _clamp(rough, 0.0, 1.0)
    return out
