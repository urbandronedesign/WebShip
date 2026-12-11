"""M5 headless check of the WebShip panel: the asset exists (built if missing) with every widget the code uses, every
button action has a widget, and the panel's state functions work on a real project (read-only: files only).

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tests/test_m5_panel.py" -unattended -nullrhi
Env WEBSHIP_TEST_PROJECT: project folder whose build outputs to read (default: the open project).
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
    from webship import doctor, guide_html, menu, panel, panel_build

    bp = panel_build.build()
    report("asset", bp is not None, panel_build.ASSET_PATH)
    missing = [n for n in panel_build.NAMES if unreal.EditorUtilityLibrary.find_source_widget_by_name(bp, n) is None]
    report("named widgets", not missing, f"{len(panel_build.NAMES)} names, missing {missing}")
    report("actions have widgets", set(panel.ACTIONS) <= set(panel_build.NAMES),
           str(sorted(set(panel.ACTIONS) - set(panel_build.NAMES))))
    report("menu entry", any(fn.__name__ == "open_panel" for _s, _l, fn in menu.ENTRIES))
    report("three.js first in the menu", menu.ENTRIES[0][0] == "Three" and list(menu.SECTION_LABELS)[0] == "Three",
           str(menu.ENTRIES[0][:2]))
    report("three.js card first", "ThreeCard" in [w.get_name() for w in
           unreal.EditorUtilityLibrary.find_source_widget_by_name(bp, "Ship").get_all_children()][:2])

    project_dir = os.environ.get("WEBSHIP_TEST_PROJECT") or unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
    files = panel.collect_files(project_dir)
    unreal.log("WEBSHIP_TEST files " + json.dumps({k: v for k, v in files.items() if k not in ("apks", "webs")}, default=str))
    t = files.get("three") or {}
    report("three.js status", "exported" in t, json.dumps({k: t.get(k) for k in ("exported", "compressed", "map", "ok")}))
    bk = files.get("bake") or {}
    report("bake card facts", set(bk) == {"audit", "bake", "test", "quality"}, json.dumps(bk, default=str)[:300])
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
