"""glTF export options (webship/gltf_bake.py): which bake mode, which materials read mesh data. No Unreal. Run with the
engine Python:

    python Tests/test_gltf_options.py

The expression names are UE's Python class names (type(e).__name__); the fakes stand in for the exporter options, the
bake-mode enum and MaterialEditingLibrary, so the logic is pinned without an editor. The measured effect (SUITE_1
40+ min -> see Docs/PLAN_BAKE_AUDIT.md "Export cost") needs the editor and is not tested here.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import gltf_bake as gb  # noqa: E402


class Mode:                                   # unreal.GLTFMaterialBakeMode
    DISABLED, SIMPLE, USE_MESH_DATA = "DISABLED", "SIMPLE", "USE_MESH_DATA"


class Opts:                                   # unreal.GLTFExportOptions
    def __init__(self):
        self.props = {}

    def set_editor_property(self, k, v):
        self.props[k] = v


def test_mode_names():
    assert gb.bake_mode_name(False, {}) == "SIMPLE"
    assert gb.bake_mode_name(True, {}) == "DISABLED"
    assert gb.bake_mode_name(False, {"WEBSHIP_GLTF_BAKE": "mesh"}) == "USE_MESH_DATA"
    assert gb.bake_mode_name(False, {"WEBSHIP_GLTF_BAKE": " MESH "}) == "USE_MESH_DATA"
    assert gb.bake_mode_name(True, {"WEBSHIP_GLTF_BAKE": "mesh"}) == "DISABLED"      # lightmaps-only wins
    assert gb.bake_mode_name(False, {"WEBSHIP_GLTF_BAKE": "simple"}) == "SIMPLE"


def test_lightmaps_only_env():
    assert not gb.lightmaps_only_requested({})
    assert not gb.lightmaps_only_requested({"WEBSHIP_GLTF_LIGHTMAPS_ONLY": "0"})
    assert gb.lightmaps_only_requested({"WEBSHIP_GLTF_LIGHTMAPS_ONLY": "1"})


def test_apply_options():
    o = Opts()
    assert gb.apply_bake_options(o, Mode, False, {}) == "SIMPLE"
    assert o.props == {"bake_material_inputs": "SIMPLE"}
    o = Opts()
    gb.apply_bake_options(o, Mode, True, {})
    assert o.props["bake_material_inputs"] == "DISABLED"


def test_plain_material_is_not_flagged():
    exprs = [("MaterialExpressionTextureSample", {"const_coordinate": 0}), ("MaterialExpressionScalarParameter", {}),
             ("MaterialExpressionMultiply", {}), ("MaterialExpressionTextureCoordinate", {"coordinate_index": 0})]
    assert gb.material_reasons(exprs) == []


def test_mesh_data_expressions_flagged():
    for cls in ("MaterialExpressionVertexColor", "MaterialExpressionWorldPosition", "MaterialExpressionPerInstanceCustomData",
                "MaterialExpressionPerInstanceRandom", "MaterialExpressionObjectPositionWS", "MaterialExpressionCustom"):
        assert gb.material_reasons([(cls, {})]), cls


def test_uv_channels():
    assert gb.material_reasons([("MaterialExpressionTextureCoordinate", {"coordinate_index": 1})]) == ["texture coordinate 1"]
    assert gb.material_reasons([("MaterialExpressionTextureSample", {"const_coordinate": 2})]) == ["texture coordinate 2"]
    assert gb.material_reasons([("MaterialExpressionTextureCoordinate", {"coordinate_index": None})]) == []


def test_reasons_are_distinct_in_order():
    exprs = [("MaterialExpressionVertexColor", {}), ("MaterialExpressionWorldPosition", {}), ("MaterialExpressionVertexColor", {})]
    assert gb.material_reasons(exprs) == ["vertex colour", "world position"]


# ---- the graph walk on fakes ------------------------------------------------------------------------------------

class MaterialExpressionVertexColor:
    def get_editor_property(self, n):
        raise Exception("no such property")


class MaterialExpressionMultiply:
    def get_editor_property(self, n):
        raise Exception("no such property")


class MaterialExpressionTextureCoordinate:
    def __init__(self, i):
        self.i = i

    def get_editor_property(self, n):
        if n == "coordinate_index":
            return self.i
        raise Exception("no such property")


class MaterialExpressionMaterialFunctionCall:
    def __init__(self, fn):
        self.fn = fn

    def get_editor_property(self, n):
        if n == "material_function":
            return self.fn
        raise Exception("no such property")


class FakeMaterial:
    def __init__(self, path, exprs):
        self.path, self.exprs = path, exprs

    def get_base_material(self):
        return self

    def get_path_name(self):
        return self.path


class FakeInstance:
    def __init__(self, path, parent):
        self.path, self.parent = path, parent

    def get_base_material(self):
        return self.parent

    def get_path_name(self):
        return self.path


class MaterialFunction:                       # in the real API it ALSO answers get_base_material: the walk must not rely on it
    def __init__(self, path, exprs):
        self.path, self.exprs = path, exprs

    def get_path_name(self):
        return self.path

    def get_base_material(self):
        raise AssertionError("a function has no base material")


class FakeMel:
    @staticmethod
    def get_material_expressions(m):
        assert not isinstance(m, MaterialFunction), "MEL.get_material_expressions takes a Material only"
        return m.exprs

    @staticmethod
    def get_material_function_expressions(f):
        return f.exprs


def test_walk_reads_instance_base_and_functions():
    fn = MaterialFunction("/Game/F", [MaterialExpressionVertexColor()])
    mat = FakeMaterial("/Game/M", [MaterialExpressionMultiply(), MaterialExpressionMaterialFunctionCall(fn)])
    mi = FakeInstance("/Game/MI", mat)
    got = [c for c, _ in gb.expressions_of(mi, FakeMel)]
    assert got == ["MaterialExpressionMultiply", "MaterialExpressionMaterialFunctionCall", "MaterialExpressionVertexColor"]
    assert gb.material_reasons(gb.expressions_of(mi, FakeMel)) == ["vertex colour"]


def test_walk_survives_a_function_cycle():
    f1 = MaterialFunction("/Game/F1", [])
    f2 = MaterialFunction("/Game/F2", [MaterialExpressionMaterialFunctionCall(f1)])
    f1.exprs.append(MaterialExpressionMaterialFunctionCall(f2))
    mat = FakeMaterial("/Game/M", [MaterialExpressionMaterialFunctionCall(f1), MaterialExpressionTextureCoordinate(1)])
    r = gb.material_reasons(gb.expressions_of(mat, FakeMel))
    assert r == ["texture coordinate 1"]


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
