"""Light switches at runtime through baked lighting layers (Phase 2, D7).

Lighting is linear: a room lit by the sun + sky + lamp groups is the sum of separate bakes. So the scene is baked
1 + N times on a COPY of the map (<Map>_Layer, webship/map_copy.py; the real map and its _BuiltData are never written):

    base      sun + sky, every lamp group off and its shades baking no light (lamps in no group as the map has them:
              they are not switchable)
    <group>   that group's lamps only: every directional light off, the sky light at 0, the HDRI dome hidden,
              Lightmass's environment colour black, no other emissive surface baking light
    _merged_K the groups from the K-th on together (only when there are more than K groups, K = 4 for the Quest and
              8 on the desktop: a material can't bind more layer textures than that, so the viewer switches them as one)

The viewer (Tools/three/viewer/light_layers.js) decodes each layer (UE HQ lightmap, the same UVs: the same map) and sums
base + sum w_i * layer_i, w_i the switch (0 / 1) or a dimmer. Exact, bounces included: Lightmass is linear in the
lights' intensities. Each layer's emissive lamp shades are given in layers.json so the viewer can dim them too.

Groups: intake.json "lights": {"groups": {"Kitchen": ["Spot_Kitchen*", "Pendant_*"], ...}} (fnmatch patterns on the
actor labels, the first group a lamp matches wins), else default_groups(): one group per Twinmotion lamp up to 8,
else grouped by label prefix (trailing digits, "_N", " (N)" stripped).

Lighting SCENARIOS (Phase 2, D2; opt-in): the lamp layers don't depend on the sky (no sun, black sky in a layer bake),
so a scenario is just another BASE: intake.json "lighting": {"scenarios": ["golden_hour", "night"]} (lighting_presets
PRESETS ids) bakes the base once more per scenario, on the same copy with that preset's sky, sun and exposure
(scenario_state: lighting_presets.apply_settings, then the base state), and the viewer swaps which base it sums with the
same lamp layers (light_layers.js setScenario). Night = a dark base + the lamps on. No extra lamp bakes.

The pure part (groups, state plan, layer plan, scenarios, layers.json) needs no Unreal: the tests run it with the
engine's python. Run by tm-step.ps1 -Step bakelayers through Tools/editor/tm_layers.py.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re

try:                                 # pure functions are tested without the editor
    import unreal
except ImportError:                  # pragma: no cover - outside the editor
    unreal = None

MAX_SINGLE = 8                       # default grouping: one group per lamp up to this many lamps
QUEST_K, DESKTOP_K = 4, 8            # layer textures a material binds (viewer light_layers.js K)
LAMP_TYPES = ("PointLight", "SpotLight", "RectLight")
SUFFIX = "_Layer"
BASE = "base"
SCENARIO_PREFIX = "scenario_"        # a scenario's layer id: scenario_<preset id> (a folder under layers/)
BASE_LABEL = "Day"                   # the real bake's name in the viewer when intake "lighting" names no preset
FRAME = "glTF node names; lightmaps in UE's HQ encoding, the same UVs as scene_c (the same map)"


# ---- pure -------------------------------------------------------------------------------------------------------

def label_prefix(label: str) -> str:
    """'Spot_Kitchen_03' -> 'Spot_Kitchen', 'Lamp (2)' -> 'Lamp', 'Pendant12' -> 'Pendant'; never empty."""
    s = label
    while True:
        t = re.sub(r"(\s*\(\d+\)|[\s_.-]*\d+)$", "", s)
        if t == s or not t.strip(" _.-"):
            break
        s = t
    return s.strip(" _.-") or label


def default_groups(labels: list[str], max_single: int = MAX_SINGLE) -> dict[str, list[str]]:
    """One group per lamp when there are few, else one per label prefix. Ordered by name (stable across runs)."""
    labels = sorted(set(labels))
    if len(labels) <= max_single:
        return {l: [l] for l in labels}
    out: dict[str, list[str]] = {}
    for l in labels:
        out.setdefault(label_prefix(l), []).append(l)
    return dict(sorted(out.items()))


def groups_from_patterns(labels: list[str], patterns: dict) -> dict[str, list[str]]:
    """intake "lights": {"groups": {name: [patterns] | pattern}}: fnmatch (case-insensitive) on labels; a lamp goes to
    the first group (in the intake's order) it matches. Groups that match nothing are left out."""
    out: dict[str, list[str]] = {}
    taken: set[str] = set()
    for name, pats in patterns.items():
        pats = [pats] if isinstance(pats, str) else list(pats or [])
        hit = [l for l in sorted(set(labels)) if l not in taken
               and any(fnmatch.fnmatchcase(l.lower(), str(p).lower()) for p in pats)]
        if hit:
            out[str(name)] = hit
            taken.update(hit)
    return out


def groups_for(labels: list[str], intake: dict | None) -> dict[str, list[str]]:
    pats = ((intake or {}).get("lights") or {}).get("groups")
    return groups_from_patterns(labels, pats) if isinstance(pats, dict) and pats else default_groups(labels)


def slug(name: str) -> str:
    """A folder- and URL-safe id for a group name."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    return s or "group"


def layer_plan(groups: dict[str, list[str]]) -> list[dict]:
    """The bakes, in order: base, one per group, then a merged layer per K the group count exceeds.
    [{"id", "groups": [group names lit] (base: [])}]. Ids are unique slugs ("base" and "_merged_K" are reserved)."""
    plan = [{"id": BASE, "groups": []}]
    used = {BASE}                    # compared lower-case: "Kitchen" / "kitchen" are one folder on Windows
    for name in groups:
        i, k = slug(name), 2
        while i.lower() in used or i.lower().startswith("_merged_"):
            i = f"{slug(name)}_{k}"
            k += 1
        used.add(i.lower())
        plan.append({"id": i, "groups": [name]})
    names = list(groups)
    for k in (QUEST_K, DESKTOP_K):
        if len(names) > k:
            plan.append({"id": f"_merged_{k}", "groups": names[k - 1:], "merged_for": k})
    return plan


def plan_state(lights: list[dict], groups: dict[str, list[str]], on) -> dict[str, dict]:
    """The light state of one layer, as changes per actor label. lights: [{"label", "kind"}], kind lamp | sun | sky |
    dome | other. on: None = the base, else a group name or a list of group names (a merged layer).
    Returns {label: {"affects_world": bool} (+ "intensity": 0.0 for the sky, "hidden": True for the dome)}; what is
    left out stays as the map has it: in the base the sun, sky, dome and the lamps in no group (a night preset's sun is
    off and stays off; a fast-bake map's lamps are off on purpose), and the "other" kinds always."""
    layer = on is not None
    on = [] if on is None else [on] if isinstance(on, str) else list(on)
    unknown = [g for g in on if g not in groups]
    if unknown:
        raise KeyError(f"unknown light group(s): {', '.join(unknown)}; groups: {', '.join(groups) or 'none'}")
    grouped = {l for ls in groups.values() for l in ls}
    lit = {l for g in on for l in groups[g]}
    out: dict[str, dict] = {}
    for e in lights:
        k, label = e.get("kind"), e["label"]
        if k == "lamp" and (layer or label in grouped):
            out[label] = {"affects_world": label in lit}
        elif k == "sun" and layer:
            out[label] = {"affects_world": False}
        elif k == "sky" and layer:
            out[label] = {"affects_world": False, "intensity": 0.0}
        elif k == "dome" and layer:
            out[label] = {"hidden": True}
    return out


def _presets() -> dict:
    from webship.lighting_presets import PRESETS
    return PRESETS


def scenario_ids(intake: dict | None, presets: dict | None = None) -> list[str]:
    """intake "lighting": {"scenarios": [preset ids]} -> the scenario bakes, in the intake's order, duplicates dropped,
    and the preset the real map is lit with ("lighting" "preset") dropped too: that one is the real base already.
    Absent / empty = no scenarios. Not a list, or an id that is not a lighting preset: ValueError (before any bake)."""
    presets = _presets() if presets is None else presets
    cfg = (intake or {}).get("lighting") or {}
    raw = cfg.get("scenarios") or []
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f'intake lighting scenarios must be a list of preset ids, e.g. ["golden_hour", "night"], '
                         f"not {raw!r}")
    raw = [str(i) for i in raw]
    unknown = [i for i in raw if i not in presets]
    if unknown:
        raise ValueError(f"intake lighting scenarios: unknown preset(s) {', '.join(unknown)}; presets: {', '.join(presets)}")
    out: list[str] = []
    for i in raw:
        if i != cfg.get("preset") and i not in out:
            out.append(i)
    return out


def scenario_layer(preset_id: str) -> str:
    return SCENARIO_PREFIX + preset_id


def _short(label: str) -> str:
    return label.split(" (")[0]


def scenarios_doc(ids: list[str], presets: dict | None = None) -> list[dict]:
    """[{"id": preset id, "label": its short label, "layer_id": "scenario_<id>", "exposure": the preset's exposure
    bias (EV, hdri_exposure)}] for layers.json. The viewer scales its exposure by 2^(EV new - EV old) on a switch:
    a night stays a night (UE's manual exposure, not eye adaptation)."""
    presets = _presets() if presets is None else presets
    return [{"id": i, "label": _short(presets[i]["label"]), "layer_id": scenario_layer(i),
             "exposure": presets[i].get("hdri_exposure")} for i in ids]


def base_exposure(intake: dict | None, presets: dict | None = None) -> float:
    """The real bake's exposure bias (EV): its preset's hdri_exposure, else intake "lighting" "hdri_exposure", else 2.0
    (lighting.setup's default for hdri.apply)."""
    presets = _presets() if presets is None else presets
    cfg = (intake or {}).get("lighting") or {}
    if cfg.get("preset") in presets:
        return presets[cfg["preset"]].get("hdri_exposure")
    v = cfg.get("hdri_exposure")
    return float(v) if isinstance(v, (int, float)) else 2.0


def base_label(intake: dict | None, presets: dict | None = None) -> str:
    """The real bake's name in the viewer's Scenes page: its preset's short label, else "Day"."""
    presets = _presets() if presets is None else presets
    p = ((intake or {}).get("lighting") or {}).get("preset")
    return _short(presets[p]["label"]) if p in presets else BASE_LABEL


def layers_doc(groups: dict[str, list[str]], shade_materials: dict[str, list[str]] | None = None,
               source_map: str = "", scenarios: list[dict] | None = None, base_name: str = BASE_LABEL,
               base_ev: float | None = None) -> dict:
    """The groups' description (written by tm_layers.py at the base bake; extract_layer.mjs --finish adds the
    per-layer files and writes scene_c/layers.json from it). scenarios: scenarios_doc(...) (tm-step.ps1 bakes one
    base per entry after the group layers); base_name: base_label(...); base_ev: base_exposure(...)."""
    shade_materials = shade_materials or {}
    plan = layer_plan(groups)
    ids = {p["groups"][0]: p["id"] for p in plan if p["id"] != BASE and not p.get("merged_for")}
    return {"version": 1, "frame": FRAME, "map": source_map,
            "groups": [{"name": n, "id": ids[n], "lamps": ls, "shade_materials": sorted(set(shade_materials.get(n, [])))}
                       for n, ls in groups.items()],
            "merged": [{"id": p["id"], "k": p["merged_for"], "groups": p["groups"]} for p in plan if p.get("merged_for")],
            "layers": [p["id"] for p in plan],
            "base_label": base_name, "base_exposure": base_ev, "scenarios": list(scenarios or [])}


def emissive_rule(groups: dict[str, list[str]], on) -> dict:
    """Which surfaces may bake emissive light (use_emissive_for_static_lighting) in one bake. A lamp's shade belongs to
    its group's layer, nowhere else: base = every grouped lamp's meshes off (an OFF group must not glow through its
    bounce, an ON group must not count its shade twice), the rest as the map has it; a layer = only its groups' lamps'
    meshes keep it, every other surface off (it is in the base, once).
    {"off_lamps": [labels whose meshes go off], "keep_lamps": [labels whose meshes keep theirs], "others_off": bool}."""
    grouped = sorted({l for ls in groups.values() for l in ls})
    if on is None:
        return {"off_lamps": grouped, "keep_lamps": [], "others_off": False}
    on = [on] if isinstance(on, str) else list(on)
    keep = sorted({l for g in on for l in groups[g]})
    return {"off_lamps": [l for l in grouped if l not in keep], "keep_lamps": keep, "others_off": True}


_EMISSIVE_WORDS = {"emissive", "emission", "emit", "glow", "light", "lights", "lamp", "lamps", "bulb", "bulbs", "led", "neon"}


def emissive_name(name: str) -> bool:
    """A material name that says it glows, by whole words (snake_case, camelCase, digits split): "M_LampShade",
    "MI_Emissive_2", "Bulb01" yes; "Lightwood", "M_Flamingo" no."""
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)
    return any(w.lower() in _EMISSIVE_WORDS for w in words)


def write_layers_json(path: str, doc: dict) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    return path


# ---- Unreal ----------------------------------------------------------------------------------------------------

def _actors(world, cls):
    # never an effect's own light or NiagaraActor (effects.is_fx): not a lamp of the scene, never baked or grouped
    from webship import effects
    return [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls) if not effects.is_fx(a)]


def _kind(actor) -> str:
    from webship import hdri
    if isinstance(actor, unreal.SkyLight):
        return "sky"
    if isinstance(actor, unreal.DirectionalLight):
        return "sun"                 # WS_Sun, or the map's own (Stationary): its bounce is baked too
    if actor.get_class().get_name() in LAMP_TYPES and not actor.get_actor_label().startswith("WS_"):
        return "lamp"
    if actor.get_actor_label() == hdri.DOME_LABEL:
        return "dome"
    return "other"


def lights_of(world) -> list[dict]:
    """[{"label", "kind", "actor"}] for every light, sky light and the HDRI dome."""
    from webship import hdri
    out = [{"label": a.get_actor_label(), "kind": _kind(a), "actor": a}
           for a in _actors(world, unreal.Light) + _actors(world, unreal.SkyLight)]
    out += [{"label": a.get_actor_label(), "kind": "dome", "actor": a}
            for a in _actors(world, unreal.StaticMeshActor) if a.get_actor_label() == hdri.DOME_LABEL]
    return out


def groups(world, intake: dict | None = None) -> dict[str, list[str]]:
    """{group name: [lamp actor labels]} from intake "lights": {"groups"}, else the default grouping."""
    if intake is None:
        from webship import intake as _intake
        intake = _intake.load_intake()
    return groups_for([e["label"] for e in lights_of(world) if e["kind"] == "lamp"], intake)


def _lamp_mesh_components(actor) -> list:
    """The meshes a lamp most likely belongs to: its own, its attach parent's, its attached children's (Datasmith
    puts a Twinmotion lamp's light under the fixture's actor)."""
    actors = [actor]
    parent = actor.get_attach_parent_actor()
    if parent:
        actors.append(parent)
    actors += list(actor.get_attached_actors() or [])
    comps = []
    for a in actors:
        comps += list(a.get_components_by_class(unreal.StaticMeshComponent))
    return comps


def _is_emissive(mat) -> bool:
    """A material that glows: an emissive scalar / colour parameter set above 0, else (no readable parameter) a name
    that says so. Approximate on purpose: a miss only means the viewer doesn't dim that shade."""
    mel = unreal.MaterialEditingLibrary
    try:
        if isinstance(mat, unreal.MaterialInstance):
            for n in mel.get_scalar_parameter_names(mat) or []:
                if "emiss" in str(n).lower() and mel.get_material_instance_scalar_parameter_value(mat, n) > 0:
                    return True
            for n in mel.get_vector_parameter_names(mat) or []:
                if "emiss" in str(n).lower():
                    c = mel.get_material_instance_vector_parameter_value(mat, n)
                    if max(c.r, c.g, c.b) > 0:
                        return True
    except Exception:  # noqa: BLE001 - unreadable parameters: the name decides
        pass
    return emissive_name(mat.get_name())


def shade_materials(world, groups_: dict[str, list[str]]) -> dict[str, list[str]]:
    """{group: [material asset names]}: the emissive materials on the lamps' meshes (if identifiable, else [])."""
    by_label = {e["label"]: e["actor"] for e in lights_of(world) if e["kind"] == "lamp"}
    out: dict[str, list[str]] = {}
    for g, labels in groups_.items():
        names = set()
        for l in labels:
            a = by_label.get(l)
            for c in _lamp_mesh_components(a) if a else []:
                for i in range(c.get_num_materials()):
                    m = c.get_material(i)
                    if m and _is_emissive(m):
                        names.add(m.get_name())
        out[g] = sorted(names)
    return out


def lamp_mobility(world, groups_: dict[str, list[str]]) -> dict[str, str]:
    """{lamp label: static | stationary | movable} for the grouped lamps. Only a Static lamp is wholly in its layer: a
    Stationary lamp's layer holds its bounce only (its direct light stays live, lights.json / lights.js), a Movable one
    nothing."""
    from webship.lights_export import _enum_name
    grouped = {l for ls in groups_.values() for l in ls}
    out = {}
    for e in lights_of(world):
        if e["kind"] == "lamp" and e["label"] in grouped:
            comp = e["actor"].get_component_by_class(unreal.LightComponent)
            out[e["label"]] = _enum_name(comp.get_editor_property("mobility")).lower()
    return out


def _emissive_off(c) -> bool:
    """use_emissive_for_static_lighting off on a mesh component: a field of its lightmass_settings STRUCT (read back
    as a copy: bake_rules_scene._set_struct sets it back and re-reads). Returns True when it was on."""
    from webship.bake_rules_scene import _set_struct
    if not c.get_editor_property("lightmass_settings").get_editor_property("use_emissive_for_static_lighting"):
        return False
    c.modify()
    _set_struct(c, "lightmass_settings", "use_emissive_for_static_lighting", False, "light layer emissive off")
    return True


def set_state(world, group_on, groups_: dict[str, list[str]] | None = None) -> list[str]:
    """Apply one layer's light state to the loaded world, which must be the COPY (refuses a map without the _Layer
    suffix). group_on: None = base, a group name, or a list of group names (merged layer). Lights per plan_state;
    emissive surfaces per emissive_rule (base: the grouped lamps' shades bake no light; layer: only its lamps' shades
    do); a layer also gets Lightmass's environment colour black. Returns report lines."""
    path = world.get_path_name().split(".")[0]
    if not path.endswith(SUFFIX):
        raise RuntimeError(f"set_state works on the {SUFFIX} copy only, not {path}")
    groups_ = groups_ if groups_ is not None else groups(world)
    lights = lights_of(world)
    plan = plan_state(lights, groups_, group_on)
    report = []
    for e in lights:
        change = plan.get(e["label"])
        if not change:
            continue
        a = e["actor"]
        a.modify()
        if "hidden" in change:
            # the dome is Movable (outside Lightmass) and unlit: hidden so nothing of it can reach the bake
            a.set_actor_hidden_in_game(True)
            a.static_mesh_component.set_editor_property("visible", False)
            report.append(f"{e['label']}: hidden")
            continue
        comp = a.get_component_by_class(unreal.SkyLightComponent) if e["kind"] == "sky" \
            else a.get_component_by_class(unreal.LightComponent)
        comp.set_editor_property("affects_world", change["affects_world"])
        if "intensity" in change:
            comp.set_editor_property("intensity", change["intensity"])
        report.append(f"{e['label']} ({e['kind']}): " + ("on" if change["affects_world"] else "off")
                      + (f", intensity {change['intensity']}" if "intensity" in change else ""))
    rule = emissive_rule(groups_, group_on)
    by_label = {e["label"]: e["actor"] for e in lights if e["kind"] == "lamp"}
    meshes = lambda labels: {c.get_path_name(): c for l in labels if by_label.get(l)  # noqa: E731
                             for c in _lamp_mesh_components(by_label[l])}
    keep, off = meshes(rule["keep_lamps"]), meshes(rule["off_lamps"])
    n_lamp = sum(_emissive_off(c) for p, c in off.items() if p not in keep)
    n_other = 0
    if rule["others_off"]:
        for actor in _actors(world, unreal.Actor):
            for c in actor.get_components_by_class(unreal.StaticMeshComponent):
                p = c.get_path_name()
                if p not in keep and p not in off and _emissive_off(c):
                    n_other += 1
    report.append(f"emissive static lighting off on {n_lamp} lamp meshes of the groups not lit here"
                  + (f" and {n_other} other surfaces" if rule["others_off"] else "")
                  + (f"; kept on {len(keep)} lamp meshes of the lit groups" if keep else ""))
    if group_on is not None:
        # nothing but the group's lamps may light a layer: Lightmass's environment colour (the "sky" behind
        # everything) black
        ws = world.get_world_settings()
        ws.modify()
        ls = ws.get_editor_property("lightmass_settings")
        ls.set_editor_property("environment_color", unreal.Color(0, 0, 0, 255))
        ls.set_editor_property("environment_intensity", 0.0)
        ws.set_editor_property("lightmass_settings", ls)
        report.append("Lightmass environment black")
    return report


def scenario_state(world, preset_id: str, groups_: dict[str, list[str]] | None = None) -> list[str]:
    """A lighting scenario's base on the loaded world, which must be the COPY: the preset's sky, sun and exposure
    (lighting_presets.apply_settings: nothing written to intake.json, the map not saved here, the dome on its own
    material M_WS_HDRISky_<id>), then the base state (set_state(world, None): every lamp group off and its shades
    baking no light). Returns report lines."""
    from webship import lighting_presets
    path = world.get_path_name().split(".")[0]
    if not path.endswith(SUFFIX):
        raise RuntimeError(f"scenario_state works on the {SUFFIX} copy only, not {path}")
    report = lighting_presets.apply_settings(world, lighting_presets.preset_settings(preset_id),
                                             dome_material=f"M_WS_HDRISky_{slug(preset_id)}")
    return [f"scenario {preset_id}"] + report + set_state(world, None, groups_)
