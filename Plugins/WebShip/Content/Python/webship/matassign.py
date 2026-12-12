"""Named materials reassigned to a WebShip preset (intake.json "materials": {"assign": {...}}), run by the Materials step.

A Twinmotion / SketchUp scene often builds one object from several unrelated materials: Serre_GRP01's greenhouse frame
came as a mirror-chrome "Silver" (it reflected the plants, so the beams read white, green or black), a black car paint
and a grey default (owner, 2026-12-12: "the structure of the serre shouldn't be composed of 3 materials"). The fix
belongs to the project, not to a heuristic, so it is data:

    "materials": {"assign": {"Silver": "white_aluminium", "Car_paint_Black_Matte_2": "white_aluminium",
                             "Default_material": "white_aluminium"}}

Keys are material names as the Materials report and the glTF export show them (the UE asset name); values are a
preset below or an asset path (/Game/...). Every static mesh slot and component override in the map that uses a named
material is re-pointed (matdedupe.repoint), so it holds for merged cells and instancers too and survives a re-run of
the step; a re-import brings the old materials back and the next Materials run assigns again.

Plain Python at import for config() and PRESETS (the tests run without Unreal); unreal is imported where needed.
"""

from __future__ import annotations

FOLDER = "/Game/WebShip/Materials"
# preset -> the M_WS_Opaque parameters (linear colour, UE's metallic / roughness / specular). Painted metal is a
# dielectric (metallic 0): the paint is what you see, and it reads the same from every angle (a metal mirrors the
# one reflection capture of the scene, which is what made the chrome frame change colour beam by beam).
PRESETS = {
    "white_aluminium": {"TintColor": (0.80, 0.80, 0.78), "MetallicAmount": 0.0, "RoughnessAmount": 0.40,
                        "SpecularAmount": 0.5},
    "brushed_aluminium": {"TintColor": (0.60, 0.60, 0.62), "MetallicAmount": 1.0, "RoughnessAmount": 0.55,
                          "SpecularAmount": 0.5},
    "black_matte": {"TintColor": (0.02, 0.02, 0.02), "MetallicAmount": 0.0, "RoughnessAmount": 0.60,
                    "SpecularAmount": 0.5},
}


def preset_asset_name(preset: str) -> str:
    return "MI_WS_" + "".join(w.capitalize() for w in preset.split("_"))


def config(intake_materials: dict | None) -> dict:
    """{material name: preset name or /Game/ asset path}. An unknown preset raises (a typo must not silently keep the
    old material)."""
    a = (intake_materials or {}).get("assign") or {}
    if not isinstance(a, dict):
        raise ValueError('materials.assign must be an object {"<material name>": "<preset or /Game/ path>"}')
    for name, target in a.items():
        if not isinstance(target, str) or not (target in PRESETS or target.startswith("/Game/")):
            raise ValueError(f"materials.assign.{name}: {target!r} is not a preset ({', '.join(PRESETS)}) "
                             f"or a /Game/ asset path")
    return dict(a)


def ensure_preset(preset: str):
    """The preset's material instance under FOLDER (created once, parameters re-set and read back every time)."""
    import unreal
    from webship import materials as _mat
    mel = unreal.MaterialEditingLibrary
    name = preset_asset_name(preset)
    path = f"{FOLDER}/{name}"
    mi = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if mi is None:
        mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, FOLDER, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    masters = _mat.build_masters()
    if mi.get_editor_property("parent") != masters["M_WS_Opaque"]:
        mel.set_material_instance_parent(mi, masters["M_WS_Opaque"])
    for k, v in PRESETS[preset].items():
        if k == "TintColor":
            mel.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(v[0], v[1], v[2], 1.0))
        else:
            mel.set_material_instance_scalar_parameter_value(mi, k, float(v))
    mel.update_material_instance(mi)
    for k, v in PRESETS[preset].items():            # effect, not call
        if k == "TintColor":
            c = mel.get_material_instance_vector_parameter_value(mi, k)
            ok = abs(c.r - v[0]) < 1e-3 and abs(c.g - v[1]) < 1e-3 and abs(c.b - v[2]) < 1e-3
        else:
            ok = abs(mel.get_material_instance_scalar_parameter_value(mi, k) - v) < 1e-4
        if not ok:
            raise RuntimeError(f"{name}: {k} did not stick")
    unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
    return mi


def apply(world, assign: dict) -> dict:
    """Re-point every use of the named materials in the map to its target. Returns {"assigned": {name: target},
    "meshes": n, "overrides": n, "missing": [names not used in the map]}; raises if a use survives."""
    import unreal
    from webship import matdedupe
    out = {"assigned": {}, "meshes": 0, "overrides": 0, "missing": []}
    if not assign:
        return out
    used = {m.get_name(): m for m in matdedupe._world_materials(world)}
    targets = {}
    canon = {}
    for name, target in assign.items():
        if name not in used:
            out["missing"].append(name)
            continue
        if target not in targets:
            targets[target] = ensure_preset(target) if target in PRESETS else unreal.load_asset(target)
            if targets[target] is None:
                raise RuntimeError(f"materials.assign.{name}: {target} does not exist")
        if used[name].get_path_name() != targets[target].get_path_name():
            canon[used[name].get_path_name()] = targets[target]
        out["assigned"][name] = target
    if canon:
        out["meshes"], out["overrides"] = matdedupe.repoint(world, canon)
        if out["overrides"]:       # component overrides live in the map, mesh slots were saved by repoint
            unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
        left = sorted({n for n in (m.get_name() for m in matdedupe._world_materials(world))
                       if n in out["assigned"] and n not in {t.get_name() for t in targets.values()}})
        if left:
            raise RuntimeError("materials still used after the reassignment: " + ", ".join(left))
    unreal.log(f"WebShip materials: {len(out['assigned'])} materials reassigned ({out['meshes']} meshes, "
               f"{out['overrides']} overrides), not in the map: {out['missing'] or 'none'}")
    return out
