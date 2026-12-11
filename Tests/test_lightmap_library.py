"""Headless check of the WebShipEditor C++ module (unreal.WebShipLightmapLibrary) and the GLB JSON rewrite used by
webship.gltf_scene.add_directional_lightmaps.

Build the host first (see Plugins/WebShip/Source/WebShipEditor/Public/WebShipLightmapLibrary.h), then:
    UnrealEditor-Cmd.exe <WebShip>/WebShipHost.uproject -run=pythonscript -script="<WebShip>/Tests/test_lightmap_library.py" -unattended -nop4 -nosplash -nullrhi -DisablePlugins=Fab
Prints lines starting with "WEBSHIP_TEST"; the last one is PASS or FAIL.
Covers the "no lightmap" paths only: the host has no baked map, and -nullrhi has no lightmap texture resources.
"""

import json
import os
import struct
import tempfile

import unreal

failures = []


def report(name, ok, detail=""):
    unreal.log(f"WEBSHIP_TEST {'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


try:
    report("module loaded (unreal.WebShipLightmapLibrary)", hasattr(unreal, "WebShipLightmapLibrary"))
    report("struct exposed (unreal.WebShipLightmapCoefficients)", hasattr(unreal, "WebShipLightmapCoefficients"))
    lib = unreal.WebShipLightmapLibrary

    comp = unreal.new_object(unreal.StaticMeshComponent)          # no mesh, no LODData, no lightmap
    # UE's binding folds a bool return value into the out params: the struct when true, None when false
    report("no lightmap -> None", lib.get_lightmap_coefficients(comp, 0) is None)
    report("bad LOD index -> None", lib.get_lightmap_coefficients(comp, 5) is None)
    report("None component -> None", lib.get_lightmap_coefficients(None, 0) is None)
    c = unreal.WebShipLightmapCoefficients()
    report("struct defaults", (not c.valid) and c.texture_name == "" and c.coordinate_scale.x == 1,
           f"valid={c.valid} texture={c.texture_name!r} scale={c.coordinate_scale}")
    report("field names", all(hasattr(c, f) for f in (
        "texture_name", "scale0", "add0", "scale1", "add1", "coordinate_scale", "coordinate_bias", "valid")),
           repr([f for f in dir(c) if not f.startswith("_")][:20]))

    from webship import gltf_scene
    report("gltf_scene.coefficients(no lightmap) is None", gltf_scene.coefficients(comp) is None)

    # write_glb_json: a GLB with a BIN chunk; the JSON grows, the BIN must come back byte-identical
    d = tempfile.mkdtemp(prefix="ws_glb_")
    p = os.path.join(d, "t.glb")
    js = json.dumps({"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}]}).encode()
    js += b" " * (-len(js) % 4)
    binc = b"\x01\x02\x03\x04"
    with open(p, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(binc)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(binc), 0x004E4942) + binc)
    g = gltf_scene.read_glb_json(p)
    g["extensions"] = {"EPIC_lightmap_textures": {"lightmaps": [{"lightmapScale1": [1, 2, 3, 0]}]}}
    gltf_scene.write_glb_json(p, g)
    data = open(p, "rb").read()
    _m, _v, total, jlen, _t = struct.unpack("<IIIII", data[:20])
    report("GLB rewrite: lengths", total == len(data) and jlen % 4 == 0, f"total={total} file={len(data)} json={jlen}")
    report("GLB rewrite: JSON", gltf_scene.read_glb_json(p) == g)
    report("GLB rewrite: BIN intact", data[20 + jlen:] == struct.pack("<II", len(binc), 0x004E4942) + binc)

    # node naming + the post-pass on a world: an unbaked static mesh actor is found by name but not confirmed
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    actor = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).spawn_actor_from_class(
        unreal.StaticMeshActor, unreal.Vector(0, 0, 0))
    actor.set_actor_label("WS_LM_Probe")
    root = actor.static_mesh_component
    report("node name of a root component = actor label", gltf_scene._gltf_node_name(root) == "WS_LM_Probe",
           gltf_scene._gltf_node_name(root))
    g = {"asset": {"version": "2.0"}, "images": [{"name": "HQ_Lightmap0_1"}], "textures": [{"source": 0}],
         "nodes": [{"name": "WS_LM_Probe", "extensions": {"EPIC_lightmap_textures": {"lightmap": 0}}}],
         "extensions": {"EPIC_lightmap_textures": {"lightmaps": [{"name": root.get_name(),
             "texture": {"index": 0, "texCoord": 1}, "lightmapScale": [1, 1, 1, 1], "lightmapAdd": [0, 0, 0, 0],
             "coordinateScaleBias": [1, 1, 0, 0]}]}}}
    gltf_scene.write_glb_json(p, g)
    res = gltf_scene.add_directional_lightmaps(p, world)
    report("post-pass: no lightmap -> 0 of 1, unmatched named",
           res["available"] and res["entries"] == 1 and res["with_coef1"] == 0 and res["unmatched"] == ["WS_LM_Probe"],
           repr(res))
    report("post-pass: GLB untouched", "lightmapScale1" not in json.dumps(gltf_scene.read_glb_json(p)))
    actor.destroy_actor()
except Exception as e:  # report, don't crash the commandlet
    report("exception", False, repr(e))

unreal.log(f"WEBSHIP_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
