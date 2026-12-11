"""Scene profiles (AutoPrep, M7): budgets, lighting mode, zone sizes and the planner's levers per kind of scene.
Data in Plugins/WebShip/Templates/Profiles/<name>.json; tune a profile there, not in Python. Plain Python."""

from __future__ import annotations

import json
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parents[3] / "Templates" / "Profiles"


def names() -> list[str]:
    return sorted(p.stem for p in PROFILES_DIR.glob("*.json"))


def load(name: str) -> dict:
    path = PROFILES_DIR / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"unknown scene profile '{name}' (have: {', '.join(names())})")
    return json.loads(path.read_text(encoding="utf-8"))


def settings_for(profile: dict, overrides: dict | None = None) -> dict:
    """Prep settings: prep.DEFAULTS-compatible keys from the profile, then the project's overrides."""
    out = dict(profile.get("prep") or {})
    out["mid_radius_m"] = profile["zones"]["mid_radius_m"]
    out["play_margin_m"] = profile["zones"]["play_margin_m"]
    out.update(overrides or {})
    return out


# Bake audit settings (bake_rules.py). Fallback for a project without a scene profile: today's behaviour. The four
# keys lighting.DEFAULTS has always held come from there when it can be imported (inside Unreal; the values below are
# a copy for the plain-Python tests, held equal to lighting.DEFAULTS by Tests/test_bake_rules.py). overlap_max 0.05:
# real overlap since step 3 (bake_rules.MeshFacts.overlap; the old bake_audit.MAX_OVERLAP was 0.10 on the 128-grid
# measure).
# test_bake.black_share_max 0.15: calibrated on ONE scene (Serre_GRP01: per-node weight capped at 2 %, black share 0.095
# Preview / 0.108 Production, judged good by eye; the uncapped 0.27 failed it). noise_max 0.08: a Preview test bake
# reports noise 0, so it only bites at test_bake.quality Medium or above. Tighten per project in intake lighting.test_bake.
BAKE_FALLBACK = {
    "density_texels_per_m": {"structure": [16, 40], "prop": [8, 20], "mid": [2, 6], "far": [1, 2], "foliage": None},
    "texel_budget_m": {"web": 24, "apk": 16}, "overlap_max": 0.05, "tiny_island_texels": 2, "utilisation_min": 0.35,
    "stretch_p90_p10_max": 4.0, "min_lightmap_resolution": 32, "compress_lightmaps_web": False,
    # lightmap_density.py (equalisation): target texels/m (None = the project's IdealLightMapDensity, the view's green),
    # the band around it that counts as done, and the P90 / P10 over which a component is flagged for new UVs (None =
    # the band's own ratio: wider, and no single resolution puts both ends in the band)
    "density_target": None, "density_band": [0.7, 1.4], "density_spread_max": None,
    # who sizes the lightmaps: "class" = bake_budget's class bands (audit, lighting setup); "view" = the density step
    # (lightmap_density.run writes it into intake.json "lighting" once it has equalised the map)
    "density_sizing": "class",
    "volumetric_below_m": 0.6, "detail_tris_m2": 1500.0, "detail_below_m": 3.0, "detail_min_tris": 5000,
    # bake "final" (lighting._final_lightmass): the same values as lighting.DEFAULTS, so a profile that pins none bakes as before
    "final_lightmass": {"static_lighting_level_scale": 0.5, "indirect_lighting_quality": 4.0, "indirect_lighting_smoothness": 0.75,
                        "num_indirect_lighting_bounces": 4, "num_sky_lighting_bounces": 3, "use_ambient_occlusion": True,
                        "volumetric_lightmap_detail_cell_size": 50.0},
    "test_bake": {"quality": "Preview", "black_share_max": 0.15, "noise_max": 0.08},
    # GPU Lightmass per-profile settings: gpu_bake.resolve reads the profile's own "gpu" (empty = its QUALITY table);
    # listed so every profile key has a fallback (Tests/test_bake_rules.py holds the key sets equal)
    "gpu": {},
}
# intake.json "lighting" / lighting.DEFAULTS key -> bake key (the old names keep working as overrides)
LIGHTING_BAKE_KEYS = {"volumetric_below_m": "volumetric_below_m", "lightmap_detail_tris_m2": "detail_tris_m2",
                      "lightmap_detail_below_m": "detail_below_m", "lightmap_detail_min_tris": "detail_min_tris"}


def bake_settings(profile_name: str | None = None, overrides: dict | None = None) -> dict:
    """Bake audit thresholds: BAKE_FALLBACK, then lighting.DEFAULTS' old keys, then the profile's "bake", then the
    owner's values (intake.json "lighting", read when overrides is None and Unreal is there): an owner value pins.
    Only bake keys (and their old lighting names) are taken from the overrides; the rest of "lighting" is ignored."""
    out = json.loads(json.dumps(BAKE_FALLBACK))
    try:
        from webship import lighting                  # imports unreal: absent in the plain-Python tests
        out.update({new: lighting.DEFAULTS[old] for old, new in LIGHTING_BAKE_KEYS.items() if old in lighting.DEFAULTS})
    except ImportError:
        pass
    if profile_name:
        out.update(json.loads(json.dumps(load(profile_name).get("bake") or {})))
    if overrides is None:
        try:
            from webship import intake
            overrides = intake.load_intake().get("lighting") or {}
        except ImportError:
            overrides = {}
    for k, v in overrides.items():
        if k in LIGHTING_BAKE_KEYS:
            out[LIGHTING_BAKE_KEYS[k]] = v
        elif k in BAKE_FALLBACK:
            out[k] = v
    return out
