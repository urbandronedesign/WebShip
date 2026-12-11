"""Bake audit (webship/bake_log.py): parse the trimmed Serre_GRP01 Lightmass log, no Unreal.

    python Tests/test_bake_log.py

Fixture: Tests/fixtures/lightmass_serre.log is the bake of Serre_GRP01, 2026-12-10 (the 5th and last one that day:
Lightmass 5:40 min, 1087 meshes, 20 warnings), trimmed around the run and redacted (user folder, IPs, host name).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import bake_log  # noqa: E402

TEXT = (ROOT / "Tests" / "fixtures" / "lightmass_serre.log").read_text(encoding="utf-8")
P = bake_log.parse(TEXT)


def _pcts(mesh_name: str, kind: str = "overlap") -> set:
    return {w["overlap_pct"] for w in P["uv_warnings"] if w["mesh_name"] == mesh_name and w["kind"] == kind}


def test_run_summary():
    assert P["bake_found"] and P["map"] == "Serre_GRP01", P["map"]
    assert P["result"] == "success" and P["errors"] == 0 and P["warnings"] == 20, (P["result"], P["warnings"])
    assert P["meshes_stored"] == 1087 and P["clusters"] == 4, (P["meshes_stored"], P["clusters"])
    assert P["lightmap_texture_mb"] == 14.2 and P["lightmap_textures"] == 8 and P["shadowmap_mb"] == 0.0
    assert P["built_package"] == "/Game/Maps/Serre_GRP01_BuiltData", P["built_package"]


def test_lightmass_time():
    # "Lightmass on <host>: 5:40 min total" = 340 s
    assert P["lightmass_seconds"] == 340 and "Lightmass on" in P["how"], (P["lightmass_seconds"], P["how"])
    assert abs(bake_log._seconds("2:01:04", "hours") - 7264) < 1e-6 and bake_log._seconds("8.43", "sec") == 8.43


def test_atlases():
    a = P["atlases"]
    assert len(a) == 8, len(a)
    assert sum(x["kind"] == "HQ" for x in a) == 4 and sum(x["kind"] == "LQ" for x in a) == 4
    assert any(x["kind"] == "HQ" and x["w"] == 2048 and x["h"] == 2048 and x["name"] == "HQ_Lightmap0_1" for x in a)
    assert any(x["kind"] == "LQ" and x["format"] == "TFO_DXT1" for x in a)


def test_volumetric():
    v = P["volumetric"]
    assert v["bricks"] == 1082 and v["brick_data_mb"] == 4.4 and v["indirection"] == "32x32x16", v


def test_uv_warnings():
    # The LAST run's own values. Rock_5 is logged once per component that uses it, with 1.1/1.6/1.9/14.2 %: the 14.2 is the
    # one that matters (the earlier backup logs of the same morning show Rock_5 at other values, hence "in", not "==").
    assert 14.2 in _pcts("Rock_5") and _pcts("Rock_5") == {1.1, 1.6, 1.9, 14.2}, _pcts("Rock_5")
    assert _pcts("Rock_3") == {14.5} and _pcts("Kids_Game_P7Z") == {33.3} and _pcts("Bridge_01") == {12.5}
    # the "Object has overlapping UVs" line and its end-of-run summary copy collapse to one entry per mesh
    for m in ("Rock_5", "Rock_3", "Kids_Game_P7Z", "Bridge_01"):
        assert len(_pcts(m, "overlapping_uvs")) == 1
        assert sum(w["mesh_name"] == m and w["kind"] == "overlapping_uvs" for w in P["uv_warnings"]) == 1
    full = next(w for w in P["uv_warnings"] if w["mesh_name"] == "Bridge_01")
    assert full["mesh"] == "/Game/TM/Serre_GRP01/serre/Geometries/Bridge_01.Bridge_01", full["mesh"]


def test_markdown():
    md = bake_log.to_markdown(P, 59793714)
    assert "## Lightmap UV warnings" in md and "| Mesh | Kind | Overlap % | Other values |" in md
    assert "| Kids_Game_P7Z | overlap | 33.3 |" in md and "| Rock_5 | overlap | 14.2 | 1.9, 1.6, 1.1 |" in md
    assert md.index("Kids_Game_P7Z | overlap") < md.index("Rock_3 | overlap") < md.index("Bridge_01 | overlap")
    assert "5m 40s" in md and "57.0 MB" in md and "## What this means" in md and "HQ_Lightmap0_1" in md


def test_no_bake_and_failure():
    assert bake_log.parse("LogInit: nothing here\n")["bake_found"] is False
    died = bake_log.parse("LogInit: Command Line: x.uproject -run=resavepackages -buildlighting -map=M\n")
    assert died["bake_found"] and died["result"] is None and died["map"] == "M"
    fail = bake_log.parse("LogStaticLightingSystem: Running Lightmass w/ Sorting mode ENABLED\n"
                          "LogInit: Display: Failure - 2 error(s), 1 warning(s)\n")
    assert fail["result"] == "failure" and fail["errors"] == 2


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
