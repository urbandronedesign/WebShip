"""Twinmotion effect anchors -> Niagara actors in the map + WebShip/effects.json for the three.js viewer (Phase 2, F1-1).

Twinmotion exports a particle effect AND a sound emitter as an empty Actor (label, transform, tag
"Twinmotion.ResourceID.<GUID>", no mesh, no parameters; Docs/notes/twinmotion-particles-2026-12-11.md). Which item it
is comes from the .tm (tmfile.anchors: GUID -> UE asset path; verified), else from the label against the catalog
(Templates/Particles/catalog.json "match"."labels"; guess, except Waterfall and Fountain_A). A thin card mesh
("flame_1" in SUITE_1, a SketchUp component, no .tm) matches the catalog's "card" entries.

    anchors = effects.find_anchors(world, intake.load_intake())
    report = effects.place(world, anchors)              # Niagara actors FX_<type>_<n>, tag "webship-fx"
    effects.attach_sounds(anchors, intake.load_intake(), project_dir)   # WAVs -> <Project>/WebShip/audio, settings from the .tm
    effects.place_sounds(world, anchors)                # AmbientSound actors WS_Sound_<name> (waves under /Game/WebShip/Audio)
    effects.write_json(project_dir, anchors)            # <Project>/WebShip/effects.json, glTF frame

`unreal` is imported inside the functions that need it, so classification, the label fallback and the JSON writer run
outside the editor (Tests/test_effects.py). The Niagara systems ship in the plugin content (/WebShip/FX/NS_<Type>,
scripted from the engine's Niagara templates by webship/fx_library.py, menu "Rebuild Niagara library"); a project
overrides one by saving its own at /Game/WebShip/FX/NS_<Type> (system_candidates: project first). Each placed system
gets the catalog defaults of its entry through its user parameters (User.Colour / SpawnRate / Size / Speed), and an
entry with a "light" gets a small point light attached. A system found at neither path places nothing and is listed
in the report, while effects.json still gets the entry (the viewer draws it without Unreal).
"""

from __future__ import annotations

import copy
import fnmatch
import json
import os
from pathlib import Path

from webship import tmfile, tmsounds

TAG_PREFIX = "Twinmotion.ResourceID."
FX_TAG = "webship-fx"
FX_PREFIX = "FX_"
PLUGIN_FX = "/WebShip/FX/"      # the library shipped with the plugin (fx_library.FX_DIR)
PROJECT_FX = "/Game/WebShip/FX/"  # a project's own system of the same name wins over the plugin's
CARD_MAX_THICKNESS_CM = 5.0     # SUITE_1's flame card is 0.3 cm thick; a 5 cm slab is no longer a card


def is_fx(actor) -> bool:
    """An actor effects.place made (the NiagaraActor or its light). Every light enumeration of WebShip skips these:
    the lighting setup would make the light Static and bake it, the bake audit and light layers would count it as a
    Twinmotion lamp, "Remove Twinmotion lighting" would delete it, lights.json would double the viewer's own."""
    return FX_TAG in [str(t) for t in actor.tags]


def catalog_path() -> Path:
    # .../Plugins/WebShip/Content/Python/webship/effects.py -> .../Plugins/WebShip/Templates/Particles/catalog.json
    return Path(__file__).resolve().parents[3] / "Templates" / "Particles" / "catalog.json"


def load_catalog(path: str | Path | None = None) -> dict:
    with open(path or catalog_path(), encoding="utf-8") as f:
        return json.load(f)


def to_gltf(x: float, y: float, z: float) -> list:
    """UE point (cm, Z up) -> glTF (m, Y up): (X, Z, Y) / 100. Same formula as collision_export.to_gltf, which imports
    unreal and so cannot be used by the plain-Python tests; Tests/test_effects.py pins the two together."""
    return [round(x * 0.01, 4), round(z * 0.01, 4), round(y * 0.01, 4)]


def classify_label(label: str, catalog: dict, card: bool = False) -> dict:
    """{"kind": "audio"|"particle"|"none", "type": ..., "entry": catalog entry id}. The label fallback (no .tm, or a
    GUID the .tm does not know). Audio labels first: Twinmotion's sound emitters look exactly like particle anchors.
    A label the audio list names whose type is the list's "except_type" ("Fountain_A") is audio AND also gets the
    default jet ("also_type"): the note in catalog.json says the sound has no visible water of its own."""
    low = (label or "").lower()
    if not low:
        return {"kind": "none", "type": None}
    aud = catalog.get("audio_anchors", {})
    entries = catalog.get("entries", [])
    if not card and any(fnmatch.fnmatchcase(low, p.lower()) for p in aud.get("labels", [])):
        out = {"kind": "audio", "type": None}
        exc = aud.get("except_type")
        if exc and any(e["type"] == exc and any(fnmatch.fnmatchcase(low, p.lower()) for p in e["match"].get("labels", []))
                       for e in entries):
            out["also_type"] = exc
        return out
    for e in entries:
        m = e.get("match", {})
        if bool(m.get("card")) != card or m.get("scene_wide"):
            continue
        if any(fnmatch.fnmatchcase(low, p.lower()) for p in m.get("labels", [])):
            return {"kind": "particle", "type": e["type"], "entry": e["id"]}
    return {"kind": "none", "type": None}


def _entry(catalog: dict, type_: str, card: bool = False) -> dict | None:
    cands = [e for e in catalog.get("entries", []) if e["type"] == type_]
    # a card hit takes the card entry's own (smaller) defaults; otherwise the plain entry of the type
    pick = [e for e in cands if bool(e.get("match", {}).get("card")) == card] or cands
    return pick[0] if pick else None


def resource_guid(tags) -> str | None:
    for t in tags:
        s = str(t)
        if s.startswith(TAG_PREFIX):
            return s[len(TAG_PREFIX):].replace("-", "").lower()
    return None


def tm_path(intake: dict) -> str | None:
    """The project's .tm: intake "source_tm" (a batch job that gave a .udatasmith AND its .tm, or an import that was
    made from one), else "twinmotion"."path". None when neither names a readable file."""
    for p in (intake.get("source_tm"), (intake.get("twinmotion") or {}).get("path")):
        if p and os.path.isfile(p):
            return str(p)
    return None


def tm_map(intake: dict) -> dict:
    """tmfile.anchors of the project's .tm (tm_path) when it is a readable file, else {}."""
    p = tm_path(intake)
    if not p:
        return {}
    try:
        return tmfile.anchors(p)
    except Exception as e:  # noqa: BLE001 - not a .tm we can read: fall back to labels
        _log(f"the .tm {p} is not readable ({e}): anchors are classified by label")
        return {}


def _log(msg: str, warn: bool = False) -> None:
    try:
        import unreal
        (unreal.log_warning if warn else unreal.log)(f"WebShip effects: {msg}")
    except ImportError:
        print(f"WebShip effects: {msg}")


def _anchor(actor, label, guid, kind, type_, name, asset, source, origin=None) -> dict:
    loc = origin or actor.get_actor_location()
    rot = actor.get_actor_rotation()
    sc = actor.get_actor_scale3d()
    return {"label": label, "guid": guid, "kind": kind, "type": type_, "name": name or label, "asset": asset,
            "source": source, "loc": [loc.x, loc.y, loc.z], "rot": [rot.pitch, rot.yaw, rot.roll],
            "scale": max(abs(sc.x), abs(sc.y), abs(sc.z)) or 1.0, "actor": actor}


def find_anchors(world, intake: dict, catalog: dict | None = None) -> list:
    """Effect and sound anchors of the map: empty (no mesh component, no attached actors: a Twinmotion GROUP is an
    empty Actor with the same tag and has children) Actors tagged Twinmotion.ResourceID.*, classified through the .tm
    when it can be read, else by label; plus thin card meshes whose label the catalog lists with "card": true.
    Each: {label, guid, kind particle|audio, type, name, asset, source tm|label|card, loc, rot, scale, actor}."""
    import unreal
    catalog = catalog or load_catalog()
    tm = tm_map(intake)
    out: list = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        label = actor.get_actor_label()
        tags = list(actor.tags)
        if FX_TAG in [str(t) for t in tags]:
            continue                                            # ours from a previous run
        guid = resource_guid(tags)
        has_mesh = bool(actor.get_components_by_class(unreal.MeshComponent))
        if guid and not has_mesh and not actor.get_attached_actors():
            info = tm.get(guid)
            if info:
                c = tmfile.classify(info["asset"], catalog)
                if c["kind"] == "particle" and c["type"] is None:        # a library folder the catalog lacks
                    c = {**classify_label(info["name"] or label, catalog), "folder": c["folder"]}
                    if c["kind"] != "particle":
                        _log(f"{label}: library folder {c.get('folder')!r} is not in the catalog: skipped", True)
                        continue
                if c["kind"] in ("particle", "audio"):
                    out.append(_anchor(actor, label, guid, c["kind"], c["type"], info["name"], info["asset"], "tm"))
                continue                                        # "other": a group or an item that is neither
            c = classify_label(label, catalog)
            if c["kind"] in ("particle", "audio"):
                out.append(_anchor(actor, label, guid, c["kind"], c["type"], label, None, "label"))
                if c.get("also_type"):
                    out.append(_anchor(actor, label, guid, "particle", c["also_type"], label, None, "label"))
            continue
        if has_mesh and isinstance(actor, unreal.StaticMeshActor):
            c = classify_label(label, catalog, card=True)
            if c["kind"] != "particle":
                continue
            origin, extent = actor.get_actor_bounds(False)
            if min(extent.x, extent.y, extent.z) * 2 > CARD_MAX_THICKNESS_CM:
                continue
            base = unreal.Vector(origin.x, origin.y, origin.z - extent.z)       # the flame stands on the card's base
            a = _anchor(actor, label, None, "particle", c["type"], label, None, "card", origin=base)
            a["card"] = True
            out.append(a)
    out += [blender_anchor(r) for r in (intake.get("blender_sounds") or [])]   # speakers of a Blender intake
    return out


def blender_anchor(row: dict) -> dict:
    """An audio anchor for a Blender speaker, from the intake.json "blender_sounds" row usd_intake.apply_sounds wrote:
    {name, id, file "audio/<id>.<ext>" | None, position_cm (Unreal), volume, radius_m}. Its sound row and settings are
    already there (attach_sounds leaves a "blender" anchor alone: no Twinmotion cache, no .tm), so write_json /
    place_sounds treat it like any other emitter. Pure Python."""
    f = row.get("file")
    return {"label": row["name"], "guid": None, "kind": "audio", "type": None, "name": row["name"], "asset": None,
            "source": "blender", "loc": list(row.get("position_cm") or [0, 0, 0]), "rot": [0.0, 0.0, 0.0], "scale": 1.0,
            "actor": None,
            "sound_row": {"id": row["id"], "sound": row["id"], "file": f, "missing": False} if f else None,
            "sound_settings": {"volume": row.get("volume", 1.0), "radius_m": row.get("radius_m")}}


def _params(catalog: dict, a: dict) -> dict:
    e = _entry(catalog, a["type"], bool(a.get("card"))) if a.get("type") else None
    return copy.deepcopy(e["defaults"]) if e else {}


def system_candidates(path: str) -> list:
    """Where to look for a catalog system, in order: the project's override (/Game/WebShip/FX/<name>), then the
    catalog's own path (the plugin library). A path outside /WebShip/FX/ (a hand-edited catalog) is used as is."""
    if path.startswith(PLUGIN_FX):
        return [PROJECT_FX + path[len(PLUGIN_FX):], path]
    return [path]


def user_values(params: dict) -> dict:
    """The catalog defaults of an entry as the library's user parameters: {name: ("color", (r, g, b, 1)) |
    ("float", x)}. size_m stays in metres and speed in m/s: the systems convert to cm themselves."""
    out = {}
    c = params.get("colour")
    if isinstance(c, (list, tuple)) and len(c) == 3:
        out["User.Colour"] = ("color", (float(c[0]), float(c[1]), float(c[2]), 1.0))
    for key, name in (("rate", "User.SpawnRate"), ("size_m", "User.Size"), ("speed", "User.Speed")):
        if isinstance(params.get(key), (int, float)):
            out[name] = ("float", float(params[key]))
    return out


def _set_user_params(comp, system, values: dict, label: str) -> list:
    """Set the values the system exposes as user parameters; log (never fail) the ones it does not have. Set in the
    editor, SetVariable* also records a per-instance override (UNiagaraComponent::SetParameterOverride), so the values
    are saved with the actor. Returns the names set."""
    import unreal
    try:
        have = {str(p.get_editor_property("parameter_name")) for p in
                unreal.NiagaraFunctionLibrary.get_all_user_parameters(system)}
    except Exception:  # noqa: BLE001 - no way to list them: try every one, the setters ignore unknown names
        have = set(values)
    done, absent = [], []
    for name, (kind, v) in values.items():
        if name not in have and name.split(".", 1)[-1] not in have:
            absent.append(name)
            continue
        if kind == "color":
            comp.set_variable_linear_color(name, unreal.LinearColor(*v))
        else:
            comp.set_variable_float(name, v)
        done.append(name)
    if absent:
        _log(f"{label}: the system has no user parameter {absent} (a project override without them?): left at its own values")
    return done


def _add_light(eas, fx, a: dict, light: dict, n: int):
    """A small movable point light on the effect (catalog "light": colour, intensity_cd), as a separate PointLight
    actor attached to the NiagaraActor and tagged like it, so the next place() removes it too. No shadows and no
    flicker (the web viewer flickers its own; lights_export leaves webship-fx actors out)."""
    import unreal
    pl = eas.spawn_actor_from_class(unreal.PointLight, unreal.Vector(*a["loc"]) + unreal.Vector(0, 0, 20.0 * a["scale"]))
    if pl is None:
        _log(f"could not spawn the light of {a['label']}", True)
        return None
    comp = pl.get_editor_property("point_light_component")
    comp.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    comp.set_editor_property("intensity_units", unreal.LightUnits.CANDELAS)
    comp.set_editor_property("intensity", float(light.get("intensity_cd", 10)))
    # light_color is an sRGB FColor: the catalog's linear colour ^(1/2.2) (lights_export reads it back with ^2.2)
    r, g, b = [int(round(max(0.0, min(1.0, float(x))) ** (1 / 2.2) * 255)) for x in (light.get("colour") or [1.0, 0.6, 0.3])]
    comp.set_editor_property("light_color", unreal.Color(r=r, g=g, b=b, a=255))
    comp.set_editor_property("cast_shadows", False)
    # reach grows with the flame: ~4 m for a 40 cm fire, ~1 m for a candle
    comp.set_editor_property("attenuation_radius", max(100.0, 1000.0 * float(a.get("size_m") or 0.4)))
    pl.set_actor_label(f"{FX_PREFIX}{a['type']}_{n}_Light")
    pl.set_editor_property("tags", [unreal.Name(FX_TAG)])
    pl.attach_to_actor(fx, "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD,
                       unreal.AttachmentRule.KEEP_WORLD, False)
    try:
        pl.set_folder_path("WebShip/FX")
    except Exception:  # noqa: BLE001 - cosmetic
        pass
    return pl


def place(world, anchors: list, catalog: dict | None = None) -> dict:
    """Spawn one NiagaraActor per particle anchor whose system exists at the catalog's "unreal"."niagara" path.
    The system is looked up at system_candidates (project first, then the plugin library). A map never references the
    plugin's system: WebShip is an editor-only plugin, so /WebShip/ is not in a packaged APK or web build. The plugin
    system is copied into the project first (fx_library.ensure_project_copy: /Game/WebShip/FX/NS_<Type> and its
    material instance, tagged as WebShip's copy of the library version, refreshed when the library version moves on)
    and the copy is placed; a project system without that tag is the project's own and is used untouched. Its user
    parameters get the entry's catalog defaults (a card fire: the card's smaller ones) and an entry with a "light" gets
    a point light. Idempotent: the previous FX_ actors (tag webship-fx) are removed first. Sets a["niagara_present"]
    and a["niagara_system"]. Returns {"placed": n, "missing": [system paths], "removed": n, "lights": n,
    "systems": {path: count}, "copies": {project path: {system, material, material_path}}, "copy_failed": {...}}.
    Never raises for a missing system or an absent Niagara plugin: the library is rebuilt from the menu ("Rebuild
    Niagara library"), not a failure here. A copy that fails places the plugin system with a warning (it plays in the
    editor, not in a packaged build) and is listed in "copy_failed"."""
    import unreal
    catalog = catalog or load_catalog()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if FX_TAG in [str(t) for t in actor.tags]:
            eas.destroy_actor(actor)
            removed += 1
    missing: list = []
    placed = lights = 0
    counts: dict = {}
    used: dict = {}
    copies: dict = {}
    copy_failed: dict = {}
    niagara_actor = getattr(unreal, "NiagaraActor", None)       # absent when the Niagara plugin is not enabled
    if niagara_actor is not None:
        # A commandlet's asset registry has not scanned the plugin's content when the step starts (Serre, 2026-12-11:
        # the library was on disk and does_asset_exist said no): scan the two homes first, synchronously.
        unreal.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous([PLUGIN_FX.rstrip("/"), PROJECT_FX.rstrip("/")], True)
    for a in anchors:
        a["niagara_present"] = False
        if a["kind"] != "particle" or not a.get("type"):
            continue
        e = _entry(catalog, a["type"], bool(a.get("card")))
        path = (e or {}).get("unreal", {}).get("niagara")
        if not path:
            continue
        found = None
        if niagara_actor is not None:
            found = next((p for p in system_candidates(path) if unreal.EditorAssetLibrary.does_asset_exist(p)), None)
        if found is None:
            if path not in missing:
                missing.append(path)
            continue
        if path.startswith(PLUGIN_FX):
            # plugin found: copy it in; project found: ours of an older library version is refreshed, theirs kept.
            # On a failure keep what was found (the plugin's plays in the editor only; an old copy still plays)
            found = _project_copy(path, copies, copy_failed, fallback=found)
        system = unreal.EditorAssetLibrary.load_asset(found)
        loc, rot = unreal.Vector(*a["loc"]), unreal.Rotator(roll=a["rot"][2], pitch=a["rot"][0], yaw=a["rot"][1])
        fx = eas.spawn_actor_from_class(niagara_actor, loc, rot)
        if fx is None:
            _log(f"could not spawn a NiagaraActor for {a['label']}", True)
            continue
        comp = fx.get_editor_property("niagara_component")
        try:
            comp.set_asset(system)
        except Exception:  # noqa: BLE001 - the UFUNCTION is not exposed: the property is
            comp.set_editor_property("asset", system)
        n = counts[a["type"]] = counts.get(a["type"], 0) + 1
        fx.set_actor_label(f"{FX_PREFIX}{a['type']}_{n}")
        fx.set_actor_scale3d(unreal.Vector(a["scale"], a["scale"], a["scale"]))
        fx.set_editor_property("tags", [unreal.Name(FX_TAG)])
        try:
            fx.set_folder_path("WebShip/FX")
        except Exception:  # noqa: BLE001 - cosmetic
            pass
        params = e.get("defaults") or {}
        _set_user_params(comp, system, user_values(params), fx.get_actor_label())
        if params.get("light"):
            if _add_light(eas, fx, {**a, "size_m": params.get("size_m")}, params["light"], n) is not None:
                lights += 1
        a["niagara_present"] = True
        a["niagara_system"] = found
        used[found] = used.get(found, 0) + 1
        placed += 1
    for p in missing:
        _log(f"the Niagara system {p} does not exist (nor its project override {system_candidates(p)[0]}): nothing "
             "placed for it. WebShip > Rebuild Niagara library builds the plugin's; effects.json still carries the "
             "effect for the viewer.", True)
    for p, err in copy_failed.items():
        _log(f"could not copy {p} into the project ({err}): placed what was found instead; the plugin's own system "
             "plays in the editor but is NOT in a packaged Quest or web build", True)
    return {"placed": placed, "missing": missing, "removed": removed, "lights": lights, "systems": used,
            "copies": copies, "copy_failed": copy_failed}


def _project_copy(plugin_path: str, copies: dict, failed: dict, fallback: str) -> str:
    """The project path to place for a plugin system (once per place() call per system); `fallback` (what the lookup
    found) when the copy fails, recorded in `failed`."""
    from webship import fx_library
    if plugin_path in failed:
        return fallback
    dst = fx_library.project_path(plugin_path)
    if dst in copies:
        return dst
    try:
        copies[dst] = fx_library.ensure_project_copy(plugin_path)
        _log(f"{dst}: {copies[dst]['system']} (material {copies[dst]['material']}: {copies[dst]['material_path']})")
        return dst
    except Exception as e:  # noqa: BLE001 - placing the plugin system still shows the effect in the editor
        failed[plugin_path] = str(e)
        return fallback


def write_json(project_dir: str, anchors: list, catalog: dict | None = None) -> str:
    """<project>/WebShip/effects.json, glTF frame like lights.json: positions in metres (X, Z, Y)/100. rotation_yaw is
    the rotation about glTF +Y in degrees, right-handed: UE's yaw is left-handed about +Z, so it is negated. scale is
    the largest axis of the anchor's scale. params = the catalog defaults of the type (Twinmotion's own sliders were
    not decoded from the .tm, so nothing overrides them)."""
    catalog = catalog or load_catalog()
    effects, audio = [], []
    for a in anchors:
        if a["kind"] == "particle" and a.get("type"):
            effects.append({"type": a["type"], "name": a["name"], "position": to_gltf(*a["loc"]),
                            "rotation_yaw": round(-a["rot"][1], 3), "scale": round(a["scale"], 4),
                            "params": _params(catalog, a), "niagara_present": bool(a.get("niagara_present"))})
        elif a["kind"] == "audio":
            audio.append(tmsounds.audio_row(a, a.get("sound_row"), to_gltf(*a["loc"]), round(-a["rot"][1], 3)))
    data = {"frame": "gltf-metres", "effects": effects, "audio": audio}
    path = os.path.join(project_dir, "WebShip", "effects.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return path


def attach_sounds(anchors: list, intake: dict, project_dir: str, roots: list | None = None) -> dict:
    """For every audio anchor: copy its WAV out of Twinmotion's local library cache into <project>/WebShip/audio (once
    per distinct sound), read its volume and range from the .tm, and set a["sound_row"] (tmsounds.collect row) and
    a["sound_settings"]. Pure Python. Never raises for a sound that is not cached: it stays in effects.json with
    "file": null and is listed in the returned {"sounds": rows, "missing": [asset...], "no_asset": [labels],
    "settings": "tm"|"defaults"}. Anchors classified by label (no .tm) have no asset: "no_asset"."""
    audio = [a for a in anchors if a["kind"] == "audio"]
    tm = tm_path(intake)
    by_guid = {a["guid"] or f"label:{i}": {"asset": a.get("asset"), "name": a["name"]}
               for i, a in enumerate(audio) if a.get("asset")}
    rows = tmsounds.collect(tm, by_guid, os.path.join(project_dir, "WebShip", tmsounds.AUDIO_DIR), roots) if by_guid else []
    by_asset = {r["asset"]: r for r in rows}
    settings: dict = {}
    if tm and by_guid:
        try:
            settings = tmfile.sound_settings(tm)
        except Exception as e:  # noqa: BLE001 - settings are a bonus: defaults
            _log(f"the sound settings of the .tm could not be read ({e}): volume 1.0 and the default range", True)
    for a in audio:
        if a.get("source") == "blender":
            continue                                    # a Blender speaker: its row and settings came with the anchor
        a["sound_row"] = by_asset.get(a.get("asset"))
        a["sound_settings"] = settings.get(a.get("guid"))
    missing = [r["asset"] for r in rows if r["missing"]]
    for r in rows:
        if r["missing"]:
            _log(f"sound {r['sound']}: {r['reason']}: no WAV, the emitter stays in effects.json without a file", True)
    no_asset = [a["name"] for a in audio if not a.get("asset") and a.get("source") != "blender"]
    for n in no_asset:
        _log(f"sound emitter {n}: no .tm names its sound (label fallback): no WAV", True)
    return {"sounds": rows, "missing": missing, "no_asset": no_asset, "settings": "tm" if settings else "defaults"}


AUDIO_TAG = "webship-audio"
AUDIO_PREFIX = "WS_Sound_"
AUDIO_ASSETS = "/Game/WebShip/Audio"


def _import_wave(wav_path: str, asset_name: str):
    """Import a WAV as /Game/WebShip/Audio/<asset_name> (automated, replace existing) and return the loaded SoundWave."""
    import unreal
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", wav_path)
    task.set_editor_property("destination_path", AUDIO_ASSETS)
    task.set_editor_property("destination_name", asset_name)
    task.set_editor_property("automated", True)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("replace_existing_settings", True)
    task.set_editor_property("save", True)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    wave = unreal.EditorAssetLibrary.load_asset(f"{AUDIO_ASSETS}/{asset_name}")
    if wave is None or not isinstance(wave, unreal.SoundWave):
        raise RuntimeError(f"importing {wav_path} did not produce a SoundWave at {AUDIO_ASSETS}/{asset_name}")
    wave.set_editor_property("looping", True)
    if wave.get_editor_property("looping") is not True:
        raise RuntimeError(f"{asset_name}: looping did not stick")
    unreal.EditorAssetLibrary.save_loaded_asset(wave)
    return wave


def place_sounds(world, anchors: list, project_dir: str | None = None) -> dict:
    """Import each collected WAV as a SoundWave under /Game/WebShip/Audio and place one AmbientSound per audio anchor
    with a file: sound = the wave, volume_multiplier = volume, an attenuation override that fades out at radius_m
    (an inner 1 m, then a linear falloff to radius_m), label WS_Sound_<name>, tag webship-audio. Idempotent (previous
    tagged actors are removed first; the import replaces the wave). Reads every property back and RAISES when one is
    not what was set. Headless-safe. Needs attach_sounds first. Returns {"imported": n, "placed": n, "removed": n,
    "skipped": [names without a file]}."""
    import unreal
    from webship import intake as _intake
    project_dir = project_dir or _intake._project_dir()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if AUDIO_TAG in [str(t) for t in actor.tags]:
            eas.destroy_actor(actor)
            removed += 1
    waves: dict = {}
    skipped: list = []
    placed = 0
    counts: dict = {}
    for a in anchors:
        if a["kind"] != "audio":
            continue
        row = a.get("sound_row")
        if not row or not row.get("file") or not row["file"].lower().endswith(".wav"):
            skipped.append(a["name"])           # no file, or not a WAV (a Blender speaker's .ogg: the viewer plays it)
            continue
        if row["id"] not in waves:
            waves[row["id"]] = _import_wave(os.path.join(project_dir, "WebShip", row["file"].replace("/", os.sep)),
                                            row["id"])
        wave = waves[row["id"]]
        j = tmsounds.audio_row(a, row, [0, 0, 0], 0)
        loc, rot = unreal.Vector(*a["loc"]), unreal.Rotator(roll=a["rot"][2], pitch=a["rot"][0], yaw=a["rot"][1])
        actor = eas.spawn_actor_from_class(unreal.AmbientSound, loc, rot)
        if actor is None:
            raise RuntimeError(f"could not spawn an AmbientSound for {a['name']}")
        comp = actor.get_editor_property("audio_component")
        comp.set_editor_property("sound", wave)
        comp.set_editor_property("volume_multiplier", float(j["volume"]))
        att = comp.get_editor_property("attenuation_overrides")
        radius_cm = float(j["radius_m"]) * 100.0
        inner = min(100.0, radius_cm * 0.5)
        att.set_editor_property("attenuate", True)
        att.set_editor_property("attenuation_shape", unreal.AttenuationShape.SPHERE)
        att.set_editor_property("attenuation_shape_extents", unreal.Vector(inner, 0.0, 0.0))
        att.set_editor_property("falloff_distance", radius_cm - inner)
        comp.set_editor_property("attenuation_overrides", att)
        comp.set_editor_property("override_attenuation", True)
        n = counts[a["name"]] = counts.get(a["name"], 0) + 1
        actor.set_actor_label(f"{AUDIO_PREFIX}{tmsounds.safe_id(a['name'])}" + (f"_{n}" if n > 1 else ""))
        actor.set_editor_property("tags", [unreal.Name(AUDIO_TAG)])
        try:
            actor.set_folder_path("WebShip/Audio")
        except Exception:  # noqa: BLE001 - cosmetic
            pass
        # the effect, not the call: read it all back
        back = actor.get_editor_property("audio_component")
        bad = []
        if back.get_editor_property("sound") != wave:
            bad.append("sound")
        if abs(back.get_editor_property("volume_multiplier") - float(j["volume"])) > 1e-3:
            bad.append("volume_multiplier")
        if back.get_editor_property("override_attenuation") is not True:
            bad.append("override_attenuation")
        bat = back.get_editor_property("attenuation_overrides")
        if abs(bat.get_editor_property("falloff_distance") - (radius_cm - inner)) > 1.0:
            bad.append("falloff_distance")
        if wave.get_editor_property("looping") is not True:
            bad.append("looping")
        if bad:
            raise RuntimeError(f"{actor.get_actor_label()}: {bad} did not take")
        placed += 1
    for n in skipped:
        _log(f"sound {n}: no WAV: no AmbientSound placed", True)
    return {"imported": len(waves), "placed": placed, "removed": removed, "skipped": skipped}


def summary(anchors: list) -> dict:
    by_type: dict = {}
    for a in anchors:
        if a["kind"] == "particle" and a.get("type"):
            by_type[a["type"]] = by_type.get(a["type"], 0) + 1
    return {"anchors": sum(1 for a in anchors if a["kind"] in ("particle", "audio")), "by_type": by_type,
            "audio": sum(1 for a in anchors if a["kind"] == "audio")}
