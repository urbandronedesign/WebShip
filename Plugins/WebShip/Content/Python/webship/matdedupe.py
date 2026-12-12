"""Identical materials (AutoPrep lever "dedupe_materials"): SketchUp and Twinmotion exports repeat the same material
under several names (SUITE_1: 329 materials, 275 distinct, 54 exact duplicates: "Lisanne_Caulk", "Default",
"wire_000000000"... are one material). Merged cells draw once per material, so duplicates cost draw calls.

signature(mi)  parent + every parameter value (scalar, vector, texture, static switches) + base property overrides
aliases(mats)  {material path: canonical path} for duplicates (canonical = first by name)
apply(world)   re-points every static mesh slot (and component override) in the map from a duplicate to its canonical
               material; meshes are saved. Exact duplicates only: nothing changes on screen.
"""

from __future__ import annotations

import unreal


def signature(mat) -> tuple | None:
    if not isinstance(mat, unreal.MaterialInstanceConstant):
        return None
    parent = mat.get_editor_property("parent")
    items = [("parent", parent.get_path_name() if parent else "")]
    for prop in ("scalar_parameter_values", "vector_parameter_values", "texture_parameter_values"):
        for p in mat.get_editor_property(prop) or []:
            info = p.get_editor_property("parameter_info")
            value = p.get_editor_property("parameter_value")
            if isinstance(value, unreal.LinearColor):
                value = (round(value.r, 5), round(value.g, 5), round(value.b, 5), round(value.a, 5))
            elif isinstance(value, float):
                value = round(value, 5)
            elif isinstance(value, unreal.Texture):
                value = _texture_key(value)
            elif value is not None and hasattr(value, "get_path_name"):
                value = value.get_path_name()
            items.append((prop, str(info.get_editor_property("name")), str(value)))
    # NOT str(struct): it embeds the struct's memory address, which made all 328 SUITE_1 materials "different"
    # (first version, 2026-11-13). Read the fields instead.
    try:
        ov = mat.get_editor_property("base_property_overrides")
        for field in OVERRIDE_FIELDS:
            try:
                items.append(("override", field, str(ov.get_editor_property(field))))
            except Exception:  # noqa: BLE001  (field not in this engine version)
                pass
    except Exception:  # noqa: BLE001
        pass
    for name in _static_switch_names(mat):
        try:
            items.append(("switch", name, str(unreal.MaterialEditingLibrary.get_material_instance_static_switch_parameter_value(mat, name))))
        except Exception:  # noqa: BLE001
            pass
    return tuple(sorted(items))


OVERRIDE_FIELDS = ("override_blend_mode", "blend_mode", "override_two_sided", "two_sided", "override_shading_model",
                   "shading_model", "override_opacity_mask_clip_value", "opacity_mask_clip_value",
                   "override_dithered_lod_transition", "dithered_lod_transition", "override_cast_dynamic_shadow_as_masked",
                   "cast_dynamic_shadow_as_masked", "override_output_translucent_velocity", "output_translucent_velocity")


def _texture_key(tex) -> str:
    """Same source image = same texture (Datasmith imports one texture asset per material name sometimes)."""
    try:
        src = tex.get_editor_property("asset_import_data").get_first_filename()
        if src:
            return "src:" + src.replace("\\", "/").lower()
    except Exception:  # noqa: BLE001
        pass
    return tex.get_path_name()


def _static_switch_names(mat) -> list:
    try:
        return [str(n) for n in unreal.MaterialEditingLibrary.get_static_switch_parameter_names(mat)]
    except Exception:  # noqa: BLE001
        return []


def aliases(materials) -> dict[str, str]:
    groups: dict[tuple, list] = {}
    for mat in materials:
        sig = signature(mat)
        if sig is not None:
            groups.setdefault(sig, []).append(mat)
    out = {}
    for mats in groups.values():
        if len(mats) < 2:
            continue
        mats = sorted(mats, key=lambda m: m.get_name())
        for m in mats[1:]:
            out[m.get_path_name()] = mats[0].get_path_name()
    return out


def _world_materials(world) -> list:
    seen = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            for m in comp.get_materials():
                if m is not None:
                    seen[m.get_path_name()] = m
    return list(seen.values())


def repoint(world, canon: dict) -> tuple[int, int]:
    """Re-point every static mesh slot and component override in the map whose material path is a key of canon
    {material path: material object} to that material; changed meshes are saved. Returns (meshes, overrides).
    Shared by apply (duplicates -> their original) and matassign (named materials -> a WebShip preset)."""
    meshes = {}
    overrides = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is not None:
                meshes[mesh.get_path_name()] = mesh
            for i, m in enumerate(comp.get_editor_property("override_materials") or []):
                if m is not None and m.get_path_name() in canon:
                    comp.set_material(i, canon[m.get_path_name()])
                    overrides += 1
    changed = 0
    for path, mesh in meshes.items():
        slots = list(mesh.get_editor_property("static_materials"))
        dirty = False
        new = []
        for s in slots:
            m = s.get_editor_property("material_interface")
            if m is not None and m.get_path_name() in canon:
                new.append(unreal.StaticMaterial(material_interface=canon[m.get_path_name()],
                                                 material_slot_name=s.get_editor_property("material_slot_name")))
                dirty = True
            else:
                new.append(s)
        if dirty:
            mesh.set_editor_property("static_materials", new)
            unreal.EditorAssetLibrary.save_asset(path.split(".")[0], only_if_is_dirty=False)
            changed += 1
    return changed, overrides


def apply(world) -> list[str]:
    alias = aliases(_world_materials(world))
    if not alias:
        return []
    changed, overrides = repoint(world, {p: unreal.load_asset(c) for p, c in alias.items()})
    return [f"identical materials merged: {len(alias)} duplicates -> their {len(set(alias.values()))} originals "
            f"({changed} meshes, {overrides} overrides re-pointed)"]
