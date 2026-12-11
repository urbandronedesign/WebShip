"""Proof that the panel's Lighting card really lights a map: the real panel_lighting.plan + lighting_presets.apply_lighting
(the path the Apply lighting button takes) on a throwaway map in the project, two applies in a row.

    UnrealEditor-Cmd.exe <uproject> -run=pythonscript -script="<WebShip>/Tools/editor/ws_panel_lighting_check.py"
        -AllowCommandletRendering -unattended -nop4 -nosplash -DisablePlugins=Fab -abslog=<log>
(-AllowCommandletRendering, not -nullrhi: the dome's material is compiled.) Runs in the editor too (py "<script>").

The map is a blank one saved to TEST_MAP; the intake starts as {"lighting": {}, "profile": "interior"} (the baked path; the dynamic
exterior is proved by Tests/test_lighting_presets.py). Then:

  1. "Day, partly cloudy" + "Aligned to the HDRI sun":  intake lighting preset day, the preset's hdri and exposure,
     sun "hdri", sun_source "preset"; the map has WS_Sun, WS_SkyLight (specified cubemap) and WS_HDRISky.
  2. "Engine sky" + "Default":  the preset's keys are gone, sun "default", sun_source "default"; the map has WS_Sun and
     WS_SkyLight (captured scene, no cubemap), WS_SkySphere again, and NO WS_HDRISky.

Clean-up: the test map, the project's Lighting assets this run created, WebShip/ (reports, intake) if it was not there
before, and the intake file as it was.
    WS_PANEL_LIGHTING PASS <n> checks / WS_PANEL_LIGHTING FAIL <why>
"""

import os
import shutil
import traceback

import unreal

TEST_DIR = "/Game/WebShipLightingCheck"
TEST_MAP = TEST_DIR + "/L_LightingCheck"
LIGHTING_DIR = "/Game/WebShip/Lighting"
eal = unreal.EditorAssetLibrary
checks: list = []


def check(name: str, ok: bool, detail="") -> None:
    unreal.log(f"WS_PANEL_LIGHTING {'ok  ' if ok else 'FAIL'} {name} {detail if not ok else ''}".rstrip())
    checks.append((name, bool(ok)))


def labels(world) -> dict:
    return {a.get_actor_label(): a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor)}


def main() -> None:
    from webship import intake, lighting_presets as lp, panel_lighting as pl
    proj = intake._project_dir()
    web = os.path.join(proj, "WebShip")
    had_web, had_lighting = os.path.isdir(web), eal.does_directory_exist(LIGHTING_DIR)
    saved = None
    if os.path.isfile(intake.intake_path()):
        with open(intake.intake_path(), "rb") as f:
            saved = f.read()
    try:
        if eal.does_directory_exist(TEST_DIR):
            eal.delete_directory(TEST_DIR)
        intake.save_intake({"profile": "interior", "lighting": {}})
        world = unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
        if world is None or not unreal.EditorLoadingAndSavingUtils.save_map(world, TEST_MAP):
            raise RuntimeError(f"could not save the blank map to {TEST_MAP}")
        world = unreal.EditorLoadingAndSavingUtils.load_map(TEST_MAP)

        day = lp.PRESETS["day"]
        data = intake.load_intake()
        new, why = pl.plan(data.get("lighting"), None, lp.PRESETS, day["label"], pl.SUN_HDRI, "", "", "", None, proj)
        check("plan: Day + Aligned is applicable", new is not None, why)
        r = lp.apply_lighting(new, world, [], day["label"])
        k = intake.load_intake().get("lighting") or {}
        check("1 intake: preset day and its sky", k.get("preset") == "day" and k.get("hdri") == day["hdri"]
              and k.get("hdri_exposure") == day["hdri_exposure"], str(k))
        check("1 intake: sun hdri, resolved preset", k.get("sun") == "hdri" and k.get("sun_source") == "preset", str(k))
        check("1 intake: no Twinmotion sky keys", not any(x in k for x in ("hdri_source", "twinmotion_auto")), str(k))
        a = labels(world)
        check("1 map: WS_Sun", "WS_Sun" in a, str(sorted(a)))
        check("1 map: WS_HDRISky", "WS_HDRISky" in a, str(sorted(a)))
        sky = a.get("WS_SkyLight")
        sc = sky.get_component_by_class(unreal.SkyLightComponent) if sky else None
        check("1 map: WS_SkyLight takes the cubemap", sc is not None and sc.get_editor_property("source_type")
              == unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP and sc.get_editor_property("cubemap") is not None)
        check("1 map: the engine sky sphere is gone", "WS_SkySphere" not in a)
        check("1 report written", bool(r.get("report")) and os.path.isfile(r["report"]), str(r))

        data = intake.load_intake()
        init = pl.initial(data.get("lighting"), None, lp.PRESETS, proj)
        check("1 card reads it back", init["sky"] == day["label"] and init["sun"] == pl.SUN_HDRI, str(init))
        new, why = pl.plan(data.get("lighting"), None, lp.PRESETS, pl.ENGINE, pl.SUN_DEFAULT, init["exposure"],
                           init["exposure"], "", None, proj)
        check("plan: Engine sky + Default is applicable", new is not None, why)
        lp.apply_lighting(new, world, [], pl.ENGINE)
        k = intake.load_intake().get("lighting") or {}
        check("2 intake: the preset and its sky are gone", not any(x in k for x in ("preset", "hdri", "hdri_source")), str(k))
        check("2 intake: sun default, resolved default", k.get("sun") == "default" and k.get("sun_source") == "default", str(k))
        a = labels(world)
        check("2 map: WS_Sun", "WS_Sun" in a, str(sorted(a)))
        check("2 map: no WS_HDRISky", "WS_HDRISky" not in a, str(sorted(a)))
        check("2 map: the engine sky sphere is back", "WS_SkySphere" in a, str(sorted(a)))
        sky = a.get("WS_SkyLight")
        sc = sky.get_component_by_class(unreal.SkyLightComponent) if sky else None
        check("2 map: WS_SkyLight captures the scene, no cubemap", sc is not None and sc.get_editor_property("source_type")
              == unreal.SkyLightSourceType.SLS_CAPTURED_SCENE and sc.get_editor_property("cubemap") is None)
        init = pl.initial(intake.load_intake().get("lighting"), None, lp.PRESETS, proj)
        check("2 card reads it back", init["sky"] == pl.ENGINE and init["sun"] == pl.SUN_DEFAULT, str(init))
    finally:
        unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
        unreal.SystemLibrary.collect_garbage()
        if eal.does_directory_exist(TEST_DIR):
            eal.delete_directory(TEST_DIR)
        if eal.does_directory_exist(TEST_DIR):                      # still referenced: remove the files
            shutil.rmtree(os.path.join(proj, "Content", "WebShipLightingCheck"), ignore_errors=True)
        if not had_lighting and eal.does_directory_exist(LIGHTING_DIR):
            eal.delete_directory(LIGHTING_DIR)
            shutil.rmtree(os.path.join(proj, "Content", "WebShip"), ignore_errors=True)
        if not had_web:
            shutil.rmtree(web, ignore_errors=True)
        elif saved is not None:
            with open(intake.intake_path(), "wb") as f:
                f.write(saved)
        else:
            try:
                os.remove(intake.intake_path())
            except OSError:
                pass


try:
    main()
    bad = [n for n, ok in checks if not ok]
    unreal.log("WS_PANEL_LIGHTING " + (f"PASS {len(checks)} checks" if checks and not bad else f"FAIL {bad or 'no checks ran'}"))
except Exception:  # noqa: BLE001
    unreal.log_error("WS_PANEL_LIGHTING FAIL " + traceback.format_exc().replace("\n", " | "))
