"""Headless: copy the map to <map>_TestBake for the test bake (tm-step.ps1 -Step testbake). Log lines tagged WEBSHIP_TESTBAKE_COPY.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_testbake.py" -unattended -nullrhi

The copy is made the way webship.ship makes the ship map (blank world, delete the old copy and its _BuiltData,
duplicate_asset, load the copy to prove it opens), from the EDIT map ("map", not "ship_map"): the test bake lights the
map the operator is working on, at Preview quality, and the real map and its _BuiltData are never opened for writing.
The copy and its _BuiltData stay on disk; the next test bake overwrites them.
"""

import os
import traceback

import unreal

SUFFIX = "_TestBake"


def copy_map(edit_map: str) -> str:
    copy = edit_map + SUFFIX
    eal = unreal.EditorAssetLibrary
    # start from an empty world so neither map is loaded while the old copy is deleted / duplicated
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    for path in (copy, copy + "_BuiltData"):
        if eal.does_asset_exist(path) and not eal.delete_asset(path):
            raise RuntimeError(f"could not delete the old {path}")
    if not eal.duplicate_asset(edit_map, copy):
        raise RuntimeError(f"could not duplicate {edit_map} to {copy}")
    world = unreal.EditorLoadingAndSavingUtils.load_map(copy)
    if world is None or not world.get_path_name().startswith(copy):
        raise RuntimeError(f"could not load {copy}")
    # duplicate_asset makes the copy in memory only: without a save there is no .umap, ResavePackages then reports
    # Success on nothing and the export opens an empty Untitled world (SUITE_1, 2026-12-11). Save, then check the file.
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, copy):
        raise RuntimeError(f"could not save {copy}")
    umap = os.path.join(unreal.Paths.project_content_dir(), copy[len("/Game/"):] + ".umap")
    if not os.path.isfile(umap):
        raise RuntimeError(f"{copy} saved but {umap} is not on disk")
    return copy


try:
    from webship import intake
    edit_map = intake.load_intake().get("map")
    if not edit_map:
        raise RuntimeError('intake.json has no "map": import the scene first')
    unreal.log("WEBSHIP_TESTBAKE_COPY PASS " + copy_map(edit_map))
except Exception:
    unreal.log_error("WEBSHIP_TESTBAKE_COPY FAIL " + traceback.format_exc().replace("\n", " | "))
