"""A throw-away COPY of a map, for bakes that must never write the real map or its _BuiltData.

Used by the test bake (Tools/editor/tm_testbake.py, suffix _TestBake) and the lighting layers (Tools/editor/tm_layers.py,
suffix _Layer, webship/light_layers.py). The copy is made the way webship.ship makes the ship map: blank world, delete
the old copy and its _BuiltData, duplicate_asset, load the copy to prove it opens, save it, check the .umap is on disk.
The copy and its _BuiltData stay on disk; the next run overwrites them.
"""

import os

import unreal


def copy_map(source_map: str, suffix: str) -> str:
    """Copy source_map (/Game/... path) to source_map + suffix, saved; returns the copy's path. The copy is the loaded
    world afterwards (unreal.EditorLevelLibrary / the editor world). Raises RuntimeError with a plain message."""
    copy = source_map + suffix
    eal = unreal.EditorAssetLibrary
    # start from an empty world so neither map is loaded while the old copy is deleted / duplicated
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    for path in (copy, copy + "_BuiltData"):
        if eal.does_asset_exist(path) and not eal.delete_asset(path):
            raise RuntimeError(f"could not delete the old {path}")
    if not eal.duplicate_asset(source_map, copy):
        raise RuntimeError(f"could not duplicate {source_map} to {copy}")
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


def loaded_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
