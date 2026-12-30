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
from webship import glass as _glass
from webship import intake as _intake
from webship import materials_features as _features
from webship import usd_glass as _usd_glass

FOLDER = "/Game/WebShip/Materials"
MEL = unreal.MaterialEditingLibrary
MASTERS = {   # name: (blend, two_sided, domain, emissive, opacity)
    "M_WS_Opaque": ("BLEND_OPAQUE", False, "MD_SURFACE", False, None),
    "M_WS_Masked": ("BLEND_MASKED", False, "MD_SURFACE", False, "mask"),
    "M_WS_Foliage": ("BLEND_MASKED", True, "MD_SURFACE", False, "mask"),
    "M_WS_Emissive": ("BLEND_OPAQUE", False, "MD_SURFACE", True, None),
    "M_WS_Decal": ("BLEND_TRANSLUCENT", False, "MD_DEFERRED_DECAL", False, "opacity"),
    # Twinmotion glass (M_StdTranslucentNEW): Metallic 1, Roughness 0, TintColor, OpacityAmount 0.03-0.9 (SUITE_1's
    # 20 glass instances, 2026-11-13). Thin-wall glass (Docs/UE_TO_WEBXR.md "Glass (thin walls)"): dielectric (metallic
    # 0, black diffuse), Surface ForwardShading, no refraction, opacity raised toward 1 at grazing angles by a Fresnel
    # term (realtime only: Lightmass sees OpacityAmount x (1 - luminance(tint)), the glTF bake the plain OpacityAmount).
    # One-sided here; single panes are made two-sided per instance by glass_rule (a slab with its own back faces must
    # stay one-sided).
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
                    "UseColorAlpha": 0.0,
                    # M_WS_Glass: how far the opacity rises to 1 at grazing angles (0 = the old flat opacity), and the
                    # share of the tint kept as diffuse colour (0 = clear dielectric glass; Lightmass always sees the tint)
                    "FresnelOpacity": 1.0, "GlassDiffuse": 0.0}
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


def _try_set(obj, prop: str, value) -> bool:
    """set_editor_property when the engine has the property (names move between versions); False when it does not."""
    try:
        obj.set_editor_property(prop, value)
        return True
    except Exception:
        return False


def _build_master(name: str) -> unreal.Material:
    blend, two_sided, domain, emissive, opacity = MASTERS[name]
    path = f"{FOLDER}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        # rebuild the graph inside the existing asset: deleting it would cut the instances' parent link
        mat = unreal.load_asset(path)
        unreal.EditorAssetLibrary.remove_metadata_tag(mat, MASTER_KEY)     # build_masters sets it once it compiled
        MEL.delete_all_material_expressions(mat)
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("blend_mode", getattr(unreal.BlendMode, blend))
    mat.set_editor_property("two_sided", two_sided)
    mat.set_editor_property("material_domain", getattr(unreal.MaterialDomain, domain))
    if opacity == "glass":
        # Surface ForwardShading: per-pixel specular from every light + reflection captures (TLM_SURFACE, "Surface
        # TranslucencyVolume", lit glass from the coarse translucency volume: no sharp highlight)
        mat.set_editor_property("translucency_lighting_mode", unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING)
        # thin glass does not refract (a pane offsets the view by its thickness only; UE's screen-space refraction
        # bent the whole view behind every pane, and mobile skips it). The glTF ior is written after the export
        # (gltf_scene.tag_glass): the exporter writes 1.0 unless the material uses RM_IndexOfRefraction.
        mat.set_editor_property("refraction_method", unreal.RefractionMode.RM_NONE)
        _try_set(mat, "screen_space_reflections", True)    # SSR on forward-shaded translucency (desktop)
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
    if opacity == "glass":
        # clear dielectric glass has no diffuse: realtime base colour = tint x GlassDiffuse (default 0, black). GPU
        # Lightmass (simplified material: the Lightmass input) keeps the tint for the light bouncing off the glass. CPU
        # Lightmass compiles BaseColor for its transmission WITHOUT its Lightmass compiler (LightmassRender.cpp, MP_Opacity:
        # Compiler, not ProxyCompiler), so it sees the realtime black: the opacity below makes up for it
        gd = g.mul(desat, g.scalar("GlassDiffuse"))
        bc = g.node(unreal.MaterialExpressionLightmassReplace)
        g.link(gd, "", bc, "Realtime"); g.link(desat, "", bc, "Lightmass")
        g.out(bc, "", P.MP_BASE_COLOR)
    else:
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
    if opacity == "glass":
        # glass is a dielectric: Twinmotion's Metallic 1 turned panes into tinted mirrors (the base colour became the
        # specular colour) and kills glTF transmission (it only applies to the non-metallic part)
        g.out(g.node(unreal.MaterialExpressionConstant, r=0.0), "", P.MP_METALLIC)
    else:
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
        flat = g.mul(use, g.scalar("OpacityAmount"))
        # realtime: lerp(opacity, 1, Fresnel x FresnelOpacity), the reflection of real glass rising toward grazing
        # angles (a translucent surface's specular is scaled by its opacity). Base reflect fraction 0: head-on the
        # opacity is exactly OpacityAmount, which is also what the glTF bake sees (ExportMaterialProxy.h: the camera
        # vector is the vertex normal there). Lightmass: no Fresnel (its compiler fixes the camera vector to +Z, which
        # would make every wall pane opaque to the bake).
        fres = g.node(unreal.MaterialExpressionFresnel, exponent=5.0, base_reflect_fraction=0.0)
        rise = g.node(unreal.MaterialExpressionLinearInterpolate)
        g.link(flat, "", rise, "A"); g.link(g.node(unreal.MaterialExpressionConstant, r=1.0), "", rise, "B")
        g.link(g.mul(fres, g.scalar("FresnelOpacity")), "", rise, "Alpha")
        # Lightmass opacity = OpacityAmount x (1 - luminance(tint)). CPU Lightmass passes lerp(1, BaseColor, Opacity) and
        # sees a black BaseColor (above), GPU Lightmass passes 1 - Opacity: both then let through 1 - op + op x lum(tint),
        # the grey level of what the old white-diffuse master passed (white glass: everything; Serre's 0.42 film took
        # 30 % of the floor's light in a Preview bake when it counted as 0.42 grey). The tint's colour is lost in the bake.
        lum = g.node(unreal.MaterialExpressionDotProduct)
        g.link(desat, "", lum, "A")
        g.link(g.node(unreal.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(0.2126, 0.7152, 0.0722, 1)), "", lum, "B")
        clear = g.node(unreal.MaterialExpressionOneMinus)
        g.link(lum, "", clear, "")
        lm_op = g.mul(flat, clear)
        op = g.node(unreal.MaterialExpressionLightmassReplace)
        g.link(rise, "", op, "Realtime"); g.link(lm_op, "", op, "Lightmass")
        g.out(op, "", P.MP_OPACITY)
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


MASTER_KEY = "WebShipMaster"     # metadata tag on a master that compiled: master_stamp() of the code that built it


def master_stamp() -> str:
    """Fingerprint of everything a master is built from: the builder's source, its tables and the engine build. Another
    value = rebuild. (A comment edited in the builder also changes it: one rebuild too many, never one too few.)"""
    import hashlib
    import inspect
    parts = [inspect.getsource(f) for f in (_png, placeholder, _default_texture, _Graph, _mp, _custom_input, _try_set, _build_master)]
    parts += [repr(t) for t in (FOLDER, MASTERS, SHADING, SCALARS, FEATURE_DEFAULTS, VECTORS, PLACEHOLDERS)]
    parts.append(str(unreal.SystemLibrary.get_engine_version()))
    return hashlib.sha256("\n".join(parts).replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def _current_master(name: str, stamp: str):
    """The project's master when this same code built it and it compiled, else None."""
    import os
    path = f"{FOLDER}/{name}"
    if os.environ.get("WEBSHIP_REBUILD_MASTERS") == "1" or not unreal.EditorAssetLibrary.does_asset_exist(path):
        return None
    mat = unreal.load_asset(path)
    if not isinstance(mat, unreal.Material) or unreal.EditorAssetLibrary.get_metadata_tag(mat, MASTER_KEY) != stamp:
        return None
    return mat


def build_masters() -> dict[str, unreal.Material]:
    """Build (or rebuild in place) the masters, then fail if the engine logged a compile failure for any of them.
    UE logs "Failed to compile Material ... Default Material will be used" as a Warning, not an Error.

    A master this same code already built is kept: rebuilding gives the material a new StateId, which is part of the shader
    cache key, so every shader of the master and its instances compiled again (G4 gallery, nothing changed: 346 shader
    maps, 8 to 32 s of a 55 to 76 s step). WEBSHIP_REBUILD_MASTERS=1 rebuilds them, e.g. after a master was edited by hand."""
    import os
    log = _log_path()
    start = os.path.getsize(log) if os.path.exists(log) else 0
    stamp = master_stamp()
    masters, built = {}, []
    for name in MASTERS:
        masters[name] = _current_master(name, stamp)
        if masters[name] is None:
            masters[name] = _build_master(name)
            built.append(name)
    unreal.log(f"WebShip materials: {len(built)} masters built, {len(masters) - len(built)} kept")
    _MASTERS.update(masters)
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(start)
            new = f.read()
        bad = [l.strip() for l in new.splitlines() if "Failed to compile Material" in l and "/WebShip/Materials/" in l]
        if bad:
            detail = [l.strip() for l in new.splitlines() if l.startswith("\t(Node")][:5]
            raise RuntimeError("WebShip masters failed to compile: " + " | ".join(bad[:3] + detail))
    for name in built:            # only now: a master that failed to compile must be rebuilt next time
        unreal.EditorAssetLibrary.set_metadata_tag(masters[name], MASTER_KEY, stamp)
        unreal.EditorAssetLibrary.save_loaded_asset(masters[name], False)
    return masters


_MASTERS: dict = {}     # the masters built by this run (build_masters), for usd_convert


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


def _two_sided_override(mi):
    """(override on, two-sided) of a material instance's base property overrides."""
    o = mi.get_editor_property("base_property_overrides")
    return bool(o.get_editor_property("override_two_sided")), bool(o.get_editor_property("two_sided"))


def set_two_sided(mi, two_sided: bool) -> bool:
    """Make a glass instance two-sided (override on) or put it back on the master's one-sided (override off). Returns
    True when it changed. The glTF exporter (doubleSided) and Lightmass read the instance's IsTwoSided, overrides
    included."""
    on, two = _two_sided_override(mi)
    if (on and two) == bool(two_sided) and (two_sided or not on):
        return False
    o = mi.get_editor_property("base_property_overrides")
    o.set_editor_property("override_two_sided", bool(two_sided))
    o.set_editor_property("two_sided", bool(two_sided))
    mi.set_editor_property("base_property_overrides", o)
    MEL.update_material_instance(mi)
    return True


def _glass_instances(content_root: str = "/Game") -> list:
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    out = []
    for a in reg.get_assets_by_class(unreal.TopLevelAssetPath("/Script/Engine", "MaterialInstanceConstant")):
        if not str(a.package_name).startswith(content_root):
            continue
        mi = a.get_asset()
        root = _root(mi)
        if root is not None and root.get_name() == _glass.GLASS_MASTER:
            out.append(mi)
    return out


def glass_geometry(world) -> dict:
    """{glass instance path: [single-faced cm2, total cm2]} over every static mesh component of the world (instances
    counted once per instance): which glass is a single sheet of triangles (glass.single_faced). Read through
    Geometry Script, LOD0 render data, one read per mesh."""
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    cache: dict = {}
    stats: dict = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is None:
                continue
            slots = {}
            for i in range(comp.get_num_materials()):
                m = comp.get_material(i)
                if isinstance(m, unreal.MaterialInstance) and (_root(m) or m).get_name() == _glass.GLASS_MASTER:
                    slots[i] = m.get_path_name()
            if not slots:
                continue
            key = (mesh.get_path_name(), tuple(sorted(slots)))
            if key not in cache:
                dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
                    mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
                if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
                    cache[key] = {}
                else:
                    pos = [(v.x, v.y, v.z) for v in lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])]
                    tris = [(pos[t.x], pos[t.y], pos[t.z])
                            for t in lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])]
                    ids = lists.convert_index_list_to_array(unreal.GeometryScript_Materials.get_all_triangle_material_i_ds(dm)[1])
                    cache[key] = _glass.section_stats(tris, list(ids), set(slots))
            n = comp.get_instance_count() if isinstance(comp, unreal.InstancedStaticMeshComponent) else 1
            for i, (single, total) in cache[key].items():
                row = stats.setdefault(slots[i], [0.0, 0.0])
                row[0] += single * n
                row[1] += total * n
    return stats


def glass_rule(world, content_root: str = "/Game") -> dict:
    """Thin-wall glass on every M_WS_Glass instance (Docs/UE_TO_WEBXR.md "Glass (thin walls)"): two-sided when the
    glass is a single sheet of triangles (intake.json "materials": {"glass": {"two_sided": "auto" | "all" | "none"}}),
    and OpacityAmount raised to the floor ("min_opacity", default 0.05: Twinmotion's opacity 0 glass rendered nothing);
    clear glass capped at "max_opacity" (0.15), SpecularAmount and FresnelOpacity set to "specular" (0.5) / "fresnel" (0.5).
    Idempotent: an instance already right is not touched or saved; every value is read back after the change.
    Returns {"decisions": {path: {...}}, "changed": [lines], "unused": n}."""
    cfg = _glass.config(_intake.load_intake().get("materials"))
    decisions = _glass.decide(glass_geometry(world), cfg["two_sided"])
    out = {"decisions": decisions, "changed": [], "unused": 0, "config": cfg}
    for mi in _glass_instances(content_root):
        path = mi.get_path_name()
        dirty = []
        d = decisions.get(path)
        if d is None:
            out["unused"] += 1          # not placed in the map: not exported, leave its sidedness alone
        elif set_two_sided(mi, d["two_sided"]):
            on, two = _two_sided_override(mi)
            if (on and two) != d["two_sided"]:
                raise RuntimeError(f"{mi.get_name()}: the two-sided override did not stick")
            dirty.append(("two-sided" if d["two_sided"] else "one-sided") +
                         (f" ({d['share']:.0%} of {d['m2']} m2 single-faced)" if d["share"] is not None else ""))
        if MEL.get_material_instance_scalar_parameter_value(mi, "UseOpacityMap") < 0.5:
            v = MEL.get_material_instance_scalar_parameter_value(mi, "OpacityAmount")
            floor = _glass.floored_opacity(v, cfg["min_opacity"])
            if floor is not None:
                MEL.set_material_instance_scalar_parameter_value(mi, "OpacityAmount", floor)
                MEL.update_material_instance(mi)
                got = MEL.get_material_instance_scalar_parameter_value(mi, "OpacityAmount")
                if abs(got - floor) > 1e-4:
                    raise RuntimeError(f"{mi.get_name()}: OpacityAmount {got}, wanted {floor}")
                dirty.append(f"OpacityAmount {v:.3f} -> {floor:.3f}")
            # clear glass over the cap is lowered to it (glass.capped_opacity; tinted glass and water keep theirs)
            v = MEL.get_material_instance_scalar_parameter_value(mi, "OpacityAmount")
            t = MEL.get_material_instance_vector_parameter_value(mi, "TintColor")
            cap = _glass.capped_opacity(v, (t.r, t.g, t.b), cfg["max_opacity"])
            if cap is not None:
                _set_scalar(mi, "OpacityAmount", cap)
                dirty.append(f"OpacityAmount {v:.3f} -> {cap:.3f} (clear glass cap)")
        # reflection strength and the grazing rise, the same on every WebShip glass (None = keep the instance's)
        for param, key in (("SpecularAmount", "specular"), ("FresnelOpacity", "fresnel")):
            want = cfg[key]
            if want is None:
                continue
            v = MEL.get_material_instance_scalar_parameter_value(mi, param)
            if abs(v - want) > 1e-4:
                _set_scalar(mi, param, want)
                dirty.append(f"{param} {v:.3f} -> {want:.3f}")
        if dirty:
            unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
            out["changed"].append(f"{mi.get_name()}: " + ", ".join(dirty))
    two = sum(1 for d in decisions.values() if d["two_sided"])
    unreal.log(f"WebShip materials: glass {len(decisions)} placed instances, {two} two-sided, "
               f"{len(out['changed'])} changed, {out['unused']} unused")
    return out


def _set_scalar(mi, name: str, value: float) -> None:
    """Set a scalar parameter override and read it back (effect, not call)."""
    MEL.set_material_instance_scalar_parameter_value(mi, name, value)
    MEL.update_material_instance(mi)
    got = MEL.get_material_instance_scalar_parameter_value(mi, name)
    if abs(got - value) > 1e-4:
        raise RuntimeError(f"{mi.get_name()}: {name} {got}, wanted {value}")


def glass_markers(world) -> dict:
    """{glTF material name (= the UE instance name): extras.webship_glass} for every M_WS_Glass instance placed in the
    world, from the instance's own values (gltf_scene.tag_glass writes them after the export)."""
    out = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            for m in comp.get_materials() or []:
                if m is None or m.get_name() in out or not isinstance(m, unreal.MaterialInstance):
                    continue
                if (_root(m) or m).get_name() != _glass.GLASS_MASTER:
                    continue
                sc = lambda n: MEL.get_material_instance_scalar_parameter_value(m, n)  # noqa: E731
                tint = MEL.get_material_instance_vector_parameter_value(m, "TintColor")
                out[m.get_name()] = _glass.marker(
                    m.is_two_sided() if hasattr(m, "is_two_sided") else all(_two_sided_override(m)),
                    sc("IndexOfRefraction"), (tint.r, tint.g, tint.b), sc("OpacityAmount"),
                    max(sc("RoughnessAmount"), sc("RoughnessMin")), sc("SpecularAmount"), sc("FresnelOpacity"))
    return out


# ---------------------------------------------------------------- Blender (USD) glass, cut-outs, hidden helpers

USD_MASTER_PREFIX = "UsdPreviewSurface"   # /USDCore/Materials/UsdPreviewSurface[Translucent][TwoSided]
USD_TEXTURE_SLOTS = {"ColorMap": True, "NormalMap": False, "RoughnessMap": False, "MetallicMap": False,
                     "OpacityMap": False}   # parameter -> sRGB (the masters' samplers: Color vs Linear Color)


def _intake_sidecar():
    """(sidecar dict, its folder) of a Blender intake, or (None, None)."""
    import os
    from webship import usd_intake as _ui
    data = _intake.load_intake()
    usd = data.get("source_usd") or data.get("source") or ""
    if data.get("host") != "Blender" or not usd:
        return None, None
    path, side = _ui.load_sidecar(usd)
    return side, (os.path.dirname(path) if path else None)


def _textures_by_name(content_root: str) -> dict:
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    out = {}
    for a in reg.get_assets_by_class(unreal.TopLevelAssetPath("/Script/Engine", "Texture2D")):
        if str(a.package_name).startswith(content_root + "/"):
            out.setdefault(str(a.asset_name), str(a.package_name))
    return out


def _fit_texture(tex, srgb: bool, owners: set) -> str | None:
    """Make a USD-imported texture readable by a WebShip master's sampler (Color: sRGB; Linear Color: TC_Default
    linear). The USD importer makes normal maps TC_Normalmap (BC5: no blue; the masters unpack a linear colour x2-1).
    Changed only when every package referencing it is in `owners` (the instances converted here). Returns None when it
    fits (or was fitted), else why not."""
    cs = tex.get_editor_property("compression_settings")
    ok_cs = cs == unreal.TextureCompressionSettings.TC_DEFAULT
    if ok_cs and bool(tex.get_editor_property("srgb")) == srgb:
        return None
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    pkg = tex.get_outermost().get_name()
    refs = {str(r) for r in reg.get_referencers(pkg, unreal.AssetRegistryDependencyOptions()) or []}
    others = sorted(refs - owners)
    if others:
        return f"{tex.get_name()} is also used by {others[0]}: left as it is ({cs}, sRGB {tex.get_editor_property('srgb')})"
    tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    tex.set_editor_property("srgb", srgb)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return None


def usd_convert(world, content_root: str | None = None) -> dict:
    """A Blender intake's non-opaque materials, judged from the sidecar (usd_glass.decide, the check's own rule):
    glass -> the USD instance re-parented to M_WS_Glass with the row's tint / opacity / roughness / normal, exactly as a
    Twinmotion glass (then glass_rule makes single panes two-sided); a cut-out -> M_WS_Masked; a hidden helper (a
    Cycles light portal: opacity 0, not glass) -> its actors deleted. Re-parented IN PLACE: the instance is shared by
    every component and mesh slot that uses it, so all of them follow with no slot edit. Idempotent: a re-run finds
    the instances on the WebShip masters and sets the same values.
    Returns {"decisions": {material: decision}, "converted": {instance: line}, "removed": [actors], "problems": [...]}."""
    out = {"decisions": {}, "converted": {}, "removed": [], "problems": [], "host": None}
    side, folder = _intake_sidecar()
    if side is None:
        return out
    import os
    out["host"] = "Blender"
    content_root = content_root or _intake.load_intake().get("content") or "/Game/Blender"
    mats, atlases = side.get("materials") or {}, side.get("material_atlases") or []
    stats = (lambda rel: _usd_glass.png_opacity_stats(os.path.join(folder, rel))) if folder else None
    decisions = _usd_glass.decide_all(mats, stats, atlases)
    out["decisions"] = decisions
    index = _usd_glass.prim_index(mats, atlases)
    masters = _MASTERS or build_masters()
    textures = _textures_by_name(content_root)
    reg = unreal.AssetRegistryHelpers.get_asset_registry()

    todo = []      # (mi, decision kind, material name, sub-row, two-sided in the source)
    hidden_mis = set()
    for a in reg.get_assets_by_class(unreal.TopLevelAssetPath("/Script/Engine", "MaterialInstanceConstant")):
        if not str(a.package_name).startswith(content_root + "/"):
            continue
        hit = index.get(_usd_glass.mi_leaf(str(a.asset_name)))
        if hit is None or decisions.get(hit[0], {}).get("kind", "opaque") == "opaque":
            continue
        mi = a.get_asset()
        root = _root(mi)
        rname = root.get_name() if root else ""
        if not (rname.startswith(USD_MASTER_PREFIX) or rname in ("M_WS_Glass", "M_WS_Masked")):
            continue        # someone else's material (matassign, a hand edit): not ours to re-parent
        kind = decisions[hit[0]]["kind"]
        if kind == "hidden":
            hidden_mis.add(mi.get_path_name())
            continue
        # Blender's double-sided: the importer's "<name>_<n>_TwoSided" instance of a ...TwoSided master (the master
        # itself may be an instance of the one-sided one, so its ROOT name says nothing); a re-run reads the override
        parent = mi.get_editor_property("parent")
        two = (str(a.asset_name).endswith("_TwoSided") or (parent is not None and parent.get_name().endswith("TwoSided"))
               or (rname == "M_WS_Masked" and all(_two_sided_override(mi))))
        todo.append((mi, kind, hit[0], hit[1], two))

    owners = {mi.get_outermost().get_name() for mi, *_ in todo}
    for mi, kind, name, sub, two in todo:
        row = mats.get(name) or {}
        params = (_usd_glass.glass_params if kind == "glass" else _usd_glass.mask_params)(sub, row)
        target = "M_WS_Glass" if kind == "glass" else "M_WS_Masked"
        MEL.set_material_instance_parent(mi, masters[target])
        MEL.clear_all_material_instance_parameters(mi)     # the USD preview-surface parameters
        o = mi.get_editor_property("base_property_overrides")
        for prop, value in (("override_blend_mode", False), ("override_two_sided", kind == "mask" and two),
                            ("two_sided", kind == "mask" and two)):
            _try_set(o, prop, value)
        mi.set_editor_property("base_property_overrides", o)
        MEL.update_material_instance(mi)
        if kind == "mask" and two and not all(_two_sided_override(mi)):
            raise RuntimeError(f"{mi.get_name()}: the two-sided override did not stick")
        notes = []
        for param, rel in params["textures"].items():
            tname = _usd_glass.texture_asset_name(rel)
            pkg = textures.get(tname)
            tex = unreal.load_asset(pkg) if pkg else None
            if tex is None:
                out["problems"].append(f"{mi.get_name()}: {param} {rel} has no texture asset {tname} under {content_root}")
                if param == "OpacityMap":       # without its map the instance would be fully opaque / uncut
                    params["scalars"]["UseOpacityMap"] = 0.0
                continue
            why = _fit_texture(tex, USD_TEXTURE_SLOTS[param], owners)
            if why:
                out["problems"].append(f"{mi.get_name()}: {param} skipped, {why}")
                continue
            MEL.set_material_instance_texture_parameter_value(mi, param, tex)
            notes.append(f"{param} {tname}")
        for param, v in params["scalars"].items():
            MEL.set_material_instance_scalar_parameter_value(mi, param, float(v))
        for param, v in params["vectors"].items():
            MEL.set_material_instance_vector_parameter_value(mi, param, unreal.LinearColor(*(list(v)[:3] + [1.0])))
        MEL.update_material_instance(mi)
        if _root(mi).get_name() != target:
            raise RuntimeError(f"{mi.get_name()}: the parent did not change to {target}")
        unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
        sc = params["scalars"]
        tint = params["vectors"].get("TintColor")
        out["converted"][mi.get_name()] = (
            f"{name} -> {target}" + (f", tint {tuple(round(c, 3) for c in tint)}" if tint else "")
            + (f", opacity {sc['OpacityAmount']:g}" if "OpacityAmount" in sc and not sc.get("UseOpacityMap") else "")
            + (", opacity map" if sc.get("UseOpacityMap") else "")
            + (f", roughness {sc['RoughnessAmount']:g}" if "RoughnessAmount" in sc else "")
            + (", two-sided (Blender)" if kind == "mask" and two else "")
            + (" (" + ", ".join(notes) + ")" if notes else ""))

    if hidden_mis:
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        doomed = []
        for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
            comps = actor.get_components_by_class(unreal.StaticMeshComponent)
            slots = [c.get_material(i) for c in comps for i in range(c.get_num_materials())]
            if slots and all(m is not None and m.get_path_name() in hidden_mis for m in slots):
                doomed.append(actor)
            elif any(m is not None and m.get_path_name() in hidden_mis for m in slots):
                out["problems"].append(f"{actor.get_actor_label()}: a hidden material shares the mesh with others: kept")
        for actor in doomed:
            out["removed"].append(actor.get_actor_label())
            eas.destroy_actor(actor)
        if doomed:
            unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    unreal.log(f"WebShip materials (Blender): {len(out['converted'])} instances converted, "
               f"{len(out['removed'])} hidden actors removed, {len(out['problems'])} problems")
    return out


def run(world=None) -> dict:
    """Step 5 for the intake: convert, then survey and report."""
    from webship import survey as _survey
    from webship import zones as _zones
    t0 = time.time()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    before = _survey.survey(world)
    result = convert()
    # a Blender intake: glass / cut-outs / hidden helpers from the sidecar, before glass_rule (which then treats the
    # new M_WS_Glass instances exactly as Twinmotion's)
    result["usd"] = usd_convert(world)
    result["roughness_floor"] = roughness_floor()
    result["color_alpha"] = color_alpha()
    result["glass"] = glass_rule(world)
    # named materials -> a WebShip preset (intake.json "materials": {"assign": {...}}, matassign.py); after the glass
    # rule, so a glass reassigned to an opaque preset is not touched by it
    from webship import matassign as _assign
    result["assign"] = _assign.apply(world, _assign.config(_intake.load_intake().get("materials")))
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
    us = result["usd"]
    if us["host"]:
        dec = us["decisions"]
        lines += ["", "## Blender materials: glass, cut-outs, hidden helpers (usd_glass.decide, the check's rule)", ""]
        for kind in ("glass", "mask", "hidden"):
            for n in _usd_glass.names_of(dec, kind):
                lines.append(f"- `{n}`: {kind} ({dec[n]['why']})")
        if not any(d["kind"] != "opaque" for d in dec.values()):
            lines.append("No glass, cut-out or hidden material in the sidecar.")
        lines += [f"- instance `{k}`: {v}" for k, v in sorted(us["converted"].items())]
        if us["removed"]:
            lines.append(f"Removed (hidden helper materials only): {', '.join(us['removed'])}")
        lines += [f"- problem: {p}" for p in us["problems"]]
    ca = result["color_alpha"]
    lines += ["", "## Foliage cut-out from the colour map's alpha (UseColorAlpha)", "",
              f"On for {ca['on']} M_WS_Foliage instances, off for {ca['off']} (a real OpacityMap, or a colour map "
              f"without a cut-out: bark, branches); {len(ca['changed'])} changed by this run."]
    if ca["unread"]:
        lines.append("Colour maps whose pixels could not be read (left off): " + ", ".join(ca["unread"][:20]))
    gl = result["glass"]
    dec = gl["decisions"]
    lines += ["", "## Glass (thin walls)", "",
              f"{len(dec)} glass instances placed: {sum(1 for d in dec.values() if d['two_sided'])} two-sided (a single "
              f"sheet of triangles), the rest one-sided (they have their own back faces); mode {gl['config']['two_sided']}, "
              f"opacity floor {gl['config']['min_opacity']}; {len(gl['changed'])} changed by this run."]
    for p, d in sorted(dec.items()):
        share = "no geometry" if d["share"] is None else f"{d['share']:.0%} single-faced"
        lines.append(f"- `{p.rsplit('.', 1)[-1]}`: {'two-sided' if d['two_sided'] else 'one-sided'}, {share} of {d['m2']} m2")
    lines += [f"- changed: {c}" for c in gl["changed"]]
    asg = result["assign"]
    if asg["assigned"] or asg["missing"]:
        lines += ["", "## Reassigned materials (intake.json materials.assign)", ""]
        lines += [f"- `{n}` -> {t}" for n, t in sorted(asg["assigned"].items())]
        lines.append(f"{asg['meshes']} meshes and {asg['overrides']} component overrides re-pointed by this run.")
        if asg["missing"]:
            lines.append("Not used in the map (check the names): " + ", ".join(f"`{n}`" for n in asg["missing"]))
    text = "\n".join(lines) + "\n\n" + _survey.to_markdown(after, "Survey after materials").replace("# Survey", "## Survey", 1)
    report = _intake.write_report("materials", text)
    data = _intake.load_intake()
    data.setdefault("steps", {})["materials"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "report": report}
    _intake.save_intake(data)
    return {**result, "report": report, "before": before, "after": after}
