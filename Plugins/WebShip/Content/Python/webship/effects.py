"""Twinmotion effect anchors -> Niagara actors in the map + WebShip/effects.json for the three.js viewer (Phase 2, F1-1).

Twinmotion exports a particle effect AND a sound emitter as an empty Actor (label, transform, tag
"Twinmotion.ResourceID.<GUID>", no mesh, no parameters; Docs/notes/twinmotion-particles-2026-12-11.md). Which item it
is comes from the .tm (tmfile.anchors: GUID -> UE asset path; verified), else from the label against the catalog
(Templates/Particles/catalog.json "match"."labels"; guess, except Waterfall and Fountain_A). A thin card mesh
("flame_1" in SUITE_1, a SketchUp component, no .tm) matches the catalog's "card" entries.

    anchors = effects.find_anchors(world, intake.load_intake())
    report = effects.place(world, anchors)              # Niagara actors FX_<type>_<n>, tag "webship-fx"
    effects.write_json(project_dir, anchors)            # <Project>/WebShip/effects.json, glTF frame

`unreal` is imported inside the functions that need it, so classification, the label fallback and the JSON writer run
outside the editor (Tests/test_effects.py). The Niagara systems at the catalog's "unreal"."niagara" paths are NOT
shipped: an operator authors or imports that library once; a missing system places nothing and is listed in the
report, while effects.json still gets the entry (the viewer draws it without Unreal).
"""

from __future__ import annotations

import copy
import fnmatch
import json
import os
from pathlib import Path

from webship import tmfile

TAG_PREFIX = "Twinmotion.ResourceID."
FX_TAG = "webship-fx"
FX_PREFIX = "FX_"
CARD_MAX_THICKNESS_CM = 5.0     # SUITE_1's flame card is 0.3 cm thick; a 5 cm slab is no longer a card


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


def tm_map(intake: dict) -> dict:
    """tmfile.anchors of the project's .tm when intake "twinmotion"."path" is a readable file, else {}."""
    p = (intake.get("twinmotion") or {}).get("path")
    if not p or not os.path.isfile(p):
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
    return out


def _params(catalog: dict, a: dict) -> dict:
    e = _entry(catalog, a["type"], bool(a.get("card"))) if a.get("type") else None
    return copy.deepcopy(e["defaults"]) if e else {}


def place(world, anchors: list, catalog: dict | None = None) -> dict:
    """Spawn one NiagaraActor per particle anchor whose system exists at the catalog's "unreal"."niagara" path.
    Idempotent: the previous FX_ actors (tag webship-fx) are removed first. Sets a["niagara_present"]. Returns
    {"placed": n, "missing": [system paths], "removed": n}. Never raises for a missing system or an absent Niagara
    plugin: that is a library the operator still has to author (or import), not a failure."""
    import unreal
    catalog = catalog or load_catalog()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if FX_TAG in [str(t) for t in actor.tags]:
            eas.destroy_actor(actor)
            removed += 1
    missing: list = []
    placed = 0
    counts: dict = {}
    niagara_actor = getattr(unreal, "NiagaraActor", None)       # absent when the Niagara plugin is not enabled
    for a in anchors:
        a["niagara_present"] = False
        if a["kind"] != "particle" or not a.get("type"):
            continue
        e = _entry(catalog, a["type"], bool(a.get("card")))
        path = (e or {}).get("unreal", {}).get("niagara")
        if not path:
            continue
        if niagara_actor is None or not unreal.EditorAssetLibrary.does_asset_exist(path):
            if path not in missing:
                missing.append(path)
            continue
        system = unreal.EditorAssetLibrary.load_asset(path)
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
        a["niagara_present"] = True
        placed += 1
    for p in missing:
        _log(f"the Niagara system {p} does not exist: nothing placed for it. Author or import the WebShip Niagara "
             "library once (catalog.json \"unreal\".\"niagara\" lists the paths); effects.json still carries the effect "
             "for the viewer.", True)
    return {"placed": placed, "missing": missing, "removed": removed}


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
            audio.append({"name": a["name"], "position": to_gltf(*a["loc"]), "asset": a.get("asset")})
    data = {"frame": "gltf-metres", "effects": effects, "audio": audio}
    path = os.path.join(project_dir, "WebShip", "effects.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return path


def summary(anchors: list) -> dict:
    by_type: dict = {}
    for a in anchors:
        if a["kind"] == "particle" and a.get("type"):
            by_type[a["type"]] = by_type.get(a["type"], 0) + 1
    return {"anchors": sum(1 for a in anchors if a["kind"] in ("particle", "audio")), "by_type": by_type,
            "audio": sum(1 for a in anchors if a["kind"] == "audio")}
