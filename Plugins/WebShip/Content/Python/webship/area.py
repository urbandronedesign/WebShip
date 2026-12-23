"""The best-quality area (intake.json "zones" "play"), set without editing a file (Docs/PLAN_PREPARE_IN_UNREAL.md).

Three ways, the first that applies wins:
  1. a marker made in Twinmotion: an object named WebShip_Area_15m around the building. take_marker() reads its bounds
     right after the Datasmith import, adds the margin its name carries (none = 0 m) and deletes it from the map, so it
     is never optimized, baked or exported;
  2. the selection in the viewport + a margin (use_selection). Over a marker's area it asks first (from_marker): one
     press with a neighbour's roof selected moved the area, the start point and the bake there (G4, 2026-12-23);
  3. nothing: zones.propose() guesses it in the plan step, as before.

intake.json "zones" stays the only place the area lives: every step reads it there (zones.get), and the plan step keeps
one that is already set. The area is horizontal (X and Y), as zones.py uses it.

Once the optimize step ran, the area is locked: meshes outside it were reduced and can't be brought back, so changing
it would only change the numbers, not the scene. A new import unlocks it (intake.import_datasmith forgets the old
map's plan and steps).

The functions above the "in the editor" line are pure (no unreal calls): Tests/test_area.py.
"""

from __future__ import annotations

import re

MARKER_RE = re.compile(r"^webship[ _-]*area(?:[ _-]+(\d+(?:[.,]\d+)?)\s*m)?(?:[ _-]+\d+)?$", re.IGNORECASE)
DEFAULT_MARGIN_M = 15.0
DEFAULT_RING_M = 50.0          # zones "mid_radius_m": the reduced ring around the area (the interior profile's value)
MAX_MARGIN_M = 500.0
MAX_RING_M = 5000.0
BACKDROP_CM = 25000.0          # half extent over this (a 500 m mesh) = ground or sky, never the building (zones.py)
SHOW_SECONDS = 60.0
MARKER_SOURCE = "the marker "    # zones "source" of a marker's area starts with it


def marker_margin(label: str) -> float | None:
    """The margin in metres a marker's name carries ("WebShip_Area_15m" -> 15, "WebShip_Area" -> 0), None when the
    label isn't a marker. The importer may add _1, _2... to a name: ignored."""
    m = MARKER_RE.match((label or "").strip())
    if m is None:
        return None
    return float((m.group(1) or "0").replace(",", "."))


def number(text: str, default: float, top: float, what: str) -> float:
    """A metres field: blank = default. Raises ValueError with a message for the user."""
    t = (text or "").strip().lower().removesuffix("m").strip().replace(",", ".")
    if not t:
        return default
    try:
        v = float(t)
    except ValueError:
        raise ValueError(f"{what}: \"{text}\" is not a number of metres.") from None
    if not 0 <= v <= top:
        raise ValueError(f"{what}: {v:g} m is outside 0 to {top:g} m.")
    return v


def zones_from_boxes(boxes, margin_m: float, ring_m: float, source: str) -> dict:
    """intake "zones" around (min, max) boxes [(x, y, z), (x, y, z)] in cm."""
    if not boxes:
        raise ValueError("no object to measure")
    m = margin_m * 100.0
    lo = [min(b[0][i] for b in boxes) for i in range(3)]
    hi = [max(b[1][i] for b in boxes) for i in range(3)]
    if hi[0] - lo[0] < 50 or hi[1] - lo[1] < 50:
        raise ValueError("the area would be smaller than 50 cm: pick the building, not a small object")
    return {"play": {"min": [round(lo[0] - m, 1), round(lo[1] - m, 1)], "max": [round(hi[0] + m, 1), round(hi[1] + m, 1)]},
            "play_margin_m": margin_m, "mid_radius_m": ring_m, "floor_z": round(lo[2], 1), "source": source}


def size_m(zones: dict) -> tuple[float, float]:
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    return (hi[0] - lo[0]) / 100.0, (hi[1] - lo[1]) / 100.0


def describe(zones: dict | None) -> str:
    """One line for the panel and the dialogs."""
    if not (zones or {}).get("play"):
        return "Automatic: WebShip chooses it from the cameras or the whole scene"
    w, d = size_m(zones)
    return (f"{w:.0f} x {d:.0f} m, margin {zones.get('play_margin_m', 0):g} m included "
            f"({zones.get('source', 'WebShip')})")


def from_marker(zones: dict | None) -> bool:
    """True when the area came from a box made in Twinmotion (take_marker): replacing it needs a yes."""
    z = zones or {}
    return bool(z.get("play")) and str(z.get("source", "")).startswith(MARKER_SOURCE)


def replace_question(old: dict, new: dict | None) -> str:
    """What the panel asks before the Twinmotion box's area is given up. new None = Automatic."""
    return (f"This scene already has the area of the box made in Twinmotion:\n{describe(old)}\n\n"
            f"Replace it with this one?\n{describe(new)}\n\n"
            "The start point, the full detail and the sharp light follow the area. No keeps the Twinmotion box.")


def locked(intake: dict) -> bool:
    """True once the scene was optimized for the current area."""
    return bool((intake.get("plan") or {}).get("applied") or (intake.get("steps") or {}).get("prep"))


# ============================================================================================ in the editor

def _tree(actor) -> list:
    """The actor and everything attached under it: a Twinmotion object is often an empty parent with its mesh below."""
    out, todo = [], [actor]
    while todo:
        a = todo.pop()
        if a in out:
            continue
        out.append(a)
        todo.extend(a.get_attached_actors())
    return out


def _boxes(actors) -> list:
    """(min, max) of every actor that draws something; ground and sky meshes (> 500 m) left out."""
    out = []
    for a in actors:
        o, e = a.get_actor_bounds(False)
        if max(e.x, e.y, e.z) <= 0 or max(e.x, e.y, e.z) > BACKDROP_CM:
            continue
        out.append(((o.x - e.x, o.y - e.y, o.z - e.z), (o.x + e.x, o.y + e.y, o.z + e.z)))
    return out


def take_marker(world, ring_m: float = DEFAULT_RING_M) -> dict | None:
    """The zones of the WebShip_Area marker(s) of a scene just imported; the marker is deleted from the map (the caller
    saves it). None when the scene has none. A marker with no size raises: the area was asked for, never guess it."""
    import unreal
    found = [(a, marker_margin(a.get_actor_label()))
             for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor)]
    found = [(a, m) for a, m in found if m is not None]
    if not found:
        return None
    names = sorted({a.get_actor_label() for a, _m in found})
    actors = []
    for a, _m in found:
        actors += [x for x in _tree(a) if x not in actors]
    boxes = _boxes(actors)
    if not boxes:
        raise RuntimeError(f"the area marker {', '.join(names)} has no visible box: in Twinmotion, make it a cube "
                           "around the building, visible, and export again")
    zones = zones_from_boxes(boxes, max(m for _a, m in found), ring_m, f"{MARKER_SOURCE}{names[0]}")
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in reversed(actors):                    # children before their parent
        if not sub.destroy_actor(a):
            raise RuntimeError(f"could not remove the area marker {names[0]} from the map")
    unreal.log(f"WebShip area: {describe(zones)}; {len(actors)} marker actor(s) removed from the map")
    return zones


def _save(zones: dict | None, confirm=None) -> bool:
    """Write the area. confirm(question) -> bool is asked before a Twinmotion box's area is replaced; False = kept."""
    from webship import intake as _intake
    data = _intake.load_intake()
    if locked(data):
        raise RuntimeError("The scene is already prepared for its area: objects outside it were simplified and can't "
                           "be brought back. To use another area, export again from Twinmotion under another name and "
                           "import that file.")
    old = data.get("zones")
    if confirm is not None and from_marker(old) and not confirm(replace_question(old, zones)):
        return False
    if zones is None:
        data.pop("zones", None)
    else:
        data["zones"] = zones
    _intake.save_intake(data)
    return True


def use_selection(margin_m: float, ring_m: float, confirm=None) -> dict | None:
    """The area around the selected objects; None when the user kept the Twinmotion box (confirm, see _save)."""
    import unreal
    sel = list(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_selected_level_actors())
    if not sel:
        raise RuntimeError("Select the building in the viewport or the Outliner first (several objects are fine).")
    actors = []
    for a in sel:
        actors += [x for x in _tree(a) if x not in actors]
    boxes = _boxes(actors)
    if not boxes:
        raise RuntimeError("The selection has no visible mesh to measure.")
    names = [a.get_actor_label() for a in sel]
    zones = zones_from_boxes(boxes, margin_m, ring_m,
                             f"the selection ({names[0]}" + (f" and {len(names) - 1} more)" if len(names) > 1 else ")"))
    return zones if _save(zones, confirm) else None


def use_automatic(confirm=None) -> bool:
    return _save(None, confirm)


def start_outside(world, zones: dict | None) -> str | None:
    """The question before Prepare when the user's player start is not in the area: one of the two is in the wrong
    place, and the area can't be changed afterwards. None when they agree or one is missing."""
    from webship import zones as _zones
    if not (zones or {}).get("play"):
        return None
    hand = _zones.hand_starts(world)
    if not hand:
        return None
    p, lo, hi = hand[0].get_actor_location(), zones["play"]["min"], zones["play"]["max"]
    if lo[0] <= p.x <= hi[0] and lo[1] <= p.y <= hi[1]:
        return None
    return (f"Your player start ({hand[0].get_actor_label()}) is outside the best-quality area:\n{describe(zones)}\n\n"
            "The visit would start among simplified objects. Press No, then Show area to see it, and move the player "
            "start or change the area.\n\nPrepare the scene anyway?")


_VIEW = {"tick": None, "until": 0.0, "mode": None}


def _top_cm(world, zones: dict, floor: float) -> float:
    """The highest mesh touching the area: the box is drawn to its top, or a roof would hide it from above."""
    import unreal
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    top = floor + 300.0
    for a, b in _boxes(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)):
        if b[0] >= lo[0] and a[0] <= hi[0] and b[1] >= lo[1] and a[1] <= hi[1]:
            top = max(top, b[2])
    return min(top, floor + 6000.0)


def _view_back(_dt: float) -> None:
    import time
    import unreal
    if time.time() < _VIEW["until"]:
        return
    unreal.unregister_slate_post_tick_callback(_VIEW["tick"])
    _VIEW["tick"] = None
    unreal.AutomationLibrary.set_editor_viewport_view_mode(_VIEW["mode"])


def show(world, zones: dict) -> None:
    """Draw the area in the viewport for a minute and look at it from above. The view is Unlit meanwhile: a scene just
    imported has no light yet and would be black; then the mode it had
    comes back."""
    import time
    import unreal
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    z = float(zones.get("floor_z", 0.0))
    tall = _top_cm(world, zones, z) + 100.0 - z
    half = unreal.Vector((hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2, tall / 2)
    mid = unreal.Vector((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, z + tall / 2)
    unreal.SystemLibrary.flush_persistent_debug_lines(world)
    unreal.SystemLibrary.draw_debug_box(world, mid, half, unreal.LinearColor(0.1, 0.45, 1.0, 1.0), unreal.Rotator(),
                                        SHOW_SECONDS, 20.0)
    if _VIEW["tick"] is None:
        _VIEW["mode"] = unreal.AutomationLibrary.get_editor_active_viewport_view_mode()
    unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_UNLIT)
    _VIEW["until"] = time.time() + SHOW_SECONDS
    if _VIEW["tick"] is None:
        _VIEW["tick"] = unreal.register_slate_post_tick_callback(_view_back)
    back = max(half.x, half.y)
    eye = unreal.Vector(mid.x - back, mid.y, z + tall + back * 2.6)
    unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).set_level_viewport_camera_info(
        eye, unreal.MathLibrary.find_look_at_rotation(eye, unreal.Vector(mid.x, mid.y, z + tall / 2)))
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
