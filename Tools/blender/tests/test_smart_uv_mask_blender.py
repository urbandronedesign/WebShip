"""Blender test: a mesh mixing an atlas slot and UV-mode slots keeps the UV-mode faces' own UVs (material_bake._smart_uv).

    blender -b -Y --factory-startup --python-exit-code 1 --python Tools/blender/tests/test_smart_uv_mask_blender.py

The face mask was set on the polygons before EDIT mode; with every vertex selected (a primitive, an imported mesh) the
vertex select mode flushed every face back to selected, the smart project laid out the whole mesh and the slots outside
the atlas read their own bakes at atlas coordinates (Vol3's SM_Kitchen: the oven's steel black, its glass door white).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import bpy  # noqa: E402
from webship_export import material_bake as MB  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what, flush=True)


sc = bpy.context.scene
for o in list(sc.objects):
    bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_cube_add(size=1.0)          # every vertex selected, vertex select mode
ob = bpy.context.active_object
me = ob.data


def uvs(name):
    lay = me.uv_layers[name]
    return [tuple(round(c, 5) for c in lay.data[i].uv) for i in range(len(lay.data))]


before = uvs("UVMap")
faces = [p.index < 3 for p in me.polygons]
mode = tuple(sc.tool_settings.mesh_select_mode)
MB._smart_uv(ob, me, sc, 0.01, faces=faces, init_from="UVMap")
after = uvs(MB.UV_ATLAS)
kept = sum(before[li] == after[li] for p in me.polygons if not faces[p.index] for li in p.loop_indices)
moved = sum(before[li] != after[li] for p in me.polygons if faces[p.index] for li in p.loop_indices)
check(kept == 12, "the 3 faces outside the atlas keep their own UVs: %d of 12 loops" % kept)
check(moved > 0, "the 3 atlas faces are laid out again: %d loops moved" % moved)
check(tuple(sc.tool_settings.mesh_select_mode) == mode, "the select mode is restored")

if fails:
    print("WEBSHIP_SMART_UV_MASK_TEST FAIL (%d) %s" % (len(fails), fails), flush=True)
    sys.exit(1)
print("WEBSHIP_SMART_UV_MASK_TEST PASS", flush=True)
