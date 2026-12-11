"""Style lint for the WebShip editor UI. Pure Python: reads a widget tree description, never Unreal.

The tree is what panel_build records at build time (Plugins/WebShip/Content/UI/EUW_WebShip.layout.json: one list of
nodes per asset, each node {class, name, parent, role, color, font_size, padding, props}) or what panel_spec
describes. Rules (Docs/UI.md):

- colour: every colour is an editor style token (panel_spec.COLOR_TOKENS, the EStyleColor names), optionally at an
  allowed opacity ("Foreground@60");
- text: every text has a role from panel_spec.TEXT_ROLES and its size is one of theirs (SmallText 8, NormalText /
  NormalBold / ButtonText 10, HeadingExtraSmall 15);
- suffix: a widget whose name carries a style suffix (_Bold, _Muted, _Card, _Primary...) is specified with the role
  and colour that suffix gives (the editor style pass restyles it by name on every open);
- roles: buttons use a button style of the editor, borders a known brush role;
- spacing: every padding (slot padding, border padding, WrapBox gaps) is a multiple of 4 px;
- names: unique within an asset;
- copy: no double spaces in a text.

    python -m webship.ui_lint <layout.json>       (exit 1 on any problem)
"""

from __future__ import annotations

import json
import sys

from webship import panel_spec as _spec

STEP = 4


def _paddings(node: dict):
    for key, value in (("padding", node.get("padding")), ("pad", (node.get("props") or {}).get("pad")),
                       ("inner_padding", (node.get("props") or {}).get("inner_padding"))):
        if value is not None:
            yield key, value


def lint_tree(nodes: list[dict], asset: str = "?") -> list[str]:
    """Problems in one asset's nodes, as '<asset>/<name>: <what>' lines. Empty = clean."""
    problems = []
    seen = set()
    for n in nodes:
        name = n.get("built_name") or n.get("name")
        where = f"{asset}/{name}"
        cls = n.get("built_class") or n.get("class")
        if name in seen:
            problems.append(f"{where}: duplicate name")
        seen.add(name)

        color = n.get("color")
        if color is not None:
            base, alpha = _spec.split_color(color)
            if base not in _spec.COLOR_TOKENS:
                problems.append(f"{where}: colour {color!r} is not an editor style token")
            elif alpha != 100 and alpha not in _spec.ALLOWED_OPACITY:
                problems.append(f"{where}: colour {color!r}: opacity not in {sorted(_spec.ALLOWED_OPACITY)}")

        role = n.get("role")
        if cls == "TextBlock" or "font_size" in n:
            if role not in _spec.TEXT_ROLES:
                problems.append(f"{where}: text role {role!r} is not one of {sorted(_spec.TEXT_ROLES)}")
            size = n.get("font_size")
            if size not in _spec.ALLOWED_TEXT_SIZES:
                problems.append(f"{where}: font size {size!r} is not one of the editor text sizes "
                                f"{sorted(_spec.ALLOWED_TEXT_SIZES)}")
            text = (n.get("props") or {}).get("text") or ""
            if "  " in text:
                problems.append(f"{where}: double space in {text!r}")
        elif cls == "Button" and role not in _spec.BUTTON_ROLES:
            problems.append(f"{where}: button style {role!r} is not one of {list(_spec.BUTTON_ROLES)}")
        elif cls == "Border" and role not in _spec.BORDER_ROLES:
            problems.append(f"{where}: border role {role!r} is not one of {list(_spec.BORDER_ROLES)}")

        imp = _spec.implied(n.get("name") or "")
        if imp is not None:
            want_role, want_color = imp
            if role != want_role or (want_color is not None and color != want_color):
                problems.append(f"{where}: the name suffix means {want_role} / {want_color}, the spec says "
                                f"{role} / {color}")

        for key, value in _paddings(n):
            values = [value] if isinstance(value, (int, float)) else list(value)
            bad = [v for v in values if not isinstance(v, (int, float)) or v % STEP]
            if bad:
                problems.append(f"{where}: {key} {tuple(values)} is not on the {STEP} px step")
    return problems


def lint(doc: dict) -> list[str]:
    """A layout.json document ({"trees": [{"asset", "nodes"}...]}) or a single tree ({"asset", "nodes"})."""
    trees = doc.get("trees") if "trees" in doc else [doc]
    problems = []
    for t in trees:
        problems += lint_tree(t.get("nodes") or [], t.get("asset", "?"))
    return problems


def lint_file(path: str) -> list[str]:
    with open(path, encoding="utf-8-sig") as f:
        return lint(json.load(f))


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    problems = lint_file(argv[0])
    for p in problems:
        print("UI_LINT", p)
    print(f"UI_LINT {'PASS' if not problems else f'FAIL ({len(problems)} problems)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
