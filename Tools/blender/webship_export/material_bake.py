"""WebShip Blender export: bake non-Principled materials to plain PBR textures (BD3).

The USD exporter's preview surface (UsdPreviewSurface) understands a Principled BSDF fed by
image textures, and nothing else: a Diffuse / Glossy / Mix-shader material with dirt masks,
vertex-colour layers or procedural noise loses its layering and Unreal shows the base
texture alone (the Classroom's "patchy walls").  This module bakes every material that is
not already Principled-compatible to a texture set (base colour, roughness, metallic,
normal, emission, opacity), builds a Principled DUPLICATE wired to those textures and
swaps it in on the exported objects.  `exporter.export()` calls `bake_materials()` right
before the USD export and runs the undo list in its `finally`: the user's materials, meshes,
objects and collections are back as they were and the .blend is never written.

How a material is read (no Cycles passes: they weight colours by closure weights, so a
coat of 10 % gloss darkens the base colour by 10 %): the closure tree from the Material
Output is rewritten, on a copy, into one plain value per channel and each channel is baked
through an Emission shader (bake type EMIT: exact, one sample, no lighting):
  - Diffuse / Translucent / SSS / Sheen / Toon: base = Color, roughness 1, metallic 0;
  - Glossy (Anisotropic): base = Color, roughness = Roughness, metallic by the colour's
    brightness (see "Metallic" below); Metallic BSDF (4.3+): base = Base Color, metallic 1;
  - Glass / Refraction: base = Color, roughness, metallic 0, opacity GLASS_OPACITY (a
    see-through tint: the preview surface has no transmission; listed as glass);
  - Principled: its own inputs; Emission: emission = Color x Strength (base black);
  - Transparent: opacity 0;
  - Mix / Add shader: channels mixed by the factor, with three layering rules that make
    the old "coat" idiom come out right:
      * diffuse-ish side + a side that is only Glossy -> a dielectric coat: base, metallic
        and opacity from the diffuse side, roughness from the glossy side;
      * a side that is only Transparent -> it only lowers the opacity;
      * a side that is only Emission -> it only adds emission;
  - node groups: copied, and rewritten inside the copy (nested groups too).
Metallic: Cycles has no metallic pass, so a Glossy closure is judged by its colour, which is
its reflectance at normal incidence (F0).  Dielectrics reflect 2-8 % (water 0.02, glass and
plastics 0.04-0.05, the densest paints and plastics 0.06-0.08; diamond's 0.17 is the lone
outlier), real metals 50 % and more.  Artists' metals go darker than physics: the Classroom's
dirty steels (dustbin bottom, coat stand, teacher's desk) are a texture of mean luminance
0.24 whose darkest texels reach 0.11, while its glossy black plastics are 0.003-0.023.  So
metallic = smoothstep(METAL_LUM_LO, METAL_LUM_HI, linear Rec.709 luminance of the colour),
0.08 -> 0.12, per texel when the colour is a texture: everything up to the densest real
dielectric stays one (metallic 0, base = the glossy colour, its roughness), everything an
artist paints as a metal, even a dark dirty one, is one, and the soft step keeps a textured
colour from aliasing at the boundary.  (A 0.25-0.35 step, the first candidate, cut those
dark steels into 68 % plastic speckles.)  Normals are baked with
Cycles' NORMAL bake (tangent space) on the untouched copy: bump nodes and bump-mode
displacement are in it.

Where a material is baked (per MATERIAL when possible, so instances share one set):
  - "uv" mode: the material only depends on its UV coordinates (image textures, mapping,
    colour maths, Object Index): it is baked ONCE on a temporary unit quad covering UV
    0..1, sized to the material's metres-per-UV-unit (so bump strength matches), and the
    exported meshes keep their own UVs.  Valid when the material is periodic in UV (images
    on REPEAT, integer mapping scales, no UV-driven procedurals) or when every user's UVs
    stay inside 0..1.  Object Index (Object Info) makes one variant per pass index.
  - "mesh" mode: the material depends on the mesh (vertex colours / attributes, Generated
    or Object coordinates, procedural textures on their default coordinates, Geometry,
    box projection, ...) or tiles a non-periodic pattern past UV 0..1: each mesh using it
    gets a new non-overlapping UV map (smart project, on a local COPY of the mesh) and ALL
    its material slots are baked into one texture atlas; the copy keeps only that UV map,
    so it is the one exported as `st`.  Meshes shared by many objects / instances are
    baked once.
Per-object variation (Object Info Random / Location / Color / Alpha, Attribute of type Object
or Instancer): every exported use of the material is sampled (Random exactly as Cycles computes
it: the depsgraph's random_id for an instance, the hash of the object name otherwise), and the
uses are grouped into at most `variants` (default 4) groups per POOL, by k-means on the values
(each group takes the values of its most central member, so every variant is a real one).  A
pool is either one instanced collection (its instance empties are grouped together, and each
group gets its own local copy of the collection: at most `variants` prototypes in the USD) or
the directly placed objects using the same varying materials (each object gets object-level
slot overrides).  Each distinct set of values is baked once (uv or atlas mode alike), with the
variation outputs replaced by constants on the bake copy.  `variants` 1 = one set from the
most central use.

Resolution: texels per metre (uv mode 512, atlas 256 by default) times the world size,
capped by the largest source image of the material (uv mode), power of two in 256..2048.
A channel that comes out uniform is written as a constant, not as a texture.  An atlas
whose channels are ALL uniform is not used: the mesh keeps its own UVs, with a constant
material.  An atlas copy drops its colour attributes (baked in, no need for them in the USD).

Files: the baked PNGs are written straight into `textures/`, the folder the USD exporter
copies textures to, so it finds each one already in place and references it there: every
baked image exists once.  Two bakes that come out byte-identical (a variant's normal map,
two materials sharing one texture) are folded into one file.

Cache: every texture set is keyed on a hash of the material node tree (groups, images,
ramps, curves), the resolution, the mode and, for atlases, the mesh; the PNGs carry the
key in their name, so re-exporting into the same folder (or with `cache_dir`) skips the
bake when nothing changed.
"""
import hashlib
import json
import math
import os
import re
import shutil
import time

import bpy

try:
    import numpy as np
except Exception:  # Blender always ships numpy; the guard keeps the import error readable
    np = None

BAKE_VERSION = 10                       # part of every cache key: bump it when the rewrite rules change (5: Add Shader opacity, 6: Add Transparent, 7: its tint,
                                        # 8: atlases read the mesh's own UVs, view-dependent inputs frozen, UV attributes, mixed slots,
                                        # 9: a metal-strength gloss mix, strong_coat, 10: a mixed mesh's atlas lays out only its own faces)
# Texture Coordinate outputs that depend on the view, not the surface: no texture space can hold them (an artist's
# camera-space noise for colour variation, Poly Haven's jacaranda / island tree leaves).  Not a reason for an atlas: the
# part of the tree that reads only them is replaced by its mean over a span of camera-space points (_freeze_view).
VIEW_DEP_OUTPUTS = {"Camera", "Window", "Reflection"}
ATLAS_MIN_COVER = 0.35                  # a smart-project atlas using less of its square (a long ribbon: a hedge) is
ATLAS_REPACK_MAX_FACES = 20000          # laid out again by Lightmap Pack (a face an island), up to this many faces
GLASS_OPACITY = 0.2                     # glass has no preview-surface equivalent: a see-through tint
BAKED_DIR = "textures"                  # relative to the USD (= the exporter's own textures folder)
UV_ATLAS = "WSBake"
DEFAULTS = {
    "enabled": True,
    "density_uv": 512.0,        # texels per metre, uv mode
    "density_atlas": 256.0,     # texels per metre, mesh (atlas) mode
    "min_res": 256,
    "max_res": 2048,
    "margin": 16,
    "samples": 1,
    "cache_dir": None,          # extra cache folder (the output folder is always one)
    "device": "AUTO",           # AUTO (GPU when there is one) | GPU | CPU
    "variants": 4,              # most variants per pool for per-object variation (1 = one set)
}
METAL_LUM_LO, METAL_LUM_HI = 0.08, 0.12  # glossy colour luminance -> metallic 0 .. 1 (smoothstep)
LUMA = (0.2126, 0.7152, 0.0722)          # linear Rec.709

CHANNELS = ("base_color", "roughness", "metallic", "emission", "opacity")
COLOR_CHANNELS = ("base_color", "emission")
CHANNEL_DEFAULTS = {"base_color": (0.0, 0.0, 0.0), "roughness": 1.0, "metallic": 0.0,
                    "emission": (0.0, 0.0, 0.0), "opacity": 1.0}

DIFFUSE_LIKE = {"BSDF_DIFFUSE", "BSDF_TRANSLUCENT", "SUBSURFACE_SCATTERING", "BSDF_TOON", "BSDF_SHEEN",
                "BSDF_VELVET", "BSDF_HAIR", "BSDF_HAIR_PRINCIPLED", "BSDF_RAY_PORTAL"}
GLOSSY_LIKE = {"BSDF_GLOSSY", "BSDF_ANISOTROPIC"}
GLASS_LIKE = {"BSDF_GLASS", "BSDF_REFRACTION"}
SURFACE_KINDS = {"diffuse", "glossy", "metal", "glass"}

# Object Info outputs that differ per object / instance -> the `vary` key of classify().
OBJECT_INFO_VARY = {"Random": "random", "Location": "location", "Color": "color", "Alpha": "alpha"}

# Nodes whose output depends on the mesh / object, not only on the UV coordinates.
MESH_DEP_NODES = {"NEW_GEOMETRY": "geometry", "VERTEX_COLOR": "vertex colour", "AMBIENT_OCCLUSION": "AO",
                  "BEVEL": "bevel", "WIREFRAME": "wireframe", "TANGENT": "tangent",
                  "PARTICLE_INFO": "particle info", "POINT_INFO": "point info", "TEX_POINTDENSITY":
                  "point density", "HAIR_INFO": "hair info", "CURVES_INFO": "curves info",
                  "UVALONGSTROKE": "stroke", "VECT_TRANSFORM": "vector transform", "TEX_SKY": "sky",
                  "TEX_ENVIRONMENT": "environment"}
PROCEDURAL_TEX = {"TEX_NOISE", "TEX_VORONOI", "TEX_WAVE", "TEX_MUSGRAVE", "TEX_MAGIC", "TEX_GRADIENT",
                  "TEX_BRICK", "TEX_CHECKER", "TEX_WHITE_NOISE", "TEX_GABOR"}
# What a Principled material may carry and still go through the USD preview surface as is.
PRINCIPLED_OK = {"BSDF_PRINCIPLED", "TEX_IMAGE", "NORMAL_MAP", "UVMAP", "REROUTE", "OUTPUT_MATERIAL"}

_UI_PROPS = {"rna_type", "name", "label", "location", "location_absolute", "width", "height", "dimensions",
             "select", "show_options", "show_preview", "hide", "show_texture", "color", "use_custom_color",
             "parent", "inputs", "outputs", "internal_links", "bl_idname", "bl_label", "bl_description",
             "bl_icon", "bl_static_type", "bl_width_default", "bl_width_min", "bl_width_max",
             "bl_height_default", "bl_height_min", "bl_height_max", "type", "warning_propagation",
             "color_tag", "is_active_output", "image_user", "texture_mapping", "color_mapping"}


class Unsupported(Exception):
    pass


# =========================================================================== classification

def _active_output(nt):
    best = None
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL" and n.target in ("ALL", "CYCLES"):
            if n.is_active_output:
                return n
            best = best or n
    return best


def _src(sock):
    """The live upstream socket of an input (reroutes and muted links skipped), or None."""
    hops = 0
    while sock is not None and sock.is_linked and hops < 64:
        link = sock.links[0]
        if link.is_muted:
            return None
        fs = link.from_socket
        if fs.node.type == "REROUTE":
            sock = fs.node.inputs[0]
            hops += 1
            continue
        return fs
    return None


def _upstream_nodes(nt, sockets, seen=None):
    """Every node feeding `sockets` (recursing into groups: yields (tree, node))."""
    seen = seen if seen is not None else set()
    stack = list(sockets)
    while stack:
        s = stack.pop()
        if not s.is_linked:
            continue
        for link in s.links:
            n = link.from_node
            key = (nt.as_pointer(), n.as_pointer())
            if key in seen:
                continue
            seen.add(key)
            yield nt, n
            stack.extend(i for i in n.inputs)
            if n.type == "GROUP" and n.node_tree is not None:
                inner = [x for x in n.node_tree.nodes if x.type == "GROUP_OUTPUT"]
                yield from _upstream_nodes(n.node_tree, [i for o in inner for i in o.inputs], seen)


def _vector_chain_periodic(nt, sock, reasons):
    """True when the vector reaching an image texture is UV(+integer mapping): the result
    repeats every UV unit."""
    s = _src(sock)
    hops = 0
    while s is not None and hops < 16:
        n = s.node
        if n.type == "TEX_COORD":
            return s.name == "UV"
        if n.type == "UVMAP":
            return True
        if n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY" and s.name == "Vector":
            return True                 # a UV map read by name (pine_sapling_small): bake_materials checks it is one
        if n.type == "MAPPING":
            if n.vector_type not in ("POINT", "TEXTURE"):
                return False
            loc, rot, scl = (n.inputs.get("Location"), n.inputs.get("Rotation"), n.inputs.get("Scale"))
            for i in (loc, rot, scl):
                if i is not None and i.is_linked:
                    reasons.append("mapping input linked")
                    return False
            if scl is not None:
                sx, sy = scl.default_value[0], scl.default_value[1]
                if abs(sx - round(sx)) > 1e-3 or abs(sy - round(sy)) > 1e-3:
                    reasons.append("mapping scale %.3g x %.3g" % (sx, sy))
                    return False
            if rot is not None:
                rx, ry, rz = rot.default_value
                q = rz / (math.pi / 2)
                if abs(rx) > 1e-4 or abs(ry) > 1e-4 or abs(q - round(q)) > 1e-3:
                    return False
            s = _src(n.inputs[0])
            if s is None:
                return False
            hops += 1
            continue
        if n.type == "GROUP_INPUT":
            return False
        return False
    return s is None  # unlinked: the active render UV map


def classify(mat):
    """{'kind': principled|bake|fallback, 'mesh_dep': [...], 'periodic': bool,
       'index_variants': bool, 'random': bool, 'vary': [...], 'uv_names': [...], 'reason': str,
       'max_image': int, 'has_normal': bool}
    `vary`: the per-object inputs the material reads (random, location, color, alpha,
    attr:OBJECT:<name>, attr:INSTANCER:<name>): its uses are sampled and grouped into variants."""
    out = {"kind": "bake", "mesh_dep": [], "periodic": True, "index_variants": False, "random": False,
           "vary": [], "uv_names": [], "reason": "", "max_image": 0, "has_normal": False, "notes": [],
           "geom_attrs": [], "view_dep": []}
    vary = set()
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        out.update(kind="fallback", reason="no node tree")
        return out
    nt = mat.node_tree
    outn = _active_output(nt)
    if outn is None:
        out.update(kind="fallback", reason="no material output")
        return out
    surf = outn.inputs.get("Surface")
    if _src(surf) is None:
        out.update(kind="fallback", reason="volume-only or empty surface" if _src(outn.inputs.get("Volume"))
                   else "surface not connected")
        return out
    disp = outn.inputs.get("Displacement")
    roots = [surf] + ([disp] if disp is not None and disp.is_linked else [])
    nodes = list(_upstream_nodes(nt, roots))

    # Principled-compatible: a Principled straight into the output, image textures / normal map only
    s = _src(surf)
    if s.node.type == "BSDF_PRINCIPLED" and not (disp is not None and disp.is_linked):
        if all(n.type in PRINCIPLED_OK or (n.type == "TEX_COORD") for _, n in nodes):
            tc_ok = all(all(o.name == "UV" for o in n.outputs if o.is_linked)
                        for _, n in nodes if n.type == "TEX_COORD")
            img_ok = all(n.projection == "FLAT" for _, n in nodes if n.type == "TEX_IMAGE")
            if tc_ok and img_ok:
                out["kind"] = "principled"
                return out

    reasons = []
    for tree, n in nodes:
        t = n.type
        if t in MESH_DEP_NODES:
            reasons.append(MESH_DEP_NODES[t])
        elif t == "ATTRIBUTE":
            if n.attribute_type == "GEOMETRY":
                reasons.append("attribute %s" % n.attribute_name)
                if n.attribute_name and n.attribute_name not in out["geom_attrs"]:
                    out["geom_attrs"].append(n.attribute_name)    # a UV map by name? bake_materials decides
            elif n.attribute_type in ("OBJECT", "INSTANCER"):
                if any(o.is_linked for o in n.outputs):
                    out["random"] = True
                    vary.add("attr:%s:%s" % (n.attribute_type, n.attribute_name))
            else:                               # VIEW_LAYER: one value for the whole render
                out["notes"].append("%s attribute %s read in the bake scene" % (n.attribute_type.lower(),
                                                                                 n.attribute_name))
        elif t == "TEX_COORD":
            for o in n.outputs:
                if o.is_linked and o.name in VIEW_DEP_OUTPUTS:
                    if o.name not in out["view_dep"]:
                        out["view_dep"].append(o.name)      # frozen to its mean on the bake copy (_freeze_view)
                elif o.is_linked and o.name != "UV":
                    reasons.append("%s coordinates" % o.name.lower())
        elif t == "OBJECT_INFO":
            for o in n.outputs:
                if not o.is_linked:
                    continue
                if o.name == "Object Index":
                    out["index_variants"] = True
                elif o.name in OBJECT_INFO_VARY:
                    out["random"] = True
                    vary.add(OBJECT_INFO_VARY[o.name])
                elif o.name == "Material Index":
                    out["notes"].append("Object Info Material Index read on the bake object")
        elif t in PROCEDURAL_TEX:
            vec = n.inputs.get("Vector")
            if vec is None or _src(vec) is None:
                reasons.append("%s on generated coordinates" % t.lower())
            else:
                out["periodic"] = False
        elif t == "TEX_IMAGE":
            if n.projection != "FLAT":
                reasons.append("image %s projection" % n.projection.lower())
            elif not _vector_chain_periodic(tree, n.inputs["Vector"], out["notes"]) or n.extension != "REPEAT":
                out["periodic"] = False
            if n.image is not None:
                out["max_image"] = max(out["max_image"], int(max(n.image.size[:] or (0,))))
        elif t == "UVMAP":
            if n.uv_map and n.uv_map not in out["uv_names"]:
                out["uv_names"].append(n.uv_map)
        elif t == "NORMAL_MAP":
            out["has_normal"] = True
            if n.space != "TANGENT":
                reasons.append("normal map in %s space" % n.space.lower())
            elif n.uv_map and n.uv_map not in out["uv_names"]:
                out["uv_names"].append(n.uv_map)
        elif t == "BSDF_TRANSPARENT" or (t == "BSDF_PRINCIPLED" and n.inputs.get("Alpha") is not None
                                          and n.inputs["Alpha"].is_linked):
            out["cutout"] = True                 # its opacity is a map: a leaf's silhouette (uv mode keeps the source size)
        elif t in ("BUMP", "DISPLACEMENT", "VECTOR_DISPLACEMENT"):
            out["has_normal"] = True
        elif t in ("VOLUME_ABSORPTION", "VOLUME_SCATTER", "PRINCIPLED_VOLUME", "VOLUME_COEFFICIENTS"):
            pass
        elif t == "SCRIPT":
            reasons.append("OSL script")
    if disp is not None and disp.is_linked:
        out["has_normal"] = True
        if getattr(mat, "displacement_method", "BUMP") != "BUMP":
            out["notes"].append("true displacement baked as a normal map")
    out["mesh_dep"] = sorted(set(reasons))
    out["vary"] = sorted(vary)
    return out


# =========================================================================== the closure rewrite

def luminance(rgb):
    return sum(float(rgb[i]) * LUMA[i] for i in range(3))


def metallic_from_color(rgb):
    """A Glossy closure's metallic from its colour: smoothstep over the linear luminance,
    0 up to METAL_LUM_LO (dielectrics: F0 0.02-0.08), 1 from METAL_LUM_HI (metals, dark dirty ones included)."""
    t = (luminance(rgb) - METAL_LUM_LO) / (METAL_LUM_HI - METAL_LUM_LO)
    t = max(0.0, min(1.0, t))
    return round(t * t * (3.0 - 2.0 * t), 6)


STRONG_COAT = 0.25                       # a gloss mix mirroring this much at normal incidence is not a coat (below)


def strong_coat(w, diffuse_rgb, glossy_rgb):
    """A Mix(diffuse, Glossy) with a CONSTANT glossy weight `w` and constant colours whose reflectance w x lum(glossy)
    is STRONG_COAT or more (three times the densest dielectric's F0; the coat idiom mixes 5-15 % of a white gloss):
    not a dielectric coat but a partly metallic surface. The coat
    rule (base and metallic from the diffuse side) gave the Pavilion's black_glossy (Mix 0.5 of a black Diffuse and a
    0.8 Glossy: 40 % reflectance at every angle in Cycles) a black dielectric, F0 0.04: its roof fascia read black
    where Cycles shows the sky in it. Returns (base rgb, metallic) of the Principled that keeps both the diffuse albedo
    (1 - metallic) x base = (1 - w) x diffuse and the reflectance metallic x base = w x glossy (by luminance), or None
    (a real coat: keep the coat rule). Pure."""
    w = max(0.0, min(1.0, float(w)))
    if w * luminance(glossy_rgb) < STRONG_COAT:
        return None
    base = tuple((1.0 - w) * float(diffuse_rgb[i]) + w * float(glossy_rgb[i]) for i in range(3))
    lb = luminance(base)
    if lb <= 0.0:
        return None
    return base, round(min(1.0, w * luminance(glossy_rgb) / lb), 6)


class _Rewriter:
    """Rewrites a closure tree, in a COPY of the material, into per-channel values.
    A value is ('c', const) or ('s', socket)."""

    def __init__(self, nt, made_trees):
        self.nt = nt
        self.made_trees = made_trees      # node groups copied (removed by the caller)
        self.group_copies = {}

    # ---- value helpers (all in tree `nt`)
    @staticmethod
    def _sock_by_id(coll, ident):
        for s in coll:
            if s.identifier == ident:
                return s
        return None

    def read(self, nt, node, name, color):
        sock = node.inputs.get(name)
        if sock is None:
            return ("c", (0.0, 0.0, 0.0) if color else 0.0)
        fs = _src(sock)
        if fs is not None:
            return ("s", fs)
        v = sock.default_value
        if color:
            try:
                return ("c", tuple(float(x) for x in v[:3]))
            except TypeError:
                return ("c", (float(v),) * 3)
        try:
            return ("c", float(v))
        except TypeError:
            return ("c", float(sum(v[:3]) / 3.0))

    def lerp(self, nt, fac, a, b, color):
        if a == b:
            return a
        if fac[0] == "c":
            f = max(0.0, min(1.0, fac[1]))
            if f <= 0.0:
                return a
            if f >= 1.0:
                return b
            if a[0] == "c" and b[0] == "c":
                if color:
                    return ("c", tuple(a[1][i] * (1 - f) + b[1][i] * f for i in range(3)))
                return ("c", a[1] * (1 - f) + b[1] * f)
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA" if color else "FLOAT"
        n.blend_type = "MIX"
        n.clamp_factor = True
        ins = {s.identifier: s for s in n.inputs}
        self.put(nt, ins["Factor_Float"], fac, False)
        self.put(nt, ins["A_Color" if color else "A_Float"], a, color)
        self.put(nt, ins["B_Color" if color else "B_Float"], b, color)
        outs = {s.identifier: s for s in n.outputs}
        return ("s", outs["Result_Color" if color else "Result_Float"])

    def add(self, nt, a, b):
        if a[0] == "c" and b[0] == "c":
            return ("c", tuple(a[1][i] + b[1][i] for i in range(3)))
        if a[0] == "c" and not any(a[1]):
            return b
        if b[0] == "c" and not any(b[1]):
            return a
        n = nt.nodes.new("ShaderNodeVectorMath")
        n.operation = "ADD"
        self.put(nt, n.inputs[0], a, True)
        self.put(nt, n.inputs[1], b, True)
        return ("s", n.outputs[0])

    def scale(self, nt, col, s):
        if col[0] == "c" and s[0] == "c":
            return ("c", tuple(c * s[1] for c in col[1]))
        n = nt.nodes.new("ShaderNodeVectorMath")
        n.operation = "SCALE"
        self.put(nt, n.inputs[0], col, True)
        sc = self._sock_by_id(n.inputs, "Scale") or n.inputs[3]
        self.put(nt, sc, s, False)
        return ("s", n.outputs[0])

    def put(self, nt, sock, val, color):
        if val[0] == "s":
            nt.links.new(val[1], sock)
            return
        v = val[1]
        dv = sock.default_value
        try:
            n = len(dv)
        except TypeError:
            n = 0
        if n:                                   # colour (4, alpha 1) or vector (3)
            vals = list(v) if isinstance(v, tuple) else [v] * 3
            sock.default_value = (vals + [1.0] * 4)[:n]
        else:
            sock.default_value = (sum(v) / 3.0) if isinstance(v, tuple) else v

    def metallic_of(self, nt, col):
        """Metallic of a Glossy closure from its colour (F0): see METAL_LUM_LO / _HI."""
        if col[0] == "c":
            return ("c", metallic_from_color(col[1]))
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(col[1], bw.inputs[0])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.data_type = "FLOAT"
        mr.interpolation_type = "SMOOTHSTEP"
        mr.clamp = True
        ins = {}
        for x in mr.inputs:                     # the FLOAT sockets come first (names repeat for VECTOR)
            if x.type == "VALUE" and x.name not in ins:
                ins[x.name] = x
        nt.links.new(bw.outputs[0], ins["Value"])
        ins["From Min"].default_value = METAL_LUM_LO
        ins["From Max"].default_value = METAL_LUM_HI
        ins["To Min"].default_value = 0.0
        ins["To Max"].default_value = 1.0
        out = [x for x in mr.outputs if x.type == "VALUE"][0]
        return ("s", out)

    # ---- closures
    def empty(self):
        return {"kinds": set(), "base_color": ("c", (0.0, 0.0, 0.0)), "roughness": ("c", 1.0),
                "metallic": ("c", 0.0), "emission": ("c", (0.0, 0.0, 0.0)), "opacity": ("c", 1.0),
                "glass": False}

    def closure_of_input(self, nt, sock, depth=0):
        fs = _src(sock)
        if fs is None:
            return self.empty()
        return self.closure(nt, fs, depth + 1)

    def closure(self, nt, fs, depth):
        if depth > 64:
            raise Unsupported("closure tree too deep")
        n = fs.node
        t = n.type
        if n.mute:
            for il in n.internal_links:
                if il.to_socket == fs:
                    return self.closure_of_input(nt, il.from_socket, depth)
            return self.empty()
        c = self.empty()
        if t == "GROUP":
            return self.group(nt, n, fs, depth)
        if t in DIFFUSE_LIKE:
            c["kinds"] = {"diffuse"}
            c["base_color"] = self.read(nt, n, "Color", True)
            return c
        if t in GLOSSY_LIKE:
            c["kinds"] = {"glossy"}
            c["base_color"] = self.read(nt, n, "Color", True)
            c["roughness"] = self.read(nt, n, "Roughness", False)
            c["metallic"] = self.metallic_of(nt, c["base_color"])
            return c
        if t == "BSDF_METALLIC":                 # Blender 4.3+: a metal by definition
            c["kinds"] = {"metal"}
            c["base_color"] = self.read(nt, n, "Base Color", True)
            c["roughness"] = self.read(nt, n, "Roughness", False)
            c["metallic"] = ("c", 1.0)
            return c
        if t in GLASS_LIKE:
            c["kinds"] = {"glass"}
            c["glass"] = True
            c["base_color"] = self.read(nt, n, "Color", True)
            c["roughness"] = self.read(nt, n, "Roughness", False)
            c["opacity"] = ("c", GLASS_OPACITY)
            return c
        if t == "BSDF_PRINCIPLED":
            c["kinds"] = {"diffuse"}
            c["base_color"] = self.read(nt, n, "Base Color", True)
            c["roughness"] = self.read(nt, n, "Roughness", False)
            c["metallic"] = self.read(nt, n, "Metallic", False)
            c["opacity"] = self.read(nt, n, "Alpha", False)
            ec = self.read(nt, n, "Emission Color", True)
            es = self.read(nt, n, "Emission Strength", False)
            c["emission"] = ("c", (0.0, 0.0, 0.0)) if es == ("c", 0.0) else self.scale(nt, ec, es)
            tw = n.inputs.get("Transmission Weight")
            if tw is not None and (tw.is_linked or tw.default_value > 0.5):
                c["glass"] = True
                if not tw.is_linked and c["opacity"][0] == "c":
                    c["opacity"] = ("c", c["opacity"][1] * (1.0 - tw.default_value * (1.0 - GLASS_OPACITY)))
            return c
        if t == "EMISSION":
            c["kinds"] = {"emission"}
            c["emission"] = self.scale(nt, self.read(nt, n, "Color", True), self.read(nt, n, "Strength", False))
            return c
        if t == "BSDF_TRANSPARENT":
            c["kinds"] = {"transparent"}
            c["opacity"] = ("c", 0.0)
            return c
        if t == "HOLDOUT":
            c["kinds"] = {"holdout"}
            return c
        if t in ("MIX_SHADER", "ADD_SHADER"):
            if t == "MIX_SHADER":
                fs0 = _src(n.inputs[0])          # the factor ("Fac" / "Factor" by version)
                fac = ("s", fs0) if fs0 is not None else ("c", float(n.inputs[0].default_value))
                a = self.closure_of_input(nt, n.inputs[1], depth)
                b = self.closure_of_input(nt, n.inputs[2], depth)
                return self.mix(nt, fac, a, b, add=False)
            a = self.closure_of_input(nt, n.inputs[0], depth)
            b = self.closure_of_input(nt, n.inputs[1], depth)
            return self.mix(nt, ("c", 0.5), a, b, add=True)
        raise Unsupported("shader node %s (%s)" % (n.name, t))

    def mix(self, nt, fac, a, b, add):
        ka, kb = a["kinds"], b["kinds"]
        out = {"kinds": ka | kb, "glass": a["glass"] or b["glass"]}
        L = lambda ch, x, y: self.lerp(nt, fac, x[ch], y[ch], ch in COLOR_CHANNELS)
        emission = self.add(nt, a["emission"], b["emission"]) if add else L("emission", a, b)

        def take(src):
            # `src` keeps base / roughness / metallic / opacity; emission is always mixed
            for ch in ("base_color", "roughness", "metallic", "opacity"):
                out[ch] = src[ch]
            out["emission"] = emission

        for d, g, wg in ((a, b, "b"), (b, a, "a")):    # a gloss coat over a diffuse base
            if not ("diffuse" in d["kinds"] and g["kinds"] == {"glossy"}):
                continue
            take(d)
            out["roughness"] = g["roughness"]
            if not add and fac[0] == "c" and d["base_color"][0] == "c" and g["base_color"][0] == "c":
                w = fac[1] if wg == "b" else 1.0 - fac[1]
                sc = strong_coat(w, d["base_color"][1], g["base_color"][1])
                if sc is not None:
                    out["base_color"], out["metallic"] = ("c", sc[0]), ("c", sc[1])
            return out
        if kb == {"transparent"} and ka:                # a cut-out: only the opacity drops
            take(a)
            out["opacity"] = self.lerp(nt, fac, a["opacity"], ("c", 0.0), False) if not add else \
                self.add_transparent(a, out)
            return out
        if ka == {"transparent"} and kb:
            take(b)
            out["opacity"] = self.lerp(nt, fac, ("c", 0.0), b["opacity"], False) if not add else \
                self.add_transparent(b, out)
            return out
        if kb == {"emission"} and (ka & SURFACE_KINDS):  # a glow on a surface
            take(a)
            return out
        if ka == {"emission"} and (kb & SURFACE_KINDS):
            take(b)
            return out
        for ch in ("base_color", "roughness", "metallic"):
            out[ch] = L(ch, a, b)
        # an Add Shader's TRANSPARENCIES add (Cycles: each closure's transparent weight), so its opacity is
        # clamp(op_a + op_b - 1): a cut-out Principled added to an opaque Translucent keeps its cut-outs. A 50 / 50 lerp
        # gave 0.5 op_a + 0.5: Poly Haven's plant group (Add(Principled alpha, Mix(Translucent))) baked its cut texels
        # at 0.5, so no leaf was ever cut and every plant became glass (Pavilion garden)
        out["opacity"] = self.add_opacity(nt, a["opacity"], b["opacity"]) if add else L("opacity", a, b)
        out["emission"] = emission
        return out

    def add_transparent(self, other, out):
        """Add Shader(Transparent, other): full transparency under the other closure. Over a glossy-only side it is the
        classic "fake glass" (reflections over a see-through surface: the Barcelona Pavilion's glass_architectural,
        Mix(Facing, Add(Transparent, Glossy), Glossy)), which bakes as glass at GLASS_OPACITY (WebShip's glass: clear,
        reflective); else the transparencies add (clamp(op + 0 - 1) = 0). Before 2026-12-14 it kept the other side's
        opacity: the pavilion's glazing baked opaque 1.0 and read as black panels in the viewer."""
        kinds = other["kinds"]
        if kinds & {"glossy", "metal"} and not (kinds & {"diffuse", "emission"}):
            out["glass"] = True
            # the glossy colour is the pane's REFLECTANCE (the pavilion's: 0.011, a dielectric's F0), not a tint: what
            # shows through is clear, so the glass tint is white (a dark tint made every pane read near black)
            out["base_color"] = ("c", (1.0, 1.0, 1.0))
            out["metallic"] = ("c", 0.0)
            return ("c", GLASS_OPACITY)
        return ("c", 0.0)

    def add_opacity(self, nt, a, b):
        """The opacity of Add Shader(a, b): clamp(a + b - 1) (transparencies add)."""
        if a[0] == "c" and b[0] == "c":
            return ("c", max(0.0, min(1.0, a[1] + b[1] - 1.0)))
        if b[0] == "c" and b[1] >= 1.0:
            return a
        if a[0] == "c" and a[1] >= 1.0:
            return b
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = "ADD"
        self.put(nt, n.inputs[0], a, False)
        self.put(nt, n.inputs[1], b, False)
        m = nt.nodes.new("ShaderNodeMath")
        m.operation = "SUBTRACT"
        m.use_clamp = True
        nt.links.new(n.outputs[0], m.inputs[0])
        m.inputs[1].default_value = 1.0
        return ("s", m.outputs[0])

    def group(self, nt, node, fs, depth):
        if node.node_tree is None:
            return self.empty()
        g2 = self.group_copies.get(node.as_pointer())
        if g2 is None:
            g2 = node.node_tree.copy()
            g2.name = node.node_tree.name + "__ws_bake"
            self.made_trees.append(g2)
            node.node_tree = g2
            self.group_copies[node.as_pointer()] = g2
        gout = None
        for x in g2.nodes:
            if x.type == "GROUP_OUTPUT" and (gout is None or x.is_active_output):
                gout = x
        if gout is None:
            return self.empty()
        inner_sock = self._sock_by_id(gout.inputs, fs.identifier)
        if inner_sock is None:
            raise Unsupported("group %s: output %s not found" % (g2.name, fs.identifier))
        inner = self.closure_of_input(g2, inner_sock, depth)
        res = {"kinds": inner["kinds"], "glass": inner["glass"]}
        for ch in CHANNELS:
            v = inner[ch]
            if v[0] == "c":
                res[ch] = v
                continue
            item = g2.interface.new_socket("ws_%s_%s" % (ch, fs.identifier), in_out="OUTPUT",
                                           socket_type="NodeSocketColor" if ch in COLOR_CHANNELS
                                           else "NodeSocketFloat")
            g2.links.new(v[1], self._sock_by_id(gout.inputs, item.identifier))
            res[ch] = ("s", self._sock_by_id(node.outputs, item.identifier))
        return res


# =========================================================================== signatures (cache)

def _image_sig(img):
    if img is None:
        return None
    path = bpy.path.abspath(img.filepath, library=img.library) if img.filepath else ""
    st = None
    try:
        if path and os.path.exists(path):
            s = os.stat(path)
            st = (s.st_size, int(s.st_mtime))
    except OSError:
        pass
    return [img.name, os.path.basename(path), list(img.size), img.source, st,
            img.packed_file.size if img.packed_file else None, img.colorspace_settings.name]


def _tree_sig(nt, seen=None):
    seen = seen if seen is not None else set()
    if nt is None or nt.as_pointer() in seen:
        return None
    seen.add(nt.as_pointer())
    nodes = []
    for n in sorted(nt.nodes, key=lambda x: x.name):
        d = {"t": n.bl_idname, "n": n.name, "mute": n.mute}
        for p in n.bl_rna.properties:
            pid = p.identifier
            if pid in _UI_PROPS or pid.startswith("bl_"):
                continue
            try:
                v = getattr(n, pid)
            except Exception:
                continue
            if p.type in ("BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"):
                try:
                    v = list(v) if p.type != "STRING" and hasattr(v, "__len__") and not isinstance(v, str) else v
                except TypeError:
                    pass
                if isinstance(v, set):
                    v = sorted(v)
                d[pid] = v
            elif p.type == "POINTER":
                if pid == "image":
                    d[pid] = _image_sig(v)
                elif pid == "node_tree":
                    d[pid] = _tree_sig(v, seen)
                elif pid == "color_ramp" and v is not None:
                    d[pid] = [v.interpolation, v.color_mode] + [[e.position] + list(e.color) for e in v.elements]
                elif pid == "mapping" and v is not None and hasattr(v, "curves"):
                    d[pid] = [[list(pt.location) + [pt.handle_type] for pt in c.points] for c in v.curves]
                elif hasattr(v, "name"):
                    d[pid] = getattr(v, "name", None)
        ins = []
        for s in n.inputs:
            if s.is_linked or not hasattr(s, "default_value"):
                continue
            v = s.default_value
            try:
                v = [round(float(x), 6) for x in v]
            except TypeError:
                try:
                    v = round(float(v), 6)
                except (TypeError, ValueError):
                    v = str(v)
            ins.append([s.identifier, v])
        d["in"] = ins
        nodes.append(d)
    links = sorted([l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier,
                    l.is_muted] for l in nt.links)
    return {"nodes": nodes, "links": links}


def _material_sig(mat):
    return {"tree": _tree_sig(mat.node_tree) if mat and mat.node_tree else None,
            "disp": getattr(mat, "displacement_method", None) if mat else None}


def _mesh_sig(ob, me):
    h = hashlib.sha1()
    h.update(("%d %d %d" % (len(me.vertices), len(me.polygons), len(me.loops))).encode())
    if np is not None and len(me.vertices):
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        h.update(co.tobytes())
        mi = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", mi)
        h.update(mi.tobytes())
    h.update(repr([(m.type, m.name, m.show_render) for m in ob.modifiers]).encode())
    h.update(repr([round(x, 4) for x in ob.matrix_world.to_scale()]).encode())
    return h.hexdigest()


def _key(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


# =========================================================================== per-object variation

_M32 = 0xFFFFFFFF


def _rot(x, k):
    return ((x << k) | (x >> (32 - k))) & _M32


def _hash_uint2(kx, ky):
    """Cycles' hash_uint2 (Bob Jenkins' lookup3 final mix), 32-bit."""
    a = b = c = (0xDEADBEEF + (2 << 2) + 13) & _M32
    b = (b + ky) & _M32
    a = (a + kx) & _M32
    c ^= b; c = (c - _rot(b, 14)) & _M32
    a ^= c; a = (a - _rot(c, 11)) & _M32
    b ^= a; b = (b - _rot(a, 25)) & _M32
    c ^= b; c = (c - _rot(b, 16)) & _M32
    a ^= c; a = (a - _rot(c, 4)) & _M32
    b ^= a; b = (b - _rot(a, 14)) & _M32
    c ^= b; c = (c - _rot(b, 24)) & _M32
    return c


def _hash_string(s):
    i = 0
    for ch in s.encode("utf-8"):
        i = (i * 37 + ch) & _M32
    return i


def cycles_random(name=None, random_id=None):
    """Object Info Random as Cycles renders it: an instance's depsgraph random_id, else
    hash_uint2(hash_string(object name), 0); scaled by 1 / 0xFFFFFFFF."""
    rid = (random_id & _M32) if random_id is not None else _hash_uint2(_hash_string(name or ""), 0)
    return rid * (1.0 / _M32)


def _obj_attr(ob, name):
    """An Object / Instancer attribute as Cycles looks it up: an RNA path or a custom
    property of the object, then of its data.  None when it is not found."""
    for src in (ob, getattr(ob, "data", None)):
        if src is None:
            continue
        v = None
        for get in (lambda: src.path_resolve(name), lambda: src[name]):
            try:
                v = get()
                break
            except Exception:
                continue
        if v is None:
            continue
        try:
            return tuple(float(x) for x in v)[:4]
        except TypeError:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return None


def _sample(keys, ob, instancer, random_id, location):
    """{vary key: value} of one use: `ob` the mesh object, `instancer` the collection
    instance empty (None for a directly placed object)."""
    out = {}
    for k in keys:
        if k == "random":
            out[k] = round(cycles_random(ob.name, random_id), 7)
        elif k == "location":
            out[k] = tuple(round(float(x), 5) for x in location)
        elif k == "color":
            out[k] = tuple(round(float(x), 5) for x in ob.color)
        elif k == "alpha":
            out[k] = round(float(ob.color[3]), 5)
        elif k.startswith("attr:"):
            _, typ, name = k.split(":", 2)
            src = instancer if (typ == "INSTANCER" and instancer is not None) else ob
            v = _obj_attr(src, name)
            out[k] = tuple(round(x, 5) for x in v) if isinstance(v, tuple) else (
                round(v, 5) if v is not None else None)
    return out


def _flat(values, keys):
    f = []
    for k in keys:
        v = values.get(k)
        if v is None:
            f.append(0.0)
        elif isinstance(v, tuple):
            f.extend(v)
        else:
            f.append(float(v))
    return f


def cluster(vectors, k):
    """Group `vectors` (lists of floats, same length) into at most `k` groups: identical
    vectors always together; k-means (farthest-first start from the most central one,
    dimensions scaled to their range) when there are more distinct ones than `k`.
    Returns (labels, medoids): medoids[g] = index of the member nearest group g's centre."""
    n = len(vectors)
    if n == 0:
        return [], []
    k = max(1, int(k))
    X = np.asarray(vectors, np.float64).reshape(n, -1)
    uniq, inv = np.unique(X.round(6), axis=0, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    if len(uniq) <= k:
        labels = inv
    else:
        lo, span = X.min(0), X.max(0) - X.min(0)
        span[span < 1e-9] = 1.0
        Z = (X - lo) / span
        U = (uniq - lo) / span
        first = int(np.argmin(((U - Z.mean(0)) ** 2).sum(1)))
        chosen = [first]
        d = ((U - U[first]) ** 2).sum(1)
        while len(chosen) < k:
            nxt = int(np.argmax(d))
            chosen.append(nxt)
            d = np.minimum(d, ((U - U[nxt]) ** 2).sum(1))
        C = U[chosen].copy()
        labels = None
        for _ in range(50):
            new = np.argmin(((Z[:, None, :] - C[None, :, :]) ** 2).sum(2), 1)
            if labels is not None and (new == labels).all():
                break
            labels = new
            for g in range(len(C)):
                if (labels == g).any():
                    C[g] = Z[labels == g].mean(0)
    # dense labels in order of first appearance, medoid per group
    order, dense = {}, []
    for l in labels:
        dense.append(order.setdefault(int(l), len(order)))
    dense = np.asarray(dense)
    lo, span = X.min(0), X.max(0) - X.min(0)
    span[span < 1e-9] = 1.0
    Z = (X - lo) / span
    medoids = []
    for g in range(len(order)):
        idx = np.nonzero(dense == g)[0]
        c = Z[idx].mean(0)
        medoids.append(int(idx[np.argmin(((Z[idx] - c) ** 2).sum(1))]))
    return [int(x) for x in dense], medoids


_VARY_OUT = {"Random": "random", "Location": "location", "Color": "color", "Alpha": "alpha"}


def _const_node(nt, value, want):
    """A node whose first output is the constant `value` shaped for `want` (FLOAT/VECTOR/RGBA)."""
    if want == "RGBA":
        n = nt.nodes.new("ShaderNodeRGB")
        v = list(value) if isinstance(value, tuple) else [value] * 3
        n.outputs[0].default_value = (v + [1.0] * 4)[:4]
    elif want == "VECTOR":
        n = nt.nodes.new("ShaderNodeCombineXYZ")
        v = list(value) if isinstance(value, tuple) else [value] * 3
        for i in range(3):
            n.inputs[i].default_value = (v + [0.0] * 3)[i]
    else:
        n = nt.nodes.new("ShaderNodeValue")
        if isinstance(value, tuple):
            value = sum(value[:3]) / max(1, len(value[:3]))
        n.outputs[0].default_value = float(value)
    return n.outputs[0]


def _relink(nt, out_sock, value, want):
    links = list(out_sock.links)
    if not links:
        return
    src = _const_node(nt, value, want)
    for l in links:
        nt.links.new(src, l.to_socket)


def _tree_varies(nt, seen=None):
    seen = seen if seen is not None else set()
    if nt is None or nt.as_pointer() in seen:
        return False
    seen.add(nt.as_pointer())
    for n in nt.nodes:
        if n.type == "OBJECT_INFO" or (n.type == "ATTRIBUTE" and n.attribute_type in ("OBJECT", "INSTANCER")):
            return True
        if n.type == "GROUP" and _tree_varies(n.node_tree, seen):
            return True
    return False


def substitute(nt, values, made_trees):
    """Replace, in tree `nt` (a bake copy), every per-object input named in `values` by a
    constant.  Node groups that read one are copied first (the originals stay untouched)."""
    for n in list(nt.nodes):
        if n.type == "OBJECT_INFO":
            for o in n.outputs:
                k = _VARY_OUT.get(o.name)
                if k in values and values[k] is not None and o.is_linked:
                    v = values[k]
                    if k == "alpha" or k == "random":
                        _relink(nt, o, float(v), "FLOAT")
                    else:
                        _relink(nt, o, v, "VECTOR" if k == "location" else "RGBA")
        elif n.type == "ATTRIBUTE" and n.attribute_type in ("OBJECT", "INSTANCER"):
            k = "attr:%s:%s" % (n.attribute_type, n.attribute_name)
            v = values.get(k)
            if v is None:
                continue
            t = v if isinstance(v, tuple) else (v, v, v)
            for o in n.outputs:
                if not o.is_linked:
                    continue
                if o.name == "Color":
                    _relink(nt, o, tuple(t[:3]), "RGBA")
                elif o.name == "Vector":
                    _relink(nt, o, tuple(t[:3]), "VECTOR")
                elif o.name == "Fac":
                    _relink(nt, o, float(v) if not isinstance(v, tuple) else sum(t[:3]) / 3.0, "FLOAT")
                elif o.name == "Alpha":
                    _relink(nt, o, float(t[3]) if len(t) > 3 else 1.0, "FLOAT")
        elif n.type == "GROUP" and n.node_tree is not None and _tree_varies(n.node_tree):
            g2 = n.node_tree.copy()
            g2.name = n.node_tree.name + "__ws_var"
            made_trees.append(g2)
            n.node_tree = g2
            substitute(g2, values, made_trees)


# =========================================================================== UVs and view-dependent inputs on a bake copy

def _needs_pin(nt, seen=None):
    """Does tree `nt` (or a group in it) read a UV map without naming it?"""
    seen = seen if seen is not None else set()
    if nt is None or nt.as_pointer() in seen:
        return False
    seen.add(nt.as_pointer())
    for n in nt.nodes:
        if n.type == "TEX_COORD" and n.outputs["UV"].is_linked:
            return True
        if n.type in ("UVMAP", "NORMAL_MAP") and not n.uv_map:
            return True
        if n.type == "TANGENT" and n.direction_type == "UV_MAP" and not n.uv_map:
            return True
        if n.type == "TEX_IMAGE" and not n.inputs["Vector"].is_linked:
            return True
        if n.type == "GROUP" and _needs_pin(n.node_tree, seen):
            return True
    return False


def pin_uv(nt, uv_name, made_trees, depth=0):
    """Mesh (atlas) mode: every reference to "the" UV map (Texture Coordinate UV, a UV Map / Normal Map / Tangent node
    without a name, an image texture without a vector) reads `uv_name`, the mesh's own map.  The atlas being baked into
    is the render-active map while it bakes, so before this an atlas sampled the leaf textures and the UV noise at the
    ATLAS coordinates: the jacaranda's leaves came out as a picture of its leaf texture spread over the atlas (random
    alpha per leaf: translucent glass in Unreal) and the hedges' metre-scale noise as 4 blobs over the whole hedge."""
    for n in list(nt.nodes):
        t = n.type
        if t == "GROUP" and n.node_tree is not None and depth < 16:
            if _needs_pin(n.node_tree):
                g2 = n.node_tree.copy()
                g2.name = n.node_tree.name + "__ws_uv"
                made_trees.append(g2)
                n.node_tree = g2
                pin_uv(g2, uv_name, made_trees, depth + 1)
        elif t == "TEX_COORD":
            o = n.outputs["UV"]
            if o.is_linked:
                um = nt.nodes.new("ShaderNodeUVMap")
                um.uv_map = uv_name
                for l in list(o.links):
                    nt.links.new(um.outputs[0], l.to_socket)
        elif t in ("UVMAP", "NORMAL_MAP") and not n.uv_map:
            n.uv_map = uv_name
        elif t == "TANGENT" and n.direction_type == "UV_MAP" and not n.uv_map:
            n.uv_map = uv_name
        elif t == "TEX_IMAGE" and not n.inputs["Vector"].is_linked:
            um = nt.nodes.new("ShaderNodeUVMap")
            um.uv_map = uv_name
            nt.links.new(um.outputs[0], n.inputs["Vector"])


def _has_view(nt, seen=None):
    seen = seen if seen is not None else set()
    if nt is None or nt.as_pointer() in seen:
        return False
    seen.add(nt.as_pointer())
    for n in nt.nodes:
        if n.type == "TEX_COORD" and any(o.is_linked and o.name in VIEW_DEP_OUTPUTS for o in n.outputs):
            return True
        if n.type == "GROUP" and _has_view(n.node_tree, seen):
            return True
    return False


def view_pure(nt, tc):
    """The nodes of `nt` computed from Texture Coordinate node `tc`'s view-dependent outputs alone (every linked input,
    through reroutes, from those outputs or from another such node): {pointer: node}."""
    pure = {}
    changed = True
    while changed:
        changed = False
        for n in nt.nodes:
            p = n.as_pointer()
            if p in pure or n == tc or n.type in ("GROUP_OUTPUT", "OUTPUT_MATERIAL", "REROUTE", "GROUP_INPUT", "FRAME"):
                continue
            if any(o.type == "SHADER" for o in n.outputs):
                continue                        # a closure is never a value: the part stops before it
            linked = [i for i in n.inputs if i.enabled and i.is_linked]
            if not linked:
                continue
            ok = True
            for i in linked:
                fs = _src(i)
                if fs is None or not ((fs.node == tc and fs.name in VIEW_DEP_OUTPUTS) or fs.node.as_pointer() in pure):
                    ok = False
                    break
            if ok:
                pure[p] = n
                changed = True
    return pure


def view_frontier(nt, tc, pure):
    """The outputs where the view-dependent part meets the rest: [(output socket, [input sockets fed])]."""
    out = []
    srcs = [o for o in tc.outputs if o.name in VIEW_DEP_OUTPUTS and o.is_linked] + \
        [o for n in pure.values() for o in n.outputs if o.is_linked]
    for o in srcs:
        feeds = []
        for l in o.links:
            to = l.to_node
            stack = [l.to_socket]
            while stack:                                    # through reroutes
                s = stack.pop()
                if s.node.type == "REROUTE":
                    for l2 in s.node.outputs[0].links:
                        stack.append(l2.to_socket)
                elif s.node.as_pointer() not in pure:
                    feeds.append(s)
            del to
        if feeds:
            out.append((o, feeds))
    return out


_COPY_SKIP = {"name", "label", "location", "location_absolute", "width", "height", "dimensions", "parent", "select",
              "show_options", "show_preview", "hide", "mute", "show_texture", "color", "use_custom_color",
              "width_hidden", "bl_idname", "bl_label", "bl_description", "bl_icon", "bl_static_type",
              "bl_width_default", "bl_width_min", "bl_width_max", "bl_height_default", "bl_height_min", "bl_height_max",
              "type", "internal_links", "inputs", "outputs", "is_active_output", "warning_propagation"}


def _copy_node(n, t):
    """A copy of node `n` in tree `t`: its properties, colour ramp and input values (not its links)."""
    nn = t.nodes.new(n.bl_idname)
    for p in n.bl_rna.properties:
        k = p.identifier
        if p.is_readonly or k in _COPY_SKIP:
            continue
        try:
            setattr(nn, k, getattr(n, k))
        except Exception:
            pass
    if n.type == "VALTORGB":
        a, b = n.color_ramp, nn.color_ramp
        for k in ("color_mode", "interpolation", "hue_interpolation"):
            try:
                setattr(b, k, getattr(a, k))
            except Exception:
                pass
        while len(b.elements) > 1:
            b.elements.remove(b.elements[-1])
        b.elements[0].position = a.elements[0].position
        b.elements[0].color = a.elements[0].color
        for e in list(a.elements)[1:]:
            ne = b.elements.new(e.position)
            ne.color = e.color
    ids = [s.identifier for s in nn.inputs]
    for s in n.inputs:
        if hasattr(s, "default_value") and s.identifier in ids:
            try:
                nn.inputs[ids.index(s.identifier)].default_value = s.default_value
            except Exception:
                pass
    return nn


def _sock(node, identifier, outputs=True):
    socks = node.outputs if outputs else node.inputs
    for s in socks:
        if s.identifier == identifier:
            return s
    return None


VIEW_SPAN_M = 40.0                       # camera-space points the mean is taken over: x, y in +-20 m ...
VIEW_DEPTH_M = 12.0                      # ... at this distance in front of the camera (-z): a stationary noise's mean


def freeze_view(nt, session, made_trees, notes, depth=0):
    """Replace, in tree `nt` (a bake copy), the part computed from view-dependent coordinates (Camera, Window,
    Reflection) by its MEAN, a constant: such a value changes with the camera and no texture can hold it.  The mean is
    the part rebuilt in a scratch material on Object coordinates spanning camera-space points, baked as emission on a
    quad and averaged (session.mean_of).  A mix by it then keeps the average colour the render shows."""
    for n in list(nt.nodes):
        if n.type == "GROUP" and n.node_tree is not None and depth < 16 and _has_view(n.node_tree):
            g2 = n.node_tree.copy()
            g2.name = n.node_tree.name + "__ws_view"
            made_trees.append(g2)
            n.node_tree = g2
            freeze_view(g2, session, made_trees, notes, depth + 1)
    for tc in [n for n in nt.nodes if n.type == "TEX_COORD"]:
        if not any(o.is_linked and o.name in VIEW_DEP_OUTPUTS for o in tc.outputs):
            continue
        pure = view_pure(nt, tc)
        for o, feeds in view_frontier(nt, tc, pure):
            v = session.mean_of(nt, tc, pure, o)
            want = "RGBA" if o.type == "RGBA" else "VECTOR" if o.type == "VECTOR" else "FLOAT"
            src = _const_node(nt, tuple(v[:3]) if want != "FLOAT" else float(sum(v[:3]) / 3.0), want)
            for s in feeds:
                nt.links.new(src, s)
            notes.append("%s -> mean %s" % (o.node.name + "." + o.name, [round(x, 4) for x in v[:3]]))


# =========================================================================== geometry stats

def _uv_layer_render(me):
    for l in me.uv_layers:
        if l.active_render:
            return l
    return me.uv_layers[0] if len(me.uv_layers) else None


def _mesh_stats(me):
    """{material_index: [area_object_space, area_uv, umin, vmin, umax, vmax]} and the uv layer name."""
    res = {}
    if np is None or not len(me.polygons):
        return res, None
    try:
        me.calc_loop_triangles()
    except Exception:
        pass
    n = len(me.loop_triangles)
    if not n:
        return res, None
    loops = np.empty(n * 3, np.int64)
    me.loop_triangles.foreach_get("loops", loops)
    mi = np.empty(n, np.int64)
    me.loop_triangles.foreach_get("material_index", mi)
    area = np.empty(n, np.float64)
    me.loop_triangles.foreach_get("area", area)
    uvl = _uv_layer_render(me)
    if uvl is None:
        for i in np.unique(mi):
            res[int(i)] = [float(area[mi == i].sum()), 0.0, 0.0, 0.0, 0.0, 0.0]
        return res, None
    uv = np.empty(len(me.loops) * 2, np.float64)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)[loops].reshape(n, 3, 2)
    e1 = uv[:, 1] - uv[:, 0]
    e2 = uv[:, 2] - uv[:, 0]
    auv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    for i in np.unique(mi):
        sel = mi == i
        u = uv[sel].reshape(-1, 2)
        res[int(i)] = [float(area[sel].sum()), float(auv[sel].sum()),
                       float(u[:, 0].min()), float(u[:, 1].min()), float(u[:, 0].max()), float(u[:, 1].max())]
    return res, uvl.name


def _area_scale(ob):
    s = ob.matrix_world.to_scale()
    return abs(s[0] * s[1] * s[2]) ** (2.0 / 3.0) or 1.0


def _pow2(x, lo, hi):
    x = max(1.0, float(x))
    p = 2 ** int(round(math.log2(x)))
    return int(max(lo, min(hi, p)))


# =========================================================================== image I/O

def _srgb(a):
    a = np.clip(a, 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(a, 1.0 / 2.4) - 0.055)


def _write_png(path, rgb, res):
    """rgb: (res*res, 3) floats, already encoded 0..1.  Written as an 8-bit RGB PNG."""
    img = bpy.data.images.new("_ws_png", res, res, alpha=False, float_buffer=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        px = np.ones((res * res, 4), np.float32)
        px[:, :3] = rgb
        img.pixels.foreach_set(px.ravel())
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)


def _read_pixels(img):
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(-1, 4)


# =========================================================================== the bake session

class _Session:
    def __init__(self, scene, out_dir, opts, report, undo):
        self.scene = scene
        self.out_dir = out_dir
        self.opts = opts
        self.report = report
        self.undo = undo
        self.tex_dir = os.path.join(out_dir, *BAKED_DIR.split("/"))
        os.makedirs(self.tex_dir, exist_ok=True)
        self.temp_ids = []          # (collection, id) removed at the end of the bake (not via undo)
        self.made_trees = []
        self.bs = None
        self.device = "CPU"
        self.prefs_saved = None
        self.cache_hits = 0
        self.bakes = 0
        self.by_hash = {}           # sha1 of a PNG's bytes -> the rel path that holds it
        self.deduped = 0

    def dedupe(self, rel):
        """`rel` if its content is new in this export, else the rel path already holding the
        same bytes (the new file is removed): two bakes that come out identical (a variant's
        normal map, two materials sharing a texture) are stored once."""
        path = os.path.join(self.out_dir, *rel.split("/"))
        try:
            with open(path, "rb") as f:
                h = hashlib.sha1(f.read()).hexdigest()
        except OSError:
            return rel
        have = self.by_hash.get(h)
        if have is None or have == rel or not os.path.exists(os.path.join(self.out_dir, *have.split("/"))):
            self.by_hash[h] = rel
            return rel
        try:
            os.remove(path)
        except OSError:
            return rel
        self.deduped += 1
        return have

    # ---- temporary bake scene
    def open(self):
        bs = bpy.data.scenes.new("_ws_bake")
        self.bs = bs
        bs.render.engine = "CYCLES"
        bs.cycles.samples = max(1, int(self.opts["samples"]))
        bs.cycles.use_denoising = False
        bs.render.bake.margin = int(self.opts["margin"])
        try:
            bs.view_settings.view_transform = "Standard"
        except Exception:
            pass
        self.device = self._pick_device()
        bs.cycles.device = "GPU" if self.device != "CPU" else "CPU"

    def _pick_device(self):
        want = (self.opts.get("device") or "AUTO").upper()
        if want == "CPU":
            return "CPU"
        try:
            cp = bpy.context.preferences.addons["cycles"].preferences
        except Exception:
            return "CPU"
        self.prefs_saved = (cp.compute_device_type, [(d.id if hasattr(d, "id") else d.name, d.use)
                                                     for d in cp.devices])
        for t in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                cp.compute_device_type = t
                cp.get_devices()
            except Exception:
                continue
            gpus = [d for d in cp.devices if d.type == t]
            if gpus:
                for d in cp.devices:
                    d.use = d.type == t
                return t
        try:
            cp.compute_device_type = self.prefs_saved[0]
        except Exception:
            pass
        return "CPU"

    def close(self):
        for coll, idb in reversed(self.temp_ids):
            try:
                coll.remove(idb)
            except Exception:
                pass
        self.temp_ids = []
        for t in self.made_trees:
            try:
                bpy.data.node_groups.remove(t)
            except Exception:
                pass
        self.made_trees = []
        if self.bs is not None:
            try:
                bpy.data.scenes.remove(self.bs)
            except Exception:
                pass
            self.bs = None
        if self.prefs_saved is not None:
            try:
                cp = bpy.context.preferences.addons["cycles"].preferences
                cp.compute_device_type = self.prefs_saved[0]
                saved = dict(self.prefs_saved[1])
                for d in cp.devices:
                    k = d.id if hasattr(d, "id") else d.name
                    if k in saved:
                        d.use = saved[k]
            except Exception:
                pass

    def temp(self, coll, idb):
        self.temp_ids.append((coll, idb))
        return idb

    def scratch_material(self):
        """A throwaway bake target for a slot the bake must not touch: its own 4 x 4 image, active.  Cycles bakes into
        the active image node of EVERY slot of the object and clears it first (use_clear), faces or not: a slot left
        to its original material had its texture overwritten (Vol3: SM_Kitchen's atlas bake cleared the dark wood
        T_Wood_5_dark_a to a flat normal, (0.5, 0.5, 1), and the USD export then wrote that over the texture file:
        the living room's side table came out lavender)."""
        m = self.temp(bpy.data.materials, bpy.data.materials.new("_ws_bake_scratch"))
        m.use_nodes = True
        img = self.temp(bpy.data.images, bpy.data.images.new("_ws_bake_scratch", 4, 4, alpha=True,
                                                             float_buffer=True))
        tn = m.node_tree.nodes.new("ShaderNodeTexImage")
        tn.image = img
        m.node_tree.nodes.active = tn
        return m

    # ---- the mean of a view-dependent sub-tree (freeze_view): rebuilt on Object coordinates, baked, averaged
    def mean_of(self, nt, tc, pure, out_sock, res=64):
        mat = self.temp(bpy.data.materials, bpy.data.materials.new("_ws_mean"))
        mat.use_nodes = True
        t = mat.node_tree
        for n in list(t.nodes):
            t.nodes.remove(n)
        co = t.nodes.new("ShaderNodeTexCoord")
        mp = t.nodes.new("ShaderNodeMapping")
        mp.inputs["Location"].default_value = (-VIEW_SPAN_M / 2.0, -VIEW_SPAN_M / 2.0, -VIEW_DEPTH_M)
        mp.inputs["Scale"].default_value = (VIEW_SPAN_M, VIEW_SPAN_M, 1.0)
        t.links.new(co.outputs["Object"], mp.inputs["Vector"])
        copies = {p: _copy_node(n, t) for p, n in pure.items()}

        def src_of(fs):
            return mp.outputs[0] if fs.node == tc else _sock(copies[fs.node.as_pointer()], fs.identifier)
        for p, n in pure.items():
            for i in n.inputs:
                if not (i.enabled and i.is_linked):
                    continue
                fs = _src(i)
                s, d = src_of(fs), _sock(copies[p], i.identifier, outputs=False)
                if s is not None and d is not None:
                    t.links.new(s, d)
        em = t.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = 1.0
        wo = t.nodes.new("ShaderNodeOutputMaterial")
        t.links.new(em.outputs[0], wo.inputs["Surface"])
        s = src_of(out_sock)
        if s is None:
            return [0.5, 0.5, 0.5]
        t.links.new(s, em.inputs["Color"])
        img = self.temp(bpy.data.images, bpy.data.images.new("_ws_mean", res, res, alpha=True, float_buffer=True))
        img.colorspace_settings.name = "Non-Color"
        tgt = t.nodes.new("ShaderNodeTexImage")
        tgt.image = img
        t.nodes.active = tgt
        ob = _unit_quad("_ws_mean_quad", 1.0, ["UVMap"], self)
        ob.data.materials.append(mat)
        vl = self.bs.view_layers[0]
        for o in vl.objects:
            o.select_set(o == ob, view_layer=vl)
        vl.objects.active = ob
        with bpy.context.temp_override(scene=self.bs, view_layer=vl, active_object=ob, object=ob,
                                       selected_objects=[ob], selected_editable_objects=[ob]):
            r = bpy.ops.object.bake(type="EMIT", margin=0, use_clear=True, target="IMAGE_TEXTURES", uv_layer="UVMap")
        self.bakes += 1
        try:
            self.bs.collection.objects.unlink(ob)
        except Exception:
            pass
        if "FINISHED" not in r:
            return [0.5, 0.5, 0.5]
        px = _read_pixels(img)
        return [float(x) for x in px[:, :3].mean(axis=0)]

    # ---- one bake job: an object in the bake scene whose slots hold bake copies
    def bake_job(self, ob, bake_mats, res, uv_name, has_normal):
        """Bake every channel of `bake_mats` (list of (copy, rewrite)) on `ob`.
        Returns {channel: ('c', value) | ('tex', pixels)}; `pixels` (res*res, 4) float."""
        bs = self.bs
        vl = bs.view_layers[0]
        results = {}
        for ch in CHANNELS + ("normal",):
            if ch == "normal":
                if not has_normal:
                    results[ch] = ("c", None)
                    continue
                vals = None
            else:
                vals = [rw[ch] for _, rw in bake_mats]
                if all(v[0] == "c" for v in vals) and len({repr(v) for v in vals}) == 1:
                    results[ch] = ("c", vals[0][1])
                    continue
            img = self.temp(bpy.data.images, bpy.data.images.new("_ws_bake_" + ch, res, res, alpha=True,
                                                                 float_buffer=True))
            img.colorspace_settings.name = "Non-Color"
            img.generated_color = (0.0, 0.0, 0.0, 0.0)
            for (mc, rw) in bake_mats:
                nt = mc.node_tree
                tgt = nt.nodes.get("ws_target")
                tgt.image = img
                nt.nodes.active = tgt
                emit = nt.nodes.get("ws_emit")
                for l in list(emit.inputs["Color"].links):
                    nt.links.remove(l)
                if ch == "normal":
                    rw["_orig_out"].is_active_output = True
                else:
                    nt.nodes.get("ws_out").is_active_output = True
                    v = rw[ch]
                    if v[0] == "c":
                        x = v[1]
                        emit.inputs["Color"].default_value = (list(x) if isinstance(x, tuple) else [x] * 3) + [1.0]
                    else:
                        nt.links.new(v[1], emit.inputs["Color"])
                    emit.inputs["Strength"].default_value = 1.0
            kw = dict(type="NORMAL" if ch == "normal" else "EMIT", margin=int(self.opts["margin"]),
                      use_clear=True, target="IMAGE_TEXTURES")
            if uv_name:
                kw["uv_layer"] = uv_name
            if ch == "normal":
                kw["normal_space"] = "TANGENT"
            props = bpy.ops.object.bake.get_rna_type().properties
            if "margin_type" in props:
                kw["margin_type"] = "EXTEND"
            for o in vl.objects:
                o.select_set(o == ob, view_layer=vl)
            vl.objects.active = ob
            with bpy.context.temp_override(scene=bs, view_layer=vl, active_object=ob, object=ob,
                                           selected_objects=[ob], selected_editable_objects=[ob]):
                r = bpy.ops.object.bake(**kw)
            self.bakes += 1
            if "FINISHED" not in r:
                raise Unsupported("bake %s did not finish (%s)" % (ch, r))
            results[ch] = ("tex", _read_pixels(img))
        return results

    # ---- textures: uniform -> constant, else PNG
    def finish_channels(self, results, res, stem):
        """results -> {'textures': {ch: relpath}, 'constants': {ch: value}, 'emission_strength': x}"""
        textures, consts = {}, {}
        strength = 1.0
        op_stats = None                       # (min, mean) of an opacity MAP, over the pixels it covers
        for ch, (kind, val) in results.items():
            if kind == "c":
                if val is not None:
                    consts[ch] = list(val) if isinstance(val, tuple) else val
                continue
            px = val
            cover = px[:, 3] > 0.0
            if not cover.any():
                consts[ch] = CHANNEL_DEFAULTS.get(ch, None)
                continue
            rgb = px[:, :3].astype(np.float64)
            if ch == "emission":
                m = float(rgb[cover].max())
                if m <= 1e-6:
                    consts[ch] = [0.0, 0.0, 0.0]
                    continue
                if m > 1.0:
                    strength = m
                    rgb = rgb / m
            enc = _srgb(rgb) if ch in COLOR_CHANNELS else np.clip(rgb, 0.0, 1.0)
            if ch not in COLOR_CHANNELS and ch != "normal":
                enc[:, 1] = enc[:, 0]
                enc[:, 2] = enc[:, 0]
            span = enc[cover].max(0) - enc[cover].min(0)
            if float(span.max()) < 2.5 / 255.0:
                mean = rgb[cover].mean(0)
                if ch == "normal":
                    continue                      # flat: no normal map
                if ch in COLOR_CHANNELS:
                    consts[ch] = [round(float(x) * (strength if ch == "emission" else 1.0), 6) for x in mean]
                else:
                    consts[ch] = round(float(mean[0]), 6)
                if ch == "emission":
                    strength = 1.0
                continue
            # flip to file order is not needed: Blender images are bottom-up like the PNG writer expects
            rel = "%s/%s_%s.png" % (BAKED_DIR, stem, ch)
            _write_png(os.path.join(self.out_dir, *rel.split("/")), enc.astype(np.float32), res)
            textures[ch] = self.dedupe(rel)
            if ch == "opacity":
                op_stats = (float(enc[cover][:, 0].min()), float(enc[cover][:, 0].mean()))
        uniform = not textures                # every channel constant (before the opacity tile)
        # Blender's USD exporter writes opacity 1 for an UNLINKED Alpha (5.1-5.3), so a
        # constant partial opacity (glass) goes out as a tiny texture it does follow.
        op = consts.get("opacity")
        if "opacity" not in textures and op is not None and float(op) < 0.999:
            rel = "%s/%s_opacity.png" % (BAKED_DIR, stem)
            _write_png(os.path.join(self.out_dir, *rel.split("/")),
                       np.full((8 * 8, 3), float(op), np.float32), 8)
            textures["opacity"] = self.dedupe(rel)
            del consts["opacity"]
            opacity = {"constant": round(float(op), 4)}      # uniform: the tile only makes Blender's exporter follow it
        elif "opacity" in textures and op_stats is not None:
            opacity = {"texture": textures["opacity"], "min": round(op_stats[0], 4), "mean": round(op_stats[1], 4)}
        else:
            opacity = {"constant": round(float(op if op is not None else 1.0), 4)}
        return {"textures": textures, "constants": consts, "uniform": uniform, "opacity": opacity,
                "emission_strength": round(strength, 6) if "emission" in textures else None}


# =========================================================================== building blocks

def _make_bake_copy(mat, session, values=None, pin=None):
    """A copy of `mat` for baking, its closures rewritten: returns (copy, channels).
    `values`: per-object inputs to freeze to constants first (a variant, see substitute()).
    `pin`: mesh (atlas) mode, the mesh's own UV map: what the material reads as "the" UV (pin_uv).
    View-dependent coordinates are frozen to their mean (freeze_view).
    A closure tree the rewrite cannot read gives a constant base colour (channels['_unsupported'])."""
    mc = session.temp(bpy.data.materials, mat.copy())
    mc.name = "_ws_bake_" + mat.name
    nt = mc.node_tree
    outn = _active_output(nt) if nt is not None else None
    if nt is None or outn is None:
        raise Unsupported("no node tree / material output")
    if values:
        substitute(nt, values, session.made_trees)
    if pin:
        pin_uv(nt, pin, session.made_trees)
    view_notes = []
    if _has_view(nt):
        freeze_view(nt, session, session.made_trees, view_notes)
    rw = _Rewriter(nt, session.made_trees)
    try:
        cl = rw.closure_of_input(nt, outn.inputs["Surface"])
    except Unsupported as e:
        cl = rw.empty()
        cl["base_color"] = ("c", tuple(_guess_base(mat)))
        cl["_unsupported"] = str(e)
    em = nt.nodes.new("ShaderNodeEmission")
    em.name = "ws_emit"
    wo = nt.nodes.new("ShaderNodeOutputMaterial")
    wo.name = "ws_out"
    wo.target = outn.target
    nt.links.new(em.outputs[0], wo.inputs["Surface"])
    tgt = nt.nodes.new("ShaderNodeTexImage")
    tgt.name = "ws_target"
    cl["_orig_out"] = outn
    if view_notes:
        cl["_view"] = view_notes
    return mc, cl


def _guess_base(mat):
    """A constant base colour for a fallback: the first unlinked colour met from the output."""
    try:
        nt = mat.node_tree
        outn = _active_output(nt)
        stack = [_src(outn.inputs["Surface"])] if outn else []
        seen = set()
        while stack:
            s = stack.pop(0)
            if s is None or s.node.as_pointer() in seen:
                continue
            seen.add(s.node.as_pointer())
            n = s.node
            for nm in ("Base Color", "Color"):
                i = n.inputs.get(nm)
                if i is not None and i.type == "RGBA" and not i.is_linked:
                    return [round(float(x), 6) for x in i.default_value[:3]]
            for i in n.inputs:
                if i.type == "SHADER":
                    stack.append(_src(i))
    except Exception:
        pass
    return [round(float(x), 6) for x in getattr(mat, "diffuse_color", (0.8, 0.8, 0.8, 1))[:3]]


def _build_principled(name, out_dir, chans, uv_map_name=None):
    """A new Principled material wired to the baked set; returns (material, images loaded)."""
    m = bpy.data.materials.new(name)
    if m.node_tree is None:          # before 5.0 a new material has no tree until use_nodes
        m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    p = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(p.outputs[0], out.inputs["Surface"])
    uvn = None
    if uv_map_name:
        uvn = nt.nodes.new("ShaderNodeUVMap")
        uvn.uv_map = uv_map_name
    images = []
    consts = chans.get("constants") or {}
    tex = chans.get("textures") or {}

    def img_node(ch, colorspace):
        img = bpy.data.images.load(os.path.join(out_dir, *tex[ch].split("/")), check_existing=False)
        img.colorspace_settings.name = colorspace
        images.append(img)
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        n.extension = "REPEAT"
        if uvn is not None:
            nt.links.new(uvn.outputs[0], n.inputs["Vector"])
        return n

    def setc(sock, v):
        try:
            ln = len(sock.default_value)
        except TypeError:
            ln = 0
        if ln:
            vv = list(v) if isinstance(v, (list, tuple)) else [v] * 3
            sock.default_value = (vv + [1.0] * 4)[:ln]
        else:
            sock.default_value = float(v)

    if "base_color" in tex:
        nt.links.new(img_node("base_color", "sRGB").outputs["Color"], p.inputs["Base Color"])
    else:
        setc(p.inputs["Base Color"], consts.get("base_color", (0.8, 0.8, 0.8)))
    for ch, sock in (("roughness", "Roughness"), ("metallic", "Metallic"), ("opacity", "Alpha")):
        if ch in tex:
            nt.links.new(img_node(ch, "Non-Color").outputs["Color"], p.inputs[sock])
        elif ch in consts:
            setc(p.inputs[sock], float(consts[ch]))
    if "normal" in tex:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        if uv_map_name:
            nm.uv_map = uv_map_name
        nt.links.new(img_node("normal", "Non-Color").outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], p.inputs["Normal"])
    if "emission" in tex:
        nt.links.new(img_node("emission", "sRGB").outputs["Color"], p.inputs["Emission Color"])
        p.inputs["Emission Strength"].default_value = float(chans.get("emission_strength") or 1.0)
    elif any(float(x) > 0 for x in (consts.get("emission") or ())):
        e = [float(x) for x in consts["emission"]]
        mx = max(e)
        setc(p.inputs["Emission Color"], [x / mx for x in e] if mx > 1 else e)
        p.inputs["Emission Strength"].default_value = mx if mx > 1 else 1.0
    if "opacity" in tex or float(consts.get("opacity", 1.0)) < 0.999:
        for attr, val in (("blend_method", "HASHED"), ("surface_render_method", "DITHERED")):
            if hasattr(m, attr):
                try:
                    setattr(m, attr, val)
                except Exception:
                    pass
    return m, images


def _unit_quad(name, size, uv_names, session):
    me = session.temp(bpy.data.meshes, bpy.data.meshes.new(name))
    s = float(size)
    me.from_pydata([(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0)], [], [(0, 1, 2, 3)])
    for un in uv_names:
        uvl = me.uv_layers.new(name=un)
        for i, l in enumerate(me.loops):
            v = me.vertices[l.vertex_index].co
            uvl.data[i].uv = (v.x / s, v.y / s)
    if len(me.uv_layers):
        me.uv_layers[0].active_render = True
        me.uv_layers.active = me.uv_layers[0]
    me.update()
    ob = session.temp(bpy.data.objects, bpy.data.objects.new(name, me))
    session.bs.collection.objects.link(ob)
    return ob


def _uv_cover(me, layer, faces=None):
    """The share of the UV square the faces' UVs cover (their UV areas summed)."""
    if np is None or not len(me.polygons):
        return 1.0
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    loops = np.empty(n * 3, np.int64)
    me.loop_triangles.foreach_get("loops", loops)
    poly = np.empty(n, np.int64)
    me.loop_triangles.foreach_get("polygon_index", poly)
    uv = np.empty(len(me.loops) * 2, np.float64)
    layer.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)[loops].reshape(n, 3, 2)
    e1, e2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    a = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    if faces is not None:
        a = a[np.asarray(faces, bool)[poly]]
    a = a[np.isfinite(a)]                 # a degenerate face's UVs can come out NaN: it covers nothing
    return float(a.sum())


def _smart_uv(ob, me, bs, margin, faces=None, init_from=None):
    """New UV map UV_ATLAS on `me` (a local copy) by smart project, made active + render.
    `ob` uses `me` and is linked in scene `bs`.  `faces`: a bool per polygon, the faces the atlas covers (the slots
    baked into it); the others keep the UVs of `init_from` (the mesh's own map, which the new map starts as a copy of:
    a mesh mixing an atlas material with UV-mode ones, the jacaranda's trunk and leaves).  A smart project that uses
    less than ATLAS_MIN_COVER of the square (one long island: a 100 m hedge ribbon took 10 % of its 2048 atlas) is
    redone by Lightmap Pack, a face an island, when the mesh is small enough.  -> (layer, method, cover)."""
    vl = bs.view_layers[0]
    if init_from and me.uv_layers.get(init_from) is not None:
        me.uv_layers.active = me.uv_layers[init_from]      # uv_layers.new copies the active map
    layer = me.uv_layers.new(name=UV_ATLAS)
    if layer is None:
        raise Unsupported("mesh %s: cannot add a UV map (8 already?)" % me.name)
    me.uv_layers.active = layer
    layer.active_render = True
    sel = [True] * len(me.polygons) if faces is None else [bool(x) for x in faces]
    me.polygons.foreach_set("select", sel)
    me.polygons.foreach_set("hide", [False] * len(me.polygons))
    me.update()
    for o in vl.objects:
        o.select_set(o == ob, view_layer=vl)
    vl.objects.active = ob
    ctx = dict(scene=bs, view_layer=vl, active_object=ob, object=ob, selected_objects=[ob],
               selected_editable_objects=[ob])
    method = "smart_project"
    with bpy.context.temp_override(**ctx):
        bpy.ops.object.mode_set(mode="EDIT")
    ts = bs.tool_settings
    select_mode = tuple(ts.mesh_select_mode)
    try:
        with bpy.context.temp_override(edit_object=ob, **ctx):
            if faces is None:
                bpy.ops.mesh.select_all(action="SELECT")
            else:
                # the face mask set in EDIT mode, in face select mode: the polygons' select flags set before do not
                # survive the mode switch (with every vertex selected, as an imported or primitive mesh has them, the
                # vertex select mode flushes every face back to selected), so the smart project laid out the WHOLE mesh
                # and the slots outside the atlas lost their own UVs (Vol3's SM_Kitchen: the oven, sink and hob read
                # their 512 px bakes at atlas coordinates; the oven's steel came out black, its glass door white)
                import bmesh
                ts.mesh_select_mode = (False, False, True)
                bm = bmesh.from_edit_mesh(me)
                bm.select_mode = {"FACE"}
                for v in bm.verts:
                    v.select = False
                for e in bm.edges:
                    e.select = False
                bm.faces.ensure_lookup_table()
                for f in bm.faces:
                    f.select = False
                for f in bm.faces:
                    if sel[f.index]:
                        f.select_set(True)
                bmesh.update_edit_mesh(me)
            bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=margin,
                                     area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    finally:
        with bpy.context.temp_override(**ctx):
            bpy.ops.object.mode_set(mode="OBJECT")
        ts.mesh_select_mode = select_mode
    layer = me.uv_layers[UV_ATLAS]          # by name: a mode switch leaves the held reference on another layer
    cover = _uv_cover(me, layer, None if faces is None else sel)
    if cover < ATLAS_MIN_COVER and sum(sel) <= ATLAS_REPACK_MAX_FACES:
        # Blender's own Lightmap Pack, called as a function in object mode (its operator reads the edit-mode objects
        # from a context a temp_override does not carry): the selected faces into the active map
        from bl_operators.uvcalc_lightmap import lightmap_uvpack
        me.polygons.foreach_set("select", sel)
        me.uv_layers.active = layer
        lightmap_uvpack([me], PREF_SEL_ONLY=True, PREF_NEW_UVLAYER=False, PREF_PACK_IN_ONE=True, PREF_BOX_DIV=12,
                        PREF_MARGIN_DIV=int(max(64, min(4096, 8.0 / max(margin, 1e-4)))))   # ~4 texels between faces
        me.update()
        # the evaluated mesh the bake reads keeps the smart project's UVs until the data is tagged and re-evaluated (seen:
        # the hedges baked into their old 10 % strip while the map held the packed layout)
        me.update_tag()
        ob.update_tag(refresh={"DATA"})
        with bpy.context.temp_override(**ctx):
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.object.mode_set(mode="OBJECT")
        vl.update()
        layer = me.uv_layers[UV_ATLAS]
        c2 = _uv_cover(me, layer, None if faces is None else sel)
        method, cover = "lightmap_pack (smart project covered %.2f)" % cover, c2
    return layer, method, round(cover, 3)


# =========================================================================== users

def _users(scene, vl):
    """(object, collection or None) of every exported mesh object; instanced collections
    are walked one level (the export's own reach)."""
    in_layer = set(vl.objects.keys())
    out = []
    seen_cols = set()
    for o in scene.objects:
        if o.name not in in_layer or o.hide_render:
            continue
        if o.type == "MESH":
            out.append((o, None))
        if o.instance_type == "COLLECTION" and o.instance_collection is not None:
            c = o.instance_collection
            if c.name_full in seen_cols:
                continue
            seen_cols.add(c.name_full)
            for x in c.all_objects:
                if x.type == "MESH" and not x.hide_render:
                    out.append((x, c))
    return out


def _slot_mats(o):
    return [s.material for s in o.material_slots]


def _atlas_key(o):
    # pointers, not names: the originals are renamed while the duplicates take their names
    return (o.data.as_pointer(), tuple(m.as_pointer() if m else 0 for m in _slot_mats(o)))


def _instancers(scene, vl):
    in_layer = set(vl.objects.keys())
    return [e for e in scene.objects if e.name in in_layer and not e.hide_render
            and e.instance_type == "COLLECTION" and e.instance_collection is not None]


class _Variation:
    """Per-object variation, grouped (see the module docstring).  A group id `g` names one
    variant group of one pool; lookups are by the ORIGINAL object (copies made later for
    the export are mapped back by the caller)."""

    def __init__(self):
        self.values = {}           # material ptr -> {vkey: values}
        self.map = {}              # (object ptr, g) -> {material ptr: vkey}
        self.direct_gid = {}       # directly placed object ptr -> g
        self.empty_gid = {}        # collection instance empty ptr -> g
        self.pool_gids = {}        # collection name_full -> [g, ...]
        self.pools = []            # report rows

    def groups_of(self, o, col):
        if col is None:
            return [self.direct_gid.get(o.as_pointer())]
        return self.pool_gids.get(col.name_full) or [None]

    def vk(self, o, g, m):
        if m is None:
            return None
        return self.map.get((o.as_pointer(), g), {}).get(m.as_pointer())

    def vt(self, o, g, mats):
        return tuple(self.vk(o, g, m) for m in mats)


def _variation(scene, vl, users, info, n_max):
    V = _Variation()
    vm = {m for m, inf in info.items() if inf["kind"] == "bake" and inf.get("vary")}
    if not vm:
        return V
    with bpy.context.temp_override(scene=scene, view_layer=vl):
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
    inst = {}                      # (instancer ptr, object ptr) -> (random_id, location)
    for i in dg.object_instances:
        if i.is_instance and i.parent is not None and i.object is not None:
            inst[(i.parent.original.as_pointer(), i.object.original.as_pointer())] = (
                i.random_id, tuple(i.matrix_world.translation))

    pools = {}                     # key -> {"label", "col", "units": [(unit ptr, [(ob, instancer)])]}
    for o, col in users:
        if col is not None:
            continue
        ms = sorted({m.name_full for m in _slot_mats(o) if m in vm})
        if ms:
            pools.setdefault(("d",) + tuple(ms), {"label": "objects using " + ", ".join(ms), "col": None,
                                                  "units": []})["units"].append((o.as_pointer(), [(o, None)]))
    for e in _instancers(scene, vl):
        c = e.instance_collection
        objs = sorted((x for x in c.all_objects if x.type == "MESH" and not x.hide_render
                       and any(m in vm for m in _slot_mats(x))), key=lambda x: x.name_full)
        if objs:
            pools.setdefault(("c", c.name_full), {"label": "collection " + c.name_full, "col": c,
                                                  "units": []})["units"].append((e.as_pointer(),
                                                                                 [(x, e) for x in objs]))
    for key, pool in pools.items():
        samples, vectors = [], []
        for _, uses in pool["units"]:
            per_use, vec = [], []
            for x, e in uses:
                rid, loc = inst.get((e.as_pointer(), x.as_pointer()), (None, None)) if e is not None else (None, None)
                if loc is None:
                    loc = tuple(x.matrix_world.translation)
                vals = {}
                for m in sorted({m for m in _slot_mats(x) if m in vm}, key=lambda m: m.name_full):
                    keys = info[m]["vary"]
                    v = _sample(keys, x, e, rid, loc)
                    vals[m.as_pointer()] = v
                    vec.extend(_flat(v, keys))
                per_use.append(vals)
            samples.append(per_use)
            vectors.append(vec)
        labels, medoids = cluster(vectors, n_max)
        gids = []
        for gi, med in enumerate(medoids):
            g = len(V.pools) * 1000 + gi           # unique across pools
            gids.append(g)
            for j, (x, _) in enumerate(pool["units"][med][1]):
                for mptr, v in samples[med][j].items():
                    vkey = _key(v)
                    V.values.setdefault(mptr, {})[vkey] = v
        for ui, (uptr, uses) in enumerate(pool["units"]):
            g = gids[labels[ui]]
            med = medoids[labels[ui]]
            for j, (x, _) in enumerate(uses):
                d = V.map.setdefault((x.as_pointer(), g), {})
                for mptr, v in samples[med][j].items():
                    d[mptr] = _key(v)
            if pool["col"] is None:
                V.direct_gid[uptr] = g
            else:
                V.empty_gid[uptr] = g
        if pool["col"] is not None:
            V.pool_gids[pool["col"].name_full] = gids
        V.pools.append({"pool": pool["label"], "units": len(pool["units"]),
                        "distinct": len({tuple(np.round(v, 6)) for v in vectors}) if vectors and vectors[0] else 1,
                        "variants": len(gids)})
    return V


# =========================================================================== the entry point

def bake_materials(scene, view_layer, out_dir, report, undo, options=None):
    """Bake every non-Principled material of the exported meshes and swap Principled
    duplicates in.  Appends restore steps to `undo` (run in reverse by the exporter).
    Returns the result dict (also report['material_bake'])."""
    opts = dict(DEFAULTS)
    opts.update({k: v for k, v in (options or {}).items() if v is not None})
    t_all = time.time()
    result = {"enabled": bool(opts["enabled"]), "materials": {}, "atlases": [], "counts": {},
              "seconds": 0.0, "device": None, "bakes": 0, "cache_hits": 0, "warnings": [], "variation": []}
    report["material_bake"] = result
    if not opts["enabled"]:
        return result
    if np is None:
        result["warnings"].append("numpy not available: no material bake")
        return result

    users = _users(scene, view_layer)
    mat_users = {}                       # material -> [(object, slot index, collection)]
    for o, col in users:
        for i, m in enumerate(_slot_mats(o)):
            if m is not None:
                mat_users.setdefault(m, []).append((o, i, col))
    names = {}
    for m in mat_users:
        names.setdefault(m.name, []).append(m)
    keyname = {m: (m.name if len(names[m.name]) == 1 else m.name_full) for m in mat_users}

    info = {m: classify(m) for m in mat_users}
    mstats = {}
    for o, col in users:
        if o.data is not None and o.data.as_pointer() not in mstats:
            mstats[o.data.as_pointer()] = _mesh_stats(o.data)

    for m, inf in info.items():
        if inf["kind"] != "bake":
            continue
        a3 = auv = 0.0
        bbox = [1e9, 1e9, -1e9, -1e9]
        uvnames, no_uv = set(), []
        for o, i, col in mat_users[m]:
            st, uvname = mstats.get(o.data.as_pointer(), ({}, None))
            s = st.get(i)
            if s is None:
                continue
            if uvname is None:
                no_uv.append(o.name)
                continue
            uvnames.add(uvname)
            a3 += s[0] * _area_scale(o)
            auv += s[1]
            bbox = [min(bbox[0], s[2]), min(bbox[1], s[3]), max(bbox[2], s[4]), max(bbox[3], s[5])]
        # an Attribute node reading a UV map by name (Poly Haven's pine sapling: Attribute "UVMap" -> Mapping -> images) is
        # a UV coordinate, not a mesh dependency, when every user's mesh has a UV map of that name
        if inf.get("geom_attrs"):
            uvsets = [set(l.name for l in o.data.uv_layers) for o, i, col in mat_users[m]
                      if o.data is not None and hasattr(o.data, "uv_layers")]
            for an in inf["geom_attrs"]:
                if uvsets and all(an in s for s in uvsets):
                    inf["mesh_dep"] = [r for r in inf["mesh_dep"] if r != "attribute %s" % an]
                    if an not in inf["uv_names"]:
                        inf["uv_names"].append(an)
                    inf["notes"].append("attribute %s read as the UV map of that name" % an)
        if inf.get("view_dep"):
            inf["notes"].append("view-dependent %s coordinates frozen to their mean" % "/".join(inf["view_dep"]).lower())
        inf["mpu"] = math.sqrt(a3 / auv) if auv > 1e-12 and a3 > 0 else 1.0
        inf["uv_bbox"] = [round(x, 4) for x in bbox]
        inf["render_uv"] = sorted(uvnames)
        inside = bbox[0] >= -1e-3 and bbox[1] >= -1e-3 and bbox[2] <= 1.001 and bbox[3] <= 1.001
        if inf["mesh_dep"]:
            inf["mode"], inf["why_mesh"] = "mesh", ", ".join(inf["mesh_dep"])
        elif not inf["periodic"] and not inside and auv > 0:
            inf["mode"], inf["why_mesh"] = "mesh", "not periodic in UV and the UVs go past 0..1"
        else:
            inf["mode"] = "uv"
        if no_uv:
            inf["notes"].append("users without a UV map: %s" % no_uv[:5])

    var = _variation(scene, view_layer, users, info, int(opts["variants"] or 1))
    result["variation"] = var.pools

    atlas_meshes = {}                    # atlas key -> {'mesh', 'mats', 'objects', 'vts'}
    for o, col in users:
        mats = _slot_mats(o)
        if any(m is not None and info[m]["kind"] == "bake" and info[m]["mode"] == "mesh" for m in mats):
            am = atlas_meshes.setdefault(_atlas_key(o), {"objects": [], "mesh": o.data, "mats": mats, "vts": []})
            am["objects"].append((o, col))
            for g in var.groups_of(o, col):
                vt = var.vt(o, g, mats)
                if vt not in am["vts"]:
                    am["vts"].append(vt)
    for am in atlas_meshes.values():
        am["vts"].sort(key=lambda vt: tuple(x or "" for x in vt))

    # One cleanup, registered FIRST so it runs LAST: the swaps (object data, slots,
    # instanced collections) are undone before the duplicates they point at are removed,
    # and the originals get their names back only once the duplicates are gone.
    made = {"materials": [], "images": [], "meshes": [], "renames": []}

    def _cleanup(made=made):
        for coll, key in ((bpy.data.materials, "materials"), (bpy.data.images, "images"),
                          (bpy.data.meshes, "meshes")):
            for idb in made[key]:
                try:
                    coll.remove(idb)
                except Exception:
                    pass
        for idb, name in reversed(made["renames"]):
            try:
                idb.name = name
            except Exception:
                pass
    undo.append(_cleanup)

    sess = _Session(scene, out_dir, opts, report, undo)
    try:
        sess.open()
        result["device"] = sess.device
        swaps = _bake_all(sess, info, keyname, mat_users, atlas_meshes, result, opts, made, var)
    finally:
        sess.close()
        result["bakes"] = sess.bakes
        result["cache_hits"] = sess.cache_hits
        result["deduplicated"] = sess.deduped

    _apply_swaps(scene, view_layer, swaps, info, keyname, atlas_meshes, undo, out_dir, result, made, var)
    result["seconds"] = round(time.time() - t_all, 2)
    c = {"principled": 0, "baked": 0, "fallback": 0}
    for e in result["materials"].values():
        c[e["kind"]] = c.get(e["kind"], 0) + 1
    c["baked_uv"] = sum(1 for e in result["materials"].values() if e.get("mode") == "uv")
    c["baked_mesh"] = sum(1 for e in result["materials"].values() if e.get("mode") == "mesh")
    c["atlases"] = len(result["atlases"])
    c["atlases_failed"] = sum(1 for a in result["atlases"] if a.get("error") and a["error"] != "no faces")
    c["atlases_empty"] = sum(1 for a in result["atlases"] if a.get("error") == "no faces")
    c["atlases_constant"] = sum(1 for a in result["atlases"] if a.get("constant"))
    c["materials_with_variants"] = sum(1 for e in result["materials"].values() if (e.get("variant_count") or 0) > 1)
    c["variant_sets"] = sum(e.get("variant_count") or 0 for e in result["materials"].values()
                            if (e.get("variant_count") or 0) > 1)
    result["counts"] = c
    return result


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_]", "_", name or "")[:48] or "_"


def _cache_get(sess, key, stem):
    """A finished set named by `key`, from the output folder or the cache dir (copied in)."""
    meta_name = "%s.json" % stem
    for d in (sess.tex_dir, sess.opts.get("cache_dir")):
        if not d:
            continue
        mp = os.path.join(d, meta_name)
        if not os.path.exists(mp):
            continue
        try:
            with open(mp, encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            continue
        if meta.get("key") != key or meta.get("version") != BAKE_VERSION:
            continue
        files = [os.path.basename(rel) for rel in meta["chans"]["textures"].values()]
        if not all(os.path.exists(os.path.join(d, fn)) for fn in files):
            continue
        if os.path.normcase(os.path.abspath(d)) != os.path.normcase(os.path.abspath(sess.tex_dir)):
            for fn in files + [meta_name]:
                shutil.copyfile(os.path.join(d, fn), os.path.join(sess.tex_dir, fn))
        chans = meta["chans"]
        # register (or fold) the cached files like fresh ones; a cached set may name another
        # set's file (deduped when it was baked): the meta is left as it is, only this run's
        # references move
        chans["textures"] = {ch: sess.dedupe(rel) for ch, rel in chans["textures"].items()}
        return chans
    return None


def _cache_put(sess, key, stem, chans):
    meta = {"key": key, "version": BAKE_VERSION, "chans": chans}
    with open(os.path.join(sess.tex_dir, "%s.json" % stem), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    cd = sess.opts.get("cache_dir")
    if cd and os.path.normcase(os.path.abspath(cd)) != os.path.normcase(os.path.abspath(sess.tex_dir)):
        os.makedirs(cd, exist_ok=True)
        for rel in list(chans["textures"].values()) + ["%s/%s.json" % (BAKED_DIR, stem)]:
            shutil.copyfile(os.path.join(sess.out_dir, *rel.split("/")), os.path.join(cd, os.path.basename(rel)))


def _jsonable(values):
    return {k: (list(v) if isinstance(v, tuple) else v) for k, v in (values or {}).items()}


def _bake_all(sess, info, keyname, mat_users, atlas_meshes, result, opts, made, var):
    """Bakes; returns {'uv': {(material ptr, pass index or None, vkey or None): (chans, entry, suffix)},
    'mesh': {(atlas key, variant tuple): (chans or None, record, mesh to export or None)}}."""
    swaps = {"uv": {}, "mesh": {}}
    lo, hi = int(opts["min_res"]), int(opts["max_res"])
    for m in sorted(info, key=lambda x: x.name_full):
        inf = info[m]
        mptr = m.as_pointer()
        entry = {"kind": "principled"}
        result["materials"][keyname[m]] = entry
        if m.library is not None:
            entry["linked"] = True
        if inf["kind"] == "principled":
            continue
        if inf["kind"] == "fallback":
            entry.update(kind="fallback", reason=inf["reason"], constants={"base_color": _guess_base(m)})
            swaps["uv"][(mptr, None, None)] = ({"textures": {}, "constants": entry["constants"]}, entry, "")
            continue
        entry.update(kind="baked", mode=inf["mode"], seconds=0.0)
        if inf["notes"]:
            entry["notes"] = list(inf["notes"])
        if inf.get("vary"):
            entry["vary"] = list(inf["vary"])
            entry["variant_count"] = len(var.values.get(mptr, {})) or 1
        if inf["mode"] == "mesh":
            entry["why"] = inf["why_mesh"]
            continue
        t0 = time.time()
        res_w = inf["mpu"] * float(opts["density_uv"])
        if inf["max_image"]:
            res_w = min(res_w, max(lo, inf["max_image"]))
            if inf.get("cutout"):
                # a cut-out (a leaf card): its silhouette is the material, at the source image's own size. The texel
                # density rule gave the jacaranda's 1024 leaf alpha 256 (a card's UVs cover many leaves): blobs
                res_w = max(res_w, min(inf["max_image"], hi))
        res = _pow2(res_w, lo, hi)
        entry["resolution"] = res
        pairs = []                       # (pass index or None, vkey or None) actually used
        for o, _, col in mat_users[m]:
            for g in var.groups_of(o, col):
                p = (o.pass_index if inf["index_variants"] else None, var.vk(o, g, m))
                if p not in pairs:
                    pairs.append(p)
        pairs.sort(key=lambda p: (-1 if p[0] is None else p[0], p[1] or ""))
        vkeys = sorted({p[1] for p in pairs if p[1]})
        multi_i = len({p[0] for p in pairs}) > 1
        multi_v = len(vkeys) > 1
        multi = multi_i or multi_v
        if multi:
            entry["variants"] = []
        sig = _material_sig(m)
        for idx, vk in pairs:
            values = var.values.get(mptr, {}).get(vk) if vk else None
            suffix = ("_i%d" % idx if multi_i else "") + ("_v%d" % vkeys.index(vk) if multi_v else "")
            key = _key([BAKE_VERSION, "uv", sig, res, round(inf["mpu"], 3), idx, inf["uv_names"],
                        _jsonable(values)])
            stem = "%s%s_%s" % (_safe(m.name), suffix, key[:10])
            chans = _cache_get(sess, key, stem)
            if chans is not None:
                sess.cache_hits += 1
            else:
                mc, rw = _make_bake_copy(m, sess, values)
                for note in rw.get("_view") or []:
                    if note not in entry.setdefault("notes", []):
                        entry["notes"].append(note)
                if rw.get("_unsupported"):
                    entry.update(kind="fallback", reason=rw["_unsupported"],
                                 constants={"base_color": list(rw["base_color"][1])})
                    for k in ("mode", "resolution", "variants", "variant_count"):
                        entry.pop(k, None)
                    swaps["uv"] = {k: v for k, v in swaps["uv"].items() if k[0] != mptr}
                    swaps["uv"][(mptr, None, None)] = ({"textures": {}, "constants": entry["constants"]}, entry, "")
                    break
                uvn = (inf["render_uv"][:1] or ["UVMap"]) + [u for u in inf["uv_names"]
                                                           if u not in inf["render_uv"][:1]]
                ob = _unit_quad("_ws_quad", max(inf["mpu"], 1e-3), uvn, sess)
                if idx is not None:
                    ob.pass_index = idx
                ob.data.materials.append(mc)
                results = sess.bake_job(ob, [(mc, rw)], res, uvn[0], inf["has_normal"])
                chans = sess.finish_channels(results, res, stem)
                chans["glass"] = bool(rw.get("glass"))
                _cache_put(sess, key, stem, chans)
            if chans.get("glass"):
                entry["glass"] = True
            v = {"textures": chans["textures"], "constants": chans["constants"]}
            if chans.get("opacity"):
                v["opacity"] = chans["opacity"]
            if chans.get("emission_strength"):
                v["emission_strength"] = chans["emission_strength"]
            if multi_i:
                v["pass_index"] = idx
            if values:
                v["values"] = _jsonable(values)
            if multi_v:
                v["variant"] = vkeys.index(vk)
            if multi:
                v["suffix"] = suffix
                entry["variants"].append(v)
            else:
                entry.update(v)
            swaps["uv"][(mptr, idx, vk)] = (chans, entry, suffix)
        entry["seconds"] = round(time.time() - t0, 3)

    # ---- atlases: one per mesh (and slot set) and variant, shared by every object / instance using it
    for k, am in atlas_meshes.items():
        o0, _ = am["objects"][0]
        me, mats, vts = am["mesh"], am["mats"], am["vts"]
        st, _ = _mesh_stats(me)
        area = sum(v[0] for v in st.values()) * _area_scale(o0)
        res = _pow2(math.sqrt(max(area, 1e-6)) * float(opts["density_atlas"]) * 1.25, lo, hi)
        recs = []
        for j, vt in enumerate(vts):
            rec = {"mesh": me.name, "resolution": res, "objects": len(am["objects"]),
                   "materials": [x.name if x else None for x in mats]}
            if len(vts) > 1:
                rec["variant"] = j
            vals = [var.values.get(x.as_pointer(), {}).get(vk) if (x is not None and vk) else None
                    for x, vk in zip(mats, vt)]
            if any(vals):
                rec["values"] = {x.name: _jsonable(v) for x, v in zip(mats, vals) if v}
            recs.append((vt, vals, rec))
        if not len(me.polygons) and not any(md.type == "NODES" for md in o0.modifiers):
            for vt, _, rec in recs:
                rec["error"] = "no faces"          # nothing to bake (nor to see): a constant colour
                rec["seconds"] = 0.0
                swaps["mesh"][(k, vt)] = (None, rec, None)
                result["atlases"].append(rec)
            continue
        t0 = time.time()
        # the slots the atlas holds: the mesh-mode materials; a UV-mode (or Principled) slot on the same mesh keeps its
        # own material and its faces their own UVs (a tree's leaves, sampled from their 1024 px textures, next to a
        # trunk that needs the atlas: the leaves' alpha survives)
        in_atlas = [x is not None and info[x]["kind"] == "bake" and info[x].get("mode") == "mesh" for x in mats]
        mixed = not all(f or x is None for f, x in zip(in_atlas, mats))
        am["in_atlas"] = in_atlas
        orig_uv = _uv_layer_render(me)
        orig_uv = orig_uv.name if orig_uv is not None else None
        mcopy = me.copy()                  # the mesh the export will use: it gets the atlas UV
        made["meshes"].append(mcopy)
        uv_error = None
        ob = None
        face_mask = None
        if mixed:
            mi = np.empty(len(mcopy.polygons), np.int64)
            mcopy.polygons.foreach_get("material_index", mi)
            face_mask = np.array([in_atlas[i] if i < len(in_atlas) else False for i in mi], bool)
        try:
            ob = sess.temp(bpy.data.objects, o0.copy())
            ob.data = mcopy
            ob.parent = None
            ob.matrix_world = o0.matrix_world.copy()
            ob.animation_data_clear()
            sess.bs.collection.objects.link(ob)
            _, uv_method, uv_cover = _smart_uv(ob, mcopy, sess.bs, min(0.03, 2.0 * float(opts["margin"]) / res),
                                               faces=face_mask, init_from=orig_uv)
            for _, _, rec in recs:
                rec["uv_method"], rec["uv_cover"] = uv_method, uv_cover
                if mixed:
                    rec["slots_in_atlas"] = [x.name for x, f in zip(mats, in_atlas) if x is not None and f]
        except Exception as e:
            uv_error = "%s: %s" % (type(e).__name__, e)
        bob = ob
        if not uv_error and mixed:
            # the bake sees only the atlas' faces: the others' UVs (their own) would overlap its charts
            try:
                import bmesh
                bme = sess.temp(bpy.data.meshes, mcopy.copy())
                bm = bmesh.new()
                bm.from_mesh(bme)
                bmesh.ops.delete(bm, geom=[f for f in bm.faces if not (f.material_index < len(in_atlas)
                                                                         and in_atlas[f.material_index])],
                                 context="FACES")
                bm.to_mesh(bme)
                bm.free()
                bob = sess.temp(bpy.data.objects, ob.copy())
                bob.data = bme
                sess.bs.collection.objects.link(bob)
                sess.bs.collection.objects.unlink(ob)
            except Exception as e:
                uv_error = "%s: %s" % (type(e).__name__, e)
        t_uv = time.time() - t0
        for j, (vt, vals, rec) in enumerate(recs):
            t1 = time.time()
            key = _key([BAKE_VERSION, "mesh", [_material_sig(x) if x else None for x in mats], res,
                        _mesh_sig(o0, me), [_jsonable(v) for v in vals]])
            stem = "%s%s_%s" % (_safe(me.name), "_v%d" % j if len(vts) > 1 else "", key[:10])
            chans = None
            try:
                if uv_error:
                    raise Unsupported(uv_error)
                chans = _cache_get(sess, key, stem)
                if chans is not None:
                    sess.cache_hits += 1
                else:
                    bake_mats = []
                    for i, x in enumerate(mats):
                        bm = _make_bake_copy(x, sess, vals[i], pin=orig_uv) if x is not None and in_atlas[i] else None
                        if bm is not None and bm[1].get("_unsupported"):
                            rec.setdefault("notes", []).append("%s: %s (constant colour)"
                                                               % (x.name, bm[1]["_unsupported"]))
                        if bm is not None:
                            for note in bm[1].get("_view") or []:
                                rec.setdefault("notes", []).append("%s: %s" % (x.name, note))
                        bake_mats.append(bm)
                        if i < len(bob.material_slots):
                            # a slot outside the atlas gets a scratch target, never None: an empty object slot
                            # falls back to the mesh's own material, whose active image Cycles then clears
                            bob.material_slots[i].link = "OBJECT"
                            bob.material_slots[i].material = bm[0] if bm else sess.scratch_material()
                    has_normal = any(info[x]["has_normal"] for x, f in zip(mats, in_atlas) if x is not None and f)
                    results = sess.bake_job(bob, [bm for bm in bake_mats if bm], res, UV_ATLAS, has_normal)
                    chans = sess.finish_channels(results, res, stem)
                    chans["glass"] = any(bool(bm[1].get("glass")) for bm in bake_mats if bm)
                    _cache_put(sess, key, stem, chans)
            except Exception as e:     # one mesh failing must not stop the export
                rec["error"] = "%s: %s" % (type(e).__name__, e)
                result["warnings"].append("atlas %s not baked: %s" % (me.name, rec["error"]))
                chans = None
            rec["seconds"] = round(time.time() - t1 + (t_uv if j == 0 else 0.0), 3)
            use_mesh = mcopy
            if chans is not None:
                rec["textures"] = chans["textures"]
                rec["constants"] = chans["constants"]
                if chans.get("opacity"):
                    rec["opacity"] = chans["opacity"]
                if chans.get("emission_strength"):
                    rec["emission_strength"] = chans["emission_strength"]
                if chans.get("glass"):
                    rec["glass"] = True
                if chans.get("uniform") or not chans["textures"]:
                    # every channel uniform: the atlas UVs buy nothing; the mesh keeps its own
                    # (a constant partial opacity is still an 8x8 tile: any UVs read it the same)
                    rec["constant"] = True
                    use_mesh = None
            swaps["mesh"][(k, vt)] = (chans, rec, use_mesh)
            result["atlases"].append(rec)
            n_baked = max(1, len([x for x in mats if x is not None]))
            for x in mats:
                e = result["materials"].get(keyname.get(x)) if x is not None else None
                if e is None:
                    continue
                e.setdefault("atlases", [])
                if me.name not in e["atlases"]:
                    e["atlases"].append(me.name)
                if e.get("mode") == "mesh":
                    e["seconds"] = round(e.get("seconds", 0.0) + rec["seconds"] / n_baked, 3)
                    if rec.get("glass"):
                        e["glass"] = True
        if not uv_error:
            # the copy keeps only the atlas (exported as `st`), and no colour attributes:
            # they are baked in, the USD has no use for them
            # by NAME, fetched again each time: on 4.2 removing a layer leaves the other
            # Python references pointing at shifted layers (a held list removes the wrong ones)
            # wsLightmap stays: an artist's lightmap layout (lightmap_uv.py keeps one that still bakes cleanly)
            for name in [x.name for x in mcopy.uv_layers if x.name not in (UV_ATLAS, "wsLightmap")]:
                l = mcopy.uv_layers.get(name)
                if l is not None:
                    mcopy.uv_layers.remove(l)
            mcopy.uv_layers[UV_ATLAS].active_render = True
            mcopy.uv_layers.active = mcopy.uv_layers[UV_ATLAS]
            _drop_color_attributes(mcopy)
    # a mesh-mode material none of whose atlases baked is a fallback
    for m, inf in info.items():
        e = result["materials"][keyname[m]]
        if e.get("mode") != "mesh":
            continue
        ok = [r for r in result["atlases"] if r["mesh"] in (e.get("atlases") or []) and not r.get("error")]
        if not ok:
            e.update(kind="fallback", reason="no atlas could be baked (%s)" % ", ".join(
                r.get("error", "?") for r in result["atlases"] if r["mesh"] in (e.get("atlases") or []))[:300],
                constants={"base_color": _guess_base(m)})
            e.pop("mode", None)
            swaps["uv"][(m.as_pointer(), None, None)] = ({"textures": {}, "constants": e["constants"]}, e, "")
            inf["mode"] = "fallback"
    return swaps


def _drop_color_attributes(me):
    """Remove every colour attribute, by name, one lookup per removal: on 4.2 a held list
    of attribute references goes stale after the first removal and the next one hits the
    neighbouring CORNER layer, which is the atlas UV map (found on the Classroom's vents)."""
    for coll_name in ("color_attributes", "vertex_colors"):    # vertex_colors: older API
        coll = getattr(me, coll_name, None)
        if coll is None:
            continue
        for name in [a.name for a in coll]:
            a = coll.get(name)
            if a is None:
                continue
            try:
                coll.remove(a)
            except Exception:
                pass


# =========================================================================== swapping in (undoable)

def _apply_swaps(scene, vl, swaps, info, keyname, atlas_meshes, undo, out_dir, result, made, var):
    created = {}               # (material ptr, pass index or None, vkey or None) -> Principled duplicate

    def new_mat(name, chans, uv_map=None):
        m, imgs = _build_principled(name, out_dir, chans, uv_map)
        made["materials"].append(m)
        made["images"].extend(imgs)
        return m

    def take_name(idb, name):
        """The duplicate gets the artist's name (USD prim names stay theirs): a LOCAL original
        steps aside; a linked one does not need to (another namespace)."""
        if idb.library is None and idb.name == name:
            made["renames"].append((idb, name))
            idb.name = name + "__ws_src"

    by_ptr = {m.as_pointer(): m for m in info}
    orig_names = {m.as_pointer(): m.name for m in info}
    for (mptr, idx, vk), (chans, entry, suffix) in swaps["uv"].items():
        m = by_ptr[mptr]
        name = m.name + suffix
        if not suffix:
            take_name(m, name)
        uvmap = None
        un, ru = info[m].get("uv_names") or [], (info[m].get("render_uv") or [])[:1]
        if len(un) == 1 and un[0] not in ru:
            uvmap = un[0]
        nm = new_mat(name, chans, uvmap)
        created[(mptr, idx, vk)] = nm
        if suffix:
            for v in entry.get("variants") or []:
                if v.get("suffix") == suffix:
                    v["material"] = nm.name
        else:
            entry["material"] = nm.name

    atlas = {}                 # (atlas key, variant tuple) -> (mesh copy or None, [Principled per slot])
    renamed = {}
    data_done = set()
    for (k, vt), (chans, rec, mcopy) in swaps["mesh"].items():
        if chans is None:
            continue
        me = atlas_meshes[k]["mesh"]
        orig = renamed.get(k, me.name)
        if mcopy is not None and k not in renamed:
            renamed[k] = orig
            take_name(me, orig)
            mcopy.name = orig
        vsuf = "_v%d" % rec["variant"] if "variant" in rec else ""
        per_slot = []
        ina = atlas_meshes[k].get("in_atlas") or [True] * len(atlas_meshes[k]["mats"])
        for i, x in enumerate(atlas_meshes[k]["mats"]):
            if x is None or not ina[i]:
                per_slot.append(None)          # not in the atlas: its own (UV-mode / Principled) material, edit_object
                continue
            pm = new_mat("%s__%s%s" % (orig_names.get(x.as_pointer(), x.name), orig, vsuf), chans)
            per_slot.append(pm)
            if mcopy is not None and k not in data_done and i < len(mcopy.materials):
                mcopy.materials[i] = pm          # the data slots: the first variant (objects override)
        if mcopy is not None:
            data_done.add(k)
        rec["material_names"] = [p.name for p in per_slot if p is not None]
        rec["mesh_exported"] = mcopy.name if mcopy is not None else None
        atlas[(k, vt)] = (mcopy, per_slot)

    fallbacks = {}

    def fallback_for(m):
        """Constant base colour for a mesh-mode material on a mesh whose atlas failed."""
        if m.as_pointer() not in fallbacks:
            fallbacks[m.as_pointer()] = new_mat("%s__fallback" % orig_names.get(m.as_pointer(), m.name),
                                                {"textures": {}, "constants": {"base_color": _guess_base(m)}})
        return fallbacks[m.as_pointer()]

    def target_for(m, src, g):
        inf = info.get(m)
        if m is None or inf is None or inf["kind"] == "principled":
            return m
        if inf.get("mode") == "mesh":
            # the atlas handles it; where no atlas could be baked, a constant colour
            return m if (_atlas_key(src), var.vt(src, g, _slot_mats(src))) in atlas else fallback_for(m)
        idx = src.pass_index if inf.get("index_variants") else None
        mp = m.as_pointer()
        return created.get((mp, idx, var.vk(src, g, m))) or created.get((mp, None, None)) or m

    def obj_needs(src, g):
        if src.type != "MESH" or src.data is None:
            return False
        if (_atlas_key(src), var.vt(src, g, _slot_mats(src))) in atlas:
            return True
        return any(target_for(m, src, g) is not m for m in _slot_mats(src) if m is not None)

    def set_slot(o, i, mat):
        s = o.material_slots[i]
        prev_link = s.link
        if s.link != "OBJECT":
            s.link = "OBJECT"
        prev_obj_mat = s.material
        s.material = mat

        def _back(o=o, i=i, prev_link=prev_link, prev_obj_mat=prev_obj_mat):
            try:
                ss = o.material_slots[i]
                ss.link = "OBJECT"
                ss.material = prev_obj_mat
                ss.link = prev_link
            except Exception:
                pass
        undo.append(_back)

    def edit_object(o, src, g):
        """Swap on a LOCAL object `o` (the original `src` or a copy of it): the atlas mesh,
        or object-level material slots."""
        key = (_atlas_key(src), var.vt(src, g, _slot_mats(src)))
        if key in atlas:
            mcopy, per_slot = atlas[key]
            if mcopy is not None:
                old = o.data
                o.data = mcopy
                undo.append(lambda o=o, old=old: setattr(o, "data", old))
            mats = _slot_mats(src)
            for i, pm in enumerate(per_slot):
                if i >= len(o.material_slots):
                    continue
                if pm is not None:
                    set_slot(o, i, pm)
                elif i < len(mats) and mats[i] is not None:
                    t = target_for(mats[i], src, g)    # a slot left out of the atlas: its UV-mode bake, if any
                    if t is not mats[i]:
                        set_slot(o, i, t)
            return
        mats = _slot_mats(src)
        for i, m in enumerate(mats):
            t = target_for(m, src, g)
            if m is not None and t is not m:
                set_slot(o, i, t)

    done = set()
    for o, col in _users(scene, vl):
        if col is not None or o.as_pointer() in done:
            continue
        g = var.direct_gid.get(o.as_pointer())
        if not obj_needs(o, g):
            continue
        done.add(o.as_pointer())
        if o.library is not None:
            result["warnings"].append("linked object %s in the scene: materials not swapped" % o.name)
            continue
        edit_object(o, o, g)

    loc = {}
    copies = 0
    for e in _instancers(scene, vl):
        c = e.instance_collection
        gids = var.pool_gids.get(c.name_full) or [None]
        g = var.empty_gid.get(e.as_pointer(), gids[0])
        key = (c.name_full, g)
        if key not in loc:
            if not any(obj_needs(x, g) for x in c.all_objects):
                loc[key] = None
            elif len(gids) == 1 and c.library is None and all(x.library is None for x in c.all_objects):
                for x in c.all_objects:
                    if (x.as_pointer(), g) not in done and obj_needs(x, g):
                        done.add((x.as_pointer(), g))
                        edit_object(x, x, g)
                loc[key] = None
            else:
                loc[key] = _localize(c, lambda x, g=g: obj_needs(x, g),
                                     lambda no, src, g=g: edit_object(no, src, g), undo)
                copies += 1
        if loc[key] is not None:
            e.instance_collection = loc[key]
            undo.append(lambda e=e, c=c: setattr(e, "instance_collection", c))
    result["collection_copies"] = copies
    nested = [x.name for c in {e.instance_collection for e in scene.objects if e.instance_collection}
              for x in c.all_objects if x.instance_collection is not None]
    if nested:
        result["warnings"].append("nested collection instances are not swapped: %s" % nested[:5])


def _localize(col, obj_needs, edit_object, undo):
    """Local copy of a collection tree: every object copied (local, so its slots can be
    overridden), parents kept, then edited.  The instancing stays: every instance of the
    collection (or of one variant group of it) points at the one copy."""
    obj_copy = {}
    cols = []

    def copy_tree(c):
        nc = bpy.data.collections.new(c.name + "__ws_bake")
        cols.append(nc)
        nc.instance_offset = c.instance_offset
        for o in c.objects:
            if o.name_full not in obj_copy:
                obj_copy[o.name_full] = (o.copy(), o)
            nc.objects.link(obj_copy[o.name_full][0])
        for ch in c.children:
            nc.children.link(copy_tree(ch))
        return nc

    newcol = copy_tree(col)
    for no, o in obj_copy.values():
        if o.parent is not None and o.parent.name_full in obj_copy:
            no.parent = obj_copy[o.parent.name_full][0]
            no.matrix_parent_inverse = o.matrix_parent_inverse.copy()

    def _drop(cols=cols, objs=[v[0] for v in obj_copy.values()]):
        for o in objs:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
            except Exception:
                pass
        for c in reversed(cols):
            try:
                bpy.data.collections.remove(c)
            except Exception:
                pass
    undo.append(_drop)             # before the edits: undo runs in reverse, the edits go first
    for no, o in obj_copy.values():
        if obj_needs(o):
            edit_object(no, o)
    return newcol


# =========================================================================== sidecar

def _prim(root, name):
    return root + "/_materials/" + re.sub(r"[^A-Za-z0-9_]", "_", name)


def _material_opacity(e, atlases):
    """The row's `opacity` (sidecar.opacity_entry): a UV bake's own (the most transparent variant), a mesh-mode
    material's from the atlases that carry it (the most transparent: an atlas mixes the mesh's slots), a fallback's
    constant 1.  None for `principled` (the exporter reads the node) and for a bake that never produced one."""
    if e["kind"] == "fallback":
        return {"constant": float((e.get("constants") or {}).get("opacity", 1.0))}
    if e["kind"] != "baked":
        return None
    if e.get("mode") == "mesh":
        ops = [r["opacity"] for r in atlases if r.get("mesh") in (e.get("atlases") or []) and not r.get("error")
               and r.get("opacity")]
    else:
        ops = [x["opacity"] for x in ([e] + list(e.get("variants") or [])) if x.get("opacity")]
    if not ops:
        return {"constant": float((e.get("constants") or {}).get("opacity", 1.0))}
    return min(ops, key=lambda o: o["constant"] if "constant" in o else o["mean"])


def apply_to_sidecar(sidecar, result, root_prim="/root"):
    """Replace the sidecar's `materials` with the bake result (keyed on the ORIGINAL names):
    kind principled | baked (texture set, constants, or per-mesh atlases) | fallback (reason)."""
    if not result or not result.get("enabled"):
        return sidecar
    mats = {}
    for name, e in sorted(result["materials"].items()):
        row = {"kind": e["kind"]}
        if (e["kind"] == "baked" and e.get("mode") == "mesh") or e.get("variants"):
            row["prim"] = None                 # per-mesh atlases / per-index variants carry theirs
        else:
            row["prim"] = _prim(root_prim, e.get("material") or name)
        for k in ("mode", "textures", "constants", "emission_strength", "reason", "why", "glass", "notes",
                  "seconds", "resolution", "linked", "atlases", "vary", "variant_count", "values"):
            if k in e and e[k] not in (None, {}, []):
                row[k] = e[k]
        if e["kind"] == "baked" and "textures" not in row and e.get("mode") == "uv":
            row["textures"] = {}
        op = _material_opacity(e, result.get("atlases", []))
        if op is not None:
            row["opacity"] = op
        if e.get("glass"):              # a Glass / Refraction BSDF, or a Principled with transmission: glass for the intake
            row["transmission"] = 1.0
        if e.get("variants"):
            row["variants"] = [dict({k: x for k, x in v.items() if k != "suffix"},
                                    prim=_prim(root_prim, v.get("material", ""))) for v in e["variants"]]
        mats[name] = row
    sidecar["materials"] = mats
    atl = []
    for r in result.get("atlases", []):
        a = {k: r[k] for k in ("mesh", "mesh_exported", "resolution", "objects", "materials", "textures",
                               "constants", "emission_strength", "glass", "error", "notes", "seconds",
                               "variant", "values", "constant", "opacity")
             if k in r}
        a["prims"] = [_prim(root_prim, n) for n in r.get("material_names", [])]
        atl.append(a)
    sidecar["material_atlases"] = atl
    sidecar["material_bake"] = {"seconds": result.get("seconds"), "device": result.get("device"),
                                "bakes": result.get("bakes"), "cache_hits": result.get("cache_hits"),
                                "counts": result.get("counts"), "variation": result.get("variation") or [],
                                "collection_copies": result.get("collection_copies", 0)}
    return sidecar


def report_lines(result):
    """Markdown lines for export_report.md: what was baked, how long, what fell back."""
    if not result or not result.get("enabled"):
        return ["## Material bake", "- off", ""]
    c = result.get("counts") or {}
    L = ["## Material bake",
         "- %s principled kept, %s baked (%s in UV space, %s per mesh in %s atlases), %s fallback"
         % (c.get("principled", 0), c.get("baked", 0), c.get("baked_uv", 0), c.get("baked_mesh", 0),
            c.get("atlases", 0), c.get("fallback", 0)),
         "- %s s in all, %s bakes on %s, %s sets from the cache"
         % (result.get("seconds"), result.get("bakes"), result.get("device"), result.get("cache_hits"))]
    if result.get("deduplicated"):
        L.append("- %d baked images came out identical to another one and are stored once" % result["deduplicated"])
    for p in result.get("variation") or []:
        L.append("- per-object variation: %s: %d uses (%d distinct) in %d variants"
                 % (p["pool"], p["units"], p["distinct"], p["variants"]))
    if c.get("atlases_constant"):
        L.append("- %d atlases came out uniform: those meshes keep their own UVs" % c["atlases_constant"])
    if result.get("pruned"):
        L.append("- %d old files removed from textures/ (left by earlier exports, no longer used)" % len(result["pruned"]))
    L.append("")
    rows = sorted(result["materials"].items(), key=lambda kv: -float(kv[1].get("seconds") or 0))
    L += ["| material | kind | mode | seconds | textures | note |", "| --- | --- | --- | --- | --- | --- |"]
    for name, e in rows:
        tex = ", ".join(sorted((e.get("textures") or {}).keys()))
        if e.get("variants"):
            tex = "%d variants" % len(e["variants"])
        elif (e.get("variant_count") or 0) > 1:
            tex = "%d atlases x %d variants" % (len(e.get("atlases") or []), e["variant_count"])
        elif e.get("mode") == "mesh":
            tex = "%d atlases" % len(e.get("atlases") or [])
        note = e.get("reason") or e.get("why") or "; ".join(e.get("notes") or [])
        L.append("| %s | %s | %s | %s | %s | %s |" % (name, e["kind"], e.get("mode", ""), e.get("seconds", ""),
                                                     tex, note.replace("|", "/")[:120]))
    L.append("")
    if result.get("warnings"):
        L += ["### Bake warnings"] + ["- " + w for w in result["warnings"]] + [""]
    return L


# ---- stale textures ----------------------------------------------------------------------------
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".exr", ".hdr", ".tga", ".tif", ".tiff", ".bmp", ".webp"}


def referenced_assets(usd_path):
    """Absolute, normalised paths of every asset the stage references (every asset-valued attribute of every
    prim, prototypes and instance proxies included), or None when pxr cannot read the stage."""
    try:
        from pxr import Usd, Sdf
    except Exception:
        return None
    st = Usd.Stage.Open(usd_path)
    if st is None:
        return None
    base = os.path.dirname(os.path.abspath(usd_path))
    refs = set()

    def add(v):
        if isinstance(v, Sdf.AssetPath):
            p = v.resolvedPath or v.path
            if p:
                refs.add(os.path.normcase(os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))))

    roots = [st.GetPseudoRoot()] + list(st.GetPrototypes())
    for root in roots:
        for prim in Usd.PrimRange(root, Usd.TraverseInstanceProxies()):
            for attr in prim.GetAttributes():
                if attr.GetTypeName() in (Sdf.ValueTypeNames.Asset, Sdf.ValueTypeNames.AssetArray):
                    v = attr.Get()
                    if isinstance(v, Sdf.AssetPath):
                        add(v)
                    elif v is not None:
                        for item in v:
                            add(item)
    return refs


def prune_textures(out_dir, usd_path, report):
    """Delete what earlier exports left in <out_dir>/textures and this one no longer uses: every image the
    written stage does not reference, and every bake record (the cache meta JSON) whose images are all gone.
    Re-exporting a changed scene into the same folder otherwise ships the old bakes. Only that one folder is
    touched (a separate cache_dir never is); nothing is deleted when the stage cannot be read. -> report
    "textures_pruned": [file names]."""
    tex = os.path.join(out_dir, BAKED_DIR)
    report["textures_pruned"] = []
    if not os.path.isdir(tex):
        return []
    refs = referenced_assets(usd_path)
    if refs is None:
        report["warnings"].append("pxr could not read the stage: old textures were not pruned")
        return []
    gone = []
    for fn in sorted(os.listdir(tex)):
        p = os.path.join(tex, fn)
        if os.path.isfile(p) and os.path.splitext(fn)[1].lower() in IMAGE_EXTS \
                and os.path.normcase(os.path.normpath(p)) not in refs:
            os.remove(p)
            gone.append(fn)
    for fn in sorted(os.listdir(tex)):
        p = os.path.join(tex, fn)
        if not fn.lower().endswith(".json") or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            continue
        files = list(((meta.get("chans") or {}).get("textures") or {}).values()) if isinstance(meta, dict) else []
        if "key" in meta and files and not any(os.path.exists(os.path.join(tex, os.path.basename(r))) for r in files):
            os.remove(p)
            gone.append(fn)
    report["textures_pruned"] = gone
    return gone

