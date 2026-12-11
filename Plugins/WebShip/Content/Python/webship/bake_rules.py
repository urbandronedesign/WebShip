"""Bake rules: the ONE place that decides what stays in the light bake, what goes to the volumetric lightmap, and why.

Every rule is a problem met on a real project. On Serre_GRP01 (December 2026) each one was found only after a 20 min
to 2 h Production bake: 8192 x 8192 per-instance grass atlases, 1024 x 1024 lightmaps on soda cans, blotchy people,
props exported unlit, and four meshes whose lightmap UVs Lightmass reported 12-33 % overlapping (Rock_5, Rock_3,
Kids_Game_P7Z, Bridge_01) that the old bake_audit missed: it `continue`d on instanced components before the UV check.

Three layers, so the same rules run in Unreal and on recorded data (Tests/test_bake_rules.py):
  facts    collect(world) -> Ctx is the only code reading the level (plus MeshFacts' lazy reads of a mesh). A Ctx is
           plain data: dump(world, path) records it as JSON, load(path) gives it back without Unreal.
  rules    RULES: functions ctx -> [Row], reading only the Ctx. Thresholds come from the scene profile's "bake" key
           (profiles.bake_settings), not from code.
  actions  ACTIONS: id -> fn(row), each re-reading the property it set and raising if it didn't change (check the
           effect, not the call). apply_safe() runs them in one undo step; gate() lists what only the source (DCC)
           can fix.

audit(ctx) -> {"rows", "summary", "by_severity", "fails"}; write_report(world_name, result, path) -> path.
lighting.setup() takes its volumetric decisions from here too (apply_safe_for_setup, volumetric_category).
"""

from __future__ import annotations

import json
import os
import time

try:                                    # plain Python (tests): the rules and the report work without Unreal
    import unreal
    HAS_UNREAL = True
except ImportError:                     # pragma: no cover - depends on the interpreter
    unreal = None
    HAS_UNREAL = False

INSTANCER_PREFIX = "BP_WebShipInstances"     # prep's instanced actors (merged rocks, repeated props)
FOLIAGE_MASTER = "M_WS_Foliage"              # = impostors.FOLIAGE_MASTER (collect() asserts it)
SEVERITIES = ("fail", "warn", "info")
# lightmap UV overlap is measured on a fixed 128 x 128 grid, as the old bake_audit did, so reports stay comparable
# and an audit stays fast: prep.uv_overlap is a pure-Python loop over the covered cells (~1 M per mesh at 1024, minutes
# on Serre_GRP01). Step 3 brings the engine-faithful rasteriser at the component's real lightmap resolution (and then
# overlap_max goes from 0.10 to 0.05 in the profiles).
LEGACY_GRID = 128

# report groups, in report order (bake_audit.CATEGORY_LABEL is this dict: menu.py labels rows with it)
CATEGORY_LABEL = {
    "vegetation": "Instanced vegetation",
    "foliage": "Foliage",
    "small": "Small objects",
    "detailed": "Detailed objects (people...)",
    "bad_uvs": "Broken lightmap UVs",
    "web_props": "Lightmapped instancers (web export)",
    "outside_volume": "Outside the Lightmass Importance Volume",
    "texels": "Lightmap texel total",
}
ACTION_LABEL = {
    "movable": "make Movable (volumetric lightmap)", "volumetric": "Force volumetric lightmap",
    "lower_res": "lower the lightmap resolution", "raise_res": "raise the lightmap resolution",
    "regen_uvs": "regenerate the lightmap UVs", "two_sided_lighting": "two-sided lighting",
    "lod_uv_copy": "copy LOD0's lightmap UVs to the LODs", "fix_mirrored": "fix mirrored instances",
    "hide_duplicate": "hide the duplicate", None: "information",
}


# ------------------------------------------------------------------------------------------------------- facts

class MeshFacts:
    """What the rules need to know about one static mesh, read lazily (a DynamicMesh copy costs ~0.1-3 s) and once.
    From a recorded fixture the values are already there and `mesh` is None: a value never recorded reads as None
    and the rule that needs it stays quiet."""

    FIELDS = ("name", "num_tris", "lods", "lm_channel", "n_uv_sets", "base_res", "surface_m2", "uv_nan", "foliage",
              "instancer_bp")

    def __init__(self, key: str, mesh=None, data: dict | None = None, area_cache: dict | None = None):
        self.key, self.mesh = key, mesh
        d = dict(data or {})
        self._overlap = {int(k): v for k, v in (d.pop("overlap", None) or {}).items()}
        self._d = d
        self._dm = None
        self._area_cache = area_cache if area_cache is not None else {}

    # -- unreal reads (only when self.mesh is set)
    def _dynamic_mesh(self):
        """LOD0 render data as a DynamicMesh: the copy bake_audit._uv_problem made (lightmap UVs as the bake sees
        them, after build settings). Kept until release()."""
        if self._dm is None:
            read = unreal.GeometryScriptMeshReadLOD()
            read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
            dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
                self.mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
            self._dm = dm if outcome == unreal.GeometryScriptOutcomePins.SUCCESS else False
        return self._dm or None

    def _read(self, k):
        m = self.mesh
        if k == "name":
            return m.get_name()
        if k == "num_tris":
            return m.get_num_triangles(0)
        if k == "lods":
            return m.get_num_lods()
        if k == "lm_channel":
            return m.get_editor_property("light_map_coordinate_index")
        if k == "base_res":
            return m.get_editor_property("light_map_resolution")
        if k == "n_uv_sets":
            dm = self._dynamic_mesh()
            return unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) if dm else None
        if k == "surface_m2":
            from webship import lighting
            return lighting._surface_m2(m, self._area_cache)
        if k == "uv_nan":
            return False                     # set by overlap() when the UVs hold NaN
        if k == "foliage":
            from webship import impostors
            return any(impostors._root_name(s.get_editor_property("material_interface")) == FOLIAGE_MASTER
                       for s in m.get_editor_property("static_materials"))
        if k == "instancer_bp":
            return False                     # collect() sets it
        raise KeyError(k)

    def get(self, k):
        if k not in self._d:
            if self.mesh is None:
                return None
            self._d[k] = self._read(k)
        return self._d[k]

    def set(self, k, v):
        self._d[k] = v

    def __getattr__(self, k):
        if k in MeshFacts.FIELDS:
            return self.get(k)
        raise AttributeError(k)

    def overlap(self, res: int | None = None) -> float | None:
        """Share of the lightmap UV cells covered twice, on the LEGACY_GRID (res is ignored until step 3, whose
        rasteriser follows the engine's map check at the component's resolution: texel footprints, Lightmass'
        padding; that is what reported Serre's 12-33 %). Memoised per grid. None: not measured (no mesh, NaN or
        infinite UVs, no such channel)."""
        grid = LEGACY_GRID
        if grid not in self._overlap:
            if self.mesh is None:
                return None
            from webship import prep
            ov = None
            dm, ch, n = self._dynamic_mesh(), self.get("lm_channel"), self.get("n_uv_sets")
            if dm and n is not None and ch < n:
                try:
                    ov = prep.uv_overlap(dm, ch, self.get("num_tris"), grid)
                except (ValueError, OverflowError):   # int(NaN) / int(inf) in the rasteriser: NaN or inf UVs
                    self._d["uv_nan"] = True
            self._overlap[grid] = ov
        return self._overlap[grid]

    def release(self) -> None:
        self._dm = None

    def to_json(self, full: bool = False) -> dict:
        if full and self.mesh is not None:
            for k in MeshFacts.FIELDS:
                self.get(k)
        out = {k: v for k, v in self._d.items()}
        out["overlap"] = {str(k): v for k, v in sorted(self._overlap.items())}
        return out


class Ctx:
    """Everything the rules read. components: list of CompFacts dicts (see collect); meshes: mesh_key -> MeshFacts;
    world_facts: {"lightmass": {...}, "compress_lightmaps", "importance_volume", "lights": [...]};
    purpose "audit" (the menu / report) or "setup" (lighting.setup's own pass)."""

    def __init__(self, cfg: dict, zones: dict | None = None, play_box=None, importance_volume_bounds=None,
                 components: list | None = None, world_facts: dict | None = None, meshes: dict | None = None,
                 world_name: str = "", deep: bool = True, purpose: str = "audit", seconds: float = 0.0):
        self.cfg, self.zones, self.play_box = cfg, zones, play_box
        self.importance_volume_bounds = importance_volume_bounds or []
        self.components = components or []
        self.world_facts = world_facts or {}
        self.meshes = meshes or {}
        self.world_name, self.deep, self.purpose, self.seconds = world_name, deep, purpose, seconds

    def release(self) -> None:
        for mf in self.meshes.values():
            mf.release()


# CompFacts keys written to JSON (the "_actor" / "_component" / "_mesh" unreal refs and "mf" never are)
COMP_KEYS = ("label", "mesh_name", "mesh_key", "instanced", "instancer", "instances", "mobility", "lightmap_type",
             "res", "override", "size_m", "bounds", "zone", "scale_area", "class", "materials", "foliage")


def facts_to_json(ctx: Ctx, full: bool = False) -> dict:
    return {"version": 1, "world": ctx.world_name, "deep": ctx.deep, "purpose": ctx.purpose, "cfg": ctx.cfg,
            "zones": ctx.zones, "play_box": ctx.play_box, "importance_volume_bounds": ctx.importance_volume_bounds,
            "world_facts": ctx.world_facts,
            "meshes": {k: mf.to_json(full) for k, mf in sorted(ctx.meshes.items())},
            "components": [{k: cf.get(k) for k in COMP_KEYS} for cf in ctx.components]}


def facts_from_json(d: dict, cfg: dict | None = None) -> Ctx:
    """A Ctx from facts_to_json / a fixture. cfg replaces the recorded settings (e.g. another profile's)."""
    meshes = {k: MeshFacts(k, None, v) for k, v in (d.get("meshes") or {}).items()}
    comps = []
    for c in d.get("components") or []:
        cf = {k: c.get(k) for k in COMP_KEYS}
        cf["mf"] = meshes.get(cf["mesh_key"]) or MeshFacts(cf["mesh_key"] or "", None, {})
        comps.append(cf)
    return Ctx(cfg if cfg is not None else (d.get("cfg") or {}), d.get("zones"), d.get("play_box"),
               d.get("importance_volume_bounds"), comps, d.get("world_facts"), meshes, d.get("world", ""),
               d.get("deep", True), d.get("purpose", "audit"))


def load(path: str, cfg: dict | None = None) -> Ctx:
    with open(path, encoding="utf-8") as f:
        return facts_from_json(json.load(f), cfg)


def settings() -> dict:
    """The project's bake settings: its scene profile's "bake" under intake.json "lighting" (profiles.bake_settings)."""
    from webship import intake, profiles
    return profiles.bake_settings(intake.load_intake().get("profile"))


def _mobility(v) -> str:
    if v == unreal.ComponentMobility.MOVABLE:
        return "movable"
    return "stationary" if v == unreal.ComponentMobility.STATIONARY else "static"


def comp_facts(actor, c, meshes: dict, cfg: dict | None = None, zones: dict | None = None,
               area_cache: dict | None = None) -> dict:
    """CompFacts of one StaticMeshComponent (Unreal). meshes: mesh_key -> MeshFacts, shared so a mesh is read once.
    cfg given: "class" is filled (may read the mesh's surface for small dense meshes, as the old audit did)."""
    from webship import impostors
    m = c.static_mesh
    inst = isinstance(c, unreal.InstancedStaticMeshComponent)
    instancer = actor.get_class().get_name().startswith(INSTANCER_PREFIX)
    key = m.get_path_name() if m else ""
    if m and key not in meshes:
        meshes[key] = MeshFacts(key, m, area_cache=area_cache)
    mf = meshes.get(key) or MeshFacts("", None, {})
    if instancer and m:
        mf.set("instancer_bp", True)
    override = bool(c.get_editor_property("override_light_map_res"))
    res = (c.get_editor_property("overridden_light_map_res") if override
           else (m.get_editor_property("light_map_resolution") if m else 0))
    origin, extent, _r = unreal.SystemLibrary.get_component_bounds(c)
    scale = c.get_world_scale()
    mats = sorted({n for n in (impostors._root_name(x) for x in c.get_materials() if x) if n})
    cf = {"label": actor.get_actor_label(), "mesh_name": m.get_name() if m else "", "mesh_key": key,
          "instanced": inst, "instancer": instancer, "instances": c.get_instance_count() if inst else 1,
          "mobility": _mobility(c.get_editor_property("mobility")),
          "lightmap_type": "volumetric" if c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
          else "default",
          "res": int(res), "override": override, "size_m": 2 * max(extent.x, extent.y, extent.z) / 100.0,
          "bounds": [origin.x, origin.y, origin.z, extent.x, extent.y, extent.z],
          "zone": "play", "scale_area": abs(scale.x * scale.y + scale.y * scale.z + scale.x * scale.z) / 3,
          "class": None, "materials": mats, "foliage": FOLIAGE_MASTER in mats,
          "mf": mf, "_actor": actor, "_component": c, "_mesh": m}
    if zones and zones.get("play"):
        from webship import zones as _zones
        cf["zone"] = _zones.zone_of(origin, extent, zones)
    if cfg is not None and m:
        cf["class"] = component_class(cf, cfg)
    return cf


def _lightmass_facts(ws) -> dict:
    keys = ("static_lighting_level_scale", "indirect_lighting_quality", "indirect_lighting_smoothness",
            "num_indirect_lighting_bounces", "num_sky_lighting_bounces", "use_ambient_occlusion",
            "volumetric_lightmap_detail_cell_size")
    out = {}
    try:
        ls = ws.get_editor_property("lightmass_settings")
        for k in keys:
            v = ls.get_editor_property(k)
            out[k] = v if isinstance(v, (bool, int, float)) else str(v)
    except Exception as e:  # noqa: BLE001 - facts, not a failure
        out["error"] = str(e)
    return out


def _compress_lightmaps(ws):
    """LightmassWorldInfoSettings.compress_lightmaps (present in 5.9 Python, API spike 2026-12). None if unreadable."""
    try:
        return bool(ws.get_editor_property("lightmass_settings").get_editor_property("compress_lightmaps"))
    except Exception:  # noqa: BLE001
        return None


def _light_facts(world) -> list:
    out = []
    for a in list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Light)) + \
            list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SkyLight)):
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight) \
            else a.get_component_by_class(unreal.LightComponent)
        if not comp:
            continue
        e = {"label": a.get_actor_label(), "type": a.get_class().get_name(),
             "mobility": _mobility(comp.get_editor_property("mobility")),
             "intensity": float(comp.get_editor_property("intensity")), "radius": None}
        try:                                 # point / spot / rect only (lights_export reads it the same way)
            e["radius"] = float(comp.get_editor_property("attenuation_radius")) / 100.0
        except Exception:  # noqa: BLE001
            pass
        out.append(e)
    return out


def collect(world=None, cfg: dict | None = None, deep: bool = True, purpose: str = "audit") -> Ctx:
    """The only function reading the level. purpose "audit": every StaticMeshComponent with a mesh; "setup": only
    instanced components outside prep's instancers, with or without a mesh (what lighting._vegetation_volumetric
    visited: lighting.setup's vegetation pass needs nothing else and must stay fast)."""
    from webship import impostors, intake
    assert impostors.FOLIAGE_MASTER == FOLIAGE_MASTER
    t0 = time.time()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    cfg = cfg if cfg is not None else settings()
    zones = intake.load_intake().get("zones")       # never proposed here: the audit must not write intake.json
    meshes: dict = {}
    area_cache: dict = {}
    comps = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if purpose == "setup":
            if actor.get_class().get_name().startswith(INSTANCER_PREFIX):
                continue
            for c in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
                if c.static_mesh:            # no cfg: rule_vegetation reads no threshold, no class needed
                    comps.append(comp_facts(actor, c, meshes, None, None, area_cache))
                else:                        # a meshless ISM: _vegetation_volumetric changed those too
                    comps.append(_meshless_ism(actor, c))
            continue
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh:
                cf = comp_facts(actor, c, meshes, None, zones, area_cache)
                if _baked_single(cf):        # class may read the mesh surface (a DynamicMesh copy): only on
                    # plain lightmapped components, where the old audit read it too; never on instanced ones
                    cf["class"] = component_class(cf, cfg)
                comps.append(cf)
    ivb, play_box, wf = [], None, {}
    if purpose == "audit":
        for v in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.LightmassImportanceVolume):
            o, e = v.get_actor_bounds(False)
            ivb.append([[o.x - e.x, o.y - e.y, o.z - e.z], [o.x + e.x, o.y + e.y, o.z + e.z]])
        if zones and zones.get("play"):
            play_box = [list(zones["play"]["min"]), list(zones["play"]["max"])]
        ws = world.get_world_settings()
        wf = {"lightmass": _lightmass_facts(ws), "compress_lightmaps": _compress_lightmaps(ws),
              "importance_volume": bool(ivb), "lights": _light_facts(world)}
    ctx = Ctx(cfg, zones, play_box, ivb, comps, wf, meshes, world.get_path_name().split(".")[0], deep, purpose,
              time.time() - t0)
    from webship import bake_rules_scene         # scene-level facts (lights, materials, poses): its own module
    bake_rules_scene.scene_facts(world, ctx)
    return ctx


def _meshless_ism(actor, c) -> dict:
    return {"label": actor.get_actor_label(), "mesh_name": "", "mesh_key": "", "instanced": True, "instancer": False,
            "instances": c.get_instance_count(),
            "mobility": _mobility(c.get_editor_property("mobility")),
            "lightmap_type": "volumetric" if c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
            else "default", "res": 0, "override": False, "size_m": 0.0, "bounds": None, "zone": "play",
            "scale_area": 1.0, "class": None, "materials": [], "foliage": False, "mf": MeshFacts("", None, {}),
            "_actor": actor, "_component": c, "_mesh": None}


def dump(world, path: str, cfg: dict | None = None) -> str:
    """Record the facts of a level as a JSON fixture (no unreal objects): every mesh's facts read in full and its
    UV overlap measured at each lightmapped component's resolution, so the rules replay exactly without Unreal."""
    ctx = collect(world, cfg, deep=True)
    for cf in ctx.components:
        if _lightmapped(cf) and cf["mf"].mesh is not None:
            cf["mf"].overlap(cf["res"])
    data = facts_to_json(ctx, full=True)
    ctx.release()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, default=str)
        f.write("\n")
    return path


# ------------------------------------------------------------------------------------------------ predicates

def _lightmapped(cf: dict) -> bool:
    """Would Lightmass give it a lightmap? Movable: never. Instanced: yes even with Force volumetric (Lightmass
    ignores it on instanced components, Serre_GRP01 2026-12-09). Otherwise unless Force volumetric."""
    if cf["mobility"] == "movable":
        return False
    return bool(cf["instanced"]) or cf["lightmap_type"] != "volumetric"


def _baked_single(cf: dict) -> bool:
    """A plain (not instanced) component that would get a lightmap: the old audit's foliage/small/detailed/UV set."""
    return not cf["instanced"] and cf["mobility"] != "movable" and cf["lightmap_type"] != "volumetric"


def texels(cf: dict) -> int:
    return int(cf["instances"] or 0) * int(cf["res"] or 0) ** 2


def is_detailed(cf: dict, cfg: dict) -> bool:
    """Dense object up to person size: under detail_below_m, at least detail_min_tris, over detail_tris_m2 per m2 of
    surface. The surface (a mesh copy) is read last and only for candidates: the same short-circuit order as
    lighting._lightmap_density had, so the same meshes are read."""
    mf = cf["mf"]
    tris = mf.num_tris
    if tris is None or not cf["size_m"] < cfg["detail_below_m"] or not tris >= cfg["detail_min_tris"]:
        return False
    area = mf.surface_m2
    return area is not None and tris / max(area, 1e-3) > cfg["detail_tris_m2"]


def volumetric_category(cf: dict, cfg: dict) -> tuple | None:
    """("foliage" | "small" | "detailed", reason) for a component that should be lit by the volumetric lightmap
    instead of its own lightmap, else None. THE decision: the bake audit and lighting.setup's quest bake
    (_lightmap_density) both call it. Order as the old audit: plant material, then size, then density.
      foliage   M_WS_Foliage: trees' lightmap UVs overlapped up to 83 % (Serre_GRP01, 2026-12-09)
      small     under volumetric_below_m: Datasmith gave 10 cm soda cans 1024 x 1024 (Serre_GRP01, 2026-12-09)
      detailed  Twinmotion's people: 32 x 32 by surface for 40-160 k triangles, blotchy; 256-512 only sharpened the
                blotches (Serre_GRP01, 2026-12-10)"""
    if cf["foliage"]:
        return "foliage", "plant material (overlapping lightmap UVs)"
    if cf["size_m"] < cfg["volumetric_below_m"]:
        return "small", f"{cf['size_m']:.2f} m"
    if is_detailed(cf, cfg):
        mf = cf["mf"]
        dens = mf.num_tris / max(mf.surface_m2, 1e-3)
        return "detailed", f"{mf.num_tris:,} triangles, {dens:,.0f} per m2, {cf['size_m']:.1f} m"
    return None


def component_class(cf: dict, cfg: dict) -> str:
    """structure / prop / mid / far / foliage / small / detailed: the band of density_texels_per_m it belongs to
    (step 4 sizes lightmaps by it). structure = 2 m and over (lighting's big_mesh_m)."""
    vc = volumetric_category(cf, cfg)
    if vc and vc[0] == "foliage":
        return "foliage"
    if cf.get("zone") in ("mid", "far"):
        return cf["zone"]
    if vc:
        return vc[0]
    return "structure" if cf["size_m"] >= cfg.get("structure_min_m", 2.0) else "prop"


def uv_problem(cf: dict, ctx: Ctx) -> tuple | None:
    """(rule, reason, metrics) for broken lightmap UVs, else None. Not checked in a quick audit (deep False)."""
    if not ctx.deep:
        return None
    mf = cf["mf"]
    ch, n = mf.lm_channel, mf.n_uv_sets
    ov = mf.overlap(cf["res"]) if ch is not None and n is not None and ch < n else None
    # every UV fact of this mesh is now memoised: drop its render-LOD DynamicMesh, so a 600-mesh audit never holds
    # hundreds of them (Ctx.release() stays as the backstop)
    mf.release()
    if ch is not None and n is not None and ch >= n:
        return "uv-channel", f"no lightmap UV channel (index {ch}, {n} channels)", {"lm_channel": ch, "n_uv_sets": n}
    if ov is None and mf.uv_nan:
        return "uv-nan", "NaN lightmap UVs", {}
    if ov is not None and ov > ctx.cfg["overlap_max"]:
        return "uv-overlap", f"lightmap UVs overlap {ov:.0%}", {"overlap": round(ov, 4), "grid": LEGACY_GRID}
    return None


def _outside_volume(cf: dict, ctx: Ctx) -> bool:
    if not ctx.importance_volume_bounds or not cf.get("bounds"):
        return False
    ox, oy, oz, ex, ey, ez = cf["bounds"]
    lo, hi = (ox - ex, oy - ey, oz - ez), (ox + ex, oy + ey, oz + ez)
    for vlo, vhi in ctx.importance_volume_bounds:
        if all(lo[i] <= vhi[i] and hi[i] >= vlo[i] for i in range(3)):
            return False
    return True


def _vegetation_due(cf: dict, ctx: Ctx) -> bool:
    if not cf["instanced"] or cf["instancer"]:
        return False
    if cf["mobility"] != "movable":
        return True
    # setup also fixes a Movable one left without Force volumetric (what _vegetation_volumetric did); the audit
    # skipped Movable components (no lightmap either way), so its output is unchanged
    return ctx.purpose == "setup" and cf["lightmap_type"] != "volumetric"


# ----------------------------------------------------------------------------------------------------- rows

def row(cf: dict | None, index: int | None, rule: str, category: str, severity: str, scope: str, reason: str,
        action: str | None, metrics: dict | None = None) -> dict:
    cf = cf or {}
    return {"actor": cf.get("_actor"), "component": cf.get("_component"), "mesh": cf.get("_mesh"),
            "label": cf.get("label", ""), "mesh_name": cf.get("mesh_name", ""), "rule": rule, "category": category,
            "severity": severity, "scope": scope, "reason": reason, "action": action,
            "metrics": {"instances": cf.get("instances"), "res": cf.get("res"), **(metrics or {})},
            "texels": texels(cf) if cf else 0, "index": index}


def rule_vegetation(ctx: Ctx) -> list:
    """Instanced vegetation (HISM / ISM outside prep's instancers) not Movable -> Movable. Lightmass ignores
    "Force volumetric" on instanced components and gives each instance its own lightmap (Serre_GRP01, 2026-12-09:
    5 grass HISMs of 3,387 instances = three 8192 x 8192 atlases, 400 of 555 MB of _BuiltData; Desert's 809 MB
    before). Movable is never lightmapped; with a Static sun it casts no dynamic shadow: no runtime cost on Quest."""
    return [row(cf, i, "instanced-vegetation", "vegetation", "warn", "both",
                f"{cf['instances']} instances, each would get a {cf['res']} x {cf['res']} lightmap", "movable")
            for i, cf in enumerate(ctx.components) if _vegetation_due(cf, ctx)]


def rule_web_props(ctx: Ctx) -> list:
    """prep's lightmapped instancers (BP_WebShipInstances): their per-instance lightmap tile can't be read from Python
    nor exported to glTF, so the props came out unlit on the web (Serre_GRP01, 2026-12-09: 253 tables, benches,
    counters). Information: the "quest" bake expands them (lighting._expand_instancers)."""
    return [row(cf, i, "instancer-web", "web_props", "info", "web",
                f"{cf['instances']} lightmapped copies; the quest bake expands them for the web export", None)
            for i, cf in enumerate(ctx.components)
            if cf["instanced"] and cf["instancer"] and cf["mobility"] != "movable"]


def _rule_volumetric(cat: str):
    def rule(ctx: Ctx) -> list:
        out = []
        for i, cf in enumerate(ctx.components):
            if _baked_single(cf):
                vc = volumetric_category(cf, ctx.cfg)
                if vc and vc[0] == cat:
                    out.append(row(cf, i, cat, cat, "info" if cat == "small" else "warn", "both", vc[1], "volumetric"))
        return out
    return rule


rule_foliage = _rule_volumetric("foliage")
rule_foliage.__name__ = "rule_foliage"
rule_foliage.__doc__ = ("Plants on M_WS_Foliage -> volumetric lightmap: their lightmap UVs overlap (trees up to 83 %, "
                        "Serre_GRP01, 2026-12-09).")
rule_small = _rule_volumetric("small")
rule_small.__name__ = "rule_small"
rule_small.__doc__ = ("Objects under volumetric_below_m -> volumetric lightmap: a 10 cm can doesn't need its own map "
                      "(Datasmith gave Serre_GRP01's soda cans 1024 x 1024, 2026-12-09).")
rule_detailed = _rule_volumetric("detailed")
rule_detailed.__name__ = "rule_detailed"
rule_detailed.__doc__ = ("Dense objects up to person size -> volumetric lightmap: Twinmotion's people got 32 x 32 by "
                         "surface for 40-160 k triangles and hundreds of UV islands, blotchy; bigger maps only sharpened "
                         "the blotches (Serre_GRP01, 2026-12-10).")


def rule_bad_uvs(ctx: Ctx) -> list:
    """Broken lightmap UVs: a channel the mesh doesn't have, NaN UVs, or overlap over overlap_max. Checked on plain
    components left in the bake AND on prep's instancers: the old audit `continue`d on instanced components before
    this check and missed Serre_GRP01's Rock_5, Rock_3, Kids_Game_P7Z and Bridge_01 (Lightmass: 12-33 % overlap,
    2026-12). Plain component -> volumetric lightmap (as before); instanced -> no action (Force volumetric is ignored
    on instanced components): fix the UVs (regen_uvs, step 3).
    Instanced components outside prep's instancers (Twinmotion's ISM / HISM vegetation) get no UV check: rule_vegetation
    makes them Movable, so they have no lightmap. A mesh they share with a plain lightmapped component is checked
    through that component."""
    out = []
    for i, cf in enumerate(ctx.components):
        single = _baked_single(cf) and volumetric_category(cf, ctx.cfg) is None
        inst = cf["instanced"] and cf["instancer"] and cf["mobility"] != "movable"
        if not (single or inst):
            continue
        p = uv_problem(cf, ctx)
        if p:
            rule, reason, metrics = p
            out.append(row(cf, i, rule, "bad_uvs", "warn", "both", reason, None if inst else "volumetric", metrics))
    return out


def rule_outside_volume(ctx: Ctx) -> list:
    """A lightmapped Static component entirely outside the Lightmass Importance Volume: Lightmass bakes it at low
    quality (lighting._volumes puts the volume over the play zone only: one over Desert's backdrops made 2.5 GB).
    Information only, no action: the volumetric lightmap exists only inside the volume, so forcing it volumetric
    would leave it lit by the sky alone."""
    out = []
    for i, cf in enumerate(ctx.components):
        if not _baked_single(cf) or cf["mobility"] != "static" or volumetric_category(cf, ctx.cfg) is not None \
                or uv_problem(cf, ctx) is not None or not _outside_volume(cf, ctx):
            continue
        out.append(row(cf, i, "outside-importance-volume", "outside_volume", "info", "both",
                       "lightmapped outside the Lightmass Importance Volume: baked at low quality (volumetric "
                       "lightmap exists only inside the volume)", None))
    return out


def rule_texel_total(ctx: Ctx) -> list:
    """One world row: lightmap texels left in the bake vs the profile's texel_budget_m (web / apk). Serre_GRP01's
    fast bake was 65 M texels for 807 MB of _BuiltData (2026-12-09). Information only for now: step 5b adds the
    levers that bring it under budget."""
    claimed = {r["index"] for rule in RULES if rule is not rule_texel_total for r in rule(ctx) if r["action"] and r["index"] is not None}
    kept = sum(texels(cf) for i, cf in enumerate(ctx.components) if _lightmapped(cf) and i not in claimed)
    saved = sum(texels(ctx.components[i]) for i in claimed)
    budget = ctx.cfg.get("texel_budget_m") or {}
    parts = [f"{t} budget {budget[t]} M{' (over)' if kept / 1e6 > budget[t] else ''}" for t in ("web", "apk")
             if t in budget]
    r = row(None, None, "texel-total", "texels", "info", "both",
            f"{kept / 1e6:.1f} M lightmap texels stay baked ({saved / 1e6:.1f} M kept out)"
            + (": " + ", ".join(parts) if parts else ""), None,
            {"texels_kept": kept, "texels_saved": saved, "budget_web_m": budget.get("web"),
             "budget_apk_m": budget.get("apk")})
    r["metrics"].pop("instances"), r["metrics"].pop("res")
    return [r]


RULES = [rule_vegetation, rule_web_props, rule_foliage, rule_small, rule_detailed, rule_bad_uvs,
         rule_outside_volume, rule_texel_total]


# --------------------------------------------------------------------------------------------------- actions

def _check(c, prop: str, want, action: str):
    got = c.get_editor_property(prop)
    if got != want:
        raise RuntimeError(f"{action}: {prop} is still {got} after setting {want} on {c.get_path_name()}")


def act_movable(r: dict) -> None:
    c = r["component"]
    c.modify()
    c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
    c.set_mobility(unreal.ComponentMobility.MOVABLE)
    _check(c, "lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC, "movable")
    _check(c, "mobility", unreal.ComponentMobility.MOVABLE, "movable")


def act_volumetric(r: dict) -> None:
    c = r["component"]
    c.modify()
    c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
    _check(c, "lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC, "volumetric")


def act_set_res(r: dict) -> None:
    """lower_res / raise_res: override the component's lightmap resolution with metrics["target_res"]."""
    c, target = r["component"], int(r["metrics"]["target_res"])
    c.modify()
    c.set_editor_property("override_light_map_res", True)
    c.set_editor_property("overridden_light_map_res", target)
    _check(c, "override_light_map_res", True, r["action"])
    _check(c, "overridden_light_map_res", target, r["action"])


def _stub(action: str, step: str):
    def fn(r: dict) -> None:
        raise NotImplementedError(f"bake action '{action}' arrives in step {step} of the bake audit plan")
    fn.stub = step
    fn.__name__ = f"act_{action}"
    return fn


ACTIONS = {
    "movable": act_movable, "volumetric": act_volumetric, "lower_res": act_set_res, "raise_res": act_set_res,
    "regen_uvs": _stub("regen_uvs", "3"), "two_sided_lighting": _stub("two_sided_lighting", "5a"),
    "lod_uv_copy": _stub("lod_uv_copy", "5a"), "fix_mirrored": _stub("fix_mirrored", "5a"),
    "hide_duplicate": _stub("hide_duplicate", "5a"),
}


def implemented(action: str | None, actions: dict | None = None) -> bool:
    fn = (actions or ACTIONS).get(action) if action else None
    return fn is not None and not hasattr(fn, "stub")


def run_actions(rows: list, actions: dict | None = None) -> tuple:
    """Run each row's action once per component (and action); a failing row doesn't stop the next ones. Skips rows
    without an implemented action and "fail" rows (fixed in the source, see gate()). Returns (n changed,
    [(label, rule, error)]). No Unreal here: tests pass recording callables as `actions`."""
    actions = actions or ACTIONS
    done, n, failures = set(), 0, []
    for r in rows:
        if r["severity"] == "fail" or not implemented(r["action"], actions):
            continue
        key = (id(r["component"]) if r["component"] is not None else r.get("index"), r["action"])
        if key in done:
            continue
        done.add(key)
        try:
            actions[r["action"]](r)
            n += 1
        except Exception as e:  # noqa: BLE001 - collected, reported once at the end
            failures.append((r["label"], r["rule"], f"{type(e).__name__}: {e}"))
    return n, failures


def describe_failures(failures: list, limit: int = 10) -> str:
    out = "; ".join(f"{label} ({rule}): {err}" for label, rule, err in failures[:limit])
    return out + (f"; ... and {len(failures) - limit} more" if len(failures) > limit else "")


def dispatch(rows: list, actions: dict | None = None) -> int:
    """run_actions(), then ONE RuntimeError listing every row that couldn't be changed (after the others were)."""
    n, failures = run_actions(rows, actions)
    if failures:
        raise RuntimeError(f"{len(failures)} of {n + len(failures)} bake changes failed ({n} applied): "
                           + describe_failures(failures))
    return n


def apply_safe(world, rows: list, transaction_name: str | None = "WebShip: apply bake audit") -> int:
    """dispatch() in one undo step (transaction_name None: inside the caller's transaction). Raises on failures
    (the menu's Apply shows it)."""
    if transaction_name is None:
        return dispatch(rows)
    with unreal.ScopedEditorTransaction(transaction_name):
        return dispatch(rows)


def apply_safe_for_setup(world) -> tuple:
    """lighting.setup's vegetation pass (it replaced _vegetation_volumetric): rule_vegetation in "setup" mode over
    the instanced components outside prep's instancers, applied inside setup's transaction. Same components as
    before (ISMs not in BP_WebShipInstances that are not both Force volumetric and Movable), same change, plus the
    re-read. cfg {}: the rule reads no threshold, so setup never loads a profile here. Never raises for a component:
    returns (n changed, failures) and setup reports them."""
    ctx = collect(world, {}, deep=False, purpose="setup")
    return run_actions(rule_vegetation(ctx))


# ----------------------------------------------------------------------------------------------------- audit

def gate(rows: list) -> list:
    """Rows only the source can fix (severity "fail", DCC side). None of the ported rules fail yet."""
    return [r for r in rows if r["severity"] == "fail"]


def audit(ctx: Ctx) -> dict:
    t0 = time.time()
    rows = [r for rule in RULES for r in rule(ctx)]
    order = list(CATEGORY_LABEL)
    rows.sort(key=lambda r: (order.index(r["category"]) if r["category"] in order else len(order), -r["texels"]))
    acted = {r["index"]: r for r in rows if r["action"] and r["index"] is not None}
    saved = sum(r["texels"] for r in acted.values())
    total = next((r for r in rows if r["rule"] == "texel-total"), None)
    kept = total["metrics"]["texels_kept"] if total else 0
    by_sev = {s: sum(1 for r in rows if r["severity"] == s) for s in SEVERITIES}
    summary = (f"{len(acted)} components to keep out of the bake ({saved / 1e6:.1f} M lightmap texels); "
               f"{kept / 1e6:.1f} M texels stay baked. {ctx.seconds + time.time() - t0:.0f} s"
               f"{'' if ctx.deep else ' (quick: lightmap UVs not checked)'}.")
    return {"rows": rows, "summary": summary, "by_severity": by_sev, "fails": gate(rows),
            "world_facts": ctx.world_facts, "cfg": ctx.cfg}


def _cell(s) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def write_report(world_name: str, result: dict, path: str) -> str:
    rows = result["rows"]
    sev = result.get("by_severity") or {}
    lines = [f"# Bake audit: {world_name}", "", time.strftime("%Y-%m-%d %H:%M"), "", result["summary"], "",
             "Findings: " + ", ".join(f"{sev.get(s, 0)} {s}" for s in SEVERITIES) + ".", ""]
    for cat, label in CATEGORY_LABEL.items():
        sel = [r for r in rows if r["category"] == cat]
        if not sel:
            continue
        acts = sorted({r["action"] for r in sel}, key=lambda a: (a is None, a or ""))
        advice = ", ".join(ACTION_LABEL.get(a, a) for a in acts)
        lines += [f"## {label}: {len(sel)} ({advice})", "",
                  "| Actor | Mesh | Rule | Why | Lightmap texels | Action |", "| --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {_cell(r['label'] or '(level)')} | {_cell(r['mesh_name'])} | {r['rule']} ({r['severity']}) | "
                  f"{_cell(r['reason'])} | {r['texels']:,} | {ACTION_LABEL.get(r['action'], r['action'])} |"
                  for r in sel[:200]]
        if len(sel) > 200:
            lines.append(f"| ... {len(sel) - 200} more | | | | | |")
        lines.append("")
    fails = result.get("fails") or []
    lines += ["## Fix in the source", ""]
    if fails:
        lines += ["Fix these in the source (Twinmotion / SketchUp / the DCC) and re-export: WebShip doesn't change "
                  "them.", ""]
        lines += [f"- {_cell(r['label'])} ({_cell(r['mesh_name'])}): {_cell(r['reason'])}" for r in fails]
    else:
        lines.append("Nothing.")
    wf = result.get("world_facts") or {}
    lines += ["", "## Settings", ""]
    lm = wf.get("lightmass") or {}
    lines.append("- Lightmass: " + (", ".join(f"{k}={v}" for k, v in lm.items()) if lm else "not read"))
    cl = wf.get("compress_lightmaps")
    lines.append(f"- Compress lightmaps: {'not read' if cl is None else ('on' if cl else 'off')}")
    lines.append(f"- Lightmass Importance Volume: {'yes' if wf.get('importance_volume') else 'none'}")
    lights = wf.get("lights") or []
    if lights:
        counts: dict = {}
        for li in lights:
            k = f"{li['type']} {li['mobility']}"
            counts[k] = counts.get(k, 0) + 1
        lines.append("- Lights: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())))
    cfg = result.get("cfg") or {}
    if cfg:
        lines.append("- Thresholds: " + ", ".join(f"{k}={cfg[k]}" for k in ("overlap_max", "volumetric_below_m",
                     "detail_tris_m2", "detail_below_m", "detail_min_tris", "texel_budget_m") if k in cfg))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


from webship import bake_rules_scene  # noqa: E402,F401 - registers its rules / actions (scene-level, step 5a)
from webship import bake_budget  # noqa: E402,F401 - registers its rules (lightmap density, texel budget: step 5b)
