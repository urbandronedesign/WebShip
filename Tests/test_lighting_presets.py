"""Final-quality bake presets (webship/lighting.py DEFAULTS + the profiles' "bake" final_lightmass, lighting_presets.
set_bake_mode), no Unreal. Run with the engine Python:

    python Tests/test_lighting_presets.py

lighting.py and lighting_presets.py import unreal at module level, so DEFAULTS is read with ast (as test_bake_rules
does) and set_bake_mode runs against a stubbed unreal module with intake.json redirected to a temp folder.
"""

import ast
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
PROFILES = ROOT / "Plugins" / "WebShip" / "Templates" / "Profiles"
KEYS = {"static_lighting_level_scale", "indirect_lighting_quality", "indirect_lighting_smoothness",
        "num_indirect_lighting_bounces", "num_sky_lighting_bounces", "use_ambient_occlusion",
        "volumetric_lightmap_detail_cell_size"}


def _defaults() -> dict:
    tree = ast.parse((PY / "webship" / "lighting.py").read_text(encoding="utf-8"))
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS":
            return ast.literal_eval(n.value)
    raise AssertionError("DEFAULTS not found")


def _profile(name: str) -> dict:
    return json.loads((PROFILES / f"{name}.json").read_text(encoding="utf-8"))


def test_every_profile_has_final_lightmass():
    names = sorted(p.stem for p in PROFILES.glob("*.json"))
    assert len(names) >= 4, names
    for n in names:
        f = _profile(n)["bake"].get("final_lightmass")
        assert f and set(f) == KEYS, (n, f)


def test_interior_final_values():
    f = _profile("interior")["bake"]["final_lightmass"]
    assert f["static_lighting_level_scale"] == 0.5 and f["indirect_lighting_quality"] == 4.0
    assert f["indirect_lighting_smoothness"] == 0.75 and f["volumetric_lightmap_detail_cell_size"] == 50.0
    e = _profile("exterior")["bake"]["final_lightmass"]
    assert e["static_lighting_level_scale"] == 1.0 and e["indirect_lighting_quality"] == 3.0


def test_fallback_is_the_interior_preset():
    d = _defaults()
    assert d["final_lightmass"] == _profile("interior")["bake"]["final_lightmass"]
    assert d["portals"] is False
    assert d["bake"] == "full"


def test_set_bake_mode_writes_the_key():
    sys.modules["unreal"] = mock.MagicMock()
    sys.path.insert(0, str(PY))
    from webship import intake, lighting_presets
    tmp = Path(tempfile.mkdtemp()) / "intake.json"
    tmp.write_text(json.dumps({"map": "M", "lighting": {"hdri": "x.hdr"}}), encoding="utf-8")
    with mock.patch.object(intake, "intake_path", lambda: str(tmp)):
        for mode in ("fast", "quest", "final"):
            desc = lighting_presets.set_bake_mode(mode)
            data = json.loads(tmp.read_text(encoding="utf-8"))
            assert data["lighting"]["bake"] == mode and data["lighting"]["hdri"] == "x.hdr" and data["map"] == "M"
            assert desc and "\n" not in desc
        try:
            lighting_presets.set_bake_mode("nope")
        except ValueError:
            pass
        else:
            raise AssertionError("an unknown mode must raise")


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} passed")
