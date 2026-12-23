"""Twinmotion intake, step 2: import a Datasmith (.udatasmith) export from Twinmotion into a new map.

import_datasmith(udatasmith, name) creates /Game/Maps/<name>, imports the scene into it (geometry, materials, lights,
cameras; no animation; lightmap UVs generated), saves, and writes <Project>/WebShip/intake.json and
<Project>/WebShip/reports/import.md (the survey of what came in).

Headless: Tools/editor/tm_import.py (reads the WEBSHIP_UDATASMITH environment variable).
"""

from __future__ import annotations

import json
import os
import time

import unreal

from webship import survey as _survey

CONTENT_ROOT = "/Game/TM"          # imported assets: /Game/TM/<name>/...
MAP_ROOT = "/Game/Maps"


def _project_dir() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))


def intake_path() -> str:
    return os.path.join(_project_dir(), "WebShip", "intake.json")


def load_intake() -> dict:
    # utf-8-sig: Windows PowerShell 5.1 saves JSON with a BOM, which plain utf-8 rejects; this read then returned {}
    # and every step after it lost "map" (Serre_GRP01's intake.json had one on 2026-12-11)
    try:
        with open(intake_path(), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_intake(data: dict) -> None:
    os.makedirs(os.path.dirname(intake_path()), exist_ok=True)
    with open(intake_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def write_report(name: str, text: str) -> str:
    folder = os.path.join(_project_dir(), "WebShip", "reports")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def import_datasmith(udatasmith: str, name: str | None = None) -> dict:
    """Import into a new map /Game/Maps/<name>. Returns {"map", "report", "stats", "seconds"}."""
    if not os.path.isfile(udatasmith):
        raise FileNotFoundError(udatasmith)
    name = name or os.path.splitext(os.path.basename(udatasmith))[0].replace(" ", "_")
    map_path = f"{MAP_ROOT}/{name}"
    t0 = time.time()

    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if unreal.EditorAssetLibrary.does_asset_exist(map_path):
        raise FileExistsError(f"{map_path} already exists: pick another name or delete it first")
    if not les.new_level(map_path):
        raise RuntimeError(f"could not create {map_path}")

    scene = unreal.DatasmithSceneElement.construct_datasmith_scene_from_file(udatasmith)
    if scene is None:
        raise RuntimeError(f"Datasmith could not read {udatasmith}")
    options = scene.get_options()
    base = options.get_editor_property("base_options")
    base.set_editor_property("scene_handling", unreal.DatasmithImportScene.CURRENT_LEVEL)
    for prop, value in (("include_geometry", True), ("include_material", True), ("include_light", True),
                        ("include_camera", True), ("include_animation", False)):
        base.set_editor_property(prop, value)
    smo = base.get_editor_property("static_mesh_options")
    smo.set_editor_property("generate_lightmap_u_vs", True)
    smo.set_editor_property("remove_degenerates", True)
    smo.set_editor_property("min_lightmap_resolution", unreal.DatasmithImportLightmapMin.LIGHTMAP_64)
    smo.set_editor_property("max_lightmap_resolution", unreal.DatasmithImportLightmapMax.LIGHTMAP_1024)
    base.set_editor_property("static_mesh_options", smo)
    options.set_editor_property("base_options", base)

    result = scene.import_scene(f"{CONTENT_ROOT}/{name}")
    if not result.get_editor_property("import_succeed"):
        raise RuntimeError("Datasmith import failed (see the Output Log)")
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    from webship import area as _area
    zones = _area.take_marker(world)        # a WebShip_Area_15m box made in Twinmotion: read, then removed from the map
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, map_path):
        raise RuntimeError(f"could not save {map_path}")
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    scene.destroy_scene()

    stats = _survey.survey(world)
    seconds = round(time.time() - t0, 1)
    report = write_report("import", _survey.to_markdown(stats, f"Import report: {name} ({seconds} s)")
                          + f"\nSource: `{udatasmith}`\n")
    intake = load_intake()
    if intake.get("map") and intake["map"] != map_path:
        # another scene in the same project: the old map's plan, steps, copy and bake say nothing about this one (the
        # plan step would only compare against the old plan, and the bake would light the old ship map)
        for k in ("plan", "steps", "ship_map", "bake_last", "zones"):
            intake.pop(k, None)
    if zones:
        intake["zones"] = zones
    intake.update({"source": udatasmith, "name": name, "map": map_path, "content": f"{CONTENT_ROOT}/{name}",
                   "imported": time.strftime("%Y-%m-%d %H:%M"), "steps": {**intake.get("steps", {}),
                   "import": {"done": time.strftime("%Y-%m-%d %H:%M"), "report": report}}})
    save_intake(intake)
    unreal.log(f"WebShip intake: imported {udatasmith} into {map_path} in {seconds} s; report {report}")
    return {"map": map_path, "report": report, "stats": stats, "seconds": seconds, "zones": zones}
