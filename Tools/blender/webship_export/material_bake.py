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
  - Glossy (Anisotropic): base = Color, roughness = Roughness, metallic 1;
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
So a material made only of Glossy closures reads as a metal (metallic 1, base = the glossy
colour): Cycles has no metallic pass, this is the documented rule.  Normals are baked with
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
Object Info Random and per-object attributes are taken from one representative object.

Resolution: texels per metre (uv mode 512, atlas 256 by default) times the world size,
capped by the largest source image of the material (uv mode), power of two in 256..2048.
A channel that comes out uniform is written as a constant, not as a texture.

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

BAKE_VERSION = 2                        # part of every cache key: bump it when the rewrite rules change
GLASS_OPACITY = 0.2                     # glass has no preview-surface equivalent: a see-through tint
BAKED_DIR = "textures/baked"            # relative to the USD, forward slashes in the sidecar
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
}

CHANNELS = ("base_color", "roughness", "metallic", "emission", "opacity")
COLOR_CHANNELS = ("base_color", "emission")
CHANNEL_DEFAULTS = {"base_color": (0.0, 0.0, 0.0), "roughness": 1.0, "metallic": 0.0,
                    "emission": (0.0, 0.0, 0.0), "opacity": 1.0}

DIFFUSE_LIKE = {"BSDF_DIFFUSE", "BSDF_TRANSLUCENT", "SUBSURFACE_SCATTERING", "BSDF_TOON", "BSDF_SHEEN",
                "BSDF_VELVET", "BSDF_HAIR", "BSDF_HAIR_PRINCIPLED", "BSDF_RAY_PORTAL"}
GLOSSY_LIKE = {"BSDF_GLOSSY", "BSDF_ANISOTROPIC", "BSDF_METALLIC"}
GLASS_LIKE = {"BSDF_GLASS", "BSDF_REFRACTION"}
SURFACE_KINDS = {"diffuse", "glossy", "glass"}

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
       'index_variants': bool, 'random': bool, 'uv_names': [...], 'reason': str,
       'max_image': int, 'has_normal': bool}"""
    out = {"kind": "bake", "mesh_dep": [], "periodic": True, "index_variants": False, "random": False,
           "uv_names": [], "reason": "", "max_image": 0, "has_normal": False, "notes": []}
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
            else:
                out["random"] = True
                out["notes"].append("%s attribute %s taken from one object" % (n.attribute_type.lower(),
                                                                                n.attribute_name))
        elif t == "TEX_COORD":
            for o in n.outputs:
                if o.is_linked and o.name != "UV":
                    reasons.append("%s coordinates" % o.name.lower())
        elif t == "OBJECT_INFO":
            for o in n.outputs:
                if not o.is_linked:
                    continue
                if o.name == "Object Index":
                    out["index_variants"] = True
                elif o.name == "Random":
                    out["random"] = True
                    out["notes"].append("Object Info Random taken from one object")
                elif o.name in ("Location", "Alpha", "Color", "Material Index"):
                    out["notes"].append("Object Info %s taken from one object" % o.name)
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
    return out


# =========================================================================== the closure rewrite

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

        if "diffuse" in ka and kb == {"glossy"}:        # a gloss coat over a diffuse base
            take(a)
            out["roughness"] = b["roughness"]
            return out
        if "diffuse" in kb and ka == {"glossy"}:
            take(b)
            out["roughness"] = a["roughness"]
            return out
        if kb == {"transparent"} and ka:                # a cut-out: only the opacity drops
            take(a)
            out["opacity"] = self.lerp(nt, fac, a["opacity"], ("c", 0.0), False) if not add else a["opacity"]
            return out
        if ka == {"transparent"} and kb:
            take(b)
            out["opacity"] = self.lerp(nt, fac, ("c", 0.0), b["opacity"], False) if not add else b["opacity"]
            return out
        if kb == {"emission"} and (ka & SURFACE_KINDS):  # a glow on a surface
            take(a)
            return out
        if ka == {"emission"} and (kb & SURFACE_KINDS):
            take(b)
            return out
        for ch in ("base_color", "roughness", "metallic", "opacity"):
            out[ch] = L(ch, a, b)
        out["emission"] = emission
        return out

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
            textures[ch] = rel
        # Blender's USD exporter writes opacity 1 for an UNLINKED Alpha (5.1-5.3), so a
        # constant partial opacity (glass) goes out as a tiny texture it does follow.
        op = consts.get("opacity")
        if "opacity" not in textures and op is not None and float(op) < 0.999:
            rel = "%s/%s_opacity.png" % (BAKED_DIR, stem)
            _write_png(os.path.join(self.out_dir, *rel.split("/")),
                       np.full((8 * 8, 3), float(op), np.float32), 8)
            textures["opacity"] = rel
            del consts["opacity"]
        return {"textures": textures, "constants": consts,
                "emission_strength": round(strength, 6) if "emission" in textures else None}


# =========================================================================== building blocks

def _make_bake_copy(mat, session):
    """A copy of `mat` for baking, its closures rewritten: returns (copy, channels).
    A closure tree the rewrite cannot read gives a constant base colour (channels['_unsupported'])."""
    mc = session.temp(bpy.data.materials, mat.copy())
    mc.name = "_ws_bake_" + mat.name
    nt = mc.node_tree
    outn = _active_output(nt) if nt is not None else None
    if nt is None or outn is None:
        raise Unsupported("no node tree / material output")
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


def _smart_uv(ob, me, bs, margin):
    """New UV map UV_ATLAS on `me` (a local copy) by smart project, made active + render.
    `ob` uses `me` and is linked in scene `bs`."""
    vl = bs.view_layers[0]
    layer = me.uv_layers.new(name=UV_ATLAS)
    if layer is None:
        raise Unsupported("mesh %s: cannot add a UV map (8 already?)" % me.name)
    me.uv_layers.active = layer
    layer.active_render = True
    for o in vl.objects:
        o.select_set(o == ob, view_layer=vl)
    vl.objects.active = ob
    ctx = dict(scene=bs, view_layer=vl, active_object=ob, object=ob, selected_objects=[ob],
               selected_editable_objects=[ob])
    with bpy.context.temp_override(**ctx):
        bpy.ops.object.mode_set(mode="EDIT")
    try:
        with bpy.context.temp_override(edit_object=ob, **ctx):
            bpy.ops.mesh.reveal(select=True)
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=margin,
                                     area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    finally:
        with bpy.context.temp_override(**ctx):
            bpy.ops.object.mode_set(mode="OBJECT")
    return layer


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


# =========================================================================== the entry point

def bake_materials(scene, view_layer, out_dir, report, undo, options=None):
    """Bake every non-Principled material of the exported meshes and swap Principled
    duplicates in.  Appends restore steps to `undo` (run in reverse by the exporter).
    Returns the result dict (also report['material_bake'])."""
    opts = dict(DEFAULTS)
    opts.update({k: v for k, v in (options or {}).items() if v is not None})
    t_all = time.time()
    result = {"enabled": bool(opts["enabled"]), "materials": {}, "atlases": [], "counts": {},
              "seconds": 0.0, "device": None, "bakes": 0, "cache_hits": 0, "warnings": []}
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

    atlas_meshes = {}                    # atlas key -> {'mesh', 'mats', 'objects'}
    for o, col in users:
        mats = _slot_mats(o)
        if any(m is not None and info[m]["kind"] == "bake" and info[m]["mode"] == "mesh" for m in mats):
            atlas_meshes.setdefault(_atlas_key(o), {"objects": [], "mesh": o.data, "mats": mats}
                                    )["objects"].append((o, col))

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
        swaps = _bake_all(sess, info, keyname, mat_users, atlas_meshes, result, opts, made)
    finally:
        sess.close()
        result["bakes"] = sess.bakes
        result["cache_hits"] = sess.cache_hits

    _apply_swaps(scene, view_layer, swaps, info, keyname, atlas_meshes, undo, out_dir, result, made)
    result["seconds"] = round(time.time() - t_all, 2)
    c = {"principled": 0, "baked": 0, "fallback": 0}
    for e in result["materials"].values():
        c[e["kind"]] = c.get(e["kind"], 0) + 1
    c["baked_uv"] = sum(1 for e in result["materials"].values() if e.get("mode") == "uv")
    c["baked_mesh"] = sum(1 for e in result["materials"].values() if e.get("mode") == "mesh")
    c["atlases"] = len(result["atlases"])
    c["atlases_failed"] = sum(1 for a in result["atlases"] if a.get("error") and a["error"] != "no faces")
    c["atlases_empty"] = sum(1 for a in result["atlases"] if a.get("error") == "no faces")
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
        return meta["chans"]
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


def _bake_all(sess, info, keyname, mat_users, atlas_meshes, result, opts, made):
    """Bakes; returns {'uv': {(material ptr, pass index or None): (chans, entry)},
    'mesh': {atlas key: (chans or None, record, mesh copy)}}."""
    swaps = {"uv": {}, "mesh": {}}
    lo, hi = int(opts["min_res"]), int(opts["max_res"])
    for m in sorted(info, key=lambda x: x.name_full):
        inf = info[m]
        entry = {"kind": "principled"}
        result["materials"][keyname[m]] = entry
        if m.library is not None:
            entry["linked"] = True
        if inf["kind"] == "principled":
            continue
        if inf["kind"] == "fallback":
            entry.update(kind="fallback", reason=inf["reason"], constants={"base_color": _guess_base(m)})
            swaps["uv"][(m.as_pointer(), None)] = ({"textures": {}, "constants": entry["constants"]}, entry)
            continue
        entry.update(kind="baked", mode=inf["mode"], seconds=0.0)
        if inf["notes"]:
            entry["notes"] = list(inf["notes"])
        if inf["mode"] == "mesh":
            entry["why"] = inf["why_mesh"]
            continue
        t0 = time.time()
        res_w = inf["mpu"] * float(opts["density_uv"])
        if inf["max_image"]:
            res_w = min(res_w, max(lo, inf["max_image"]))
        res = _pow2(res_w, lo, hi)
        entry["resolution"] = res
        idxs = sorted({o.pass_index for o, _, _ in mat_users[m]}) if inf["index_variants"] else [None]
        multi = len(idxs) > 1
        if multi:
            entry["variants"] = []
        sig = _material_sig(m)
        for idx in idxs:
            key = _key([BAKE_VERSION, "uv", sig, res, round(inf["mpu"], 3), idx, inf["uv_names"]])
            stem = "%s%s_%s" % (_safe(m.name), "_i%d" % idx if multi else "", key[:10])
            chans = _cache_get(sess, key, stem)
            if chans is not None:
                sess.cache_hits += 1
            else:
                mc, rw = _make_bake_copy(m, sess)
                if rw.get("_unsupported"):
                    entry.update(kind="fallback", reason=rw["_unsupported"],
                                 constants={"base_color": list(rw["base_color"][1])})
                    for k in ("mode", "resolution", "variants"):
                        entry.pop(k, None)
                    swaps["uv"] = {k: v for k, v in swaps["uv"].items() if k[0] != m.as_pointer()}
                    swaps["uv"][(m.as_pointer(), None)] = ({"textures": {}, "constants": entry["constants"]}, entry)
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
            if chans.get("emission_strength"):
                v["emission_strength"] = chans["emission_strength"]
            if multi:
                v["pass_index"] = idx
                entry["variants"].append(v)
            else:
                entry.update(v)
            swaps["uv"][(m.as_pointer(), idx)] = (chans, entry)
        entry["seconds"] = round(time.time() - t0, 3)

    # ---- atlases: one per mesh (and slot set), shared by every object / instance using it
    for k, am in atlas_meshes.items():
        t0 = time.time()
        o0, _ = am["objects"][0]
        me, mats = am["mesh"], am["mats"]
        st, _ = _mesh_stats(me)
        area = sum(v[0] for v in st.values()) * _area_scale(o0)
        res = _pow2(math.sqrt(max(area, 1e-6)) * float(opts["density_atlas"]) * 1.25, lo, hi)
        key = _key([BAKE_VERSION, "mesh", [_material_sig(x) if x else None for x in mats], res,
                    _mesh_sig(o0, me)])
        stem = "%s_%s" % (_safe(me.name), key[:10])
        rec = {"mesh": me.name, "resolution": res, "objects": len(am["objects"]),
               "materials": [x.name if x else None for x in mats]}
        if not len(me.polygons) and not any(md.type == "NODES" for md in o0.modifiers):
            rec["error"] = "no faces"          # nothing to bake (nor to see): a constant colour
            rec["seconds"] = 0.0
            swaps["mesh"][k] = (None, rec, None)
            result["atlases"].append(rec)
            continue
        mcopy = me.copy()                  # the mesh the export will use: it gets the atlas UV
        made["meshes"].append(mcopy)
        chans = None
        try:
            ob = sess.temp(bpy.data.objects, o0.copy())
            ob.data = mcopy
            ob.parent = None
            ob.matrix_world = o0.matrix_world.copy()
            ob.animation_data_clear()
            sess.bs.collection.objects.link(ob)
            _smart_uv(ob, mcopy, sess.bs, min(0.03, 2.0 * float(opts["margin"]) / res))
            chans = _cache_get(sess, key, stem)
            if chans is not None:
                sess.cache_hits += 1
            else:
                bake_mats = []
                for i, x in enumerate(mats):
                    bm = _make_bake_copy(x, sess) if x is not None else None
                    if bm is not None and bm[1].get("_unsupported"):
                        rec.setdefault("notes", []).append("%s: %s (constant colour)" % (x.name, bm[1]["_unsupported"]))
                    bake_mats.append(bm)
                    if i < len(ob.material_slots):
                        ob.material_slots[i].link = "OBJECT"
                        ob.material_slots[i].material = bm[0] if bm else None
                has_normal = any(info[x]["has_normal"] for x in mats if x is not None)
                results = sess.bake_job(ob, [bm for bm in bake_mats if bm], res, UV_ATLAS, has_normal)
                chans = sess.finish_channels(results, res, stem)
                chans["glass"] = any(bool(bm[1].get("glass")) for bm in bake_mats if bm)
                _cache_put(sess, key, stem, chans)
            # the copy keeps only the atlas: it is the one exported (as `st`)
            for l in [x for x in mcopy.uv_layers if x.name != UV_ATLAS]:
                mcopy.uv_layers.remove(l)
            mcopy.uv_layers[UV_ATLAS].active_render = True
        except Exception as e:     # one mesh failing must not stop the export
            rec["error"] = "%s: %s" % (type(e).__name__, e)
            result["warnings"].append("atlas %s not baked: %s" % (me.name, rec["error"]))
            chans = None
        rec["seconds"] = round(time.time() - t0, 3)
        if chans is not None:
            rec["textures"] = chans["textures"]
            rec["constants"] = chans["constants"]
            if chans.get("emission_strength"):
                rec["emission_strength"] = chans["emission_strength"]
            if chans.get("glass"):
                rec["glass"] = True
        swaps["mesh"][k] = (chans, rec, mcopy)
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
            swaps["uv"][(m.as_pointer(), None)] = ({"textures": {}, "constants": e["constants"]}, e)
            inf["mode"] = "fallback"
    return swaps


# =========================================================================== swapping in (undoable)

def _apply_swaps(scene, vl, swaps, info, keyname, atlas_meshes, undo, out_dir, result, made):
    created = {}               # (material ptr, pass index or None) -> Principled duplicate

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
    for (mptr, idx), (chans, entry) in swaps["uv"].items():
        m = by_ptr[mptr]
        multi = bool(entry.get("variants"))
        name = "%s_i%d" % (m.name, idx) if multi else m.name
        if not multi:
            take_name(m, name)
        uvmap = None
        un, ru = info[m].get("uv_names") or [], (info[m].get("render_uv") or [])[:1]
        if len(un) == 1 and un[0] not in ru:
            uvmap = un[0]
        nm = new_mat(name, chans, uvmap)
        created[(mptr, idx)] = nm
        if multi:
            for v in entry["variants"]:
                if v.get("pass_index") == idx:
                    v["material"] = nm.name
        else:
            entry["material"] = nm.name

    atlas = {}                 # atlas key -> (mesh copy, [Principled per slot])
    for k, (chans, rec, mcopy) in swaps["mesh"].items():
        if chans is None:
            continue
        me = atlas_meshes[k]["mesh"]
        orig = me.name
        take_name(me, orig)
        mcopy.name = orig
        per_slot = []
        for i, x in enumerate(atlas_meshes[k]["mats"]):
            if x is None:
                per_slot.append(None)
                continue
            pm = new_mat("%s__%s" % (orig_names.get(x.as_pointer(), x.name), orig), chans)
            per_slot.append(pm)
            if i < len(mcopy.materials):
                mcopy.materials[i] = pm
        rec["material_names"] = [p.name for p in per_slot if p is not None]
        rec["mesh_exported"] = mcopy.name
        atlas[k] = (mcopy, per_slot)

    fallbacks = {}

    def fallback_for(m):
        """Constant base colour for a mesh-mode material on a mesh whose atlas failed."""
        if m.as_pointer() not in fallbacks:
            fallbacks[m.as_pointer()] = new_mat("%s__fallback" % orig_names.get(m.as_pointer(), m.name),
                                                {"textures": {}, "constants": {"base_color": _guess_base(m)}})
        return fallbacks[m.as_pointer()]

    def target_for(m, o):
        inf = info.get(m)
        if m is None or inf is None or inf["kind"] == "principled":
            return m
        if inf.get("mode") == "mesh":
            # the atlas handles it; where no atlas could be baked, a constant colour
            return m if _atlas_key(o) in atlas else fallback_for(m)
        return created.get((m.as_pointer(), o.pass_index)) or created.get((m.as_pointer(), None)) or m

    def obj_needs(o):
        if o.type != "MESH" or o.data is None:
            return False
        if _atlas_key(o) in atlas:
            return True
        return any(target_for(m, o) is not m for m in _slot_mats(o) if m is not None)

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

    def edit_object(o):
        """Swap on a LOCAL object: the atlas mesh, or object-level material slots."""
        k = _atlas_key(o)
        if k in atlas:
            mcopy, per_slot = atlas[k]
            old = o.data
            o.data = mcopy
            undo.append(lambda o=o, old=old: setattr(o, "data", old))
            for i, pm in enumerate(per_slot):
                if i < len(o.material_slots) and o.material_slots[i].link == "OBJECT":
                    set_slot(o, i, pm)
            return
        for i, m in enumerate(_slot_mats(o)):
            t = target_for(m, o)
            if m is not None and t is not m:
                set_slot(o, i, t)

    done = set()
    for o, col in _users(scene, vl):
        if col is not None or o.as_pointer() in done or not obj_needs(o):
            continue
        done.add(o.as_pointer())
        if o.library is not None:
            result["warnings"].append("linked object %s in the scene: materials not swapped" % o.name)
            continue
        edit_object(o)

    loc = {}
    for e in [x for x in scene.objects if x.instance_type == "COLLECTION" and x.instance_collection
              and not x.hide_render]:
        c = e.instance_collection
        if c.name_full not in loc:
            if not any(obj_needs(x) for x in c.all_objects):
                loc[c.name_full] = None
            elif c.library is None and all(x.library is None for x in c.all_objects):
                for x in c.all_objects:
                    if x.as_pointer() not in done and obj_needs(x):
                        done.add(x.as_pointer())
                        edit_object(x)
                loc[c.name_full] = None
            else:
                loc[c.name_full] = _localize(c, obj_needs, edit_object, undo)
        if loc[c.name_full] is not None:
            e.instance_collection = loc[c.name_full]
            undo.append(lambda e=e, c=c: setattr(e, "instance_collection", c))
    nested = [x.name for c in {e.instance_collection for e in scene.objects if e.instance_collection}
              for x in c.all_objects if x.instance_collection is not None]
    if nested:
        result["warnings"].append("nested collection instances are not swapped: %s" % nested[:5])


def _localize(col, obj_needs, edit_object, undo):
    """Local copy of a (linked) collection tree: every object copied (local, so its slots
    can be overridden), parents kept, then edited.  The instancing stays: every instance of
    the collection points at the one copy."""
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
            edit_object(no)
    return newcol


# =========================================================================== sidecar

def _prim(root, name):
    return root + "/_materials/" + re.sub(r"[^A-Za-z0-9_]", "_", name)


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
                  "seconds", "resolution", "linked", "atlases"):
            if k in e and e[k] not in (None, {}, []):
                row[k] = e[k]
        if e["kind"] == "baked" and "textures" not in row and e.get("mode") == "uv":
            row["textures"] = {}
        if e.get("variants"):
            row["variants"] = [dict(v, prim=_prim(root_prim, v.get("material", ""))) for v in e["variants"]]
        mats[name] = row
    sidecar["materials"] = mats
    atl = []
    for r in result.get("atlases", []):
        a = {k: r[k] for k in ("mesh", "mesh_exported", "resolution", "objects", "materials", "textures",
                               "constants", "emission_strength", "glass", "error", "notes", "seconds")
             if k in r}
        a["prims"] = [_prim(root_prim, n) for n in r.get("material_names", [])]
        atl.append(a)
    sidecar["material_atlases"] = atl
    sidecar["material_bake"] = {"seconds": result.get("seconds"), "device": result.get("device"),
                                "bakes": result.get("bakes"), "cache_hits": result.get("cache_hits"),
                                "counts": result.get("counts")}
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
         % (result.get("seconds"), result.get("bakes"), result.get("device"), result.get("cache_hits")), ""]
    rows = sorted(result["materials"].items(), key=lambda kv: -float(kv[1].get("seconds") or 0))
    L += ["| material | kind | mode | seconds | textures | note |", "| --- | --- | --- | --- | --- | --- |"]
    for name, e in rows:
        tex = ", ".join(sorted((e.get("textures") or {}).keys()))
        if e.get("variants"):
            tex = "%d variants" % len(e["variants"])
        elif e.get("mode") == "mesh":
            tex = "%d atlases" % len(e.get("atlases") or [])
        note = e.get("reason") or e.get("why") or "; ".join(e.get("notes") or [])
        L.append("| %s | %s | %s | %s | %s | %s |" % (name, e["kind"], e.get("mode", ""), e.get("seconds", ""),
                                                     tex, note.replace("|", "/")[:120]))
    L.append("")
    if result.get("warnings"):
        L += ["### Bake warnings"] + ["- " + w for w in result["warnings"]] + [""]
    return L
