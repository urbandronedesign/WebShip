"""Bake rules (webship/bake_rules.py) on recorded facts, no Unreal. Run with the engine Python:

    python Tests/test_bake_rules.py

Fixture: fixtures/bake_facts_mini.json, hand-made: one component per rule, with the Serre_GRP01 cases (December 2026)
that each cost a 20 min to 2 h bake: instanced grass with per-instance lightmaps, a lightmapped instancer whose mesh
has a collapsed lightmap layout (Rock_5: Lightmass said 14 % overlapping; the case the old audit skipped), a 10 cm
can, a person, NaN UVs, a shed outside the importance volume; and the step-3 UV rules (wrapping, tiny islands,
utilisation, stretch, degenerate triangles, padding). The UV measures themselves: Tests/test_bake_uv.py.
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
    # before on every profile); overlap_max is 5 % in every profile since step 3 (the fallback keeps the old 10 %)
    for name in profiles.names():
        b = profiles.load(name)["bake"]
        assert set(b) == set(profiles.BAKE_FALLBACK), (name, set(b) ^ set(profiles.BAKE_FALLBACK))
        for new in profiles.LIGHTING_BAKE_KEYS.values():
            assert b[new] == profiles.BAKE_FALLBACK[new] == defaults[next(o for o, n in
                                                                          profiles.LIGHTING_BAKE_KEYS.items()
                                                                          if n == new)], (name, new)
        assert b["overlap_max"] == 0.05, name


def test_bake_settings_precedence():
    assert profiles.bake_settings(None, {})["overlap_max"] == 0.05            # no profile: the fallback (step 3)
    assert CFG["overlap_max"] == 0.05 and CFG["texel_budget_m"] == {"web": 24, "apk": 16}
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
    assert fired(rows, "uv-overlap") == ["Table_07"]
    assert fired(rows, "uv-range") == ["Crate_Wrapped"]
    assert fired(rows, "uv-islands-tiny") == ["Fence_Thin", "WS_Inst_Rock_5"]
    assert fired(rows, "uv-utilisation") == ["Bin_Sparse"]
    assert fired(rows, "uv-stretch") == ["Sign_Stretched"]
    assert fired(rows, "degenerate-tris") == ["Rug_Frayed", "Tarp_Torn"]
    assert fired(rows, "padding") == ["(level)"]                 # one world row for the level
    assert fired(rows, "outside-importance-volume") == ["Far_Shed"]
    assert fired(rows, "texel-total") == [""]
    quiet = {"Wall_A", "Wall_B", "Chair_Movable", "Statue_Volumetric", "Grass_Movable", "WS_Inst_Bench"}
    # (the density rule, bake_budget.py, resizes the walls' lightmaps: Tests/test_bake_budget.py checks those rows)
    loud = {r["label"] for r in rows if r["rule"] not in ("density", "instancer-web")}
    assert not quiet & loud, quiet & loud
    # one action-bearing row per component at most
    acted = [r["label"] for r in rows if r["action"] and r["index"] is not None]
    assert len(acted) == len(set(acted)) == 10, acted


def test_serre_instanced_collapse_is_reported():
    """Rock_5 on Serre_GRP01: a lightmapped instancer the old audit `continue`d past; Lightmass said "overlapping by
    14.2 %", which is a collapsed layout (charts shrunk to sub-texel dots): uv-islands-tiny, regen_uvs."""
    rows = bake_rules.audit(ctx())["rows"]
    r = next(r for r in rows if r["rule"] == "uv-islands-tiny" and r["label"] == "WS_Inst_Rock_5")
    assert r["severity"] == "warn" and r["scope"] == "both" and r["category"] == "bad_uvs" and r["action"] == "regen_uvs"
    assert r["reason"].startswith("collapsed lightmap layout: 1.2% of the map used, 92% of the surface"), r["reason"]
    assert r["metrics"]["tiny_share"] == 0.917 and r["metrics"]["limit"] == bake_rules.TINY_SHARE_MAX
    assert not [x for x in rows if x["rule"] == "uv-overlap" and x["label"] == "WS_Inst_Rock_5"]   # 0.9 %: real overlap
    t = next(r for r in rows if r["rule"] == "uv-overlap")
    assert t["metrics"]["overlap"] == 0.12 and t["metrics"]["grid"] == 256 and t["action"] == "regen_uvs", t
    # the threshold is data: at 13 % the 12 % table is not over
    assert fired(bake_rules.audit(ctx(profiles.bake_settings("interior", {"overlap_max": 0.13})))["rows"],
                 "uv-overlap") == []


def test_uv_rule_actions_and_metrics():
    rows = {(r["label"], r["rule"]): r for r in bake_rules.audit(ctx())["rows"]}
    f = rows[("Fence_Thin", "uv-islands-tiny")]       # not collapsed, not sized by the density rule: one power of two up
    assert f["action"] == "raise_res" and f["metrics"]["target_res"] == 64 and f["metrics"]["tiny_share"] == 0.75, f
    b = rows[("Bin_Sparse", "uv-utilisation")]        # 20 % used: 128 keeps 57 texels/m, over the prop band's 8
    assert (b["severity"], b["action"], b["metrics"]["target_res"]) == ("info", "lower_res", 128), b
    s_ = rows[("Sign_Stretched", "uv-stretch")]       # advisory
    assert s_["action"] is None and s_["severity"] == "info" and s_["metrics"]["stretch_p90_p10"] == 7.5
    assert rows[("Tarp_Torn", "degenerate-tris")]["severity"] == "fail"            # 30 % > DEGENERATE_FAIL
    assert rows[("Rug_Frayed", "degenerate-tris")]["severity"] == "warn"           # 2 %
    p = rows[("(level)", "padding")]
    assert p["action"] == "set_min_lightmap_res" and p["index"] is None and p["metrics"]["meshes"] == [
        {"mesh": "/Game/TM/Mini/Kids_Game.Kids_Game", "name": "Kids_Game", "min_lm_res": 64, "target_min_res": 32}], p
    assert p["reason"] == "lightmap UVs packed for a finer grid: 1 mesh packed for 64 and lit at 32", p["reason"]
    # regen_uvs packs for the smallest resolution the mesh WILL have: the density rule takes Table_07 to 32
    assert rows[("Table_07", "uv-overlap")]["metrics"]["mesh_res"] == [32, 128]
    # the profile's min_lightmap_resolution is the floor: at 64 nothing is padded any more
    assert fired(bake_rules.audit(ctx(profiles.bake_settings("interior", {"min_lightmap_resolution": 64})))["rows"],
                 "padding") == []
    # at lightmap_max, a plain component goes volumetric instead of up
    top = bake_rules.audit(ctx(profiles.bake_settings("interior", {}) | {"lightmap_max": 32}))["rows"]
    assert next(r for r in top if r["label"] == "Fence_Thin" and r["rule"] == "uv-islands-tiny")["action"] == "volumetric"


def test_uv_rows_one_per_mesh():
    """Datasmith places one mesh dozens of times: a mesh-level row (regen_uvs / no action) is one row per (mesh, rule)
    with the count, the instances and the resolution range; a component-level action keeps one row per component,
    suffixed so the report reads them as a group."""
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    comps = {c["label"]: c for c in d["components"]}
    for label, res in (("Crate_Wrapped", 32), ("Crate_Wrapped", 128), ("Fence_Thin", 32)):
        d["components"].append(dict(comps[label], label=f"{label}_{res}_copy", res=res))
    rows = bake_rules.audit(bake_rules.facts_from_json(d, CFG))["rows"]
    crate = [r for r in rows if r["rule"] == "uv-range"]
    assert len(crate) == 1 and crate[0]["label"] == "Crate_Wrapped", crate
    m = crate[0]["metrics"]
    assert (m["components"], m["instances_total"], m["res_min"], m["res_max"], m["mesh_res"]) == (3, 3, 32, 128,
                                                                                                    [32, 64, 128]), m
    assert crate[0]["reason"].endswith("(x 3 components)")
    fence = [r for r in rows if r["rule"] == "uv-islands-tiny" and r["mesh_name"] == "Fence"]
    assert [r["label"] for r in fence] == ["Fence_Thin", "Fence_Thin_32_copy"], fence
    assert all(r["action"] == "raise_res" and r["reason"].endswith("(x 2 components)") for r in fence)


class _FakeMesh:
    def __init__(self, name, tris=100):
        self.name, self.tris = name, tris

    def get_num_triangles(self, lod):
        return self.tris

    def get_path_name(self):
        return f"/Game/{self.name}.{self.name}"

    def get_name(self):
        return self.name


def _regen_harness(before, after, saved=True, regen=None):
    """act_regen_uvs with Unreal replaced: scores per call (before, then after), a restore that records and raises,
    a save that returns `saved`; `regen(res, info)` stands in for the generation (fills info, may raise). Returns
    (log, restore it)."""
    log = []
    scores = iter([before, after])
    orig = (bake_rules._uv_scores, bake_rules.regen_lightmap_uvs, bake_rules.MeshFacts, bake_rules.unreal)

    def restore(why, exc=RuntimeError):
        log.append(("restore", why))
        raise exc(why)

    class FakeUnreal:
        class EditorAssetLibrary:
            @staticmethod
            def save_loaded_asset(mesh, only_dirty):
                log.append(("save", mesh.get_name()))
                return saved

    bake_rules._uv_scores = lambda mf, resolutions, k: (log.append(("measure", list(resolutions))), next(scores))[1]
    def fake_regen(mesh, res, k=2, info=None, overlap_max=None, tiny_res=None):
        log.append(("regen", res))
        if info is not None:
            info["tiny_res_asked"] = tiny_res
        if regen:
            regen(res, info)
        return restore
    bake_rules.regen_lightmap_uvs = fake_regen
    bake_rules.MeshFacts = lambda key, mesh: None
    bake_rules.unreal = FakeUnreal

    def undo():
        bake_rules._uv_scores, bake_rules.regen_lightmap_uvs, bake_rules.MeshFacts, bake_rules.unreal = orig
    return log, undo


def _uvrow(rule, mesh, res_list, limit, label="A"):
    r = bake_rules.row({"label": label, "instances": 1, "res": res_list[-1], "_mesh": mesh}, 1, rule, "bad_uvs",
                       "warn", "both", "why", "regen_uvs", {"limit": limit, "mesh_res": res_list})
    return r


def test_regen_saves_only_an_improvement():
    mesh = _FakeMesh("Rock")
    s = lambda ov, tiny: {"uv-overlap": ov, "uv-islands-tiny": tiny, "uv-range": 0.0, "uv-stretch": 2.0}  # noqa: E731
    # packed at the SMALLEST resolution, re-measured at each; better but still over at 32 -> that row "fail"
    log, undo = _regen_harness({32: s(0.2, 0.9), 128: s(0.1, 0.5)}, {32: s(0.08, 0.1), 128: s(0.01, 0.0)})
    try:
        bake_rules._REGEN_DONE.clear()
        r1 = _uvrow("uv-overlap", mesh, [32, 128], 0.05)
        r2 = _uvrow("uv-islands-tiny", mesh, [32, 128], 0.4, label="B")
        bake_rules.act_regen_uvs(r1)
        bake_rules.act_regen_uvs(r2)                   # same mesh: no second regen, its own outcome from the re-measure
        assert log == [("measure", [32, 128]), ("regen", 32), ("measure", [32, 128]), ("save", "Rock")], log
        assert r1["severity"] == "fail" and "0.08 at 32" in r1["reason"], r1
        assert r2["severity"] == "warn", r2
    finally:
        undo()
    # not lower -> restored, not saved, NO error: every row of the mesh "fail" (fix in the source), no retry
    log, undo = _regen_harness({64: s(0.2, 0.9)}, {64: s(0.3, 0.9)})
    try:
        bake_rules._REGEN_DONE.clear()
        for rule in ("uv-overlap", "uv-islands-tiny"):
            r = _uvrow(rule, mesh, [64], 0.05)
            bake_rules.act_regen_uvs(r)
            assert r["severity"] == "fail" and r["not_fixed"], r
            assert "original kept" in r["reason"] and r["reason"].endswith(": fix in the source"), r["reason"]
        assert [x[0] for x in log] == ["measure", "regen", "measure", "restore"], log
    finally:
        undo()
    # improved but the save fails (read-only): restored, raises naming the asset
    log, undo = _regen_harness({64: s(0.2, 0.9)}, {64: s(0.0, 0.0)}, saved=False)
    try:
        bake_rules._REGEN_DONE.clear()
        try:
            bake_rules.act_regen_uvs(_uvrow("uv-overlap", mesh, [64], 0.05))
            raise AssertionError("no error")
        except RuntimeError as e:
            assert "cannot save /Game/Rock.Rock" in str(e), e
        assert [x[0] for x in log] == ["measure", "regen", "measure", "save", "restore"], log
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


def test_regen_generator_by_resolution():
    """Gate 2026-12-11, a copy of Rock_5 (13,998 triangles) at 64: xatlas gave 1,000 charts, all sub-texel on 4,096
    texels. Over res^2 / 8 triangles -> PatchBuilder, (res / 8)^2 patches clamped to 6..256; under it xatlas. Over
    res^2 / 2 even 6 patches cannot work: packed for the largest of mesh_res (the density rule's target)."""
    assert bake_rules.uv_generator(13998, 64) == ("patchbuilder", 64)
    assert bake_rules.uv_generator(512, 64) == ("xatlas", None) and bake_rules.uv_generator(513, 64)[0] == "patchbuilder"
    assert bake_rules.uv_generator(5000, 16) == ("patchbuilder", 6) and bake_rules.uv_generator(10 ** 6, 512)[1] == 256
    assert bake_rules.regen_pack_res(13998, [64]) == (64, False)            # nothing bigger to pack for
    assert bake_rules.regen_pack_res(13998, [64, 256]) == (256, True)
    assert bake_rules.regen_pack_res(2048, [64, 256]) == (64, False)        # 64^2 / 2: still fits at 64
    # step 3e: stepping up through the resolutions, the first one PatchBuilder's charts fit (5,468 triangles:
    # DishCabinet01Washer), not straight to the largest; none fits -> the largest
    assert bake_rules.regen_pack_res(5468, [32, 128, 512]) == (128, True)
    assert bake_rules.regen_pack_res(5468, [32]) == (32, False)
    assert bake_rules.regen_pack_res(10 ** 6, [32, 64]) == (64, True)


_QUAD = ([(0.0, 0.0, 1.0, 0.0, 1.0, 1.0), (0.0, 0.0, 1.0, 1.0, 0.0, 1.0)],
         [(0, 0, 0, 100, 0, 0, 100, 100, 0), (0, 0, 0, 100, 100, 0, 0, 100, 0)])   # one island, the whole map


def _dots(n=50):
    """n separate charts, each a 0.001-UV triangle: sub-texel at 64 (2 x 2 texels = 0.001 UV^2), 100 % tiny."""
    uvs = [(i * 0.01, 0.0, i * 0.01 + 0.001, 0.0, i * 0.01, 0.001) for i in range(n)]
    pos = [(i * 1000, 0, 0, i * 1000 + 100, 0, 0, i * 1000, 100, 0) for i in range(n)]
    return uvs, pos


def _gen_harness(layouts):
    """_generate_lightmap_uvs with Unreal replaced: each generator call logged with its options, each in-memory read
    returns the next of `layouts`. Returns (log, undo)."""
    log = []
    reads = iter(layouts)
    orig = (bake_rules.unreal, bake_rules.read_lightmap_triangles)

    class Opts:
        def __init__(self):
            self.props = {}

        def set_editor_property(self, k, v):
            self.props[k] = v

    class FakeUnreal:
        GeometryScriptPatchBuilderOptions = GeometryScriptXAtlasOptions = GeometryScriptRepackUVsOptions = Opts

        class GeometryScript_UVs:
            @staticmethod
            def auto_generate_x_atlas_mesh_u_vs(dm, ch, o):
                log.append(("xatlas", ch))

            @staticmethod
            def auto_generate_patch_builder_mesh_u_vs(dm, ch, o):
                log.append(("patchbuilder", ch, dict(o.props, packing_options=o.props["packing_options"].props)))

            @staticmethod
            def repack_mesh_u_vs(dm, ch, o):
                log.append(("repack", o.props["target_image_width"]))

    bake_rules.unreal = FakeUnreal
    bake_rules.read_lightmap_triangles = lambda dm, ch: next(reads)

    def undo():
        bake_rules.unreal, bake_rules.read_lightmap_triangles = orig
    return log, undo


def test_regen_patchbuilder_for_a_dense_mesh():
    # 13,998 triangles at 64 -> PatchBuilder, 64 patches, merging raised, packed for 64; good first time: kept
    log, undo = _gen_harness([_QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 13998, 2, info)
        assert [x[0] for x in log] == ["patchbuilder", "repack"], log
        o = log[0][2]
        assert o["initial_patch_count"] == 64 and o["min_patch_size"] == 13998 // 256, o
        assert o["patch_merging_metric_thresh"] == 3.0 and o["patch_merging_angle_thresh"] == 90.0, o
        assert o["auto_pack"] is True and o["respect_input_groups"] is False, o
        assert o["packing_options"]["target_image_width"] == 64 and log[1] == ("repack", 64), log
        assert (info["generator"], info["patches"]) == ("patchbuilder", 64), info
        assert info["tried"] == [{"generator": "patchbuilder", "patches": 64, "islands": 1, "tiny_share": 0.0,
                                  "overlap": 0.0}], info
        assert info["generated"] == {"islands": 1, "utilisation": 1.0}, info
    finally:
        undo()
    # still collapsed -> once more at half the count; kept
    log, undo = _gen_harness([_dots(), _QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 13998, 2, info)
        assert [x[2]["initial_patch_count"] for x in log if x[0] == "patchbuilder"] == [64, 32], log
        assert (info["generator"], info["patches"]) == ("patchbuilder", 32), info
        assert info["tried"][0] == {"generator": "patchbuilder", "patches": 64, "islands": 50, "tiny_share": 1.0,
                                    "overlap": 0.0, "rejected": "tiny"}
    finally:
        undo()
    # collapsed twice -> UVCollapsed naming both tries; nothing else tried (6 patches at 16: retry at 4, not 3)
    log, undo = _gen_harness([_dots(), _dots()])
    try:
        info = {}
        try:
            bake_rules._generate_lightmap_uvs(None, 1, 16, 5000, 2, info)
            raise AssertionError("no error")
        except bake_rules.UVCollapsed as e:
            assert "PatchBuilder 6 patches then PatchBuilder 4 patches" in str(e) and "fix in the source" in str(e), e
        assert [x[0] for x in log] == ["patchbuilder", "repack"] * 2 and "generator" not in info, log
    finally:
        undo()


def _grid(n=16, side=0.05):
    """n x n separate square charts of side x side UV (3D squares far apart): at 32 each is 1.6 x 1.6 texels (tiny
    under 2 x 2), at 128 6.4 x 6.4 (not tiny)."""
    uvs, pos = [], []
    for i in range(n):
        for j in range(n):
            u, v, z = i / n, j / n, (i * n + j) * 1000
            uvs += [(u, v, u + side, v, u + side, v + side), (u, v, u + side, v + side, u, v + side)]
            pos += [(0, 0, z, 100, 0, z, 100, 100, z), (0, 0, z, 100, 100, z, 0, 100, z)]
    return uvs, pos


def test_regen_judged_at_the_baked_resolution():
    """Step 3e (Serre_GRP01 2026-12-11): a layout packed for a bigger map than the one a component is baked at was
    saved although it was 85 % tiny at the baked 32 px (DishCabinet01Washer); the next audit only informed, the bake
    warned 32.3 %. The tiny share is judged at tiny_res (the smallest baked resolution), not at the packing res."""
    log, undo = _gen_harness([_grid()])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 128, 100, 2, info)          # judged at 128: kept
        assert info["generator"] == "xatlas" and info["tried"][0]["tiny_share"] == 0.0, info
    finally:
        undo()
    log, undo = _gen_harness([_grid(), _grid(), _grid(), _grid()])
    try:
        info = {}
        try:
            bake_rules._generate_lightmap_uvs(None, 1, 128, 100, 2, info, 0.05, 32)
            raise AssertionError("no error")
        except bake_rules.UVCollapsed as e:
            assert "still collapsed at 32" in str(e), e
        assert all(t["tiny_share"] == 1.0 and t["tiny_res"] == 32 and t["rejected"] == "tiny" for t in info["tried"])
    finally:
        undo()


def test_regen_asks_for_the_smallest_resolution():
    mesh = _FakeMesh("Dish")
    s = lambda tiny: {"uv-overlap": 0.0, "uv-islands-tiny": tiny, "uv-range": 0.0, "uv-stretch": 2.0}  # noqa: E731
    log, undo = _regen_harness({32: s(0.85), 128: s(0.11)}, {32: s(0.1), 128: s(0.0)})
    try:
        bake_rules._REGEN_DONE.clear()
        r = _uvrow("uv-islands-tiny", mesh, [32, 128], 0.4)
        bake_rules.act_regen_uvs(r)
        assert r["severity"] == "warn" and r["metrics"]["pack_res"] == 32, r
        assert bake_rules._REGEN_DONE[mesh.get_path_name()]["info"]["tiny_res_asked"] == 32
    finally:
        undo()


def test_regen_xatlas_for_a_light_mesh():
    log, undo = _gen_harness([_QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 400, 2, info)
        assert log == [("xatlas", 1), ("repack", 64)], log
        assert (info["generator"], info["patches"]) == ("xatlas", None), info
    finally:
        undo()
    # xatlas collapsed -> PatchBuilder at the resolution's count
    log, undo = _gen_harness([_dots(), _QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 400, 2, info)
        assert [x[0] for x in log] == ["xatlas", "repack", "patchbuilder", "repack"], log
        assert (info["generator"], info["patches"]) == ("patchbuilder", 64), info
    finally:
        undo()


def test_regen_metrics_carry_the_generator():
    s = lambda ov, tiny: {"uv-overlap": ov, "uv-islands-tiny": tiny, "uv-range": 0.0, "uv-stretch": 2.0}  # noqa: E731

    def pb(res, info):
        info.update(generator="patchbuilder", patches=64,
                    tried=[{"generator": "patchbuilder", "patches": 64, "islands": 60, "tiny_share": 0.1}])
    log, undo = _regen_harness({64: s(0.0, 0.9)}, {64: s(0.0, 0.1)}, regen=pb)
    try:
        bake_rules._REGEN_DONE.clear()
        r = _uvrow("uv-islands-tiny", _FakeMesh("Rock", tris=13998), [64], 0.4)
        bake_rules.act_regen_uvs(r)
        m = r["metrics"]
        assert (m["generator"], m["patches"], m["pack_res"]) == ("patchbuilder", 64, 64), m
        assert m["uv_tries"][0]["patches"] == 64 and r["severity"] == "warn", m
        assert "regenerated (PatchBuilder 64 patches, packed for 64)" in r["reason"], r["reason"]
    finally:
        undo()
    # too many triangles for the smallest resolution: packed for the largest of mesh_res, the reason says why
    log, undo = _regen_harness({64: s(0.0, 0.9), 256: s(0.0, 0.5)}, {64: s(0.0, 0.6), 256: s(0.0, 0.0)}, regen=pb)
    try:
        bake_rules._REGEN_DONE.clear()
        r = _uvrow("uv-islands-tiny", _FakeMesh("Rock", tris=13998), [64, 256], 0.4)
        bake_rules.act_regen_uvs(r)
        assert ("regen", 256) in log and r["metrics"]["pack_res"] == 256, log
        assert "packed for 256 (not 64: 13,998 triangles" in r["reason"] and r["severity"] == "fail", r["reason"]
    finally:
        undo()

    # every try collapsed: nothing written, the hard row "fail" with the tries in reason + metrics, raises
    def collapsed(res, info):
        info["tried"] = [{"generator": "patchbuilder", "patches": n, "islands": 1000, "tiny_share": 1.0}
                         for n in (64, 32)]
        raise bake_rules.UVCollapsed("still collapsed at 64 (...): fix in the source")
    log, undo = _regen_harness({64: s(0.0, 0.9)}, {64: s(0.0, 0.9)}, regen=collapsed)
    try:
        bake_rules._REGEN_DONE.clear()
        rows = [_uvrow(rule, _FakeMesh("Rock", tris=13998), [64], 0.4) for rule in ("uv-islands-tiny", "uv-overlap")]
        for r in rows:
            try:
                bake_rules.act_regen_uvs(r)
                raise AssertionError("no error")
            except RuntimeError as e:
                assert "UVCollapsed" in str(e), e
            assert r["severity"] == "fail" and "PatchBuilder 64 patches then PatchBuilder 32 patches" in r["reason"]
            assert [t["patches"] for t in r["metrics"]["uv_tries"]] == [64, 32], r["metrics"]
        assert [x[0] for x in log] == ["measure", "regen"], log           # no write, no re-measure, no retry
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


# ---- the volumetric fallback (Serre_GRP01, tm-step all, 2026-12-11: "3 of 13 bake changes failed" stopped the run on
# Kids_Game_P7Z and Group_2_2, collapsed after PatchBuilder, and Kids_Game_S25, 18 degenerate triangles dropped by the
# write). Only what the source must fix stops the run: a collapsed mesh goes volumetric, a 0.1 % drop is accepted.

_S = lambda ov, tiny: {"uv-overlap": ov, "uv-islands-tiny": tiny, "uv-range": 0.0, "uv-stretch": 2.0}  # noqa: E731


def _collapsed(res, info):
    info["tried"] = [{"generator": "patchbuilder", "patches": n, "islands": 1000, "tiny_share": 0.46}
                     for n in (64, 32)]
    raise bake_rules.UVCollapsed("still collapsed at 64 (...): fix in the source")


class _Comp:
    def __init__(self, name):
        self.name = name


def _fallback_row(rule, mesh, kinds, res_list=(64,), lightmap_max=1024):
    """A mesh-level regen row as _grouped_rows makes it: one target per component (kind single / inst)."""
    comps = [_Comp(f"C{n}") for n in range(len(kinds))]
    cfs = [{"label": f"Kid_{n}", "mesh_name": mesh.name, "instances": 1, "res": res_list[-1], "_mesh": mesh,
            "_component": c} for n, c in enumerate(comps)]
    r = bake_rules.row(cfs[0], 0, rule, "bad_uvs", "warn", "both", "collapsed lightmap layout", "regen_uvs",
                       {"limit": 0.4, "mesh_res": list(res_list), "lightmap_max": lightmap_max})
    r["targets"] = [bake_rules._target(n, cf, k) for n, (cf, k) in enumerate(zip(cfs, kinds))]
    return r, comps


def test_regen_collapsed_falls_back_to_volumetric():
    """(a) Kids_Game_P7Z: collapsed after PatchBuilder 64 then 32 -> its plain components go volumetric in the same
    run, warn, no aggregate error; the instancer covering the same mesh stays warn without action; the report labels
    them "(fallback)" under the UV category."""
    mesh = _FakeMesh("Kids_Game_P7Z", tris=85717)
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.9)}, regen=_collapsed)
    try:
        r, comps = _fallback_row("uv-islands-tiny", mesh, ["single", "single", "inst"])
        r2, _ = _fallback_row("uv-range", mesh, ["single"])           # the same mesh, a second hard rule, on the
        r2["component"] = r2["targets"][0]["_component"] = comps[1]   # component r's fallback already made volumetric
        vol = []
        rows = [r, r2]
        n = bake_rules.dispatch(rows, {"regen_uvs": bake_rules.act_regen_uvs,
                                       "volumetric": lambda x: vol.append(x["component"])})
        assert vol == comps[:2] and n == 2, (vol, n)            # each plain component once (r2's is deduped)
        assert [x[0] for x in log] == ["measure", "regen"], log  # one regen try for the mesh, no retry for r2
        assert bake_rules.fallback_count(rows) == 2
        assert len(rows) == 4 and all(x["severity"] == "warn" and x["fallback"] for x in rows), rows
        a, b, c = r, rows[2], rows[3]
        assert (a["action"], b["action"], c["action"]) == ("volumetric", "volumetric", None)
        assert (a["component"], b["component"], c["component"], r2["component"]) == tuple(comps) + (comps[1],)
        assert "PatchBuilder 64 patches then PatchBuilder 32 patches" in a["reason"], a["reason"]
        assert a["reason"].endswith("cannot fit a lightmap at 64: lit by the volumetric lightmap"), a["reason"]
        assert "an instancer" in c["reason"] and "Force volumetric" in c["reason"], c["reason"]
        assert b["category"] == c["category"] == "bad_uvs" and b["rule"] == "uv-islands-tiny"
        assert r2["action"] == "volumetric" and r2["fallback"] and not r2.get("fallback_applied")   # deduped
        with tempfile.TemporaryDirectory() as d:
            res = {"rows": rows, "summary": "", "by_severity": {}, "fails": bake_rules.gate(rows)}
            text = Path(bake_rules.write_report("/Game/M", res, os.path.join(d, "a.md"))).read_text(encoding="utf-8")
        assert "## Broken lightmap UVs: 4 (Force volumetric lightmap (fallback), none possible (instanced))" in text, text
        assert "| Kid_1 | Kids_Game_P7Z | uv-islands-tiny (warn) |" in text and "Nothing." in text, text
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


def test_regen_precheck_too_dense_goes_volumetric():
    """(b) More LOD0 triangles than lightmap_max^2 / 2: even PATCH_MIN patches are sub-texel on the biggest map the
    density target gives, so no generator is tried (and nothing measured): straight to the fallback."""
    mesh = _FakeMesh("Dense", tris=40000)                            # 256^2 / 2 = 32,768
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.9)})
    try:
        r, comps = _fallback_row("uv-islands-tiny", mesh, ["single"], lightmap_max=256)
        vol = []
        n, failures = bake_rules.run_actions([r], {"regen_uvs": bake_rules.act_regen_uvs,
                                                   "volumetric": lambda x: vol.append(x["component"])})
        assert (n, failures, vol) == (1, [], comps), (n, failures, vol)
        assert log == [], log                                       # no measure, no regen
        assert r["action"] == "volumetric" and r["severity"] == "warn", r
        assert "40,000 triangles: their charts cannot fit a lightmap even at 256 x 256" in r["reason"], r["reason"]
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()
    # just under: regenerated as usual
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.1)})
    try:
        r, _ = _fallback_row("uv-islands-tiny", _FakeMesh("Ok", tris=32768), ["single"], lightmap_max=256)
        bake_rules.act_regen_uvs(r)
        assert ("regen", 64) in log and r["action"] == "regen_uvs" and not r.get("fallback"), log
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


def test_write_check_tolerates_dropped_degenerates():
    """(c) Kids_Game_S25: 68,672 -> 68,654 triangles (the write drops degenerate ones) is the same look; slots must
    match exactly; more than 0.1 % dropped (or any added) is a change."""
    wc = bake_rules.write_check
    assert wc(["A", "B"], 68672, ["A", "B"], 68654) == (18, None)
    assert wc(["A"], 100000, ["A"], 99950) == (50, None)            # 0.05 %
    assert wc(["A"], 100000, ["A"], 100000) == (0, None)
    assert wc(["A"], 100000, ["A"], 99000)[1] and wc(["A"], 100, ["A"], 101)[1]
    assert wc(["A", "B"], 100, ["B", "A"], 100)[1] == "changed its material slots"
    # metrics + reason when a regen kept a drop
    def ok(res, info):
        info.update(generator="patchbuilder", patches=64, dropped_tris=50,
                    tried=[{"generator": "patchbuilder", "patches": 64, "islands": 60, "tiny_share": 0.1}])
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.1)}, regen=ok)
    try:
        bake_rules._REGEN_DONE.clear()
        r = _uvrow("uv-islands-tiny", _FakeMesh("S25", tris=100000), [64], 0.4)
        bake_rules.act_regen_uvs(r)
        assert r["metrics"]["dropped_tris"] == 50 and "the write dropped 50 degenerate triangles" in r["reason"], r
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


GENERATED = {"islands": 969, "utilisation": 0.3309}


def _write_harness(before, after, applied=True, same_uvs=False):
    """regen_lightmap_uvs itself with Unreal faked: the write leaves `after` triangles; a restore writes the original
    back; the render data re-read shows the generated layout when `applied`, else the old one (the engine ignored
    the write); `same_uvs`: the generators give back the layout the mesh has. Returns (mesh, writes, undo)."""
    import sys as _sys
    import types
    writes = []

    class Settings:
        def __init__(self, props=None):
            self.props = dict(props or {"generate_lightmap_u_vs": True})

        def get_editor_property(self, k):
            return self.props.get(k)

        def set_editor_property(self, k, v):
            self.props[k] = v

    class Mesh(_FakeMesh):
        def __init__(self):
            super().__init__("S25", before)
            self.build, self.ch, self.slots = Settings(), 1, ["Body", "Glass"]

        def get_num_triangles(self, lod):
            return after if writes and writes[-1] == "new" else before

        def get_editor_property(self, k):
            return self.ch

        def set_editor_property(self, k, v):
            self.ch = v

    class Lib:
        @staticmethod
        def get_lod_build_settings(mesh, lod):
            return Settings(mesh.build.props)

        @staticmethod
        def set_lod_build_settings(mesh, lod, s):
            mesh.build = Settings(s.props)

    class FakeUnreal:
        class GeometryScript_UVs:
            @staticmethod
            def set_num_uv_sets(dm, n):
                pass

        class GeometryScript_MeshQueries:
            @staticmethod
            def get_num_uv_sets(dm):
                return 4

    orig = (bake_rules.unreal, bake_rules._read_source_lod0, bake_rules._write_lod0, bake_rules._generate_lightmap_uvs,
            bake_rules._slot_names, _sys.modules.get("webship.prep"), bake_rules._uvs_on, bake_rules._render_layout)
    prep = types.ModuleType("webship.prep")
    prep._mesh_lib = lambda: Lib
    _sys.modules["webship.prep"] = prep
    bake_rules.unreal = FakeUnreal
    reads = iter(["orig", "copy"])                      # the original kept for restore(), then the one rewritten
    bake_rules._read_source_lod0 = lambda m: next(reads)
    bake_rules._write_lod0 = lambda m, dm: writes.append("new" if dm == "copy" else "orig")
    bake_rules._generate_lightmap_uvs = lambda dm, ch, res, tris, k, info, ov=None, tiny_res=None: info.update(
        generator="xatlas", generated=dict(GENERATED))
    bake_rules._slot_names = lambda m: list(m.slots)
    bake_rules._uvs_on = lambda dm, ch: [same_uvs] if same_uvs else [dm]   # "orig" / "copy": different layouts
    # what the render data shows after a write: the generated layout, unless the engine ignored the write
    bake_rules._render_layout = lambda m, ch: (dict(GENERATED) if writes and writes[-1] == "new" and applied
                                               else {"islands": 102, "utilisation": 0.3956})

    def undo():
        (bake_rules.unreal, bake_rules._read_source_lod0, bake_rules._write_lod0, bake_rules._generate_lightmap_uvs,
         bake_rules._slot_names, p, bake_rules._uvs_on, bake_rules._render_layout) = orig
        if p is None:
            _sys.modules.pop("webship.prep", None)
        else:
            _sys.modules["webship.prep"] = p
    return Mesh(), writes, undo


def test_regen_write_keeps_a_small_drop_and_restores_a_big_one():
    """(c) through regen_lightmap_uvs: 0.05 % dropped -> kept, info["dropped_tris"]; 1 % -> original written back,
    raises."""
    mesh, writes, undo = _write_harness(100000, 99950)
    try:
        info = {}
        bake_rules.regen_lightmap_uvs(mesh, 64, 2, info)
        assert writes == ["new"] and info["dropped_tris"] == 50, (writes, info)
    finally:
        undo()
    mesh, writes, undo = _write_harness(100000, 99000)
    try:
        info = {}
        try:
            bake_rules.regen_lightmap_uvs(mesh, 64, 2, info)
            raise AssertionError("no error")
        except RuntimeError as e:
            assert "changed its triangle count by -1,000" in str(e) and "100,000 -> " in str(e), e
        assert writes == ["new", "orig"] and mesh.ch == 1 and mesh.build.props["generate_lightmap_u_vs"], writes
        assert "dropped_tris" not in info
    finally:
        undo()


_OVER = ([(0.0, 0.0, 1.0, 0.0, 1.0, 1.0), (0.0, 0.0, 1.0, 0.0, 1.0, 1.0)],
         [(0, 0, 0, 100, 0, 0, 100, 100, 0), (500, 0, 0, 600, 0, 0, 600, 100, 0)])   # two charts on one spot: 100 %


def test_regen_rejects_an_overlapping_layout():
    """Serre_GRP01 2026-12-11: PatchBuilder folds its charts on thin / twisted meshes (Bridge_01 10.4 % real overlap
    at 128, Triangle_Net_01 74 % at 64), and the old generator measured only the tiny share, so it kept (and a run
    saved) them. Now a try over overlap_max is rejected too, and xatlas (no overlap) is tried last."""
    log, undo = _gen_harness([_OVER, _OVER, _QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 13998, 2, info, 0.05)
        assert [x[0] for x in log if x[0] != "repack"] == ["patchbuilder", "patchbuilder", "xatlas"], log
        assert [t.get("rejected") for t in info["tried"]] == ["overlap", "overlap", None], info
        assert info["tried"][0]["overlap"] == 1.0 and (info["generator"], info["patches"]) == ("xatlas", None), info
    finally:
        undo()
    # xatlas collapsed too -> UVCollapsed, "collapsed or overlapping", and the fallback reason says so
    log, undo = _gen_harness([_OVER, _OVER, _dots()])
    try:
        info = {}
        try:
            bake_rules._generate_lightmap_uvs(None, 1, 32, 24536, 2, info, 0.05)
            raise AssertionError("no error")
        except bake_rules.UVCollapsed as e:
            assert "still collapsed or overlapping at 32" in str(e) and "then xatlas" in str(e), e
        assert "generator" not in info and bake_rules._overlapped(info)
        r, _ = _fallback_row("uv-overlap", _FakeMesh("Rope", tris=24536), ["single"], res_list=(32,))
        info["pack_res"] = 32
        assert bake_rules._collapse_fallback(r, info) and "left them collapsed or overlapping" in r["fallback_why"]
    finally:
        undo()
    # no limit given: the first layout is kept, as before
    log, undo = _gen_harness([_OVER])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 13998, 2, info, None)
        assert info["generator"] == "patchbuilder" and len(info["tried"]) == 1, info
    finally:
        undo()


def test_regen_write_not_applied_or_unchanged():
    """Check the effect, not the call: the render data (what the bake reads) is re-read after the write and must
    show the generated layout, else restored + UVNotFixed; the generators giving back the layout the mesh already
    has (deterministic: an earlier run's own output) -> UVNotFixed before anything is written."""
    mesh, writes, undo = _write_harness(36030, 36030)
    try:
        info = {}
        bake_rules.regen_lightmap_uvs(mesh, 128, 2, info)
        assert writes == ["new"] and info["rendered"] == GENERATED, (writes, info)
    finally:
        undo()
    mesh, writes, undo = _write_harness(36030, 36030, applied=False)
    try:
        try:
            bake_rules.regen_lightmap_uvs(mesh, 128, 2, {})
            raise AssertionError("no error")
        except bake_rules.UVNotFixed as e:
            assert "the engine did not apply the written lightmap UVs" in str(e), e
        assert writes == ["new", "orig"] and mesh.build.props["generate_lightmap_u_vs"], writes   # restored
    finally:
        undo()
    mesh, writes, undo = _write_harness(36030, 36030, same_uvs=True)
    try:
        try:
            bake_rules.regen_lightmap_uvs(mesh, 128, 2, {})
            raise AssertionError("no error")
        except bake_rules.UVNotFixed as e:
            assert "already has" in str(e) and "nothing to write" in str(e), e
        assert writes == [], writes
    finally:
        undo()
    assert bake_rules.same_layout({"islands": 3, "utilisation": 0.40}, {"islands": 3, "utilisation": 0.405})
    assert not bake_rules.same_layout({"islands": 3, "utilisation": 0.40}, {"islands": 8, "utilisation": 0.40})
    assert not bake_rules.same_layout(None, {"islands": 3, "utilisation": 0.40})


def test_regen_not_fixed_is_a_source_side_fail():
    """Serre_GRP01 tm-step audit 2026-12-11: "3 of 9 bake changes failed" on Bridge_01 / Triangle_Net_01 /
    Rope_3D_Model_01, "uv-overlap is 0.1039 after regenerating (was 0.1039): original kept". Not an action error: the
    rows keep their metric and turn "fail" (fix in the source), every row of the mesh alike, no fix counted, no
    failure; the post-fix report carries them over the re-audit's plain warn, and tm_audit FAILs with "N source-side
    problems" naming them."""
    mesh = _FakeMesh("Bridge_01", tris=36030)
    log, undo = _regen_harness({128: _S(0.104, 0.0)}, {128: _S(0.104, 0.0)})
    try:
        bake_rules._REGEN_DONE.clear()
        r1, _ = _fallback_row("uv-overlap", mesh, ["single"], res_list=(128,))
        r2, _ = _fallback_row("uv-islands-tiny", mesh, ["single"], res_list=(128,))
        r2["component"] = _Comp("other")
        rows = [r1, r2]
        n, failures = bake_rules.run_actions(rows, {"regen_uvs": bake_rules.act_regen_uvs,
                                                    "volumetric": lambda x: None})
        assert (n, failures, len(rows)) == (0, [], 2), (n, failures, rows)
        assert [x[0] for x in log] == ["measure", "regen", "measure", "restore"], log    # one try for the mesh
        for r in rows:
            assert r["severity"] == "fail" and r["not_fixed"] and r["action"] == "regen_uvs", r
            assert "uv-overlap is 0.104 after regenerating (was 0.104" in r["reason"], r["reason"]
            assert r["reason"].endswith(": fix in the source") and not r.get("fallback"), r["reason"]
        assert bake_rules.gate(rows) == rows and bake_rules.fallback_count(rows) == 0
        # the re-audit sees the unchanged mesh as a plain warn with regen_uvs: the carried "fail" replaces it
        again = dict(r1, severity="warn", reason="overlap", not_fixed=False)
        res = {"rows": [again], "by_severity": {"warn": 1}, "fails": []}
        merged = bake_rules.with_carried(res, rows)
        assert [x["severity"] for x in merged["rows"]] == ["fail", "fail"] and len(merged["fails"]) == 2, merged
        ok, line = bake_rules.audit_outcome(0, 0, None, merged, "r.md")
        assert not ok and line.startswith("WEBSHIP_AUDIT FAIL 2 source-side problems (Fix in the source): Kid_0"), line
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()
    # the fired rule improved but another hard rule went over its limit (the run that saved Bridge_01 with 10 %
    # overlap for a better tiny share): restored, not fixed
    log, undo = _regen_harness({128: _S(0.01, 0.9)}, {128: _S(0.104, 0.0)})
    try:
        bake_rules._REGEN_DONE.clear()
        r, _ = _fallback_row("uv-islands-tiny", mesh, ["single"], res_list=(128,))
        r["metrics"]["overlap_max"] = 0.05
        bake_rules.act_regen_uvs(r)
        assert r["severity"] == "fail" and "would push uv-overlap to 0.104 at 128 (was 0.01)" in r["reason"], r
        assert ("save", "Bridge_01") not in log and log[-1][0] == "restore", log
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


def test_same_layout_tolerates_a_few_split_islands():
    """The engine's build drops degenerate triangles, which can split or remove an island: 1 % (at least 2) off the
    generated island count still is the generated layout; more is not."""
    want = {"islands": 100, "utilisation": 0.30}
    assert bake_rules.same_layout({"islands": 99, "utilisation": 0.305}, want)
    assert bake_rules.same_layout({"islands": 100, "utilisation": 0.30}, want)
    assert not bake_rules.same_layout({"islands": 90, "utilisation": 0.30}, want)
    assert not bake_rules.same_layout({"islands": 100, "utilisation": 0.35}, want)
    assert bake_rules.same_layout({"islands": 3, "utilisation": 0.3}, {"islands": 5, "utilisation": 0.3})   # floor of 2
    assert not bake_rules.same_layout(None, want) and not bake_rules.same_layout(want, None)


def test_regressed_hysteresis():
    """A layout accepted at 0.048 on the packing grid can read 0.052 on the component's finer grid: not a regression."""
    lim = {"uv-overlap": 0.05}
    assert bake_rules._regressed({64: {"uv-overlap": 0.049}}, {64: {"uv-overlap": 0.051}}, lim) == []
    assert bake_rules._regressed({64: {"uv-overlap": 0.049}}, {64: {"uv-overlap": 0.070}}, lim) == \
        [("uv-overlap", 64, 0.049, 0.070)]
    assert bake_rules._regressed({64: {}}, {64: {"uv-overlap": 0.06}}, lim) == [("uv-overlap", 64, None, 0.06)]
    assert bake_rules._regressed({64: {"uv-overlap": 0.01}}, {64: {"uv-overlap": 0.04}}, lim) == []   # under the limit


def test_not_fixed_only_on_hard_rules():
    """The mesh's non-hard rows keep their severity and only get the reason suffix (like the collapsed branch)."""
    mesh = _FakeMesh("Bridge_01", tris=36030)
    log, undo = _regen_harness({128: _S(0.104, 0.0)}, {128: _S(0.104, 0.0)})
    try:
        bake_rules._REGEN_DONE.clear()
        hard, _ = _fallback_row("uv-overlap", mesh, ["single"], res_list=(128,))
        soft, _ = _fallback_row("uv-stretch", mesh, ["single"], res_list=(128,))
        assert "uv-stretch" not in bake_rules.HARD_UV_RULES
        bake_rules.act_regen_uvs(hard)
        bake_rules.act_regen_uvs(soft)
        assert hard["severity"] == "fail" and hard["not_fixed"], hard
        assert soft["severity"] == "warn" and not soft.get("not_fixed"), soft
        assert soft["reason"].endswith(": fix in the source"), soft["reason"]
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()


def test_menu_note_names_the_not_fixed_meshes():
    """bake_audit.not_fixed_note (the menu's Apply message), fake rows, no Unreal."""
    import types
    stub = "unreal" not in sys.modules          # bake_audit imports unreal (and intake): a stand-in just for this import
    if stub:
        sys.modules["unreal"] = types.ModuleType("unreal")
    try:
        from webship import bake_audit
    finally:
        if stub:
            sys.modules.pop("unreal", None)
    a, b = _FakeMesh("Bridge_01"), _FakeMesh("Rope_01")
    a.get_name = lambda: "Bridge_01"
    b.get_name = lambda: "Rope_01"
    rows = [{"mesh": a, "label": "K0", "not_fixed": True}, {"mesh": a, "label": "K1", "not_fixed": True},
            {"mesh": b, "label": "K2", "not_fixed": True}, {"mesh": b, "label": "K3"}]
    assert bake_audit.not_fixed_note(rows) == "2 meshes could not be fixed (fix in the source): Bridge_01, Rope_01"
    assert bake_audit.not_fixed_note([{"mesh": b, "label": "K3"}]) == ""


def test_apply_error_carries_the_applied_count():
    """tm_audit said "0 fixes applied, then: 3 of 9 bake changes failed (6 applied)": dispatch's ApplyError carries
    the count, tm_audit reads it."""
    def boom(r):
        raise RuntimeError("no")
    rows = [bake_rules.row({"label": f"L{n}", "mesh_name": "M", "instances": 1, "res": 64, "_component": _Comp(n)}, n,
                           "small", "small", "info", "both", "", "volumetric" if n else "movable") for n in range(3)]
    try:
        bake_rules.dispatch(rows, {"volumetric": lambda r: None, "movable": boom})
        raise AssertionError("no error")
    except bake_rules.ApplyError as e:
        assert e.applied == 2 and isinstance(e, RuntimeError) and "1 of 3 bake changes failed (2 applied)" in str(e)
    src = (Path(__file__).resolve().parent.parent / "Tools" / "editor" / "tm_audit.py").read_text(encoding="utf-8")
    assert 'applied = int(getattr(e, "applied", 0) or 0)' in src


def test_regen_collapsed_instancer_only_stays_warn():
    """(d) A collapsed mesh used only by prep's instancers: Lightmass ignores Force volumetric on instanced
    components, so nothing can be done here: warn, no action, no error, nothing counted. The rules hand regen rows
    their targets (kind) and lightmap_max."""
    mesh = _FakeMesh("Rock_5", tris=13998)
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.9)}, regen=_collapsed)
    try:
        r, _ = _fallback_row("uv-islands-tiny", mesh, ["inst"])
        rows = [r]
        vol = []
        n, failures = bake_rules.run_actions(rows, {"regen_uvs": bake_rules.act_regen_uvs,
                                                    "volumetric": lambda x: vol.append(x)})
        assert (n, failures, vol, len(rows)) == (0, [], [], 1), (n, failures, vol, rows)
        assert r["action"] is None and r["severity"] == "warn" and r["fallback"], r
        assert "an instancer" in r["reason"] and bake_rules.fallback_count(rows) == 0
        assert bake_rules.gate(rows) == []
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()
    rock = next(x for x in bake_rules.audit(ctx())["rows"] if x["label"] == "WS_Inst_Rock_5"
                and x["rule"] == "uv-islands-tiny")
    assert [t["kind"] for t in rock["targets"]] == ["inst"] and rock["metrics"]["lightmap_max"] == int(
        CFG.get("lightmap_max") or 1024), rock


def test_audit_outcome():
    """(e) tm_audit's PASS / FAIL: FAIL on a real action error or "fail" rows; warns (fallbacks included) PASS, the
    fallbacks counted apart from the fixes. with_carried keeps the applied pass' fallback / escalated rows."""
    w = bake_rules.row({"label": "W", "mesh_name": "M", "instances": 1, "res": 64}, 1, "uv-islands-tiny", "bad_uvs", "warn", "both", "", None)
    f = bake_rules.row({"label": "F", "mesh_name": "T", "instances": 1, "res": 64}, 2, "degenerate-tris", "uv_layout", "fail", "both", "", None)
    i = bake_rules.row({"label": "I", "mesh_name": "S", "instances": 1, "res": 64}, 3, "small", "small", "info", "both", "", "volumetric")
    res = lambda rows: {"rows": rows, "by_severity": {s: sum(1 for r in rows if r["severity"] == s)  # noqa: E731
                                                      for s in bake_rules.SEVERITIES}, "fails": bake_rules.gate(rows)}
    ok, line = bake_rules.audit_outcome(12, 3, None, res([w, i]), "r.md")
    assert ok and line == "WEBSHIP_AUDIT PASS 9 fixes, 3 fallbacks (volumetric), 1 warn, 1 info remain; report r.md"
    ok, line = bake_rules.audit_outcome(12, 3, None, res([w, f]), "r.md")
    assert not ok and line.startswith("WEBSHIP_AUDIT FAIL 1 source-side problems (Fix in the source): F;"), line
    ok, line = bake_rules.audit_outcome(10, 0, "3 of 13 bake changes failed (10 applied): ...", res([w]), "r.md")
    assert not ok and line.startswith("WEBSHIP_AUDIT FAIL 10 fixes applied, then: 3 of 13"), line
    # carried: the applied pass' fallback rows join the re-audit (their components left the UV rules); nothing else
    fb = dict(w, label="FB", mesh_name="P7Z", action="volumetric", fallback=True, fallback_applied=True, index=9)
    merged = bake_rules.with_carried(res([w, i]), [fb, f, w])
    assert [r["label"] for r in merged["rows"]] == ["I", "W", "FB"], merged["rows"]     # report (category) order
    assert merged["by_severity"] == {"fail": 0, "warn": 2, "info": 1} and merged["fails"] == []
    assert bake_rules.audit_outcome(5, 1, None, merged, "r.md")[1].startswith("WEBSHIP_AUDIT PASS 4 fixes, 1 fallbacks")


def test_with_carried_instancer_only_fallback():
    """tm_audit with ONLY an instancer fallback (applied 0, fallbacks 0): the report is still rebuilt from
    with_carried, and the re-audit's row on that instancer (it stays lightmapped, so the UV rule fires again with
    regen_uvs) is replaced by the carried one, not listed twice."""
    cf = {"label": "WS_Inst_Rock_5", "mesh_name": "Rock_5", "instances": 40, "res": 64, "_component": _Comp("ISM")}
    fb = bake_rules.row(cf, 7, "uv-islands-tiny", "bad_uvs", "warn", "both", "collapsed; an instancer", None)
    fb["fallback"] = True
    first = {"rows": [fb]}
    assert bake_rules.carried_rows(first["rows"]) == [fb] and bake_rules.fallback_count(first["rows"]) == 0
    again = bake_rules.row(dict(cf, _component=_Comp("ISM, re-read")), 7, "uv-islands-tiny", "bad_uvs", "warn",
                           "both", "collapsed lightmap layout", "regen_uvs")
    other = bake_rules.row(dict(cf, label="Other", _component=_Comp("other")), 8, "uv-islands-tiny", "bad_uvs", "warn", "both", "", "raise_res")
    same_obj = bake_rules.row(dict(cf, _component=fb["component"]), None, "uv-islands-tiny", "bad_uvs", "info",
                              "both", "", None)
    rerun = {"rows": [again, other, same_obj], "by_severity": {}, "fails": []}
    merged = bake_rules.with_carried(rerun, first["rows"])
    assert [r["label"] for r in merged["rows"]] == ["Other", "WS_Inst_Rock_5"], merged["rows"]
    assert merged["rows"][1] is fb and merged["by_severity"] == {"fail": 0, "warn": 2, "info": 0}, merged
    ok, line = bake_rules.audit_outcome(0, 0, None, merged, "r.md")
    assert ok and line.startswith("WEBSHIP_AUDIT PASS 0 fixes, 0 fallbacks (volumetric), 2 warn"), line


def test_fallback_rows_describe_their_own_component():
    """Rows after the first drop the mesh-level aggregates; a component already made volumetric this run (another
    rule's row) still counts as a fallback, once."""
    mesh = _FakeMesh("Kids_Game_P7Z", tris=85717)
    log, undo = _regen_harness({64: _S(0.0, 0.9)}, {64: _S(0.0, 0.9)}, regen=_collapsed)
    try:
        r, comps = _fallback_row("uv-islands-tiny", mesh, ["single", "single"])
        r["metrics"].update(components=2, instances_total=2, res_min=64, res_max=64)
        det = bake_rules.row({"label": "Kid_1", "instances": 1, "res": 64, "_component": comps[1]}, 1, "detailed",
                             "detailed", "warn", "both", "", "volumetric")
        rows = [det, r]
        vol = []
        n, failures = bake_rules.run_actions(rows, {"regen_uvs": bake_rules.act_regen_uvs,
                                                    "volumetric": lambda x: vol.append(x["component"])})
        assert (n, failures, vol) == (2, [], [comps[1], comps[0]]), (n, failures, vol)
        second = rows[2]
        assert second["fallback_applied"] and bake_rules.fallback_count(rows) == 2, rows
        assert not {"components", "instances_total", "res_min", "res_max", "mesh_res"} & set(second["metrics"])
        assert "components" in r["metrics"] and second["label"] == "Kid_1"
    finally:
        undo()
        bake_rules._REGEN_DONE.clear()




def test_uv_rules_quiet_without_facts():
    """A fixture recorded before step 3 (no UV facts, a 128-grid overlap): every new rule stays quiet, nothing raises."""
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for m in d["meshes"].values():
        for k in bake_rules.MeshFacts.UV_FIELDS + ("min_lm_res", "gen_lm_uvs", "uv_v"):
            m.pop(k, None)
    rows = bake_rules.audit(bake_rules.facts_from_json(d, CFG))["rows"]
    assert not [r for r in rows if r["rule"] in ("uv-overlap", "uv-range", "uv-islands-tiny", "uv-utilisation",
                                                 "uv-stretch", "degenerate-tris", "padding")], rows
    assert fired(rows, "uv-nan") == ["Broken_Thing"]


def test_serre_fixture_replays():
    """The recorded Serre_GRP01 facts (pre-step-3: no UV facts, legacy overlap dropped) still audit without error."""
    c = bake_rules.load(str(ROOT / "Tests" / "fixtures" / "bake_facts_serre.json"),
                        profiles.bake_settings("exterior", {}))
    res = bake_rules.audit(c)
    assert not fired(res["rows"], "uv-overlap") and res["by_severity"]["warn"] > 0


def test_severities_scopes_actions():
    rows = bake_rules.audit(ctx())["rows"]
    want = {"instanced-vegetation": ("warn", "both", "movable"), "instancer-web": ("info", "web", None),
            "foliage": ("warn", "both", "volumetric"), "small": ("info", "both", "volumetric"),
            "detailed": ("warn", "both", "volumetric"), "uv-nan": ("warn", "both", "volumetric"),
            "uv-overlap": ("warn", "both", "regen_uvs"), "uv-range": ("warn", "both", "regen_uvs"),
            "uv-stretch": ("info", "both", None), "padding": ("info", "both", "set_min_lightmap_res"),
            "outside-importance-volume": ("info", "both", None), "texel-total": ("info", "both", None)}
    for r in rows:
        if r["rule"] in want:
            assert (r["severity"], r["scope"], r["action"]) == want[r["rule"]], r
    t = next(r for r in rows if r["label"] == "Table_07")
    assert t["action"] == "regen_uvs"                      # step 3: the UVs are fixed, the table stays baked
    for r in rows:
        assert r["category"] in bake_rules.CATEGORY_LABEL and (r["action"] is None or r["action"] in bake_rules.ACTIONS)


def test_texel_totals_and_summary():
    res = bake_rules.audit(ctx())
    t = next(r for r in res["rows"] if r["rule"] == "texel-total")
    kept = 4 * 64 ** 2 + 3 * 64 ** 2 + 256 ** 2 + 512 ** 2 + 64 ** 2   # instancers, the two walls, the shed (info)
    # UV actions keep a component baked (KEEPS_BAKE): the table (regen_uvs) and the step-3 rule components
    kept += 128 ** 2 + 4 * 64 ** 2 + 2 * 32 ** 2 + 256 ** 2
    saved = 1000 * 32 ** 2 + 128 ** 2 + 1024 ** 2 + 32 ** 2 + 64 ** 2
    assert t["metrics"]["texels_kept"] == kept and t["metrics"]["texels_saved"] == saved, t["metrics"]
    # once the resizes apply, at their targets: density (walls, table down; shed up), Fence_Thin up, Bin_Sparse down
    after = kept - (512 ** 2 - 256 ** 2) - (256 ** 2 - 128 ** 2) - (128 ** 2 - 32 ** 2) + (128 ** 2 - 64 ** 2) \
        + (64 ** 2 - 32 ** 2) - (256 ** 2 - 128 ** 2)
    assert t["metrics"]["texels_after"] == after, t["metrics"]
    assert "0.5 M lightmap texels stay baked today, 0.2 M once the resizes apply" in t["reason"], t["reason"]
    assert t["metrics"]["budget_web_m"] == 24 and t["metrics"]["budget_apk_m"] == 16
    assert res["summary"].startswith("5 components to keep out of the bake (2.1 M lightmap texels); 0.5 M texels "
                                     "stay baked."), res["summary"]
    # + bake_budget's rows (density, texel-budget) and the step-3 UV rows (one "fail": Tarp_Torn); + 1 warn since 3f:
    # WS_Inst_Rock_5's LODs (its LOD0 is regenerated this run, so lod-uv-follow fires on LOD1-2)
    assert res["by_severity"] == {"fail": 1, "warn": 12, "info": 13}, res["by_severity"]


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
    mock["regen_uvs"] = mock["set_min_lightmap_res"] = lambda r: calls.append(("uv", r["label"]))
    extra = [bake_rules.row({"label": "X", "instances": 1, "res": 64}, 98, "uv-overlap", "bad_uvs", "warn", "both",
                            "", "regen_uvs"),
             bake_rules.row({"label": "Y", "instances": 1, "res": 64}, 99, "dcc", "bad_uvs", "fail", "both", "",
                            "volumetric"),
             bake_rules.row({"label": "Z", "instances": 1, "res": 64}, 97, "lm-res", "bad_uvs", "info", "both", "",
                            "lower_res", {"target_res": 32})]
    n = bake_rules.dispatch(rows + extra + rows, mock)                # rows twice: once per component
    assert n == 13, (n, calls)                  # not the "fail" row Y, nor actions the mock lacks (scene rules')
    assert sorted(calls) == sorted([("movable", "Grass_HISM"), ("volumetric", "Plant_01"), ("volumetric", "SodaCan_12"),
                                    ("volumetric", "Person_01"), ("volumetric", "Broken_Thing"),
                                    ("uv", "Table_07"), ("uv", "WS_Inst_Rock_5"), ("uv", "Crate_Wrapped"),
                                    ("uv", "(level)"), ("uv", "X"),
                                    ("raise_res", "Fence_Thin"), ("lower_res", "Bin_Sparse"), ("lower_res", "Z")]), calls
    # what ran is marked (run_actions: "applied"), and uv_handled() names the meshes a UV / resolution / volumetric
    # action ran on (tm_audit records it for the bake report's oracle line; the padding row names its meshes)
    handled = bake_rules.uv_handled(rows + extra)
    assert "Kids_Game" in handled and "Fence" in handled and "Rock_5" in handled, handled
    assert not [r for r in extra if r["label"] == "Y" and r.get("applied")]      # the "fail" row did not run
    assert bake_rules.uv_handled([dict(r, applied=False) for r in rows]) == []
    # a failing row doesn't stop the next ones; ONE error at the end lists the failures (10, then "... and N more")
    calls.clear()

    def boom(r):
        if r["label"] in ("Plant_01", "Person_01"):
            raise RuntimeError("lightmap_type is still DEFAULT")
        calls.append(r["label"])
    n, failures = bake_rules.run_actions(rows, {"movable": boom, "volumetric": boom})
    assert n == 3 and [f[0] for f in failures] == ["Plant_01", "Person_01"], (n, failures)
    assert "SodaCan_12" in calls and "Broken_Thing" in calls
    try:
        bake_rules.dispatch(rows, {"movable": boom, "volumetric": boom})
        raise AssertionError("no error")
    except RuntimeError as e:
        assert str(e).startswith("2 of 5 bake changes failed (3 applied): Plant_01 (foliage): RuntimeError"), e
    many = [(f"C{i}", "small", "x") for i in range(13)]
    assert bake_rules.describe_failures(many).endswith("C9 (small): x; ... and 3 more")
    assert bake_rules.implemented("regen_uvs") and bake_rules.implemented("set_min_lightmap_res")
    assert bake_rules.implemented("movable")
    assert bake_rules.implemented("lod_uv_copy")                  # step 3f: act_lod_uv_copy
    try:
        bake_rules.ACTIONS["fix_mirrored"]({})
        raise AssertionError("stub ran")
    except NotImplementedError as e:
        assert "5a" in str(e)


def test_lod_uv_copy_action_once_per_mesh():
    """act_lod_uv_copy without Unreal (copy_lod_lightmap_uvs and the save mocked): two rows on one mesh copy it ONCE
    and both read the outcome; a LOD made better but not following reads "nearer"; a mesh where no LOD changed is not
    saved, its row stays "warn" and "unchanged" (no fix counted, not carried, not "fix in the source", never a gate
    failure); a save that fails is a real action error; a mesh whose failed check could not be undone by a reload
    is never saved (an action error); a mesh this run's regen sent to the volumetric lightmap is left alone."""
    class Mesh:
        def __init__(self, name):
            self.name = name

        def get_path_name(self):
            return f"/Game/{self.name}.{self.name}"

        def get_name(self):
            return self.name

    saved, calls = [], []

    class EAL:
        ok = True

        @staticmethod
        def save_loaded_asset(mesh, only_dirty):
            saved.append(mesh.name)
            return EAL.ok

    class FakeUnreal:
        EditorAssetLibrary = EAL

    outcomes = {
        "Rock": [{"lod": 1, "outcome": "copied", "why": None, "before": {"off_share": 0.99},
                  "after": {"off_share": 0.0, "follows": True}, "seconds": 1.0},
                 {"lod": 3, "outcome": "copied", "why": None, "before": {"off_share": 1.0},
                  "after": {"off_share": 0.27, "follows": False}, "seconds": 0.1}],
        "Cards": [{"lod": 1, "outcome": "skipped", "why": "impostor cards (lit by their baked texture, not a lightmap)",
                   "before": None, "after": None}],
    }

    def fake_copy(mesh, lods, res, k, overlap_max, info):
        calls.append((mesh.name, lods, res, overlap_max))
        return [dict(e) for e in outcomes[mesh.name]]

    rock, cards = Mesh("Rock"), Mesh("Cards")

    def lod_row(label, mesh):
        r = bake_rules.row({"label": label, "mesh_name": mesh.name, "_mesh": mesh, "_component": object(), "res": 128,
                            "instances": 1}, None, "lod-uv-follow", "uv_layout", "warn", "both",
                           "LOD1's lightmap UVs do not follow LOD0's", "lod_uv_copy",
                           {"lods": [1, 3], "mesh_res": [128], "overlap_max": 0.05})
        return r
    rows = [lod_row("Rock", rock), lod_row("Rock_2", rock), lod_row("Cards", cards)]
    real_copy, real_unreal = bake_rules.copy_lod_lightmap_uvs, bake_rules.unreal
    bake_rules.copy_lod_lightmap_uvs, bake_rules.unreal = fake_copy, FakeUnreal
    try:
        n, failures = bake_rules.run_actions(rows)
        assert failures == [] and n == 2, (n, failures)                       # Rock's two rows; Cards changed nothing
        assert calls == [("Rock", [1, 3], [128], 0.05), ("Cards", [1, 3], [128], 0.05)], calls
        assert saved == ["Rock"], saved
        assert rows[0]["reason"].endswith("; LOD1 follows LOD0 (projected from LOD0: off 99% -> 0% of its surface), "
                                          "LOD3 nearer LOD0 (projected from LOD0: off 100% -> 27% of its surface)"), \
            rows[0]["reason"]
        assert rows[1]["reason"] == rows[0]["reason"] and rows[0]["applied"] and rows[1]["applied"]
        assert [e["outcome"] for e in rows[0]["metrics"]["lod_copy"]] == ["copied", "copied"]
        assert rows[2]["unchanged"] and not rows[2].get("not_fixed") and rows[2]["severity"] == "warn" \
            and "applied" not in rows[2], rows[2]
        assert bake_rules.carried_rows(rows) == []          # kept LODs: nothing for the source, nothing to carry
        assert rows[2]["reason"].endswith("; LOD1 kept (impostor cards (lit by their baked texture, not a lightmap))")
        assert bake_rules.gate(rows) == [] and bake_rules.uv_handled(rows) == ["Rock"]
        EAL.ok = False                                                        # a save that fails: an action error
        n, failures = bake_rules.run_actions([lod_row("Rock", rock)])
        assert n == 0 and len(failures) == 1 and "cannot save /Game/Rock.Rock" in failures[0][2], failures
        EAL.ok = True
        # a post-write check failed and the reload from disk failed: never saved, an action error
        outcomes["Lost"] = [{"lod": 1, "outcome": "reverted", "why": "x; reloading the mesh from disk FAILED",
                             "before": None, "after": None}]

        def lost_copy(mesh, lods, res, k, overlap_max, info):
            info["do_not_save"] = True
            return fake_copy(mesh, lods, res, k, overlap_max, info)
        bake_rules.copy_lod_lightmap_uvs = lost_copy
        saved.clear()
        n, failures = bake_rules.run_actions([lod_row("Lost", Mesh("Lost"))])
        assert n == 0 and saved == [] and "NOT saved" in failures[0][2], (n, saved, failures)
        # this run's regen sent the mesh to the volumetric lightmap: its LODs are left alone, no copy, no save
        bake_rules.copy_lod_lightmap_uvs = fake_copy
        calls.clear()
        bake_rules._LOD_COPY_DONE.clear()
        bake_rules._REGEN_DONE[rock.get_path_name()] = {"error": "UVCollapsed", "collapsed": True}
        r = lod_row("Rock", rock)
        bake_rules.act_lod_uv_copy(r)
        assert calls == [] and r["unchanged"] and "fell back to the volumetric lightmap" in r["reason"], r
    finally:
        bake_rules._REGEN_DONE.clear()
        bake_rules._LOD_COPY_DONE.clear()
        bake_rules.copy_lod_lightmap_uvs, bake_rules.unreal = real_copy, real_unreal

def test_gate_lists_the_dcc_fixes():
    res = bake_rules.audit(ctx())
    assert [r["label"] for r in res["fails"]] == ["Tarp_Torn"] == [r["label"] for r in bake_rules.gate(res["rows"])]


def test_write_report():
    res = bake_rules.audit(ctx())
    with tempfile.TemporaryDirectory() as d:
        path = bake_rules.write_report("/Game/Maps/Mini", res, os.path.join(d, "reports", "bake_audit.md"))
        text = Path(path).read_text(encoding="utf-8")
    for label in ("Instanced vegetation: 1", "Foliage: 1", "Small objects: 1", "Detailed objects (people...): 1",
                  "Broken lightmap UVs: 5", "Lightmap UV layout: 6", "Lightmapped instancers (web export): 2",
                  "Outside the Lightmass Importance Volume: 1", "Lightmap texel total: 3", "Lightmap density: 4"):
        assert f"## {label} (" in text, label
    assert text.count("| Actor | Mesh | Rule | Why | Lightmap texels | Action |") == 11
    assert "| WS_Inst_Rock_5 | Rock_5 | uv-islands-tiny (warn) |" in text
    assert "- Tarp_Torn (Tarp): 30.0% zero-area triangles: clean the model in the source" in text
    assert "- Compress lightmaps: on" in text and "- Lightmass Importance Volume: yes" in text
    assert "1 PointLight static" in text


def test_round_trip():
    c = ctx()
    d = bake_rules.facts_to_json(c)
    c2 = bake_rules.facts_from_json(json.loads(json.dumps(d)), CFG)
    assert bake_rules.facts_to_json(c2) == d
    strip = lambda rows: [{k: v for k, v in r.items() if k not in ("actor", "component", "mesh")} for r in rows]  # noqa: E731
    assert strip(bake_rules.audit(c2)["rows"]) == strip(bake_rules.audit(c)["rows"])
    # a value never recorded reads None, and the overlap of an unmeasured resolution too
    mf = c2.meshes["/Game/TM/Mini/Wall.Wall"]
    assert mf.overlap(256) == 0.0 and mf.overlap(128) is None and mf.overlap() is None   # memoised per resolution
    assert mf.tiny_islands(256, 2) == (0, 0.0) and mf.utilisation == 0.9
    assert bake_rules.MeshFacts("x", None, {"overlap": {"64": 0.5}, "uv_v": 2}).overlap(64) == 0.5
    assert bake_rules.MeshFacts("x", None, {"overlap": {"64": 0.5}}).overlap(64) is None   # an older measure: dropped
    assert bake_rules.MeshFacts("x", None, {}).tiny_islands(64, 2) is None
    assert bake_rules.MeshFacts("x", None, {}).num_tris is None



def test_for_baker_cycles_keeps_lightmap_slots():
    # C3b: on a Cycles-baked scene the audit must not make a component volumetric nor regenerate its lightmap UVs
    rows = [{"label": "a", "action": "volumetric", "why": "small"}, {"label": "b", "action": "regen_uvs", "why": "x"},
            {"label": "c", "action": "raise_res", "why": "y"}, {"label": "d", "action": None, "why": "z"}]
    assert bake_rules.for_baker(rows, "lightmass") is rows and bake_rules.for_baker(rows, None) is rows
    out = bake_rules.for_baker(rows, "cycles")
    assert [r["action"] for r in out] == [None, None, "raise_res", None]
    assert out[0]["kept_for"] == "cycles" and "baker cycles" in out[0]["why"]
    assert rows[0]["action"] == "volumetric", "the input rows are not changed"
    assert not bake_rules.implemented(out[0]["action"])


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
