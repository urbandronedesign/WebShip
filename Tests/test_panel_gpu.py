"""The Bake card's GPU Lightmass settings (webship/panel_gpu.py), no Unreal: what each quality shows, the pin rules
(flat for choices, per quality for sample counts, the quality's own value never pins), the engine's ranges, Reset, the
denoiser enum mapping, and that every result goes back through gpu_bake.resolve without an unknown key. Also the
preflight's REDUCED overrides against owner pins (gpu_bake.apply_reduced). Run with the engine's python.exe:

    python Tests/test_panel_gpu.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import gpu_bake, panel_gpu  # noqa: E402

PROFILES = ROOT / "Plugins" / "WebShip" / "Templates" / "Profiles"


def shown(quality, prof=None, own=None):
    return {r["name"]: r for r in panel_gpu.rows(quality, prof, own)}


def texts(quality, prof=None, own=None):
    return {n: r["text"] for n, r in shown(quality, prof, own).items()}


def test_defaults_per_quality():
    for q, table in gpu_bake.QUALITY.items():
        r = shown(q)
        assert r["GiSamples"]["text"] == str(table["gi_samples"]), (q, r["GiSamples"])
        assert r["ShadowSamples"]["text"] == str(table["stationary_light_shadow_samples"])
        assert r["IrrQuality"]["text"] == str(table["irradiance_cache_quality"])
        assert r["VlmQuality"]["text"] == str(table["volumetric_lightmap_quality_multiplier"])
        traced = q == "PathTraced"                         # 6c: no irradiance cache (guiding stays off)
        assert r["IrrCache"]["text"] == ("Off" if traced else "On"), (q, r["IrrCache"])
        assert r["RayGuiding"]["text"] == "Off" and r["LeakPrevent"]["text"] == "Off"
        assert r["Denoiser"]["text"] == "Intel OIDN" and r["Compress"]["text"] == "Auto"
        assert r["VlmCell"]["text"] == "" and r["VlmCell"]["placeholder"] == "world's"
        assert r["IrrSpacing"]["text"] == "32" and r["IrrCorner"]["text"] == "1"
        assert not any(x["pinned"] for x in r.values()), q
    # the exterior profile turns the cache off: shown, but not an owner pin
    prof = json.loads((PROFILES / "exterior.json").read_text(encoding="utf-8"))["bake"]["gpu"]
    r = shown("High", prof)
    assert r["IrrCache"]["text"] == "Off" and r["IrrCache"]["pinned"] is None


def test_unchanged_card_writes_nothing():
    for q in gpu_bake.QUALITY:
        assert panel_gpu.edits(texts(q), q, None, None) == {}, q
    # an existing pin survives an untouched card (and a hand-written unrelated key too)
    own = {"quality": {"High": {"gi_samples": 2000}}, "lightmap_tile_pool_size": 40}
    assert panel_gpu.edits(texts("High", None, own), "High", None, own) == own


def test_sample_counts_pin_per_quality():
    t = texts("Production")
    t["GiSamples"] = "4096"
    own = panel_gpu.edits(t, "Production", None, None)
    assert own == {"quality": {"Production": {"gi_samples": 4096}}}, own
    assert shown("Production", None, own)["GiSamples"]["pinned"] == "quality"
    assert "Pinned for Production" in shown("Production", None, own)["GiSamples"]["note"]
    # switching quality still changes the samples: Preview is untouched
    assert gpu_bake.resolve("Preview", None, own)["gi_samples"] == gpu_bake.QUALITY["Preview"]["gi_samples"]
    assert shown("Preview", None, own)["GiSamples"]["pinned"] is None
    # typing the quality's own value back unpins (no frozen copy of the table)
    t = texts("Production", None, own)
    t["GiSamples"] = str(gpu_bake.QUALITY["Production"]["gi_samples"])
    assert panel_gpu.edits(t, "Production", None, own) == {}
    # a hand-written FLAT sample pin is shown as flat, and typing the quality's value clears it
    own = {"gi_samples": 700}
    assert shown("Medium", None, own)["GiSamples"]["pinned"] == "flat"
    t = texts("Medium", None, own)
    t["GiSamples"] = str(gpu_bake.QUALITY["Medium"]["gi_samples"])
    assert panel_gpu.edits(t, "Medium", None, own) == {}


def test_choices_pin_flat():
    t = texts("High")
    t.update(IrrCache="Off", RayGuiding="On", LeakPrevent="On", IrrSpacing="16", IrrCorner="2.5", VlmCell="50",
             Compress="Off")
    own = panel_gpu.edits(t, "High", None, None)
    assert own == {"use_irradiance_caching": False, "use_first_bounce_ray_guiding": True,
                   "use_irradiance_cache_backface_detection": True, "irradiance_cache_spacing": 16,
                   "irradiance_cache_corner_rejection": 2.5, "volumetric_lightmap_detail_cell_size": 50,
                   "compress_lightmaps": False}, own
    for q in gpu_bake.QUALITY:                                 # flat: every quality sees them
        r = shown(q, None, own)
        assert r["IrrCache"]["text"] == "Off" and r["IrrCache"]["pinned"] == "flat", q
        assert "Pinned (all qualities)" in r["VlmCell"]["note"]
    # back to Auto / blank = the quality's own (None): unpinned
    t = texts("Medium", None, own)
    t.update(Compress="Auto", VlmCell="")
    own2 = panel_gpu.edits(t, "Medium", None, own)
    assert "compress_lightmaps" not in own2 and "volumetric_lightmap_detail_cell_size" not in own2, own2
    # a flat edit drops a hand-written per-quality pin of the same key (it would beat the flat one there)
    own = {"quality": {"Preview": {"use_irradiance_caching": False}}}
    t = texts("High", None, own)
    t["IrrCache"] = "Off"
    assert panel_gpu.edits(t, "High", None, own) == {"use_irradiance_caching": False}
    # the profile's value is the "quality's own": an exterior with the cache Off typed in pins nothing
    prof = {"use_irradiance_caching": False}
    assert panel_gpu.edits(texts("High", prof), "High", prof, None) == {}
    t = texts("High", prof)
    t["IrrCache"] = "On"                                        # against the profile: a pin
    assert panel_gpu.edits(t, "High", prof, None) == {"use_irradiance_caching": True}


def test_denoiser_enum_mapping():
    for label, want in (("Firefly removal only", {"denoising_options": "ON_COMPLETION",
                                                  "denoiser": "SIMPLE_FIREFLY_REMOVER"}),
                        ("None", {"denoising_options": "NONE"})):
        t = texts("High")
        t["Denoiser"] = label
        own = panel_gpu.edits(t, "High", None, None)
        assert own == want, (label, own)
        r = gpu_bake.resolve("High", None, own)
        assert r["denoising_options"] == want["denoising_options"], r
        assert shown("High", None, own)["Denoiser"]["text"] == label
    # back to OIDN = BASE: both keys gone
    own = {"denoising_options": "NONE"}
    t = texts("High", None, own)
    t["Denoiser"] = "Intel OIDN"
    assert panel_gpu.edits(t, "High", None, own) == {}
    # the values are the engine's enum member names (unreal.GPULightmassDenoiser / ...DenoisingOptions)
    assert {"INTEL_OIDN", "SIMPLE_FIREFLY_REMOVER"} >= {v.get("denoiser") for v in panel_gpu._DENOISE_VALUES.values()} - {None}


def test_ranges_and_one_message():
    cases = {"GiSamples": ("31", "65537", "abc", "100.5", ""), "IrrQuality": ("3",), "IrrSpacing": ("2000",),
             "IrrCorner": ("8.5", "-1"), "VlmQuality": ("0", "257"), "VlmCell": ("0", "20001"), "IrrCache": ("Maybe",),
             "Denoiser": ("NVIDIA",), "Compress": ("Yes",)}
    for name, bad in cases.items():
        for b in bad:
            t = texts("High")
            t[name] = b
            try:
                panel_gpu.edits(t, "High", None, None)
                raise AssertionError(f"{name}={b!r} accepted")
            except ValueError as e:
                assert str(e).startswith("GPU Lightmass settings not saved: ") and BY_LABEL[name] in str(e), str(e)
    # two bad fields: one message naming both
    t = texts("High")
    t.update(GiSamples="10", VlmQuality="999")
    try:
        panel_gpu.edits(t, "High", None, None)
        raise AssertionError("accepted")
    except ValueError as e:
        assert "GI samples" in str(e) and "Volumetric quality" in str(e) and str(e).count("not saved") == 1
    # the limits themselves pass (engine ClampMin / ClampMax), and a decimal comma is read
    t = texts("High")
    t.update(GiSamples="32", ShadowSamples="65536", IrrQuality="4", IrrSpacing="1024", IrrCorner="0,5", VlmQuality="256",
             VlmCell="1")
    own = panel_gpu.edits(t, "High", None, None)
    assert own["quality"]["High"]["gi_samples"] == 32 and own["irradiance_cache_corner_rejection"] == 0.5, own


BY_LABEL = {f.name: f.label for f in panel_gpu.FIELDS}


def test_reset_keeps_unrelated_keys():
    own = {"gi_samples": 700, "use_irradiance_caching": False, "lightmap_tile_pool_size": 40,
           "quality": {"Production": {"gi_samples": 4096, "tile_passes_in_full_speed_mode": 4},
                       "Preview": {"irradiance_cache_quality": 32}}}
    assert panel_gpu.reset(own) == {"lightmap_tile_pool_size": 40,
                                    "quality": {"Production": {"tile_passes_in_full_speed_mode": 4}}}
    assert panel_gpu.reset({"denoising_options": "NONE"}) == {}
    lighting = {"backend": "gpu", "bake_quality": "High", "gpu": {"gi_samples": 700}}
    out = panel_gpu.store(lighting, panel_gpu.reset(lighting["gpu"]))
    assert out == {"backend": "gpu", "bake_quality": "High"}, out
    assert panel_gpu.store({}, {"gi_samples": 64}) == {"gpu": {"gi_samples": 64}}


def test_round_trip_through_resolve():
    # every field changed at once, then read back: resolve accepts the dict (no unknown key) and shows what was typed
    t = texts("Medium")
    t.update(GiSamples="333", ShadowSamples="99", IrrCache="On", IrrQuality="300", IrrSpacing="12", IrrCorner="3",
             LeakPrevent="On", RayGuiding="On", Denoiser="Firefly removal only", VlmQuality="7", VlmCell="75",
             Compress="On")
    own = panel_gpu.edits(t, "Medium", None, None)
    unknown = (set(own) - {"quality"} - set(gpu_bake.BASE) - set(gpu_bake.QUALITY["High"]))
    assert not unknown, unknown
    assert texts("Medium", None, own) == t, texts("Medium", None, own)
    r = gpu_bake.resolve("Medium", None, own)
    assert r["gi_samples"] == 333 and r["irradiance_cache_quality"] == 300 and r["compress_lightmaps"] is True
    assert r["use_irradiance_cache_backface_detection"] is True and r["denoiser"] == "SIMPLE_FIREFLY_REMOVER"
    # and through the intake, as the bake paths read it (gpu_bake.for_project: tm-step and the panel's GPU bake)
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "WebShip"))
        with open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8") as f:
            json.dump({"profile": "interior", "lighting": panel_gpu.store({"backend": "auto"}, own)}, f)
        assert gpu_bake.for_project(d, "Medium")["gi_samples"] == 333
        assert gpu_bake.for_project(d, "Production")["gi_samples"] == gpu_bake.QUALITY["Production"]["gi_samples"]
        assert gpu_bake.for_project(d, "Production")["volumetric_lightmap_detail_cell_size"] == 75   # flat


def test_every_field_key_is_a_bake_setting():
    known = set(gpu_bake.BASE) | set(gpu_bake.QUALITY["High"])
    assert set(panel_gpu.KEYS) <= known, set(panel_gpu.KEYS) - known
    # never the preflight's machine bounds: those stay the preflight's
    assert not set(panel_gpu.KEYS) & set(gpu_bake.REDUCED)
    per_q = {f.name for f in panel_gpu.FIELDS if f.per_quality}
    assert per_q == {"GiSamples", "ShadowSamples", "IrrQuality", "VlmQuality"}, per_q


def test_reduced_against_owner_pins():
    # no pin: the reduction applies, silently (it is the plan's own reason)
    cfg = gpu_bake.resolve("Production")
    assert gpu_bake.apply_reduced(cfg, gpu_bake.REDUCED) == [] and cfg["lightmap_tile_pool_size"] == 32
    # an owner pin above the reduction: lowered, and said
    own = {"lightmap_tile_pool_size": 64}
    cfg = gpu_bake.resolve("Production", None, own)
    notes = gpu_bake.apply_reduced(cfg, gpu_bake.REDUCED, own, "Production")
    assert cfg["lightmap_tile_pool_size"] == 32 and len(notes) == 1 and "64 lowered to 32" in notes[0], notes
    # an owner pin already below: kept, never raised (both keys are bounds: smaller is safer)
    own = {"quality": {"High": {"lightmap_tile_pool_size": 20, "tile_passes_in_full_speed_mode": 2}}}
    cfg = gpu_bake.resolve("High", None, own)
    assert gpu_bake.apply_reduced(cfg, gpu_bake.REDUCED, own, "High") == []
    assert cfg["lightmap_tile_pool_size"] == 20 and cfg["tile_passes_in_full_speed_mode"] == 2
    # the card's own pins are never touched by the preflight
    own = panel_gpu.edits({**texts("High"), "GiSamples": "2048", "IrrCache": "Off"}, "High", None, None)
    cfg = gpu_bake.resolve("High", None, own)
    gpu_bake.apply_reduced(cfg, gpu_bake.REDUCED, own, "High")
    assert cfg["gi_samples"] == 2048 and cfg["use_irradiance_caching"] is False


def test_preflight_prints_an_overridden_pin():
    big = gpu_bake.scene_numbers([{"mesh_key": f"m{i}", "instances": 1000, "instanced": True, "res": 4}
                                  for i in range(2000)], {f"m{i}": {"num_tris": 60000, "lods": 1} for i in range(2000)},
                                 [([0, 0, 0], [100000, 100000, 10000])], 50, "/Game/Maps/Big")
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "WebShip"))
        with open(os.path.join(d, "WebShip", "intake.json"), "w", encoding="utf-8") as f:
            json.dump({"lighting": {"gpu": {"lightmap_tile_pool_size": 64}}}, f)
        gpu_bake.write_json(gpu_bake.scene_file(d), big)
        smi = lambda argv: "NVIDIA GeForce RTX 5090, 32607, 1564, 30624, 621.24\n"
        p = gpu_bake.preflight(d, "Production", "/Game/Maps/Big", smi)
        assert p["settings"]["lightmap_tile_pool_size"] == 32 and "your pin lightmap_tile_pool_size 64" in p["reason"], p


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
