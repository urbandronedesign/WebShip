"""The headset menu's palette (FWebShipPalette in WebShipMenuWidget.h) against the editor palette table in Docs/UI.md,
no Unreal. The runtime module cannot read FAppStyle, so it carries a copy of the Starship values; this keeps the copy
from drifting. Run with any Python 3:

    python Tests/test_xr_palette.py
"""

import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "Plugins" / "WebShipXR" / "Source" / "WebShipXR" / "Public" / "WebShipMenuWidget.h"
UI_DOC = ROOT / "Docs" / "UI.md"
VR_PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python" / "webship" / "vr.py"

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


header = HEADER.read_text(encoding="utf-8")
cpp = {m.group(1): m.group(2).upper() for m in re.finditer(r"static constexpr uint32 (\w+) = 0x([0-9A-Fa-f]{6});", header)}
check("header has palette constants", len(cpp) >= 11, f"{len(cpp)} found")

# Docs/UI.md "Headset menu" palette table: | `Name` | `#RRGGBB` | ... |
section = UI_DOC.read_text(encoding="utf-8").split("## Headset menu", 1)
check("UI.md has a Headset menu section", len(section) == 2)
doc = {}
if len(section) == 2:
    doc = {m.group(1): m.group(2).upper() for m in re.finditer(r"^\|\s*`(\w+)`\s*\|\s*`#([0-9A-Fa-f]{6})`", section[1], re.M)}
check("UI.md palette table parsed", len(doc) >= 11, f"{len(doc)} found")

for name, value in sorted(cpp.items()):
    check(f"{name} = #{value}", doc.get(name) == value, f"doc has {doc.get(name)}")
for name in sorted(set(doc) - set(cpp)):
    check(f"{name} in the header", False, "documented but not in FWebShipPalette")

py_compile.compile(str(VR_PY), doraise=True)
check("vr.py compiles", True)
check("vr.py no longer assigns menu meshes", not re.search(r'"(cube|text_material|text_font)"', VR_PY.read_text(encoding="utf-8")))

print("PASS" if not failures else "FAIL: " + ", ".join(failures))
sys.exit(1 if failures else 0)
