"""Test bake runs (webship/testbake.py + bake_log.find_run): compare two runs, render one, pick a bake log by map name. No Unreal.

Fixtures: Tests/fixtures/testbake_run1.json / testbake_run2.json are hand-made runs with the Serre_GRP01 numbers of
2026-12-10 (Lightmass 340 s, BuiltData 59.8 MB, 4 atlases, waste 0.503, black 0.00895, noise 0.001, blockiness 1.00);
run 2 is the same bake with compression off (BuiltData 2.5x, blockiness still 1.0).
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import bake_log, testbake  # noqa: E402

FIX = ROOT / "Tests" / "fixtures"
R1 = json.loads((FIX / "testbake_run1.json").read_text(encoding="utf-8"))
R2 = json.loads((FIX / "testbake_run2.json").read_text(encoding="utf-8"))


def _row(md: str, label: str) -> list[str]:
    line = next(l for l in md.splitlines() if l.startswith(f"| {label} |"))
    return [c.strip() for c in line.strip("|").split("|")]


def test_compare_signs():
    md = testbake.compare_runs(R1, R2)
    assert "# Test bake 1 vs 2" in md
    lm = _row(md, "Lightmass time")
    assert lm[1] == "5m 40s" and lm[2] == "5m 52s" and lm[3] == "+0m 12s", lm
    bd = _row(md, "BuiltData")
    assert bd[1] == "59.8 MB" and bd[2] == "149.5 MB" and bd[3] == "+89.7 MB" and bd[4] == "+150%", bd
    assert _row(md, "Blockiness (median)")[3] == "0"
    assert _row(md, "Waste (median)")[1] == "0.503"
    assert _row(md, "Black share (median)")[1] == "0.00895"
    back = _row(testbake.compare_runs(R2, R1), "BuiltData")
    assert back[3] == "-89.7 MB" and back[4] == "-60%", back
    assert "- compress: on -> off" in md and "lightmap_res" not in md


def test_compare_writes_file():
    tmp = tempfile.mkdtemp()
    try:
        d = Path(tmp, "WebShip", "reports", "testbake")
        d.mkdir(parents=True)
        shutil.copy(FIX / "testbake_run1.json", d / "1.json")
        shutil.copy(FIX / "testbake_run2.json", d / "2.json")
        assert testbake.run_numbers(tmp) == [1, 2] and testbake.next_run(tmp) == 3
        text = testbake.compare(tmp, 1, 2)
        assert (d / "compare_1_2.md").read_text(encoding="utf-8") == text
        try:
            testbake.compare(tmp, 1, 9)
            assert False, "missing run must raise"
        except FileNotFoundError:
            pass
    finally:
        shutil.rmtree(tmp)


def test_markdown():
    md = testbake.to_markdown(R1)
    for want in ("# Test bake 1", "5m 40s", "59.8 MB", "0.503", "0.00895", "0.001", "HQ_Lightmap0_1", "- compress: on", "Preview"):
        assert want in md, want
    assert "Preview, Lightmass 5m 40s, BuiltData 59.8 MB, 4 atlases" in testbake.summary_line(R1)


_CMD = ("LogInit: Command Line: x.uproject -run=resavepackages -buildlighting -quality={q} -map={m} -allowcommandletrendering\n")
_RUN = ("LogStaticLightingSystem: Running Lightmass w/ ImmediateImport mode ENABLED\n"
        "Lightmass on PC: 5:40 min total\n"
        "LogInit: Display: Success - 0 error(s), 0 warning(s)\n")


def test_find_run_by_map_name():
    tmp = tempfile.mkdtemp()
    try:
        logs = Path(tmp, "Saved", "Logs")
        logs.mkdir(parents=True)
        Path(tmp, "X.uproject").write_text("{}", encoding="utf-8")
        old, new = logs / "X-backup-1.log", logs / "X.log"
        old.write_text(_CMD.format(q="Preview", m="Serre_TestBake") + _RUN, encoding="utf-8")
        new.write_text(_CMD.format(q="Production", m="Serre") + _RUN.replace("5:40", "30:00"), encoding="utf-8")
        os.utime(old, (1_000_000, 1_000_000))        # the newest log holds ANOTHER map's bake
        got = bake_log.find_run(tmp, "Serre_TestBake")
        assert got and got[1] == str(old) and got[0]["lightmass_seconds"] == 340, got
        assert testbake._quality_of(old.read_text(encoding="utf-8"), "Serre_TestBake") == "Preview"
        assert bake_log.find_run(tmp, "Serre")[1] == str(new)
        assert bake_log.find_run(tmp, "Nope") is None
    finally:
        shutil.rmtree(tmp)


def test_find_run_on_serre_log():
    tmp = tempfile.mkdtemp()
    try:
        logs = Path(tmp, "Saved", "Logs")
        logs.mkdir(parents=True)
        shutil.copy(FIX / "lightmass_serre.log", logs / "Y.log")
        Path(tmp, "Y.uproject").write_text("{}", encoding="utf-8")
        got = bake_log.find_run(tmp, "Serre_GRP01")
        assert got and got[0]["lightmass_seconds"] is not None and got[0]["map"] == "Serre_GRP01"
        assert bake_log.find_run(tmp, "Serre_GRP01_TestBake") is None
    finally:
        shutil.rmtree(tmp)



def test_reference_ini_write_restore():
    """6b: the reference bake's DefaultLightmass.ini, written for that bake only; the project's own put back."""
    tmp = tempfile.mkdtemp()
    try:
        ini = os.path.join(tmp, "Config", "DefaultLightmass.ini")
        testbake.write_reference_ini(tmp)
        text = open(ini, encoding="utf-8").read()
        assert "[DevOptions.StaticLightingProductionQuality]" in text and "NumHemisphereSamplesScale=16" in text, text
        assert "NumPenumbraShadowRaysScale=64" in text and "IndirectPhotonDensity=2400" in text, text
        assert "IndirectIrradiancePhotonDensity=1200" in text, text
        assert "removed" in testbake.restore_reference_ini(tmp) and not os.path.exists(ini)
        with open(ini, "w", encoding="utf-8") as f:
            f.write("[DevOptions.PhotonMapping]\nIndirectPhotonDensity=900\n")
        testbake.write_reference_ini(tmp)
        testbake.write_reference_ini(tmp)                    # twice (an interrupted run): the own file stays kept aside
        assert "2400" in open(ini, encoding="utf-8").read()
        testbake.restore_reference_ini(tmp)
        assert open(ini, encoding="utf-8").read().endswith("IndirectPhotonDensity=900\n")
        assert not os.path.exists(ini + testbake.REFINI_BACKUP)
        assert testbake.restore_reference_ini(tmp) == "nothing to restore"
    finally:
        shutil.rmtree(tmp)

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
