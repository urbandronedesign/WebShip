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
