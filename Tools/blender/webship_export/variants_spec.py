"""WebShip for Blender, Variants: the pure-Python half (no bpy), unit-testable anywhere.

The artist's variant groups (the add-on's Variants section, `variants.py`) travel in the sidecar as `variants`:

    "variants": {
      "groups": [ {"name": "Floor", "target": "<Blender material>", "default": 0,
                   "options": [ {"name": "Oak", "material": null}, {"name": "Marble", "material": "<Blender material>"} ]} ],
      "grabbable": ["SM_Cup", "SM_Orange*"],
      "library": [ {"material": "<Blender material>", "object": "WS_MatLib_0_sw", "prim": "/root/WS_MatLib_0_sw"} ]
    }

- a group swaps every mesh slot that wears its target material; an option with material null is the original;
  `default` is the option shown when the scene opens (0 = the first, usually the original);
- grabbable: node / mesh name wildcards, the same patterns as variants.json (grab.js, the Quest APK);
- library: the material SWATCHES the export adds for the option materials (a 1-quad mesh each, `LIBRARY_PREFIX`). An
  option material nothing in the scene wears would otherwise never reach the USD (Blender writes only the materials its
  meshes use), so Unreal would not import it and the viewer would show the option as "(n/a)". The swatch wears the
  option material through the material bake (a procedural material becomes textures like any other) and the USD; the
  Unreal intake reads the material off the swatch's actor and deletes the actor, so the level never has it.

The Unreal intake turns this block into <Project>/WebShip/variants.json (webship/usd_intake.py apply_variants), with the
Blender material names resolved to the Unreal materials the import made.
"""
import math
import re

LIBRARY_PREFIX = "WS_MatLib_"           # swatch object names (USD prims /root/WS_MatLib_<n>); the same prefix everywhere: usd_intake,
                                        # the glTF export's library (gltf_scene.py), compress.mjs and the viewer (material_library.js)
LIBRARY_PROPERTY = "webship_matlib"     # the swatch's custom property: the option material it carries
# a swatch's name ends in a letter: Unreal's USD importer adds _<n> counters to prim, asset and instance names (Vol3:
# WS_MatLib_1's per-mesh bake became MI_..._WS_MatLib_1_TwoSided, read back as another swatch's), so a name ending in a
# number cannot be told from a counter
SWATCH_SUFFIX = "_sw"
ORIGINAL = "Original"                   # the first option of a new group: the target as it is
SWATCH_MIN_M, SWATCH_MAX_M = 0.05, 20.0


def short_name(material_name):
    """'MI_Floor_Oak' / 'M_Floor_Oak.001' -> 'Floor Oak' (variants_edit.short_name's rule, plus Blender's .001)."""
    name = re.sub(r"\.\d{3}$", "", str(material_name or ""))
    for prefix in ("MI_", "M_", "MAT_", "MA_"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name.replace("_", " ").strip() or str(material_name or "")


def default_group_name(material_name, object_name=None):
    """A new group's name: its target material's short name, else the object's."""
    return short_name(material_name) if material_name else short_name(object_name or "Group")


def unique_name(name, taken):
    """name, or 'name 2', 'name 3' ... when taken (case-insensitive)."""
    low = {str(t).lower() for t in taken}
    if str(name).lower() not in low:
        return name
    n = 2
    while ("%s %d" % (name, n)).lower() in low:
        n += 1
    return "%s %d" % (name, n)


def swatch_side_m(world_area_m2, uv_area):
    """Side of the square swatch, in metres, for an option material: the target's metres per UV unit (sqrt of its faces'
    world area over their UV area), so a material baked in UV space on the swatch gets the resolution it would get on
    the target (material_bake sizes a UV-mode bake by its users' metres per UV unit). 1 m when the target has no UV
    area; clamped to SWATCH_MIN_M..SWATCH_MAX_M."""
    try:
        w, u = float(world_area_m2), float(uv_area)
    except (TypeError, ValueError):
        return 1.0
    if not (w > 0 and u > 1e-12):
        return 1.0
    return round(min(SWATCH_MAX_M, max(SWATCH_MIN_M, math.sqrt(w / u))), 4)


def swatch_name(n):
    """The n-th swatch's object (and mesh) name: WS_MatLib_<n>_sw."""
    return "%s%d%s" % (LIBRARY_PREFIX, n, SWATCH_SUFFIX)


def library_materials(groups):
    """The option materials that get a swatch, each once, in group / option order (null options and missing targets
    left out: a group without a target is not exported)."""
    out = []
    for g in groups or []:
        if not g.get("target"):
            continue
        for o in g.get("options") or []:
            m = o.get("material")
            if m and m not in out:
                out.append(m)
    return out


def sidecar_block(groups, grabbable=None, library=None):
    """The sidecar's `variants` from plain groups [{name, target, default, options: [{name, material}]}]: a group
    without a target or with fewer than two options is dropped (reported in `skipped`); option names are made unique
    inside a group; default clamped to the options. grabbable: patterns (blank and repeated ones dropped)."""
    out, skipped = [], []
    for g in groups or []:
        name = str(g.get("name") or "").strip() or default_group_name(g.get("target"))
        if not g.get("target"):
            skipped.append({"group": name, "why": "no target material"})
            continue
        opts, names = [], []
        for o in g.get("options") or []:
            mat = o.get("material") or None
            if mat == g["target"]:
                mat = None                              # the target picked as an option is the original
            on = unique_name(str(o.get("name") or "").strip() or (short_name(mat) if mat else ORIGINAL), names)
            names.append(on)
            opts.append({"name": on, "material": mat})
        if len(opts) < 2:
            skipped.append({"group": name, "why": "fewer than two options"})
            continue
        d = g.get("default") or 0
        d = int(d) if isinstance(d, (int, float)) and 0 <= int(d) < len(opts) else 0
        out.append({"name": name, "target": g["target"], "default": d, "options": opts})
    pats = []
    for p in grabbable or []:
        p = str(p or "").strip()
        if p and p not in pats:
            pats.append(p)
    block = {"groups": out, "grabbable": pats, "library": list(library or [])}
    if skipped:
        block["skipped"] = skipped
    return block


def validate_variants(v):
    """Problems of a sidecar `variants` block (empty list = valid)."""
    if not isinstance(v, dict):
        return ["variants must be an object"]
    errs = []
    groups = v.get("groups")
    if not isinstance(groups, list):
        errs.append("variants.groups must be a list")
        groups = []
    for i, g in enumerate(groups):
        if not isinstance(g, dict):
            errs.append("variants.groups[%d] is not an object" % i)
            continue
        if not isinstance(g.get("name"), str) or not g["name"]:
            errs.append("variants.groups[%d] needs a name" % i)
        if not isinstance(g.get("target"), str) or not g["target"]:
            errs.append("variants.groups[%d] needs a target material name" % i)
        opts = g.get("options")
        if not isinstance(opts, list) or len(opts) < 2:
            errs.append("variants.groups[%d] needs at least two options" % i)
            opts = []
        for k, o in enumerate(opts):
            if not (isinstance(o, dict) and isinstance(o.get("name"), str)
                    and (o.get("material") is None or isinstance(o.get("material"), str))):
                errs.append("variants.groups[%d].options[%d] needs a name and a material name or null" % (i, k))
        d = g.get("default", 0)
        if not (isinstance(d, int) and not isinstance(d, bool) and 0 <= d < max(1, len(opts))):
            errs.append("variants.groups[%d].default must be an option index" % i)
    if not (isinstance(v.get("grabbable", []), list) and all(isinstance(p, str) for p in v.get("grabbable", []))):
        errs.append("variants.grabbable must be a list of patterns")
    for i, s in enumerate(v.get("library") or []):
        if not (isinstance(s, dict) and isinstance(s.get("material"), str) and isinstance(s.get("object"), str)
                and str(s.get("object")).startswith(LIBRARY_PREFIX)):
            errs.append("variants.library[%d] needs material and an object named %s*" % (i, LIBRARY_PREFIX))
    return errs
