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

    def restore(why):
        log.append(("restore", why))
        raise RuntimeError(why)

    class FakeUnreal:
        class EditorAssetLibrary:
            @staticmethod
            def save_loaded_asset(mesh, only_dirty):
                log.append(("save", mesh.get_name()))
                return saved

    bake_rules._uv_scores = lambda mf, resolutions, k: (log.append(("measure", list(resolutions))), next(scores))[1]
    def fake_regen(mesh, res, k=2, info=None):
        log.append(("regen", res))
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
    # not lower -> restored, not saved; the mesh's other rows raise the same error without a retry
    log, undo = _regen_harness({64: s(0.2, 0.9)}, {64: s(0.3, 0.9)})
    try:
        bake_rules._REGEN_DONE.clear()
        for rule in ("uv-overlap", "uv-islands-tiny"):
            try:
                bake_rules.act_regen_uvs(_uvrow(rule, mesh, [64], 0.05))
                raise AssertionError("no error")
            except RuntimeError as e:
                assert "original kept" in str(e), e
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
        assert info["tried"] == [{"generator": "patchbuilder", "patches": 64, "islands": 1, "tiny_share": 0.0}], info
    finally:
        undo()
    # still collapsed -> once more at half the count; kept
    log, undo = _gen_harness([_dots(), _QUAD])
    try:
        info = {}
        bake_rules._generate_lightmap_uvs(None, 1, 64, 13998, 2, info)
        assert [x[2]["initial_patch_count"] for x in log if x[0] == "patchbuilder"] == [64, 32], log
        assert (info["generator"], info["patches"]) == ("patchbuilder", 32), info
        assert info["tried"][0] == {"generator": "patchbuilder", "patches": 64, "islands": 50, "tiny_share": 1.0}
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
    # + bake_budget's rows (density, texel-budget) and the step-3 UV rows (one "fail": Tarp_Torn)
    assert res["by_severity"] == {"fail": 1, "warn": 11, "info": 13}, res["by_severity"]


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
    try:
        bake_rules.ACTIONS["lod_uv_copy"]({})
        raise AssertionError("stub ran")
    except NotImplementedError as e:
        assert "5a" in str(e)


def test_gate_lists_the_dcc_fixes():
    res = bake_rules.audit(ctx())
    assert [r["label"] for r in res["fails"]] == ["Tarp_Torn"] == [r["label"] for r in bake_rules.gate(res["rows"])]


def test_write_report():
    res = bake_rules.audit(ctx())
    with tempfile.TemporaryDirectory() as d:
        path = bake_rules.write_report("/Game/Maps/Mini", res, os.path.join(d, "reports", "bake_audit.md"))
        text = Path(path).read_text(encoding="utf-8")
    for label in ("Instanced vegetation: 1", "Foliage: 1", "Small objects: 1", "Detailed objects (people...): 1",
                  "Broken lightmap UVs: 5", "Lightmap UV layout: 5", "Lightmapped instancers (web export): 2",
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
