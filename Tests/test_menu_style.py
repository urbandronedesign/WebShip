"""The WebShip menu's look, no Unreal: every entry has an editor icon from the allowlist, no dialog title doubles the
"WebShip: " prefix, errors stay modal while information is a toast, and the guide CSS uses only the fallback colours
when the C++ style module is absent. Run with any Python 3.11+:

    python Tests/test_menu_style.py

menu.py imports unreal at module level, so a stub module stands in; register() runs against a recording fake menu.
"""

import re
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))

# Icons verified in UE 5.9 Engine/Source/Editor/EditorStyle/Private/StarshipStyle.cpp ("EditorStyle" set) and
# Engine/Source/Runtime/SlateCore/Private/Styling/StarshipCoreStyle.cpp (its parent, "CoreStyle").
ALLOWED_ICONS = {
    "Icons.Audit", "Icons.Save", "Icons.OpenInBrowser", "Icons.Documentation", "Icons.Settings", "Icons.Visibility",
    "Icons.Play", "Icons.Package", "Icons.FolderOpen", "Icons.Help", "Icons.Info", "Icons.Edit", "Icons.Check",
    "Icons.Plus", "Icons.Refresh", "Icons.Search", "Icons.Warning", "Icons.Download", "Icons.Link", "Icons.Export",
    "Icons.Import", "Icons.Delete", "Icons.Adjust", "Icons.Tools", "Icons.Launch", "Icons.Details", "Icons.Layout",
    "Icons.Clipboard", "PlacementBrowser.Icons.Lights",
}
# StyleColors.cpp SetDefaultColor values (Dark theme); the guide CSS may contain these and nothing else.
FALLBACK_HEX = {"#151515", "#0F0F0F", "#1A1A1A", "#242424", "#2F2F2F", "#575757", "#0070E0", "#0E86FF", "#C0C0C0",
                "#FFFFFF", "#C8C8C8", "#26BBFF", "#8BC24A", "#FFDC1A", "#FF4040"}

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class _Entry:
    def __init__(self, name, type=None):
        self.name, self.icon, self.label = name, None, None

    def set_label(self, v): self.label = v
    def set_tool_tip(self, v): pass
    def set_icon(self, set_name, style_name, small=""): self.icon = (set_name, style_name)
    def set_string_command(self, *a): pass


class _Menu:
    def __init__(self): self.entries = []
    def add_section(self, *a): pass
    def add_menu_entry(self, section, entry): self.entries.append(entry)
    def add_sub_menu(self, *a): return self
    def get_name(self): return "Fake"


def _make_unreal():
    u = mock.MagicMock(name="unreal")
    u.ToolMenuEntry = _Entry
    del u.WebShipEditorStyle         # the C++ module is not loaded (hasattr must be False)
    return u


unreal = _make_unreal()
sys.modules["unreal"] = unreal
for stale in [m for m in sys.modules if m.startswith("webship")]:
    del sys.modules[stale]

try:
    from webship import menu, style, guide_html

    # --- icons
    bad = [(fn.__name__, menu.icon_for(fn.__name__)) for _s, _l, fn in menu.ENTRIES
           if menu.icon_for(fn.__name__) not in ALLOWED_ICONS]
    check("every entry's icon is in the allowlist", not bad, str(bad))
    check("toolbar icon is in the allowlist", menu.TOOLBAR_ICON in ALLOWED_ICONS)

    fake = _Menu()
    parent = mock.MagicMock()
    parent.add_sub_menu.return_value = fake
    unreal.ToolMenus.get.return_value.find_menu.return_value = parent
    check("register() succeeds", menu.register("Fake.Parent") is True)
    check("one entry per ENTRIES row", len(fake.entries) == len(menu.ENTRIES), f"{len(fake.entries)}")
    check("every registered entry carries an icon", all(e.icon and e.icon[0] == "EditorStyle" for e in fake.entries))
    check("entry names kept (WebShip.<fn>)", all(e.name == f"WebShip.{fn.__name__}" for e, (_s, _l, fn) in zip(fake.entries, menu.ENTRIES)))

    # --- titles
    check("section labels have no double spaces", all("  " not in v for v in menu.SECTION_LABELS.values()))
    check("labels have no double spaces", all("  " not in l for _s, l, _f in menu.ENTRIES))
    check("_title adds the prefix once", menu._title("Bake audit") == "WebShip: Bake audit"
          and menu._title("WebShip: Bake audit") == "WebShip: Bake audit")
    src = (PY / "webship" / "menu.py").read_text(encoding="utf-8")
    doubled = re.findall(r'_(?:say|ask)\([^"\n]*"WebShip:', src)
    check("no call site passes a WebShip: title", not doubled, str(doubled))
    check("no title starts with 'WebShip: WebShip'", "WebShip: WebShip" not in src)

    # --- toast vs modal
    with mock.patch.object(style, "notify") as notify:
        unreal.EditorDialog.show_message.reset_mock()
        menu._say("success", "Bake audit", "3 components changed.")
        check("success is a toast", notify.called and not unreal.EditorDialog.show_message.called)
        menu._say("warning", "Report", "No report yet.")
        check("warning is a toast, shown longer", notify.call_args[0][1] == "warning" and notify.call_args[0][2] >= 8)
        menu._say("info", "Test bake", "Close the editor first.", modal=True)
        check("modal=True is a dialog", unreal.EditorDialog.show_message.call_count == 1)
        menu._say("error", "Error", "boom")
        check("error stays modal", unreal.EditorDialog.show_message.call_count == 2
              and unreal.EditorDialog.show_message.call_args[0][0] == "WebShip: Error")
        menu._say("info", "Long", "x" * 2000)
        check("a long toast is cut", len(notify.call_args[0][0]) < 600)

    # --- guide CSS without the module
    check("style module reports absent", style.available() is False)
    hexes = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", guide_html.css())}
    check("guide CSS only uses the fallback table", hexes <= FALLBACK_HEX, str(sorted(hexes - FALLBACK_HEX)))
    check("guide CSS styles nav.toc", "nav.toc" in guide_html.css())
    check("guide font is Roboto", "Roboto" in guide_html.css())
    check("page embeds the CSS", "<style>" in guide_html.markdown_to_html("# T\n\n## A\n## B\n## C\n"))
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("exception", False, repr(e))

print("PASS" if not failures else "FAIL " + ", ".join(failures))
sys.exit(1 if failures else 0)
