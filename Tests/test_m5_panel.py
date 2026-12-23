"""M5 headless check of the WebShip panel: the asset (LayoutV7) has every widget the code uses, build() never
rebuilds on its own, the UI library exists, the recorded layout passes the style lint, every button action has a
widget, and the panel's state functions work on a real project (read-only: files only).

UnrealEditor-Cmd <uproject> -run=pythonscript -script="<WebShip>/Tests/test_m5_panel.py" -unattended -nullrhi
Env WEBSHIP_TEST_PROJECT: project folder whose build outputs to read (default: the open project).
Env WEBSHIP_TEST_REBUILD=1: the generation gate: regenerate the panel (build(force=True), designer changes lost)
before the checks. Without it the asset on disk is checked as it is (a LayoutV3 asset fails "named widgets").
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
    from webship import doctor, guide_html, menu, panel, panel_build, panel_spec, ui_lint

    lib = unreal.EditorUtilityLibrary
    asset = panel_build._asset_file()
    if os.path.isfile(asset):
        # no automatic rebuild: build() returns the asset on disk untouched, whatever it lacks
        before = os.path.getmtime(asset)
        bp0 = panel_build.build()
        report("no auto rebuild", bp0 is not None and os.path.getmtime(asset) == before,
               f"missing in the asset on disk: {panel_build.missing_names(bp0) if bp0 else '?'}")
        bp0 = None                           # the rebuild below unloads the asset: no wrapper may hold it (as rebuild_panel)
    if os.environ.get("WEBSHIP_TEST_REBUILD") == "1" or not os.path.isfile(asset):
        bp = panel_build.build(force=True)
        report("rebuilt", bp is not None and os.path.isfile(asset), panel_build.ASSET_PATH)
    else:
        bp = panel_build.build()
    report("asset", bp is not None, panel_build.ASSET_PATH)
    missing = panel_build.missing_names(bp)
    report("named widgets", not missing, f"{len(panel_build.NAMES)} names, missing {missing}")
    report("layout mark", lib.find_source_widget_by_name(bp, "LayoutV7") is not None
           and panel_build.LAYOUT_MARK == "LayoutV7", panel_build.LAYOUT_MARK)
    light = ["LightSky", "LightSun", "LightExposure", "LightRotation", "LightCurrentValue", "BtnLightApply"]
    lw = {n: lib.find_source_widget_by_name(bp, n) for n in light}
    report("lighting card widgets", all(lw.values()) and isinstance(lw["LightSky"], unreal.ComboBoxString)
           and isinstance(lw["LightExposure"], unreal.EditableTextBox) and isinstance(lw["BtnLightApply"], unreal.Button),
           str({n: type(w).__name__ for n, w in lw.items()}))
    bake_page = lib.find_source_widget_by_name(bp, "BakePage")
    report("lighting card first on the Bake tab", bake_page is not None
           and [w.get_name() for w in bake_page.get_all_children()][:3] == ["Light_Card", "BakeRun_Card", "Audit_Card"])
    report("one Edit variants button", lib.find_source_widget_by_name(bp, "BtnThreeEditVr") is None
           and "BtnThreeEditVr" not in panel.ACTIONS)
    report("actions have widgets", set(panel.ACTIONS) <= set(panel_build.NAMES),
           str(sorted(set(panel.ACTIONS) - set(panel_build.NAMES))))
    report("menu entry", any(fn.__name__ == "open_panel" for _s, _l, fn in menu.ENTRIES))
    report("rebuild function", callable(getattr(panel, "rebuild_panel", None)))
    report("three.js first in the menu", menu.ENTRIES[0][0] == "Three" and list(menu.SECTION_LABELS)[0] == "Three",
           str(menu.ENTRIES[0][:2]))
    pages = lib.find_source_widget_by_name(bp, "Pages")
    order = [w.get_name() for w in pages.get_all_children()] if pages else []
    report("tab pages", order == ["StartScroll", "SetupScroll", "WebXRScroll", "QuestScroll", "WebScroll", "VRScroll", "BakeScroll",
                                  "GuideBrowser"], str(order))
    report("tab buttons", panel_spec.TAB_BUTTONS == ("TabStart", "TabSetup", "TabWebXR", "TabQuest", "TabWeb", "TabVR", "TabBake",
                                                     "TabGuide") and set(panel_spec.TAB_BUTTONS) <= set(panel.ACTIONS))
    main = lib.find_source_widget_by_name(bp, "Main")
    report("status under the tabs", main is not None and [w.get_name() for w in main.get_all_children()][-1] == "StatusText")
    lib_missing = [n for n in panel_build.LIBRARY if not os.path.isfile(panel_build._asset_file("UI", n))]
    report("UI library assets", not lib_missing, f"missing {lib_missing}")
    card = unreal.load_asset(f"{panel_build.UI_DIR}/WBP_WS_Card")
    report("card has a Content slot", card is not None and isinstance(lib.find_source_widget_by_name(card, "Content"),
                                                                      unreal.NamedSlot))
    layout = panel_build.layout_json_path()
    if os.path.isfile(layout):
        doc = json.load(open(layout, encoding="utf-8"))
        problems = ui_lint.lint(doc)
        renamed = [n["name"] for t in doc["trees"] for n in t["nodes"] if n.get("built_name", n["name"]) != n["name"]]
        icons = [n.get("icon_found") for t in doc["trees"] for n in t["nodes"] if n["class"] == "Image"]
        report("layout lint", not problems, "; ".join(problems[:5]))
        report("built names as specified", not renamed, str(renamed))
        unreal.log(f"WEBSHIP_TEST style library {doc['trees'][0].get('style_library')}, styled "
                   f"{doc['trees'][0].get('styled_by_library')} widgets, icons found {icons}")
    else:
        report("layout lint", False, f"no {layout} (the asset was built before LayoutV7: WEBSHIP_TEST_REBUILD=1)")

    project_dir = os.environ.get("WEBSHIP_TEST_PROJECT") or unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
    files = panel.collect_files(project_dir)
    unreal.log("WEBSHIP_TEST files " + json.dumps({k: v for k, v in files.items() if k not in ("apks", "webs")}, default=str))
    t = files.get("three") or {}
    report("three.js status", "exported" in t, json.dumps({k: t.get(k) for k in ("exported", "compressed", "map", "ok")}))
    bk = files.get("bake") or {}
    report("bake tab facts", set(bk) == {"audit", "bake", "test", "quality", "oracle", "gate"}, json.dumps(bk, default=str)[:300])
    report("files", bool(files["name"]), f"{files['name']} map={files['map']} quest_profile={files['quest_profile']}")

    d = doctor.doctor(project_dir, None, check_device=True)
    rows = panel.summarize(d, None)
    report("summary rows", len(rows) == len(panel_build.SETUP_ROWS), json.dumps(rows))
    report("summary while checking", panel.summarize(None, None)[0][0] == "unknown")

    md = open(os.path.join(menu.webship_root(), "Docs", "USER_GUIDE.md"), encoding="utf-8").read()
    page = guide_html.markdown_to_html(md)
    report("guide html", page.count("<table>") >= 3 and "<h1>" in page, f"{len(page)} chars")
except Exception as e:
    import traceback
    report("exception", False, traceback.format_exc().replace("\n", " | "))

unreal.log(f"WEBSHIP_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
