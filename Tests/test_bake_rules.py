"""Bake rules (webship/bake_rules.py) on recorded facts, no Unreal. Run with the engine Python:

    python Tests/test_bake_rules.py

Fixture: fixtures/bake_facts_mini.json, hand-made: one component per rule, with the Serre_GRP01 cases (December 2026)
that each cost a 20 min to 2 h bake: instanced grass with per-instance lightmaps, a lightmapped instancer whose mesh
overlaps 14 % (the case the old audit skipped), a 10 cm can, a person, NaN UVs, a shed outside the importance volume.
"""

import ast
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))

from webship import bake_rules, profiles  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "bake_facts_mini.json"
CFG = profiles.bake_settings("interior", overrides={})


def ctx(cfg=None, **kw):
    c = bake_rules.load(str(FIXTURE), cfg if cfg is not None else CFG)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def fired(rows, rule):
    return sorted(r["label"] for r in rows if r["rule"] == rule)


def test_imports_without_unreal():
    assert not bake_rules.HAS_UNREAL


def test_fallback_matches_lighting_defaults():
    """profiles.BAKE_FALLBACK's copy of the four old lighting keys must equal lighting.DEFAULTS (lighting.py imports
    unreal, so its DEFAULTS literal is read from the source)."""
    tree = ast.parse((PY / "webship" / "lighting.py").read_text(encoding="utf-8"))
    defaults = next(ast.literal_eval(n.value) for n in tree.body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS")
    for old, new in profiles.LIGHTING_BAKE_KEYS.items():
        assert profiles.BAKE_FALLBACK[new] == defaults[old], (old, new)
    # every profile carries every bake key, and no profile changes the old decisions (lighting.setup behaves as
    # before on every profile) nor the old overlap threshold (until step 3's faithful measure)
    for name in profiles.names():
        b = profiles.load(name)["bake"]
        assert set(b) == set(profiles.BAKE_FALLBACK), (name, set(b) ^ set(profiles.BAKE_FALLBACK))
        for new in profiles.LIGHTING_BAKE_KEYS.values():
            assert b[new] == profiles.BAKE_FALLBACK[new] == defaults[next(o for o, n in
                                                                          profiles.LIGHTING_BAKE_KEYS.items()
                                                                          if n == new)], (name, new)
        assert b["overlap_max"] == 0.10, name


def test_bake_settings_precedence():
    assert profiles.bake_settings(None, {})["overlap_max"] == 0.10            # no profile: the old MAX_OVERLAP
    assert CFG["overlap_max"] == 0.10 and CFG["texel_budget_m"] == {"web": 24, "apk": 16}
    pinned = profiles.bake_settings("interior", {"volumetric_below_m": 0.3, "lightmap_detail_min_tris": 9000,
                                                 "overlap_max": 0.2, "sun_intensity": 5.0, "bake": "quest"})
    assert pinned["volumetric_below_m"] == 0.3 and pinned["detail_min_tris"] == 9000 and pinned["overlap_max"] == 0.2
    assert "sun_intensity" not in pinned and pinned["test_bake"]["quality"] == "Preview"


def test_each_rule_fires_on_its_component():
    rows = bake_rules.audit(ctx())["rows"]
    assert fired(rows, "instanced-vegetation") == ["Grass_HISM"]
    assert fired(rows, "instancer-web") == ["WS_Inst_Bench", "WS_Inst_Rock_5"]
    assert fired(rows, "foliage") == ["Plant_01"]
    assert fired(rows, "small") == ["SodaCan_12"]
    assert fired(rows, "detailed") == ["Person_01"]
    assert fired(rows, "uv-nan") == ["Broken_Thing"]
    assert fired(rows, "uv-channel") == []
    assert fired(rows, "uv-overlap") == ["Table_07", "WS_Inst_Rock_5"]
    assert fired(rows, "outside-importance-volume") == ["Far_Shed"]
    assert fired(rows, "texel-total") == [""]
    quiet = {"Wall_A", "Wall_B", "Chair_Movable", "Statue_Volumetric", "Grass_Movable"}
    # (the density rule, bake_budget.py, resizes the walls' lightmaps: Tests/test_bake_budget.py checks those rows)
    loud = {r["label"] for r in rows if r["rule"] != "density"}
    assert not quiet & loud, quiet & loud
    # one action-bearing row per component at most
    acted = [r["label"] for r in rows if r["action"] and r["index"] is not None]
    assert len(acted) == len(set(acted)) == 6, acted


def test_serre_instanced_overlap_is_reported():
    """Rock_5 on Serre_GRP01: a lightmapped instancer whose UVs overlap; the old audit `continue`d before the check."""
    rows = bake_rules.audit(ctx())["rows"]
    r = next(r for r in rows if r["rule"] == "uv-overlap" and r["label"] == "WS_Inst_Rock_5")
    assert r["severity"] == "warn" and r["scope"] == "both" and r["category"] == "bad_uvs"
    assert r["metrics"]["overlap"] == 0.14 and r["reason"] == "lightmap UVs overlap 14%" and r["action"] is None, r
    assert r["metrics"]["grid"] == bake_rules.LEGACY_GRID == 128
    # the threshold is data: at 13 % only the 14 % rock is over, not the 12 % table
    assert fired(bake_rules.audit(ctx(profiles.bake_settings("interior", {"overlap_max": 0.13})))["rows"],
                 "uv-overlap") == ["WS_Inst_Rock_5"]


def test_severities_scopes_actions():
    rows = bake_rules.audit(ctx())["rows"]
    want = {"instanced-vegetation": ("warn", "both", "movable"), "instancer-web": ("info", "web", None),
            "foliage": ("warn", "both", "volumetric"), "small": ("info", "both", "volumetric"),
            "detailed": ("warn", "both", "volumetric"), "uv-nan": ("warn", "both", "volumetric"),
            "outside-importance-volume": ("info", "both", None), "texel-total": ("info", "both", None)}
    for r in rows:
        if r["rule"] in want:
            assert (r["severity"], r["scope"], r["action"]) == want[r["rule"]], r
    t = next(r for r in rows if r["label"] == "Table_07")
    assert t["action"] == "volumetric"                     # a plain component: volumetric, as the old audit did
    for r in rows:
        assert r["category"] in bake_rules.CATEGORY_LABEL and (r["action"] is None or r["action"] in bake_rules.ACTIONS)


def test_texel_totals_and_summary():
    res = bake_rules.audit(ctx())
    t = next(r for r in res["rows"] if r["rule"] == "texel-total")
    kept = 4 * 64 ** 2 + 3 * 64 ** 2 + 256 ** 2 + 512 ** 2 + 64 ** 2   # instancers, the two walls, the shed (info)
    saved = 1000 * 32 ** 2 + 128 ** 2 + 1024 ** 2 + 32 ** 2 + 64 ** 2 + 128 ** 2
    assert t["metrics"]["texels_kept"] == kept and t["metrics"]["texels_saved"] == saved, t["metrics"]
    assert t["metrics"]["budget_web_m"] == 24 and t["metrics"]["budget_apk_m"] == 16
    assert res["summary"].startswith("6 components to keep out of the bake (2.1 M lightmap texels); 0.4 M texels "
                                     "stay baked."), res["summary"]
    # + bake_budget's rows: Far_Shed under its band (warn), the two walls over it, one texel-budget row per target
    assert res["by_severity"] == {"fail": 0, "warn": 8, "info": 9}, res["by_severity"]


def test_quick_audit_skips_uvs():
    res = bake_rules.audit(ctx(deep=False))
    assert not [r for r in res["rows"] if r["rule"].startswith("uv-")]
    assert "(quick: lightmap UVs not checked)" in res["summary"]


def test_setup_mode_vegetation():
    """lighting.setup's pass also fixes a Movable ISM left without Force volumetric (as _vegetation_volumetric did);
    the audit leaves it alone (as before)."""
    assert fired(bake_rules.rule_vegetation(ctx(purpose="setup")), "instanced-vegetation") == ["Grass_HISM",
                                                                                               "Grass_Movable"]
    assert fired(bake_rules.rule_vegetation(ctx()), "instanced-vegetation") == ["Grass_HISM"]


def test_volumetric_category_is_the_lighting_decision():
    """_lightmap_density asks volumetric_category + is_detailed: foliage, small, detailed, else None."""
    c = ctx()
    by = {cf["label"]: cf for cf in c.components}
    cat = {k: (bake_rules.volumetric_category(by[k], CFG) or (None,))[0] for k in
           ("Plant_01", "SodaCan_12", "Person_01", "Wall_A", "Table_07", "Statue_Volumetric")}
    assert cat == {"Plant_01": "foliage", "SodaCan_12": "small", "Person_01": "detailed", "Wall_A": None,
                   "Table_07": None, "Statue_Volumetric": "detailed"}, cat
    assert bake_rules.is_detailed(by["Person_01"], CFG) and not bake_rules.is_detailed(by["SodaCan_12"], CFG)
    assert bake_rules.component_class(by["Far_Shed"], CFG) == "mid"
    assert bake_rules.component_class(by["Wall_B"], CFG) == "structure"
    assert bake_rules.component_class(by["Table_07"], CFG) == "prop"


def test_apply_dispatch():
    # density rows (bake_budget.py) carry no index, only their component: off Unreal they would dedupe on None, so
    # Tests/test_bake_budget.py dispatches them with stand-in components
    rows = [r for r in bake_rules.audit(ctx())["rows"] if r["rule"] != "density"]
    calls = []
    mock = {a: (lambda r, a=a: calls.append((a, r["label"]))) for a in ("movable", "volumetric", "lower_res",
                                                                         "raise_res")}
    mock["regen_uvs"] = bake_rules.ACTIONS["regen_uvs"]             # a stub: never called
    extra = [bake_rules.row({"label": "X", "instances": 1, "res": 64}, 98, "uv-overlap", "bad_uvs", "warn", "both",
                            "", "regen_uvs"),
             bake_rules.row({"label": "Y", "instances": 1, "res": 64}, 99, "dcc", "bad_uvs", "fail", "both", "",
                            "volumetric"),
             bake_rules.row({"label": "Z", "instances": 1, "res": 64}, 97, "lm-res", "bad_uvs", "info", "both", "",
                            "lower_res", {"target_res": 32})]
    n = bake_rules.dispatch(rows + extra + rows, mock)                # rows twice: once per component
    assert n == 7, (n, calls)
    assert sorted(calls) == sorted([("movable", "Grass_HISM"), ("volumetric", "Plant_01"), ("volumetric", "SodaCan_12"),
                                    ("volumetric", "Person_01"), ("volumetric", "Broken_Thing"),
                                    ("volumetric", "Table_07"), ("lower_res", "Z")]), calls
    # a failing row doesn't stop the next ones; ONE error at the end lists the failures (10, then "... and N more")
    calls.clear()

    def boom(r):
        if r["label"] in ("Plant_01", "Person_01"):
            raise RuntimeError("lightmap_type is still DEFAULT")
        calls.append(r["label"])
    n, failures = bake_rules.run_actions(rows, {"movable": boom, "volumetric": boom})
    assert n == 4 and [f[0] for f in failures] == ["Plant_01", "Person_01"], (n, failures)
    assert "Table_07" in calls and "Broken_Thing" in calls
    try:
        bake_rules.dispatch(rows, {"movable": boom, "volumetric": boom})
        raise AssertionError("no error")
    except RuntimeError as e:
        assert str(e).startswith("2 of 6 bake changes failed (4 applied): Plant_01 (foliage): RuntimeError"), e
    many = [(f"C{i}", "small", "x") for i in range(13)]
    assert bake_rules.describe_failures(many).endswith("C9 (small): x; ... and 3 more")
    assert not bake_rules.implemented("regen_uvs") and bake_rules.implemented("movable")
    try:
        bake_rules.ACTIONS["lod_uv_copy"]({})
        raise AssertionError("stub ran")
    except NotImplementedError as e:
        assert "5a" in str(e)


def test_gate_empty():
    res = bake_rules.audit(ctx())
    assert res["fails"] == [] and bake_rules.gate(res["rows"]) == []


def test_write_report():
    res = bake_rules.audit(ctx())
    with tempfile.TemporaryDirectory() as d:
        path = bake_rules.write_report("/Game/Maps/Mini", res, os.path.join(d, "reports", "bake_audit.md"))
        text = Path(path).read_text(encoding="utf-8")
    for label in ("Instanced vegetation: 1", "Foliage: 1", "Small objects: 1", "Detailed objects (people...): 1",
                  "Broken lightmap UVs: 3", "Lightmapped instancers (web export): 2",
                  "Outside the Lightmass Importance Volume: 1", "Lightmap texel total: 3", "Lightmap density: 3"):
        assert f"## {label} (" in text, label
    assert text.count("| Actor | Mesh | Rule | Why | Lightmap texels | Action |") == 10
    assert "| WS_Inst_Rock_5 | Rock_5 | uv-overlap (warn) |" in text
    assert "## Fix in the source\n\nNothing." in text
    assert "- Compress lightmaps: on" in text and "- Lightmass Importance Volume: yes" in text
    assert "1 PointLight static" in text


def test_round_trip():
    c = ctx()
    d = bake_rules.facts_to_json(c)
    c2 = bake_rules.facts_from_json(json.loads(json.dumps(d)), CFG)
    assert bake_rules.facts_to_json(c2) == d
    strip = lambda rows: [{k: v for k, v in r.items() if k not in ("actor", "component", "mesh")} for r in rows]  # noqa: E731
    assert strip(bake_rules.audit(c2)["rows"]) == strip(bake_rules.audit(c)["rows"])
    # a value never recorded reads None, and the overlap of an unmeasured grid too
    mf = c2.meshes["/Game/TM/Mini/Wall.Wall"]
    assert mf.overlap(256) == 0.0 and mf.overlap() == 0.0                # one grid (LEGACY_GRID) whatever the res
    assert bake_rules.MeshFacts("x", None, {"overlap": {"64": 0.5}}).overlap(64) is None
    assert bake_rules.MeshFacts("x", None, {}).num_tris is None


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
