"""Scene-level bake rules (webship/bake_rules_scene.py) on recorded facts, no Unreal. Run with the engine Python:

    python Tests/test_bake_rules_scene.py

Fixture: fixtures/bake_facts_scene.json, hand-made: a mirrored chair, two tables on one spot (plus a hidden third and a
far one), an emissive lamp shade with the flag off (and one with it on), a 2-triangle plane, five overlapping
Stationary lights, a spot with a 500 m radius, spots of 36 / 40 / 584, a white 0.95 wall over 40 m2 and a 0.01 black
crate, Compress Lightmaps on, a mesh whose LOD1 lightmap UVs do not follow, and Area_light_2: a Blueprint-built copy of
the 2-triangle plane ("bp": true), whose write would not survive the save.
"""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))

from webship import bake_rules, bake_rules_scene, profiles  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "bake_facts_scene.json"
CFG = profiles.bake_settings("interior", overrides={})


def ctx(cfg=None, **kw):
    c = bake_rules.load(str(FIXTURE), cfg if cfg is not None else CFG)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def rows_of(c, rule):
    return [r for r in bake_rules.audit(c)["rows"] if r["rule"] == rule]


def labels(c, rule):
    return sorted(r["label"] for r in rows_of(c, rule))


def test_registered_into_bake_rules():
    for rule in bake_rules_scene.RULES:
        assert rule in bake_rules.RULES
    assert len([r for r in bake_rules.RULES if r is bake_rules_scene.rule_mirrored]) == 1
    for a in ("hide_duplicate", "emissive_static", "two_sided_lighting", "clamp_radius", "compress_lightmaps_off"):
        assert bake_rules.implemented(a), a
    assert "fix_mirrored" in bake_rules.ACTIONS and not bake_rules.implemented("fix_mirrored")
    assert bake_rules.implemented("lod_uv_copy")                  # bake_rules.act_lod_uv_copy (step 3f)
    for cat in ("geometry", "lights", "materials", "settings", "web"):
        assert cat in bake_rules.CATEGORY_LABEL


def test_mirrored_fails_and_is_gated():
    c = ctx()
    rows = rows_of(c, "mirrored")
    assert [r["label"] for r in rows] == ["Chair_Mirrored"]
    r = rows[0]
    assert (r["category"], r["severity"], r["scope"], r["action"]) == ("geometry", "fail", "both", "fix_mirrored")
    assert "mirror the object in the source" in r["reason"]
    assert r in bake_rules.gate(bake_rules.audit(c)["rows"])
    # a fail row is never dispatched, the stub never raises
    assert bake_rules.run_actions([r]) == (0, [])
    # two negative axes are a rotation, not a mirror
    c2 = ctx()
    c2.world_facts["scene"]["comps"][0]["scale"] = [-1, -1, 1]
    assert rows_of(c2, "mirrored") == []


def test_coplanar_duplicate_second_only():
    c = ctx()
    rows = rows_of(c, "coplanar-duplicate")
    assert [r["label"] for r in rows] == ["Table_B"]            # not Table_A (kept), Table_C (hidden), Table_Far
    r = rows[0]
    assert (r["category"], r["severity"], r["scope"], r["action"]) == ("geometry", "warn", "both", "hide_duplicate")
    assert "Table_A" in r["reason"] and r["metrics"]["twin"] == "Table_A"
    c2 = ctx()
    c2.world_facts["scene"]["comps"][2]["pos"][0] += 2.0          # 2 cm off: no longer a twin
    assert rows_of(c2, "coplanar-duplicate") == []


def test_emissive_not_baking():
    rows = rows_of(ctx(), "emissive-not-baking")
    assert [r["label"] for r in rows] == ["LampShade"]            # LampShade_Done has the flag on
    r = rows[0]
    assert (r["category"], r["severity"], r["scope"], r["action"]) == ("lights", "info", "both", "emissive_static")


def test_two_sided_plane():
    c = ctx()
    rows = rows_of(c, "two-sided-plane")
    assert [r["label"] for r in rows] == ["Square_Plane", "Area_light_2"]   # component order
    by = {r["label"]: r for r in rows}
    plain = by["Square_Plane"]
    assert (plain["category"], plain["severity"], plain["action"]) == ("geometry", "info", "two_sided_lighting")
    assert "bp" not in c.world_facts["scene"]["comps"][7]         # an old fixture entry: no key, the write as before
    # Blueprint-built (DatasmithAreaLight_C): no write is offered, the row says why and keeps its metrics
    bp = by["Area_light_2"]
    assert (bp["category"], bp["severity"], bp["action"]) == ("geometry", "info", None)
    assert bp["reason"].endswith(": built by the actor's Blueprint (DatasmithAreaLight_C...), a write here does not "
                                 "survive the save; change it in the Blueprint or convert the actor to a "
                                 "StaticMeshActor")
    assert bp["metrics"] == plain["metrics"]
    assert bake_rules.run_actions([bp]) == (0, [])                # no action, nothing dispatched
    c.world_facts["scene"]["comps"][13]["bp"] = False             # the flag off: the plain behaviour again
    assert [r["action"] for r in rows_of(c, "two-sided-plane") if r["label"] == "Area_light_2"] == ["two_sided_lighting"]
    c = ctx()
    assert labels(bake_rules.facts_from_json(bake_rules.facts_to_json(c), CFG), "two-sided-plane") == \
        ["Area_light_2", "Square_Plane"]                          # the flag survives the JSON round trip
    c = ctx()
    c.components[7]["zone"] = "far"                               # a backdrop is left alone
    assert labels(c, "two-sided-plane") == ["Area_light_2"]
    c = ctx()
    c.world_facts["scene"]["comps"][7]["two_sided"] = True
    c.world_facts["scene"]["comps"][13]["two_sided"] = True
    assert rows_of(c, "two-sided-plane") == []


def test_lamp_sanity():
    c = ctx()
    rad = rows_of(c, "lamp-radius")
    assert [r["label"] for r in rad] == ["Spot_Far"]              # 500 m vs a 28 m diagonal; Spot_Movable is skipped
    assert (rad[0]["action"], rad[0]["severity"], rad[0]["scope"]) == ("clamp_radius", "info", "both")
    assert rad[0]["metrics"]["target_cm"] == 2828.0
    assert labels(c, "lamp-intensity") == ["Spot_Bright"]         # 584 > 10 x 36; Spot_Far 40 is not
    assert all(r["action"] is None for r in rows_of(c, "lamp-intensity"))
    assert labels(c, "lamp-no-shadows") == ["Point_NoShadow"]     # Spot_Movable casts none but is not baked
    c2 = ctx(play_box=None)
    assert rows_of(c2, "lamp-radius") == []


def test_stationary_overlap():
    rows = rows_of(ctx(), "stationary-overlap")
    assert len(rows) == 1
    r = rows[0]
    assert (r["category"], r["severity"], r["scope"], r["action"]) == ("lights", "info", "apk", None)
    assert sorted(r["metrics"]["lights"]) == ["Stat_%d" % k for k in range(5)]     # Stat_Far is 100 m away
    c = ctx()
    c.world_facts["lights"][6]["mobility"] = "static"            # only four stationary left
    assert rows_of(c, "stationary-overlap") == []


def test_albedo_range():
    c = ctx()
    rows = rows_of(c, "albedo-range")
    assert sorted(r["label"] for r in rows) == ["MI_Black", "MI_White"]
    white = next(r for r in rows if r["label"] == "MI_White")
    assert white["metrics"]["m2"] == 40.0 and "too bright" in white["reason"] and "0.95" in white["reason"]
    assert all((r["category"], r["severity"], r["scope"], r["action"]) == ("materials", "info", "both", None)
               for r in rows)
    c.world_facts["scene"]["materials"]["/Game/WebShip/Materials/MI_White.MI_White"]["textured"] = True
    assert labels(c, "albedo-range") == ["MI_Black"]              # a colour map: the tint is not the albedo
    c = ctx()
    c.components[8]["mf"].set("surface_m2", 1.0)                   # 1 + 20 = 21 m2 still over; shrink both
    c.components[9]["mf"].set("surface_m2", 1.0)
    assert labels(c, "albedo-range") == ["MI_Black"]


def test_compress_lightmaps():
    rows = rows_of(ctx(), "compress-lightmaps")
    assert len(rows) == 1
    r = rows[0]
    assert (r["category"], r["severity"], r["scope"], r["action"]) == ("settings", "warn", "web", "compress_lightmaps_off")
    assert rows_of(ctx(dict(CFG, compress_lightmaps_web=True)), "compress-lightmaps") == []
    c = ctx()
    c.world_facts["compress_lightmaps"] = False
    assert rows_of(c, "compress-lightmaps") == []


def test_lod_uv_follow():
    c = ctx()
    rows = rows_of(c, "lod-uv-follow")
    assert [r["label"] for r in rows] == ["Statue"]
    assert (rows[0]["category"], rows[0]["severity"], rows[0]["scope"], rows[0]["action"]) == \
        ("web", "warn", "both", "lod_uv_copy")                    # Lightmass bakes the LODs too: both targets
    assert rows[0]["metrics"]["lods"] == [1], rows[0]["metrics"]   # an old recording: LOD1 only
    assert bake_rules.gate(rows) == []                            # visible, not a gate failure
    rows[0]["component"] = object()
    not_fixed = {"lod_uv_copy": lambda r: r.update(not_fixed=True)}
    assert bake_rules.run_actions(rows, not_fixed) == (0, [])     # no LOD changed: no fix, no failure
    assert rows[0]["severity"] == "warn" and bake_rules.gate(rows) == []   # never stops the run
    assert rows_of(ctx(deep=False), "lod-uv-follow") == []


def test_dispatch_by_id_with_mock_actions():
    c = ctx()
    rows = [r for r in bake_rules.audit(c)["rows"] if r["rule"] in (
        "coplanar-duplicate", "emissive-not-baking", "two-sided-plane", "lamp-radius", "compress-lightmaps", "mirrored",
        "lod-uv-follow")]
    for r in rows:                                                # in Unreal these carry their component
        if r["component"] is None:
            r["component"] = object()
    calls = []
    mock = {a: (lambda r, a=a: calls.append((a, r["label"]))) for a in
            ("hide_duplicate", "emissive_static", "two_sided_lighting", "clamp_radius", "compress_lightmaps_off",
             "fix_mirrored", "lod_uv_copy")}
    n, failures = bake_rules.run_actions(rows, mock)
    assert failures == []
    # fix_mirrored (a fail row) is skipped; every other action ran once; lod_uv_copy is a mock here (implemented)
    assert sorted(calls) == [("clamp_radius", "Spot_Far"), ("compress_lightmaps_off", "World Settings"),
                             ("emissive_static", "LampShade"), ("hide_duplicate", "Table_B"),
                             ("lod_uv_copy", "Statue"), ("two_sided_lighting", "Square_Plane")]
    assert n == 6


def test_scene_rows_do_not_touch_texel_accounting():
    c = ctx()
    res = bake_rules.audit(c)
    total = next(r for r in res["rows"] if r["rule"] == "texel-total")
    base = sum(bake_rules.texels(cf) for cf in c.components if bake_rules._lightmapped(cf))
    claimed = sum(bake_rules.texels(c.components[r["index"]]) for r in res["rows"]
                  if r["action"] and r["index"] is not None and r["rule"] != "texel-total")
    assert total["metrics"]["texels_kept"] == base - claimed
    assert all(r["texels"] == 0 and r["index"] is None for r in res["rows"]
               if r["rule"] in {f.__name__[5:].replace("_", "-") for f in bake_rules_scene.RULES})


def test_scene_facts_is_a_noop_off_unreal_and_on_loaded_facts():
    c = ctx()
    before = copy.deepcopy(c.world_facts)
    bake_rules_scene.scene_facts(None, c)
    assert c.world_facts == before
    assert not bake_rules.HAS_UNREAL


def test_facts_round_trip_json():
    c = ctx()
    d = bake_rules.facts_to_json(c)
    json.dumps(d)                                                 # no unreal objects, no refs
    assert d["world_facts"]["scene"]["comps"][0]["scale"] == [-1, 1, 1]
    c2 = bake_rules.facts_from_json(d, CFG)
    assert labels(c2, "mirrored") == ["Chair_Mirrored"]


def test_report_lists_mirrored_under_fix_in_source():
    import tempfile
    c = ctx()
    p = bake_rules.write_report("Scene", bake_rules.audit(c), str(Path(tempfile.mkdtemp()) / "r.md"))
    text = Path(p).read_text(encoding="utf-8")
    assert "## Fix in the source" in text and "Chair_Mirrored" in text.split("## Fix in the source")[1]
    assert "## Geometry" in text and "## Lights and emissive surfaces" in text


class _Struct:
    def __init__(self, **kw):
        self.d = dict(kw)

    def get_editor_property(self, k):
        return self.d[k]

    def set_editor_property(self, k, v):
        self.d[k] = v


class _Obj:
    """An Unreal object stand-in: structs read back as COPIES, as in Python-for-Unreal; `frozen` props ignore writes."""
    def __init__(self, frozen=(), **props):
        self.p, self.frozen, self.mods = dict(props), set(frozen), 0

    def modify(self):
        self.mods += 1

    def get_editor_property(self, k):
        v = self.p[k]
        return _Struct(**v.d) if isinstance(v, _Struct) else v

    def set_editor_property(self, k, v):
        if k not in self.frozen:
            self.p[k] = _Struct(**v.d) if isinstance(v, _Struct) else v

    def get_path_name(self):
        return "/Game/Fake"


def _run(action, obj, **metrics):
    bake_rules.ACTIONS[action]({"component": obj, "metrics": metrics, "action": action})


def test_actions_set_and_reread_for_real_fakes():
    c = _Obj(hidden_in_game=False, visible=True)
    _run("hide_duplicate", c)
    assert c.p["hidden_in_game"] is True and c.p["visible"] is False and c.mods == 1
    c = _Obj(lightmass_settings=_Struct(use_emissive_for_static_lighting=False, use_two_sided_lighting=False))
    _run("emissive_static", c)
    _run("two_sided_lighting", c)
    assert c.p["lightmass_settings"].d == {"use_emissive_for_static_lighting": True, "use_two_sided_lighting": True}
    c = _Obj(attenuation_radius=50000.0)
    _run("clamp_radius", c, target_cm=2828.0)
    assert c.p["attenuation_radius"] == 2828.0
    ws = _Obj(lightmass_settings=_Struct(compress_lightmaps=True))
    _run("compress_lightmaps_off", ws)
    assert ws.p["lightmass_settings"].d["compress_lightmaps"] is False


def test_actions_raise_when_the_write_did_not_stick():
    for action, obj, extra in (
            ("hide_duplicate", _Obj(frozen=("hidden_in_game",), hidden_in_game=False, visible=True), {}),
            ("emissive_static", _Obj(frozen=("lightmass_settings",),
                                     lightmass_settings=_Struct(use_emissive_for_static_lighting=False)), {}),
            ("two_sided_lighting", _Obj(frozen=("lightmass_settings",),
                                        lightmass_settings=_Struct(use_two_sided_lighting=False)), {}),
            ("clamp_radius", _Obj(frozen=("attenuation_radius",), attenuation_radius=1.0), {"target_cm": 2.0}),
            ("compress_lightmaps_off", _Obj(frozen=("lightmass_settings",),
                                            lightmass_settings=_Struct(compress_lightmaps=True)), {})):
        try:
            _run(action, obj, **extra)
        except RuntimeError as e:
            assert "still" in str(e), (action, str(e))
        else:
            raise AssertionError(f"{action} did not raise on a write that did not stick")


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok", name)
    print(f"{len(tests)} tests passed")
