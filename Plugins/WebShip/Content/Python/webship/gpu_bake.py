"""GPU Lightmass bake backend (intake.json "lighting": {"backend": "gpu"}; default "cpu" = CPU Lightmass, unchanged).

Plain Python at import (no unreal): tm-step.ps1 and the tests call it with the engine's python.exe.

    python gpu_bake.py settings <ProjectDir> <Quality>     -> one JSON line: the GPU Lightmass settings for that bake
    python gpu_bake.py args                                -> the editor arguments the GPU bake needs (one per line)
    python gpu_bake.py backend <ProjectDir>                -> cpu | gpu (intake.json "lighting" "backend")
    python gpu_bake.py ensure <ProjectDir>                 -> DefaultEngine.ini set for GPU Lightmass (PROJECT_INI)
    python gpu_bake.py patch <EngineDir> <Dest>            -> the engine's GPU Lightmass source, fixed (PATCHES below)
    python gpu_bake.py stamp <EngineDir>                   -> the build stamp (patch_stamp): a mismatch rebuilds

Why a second backend: CPU Lightmass bakes through Swarm on the CPU (SUITE_1 Production: tens of minutes; Serre_GRP01
over 2 h), while GPU Lightmass (the "GPULightmass" engine plugin, Beta in 5.9) path-traces the same lightmaps on the RTX
card. It writes the SAME outputs: the map's <Map>_BuiltData (lightmap textures, shadow maps, volumetric lightmap),
so the three.js export, bakereport and the measured gate read it unchanged.

What differs, and why the runner is not ResavePackages:
- It needs a real renderer with hardware ray tracing (DX12 + r.RayTracing), so no commandlet and no -nullrhi: the bake
  runs in a GUI editor (UnrealEditor.exe -ExecutePythonScript, Tools/editor/tm_bake_gpu.py) that ticks until the bake
  ends. DX12, SM6, ray tracing and the plugin are forced for that session from the command line (EDITOR_ARGS), and
  the project's DefaultEngine.ini gets the same DX12 / SM6 / ray tracing once (PROJECT_INI, ensure_project_settings) so
  a normal editor open can bake too; the plugin itself stays off outside the bake session. Web (Wasm) and Quest
  (Android) builds use other platforms' shader formats and read none of it.
- It ignores the Lightmass world settings (no bounce counts, no level scale, no indirect quality): its own settings
  (UGPULightmassSettings, one AGPULightmassSettingsActor per map) are what WebShip's quality names map to. The table is
  QUALITY below; a profile's "bake" "gpu" key and intake.json "lighting" "gpu" override it.
- OnLightBuildEnded is a plain C++ delegate (not exposed to Python), so the runner polls is_running() and
  get_percentage(): a Full Bake that reaches 100 % applies its lightmaps to the world and stops itself
  (FGPULightmassModule::EditorTick), and only then are the map and its _BuiltData saved.
"""

from __future__ import annotations

import json
import os
import sys

if __package__ in (None, ""):          # run as a script (tm-step.ps1): make "from webship import ..." resolve
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# WebShip quality name -> GPU Lightmass samples. Epic's defaults (UGPULightmassSettings, 5.9) are GI 512, stationary
# shadows 128, irradiance cache 128 per cell, volumetric quality multiplier 4: that is "High" here (the panel's own
# out-of-the-box bake). Each step down halves the GI samples (the cost is linear in them); Production doubles them and
# the irradiance cache, which is what the denoiser needs least of in dark interior corners (Epic: "the lowest value
# that gives artifact-free results with the denoiser"). GI samples are clamped to >= 32 by the engine.
# Measured on SUITE_1 (Docs/PLAN_BAKE_AUDIT.md, "GPU Lightmass backend").
QUALITY = {
    "Preview":    {"gi_samples": 64,   "stationary_light_shadow_samples": 32,  "irradiance_cache_quality": 64,
                   "volumetric_lightmap_quality_multiplier": 1},
    "Medium":     {"gi_samples": 256,  "stationary_light_shadow_samples": 64,  "irradiance_cache_quality": 128,
                   "volumetric_lightmap_quality_multiplier": 2},
    "High":       {"gi_samples": 512,  "stationary_light_shadow_samples": 128, "irradiance_cache_quality": 128,
                   "volumetric_lightmap_quality_multiplier": 4},
    "Production": {"gi_samples": 1024, "stationary_light_shadow_samples": 256, "irradiance_cache_quality": 256,
                   "volumetric_lightmap_quality_multiplier": 8},
}

# Settings that do not depend on the quality. Irradiance caching: Epic, "should be enabled with interior scenes ...
# disabled for exterior scenes" (exteriors get it off from their profile's "gpu" key). Denoise on completion with Intel
# OIDN (built in; the alternative is a firefly remover).
# None = take the world's Lightmass value, so the CPU and GPU bakes of one map store the same thing:
# - compress_lightmaps: the lighting step decides it per bake mode (the "final" mode turns it off for the web export:
#   DXT blocks show in the viewer, PLAN_BAKE_AUDIT key findings). Forcing it off made SUITE_1's _BuiltData 191 MB
#   against the CPU bake's 25.6 MB (BGRA8 instead of DXT, measured 2026-12-11).
# - volumetric_lightmap_detail_cell_size: the engine's GPU default, 200 cm, is 4x coarser than WebShip's final preset.
BASE = {
    "mode": "FULL_BAKE",
    "use_irradiance_caching": True,
    "use_first_bounce_ray_guiding": False,
    "irradiance_cache_spacing": 32,
    "irradiance_cache_corner_rejection": 1.0,
    "denoising_options": "ON_COMPLETION",
    "denoiser": "INTEL_OIDN",
    "compress_lightmaps": None,
    "volumetric_lightmap_detail_cell_size": None,
    "show_progress_bars": False,
    # tiles per editor tick while the viewport is not realtime (the runner turns realtime off). Epic's default is 8;
    # 32 measured faster on the RTX 5090 with no stall (an unresponsive editor does not matter headless).
    "tile_passes_in_full_speed_mode": 32,
}

# Editor arguments for the GPU bake session (no change to the project's files):
# -dx12 -sm6: GPU Lightmass is DX12 only, and ray tracing needs the SM6 feature level. A WebShip project targets
# PCD3D_SM5 only (BaseEngine's D3D12TargetedShaderFormats; no project ini adds SM6), so without -sm6 the editor starts at
# SM5 and logs "Ray tracing is disabled. Reason: not supported by current RHI" (SUITE_1 copy, 2026-12-11). -sm6 forces
# the feature level in the editor (WindowsDynamicRHI.cpp GetForcedFeatureLevel; only cooked games check the targets).
# The first session compiles every material for SM6 + ray tracing (shared DDC afterwards). The two -ini: overrides are read-only renderer settings, so they must be set at
# startup: r.RayTracing (Support Hardware Ray Tracing) and r.SkinCache.CompileShaders (ray tracing requires it).
# -EnablePlugins=GPULightmass: the plugin is off by default and in WebShip projects.
EDITOR_ARGS = [
    "-dx12",
    "-sm6",
    "-EnablePlugins=GPULightmass",
    "-ini:Engine:[/Script/Engine.RendererSettings]:r.RayTracing=True,"
    "[/Script/Engine.RendererSettings]:r.SkinCache.CompileShaders=True",
]

BACKENDS = ("cpu", "gpu")

# The project's own settings for GPU Lightmass (Config/DefaultEngine.ini), written when the backend is "gpu" so that the
# owner opening the project normally and pressing Build > GPU Lightmass gets a working setup too (without them the
# editor toasts "Shader Model 6 (SM6) is required to use Ray Tracing ... D3D12 Targeted Shader Formats"). The same
# lines Epic's 5.9 TP_Blank template writes: BaseEngine.ini has +D3D12TargetedShaderFormats=PCD3D_SM5, so SM5 is
# removed and SM6 added (SM6 only: a second format would compile every Windows shader twice). Only the Windows D3D12
# shader formats change: the web build (Wasm / WebGPU) and the Quest build (Android / Vulkan) compile their own
# platforms' formats and read none of these keys. r.DynamicGlobalIlluminationMethod and r.ReflectionMethod are left as
# the lighting step set them. The first editor open after the change recompiles the Windows shaders (minutes, once).
WINDOWS_SECTION = "/Script/WindowsTargetPlatform.WindowsTargetSettings"
RENDERER_SECTION = "/Script/Engine.RendererSettings"
PROJECT_INI = [
    (WINDOWS_SECTION, "DefaultGraphicsRHI", "DefaultGraphicsRHI_DX12"),
    (WINDOWS_SECTION, "-D3D12TargetedShaderFormats", "PCD3D_SM5"),
    (WINDOWS_SECTION, "+D3D12TargetedShaderFormats", "PCD3D_SM6"),
    (RENDERER_SECTION, "r.RayTracing", "True"),
    (RENDERER_SECTION, "r.SkinCache.CompileShaders", "True"),
]


def _section(text: str, section: str) -> list[str]:
    """The stripped lines of one ini section."""
    out, inside = [], False
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("["):
            inside = t == f"[{section}]"
        elif inside and t:
            out.append(t)
    return out


def ensure_project_settings(project_dir: str) -> list[str]:
    """Write PROJECT_INI into <project>/Config/DefaultEngine.ini, idempotently (config.set_ini_keys: other keys and
    sections untouched). A "+D3D12TargetedShaderFormats=PCD3D_SM5" line of the project's own is dropped first (it would
    keep SM5 next to SM6). Returns what changed ([] on a second run)."""
    from pathlib import Path
    from webship import config
    ini = Path(project_dir) / "Config" / "DefaultEngine.ini"
    before = ini.read_bytes().decode("utf-8-sig") if ini.exists() else ""
    changed = []
    sm5 = "+D3D12TargetedShaderFormats=PCD3D_SM5"
    if sm5 in _section(before, WINDOWS_SECTION):
        nl = "\r\n" if "\r\n" in before else "\n"
        ini.write_bytes((nl.join(l for l in before.splitlines() if l.strip() != sm5) + nl).encode("utf-8"))
        changed.append(f"[{WINDOWS_SECTION}] removed {sm5}")
    for section in (WINDOWS_SECTION, RENDERER_SECTION):
        keys = {k: v for sec, k, v in PROJECT_INI if sec == section}
        had = _section(ini.read_bytes().decode("utf-8-sig") if ini.exists() else "", section)
        if config.set_ini_keys(ini, section, keys):
            changed += [f"[{section}] {k}={v}" for k, v in keys.items() if f"{k}={v}" not in had]
    return changed

# ------------------------------------------------------------------------------------------------ the engine fix
# GPU Lightmass as shipped in the 5.9 Launcher build crashes on EVERY bake, at the start, in VoxelizeScene (reproduced
# 2026-12-11 on a copy of SUITE_1, on a 3-cube map, and with every mesh made Movable: "Breadcrumbs ... GPULightmass
# VoxelizeScene", EXCEPTION_ACCESS_VIOLATION in UnrealEditor-Renderer.dll called from UnrealEditor-GPULightmass.dll;
# the same "VoxelizeScene" crash RUNBOOK §12 recorded on the Temples map). The cause, from the engine source:
# FSceneRenderState::SetupRayTracingScene builds ReferenceView (a member that outlives the call) on a FSceneViewFamily
# that is a LOCAL variable, so ReferenceView->Family dangles once it returns; 5.9's FMeshPassProcessor constructor
# resolves a null scene from View->Family->Scene (MeshPassProcessor.cpp ResolveSceneFromViewIfNull), and GPU
# Lightmass constructs its voxelization processor with a null scene, so it reads freed stack memory and calls through
# it. Nothing on the Python or settings side avoids it (the processor is built even with no mesh in the scene).
# The fix keeps the family alive next to the view (the edits below). The engine's own plugin is never modified: WebShip
# copies its source out of the installed engine, applies PATCHES, builds the copy with RunUAT BuildPlugin (~1.5 min,
# once per engine version) and junctions the result into the project as Plugins/GPULightmass: a PROJECT plugin of the
# same name is preferred over the engine's ("By default, prioritizing project plugin ... over the corresponding engine
# version"), and it stays disabled (its descriptor says EnabledByDefault false) except in the bake session, which
# passes -EnablePlugins=GPULightmass. Epic's source is never committed here: only these text edits are. Each edit must
# find its text exactly once, or apply_patches() raises (a newer engine changed the file: re-check the crash first).
PATCHES = [
    ("Source/GPULightmass/Private/Scene/Scene.h",
     "\tTSharedPtr<FViewInfo> ReferenceView;\n",
     "\tTSharedPtr<FViewInfo> ReferenceView;\n"
     "\t// WebShip patch: the view families ReferenceView->Family points to, kept alive until DestroyRayTracingScene\n"
     "\t// (upstream: a local of SetupRayTracingScene, so the pointer dangled and VoxelizeScene crashed in 5.9)\n"
     "\tTArray<TUniquePtr<FSceneViewFamily>> ReferenceViewFamilies;\n"),
    ("Source/GPULightmass/Private/LightmapRenderer.cpp",
     "\tFSceneViewFamily ViewFamily(FSceneViewFamily::ConstructionValues(\n"
     "\t\tnullptr,\n"
     "\t\tnullptr,\n"
     "\t\tFEngineShowFlags(ESFIM_Game))\n"
     "\t\t.SetTime(FGameTime()));\n",
     "\t// WebShip patch: heap-allocated and kept (ReferenceViewFamilies), not a local: ReferenceView outlives this call\n"
     "\tReferenceViewFamilies.Add(MakeUnique<FSceneViewFamily>(FSceneViewFamily::ConstructionValues(\n"
     "\t\tnullptr,\n"
     "\t\tnullptr,\n"
     "\t\tFEngineShowFlags(ESFIM_Game))\n"
     "\t\t.SetTime(FGameTime())));\n"
     "\tFSceneViewFamily& ViewFamily = *ReferenceViewFamilies.Last();\n"),
    ("Source/GPULightmass/Private/LightmapRenderer.cpp",
     "\tReferenceView.Reset();\n\tSBT.SafeRelease();\n",
     "\tReferenceView.Reset();\n"
     "\tReferenceViewFamilies.Empty();   // WebShip patch: after the view that points to them\n"
     "\tSBT.SafeRelease();\n"),
]
PATCH_MARK = "WEBSHIP_GPULIGHTMASS_PATCH.txt"     # the stamp: written next to the built plugin, read on every bake


def patch_stamp(engine_dir: str) -> str:
    """What the fixed plugin build depends on, as one line: sha256 of PATCHES + the engine plugin DLL's size and mtime.
    tm-step.ps1 writes it next to the build (PATCH_MARK) and rebuilds when it differs: an edited patch or an engine
    update. Without it a changed PATCHES list kept running the old binary."""
    import hashlib
    h = hashlib.sha256(json.dumps(PATCHES).encode("utf-8")).hexdigest()
    dll = os.path.join(engine_dir, "Plugins", "Experimental", "GPULightmass", "Binaries", "Win64",
                       "UnrealEditor-GPULightmass.dll")
    try:
        st = os.stat(dll)
        eng = f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        eng = "missing"
    return f"patches={h} engine_dll={eng}"


def bake_end(max_pct: int, total_time_logged: bool, stopped_by_runner: bool = False) -> str:
    """The runner saw the GPU Lightmass system stop: "save" or "fail". The engine sets 100 % and calls Stop() in the
    same editor tick, so the runner's last poll can read 99 % (or less on a long bake) for a bake that finished: failing
    there would quit WITHOUT saving and lose the lightmaps in memory. Nothing cancels an unattended session, so a stop the
    runner did not ask for is a finished bake when the percentage was high or the plugin logged "Total lighting time"
    (it logs that on any stop, a cancel too: the proofs after the save decide, i.e. _BuiltData newer than the launch,
    lightmapped components, and the fresh-process verify). A stop the runner made (stall, timeout) always fails."""
    if stopped_by_runner:
        return "fail"
    return "save" if (max_pct >= 95 or total_time_logged) else "fail"



def apply_patches(texts: dict) -> dict:
    """{relative path: text} -> the patched texts. Each PATCHES "old" must occur exactly once (CRLF tolerated: the
    engine ships CRLF sources). Pure, so the tests run it on a fixture without an engine."""
    out = dict(texts)
    for rel, old, new in PATCHES:
        if rel not in out:
            raise ValueError(f"GPU Lightmass patch: {rel} is missing from the engine plugin")
        t = out[rel]
        crlf = "\r\n" in t
        o, n = (old.replace("\n", "\r\n"), new.replace("\n", "\r\n")) if crlf else (old, new)
        if t.count(o) != 1:
            raise ValueError(f"GPU Lightmass patch: the text to replace occurs {t.count(o)} times in {rel} (expected 1): "
                             "this engine's plugin changed; check whether the VoxelizeScene crash is still there")
        out[rel] = t.replace(o, n)
    return out


def patch_source(engine_dir: str, dest: str) -> str:
    """Copy Engine/Plugins/Experimental/GPULightmass (descriptor, Source, Shaders, Resources; not its binaries) to
    dest, apply PATCHES, write the marker. Returns dest. dest is emptied first."""
    import shutil
    src = os.path.join(engine_dir, "Plugins", "Experimental", "GPULightmass")
    if not os.path.isfile(os.path.join(src, "GPULightmass.uplugin")):
        raise FileNotFoundError(f"no GPU Lightmass plugin in {src}")
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    shutil.copy2(os.path.join(src, "GPULightmass.uplugin"), dest)
    for sub in ("Source", "Shaders", "Resources"):
        if os.path.isdir(os.path.join(src, sub)):
            shutil.copytree(os.path.join(src, sub), os.path.join(dest, sub))
    rels = sorted({rel for rel, _o, _n in PATCHES})
    texts = {}
    for rel in rels:
        with open(os.path.join(dest, *rel.split("/")), encoding="utf-8-sig", newline="") as f:
            texts[rel] = f.read()
    for rel, text in apply_patches(texts).items():
        with open(os.path.join(dest, *rel.split("/")), "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return dest


def backend(lighting: dict | None) -> str:
    """intake.json "lighting" "backend": "cpu" (default) or "gpu". Anything else raises: a typo must not quietly fall
    back to a 30-minute CPU bake."""
    b = ((lighting or {}).get("backend") or "cpu").lower()
    if b not in BACKENDS:
        raise ValueError(f'intake.json "lighting" "backend" is "{b}": use "cpu" or "gpu"')
    return b


def resolve(quality: str, profile_gpu: dict | None = None, own_gpu: dict | None = None) -> dict:
    """GPU Lightmass settings for one bake: BASE, then QUALITY[quality], then the profile's "bake" "gpu" key (its
    "quality" sub-table for this quality first, then its flat keys), then the owner's intake "lighting" "gpu" the same
    way: an owner value pins. Unknown keys raise (a misspelt key silently did nothing in the CPU presets once)."""
    if quality not in QUALITY:
        raise ValueError(f"unknown quality {quality!r} (have: {', '.join(QUALITY)})")
    out = dict(BASE)
    out.update(QUALITY[quality])
    known = set(out) | {"quality"}
    for layer in (profile_gpu or {}, own_gpu or {}):
        bad = sorted(set(layer) - known)
        if bad:
            raise ValueError(f'unknown GPU Lightmass key(s) {", ".join(bad)} (have: {", ".join(sorted(known))})')
        per_q = (layer.get("quality") or {}).get(quality) or {}
        bad = sorted(set(per_q) - set(out))
        if bad:
            raise ValueError(f'unknown GPU Lightmass key(s) {", ".join(bad)} under "quality" "{quality}"')
        out.update({k: v for k, v in layer.items() if k != "quality"})
        out.update(per_q)
    out["gi_samples"] = max(32, int(out["gi_samples"]))                       # the engine's ClampMin
    out["stationary_light_shadow_samples"] = max(32, int(out["stationary_light_shadow_samples"]))
    out["quality"] = quality
    return out


def _read_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:                               # a PS 5.1 file starts with a BOM
        return json.load(f)


def for_project(project_dir: str, quality: str) -> dict:
    """resolve() from the project's intake.json ("profile", "lighting" "gpu") and the profile's "bake" "gpu" key."""
    intake = _read_json(os.path.join(project_dir, "WebShip", "intake.json"))
    prof = intake.get("profile")
    pgpu = {}
    if prof:
        here = os.path.dirname(os.path.abspath(__file__))
        pfile = os.path.join(here, "..", "..", "..", "Templates", "Profiles", prof + ".json")
        pgpu = (_read_json(pfile).get("bake") or {}).get("gpu") or {}
    return resolve(quality, pgpu, (intake.get("lighting") or {}).get("gpu"))


# ------------------------------------------------------------------------------------------------ inside Unreal
def _enum(cls_name: str, value: str):
    import unreal
    return getattr(getattr(unreal, cls_name), value)


def apply(settings_obj, cfg: dict, world=None) -> dict:
    """Write cfg onto a UGPULightmassSettings and READ IT BACK (check the effect, not the call). Returns what was set.
    volumetric_lightmap_detail_cell_size / compress_lightmaps None = the world's Lightmass value (see BASE)."""
    import unreal
    cfg = dict(cfg)
    ls = world.get_world_settings().get_editor_property("lightmass_settings") if world is not None else None
    if cfg.get("volumetric_lightmap_detail_cell_size") is None and ls is not None:
        cfg["volumetric_lightmap_detail_cell_size"] = int(round(ls.get_editor_property("volumetric_lightmap_detail_cell_size")))
    if cfg.get("compress_lightmaps") is None and ls is not None:
        cfg["compress_lightmaps"] = bool(ls.get_editor_property("compress_lightmaps"))
    for key in ("volumetric_lightmap_detail_cell_size", "compress_lightmaps"):
        if cfg.get(key) is None:
            cfg.pop(key, None)
    done = {}
    for key, value in cfg.items():
        if key == "quality":
            continue
        if key == "mode":
            value = _enum("GPULightmassMode", value)
        elif key == "denoising_options":
            value = _enum("GPULightmassDenoisingOptions", value)
        elif key == "denoiser":
            value = _enum("GPULightmassDenoiser", value)
        settings_obj.set_editor_property(key, value)
        back = settings_obj.get_editor_property(key)
        if back != value and not (isinstance(value, float) and abs(float(back) - value) < 1e-4):
            raise RuntimeError(f"GPU Lightmass setting {key}: wrote {value}, read back {back}")
        # enums log by name ("INTEL_OIDN"), the same spelling as BASE, so bake_log reads the settings back as written
        done[key] = back if isinstance(back, (bool, int, float)) else getattr(back, "name", str(back))
    return done


def _main(argv: list[str]) -> int:
    if argv and argv[0] == "args":
        print("\n".join(EDITOR_ARGS))
        return 0
    if len(argv) >= 3 and argv[0] == "settings":
        print(json.dumps(for_project(os.path.abspath(argv[1]), argv[2])))
        return 0
    if len(argv) >= 2 and argv[0] == "ensure":
        changed = ensure_project_settings(os.path.abspath(argv[1]))
        print("WEBSHIP_GPU_SETTINGS " + ("changed: " + "; ".join(changed) if changed else "unchanged"))
        return 0
    if len(argv) >= 2 and argv[0] == "stamp":
        print(patch_stamp(os.path.abspath(argv[1])))
        return 0
    if len(argv) >= 3 and argv[0] == "patch":
        print(patch_source(os.path.abspath(argv[1]), os.path.abspath(argv[2])))
        return 0
    if len(argv) >= 2 and argv[0] == "backend":
        print(backend(_read_json(os.path.join(os.path.abspath(argv[1]), "WebShip", "intake.json")).get("lighting")))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
