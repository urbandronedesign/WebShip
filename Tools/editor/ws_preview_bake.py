"""In the OPEN editor: a quick Preview-quality lighting build of the open map, to judge the lighting before the
Production bake (same Lightmass, fewer samples: noisier, minutes instead of ~20). Not saved.

    py "E:/UE5Projects/WebShip/Tools/editor/ws_preview_bake.py"
"""
import unreal

unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).build_light_maps(
    unreal.LightingBuildQuality.QUALITY_PREVIEW, True)
unreal.log("WEBSHIP_PREVIEW_BAKE: Preview lighting build started")
