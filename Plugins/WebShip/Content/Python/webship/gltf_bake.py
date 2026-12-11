"""How the glTF exporter bakes materials (GLTFExportOptions.bake_material_inputs), and which materials need mesh data.

The exporter turns a material input it cannot copy (anything computed: a texture multiplied by a parameter, a lerp ...)
into a baked texture. Its default mode, USE_MESH_DATA, bakes per MESH that uses the material (the bake draws the mesh's
own UVs/vertices): a material used by 441 components was evaluated 441 times, 1,367 evaluations for 140 materials, and
the SUITE_1 export took 40+ minutes. SIMPLE bakes once per material on a flat quad (the exporter caches by material and
input). The one thing a quad cannot reproduce is a material that READS mesh data: vertex colour, world / object
position, per-instance data, a second UV channel. The exporter has only a global mode (default_input_bake_settings
only sets size / filter / tiling per input group, there is no per-material override), so the choice is global and
`scan_materials` lists the materials that read mesh data: those are the ones to look at in the viewer after a SIMPLE
export (their baked texture is that of the quad's UV0 square).

  WEBSHIP_GLTF_BAKE=mesh            the old per-mesh baking (USE_MESH_DATA); default `simple`
  WEBSHIP_GLTF_LIGHTMAPS_ONLY=1     material baking DISABLED: a lightmaps-only export, for the bake loops that score
                                    lightmaps (testbake) and never show a material. Never a viewer scene.

No Unreal needed to import this module: everything that touches `unreal` takes it as an argument or imports it late,
so Tests/test_gltf_options.py runs on fakes.
"""

from __future__ import annotations

import os

ENV_LIGHTMAPS_ONLY = "WEBSHIP_GLTF_LIGHTMAPS_ONLY"
ENV_BAKE = "WEBSHIP_GLTF_BAKE"

# Expression classes (Python class names) whose value comes from the mesh or the instance, not from the material alone.
# A flat quad has none of it: vertex colours are absent, world position is the quad's, per-instance values are 0.
MESH_DATA_EXPRESSIONS = {
    "MaterialExpressionVertexColor": "vertex colour",
    "MaterialExpressionWorldPosition": "world position",
    "MaterialExpressionActorPositionWS": "actor position",
    "MaterialExpressionObjectPositionWS": "object position",
    "MaterialExpressionObjectOrientation": "object orientation",
    "MaterialExpressionObjectRadius": "object radius",
    "MaterialExpressionObjectBounds": "object bounds",
    "MaterialExpressionPerInstanceRandom": "per-instance random",
    "MaterialExpressionPerInstanceFadeAmount": "per-instance fade",
    "MaterialExpressionPerInstanceCustomData": "per-instance custom data",
    "MaterialExpressionPerInstanceCustomData3Vector": "per-instance custom data",
    "MaterialExpressionVertexNormalWS": "vertex normal",
    "MaterialExpressionVertexTangentWS": "vertex tangent",
    "MaterialExpressionPreSkinnedPosition": "pre-skinned position",
    "MaterialExpressionPreSkinnedNormal": "pre-skinned normal",
    "MaterialExpressionLightmapUVs": "lightmap UVs",
    "MaterialExpressionSphericalParticleOpacity": "particle data",
    "MaterialExpressionParticleColor": "particle data",
    "MaterialExpressionParticleRandom": "particle data",
    "MaterialExpressionCustom": "custom HLSL (cannot be inspected)",
}


def expression_reason(cls_name: str, props: dict | None = None) -> str | None:
    """Why one expression makes its material read mesh data, or None. `props` carries the two UV-channel fields:
    coordinate_index (TextureCoordinate) and const_coordinate (TextureSample: the channel used when no Coordinates input
    is wired; non-zero is rare enough that flagging it without checking the wiring is the safe side). UV0 is the only
    channel a quad has, so any other index counts."""
    reason = MESH_DATA_EXPRESSIONS.get(cls_name)
    if reason:
        return reason
    props = props or {}
    if cls_name == "MaterialExpressionTextureCoordinate" and (props.get("coordinate_index") or 0) > 0:
        return f"texture coordinate {props['coordinate_index']}"
    if cls_name in ("MaterialExpressionTextureSample", "MaterialExpressionTextureSampleParameter2D") \
            and (props.get("const_coordinate") or 0) > 0:
        return f"texture coordinate {props['const_coordinate']}"
    return None


def material_reasons(expressions) -> list[str]:
    """expressions: iterable of (class name, props). The distinct reasons, in first-seen order (empty = plain)."""
    out: list[str] = []
    for cls_name, props in expressions:
        r = expression_reason(cls_name, props)
        if r and r not in out:
            out.append(r)
    return out


def bake_mode_name(lightmaps_only: bool, env: dict | None = None) -> str:
    """The GLTFMaterialBakeMode member to use: DISABLED for a lightmaps-only export, USE_MESH_DATA when
    WEBSHIP_GLTF_BAKE=mesh asks for the exporter's old behaviour, else SIMPLE."""
    env = os.environ if env is None else env
    if lightmaps_only:
        return "DISABLED"
    return "USE_MESH_DATA" if (env.get(ENV_BAKE) or "").strip().lower() == "mesh" else "SIMPLE"


def lightmaps_only_requested(env: dict | None = None) -> bool:
    env = os.environ if env is None else env
    return (env.get(ENV_LIGHTMAPS_ONLY) or "").strip().lower() in ("1", "true", "yes")


def apply_bake_options(o, mode_enum, lightmaps_only: bool, env: dict | None = None) -> str:
    """Set bake_material_inputs on a GLTFExportOptions (`o`); mode_enum = unreal.GLTFMaterialBakeMode. Returns the name."""
    name = bake_mode_name(lightmaps_only, env)
    o.set_editor_property("bake_material_inputs", getattr(mode_enum, name))
    return name


def _prop(e, name, default=None):
    try:
        return e.get_editor_property(name)
    except Exception:
        return default


def expressions_of(material, mel, _seen: set | None = None, _depth: int = 0) -> list:
    """(class name, props) of every expression of a material or material instance (its base material), descending into
    material functions. `mel` = unreal.MaterialEditingLibrary. Needs the real unreal module only through its arguments."""
    seen = _seen if _seen is not None else set()
    out: list = []
    # A MaterialFunction also answers get_base_material in the real API (measured: every graph came back unreadable),
    # so tell the two apart by class name, not by the method.
    is_function = "MaterialFunction" in type(material).__name__
    base = material if is_function else (material.get_base_material() if hasattr(material, "get_base_material") else material)
    if base is None or _depth > 8:
        return out
    key = base.get_path_name()
    if key in seen:
        return out
    seen.add(key)
    for e in (mel.get_material_function_expressions(base) if is_function else mel.get_material_expressions(base)) or []:
        cls = type(e).__name__
        props = {"coordinate_index": _prop(e, "coordinate_index"), "const_coordinate": _prop(e, "const_coordinate")}
        out.append((cls, props))
        if cls == "MaterialExpressionMaterialFunctionCall":
            fn = _prop(e, "material_function")
            if fn is not None:
                out += expressions_of(fn, mel, seen, _depth + 1)
    return out


def scan_materials(world, unreal_mod) -> dict:
    """Every material used by a static mesh component of the world ->
    {"used": n, "mesh_data": {path: [reasons]}, "by_base": {base material path: [instances flagged, instances used]}}.
    The graph is read WITHOUT evaluating static switches, so a master that carries optional mesh-data features behind
    switches (Twinmotion's M_TMStdOpaque: dither, triplanar, weather) flags every instance of it. `by_base` groups the
    flags by master so the report names the master once; the measured answer is the comparison of the two exports
    (Docs/PLAN_BAKE_AUDIT.md "Export cost"), not this list."""
    u = unreal_mod
    mel = u.MaterialEditingLibrary
    used: dict = {}
    for actor in u.GameplayStatics.get_all_actors_of_class(world, u.Actor):
        for c in actor.get_components_by_class(u.StaticMeshComponent):
            for m in (c.get_materials() or []):
                if m is not None:
                    used[m.get_path_name()] = m
    flagged: dict = {}
    by_base: dict = {}
    for path, m in used.items():
        try:
            r = material_reasons(expressions_of(m, mel))
            b = m.get_base_material()
            base = b.get_path_name() if b is not None else path
        except Exception as ex:                             # an unreadable graph must not stop the export
            r, base = [f"graph unreadable ({ex!r})"], path
        row = by_base.setdefault(base, [0, 0])
        row[1] += 1
        if r:
            flagged[path] = r
            row[0] += 1
    return {"used": len(used), "mesh_data": flagged, "by_base": by_base}
