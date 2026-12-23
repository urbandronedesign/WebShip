"""Style lint of the WebShip editor UI (webship/ui_lint.py) and the panel spec (webship/panel_spec.py), no Unreal:

    python Tests/test_ui_lint.py                     (the checks)
    python Tests/test_ui_lint.py --write-fixture     (rewrite fixtures/ui_layout_v7.json from the spec, then check)

Fixture: fixtures/ui_layout_v7.json, the panel and the five WBP_WS_* trees recorded from panel_spec (the same shape
panel_build writes to Plugins/WebShip/Content/UI/EUW_WebShip.layout.json at build time, minus built_class /
built_name, which only Unreal knows). The deliberately wrong tree breaks every rule once.
"""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import panel_spec, ui_lint  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "ui_layout_v7.json"
failures = []


def report(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}".rstrip())
    if not ok:
        failures.append(name)


def records():
    return [panel_spec.panel().record()] + [s.record() for s in panel_spec.library().values()]


if "--write-fixture" in sys.argv:
    panel_spec.dump(str(FIXTURE), records())
    print(f"wrote {FIXTURE.relative_to(ROOT)}")

# ---- the recorded fixture is clean, and still what the spec builds
doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
problems = ui_lint.lint(doc)
report("fixture lint clean", not problems, "; ".join(problems[:5]))
report("fixture is LayoutV7", doc.get("layout_mark") == panel_spec.LAYOUT_MARK == "LayoutV7", doc.get("layout_mark"))
live = {t["asset"]: [n["name"] for n in t["nodes"]] for t in records()}
recorded = {t["asset"]: [n["name"] for n in t["nodes"]] for t in doc["trees"]}
report("fixture matches the spec", live == recorded, "rerun with --write-fixture" if live != recorded else "")
report("library assets", sorted(recorded) == sorted(["EUW_WebShip", "WBP_WS_Card", "WBP_WS_SectionHeader",
                                                    "WBP_WS_StatusRow", "WBP_WS_KeyValue", "WBP_WS_ButtonRow"]),
       str(sorted(recorded)))

live_problems = ui_lint.lint({"trees": records()})
report("spec lint clean", not live_problems, "; ".join(live_problems[:5]))

# ---- the panel contract
spec = panel_spec.panel()
names = spec.names()
missing = [n for n in panel_spec.NAMES if n not in names]
report("NAMES all in the panel", not missing, f"{len(panel_spec.NAMES)} names, missing {missing}")
report("one Edit variants button", "BtnThreeEditVr" not in names and "BtnThreeEditVr" not in panel_spec.NAMES
       and names.count("BtnEditVr") == 1)
tabs = [n for n in spec.children("Tabs")]
report("tab buttons, in order", tabs == ["TabStart", "TabSetup", "TabWebXR", "TabQuest", "TabWeb", "TabVR", "TabBake", "TabGuide"]
       and tabs == list(panel_spec.TAB_BUTTONS) and "TabShip" not in names, str(tabs))
pages = spec.children("Pages")
report("one page per tab", pages == ["StartScroll", "SetupScroll", "WebXRScroll", "QuestScroll", "WebScroll", "VRScroll", "BakeScroll",
                                     "GuideBrowser"] and len(pages) == len(tabs), str(pages))
report("status line under every tab", spec.node("StatusText")["parent"] == "Main"
       and spec.children("Main")[-1] == "StatusText")
expect_pages = {"StartPage": [f"St{k}_Card" for k in ("Import", "Area", "Prepare", "Look", "Export", "Headset")],
                "SetupPage": ["Project_Card", "Setup_Card", "Footer"], "WebXRPage": ["Three_Card"],
                "QuestPage": ["Quest_Card"], "WebPage": ["Web_Card"], "VRPage": ["VR_Card"],
                "BakePage": ["Light_Card", "BakeRun_Card", "Audit_Card", "Bake_Card", "Test_Card"]}
got_pages = {p: spec.children(p) for p in expect_pages}
report("cards per page", got_pages == expect_pages, str(got_pages))
where = {"BtnBakeAudit": "Audit_Card", "BtnThreeExport": "Three_Card", "BtnBuildApk": "Quest_Card",
         "BtnBuildWeb": "Web_Card", "BtnLightApply": "Light_Card", "BtnBakeRun": "BakeRun_Card", "BtnGrabAdd": "VR_Card", "BtnSetupVr": "VR_Card", "BtnQuestProfile": "Footer",
         "BtnCheck": "Setup_Card"}


def under(name, anc):
    while name:
        name = spec.node(name)["parent"]
        if name == anc:
            return True
    return False


report("buttons on their tab", all(under(b, c) for b, c in where.items()), str([b for b, c in where.items()
                                                                              if not under(b, c)]))
primaries = sorted(n["name"] for n in spec.nodes if n["role"] == "PrimaryButton")
report("one primary per action card", primaries == ["BtnBakeAudit", "BtnBakeRun", "BtnBuildApk", "BtnBuildWeb", "BtnLightApply",
                                                    "BtnStAreaUse", "BtnStExport", "BtnStHeadset", "BtnStImport", "BtnStLook", "BtnStPrepare",
                                                    "BtnThreeExport"],
       str(primaries))
icons = sorted(n["props"]["brush"] for n in spec.nodes if n["class"] == "Image")
report("primary buttons carry editor icons", icons == ["Icons.Adjust", "Icons.Audit", "Icons.Export", "Icons.Export", "Icons.Import", "Icons.Package", "Icons.Package",
                                                       "Icons.Play", "Icons.Play", "Icons.Visibility", "PlacementBrowser.Icons.Lights",
                                                       "PlacementBrowser.Icons.Lights"],
       str(icons))
titles = [n for n in spec.nodes if n["name"].endswith("Title_Bold")]
report("card titles bold 10, sentence case", len(titles) == 16 and all(
    n["font_size"] == 10 and n["role"] == "NormalBold" and not any(w.strip("()").isupper() and len(w.strip("()")) > 3
                                                                   for w in n["props"]["text"].split()) for n in titles),
    str([n["props"]["text"] for n in titles]))
card_pads = {n["props"]["pad"] for n in spec.nodes if n["class"] == "Border" and n["role"] == "Card"}
gaps = {n["props"]["inner_padding"] for n in spec.nodes if n["class"] == "WrapBox"}
report("grid: card padding 12, gaps 8", card_pads == {(12, 12, 12, 12)} and gaps == {(8, 8)}, f"{card_pads} {gaps}")
report("grid: outer 16", spec.node("SetupPage")["padding"] == (16, 0, 16, 16) and spec.node("TabBar")["padding"][0] == 16
       and spec.node("StatusText")["padding"][0] == 16)
# ---- the Lighting card (first card of the Audits & Baking tab, above the Bake audit card)
report("Lighting card is first on the Bake tab, then Bake lighting, then Bake audit", spec.children("BakePage")[:3] == ["Light_Card", "BakeRun_Card", "Audit_Card"]
       and spec.node("Light_Card")["parent"] == "BakePage" and spec.node("LightTitle_Bold")["props"]["text"] == "Lighting")
light = ["LightSky", "LightBackdrop", "LightSun", "LightExposure", "LightRotation", "LightCurrentValue", "BtnLightApply"]
report("Lighting card widgets exist, in the contract, in the card", all(n in names and n in panel_spec.NAMES
                                                                      and under(n, "Light_Card") for n in light), str(light))
report("Lighting card: combos and text boxes",
       [spec.node(n)["class"] for n in light[:5]] == ["ComboBoxString", "ComboBoxString", "ComboBoxString",
                                                        "EditableTextBox", "EditableTextBox"]
       and spec.node("BtnLightApply")["role"] == "PrimaryButton" and spec.node("LightCurrentValue")["class"] == "TextBlock")
report("Lighting card: row order sky, backdrop, sun, exposure, rotation, current, buttons",
       spec.children("LightBox") == ["LightTitle_Bold", "LightHintText", "LightSkyRow", "LightBackdropRow", "LightSunRow",
                                     "LightExposureRow", "LightRotationRow", "LightCurrentRow", "LightButtons"],
       str(spec.children("LightBox")))
report("Lighting card: the Backdrop combo's options are panel_lighting's",
       spec.node("LightBackdrop")["props"]["options"] == ["Auto", "Ground-projected", "Plain dome"])
report("Lighting card: text boxes use a body text role (lint size)", all(
    spec.node(n)["role"] == "NormalText" and spec.node(n)["font_size"] == 10 for n in ("LightExposure", "LightRotation")))
# ---- the Bake lighting card's GPU Lightmass settings (panel_gpu.FIELDS), between the combos and Bake lighting
gpu = ["GpuBox", "GpuText", "BtnGpuSave", "BtnGpuReset"] + [f"Gpu{n}{p}" for n, *_r in panel_spec.GPU_FIELDS
                                                           for p in ("", "Note")]
report("GPU settings: in the contract, in the Bake lighting card", all(n in names and n in panel_spec.NAMES
                                                                       and under(n, "BakeRun_Card") for n in gpu),
       str([n for n in gpu if not (n in names and n in panel_spec.NAMES and under(n, "BakeRun_Card"))]))
report("GPU settings: after the quality combo, before Bake lighting",
       spec.children("BakeRunBox")[-2:] == ["GpuBox", "BakeRunButtons"], str(spec.children("BakeRunBox")))
report("GPU settings: a combo per choice, a text box per number, a muted small note per row", all(
    spec.node(f"Gpu{n}")["class"] == ("ComboBoxString" if k == "choice" else "EditableTextBox")
    and spec.node(f"Gpu{n}Note")["role"] == "SmallText" and spec.node(f"Gpu{n}Note")["color"] == panel_spec.MUTED
    for n, _l, k, *_r in panel_spec.GPU_FIELDS))
report("GPU settings: plain buttons (Bake lighting stays the card's one primary)",
       spec.node("BtnGpuSave")["role"] == spec.node("BtnGpuReset")["role"] == "Button")
report("state colours are tokens", all(panel_spec.split_color(c)[0] in panel_spec.COLOR_TOKENS
                                       for c in panel_spec.STATE_COLORS.values()), str(panel_spec.STATE_COLORS))
restyled = [n["name"] for n in panel_spec.restyle_nodes()]
report("restyle covers the contract details and primaries",
       {"ThreeDetailText", "Detail0", "BtnThreeExport", "VersionText", "ProjectText"} <= set(restyled)
       and not any(panel_spec.implied(n) for n in restyled), str(restyled))

# ---- a deliberately wrong tree: every rule fires
bad = copy.deepcopy(records()[0])
by = {n["name"]: n for n in bad["nodes"]}
by["ThreeText"]["color"] = "Purple"                             # not a token
by["MapText"]["color"] = "Foreground@45"                        # not an allowed opacity
by["BakeAuditText"]["font_size"] = 12                           # off the type scale
by["BakeLastText"]["role"] = "HeadingSmall"                     # not an allowed role (21 px)
by["BakeLastText"]["font_size"] = 21
by["SetupPage"]["padding"] = (10, 4, 10, 10)                         # off the 4 px step (10)
by["ThreeButtons"]["props"]["inner_padding"] = (6, 6)           # off the step
by["Three_Card"]["props"]["pad"] = (13, 13, 13, 13)             # off the step
by["BtnOutput"]["role"] = "FancyButton"                         # not an editor button style
by["Setup_Card"]["role"] = "Glass"                              # not a border role
by["ThreeTitle_Bold"]["role"] = "NormalText"                    # the suffix says NormalBold
by["StatusText"]["props"]["text"] = "PROJECT  name"             # double space
bad["nodes"].append(dict(by["MapText"]))                        # duplicate name
got = ui_lint.lint(bad)
expect = {"colour 'Purple'": "ThreeText", "opacity": "MapText", "font size 12": "BakeAuditText",
          "text role 'HeadingSmall'": "BakeLastText", "padding (10, 4, 10, 10)": "SetupPage",
          "inner_padding (6, 6)": "ThreeButtons", "pad (13, 13, 13, 13)": "Three_Card",
          "button style 'FancyButton'": "BtnOutput", "border role 'Glass'": "Setup_Card",
          "name suffix means NormalBold": "ThreeTitle_Bold", "double space": "StatusText", "duplicate name": "MapText"}
for needle, widget in expect.items():
    hit = [p for p in got if f"/{widget}:" in p and needle in p]
    report(f"wrong tree: {needle}", bool(hit), hit[0] if hit else f"not found in {len(got)} problems")
# +3: BakeLastText's size 21 is also off the scale, Setup_Card's role also contradicts its suffix, and the duplicate
# MapText repeats its opacity problem
report("wrong tree: nothing else", len(got) == len(expect) + 3,
       f"{len(got)} problems: " + " | ".join(got) if len(got) != len(expect) + 3 else "")

# ---- the CLI
bad_file = ROOT / "Tests" / "fixtures" / "_ui_layout_bad.tmp.json"
try:
    bad_file.write_text(json.dumps(bad), encoding="utf-8")
    report("cli exit codes", ui_lint.main([str(FIXTURE)]) == 0 and ui_lint.main([str(bad_file)]) == 1)
finally:
    bad_file.unlink(missing_ok=True)

print(f"UI_LINT_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
