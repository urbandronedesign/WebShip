"""webship/lamps.py: which lamps are matched to WebShip's sun and which are left alone. No Unreal:

    python Tests/test_lamps.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Plugins" / "WebShip" / "Content" / "Python"))
from webship import lamps  # noqa: E402

K = lamps.LAMP_SCALE


def near(a, b):
    return abs(a - b) < 1e-3


def tagged(original, given):
    return lamps.read_tag(["Other", f"{lamps.TAG}{original:.6g}|{given:.6g}"])


def test_a_lamp_at_its_exported_value_is_scaled():
    what, original, new = lamps.plan(750.0, None, {750.0, 300.0}, K)
    assert what == "set" and original == 750.0 and near(new, 25.0)


def test_a_second_run_does_not_scale_twice():
    assert lamps.plan(25.0, tagged(750.0, 25.0), {750.0}, K)[0] == "same"
    v = 36.496349 * K                                  # rounding in the tag must not look like a change by hand
    assert lamps.plan(v, tagged(36.496349, v), {36.496349}, K)[0] == "same"


def test_another_scale_starts_from_the_exported_value():
    assert lamps.plan(25.0, tagged(750.0, 25.0), {750.0}, 1.0) == ("set", 750.0, 750.0)
    assert near(lamps.plan(25.0, tagged(750.0, 25.0), None, 0.1)[2], 75.0)      # the tag is enough without the export


def test_a_lamp_set_by_hand_is_kept():
    assert lamps.plan(17.0, None, {750.0}, K) == ("hand", 17.0, 17.0)
    assert lamps.plan(40.0, tagged(750.0, 25.0), {750.0}, K)[::2] == ("hand", 40.0)
    assert lamps.plan(750.0, tagged(750.0, 25.0), {750.0}, K)[::2] == ("hand", 750.0)      # put back by hand


def test_no_export_to_compare_with_changes_nothing():
    assert lamps.plan(750.0, None, None, K) == ("unknown", 750.0, 750.0)


def test_exported_reads_lamps_only():
    d = Path(tempfile.mkdtemp())
    f = d / "s.udatasmith"
    f.write_text('<DatasmithUnrealScene><Light type="SpotLight"><Intensity value="750.0"/></Light>'
                 '<Light type="AreaLight"><Intensity value="300.0"/></Light>'
                 '<Light type="DirectionalLight"><Intensity value="9.0"/></Light></DatasmithUnrealScene>', encoding="utf-8")
    assert lamps.exported(str(f)) == {750.0, 300.0}
    f.write_text("<broken", encoding="utf-8")
    assert lamps.exported(str(f)) is None
    assert lamps.exported(str(d / "gone.udatasmith")) is None and lamps.exported("x.usdc") is None and lamps.exported(None) is None


def test_scale_of():
    assert lamps.scale_of(None) == K and lamps.scale_of(1) == 1.0 and lamps.scale_of(0) == 0.0
    for bad in ("1", -1, True, float("nan")):
        try:
            lamps.scale_of(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
    print("PASS")
