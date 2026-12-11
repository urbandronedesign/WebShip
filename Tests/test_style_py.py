"""webship/style.py's fallbacks, with a fake `unreal` module (no Unreal). Run with any Python 3:

    python Tests/test_style_py.py

Covers the module-absent paths (colour table, hex, notify -> message box, apply -> 0) and that the module-present
paths call straight through.
"""

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))


class LinearColor:
    def __init__(self, r=0.0, g=0.0, b=0.0, a=1.0):
        self.r, self.g, self.b, self.a = r, g, b, a


class Text(str):
    pass


def make_unreal():
    u = types.ModuleType("unreal")
    u.LinearColor = LinearColor
    u.Text = Text
    u.AppMsgType = types.SimpleNamespace(OK="OK")
    u.shown = []
    u.EditorDialog = types.SimpleNamespace(show_message=lambda *a: u.shown.append(a))
    return u


def load(unreal_mod):
    sys.modules["unreal"] = unreal_mod
    sys.modules.pop("webship.style", None)
    sys.modules.pop("webship", None)
    import importlib.util
    spec = importlib.util.spec_from_file_location("style_under_test", ROOT / "Plugins/WebShip/Content/Python/webship/style.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def near(a, b, eps=1e-4):
    return abs(a - b) < eps


def main():
    u = make_unreal()
    s = load(u)

    assert not s.available()
    # Panel #242424: 0x24 = 36 -> sRGB 0.1412 -> linear 0.01768
    c = s.color("Panel")
    assert near(c.r, 0.01768, 1e-4) and c.r == c.g == c.b and c.a == 1.0, vars(c)
    # White and Black are the exact ends.
    assert near(s.color("White").r, 1.0) and s.color("Black").r == 0.0
    # An unknown name is Foreground (#C0C0C0), as in C++.
    assert s.color("NoSuchColour").r == s.color("Foreground").r
    assert s.color_hex("Primary") == "#0070E0"
    assert s.color_hex("Nope") == "#C0C0C0"
    # The derived defaults.
    assert s.color_hex("Select") == s.color_hex("Primary")
    assert s.color_hex("SelectHover") == s.color_hex("Panel")
    assert s.color_hex("ForegroundInverted") == s.color_hex("Input")

    s.notify("hello", "success")
    assert len(u.shown) == 1 and u.shown[0][1] == "hello", u.shown
    s.notify("again", "bogus-state")  # unknown state is info, still shows
    assert len(u.shown) == 2
    assert s.apply(object()) == 0

    # Module present: straight through.
    calls = []
    u2 = make_unreal()
    u2.WebShipNotify = types.SimpleNamespace(INFO="I", SUCCESS="S", WARNING="W", ERROR="E")
    u2.WebShipEditorStyle = types.SimpleNamespace(
        get_color=lambda n: ("color", n),
        get_color_hex=lambda n: "#abcdef",
        notify=lambda t, st, sec: calls.append((t, st, sec)),
        apply_editor_style=lambda r: 7,
    )
    s2 = load(u2)
    assert s2.available()
    assert s2.color("Panel") == ("color", "Panel")
    assert s2.color_hex("Panel") == "#abcdef"
    s2.notify("x", "Warning", 2)
    assert calls == [("x", "W", 2.0)], calls
    assert s2.notify("y", "nonsense") is None and calls[-1][1] == "I"
    assert s2.apply(object()) == 7
    assert not u2.shown

    print("test_style_py: ok")


if __name__ == "__main__":
    main()
