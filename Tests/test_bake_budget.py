"""Lightmap density and the texel budget (webship/bake_budget.py) on recorded facts, no Unreal. Run with the engine
Python:

    python Tests/test_bake_budget.py

Fixtures: fixtures/bake_facts_mini.json (hand-made; two components are added here, an under-band floor and an in-band
desk, so the other suites' totals stay as they are) and fixtures/bake_facts_serre.json (a real dump of Serre_GRP01,
2026-12-11: 951 components, 2.9 M texels against the interior web budget of 24 M; scaled down to 1 M to make the
levers act). Also the lod-uv-follow restriction (bake_rules_scene.py) on fixtures/bake_facts_scene.json.
"""

import ast
import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))

from webship import bake_budget, bake_rules, bake_rules_scene, profiles  # noqa: E402

MINI = ROOT / "Tests" / "fixtures" / "bake_facts_mini.json"
SERRE = ROOT / "Tests" / "fixtures" / "bake_facts_serre.json"
SCENE = ROOT / "Tests" / "fixtures" / "bake_facts_scene.json"
CFG = profiles.bake_settings("interior", overrides={})


def _lighting_source():
    tree = ast.parse((PY / "webship" / "lighting.py").read_text(encoding="utf-8"))
    defaults = next(ast.literal_eval(n.value) for n in tree.body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS")
    ns = {"math": math}
    pow2 = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_pow2")
    exec(compile(ast.Module(body=[pow2], type_ignores=[]), "lighting._pow2", "exec"), ns)  # noqa: S102
    return defaults, ns["_pow2"]


DEFAULTS, OLD_POW2 = _lighting_source()


def comp(label, cls, surface, res, **kw):
    mf = bake_rules.MeshFacts(f"/Game/Test/{label}.{label}", None,
                              {"name": label, "num_tris": 1000, "lods": 1, "surface_m2": surface, "foliage": False})
    cf = {"label": label, "mesh_name": label, "mesh_key": mf.key, "instanced": False, "instancer": False,
          "instances": 1, "mobility": "static", "lightmap_type": "default", "res": res, "override": False,
          "size_m": 3.0 if cls == "structure" else 1.0, "bounds": None, "zone": "play", "scale_area": 1.0,
          "class": cls, "materials": [], "foliage": False, "mf": mf}
    cf.update(kw)
    return cf


def mini(cfg=None):
    """The mini fixture plus an under-band floor (100 m2 at 64: 6.4 texels/m, structure 16-40) and an in-band desk
    (4 m2 at 32: 16 texels/m, prop 8-20)."""
    c = bake_rules.load(str(MINI), cfg if cfg is not None else CFG)
    c.components += [comp("Floor_Coarse", "structure", 100.0, 64), comp("Desk_Ok", "prop", 4.0, 32)]
    return c


def serre(cfg=None):
    return bake_rules.load(str(SERRE), cfg if cfg is not None else CFG)


def is_pow2(n):
    return n > 0 and n & (n - 1) == 0


def test_constants_match_lighting():
    assert (bake_budget.LIGHTMAP_DENSITY, bake_budget.LIGHTMAP_MIN, bake_budget.LIGHTMAP_MAX) == \
        (DEFAULTS["lightmap_density"], DEFAULTS["lightmap_min"], DEFAULTS["lightmap_max"])
    for x in (0, 0.3, 1, 2.9, 3, 5.6, 45.25, 90.6, 181, 1000, 5000):
        assert bake_budget._pow2(x) == OLD_POW2(x), x


def test_density_known_numbers():
    assert bake_budget.density(comp("A", "structure", 4.0, 64)) == 32.0                 # 64 / sqrt(4)
    assert bake_budget.density(comp("A", "structure", 4.0, 64, scale_area=4.0)) == 16.0  # 64 / sqrt(16)
    assert bake_budget.density(comp("A", "structure", 4.0, 64), 128) == 64.0
    assert bake_budget.density(comp("A", "structure", None, 64)) is None
    assert bake_budget.density(comp("A", "structure", 0.0, 64)) is None
    assert bake_budget.density(comp("A", "structure", 4.0, 64, scale_area=0.0)) is None


def test_class_band():
    for cls, band in (("structure", (16, 40)), ("prop", (8, 20)), ("mid", (2, 6)), ("far", (1, 2))):
        assert bake_budget.class_band(comp("A", cls, 1.0, 32), CFG) == band, cls
    for cls in ("foliage", "small", "detailed", None):
        assert bake_budget.class_band(comp("A", cls, 1.0, 32), CFG) is None, cls
    assert bake_budget.class_band(comp("A", "prop", 1.0, 32), {}) is None              # no bands: no band


def test_density_rule_on_mini():
    c = mini()
    rows = bake_budget.rule_density(c)
    got = {r["label"]: (r["action"], r["severity"], r["metrics"]["target_res"]) for r in rows}
    # Far_Shed (recorded class structure, 60 m2 at 64: 8.3/m) under; the walls (30 m2 at 256: 46.7/m, 90 m2 at 512:
    # 54/m) over; the floor under; the desk inside (no row); Table_07 (4 m2 at 128: 64/m, prop 8-20) over: since step 3
    # its overlap is fixed by regen_uvs and it stays baked; Broken_Thing leaves the bake (volumetric: NaN UVs),
    # Statue_Volumetric, the instancers and the Stationary step-3 UV components are not sized
    assert got == {"Far_Shed": ("raise_res", "warn", 128), "Wall_A": ("lower_res", "info", 128),
                   "Wall_B": ("lower_res", "info", 256), "Floor_Coarse": ("raise_res", "warn", 256),
                   "Table_07": ("lower_res", "info", 32)}, got
    r = next(r for r in rows if r["label"] == "Far_Shed")
    assert r["reason"] == "8 texels/m at 64, structure band 16-40: 128", r["reason"]
    assert (r["rule"], r["category"], r["scope"]) == ("density", "density", "both")
    assert r["index"] is None and r["texels"] == 64 ** 2           # stays in the bake: no claim on the texel total
    for r in rows:                                                  # inside the band after the change
        lo, hi = r["metrics"]["band"]
        assert lo <= r["metrics"]["target_density"] <= hi, r
    # the texel total row does not count resized components as kept out
    t = bake_rules.rule_texel_total(c)[0]
    claimed = {r["index"] for rule in bake_rules.RULES if rule is not bake_rules.rule_texel_total
               for r in rule(c) if r["action"] and r["action"] not in bake_rules.KEEPS_BAKE and r["index"] is not None}
    assert t["metrics"]["texels_saved"] == sum(bake_rules.texels(c.components[i]) for i in claimed)
    assert not {i for i, cf in enumerate(c.components) if cf["label"] in got} & claimed


def test_density_rows_dispatch_with_components():
    rows = bake_budget.rule_density(mini())
    for r in rows:                                                  # in Unreal these carry their component
        r["component"] = object()
    calls = []
    mock = {a: (lambda r, a=a: calls.append((a, r["label"], r["metrics"]["target_res"]))) for a in
            ("raise_res", "lower_res")}
    assert bake_rules.run_actions(rows, mock) == (5, [])
    assert sorted(calls) == [("lower_res", "Table_07", 32), ("lower_res", "Wall_A", 128), ("lower_res", "Wall_B", 256),
                             ("raise_res", "Far_Shed", 128), ("raise_res", "Floor_Coarse", 256)]
    assert bake_rules.ACTIONS["raise_res"] is bake_rules.ACTIONS["lower_res"] is bake_rules.act_set_res


def test_band_res_edges():
    cfg = {"lightmap_min": 32, "lightmap_max": 1024}
    assert bake_budget.band_res(32, 1.0, (8, 20), cfg) == 32          # over, but already at lightmap_min
    assert bake_budget.band_res(1024, 100.0, (16, 40), cfg) == 1024   # under, but already at lightmap_max
    assert bake_budget.band_res(16, 2.0, (16, 40), cfg) == 32         # 16 (8/m) under: raised, never below min
    assert bake_budget.band_res(256, 10.0, (16, 40), cfg) == 256      # 25.6/m inside: never moved
    assert bake_budget.band_res(512, 10.0, (10, 11), cfg) == 128      # no power of two fits: keep the low end (12.8)


def test_target_res_fallback_is_the_old_formula():
    """lighting._lightmap_density without a scene profile: target_res == the replaced computation
    min(max, max(min, _pow2(sqrt(area) * lightmap_density))), area = surface x scale_area, on every mini component."""
    c = mini()
    nob = {k: v for k, v in CFG.items() if k != "density_texels_per_m"}
    nob.update({k: DEFAULTS[k] for k in ("lightmap_density", "lightmap_min", "lightmap_max")})
    n = 0
    for cf in c.components:
        area = (cf["mf"].surface_m2 or 0.0) * cf["scale_area"]
        old = min(DEFAULTS["lightmap_max"], max(DEFAULTS["lightmap_min"],
                                                OLD_POW2(math.sqrt(area) * DEFAULTS["lightmap_density"])))
        assert bake_budget.target_res(cf, nob) == old, (cf["label"], bake_budget.target_res(cf, nob), old)
        n += 1
    assert n == len(c.components) == 23                 # 14 + the 7 step-3 UV components + the floor and the desk
    # with the bands: a banded class follows the density rule, a class without a band keeps the old formula
    by = {cf["label"]: cf for cf in c.components}
    band_cfg = {**CFG, **{k: DEFAULTS[k] for k in ("lightmap_density", "lightmap_min", "lightmap_max")}}
    assert bake_budget.target_res(by["Wall_A"], band_cfg) == 128 and bake_budget.target_res(by["Wall_A"], nob) == 64
    assert bake_budget.target_res(by["Desk_Ok"], band_cfg) == 32                       # inside: kept
    assert bake_budget.target_res(by["Plant_01"], band_cfg) == bake_budget.target_res(by["Plant_01"], nob)


def test_plan_serre_within_budget():
    c = serre()
    p = bake_budget.plan_texel_budget(c, "web")
    assert p["steps"] == [] and p["within"] and p["budget_m"] == 24
    assert p["current_m"] == round(bake_rules.rule_texel_total(c)[0]["metrics"]["texels_kept"] / 1e6, 3) == 2.872
    assert p["before_m"] == p["after_m"] and p["before_m"] > p["current_m"]   # Serre's structures raised to 16/m
    strip = lambda rows: [(r["label"], r["action"], r["metrics"]["target_res"]) for r in rows]  # noqa: E731
    assert strip(p["rows"]) == strip(bake_budget.rule_density(c))
    rows = bake_budget.rule_texel_budget(c)
    assert [(r["scope"], r["severity"]) for r in rows] == [("web", "info"), ("apk", "info")]
    assert rows[0]["category"] == "texels" and rows[0]["action"] is None and "within the 24 M budget" in rows[0]["reason"]


def test_plan_serre_over_budget_takes_levers_in_order():
    cfg = copy.deepcopy(CFG)
    cfg["texel_budget_m"]["web"] = 1.0
    c = serre(cfg)
    p = bake_budget.plan_texel_budget(c, "web")
    assert p["steps"], p
    order = [bake_budget.LEVER_ORDER.index(s["lever"].rsplit(".", 1)[1]) for s in p["steps"]]
    assert order == sorted(order), [s["lever"] for s in p["steps"]]
    assert all(s["lever"].rsplit(".", 1)[1] != "foliage" for s in p["steps"])
    totals = [p["before_m"]] + [s["after_m"] for s in p["steps"]]
    assert all(b < a for a, b in zip(totals, totals[1:])), totals
    assert p["after_m"] == totals[-1] and p["within"] and p["after_m"] <= 1.0
    for s in p["steps"]:
        assert s["to"] == [s["from"][0] / 2, s["from"][1] / 2], s
        assert s["because"].startswith("web texels ") and " > 1 M, now " in s["because"], s["because"]
    for r in p["rows"]:
        t = r["metrics"]["target_res"]
        assert is_pow2(t) and bake_budget.LIGHTMAP_MIN <= t <= bake_budget.LIGHTMAP_MAX, r
        assert r["action"] in ("lower_res", "raise_res") and t != r["metrics"]["res"]
    assert {r["action"] for r in p["rows"]} == {"lower_res"}        # Serre: every resized lightmap gets smaller
    rows = bake_budget.rule_texel_budget(c)
    web = next(r for r in rows if r["scope"] == "web")
    assert web["severity"] == "warn" and web["metrics"]["plan"]["steps"] == p["steps"]
    assert "structure 16-40 -> 8-20" in web["reason"], web["reason"]
    json.dumps(web["metrics"])                                      # JSON-safe (no Unreal refs, no int keys)
    assert next(r for r in rows if r["scope"] == "apk")["severity"] == "info"


def test_registered_into_bake_rules():
    for rule in bake_budget.RULES:
        assert bake_rules.RULES.count(rule) == 1
    assert bake_rules.RULES.index(bake_budget.rule_texel_budget) < bake_rules.RULES.index(bake_rules.rule_texel_total)
    assert "density" in bake_rules.CATEGORY_LABEL
    res = bake_rules.audit(mini())
    assert sum(1 for r in res["rows"] if r["rule"] == "texel-budget") == 2
    assert sum(1 for r in res["rows"] if r["rule"] == "texel-total") == 1


def _scene_ctx():
    c = bake_rules.load(str(SCENE), CFG)
    c.world_facts["scene"]["web_trim"] = {"max_tris": 20000, "play_plant_lod": 2}
    return c


def test_lod_uv_follow_only_where_the_trim_swaps():
    """New facts (scene_facts records web_trim's settings and {"lod", "follow"} per swapped mesh): a mesh under
    max_tris is never swapped by the trim, so its LOD UVs do not matter; over it, the LOD checked is reported."""
    c = _scene_ctx()
    c.world_facts["scene"]["lod_uv_follow"] = {"/Game/Scene/Statue.Statue": {"lod": 2, "follow": False}}
    assert bake_rules_scene.rule_lod_uv_follow(c) == []                         # Statue: 8,000 triangles
    c.meshes["/Game/Scene/Statue.Statue"].set("num_tris", 45000)
    rows = bake_rules_scene.rule_lod_uv_follow(c)
    assert [(r["label"], r["metrics"]["lod"], r["action"]) for r in rows] == [("Statue", 2, "lod_uv_copy")]
    assert rows[0]["reason"].startswith("LOD2's lightmap UVs do not follow LOD0's"), rows[0]["reason"]
    statue = next(cf for cf in c.components if cf["label"] == "Statue")
    statue["foliage"] = True                                                    # plants: never (no lightmap)
    assert bake_rules_scene.rule_lod_uv_follow(c) == []
    statue["foliage"] = False
    c.world_facts["scene"]["web_trim"]["max_tris"] = 50000                      # the owner's intake "web" max_tris
    assert bake_rules_scene.rule_lod_uv_follow(c) == []
    c.world_facts["scene"]["lod_uv_follow"] = {"/Game/Scene/Statue.Statue": {"lod": 1, "follow": True}}
    c.world_facts["scene"]["web_trim"]["max_tris"] = 20000
    assert bake_rules_scene.rule_lod_uv_follow(c) == []


def test_lod_uv_follow_candidates_on_serre():
    """Serre_GRP01's multi-LOD lightmapped meshes vs those the trim actually swaps (LOD0 over 20,000 triangles)."""
    c = serre()
    old = sum(1 for cf in c.components if bake_rules._baked_single(cf) and (cf["mf"].lods or 1) > 1)
    new = sum(1 for cf in c.components if bake_rules_scene._trim_swaps(cf, bake_rules_scene.WEB_MAX_TRIS))
    assert new < old and (old, new) == (220, 3), (old, new)



# Step 3f facts as scene_facts records them (bake_rules.lod_follow_of, 400 sampled triangles), measured headless on
# copies of Serre_GRP01's meshes on 2026-12-11 (gate 3f): Rock_5's imported LOD1-3 against its regenerated LOD0,
# Cabinet_028's LODs (uv_serre_3e.json.gz), Bridge_01's LODs (already following).
FACTS_3F = {
    "/Game/TM/Serre_GRP01/serre/Geometries/Rock_5.Rock_5": {
        "lods": {"1": {"follows": False, "off": 0.9907}, "2": {"follows": False, "off": 0.9777},
                 "3": {"follows": False, "off": 1.0}}, "lod": None, "follow": None},
    "/Game/TM/Serre_GRP01/serre/Geometries/Cabinet_028.Cabinet_028": {
        "lods": {"1": {"follows": True, "off": 0.0145}, "2": {"follows": False, "off": 0.4106},
                 "3": {"follows": False, "off": 0.9974}, "4": {"follows": False, "off": 0.9996}},
        "lod": None, "follow": None},
    "/Game/TM/Serre_GRP01/serre/Geometries/Bridge_01.Bridge_01": {
        "lods": {"1": {"follows": True, "off": 0.0018}, "2": {"follows": True, "off": 0.0046},
                 "3": {"follows": True, "off": 0.0225}}, "lod": None, "follow": None},
}


def _ctx_3f():
    c = serre()
    c.world_facts["scene"] = {"comps": [None] * len(c.components), "materials": {}, "lod_uv_follow": FACTS_3F,
                              "web_trim": {"max_tris": 20000, "play_plant_lod": 2}}
    return c


def test_lod_uv_follow_every_lightmapped_lod_3f():
    """Step 3f: Lightmass bakes and rates every LOD (notes "3e": Rock_5's 1.6 / 1.1 % came with its untouched LOD1-3),
    so the rule fires on every lightmapped mesh with a LOD that does not follow LOD0, not only where the web trim
    swaps: Rock_5 and Cabinet_028, ONE row per mesh (two components each: "(x 2 components)", counted once as a fix),
    LOD lists from the facts, warn, scope both, action lod_uv_copy, the mesh's baked resolutions for the action.
    Bridge_01 (every LOD follows) and the mesh Rock_5_2 (not in these facts: its component Rock_5_3) stay quiet; the
    run is never stopped (no fail row)."""
    c = _ctx_3f()
    rows = bake_rules_scene.rule_lod_uv_follow(c)
    got = sorted((r["label"], tuple(r["metrics"]["lods"]), r["category"], r["severity"], r["scope"], r["action"],
                  tuple(r["metrics"]["mesh_res"]), r["metrics"]["components"]) for r in rows)
    assert got == [("Cabinet_028", (2, 3, 4), "uv_layout", "warn", "both", "lod_uv_copy", (32,), 2),
                   ("Rock_5", (1, 2, 3), "uv_layout", "warn", "both", "lod_uv_copy", (64,), 2)], got
    r = next(r for r in rows if r["label"] == "Rock_5")
    assert r["reason"].startswith("LOD1, LOD2, LOD3's lightmap UVs do not follow LOD0's: Lightmass bakes every LOD") \
        and r["reason"].endswith(" (x 2 components)"), r["reason"]
    assert r["metrics"]["overlap_max"] == CFG["overlap_max"] and r["metrics"]["off_share"] == {1: 0.9907, 2: 0.9777,
                                                                                               3: 1.0}
    assert bake_rules.gate(rows) == [] and not r["metrics"]["regen"]
    # one row per mesh: run_actions counts ONE fix for Rock_5's two components
    calls = []
    for x in rows:
        x["component"] = object()
    n, failures = bake_rules.run_actions(rows, {"lod_uv_copy": lambda x: calls.append(x["label"])})
    assert (n, failures, sorted(calls)) == (2, [], ["Cabinet_028", "Rock_5"]), (n, failures, calls)
    # the trim's case keeps the web wording: Rock_5 over max_tris, the trim drawing its LOD2
    c = _ctx_3f()
    c.meshes["/Game/TM/Serre_GRP01/serre/Geometries/Rock_5.Rock_5"].set("num_tris", 45000)
    FACTS_3F["/Game/TM/Serre_GRP01/serre/Geometries/Rock_5.Rock_5"].update(lod=2, follow=False)
    try:
        web = [r for r in bake_rules_scene.rule_lod_uv_follow(c) if r["mesh_name"] == "Rock_5"]
    finally:
        FACTS_3F["/Game/TM/Serre_GRP01/serre/Geometries/Rock_5.Rock_5"].update(lod=None, follow=None)
    assert [(r["category"], r["scope"], r["metrics"]["lod"]) for r in web] == [("web", "both", 2)], web
    assert web[0]["reason"].startswith("LOD2's lightmap UVs do not follow LOD0's: the web export draws LOD2 without") \
        and web[0]["reason"].endswith("; Lightmass also bakes LOD1, LOD2, LOD3 on them (x 2 components)"), \
        web[0]["reason"]
    # out of the bake: a Force volumetric component or a plant has no LOD mapping to fix
    c = _ctx_3f()
    for cf in c.components:
        if cf["mesh_name"] == "Cabinet_028":
            cf["lightmap_type"] = "volumetric"
    assert {r["mesh_name"] for r in bake_rules_scene.rule_lod_uv_follow(c)} == {"Rock_5"}
    assert bake_rules_scene.rule_lod_uv_follow(bake_rules.load(str(SERRE), CFG)) == []      # no 3f facts recorded


def test_lod_uv_follow_after_a_regen_this_run():
    """The facts are measured BEFORE this run's regen_uvs rewrites LOD0, so a LOD that followed the old LOD0 will
    not follow the new one: a multi-LOD mesh with a regen_uvs row this run (here: lightmap UVs outside 0..1, rule
    uv-range) gets its lod-uv-follow row for EVERY LOD, facts or not (Cabinet_028: LOD1 followed the old LOD0;
    Rock_5_2: not in the facts at all), with metrics regen True; run_actions runs it after the regen."""
    c = _ctx_3f()
    for k in ("/Game/TM/Serre_GRP01/serre/Geometries/Cabinet_028.Cabinet_028",
              "/Game/TM/Serre_GRP01/serre/Geometries/Rock_5_2.Rock_5_2"):
        c.meshes[k].set("uv_range_ok", False)
    rows = {r["mesh_name"]: r for r in bake_rules_scene.rule_lod_uv_follow(c)}
    assert sorted(rows) == ["Cabinet_028", "Rock_5", "Rock_5_2"], sorted(rows)
    assert (rows["Cabinet_028"]["metrics"]["lods"], rows["Cabinet_028"]["metrics"]["regen"]) == ([1, 2, 3, 4], True)
    assert (rows["Rock_5_2"]["metrics"]["lods"], rows["Rock_5_2"]["label"]) == ([1, 2, 3], "Rock_5_3")
    assert rows["Cabinet_028"]["reason"].startswith("LOD0's lightmap UVs are regenerated this run (regen_uvs): LOD1, "
                                                    "LOD2, LOD3, LOD4 must follow the new layout"), \
        rows["Cabinet_028"]["reason"]
    assert not rows["Rock_5"]["metrics"]["regen"]
    # the order: every lod_uv_copy after the regen_uvs rows, whatever order the report gave them
    audit_rows = [r for r in bake_rules.audit(c)["rows"] if r["action"] in ("regen_uvs", "lod_uv_copy")]
    for x in audit_rows:
        x["component"] = object()
    order = []
    bake_rules.run_actions(sorted(audit_rows, key=lambda x: x["action"] != "lod_uv_copy"),
                           {a: (lambda x, a=a: order.append((a, x["mesh_name"]))) for a in ("regen_uvs",
                                                                                            "lod_uv_copy")})
    acts = [a for a, _m in order]
    assert "regen_uvs" in acts and acts.index("lod_uv_copy") > max(i for i, a in enumerate(acts) if a == "regen_uvs"), \
        order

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
