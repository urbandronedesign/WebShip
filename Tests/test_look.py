"""webship/look.py: a Twinmotion image's exposure and white balance as WebShip numbers (no Unreal). Run with the engine Python:

    python Tests/test_look.py

The inventory shapes are what tmfile.inventory writes (tmfile._collapse): one value when every image agrees, else
{"by_media": {image: value}}; the booleans and floats are _value's (3 bool, 12 float).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import look  # noqa: E402


def media(*names):
    return [{"name": n, "kind": "image", "has_pose": True} for n in names]


def test_exposure_ev_is_the_one_mapping():
    assert look.exposure_ev(-4.0, -5.0) == 1.0 * look.EV_PER_TM_STEP         # relative to the reference, not absolute
    assert look.exposure_ev(-5.0, -5.0) == 0.0
    assert look.exposure_ev(-6.5, -6.5) == 0.0                               # Twinmotion's absolute -6.5 does not black the scene out
    assert look.exposure_ev(10.0, 0.0) == look.EV_LIMIT and look.exposure_ev(-10.0, 0.0) == -look.EV_LIMIT
    assert look.exposure_ev(0.3333333, 0.0) == 0.333


def test_image_look_reads_mode_bias_and_white_balance():
    exp = {"mAutoExposureToggle": False, "mAutoExposureBias": 0.5, "mManualExposureBias": -6.5, "mWhiteTemperature": 6500.0}
    assert look.image_look(exp, "Image1") == {"exposure_mode": "manual", "tm_bias": -6.5, "white_temperature": 6500.0}
    exp["mAutoExposureToggle"] = True                                        # auto: the compensation is the bias
    assert look.image_look(exp, "Image1")["tm_bias"] == 0.5 and look.image_look(exp, "Image1")["exposure_mode"] == "auto"
    # per image, matched by name exactly and then folded
    per = {"mAutoExposureToggle": {"by_media": {"Image1": True, "Image2": False}},
           "mAutoExposureBias": {"by_media": {"Image1": 1.0, "Image2": 2.0}},
           "mManualExposureBias": {"by_media": {"Image1": -3.0, "Image2": -4.0}}}
    assert look.image_look(per, "Image1")["tm_bias"] == 1.0 and look.image_look(per, "Image 2")["tm_bias"] == -4.0
    assert look.image_look(per, "Other") == {"exposure_mode": None, "tm_bias": None, "white_temperature": None}
    # no toggle: the manual bias if there is one; a white balance that is not Kelvin is dropped
    assert look.image_look({"mManualExposureBias": -2.0, "mWhiteTemperature": 3.0}, "x") == \
        {"exposure_mode": None, "tm_bias": -2.0, "white_temperature": None}
    assert look.image_look(None, "x") == {"exposure_mode": None, "tm_bias": None, "white_temperature": None}
    assert look.image_look({"mManualExposureBias": True}, "x")["tm_bias"] is None      # a bool is not a number


def test_looks_are_relative_to_the_median_image():
    inv = {"exposure": {"mAutoExposureToggle": False,
                        "mManualExposureBias": {"by_media": {"Image1": -6.0, "Image2": -4.0, "Image3": -5.0, "Image4": -5.0}},
                        "mWhiteTemperature": {"by_media": {"Image1": 5200.0, "Image2": 6500.0, "Image3": 6500.0}}},
           "media": media("Image4", "Image1", "Image3", "Image2")}
    got = look.looks(inv)
    assert got["Image1"] == {"exposure_bias": -1.0, "white_temperature": 5200}
    assert got["Image2"] == {"exposure_bias": 1.0, "white_temperature": 6500}
    assert got["Image4"] == {"exposure_bias": 0.0}                                    # no white balance entry: key absent
    # every image agrees: nothing to change in the viewer, EV 0 everywhere
    same = {"exposure": {"mManualExposureBias": -6.5, "mWhiteTemperature": 6500.0}, "media": media("Image1", "Image2")}
    assert look.looks(same) == {"Image1": {"exposure_bias": 0.0, "white_temperature": 6500},
                                "Image2": {"exposure_bias": 0.0, "white_temperature": 6500}}
    assert look.looks(None) == {} and look.looks({}) == {} and look.looks({"exposure": {"mManualExposureBias": 1.0}}) == {}


def test_other_media_are_not_images():
    inv = {"exposure": {"mManualExposureBias": -1.0}, "media": [{"name": "Pano", "kind": "other"}, {"name": "Image1", "kind": "image"}]}
    assert list(look.looks(inv)) == ["Image1"]


def test_for_camera_folds_names():
    got = {"Image1": {"exposure_bias": 1.0}}
    assert look.for_camera(got, "Image1") == {"exposure_bias": 1.0} and look.for_camera(got, "image 1") == {"exposure_bias": 1.0}
    assert look.for_camera(got, "Camera 1") == {}
    d = look.for_camera(got, "Image1")
    d["x"] = 1
    assert "x" not in got["Image1"]                                                  # a copy


def test_volume_takes_the_first_image_in_tour_order():
    inv = {"exposure": {"mManualExposureBias": {"by_media": {"Image2": -4.0, "Image10": -5.0, "Image1": -6.0}},
                        "mWhiteTemperature": {"by_media": {"Image2": 6500.0, "Image10": 6500.0, "Image1": 5200.0}}},
           "media": media("Image10", "Image2", "Image1")}
    v = look.volume_look(inv)
    assert v == {"look_ev": -1.0, "white_temp": 5200.0}, v                           # Image1 (not Image10, not file order): -6 against the median -5
    assert look.volume_look(None) == {} and look.volume_look({"media": media("Image1")}) == {}


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} passed")
