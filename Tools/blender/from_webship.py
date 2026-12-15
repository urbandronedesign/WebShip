"""A WebShip web export back into Blender: an Unreal scene (Lightmass route) made into a .blend that Cycles renders as
the judge of both routes and that the Blender route ("WebShip for Blender") can bake (Docs/PLAN_BLENDER_BAKE.md,
"Vol3 through Blender").

    blender -b -Y --factory-startup --python Tools/blender/from_webship.py -- --export <project>/WebShip/three
            --out <file.blend> [--glb <scene.glb>] [--lights <lights.json>] [--per-watt 1]
            [--viewer-exposure X | --exposure <stops>] [--view-transform "ACES 1.3"] [--samples 512]
            [--variants <variants.json>]

What comes from where (all of it is what WebShip already exports; nothing is read from Unreal itself):
- geometry, UVs and materials: scene.glb (the gltf step's output: per material baked base colour / normal / ORM,
  emissive x KHR_materials_emissive_strength, alpha, KHR_materials_ior), through Blender's glTF importer. The
  importer's occlusion texture (a "glTF Material Output" group) is ignored by Cycles, which computes its own.
- sky shells removed: WebShip's dome (WS_HDRISky*) and any mesh whose materials are all KHR_materials_unlit and whose
  box holds every other mesh (an engine sky sphere); the world draws the sky instead.
- glass: a BLEND material with a constant alpha (no base colour texture) or the export's extras.webship_glass becomes
  Cycles glass. On a mesh with boundary edges (a pane: one sheet) it is thin glass, Mix(Fresnel IOR 1.5,
  Transparent(tint), Glossy(white)) (what Tools/blender/webship_export/glass_response.py reads as the "mix" model; no
  refraction offset, no caustics: Unreal's own glass bends nothing either); on closed meshes it is a Principled BSDF with
  Transmission 1 (IOR: the material's, else 1.5). tint = the base colour. Metallic and opacity are dropped (a glass's
  opacity is Unreal's realtime stand-in for what Cycles computes).
- emissive materials stay emissive, strength / per_watt: in Cycles they light the room (Lightmass does not, unless a
  mesh has "Use Emissive for Static Lighting": the report gives their flux beside the lamps').
- lights: lights.json, the inverse of usd_intake's LIGHT TABLE (k = per_watt, lumens per Blender watt; measured in
  Cycles 5.3: a point of P W has P / 4 pi W/sr, an area light's radiance is P / (pi A), a sun of E W/m2 lights a white
  diffuse to E / pi, all to 1e-5): sun W/m2 = lux / k; point and spot W = 4 pi cd / k (Blender's spot is a masked point);
  rect W = pi cd / k (Unreal: lumens = pi cd for a rect, Lambertian). Spot cone = 2 x Unreal's outer half angle, blend
  from the inner. Rect: size = width x height, its height along the light's `up` (lights.json since 2026-12-14; older
  exports: world up, or glTF +X for a light facing up or down, reported). Lights are invisible to the camera (as
  Unreal's); cast_shadows -> use_shadow; affects_world false -> left out. Lost: the attenuation radius' window (Unreal
  fades a light to 0 at its range), barn doors, IES, per-light indirect / specular scales.
- sky: lights.json "sky" (sky.hdr next to it) as the world, strength = intensity / k, turned rotation_deg - 90 about Z
  (the inverse of usd_intake.dome_rotation: Unreal's dome and Blender's equirect lookup start a quarter turn apart).
  The full image lights the scene, its sun included; Unreal's "lower hemisphere is black" is not reproduced (reported).
- cameras: one per tour.json stop (horizontal fov = the stop's fov, Unreal's convention) and "start" = the viewer's start
  (collision.json start: the floor + 1.67 m, viewer/physics.js EYE), the scene camera.
- look: view transform ACES 1.3, exposure log2(X k / 0.6) where X is the viewer's exposure (three.js ACESFilmic divides
  by 0.6 before the ACES fit; measured on 2,460 colours: Blender's ACES 1.3 at +0.75 stops matches three's ACES within
  0.64 / 2.1 / 6.7 8-bit levels mean / p95 / max). X: --viewer-exposure, else the latest shots.json of the export,
  else 1.
- variants: the export's variants.json (--variants, else <export>/variants.json, else the project's <export>/../variants.json,
  where WebShip keeps it) becomes the scene's Variants section (the add-on's Scene.webship_variants: groups, options,
  default, grabbable patterns), so the owner edits them in Blender and the Blender route carries them back
  (map_variants). Unreal material paths are matched by base name to the Blender materials the glTF made, by the
  viewer's rule (exact, else "<name>_SM_<mesh>" / "<name>_<suffix>"); an option whose material the glTF did not carry (no
  mesh wore it in Unreal: the viewer's "(n/a)") is reported and left out, never invented. Grabbable patterns are copied
  as they are (they match node names, which the glTF importer kept as object names).
Writes <out>.blend (textures unpacked into <out dir>/textures), <out stem>_from_webship.json (the report). Last line
WEBSHIP_FROM_WEBSHIP PASS|FAIL <summary>. The pure helpers (no bpy) are tested by tests/test_from_webship.py.
"""
import json
import math
import os
import re
import struct
import sys

FRESNEL_IOR = 1.5                  # thin glass: a soda-lime pane
LIGHTMAP_UV_CHOICES = ("regen", "unreal")   # --lightmap-uv: the add-on lays the lightmap UVs out (regen), or Unreal's own
                                   # lightmap channel from the glTF (TEXCOORD_1, imported as UVMap.001) becomes wsLightmap
UNREAL_LM_UV = "UVMap.001"
SUN_ANGLE_DEFAULT_DEG = 0.5357     # Unreal's default light source angle
EYE_M = 1.65 + 0.02                # viewer/physics.js EYE + placeOnFloor's lift
ACES_PRESCALE = 0.6                # three.js ACESFilmicToneMapping: color *= exposure / 0.6
BLENDER_TO_DOME_DEG = 90.0         # usd_intake.BLENDER_TO_DOME_DEG


# ---------------------------------------------------------------- pure helpers
def gltf_to_blender(v):
    """glTF (x, y up, z) -> Blender (x, -z, y), as Blender's glTF importer turns the scene."""
    return [float(v[0]), -float(v[2]), float(v[1])]


def _norm(v):
    n = math.sqrt(sum(float(c) * float(c) for c in v)) or 1.0
    return [float(c) / n for c in v]


def blender_turn(dome_rotation_deg):
    """The Blender world's Mapping Z turn for Unreal's dome Rotation (lights.json sky.rotation_deg): the inverse of
    usd_intake.dome_rotation. Wrapped to (-180, 180]."""
    d = (float(dome_rotation_deg) - BLENDER_TO_DOME_DEG) % 360.0
    return round(d - 360.0 if d > 180.0 else d, 6)


def aces_exposure(viewer_exposure, per_watt=1.0):
    """Blender exposure (stops, view transform ACES 1.3) that shows a scene stored at Unreal / per_watt as the viewer's
    ACESFilmic at toneMappingExposure viewer_exposure shows Unreal's."""
    x = float(viewer_exposure) * float(per_watt) / ACES_PRESCALE
    if x <= 0:
        raise ValueError("viewer exposure and per_watt must be over 0")
    return math.log2(x)


def light_row(row, per_watt=1.0):
    """One lights.json light (Unreal units, glTF frame) -> the Blender light to make, or None (a sky, a light that
    does not affect the world, an unknown type). Returns {"name", "type" SUN|POINT|SPOT|AREA, "energy" (W, or W/m2 for
    the sun), "color" (linear), "location", "direction", "up" (Blender frame), "use_shadow", "shadow_soft_size",
    "angle_deg" (sun), "spot_size_deg", "spot_blend", "size", "size_y" (area), "ue" {intensity, units}, "notes"}."""
    k = float(per_watt)
    if k <= 0:
        raise ValueError("per_watt must be over 0")
    t = row.get("type")
    if t == "sky" or row.get("affects_world") is False:
        return None
    kind = {"directional": "SUN", "point": "POINT", "spot": "SPOT", "rect": "AREA"}.get(t)
    if kind is None:
        return None
    units = (row.get("units") or ("LUX" if kind == "SUN" else "CANDELAS")).upper()
    cd = float(row.get("intensity") or 0.0)
    notes = []
    if kind != "SUN" and units == "LUMENS":
        # back to candela the way Unreal converts (point: 4 pi sr; spot: its cone; rect: pi)
        if kind == "POINT":
            cd = cd / (4 * math.pi)
        elif kind == "SPOT":
            half = math.radians(min(80.0, max(1.0, float(row.get("outer_cone") or 44.0))))
            cd = cd / (2 * math.pi * (1 - math.cos(half)))
        else:
            cd = cd / math.pi
    elif kind != "SUN" and units != "CANDELAS":
        notes.append("units %s read as candelas" % units)
    col = [max(0.0, float(c)) for c in (row.get("color") or [1, 1, 1])[:3]]
    out = {"name": row.get("name") or kind.lower(), "type": kind, "color": col,
           "location": gltf_to_blender(row.get("position") or [0, 0, 0]),
           "direction": _norm(gltf_to_blender(row.get("direction") or [0, -1, 0])),
           "up": _norm(gltf_to_blender(row["up"])) if row.get("up") else None,
           "use_shadow": bool(row.get("cast_shadows", True)), "ue": {"intensity": row.get("intensity"), "units": units},
           "notes": notes}
    if row.get("use_temperature"):
        out["temperature"] = float(row.get("temperature") or 6500.0)
    if kind == "SUN":
        out["energy"] = cd / k
        out["angle_deg"] = float(row.get("source_angle") or SUN_ANGLE_DEFAULT_DEG)
        return out
    if kind in ("POINT", "SPOT"):
        out["energy"] = 4 * math.pi * cd / k
        out["shadow_soft_size"] = float(row.get("source_radius") or 0.0)
        if kind == "SPOT":
            outer = min(90.0, max(0.5, float(row.get("outer_cone") or 44.0)))
            inner = min(outer, max(0.0, float(row.get("inner_cone") or 0.0)))
            c = math.cos(math.radians(outer))
            out["spot_size_deg"] = 2 * outer
            # Blender's smooth edge runs from cos(half) to cos(half) + (1 - cos(half)) x blend (usd_intake's inverse)
            out["spot_blend"] = max(0.0, min(1.0, (math.cos(math.radians(inner)) - c) / (1 - c))) if c < 1 else 0.0
        return out
    out["energy"] = math.pi * cd / k
    out["size"] = max(0.001, float(row.get("width") or 0.1))
    out["size_y"] = max(0.001, float(row.get("height") or 0.1))
    if out["up"] is None and abs(out["size"] - out["size_y"]) > 1e-6:
        d = out["direction"]
        out["up"] = [1.0, 0.0, 0.0] if abs(d[2]) > 0.9 else [0.0, 0.0, 1.0]
        notes.append("no 'up' in lights.json: the height axis guessed (%s)" % ("glTF +X" if abs(d[2]) > 0.9 else "world up"))
    return out


def sky_row(sky, per_watt=1.0):
    """lights.json "sky" -> {"hdri" (file name), "strength", "turn_deg"} or None."""
    if not sky or not sky.get("hdri"):
        return None
    return {"hdri": sky["hdri"], "strength": float(sky.get("intensity", 1.0)) / float(per_watt),
            "turn_deg": blender_turn(sky.get("rotation_deg") or 0.0)}


def glass_materials(gltf):
    """glTF material names that are glass: extras.webship_glass, or alphaMode BLEND with a constant alpha (no base
    colour texture, no transmission texture). -> {name: {"tint", "roughness", "ior", "why"}}."""
    out = {}
    for m in gltf.get("materials", []):
        pb = m.get("pbrMetallicRoughness", {})
        ext = m.get("extensions", {})
        tagged = bool((m.get("extras") or {}).get("webship_glass"))
        blend = m.get("alphaMode") == "BLEND" and "baseColorTexture" not in pb
        if not (tagged or blend):
            continue
        bcf = pb.get("baseColorFactor", [1, 1, 1, 1])
        ior = float((ext.get("KHR_materials_ior") or {}).get("ior") or 0.0)
        out[m.get("name")] = {"tint": [float(c) for c in bcf[:3]], "alpha": float(bcf[3]) if len(bcf) > 3 else 1.0,
                              "roughness": float(pb.get("roughnessFactor", 1.0) if pb.get("roughnessFactor") is not None else 1.0),
                              "ior": ior if ior > 1.05 else FRESNEL_IOR,
                              "why": "extras.webship_glass" if tagged else "alphaMode BLEND, constant alpha"}
    return out


def unlit_materials(gltf):
    return {m.get("name") for m in gltf.get("materials", []) if "KHR_materials_unlit" in (m.get("extensions") or {})}


def read_glb_json(path):
    with open(path, "rb") as f:
        magic, _ver, _len = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            raise ValueError("%s: not a GLB" % path)
        ln, typ = struct.unpack("<II", f.read(8))
        return json.loads(f.read(ln))


def viewer_exposure_of(three_dir):
    """The exposure the export's last shots ran at (export-all's shots step: shots/latest names the folder)."""
    try:
        with open(os.path.join(three_dir, "shots", "latest"), encoding="utf-8-sig") as f:
            sub = f.read().strip()
        with open(os.path.join(three_dir, "shots", sub, "shots.json"), encoding="utf-8-sig") as f:
            rows = json.load(f)
        xs = [float(r["exposure"]) for r in rows if r.get("exposure")]
        return xs[0] if xs else None
    except (OSError, ValueError, KeyError):
        return None


def tour_cameras(tour, start=None):
    """tour.json stops (+ the collision.json start) -> [{"name", "location", "direction" (Blender), "hfov_deg"}]."""
    cams = []
    if start and start.get("floor_gltf"):
        f = start["floor_gltf"]
        cams.append({"name": "start", "location": gltf_to_blender([f[0], f[1] + EYE_M, f[2]]),
                     "direction": _norm(gltf_to_blender(start.get("forward_gltf") or [0, 0, -1])), "hfov_deg": 90.0})
    for s in (tour or {}).get("stops", []):
        cams.append({"name": re.sub(r"[^A-Za-z0-9_]", "_", str(s.get("name") or "stop")),
                     "location": gltf_to_blender(s["position"]), "direction": _norm(gltf_to_blender(s["direction"])),
                     "hfov_deg": float(s.get("fov") or 90.0)})
    return cams


def _base(path):
    """'/Game/X/M_Floor.M_Floor' -> 'M_Floor' (viewer/variants.js baseName)."""
    return str(path).split("/")[-1].split(".")[-1] if path else None


def match_material(base, names):
    """The Blender material for an Unreal material base name, by the viewer's rule (variants.js findMaterial): the exact
    name, else '<base>_SM_<mesh>' (the exporter's per-mesh bake of an instance), else '<base>_<suffix>'; Blender's own
    '.001' copies are tried after the plain name; an exact match settles it (the other names it prefixes are other
    materials). -> (name, other candidates) or (None, [])."""
    if not base:
        return None, []
    names = list(names)
    exact = [n for n in names if n == base or re.fullmatch(re.escape(base) + r"\.\d{3}", n)]
    sm = [n for n in names if n.startswith(base + "_SM_")]
    pre = [n for n in names if n.startswith(base + "_") and n not in sm]
    if exact:                                   # an exact name settles it (M_Floor is not M_Floor_Lamp's group)
        return exact[0], exact[1:]
    cands = sm + pre
    return (cands[0], cands[1:]) if cands else (None, [])


def map_variants(spec, material_names):
    """variants.json (Unreal paths) -> the Variants section with Blender material names:
    {"groups": [{"name", "target", "default", "options": [{"name", "material" (None = original)}]}], "grabbable",
     "missing": [{"group", "option", "material"}], "skipped": [{"group", "why"}], "ambiguous": [...]}.
    A group's first target that matches is its target (a Blender group swaps one material; more matches are reported);
    a group with no target in the scene is skipped; an option whose material is not in the scene is reported in
    `missing` and left out (the glTF only carries what meshes wore); a group left with one option is skipped."""
    names = list(material_names)
    out = {"groups": [], "grabbable": [str(p) for p in (spec or {}).get("grabbable") or [] if str(p).strip()],
           "missing": [], "skipped": [], "ambiguous": []}
    for g in (spec or {}).get("groups") or []:
        gname = g.get("name") or _base((g.get("targets") or [None])[0]) or "Group"
        target, extra = None, []
        for t in g.get("targets") or []:
            m, more = match_material(_base(t), names)
            if m and target is None:
                target, extra = m, more
            elif m:
                extra.append(m)
        if target is None:
            out["skipped"].append({"group": gname, "why": "no target material in the scene"})
            continue
        opts, at = [], {}
        for i, o in enumerate(g.get("options") or []):
            if not o.get("material"):
                at[i] = len(opts)
                opts.append({"name": o.get("name") or "Original", "material": None})
                continue
            m, _ = match_material(_base(o["material"]), names)
            if m is None:
                out["missing"].append({"group": gname, "option": o.get("name"), "material": o["material"]})
                continue
            at[i] = len(opts)
            opts.append({"name": o.get("name") or m, "material": None if m == target else m})
        if len(opts) < 2:
            out["skipped"].append({"group": gname, "why": "fewer than two options in the scene"})
            continue
        if extra:                                   # other materials the target's name matched: not swapped by this group
            out["ambiguous"].append({"group": gname, "target": target, "also": extra})
        d = g.get("default")
        out["groups"].append({"name": gname, "target": target, "options": opts,
                              "default": at.get(d, 0) if isinstance(d, int) and not isinstance(d, bool) else 0})
    return out


def variants_source(three, explicit=None):
    """The variants.json to carry: --variants, else <export>/variants.json, else <export>/../variants.json (the project's
    WebShip folder when the export is <Project>/WebShip/three). None when there is none."""
    for p in ([explicit] if explicit else []) + [os.path.join(three, "variants.json"),
                                                 os.path.join(os.path.dirname(three), "variants.json")]:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


# ---------------------------------------------------------------- Blender
def _args(argv):
    a = {"export": None, "out": None, "glb": None, "lights": None, "per_watt": 1.0, "viewer_exposure": None,
         "exposure": None, "view_transform": "ACES 1.3", "samples": 512, "weld": "1e-4", "lightmap_uv": "regen",
         "variants": None}
    i = 0
    while i < len(argv):
        k = argv[i].lstrip("-").replace("-", "_")
        if k not in a or i + 1 >= len(argv):
            raise SystemExit("WEBSHIP_FROM_WEBSHIP FAIL unknown or incomplete argument %r" % argv[i])
        a[k] = argv[i + 1]
        i += 2
    if not a["export"] or not a["out"]:
        raise SystemExit("WEBSHIP_FROM_WEBSHIP FAIL usage: -- --export <three dir> --out <file.blend>")
    for k in ("per_watt", "viewer_exposure", "exposure"):
        if a[k] is not None:
            a[k] = float(a[k])
    a["samples"] = int(a["samples"])
    a["weld"] = float(a["weld"])
    if a["lightmap_uv"] not in LIGHTMAP_UV_CHOICES:
        raise SystemExit("WEBSHIP_FROM_WEBSHIP FAIL --lightmap-uv %r: one of %s" % (a["lightmap_uv"], ", ".join(LIGHTMAP_UV_CHOICES)))
    return a


def weld_mesh(me, dist):
    """Merge the vertices glTF split at every UV seam and hard edge (Unreal's export: Vol3's room walls came in as 49,784
    vertices at 21,845 places, 7,770 loose pieces, and the add-on's lightmap UVs then had 10,104 islands on them).
    Per-corner data (every UV map, so the texture seams stay, colours) lives on the loops and is kept; the shading is
    kept by putting each corner's imported normal back as a custom normal (the weld would otherwise smooth the hard
    edges). Returns (vertices before, after); a mesh whose face count the weld changed keeps no custom normals."""
    import bmesh
    n0, f0 = len(me.vertices), len(me.polygons)
    if not n0:
        return 0, 0
    cn = [tuple(c.vector) for c in me.corner_normals] if hasattr(me, "corner_normals") else None
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bm.to_mesh(me)
    bm.free()
    if cn is not None and len(me.polygons) == f0 and len(me.loops) == len(cn):
        me.normals_split_custom_set(cn)
    me.update()
    return n0, len(me.vertices)


def _closed(me):
    """True when every edge of the mesh has two faces (a solid), False for a sheet. Vertices at one place are welded
    first: glTF splits them at every UV seam and hard edge, so an imported closed vase is open everywhere."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    try:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        return all(len(e.link_faces) == 2 for e in bm.edges) and len(bm.edges) > 0
    finally:
        bm.free()


def _glass_tree(mat, g, thin):
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tint = list(g["tint"]) + [1.0]
    if thin:
        fr = nt.nodes.new("ShaderNodeFresnel")
        fr.inputs["IOR"].default_value = FRESNEL_IOR
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        tr.inputs["Color"].default_value = tint
        gl = nt.nodes.new("ShaderNodeBsdfGlossy")
        gl.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        gl.inputs["Roughness"].default_value = min(g["roughness"], 0.2)
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(fr.outputs["Fac"], mix.inputs["Fac"])
        nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
        nt.links.new(gl.outputs["BSDF"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    else:
        p = nt.nodes.new("ShaderNodeBsdfPrincipled")
        p.inputs["Base Color"].default_value = tint
        p.inputs["Transmission Weight"].default_value = 1.0
        p.inputs["IOR"].default_value = g["ior"]
        p.inputs["Roughness"].default_value = min(g["roughness"], 0.2)
        p.inputs["Metallic"].default_value = 0.0
        nt.links.new(p.outputs["BSDF"], out.inputs["Surface"])


def write_variants(scene, path):
    """variants.json at `path` -> scene.webship_variants (the add-on's property classes registered for this session:
    the data is stored in the .blend and the add-on reads it when it is enabled). Returns the report row."""
    if not path:
        return {"source": None}
    import bpy
    with open(path, encoding="utf-8-sig") as f:
        spec = json.load(f)
    mv = map_variants(spec, [m.name for m in bpy.data.materials])
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import variants as WV
    WV.register_props()
    v = scene.webship_variants
    for g in mv["groups"]:
        grp, _ = WV.add_group(scene, bpy.data.materials[g["target"]], g["name"])
        grp.options.clear()                     # the source's options, in its order and with its names
        for o in g["options"]:
            x = grp.options.add()
            x.name = o["name"]
            x.material = bpy.data.materials[o["material"]] if o["material"] else None
        grp.default = g["default"]
        grp.active_option = 0
    for p in mv["grabbable"]:
        if p not in [x.name for x in v.grabbable]:
            v.grabbable.add().name = p
    return {"source": path, "groups": [{"name": g["name"], "target": g["target"],
                                        "options": [o["name"] for o in g["options"]]} for g in mv["groups"]],
            "grabbable": len(mv["grabbable"]), "missing_options": mv["missing"], "skipped": mv["skipped"],
            "ambiguous": mv["ambiguous"]}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = _args(argv)
    import bpy
    from mathutils import Vector
    three = os.path.abspath(a["export"])
    glb = a["glb"] or os.path.join(three, "scene.glb")
    out_blend = os.path.abspath(a["out"])
    out_dir = os.path.dirname(out_blend)
    os.makedirs(out_dir, exist_ok=True)
    k = float(a["per_watt"])
    rep = {"export": three, "glb": glb, "per_watt": k, "removed": [], "glass": {}, "emissive": {}, "lights": [],
           "world": None, "cameras": [], "look": {}, "lost": [], "warnings": []}
    gj = read_glb_json(glb)

    # an empty scene that keeps the factory colour management
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]

    # sky shells: WebShip's dome, an engine sky sphere (unlit only, holding everything else)
    unlit = unlit_materials(gj)

    def box(o):
        cs = [o.matrix_world @ Vector(c) for c in o.bound_box]
        return [min(c[i] for c in cs) for i in range(3)], [max(c[i] for c in cs) for i in range(3)]
    shells = [o for o in meshes if re.match(r"^WS_HDRISky", o.name)]
    rest = [o for o in meshes if o not in shells]
    lo = [min(box(o)[0][i] for o in rest) for i in range(3)] if rest else [0, 0, 0]
    hi = [max(box(o)[1][i] for o in rest) for i in range(3)] if rest else [0, 0, 0]
    for o in rest:
        mats = [m.name for m in o.data.materials if m]
        if mats and all(m in unlit for m in mats):
            others = [p for p in rest if p is not o]
            olo = [min(box(p)[0][i] for p in others) for i in range(3)] if others else lo
            ohi = [max(box(p)[1][i] for p in others) for i in range(3)] if others else hi
            b0, b1 = box(o)
            if all(b0[i] <= olo[i] and b1[i] >= ohi[i] for i in range(3)):
                shells.append(o)
    for o in shells:
        rep["removed"].append({"object": o.name, "why": "sky shell (the world draws the sky)"})
        bpy.data.objects.remove(o, do_unlink=True)
    # the export's actor placeholders (cameras, lights, volumes, PlayerStart: empties with no mesh under them) go: the
    # lights and cameras are made below under the same names, which a leftover empty would take
    def has_mesh(o):
        return o.type == "MESH" or any(has_mesh(c) for c in o.children)
    empties = [o for o in scene.objects if o.type == "EMPTY" and not has_mesh(o)]
    for o in empties:
        bpy.data.objects.remove(o, do_unlink=True)
    rep["removed_empties"] = len(empties)
    meshes = [o for o in scene.objects if o.type == "MESH"]

    # weld every mesh (weld_mesh), once per mesh data; then the lightmap UV choice
    if a["weld"] > 0:
        w0 = w1 = 0
        for me in {o.data for o in meshes}:
            b, c = weld_mesh(me, a["weld"])
            w0 += b
            w1 += c
        rep["weld"] = {"dist_m": a["weld"], "vertices_before": w0, "vertices_after": w1}
    rep["lightmap_uv"] = {"source": a["lightmap_uv"], "unreal_channel": 0, "missing": []}
    if a["lightmap_uv"] == "unreal":
        for me in {o.data for o in meshes}:
            src = me.uv_layers.get(UNREAL_LM_UV)
            if src is None:
                rep["lightmap_uv"]["missing"].append(me.name)
                continue
            src.name = "wsLightmap"                    # the add-on (lightmap_uv, mode auto) keeps a clean one
            rep["lightmap_uv"]["unreal_channel"] += 1

    # glass
    gl = glass_materials(gj)
    users = {}
    for o in meshes:
        for m in o.data.materials:
            if m and m.name in gl:
                users.setdefault(m.name, set()).add(o.data)
    for name, g in gl.items():
        mat = bpy.data.materials.get(name)
        if mat is None:
            continue
        sheets = [me.name for me in users.get(name, ()) if not _closed(me)]
        thin = bool(sheets) or not users.get(name)
        _glass_tree(mat, g, thin)
        rep["glass"][name] = {"model": "thin (Mix Fresnel / Transparent / Glossy)" if thin else "solid (Principled transmission)",
                              "tint": [round(c, 4) for c in g["tint"]], "ior": g["ior"], "unreal_alpha": g["alpha"],
                              "meshes": len(users.get(name, ())), "sheets": len(sheets), "why": g["why"]}
    if gl:
        rep["lost"].append("glass: Unreal's constant opacity and metallic (Cycles computes what passes)")

    # emissive: strength / per_watt, and the light they give (radiance x pi x area, one side)
    for mat in bpy.data.materials:
        if not mat.node_tree:
            continue
        for n in mat.node_tree.nodes:
            if n.type == "BSDF_PRINCIPLED" and n.inputs["Emission Strength"].default_value > 0:
                s = n.inputs["Emission Strength"].default_value
                col = n.inputs["Emission Color"]
                n.inputs["Emission Strength"].default_value = s / k
                area = 0.0
                for o in meshes:
                    idx = [i for i, m in enumerate(o.data.materials) if m == mat]
                    if idx:
                        sc = o.matrix_world.to_scale()
                        f = abs(sc[0] * sc[1] * sc[2]) ** (2.0 / 3.0)
                        area += sum(p.area for p in o.data.polygons if p.material_index in idx) * f
                lum = 1.0 if col.is_linked else (0.2126 * col.default_value[0] + 0.7152 * col.default_value[1]
                                                + 0.0722 * col.default_value[2])
                rep["emissive"][mat.name] = {"strength_unreal": round(s, 4), "strength": round(s / k, 4),
                                             "textured": bool(col.is_linked), "area_m2": round(area, 4),
                                             "flux_w": round(math.pi * area * s / k * lum, 3)}

    # lights
    with open(a["lights"] or os.path.join(three, "lights.json"), encoding="utf-8-sig") as f:
        lj = json.load(f)
    lamp_flux = 0.0
    for row in lj.get("lights", []):
        L = light_row(row, k)
        if L is None:
            rep["lights"].append({"name": row.get("name"), "skipped": row.get("type")})
            continue
        ld = bpy.data.lights.new(L["name"], L["type"])
        ld.color = L["color"]
        ld.energy = L["energy"]
        ld.use_shadow = L["use_shadow"]
        if "temperature" in L and hasattr(ld, "use_temperature"):
            ld.use_temperature, ld.temperature = True, L["temperature"]
        if L["type"] == "SUN":
            ld.angle = math.radians(L["angle_deg"])
        elif L["type"] in ("POINT", "SPOT"):
            ld.shadow_soft_size = L["shadow_soft_size"]
            if L["type"] == "SPOT":
                ld.spot_size = math.radians(min(180.0, L["spot_size_deg"]))
                ld.spot_blend = L["spot_blend"]
            lamp_flux += L["energy"] * (1 if L["type"] == "POINT" else (1 - math.cos(math.radians(L["spot_size_deg"] / 2))) / 2)
        else:
            ld.shape = "RECTANGLE"
            ld.size, ld.size_y = L["size"], L["size_y"]
            lamp_flux += L["energy"]
        ob = bpy.data.objects.new(L["name"], ld)
        scene.collection.objects.link(ob)
        ob.location = L["location"]
        d = Vector(L["direction"])
        if L["up"]:
            # local -Z along the light, local +Y (an area light's size_y) along its up
            z = -d
            y = Vector(L["up"])
            y = (y - z * y.dot(z)).normalized()
            x = y.cross(z)
            from mathutils import Matrix
            ob.matrix_world = Matrix.Translation(ob.location) @ Matrix((x, y, z)).transposed().to_4x4()
        else:
            ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        if hasattr(ob, "visible_camera"):
            ob.visible_camera = False
        rep["lights"].append({"name": L["name"], "type": L["type"], "unreal": L["ue"], "energy": round(L["energy"], 5),
                              "use_shadow": L["use_shadow"], "notes": L["notes"]})
    rep["lamp_flux_w"] = round(lamp_flux, 3)
    rep["lost"] += ["lights: the attenuation radius' fade, rect barn doors, IES, per-light indirect / specular scales"]

    # world
    sk = sky_row(lj.get("sky"), k)
    w = bpy.data.worlds.new("webship_sky")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    wo = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs["Background"], wo.inputs["Surface"])
    if sk:
        hdr = os.path.join(three, sk["hdri"])
        dst = os.path.join(out_dir, os.path.basename(hdr))
        if os.path.abspath(hdr) != os.path.abspath(dst):
            import shutil
            shutil.copyfile(hdr, dst)
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(dst)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.vector_type = "POINT"
        mp.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(sk["turn_deg"]))
        nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        bg.inputs["Strength"].default_value = sk["strength"]
        rep["world"] = dict(sk, file=dst)
        rep["lost"].append("sky: Unreal's sky light 'lower hemisphere is black' (Cycles lights with the whole image)")
    else:
        bg.inputs["Strength"].default_value = 0.0
        rep["world"] = {"kind": "black"}

    # cameras
    start = None
    try:
        with open(os.path.join(three, "collision.json"), encoding="utf-8-sig") as f:
            start = json.load(f).get("start")
    except OSError:
        pass
    try:
        with open(os.path.join(three, "tour.json"), encoding="utf-8-sig") as f:
            tour = json.load(f)
    except OSError:
        tour = None
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 1280, 720, 100
    for c in tour_cameras(tour, start):
        cd = bpy.data.cameras.new(c["name"])
        cd.sensor_fit = "HORIZONTAL"
        cd.angle = math.radians(c["hfov_deg"])
        cd.clip_start = 0.05
        cd.clip_end = 2000.0
        ob = bpy.data.objects.new(c["name"], cd)
        scene.collection.objects.link(ob)
        if ob.name != c["name"]:
            rep["warnings"].append("camera %s is named %s (the name was taken)" % (c["name"], ob.name))
        ob.location = c["location"]
        ob.rotation_euler = Vector(c["direction"]).to_track_quat("-Z", "Y").to_euler()
        rep["cameras"].append(c)
        if scene.camera is None or c["name"] == "start":
            scene.camera = ob

    # look + render
    x = a["viewer_exposure"] or viewer_exposure_of(three)
    vs = scene.view_settings
    vs.view_transform = a["view_transform"]
    vs.look = "None"
    vs.exposure = a["exposure"] if a["exposure"] is not None else aces_exposure(x or 1.0, k)
    rep["look"] = {"view_transform": vs.view_transform, "exposure": round(vs.exposure, 4), "viewer_exposure": x,
                   "rule": "log2(viewer exposure x per_watt / 0.6)" if a["exposure"] is None else "given"}
    cy = scene.cycles
    scene.render.engine = "CYCLES"
    cy.samples = a["samples"]
    cy.use_denoising = True
    cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces = 16, 8, 8
    cy.transmission_bounces, cy.transparent_max_bounces = 16, 32

    # variants: the Unreal scene's groups and grabbables into the add-on's Variants section (map_variants)
    rep["variants"] = write_variants(scene, variants_source(three, a["variants"]))

    # textures out of the .blend, next to it (the export's USD writer copies files)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    try:
        bpy.ops.file.unpack_all(method="WRITE_LOCAL")
    except RuntimeError as e:
        rep["warnings"].append("unpack: %s" % e)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    rep["counts"] = {"meshes": len(meshes), "materials": len(bpy.data.materials), "images": len(bpy.data.images),
                     "lights": len([l for l in rep["lights"] if "type" in l]), "cameras": len(rep["cameras"])}
    with open(os.path.splitext(out_blend)[0] + "_from_webship.json", "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    va = rep["variants"]
    print("WEBSHIP_FROM_WEBSHIP PASS %d meshes, %d glass, %d emissive, %d lights, %d cameras, sky %s, exposure %.3f, "
          "variants %s -> %s" % (
              rep["counts"]["meshes"], len(rep["glass"]), len(rep["emissive"]), rep["counts"]["lights"], len(rep["cameras"]),
              "yes" if sk else "none", vs.exposure,
              ("%d groups, %d grabbable, %d options missing" % (len(va["groups"]), va["grabbable"], len(va["missing_options"]))
               if va.get("source") else "none"), out_blend))
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except SystemExit as e:
        print(e)
        rc = 1
    except Exception as e:                      # one line for the caller, the traceback above it
        import traceback
        traceback.print_exc()
        print("WEBSHIP_FROM_WEBSHIP FAIL %r" % e)
        rc = 1
    sys.exit(rc)
