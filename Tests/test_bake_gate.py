"""Measured bake gate (webship/bake_gate.py): pass, fail on black, fail on noise, missing metrics, no Unreal.

    python Tests/test_bake_gate.py

Fixture: Tests/fixtures/lightmap_audit_serre.json is a trimmed real lightmap_audit.json of Serre_GRP01 (10 of 446
nodes, picked to include the blackest and the noisiest). The scene as a whole would fail the gate on those nodes, so
the passing case is built from the clean ones by name.
"""

import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import bake_gate, profiles  # noqa: E402

AUDIT = json.loads((ROOT / "Tests" / "fixtures" / "lightmap_audit_serre.json").read_text(encoding="utf-8"))
TH = {"quality": "Preview", "black_share_max": 0.03, "noise_max": 0.08}
CLEAN = ("Motion_play_0", "Motion_play_1", "Motion_play_3", "Nordic_Forest_Tree_Trunk_Spruce_Large_5")


def _clean() -> dict:
    a = copy.deepcopy(AUDIT)
    a["nodes"] = [n for n in a["nodes"] if n["node"] in CLEAN]
    assert len(a["nodes"]) == 4
    return a


def test_pass():
    r = bake_gate.evaluate(_clean(), TH)
    assert r["passed"] and not r["reasons"], r
    assert r["metrics"]["black_share"] < 0.001 and r["metrics"]["noise_p90"] < 0.08, r["metrics"]


def test_fail_on_black():
    a = _clean()
    a["nodes"].append(next(n for n in AUDIT["nodes"] if n["node"] == "Group_1_2"))   # 377 texels, all black
    r = bake_gate.evaluate(a, TH)
    assert not r["passed"] and any("black share" in x for x in r["reasons"]), r
    assert not any("noise" in x for x in r["reasons"]), r["reasons"]


def test_fail_on_noise():
    a = _clean()
    a["nodes"].append(next(n for n in AUDIT["nodes"] if n["node"] == "Motion_play_62"))   # noise 1.7, 423 texels
    r = bake_gate.evaluate(a, TH)
    assert not r["passed"] and any("noise" in x for x in r["reasons"]), r
    assert not any("black share" in x for x in r["reasons"]), r["reasons"]


def test_weighting_small_node_cannot_fail():
    a = _clean()
    a["nodes"].append(next(n for n in AUDIT["nodes"] if n["node"] == "Rope_3D_Model_01"))   # 1 texel, black
    assert bake_gate.evaluate(a, TH)["passed"]


def test_missing_metrics():
    r = bake_gate.evaluate({"nodes": []}, TH)
    assert not r["passed"] and "no scored nodes" in r["reasons"][0], r
    a = _clean()
    for n in a["nodes"]:
        n.pop("blackShare"), n.pop("noise")
    r = bake_gate.evaluate(a, TH)
    assert not r["passed"] and len(r["reasons"]) == 2 and all("nothing to gate on" in x for x in r["reasons"]), r
    r = bake_gate.evaluate(_clean(), {})
    assert not r["passed"] and any("missing from the profile" in x for x in r["reasons"]), r


def test_one_dominant_node_is_capped():
    # 1 node = 90 % of the covered texels, fully black; 49 others clean. Uncapped the share is 0.9; capped, that node weighs
    # NODE_WEIGHT_CAP of the total (200 of 10000), renormalised by the capped weights: 200 / (200 + 1000) = 0.167, far under 0.9.
    nodes = [{"node": "big", "covered": 9000, "blackShare": 1.0, "noise": 0.0}]
    nodes += [{"node": f"n{i}", "covered": 1000 / 49, "blackShare": 0.0, "noise": 0.0} for i in range(49)]
    r = bake_gate.evaluate({"nodes": nodes}, {"black_share_max": 0.15, "noise_max": 0.08})
    assert 0.16 < r["metrics"]["black_share"] < 0.17, r["metrics"]
    assert r["metrics"]["black_nodes_over_half"] == 1 and r["metrics"]["top_black"][0]["node"] == "big", r["metrics"]


def test_fallback_default_limit():
    assert profiles.BAKE_FALLBACK["test_bake"]["black_share_max"] == 0.15
    for name in profiles.names():
        assert profiles.load(name)["bake"]["test_bake"]["black_share_max"] == 0.15, name


def test_profile_thresholds_and_cli_records_intake():
    for name in profiles.names():
        t = profiles.bake_settings(name, {})["test_bake"]
        assert t["black_share_max"] > 0 and t["noise_max"] > 0, name
    with tempfile.TemporaryDirectory() as d:
        ws = Path(d) / "WebShip"
        (ws / "three" / "testbake").mkdir(parents=True)
        (ws / "intake.json").write_text(json.dumps({"profile": "interior", "steps": {"x": 1},
                                                    "lighting": {"test_bake": {"noise_max": 0.0001}}}), encoding="utf-8")
        (ws / "three" / "testbake" / "lightmap_audit.json").write_text(json.dumps(_clean()), encoding="utf-8")
        assert bake_gate.main([d]) == 1                         # the owner's tighter noise_max wins, black_share_max stays the profile's
        step = json.loads((ws / "intake.json").read_text(encoding="utf-8"))
        assert step["steps"]["x"] == 1 and step["steps"]["testbake_gate"]["passed"] is False, step
        assert (ws / "reports" / "testbake_gate.md").is_file()
        (ws / "intake.json").write_text(json.dumps({"profile": "interior"}), encoding="utf-8")
        assert bake_gate.main([d]) == 0
        (ws / "three" / "testbake" / "lightmap_audit.json").unlink()
        assert bake_gate.main([d]) == 1                         # no audit file: a FAIL line, not a traceback


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if failed else 0)
