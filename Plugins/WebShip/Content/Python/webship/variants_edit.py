"""Edit variants.json from the editor selection (WebShip menu / panel): grabbable objects and variant groups.

variants.json is shared by the Quest APK and the three.js viewer:
- grabbable: wildcards. The APK matches static mesh asset names; three.js matches glTF node names = actor labels
  (a trailing copy number ignored). So each selected object adds its mesh name, plus its label when the mesh name
  pattern wouldn't find it in three.js.
- groups: {name, targets: [material paths], options: [{name, material: path | null}]}.

The pure functions (add_grabbable, remove_grabbable, add_variant_group, merge_groups, merge_grabbable,
library_materials) work on plain data and are tested without Unreal; the *_from_selection functions read the editor
selection. merge_groups is how a Blender scene's Variants section reaches this file (webship/usd_intake.py
apply_variants); library_materials is what the glTF export puts on swatches (webship/gltf_scene.py material_library).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re

NEW_SPEC_COMMENT = ("WebShip VR setup (Quest APK + three.js viewer). groups: each swaps every mesh slot that uses one of "
                    "its targets; material null = original. grabbable: static mesh / actor name wildcards.")


# ============================================================================================ pure logic

def three_name(label: str) -> str:
    """The glTF node name three.js sees for an actor label (GLTFLoader sanitizes: spaces -> _, drops []:./)."""
    return re.sub(r"[\[\]\.:/]", "", re.sub(r"\s", "_", label))


def three_matches(pattern: str, name: str) -> bool:
    """grab.js rule: wildcard, case-insensitive, on the name or the name without its trailing digits."""
    p, n = pattern.lower(), name.lower()
    return fnmatch.fnmatchcase(n, p) or fnmatch.fnmatchcase(re.sub(r"\d+$", "", n), p)


def mesh_matches(pattern: str, mesh: str) -> bool:
    return fnmatch.fnmatchcase(mesh.lower(), pattern.lower())


def add_grabbable(spec: dict, objects: list[dict]) -> list[str]:
    """objects: [{label, meshes: [mesh asset names]}]. Adds what's missing for both the APK and three.js.
    Returns the patterns added."""
    pats = spec.setdefault("grabbable", [])
    added = []
    for o in objects:
        for mesh in o.get("meshes", []):
            if not any(mesh_matches(p, mesh) for p in pats):
                pats.append(mesh)
                added.append(mesh)
        label = three_name(o.get("label", ""))
        if label and not any(three_matches(p, label) for p in pats):
            pats.append(label)
            added.append(label)
    return added


def remove_grabbable(spec: dict, objects: list[dict]) -> tuple[list[str], list[str]]:
    """Removes the patterns that make these objects grabbable. Wildcard patterns that also cover other objects are
    kept and reported (edit them by hand). Returns (removed, kept_wildcards)."""
    pats = spec.get("grabbable", [])
    removed, kept = [], []
    for o in objects:
        label = three_name(o.get("label", ""))
        for p in list(pats):
            hit = any(mesh_matches(p, m) for m in o.get("meshes", [])) or (label and three_matches(p, label))
            if not hit:
                continue
            if "*" in p or "?" in p:
                if p not in kept:
                    kept.append(p)
            else:
                pats.remove(p)
                removed.append(p)
    return removed, kept


def short_name(path: str) -> str:
    """'/Game/X/MI_Floor_Oak.MI_Floor_Oak' -> 'Floor Oak'."""
    name = path.rsplit("/", 1)[-1].split(".")[0]
    for prefix in ("MI_", "M_", "MAT_"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name.replace("_", " ").strip() or path


def add_variant_group(spec: dict, target: str, options: list[str], group_name: str | None = None) -> dict:
    """Adds (or extends) the group whose targets contain `target` with these option materials. 'Original' (null) is
    always the first option. Returns {group, created, added}."""
    groups = spec.setdefault("groups", [])
    group = next((g for g in groups if target in g.get("targets", [])), None)
    created = group is None
    if created:
        group = {"name": group_name or short_name(target), "targets": [target],
                 "options": [{"name": "Original", "material": None}]}
        groups.append(group)
    have = {o.get("material") for o in group["options"]}
    added = []
    for m in options:
        if m == target or m in have:
            continue
        group["options"].append({"name": short_name(m), "material": m})
        have.add(m)
        added.append(m)
    return {"group": group["name"], "created": created, "added": added}


def merge_groups(spec: dict, groups: list[dict]) -> dict:
    """Merge groups made elsewhere (a Blender scene's Variants section, through the USD intake) into variants.json
    WITHOUT clobbering what is there, by add_variant_group's rules: a new group whose name (case-insensitive) or any of
    whose targets matches an existing group EXTENDS it (missing targets and options added, an option judged by its
    material; the existing names, order and default kept); otherwise it is appended. A group's "default" (an option
    index, 0 = the first) is kept on a new group only when not 0. Returns {"added": [names], "extended": {name: n new
    targets + options}}."""
    have = spec.setdefault("groups", [])
    added, extended = [], {}
    for g in groups or []:
        tg = [t for t in g.get("targets") or [] if t]
        if not tg:
            continue
        name = g.get("name") or short_name(tg[0])
        old = next((x for x in have if str(x.get("name", "")).lower() == str(name).lower()
                    or set(x.get("targets") or []) & set(tg)), None)
        if old is None:
            new = {"name": name, "targets": list(tg), "options": []}
            mats = set()
            for o in g.get("options") or []:
                if o.get("material") in mats:
                    continue
                mats.add(o.get("material"))
                new["options"].append({"name": o.get("name") or (short_name(o["material"]) if o.get("material") else "Original"),
                                       "material": o.get("material")})
            if not any(o["material"] is None for o in new["options"]):
                new["options"].insert(0, {"name": "Original", "material": None})
            src = g.get("options") or []
            d = g.get("default")
            if isinstance(d, int) and not isinstance(d, bool) and 0 < d < len(src):   # by material: the list may have moved
                k = next((i for i, o in enumerate(new["options"]) if o["material"] == src[d].get("material")), 0)
                if k:
                    new["default"] = k
            have.append(new)
            added.append(name)
            continue
        n = 0
        for t in tg:
            if t not in old.setdefault("targets", []):
                old["targets"].append(t)
                n += 1
        mats = {o.get("material") for o in old.setdefault("options", [])}
        for o in g.get("options") or []:
            if o.get("material") in mats:
                continue
            old["options"].append({"name": o.get("name") or short_name(o["material"]), "material": o.get("material")})
            mats.add(o.get("material"))
            n += 1
        if n:
            extended[old.get("name")] = n
    return {"added": added, "extended": extended}


def merge_grabbable(spec: dict, patterns: list[str]) -> list[str]:
    """Adds the patterns variants.json does not have yet (exact text). Returns those added."""
    pats = spec.setdefault("grabbable", [])
    added = []
    for p in patterns or []:
        p = str(p or "").strip()
        if p and p not in pats:
            pats.append(p)
            added.append(p)
    return added


def library_materials(spec: dict, used: set[str] | None = None) -> list[str]:
    """The option materials the scene file must carry on a swatch (the glTF export's material library: an option worn
    by no mesh is not exported, so the viewer would show it "(n/a)"): every non-null option material of every group
    that is not in `used` (the materials the level's meshes wear), each once, in order."""
    used = used or set()
    out = []
    for g in spec.get("groups") or []:
        for o in g.get("options") or []:
            m = o.get("material")
            if m and m not in used and m not in out:
                out.append(m)
    return out


def load_spec(path: str, map_path: str | None) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    return {"_comment": NEW_SPEC_COMMENT, "map": map_path, "grabbable": [], "groups": []}


def save_spec(path: str, spec: dict) -> None:
    """Write variants.json; the previous version is kept as variants.json.bak for undo_last (UX audit F05)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")
    if os.path.exists(path):
        os.replace(path, path + ".bak")
    os.replace(tmp, path)


def undo_last(path: str) -> bool:
    """Swap variants.json and variants.json.bak (so a second undo redoes). False when there is nothing to undo."""
    bak = path + ".bak"
    if not os.path.exists(bak):
        return False
    tmp = path + ".swap"
    if os.path.exists(path):
        os.replace(path, tmp)
    os.replace(bak, path)
    if os.path.exists(tmp):
        os.replace(tmp, bak)
    return True


# ============================================================================================ editor selection

def _unreal():
    import unreal
    return unreal


def selected_objects() -> list[dict]:
    """Selected level actors that have static meshes: [{label, meshes, materials: [paths], actor}]."""
    unreal = _unreal()
    infos = [object_info(a) for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_selected_level_actors()]
    return [i for i in infos if i["meshes"]]


def object_info(actor) -> dict:
    """{label, meshes: [static mesh names], materials: [paths of the materials it renders with]}."""
    unreal = _unreal()
    meshes, mats = [], []
    for c in actor.get_components_by_class(unreal.StaticMeshComponent):
        if c.static_mesh:
            meshes.append(c.static_mesh.get_name())
            for m in c.get_materials():
                if m is not None and m.get_path_name() not in mats:
                    mats.append(m.get_path_name())
    return {"label": actor.get_actor_label(), "meshes": sorted(set(meshes)), "materials": mats}


def selected_materials() -> list[str]:
    """Materials / material instances selected in the Content Browser (paths)."""
    unreal = _unreal()
    return [a.get_path_name() for a in unreal.EditorUtilityLibrary.get_selected_assets()
            if isinstance(a, unreal.MaterialInterface)]


def materials_in_map(world) -> set[str]:
    unreal = _unreal()
    used = set()
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh:
                used.update(m.get_path_name() for m in c.get_materials() if m is not None)
    return used


def pick_target(objects: list[dict], picked: list[str]) -> tuple[str | None, list[str], str]:
    """Which material of the selected object(s) the group swaps, and which picked materials are its options.
    Rule: a picked material the objects use is the target; else the objects' only material. Returns
    (target, options, problem)."""
    used = []
    for o in objects:
        for m in o["materials"]:
            if m not in used:
                used.append(m)
    in_both = [m for m in picked if m in used]
    if len(in_both) > 1:
        return None, [], ("Several of the selected materials are on the selected object: select only the one to "
                          "swap plus the new ones.")
    if in_both:
        target = in_both[0]
    elif len(used) == 1:
        target = used[0]
    elif not used:
        return None, [], "Select an object in the viewport (the surface to swap)."
    else:
        names = "\n".join("- " + short_name(m) for m in used)
        return None, [], (f"The selected object has {len(used)} materials:\n{names}\n\nAlso select the one to swap in "
                          "the Content Browser (with the new ones).")
    return target, [m for m in picked if m != target], ""
