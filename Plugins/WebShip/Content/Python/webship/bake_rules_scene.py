"""Bake rules about the scene as a whole: mirrored / duplicated meshes, emissive and two-sided surfaces, lamps, world
settings, material albedo, LOD lightmap UVs (bake audit v2, step 5a). bake_rules.py holds the engine and the mesh /
UV rules; this module registers its rules and actions into bake_rules.RULES / ACTIONS when imported (bake_rules
imports it last), and adds its facts through scene_facts(), called at the end of bake_rules.collect().

Facts live in ctx.world_facts["scene"] (JSON-safe, so a recorded level replays without Unreal):
  comps          one entry (or None) per ctx.components, same order: world pose, thin extent, lightmass flags, hidden,
                 material paths, "bp" (built by a Blueprint construction script). Kept here and not in CompFacts so
                 bake_rules' COMP_KEYS stays untouched.
  materials      material path -> {"root", "tint", "textured", "emissive"} (WebShip master instances only)
  lod_uv_follow  mesh key -> {"lods": {"n": {"follows": bool, "off": share}}, "lod": t, "follow": bool}: does each
                 LOD n >= 1's lightmap UVs follow LOD0's (bake_rules.lod_follow_of, sampled), for every lightmapped
                 multi-LOD mesh on a deep audit (step 3f: Lightmass bakes and rates every LOD); t = the LOD the web
                 trim draws when it swaps the mesh (else None), "follow" its answer. Older recordings: {"lod", "follow"}
                 for the trim's LOD only (2026-12-11), or a bare bool for LOD1 (before).
  web_trim       {"max_tris", "play_plant_lod"}: web_trim.settings() when the facts were read
and the lights of world_facts["lights"] gain "cast_shadows" and "pos" (m).

Rows here have no texels and no index: they do not take a component out of the bake, so texel accounting and
`acted` ignore them. Units: light radii and positions in metres (as _light_facts), component poses in cm.
"""

from __future__ import annotations

import math

from webship import bake_rules
from webship.bake_rules import row as _bake_row

SHEET_MAX_TRIS = 12          # an open sheet: Serre_GRP01's 2-triangle "square" area-light plane
SHEET_THIN_CM = 2.0          # ... under 2 cm thick in one axis
INTENSITY_RATIO = 10.0       # a lamp 10x brighter than the dimmest of its type is an outlier
STATIONARY_MAX = 4           # Unreal draws at most 4 overlapping Stationary lights per pixel; the 5th is dropped
ALBEDO_HI, ALBEDO_LO, ALBEDO_M2 = 0.9, 0.03, 5.0
LAMP_TYPES = ("PointLight", "SpotLight", "RectLight")

CATEGORY_LABEL = {"geometry": "Geometry", "lights": "Lights and emissive surfaces", "materials": "Materials",
                  "settings": "Bake settings", "web": "Web export"}
ACTION_LABEL = {"emissive_static": "emissive lights the bake", "clamp_radius": "clamp the lamp radius to the level",
                "compress_lightmaps_off": "turn Compress Lightmaps off"}


# ------------------------------------------------------------------------------------------------------- facts

def _enum_light_comps(world):
    """(actor, light component) in the order bake_rules._light_facts lists them: same indices as world_facts lights."""
    import unreal
    from webship import effects
    out = []
    for a in list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Light)) + \
            list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SkyLight)):
        if effects.is_fx(a):
            continue            # an effect's light (effects.place): movable, never baked. Same skip in both enumerations
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight) \
            else a.get_component_by_class(unreal.LightComponent)
        if comp:
            out.append((a, comp))
    return out


def _rgb(v):
    if v is None:
        return None
    if hasattr(v, "r"):
        return [float(v.r), float(v.g), float(v.b)]
    return [float(x) for x in list(v)[:3]]


def _material_facts(mi):
    """{"root", "tint", "textured", "emissive"} of a WebShip master instance, else None (a plain Material or a foreign
    master: nothing readable). tint = TintColor (base colour = ColorMap x TintColor, materials._build_master);
    textured = ColorMap is not the white placeholder, so the tint alone is not the albedo. emissive = the largest of
    any Emissive* scalar / vector parameter, and LuminanceAmount x LuminanceFilter on M_WS_Emissive (its emissive
    output; the LuminanceFilterMap texture is taken as white)."""
    import unreal
    if not isinstance(mi, unreal.MaterialInstance):
        return None
    from webship import materials
    MEL = unreal.MaterialEditingLibrary
    root = materials._root(mi)
    rn = root.get_name()
    if not rn.startswith("M_WS_"):
        return None
    out = {"root": rn, "tint": None, "textured": False, "emissive": 0.0}
    sc = [str(n) for n in MEL.get_scalar_parameter_names(root)]
    vec = [str(n) for n in MEL.get_vector_parameter_names(root)]
    em = 0.0
    for n in sc:
        if n.startswith("Emissive"):
            em = max(em, float(MEL.get_material_instance_scalar_parameter_value(mi, n) or 0.0))
    for n in vec:
        if n.startswith("Emissive"):
            em = max(em, max(_rgb(MEL.get_material_instance_vector_parameter_value(mi, n)) or [0.0]))
    if rn == "M_WS_Emissive" and "LuminanceAmount" in sc and "LuminanceFilter" in vec:
        amount = float(MEL.get_material_instance_scalar_parameter_value(mi, "LuminanceAmount") or 0.0)
        em = max(em, amount * max(_rgb(MEL.get_material_instance_vector_parameter_value(mi, "LuminanceFilter"))
                                  or [0.0]))
    out["emissive"] = em
    if "TintColor" in vec:
        out["tint"] = _rgb(MEL.get_material_instance_vector_parameter_value(mi, "TintColor"))
    tex = MEL.get_material_instance_texture_parameter_value(mi, "ColorMap") if "ColorMap" in \
        [str(n) for n in MEL.get_texture_parameter_names(root)] else None
    out["textured"] = tex is not None and tex.get_name() != "T_WS_White"
    return out


def _bp_built(c) -> bool:
    """True when the component is created by the actor Blueprint's construction script. Unreal regenerates those from
    the Blueprint when the map loads, so a property written on one does not survive the save: Serre_GRP01's
    Area_light_2 (a DatasmithAreaLight_C plane, component NODE_AddStaticMeshComponent-0) passed its two-sided write,
    the re-read said True, and the row came back on the next audit; the 118 plain StaticMeshActor planes kept theirs
    (2026-12-11). creation_method is not exposed to Python (5.9: "Failed to find property"), so the test is the one
    the engine itself leaves on such components: a Blueprint-generated owner class and the construction-script node
    name prefix NODE_ (AddComponent nodes), or any non-root component of a Blueprint actor."""
    import unreal
    try:
        owner = c.get_owner()
        if owner is None or not isinstance(owner.get_class(), unreal.BlueprintGeneratedClass):
            return False
        return c.get_name().startswith("NODE_") or c != owner.root_component
    except Exception:  # noqa: BLE001 - facts, not a failure: the component reads as a plain one
        return False


def _comp_scene(cf: dict, mats: dict) -> dict | None:
    """Per-component scene facts of one StaticMeshComponent (Unreal). Pose / lightmass flags only for plain
    components (instance transforms are not recorded); material paths for all, and the WebShip materials read once."""
    c, m = cf["_component"], cf["_mesh"]
    if c is None:
        return None
    paths = []
    for x in c.get_materials():
        if not x:
            continue
        p = x.get_path_name()
        paths.append(p)
        if p not in mats:
            try:
                mats[p] = _material_facts(x)
            except Exception:  # noqa: BLE001 - facts, not a failure: the material stays unknown
                mats[p] = None
    out = {"mat_paths": paths, "bp": _bp_built(c)}
    if cf["instanced"]:
        return out
    t = c.get_world_transform()
    p, q, s = t.translation, t.rotation, t.scale3d
    out.update({"pos": [p.x, p.y, p.z], "quat": [q.x, q.y, q.z, q.w], "scale": [s.x, s.y, s.z],
                "hidden": bool(c.get_editor_property("hidden_in_game")) or not bool(c.get_editor_property("visible"))})
    ls = c.get_editor_property("lightmass_settings")
    out["two_sided"] = bool(ls.get_editor_property("use_two_sided_lighting"))
    out["emissive_static"] = bool(ls.get_editor_property("use_emissive_for_static_lighting"))
    out["thin_cm"] = None
    try:                                     # the mesh's own box at the world scale (the world AABB inflates a tilted sheet)
        ext = m.get_bounds().box_extent
        out["thin_cm"] = 2.0 * min(abs(ext.x * s.x), abs(ext.y * s.y), abs(ext.z * s.z))
    except Exception:  # noqa: BLE001
        pass
    return out


def scene_facts(world, ctx) -> None:
    """Read what this module's rules need into ctx.world_facts["scene"]. A no-op off Unreal, on a Ctx whose facts are
    already there (loaded from JSON), and for the "setup" purpose (it has no world facts). Unreal references the
    actions need go to ctx.scene_refs, never to the facts."""
    if not bake_rules.HAS_UNREAL or ctx.purpose != "audit" or "scene" in ctx.world_facts:
        return
    mats: dict = {}
    comps = [_comp_scene(cf, mats) for cf in ctx.components]
    scene = {"comps": comps, "materials": mats, "lod_uv_follow": {}}
    refs = {"lights": {}, "world_settings": world.get_world_settings()}
    wf_lights = ctx.world_facts.get("lights") or []
    for i, (a, comp) in enumerate(_enum_light_comps(world)):
        if i >= len(wf_lights) or wf_lights[i].get("label") != a.get_actor_label():
            break                            # _light_facts listed other actors: don't mismatch the rest
        e = wf_lights[i]
        try:
            e["cast_shadows"] = bool(comp.get_editor_property("cast_shadows"))
        except Exception:  # noqa: BLE001 - a sky light has the property too; anything else stays unread
            e["cast_shadows"] = None
        loc = comp.get_world_location()
        e["pos"] = [loc.x / 100.0, loc.y / 100.0, loc.z / 100.0]
        refs["lights"][i] = comp
    if ctx.deep:                             # one read per LOD of each lightmapped multi-LOD mesh (render data)
        from webship import web_trim
        wt = web_trim.settings()             # intake "web" over web_trim.DEFAULTS, as trim() reads it
        scene["web_trim"] = {"max_tris": int(wt["max_tris"]), "play_plant_lod": int(wt["play_plant_lod"])}
        cache: dict = {}
        seen: set = set()
        for cf in ctx.components:
            mf, key = cf["mf"], cf["mesh_key"]
            if not _lod_baked(cf) or cf["_mesh"] is None or key in seen:
                continue
            seen.add(key)
            mesh = cf["_mesh"]
            try:
                lods = {}
                for n in range(1, mesh.get_num_lods()):
                    f = bake_rules.lod_follow_of(mesh, n, cache)
                    if f and f["follows"] is not None:
                        lods[str(n)] = {"follows": bool(f["follows"]), "off": f["off_share"]}
                cache.pop(("lod0ref", mesh.get_path_name(),
                           int(mesh.get_editor_property("light_map_coordinate_index"))), None)
                e = {"lods": lods, "lod": None, "follow": None}
                if _trim_swaps(cf, scene["web_trim"]["max_tris"]):   # the LOD trim() would draw
                    t = web_trim._lod_under(mesh, scene["web_trim"]["max_tris"])
                    if t > 0 and str(t) in lods:
                        e["lod"], e["follow"] = t, lods[str(t)]["follows"]
                scene["lod_uv_follow"][key] = e
            except Exception:  # noqa: BLE001 - not measurable: no row
                pass
    ctx.world_facts["scene"] = scene
    ctx.scene_refs = refs


# ------------------------------------------------------------------------------------------------------ helpers

def _scene(ctx) -> dict:
    return ctx.world_facts.get("scene") or {}


def _cs(ctx, i: int) -> dict | None:
    comps = _scene(ctx).get("comps") or []
    return comps[i] if i < len(comps) else None


def _refs(ctx) -> dict:
    return getattr(ctx, "scene_refs", None) or {}


def _row(cf, rule, category, severity, scope, reason, action, metrics=None, label=None, component=None) -> dict:
    """bake_rules.row without a texel claim or an index: these rows leave the bake as it is. A world / light row
    carries its Unreal object (a light component, the world settings) as "component" so run_actions dedupes by it."""
    r = _bake_row(cf, None, rule, category, severity, scope, reason, action, metrics)
    r["texels"] = 0
    if label is not None:
        r["label"] = label
    if component is not None:
        r["component"] = component
    if cf is None:
        r["metrics"].pop("instances"), r["metrics"].pop("res")
    return r


def _plain_static(cf: dict) -> bool:
    return bake_rules._baked_single(cf) and cf["mobility"] == "static"


WEB_MAX_TRIS = 20000         # = web_trim.DEFAULTS["max_tris"], for facts recorded before "web_trim" was


def _trim_swaps(cf: dict, max_tris: int) -> bool:
    """Would web_trim.trim() draw this component at a lower LOD while it keeps a lightmap? Only plain lightmapped
    components that are not plants (M_WS_Foliage) and whose LOD0 is over max_tris with LODs to go to. Plants are the
    trim's other swap (play_plant_lod), but plants never keep a lightmap (bake_rules' foliage rule), so their LOD UVs
    do not matter to the bake."""
    mf = cf["mf"]
    return (bake_rules._baked_single(cf) and not cf.get("foliage") and (mf.lods or 1) > 1
            and mf.num_tris is not None and mf.num_tris > max_tris)


def _lod_baked(cf: dict) -> bool:
    """Does Lightmass bake this component's LODs from its own lightmap? Lightmapped (instancers too: Lightmass gives
    each instance a lightmap and ignores Force volumetric there), not a plant (M_WS_Foliage: the foliage rule takes it
    out of the bake), with LODs."""
    return bake_rules._lightmapped(cf) and not cf.get("foliage") and (cf["mf"].lods or 1) > 1


BP_NOTE = (": built by the actor's Blueprint (DatasmithAreaLight_C...), a write here does not survive the save; change "
           "it in the Blueprint or convert the actor to a StaticMeshActor")


def _writes(sc: dict, action: str | None) -> str | None:
    """The action a row may carry: None for a component the Blueprint rebuilds (the row becomes information only)."""
    return None if sc.get("bp") else action


def _short(path: str) -> str:
    return path.rsplit("/", 1)[-1].split(".")[0]


# --------------------------------------------------------------------------------------------------------- rules

def rule_mirrored(ctx) -> list:
    """A plain lightmapped component with a negative scale product (a mirrored copy, scaled by -1 in the DCC or by an
    instance): its faces are inside out, Lightmass lights the back face and the mesh bakes black. Only the source can
    fix it (mirror the object there; un-mirroring in the level would need a flipped-winding mesh copy, step 5b), so
    the row is a "fail" and lands in gate(): the report's "Fix in the source" list. Same test as check.py's pre-import
    _mirrored. Serre_GRP01 had none (944 actors); the rule is for the next export."""
    out = []
    for i, cf in enumerate(ctx.components):
        s = (_cs(ctx, i) or {}).get("scale")
        if s and _plain_static(cf) and s[0] * s[1] * s[2] < 0:
            out.append(_row(cf, "mirrored", "geometry", "fail", "both",
                            "mirrored (negative scale): bakes black; mirror the object in the source instead of "
                            "scaling by -1", "fix_mirrored", {"scale": [round(v, 3) for v in s]}))
    return out


def rule_coplanar_duplicate(ctx) -> list:
    """Two plain Static components with the same mesh at the same pose (1 cm, quaternion / scale 1e-3: check.py's
    matcher): z-fighting on the web and lightmap bleed between the twins. The second is hidden in game (and
    invisible), the first kept. Hidden components are not candidates, so a second audit finds nothing."""
    from webship import check
    cand = []
    for i, cf in enumerate(ctx.components):
        sc = _cs(ctx, i) or {}
        if _plain_static(cf) and sc.get("pos") and not sc.get("hidden"):
            cand.append((i, cf["mesh_key"], tuple(sc["pos"]) + tuple(sc["quat"]) + tuple(sc["scale"])))
    out = []
    for kept, dup in check._find_duplicates(cand):
        cf = ctx.components[dup]
        sc = _cs(ctx, dup) or {}
        out.append(_row(cf, "coplanar-duplicate", "geometry", "info" if sc.get("bp") else "warn", "both",
                        f"sits on its twin {ctx.components[kept]['label']} (same mesh, same pose): z-fighting and "
                        "lightmap bleed" + (BP_NOTE if sc.get("bp") else ""),
                        _writes(sc, "hide_duplicate"), {"twin": ctx.components[kept]["label"]}))
    return out


def rule_emissive_not_baking(ctx) -> list:
    """A Static component whose material emits light but whose "Use Emissive for Static Lighting" is off: the bake
    ignores the glow, so a lamp shade lights nothing. Information (the flag adds bake time); the action turns it on.
    Only WebShip master instances can be read (a plain Material has no parameter to read)."""
    mats = _scene(ctx).get("materials") or {}
    out = []
    for i, cf in enumerate(ctx.components):
        sc = _cs(ctx, i) or {}
        if not _plain_static(cf) or sc.get("emissive_static") is not False:
            continue
        glowing = [p for p in sc.get("mat_paths", []) if ((mats.get(p) or {}).get("emissive") or 0) > 0]
        if glowing:
            out.append(_row(cf, "emissive-not-baking", "lights", "info", "both",
                            f"{_short(glowing[0])} emits light but does not light the bake (Use Emissive for Static "
                            "Lighting is off)" + (BP_NOTE if sc.get("bp") else ""),
                            _writes(sc, "emissive_static"), {"material": glowing[0]}))
    return out


def rule_two_sided_plane(ctx) -> list:
    """A thin open sheet (at most SHEET_MAX_TRIS triangles, under SHEET_THIN_CM thick) lit from one side only bakes
    black seen from the other: Serre_GRP01's "square" area-light plane (2 triangles). Not backdrops (mid / far
    zone or named so). Action: two-sided lighting on the component; a Blueprint-built component gets no action
    (BP_NOTE: the write would not survive the save)."""
    out = []
    for i, cf in enumerate(ctx.components):
        sc = _cs(ctx, i) or {}
        tris, thin = cf["mf"].num_tris, sc.get("thin_cm")
        if (not _plain_static(cf) or tris is None or tris > SHEET_MAX_TRIS or thin is None or thin >= SHEET_THIN_CM
                or sc.get("two_sided") is not False or cf.get("zone") in ("mid", "far")
                or "backdrop" in (cf["label"] or "").lower()):
            continue
        out.append(_row(cf, "two-sided-plane", "geometry", "info", "both",
                        f"open sheet ({tris} triangles, {thin:.1f} cm thick): lit on one side only"
                        + (BP_NOTE if sc.get("bp") else ""),
                        _writes(sc, "two_sided_lighting"), {"tris": tris, "thin_cm": round(thin, 2)}))
    return out


def _lights(ctx) -> list:
    return [(i, e) for i, e in enumerate(ctx.world_facts.get("lights") or []) if e.get("type") in LAMP_TYPES]


def _diagonal_cm(ctx) -> float | None:
    pb = ctx.play_box
    if not pb:
        return None
    return math.sqrt(sum((hi - lo) ** 2 for lo, hi in zip(pb[0], pb[1])))


def rule_lamp_sanity(ctx) -> list:
    """Point / spot / rect lamps that bake (Static or Stationary): a radius larger than the play box diagonal makes
    Lightmass trace every receiver the radius reaches for nothing (Twinmotion lamps arrive at hundreds of metres);
    an intensity over 10x the dimmest lamp of its type is usually a unit slip; a lamp that casts no shadows lights
    through walls. Only the radius has an action (clamp it to the diagonal)."""
    lamps = [(i, e) for i, e in _lights(ctx) if e.get("mobility") in ("static", "stationary")]
    diag, refs = _diagonal_cm(ctx), _refs(ctx).get("lights") or {}
    out = []
    for i, e in lamps:
        rad = e.get("radius")
        if diag and rad is not None and rad * 100.0 > diag:
            out.append(_row(None, "lamp-radius", "lights", "info", "both",
                            f"attenuation radius {rad:,.0f} m is larger than the play area ({diag / 100:,.0f} m "
                            "across)", "clamp_radius", {"radius_m": rad, "target_cm": float(round(diag))},
                            label=e["label"], component=refs.get(i)))
    for typ in LAMP_TYPES:
        group = [e for _i, e in lamps if e["type"] == typ and (e.get("intensity") or 0) > 0]
        if len(group) > 1:
            lo = min(e["intensity"] for e in group)
            out += [_row(None, "lamp-intensity", "lights", "info", "both",
                         f"intensity {e['intensity']:g} is {e['intensity'] / lo:.0f}x the dimmest {typ} ({lo:g})", None,
                         {"intensity": e["intensity"], "min": lo}, label=e["label"])
                    for e in group if e["intensity"] > INTENSITY_RATIO * lo]
    out += [_row(None, "lamp-no-shadows", "lights", "info", "both", "casts no shadows: it lights through walls", None,
                 label=e["label"]) for _i, e in lamps if e.get("cast_shadows") is False]
    return out


def rule_stationary_overlap(ctx) -> list:
    """More than STATIONARY_MAX Stationary lights reaching a common area: Unreal gives each pixel four shadow-mask
    channels, so the fifth overlapping Stationary light is drawn without shadows (and warns "Overlapping Stationary
    lights"). Approximation: the pairwise sphere-overlap graph of the lights' attenuation spheres, and a greedy
    clique of STATIONARY_MAX + 1 in it (pairwise overlap is not strictly a common point, and a greedy clique may miss
    one). One row per clique found. Information, apk only: the Quest cooks Stationary lights as mobile shadow masks."""
    lamps = [e for _i, e in _lights(ctx) if e.get("mobility") == "stationary" and e.get("pos") is not None
             and e.get("radius")]
    adj = {k: {j for j, o in enumerate(lamps) if j != k and math.dist(lamps[k]["pos"], o["pos"]) <
                lamps[k]["radius"] + o["radius"]} for k in range(len(lamps))}
    used, out = set(), []
    for seed in sorted(adj, key=lambda k: -len(adj[k])):
        if seed in used:
            continue
        clique = [seed]
        for j in sorted(adj[seed] - used, key=lambda k: -len(adj[k])):
            if all(j in adj[m] for m in clique):
                clique.append(j)
        if len(clique) > STATIONARY_MAX:
            used.update(clique)
            names = [lamps[k]["label"] for k in clique]
            out.append(_row(None, "stationary-overlap", "lights", "info", "apk",
                            f"{len(clique)} Stationary lights overlap (the limit is {STATIONARY_MAX}): "
                            + ", ".join(names[:8]) + (", ..." if len(names) > 8 else ""), None,
                            {"lights": names}, label=names[0]))
    return out


def rule_albedo_range(ctx) -> list:
    """WebShip material instances with an untextured base colour over ALBEDO_HI or under ALBEDO_LO (mean of RGB) on
    more than ALBEDO_M2 m2 of surface: pure white blows the bounce and pure black eats it, so the bake looks wrong
    in a way no setting fixes (real materials sit between 0.03 and 0.9). Information: change the colour in the
    source. Surface = mesh surface x scale area x instances, summed over the components using it."""
    mats = _scene(ctx).get("materials") or {}
    flagged = {}
    for p, m in mats.items():
        t = (m or {}).get("tint")
        if t and not m.get("textured") and m.get("root") not in ("M_WS_Glass", "M_WS_Decal"):
            a = sum(t) / 3.0
            if a > ALBEDO_HI or a < ALBEDO_LO:
                flagged[p] = a
    area = dict.fromkeys(flagged, 0.0)
    for i, cf in enumerate(ctx.components):
        s = cf["mf"].surface_m2
        if s is None:
            continue
        for p in set((_cs(ctx, i) or {}).get("mat_paths", [])) & set(flagged):
            area[p] += s * (cf.get("scale_area") or 1.0) * (cf.get("instances") or 1)
    return [_row(None, "albedo-range", "materials", "info", "both",
                 f"base colour {flagged[p]:.2f} on {area[p]:.0f} m2: " + ("too bright, it blows the bounce"
                 if flagged[p] > ALBEDO_HI else "too dark, it eats the bounce") + " (real materials: 0.03 to 0.9)",
                 None, {"albedo": round(flagged[p], 3), "m2": round(area[p], 1)}, label=_short(p))
            for p in sorted(flagged) if area[p] > ALBEDO_M2]


def rule_compress_lightmaps(ctx) -> list:
    """The world compresses lightmaps while the profile wants them raw for the web ("compress_lightmaps_web" false):
    the glTF exporter draws the compressed lightmap texture into a render target, so the DXT / BC blocks show up as
    4 x 4 blockiness (Serre_GRP01, 2026-12-11: two 1024 atlases at 1.59 / 1.41 by Tools/three/lightmap_audit.mjs;
    API spike C1). One world row; the action turns Compress Lightmaps off."""
    if ctx.world_facts.get("compress_lightmaps") is True and not ctx.cfg.get("compress_lightmaps_web", False):
        return [_row(None, "compress-lightmaps", "settings", "warn", "web",
                     "Compress Lightmaps is on: the web export bakes the 4 x 4 compression blocks into the lightmaps",
                     "compress_lightmaps_off", label="World Settings", component=_refs(ctx).get("world_settings"))]
    return []


def rule_lod_uv_follow(ctx) -> list:
    """A lightmapped mesh whose LOD1+ lightmap UVs do not follow LOD0's. Lightmass bakes one mapping per (component,
    LOD) and rates every one (notes "3e": Cabinet_028's five values per component, Rock_5's 1.6 / 1.1 % with its
    untouched imported LOD1-3 behind a regenerated LOD0), and the web trim exports such a LOD unlit
    (web_trim.lightmap_uvs_match). So, step 3f: ONE row per mesh (on its first lightmapped multi-LOD component,
    _lod_baked; "(x N components)", metrics components / instances_total), warn, scope both, action lod_uv_copy:
    the asset is shared, so one copy serves every placement and counts as one fix. It fires when the facts list a
    LOD that does not follow, AND on every multi-LOD mesh whose LOD0 this run's regen_uvs rewrites
    (bake_rules._regen_meshes): the facts were measured against the OLD LOD0, so a LOD that followed it will not
    follow the new one (the action re-measures each LOD after the regen, and keeps one that already follows).
    A mesh one of whose components the web trim swaps to a non-following LOD keeps the web wording and category
    ("draws LODn without its lightmap"); the others go under the lightmap UV layout. Components another rule sends to
    the volumetric lightmap (foliage / small / detailed) do not count. Deep audits only (the facts read every LOD).
    metrics: "lods" (to copy), "lod" (the first, or the trim's), "off_share" (per LOD, from the facts), "mesh_res"
    (the resolutions it is baked at: the action judges overlap there), "overlap_max", "tiny_texels", "regen".
    Facts recorded before 3f ({"lod", "follow"} for the trim's LOD, or a bare bool for LOD1) replay as recorded: the
    trim's LOD on the swapped components (or LOD1 on every plain multi-LOD one), web wording."""
    if not ctx.deep:
        return []
    scene = _scene(ctx)
    follow = scene.get("lod_uv_follow") or {}
    recorded = scene.get("web_trim")
    max_tris = int((recorded or {}).get("max_tris", WEB_MAX_TRIS))
    extra = {"overlap_max": ctx.cfg.get("overlap_max", bake_rules.OVERLAP_MAX_DEFAULT),
             "tiny_texels": ctx.cfg.get("tiny_island_texels", 2)}
    regen = bake_rules._regen_meshes(ctx)
    hits: dict = {}                          # mesh key -> [(cf, lods, trim lod or None, off)]
    for cf in ctx.components:
        v = follow.get(cf["mesh_key"])
        in_bake = _lod_baked(cf) and (cf["instanced"] or not bake_rules.volumetric_category(cf, ctx.cfg))
        if isinstance(v, dict) and "lods" in v:                           # 3f facts: every LOD
            if not in_bake:
                continue
            bad = sorted(int(n) for n, x in v["lods"].items() if x.get("follows") is False)
            off = {int(n): x.get("off") for n, x in v["lods"].items() if x.get("follows") is False}
            trim = v.get("lod") if (recorded and v.get("lod") in bad and _trim_swaps(cf, max_tris)) else None
        elif v is not None:                                               # an older recording
            lod, ok = (v.get("lod"), v.get("follow")) if isinstance(v, dict) else (1, v)
            due = _trim_swaps(cf, max_tris) if recorded else (bake_rules._baked_single(cf)
                                                              and (cf["mf"].lods or 1) > 1)
            if ok is not False or not due:
                continue
            bad, off, trim = [lod], {}, lod
        else:
            bad, off, trim = [], {}, None
            if not in_bake:
                continue
        if cf["mesh_key"] in regen and in_bake:                           # LOD0 rewritten this run: every LOD
            bad = list(range(1, int(cf["mf"].lods or 1)))
        if bad:
            hits.setdefault(cf["mesh_key"], []).append((cf, bad, trim, off))
    out = []
    for key, lst in hits.items():
        cf, bad, _t, off = lst[0]
        trim = next((t for _c, _b, t, _o in lst if t is not None), None)
        n = len(lst)
        res = sorted({int(c["res"]) for c, *_ in lst if c["res"]})
        names = ", ".join(f"LOD{x}" for x in bad)
        suffix = f" (x {n} components)" if n > 1 else ""
        if trim is not None:
            reason = (f"LOD{trim}'s lightmap UVs do not follow LOD0's: the web export draws LOD{trim} without its "
                      f"lightmap (LOD0 has {cf['mf'].num_tris or 0:,} triangles, the trim's limit {max_tris:,})"
                      + (f"; Lightmass also bakes {names} on them" if len(bad) > 1 else ""))
        elif key in regen:
            reason = (f"LOD0's lightmap UVs are regenerated this run (regen_uvs): {names} must follow the new layout "
                      "(Lightmass bakes every LOD)")
        else:
            reason = (f"{names}'s lightmap UVs do not follow LOD0's: Lightmass bakes every LOD with its own layout, "
                      "and rates each (an overlap warning can come from a LOD LOD0's fix never touched)")
        r = _row(cf, "lod-uv-follow", "web" if trim is not None else "uv_layout", "warn", "both", reason + suffix,
                 "lod_uv_copy", {"lod": trim if trim is not None else bad[0], "lods": bad, "off_share": off,
                                 "max_tris": max_tris, "mesh_res": res, "components": n, "regen": key in regen,
                                 "instances_total": sum(int(c["instances"] or 0) for c, *_ in lst), **extra})
        out.append(r)
    return out


RULES = [rule_mirrored, rule_coplanar_duplicate, rule_emissive_not_baking, rule_two_sided_plane, rule_lamp_sanity,
         rule_stationary_overlap, rule_albedo_range, rule_compress_lightmaps, rule_lod_uv_follow]


# ------------------------------------------------------------------------------------------------------ actions

def _set_struct(obj, prop: str, field: str, value, action: str) -> None:
    """A struct property reads back as a copy: get it, set the field, set it back, then re-read (the effect, not the
    call: a silent no-op on a struct round-trip would otherwise report success)."""
    s = obj.get_editor_property(prop)
    s.set_editor_property(field, value)
    obj.set_editor_property(prop, s)
    got = obj.get_editor_property(prop).get_editor_property(field)
    if got != value:
        raise RuntimeError(f"{action}: {prop}.{field} is still {got} after setting {value}")


def act_hide_duplicate(r: dict) -> None:
    c = r["component"]
    c.modify()
    c.set_editor_property("hidden_in_game", True)
    c.set_editor_property("visible", False)
    bake_rules._check(c, "hidden_in_game", True, "hide_duplicate")
    bake_rules._check(c, "visible", False, "hide_duplicate")


def act_emissive_static(r: dict) -> None:
    c = r["component"]
    c.modify()
    _set_struct(c, "lightmass_settings", "use_emissive_for_static_lighting", True, "emissive_static")


def act_two_sided_lighting(r: dict) -> None:
    c = r["component"]
    c.modify()
    _set_struct(c, "lightmass_settings", "use_two_sided_lighting", True, "two_sided_lighting")


def act_clamp_radius(r: dict) -> None:
    c, target = r["component"], float(r["metrics"]["target_cm"])
    c.modify()
    c.set_editor_property("attenuation_radius", target)
    bake_rules._check(c, "attenuation_radius", target, "clamp_radius")


def act_compress_lightmaps_off(r: dict) -> None:
    ws = r["component"]
    ws.modify()
    _set_struct(ws, "lightmass_settings", "compress_lightmaps", False, "compress_lightmaps_off")


ACTIONS = {
    "hide_duplicate": act_hide_duplicate, "emissive_static": act_emissive_static,
    "two_sided_lighting": act_two_sided_lighting, "clamp_radius": act_clamp_radius,
    "compress_lightmaps_off": act_compress_lightmaps_off,
}   # fix_mirrored stays bake_rules' own stub; lod_uv_copy is bake_rules' (act_lod_uv_copy, step 3f)


def register() -> None:
    """Add this module's rules, actions and labels to bake_rules (once: the module body runs once)."""
    for rule in RULES:
        if rule not in bake_rules.RULES:
            bake_rules.RULES.append(rule)
    bake_rules.ACTIONS.update(ACTIONS)
    for k, v in CATEGORY_LABEL.items():
        bake_rules.CATEGORY_LABEL.setdefault(k, v)
    for k, v in ACTION_LABEL.items():
        bake_rules.ACTION_LABEL.setdefault(k, v)


register()
