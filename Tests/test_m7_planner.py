"""AutoPrep (M7) estimators + planner, no Unreal. Run with the engine Python:

    python Tests/test_m7_planner.py

Fixture: fixtures/desert_scene_model.json, recorded by Tools/editor/tm_plan.py on Desert after the plan was applied
(2026-11-12). Its around-the-player numbers were measured in the editor at the same time (survey.around_player).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import estimate, planner, profiles  # noqa: E402

MODEL = json.loads((ROOT / "Tests" / "fixtures" / "desert_scene_model.json").read_text(encoding="utf-8"))
MEASURED = {"web": 2_018_553, "quest": 1_044_495}   # editor survey, same scene


def test_measure_matches_editor_survey():
    r = estimate.measure(MODEL)
    for t, tris in MEASURED.items():
        assert r[t]["triangles"] == tris, (t, r[t]["triangles"], tris)
    assert r["web"]["draw_calls"] == 85


def test_apply_rules_is_stable_on_an_optimized_scene():
    """The scene was optimized with these settings: applying them again predicts no change."""
    cfg = profiles.settings_for(profiles.load("exterior"), {"quest_veg_cull_m": 50, "quest_min_lod": 2,
                                                            "quest_min_lod_tris": 5000})
    r = estimate.predict(MODEL, cfg)
    for t, tris in MEASURED.items():
        assert abs(r[t]["triangles"] - tris) / tris < 0.02, (t, r[t]["triangles"], tris)


def test_plan_fits_budgets_with_limits():
    p = planner.plan(MODEL, "exterior")
    assert p["within_budget"], p["advice"]
    budgets = profiles.load("exterior")["budgets"]
    for t in ("web", "quest"):
        assert p["predicted"][t]["triangles"] <= budgets[t]["triangles"] * (1 + planner.TOLERANCE)
    assert p["settings"]["quest_veg_cull_m"] >= 40          # profile limit
    assert p["settings"]["quest_texture_cap"] == 2048        # textures 2% over: within tolerance, not halved
    assert all(s["because"] for s in p["steps"])


def test_levers_take_turns_and_user_values_are_pinned():
    p = planner.plan(MODEL, "exterior", overrides={"quest_veg_cull_m": 80})
    assert p["settings"]["quest_veg_cull_m"] == 80
    assert all(s["lever"] != "quest_veg_cull_m" for s in p["steps"])


def test_over_budget_gives_advice():
    tight = json.loads(json.dumps(profiles.load("exterior")))
    tight["budgets"]["quest"]["triangles"] = 100_000
    p = planner.plan(MODEL, tight)
    assert not p["within_budget"] and p["advice"]
    assert "simplify" in p["advice"][0]


def test_vegetation_cull_lowers_quest_triangles():
    base = profiles.settings_for(profiles.load("exterior"))
    a = estimate.predict(MODEL, {**base, "quest_veg_cull_m": 80})["quest"]["triangles"]
    b = estimate.predict(MODEL, {**base, "quest_veg_cull_m": 40})["quest"]["triangles"]
    assert b < a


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
