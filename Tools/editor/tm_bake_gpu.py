"""GPU Lightmass bake of one map in a GUI editor that ticks, then save, then prove it (tm-step.ps1 bake / testbake /
bakelayers with intake.json "lighting": {"backend": "gpu"}). Log lines tagged WEBSHIP_GPU_BAKE.

    UnrealEditor.exe <uproject> /Game/Maps/X -ExecutePythonScript="<WebShip>/Tools/editor/tm_bake_gpu.py" -unattended -nop4
        -nosplash -DisablePlugins=Fab -dx12 -EnablePlugins=GPULightmass -ini:Engine:[...]:r.RayTracing=True,...
    environment: WEBSHIP_GPU_MAP       /Game/Maps/X, the map opened on the command line (default: intake ship_map, else map)
                 WEBSHIP_GPU_SETTINGS  JSON from webship/gpu_bake.py for_project (default: resolved here, Production)
                 WEBSHIP_GPU_TIMEOUT_MIN (default 240), WEBSHIP_GPU_STALL_MIN (default 30: no progress for that long)
                 WEBSHIP_GPU_FORCED=1  backend forced to "gpu": a scene the preflight finds too big bakes anyway

Why a GUI editor and a tick callback (measured on SUITE_1, 2026-12-11; Docs/PLAN_BAKE_AUDIT.md "GPU Lightmass backend"):
GPU Lightmass needs a ray-tracing RHI, so no commandlet and no -nullrhi, and it advances one batch of tiles per editor
tick (FGPULightmassModule::EditorTick). A script that waits in a loop would block the very tick that bakes. So this
script only registers a Slate post-tick callback and returns; the callback is a small state machine:
  check the map the command line opened -> finish compiling every shader (a fresh project crashed GPU Lightmass
  without it) -> preflight (the live map's size against the card's free memory: TOOBIG
  quits before baking, so tm-step bakes on CPU) -> configure (settings written and read back) -> launch -> poll until the bake
  stops -> (gpu_bake.bake_end: a stop it did not ask for is saved when the last poll was high or "Total lighting time"
  was logged) -> delete the plugin's settings actor -> save the map and its _BuiltData only -> count the components
  that got a built lightmap -> SAVED line -> quit the editor.
OnLightBuildEnded is a C++-only delegate, so "the bake ended" = is_running() went False. The engine reaches 100 % and
stops in ONE tick, so the last poll may read 99 %: gpu_bake.bake_end decides, and the proofs below catch a bad call. The SAVED line is written only after the _BuiltData file on disk is
newer than the launch AND the world has lightmapped components; tm-step.ps1 then runs tm_bake_gpu_verify.py in a FRESH
process (the map and its lightmaps loaded from disk), whose WEBSHIP_GPU_VERIFY PASS line is what passes the step
(check the effect, not the call). A crash ends the process with no SAVED line: tm-step.ps1 fails the step from the log.
"""

import json
import os
import time
import traceback

import unreal

TAG = "WEBSHIP_GPU_BAKE"
T0 = time.time()
STATE = {"phase": "wait", "ticks": 0, "handle": None, "max_pct": 0, "last_pct": -1, "last_change": time.time(),
         "last_log": 0.0, "launch_t": None, "map": None, "built_file": None, "cfg": None, "applied": None}


def _log(msg):
    unreal.log(f"{TAG} {msg}")


def _fail(msg):
    unreal.log_error(f"{TAG} FAIL {msg}")
    _quit()


def _quit():
    unreal.EditorPythonScripting.set_keep_python_script_alive(False)
    if STATE["handle"] is not None:
        unreal.unregister_slate_post_tick_callback(STATE["handle"])
        STATE["handle"] = None
    unreal.SystemLibrary.quit_editor()


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def _subsystem(world):
    # a WorldSubsystem: Python has no getter for those (no SubsystemBlueprintLibrary in 5.9's unreal module, measured),
    # so find the instance whose outer is this world among the live objects
    for sub in unreal.ObjectIterator(unreal.GPULightmassSubsystem):
        if sub.get_outer() == world:
            return sub
    raise RuntimeError("no GPULightmassSubsystem in the editor world (is the GPULightmass plugin enabled? "
                       "the session needs -EnablePlugins=GPULightmass)")


def _built_file(map_path):
    rel = map_path[len("/Game/"):] + "_BuiltData.uasset"
    return os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir()), *rel.split("/"))


def _target_map():
    m = os.environ.get("WEBSHIP_GPU_MAP")
    if m:
        return m
    from webship import intake
    data = intake.load_intake()
    m = data.get("ship_map") or data.get("map")
    if not m:
        raise RuntimeError('intake.json has no "map": import the scene first')
    return m


def _settings():
    raw = os.environ.get("WEBSHIP_GPU_SETTINGS")
    if raw:
        return json.loads(raw)
    from webship import gpu_bake
    return gpu_bake.for_project(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()), "Production")


def _lightmapped(world):
    """(components with a built HQ 2D lightmap, static-mobility static mesh components) in the loaded world."""
    from webship import gltf_scene
    lit = total = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.get_editor_property("mobility") != unreal.ComponentMobility.STATIC or not c.static_mesh:
                continue
            total += 1
            if gltf_scene.coefficients(c, 0) is not None:
                lit += 1
    return lit, total


def _total_time_logged() -> bool:
    """The plugin's "LogGPULightmass: Total lighting time" line in this session's log (FGPULightmass::GameThreadDestroy
    writes it when the system stops). The log is the project's Saved/Logs/<Project>.log, or -abslog=<file>."""
    import re
    m = re.search(r'-abslog=("?)([^"\s]+)\1', unreal.SystemLibrary.get_command_line() or "")
    paths = [m.group(2)] if m else []
    logs = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_log_dir())
    paths.append(os.path.join(logs, unreal.SystemLibrary.get_game_name() + ".log"))
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                if "LogGPULightmass: Total lighting time" in f.read():
                    return True
        except OSError:
            continue
    return False


def _preflight(world, cfg):
    """The size preflight on the LIVE map (gpu_bake "The size preflight"), before launch(): its numbers go to
    WebShip/reports/gpu_scene.json (tm-step's next preflight reads them before it opens an editor at all), the card's
    free memory is read now, inside the session that bakes (so the editor's own use is already counted). "reduced":
    the plan's overrides go into cfg (same quality, smaller tile pool). "cpu": a TOOBIG line and quit without baking, so
    tm-step falls back to CPU Lightmass; with the backend forced to "gpu" (WEBSHIP_GPU_FORCED=1) it bakes anyway,
    reduced. A preflight that fails for itself never stops the bake (logged, then the bake runs as before)."""
    from webship import gpu_bake
    try:
        scene = gpu_bake.scene_from_world(world)
        proj = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
        gpu_bake.write_json(gpu_bake.scene_file(proj), scene)
        p = gpu_bake.plan(scene, cfg, gpu_bake.bake_gpu(gpu_bake.query_gpus()), in_session=True)
    except Exception:  # noqa: BLE001
        _log("PREFLIGHT skipped: " + traceback.format_exc().replace("\n", " | "))
        return "skipped"
    est = p.get("estimate") or {}
    _log("PREFLIGHT " + json.dumps({"verdict": p["verdict"], "reason": p["reason"], "need_mb": est.get("need_mb"),
                                    "free_mb": p.get("free_mb"), "terms_mb": est.get("terms_mb"),
                                    "unique_triangles": scene.get("unique_triangles"),
                                    "instances": scene.get("instances"), "vlm_cells": scene.get("vlm_cells")},
                                   sort_keys=True))
    if p["verdict"] in ("reduced", "cpu"):
        # as ceilings (gpu_bake.apply_reduced): an owner pin already lower is kept, one above is lowered AND logged
        from webship import intake
        own = (intake.load_intake().get("lighting") or {}).get("gpu")
        for note in gpu_bake.apply_reduced(cfg, p["overrides"], own, cfg.get("quality")):
            _log("PREFLIGHT " + note)
    if p["verdict"] == "cpu":
        if os.environ.get("WEBSHIP_GPU_FORCED") == "1":
            _log(f"PREFLIGHT too big, baking anyway (backend forced to gpu), reduced: {p['reason']}")
            return "forced"
        unreal.log_error(f"{TAG} TOOBIG {p['reason']}")
        _quit()
        return "toobig"
    return p["verdict"]


def _rt_check():
    # r.RayTracing is read-only after startup: if the -ini override did not take, GPU Lightmass cannot start
    val = unreal.SystemLibrary.get_console_variable_int_value("r.RayTracing")
    rhi = unreal.SystemLibrary.get_rendering_device_name() if hasattr(unreal.SystemLibrary, "get_rendering_device_name") else "?"
    _log(f"renderer: r.RayTracing={val}, device {rhi}")
    if val != 1:
        raise RuntimeError("r.RayTracing is not 1 in this session (the editor needs -dx12 and the -ini override from "
                           "webship/gpu_bake.py EDITOR_ARGS)")


def _tick(_dt):
    s = STATE
    s["ticks"] += 1
    try:
        now = time.time()
        if now - T0 > float(os.environ.get("WEBSHIP_GPU_TIMEOUT_MIN", "240")) * 60:
            try:
                _subsystem(_world()).stop()
            finally:
                _fail(f"timeout after {(now - T0) / 60:.0f} min at {s['max_pct']} % (phase {s['phase']})")
            return
        if s["phase"] == "wait":
            # let the editor finish starting (asset registry, startup map) before loading another map
            if s["ticks"] < 30:
                return
            _rt_check()
            s["map"] = _target_map()
            s["built_file"] = _built_file(s["map"])
            # the map is opened by the command line (tm-step.ps1 passes it after the .uproject), never from here:
            # load_level from this callback on the startup map killed the editor (SUITE_1 copy, 2026-12-11: "World
            # Memory Leaks: 2 leaks objects and packages", EditorServer.cpp:1950, Fatal while the old world was released)
            here = _world().get_path_name().split(".")[0]
            if here != s["map"]:
                raise RuntimeError(f"the editor opened {here}, not {s['map']}: pass the map after the .uproject")
            s["phase"] = "shaders"
            s["shader_rounds"], s["shader_next"], s["shader_s"] = 0, s["ticks"], 0.0
            return
        if s["phase"] == "shaders":
            # Every material's shaders compiled BEFORE launch. A fresh project (no shaders in the DDC for its materials
            # yet) launched 1 s after startup asserted in GPU Lightmass's G-buffer pass, LightmapGBuffer.h:223
            # "MaterialResource.TryGetShaders(...)", right after "Cached ray tracing scene is invalidated due to material
            # changes" (machine self-test on AN-5090-1, 2026-12-21; the CPU fallback baked). The plugin skips its own
            # work while GShaderCompilingManager->IsCompiling(), but not that pass. AutomationLibrary
            # .finish_loading_before_screenshot submits the remaining material jobs and runs
            # FAssetCompilingManager::FinishAllCompilation (blocks this tick, fine: nothing bakes yet). Rounds a few
            # ticks apart, because a frame drawn with the new shaders can request more; launch once a round finds nothing
            # left (it returns at once), at most 8 rounds.
            if s["ticks"] < s["shader_next"]:
                return
            t = time.time()
            unreal.AutomationLibrary.finish_loading_before_screenshot()
            took = time.time() - t
            s["shader_rounds"] += 1
            s["shader_s"] += took
            idle = took < 0.25 and s["shader_rounds"] >= 2
            if not idle and s["shader_rounds"] < 8:
                s["shader_next"] = s["ticks"] + 10
                return
            _log(f"SHADERS {'ready' if idle else 'still compiling after 8 rounds, launching anyway'}: "
                 f"{s['shader_rounds']} rounds, {s['shader_s']:.1f} s waiting")
            s["phase"] = "configure"
            return
        if s["phase"] == "configure":
            from webship import gpu_bake
            world = _world()
            sub = _subsystem(world)
            settings = sub.get_settings()
            if settings is None:
                raise RuntimeError("the map has no GPU Lightmass settings actor (GPULightmassSubsystem.get_settings None)")
            s["cfg"] = _settings()
            if _preflight(world, s["cfg"]) == "toobig":
                return
            s["applied"] = gpu_bake.apply(settings, s["cfg"], world)
            _log("SETTINGS " + json.dumps({"quality": s["cfg"].get("quality"), **s["applied"]}, sort_keys=True))
            sub.set_realtime(False)               # the non-realtime workload factor: tiles per tick at full speed
            s["launch_t"] = time.time()
            sub.launch()
            if not sub.is_running():
                raise RuntimeError("launch() did not start a bake (is_running False right after; see LogGPULightmass "
                                   "lines above: ray tracing off, or a modal dialog answered No in -unattended)")
            _log(f"START {s['map']} quality {s['cfg'].get('quality')}")
            s["phase"] = "bake"
            s["last_change"] = now
            return
        if s["phase"] == "bake":
            sub = _subsystem(_world())
            running = sub.is_running()
            pct = sub.get_percentage() if running else s["last_pct"]
            if pct != s["last_pct"]:
                s["last_pct"], s["last_change"] = pct, now
                s["max_pct"] = max(s["max_pct"], pct)
            if running and now - s["last_log"] > 30:
                s["last_log"] = now
                _log(f"PROGRESS {pct} % after {now - s['launch_t']:.0f} s")
            if running and now - s["last_change"] > float(os.environ.get("WEBSHIP_GPU_STALL_MIN", "30")) * 60:
                sub.stop()
                _fail(f"stalled at {pct} % for {os.environ.get('WEBSHIP_GPU_STALL_MIN', '30')} min")
                return
            if running:
                return
            secs = now - s["launch_t"]
            from webship import gpu_bake
            total = _total_time_logged()
            if gpu_bake.bake_end(s["max_pct"], total) != "save":
                _fail(f"the bake stopped at {s['max_pct']} % after {secs:.0f} s, no 'Total lighting time' (cancelled or failed)")
                return
            _log(f"BAKED in {secs:.1f} s (last poll {s['max_pct']} %, Total lighting time logged: {total})")
            s["bake_seconds"] = secs
            s["phase"] = "save"
            return
        if s["phase"] == "save":
            before = os.path.getmtime(s["built_file"]) if os.path.exists(s["built_file"]) else 0.0
            world = _world()
            # the plugin's settings actor (editor-only, hidden; the subsystem spawns it again on the next launch) must not
            # be saved into the operator's map
            eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
            for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.GPULightmassSettingsActor):
                eas.destroy_actor(a)
            # save the map and its _BuiltData (a SEPARATE package, <Map>_BuiltData) and nothing else: not every dirty
            # package of the session (save_dirty_packages would also write whatever else the session touched)
            map_pkg = world.get_outermost()
            built_name = s["map"] + "_BuiltData"
            finder = getattr(unreal, "find_package", None) or getattr(unreal, "load_package")
            built_pkg = finder(built_name)
            if built_pkg is None:
                raise RuntimeError(f"no {built_name} package in memory after the bake")
            if not unreal.EditorLoadingAndSavingUtils.save_packages([map_pkg, built_pkg], False):
                raise RuntimeError(f"save_packages({s['map']}, {built_name}) returned False")
            if not os.path.exists(s["built_file"]) or os.path.getmtime(s["built_file"]) < s["launch_t"]:
                raise RuntimeError(f"no fresh {s['built_file']} after the save (mtime before {before:.0f})")
            s["built_bytes"] = os.path.getsize(s["built_file"])
            # applied in this world (the lightmaps from disk are counted by tm_bake_gpu_verify.py in a fresh process:
            # reloading here could leak the old world, see "wait", and then "reload" would return the in-memory one)
            lit, total = _lightmapped(_world())
            stats = {"map": s["map"], "quality": s["cfg"].get("quality"), "bake_seconds": round(s["bake_seconds"], 1),
                     "built_data_bytes": s["built_bytes"], "lightmapped_components": lit,
                     "static_mesh_components": total, "gi_samples": s["applied"].get("gi_samples")}
            _log("STATS " + json.dumps(stats, sort_keys=True))
            if lit == 0:
                _fail(f"{s['map']} has no lightmapped component after the bake ({total} static mesh components)")
                return
            _log(f"SAVED {s['map']} {s['cfg'].get('quality')} in {s['bake_seconds'] / 60:.1f} min, "
                 f"{lit}/{total} components lightmapped, _BuiltData {s['built_bytes'] / 2**20:.1f} MB")
            _quit()
    except Exception:
        _fail(f"phase {s['phase']}: " + traceback.format_exc().replace("\n", " | "))


try:
    # -ExecutePythonScript quits the editor (a deferred QUIT_EDITOR) on the first tick after this script returns, unless
    # the script asks to stay: UEditorPythonScriptingLibrary, ScriptName "EditorPythonScripting" in Python. Otherwise
    # (EditorPythonExecuter.cpp) the tick callback below launched the bake while the
    # engine was already exiting, and GPU Lightmass crashed in its render thread (access violation in
    # UnrealEditor-GPULightmass.dll right after "Static lighting system is created", SUITE_1 copy 2026-12-11). _quit()
    # ends the session instead.
    unreal.EditorPythonScripting.set_keep_python_script_alive(True)
    STATE["handle"] = unreal.register_slate_post_tick_callback(_tick)
    _log("runner registered (ticks until the bake ends)")
except Exception:
    unreal.log_error(f"{TAG} FAIL " + traceback.format_exc().replace("\n", " | "))
    unreal.SystemLibrary.quit_editor()
