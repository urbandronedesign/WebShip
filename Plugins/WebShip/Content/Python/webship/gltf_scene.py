"""Visual scene for a three.js build: the map exported with UE's glTF exporter, Lightmass lightmaps included.

export(world) writes <Project>/WebShip/three/scene.glb (+ reports/scene.md):
  - meshes, materials (UE's own conversion; complex materials baked to textures from the mesh data),
    color textures as JPEG (PNG when a texture needs alpha: the exporter decides per image);
  - lightmaps (option bExportLightmaps): extension EPIC_lightmap_textures. Root `lightmaps[]` = {texture (index +
    texCoord = the lightmap UV channel), lightmapScale, lightmapAdd (UE's coefficient 0 only), coordinateScaleBias};
    node `extensions.EPIC_lightmap_textures.lightmap` = index. The texture is the whole HQ lightmap: top half =
    coefficient 0, bottom half = coefficient 1 (UV0 = uv * (1, 0.5), UV1 = UV0 + (0, 0.5)). Decoded in the viewer
    (Tools/three/viewer/lightmap.js) as GetLightMapColorHQ (LightmapCommon.ush) with Directionality 0.6, which is
    what UE itself uses when the directional term is off.
Frame: the exporter's own (metres, (X, Z, Y)_ue / 100), the same as collision.glb.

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

from webship import intake as _intake


def options(lightmaps: bool = True, jpeg_quality: int = 85) -> "unreal.GLTFExportOptions":
    o = unreal.GLTFExportOptions()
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
    r = unreal.GLTFExporter.export_to_gltf(world, path, options(), set())
    ok, messages = (r if isinstance(r, tuple) else (r, None))
    warnings = list(messages.warnings) if messages is not None else []
    errors = list(messages.errors) if messages is not None else []
    if not ok or not os.path.isfile(path):
        raise RuntimeError(f"glTF export failed: {errors[:5] or 'no file written'}")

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
        "seconds": round(time.time() - t0, 1), "web_trim": trimmed,
    }
    if lightmaps:
        info["lightmap_example"] = lightmaps[0]
    with open(os.path.join(out_dir, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
        f.write("\n")
    lines = ["# Scene export (three.js)", "",
             f"- Map: `{info['map']}`", f"- File: `{path}` ({info['bytes'] / 1e6:.1f} MB)",
             f"- {mesh_nodes} mesh nodes, {lit_nodes} with a lightmap ({len(lightmaps)} lightmaps); "
             f"{info['materials']} materials; {len(images)} images ({info['png_images']} PNG)",
             f"- Extensions: {', '.join(info['extensions_used'])}",
             f"- Exporter: {len(errors)} errors, {len(warnings)} warnings", f"- {info['seconds']} s"]
    lines += [f"- web trim: {t}" for t in trimmed]
    lines += [f"  - {w}" for w in info["first_warnings"]]
    _intake.write_report(name + ("_testbake" if env_out else ""), "\n".join(lines) + "\n")
    return info
