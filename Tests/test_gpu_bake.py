"""GPU Lightmass backend (webship/gpu_bake.py, the GPU half of webship/bake_log.py), no Unreal.

    python Tests/test_gpu_bake.py

Fixture: Tests/fixtures/gpu_lightmass_suite1.log: the WEBSHIP_GPU_BAKE and LogGPULightmass lines (plus the lines
bake_log reads around them) of a Production GPU Lightmass bake of a copy of SUITE_1, 2026-12-11, trimmed and with the
private paths replaced.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import bake_log, gpu_bake  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "gpu_lightmass_suite1.log"
PROFILES = ROOT / "Plugins" / "WebShip" / "Templates" / "Profiles"


def test_quality_table():
    q = gpu_bake.QUALITY
    # the four delivery levels, then PathTraced (6c: the reference level, no irradiance cache) after them
    assert list(q) == ["Preview", "Medium", "High", "Production", "PathTraced"], list(q)
    # monotonic: every step up never lowers a sample count
    keys = ("gi_samples", "stationary_light_shadow_samples", "irradiance_cache_quality",
            "volumetric_lightmap_quality_multiplier")
    for a, b in zip(list(q)[:-1], list(q)[1:]):
        for k in keys:
            assert q[a][k] <= q[b][k], (a, b, k)
    # High = Epic's own defaults (UGPULightmassSettings, 5.9)
    assert q["High"] == {"gi_samples": 512, "stationary_light_shadow_samples": 128, "irradiance_cache_quality": 128,
                         "volumetric_lightmap_quality_multiplier": 4}, q["High"]
    # the engine clamps GI and shadow samples to >= 32
    assert all(v["gi_samples"] >= 32 and v["stationary_light_shadow_samples"] >= 32 for v in q.values())


def test_resolve_layers():
    r = gpu_bake.resolve("Production")
    assert r["gi_samples"] == gpu_bake.QUALITY["Production"]["gi_samples"] and r["quality"] == "Production"
    assert r["denoising_options"] == "ON_COMPLETION" and r["denoiser"] == "INTEL_OIDN", r
    assert r["compress_lightmaps"] is None and r["mode"] == "FULL_BAKE"          # None = the world's value
    assert r["volumetric_lightmap_detail_cell_size"] is None          # = the world's Lightmass value
    # profile, then the owner: an owner value pins; a per-quality sub-table beats the flat keys of its layer
    prof = {"use_irradiance_caching": False, "gi_samples": 300, "quality": {"Production": {"gi_samples": 2048}}}
    own = {"quality": {"Preview": {"gi_samples": 99}}, "irradiance_cache_spacing": 16}
    r = gpu_bake.resolve("Production", prof, own)
    assert r["gi_samples"] == 2048 and r["use_irradiance_caching"] is False and r["irradiance_cache_spacing"] == 16, r
    r = gpu_bake.resolve("Preview", prof, own)
    assert r["gi_samples"] == 99, r                                     # owner Preview pin over the profile's flat 300
    r = gpu_bake.resolve("Medium", prof, {"gi_samples": 10})
    assert r["gi_samples"] == 32, r                                     # clamped like the engine


def test_resolve_rejects():
    for bad in (lambda: gpu_bake.resolve("Ultra"),
                lambda: gpu_bake.resolve("Preview", {"gi_sample": 64}),
                lambda: gpu_bake.resolve("Preview", None, {"quality": {"Preview": {"bounces": 3}}})):
        try:
            bad()
            raise AssertionError("no error")
        except ValueError:
            pass


def test_backend_key():
    # absent = "auto" (GPU first, 2026-12-12); "cpu" / "gpu" force one; a typo raises
    assert gpu_bake.backend(None) == "auto" and gpu_bake.backend({}) == "auto"
    assert gpu_bake.backend({"backend": "GPU"}) == "gpu" and gpu_bake.backend({"backend": "cpu"}) == "cpu"
    assert gpu_bake.backend({"backend": "Auto"}) == "auto"
    try:
        gpu_bake.backend({"backend": "gpu-lightmass"})
        raise AssertionError("no error")
    except ValueError:
        pass


def test_profiles_gpu_keys():
    # interiors cache irradiance, exteriors do not (Epic's guidance); every profile key must resolve
    for name in ("interior", "product", "exterior", "large_site"):
        g = json.loads((PROFILES / f"{name}.json").read_text(encoding="utf-8"))["bake"]["gpu"]
        r = gpu_bake.resolve("Production", g)
        assert r["use_irradiance_caching"] is (name in ("interior", "product")), (name, r["use_irradiance_caching"])


def test_for_project():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "WebShip"))
        with open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8-sig") as f:   # a BOM, as PS 5.1 writes
            json.dump({"profile": "exterior", "lighting": {"backend": "gpu", "gpu": {"gi_samples": 700}}}, f)
        r = gpu_bake.for_project(d, "Medium")
        assert r["gi_samples"] == 700 and r["use_irradiance_caching"] is False, r


def test_editor_args():
    a = gpu_bake.EDITOR_ARGS
    assert "-dx12" in a and "-sm6" in a and "-EnablePlugins=GPULightmass" in a, a
    assert any("r.RayTracing=True" in x for x in a) and any("r.SkinCache.CompileShaders=True" in x for x in a), a


# ------------------------------------------------------------------------------------------------ the engine fix
def _engine_like_texts(crlf=False):
    """The three snippets PATCHES edits, inside some surrounding text, as the 5.9 plugin has them."""
    texts = {}
    for rel, old, _new in gpu_bake.PATCHES:
        texts[rel] = texts.get(rel, "// header\n") + "\n// before\n" + old + "// after\n"
    if crlf:
        texts = {k: v.replace("\n", "\r\n") for k, v in texts.items()}
    return texts


def test_patches_apply_lf_and_crlf():
    for crlf in (False, True):
        out = gpu_bake.apply_patches(_engine_like_texts(crlf))
        cpp = out["Source/GPULightmass/Private/LightmapRenderer.cpp"]
        h = out["Source/GPULightmass/Private/Scene/Scene.h"]
        assert "TArray<TUniquePtr<FSceneViewFamily>> ReferenceViewFamilies;" in h
        assert "FSceneViewFamily& ViewFamily = *ReferenceViewFamilies.Last();" in cpp
        assert "ReferenceViewFamilies.Empty();" in cpp
        # the dangling local is gone, and line endings were kept
        assert "\tFSceneViewFamily ViewFamily(" not in cpp
        assert (("\r\n" in cpp) and ("\n" not in cpp.replace("\r\n", ""))) if crlf else ("\r\n" not in cpp)


def test_patches_refuse_a_changed_engine():
    t = _engine_like_texts()
    rel = "Source/GPULightmass/Private/Scene/Scene.h"
    for bad in (t[rel].replace("ReferenceView;", "RefView;"), t[rel] + t[rel]):    # text gone / text twice
        try:
            gpu_bake.apply_patches({**t, rel: bad})
            raise AssertionError("no error")
        except ValueError as e:
            assert "occurs" in str(e), e


def test_patches_match_the_installed_engine():
    # the real 5.9 plugin source, when this machine has it (skipped otherwise): every edit finds its text once
    eng = Path(r"C:\Program Files\Epic Games\UE_5.9\Engine\Plugins\Experimental\GPULightmass")
    if not eng.is_dir():
        print("  (skipped: no UE 5.9 install)")
        return
    if gpu_bake.upstream_fixed(str(eng.parents[2])):
        # the 5.9 hotfix (CL 61469031) carries Epic's own fix: the patch text is gone and nothing is built
        print("  (engine has the upstream fix: no patch)")
        return
    texts = {rel: (eng / rel).read_text(encoding="utf-8-sig") for rel in {r for r, _o, _n in gpu_bake.PATCHES}}
    gpu_bake.apply_patches(texts)


def test_upstream_fix_detected():
    assert not gpu_bake.upstream_fixed_text(_engine_like_texts()["Source/GPULightmass/Private/LightmapRenderer.cpp"])
    # the hotfix's text (LightmapRenderer.cpp, 5.9 CL 61469031), trimmed
    assert gpu_bake.upstream_fixed_text("// Keeps ReferenceView->Family alive as long as any copy of ReferenceView.\r\n"
                                        "struct FReferenceViewStorage\r\n{\r\n\tFSceneViewFamily ViewFamily{};\r\n};\r\n")
    with tempfile.TemporaryDirectory() as d:
        assert not gpu_bake.upstream_fixed(d)                             # no plugin: not fixed (the patch route)
        cpp = Path(d, "Plugins", "Experimental", "GPULightmass", *gpu_bake.UPSTREAM_FIX[0].split("/"))
        cpp.parent.mkdir(parents=True)
        cpp.write_text("struct FReferenceViewStorage\n{\n};\n", encoding="utf-8")
        assert gpu_bake.upstream_fixed(d)


# ------------------------------------------------------------------------------------------------ project settings
# A WebShip project's DefaultEngine.ini as tm-intake writes it (SUITE_1's, trimmed), CRLF like the real one.
_INI = ("; webship-managed: written by WebShip when the project was created.\r\n\r\n"
        "[/Script/Engine.RendererSettings]\r\nr.AllowStaticLighting=True\r\nr.DynamicGlobalIlluminationMethod=0\r\n"
        "r.ReflectionMethod=2\r\nr.Nanite.ProjectEnabled=False\r\n\r\n"
        "[/Script/WasmTargetPlatform.WasmTargetSettings]\r\nbTargetDesktopTier=True\r\n")


def test_project_settings_written_once():
    with tempfile.TemporaryDirectory() as d:
        ini = Path(d) / "Config" / "DefaultEngine.ini"
        ini.parent.mkdir()
        ini.write_bytes(_INI.encode("utf-8"))
        changed = gpu_bake.ensure_project_settings(d)
        text = ini.read_bytes().decode("utf-8")
        assert len(changed) == 5, changed
        win = gpu_bake._section(text, gpu_bake.WINDOWS_SECTION)
        ren = gpu_bake._section(text, gpu_bake.RENDERER_SECTION)
        assert win == ["DefaultGraphicsRHI=DefaultGraphicsRHI_DX12", "-D3D12TargetedShaderFormats=PCD3D_SM5",
                       "+D3D12TargetedShaderFormats=PCD3D_SM6"], win
        assert "r.RayTracing=True" in ren and "r.SkinCache.CompileShaders=True" in ren, ren
        # left as the lighting step set them; other sections untouched; CRLF kept
        assert "r.DynamicGlobalIlluminationMethod=0" in ren and "r.ReflectionMethod=2" in ren
        assert gpu_bake._section(text, "/Script/WasmTargetPlatform.WasmTargetSettings") == ["bTargetDesktopTier=True"]
        assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
        # idempotent: a second run changes nothing, byte for byte
        assert gpu_bake.ensure_project_settings(d) == []
        assert ini.read_bytes().decode("utf-8") == text


def test_project_settings_drop_own_sm5():
    with tempfile.TemporaryDirectory() as d:
        ini = Path(d) / "Config" / "DefaultEngine.ini"
        ini.parent.mkdir()
        ini.write_text("[/Script/WindowsTargetPlatform.WindowsTargetSettings]\n+D3D12TargetedShaderFormats=PCD3D_SM5\n"
                       "bEnableDistanceFields=true\n", encoding="utf-8")
        changed = gpu_bake.ensure_project_settings(d)
        win = gpu_bake._section(ini.read_text(encoding="utf-8"), gpu_bake.WINDOWS_SECTION)
        assert "+D3D12TargetedShaderFormats=PCD3D_SM5" not in win and "+D3D12TargetedShaderFormats=PCD3D_SM6" in win, win
        assert "bEnableDistanceFields=true" in win and changed[0].endswith("removed +D3D12TargetedShaderFormats=PCD3D_SM5")


# ------------------------------------------------------------------------------------------------ bake_log, GPU run
def _gpu():
    return bake_log.parse(FIXTURE.read_text(encoding="utf-8"))


def test_gpu_log_summary():
    p = _gpu()
    assert p["bake_found"] and p["backend"] == "gpu" and p["map"] == "SUITE_1", (p["backend"], p["map"])
    assert p["result"] == "success", p["result"]
    assert p["lightmass_seconds"] == 328.7 and "BAKED" in p["how"], (p["lightmass_seconds"], p["how"])
    assert p["gpu"]["total_seconds"] == 5 * 60 + 28 and p["gpu"]["quality"] == "Production"
    assert p["meshes_stored"] == 2672 and p["gpu"]["stats"]["built_data_bytes"] == 242527161
    assert p["gpu"]["settings"]["gi_samples"] == 1024 and p["gpu"]["settings"]["denoiser"] == "INTEL_OIDN"
    assert p["built_package"] == "/Game/Maps/SUITE_1_BuiltData", p["built_package"]
    assert p["volumetric"] == {"bricks": 0}, p["volumetric"]


def test_gpu_log_fields_it_cannot_give():
    p = _gpu()
    # no Swarm tally, no clusters, no texture-memory lines: None, never 0
    for k in ("errors", "warnings", "clusters", "lightmap_texture_mb", "lightmap_textures", "shadowmap_mb"):
        assert p[k] is None, (k, p[k])
    assert p["uv_warnings"] == [] and bake_log.oracle_text(None) == bake_log.ORACLE_NA


def test_gpu_log_atlases():
    a = _gpu()["atlases"]
    assert len(a) == 12 and {x["kind"] for x in a} == {"HQ", "LQ"}, len(a)
    assert all(x["w"] == 1024 and x["h"] == 1024 for x in a)


def test_gpu_log_last_run_wins():
    cpu = (ROOT / "Tests" / "fixtures" / "lightmass_serre.log").read_text(encoding="utf-8")
    gpu = FIXTURE.read_text(encoding="utf-8")
    assert bake_log.parse(cpu + "\n" + gpu)["backend"] == "gpu"
    assert bake_log.parse(gpu + "\n" + cpu)["backend"] == "cpu"
    assert bake_log.run_map(cpu + "\n" + gpu) == "SUITE_1" and bake_log.run_map(gpu + "\n" + cpu) == "Serre_GRP01"


def test_gpu_log_failure():
    text = FIXTURE.read_text(encoding="utf-8").split("WEBSHIP_GPU_BAKE BAKED")[0]
    text += "[2026.12.11-20.01.28:958][536]LogPython: Error: WEBSHIP_GPU_BAKE FAIL stalled at 21 % for 30 min\n"
    p = bake_log.parse(text)
    assert p["result"] == "failure" and p["gpu"]["fail"].startswith("stalled"), (p["result"], p["gpu"]["fail"])


def test_gpu_report_and_intake():
    # bakereport on a GPU run: bake_last in the CPU shape (+ backend), oracle n/a (None), never "0 left"
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "Saved", "Logs"))
        os.makedirs(os.path.join(d, "WebShip"))
        with open(os.path.join(d, "P.uproject"), "w") as f:
            f.write("{}")
        with open(os.path.join(d, "Saved", "Logs", "P.log"), "w", encoding="utf-8") as f:
            f.write(FIXTURE.read_text(encoding="utf-8"))
        with open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8") as f:
            json.dump({"map": "/Game/Maps/SUITE_1", "lighting": {"backend": "gpu"}}, f)
        r = bake_log.report(d)
        data = json.load(open(os.path.join(d, "WebShip", "intake.json"), encoding="utf-8"))
        bl = data["bake_last"]
        assert bl["backend"] == "gpu" and bl["result"] == "success" and bl["meshes"] == 2672, bl
        assert bl["errors"] is None and bl["lightmap_mb"] is None and bl["uv_meshes"] == 0, bl
        assert data["steps"]["bakereport"]["oracle_left"] is None and data["steps"]["bakereport"]["oracle_source"] == "n/a"
        md = open(r["report"], encoding="utf-8").read()
        assert "GPU Lightmass" in md and "n/a" in md and "None" not in md, md[:400]
        assert bl["backend_choice"] is None and "Backend choice: not recorded" in md
        # tm-step's record of the choice: copied when it is this log's backend, ignored when it is another run's
        data["bake_backend"] = {"bake": {"requested": "auto", "chosen": "gpu", "used": "gpu", "reason": "RTX 5090"}}
        json.dump(data, open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8"))
        r = bake_log.report(d)
        bl = json.load(open(os.path.join(d, "WebShip", "intake.json"), encoding="utf-8"))["bake_last"]
        assert bl["backend_choice"]["chosen"] == "gpu", bl
        assert "requested auto, chose GPU (RTX 5090)" in open(r["report"], encoding="utf-8").read()
        data["bake_backend"]["bake"].update(used="cpu", fallback="out_of_memory: Out of video memory")
        json.dump(data, open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8"))
        assert bake_log.report(d)["backend_choice"] is None                  # this log is a GPU run: not that record
        cpu = (ROOT / "Tests" / "fixtures" / "lightmass_serre.log").read_text(encoding="utf-8")
        with open(os.path.join(d, "Saved", "Logs", "P.log"), "w", encoding="utf-8") as f:
            f.write(cpu)
        md = open(bake_log.report(d)["report"], encoding="utf-8").read()
        assert "the GPU bake failed (out_of_memory: Out of video memory), so CPU Lightmass baked it" in md, md[:600]


# ------------------------------------------------------------------------------------------------ the runner's end-of-bake call
def _replay(polls, total_logged, stopped_by_runner=False):
    """The runner's view: polls are get_percentage() readings while is_running(); then the system is gone."""
    return gpu_bake.bake_end(max(polls) if polls else 0, total_logged, stopped_by_runner)


def test_bake_end_on_recorded_sequences():
    # SUITE_1 Production, 2026-12-11: the polls were 0, 6, 14, 21, ... and the system stopped in the tick it hit 100 %
    assert _replay([0, 6, 14, 21, 58, 94, 99], True) == "save"      # 100 % never polled: still a finished bake
    assert _replay([0, 6, 14, 21, 58, 94, 99], False) == "save"     # the log line not flushed yet: 99 is enough
    assert _replay([0, 37, 100], True) == "save"
    assert _replay([0, 12, 40], False) == "fail"                    # stopped at 40, no "Total lighting time"
    assert _replay([0, 12, 40], True) == "save"                     # a stop that logged its time: the proofs decide
    assert _replay([0, 99], True, stopped_by_runner=True) == "fail" # the runner's own stop (stall, timeout)


def test_patch_stamp():
    with tempfile.TemporaryDirectory() as d:
        a = gpu_bake.patch_stamp(d)
        assert a.startswith("patches=") and a.endswith("engine_dll=missing"), a
        dll = Path(d, "Plugins", "Experimental", "GPULightmass", "Binaries", "Win64", "UnrealEditor-GPULightmass.dll")
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"x" * 10)
        b = gpu_bake.patch_stamp(d)
        assert b != a and "engine_dll=10:" in b, b
        assert gpu_bake.patch_stamp(d) == b                              # stable
        saved = list(gpu_bake.PATCHES)
        try:
            gpu_bake.PATCHES[0] = (saved[0][0], saved[0][1], saved[0][2] + "// changed\n")
            assert gpu_bake.patch_stamp(d) != b                          # an edited patch rebuilds
        finally:
            gpu_bake.PATCHES[:] = saved


# ------------------------------------------------------------------------------------------------ backend "auto"
# nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,driver_version --format=csv,noheader,nounits on the
# RTX box (2026-12-12), plus a laptop-style second line and the error text an old driver prints for a bad field
SMI = ("NVIDIA GeForce RTX 5090, 32607, 1564, 30624, 621.24\n"
       "NVIDIA GeForce GTX 1650, 4096, 300, 3796, 621.24\n"
       'Field "compute_cap" is not a valid field to query.\n')


def test_parse_nvidia_smi():
    g = gpu_bake.parse_nvidia_smi(SMI)
    assert len(g) == 2 and g[0] == {"name": "NVIDIA GeForce RTX 5090", "total_mb": 32607, "used_mb": 1564,
                                    "free_mb": 30624, "driver": "621.24"}, g
    assert gpu_bake.bake_gpu(g)["name"].endswith("5090")             # the RTX card, not the GTX
    assert gpu_bake.bake_gpu(g[1:]) is None and gpu_bake.bake_gpu([]) is None
    assert gpu_bake.query_gpus(lambda argv: SMI)[0]["total_mb"] == 32607
    def boom(argv):
        raise OSError("no nvidia-smi")
    assert gpu_bake.query_gpus(boom) == []                           # no NVIDIA driver: no card, not an error


def test_decide_auto():
    rtx = gpu_bake.parse_nvidia_smi(SMI)[0]
    assert gpu_bake.decide_auto(rtx, True, True, False)[0] == "gpu"          # built: no MSVC needed
    b, why = gpu_bake.decide_auto(rtx, True, False, True)
    assert b == "gpu" and "to build" in why, why
    for args, word in (((None, True, True, True), "RTX"),
                       (({**rtx, "total_mb": 6144}, True, True, True), "video memory"),
                       ((rtx, False, True, True), "GPULightmass plugin"),
                       ((rtx, True, False, False), "MSVC")):
        b, why = gpu_bake.decide_auto(*args)
        assert b == "cpu" and word in why, (args, why)
    # the engine's own plugin is fixed: GPU with no build and no MSVC; the card checks still apply
    b, why = gpu_bake.decide_auto(rtx, True, False, False, upstream=True)
    assert b == "gpu" and "fixed upstream" in why, why
    assert gpu_bake.decide_auto(None, True, False, False, upstream=True)[0] == "cpu"


def test_auto_choice_and_build_stamp():
    with tempfile.TemporaryDirectory() as d:
        proj, eng, ws = (os.path.join(d, x) for x in ("P", "E", "W"))
        os.makedirs(os.path.join(proj, "WebShip"))
        plug = os.path.join(eng, "Plugins", "Experimental", "GPULightmass")
        os.makedirs(plug)
        open(os.path.join(plug, "GPULightmass.uplugin"), "w").close()
        intake = os.path.join(proj, "WebShip", "intake.json")
        json.dump({"lighting": {}}, open(intake, "w", encoding="utf-8"))
        smi_only = lambda argv: SMI if argv[0] == "nvidia-smi" else ""          # vswhere finds nothing
        r = gpu_bake.auto_choice(proj, eng, ws, smi_only)
        assert r["requested"] == "auto" and r["backend"] == "cpu" and "MSVC" in r["reason"], r
        # the fixed build with this engine's stamp: GPU without MSVC
        pkg = gpu_bake.fixed_build_dir(ws)
        os.makedirs(os.path.join(pkg, "Binaries", "Win64"))
        open(os.path.join(pkg, "Binaries", "Win64", "UnrealEditor-GPULightmass.dll"), "w").close()
        with open(os.path.join(pkg, gpu_bake.PATCH_MARK), "w", encoding="ascii") as f:
            f.write(gpu_bake.patch_stamp(eng) + "\r\n")                          # Set-Content adds a CRLF
        assert gpu_bake.fixed_build_ready(ws, eng)
        r = gpu_bake.auto_choice(proj, eng, ws, smi_only)
        assert r["backend"] == "gpu" and r["gpu"]["total_mb"] == 32607, r
        with open(os.path.join(pkg, gpu_bake.PATCH_MARK), "w") as f:
            f.write("patches=old engine_dll=missing")
        assert not gpu_bake.fixed_build_ready(ws, eng)                           # stale stamp = a rebuild
        # forced values pass through with their own reason, on any machine
        json.dump({"lighting": {"backend": "cpu"}}, open(intake, "w", encoding="utf-8"))
        r = gpu_bake.auto_choice(proj, eng, ws, lambda argv: "")
        assert (r["requested"], r["backend"]) == ("cpu", "cpu") and "forced" in r["reason"], r
        json.dump({"lighting": {"backend": "gpu"}}, open(intake, "w", encoding="utf-8"))
        assert gpu_bake.auto_choice(proj, eng, ws, lambda argv: "")["backend"] == "gpu"
        # an engine with Epic's fix: auto picks GPU with a stale build stamp and no MSVC
        json.dump({"lighting": {}}, open(intake, "w", encoding="utf-8"))
        cpp = os.path.join(plug, *gpu_bake.UPSTREAM_FIX[0].split("/"))
        os.makedirs(os.path.dirname(cpp))
        with open(cpp, "w", encoding="utf-8") as f:
            f.write("struct FReferenceViewStorage {};\n")
        r = gpu_bake.auto_choice(proj, eng, ws, smi_only)
        assert r["backend"] == "gpu" and "fixed upstream" in r["reason"], r


# ------------------------------------------------------------------------------------------------ the size preflight
RTX5090 = {"name": "NVIDIA GeForce RTX 5090", "total_mb": 32607, "used_mb": 1564, "free_mb": 30624}


def _facts(name):
    return json.loads((ROOT / "Tests" / "fixtures" / f"bake_facts_{name}.json").read_text(encoding="utf-8"))


def test_scene_numbers_from_recorded_levels():
    mini = gpu_bake.scene_from_facts(_facts("mini"))
    assert mini["instances"] == 1023 and mini["unique_meshes"] == 19 and mini["vlm_cells"] == 576, mini
    serre = gpu_bake.scene_from_facts(_facts("serre"))
    # Serre_GRP01 after its audit: the five grass HISMs are movable (not in GPU Lightmass' scene), 100 cm cells
    assert serre["components"] == 945 and serre["instances"] == 945 and serre["vlm_cell_cm"] == 100.0, serre
    assert serre["unique_triangles"] > 10_000_000 and serre["lightmap_texels"] == 3589120, serre
    # a lower LOD's lightmap is half a side, never under 32 (StaticMesh.cpp)
    assert gpu_bake._lod_texels(256, 3) == 256 ** 2 + 128 ** 2 + 64 ** 2 and gpu_bake._lod_texels(64, 3) == 64 ** 2 + 2 * 32 ** 2
    # no importance volume: the components' bounds (the engine's automatic volume)
    s = gpu_bake.scene_numbers([{"mesh_key": "m", "bounds": [0, 0, 0, 100, 100, 100], "res": 64}], {"m": {"num_tris": 12}},
                               None, 100)
    assert s["importance_box"] == ([-100, -100, -100], [100, 100, 100]) and s["vlm_cells"] == 27, s


def test_estimate_terms():
    cfg = gpu_bake.resolve("Production")
    e = gpu_bake.estimate(gpu_bake.scene_from_facts(_facts("mini")), cfg, RTX5090["total_mb"])
    t = e["terms_mb"]
    # the logged allocations reproduce: tile pool 1095.94 MB at 55, irradiance cache 576 MB (x2 while it is rebuilt)
    assert t["tile_pool"] == 1095.9 and t["irradiance_cache"] == 1152.0 and t["editor"] == gpu_bake.EDITOR_BASELINE_MB, t
    # in session the editor is already in nvidia-smi's "used"
    assert gpu_bake.estimate(gpu_bake.scene_from_facts(_facts("mini")), cfg, 32607, True)["terms_mb"]["editor"] == 0
    # the reduced pool: 32^2 tiles
    r = gpu_bake.estimate(gpu_bake.scene_from_facts(_facts("mini")), {**cfg, **gpu_bake.REDUCED}, 32607)
    assert abs(r["terms_mb"]["tile_pool"] - 32 * 32 * gpu_bake.TILE_POOL_MB_PER_TILE) < 0.1, r
    assert e["need_mb"] - r["need_mb"] > 700


# a scene too big for 32 GB: 120 M unique triangles, 2 M instances, a 1 km x 1 km x 100 m importance volume at 50 cm
BIG = gpu_bake.scene_numbers([{"mesh_key": f"m{i}", "instances": 1000, "instanced": True, "res": 4} for i in range(2000)],
                             {f"m{i}": {"num_tris": 60000, "lods": 1} for i in range(2000)},
                             [([0, 0, 0], [100000, 100000, 10000])], 50, "/Game/Maps/Big")


def test_plan_verdicts():
    cfg = gpu_bake.resolve("Production")
    p = gpu_bake.plan(gpu_bake.scene_from_facts(_facts("serre")), cfg, RTX5090)
    assert p["verdict"] == "gpu" and not p["overrides"], p
    p = gpu_bake.plan(BIG, cfg, RTX5090)
    assert p["verdict"] == "cpu" and "too big" in p["reason"] and "volumetric_lightmap" in p["reason"], p["reason"]
    # just over: the reduced settings fit -> same quality, slower
    full = gpu_bake.estimate(gpu_bake.scene_from_facts(_facts("serre")), cfg, 32607)["need_mb"]
    tight = {**RTX5090, "free_mb": full - 200}
    p = gpu_bake.plan(gpu_bake.scene_from_facts(_facts("serre")), cfg, tight)
    assert p["verdict"] == "reduced" and p["overrides"] == gpu_bake.REDUCED, p
    # nothing to measure
    assert gpu_bake.plan(None, cfg, RTX5090)["verdict"] == "unknown"
    assert gpu_bake.plan(BIG, cfg, None)["verdict"] == "unknown"
    # the reduced keys are ordinary settings (an owner can pin them in intake "lighting" "gpu")
    assert gpu_bake.resolve("Preview", None, dict(gpu_bake.REDUCED))["lightmap_tile_pool_size"] == 32


def test_preflight_reads_the_last_scene_of_this_map():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "WebShip"))
        json.dump({"profile": "interior"}, open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8"))
        smi = lambda argv: "NVIDIA GeForce RTX 5090, 32607, 1564, 30624, 621.24\n"
        p = gpu_bake.preflight(d, "Production", "/Game/Maps/Big", smi)
        assert p["verdict"] == "unknown" and p["settings"]["lightmap_tile_pool_size"] == 55, p
        gpu_bake.write_json(gpu_bake.scene_file(d), BIG)
        p = gpu_bake.preflight(d, "Production", "/Game/Maps/Big", smi)
        assert p["verdict"] == "cpu" and p["settings"]["lightmap_tile_pool_size"] == 32, p["verdict"]
        assert gpu_bake.preflight(d, "Production", "/Game/Maps/Other", smi)["verdict"] == "unknown"   # another map
        assert open(gpu_bake.scene_file(d), "rb").read(3) != b"\xef\xbb\xbf"                         # no BOM


# ------------------------------------------------------------------------------------------------ the runtime fallback
def test_classify_failure():
    pre = "[2026.12.12-10.00.00:000][  1]"
    cases = [
        ("LogD3D12RHI: Error: Out of video memory trying to allocate a rendering resource", "out_of_memory"),
        ("LogD3D12RHI: Error: GPU crash detected:\r\n\t- Device 0 Removed: DXGI_ERROR_DEVICE_HUNG", "device_lost"),
        ("LogWindows: Error: Fatal error: [File:Unknown] [Line: 0]", "crash"),
        ("LogPython: Error: WEBSHIP_GPU_BAKE FAIL stalled at 21 % for 30 min", "runner"),
        ("LogPython: Error: WEBSHIP_GPU_BAKE TOOBIG too big for this card", "toobig"),
    ]
    for line, cls in cases:
        got, why = gpu_bake.classify_failure("LogInit: ok\n" + pre + line + "\n")
        assert got == cls and why.startswith("Log"), (line, got, why)
    # the order: an out-of-memory that then crashed the editor is an out-of-memory
    oom_then_crash = pre + "LogWindows: Error: Fatal error: x\n" + pre + "LogD3D12RHI: Fatal: Out of video memory trying\n"
    assert gpu_bake.classify_failure(oom_then_crash)[0] == "out_of_memory"
    assert gpu_bake.classify_failure("LogInit: ok\n", timed_out=True)[0] == "timeout"
    assert gpu_bake.classify_failure("")[0] == "no_saved"


def test_records():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "WebShip"))
        with open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8-sig") as f:   # PS 5.1 wrote a BOM
            json.dump({"map": "/Game/Maps/X"}, f)
        rec = gpu_bake.record_backend(d, "bake", gpu_bake._kv(["requested=auto", "chosen=gpu", "used=cpu",
                                                               "fallback=out_of_memory: Out of video memory", "x"]))
        raw = open(os.path.join(d, "WebShip", "intake.json"), "rb").read()
        data = json.loads(raw.decode("utf-8"))                                           # strict: no BOM written back
        assert data["map"] == "/Game/Maps/X" and data["bake_backend"]["bake"]["used"] == "cpu" and rec["at"], data
        assert data["bake_backend"]["bake"]["fallback"].startswith("out_of_memory")
        for peak in (12000, 13000):
            path = gpu_bake.record_vram(d, gpu_bake._kv(["map=/Game/Maps/X", f"peak_mb={peak}"]))
        rows = [json.loads(x) for x in open(path, encoding="utf-8")]
        assert [r["peak_mb"] for r in rows] == [12000, 13000], rows



def test_path_traced_level():
    """6c: GPU Lightmass without the irradiance cache, 4096 GI samples, guiding OFF (on + no cache = black lightmaps in
    5.9); CPU builds it at Production."""
    r = gpu_bake.resolve("PathTraced")
    assert r["use_irradiance_caching"] is False and r["gi_samples"] == 4096, r
    assert r["stationary_light_shadow_samples"] == 1024 and r["use_first_bounce_ray_guiding"] is False, r
    assert r["denoising_options"] == "ON_COMPLETION" and r["quality"] == "PathTraced", r
    # the owner's per-quality pins reach it like any level (the A/B runs: guiding on, denoiser off)
    own = {"quality": {"PathTraced": {"use_first_bounce_ray_guiding": True}}, "denoising_options": "NONE"}
    r = gpu_bake.resolve("PathTraced", None, own)
    assert r["use_first_bounce_ray_guiding"] is True and r["denoising_options"] == "NONE", r
    assert gpu_bake.resolve("Production")["use_irradiance_caching"] is True     # the other levels keep the cache
    assert gpu_bake.cpu_quality("PathTraced") == "Production" and gpu_bake.cpu_quality("Medium") == "Medium"

if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
