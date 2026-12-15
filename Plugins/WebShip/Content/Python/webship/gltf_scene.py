"""Visual scene for a three.js build: the map exported with UE's glTF exporter, Lightmass lightmaps included.

export(world) writes <Project>/WebShip/three/scene.glb (+ reports/scene.md):
  - meshes, materials (UE's own conversion; complex materials baked to textures from the mesh data),
    color textures as JPEG (PNG when a texture needs alpha: the exporter decides per image);
  - lightmaps (option bExportLightmaps): extension EPIC_lightmap_textures. Root `lightmaps[]` = {texture (index +
    texCoord = the lightmap UV channel), lightmapScale, lightmapAdd (UE's coefficient 0 only), coordinateScaleBias},
    plus lightmapScale1 / lightmapAdd1 (coefficient 1, the directional SH) added after the export by
    add_directional_lightmaps through the WebShipEditor C++ module (unreal.WebShipLightmapLibrary);
    node `extensions.EPIC_lightmap_textures.lightmap` = index. The texture is the whole HQ lightmap: top half =
    coefficient 0, bottom half = coefficient 1 (UV0 = uv * (1, 0.5), UV1 = UV0 + (0, 0.5)). Decoded in the viewer
    (Tools/three/viewer/lightmap.js) as GetLightMapColorHQ (LightmapCommon.ush): with the directional term where an
    entry has coefficient 1, else Directionality 0.6, what UE itself uses when the directional term is off.
Frame: the exporter's own (metres, (X, Z, Y)_ue / 100), the same as collision.glb.

The material library (material_library): UE's exporter writes only the materials meshes wear, so a variant option
(variants.json) worn by nothing in the map would be missing from the file and the viewer would show it "(n/a)". For the
export only, each such option material is put on a swatch: an engine plane 1 cm wide at the origin, no shadow, no
collision, named WS_MatLib_<n>, destroyed right after the export (the map is never saved with it). The viewer takes the
materials off the swatches and removes them before anything else sees them (viewer/material_library.js); compress.mjs
leaves them out of the instancing, the merge and the cull, and encodes their textures as pinned (hero) materials,
since a 1 cm swatch would otherwise rank them as a tiny prop's.

Needs rendering: lightmaps are read back from the GPU (GLTFDelayedTextureTasks.cpp: DrawTexture to a render target)
and material baking renders too. Headless: -AllowCommandletRendering, without -nullrhi.
No lights, cameras or animations: the lighting is in the lightmaps.
"""

from __future__ import annotations

import json
import os
import struct
import time

import unreal

from webship import gltf_bake as _bake
from webship import intake as _intake


def options(lightmaps: bool = True, jpeg_quality: int = 85, lightmaps_only: bool = False) -> "unreal.GLTFExportOptions":
    o = unreal.GLTFExportOptions()
    # Material baking: SIMPLE = once per material on a flat quad (the default USE_MESH_DATA bakes per mesh that uses the
    # material: 1,367 evaluations for 140 materials on SUITE_1, 40+ min); DISABLED for a lightmaps-only export (see
    # gltf_bake.py for why the mode is global and how the materials that read mesh data are listed).
    _bake.apply_bake_options(o, unreal.GLTFMaterialBakeMode, lightmaps_only)
    o.set_editor_property("export_lightmaps", lightmaps)
    o.set_editor_property("texture_image_format", unreal.GLTFTextureImageFormat.JPEG)
    o.set_editor_property("texture_image_quality", jpeg_quality)
    o.set_editor_property("export_lights", False)
    o.set_editor_property("export_cameras", False)
    o.set_editor_property("export_level_sequences", False)
    o.set_editor_property("export_animation_sequences", False)
    o.set_editor_property("export_hidden_in_game", False)
    o.set_editor_property("include_copyright_notice", False)
    return o


def read_glb_json(path: str) -> dict:
    with open(path, "rb") as f:
        head = f.read(20)
        magic, _ver, _total, jlen, jtype = struct.unpack("<IIIII", head)
        if magic != 0x46546C67 or jtype != 0x4E4F534A:
            raise RuntimeError(f"{path} is not a GLB")
        return json.loads(f.read(jlen))


def write_glb_json(path: str, gltf: dict) -> None:
    """Replace a GLB's JSON chunk in place (padded with spaces to 4 bytes); the BIN chunk is copied unchanged."""
    with open(path, "rb") as f:
        data = f.read()
    magic, ver, _total, jlen, jtype = struct.unpack("<IIIII", data[:20])
    if magic != 0x46546C67 or jtype != 0x4E4F534A:
        raise RuntimeError(f"{path} is not a GLB")
    rest = data[20 + jlen:]                                   # the BIN chunk (header included), if any
    js = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    js += b" " * (-len(js) % 4)
    out = struct.pack("<III", magic, ver, 12 + 8 + len(js) + len(rest)) + struct.pack("<II", len(js), jtype) + js + rest
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(out)
    os.replace(tmp, path)


def _gltf_node_name(comp) -> str:
    """The exporter's node name for a component (GLTFNameUtilities.cpp): the actor label for a root component,
    else the component's object name."""
    owner = comp.get_owner()
    if owner is not None and owner.get_editor_property("root_component") == comp:
        return owner.get_actor_label()
    return comp.get_name()


def _close(a, b, tol=1e-4) -> bool:
    return len(a) == len(b) and all(abs(float(x) - float(y)) <= tol * max(1.0, abs(float(x)), abs(float(y)))
                                    for x, y in zip(a, b))


def coefficients(comp, lod: int = 0):
    """unreal.WebShipLightmapLibrary.get_lightmap_coefficients -> the struct when valid, else None (also when the
    WebShipEditor module isn't loaded). UE's Python binding folds a bool return value into the out parameter: the
    call returns the struct when the function returned true and None when it returned false (no tuple)."""
    lib = getattr(unreal, "WebShipLightmapLibrary", None)
    if lib is None:
        return None
    c = lib.get_lightmap_coefficients(comp, lod)
    return c if c is not None and c.valid else None


def add_directional_lightmaps(glb_path: str, world) -> dict:
    """Add coefficient 1's scale / add (lightmapScale1 / lightmapAdd1) to the EPIC_lightmap_textures entries of an
    exported GLB, read with the WebShipEditor module (unreal.WebShipLightmapLibrary; UE's exporter writes coefficient
    0 only). The viewer then decodes the directional term (Tools/three/viewer/lightmap_decode.js).

    Matching: the exporter makes one entry per lightmapped component (FGLTFLightMapConverter, entry name = the
    component's object name) on the node named by _gltf_node_name. A node is matched to the world's static mesh
    components of the same node name, then confirmed by the entry's own data: same entry name, same texture (the
    glTF image is named after the texture), and coefficient 0 and the atlas rectangle equal to what the library
    reads. Duplicate names are resolved by that check; an entry with no confirmed component keeps the constant.
    Returns {"entries", "with_coef1", "unmatched": [node names, first 20], "available"}."""
    lib = getattr(unreal, "WebShipLightmapLibrary", None)
    gltf = read_glb_json(glb_path)
    lightmaps = ((gltf.get("extensions") or {}).get("EPIC_lightmap_textures") or {}).get("lightmaps") or []
    res = {"entries": len(lightmaps), "with_coef1": 0, "unmatched": [], "available": lib is not None}
    if not lightmaps or lib is None:
        return res

    by_name: dict[str, list] = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            by_name.setdefault(_gltf_node_name(comp), []).append(comp)

    images, textures = gltf.get("images", []), gltf.get("textures", [])

    def image_name(entry):
        try:
            t = textures[entry["texture"]["index"]]
            src = t.get("source")
            if src is None:
                src = ((t.get("extensions") or {}).get("KHR_texture_basisu") or {}).get("source")
            return images[src].get("name")
        except (KeyError, IndexError, TypeError):
            return None

    done = set()
    for node in gltf.get("nodes", []):
        ref = (node.get("extensions") or {}).get("EPIC_lightmap_textures")
        if not ref or ref.get("lightmap") is None or ref["lightmap"] >= len(lightmaps) or ref["lightmap"] in done:
            continue
        idx = ref["lightmap"]
        entry = lightmaps[idx]
        img = image_name(entry)
        csb = entry.get("coordinateScaleBias") or []
        hit = None
        for comp in by_name.get(node.get("name", ""), []):
            if entry.get("name") and entry["name"] != comp.get_name():
                continue
            c = coefficients(comp)
            if c is None:
                continue
            short = c.texture_name.rsplit(".", 1)[-1].rsplit(":", 1)[-1]
            if img and short != img:
                continue
            if not (_close(entry.get("lightmapScale", []), [c.scale0.x, c.scale0.y, c.scale0.z, c.scale0.w])
                    and _close(entry.get("lightmapAdd", []), [c.add0.x, c.add0.y, c.add0.z, c.add0.w])
                    and _close(csb, [c.coordinate_scale.x, c.coordinate_scale.y,
                                     c.coordinate_bias.x, c.coordinate_bias.y])):
                continue
            hit = c
            break
        if hit is None:
            if len(res["unmatched"]) < 20:
                res["unmatched"].append(node.get("name", ""))
            continue
        entry["lightmapScale1"] = [hit.scale1.x, hit.scale1.y, hit.scale1.z, hit.scale1.w]
        entry["lightmapAdd1"] = [hit.add1.x, hit.add1.y, hit.add1.z, hit.add1.w]
        done.add(idx)
    res["with_coef1"] = len(done)
    if done:
        write_glb_json(glb_path, gltf)
    return res


def _directional_line(d: dict) -> str:
    if "error" in d:
        return f"- Directional lightmaps: skipped ({d['error']})"
    if not d.get("available"):
        return "- Directional lightmaps: WebShipEditor module not loaded (build the host project), constant 0.6 used"
    line = f"- Directional lightmaps: {d['with_coef1']} of {d['entries']} entries carry coefficient 1"
    if d.get("unmatched"):
        line += f" (no component confirmed for: {', '.join(d['unmatched'][:8])})"
    return line


def tag_foliage(path: str, world) -> dict:
    """Mark the glTF materials of foliage: extras.wsWind = {amplitude_m, speed} (viewer/wind.js sways them), for every
    material whose UE instance descends from impostors.FOLIAGE_MASTER (the impostor cards' MI_Imp_* included). The exporter
    names a glTF material after the UE material, so the match is by name. intake.json "web" wind {amplitude_m, speed}
    (0 = off, default 0.03 m, 1.0) sets the values; nothing is written when off or when no material matches."""
    from webship import impostors
    cfg = (_intake.load_intake().get("web") or {}).get("wind") or {}
    amp = float(cfg.get("amplitude_m", 0.03))
    if not amp > 0:
        return {"tagged": 0, "off": True}
    names = set()
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            for m in c.get_materials():
                if m and impostors._root_name(m) == impostors.FOLIAGE_MASTER:
                    names.add(m.get_name())
    gltf = read_glb_json(path)
    n = 0
    for mat in gltf.get("materials", []):
        if mat.get("name") in names:
            mat.setdefault("extras", {})["wsWind"] = {"amplitude_m": amp, "speed": float(cfg.get("speed", 1.0))}
            n += 1
    if n:
        write_glb_json(path, gltf)
    return {"tagged": n, "foliage_materials": len(names)}


def tag_glass(path: str, world) -> dict:
    """The thin-wall glass description for the viewer (Docs/UE_TO_WEBXR.md "Glass (thin walls)", the export contract):
    every glTF material of an M_WS_Glass instance gets doubleSided as the instance draws, KHR_materials_ior from its
    IndexOfRefraction (the exporter writes 1.0: the glass does not refract), and extras.webship_glass (version 1: thin,
    double_sided, ior, tint, opacity, fresnel, roughness, specular). Matched by name, as tag_foliage."""
    from webship import glass, materials
    markers = materials.glass_markers(world)
    if not markers:
        return {"tagged": 0, "glass_materials": 0}
    gltf = read_glb_json(path)
    r = glass.patch_gltf(gltf, markers)
    if r["tagged"]:
        write_glb_json(path, gltf)
    return {"tagged": r["tagged"], "glass_materials": len(markers),
            "double_sided": sum(1 for m in markers.values() if m["double_sided"])}


LIBRARY_PREFIX = "WS_MatLib_"      # viewer/material_library.js, compress.mjs, the Blender add-on's swatches: one prefix
LIBRARY_PLANE = "/Engine/BasicShapes/Plane"


def material_library(world) -> dict:
    """Swatch actors for the variant options no mesh of the map wears (variants_edit.library_materials), spawned for the
    export. Returns {"actors": [...], "materials": [paths on a swatch], "missing": [paths that did not load]}."""
    from webship import variants_edit
    out = {"actors": [], "materials": [], "missing": []}
    path = os.path.join(_intake._project_dir(), "WebShip", "variants.json")
    if not os.path.isfile(path):
        return out
    spec = variants_edit.load_spec(path, None)
    used = set()
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            used.update(m.get_path_name() for m in c.get_materials() if m is not None)
    want = variants_edit.library_materials(spec, used)
    if not want:
        return out
    plane = unreal.load_asset(LIBRARY_PLANE)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for p in want:
        mat = unreal.load_asset(p)
        if mat is None or not isinstance(mat, unreal.MaterialInterface):
            out["missing"].append(p)
            continue
        a = eas.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
        if a is None:
            out["missing"].append(p)
            continue
        a.set_actor_label(f"{LIBRARY_PREFIX}{len(out['actors'])}")
        a.set_actor_scale3d(unreal.Vector(0.01, 0.01, 0.01))
        sc = a.static_mesh_component
        sc.set_static_mesh(plane)
        sc.set_material(0, mat)
        sc.set_editor_property("cast_shadow", False)
        sc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        out["actors"].append(a)
        out["materials"].append(p)
    return out


def export(world, out_dir: str | None = None, name: str = "scene") -> dict:
    t0 = time.time()
    # env WEBSHIP_THREE_OUT: another output folder (the test bake exports its copy of the map to WebShip/three/testbake,
    # so the real scene.glb and its reports stay untouched; webship.testbake). Unset = unchanged.
    env_out = os.environ.get("WEBSHIP_THREE_OUT")
    out_dir = out_dir or env_out or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{name}.glb")
    if os.path.exists(path):
        os.remove(path)
    trimmed = []
    if unreal.SystemLibrary.is_unattended():          # headless: the loaded map is never saved (webship.web_trim)
        from webship import web_trim
        trimmed = web_trim.trim(world)
    lm_only = _bake.lightmaps_only_requested()
    library = {"actors": [], "materials": [], "missing": []}
    if not lm_only:                                   # a lightmaps-only export is never shown in the viewer
        try:
            library = material_library(world)
        except Exception as e:                        # never lose the export over the variants' extras
            library["error"] = repr(e)
            unreal.log_warning(f"WebShip: the variant material library was skipped: {e!r}")
    opts = options(lightmaps_only=lm_only)
    bake_mode = _bake.bake_mode_name(lm_only)
    mesh_data = {"used": 0, "mesh_data": {}}
    if bake_mode == "SIMPLE":                         # the quad bake mis-renders what reads mesh data: name those materials
        try:
            mesh_data = _bake.scan_materials(world, unreal)
        except Exception as e:
            mesh_data = {"used": 0, "mesh_data": {}, "error": repr(e)}
            unreal.log_warning(f"WebShip: the mesh-data material scan failed: {e!r}")
    t_exp = time.time()
    try:
        r = unreal.GLTFExporter.export_to_gltf(world, path, opts, set())
    finally:                                          # the swatches only exist for the export
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        for a in library.pop("actors"):
            eas.destroy_actor(a)
    t_exp = time.time() - t_exp
    ok, messages = (r if isinstance(r, tuple) else (r, None))
    warnings = list(messages.warnings) if messages is not None else []
    errors = list(messages.errors) if messages is not None else []
    if not ok or not os.path.isfile(path):
        raise RuntimeError(f"glTF export failed: {errors[:5] or 'no file written'}")

    # coefficient 1 (directional lightmaps): needs the WebShipEditor module; without it the GLB is left as written
    try:
        directional = add_directional_lightmaps(path, world)
    except Exception as e:                            # never lose the export over the extra data
        directional = {"error": repr(e)}
        unreal.log_warning(f"WebShip: directional lightmaps skipped: {e!r}")
    try:
        foliage = tag_foliage(path, world)
    except Exception as e:                            # the sway is optional: never lose the export over it
        foliage = {"error": repr(e)}
        unreal.log_warning(f"WebShip: foliage tags skipped: {e!r}")
    try:
        glass_tags = tag_glass(path, world)
    except Exception as e:                            # never lose the export over the extra data
        glass_tags = {"error": repr(e)}
        unreal.log_warning(f"WebShip: glass tags skipped: {e!r}")
    gltf = read_glb_json(path)
    ext = (gltf.get("extensions") or {}).get("EPIC_lightmap_textures") or {}
    lightmaps = ext.get("lightmaps") or gltf.get("lightmaps") or []
    nodes = gltf.get("nodes", [])
    lit_nodes = sum(1 for n in nodes if "EPIC_lightmap_textures" in (n.get("extensions") or {}))
    mesh_nodes = sum(1 for n in nodes if "mesh" in n)
    images = gltf.get("images", [])
    info = {
        "map": world.get_path_name().split(".")[0], "glb": path, "bytes": os.path.getsize(path),
        "nodes": len(nodes), "mesh_nodes": mesh_nodes, "lightmapped_nodes": lit_nodes,
        "lightmaps": len(lightmaps), "materials": len(gltf.get("materials", [])),
        "images": len(images), "png_images": sum(1 for i in images if i.get("mimeType") == "image/png"),
        "extensions_used": gltf.get("extensionsUsed", []),
        "warnings": len(warnings), "errors": len(errors), "first_warnings": [str(w) for w in warnings[:15]],
        "seconds": round(time.time() - t0, 1), "exporter_seconds": round(t_exp, 1),
        "lightmaps_only": lm_only, "bake_mode": bake_mode, "mesh_data_materials": mesh_data,
        "web_trim": trimmed, "directional_lightmaps": directional, "foliage_wind": foliage, "glass": glass_tags,
        "material_library": library,
    }
    if lightmaps:
        info["lightmap_example"] = lightmaps[0]
    with open(os.path.join(out_dir, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
        f.write("\n")
    lines = ["# Scene export (three.js)", ""]
    if lm_only:
        lines += ["**Lightmaps-only export** (material baking disabled): scores lightmaps, it is NOT a viewer scene.", ""]
    lines += [
             f"- Map: `{info['map']}`", f"- File: `{path}` ({info['bytes'] / 1e6:.1f} MB)",
             f"- {mesh_nodes} mesh nodes, {lit_nodes} with a lightmap ({len(lightmaps)} lightmaps); "
             f"{info['materials']} materials; {len(images)} images ({info['png_images']} PNG)",
             f"- Extensions: {', '.join(info['extensions_used'])}",
             _directional_line(directional),
             f"- Glass (extras.webship_glass v1): {glass_tags.get('tagged', 0)} materials tagged"
             + (f", {glass_tags.get('double_sided', 0)} of {glass_tags.get('glass_materials', 0)} instances two-sided"
                if "error" not in glass_tags else f" ({glass_tags['error']})"),
             f"- Variant material library: {len(library.get('materials') or [])} option materials on swatches"
             + (f", not loaded: {', '.join(library['missing'])}" if library.get("missing") else "")
             + (f" ({library['error']})" if library.get("error") else ""),
             f"- Exporter: {len(errors)} errors, {len(warnings)} warnings",
             f"- Material baking: {bake_mode} ({len(gltf.get('materials', []))} materials in the file)",
             f"- {info['seconds']} s ({info['exporter_seconds']} s in the exporter)"]
    flagged = mesh_data.get("mesh_data") or {}
    if flagged:
        lines += [f"- {len(flagged)} of {mesh_data.get('used')} materials have a graph that reads mesh data (static switches "
                  "not evaluated) and were baked on a quad: look at them in the viewer; WEBSHIP_GLTF_BAKE=mesh restores "
                  "per-mesh baking. By master (flagged / used):"]
        lines += [f"  - `{b}`: {n[0]} / {n[1]}" for b, n in sorted((mesh_data.get("by_base") or {}).items()) if n[0]]
    lines += [f"- web trim: {t}" for t in trimmed]
    lines += [f"  - {w}" for w in info["first_warnings"]]
    _intake.write_report(name + ("_testbake" if env_out else ""), "\n".join(lines) + "\n")
    return info
