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


def build_sidecar(*, blender, scene, units, exported_at, usd, objects, lights, materials,
                  cameras, sounds):
    return {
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


# `materials` kinds: principled (exported as it is), baked (a texture set written under
# textures/, or per-mesh atlases), fallback (could not bake: base colour only, and why),
# other (not Principled, export run with the bake off).
MATERIAL_KINDS = ("principled", "baked", "fallback", "other")
TEXTURE_CHANNELS = ("base_color", "roughness", "metallic", "normal", "emission", "opacity")


def _rel_path_ok(p):
    return isinstance(p, str) and p and not p.startswith("/") and "\\" not in p and ":" not in p


def validate_material(name, m):
    errs = []
    kind = m.get("kind")
    if kind not in MATERIAL_KINDS:
        return ["material %s: kind must be one of %s, got %r" % (name, "|".join(MATERIAL_KINDS), kind)]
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
    if not isinstance(sc["cameras"], list):
        errs.append("cameras must be a list")
    else:
        actives = [c for c in sc["cameras"] if c.get("active")]
        if sc["cameras"] and (len(actives) > 1 or (actives and not sc["cameras"][0].get("active"))):
            errs.append("the active camera must come first, and only once")
    if not isinstance(sc["sounds"], list):
        errs.append("sounds must be a list")
    else:
        for s in sc["sounds"]:
            for k in ("name", "file", "volume", "distance_max", "position"):
                if k not in s:
                    errs.append("sound %s: missing %s" % (s.get("name"), k))
    return errs
