"""Ship map: the optimized copy of the edit map that builds cook and the final bake lights.

User decision (SUITE_1, 2026-11-13): merging objects per area made the model "impossible to edit". So the map the
user edits keeps every object separate (prep.optimize stage "edit": mesh-asset settings only) and this step makes
<map>_Ship from it: duplicate, then prep.optimize stage "ship" (instancing + merging + the rest), saved. The ship map
becomes GameDefaultMap (what builds cook); EditorStartupMap stays the edit map. Re-run after every edit of the map;
bake the ship map (tm-step bake uses intake "ship_map" when present).
"""

from __future__ import annotations

import time

import unreal

from webship import intake as _intake

SUFFIX = "_Ship"


def ship_map_path(edit_map: str) -> str:
    return edit_map + SUFFIX


def make(edit_map: str | None = None) -> dict:
    data = _intake.load_intake()
    edit_map = edit_map or data["map"]
    ship = ship_map_path(edit_map)
    eal = unreal.EditorAssetLibrary
    # start from an empty world so neither map is loaded while it's deleted / duplicated
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    for path in (ship, ship + "_BuiltData"):
        if eal.does_asset_exist(path) and not eal.delete_asset(path):
            raise RuntimeError(f"could not delete the old {path}")
    if not eal.duplicate_asset(edit_map, ship):
        raise RuntimeError(f"could not duplicate {edit_map} to {ship}")
    world = unreal.EditorLoadingAndSavingUtils.load_map(ship)
    if world is None or not world.get_path_name().startswith(ship):
        raise RuntimeError(f"could not load {ship}")

    from webship import prep
    result = prep.optimize(world, stage="ship")

    from pathlib import Path
    from webship import config as _config
    ini = Path(_intake._project_dir()) / "Config" / "DefaultEngine.ini"
    name = lambda p: f"{p}.{p.rsplit('/', 1)[-1]}"   # noqa: E731
    _config.set_ini_keys(ini, "/Script/EngineSettings.GameMapsSettings",
                         {"GameDefaultMap": name(ship), "EditorStartupMap": name(edit_map)})
    data = _intake.load_intake()
    data["ship_map"] = ship
    data.setdefault("steps", {})["ship"] = {**data.get("steps", {}).get("ship", {}),
                                            "done": time.strftime("%Y-%m-%d %H:%M"), "from": edit_map, "map": ship}
    _intake.save_intake(data)
    unreal.log(f"WebShip ship: {ship} made from {edit_map} ({len(result['changes'])} changes); GameDefaultMap = ship map")
    return {"ship_map": ship, **result}
