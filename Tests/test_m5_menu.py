"""M5 headless check: the WebShip menu registers (on a stand-in parent menu: a commandlet has no Level Editor), its
entries point at existing functions, the WebShip root resolves through the project's junction, and a variants.json
draft can be made from the map. Read-only: nothing is saved.

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tests/test_m5_menu.py" -unattended -nullrhi
"""

import json
import os

import unreal

failures = []


def report(name, ok, detail=""):
    unreal.log(f"WEBSHIP_TEST {'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


try:
    from webship import menu, vr

    root = menu.webship_root()
    report("webship root", os.path.isfile(os.path.join(root, "Tools", "webship.ps1")), root)
    report("user guide", os.path.isfile(os.path.join(root, "Docs", "USER_GUIDE.md")))

    for _section, label, fn in menu.ENTRIES:
        report(f"entry '{label}'", callable(getattr(menu, fn.__name__, None)) and bool((fn.__doc__ or "").strip()))

    menus = unreal.ToolMenus.get()
    parent = "WebShipTest.Parent"
    if menus.find_menu(parent) is None:
        menus.register_menu(parent, "", unreal.MultiBoxType.MENU, False)
    report("register", menu.register(parent))
    sub = menus.find_menu(f"{parent}.{menu.MENU_NAME}")
    report("submenu exists", sub is not None, str(sub and sub.get_name()))

    project_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
    # the variants draft needs the host's WebShip/variants.json (made by hand in an earlier session, not in git):
    # without it this part is skipped, not failed (2026-12-11: a fresh clone has no such file)
    if os.path.isfile(vr.variants_path(project_dir)):
        with open(vr.variants_path(project_dir), encoding="utf-8") as f:
            map_path = json.load(f)["map"]
        world = vr.load_map(map_path)
        draft = vr.draft_variants(world)
        report("draft map", draft["map"] == map_path, draft["map"])
        report("draft groups", len(draft["groups"]) == 3, json.dumps([g["targets"][0] for g in draft["groups"]]))
        report("draft grabbable", len(draft["grabbable"]) > 0, f"{len(draft['grabbable'])} meshes")
        unreal.log("WEBSHIP_TEST draft " + json.dumps(draft))
    else:
        unreal.log("WEBSHIP_TEST skip variants draft (no WebShip/variants.json in this project)")
    report("last quest config", menu._last_quest_config() in ("Development", "Shipping"), str(menu._last_quest_config()))
    report("last web config", menu._last_web_config() in ("Development", "Shipping"), str(menu._last_web_config()))
except Exception as e:
    report("exception", False, repr(e))

unreal.log(f"WEBSHIP_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
