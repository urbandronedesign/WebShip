"""Lighting layers (webship/light_layers.py, Phase 2 D7): groups from intake patterns, the default grouping, the light
state of base / layer / merged layer as a pure plan over fake lights, the layer plan and layers.json. No Unreal."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import light_layers as ll  # noqa: E402

LABELS = ["Spot_Kitchen_01", "Spot_Kitchen_02", "Pendant_Living", "Lamp (2)", "Lamp (3)", "Wall_Hall_1",
          "Wall_Hall_2", "Wall_Hall_3", "Desk"]


def test_label_prefix():
    assert ll.label_prefix("Spot_Kitchen_03") == "Spot_Kitchen"
    assert ll.label_prefix("Lamp (2)") == "Lamp"
    assert ll.label_prefix("Pendant12") == "Pendant"
    assert ll.label_prefix("Spot_01_2") == "Spot"
    assert ll.label_prefix("42") == "42"            # never empty
    assert ll.label_prefix("Desk") == "Desk"


def test_default_groups_one_per_lamp_up_to_8():
    few = ll.default_groups(LABELS[:5])
    assert list(few) == sorted(LABELS[:5]) and all(v == [k] for k, v in few.items())
    assert len(ll.default_groups(LABELS[:8])) == 8


def test_default_groups_by_prefix_above_8():
    g = ll.default_groups(LABELS)
    assert g == {"Desk": ["Desk"], "Lamp": ["Lamp (2)", "Lamp (3)"], "Pendant_Living": ["Pendant_Living"],
                 "Spot_Kitchen": ["Spot_Kitchen_01", "Spot_Kitchen_02"],
                 "Wall_Hall": ["Wall_Hall_1", "Wall_Hall_2", "Wall_Hall_3"]}, g


def test_groups_from_intake_patterns():
    intake = {"lights": {"groups": {"Kitchen": ["spot_kitchen*"], "Living": "Pendant_*", "Walls": ["Wall_*", "Spot_*"],
                                    "Nothing": ["Garage*"]}}}
    g = ll.groups_for(LABELS, intake)
    assert g["Kitchen"] == ["Spot_Kitchen_01", "Spot_Kitchen_02"]        # case-insensitive
    assert g["Living"] == ["Pendant_Living"]
    assert g["Walls"] == ["Wall_Hall_1", "Wall_Hall_2", "Wall_Hall_3"]   # first group wins: the spots are the kitchen's
    assert "Nothing" not in g
    assert ll.groups_for(LABELS, {}) == ll.default_groups(LABELS)


FAKE = [{"label": "WS_Sun", "kind": "sun"}, {"label": "WS_SkyLight", "kind": "sky"}, {"label": "WS_HDRISky", "kind": "dome"},
        {"label": "Spot_Kitchen_01", "kind": "lamp"}, {"label": "Spot_Kitchen_02", "kind": "lamp"},
        {"label": "Pendant_Living", "kind": "lamp"}, {"label": "Desk", "kind": "lamp"}, {"label": "Fog", "kind": "other"}]
GROUPS = {"Kitchen": ["Spot_Kitchen_01", "Spot_Kitchen_02"], "Living": ["Pendant_Living"]}


def _on(state):
    return {k for k, v in state.items() if v.get("affects_world")}


def test_state_base():
    s = ll.plan_state(FAKE, GROUPS, None)
    # the grouped lamps off; the ungrouped lamp (Desk), sun, sky and dome as the map has them (a night preset's sun
    # stays off, a fast-bake map's lamps stay off)
    assert _on(s) == set(), s
    assert s == {l: {"affects_world": False} for l in ("Spot_Kitchen_01", "Spot_Kitchen_02", "Pendant_Living")}, s


def test_state_layer():
    s = ll.plan_state(FAKE, GROUPS, "Kitchen")
    assert _on(s) == {"Spot_Kitchen_01", "Spot_Kitchen_02"}, s
    assert s["WS_SkyLight"] == {"affects_world": False, "intensity": 0.0}
    assert s["WS_Sun"] == {"affects_world": False}
    assert s["WS_HDRISky"] == {"hidden": True}
    assert s["Desk"] == {"affects_world": False}


def test_state_merged_and_unknown():
    assert _on(ll.plan_state(FAKE, GROUPS, ["Kitchen", "Living"])) == {"Spot_Kitchen_01", "Spot_Kitchen_02", "Pendant_Living"}
    try:
        ll.plan_state(FAKE, GROUPS, "Garage")
    except KeyError as e:
        assert "Garage" in str(e)
    else:
        raise AssertionError("an unknown group must raise")


def test_layer_plan_and_merged():
    g = {f"Room {i}": [f"L{i}"] for i in range(10)}
    plan = ll.layer_plan(g)
    ids = [p["id"] for p in plan]
    assert ids[0] == "base" and ids[1] == "Room_0" and len(ids) == 1 + 10 + 2
    m4 = next(p for p in plan if p["id"] == "_merged_4")
    assert m4["groups"] == [f"Room {i}" for i in range(3, 10)]
    m8 = next(p for p in plan if p["id"] == "_merged_8")
    assert m8["groups"] == ["Room 7", "Room 8", "Room 9"]
    assert [p["id"] for p in ll.layer_plan({"A b": ["x"], "A_b": ["y"], "base": ["z"]})] == ["base", "A_b", "A_b_2", "base_2"]
    # one folder on Windows: ids differ case-insensitively
    assert [p["id"] for p in ll.layer_plan({"Kitchen": ["x"], "kitchen": ["y"], "Base": ["z"]})] == \
        ["base", "Kitchen", "kitchen_2", "Base_2"]


def test_emissive_rule():
    # base: every grouped lamp's shade bakes no light, the rest as the map has it
    assert ll.emissive_rule(GROUPS, None) == {"off_lamps": ["Pendant_Living", "Spot_Kitchen_01", "Spot_Kitchen_02"],
                                             "keep_lamps": [], "others_off": False}
    # a layer: only its lamps' shades keep it, everything else off
    assert ll.emissive_rule(GROUPS, "Kitchen") == {"off_lamps": ["Pendant_Living"],
                                                  "keep_lamps": ["Spot_Kitchen_01", "Spot_Kitchen_02"], "others_off": True}
    assert ll.emissive_rule(GROUPS, ["Kitchen", "Living"])["off_lamps"] == []


def test_emissive_name_whole_words():
    for yes in ("M_LampShade", "MI_Emissive_2", "Bulb01", "M_Glow", "LED_strip", "M_Ceiling_Light"):
        assert ll.emissive_name(yes), yes
    for no in ("Lightwood", "M_Flamingo", "MI_Oak", "Highlight", "M_Bulbous"):
        assert not ll.emissive_name(no), no


def test_layers_json():
    doc = ll.layers_doc(GROUPS, {"Kitchen": ["MI_Bulb", "MI_Bulb"]}, "/Game/Maps/House")
    assert doc["groups"][0] == {"name": "Kitchen", "id": "Kitchen", "lamps": GROUPS["Kitchen"], "shade_materials": ["MI_Bulb"]}
    assert doc["groups"][1]["shade_materials"] == []
    assert doc["layers"] == ["base", "Kitchen", "Living"] and doc["merged"] == []
    tmp = tempfile.mkdtemp()
    try:
        p = ll.write_layers_json(os.path.join(tmp, "layers", "layers.json"), doc)
        assert json.loads(Path(p).read_text(encoding="utf-8")) == doc
    finally:
        shutil.rmtree(tmp)


def _presets():
    """The real lighting_presets.PRESETS: lighting_presets / intake import unreal at module level, so a stub (light_layers
    itself was imported above without one: its unreal stays None)."""
    from unittest import mock
    sys.modules.setdefault("unreal", mock.MagicMock())
    from webship.lighting_presets import PRESETS
    return PRESETS


def test_scenario_ids_validated_against_presets():
    presets = _presets()
    assert {"day", "golden_hour", "night"} <= set(presets)
    assert ll.scenario_ids({}) == [] and ll.scenario_ids({"lighting": {}}) == []          # absent = no scenarios
    for bad in ("night", {"night": 1}, 3):              # not a list: the intended message, not a crash
        try:
            ll.scenario_ids({"lighting": {"scenarios": bad}})
        except ValueError as e:
            assert "list of preset ids" in str(e), e
        else:
            raise AssertionError(f"scenarios {bad!r} must raise")
    # intake order, duplicates dropped, the real map's own preset dropped (it is the real base already)
    intake = {"lighting": {"preset": "day", "scenarios": ["golden_hour", "night", "night", "day"]}}
    assert ll.scenario_ids(intake) == ["golden_hour", "night"]
    try:
        ll.scenario_ids({"lighting": {"scenarios": ["night", "sunset"]}})
    except ValueError as e:
        assert "sunset" in str(e) and "golden_hour" in str(e), e
    else:
        raise AssertionError("an unknown preset id must raise")


def test_scenarios_in_layers_json():
    _presets()
    sc = ll.scenarios_doc(["golden_hour", "night"])
    presets = _presets()
    assert sc == [{"id": "golden_hour", "label": "Golden hour", "layer_id": "scenario_golden_hour",
                   "exposure": presets["golden_hour"]["hdri_exposure"]},
                  {"id": "night", "label": "Night", "layer_id": "scenario_night",
                   "exposure": presets["night"]["hdri_exposure"]}], sc
    assert ll.base_exposure({"lighting": {"preset": "day", "hdri_exposure": 9}}) == presets["day"]["hdri_exposure"]
    assert ll.base_exposure({"lighting": {"hdri_exposure": 2.5}}) == 2.5
    assert ll.base_exposure({}) == 2.0                  # lighting.setup's default
    assert ll.base_label({"lighting": {"preset": "overcast"}}) == "Overcast"
    assert ll.base_label({}) == ll.BASE_LABEL == "Day"
    day = {"lighting": {"preset": "day"}}
    doc = ll.layers_doc(GROUPS, {}, "/Game/Maps/House", sc, ll.base_label(day), ll.base_exposure(day))
    assert doc["scenarios"] == sc and doc["base_label"] == "Day, partly cloudy"
    assert doc["base_exposure"] == presets["day"]["hdri_exposure"]
    assert doc["layers"] == ["base", "Kitchen", "Living"]         # scenarios are bakes of their own, not group layers
    assert ll.layers_doc(GROUPS)["scenarios"] == []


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
