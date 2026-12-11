"""Twinmotion intake, step 5: replace Twinmotion's master materials with small WebShip masters.

Twinmotion masters (M_TMStdOpaque, StdFoliage, StdEmissive, StdDecal, CarPaint, StdTire) carry weather, seasons,
wind, triplanar and parallax features with their own 4K textures. WebShip generates five lean masters in
/Game/WebShip/Materials (graphs built in code, MaterialEditingLibrary) whose parameters use **Twinmotion's names**
(ColorMap, NormalMap, RoughnessMap, TintColor, UVOffsetAndScale...), then re-parents every Twinmotion instance:
effective values read first, Twinmotion-only parameters cleared (they kept weather/season textures referenced),
values set back. Meshes keep their material instances.

Texture facts (Desert, Twinmotion 2025.2 export): color maps TC_Default sRGB; normal, roughness, AO, opacity and
height maps TC_Default **linear** (normal maps are not TC_Normalmap: sampled as linear color and unpacked x2-1).
UVOffsetAndScale = (offset u, offset v, scale u, scale v); UVRotation in radians.
"""

from __future__ import annotations

import math
import time

import unreal

from webship import foliage_alpha as _alpha
from webship import intake as _intake
from webship import materials_features as _features

FOLDER = "/Game/WebShip/Materials"
MEL = unreal.MaterialEditingLibrary
MASTERS = {   # name: (blend, two_sided, domain, emissive, opacity)
    "M_WS_Opaque": ("BLEND_OPAQUE", False, "MD_SURFACE", False, None),
    "M_WS_Masked": ("BLEND_MASKED", False, "MD_SURFACE", False, "mask"),
    "M_WS_Foliage": ("BLEND_MASKED", True, "MD_SURFACE", False, "mask"),
    "M_WS_Emissive": ("BLEND_OPAQUE", False, "MD_SURFACE", True, None),
    "M_WS_Decal": ("BLEND_TRANSLUCENT", False, "MD_DEFERRED_DECAL", False, "opacity"),
    # Twinmotion glass (M_StdTranslucentNEW): Metallic 1, Roughness 0, TintColor, OpacityAmount 0.03-0.9 (SUITE_1's
    # 20 glass instances, 2026-11-13). No refraction (mobile); forward-shaded surface for reflections.
    "M_WS_Glass": ("BLEND_TRANSLUCENT", False, "MD_SURFACE", False, "glass"),
    # same graph as M_WS_Opaque + a shading model: a Material Instance cannot change its parent's shading model, so a
    # glTF clearcoat / sheen material needs its own master (materials_features.py: what the exporter reads from where)
    "M_WS_ClearCoat": ("BLEND_OPAQUE", False, "MD_SURFACE", False, None),
    "M_WS_Cloth": ("BLEND_OPAQUE", False, "MD_SURFACE", False, None),
}
SHADING = {"M_WS_ClearCoat": "MSM_CLEAR_COAT", "M_WS_Cloth": "MSM_CLOTH"}
TEXTURES = ("ColorMap", "NormalMap", "RoughnessMap", "MetallicMap", "AmbientOcclusionMap", "OpacityMap", "LuminanceFilterMap")
SCALARS = {"RoughnessAmount": 1.0, "RoughnessMin": 0.0, "MetallicAmount": 0.0, "NormalMapAmount": 1.0, "InvertNormal": 0.0,
           "AmbientOcclusionAmount": 1.0, "SpecularAmount": 0.5, "ColorMapSaturation": 1.0, "UVRotation": 0.0,
           "LuminanceAmount": 1.0, "Opacity": 1.0, "UseOpacityMap": 0.0, "OpacityAmount": 0.3, "InvertOpacity": 0.0,
           "IndexOfRefraction": 1.5}
# master-only parameters: kept out of SCALARS, which also decides what is copied from Twinmotion instances (a Twinmotion
# ClearCoatAmount 0.75 must not land on every opaque instance)
FEATURE_DEFAULTS = {"ClearCoatAmount": 1.0, "ClearCoatRoughness": 0.05, "ClothAmount": 1.0,
                    # M_WS_Foliage: opacity mask from ColorMap.A instead of OpacityMap.R (color_alpha sets it)
                    "UseColorAlpha": 0.0}
VECTORS = {"TintColor": (1, 1, 1, 1), "UVOffsetAndScale": (0, 0, 1, 1), "LuminanceFilter": (1, 1, 1, 1),
           "FuzzColor": (1, 1, 1, 1)}
# Twinmotion master (root name) -> WebShip master; StdOpaque goes to Masked when it uses an opacity map
FAMILY = {"M_TMStdOpaque": "M_WS_Opaque", "M_TMStdFoliage": "M_WS_Foliage", "M_TMStdEmissive": "M_WS_Emissive",
          "M_TMStdDecal": "M_WS_Decal", "M_TMCarPaint": "M_WS_Opaque", "M_TMStdTire": "M_WS_Opaque",
          "M_StdTranslucentNEW": "M_WS_Glass",
          # Twinmotion 2025.2 (Serre_GRP01, 2026-12-08): glass gained the M_TM prefix, plus five masters new to WebShip
          "M_TMStdTranslucentNEW": "M_WS_Glass", "M_TMStdThinTranslucentNEW": "M_WS_Glass",
          # same interface as StdOpaque (ColorMap/NormalMap/RoughnessMap/TintColor/UVOffsetAndScale); fuzz dropped
          "M_TMStdFabric": "M_WS_Opaque",
          # grass clumps are real blade geometry (2.4k tris), not cards: two-sided Foliage, no opacity map needed;
          # Twinmotion's dry/growth/pattern variation maps are dropped
          "M_TMGrass": "M_WS_Foliage",
          # posed people: ColorMap + NormalMap carry over. MaskMap drives TintColor1-3 regions and MetalRougOccMap is
          # packed; neither has a WebShip slot, so clothes keep the colour map's own colours
          "M_TMPosedHumanCharacters": "M_WS_Opaque",
          # pool/pond water: tinted glass (no caustics, no depth fade on mobile)
          "M_TMWater": "M_WS_Glass"}
TWINMOTION_ROOT = "/Game/Twinmotion/"   # never cooked: no material may keep a parent there
# parameters renamed per family (Twinmotion name -> WebShip name)
RENAME = {
    "M_TMCarPaint": {"BaseColor": "TintColor", "PaintRoughness": "RoughnessAmount"},
    "M_TMWater": {"WaterColor": "TintColor"},
    "M_TMStdTire": {"Sidewall_ColorMap": "ColorMap", "Sidewall_NormalMap": "NormalMap", "Sidewall_RoughnessMap": "RoughnessMap",
                    "Sidewall_AmbientOcclusionMap": "AmbientOcclusionMap", "Sidewall_RoughnessAmount": "RoughnessAmount",
                    "Sidewall_TintColor": "TintColor", "Sidewall_NormalMapAmount": "NormalMapAmount"},
}
EXTRA = {"M_TMCarPaint": {"MetallicAmount": 0.6}}   # car paint: metallic look without the flake/clear-coat layers

_DEFAULT_TEX = {}
# WebShip's own placeholder textures (4x4 PNGs generated and imported with exact settings). Engine textures were
# guessed first: BaseFlattenGrayscaleMap is TC_Grayscale, the Linear Color samplers rejected it and every master
# failed to compile on PCD3D_SM5 ("Sampler type is Linear Color, should be Linear Grayscale"), so all Twinmotion
# materials rendered with the default material (Desert, 2026-11-12).
PLACEHOLDERS = {  # name: (rgb, srgb)
    "T_WS_White": ((255, 255, 255), True),
    "T_WS_WhiteLinear": ((255, 255, 255), False),
    "T_WS_FlatNormal": ((128, 128, 255), False),     # sampled as linear color and unpacked x2-1 -> (0, 0, 1)
}


def _png(rgb: tuple, size: int = 4) -> bytes:
    import struct
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def placeholder(name: str):
    """Import (once) a WebShip placeholder texture with TC_Default and the right sRGB flag."""
    if name in _DEFAULT_TEX:
        return _DEFAULT_TEX[name]
    path = f"{FOLDER}/{name}"
    tex = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if tex is None:
        import os
        import tempfile
        rgb, _srgb = PLACEHOLDERS[name]
        png = os.path.join(tempfile.gettempdir(), f"{name}.png")
        with open(png, "wb") as f:
            f.write(_png(rgb))
        task = unreal.AssetImportTask()
        for k, v in (("filename", png), ("destination_path", FOLDER), ("destination_name", name),
                     ("automated", True), ("replace_existing", True), ("save", False)):
            task.set_editor_property(k, v)
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        tex = unreal.load_asset(path)
        if tex is None:
            raise RuntimeError(f"could not import the placeholder texture {path}")
    rgb, srgb = PLACEHOLDERS[name]
    tex.set_editor_property("srgb", srgb)
    tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    _DEFAULT_TEX[name] = tex
    return tex


def _default_texture(srgb: bool, normal: bool = False):
    return placeholder("T_WS_FlatNormal" if normal else ("T_WS_White" if srgb else "T_WS_WhiteLinear"))


class _Graph:
    def __init__(self, mat):
        self.mat, self.y = mat, 0

    def node(self, cls, **props):
        e = MEL.create_material_expression(self.mat, cls, -600, self.y)
        self.y += 140
        for k, v in props.items():
            e.set_editor_property(k, v)
        return e

    def link(self, a, out, b, inp):
        if not MEL.connect_material_expressions(a, out, b, inp):
            raise RuntimeError(f"connect {a.get_name()}.{out!r} -> {b.get_name()}.{inp!r} failed")

    def out(self, a, out, prop):
        if not MEL.connect_material_property(a, out, prop):
            raise RuntimeError(f"connect {a.get_name()}.{out!r} -> {prop} failed")

    def scalar(self, name):
        return self.node(unreal.MaterialExpressionScalarParameter, parameter_name=name, default_value=SCALARS[name] if name in SCALARS else FEATURE_DEFAULTS[name])

    def vector(self, name):
        r, g, b, a = VECTORS[name]
        return self.node(unreal.MaterialExpressionVectorParameter, parameter_name=name,
                         default_value=unreal.LinearColor(r, g, b, a))

    def tex(self, name, uv, srgb: bool):
        sampler = unreal.MaterialSamplerType.SAMPLERTYPE_COLOR if srgb else unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR
        t = self.node(unreal.MaterialExpressionTextureSampleParameter2D, parameter_name=name,
                      texture=_default_texture(srgb, normal=(name == "NormalMap")), sampler_type=sampler)
        self.link(uv, "", t, "UVs")
        return t

    def mul(self, a, b, a_out="", b_out=""):
        m = self.node(unreal.MaterialExpressionMultiply)
        self.link(a, a_out, m, "A")
        self.link(b, b_out, m, "B")
        return m


def _mp(*names):
    """unreal.MaterialProperty.MP_<name>; the first spelling the engine has (CustomData0 is spelled differently
    across engine versions' Python names)."""
    for n in names:
        if hasattr(unreal.MaterialProperty, "MP_" + n):
            return getattr(unreal.MaterialProperty, "MP_" + n)
    raise RuntimeError("no unreal.MaterialProperty.MP_" + " / MP_".join(names))


def _custom_input(name: str):
    ci = unreal.CustomInput()          # the struct takes no constructor arguments in 5.9
    ci.set_editor_property("input_name", name)
    return ci


def _build_master(name: str) -> unreal.Material:
    blend, two_sided, domain, emissive, opacity = MASTERS[name]
    path = f"{FOLDER}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        # rebuild the graph inside the existing asset: deleting it would cut the instances' parent link
        mat = unreal.load_asset(path)
        MEL.delete_all_material_expressions(mat)
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("blend_mode", getattr(unreal.BlendMode, blend))
    mat.set_editor_property("two_sided", two_sided)
    mat.set_editor_property("material_domain", getattr(unreal.MaterialDomain, domain))
    if opacity == "glass":
        mat.set_editor_property("translucency_lighting_mode", unreal.TranslucencyLightingMode.TLM_SURFACE)
        # the exporter writes KHR_materials_ior from MP_Refraction only in this mode (else a fixed ior 1.0)
        mat.set_editor_property("refraction_method", unreal.RefractionMode.RM_INDEX_OF_REFRACTION)
    if name in SHADING:
        mat.set_editor_property("shading_model", getattr(unreal.MaterialShadingModel, SHADING[name]))
    g = _Graph(mat)
    P = unreal.MaterialProperty

    # UV = rotate(TexCoord * scale + offset, UVRotation radians)
    tc = g.node(unreal.MaterialExpressionTextureCoordinate)
    uvp = g.vector("UVOffsetAndScale")
    off = g.node(unreal.MaterialExpressionAppendVector)
    g.link(uvp, "R", off, "A"); g.link(uvp, "G", off, "B")
    scl = g.node(unreal.MaterialExpressionAppendVector)
    g.link(uvp, "B", scl, "A"); g.link(uvp, "A", scl, "B")
    uv_s = g.mul(tc, scl)
    uv_o = g.node(unreal.MaterialExpressionAdd)
    g.link(uv_s, "", uv_o, "A"); g.link(off, "", uv_o, "B")
    # rotation about (0.5, 0.5); MaterialExpressionCustomRotator isn't creatable from Python in 5.9: Custom HLSL
    rot = g.node(unreal.MaterialExpressionCustom,
                 code="float s = sin(Angle), c = cos(Angle);\nfloat2 d = UV - 0.5;\nreturn float2(d.x * c - d.y * s, d.x * s + d.y * c) + 0.5;",
                 output_type=unreal.CustomMaterialOutputType.CMOT_FLOAT2, description="WebShip UV rotate",
                 inputs=[_custom_input("UV"), _custom_input("Angle")])
    g.link(uv_o, "", rot, "UV")
    g.link(g.scalar("UVRotation"), "", rot, "Angle")
    uv = rot

    # base color = ColorMap * TintColor, desaturated by (1 - ColorMapSaturation)
    color = g.tex("ColorMap", uv, srgb=True)
    tinted = g.mul(color, g.vector("TintColor"), "RGB", "RGB")
    desat = g.node(unreal.MaterialExpressionDesaturation)
    g.link(tinted, "", desat, "")
    frac = g.node(unreal.MaterialExpressionOneMinus)
    sat = g.node(unreal.MaterialExpressionClamp)
    g.link(g.scalar("ColorMapSaturation"), "", sat, "")
    g.link(sat, "", frac, "")
    g.link(frac, "", desat, "Fraction")
    g.out(desat, "", P.MP_BASE_COLOR)

    if True:   # every master (decals included: DBuffer normal)
        # normal: linear map unpacked x2-1, green flipped by InvertNormal, flattened by NormalMapAmount
        nmap = g.tex("NormalMap", uv, srgb=False)
        n2 = g.mul(nmap, g.node(unreal.MaterialExpressionConstant, r=2.0), "RGB")
        n1 = g.node(unreal.MaterialExpressionSubtract)
        g.link(n2, "", n1, "A"); g.link(g.node(unreal.MaterialExpressionConstant, r=1.0), "", n1, "B")
        inv = g.node(unreal.MaterialExpressionOneMinus)
        inv2 = g.mul(g.scalar("InvertNormal"), g.node(unreal.MaterialExpressionConstant, r=2.0))
        g.link(inv2, "", inv, "")
        flip = g.node(unreal.MaterialExpressionAppendVector)
        one = g.node(unreal.MaterialExpressionConstant, r=1.0)
        g.link(one, "", flip, "A"); g.link(inv, "", flip, "B")
        flip3 = g.node(unreal.MaterialExpressionAppendVector)
        g.link(flip, "", flip3, "A"); g.link(g.node(unreal.MaterialExpressionConstant, r=1.0), "", flip3, "B")
        nflip = g.mul(n1, flip3)
        flat = g.node(unreal.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(0, 0, 1, 1))
        nl = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(flat, "", nl, "A"); g.link(nflip, "", nl, "B"); g.link(g.scalar("NormalMapAmount"), "", nl, "Alpha")
        g.out(nl, "", P.MP_NORMAL)

    # RoughnessMin: a floor (roughness_floor): Twinmotion woods came through near-mirror (a fence at 0.036)
    rough = g.node(unreal.MaterialExpressionClamp)
    rmax = g.node(unreal.MaterialExpressionMax)
    g.link(g.mul(g.tex("RoughnessMap", uv, srgb=False), g.scalar("RoughnessAmount"), "R"), "", rmax, "A")
    g.link(g.scalar("RoughnessMin"), "", rmax, "B")
    g.link(rmax, "", rough, "")
    g.out(rough, "", P.MP_ROUGHNESS)
    g.out(g.mul(g.tex("MetallicMap", uv, srgb=False), g.scalar("MetallicAmount"), "R"), "", P.MP_METALLIC)
    g.out(g.scalar("SpecularAmount"), "", P.MP_SPECULAR)
    if domain == "MD_SURFACE" and opacity != "glass":
        ao =g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(g.node(unreal.MaterialExpressionConstant, r=1.0), "", ao, "A")
        g.link(g.tex("AmbientOcclusionMap", uv, srgb=False), "R", ao, "B")
        g.link(g.scalar("AmbientOcclusionAmount"), "", ao, "Alpha")
        g.out(ao, "", P.MP_AMBIENT_OCCLUSION)
    if opacity == "mask" and name == "M_WS_Foliage":
        # Twinmotion foliage cuts its leaves out of the colour map's alpha unless UseOpacityMap is on, and those
        # instances carry no OpacityMap (Docs/VEGETATION.md, cause 3): mask = lerp(OpacityMap.R, ColorMap.A,
        # UseColorAlpha). A scalar lerp, not a static switch: one shader for every instance, and the glTF exporter bakes
        # the mask into the base colour's alpha either way. color_alpha() sets UseColorAlpha per instance.
        mask = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(g.tex("OpacityMap", uv, srgb=False), "R", mask, "A")
        g.link(color, "A", mask, "B")
        g.link(g.scalar("UseColorAlpha"), "", mask, "Alpha")
        g.out(mask, "", P.MP_OPACITY_MASK)
    elif opacity == "mask":
        g.out(g.tex("OpacityMap", uv, srgb=False), "R", P.MP_OPACITY_MASK)
    elif opacity == "opacity":
        # Twinmotion decals: the opacity map only when UseOpacityMap is on (12 of Desert's 41), otherwise the color
        # map's alpha. Using the opacity map always made most decals invisible: their effective OpacityMap is the
        # master's default T_Generic_H (a height map). Times Opacity.
        source = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(color, "A", source, "A")
        g.link(g.tex("OpacityMap", uv, srgb=False), "R", source, "B")
        g.link(g.scalar("UseOpacityMap"), "", source, "Alpha")
        g.out(g.mul(source, g.scalar("Opacity")), "", P.MP_OPACITY)
    elif opacity == "glass":
        # opacity = OpacityAmount x lerp(1, lerp(map, 1 - map, InvertOpacity), UseOpacityMap)
        raw = g.tex("OpacityMap", uv, srgb=False)
        raw_inv = g.node(unreal.MaterialExpressionOneMinus)
        g.link(raw, "R", raw_inv, "")
        omap = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(raw, "R", omap, "A")
        g.link(raw_inv, "", omap, "B")
        g.link(g.scalar("InvertOpacity"), "", omap, "Alpha")
        use = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(g.node(unreal.MaterialExpressionConstant, r=1.0), "", use, "A")
        g.link(omap, "", use, "B")
        g.link(g.scalar("UseOpacityMap"), "", use, "Alpha")
        g.out(g.mul(use, g.scalar("OpacityAmount")), "", P.MP_OPACITY)
    if opacity == "glass":
        g.out(g.scalar("IndexOfRefraction"), "", _mp("REFRACTION"))
    if name == "M_WS_ClearCoat":     # exporter: factor = CustomData0, roughness = CustomData1
        g.out(g.scalar("ClearCoatAmount"), "", _mp("CUSTOM_DATA_0", "CUSTOM_DATA0"))
        g.out(g.scalar("ClearCoatRoughness"), "", _mp("CUSTOM_DATA_1", "CUSTOM_DATA1"))
    if name == "M_WS_Cloth":         # exporter: sheen colour = SubsurfaceColor, cloth amount = CustomData0
        g.out(g.vector("FuzzColor"), "", _mp("SUBSURFACE_COLOR"))
        g.out(g.scalar("ClothAmount"), "", _mp("CUSTOM_DATA_0", "CUSTOM_DATA0"))
    if emissive:
        lum = g.mul(g.tex("LuminanceFilterMap", uv, srgb=True), g.vector("LuminanceFilter"), "RGB", "RGB")
        g.out(g.mul(lum, g.scalar("LuminanceAmount")), "", P.MP_EMISSIVE_COLOR)

    MEL.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _log_path() -> str:
    import os
    folder = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_log_dir())
    name = os.path.splitext(os.path.basename(unreal.Paths.get_project_file_path()))[0]
    return os.path.join(folder, f"{name}.log")


def build_masters() -> dict[str, unreal.Material]:
    """Build (or rebuild in place) the masters, then fail if the engine logged a compile failure for any of them.
    UE logs "Failed to compile Material ... Default Material will be used" as a Warning, not an Error."""
    import os
    log = _log_path()
    start = os.path.getsize(log) if os.path.exists(log) else 0
    masters = {name: _build_master(name) for name in MASTERS}
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(start)
            new = f.read()
        bad = [l.strip() for l in new.splitlines() if "Failed to compile Material" in l and "/WebShip/Materials/" in l]
        if bad:
            detail = [l.strip() for l in new.splitlines() if l.startswith("\t(Node")][:5]
            raise RuntimeError("WebShip masters failed to compile: " + " | ".join(bad[:3] + detail))
    return masters


def _root(mat):
    m = mat
    while isinstance(m, unreal.MaterialInstance):
        parent = m.get_editor_property("parent")
        if parent is None:
            break
        m = parent
    return m


def _effective(mi, root) -> dict:
    """The instance's effective values for the WebShip interface (own overrides + Twinmotion defaults), renamed."""
    family = root.get_name()
    rename = RENAME.get(family, {})
    names = {"tex": [str(n) for n in MEL.get_texture_parameter_names(root)],
             "sc": [str(n) for n in MEL.get_scalar_parameter_names(root)],
             "vec": [str(n) for n in MEL.get_vector_parameter_names(root)]}
    out = {"tex": {}, "sc": {}, "vec": {}}
    for kind, getter, wanted in (("tex", MEL.get_material_instance_texture_parameter_value, TEXTURES),
                                 ("sc", MEL.get_material_instance_scalar_parameter_value, SCALARS),
                                 ("vec", MEL.get_material_instance_vector_parameter_value, VECTORS)):
        for name in names[kind]:
            target = rename.get(name, name)
            if target in wanted:
                value = getter(mi, name)
                if value is not None:
                    out[kind][target] = value
    out["sc"].update(EXTRA.get(family, {}))
    return out


def _feature_params(mi, root, values: dict) -> dict:
    """The Twinmotion values materials_features.features_for reads: those the root actually has, plus TintColor."""
    have = {str(n) for n in MEL.get_scalar_parameter_names(root)}
    out = {n: MEL.get_material_instance_scalar_parameter_value(mi, n) for n in _features.FEATURE_SCALARS if n in have}
    tint = values["vec"].get("TintColor")
    if tint is not None:
        out["TintColor"] = (tint.r, tint.g, tint.b)
    return out


def convert(content_root: str = "/Game/TM") -> dict:
    """Re-parent every Twinmotion material instance under content_root to a WebShip master. Returns a summary."""
    masters = build_masters()
    counts: dict[str, int] = {}
    skipped = []
    for path in unreal.EditorAssetLibrary.list_assets(content_root, True, False):
        mi = unreal.load_asset(path)
        if not isinstance(mi, unreal.MaterialInstanceConstant):
            continue
        root = _root(mi)
        family = root.get_name() if root else "?"
        if family not in FAMILY:
            # any Twinmotion master, whatever its name (M_StdTranslucentNEW has no M_TM prefix: SUITE_1's glass was
            # silently left on it and the web cook failed on the never-cooked /Game/Twinmotion)
            if family.startswith("M_TM") or (root and root.get_path_name().startswith(TWINMOTION_ROOT)):
                skipped.append(f"{mi.get_name()} ({family})")
            continue
        values = _effective(mi, root)
        target = FAMILY[family]
        use_opacity = MEL.get_material_instance_scalar_parameter_value(mi, "UseOpacityMap") if family == "M_TMStdOpaque" else 0
        if family == "M_TMStdOpaque" and use_opacity > 0.5 and values["tex"].get("OpacityMap"):
            target = "M_WS_Masked"
        feat = _features.features_for(_feature_params(mi, root, values), family, target)
        target = feat["master"] or target
        MEL.set_material_instance_parent(mi, masters[target])
        MEL.clear_all_material_instance_parameters(mi)     # drops Twinmotion-only values (weather, season LUTs...)
        for name, tex in values["tex"].items():
            MEL.set_material_instance_texture_parameter_value(mi, name, tex)
        for name, v in values["sc"].items():
            if name in SCALARS:
                MEL.set_material_instance_scalar_parameter_value(mi, name, float(v))
        for name, v in values["vec"].items():
            MEL.set_material_instance_vector_parameter_value(mi, name, v)
        for name, v in feat["scalars"].items():
            MEL.set_material_instance_scalar_parameter_value(mi, name, float(v))
        for name, v in feat["vectors"].items():
            MEL.set_material_instance_vector_parameter_value(mi, name, unreal.LinearColor(*v))
        MEL.update_material_instance(mi)
        unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
        counts[f"{family} -> {target}"] = counts.get(f"{family} -> {target}", 0) + 1
    detached = detach_twinmotion(content_root)
    if skipped:   # they would reference /Game/Twinmotion, which is never cooked: the cook fails on them
        raise RuntimeError(f"{len(skipped)} materials still use a Twinmotion master (add it to materials.FAMILY): "
                           + ", ".join(skipped[:8]))
    return {"converted": counts, "skipped": skipped, "detached": detached}


GENERIC_FOLDER = "/Game/WebShip/TwinmotionGeneric"


def detach_twinmotion(content_root: str = "/Game/TM") -> list[str]:
    """Make the converted instances independent of /Game/Twinmotion, so that folder can be never-cooked.

    Converted instances keep (1) hard references to a few 1x1 Twinmotion generic textures (effective defaults copied
    over: T_Generic_E, _M, _MT, _N, _H, _BC, T_GenericHalfGray_R on Desert) and (2) a soft reference to their
    original Twinmotion master that survives re-parenting and clearing the Datasmith import data. The cooker follows
    soft references: Desert's web build carried 102 MB of Twinmotion masters (car paint flakes, snow, puddles).
    Fix: copy the referenced Twinmotion textures to GENERIC_FOLDER (same pixels), repoint the instances, and
    never-cook /Game/Twinmotion (Templates/Web and Templates/Android NeverCook.txt)."""
    copies: dict[str, unreal.Texture] = {}
    changed = []
    for path in unreal.EditorAssetLibrary.list_assets(content_root, True, False):
        mi = unreal.load_asset(path)
        if not isinstance(mi, unreal.MaterialInstanceConstant):
            continue
        dirty = False
        for p in list(mi.get_editor_property("texture_parameter_values")):
            tex = p.get_editor_property("parameter_value")
            if tex is None or not tex.get_path_name().startswith("/Game/Twinmotion/"):
                continue
            src = tex.get_path_name().split(".")[0]
            if src not in copies:
                dest = f"{GENERIC_FOLDER}/{src.rsplit('/', 1)[-1]}"
                if not unreal.EditorAssetLibrary.does_asset_exist(dest):
                    if not unreal.EditorAssetLibrary.duplicate_asset(src, dest):
                        raise RuntimeError(f"could not copy {src} to {dest}")
                copies[src] = unreal.load_asset(dest)
            name = str(p.get_editor_property("parameter_info").get_editor_property("name"))
            MEL.set_material_instance_texture_parameter_value(mi, name, copies[src])
            dirty = True
        if dirty:
            MEL.update_material_instance(mi)
            unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
            changed.append(mi.get_name())
    for tex in copies.values():
        unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    unreal.log(f"WebShip materials: {len(copies)} Twinmotion textures copied to {GENERIC_FOLDER}, "
               f"{len(changed)} instances repointed")
    return [f"{len(copies)} textures copied, {len(changed)} instances repointed"]


# natural wood / bark / timber: a minimum roughness (intake.json "materials": {"roughness_floor": 0.55}). Serre_GRP01
# (2026-12-10): Twinmotion's Modular_Wooden_Fence had RoughnessAmount 0.036, and Oak / Wenge / Chestnut roughness maps
# average 0.28-0.36: near-mirror wood in reflections (web viewer and UE alike). Real untreated wood is 0.6-0.9.
WOOD = ("wood", "oak", "wenge", "chestnut", "pine", "plank", "bark", "timber", "walnut", "teak", "bamboo", "cedar",
        "fence", "trunk", "branch", "board", "deck", "crate", "pallet", "beech", "birch", "spruce", "maple")
GLOSSY = ("varnish", "lacquer", "polish", "gloss", "laminate", "paint", "glass", "metal", "steel", "iron", "chrome",
          "alu", "brass", "copper")


def roughness_floor(content_root: str = "/Game", floor: float | None = None) -> list[str]:
    """Set RoughnessMin on WebShip-master instances that are natural wood (material or colour-map name), not
    varnished / lacquered / polished. Returns one line per change."""
    if floor is None:
        floor = float((_intake.load_intake().get("materials") or {}).get("roughness_floor", 0.55))
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    out = []
    for a in reg.get_assets_by_class(unreal.TopLevelAssetPath("/Script/Engine", "MaterialInstanceConstant")):
        if not str(a.package_name).startswith(content_root):
            continue
        mi = a.get_asset()
        root = _root(mi)
        if root is None or root.get_name() not in ("M_WS_Opaque", "M_WS_Masked", "M_WS_ClearCoat", "M_WS_Cloth"):
            continue
        cmap = MEL.get_material_instance_texture_parameter_value(mi, "ColorMap")
        names = (mi.get_name() + " " + (cmap.get_name() if cmap else "")).lower()
        if not any(w in names for w in WOOD) or any(g in names for g in GLOSSY):
            continue
        if MEL.get_material_instance_scalar_parameter_value(mi, "MetallicAmount") > 0.5:
            continue
        if abs(MEL.get_material_instance_scalar_parameter_value(mi, "RoughnessMin") - floor) < 1e-4:
            continue
        MEL.set_material_instance_scalar_parameter_value(mi, "RoughnessMin", floor)
        MEL.update_material_instance(mi)
        unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
        out.append(f"{mi.get_name()}: roughness at least {floor} (RoughnessAmount "
                   f"{MEL.get_material_instance_scalar_parameter_value(mi, 'RoughnessAmount'):.3f})")
    return out


def _color_alpha_stats(tex, cache: dict, folder: str) -> dict | None:
    """tga_alpha statistics of a texture's SOURCE pixels (exported as TGA; the asset registry's HasAlphaChannel tag
    reads False headless). Cached per texture path for the run."""
    import os
    key = tex.get_path_name()
    if key in cache:
        return cache[key]
    fn = os.path.join(folder, tex.get_name() + ".tga")
    task = unreal.AssetExportTask()
    for k, v in (("object", tex), ("filename", fn), ("automated", True), ("prompt", False), ("replace_identical", True),
                 ("exporter", unreal.TextureExporterTGA())):
        task.set_editor_property(k, v)
    stats = None
    if unreal.Exporter.run_asset_export_task(task) and os.path.exists(fn):
        with open(fn, "rb") as f:
            stats = _alpha.tga_alpha(f.read())
        os.remove(fn)
    cache[key] = stats
    return stats


def color_alpha(content_root: str = "/Game") -> dict:
    """Set UseColorAlpha on every M_WS_Foliage instance under content_root: 1 when its OpacityMap is generic and its
    colour map's alpha is a real cut-out (foliage_alpha.use_color_alpha), else 0. Idempotent: an instance whose value
    is already right is not touched or saved. Returns {"on": n, "off": n, "changed": [names], "unread": [textures]}."""
    import os
    import tempfile
    folder = os.path.join(tempfile.gettempdir(), "webship_color_alpha")
    os.makedirs(folder, exist_ok=True)
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    cache: dict = {}
    out = {"on": 0, "off": 0, "changed": [], "unread": []}
    for a in reg.get_assets_by_class(unreal.TopLevelAssetPath("/Script/Engine", "MaterialInstanceConstant")):
        if not str(a.package_name).startswith(content_root):
            continue
        mi = a.get_asset()
        root = _root(mi)
        if root is None or root.get_name() != "M_WS_Foliage":
            continue
        om = MEL.get_material_instance_texture_parameter_value(mi, "OpacityMap")
        cm = MEL.get_material_instance_texture_parameter_value(mi, "ColorMap")
        stats = None
        if _alpha.opacity_map_is_generic(om.get_path_name() if om else None) and cm is not None:
            stats = _color_alpha_stats(cm, cache, folder)
            if stats is None and cm.get_name() not in out["unread"]:
                out["unread"].append(cm.get_name())
        want = 1.0 if _alpha.use_color_alpha(om.get_path_name() if om else None, stats) else 0.0
        out["on" if want else "off"] += 1
        if abs(MEL.get_material_instance_scalar_parameter_value(mi, "UseColorAlpha") - want) < 1e-4:
            continue
        MEL.set_material_instance_scalar_parameter_value(mi, "UseColorAlpha", want)
        MEL.update_material_instance(mi)
        unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
        out["changed"].append(f"{mi.get_name()}: UseColorAlpha {int(want)}"
                              + (f" ({cm.get_name()}: {stats['cut_share']:.0%} cut)" if want and stats else ""))
    unreal.log(f"WebShip materials: UseColorAlpha on {out['on']} foliage instances, off {out['off']}, "
               f"{len(out['changed'])} changed, {len(cache)} colour maps read")
    return out


def run(world=None) -> dict:
    """Step 5 for the intake: convert, then survey and report."""
    from webship import survey as _survey
    from webship import zones as _zones
    t0 = time.time()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    before = _survey.survey(world)
    result = convert()
    result["roughness_floor"] = roughness_floor()
    result["color_alpha"] = color_alpha()
    zones = _zones.get(world)
    after = _survey.survey(world, center=_zones.center(world, zones))
    seconds = round(time.time() - t0, 1)
    lines = [f"# Materials report ({seconds} s)", "",
             f"Textures: {before['textures']} -> {after['textures']} "
             f"({before['texture_mpix']} -> {after['texture_mpix']} Mpix after the 2048 cap); "
             f"material parents: {after['material_parents']}", "", "## Converted", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(result["converted"].items())]
    if result["skipped"]:
        lines += ["", "## Not converted (unknown Twinmotion master)", ""] + [f"- {s}" for s in result["skipped"]]
    ca = result["color_alpha"]
    lines += ["", "## Foliage cut-out from the colour map's alpha (UseColorAlpha)", "",
              f"On for {ca['on']} M_WS_Foliage instances, off for {ca['off']} (a real OpacityMap, or a colour map "
              f"without a cut-out: bark, branches); {len(ca['changed'])} changed by this run."]
    if ca["unread"]:
        lines.append("Colour maps whose pixels could not be read (left off): " + ", ".join(ca["unread"][:20]))
    text = "\n".join(lines) + "\n\n" + _survey.to_markdown(after, "Survey after materials").replace("# Survey", "## Survey", 1)
    report = _intake.write_report("materials", text)
    data = _intake.load_intake()
    data.setdefault("steps", {})["materials"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "report": report}
    _intake.save_intake(data)
    return {**result, "report": report, "before": before, "after": after}
