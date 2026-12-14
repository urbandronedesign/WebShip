"""GPU Lightmass bake backend. intake.json "lighting" "backend": absent or "auto" = GPU first (GPU Lightmass when this
machine can, CPU Lightmass otherwise, and CPU again when the GPU bake fails); "gpu" / "cpu" force one (forced "gpu"
never falls back: it fails as before).

Plain Python at import (no unreal): tm-step.ps1 and the tests call it with the engine's python.exe.

    python gpu_bake.py settings <ProjectDir> <Quality>     -> one JSON line: the GPU Lightmass settings for that bake
    python gpu_bake.py args                                -> the editor arguments the GPU bake needs (one per line)
    python gpu_bake.py cpuquality <Quality>                -> the CPU Lightmass -quality= for it (PathTraced: Production)
    python gpu_bake.py backend <ProjectDir>                -> auto | cpu | gpu (intake.json "lighting" "backend")
    python gpu_bake.py auto <ProjectDir> <EngineDir> <WebShipRoot>
                                                           -> one JSON line: requested, backend (cpu | gpu), reason, gpu
    python gpu_bake.py preflight <ProjectDir> <Quality> <Map>
                                                           -> "PREFLIGHT {verdict (gpu | reduced | cpu | unknown),
                                                              reason, overrides, estimate}", then the settings JSON
                                                              (for_project + the reductions) on the last line
    python gpu_bake.py classify <LogFile> [timeout]        -> "<class>: <reason>" of a failed GPU bake session
    python gpu_bake.py record <ProjectDir> <step> k=v ...  -> intake.json "bake_backend" "<step>" (what baked, and why)
    python gpu_bake.py vram <ProjectDir> k=v ...           -> one line appended to WebShip/reports/gpu_vram.jsonl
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
    # "PathTraced" (Docs/PLAN_BLENDER_BAKE.md 6c): GPU Lightmass with its shortcut off, the nearest it comes to baking
    # Unreal's path-traced light. No irradiance cache (every texel from its own paths: no cache blotches or corner
    # leaks, slower and noisier), 4x Production's GI samples to converge without it, soft area-light shadows. A
    # reference level, not a delivery one: tm-step bakes it on GPU only (cpu_quality: Production for CPU Lightmass).
    # First-bounce ray guiding stays OFF: with the irradiance cache off it bakes BLACK lightmaps in 5.9 (BlendCycles
    # Classroom, 2026-12-13: "finished" in 1.3 min, 747 of 766 components, every texel 0, no error in the log; the same
    # map with guiding off: 6.3 min, 766 of 766, black share 0.05). Pin it on only after checking the result.
    "PathTraced": {"gi_samples": 4096, "stationary_light_shadow_samples": 1024, "irradiance_cache_quality": 256,
                   "volumetric_lightmap_quality_multiplier": 8, "use_irradiance_caching": False,
                   "use_first_bounce_ray_guiding": False},
}
# The CPU Lightmass build quality (-quality=) for a WebShip quality name: GPU-only levels map to the nearest CPU one.
CPU_QUALITY = {"PathTraced": "Production"}


def cpu_quality(quality: str) -> str:
    """The -quality= of a CPU Lightmass build for this WebShip quality (a GPU-only level -> Production)."""
    return CPU_QUALITY.get(quality, quality)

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
    # "Aggressive Leak Prevention" in the engine's panel (bUseIrradianceCacheBackfaceDetection): Epic's default, off.
    # Listed so the panel's GPU settings (panel_gpu.py) can pin it: interiors that leak light under walls want it on.
    "use_irradiance_cache_backface_detection": False,
    "denoising_options": "ON_COMPLETION",
    "denoiser": "INTEL_OIDN",
    "compress_lightmaps": None,
    "volumetric_lightmap_detail_cell_size": None,
    "show_progress_bars": False,
    # tiles per editor tick while the viewport is not realtime (the runner turns realtime off). Epic's default is 8;
    # 32 measured faster on the RTX 5090 with no stall (an unresponsive editor does not matter headless).
    "tile_passes_in_full_speed_mode": 32,
    # the GPU working set of surface lightmap tiles, in tiles per side (Epic's default 55 = 3025 tiles = 1096 MB, logged
    # "LightmapTilePool created with 1095.94MB" on SUITE_1). The one surface-lightmap allocation a setting bounds: see
    # "The size preflight" below. Written explicitly so the preflight's reduction (REDUCED) is a plain override.
    "lightmap_tile_pool_size": 55,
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

BACKENDS = ("auto", "cpu", "gpu")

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

# Epic shipped the same fix in the 5.9 hotfix CL 61469031 (2026-12-14): LightmapRenderer.cpp's FReferenceViewStorage
# holds the view family next to the view, and ReferenceView is an aliasing TSharedPtr into it, so the family lives as
# long as any copy of the view. Apart from that the plugin only gained a licence line per file. On such an engine
# PATCHES no longer apply (their text is gone) and nothing needs fixing: the engine's own plugin is used, no copy, no
# build, no junction (tm-step.ps1 Install-GpuLightmass removes WebShip's junction). Older 5.9 installs keep the patch.
UPSTREAM_FIX = ("Source/GPULightmass/Private/LightmapRenderer.cpp", "struct FReferenceViewStorage")


def upstream_fixed_text(cpp_text: str) -> bool:
    """LightmapRenderer.cpp's text carries Epic's own fix for the VoxelizeScene crash. Pure, for the tests."""
    return UPSTREAM_FIX[1] in cpp_text


def upstream_fixed(engine_dir: str) -> bool:
    """The installed engine's GPU Lightmass already has the fix (UPSTREAM_FIX): use it as it is."""
    try:
        with open(os.path.join(engine_dir, "Plugins", "Experimental", "GPULightmass", *UPSTREAM_FIX[0].split("/")),
                  encoding="utf-8-sig", errors="replace") as f:
            return upstream_fixed_text(f.read())
    except OSError:
        return False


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
    """intake.json "lighting" "backend" as REQUESTED: "auto" (the default, key absent: GPU first, see decide_auto),
    "cpu" or "gpu" (forced). Anything else raises: a typo must not quietly pick a backend."""
    b = ((lighting or {}).get("backend") or "auto").lower()
    if b not in BACKENDS:
        raise ValueError(f'intake.json "lighting" "backend" is "{b}": use "auto", "cpu" or "gpu"')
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


def project_layers(project_dir: str) -> tuple[dict, dict]:
    """(the profile's "bake" "gpu" key, the owner's intake "lighting" "gpu") of a project: resolve()'s two layers. The
    panel's GPU settings (panel_gpu.py) read the same pair, so what it shows is what for_project bakes."""
    intake = _read_json(os.path.join(project_dir, "WebShip", "intake.json"))
    prof = intake.get("profile")
    pgpu = {}
    if prof:
        here = os.path.dirname(os.path.abspath(__file__))
        pfile = os.path.join(here, "..", "..", "..", "Templates", "Profiles", prof + ".json")
        pgpu = (_read_json(pfile).get("bake") or {}).get("gpu") or {}
    return pgpu, (intake.get("lighting") or {}).get("gpu") or {}


def for_project(project_dir: str, quality: str) -> dict:
    """resolve() from the project's intake.json ("profile", "lighting" "gpu") and the profile's "bake" "gpu" key."""
    pgpu, own = project_layers(project_dir)
    return resolve(quality, pgpu, own)


# ------------------------------------------------------------------------------------------------ backend "auto"
# The owner's rule (2026-12-12): GPU first for every project, and a bake never just dies. "auto" (the default) picks GPU
# Lightmass when this machine can run WebShip's fixed plugin, CPU Lightmass otherwise, always with a one-line reason;
# tm-step then falls back to CPU when the GPU bake fails at run time (classify_failure). "gpu" forces it (no fallback:
# a failure fails the step, as before) and "cpu" forces CPU.
# What "can" means, each a reason the auto choice prints when it is missing:
# - an NVIDIA RTX card (nvidia-smi): GPU Lightmass needs DXR hardware ray tracing (EDITOR_ARGS), and its memory must be
#   known for the size preflight. Other vendors' DXR cards may well work: force "gpu" to try them.
# - MIN_VRAM_MB of video memory: below it the editor's own use leaves the bake nothing (EDITOR_BASELINE_MB).
# - the engine's GPULightmass plugin source (it is what gets patched), and either the patched build already there with
#   a matching stamp, or the MSVC toolchain to build it (Install-GpuLightmass).
MIN_VRAM_MB = 8192
SMI_QUERY = "name,memory.total,memory.used,memory.free,driver_version"


def parse_nvidia_smi(text: str) -> list[dict]:
    """`nvidia-smi --query-gpu=<SMI_QUERY> --format=csv,noheader,nounits` -> [{name, total_mb, used_mb, free_mb,
    driver}], one per card. Lines that do not parse (an error message, "[N/A]") are skipped."""
    out = []
    for line in (text or "").splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) < 4:
            continue
        try:
            out.append({"name": f[0], "total_mb": int(float(f[1])), "used_mb": int(float(f[2])),
                        "free_mb": int(float(f[3])), "driver": f[4] if len(f) > 4 else ""})
        except ValueError:
            continue
    return out


def query_gpus(run=None) -> list[dict]:
    """The NVIDIA cards (parse_nvidia_smi), [] when there is no nvidia-smi or it fails. run: a test hook,
    (argv) -> stdout text."""
    import subprocess
    argv = ["nvidia-smi", f"--query-gpu={SMI_QUERY}", "--format=csv,noheader,nounits"]
    try:
        text = run(argv) if run else subprocess.run(argv, capture_output=True, text=True, timeout=20,
                                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_nvidia_smi(text)


def bake_gpu(gpus: list[dict]) -> dict | None:
    """The card the bake runs on: the RTX card with the most memory (the editor's D3D12 adapter is the discrete card;
    a laptop's iGPU is not listed by nvidia-smi). None without one."""
    rtx = [g for g in gpus if "RTX" in g["name"].upper()]
    return max(rtx, key=lambda g: g["total_mb"]) if rtx else None


def msvc_available(run=None) -> bool:
    """Visual Studio's C++ x64 tools present (vswhere), as Install-GpuLightmass checks before RunUAT BuildPlugin."""
    import subprocess
    vswhere = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                           "Microsoft Visual Studio", "Installer", "vswhere.exe")
    argv = [vswhere, "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property", "installationPath"]
    try:
        text = run(argv) if run else subprocess.run(argv, capture_output=True, text=True, timeout=30,
                                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return bool((text or "").strip())


def fixed_build_dir(webship_root: str) -> str:
    """Where Install-GpuLightmass builds the fixed plugin (tm-step.ps1: <WebShip>/Intermediate/WebShipGPULightmass)."""
    return os.path.join(webship_root, "Intermediate", "WebShipGPULightmass", "GPULightmass")


def fixed_build_ready(webship_root: str, engine_dir: str) -> bool:
    """The fixed plugin is built for THIS engine and patch: its DLL exists and its stamp equals patch_stamp (what
    Install-GpuLightmass compares; a mismatch means a rebuild, which needs MSVC)."""
    pkg = fixed_build_dir(webship_root)
    if not os.path.isfile(os.path.join(pkg, "Binaries", "Win64", "UnrealEditor-GPULightmass.dll")):
        return False
    try:
        with open(os.path.join(pkg, PATCH_MARK), encoding="utf-8-sig") as f:
            return f.read().strip() == patch_stamp(engine_dir)
    except OSError:
        return False


def project_build_ready(project_dir: str, engine_dir: str) -> bool:
    """The project's Plugins/GPULightmass (Install-GpuLightmass' junction to the fixed build) carries this engine's and
    patch's stamp: the panel's view of fixed_build_ready (it does not know where the WebShip checkout is)."""
    pkg = os.path.join(project_dir, "Plugins", "GPULightmass")
    try:
        with open(os.path.join(pkg, PATCH_MARK), encoding="utf-8-sig") as f:
            stamp = f.read().strip()
    except OSError:
        return False
    return stamp == patch_stamp(engine_dir) and os.path.isfile(
        os.path.join(pkg, "Binaries", "Win64", "UnrealEditor-GPULightmass.dll"))


def engine_plugin_present(engine_dir: str) -> bool:
    return os.path.isfile(os.path.join(engine_dir, "Plugins", "Experimental", "GPULightmass", "GPULightmass.uplugin"))


def decide_auto(gpu: dict | None, engine_plugin: bool, build_ready: bool, msvc: bool,
                upstream: bool = False) -> tuple[str, str]:
    """("gpu" | "cpu", one-line reason). Pure: the inputs are the machine checks above. upstream: the engine's own
    plugin has the fix (upstream_fixed), so there is nothing to build and build_ready / msvc do not matter."""
    if gpu is None:
        return "cpu", ("no NVIDIA RTX card found (nvidia-smi): GPU Lightmass needs hardware ray tracing and a known "
                       "video memory size; force \"gpu\" to try another DXR card")
    if gpu["total_mb"] < MIN_VRAM_MB:
        return "cpu", f"{gpu['name']} has {gpu['total_mb']} MB of video memory (< {MIN_VRAM_MB} MB for an editor and a bake)"
    if not engine_plugin:
        return "cpu", "this engine has no GPULightmass plugin (Engine/Plugins/Experimental/GPULightmass)"
    if upstream:
        return "gpu", f"{gpu['name']}, {gpu['total_mb'] // 1024} GB; the engine's GPU Lightmass (fixed upstream)"
    if not build_ready and not msvc:
        return "cpu", ("WebShip's fixed GPU Lightmass is not built for this engine and Visual Studio's C++ tools (MSVC) "
                       "are not installed to build it")
    return "gpu", (f"{gpu['name']}, {gpu['total_mb'] // 1024} GB; fixed GPU Lightmass "
                   + ("built" if build_ready else "to build (MSVC found, about 2 min once)"))


def auto_choice(project_dir: str, engine_dir: str, webship_root: str, run=None) -> dict:
    """tm-step's backend choice: {requested, backend, reason, gpu}. Forced values pass through with their own reason;
    "auto" runs the machine checks (nvidia-smi, the build stamp, vswhere only when the build is not ready)."""
    requested = backend(_read_json(os.path.join(project_dir, "WebShip", "intake.json")).get("lighting"))
    gpu = bake_gpu(query_gpus(run))
    if requested != "auto":
        return {"requested": requested, "backend": requested, "reason": f'forced by intake.json "lighting" "backend": '
                f'"{requested}"', "gpu": gpu}
    if upstream_fixed(engine_dir):
        b, why = decide_auto(gpu, engine_plugin_present(engine_dir), True, True, upstream=True)
        return {"requested": "auto", "backend": b, "reason": why, "gpu": gpu}
    ready = fixed_build_ready(webship_root, engine_dir)
    b, why = decide_auto(gpu, engine_plugin_present(engine_dir), ready, ready or msvc_available(run))
    return {"requested": "auto", "backend": b, "reason": why, "gpu": gpu}


# ------------------------------------------------------------------------------------------------ the size preflight
# How much video memory a GPU Lightmass Full Bake takes, read from the 5.9 plugin source (Engine/Plugins/Experimental/
# GPULightmass/Source/GPULightmass/Private; line numbers in Docs/PLAN_BAKE_AUDIT.md "GPU first: auto, preflight,
# fallback"). What it shows:
# - SURFACE LIGHTMAPS DO NOT SCALE VIDEO MEMORY. A Full Bake feeds at most 128 tiles a frame (LightmapRenderer.cpp
#   NumWorkPerFrame, non-realtime) into a working set of LightmapTilePoolSize^2 tiles (5 RGBA32F layers of 68 x 68, LRU,
#   evicting), and every converged tile is read back to the CPU (FTileDataLayer, Oodle-compressed past 65536 layers,
#   "4 gig"). So the lightmap texel total costs CPU RAM and time, not VRAM: its GPU share is the pool (a setting), the
#   scratch pool (sized by the tiles in flight, capped at 64 x 64 tiles) and, at the very end, the applied textures.
# - The irradiance cache is a FIXED 576 MB (4 M records x 2 buffers + a 16 M-entry hash table, IrradianceCaching.cpp),
#   allocated whether bUseIrradianceCaching is on or not (Scene.cpp builds it in the constructor and again on every
#   revision): turning the cache off frees nothing (and darkens interiors).
# - The volumetric lightmap is the part that scales with the scene: bricks of 5^3 voxels (4^3 cells + padding) over the
#   importance volume at the detail cell size, refined near geometry (VolumetricLightmap.cpp: display layers 33 B a
#   voxel, plus validity and the brick request buffers; accumulation is a fixed 2048-brick batch). Only a coarser cell
#   size shrinks it, which changes the result: not a same-quality lever.
# - The ray-tracing scene: one BLAS per unique mesh LOD that has a lightmap (StaticMesh.cpp: a lightmap per LOD, halved
#   per level), shared by its instances, plus one TLAS entry per instance (LightmapRenderer.cpp SetupFromSceneRenderState,
#   ProcessBuildRequests(bBuildAll)). The engine owns these buffers; their size per triangle is the driver's.
# - On top: the editor itself (shaders, viewport, texture streaming), which the in-session check measures instead.
# Coefficients marked "measured" come from the SUITE_1 log; the others are first guesses TO BE CALIBRATED from
# WebShip/reports/gpu_vram.jsonl (tm-step samples nvidia-smi during every GPU bake and appends the peak there).
TILE_POOL_MB_PER_TILE = 1095.94 / 55 ** 2     # measured: "LightmapTilePool created with 1095.94MB" at the default 55
SCRATCH_MB = 54.0          # source: ceil(sqrt(255 tiles in flight))^2 x 68^2 x 3 RGBA32F layers (12 x 12 logged on SUITE_1)
IRRADIANCE_CACHE_MB = 576.0                   # measured: "Irradiance cache initialized with 576.00MB" (fixed)
IRRADIANCE_CACHE_COPIES = 2   # a new cache is built (MakeUnique) before the old one is released: briefly two (logged twice)
VLM_BYTES_PER_BRICK = 125 * (4 + 6 * 4 + 4 + 1) + 125 + 32   # display layers + validity + 2 request buffers (source)
VLM_ACCUMULATION_MB = 1280 * 40 * 5 * 129 / 2 ** 20           # the fixed 2048-brick RGBA32F batch (source)
VLM_REFINED_SHARE = 0.25   # TO CALIBRATE: share of the finest-level bricks the voxelization keeps (geometry near cells)
RT_BYTES_PER_TRIANGLE = 100          # TO CALIBRATE: BLAS + its vertex / index buffers, per unique mesh triangle
RT_BYTES_PER_INSTANCE = 512          # TO CALIBRATE: TLAS entry, transform, GPU-scene instance data, SBT share
LOD_TRIANGLE_SHARE = 0.5             # TO CALIBRATE: each further LOD's triangles as a share of the one before
APPLY_BYTES_PER_TEXEL = 8            # TO CALIBRATE: the applied lightmap + shadow map textures (uncompressed upper bound)
EDITOR_BASELINE_MB = 4096            # TO CALIBRATE: the editor with the map open, DX12 + ray tracing, before the bake
HEADROOM_MB, HEADROOM_SHARE = 1024, 0.08   # kept free: WDDM pages a full card to system RAM (a crawl, then a TDR)
LIGHTMAP_MIN_SIZE = 32               # StaticMesh.cpp: a lower LOD's lightmap is halved per level, but never under 32

# Step (a), "too big": what bounds memory WITHOUT changing what is baked. The tile pool is the one setting the source
# shows sizing an allocation (LightmapTilePoolSize, "Increasing this number increases GPU memory usage"): 55 -> 32 tiles
# a side frees ~725 MB and stays 4x the 255 tiles a frame can have in flight (an evicted tile restarts its samples, so
# the pool must not be near that). Fewer tile passes a tick (Epic's 8 instead of BASE's 32) frees no memory but makes
# each GPU frame 4x shorter, which is what a Windows TDR (2 s) watches. The bake gets slower, never different.
REDUCED = {"lightmap_tile_pool_size": 32, "tile_passes_in_full_speed_mode": 8}


def owner_pins(own_gpu: dict | None, quality: str | None) -> set:
    """The keys the owner pinned for this quality (intake "lighting" "gpu": flat keys + its "quality" sub-table)."""
    own = own_gpu or {}
    per_q = ((own.get("quality") or {}).get(quality) or {}) if quality else {}
    return (set(own) - {"quality"}) | set(per_q)


def apply_reduced(cfg: dict, overrides: dict, own_gpu: dict | None = None, quality: str | None = None) -> list[str]:
    """Apply the preflight's REDUCED overrides to cfg as CEILINGS, and say where that overrode an owner pin. Both keys
    are memory / frame-length bounds (smaller = safer), so a value already at or below the reduction (a profile's, or
    the owner's) is kept, never raised. An owner pin ABOVE it is lowered: the preflight wins, because the alternative it
    is avoiding is a bake that runs out of video memory (a crash, or the CPU fallback); the returned notes say so, one
    per overridden pin, and every caller prints them. The panel's GPU settings never write these two keys (they are
    machine bounds, not quality), so a conflict only comes from a hand-written intake key."""
    pins = owner_pins(own_gpu, quality)
    notes = []
    for key, value in overrides.items():
        cur = cfg.get(key)
        if isinstance(cur, (int, float)) and not isinstance(cur, bool) and cur <= value:
            continue
        if key in pins:
            notes.append(f"your pin {key} {cur} lowered to {value} by the size preflight (it does not fit this card)")
        cfg[key] = value
    return notes


def _lod_tri_factor(lods) -> float:
    n = max(1, int(lods or 1))
    return sum(LOD_TRIANGLE_SHARE ** i for i in range(n))


def _lod_texels(res: int, lods) -> int:
    """Texels of one component's lightmaps over its LODs (StaticMesh.cpp: LOD i is res / 2^i, at least 32)."""
    if res <= 0:
        return 0
    n = max(1, int(lods or 1))
    return sum((max(res >> i, LIGHTMAP_MIN_SIZE) if i else res) ** 2 for i in range(n))


def vlm_cells(box, cell_cm: float) -> int:
    """Detail cells of the importance volume (VolumetricLightmap.cpp FullGridSize: trunc(2 x extent / cell) + 1 a side)."""
    if not box or not cell_cm:
        return 0
    (x0, y0, z0), (x1, y1, z1) = box
    n = 1
    for a, b in ((x0, x1), (y0, y1), (z0, z1)):
        n *= int(abs(b - a) / cell_cm) + 1
    return n


def scene_numbers(components: list[dict], meshes: dict, importance_boxes: list | None, cell_cm: float | None,
                  map_name: str = "") -> dict:
    """The preflight's inputs from component and mesh facts (bake_rules' CompFacts / MeshFacts shape: instances, mobility,
    lightmap_type, instanced, res, mesh_key, bounds; meshes: key -> {num_tris, lods}). Movable components are not in GPU
    Lightmass' scene (it registers static-lighting components only)."""
    comps = [c for c in components if (c.get("mobility") or "static") != "movable" and c.get("mesh_key")]
    lit = [c for c in comps if c.get("instanced") or c.get("lightmap_type") != "volumetric"]
    keys = {c["mesh_key"] for c in comps}
    tris = 0
    for k in keys:
        m = meshes.get(k) or {}
        tris += int(m.get("num_tris") or 0) * _lod_tri_factor(m.get("lods"))
    texels = sum(int(c.get("instances") or 1) * _lod_texels(int(c.get("res") or 0), (meshes.get(c["mesh_key"]) or {})
                                                                .get("lods")) for c in lit)
    box = None
    for b in importance_boxes or []:
        (a0, a1) = b
        box = (list(a0), list(a1)) if box is None else ([min(box[0][i], a0[i]) for i in range(3)],
                                                       [max(box[1][i], a1[i]) for i in range(3)])
    if box is None:          # no importance volume: the engine bounds the scene's geometry (Scene.cpp GatherImportanceVolumes)
        for c in comps:
            if c.get("bounds"):
                o, e = c["bounds"][:3], c["bounds"][3:]
                lo, hi = [o[i] - e[i] for i in range(3)], [o[i] + e[i] for i in range(3)]
                box = (lo, hi) if box is None else ([min(box[0][i], lo[i]) for i in range(3)],
                                                    [max(box[1][i], hi[i]) for i in range(3)])
    cell = float(cell_cm or 0) or None
    return {"map": map_name, "components": len(comps), "lightmapped_components": len(lit),
            "instances": sum(int(c.get("instances") or 1) for c in comps), "unique_meshes": len(keys),
            "unique_triangles": int(tris), "lightmap_texels": int(texels), "importance_box": box,
            "vlm_cell_cm": cell, "vlm_cells": vlm_cells(box, cell) if cell else 0}


def scene_from_facts(facts: dict) -> dict:
    """scene_numbers from a bake_rules facts JSON (facts_to_json / Tests/fixtures/bake_facts_*.json)."""
    cell = ((facts.get("world_facts") or {}).get("lightmass") or {}).get("volumetric_lightmap_detail_cell_size")
    return scene_numbers(facts.get("components") or [], facts.get("meshes") or {},
                         facts.get("importance_volume_bounds"), cell or 200.0, facts.get("world", ""))


def estimate(scene: dict, cfg: dict, total_mb: int, in_session: bool = False) -> dict:
    """Peak video memory of a GPU Lightmass Full Bake of `scene` with settings `cfg`, in MB, term by term, from the
    model above. in_session: measured from inside the editor that bakes (its own use is already in nvidia-smi's
    "used", so EDITOR_BASELINE_MB is left out). The BLAS term stays in either way: the editor builds a mesh's ray-tracing
    geometry only when it is drawn, GPU Lightmass builds them all (ProcessBuildRequests(bBuildAll))."""
    mb = 2 ** 20
    pool = int(cfg.get("lightmap_tile_pool_size") or 55)
    cells = int(scene.get("vlm_cells") or 0)
    bricks = int(cells / 64 * (1 + 1 / 64 + 1 / 4096) * VLM_REFINED_SHARE)
    terms = {
        "editor": 0.0 if in_session else float(EDITOR_BASELINE_MB),
        "ray_tracing_blas": scene.get("unique_triangles", 0) * RT_BYTES_PER_TRIANGLE / mb,
        "ray_tracing_instances": scene.get("instances", 0) * RT_BYTES_PER_INSTANCE / mb,
        "tile_pool": pool * pool * TILE_POOL_MB_PER_TILE,
        "scratch": SCRATCH_MB,
        "irradiance_cache": IRRADIANCE_CACHE_MB * IRRADIANCE_CACHE_COPIES,
        "volumetric_lightmap": (bricks * VLM_BYTES_PER_BRICK + cells / 64 * 4 * 2) / mb + VLM_ACCUMULATION_MB,
        "applied_lightmaps": scene.get("lightmap_texels", 0) * APPLY_BYTES_PER_TEXEL / mb,
    }
    headroom = max(HEADROOM_MB, HEADROOM_SHARE * total_mb)
    return {"need_mb": round(sum(terms.values()) + headroom), "headroom_mb": round(headroom),
            "terms_mb": {k: round(v, 1) for k, v in terms.items()}, "vlm_bricks": bricks, "tile_pool": pool,
            "in_session": in_session}


def plan(scene: dict | None, cfg: dict, gpu: dict | None, in_session: bool = False) -> dict:
    """The preflight decision, in the owner's order: fits -> "gpu"; fits with REDUCED (same quality, slower) ->
    "reduced"; else "cpu". No scene numbers yet (a first GPU bake of this map) -> "unknown": the bake session runs the
    same check from the live map before it launches. Returns {verdict, reason, overrides, estimate, free_mb}."""
    if gpu is None:
        return {"verdict": "unknown", "reason": "no NVIDIA card to measure (nvidia-smi)", "overrides": {},
                "estimate": None, "free_mb": None}
    free = gpu["free_mb"]
    if not scene:
        return {"verdict": "unknown", "reason": "no scene numbers for this map yet (the bake session measures them)",
                "overrides": {}, "estimate": None, "free_mb": free}
    full = estimate(scene, cfg, gpu["total_mb"], in_session)
    if full["need_mb"] <= free:
        return {"verdict": "gpu", "reason": f"needs ~{full['need_mb']} MB of {free} MB free",
                "overrides": {}, "estimate": full, "free_mb": free}
    red_cfg = dict(cfg)
    apply_reduced(red_cfg, REDUCED)
    red = estimate(scene, red_cfg, gpu["total_mb"], in_session)
    if red["need_mb"] <= free:
        return {"verdict": "reduced", "reason": (f"needs ~{full['need_mb']} MB of {free} MB free; with the tile pool at "
                f"{REDUCED['lightmap_tile_pool_size']} and {REDUCED['tile_passes_in_full_speed_mode']} tile passes a "
                f"tick ~{red['need_mb']} MB (same quality, slower)"), "overrides": dict(REDUCED), "estimate": red,
                "free_mb": free}
    big = max(red["terms_mb"].items(), key=lambda kv: kv[1])
    return {"verdict": "cpu", "reason": (f"too big for this card: ~{red['need_mb']} MB needed even reduced, {free} MB "
            f"free (largest: {big[0]} ~{big[1]:.0f} MB)"), "overrides": dict(REDUCED), "estimate": red, "free_mb": free}


def scene_file(project_dir: str) -> str:
    """The last measured scene numbers (written by the bake session, read by the next preflight)."""
    return os.path.join(project_dir, "WebShip", "reports", "gpu_scene.json")


def write_json(path: str, data) -> None:
    """UTF-8, no BOM (PowerShell 5.1's Set-Content -Encoding UTF8 writes one and breaks other readers)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, default=str)
        f.write("\n")
    os.replace(tmp, path)


def preflight(project_dir: str, quality: str, map_path: str, run=None) -> dict:
    """tm-step's check before it opens the bake editor: plan() on the map's last measured numbers (gpu_scene.json, only
    when it is this map) against the card's free memory now. Returns plan() + "settings": for_project(quality) with the
    plan's overrides applied (what WEBSHIP_GPU_SETTINGS carries to the session)."""
    pgpu, own = project_layers(project_dir)
    cfg = resolve(quality, pgpu, own)
    scene = _read_json(scene_file(project_dir))
    if scene.get("map") != map_path:
        scene = None
    p = plan(scene, cfg, bake_gpu(query_gpus(run)))
    notes = apply_reduced(cfg, p["overrides"], own, quality) if p["verdict"] in ("reduced", "cpu") else []
    if notes:                                     # tm-step prints the reason: an overridden owner pin is never silent
        p["reason"] += "; " + "; ".join(notes)
    p["pin_notes"] = notes
    p["settings"] = cfg
    return p


# ------------------------------------------------------------------------------------------------ the runtime fallback
# What a failed GPU bake session left in its log, so tm-step can say why it falls back to CPU (and the owner can tell a
# too-big scene from a driver reset). Strings from the 5.9 source: D3D12Util.cpp TerminateOnOutOfMemory ("Out of video
# memory trying to allocate a rendering resource", Fatal) and DumpActiveBreadcrumbs ("GPU crash detected" with the
# DXGI_ERROR_DEVICE_* reason); a GPU Lightmass crash is a plain "Fatal error" / access violation; the runner's own
# lines (Tools/editor/tm_bake_gpu.py) are WEBSHIP_GPU_BAKE FAIL / TOOBIG. First match wins, in this order.
FAILURE_PATTERNS = [
    ("toobig", ("WEBSHIP_GPU_BAKE TOOBIG",)),
    ("out_of_memory", ("Out of video memory", "E_OUTOFMEMORY", "TerminateOnOutOfMemory")),
    ("device_lost", ("GPU crash detected", "DXGI_ERROR_DEVICE_REMOVED", "DXGI_ERROR_DEVICE_HUNG",
                     "DXGI_ERROR_DEVICE_RESET", "D3D Device Removed")),
    ("crash", ("Fatal error:", "EXCEPTION_ACCESS_VIOLATION", "=== Critical error: ===", "Unhandled Exception")),
    ("runner", ("WEBSHIP_GPU_BAKE FAIL",)),
]


def classify_failure(log_text: str, timed_out: bool = False) -> tuple[str, str]:
    """(class, reason) of a GPU bake session that did not pass. Classes: toobig, out_of_memory, device_lost, crash,
    runner (the runner's own FAIL: stall, timeout, an exception), timeout (tm-step stopped a hung editor), no_saved
    (the editor ended without a SAVED line and without any of the above)."""
    lines = (log_text or "").splitlines()
    for cls, pats in FAILURE_PATTERNS:
        for line in lines:
            if any(p in line for p in pats):
                msg = line.split("]", 2)[-1].strip() if line.startswith("[") else line.strip()
                return cls, msg[:300]
    if timed_out:
        return "timeout", "the editor did not exit in time and was stopped"
    return "no_saved", "the editor ended without WEBSHIP_GPU_BAKE SAVED (no error line in the log)"


def record_backend(project_dir: str, step: str, rec: dict) -> dict:
    """intake.json "bake_backend" "<step>" = rec + "at": which backend produced the lightmaps of the last bake / testbake
    / bakelayers run, what was requested and why (bakereport copies the "bake" one into bake_last)."""
    path = os.path.join(project_dir, "WebShip", "intake.json")
    data = _read_json(path)
    rec = dict(rec)
    rec["at"] = __import__("time").strftime("%Y-%m-%d %H:%M")
    data.setdefault("bake_backend", {})[step] = rec
    write_json(path, data)
    return rec


def record_vram(project_dir: str, rec: dict) -> str:
    """Append one measured GPU bake (peak nvidia-smi memory.used during the session, the card, the estimate) to
    WebShip/reports/gpu_vram.jsonl: the calibration data for the coefficients above."""
    path = os.path.join(project_dir, "WebShip", "reports", "gpu_vram.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, default=str) + "\n")
    return path


def _kv(args: list[str]) -> dict:
    """k=v command-line pairs (PowerShell 5.1 mangles quotes inside a JSON argument, so tm-step passes these). Numbers
    stay strings unless they parse as int."""
    out = {}
    for a in args:
        k, _s, v = a.partition("=")
        if not k:
            continue
        try:
            out[k] = int(v)
        except ValueError:
            out[k] = v
    return out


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


def scene_from_world(world) -> dict:
    """scene_numbers of the loaded map, read the cheap way (no DynamicMesh copy: triangles and LOD counts from the
    static mesh, resolution as bake_rules.comp_facts reads it). Runs in the bake session before launch()."""
    import unreal
    comps, meshes = [], {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m:
                continue
            key = m.get_path_name()
            if key not in meshes:
                try:
                    meshes[key] = {"num_tris": m.get_num_triangles(0), "lods": m.get_num_lods()}
                except Exception:  # noqa: BLE001 - a mesh without render data counts as nothing, not an error
                    meshes[key] = {"num_tris": 0, "lods": 1}
            mob = c.get_editor_property("mobility")
            override = bool(c.get_editor_property("override_light_map_res"))
            res = c.get_editor_property("overridden_light_map_res") if override else m.get_editor_property("light_map_resolution")
            inst = isinstance(c, unreal.InstancedStaticMeshComponent)
            origin, extent, _r = unreal.SystemLibrary.get_component_bounds(c)
            comps.append({"mesh_key": key, "instanced": inst, "instances": c.get_instance_count() if inst else 1,
                          "mobility": "movable" if mob == unreal.ComponentMobility.MOVABLE else "static",
                          "lightmap_type": "volumetric" if c.get_editor_property("lightmap_type") ==
                          unreal.LightmapType.FORCE_VOLUMETRIC else "default", "res": int(res),
                          "bounds": [origin.x, origin.y, origin.z, extent.x, extent.y, extent.z]})
    boxes = []
    for v in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.LightmassImportanceVolume):
        o, e = v.get_actor_bounds(False)
        boxes.append(([o.x - e.x, o.y - e.y, o.z - e.z], [o.x + e.x, o.y + e.y, o.z + e.z]))
    cell = None
    try:
        cell = world.get_world_settings().get_editor_property("lightmass_settings").get_editor_property(
            "volumetric_lightmap_detail_cell_size")
    except Exception:  # noqa: BLE001
        pass
    return scene_numbers(comps, meshes, boxes, cell or 200.0, world.get_path_name().split(".")[0])


def _main(argv: list[str]) -> int:
    if argv and argv[0] == "args":
        print("\n".join(EDITOR_ARGS))
        return 0
    if len(argv) >= 3 and argv[0] == "settings":
        print(json.dumps(for_project(os.path.abspath(argv[1]), argv[2])))
        return 0
    if len(argv) >= 2 and argv[0] == "cpuquality":
        print(cpu_quality(argv[1]))
        return 0
    if len(argv) >= 2 and argv[0] == "ensure":
        changed = ensure_project_settings(os.path.abspath(argv[1]))
        print("WEBSHIP_GPU_SETTINGS " + ("changed: " + "; ".join(changed) if changed else "unchanged"))
        return 0
    if len(argv) >= 2 and argv[0] == "stamp":
        print(patch_stamp(os.path.abspath(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "upstream":           # "fixed": use the engine's plugin; "patch": build the copy
        print("fixed" if upstream_fixed(os.path.abspath(argv[1])) else "patch")
        return 0
    if len(argv) >= 3 and argv[0] == "patch":
        print(patch_source(os.path.abspath(argv[1]), os.path.abspath(argv[2])))
        return 0
    if len(argv) >= 2 and argv[0] == "backend":
        print(backend(_read_json(os.path.join(os.path.abspath(argv[1]), "WebShip", "intake.json")).get("lighting")))
        return 0
    if len(argv) >= 4 and argv[0] == "auto":
        print(json.dumps(auto_choice(os.path.abspath(argv[1]), os.path.abspath(argv[2]), os.path.abspath(argv[3]))))
        return 0
    if len(argv) >= 4 and argv[0] == "preflight":
        # two lines: "PREFLIGHT {plan}" for the message and the fallback decision, then the settings JSON alone (the last
        # line: what tm-step hands the session in WEBSHIP_GPU_SETTINGS, never round-tripped through PowerShell's JSON)
        p = preflight(os.path.abspath(argv[1]), argv[2], argv[3])
        settings = p.pop("settings")
        print("PREFLIGHT " + json.dumps(p, default=str))
        print(json.dumps(settings))
        return 0
    if len(argv) >= 2 and argv[0] == "classify":
        try:
            with open(argv[1], encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        cls, why = classify_failure(text, timed_out="timeout" in argv[2:])
        print(f"{cls}: {why}")
        return 0
    if len(argv) >= 3 and argv[0] == "record":
        print(json.dumps(record_backend(os.path.abspath(argv[1]), argv[2], _kv(argv[3:]))))
        return 0
    if len(argv) >= 2 and argv[0] == "vram":
        print(record_vram(os.path.abspath(argv[1]), _kv(argv[2:])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
