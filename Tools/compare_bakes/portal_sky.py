"""Blender, headless: the sky a window-portal emitter shows, rendered as an equirectangular HDR, so Lightmass can be
given the same light as a Static SkyLight (Docs/PLAN_BLENDER_BAKE.md 6c, "same lights").

    blender -b -Y scene.blend --python portal_sky.py -- <material> <out.hdr> [--width 1024] [--no-sun-disc]

Why: Cycles scenes like Blender's Classroom have a black world and light their interior through camera-invisible
emissive planes in the window holes ("dayLight_portal": Sky Texture -> curves -> HSV -> Emission x 20, transparent from
behind). Lightmass has no such thing: what it has is a sky light (+ Lightmass portals on the openings). This copies the
emitter's colour chain (every node upstream of the Emission's Color, except the texture-coordinate nodes) into a world
whose Background has the emission's strength, and renders it from the origin with an equirectangular camera: the
radiance the portal sends in each direction, in Blender's units (an emission strength renders as that pixel value).

Direction: the portal samples its Sky Texture with the Reflection coordinate. On a VERTICAL window the reflection
keeps the ray's height component (only the horizontal normal flips), so for an azimuth-symmetric sky (sun at the
zenith, as in the Classroom) the portal's radiance toward the room equals this world's radiance in the outgoing
direction. A sky with a low sun would be mirrored about the window plane by the portal: the render would then need the
mirror per window, which no single sky light can hold (reported, not handled).
Prints PORTAL_SKY {json} (mean radiance per hemisphere, the share in the sun disc) and PORTAL_SKY PASS."""
import json
import math
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
mat_name, out = argv[0], argv[1]
width = int(argv[argv.index("--width") + 1]) if "--width" in argv else 1024
no_disc = "--no-sun-disc" in argv

mat = bpy.data.materials[mat_name]
nt = mat.node_tree
emit = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeEmission")
SKIP = {"ShaderNodeTexCoord", "ShaderNodeNewGeometry", "ShaderNodeMapping", "ShaderNodeLightPath"}
PROPS = ("sky_type", "sun_disc", "sun_size", "sun_intensity", "sun_elevation", "sun_rotation", "altitude",
         "air_density", "aerosol_density", "ozone_density", "turbidity", "ground_albedo", "blend_type", "clamp",
         "data_type", "operation", "use_clamp")

world = bpy.data.worlds.new("WS_PortalSky")
world.use_nodes = True
wt = world.node_tree
for n in list(wt.nodes):
    wt.nodes.remove(n)
copies = {}


def copy_node(src):
    if src.name in copies:
        return copies[src.name]
    dst = wt.nodes.new(src.bl_idname)
    for p in PROPS:
        if hasattr(src, p):
            try:
                setattr(dst, p, getattr(src, p))
            except Exception:
                pass
    if src.bl_idname == "ShaderNodeTexSky" and no_disc:
        dst.sun_disc = False
    if hasattr(src, "mapping") and src.mapping is not None:          # RGB Curves: copy every curve's points
        for cs, cd in zip(src.mapping.curves, dst.mapping.curves):
            while len(cd.points) < len(cs.points):
                cd.points.new(0.5, 0.5)
            for ps, pd in zip(cs.points, cd.points):
                pd.location = ps.location
                pd.handle_type = ps.handle_type
        dst.mapping.update()
    for i, inp in enumerate(src.inputs):
        if hasattr(inp, "default_value"):
            try:
                dst.inputs[i].default_value = inp.default_value
            except Exception:
                pass
    copies[src.name] = dst
    for i, inp in enumerate(src.inputs):
        for l in inp.links:
            if l.from_node.bl_idname in SKIP:
                continue
            up = copy_node(l.from_node)
            wt.links.new(up.outputs[l.from_socket.identifier] if l.from_socket.identifier in up.outputs else
                         up.outputs[list(l.from_node.outputs).index(l.from_socket)], dst.inputs[i])
    return dst


bg = wt.nodes.new("ShaderNodeBackground")
bg.inputs["Strength"].default_value = emit.inputs["Strength"].default_value
col = emit.inputs["Color"]
if col.links:
    up = copy_node(col.links[0].from_node)
    wt.links.new(up.outputs[list(col.links[0].from_node.outputs).index(col.links[0].from_socket)], bg.inputs["Color"])
else:
    bg.inputs["Color"].default_value = col.default_value
wo = wt.nodes.new("ShaderNodeOutputWorld")
wt.links.new(bg.outputs["Background"], wo.inputs["Surface"])

scene = bpy.data.scenes.new("WS_PortalSkyScene")
scene.world = world
scene.render.engine = "CYCLES"
scene.cycles.samples = 16
scene.cycles.use_denoising = False
scene.render.resolution_x, scene.render.resolution_y = width, width // 2
scene.render.resolution_percentage = 100
scene.render.film_transparent = False
scene.view_settings.view_transform = "Standard"
cam_data = bpy.data.cameras.new("WS_PortalSkyCam")
cam_data.type = "PANO"
try:
    cam_data.panorama_type = "EQUIRECTANGULAR"
except AttributeError:
    cam_data.cycles.panorama_type = "EQUIRECTANGULAR"
cam = bpy.data.objects.new("WS_PortalSkyCam", cam_data)
scene.collection.objects.link(cam)
cam.rotation_euler = (math.pi / 2, 0.0, 0.0)          # looking along +Y, image top = +Z (up)
scene.camera = cam
scene.render.image_settings.file_format = "HDR"
scene.render.filepath = out
bpy.ops.render.render(write_still=True, scene=scene.name)

img = bpy.data.images.load(out)
px = np.array(img.pixels[:], np.float32).reshape(img.size[1], img.size[0], 4)[::-1, :, :3]   # top row first
h = px.shape[0]
elev = (0.5 - (np.arange(h) + 0.5) / h) * math.pi                                          # +pi/2 at the top row
w = np.cos(elev)[:, None]                                                                   # solid angle per texel
y = px @ np.array([0.2126, 0.7152, 0.0722], np.float32)
up, dn = elev > 0, elev <= 0
stats = {"width": img.size[0], "mean_rgb_upper": [round(float((px[up] * w[up, :, None]).sum((0, 1))[c] / (w[up].sum() * px.shape[1])), 4) for c in range(3)],
         "mean_rgb_lower": [round(float((px[dn] * w[dn, :, None]).sum((0, 1))[c] / (w[dn].sum() * px.shape[1])), 4) for c in range(3)],
         "max": round(float(y.max()), 2), "horizon_luma": round(float(y[h // 2 - 2].mean()), 4),
         "zenith_band_luma": round(float(y[:max(1, h // 64)].mean()), 4),
         "share_above_10x_median": round(float((y * w)[y > 10 * np.median(y[up])].sum() / (y * w).sum()), 4),
         "sun_disc": not no_disc, "strength": bg.inputs["Strength"].default_value,
         "copied_nodes": sorted(n.bl_idname for n in copies.values())}
# where the portals are: the world bounding box (Blender metres, Z up) of every renderable object using the material,
# instances included: lighting.blender_sky "portal_boxes_m" places Lightmass portals exactly there
boxes = []
for inst in bpy.context.evaluated_depsgraph_get().object_instances:
    ob = inst.object
    if ob.type != "MESH" or not any(s.material and s.material.name == mat_name for s in ob.material_slots):
        continue
    mw = inst.matrix_world
    pts = [mw @ v.co for v in ob.data.vertices]
    if pts:
        boxes.append({"object": ob.name, "lo": [round(min(p[i] for p in pts), 4) for i in range(3)],
                      "hi": [round(max(p[i] for p in pts), 4) for i in range(3)]})
stats["portal_boxes_m"] = boxes
print("PORTAL_SKY " + json.dumps(stats))
print("PORTAL_SKY PASS")
