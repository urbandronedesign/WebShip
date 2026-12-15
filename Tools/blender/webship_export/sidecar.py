"""WebShip Blender sidecar: the pure-Python half (no bpy), unit-testable anywhere.

`webship_blender.json` is the contract between the Blender export and the Unreal
intake (docs: Docs/PLAN_BLENDER.md section 3).  Everything here takes plain values,
so the same rules run in the add-on, the headless entry and the tests.
"""
import re

SCHEMA = 1
SIDECAR_NAME = "webship_blender.json"

# Order matters: when a collection name holds several keywords, the first wins.
ROLES = ("hide", "glass", "vegetation", "people", "grabbable", "backdrop")
ROLE_NONE = "none"
ROLE_PROPERTY = "webship_role"
# A mirrored placement (negative scale) is a warning for the intake unless the artist says it is meant:
# this custom property on the object or on one of its collections (nearest wins), or "mirror_ok" in a collection name.
MIRROR_OK_PROPERTY = "webship_mirror_ok"
MIRROR_OK_WORD = "mirror_ok"


def role_from_names(names):
    """Role from collection names, nearest collection FIRST.

    The nearest collection that names a role wins; inside one name the order of ROLES wins.
    """
    for name in names:
        low = (name or "").lower()
        for role in ROLES:
            if role in low:
                return role
    return ROLE_NONE


def normalize_role(value):
    """A custom property value -> a known role, or None when it is not one."""
    low = str(value or "").strip().lower()
    return low if low in ROLES or low == ROLE_NONE else None


def normalize_flag(value):
    """A custom property value -> True / False, or None when the property is not set (or means nothing)."""
    if value is None:
        return None
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on", "ok"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
        return None
    try:
        return bool(value)
    except (TypeError, ValueError):
        return None


def mirror_ok_from_names(names):
    """True when a collection name carries the word `mirror_ok` (case-insensitive)."""
    return any(MIRROR_OK_WORD in (n or "").lower() for n in names)


def opacity_entry(constant=None, texture=None, vmin=None, vmean=None):
    """A material row's `opacity`: {"constant": v} (a single value), or {"texture": rel, "min": a, "mean": b}
    (opacity comes from a map; min / mean over the pixels it covers).  1.0 = opaque."""
    if texture:
        return {"texture": texture, "min": round(float(vmin), 4), "mean": round(float(vmean), 4)}
    return {"constant": round(float(1.0 if constant is None else constant), 4)}


def opacity_value(op, constants=None):
    """The opacity a reader should judge a material by: constant, else the texture's mean, else the legacy
    constants.opacity, else 1.0 (opaque).  Never raises on a malformed row."""
    try:
        if isinstance(op, dict):
            if op.get("constant") is not None:
                return float(op["constant"])
            if op.get("mean") is not None:
                return float(op["mean"])
        legacy = (constants or {}).get("opacity")
        return float(legacy) if legacy is not None else 1.0
    except (TypeError, ValueError):
        return 1.0


def transmission_entry(value, linked=False):
    """A material row's `transmission` (optional, added after schema 1 shipped): how much of the surface lets light
    through like glass, 0..1.  A Principled BSDF's Transmission Weight (a linked one counts as 1: a map is not read
    here, and the bake already treats it as glass); a baked Glass / Refraction BSDF is 1.  None for 0 (not written)."""
    v = 1.0 if linked else max(0.0, min(1.0, float(value or 0.0)))
    return round(v, 4) if v > 0.0 else None


def safe_prim_name(name, mode="replace"):
    """Blender's USD prim naming (TfMakeValidIdentifier): anything outside [A-Za-z0-9_]
    becomes '_'.  A leading digit is replaced ('replace', what 5.3 does) or prefixed ('prefix')."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", name or "")
    if not s:
        return "_"
    if s[0].isdigit():
        s = ("_" + s) if mode == "prefix" else ("_" + s[1:])
    return s


def prim_path(root, chain, data_name=None):
    """Prim path of an object: root + each ancestor name + the object, then (optionally)
    the child prim Blender names after the DATA block (mesh / light / camera)."""
    parts = [safe_prim_name(n) for n in chain]
    if data_name is not None:
        parts.append(safe_prim_name(data_name))
    return (root.rstrip("/") + "/" + "/".join(parts)) if parts else root


def match_instance_lights(lamps, cands, inst_path, claimed):
    """Which prim of the written stage is each lamp of an instanced collection, for ONE placement of it.

    lamps: [(lamp object name, light data name)]; cands: [(xform path, light prim path)] of the lights seen through
    this instance (instance proxies); inst_path: the instance's own prim path; claimed: a set shared by the caller,
    so a prim is given to one lamp only.  Returns, per lamp in order, (xform path, light prim path, found).

    Blender names the lamp's Xform after the object (a second 'Point.001' sibling gets a numeric suffix, and the
    USD writer may add its own: 'Point_001_9'), and the light prim after the DATA block ('Point'), so the passes go
    from exact to loose and a prim claimed by an exact match is never taken by a looser one.  A lamp with no
    candidate gets the path Blender would have written ('found' False): the caller warns."""
    def last(path):
        return path.rstrip("/").rsplit("/", 1)[-1]

    out = [None] * len(lamps)
    def take(i, cand):
        claimed.add(cand[1])
        out[i] = (cand[0], cand[1], True)

    for tier in range(3):
        for i, (obj, data) in enumerate(lamps):
            if out[i] is not None:
                continue
            xn, dn = safe_prim_name(obj), safe_prim_name(data)
            for cand in cands:
                if cand[1] in claimed:
                    continue
                cx, cd = last(cand[0]), last(cand[1])
                if tier == 0 and cx == xn and cd == dn:
                    take(i, cand); break
                if tier == 1 and cd == dn and re.fullmatch(re.escape(xn) + r"(_\d+)+", cx):
                    take(i, cand); break
                if tier == 2 and cd == dn:
                    take(i, cand); break
    for i, (obj, data) in enumerate(lamps):
        if out[i] is None:
            xf = prim_path(inst_path, [obj])
            out[i] = (xf, prim_path(inst_path, [obj], data), False)
    return out


def light_entry(kind, energy, color, size=None, spread_deg=None, prim=None, blend=None):
    """One `lights` row.  power_w is Blender's lamp power in watts; for a SUN it is the
    strength in W/m2 (the intake converts both, the USD numbers are not trusted)."""
    row = {
        "type": kind,
        "power_w": round(float(energy), 6),
        "color": [round(float(c), 6) for c in color[:3]],
        "size": None if size is None else (
            [round(float(s), 6) for s in size] if isinstance(size, (list, tuple)) else round(float(size), 6)),
        "spread_deg": None if spread_deg is None else round(float(spread_deg), 4),
        "prim": prim,
    }
    if blend is not None:
        row["spot_blend"] = round(float(blend), 4)
    return row


WORLD_KINDS = ("color", "hdri", "complex")


def world_entry(kind, color=(0.0, 0.0, 0.0), strength=0.0, hdri=None, rotation_deg=0.0):
    """The `world` row: what the scene's world lights with, in Blender units (the intake converts it with the lamps'
    factor, usd_intake.blender_sky).  kind "color": a Background colour x strength; "hdri": an equirectangular image
    (absolute path) x strength, turned rotation_deg about Z; "complex": a node tree neither of those (not reproduced)."""
    if kind not in WORLD_KINDS:
        raise ValueError("world kind %r: one of %s" % (kind, WORLD_KINDS))
    return {"kind": kind, "color": [round(float(c), 6) for c in list(color)[:3]], "strength": round(float(strength), 6),
            "hdri": hdri, "rotation_deg": round(float(rotation_deg), 4)}


def build_sidecar(*, blender, scene, units, exported_at, usd, objects, lights, materials,
                  cameras, sounds, stats=None, world=None, lightmaps=None, look=None):
    out = {
        "schema": SCHEMA,
        "blender": blender,
        "scene": scene,
        "units": units,
        "exported_at": exported_at,
        "usd": usd,
        "objects": objects,
        "lights": lights,
        "materials": materials,
        "cameras": cameras,
        "sounds": sounds,
    }
    if stats is not None:
        out["stats"] = stats
    if world is not None:
        out["world"] = world
    if lightmaps is not None:
        out["lightmaps"] = lightmaps
    if look is not None:
        out["look"] = look
    return out


# The scene's Cycles render settings (Render Properties), as the light bake uses them when its settings come from the
# scene (light_bake.py preset "scene", the default): `render` in the sidecar, `render` in a bake job, `settings.render`
# in bake.json.  LIGHT_PATH_KEYS are applied explicitly in the bake session (every bake, a preset too: they are the
# scene's light, not a quality knob); samples / denoise / device only when the settings come from the scene.
LIGHT_PATH_KEYS = ("max_bounces", "diffuse_bounces", "glossy_bounces", "transmission_bounces", "volume_bounces",
                   "transparent_max_bounces", "sample_clamp_direct", "sample_clamp_indirect", "caustics_reflective",
                   "caustics_refractive", "blur_glossy", "use_fast_gi", "ao_bounces_render")
RENDER_KEYS = ("samples", "use_adaptive_sampling", "adaptive_threshold", "adaptive_min_samples", "use_denoising",
               "denoiser", "device") + LIGHT_PATH_KEYS
_RENDER_INT = {"samples", "adaptive_min_samples", "max_bounces", "diffuse_bounces", "glossy_bounces",
               "transmission_bounces", "volume_bounces", "transparent_max_bounces", "ao_bounces_render"}
_RENDER_FLOAT = {"adaptive_threshold", "sample_clamp_direct", "sample_clamp_indirect", "blur_glossy"}
_RENDER_BOOL = {"use_adaptive_sampling", "use_denoising", "caustics_reflective", "caustics_refractive", "use_fast_gi"}
COMPUTE_TYPES = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")


def render_row(cycles, compute_type=None):
    """The render settings of a scene's `cycles` block (or any object with those attributes) as a plain dict;
    compute_type = the session's Cycles compute device type (a user preference, not in the .blend: None when unknown
    or "NONE").  Keys the Blender version lacks are left out.  Pure (getattr only)."""
    out = {}
    for k in RENDER_KEYS:
        if not hasattr(cycles, k):
            continue
        v = getattr(cycles, k)
        if k in _RENDER_INT:
            v = int(v)
        elif k in _RENDER_FLOAT:
            v = round(float(v), 6)
        elif k in _RENDER_BOOL:
            v = bool(v)
        else:
            v = str(v)
        out[k] = v
    ct = str(compute_type or "").upper()
    out["compute_type"] = ct if ct in COMPUTE_TYPES else None
    return out


def validate_render(r):
    """Problems with a `render` row (render_row's shape; every key optional, none unknown)."""
    if not isinstance(r, dict):
        return ["render must be an object"]
    errs = []
    for k, v in r.items():
        if k == "compute_type":
            if v is not None and v not in COMPUTE_TYPES:
                errs.append("render.compute_type %r: null or one of %s" % (v, ", ".join(COMPUTE_TYPES)))
        elif k == "device":
            if v not in ("CPU", "GPU"):
                errs.append("render.device %r: CPU or GPU" % (v,))
        elif k == "denoiser":
            if not isinstance(v, str):
                errs.append("render.denoiser must be a string")
        elif k in _RENDER_INT:
            if not isinstance(v, int) or isinstance(v, bool) or v < (1 if k == "samples" else 0):
                errs.append("render.%s %r: an integer >= %d" % (k, v, 1 if k == "samples" else 0))
        elif k in _RENDER_FLOAT:
            if not _is_num(v) or v < 0:
                errs.append("render.%s %r: a number >= 0" % (k, v))
        elif k in _RENDER_BOOL:
            if not isinstance(v, bool):
                errs.append("render.%s must be true or false" % k)
        else:
            errs.append("render: unknown key %s" % k)
    return errs


def validate_look(lk):
    """`look` is optional (added after schema 1 shipped, Docs/PLAN_BLENDER_BAKE.md L1; webship_export/look.py): how
    Blender displays the scene (view transform, look, exposure, gamma, display, curves, white balance, film
    transparency, compositor) and the 3D LUT of that display chain baked next to the USD (lut: null when not baked)."""
    if not isinstance(lk, dict):
        return ["look must be an object"]
    errs = []
    for k in ("view_transform", "look", "display_device"):
        if not (isinstance(lk.get(k), str) and lk[k]):
            errs.append("look.%s must be a non-empty string" % k)
    for k in ("exposure", "gamma"):
        if not _is_num(lk.get(k)):
            errs.append("look.%s must be a number" % k)
    if _is_num(lk.get("gamma")) and lk["gamma"] <= 0:
        errs.append("look.gamma must be over 0")
    for k in ("use_curve_mapping", "film_transparent"):
        if not isinstance(lk.get(k), bool):
            errs.append("look.%s must be a bool" % k)
    cv = lk.get("curve")
    if lk.get("use_curve_mapping") is True:
        if not (isinstance(cv, dict) and isinstance(cv.get("curves"), list) and len(cv["curves"]) == 4
                and all(isinstance(c, list) and len(c) >= 2 and all(isinstance(p, list) and len(p) == 2
                                                                  and all(_is_num(x) for x in p) for p in c)
                        for c in cv["curves"])):
            errs.append("look.curve needs 4 curves (combined, R, G, B) of [x, y] points when use_curve_mapping")
    wb = lk.get("white_balance")
    if wb is not None and not (isinstance(wb, dict) and _is_num(wb.get("temperature")) and _is_num(wb.get("tint"))):
        errs.append("look.white_balance must be null or {temperature, tint}")
    comp = lk.get("compositor")
    if not (isinstance(comp, dict) and isinstance(comp.get("used"), bool) and isinstance(comp.get("glare"), list)
            and isinstance(comp.get("not_reproduced"), list)):
        errs.append("look.compositor needs used (bool), glare (list), not_reproduced (list)")
    lut = lk.get("lut")
    if lut is not None:
        if not isinstance(lut, dict):
            return errs + ["look.lut must be null or an object"]
        if not _rel_path_ok(lut.get("file")):
            errs.append("look.lut.file must be a relative path")
        n = lut.get("size")
        if not (isinstance(n, int) and not isinstance(n, bool) and 2 <= n <= 256):
            errs.append("look.lut.size must be an integer in 2..256")
        sh = lut.get("shaper")
        if not (isinstance(sh, dict) and sh.get("kind") == "log2" and _is_num(sh.get("lo")) and _is_num(sh.get("hi"))
                and sh["hi"] > sh["lo"]):
            errs.append("look.lut.shaper must be {kind: log2, lo, hi} with hi over lo")
        if lut.get("encoding") != "srgb8":
            errs.append("look.lut.encoding must be srgb8")
        if not isinstance(lut.get("includes_exposure"), bool):
            errs.append("look.lut.includes_exposure must be a bool")
    return errs


def validate_lightmaps(lm):
    """`lightmaps` is optional (added after schema 1 shipped: a reader without it generates lightmap UVs as before):
    the lightmap UV set the add-on made (lightmap_uv.py) and, per mesh prim NAME, its resolution, the smallest one its
    placements get, its UV area (the intake finds the channel by it) and the mesh's UV primvar names."""
    if not isinstance(lm, dict):
        return ["lightmaps must be an object"]
    errs = []
    uv_set = lm.get("uv_set")
    if not isinstance(uv_set, str) or not uv_set:
        errs.append("lightmaps.uv_set must be the UV set's name")
    meshes = lm.get("meshes")
    if not isinstance(meshes, dict):
        return errs + ["lightmaps.meshes must be an object"]
    for name, m in meshes.items():
        if not isinstance(m, dict):
            errs.append("lightmaps.meshes[%s] must be an object" % name)
            continue
        for k in ("res", "res_min"):
            v = m.get(k)
            if not (isinstance(v, int) and not isinstance(v, bool) and v >= 4):
                errs.append("lightmaps.meshes[%s].%s must be an integer >= 4" % (name, k))
        if isinstance(m.get("res"), int) and isinstance(m.get("res_min"), int) and m["res_min"] > m["res"]:
            errs.append("lightmaps.meshes[%s]: res_min over res" % name)
        a = m.get("uv_area")
        if not (_is_num(a) and 0 < a <= 1.0 + 1e-6):
            errs.append("lightmaps.meshes[%s].uv_area must be in (0, 1]" % name)
        if not (isinstance(m.get("uv_sets"), list) and uv_set in m["uv_sets"]):
            errs.append("lightmaps.meshes[%s].uv_sets must list %s" % (name, uv_set))
    if not isinstance(lm.get("failed", {}), dict):
        errs.append("lightmaps.failed must be an object")
    return errs


# `materials` kinds: principled (exported as it is), baked (a texture set written under
# textures/, or per-mesh atlases), fallback (could not bake: base colour only, and why),
# other (not Principled, export run with the bake off).
MATERIAL_KINDS = ("principled", "baked", "fallback", "other")
TEXTURE_CHANNELS = ("base_color", "roughness", "metallic", "normal", "emission", "opacity")


def _rel_path_ok(p):
    return isinstance(p, str) and p and not p.startswith("/") and "\\" not in p and ":" not in p


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _vec3(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_is_num(x) for x in v)


def _validate_opacity(name, op):
    """`opacity` is optional (added after schema 1 shipped); when there it is {constant} or {texture, min, mean}."""
    if op is None:
        return []
    if not isinstance(op, dict):
        return ["material %s: opacity must be an object" % name]
    if "constant" in op:
        ok = _is_num(op["constant"]) and 0.0 <= op["constant"] <= 1.0
        return [] if ok else ["material %s: opacity.constant must be a number in 0..1" % name]
    errs = []
    if not _rel_path_ok(op.get("texture")):
        errs.append("material %s: opacity needs constant, or a relative texture path" % name)
    for k in ("min", "mean"):
        if not (_is_num(op.get(k)) and 0.0 <= op[k] <= 1.0):
            errs.append("material %s: opacity.%s must be a number in 0..1" % (name, k))
    return errs


def validate_stats(stats):
    """`stats` is optional; the counts a reader needs to skip the stage."""
    if not isinstance(stats, dict):
        return ["stats must be an object"]
    errs = []
    for k in ("meshes_unique", "triangles_unique", "triangles_placed", "placed_copies"):
        if not (isinstance(stats.get(k), int) and not isinstance(stats.get(k), bool) and stats[k] >= 0):
            errs.append("stats.%s must be a non-negative integer" % k)
    for name, b in (stats.get("blocks") or {}).items():
        if not (isinstance(b, dict) and isinstance(b.get("triangles"), int) and isinstance(b.get("copies"), int)):
            errs.append("stats.blocks[%s] needs integer triangles and copies" % name)
    return errs


def validate_material(name, m):
    errs = []
    kind = m.get("kind")
    if kind not in MATERIAL_KINDS:
        return ["material %s: kind must be one of %s, got %r" % (name, "|".join(MATERIAL_KINDS), kind)]
    errs.extend(_validate_opacity(name, m.get("opacity")))
    if "transmission" in m and not (_is_num(m["transmission"]) and 0.0 <= m["transmission"] <= 1.0):
        errs.append("material %s: transmission must be a number in 0..1" % name)
    for v in m.get("variants") or []:
        errs.extend(_validate_opacity(name, v.get("opacity")))
    if kind == "fallback" and not m.get("reason"):
        errs.append("material %s: a fallback needs a reason" % name)
    if kind == "baked":
        sets = [m] + list(m.get("variants") or [])
        if not (m.get("atlases") or any(isinstance(s.get("textures"), dict) for s in sets)):
            errs.append("material %s: baked needs textures, variants or atlases" % name)
        for s in sets:
            for ch, p in (s.get("textures") or {}).items():
                if ch not in TEXTURE_CHANNELS:
                    errs.append("material %s: unknown texture channel %r" % (name, ch))
                if not _rel_path_ok(p):
                    errs.append("material %s: texture path %r must be relative, with /" % (name, p))
    return errs


def _probe_place():
    """probe_place.py (the `probes` block's rules), in the package or loaded beside this file (the tests load sidecar.py
    on its own)."""
    try:
        from . import probe_place
        return probe_place
    except ImportError:
        import importlib.util
        import os
        spec = importlib.util.spec_from_file_location("ws_probe_place", os.path.join(os.path.dirname(__file__), "probe_place.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m


def _variants_spec():
    """variants_spec.py (the `variants` block's rules), in the package or beside this file, as _probe_place."""
    try:
        from . import variants_spec
        return variants_spec
    except ImportError:
        import importlib.util
        import os
        spec = importlib.util.spec_from_file_location("ws_variants_spec", os.path.join(os.path.dirname(__file__), "variants_spec.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m


def validate_sidecar(sc):
    """Return a list of problems (empty = valid).  Checks shape only, not the stage."""
    errs = []
    if not isinstance(sc, dict):
        return ["sidecar is not an object"]
    if sc.get("schema") != SCHEMA:
        errs.append("schema must be %d, got %r" % (SCHEMA, sc.get("schema")))
    for k in ("blender", "scene", "units", "exported_at", "objects", "lights", "materials",
              "cameras", "sounds"):
        if k not in sc:
            errs.append("missing key: " + k)
    if errs:
        return errs
    units = sc["units"]
    if not isinstance(units, dict) or "system" not in units or "scale_length" not in units:
        errs.append("units needs system and scale_length")
    for path, o in sc["objects"].items():
        if not str(path).startswith("/"):
            errs.append("object key is not a prim path: %r" % path)
        if o.get("role") != ROLE_NONE and o.get("role") not in ROLES:
            errs.append("object %s: unknown role %r" % (path, o.get("role")))
        if not isinstance(o.get("frozen_from_rig"), bool):
            errs.append("object %s: frozen_from_rig must be a bool" % path)
        for k in ("mirrored", "mirror_ok"):
            if k in o and not isinstance(o[k], bool):
                errs.append("object %s: %s must be a bool" % (path, k))
        for k in ("position_m", "bounds_m"):
            if k in o and not _vec3(o[k]):
                errs.append("object %s: %s must be 3 numbers" % (path, k))
        for i, part in enumerate(o.get("parts") or []):
            if not (isinstance(part, dict) and isinstance(part.get("triangles"), int) and _vec3(part.get("position_m"))
                    and _vec3(part.get("bounds_m")) and isinstance(part.get("prim"), str)):
                errs.append("object %s: parts[%d] needs prim, triangles, position_m, bounds_m" % (path, i))
        if "triangles" in o and not (isinstance(o["triangles"], int) and not isinstance(o["triangles"], bool)
                                     and o["triangles"] >= 0):
            errs.append("object %s: triangles must be a non-negative integer" % path)
    for name, l in sc["lights"].items():
        if l.get("type") not in ("SUN", "POINT", "SPOT", "AREA"):
            errs.append("light %s: unknown type %r" % (name, l.get("type")))
        for k in ("power_w", "color", "prim"):
            if k not in l:
                errs.append("light %s: missing %s" % (name, k))
    for name, m in sc["materials"].items():
        errs.extend(validate_material(name, m))
    for a in sc.get("material_atlases") or []:
        if not a.get("mesh"):
            errs.append("material atlas without a mesh")
        if not a.get("error") and not isinstance(a.get("textures"), dict):
            errs.append("material atlas %s: textures must be an object" % a.get("mesh"))
        for p in (a.get("textures") or {}).values():
            if not _rel_path_ok(p):
                errs.append("material atlas %s: texture path %r must be relative, with /" % (a.get("mesh"), p))
    w = sc.get("world")
    if w is not None:
        if not isinstance(w, dict) or w.get("kind") not in WORLD_KINDS:
            errs.append("world: kind must be one of %s" % (WORLD_KINDS,))
        elif not (_vec3(w.get("color")) and _is_num(w.get("strength"))):
            errs.append("world: needs color (3 numbers) and strength")
        elif w["kind"] == "hdri" and not isinstance(w.get("hdri"), str):
            errs.append("world: kind hdri needs the image path")
    if not isinstance(sc["cameras"], list):
        errs.append("cameras must be a list")
    else:
        for c in sc["cameras"]:
            for k in ("position_m", "rotation_deg"):
                if k in c and not _vec3(c[k]):
                    errs.append("camera %s: %s must be 3 numbers" % (c.get("name"), k))
        actives = [c for c in sc["cameras"] if c.get("active")]
        if sc["cameras"] and (len(actives) > 1 or (actives and not sc["cameras"][0].get("active"))):
            errs.append("the active camera must come first, and only once")
    if "stats" in sc:
        errs.extend(validate_stats(sc["stats"]))
    if "lightmaps" in sc:
        errs.extend(validate_lightmaps(sc["lightmaps"]))
    if "look" in sc:
        errs.extend(validate_look(sc["look"]))
    if "render" in sc:
        errs.extend(validate_render(sc["render"]))
    if "probes" in sc:
        errs.extend(_probe_place().validate_probes(sc["probes"]))
    if "variants" in sc:          # the artist's variant groups (variants_spec.py; the intake writes variants.json from them)
        errs.extend(_variants_spec().validate_variants(sc["variants"]))
    if not isinstance(sc["sounds"], list):
        errs.append("sounds must be a list")
    else:
        for s in sc["sounds"]:
            for k in ("name", "file", "volume", "distance_max", "position"):
                if k not in s:
                    errs.append("sound %s: missing %s" % (s.get("name"), k))
    return errs
