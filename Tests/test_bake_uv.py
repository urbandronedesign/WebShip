"""Lightmap UV measures of webship/bake_rules.py ("lightmap UV geometry"), no Unreal. Run with the engine Python:

    python Tests/test_bake_uv.py

Synthetic triangle sets for each measure, then the real LOD0 lightmap triangles of the four Serre_GRP01 meshes Lightmass
reported "overlapping" on 2026-12-10 (Kids_Game_P7Z 33.3 %, Rock_3 14.5 %, Rock_5 14.2 %, Bridge_01 12.5 %) and one it
did not (BackyardTable21Bench_02_8), recorded by Tools/editor/ws_uv_dump.py: fixtures/uv_serre_four.json.gz.
The calibration (Docs/notes/bake-audit-spike-2026-12-11.md, "Calibration") found no measure over (UVs, resolution)
that reproduces Lightmass' percentage; these tests pin what the audit decides instead: the four collapsed layouts are
reported (uv-islands-tiny, regen_uvs), the table is not, and real overlap stays under 1 % on all five.
"""

import gzip
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import bake_rules as br  # noqa: E402

SERRE = ROOT / "Tests" / "fixtures" / "uv_serre_four.json.gz"
SERRE_3E = ROOT / "Tests" / "fixtures" / "uv_serre_3e.json.gz"


def quad(u0, v0, u1, v1, z=0.0, size_cm=100.0):
    """Two triangles covering [u0,u1] x [v0,v1] in UV, a size_cm square in 3D at height z (shared edge: one island)."""
    uvs = [(u0, v0, u1, v0, u1, v1), (u0, v0, u1, v1, u0, v1)]
    s = size_cm
    pos = [(0, 0, z, s, 0, z, s, s, z), (0, 0, z, s, s, z, 0, s, z)]
    return uvs, pos


def mesh(*quads):
    uvs, pos = [], []
    for q in quads:
        uvs += q[0]
        pos += q[1]
    return uvs, pos


def test_two_overlapping_quads():
    # A: 0.1..0.5, B: 0.3..0.7 (same 3D size, another place): overlap 0.2 x 0.2 of a covered 0.32 - 0.04 = 0.28
    uvs, pos = mesh(quad(0.1, 0.1, 0.5, 0.5), quad(0.3, 0.3, 0.7, 0.7, z=500))
    ov = br.uv_overlap_share(uvs, 256)
    assert abs(ov - 0.04 / 0.28) < 0.01, ov
    s = br.uv_summary(uvs, pos)
    assert s["islands"] == 2 and abs(s["utilisation"] - 0.28) < 0.01 and abs(s["overlap_256"] - ov) < 1e-9, s
    # a single quad: its two triangles share an edge, no sample on it counts twice
    assert br.uv_overlap_share(quad(0.1, 0.1, 0.5, 0.5)[0], 256) == 0.0


def test_one_texel_apart_is_not_overlap():
    """Two charts one texel apart at 32 (1/32 of the square): their texel footprints touch at 32 and not at 64.
    Lightmass did NOT report that as overlap on Serre (the table below shares texel footprints at 32 and was not
    reported), so overlap() stays 0 at both resolutions; what changes with the resolution is the island size."""
    g = 1 / 32
    uvs, pos = mesh(quad(0.0 + 0.25 * g, 0.25, 2.25 * g, 0.5), quad(3.25 * g, 0.25, 5.25 * g, 0.5, z=500))
    for res in (32, 64):
        assert br.uv_overlap_share(uvs, br.overlap_grid(res)) == 0.0, res
    s = br.uv_summary(uvs, pos)
    # each chart is 2 x 8 texels at 32 (16 texels, over 2 x 2): not tiny at 2; at 3 texels (9) not either; at 16: tiny
    assert br.tiny_islands_of(s["islands_uv"], 32, 2) == (0, 0.0)
    assert br.tiny_islands_of(s["islands_uv"], 16, 3)[0] == 2


def test_out_of_range():
    uvs, pos = mesh(quad(0.2, 0.2, 0.4, 0.4), quad(0.8, 0.8, 1.2, 1.0, z=500))
    assert br.uv_summary(uvs, pos)["uv_range_ok"] is False
    uvs, pos = mesh(quad(0.0, 0.0, 1.00005, 1.0))         # within the 1e-4 tolerance
    assert br.uv_summary(uvs, pos)["uv_range_ok"] is True


def test_three_islands_one_tiny_at_16():
    # 0.5 x 0.5, 0.3 x 0.3 and 0.05 x 0.05 (at 16: 8x8, 4.8x4.8 and 0.8x0.8 texels)
    uvs, pos = mesh(quad(0.0, 0.0, 0.5, 0.5), quad(0.6, 0.0, 0.9, 0.3, z=300), quad(0.6, 0.6, 0.65, 0.65, z=600))
    s = br.uv_summary(uvs, pos)
    assert s["islands"] == 3, s
    n, share = br.tiny_islands_of(s["islands_uv"], 16, 2)
    assert n == 1 and abs(share - 1 / 3) < 1e-6, (n, share)           # same 3D area each: a third of the surface
    assert br.tiny_islands_of(s["islands_uv"], 64, 2) == (0, 0.0)      # 3.2 x 3.2 texels at 64
    # two charts stacked on the same UV spot are two islands only with the 3D positions (Serre's collapsed layouts)
    st = mesh(quad(0.1, 0.1, 0.2, 0.2), quad(0.1, 0.1, 0.2, 0.2, z=500))
    assert len(set(br.uv_islands(st[0]))) == 1 and len(set(br.uv_islands(*st))) == 2


def test_stretch_degenerate_empty():
    # 8 equal 3D quads; two get 16x the UV area of the others: P90/P10 = 16
    quads = [quad(0.1 * i, 0.0, 0.1 * i + 0.05, 0.05, z=100 * i) for i in range(6)] + \
        [quad(0.0, 0.5, 0.2, 0.7, z=900), quad(0.5, 0.5, 0.7, 0.7, z=1000)]
    uvs, pos = mesh(*quads)
    s = br.uv_summary(uvs, pos)
    assert abs(s["stretch_p90_p10"] - 16.0) < 0.01, s["stretch_p90_p10"]
    even = br.uv_summary(*mesh(*[quad(0.1 * i, 0.0, 0.1 * i + 0.05, 0.05, z=100 * i) for i in range(8)]))
    assert abs(even["stretch_p90_p10"] - 1.0) < 0.01, even["stretch_p90_p10"]
    # one 3D-degenerate triangle in 16 + one: 1/17
    uvs2, pos2 = uvs + [(0.9, 0.9, 0.95, 0.9, 0.9, 0.95)], pos + [(0, 0, 0, 1, 1, 1, 2, 2, 2)]
    assert abs(br.uv_summary(uvs2, pos2)["degenerate_share"] - round(1 / 17, 4)) < 1e-9
    assert br.uv_summary(uvs, None)["stretch_p90_p10"] is None        # no 3D: no stretch, no degenerate, quiet
    # P10 zero (UV-degenerate triangles): capped, so the facts stay valid JSON (no Infinity)
    flat = [(0.1 * i, 0.0, 0.1 * i, 0.0, 0.1 * i, 0.0) for i in range(2)]
    s0 = br.uv_summary(uvs + flat, pos + [pos[0], pos[1]])
    assert s0["stretch_p90_p10"] <= br.STRETCH_CAP and json.loads(json.dumps(s0, allow_nan=False))
    # no triangle at all: every fact None, so no rule reads "uses 0 % of the map"
    assert set(br.uv_summary([], []).values()) == {None}
    # EVERY triangle UV-collapsed (a Blender mesh with no UV map: USD writes a zero channel): worst stretch, no
    # ZeroDivisionError (it failed the whole audit on the Blender Classroom, 2026-12-13)
    zero = [(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)] * 16
    sz = br.uv_summary(zero, mesh(*[quad(0, 0, 1, 1, z=100 * i) for i in range(8)])[1])
    assert sz["stretch_p90_p10"] == br.STRETCH_CAP and json.loads(json.dumps(sz, allow_nan=False)), sz


def test_nan_raises_for_the_caller():
    try:
        br.uv_raster([(float("nan"), 0, 1, 0, 1, 1)], 64)
        raise AssertionError("no error")
    except (ValueError, OverflowError):
        pass


def _serre():
    with gzip.open(SERRE, "rt", encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for name, m in d["meshes"].items():
        v = m["verts"]
        uvs = [tuple(x for i in t for x in (v[i][0] / 1e5, v[i][1] / 1e5)) for t in m["tris"]]
        pos = [tuple(x / 100.0 for i in t for x in v[i][2:]) for t in m["tris"]]
        out[name] = (m, uvs, pos)
    return out


def test_serre_four_vs_lightmass():
    """Prints the calibration row of each mesh and pins the decisions: the four Lightmass reported are a collapsed
    layout with most of their surface in tiny islands at their resolution (uv-islands-tiny -> regen_uvs); the table
    Lightmass did not report is neither. Real overlap is under 1 % on all five (overlap_max 5 %: no uv-overlap row)."""
    cfg_k = 2
    for name, (m, uvs, pos) in _serre().items():
        t0 = time.time()
        s = br.uv_summary(uvs, pos)
        ov = br.uv_overlap_share(uvs, br.overlap_grid(m["res"]))
        n, share = br.tiny_islands_of(s["islands_uv"], m["res"], cfg_k)
        print(f"  {name:26} res {m['res']:4} Lightmass {m['oracle']} | overlap {ov:.2%} util {s['utilisation']:.3f} "
              f"islands {s['islands']} tiny {n} ({share:.0%}) {time.time() - t0:.2f} s, {len(uvs):,} tris")
        assert ov < 0.01, (name, ov)
        reported = m["oracle"] is not None
        collapsed = s["utilisation"] < br.UV_COLLAPSED and share > br.TINY_SHARE_MAX
        assert collapsed == reported, (name, s["utilisation"], share)
        assert s["uv_range_ok"] and s["degenerate_share"] == 0.0


def test_serre_rules_on_recorded_uvs():
    """The same five meshes through the rules: a Ctx built from their summaries (as dump() would record them)."""
    comps, meshes = [], {}
    for name, (m, uvs, pos) in _serre().items():
        s = br.uv_summary(uvs, pos)
        key = f"/Game/Serre/{name}.{name}"
        data = {"name": name, "num_tris": len(uvs), "lods": 1, "lm_channel": m["lm_channel"], "n_uv_sets": 4,
                "base_res": 128, "surface_m2": 10.0, "uv_nan": False, "foliage": False, "instancer_bp": False,
                "min_lm_res": m["min_lightmap_resolution"], "gen_lm_uvs": True, "uv_v": br.UV_MEASURE,
                "overlap": {str(m["res"]): br.uv_overlap_share(uvs, br.overlap_grid(m["res"]))},
                **{k: s[k] for k in br.MeshFacts.UV_FIELDS}}
        meshes[key] = data
        comps.append({"label": name, "mesh_name": name, "mesh_key": key, "instanced": False, "instancer": False,
                      "instances": 1, "mobility": "static", "lightmap_type": "default", "res": m["res"],
                      "override": True, "size_m": 5.0, "bounds": [0, 0, 0, 250, 250, 250], "zone": "play",
                      "scale_area": 1.0, "class": "structure", "materials": [], "foliage": False})
    from webship import profiles
    ctx = br.facts_from_json({"meshes": meshes, "components": comps}, profiles.bake_settings("exterior", {}))
    rows = br.audit(ctx)["rows"]
    tiny = sorted(r["label"] for r in rows if r["rule"] == "uv-islands-tiny")
    assert tiny == ["Bridge_01", "Kids_Game_P7Z", "Rock_3", "Rock_5"], tiny
    assert all(r["action"] == "regen_uvs" and r["reason"].startswith("collapsed") for r in rows
               if r["rule"] == "uv-islands-tiny")
    assert not [r for r in rows if r["rule"] == "uv-overlap"]
    # every mesh is packed for 64 (Datasmith): the 32-texel ones are padded for a finer grid; ONE level row, without
    # Kids_Game_P7Z, whose regen_uvs turns the generation off anyway
    pad = [r for r in rows if r["rule"] == "padding"]
    assert len(pad) == 1 and pad[0]["action"] == "set_min_lightmap_res", pad
    assert [m["name"] for m in pad[0]["metrics"]["meshes"]] == ["BackyardTable21Bench_02_8"], pad[0]["metrics"]


def _serre_3e():
    """{name: (mesh record, [(uvs, pos) per LOD])} of uv_serre_3e.json.gz (2026-12-11 Production bake, step 3e)."""
    with gzip.open(SERRE_3E, "rt", encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for name, m in d["meshes"].items():
        lods = []
        for lo in m["lods"]:
            v = lo["verts"]
            lods.append(([tuple(x for i in t for x in (v[i][0] / 1e5, v[i][1] / 1e5)) for t in lo["tris"]],
                         [tuple(x / 100.0 for i in t for x in v[i][2:]) for t in lo["tris"]]))
        out[name] = (m, lods)
    return out


def test_serre_3e_vs_lightmass():
    """Step 3e: the three meshes the 2026-12-11 bake warned on after the four original warnings were gone, and Rock_5
    (its 14:03 PatchBuilder LOD0; the 1.6 / 1.1 % lines come with 2 components x 4 LODs). Real overlap stays under 2 %
    on every LOD of all four (1.1 % at most, Rock_5's LOD2) while Lightmass logged up to 32.3 %: no parity (Docs/notes/bake-audit-spike-2026-12-11.md
    "3e": no fill rule tried comes within 3 points on the seven meshes). Pinned: the layout facts at the baked
    resolution that the audit acts on, recorded by the headless gate the same day (tiny share 0.852 / 0.477 / 0.332)."""
    want_tiny = {"DishCabinet01Washer": 0.852, "Cabinet_028": 0.477, "Kitchen_Trolley_MHP": 0.332, "Rock_5": 0.0}
    for name, (m, lods) in _serre_3e().items():
        res = m["res"]
        for li, (uvs, pos) in enumerate(lods):
            t0 = time.time()
            s = br.uv_summary(uvs, pos)
            ov = br.uv_overlap_share(uvs, br.overlap_grid(res))
            n, share = br.tiny_islands_of(s["islands_uv"], res, 2)
            print(f"  {name:20} LOD{li} res {res:4} Lightmass {m['engine'] if li == 0 else ''} | overlap {ov:.2%} "
                  f"util {s['utilisation']:.3f} islands {s['islands']} tiny {n} ({share:.0%}) "
                  f"{time.time() - t0:.2f} s, {len(uvs):,} tris")
            assert ov < 0.02, (name, li, ov)
            if li == 0:
                assert abs(share - want_tiny[name]) < 0.01, (name, share)
                assert abs(ov * 100 - m["oracle"]) > 3 or m["oracle"] < 3, (name, ov)   # the non-parity, pinned


def test_serre_3e_rules_stay_informational():
    """The rule half of 3e: DishCabinet01Washer (85 %) and Cabinet_028 (48 %) at 32 fire uv-islands-tiny, and on a
    density-sized component the row stays information, its reason saying why: the engine's warning does not follow
    the tiny share (the same bake left 14 tables at 100 % tiny silent). Kitchen_Trolley_MHP (33 %) is under the limit:
    no tiny row (the bake report's oracle line lists it). Not density-sized, the row raises the resolution."""
    from webship import profiles
    for klass, expect in (("structure", None), (None, "raise_res")):
        comps, meshes = [], {}
        for name, (m, lods) in _serre_3e().items():
            uvs, pos = lods[0]
            s = br.uv_summary(uvs, pos)
            key = f"/Game/Serre/{name}.{name}"
            meshes[key] = {"name": name, "num_tris": len(uvs), "lods": len(lods), "lm_channel": m["lm_channel"],
                           "n_uv_sets": 4, "base_res": 128, "surface_m2": 4.0, "uv_nan": False, "foliage": False,
                           "instancer_bp": False, "min_lm_res": m["min_lightmap_resolution"], "gen_lm_uvs": True,
                           "uv_v": br.UV_MEASURE, "overlap": {str(m["res"]): br.uv_overlap_share(
                               uvs, br.overlap_grid(m["res"]))}, **{k: s[k] for k in br.MeshFacts.UV_FIELDS}}
            comps.append({"label": name, "mesh_name": name, "mesh_key": key, "instanced": False, "instancer": False,
                          "instances": 1, "mobility": "static", "lightmap_type": "default", "res": m["res"],
                          "override": True, "size_m": 1.5, "bounds": [0, 0, 0, 100, 100, 100], "zone": "play",
                          "scale_area": 1.0, "class": klass, "materials": [], "foliage": False})
        ctx = br.facts_from_json({"meshes": meshes, "components": comps}, profiles.bake_settings("interior", {}))
        rows = br.audit(ctx)["rows"]
        tiny = {r["label"]: r for r in rows if r["rule"] == "uv-islands-tiny"}
        assert sorted(tiny) == ["Cabinet_028", "DishCabinet01Washer"], sorted(tiny)
        for r in tiny.values():
            assert r["action"] == expect and r["severity"] == "warn", (klass, r["action"], r["reason"])
            if expect is None:
                assert "does not follow this share" in r["reason"] and "14 tables" in r["reason"], r["reason"]
        assert not [r for r in rows if r["rule"] == "uv-overlap"]


# ------------------------------------------------------------------------- LOD lightmap UVs (lod_uv_copy, step 3f)

def _face(n, uv0, size_uv, plane, size_cm=100.0):
    """An n x n grid of quads (2 triangles each) on one face of a box corner, one lightmap chart: uv = uv0 + (s, t) x
    size_uv for the face coordinates s, t in [0, 1]. plane "xy" (z = 0) or "xz" (y = 0): the two faces share the edge
    y = z = 0, a UV seam (each face its own chart)."""
    def p3(s, t):
        return (s * size_cm, t * size_cm, 0.0) if plane == "xy" else (s * size_cm, 0.0, t * size_cm)

    def uv(s, t):
        return (uv0[0] + s * size_uv, uv0[1] + t * size_uv)
    uvs, pos = [], []
    for i in range(n):
        for j in range(n):
            a, b, c, d = (i / n, j / n), ((i + 1) / n, j / n), ((i + 1) / n, (j + 1) / n), (i / n, (j + 1) / n)
            for tri in ((a, b, c), (a, c, d)):
                uvs.append(tuple(x for st in tri for x in uv(*st)))
                pos.append(tuple(x for st in tri for x in p3(*st)))
    return uvs, pos


def _two_faces(n):
    u1, p1 = _face(n, (0.05, 0.05), 0.4, "xy")
    u2, p2 = _face(n, (0.55, 0.55), 0.4, "xz")
    return u1 + u2, p1 + p2


def test_lod_uv_transfer_synthetic():
    """LOD0: two faces of a box corner, 4 x 4 quads each, one chart per face (a UV seam on the shared edge). LOD1: the
    same two faces decimated to 1 quad each, with a layout of their own (both faces stacked on one spot, as a DCC's
    LOD would). The transfer gives every LOD1 corner LOD0's UV there (the faces are flat, so barycentric interpolation
    is exact), and the corners ON the seam take the UV of their own triangle's chart, not the other face's."""
    uvs0, pos0 = _two_faces(4)
    _u, pos1 = _two_faces(1)
    own = [(0.1, 0.1, 0.9, 0.1, 0.9, 0.9), (0.1, 0.1, 0.9, 0.9, 0.1, 0.9)] * 2          # the LOD's own layout
    before = br.lod_follow(uvs0, pos0, own, pos1)
    assert before["follows"] is False and before["off_share"] > 0.9, before
    new, st = br.lod_uv_transfer(uvs0, pos0, pos1)
    want, _p = _two_faces(1)
    for got, exp in zip(new, want):
        assert max(abs(a - b) for a, b in zip(got, exp)) < 1e-9, (got, exp)
    assert st["decimation"] and st["dist_p90"] < 1e-9 and st["clamped_share"] == 0.0, st
    after = br.lod_follow(uvs0, pos0, new, pos1)
    assert after["follows"] and after["off_share"] == 0.0 and after["median"] < 1e-9, after
    # the seam: LOD1's corner (0, 0, 0) is in both faces; each face's triangles took their own chart's UV for it
    seam = [(q[2 * i], q[2 * i + 1]) for q, p in zip(new, pos1) for i in range(3) if p[3 * i:3 * i + 3] == (0, 0, 0)]
    assert sorted(set(seam)) == [(0.05, 0.05), (0.55, 0.55)], seam
    # a nearest query on the seam returns both LOD0 triangles (with eps), the UV seam's two answers
    idx = br.SurfaceIndex(pos0)
    hits = idx.nearest((50.0, 0.0, 0.0), eps=1e-6)
    assert {br._uv_at(uvs0[t], b) for _d, t, *b in hits} == {(0.25, 0.05), (0.75, 0.55)}, hits
    # a LOD with MORE vertices than LOD0 (8 x 8 per face) and a zero-area triangle in LOD0: still exact
    uvs0d, pos0d = uvs0 + [(0.0,) * 6], pos0 + [(10.0, 10.0, 0.0) * 3]
    want8, pos8 = _two_faces(8)
    new8, st8 = br.lod_uv_transfer(uvs0d, pos0d, pos8)
    assert max(abs(a - b) for got, exp in zip(new8, want8) for a, b in zip(got, exp)) < 1e-9 and st8["decimation"]
    # impostor-like cards: a quad through the middle of the corner, far from both faces: not a decimation
    cards = [(50.0, -60.0, -60.0, 50.0, 60.0, -60.0, 50.0, 60.0, 60.0), (50.0, -60.0, -60.0, 50.0, 60.0, 60.0,
                                                                          50.0, -60.0, 60.0)]
    _c, stc = br.lod_uv_transfer(uvs0, pos0, cards)
    assert not stc["decimation"] and stc["dist_p90"] > br.LOD_NOT_DECIMATION, stc


def test_lod_uv_transfer_on_serre_rock_5():
    """Rock_5's imported LOD1-3 (uv_serre_3e.json.gz, render data of 2026-12-11) against its regenerated LOD0, in
    plain Python: what act_lod_uv_copy computes before it writes. LOD1 / LOD2 go from 99 % / 97 % of their surface
    off LOD0's layout to about 1 % (all of it squeezed slivers on chart edges: collapsed_share), with their overlap at
    128 not raised; LOD3 (140 triangles, 13,998 in LOD0) is too coarse to follow everywhere but is far better (100 % ->
    26 %). The render data of a written copy gave the same (gate 3f, Docs/notes/bake-audit-spike-2026-12-11.md)."""
    m, lods = _serre_3e()["Rock_5"]
    uvs0, pos0 = lods[0]
    idx, isl = br.SurfaceIndex(pos0), br.uv_islands(uvs0, pos0)
    want = {1: (0.99, 0.013), 2: (0.97, 0.012), 3: (1.0, 0.26)}
    for n in (1, 2, 3):
        uvs, pos = lods[n]
        t0 = time.time()
        b = br.lod_follow(uvs0, pos0, uvs, pos, idx)
        new, st = br.lod_uv_transfer(uvs0, pos0, pos, idx, isl)
        a = br.lod_follow(uvs0, pos0, new, pos, idx)
        ov_b, ov_a = (br.uv_overlap_share(u, br.overlap_grid(m["res"])) for u in (uvs, new))
        print(f"  Rock_5 LOD{n} {len(pos):,} tris: off {b['off_share']:.1%} -> {a['off_share']:.1%}, overlap at "
              f"{m['res']} {ov_b:.2%} -> {ov_a:.2%}, clamped {st['clamped_share']:.0%}, {time.time() - t0:.2f} s")
        assert abs(b["off_share"] - want[n][0]) < 0.01 and abs(a["off_share"] - want[n][1]) < 0.01, (n, b, a)
        assert st["decimation"] and ov_a <= max(ov_b, 0.01), (n, st, ov_b, ov_a)



def test_lod_copy_verdict():
    """What act_lod_uv_copy keeps: a LOD that follows LOD0 better, unless its overlap goes over overlap_max where it was
    not (or grows past the hysteresis). Numbers of gate 3f: Kids_Game_P7Z LOD1 99.99 % off and 76 % overlap at 32 ->
    0 % / 0.6 % (kept); DishCabinet01Washer LOD2 (uv_serre_3e.json.gz) 0.03 % -> 5.9 % overlap at 32 (refused)."""
    v = br.lod_copy_verdict
    assert v({"off_share": 0.9999, "overlap": {32: 0.7595}}, {"off_share": 0.0, "overlap": {32: 0.0058}}, 0.05) is None
    assert v(None, {"off_share": 0.2, "overlap": {32: 0.0}}, 0.05) is None             # no lightmap channel before
    assert "no better" in v({"off_share": 0.27, "overlap": {128: 0.003}}, {"off_share": 0.27, "overlap": {128: 0.003}},
                            0.05)
    why = v({"off_share": 0.9984, "overlap": {32: 0.0003}}, {"off_share": 0.0, "overlap": {32: 0.0587}}, 0.05)
    assert why == "would push its overlap to 5.9% at 32 (over 5%)", why
    assert v({"off_share": 0.9, "overlap": {32: 0.06}}, {"off_share": 0.0, "overlap": {32: 0.062}}, 0.05) is None
    assert v({"off_share": 0.9, "overlap": {32: 0.0}}, {"off_share": 0.0, "overlap": {32: 0.9}}, None) is None



def _slab_face(z, uv0, flip):
    """A 100 x 100 cm face at height z, 4 x 4 quads, one chart at uv0 (0.4 wide); flip: wound the other way (its
    normal -z: the back of a slab)."""
    uvs, pos = _face(4, uv0, 0.4, "xy")
    out_u, out_p = [], []
    for q, p in zip(uvs, pos):
        p = tuple(c if i % 3 != 2 else z for i, c in enumerate(p))
        if flip:
            q = (q[0], q[1], q[4], q[5], q[2], q[3])
            p = p[0:3] + p[6:9] + p[3:6]
        out_u.append(q)
        out_p.append(p)
    return out_u, out_p


def test_lod_uv_transfer_thin_slab_takes_its_own_face():
    """A slab 2 cm thick (a shelf board, a book, a leaf): front z = 0 (normal +z, chart at 0.05), back z = -2 (normal
    -z, chart at 0.55). A decimated front triangle (normal +z) that sank 1.1 cm into the slab is NEARER the back
    face (0.9 cm) but must take the FRONT chart: SurfaceIndex.nearest prefers a same-facing triangle within
    facing_tol of the nearest. At 0.9 cm deep (nearest is the front anyway) the same. lod_follow judges the same
    way: the front UVs follow, the back face's do not."""
    fu, fp = _slab_face(0.0, (0.05, 0.05), False)
    bu, bp = _slab_face(-2.0, (0.55, 0.55), True)
    uvs0, pos0 = fu + bu, fp + bp
    for depth in (0.9, 1.1):
        lod = [(10.0, 10.0, -depth, 90.0, 10.0, -depth, 90.0, 90.0, -depth)]           # normal +z (front)
        new, st = br.lod_uv_transfer(uvs0, pos0, lod)
        assert all(0.05 - 1e-9 <= x <= 0.45 + 1e-9 for x in new[0]), (depth, new)   # the front chart
        want = (0.05 + 0.4 * 0.1, 0.05 + 0.4 * 0.1, 0.05 + 0.4 * 0.9, 0.05 + 0.4 * 0.1, 0.05 + 0.4 * 0.9,
                0.05 + 0.4 * 0.9)
        assert max(abs(a - b) for a, b in zip(new[0], want)) < 1e-9, (depth, new)
        assert br.lod_follow(uvs0, pos0, new, lod)["follows"], depth
        back = [tuple(x + 0.5 for x in new[0])]                                       # the back chart's UVs
        assert br.lod_follow(uvs0, pos0, back, lod)["off_share"] == 1.0, depth
    # without the normal, the sunk triangle's centroid IS nearest the back face: the capture the rule prevents
    idx = br.SurfaceIndex(pos0)
    t = idx.nearest((50.0, 50.0, -1.1))[0][1]
    assert t >= len(fu), "the plain nearest is on the back face"
    t = idx.nearest((50.0, 50.0, -1.1), normal=(0.0, 0.0, 1.0))[0][1]
    assert t < len(fu), "facing the front: the front face"


def test_lod_uv_transfer_seam_straddler_stays_in_one_chart():
    """A LOD triangle cutting the corner of the two-face L (two corners on the xy face, one on the xz face): the
    centroid picks one chart and the third corner is clamped onto that chart's edge, so all three UVs are in ONE
    chart (per-corner nearest points would put one corner in the other chart, a triangle stretched across the atlas
    over everything between)."""
    uvs0, pos0 = _two_faces(4)
    lod = [(40.0, 30.0, 0.0, 60.0, 30.0, 0.0, 50.0, 0.0, 25.0)]            # A, B on xy; C on xz
    new, st = br.lod_uv_transfer(uvs0, pos0, lod)
    assert all(0.05 - 1e-9 <= x <= 0.45 + 1e-9 for x in new[0]), new         # the xy chart only
    assert abs(new[0][4] - (0.05 + 0.4 * 0.5)) < 1e-9 and abs(new[0][5] - 0.05) < 1e-9, new   # C on its edge
    assert st["clamped_share"] > 0.3, st                                        # C was nearer the other chart


def test_lod_follow_counts_collapsed_and_flipped_as_off():
    """A LOD triangle whose UVs follow LOD0 at its centroid but are squeezed to a sliver (UV area under 1 % of its 3D
    area x the chart's density) or wound against its chart is "off" (collapsed_share), and lod_copy_verdict refuses
    new UVs with over LOD_COLLAPSED_MAX of the surface like that."""
    uvs0, pos0 = _two_faces(4)
    lod_u, lod_p = _two_faces(1)                                     # exact copy: follows
    f = br.lod_follow(uvs0, pos0, lod_u, lod_p)
    assert f["follows"] and f["collapsed_share"] == 0.0, f
    sq = list(lod_u)                                                   # face xy's first triangle squeezed to a line
    q = sq[0]
    cu, cv = (q[0] + q[2] + q[4]) / 3, (q[1] + q[3] + q[5]) / 3
    sq[0] = (cu - 0.1, cv, cu, cv, cu + 0.1, cv)                       # same centroid UV, no area
    fl = list(lod_u)
    fl[1] = (fl[1][0], fl[1][1], fl[1][4], fl[1][5], fl[1][2], fl[1][3])   # wound the other way (same centroid)
    for bad in (sq, fl):
        g = br.lod_follow(uvs0, pos0, bad, lod_p)
        assert abs(g["collapsed_share"] - 0.25) < 1e-9 and abs(g["off_share"] - 0.25) < 1e-9 and not g["follows"], g
        why = br.lod_copy_verdict({"off_share": 1.0, "overlap": {}}, dict(g, overlap={}), 0.05)
        assert why.startswith("25% of its surface would be squeezed to slivers or flipped in UV"), why


def test_surface_index_far_query_is_cheap():
    """A query far outside the grid starts at the first ring that reaches it (r0) instead of walking every empty ring
    from its own cell (10 km away at 4 cm cells: 250,000 empty rings) and stops at the last ring that still holds a
    cell: 50 queries 10 km away from Rock_5's 13,998-triangle LOD0 under a second (measured ~7 ms each: such a query
    still visits most of the grid, the box test keeps it cheap; a LOD vertex is never that far), and the answer is
    the true nearest (brute force)."""
    m, lods = _serre_3e()["Rock_5"]
    pos0 = lods[0][1]
    idx = br.SurfaceIndex(pos0)
    far = (1e6, -3e5, 2e5)
    t0 = time.time()
    for _ in range(50):
        hit = idx.nearest(far)
    dt = time.time() - t0
    brute = min(br._closest_on_tri(*far, p)[0] for p in pos0 if br._tri_m2(p) > 1e-14)
    print(f"  50 far queries: {dt:.3f} s")
    assert abs(hit[0][0] - brute) <= 1e-6 * brute and dt < 1.0, (hit[0][0], brute, dt)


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
