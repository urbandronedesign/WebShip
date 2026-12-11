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
    assert list(q) == ["Preview", "Medium", "High", "Production"], list(q)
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
    assert gpu_bake.backend(None) == "cpu" and gpu_bake.backend({}) == "cpu"
    assert gpu_bake.backend({"backend": "GPU"}) == "gpu"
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
    texts = {rel: (eng / rel).read_text(encoding="utf-8-sig") for rel in {r for r, _o, _n in gpu_bake.PATCHES}}
    gpu_bake.apply_patches(texts)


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
