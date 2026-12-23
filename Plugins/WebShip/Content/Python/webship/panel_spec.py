"""The WebShip panel and its User Widget library, as data. Pure Python (no ``unreal``): testable outside the editor.

panel_build.py turns these specs into Widget Blueprints with ``EditorUtilityLibrary.add_source_widget``; ui_lint.py
checks them (and the tree the builder recorded) against the design rules: colours only from the editor's tokens,
three text sizes, padding on a 4 px step. One spec drives the build, the lint and the per-open restyle, so the three
cannot drift apart.

Design rules (Docs/UI.md):
- 8 px grid: outer margin 16, card padding 12, gap between cards 8, gap between buttons 8, gap between rows 4.
- Text: card titles NormalBold (10, bold), the project name HeadingExtraSmall (15), body NormalText (10), details and
  the version SmallText (8). Sentence case, single spaces.
- One button style: PrimaryButton for the main action of a card (Export / Build / Audit), Button otherwise.
- Colours are editor style tokens (EStyleColor names, optionally "@<opacity %>"), resolved at build and open time by
  webship.style, so the panel follows the editor theme. Status: AccentGreen ok, AccentYellow warning, AccentRed
  blocks, Foreground at 60 % unknown. Secondary text: Foreground at 60 % (MUTED).

Why the panel is composed of primitives and not of WBP_WS_* instances: a User Widget's NamedSlot can't be filled from
Python. ``AddSourceWidget`` only accepts a UPanelWidget parent (EditorUtilityLibrary.cpp: ``Cast<UPanelWidget>``), a
User Widget instance is not one, and ``UUserWidget::SetContentForSlot`` is not a UFUNCTION (NamedSlotBindings is a
private UPROPERTY()). So each card is the same Border / VerticalBox / title the WBP_WS_Card asset has, with the same
names pattern and spacing, built by the same functions below. The library assets are there for the designer: drag one
into the panel in the UMG designer and fill its Content slot by hand.
"""

from __future__ import annotations

import json

from webship import panel_gpu as _pg      # pure (gpu_bake has no unreal at import): the GPU settings' rows

ASSET_DIR = "/WebShip"
ASSET_NAME = "EUW_WebShip"
ASSET_PATH = f"{ASSET_DIR}/{ASSET_NAME}"
UI_DIR = "/WebShip/UI"
LAYOUT_JSON = "EUW_WebShip.layout.json"     # Plugins/WebShip/Content/UI/<this>, written by panel_build at build time

# A widget that only marks the layout version (an invisible Spacer). panel_build.build() does NOT rebuild on its
# own any more (designer edits belong to the designer): a missing mark only produces a warning.
LAYOUT_MARK = "LayoutV7"
SETUP_ROWS = ("WebXR export", "Unreal web build", "Quest app", "Quest headset")
# The Audits & Baking tab's "last bake" facts: (name infix, label). Each row is a KeyValue: Bake<key>Value is the text.
BAKE_ROWS = (("Lightmass", "Lightmass time"), ("Maps", "Lightmaps"), ("Built", "BuiltData asset"),
             ("Uv", "UV overlap"), ("Oracle", "Oracle (engine warnings left)"))

# The Audits & Baking tab's Lighting card: (name infix, label) of its rows. The combos' options are set by panel.py
# when the tab binds (the presets come from lighting_presets, the Twinmotion sky from the intake): these are the
# options an asset has before that, so the combo is never empty in the designer.
# Backdrop (2026-12-12): the sky's ground projection, a combo and not a check box because it has three states (Auto
# follows the image: panel_lighting / backdrop.decide). A panel built before it lacks LightBackdrop: Rebuild panel.
LIGHT_ROWS = (("Sky", "Sky"), ("Backdrop", "Backdrop"), ("Sun", "Sun"), ("Exposure", "Exposure (EV)"),
              ("Rotation", "Sky rotation (deg)"))
LIGHT_COMBOS = ("Sky", "Backdrop", "Sun")
LIGHT_DEFAULTS = {"Sky": ("Engine sky",), "Backdrop": ("Auto", "Ground-projected", "Plain dome"),
                  "Sun": ("Twinmotion date and site", "Aligned to the HDRI sun", "Default")}
# The Bake card (owner, 2026-12-11: "I don't have a bake GPU button nor CPU"): which Lightmass and which quality.
# "Auto (GPU first)" = intake "lighting" "backend" absent / "auto": GPU Lightmass when this machine and this map can, else
# CPU (webship/gpu_bake.py decide_auto + the size preflight); the other two force one
BAKE_BACKENDS = ("Auto (GPU first)", "CPU Lightmass", "GPU Lightmass")
BAKE_QUALITIES = ("Preview", "Medium", "High", "Production")
# The Bake card's GPU Lightmass settings (owner, 2026-12-12: "the most important parameters of GPU Lightmass exposed"):
# one row per panel_gpu.FIELDS entry, Gpu<name> (a combo for a choice, a text box for a number) + Gpu<name>Note (the
# muted line under it: what the setting trades, and "Pinned ..." when the owner set it). Combos and not check boxes for
# On / Off: the same widget the card already uses, no new class for the builder or the lint, and Compress needs three
# states anyway. A panel built before them lacks the rows: WebShip > Rebuild panel (reset design).
GPU_FIELDS = tuple((f.name, f.label, f.kind, f.options, f.hint, f.placeholder) for f in _pg.FIELDS)

# The Start tab (Docs/PLAN_PREPARE_IN_UNREAL.md): (step, card title), and each step's buttons (name, label, icon of the
# primary one). guided.py gives the texts and what is enabled; panel.py the actions.
START_STEPS = (("Import", "1. Import the scene"), ("Area", "2. Best-quality area"), ("Prepare", "3. Prepare and bake"),
               ("Look", "4. Look and light"), ("Export", "5. Web export"), ("Headset", "6. Headset"))
START_AREA_FIELDS = (("Margin", "Margin around it (m)", "15"), ("Ring", "Reduced ring (m)", "50"))
START_BUTTONS = {
    "Import": (("BtnStImport", "Import Datasmith file...", "import"),),
    "Area": (("BtnStAreaUse", "Use selection", "area"), ("BtnStAreaShow", "Show area", None),
             ("BtnStAreaAuto", "Automatic", None)),
    "Prepare": (("BtnStPrepare", "Prepare the scene", "bake"), ("BtnStResume", "Resume", None)),
    "Look": (("BtnStLook", "Lighting and bake", "light"), ("BtnStReports", "Open reports", None)),
    "Export": (("BtnStExport", "Export + preview", "export"), ("BtnStPreview", "Preview in browser", None)),
    "Headset": (("BtnStHeadset", "Show on Quest (network)", "headset"),),
}

# EStyleColor names (Engine/Source/Runtime/SlateCore/Public/Styling/StyleColors.h, 5.9): the only colours allowed.
COLOR_TOKENS = (
    "Black", "Background", "Title", "WindowBorder", "Foldout", "Input", "InputOutline", "Recessed", "Panel", "Header",
    "Dropdown", "DropdownOutline", "Hover", "Hover2", "White", "White25", "Highlight", "Primary", "PrimaryHover",
    "PrimaryPress", "Secondary", "Foreground", "ForegroundHover", "ForegroundInverted", "ForegroundHeader", "Select",
    "SelectInactive", "SelectParent", "SelectHover", "Notifications", "AccentBlue", "AccentPurple", "AccentPink",
    "AccentRed", "AccentOrange", "AccentYellow", "AccentGreen", "AccentBrown", "AccentBlack", "AccentGray",
    "AccentWhite", "AccentFolder", "Warning", "Error", "Success",
)

# Text roles -> (typeface, size): FStarshipCoreStyle (StarshipCoreStyle.cpp, FStyleFonts) in 5.9, confirmed on the
# UI-0 library: SmallFont 8, NormalFont 10, NormalFontBold 10, HeadingExtraSmall BoldCondensed 15 (HeadingSmall is
# 21 and HeadingMedium 33: too big for a docked panel, not used). ButtonText is NormalText with an ellipsis.
# Only these roles are allowed (lint).
TEXT_ROLES = {
    "SmallText": ("Regular", 8),
    "NormalText": ("Regular", 10),
    "NormalBold": ("Bold", 10),
    "ButtonText": ("Regular", 10),
    "HeadingExtraSmall": ("BoldCondensed", 15),
}
TITLE_ROLE = "NormalBold"          # card and section titles (suffix _Bold)
HEADING_ROLE = "HeadingExtraSmall"  # the page's one heading: the project name (suffix _Heading)
ALLOWED_TEXT_SIZES = frozenset(size for _face, size in TEXT_ROLES.values())     # {8, 10, 15}

BUTTON_ROLES = ("Button", "PrimaryButton", "SecondaryButton", "SimpleButton")
# Border roles -> (the matching editor brush, for reference; the colour token the build sets as the brush colour,
# as ApplyEditorStyle does)
BORDER_ROLES = {
    "Card": ("Brushes.Panel", "Panel"),
    "Recessed": ("Brushes.Recessed", "Recessed"),
    "Header": ("Brushes.Header", "Header"),
    "Background": ("Brushes.Background", "Background"),
}
BODY = "Foreground"
MUTED = "Foreground@60"            # secondary text, the version, "unknown" status: Foreground at 60 % (as *_Muted)
ALLOWED_OPACITY = frozenset({60})  # the only "@<opacity>" a colour may carry
STATE_COLORS = {"ok": "AccentGreen", "warn": "AccentYellow", "fail": "AccentRed", "unknown": MUTED}

# The name-suffix convention of webship.style.apply (UI-0 ApplyEditorStyle) -> (role, colour). Widgets the panel code
# does not name carry a suffix, so the C++ styles them by name and the designer can restyle them freely (the lint
# checks that a suffixed widget's spec matches its suffix). Contract widgets (NAMES) keep their historic names; their
# role is re-applied on every open by panel_build.restyle().
SUFFIX_ROLES = {
    "_Primary": ("PrimaryButton", None), "_Simple": ("SimpleButton", None),
    "_Bold": ("NormalBold", BODY), "_Heading": ("HeadingExtraSmall", BODY), "_Small": ("SmallText", BODY),
    "_Muted": ("NormalText", MUTED),
    "_Card": ("Card", "Panel"), "_Recessed": ("Recessed", "Recessed"), "_Header": ("Header", "Header"),
    "_Background": ("Background", "Background"),
}

GRID = 8
OUTER = 16          # around the page
CARD_PAD = 12       # inside a card
GAP = 8             # between cards, between buttons
ROW_GAP = 4         # between text rows

# Editor icons on the primary buttons (names in FAppStyle; skipped when the style library can't find them)
ICONS = {"export": "Icons.Export", "build": "Icons.Package", "audit": "Icons.Audit",
         "light": "PlacementBrowser.Icons.Lights", "bake": "Icons.Play",
         "import": "Icons.Import", "area": "Icons.Adjust", "headset": "Icons.Visibility"}            # the same icon the menu gives the lighting presets


def margin(p) -> tuple | None:
    """None, a number (all sides) or (left, top, right, bottom)."""
    if p is None:
        return None
    if isinstance(p, (int, float)):
        return (p, p, p, p)
    p = tuple(p)
    if len(p) == 2:
        return (p[0], p[1], p[0], p[1])
    if len(p) != 4:
        raise ValueError(f"padding needs 1, 2 or 4 values: {p}")
    return p


class Spec:
    """An ordered list of widget nodes (parents before children), as add_source_widget needs them."""

    def __init__(self, asset: str):
        self.asset = asset
        self.nodes: list[dict] = []
        self._names: set[str] = set()

    # ---- primitives
    def add(self, cls: str, name: str, parent: str | None, *, role: str | None = None, color: str | None = None,
            padding=None, fill: bool = False, halign: str | None = None, valign: str | None = None, **props) -> dict:
        if name in self._names:
            raise ValueError(f"{self.asset}: duplicate widget name {name}")
        if parent is not None and parent not in self._names:
            raise ValueError(f"{self.asset}: {name} added under unknown parent {parent}")
        if parent is None and self.nodes:
            raise ValueError(f"{self.asset}: second root {name}")
        self._names.add(name)
        node = {"class": cls, "name": name, "parent": parent, "role": role, "color": color,
                "padding": margin(padding), "fill": fill, "halign": halign, "valign": valign, "props": props}
        if role in TEXT_ROLES:
            node["typeface"], node["font_size"] = TEXT_ROLES[role]
        self.nodes.append(node)
        return node

    def text(self, name, parent, text, role="NormalText", color=BODY, wrap=False, **slot):
        return self.add("TextBlock", name, parent, role=role, color=color, text=text, wrap=wrap, **slot)

    def button(self, name, parent, label, primary=False, icon=None, **slot):
        """A button whose label is <name>Label; a primary button also gets <name>Icon (an editor icon, collapsed when
        the style library can't provide it) in a <name>Row."""
        node = self.add("Button", name, parent, role="PrimaryButton" if primary else "Button", **slot)
        if icon:
            self.add("HorizontalBox", f"{name}Row", name)
            self.add("Image", f"{name}Icon", f"{name}Row", padding=(0, 0, GRID, 0), valign="center", brush=icon)
            self.text(f"{name}Label", f"{name}Row", label, role="ButtonText", valign="center")
        else:
            self.text(f"{name}Label", name, label, role="ButtonText")
        return node

    def border(self, name, parent, role, pad, **slot):
        return self.add("Border", name, parent, role=role, color=BORDER_ROLES[role][1], pad=margin(pad), **slot)

    def vbox(self, name, parent, **slot):
        return self.add("VerticalBox", name, parent, **slot)

    def hbox(self, name, parent, **slot):
        return self.add("HorizontalBox", name, parent, **slot)

    def wrap(self, name, parent, gap=GAP, **slot):
        """A row that wraps onto the next line when the panel is narrow (UX audit F01)."""
        return self.add("WrapBox", name, parent, inner_padding=(gap, gap), **slot)

    def spacer(self, name, parent, fill=True, **slot):
        return self.add("Spacer", name, parent, fill=fill, **slot)

    def sizebox(self, name, parent, min_width, **slot):
        return self.add("SizeBox", name, parent, min_width=min_width, **slot)

    def combo(self, name, parent, options, selected, **slot):
        return self.add("ComboBoxString", name, parent, role="NormalText", options=list(options), selected=selected,
                        **slot)

    def text_box(self, name, parent, hint, **slot):
        """A one-line EditableTextBox (the editor's text input style is applied by name class at build and open time)."""
        return self.add("EditableTextBox", name, parent, role="NormalText", hint=hint, **slot)

    # ---- output
    def names(self) -> list[str]:
        return [n["name"] for n in self.nodes]

    def node(self, name: str) -> dict | None:
        return next((n for n in self.nodes if n["name"] == name), None)

    def children(self, name: str) -> list[str]:
        return [n["name"] for n in self.nodes if n["parent"] == name]

    def record(self) -> dict:
        """The tree as the lint reads it (panel_build adds what Unreal actually built: built_class / built_name)."""
        return {"asset": self.asset, "layout_mark": LAYOUT_MARK, "nodes": [dict(n) for n in self.nodes]}


# ============================================================================================ the library pieces
# Each takes the names to use, so the panel (one flat tree, unique names) and the library assets (one piece per asset)
# are built by the same code.

def card(s: Spec, border: str, box: str, title_name: str, title: str, parent: str | None, **slot) -> None:
    """WBP_WS_Card: Border (role Card, padding 12) > VerticalBox > title (TITLE_ROLE, 8 below)."""
    s.border(border, parent, "Card", CARD_PAD, **slot)
    s.vbox(box, border)
    s.text(title_name, box, title, role=TITLE_ROLE, padding=(0, 0, 0, GRID))


def section_header(s: Spec, row: str, title_name: str, title: str, parent: str | None, detail_name: str | None = None,
                   detail: str = "", **slot) -> None:
    """WBP_WS_SectionHeader: a heading and an optional muted detail on one line."""
    s.hbox(row, parent, **slot)
    s.text(title_name, row, title, role=TITLE_ROLE, valign="center")
    if detail_name:
        s.text(detail_name, row, detail, color=MUTED, padding=(GRID, 0, 0, 0), valign="center",
               fill=True, wrap=True)


def status_row(s: Spec, row: str, dot: str, name_box: str, name: str, label: str, detail: str, parent: str | None,
               detail_role: str = "SmallText", **slot) -> None:
    """WBP_WS_StatusRow: dot (coloured by state: STATE_COLORS) + name (144 px column) + muted detail."""
    s.hbox(row, parent, **slot)
    s.text(dot, row, "●", color=MUTED, padding=(0, 0, GRID, 0), valign="center")
    s.sizebox(name_box, row, 18 * GRID, valign="center")
    s.text(name, name_box, label)
    s.text(detail, row, "checking...", role=detail_role, color=MUTED, wrap=True, fill=True, valign="center")


def key_value(s: Spec, row: str, label_box: str, label_name: str, label: str, value_name: str, value: str,
              parent: str | None, **slot) -> None:
    """WBP_WS_KeyValue: a muted label (144 px column) and its value."""
    s.hbox(row, parent, **slot)
    s.sizebox(label_box, row, 18 * GRID, valign="center")
    s.text(label_name, label_box, label, color=MUTED)
    s.text(value_name, row, value, wrap=True, fill=True, valign="center")


def button_row(s: Spec, name: str, parent: str | None, **slot) -> None:
    """WBP_WS_ButtonRow: a WrapBox with 8 px gaps."""
    s.wrap(name, parent, **slot)


# ============================================================================================ the library assets

def library() -> dict[str, Spec]:
    out = {}

    s = Spec("WBP_WS_Card")
    card(s, "Root_Card", "Box", "Title_Bold", "Card title", None)
    s.add("NamedSlot", "Content", "Box")
    out[s.asset] = s

    s = Spec("WBP_WS_SectionHeader")
    section_header(s, "Header", "Title_Bold", "Section", None, detail_name="Detail_Muted", detail="Optional detail")
    out[s.asset] = s

    s = Spec("WBP_WS_StatusRow")
    status_row(s, "Row", "Dot", "NameBox", "Name", "Name", "Detail_Muted", None, detail_role="NormalText")
    out[s.asset] = s

    s = Spec("WBP_WS_KeyValue")
    key_value(s, "Row", "LabelBox", "Label_Muted", "Label", "Value", "Value", None)
    out[s.asset] = s

    s = Spec("WBP_WS_ButtonRow")
    button_row(s, "Buttons", None)
    s.button("Action_Primary", "Buttons", "Main action", primary=True)
    s.button("Action", "Buttons", "Other action")
    out[s.asset] = s
    return out


# ============================================================================================ the panel

# The tabs, in order: (button, page name, label). Page i of the "Pages" switcher is the one of TABS[i]; the last is the
# Guide (a WebBrowser, not a scroll page). panel.py reads this to wire the buttons and to restyle the selected one.
TABS = (("TabStart", "Start", "Start"), ("TabSetup", "Setup", "Setup"), ("TabWebXR", "WebXR", "WebXR (three.js)"), ("TabQuest", "Quest", "Quest APK"),
        ("TabWeb", "Web", "Web"), ("TabVR", "VR", "VR interaction"), ("TabBake", "Bake", "Audits & Baking"),
        ("TabGuide", "Guide", "Guide"))
TAB_BUTTONS = tuple(t[0] for t in TABS)
GUIDE_INDEX = len(TABS) - 1


def panel() -> Spec:
    """EUW_WebShip. Order: tab bar; the Pages switcher (one scrolling page per tab: Start, Setup, WebXR, Quest APK, Web,
    VR interaction, Audits & Baking, then the Guide); the status line under every tab."""
    s = Spec(ASSET_NAME)
    s.border("Root_Background", None, "Background", 0)
    s.vbox("Main", "Root_Background")
    s.add("Spacer", LAYOUT_MARK, "Main")                      # layout version marker (invisible)

    # Tab bar: [Setup] [WebXR] ... [Guide] (a wrap row: the tabs go onto a second line when the panel is narrow)  v0.1
    s.hbox("TabBar", "Main", padding=(OUTER, GRID, OUTER, GRID))
    button_row(s, "Tabs", "TabBar", fill=True)
    for button, _page, label in TABS:
        s.button(button, "Tabs", label)
    s.text("VersionText", "TabBar", "v0.1", role="SmallText", color=MUTED, valign="center")

    s.add("WidgetSwitcher", "Pages", "Main", fill=True, active_index=0)
    below = (0, 0, 0, GAP)

    def page(name: str) -> str:
        """A scrolling page of the switcher; returns the box the cards go into."""
        s.add("ScrollBox", f"{name}Scroll", "Pages")
        s.vbox(f"{name}Page", f"{name}Scroll", padding=(OUTER, 0, OUTER, OUTER))
        return f"{name}Page"

    # ---- Start: the whole way from a Datasmith file to the headset, one card per step, in order (guided.py says what
    # each shows). One primary button per card, as everywhere.
    pg = page("Start")
    for key, title in START_STEPS:
        last = key == START_STEPS[-1][0]
        card(s, f"St{key}_Card", f"St{key}Box", f"St{key}Title_Bold", title, pg, **({} if last else {"padding": below}))
        s.text(f"St{key}Text", f"St{key}Box", "-", wrap=True, padding=(0, 0, 0, GRID))
        if key == "Area":
            for name, label, hint in START_AREA_FIELDS:
                s.hbox(f"St{name}Row", "StAreaBox", padding=(0, 0, 0, ROW_GAP))
                s.sizebox(f"St{name}Box", f"St{name}Row", 18 * GRID, valign="center")
                s.text(f"St{name}Label_Muted", f"St{name}Box", label, color=MUTED)
                s.sizebox(f"St{name}Field", f"St{name}Row", 12 * GRID, valign="center")
                s.text_box(f"St{name}", f"St{name}Field", hint)
        if key == "Prepare":
            s.hbox("StQualityRow", "StPrepareBox", padding=(0, 0, 0, GRID))
            s.sizebox("StQualityBox", "StQualityRow", 18 * GRID, valign="center")
            s.text("StQualityLabel_Muted", "StQualityBox", "Light bake", color=MUTED)
            s.combo("StQuality", "StQualityRow", BAKE_QUALITIES, "Production", fill=True)
        button_row(s, f"St{key}Buttons", f"St{key}Box")
        for name, label, icon in START_BUTTONS[key]:
            s.button(name, f"St{key}Buttons", label, primary=icon is not None, icon=ICONS[icon] if icon else None)

    # ---- Setup: the project, the toolchain checks, the Quest project profile
    pg = page("Setup")
    s.border("Project_Card", pg, "Card", CARD_PAD, padding=below)       # the title is the project's name
    s.vbox("ProjectBox", "Project_Card")
    s.text("ProjectText", "ProjectBox", "Project", role=HEADING_ROLE, padding=(0, 0, 0, ROW_GAP))
    s.text("MapText", "ProjectBox", "Map: -", role="SmallText", color=MUTED, padding=(0, 0, 0, ROW_GAP))
    s.text("QuestProfileText", "ProjectBox", "Project set up for Quest: -", wrap=True)

    # the toolchain card: a header row that also holds its two buttons
    s.border("Setup_Card", pg, "Card", CARD_PAD, padding=below)
    s.vbox("SetupBox", "Setup_Card")
    s.hbox("SetupHead", "SetupBox", padding=(0, 0, 0, GRID))
    s.text("SetupTitle_Bold", "SetupHead", "Setup", role=TITLE_ROLE, valign="center")
    s.spacer("SetupSpacer", "SetupHead")
    s.button("BtnDetails", "SetupHead", "Details", padding=(0, 0, GAP, 0), valign="center")
    s.button("BtnCheck", "SetupHead", "Check again", valign="center")
    for i, label in enumerate(SETUP_ROWS):
        status_row(s, f"Row{i}", f"Dot{i}", f"NameBox{i}", f"Name{i}", label, f"Detail{i}", "SetupBox",
                   padding=(0, 0, 0, ROW_GAP))

    button_row(s, "Footer", pg)
    s.button("BtnWebTools", "Footer", "Install missing tools...")
    s.button("BtnQuestProfile", "Footer", "Set up project for Quest...")
    s.button("BtnOutput", "Footer", "Open output folder")

    # ---- WebXR (three.js): the viewer for web + Quest Browser (user, 2026-11-13: the Quest route)
    pg = page("WebXR")
    card(s, "Three_Card", "ThreeBox", "ThreeTitle_Bold", "three.js / WebXR (web + Quest Browser)", pg)
    s.text("ThreeText", "ThreeBox", "Last export: -", wrap=True, padding=(0, 0, 0, ROW_GAP))
    s.text("ThreeDetailText", "ThreeBox", "", role="SmallText", color=MUTED, wrap=True, padding=(0, 0, 0, GRID))
    button_row(s, "ThreeButtons", "ThreeBox")
    s.button("BtnThreeExport", "ThreeButtons", "Export + preview", primary=True, icon=ICONS["export"])
    s.button("BtnThreePreview", "ThreeButtons", "Preview in browser")
    s.button("BtnThreeQuest", "ThreeButtons", "Preview on Quest")
    s.button("BtnThreeSite", "ThreeButtons", "Web site folder...")

    # ---- Quest APK
    pg = page("Quest")
    card(s, "Quest_Card", "QuestBox", "QuestTitle_Bold", "Meta Quest 3 (VR)", pg)
    s.text("QuestLastTitle_Muted", "QuestBox", "Last APK", color=MUTED)
    s.text("QuestLastText", "QuestBox", "-", wrap=True, padding=(0, 0, 0, GRID))
    s.hbox("QuestCfgRow", "QuestBox", padding=(0, 0, 0, GRID))
    s.text("QuestCfgLabel", "QuestCfgRow", "Build", padding=(0, 0, GRID, 0), valign="center")
    s.combo("QuestConfig", "QuestCfgRow", ("Development", "Shipping"), "Shipping", fill=True)
    button_row(s, "QuestButtons", "QuestBox")
    s.button("BtnBuildApk", "QuestButtons", "Build APK", primary=True, icon=ICONS["build"])
    s.button("BtnInstall", "QuestButtons", "Install and launch")
    s.button("BtnCheckQuest", "QuestButtons", "Check connection")

    # ---- Web
    pg = page("Web")
    card(s, "Web_Card", "WebBox", "WebTitle_Bold", "Web (WebGPU)", pg)
    s.text("WebLastTitle_Muted", "WebBox", "Last build", color=MUTED)
    s.text("WebLastText", "WebBox", "-", wrap=True, padding=(0, 0, 0, ROW_GAP))
    s.text("WebChecksText", "WebBox", "", role="SmallText", color=MUTED, wrap=True, padding=(0, 0, 0, GRID))
    s.hbox("WebCfgRow", "WebBox", padding=(0, 0, 0, GRID))
    s.text("WebCfgLabel", "WebCfgRow", "Build", padding=(0, 0, GRID, 0), valign="center")
    s.combo("WebConfig", "WebCfgRow", ("Development", "Shipping"), "Shipping", fill=True)
    button_row(s, "WebButtons", "WebBox")
    s.button("BtnBuildWeb", "WebButtons", "Build web", primary=True, icon=ICONS["build"])
    s.button("BtnPlayWeb", "WebButtons", "Play last build")

    # ---- VR interaction: grab, variants, the VR game mode (three.js + Quest APK)
    pg = page("VR")
    card(s, "VR_Card", "VRBox", "VRTitle_Bold", "Grab and variants (three.js + Quest APK)", pg)
    s.text("QuestVrText", "VRBox", "Grab and variants: -", wrap=True, padding=(0, 0, 0, GRID))
    s.text("InteractTitle_Muted", "VRBox", "From the selection in the viewport", color=MUTED, padding=(0, 0, 0, ROW_GAP))
    button_row(s, "InteractButtons", "VRBox", padding=(0, 0, 0, GRID))
    s.button("BtnGrabAdd", "InteractButtons", "Make grabbable")
    s.button("BtnGrabRemove", "InteractButtons", "Not grabbable")
    s.button("BtnVariantAdd", "InteractButtons", "Add variant group")
    s.button("BtnEditVr", "InteractButtons", "Edit variants.json")   # the one Edit button
    button_row(s, "VrButtons", "VRBox")
    s.button("BtnSetupVr", "VrButtons", "Set up VR")

    # ---- Audits & Baking: the audit, the last bake, the test bake and its gate. Facts as key / value rows.
    pg = page("Bake")
    # Lighting first: the choice of sky and sun comes before the audit and the bake that follow it. The card is a
    # front for the intake "lighting" keys (panel_lighting.py); its Current row shows what the last setup used.
    card(s, "Light_Card", "LightBox", "LightTitle_Bold", "Lighting", pg, padding=below)
    s.text("LightHintText", "LightBox", "Sky (a preset, Poly Haven, a file), backdrop, sun and exposure for the next "
           "lighting setup. Blank rotation = automatic.",
           role="SmallText", color=MUTED, wrap=True, padding=(0, 0, 0, GRID))
    for key, label in LIGHT_ROWS:
        s.hbox(f"Light{key}Row", "LightBox", padding=(0, 0, 0, ROW_GAP))
        s.sizebox(f"Light{key}Box", f"Light{key}Row", 18 * GRID, valign="center")
        s.text(f"Light{key}Label_Muted", f"Light{key}Box", label, color=MUTED)
        if key in LIGHT_COMBOS:
            s.combo(f"Light{key}", f"Light{key}Row", LIGHT_DEFAULTS[key], LIGHT_DEFAULTS[key][0], fill=True)
        else:
            s.sizebox(f"Light{key}Field", f"Light{key}Row", 12 * GRID, valign="center")
            s.text_box(f"Light{key}", f"Light{key}Field", "automatic" if key == "Rotation" else "EV")
    key_value(s, "LightCurrentRow", "LightCurrentBox", "LightCurrentLabel_Muted", "Current", "LightCurrentValue", "-",
              "LightBox", padding=(0, 0, 0, GRID))
    button_row(s, "LightButtons", "LightBox")
    s.button("BtnLightApply", "LightButtons", "Apply lighting", primary=True, icon=ICONS["light"])

    # Bake: CPU or GPU Lightmass at a quality, right after the lighting choice (panel.bake_run decides where it runs:
    # CPU and an in-session GPU Lightmass bake here, with the editor's own progress; otherwise tm-step in its window).
    card(s, "BakeRun_Card", "BakeRunBox", "BakeRunTitle_Bold", "Bake lighting", pg, padding=below)
    s.text("BakeRunText", "BakeRunBox", "-", role="SmallText", color=MUTED, wrap=True, padding=(0, 0, 0, GRID))
    for key, label, options, selected in (("Backend", "Lightmass", BAKE_BACKENDS, BAKE_BACKENDS[0]),
                                          ("Quality", "Quality", BAKE_QUALITIES, "Production")):
        s.hbox(f"BakeRun{key}Row", "BakeRunBox", padding=(0, 0, 0, ROW_GAP))
        s.sizebox(f"BakeRun{key}Box", f"BakeRun{key}Row", 18 * GRID, valign="center")
        s.text(f"BakeRun{key}Label_Muted", f"BakeRun{key}Box", label, color=MUTED)
        s.combo(f"BakeRun{key}", f"BakeRun{key}Row", options, selected, fill=True)
    # GPU Lightmass settings: a section of this card, not a card of its own (they belong to the bake below them).
    # panel.py fills them with the effective values of the chosen quality and disables GpuBox, with the reason in
    # GpuText, when the Lightmass combo says CPU. Notes sit under their row, indented to the value column (144 px).
    s.vbox("GpuBox", "BakeRunBox", padding=(0, GRID, 0, 0))
    s.text("GpuSection_Bold", "GpuBox", "GPU Lightmass settings", role=TITLE_ROLE, padding=(0, 0, 0, ROW_GAP))
    s.text("GpuText", "GpuBox", "-", role="SmallText", color=MUTED, wrap=True, padding=(0, 0, 0, GRID))
    for name, label, kind, options, hint, placeholder in GPU_FIELDS:
        s.hbox(f"Gpu{name}Row", "GpuBox")
        s.sizebox(f"Gpu{name}Box", f"Gpu{name}Row", 18 * GRID, valign="center")
        s.text(f"Gpu{name}Label_Muted", f"Gpu{name}Box", label, color=MUTED)
        if kind == "choice":
            s.combo(f"Gpu{name}", f"Gpu{name}Row", options, options[0], fill=True)
        else:
            s.sizebox(f"Gpu{name}Field", f"Gpu{name}Row", 12 * GRID, valign="center")
            s.text_box(f"Gpu{name}", f"Gpu{name}Field", placeholder or "number")
        s.text(f"Gpu{name}Note", "GpuBox", hint, role="SmallText", color=MUTED, wrap=True,
               padding=(18 * GRID, 0, 0, ROW_GAP))
    button_row(s, "GpuButtons", "GpuBox")
    s.button("BtnGpuSave", "GpuButtons", "Save settings")
    s.button("BtnGpuReset", "GpuButtons", "Reset to quality")
    button_row(s, "BakeRunButtons", "BakeRunBox", padding=(0, GRID, 0, 0))
    s.button("BtnBakeRun", "BakeRunButtons", "Bake lighting", primary=True, icon=ICONS["bake"])

    card(s, "Audit_Card", "AuditBox", "AuditTitle_Bold", "Bake audit", pg, padding=below)
    s.text("BakeAuditText", "AuditBox", "Last audit: -", wrap=True, padding=(0, 0, 0, GRID))
    button_row(s, "BakeButtons", "AuditBox")
    s.button("BtnBakeAudit", "BakeButtons", "Run bake audit", primary=True, icon=ICONS["audit"])
    s.button("BtnBakeApply", "BakeButtons", "Apply fixes")
    s.button("BtnBakeReports", "BakeButtons", "Open reports")

    card(s, "Bake_Card", "BakeBox", "BakeTitle_Bold", "Last bake", pg, padding=below)
    s.text("BakeLastText", "BakeBox", "Last bake: -", wrap=True, padding=(0, 0, 0, GRID))
    for key, label in BAKE_ROWS:
        key_value(s, f"Bake{key}Row", f"Bake{key}Box", f"Bake{key}Label_Muted", label, f"Bake{key}Value", "-",
                  "BakeBox", padding=(0, 0, 0, ROW_GAP))

    card(s, "Test_Card", "TestBox", "TestTitle_Bold", "Test bake and lightmap quality", pg)
    s.text("BakeTestText", "TestBox", "Last test bake: -", wrap=True, padding=(0, 0, 0, ROW_GAP))
    key_value(s, "BakeGateRow", "BakeGateBox", "BakeGateLabel_Muted", "Measured gate", "BakeGateValue", "-", "TestBox",
              padding=(0, 0, 0, ROW_GAP))
    s.text("BakeQualityText", "TestBox", "Lightmap quality: -", role="SmallText", color=MUTED, wrap=True)

    # ---- Guide
    s.add("WebBrowser", "GuideBrowser", "Pages", initial_url="about:blank")

    # The status line stays under every tab (it is outside the switcher).
    s.text("StatusText", "Main", "", role="SmallText", color=MUTED, wrap=True, padding=(OUTER, GAP, OUTER, OUTER))
    return s


# Widgets the panel code (panel.py) reads or writes. The test checks they all exist in the asset.
NAMES = (
    list(TAB_BUTTONS)
    + ["VersionText", "Pages", "GuideBrowser", "ProjectText", "MapText", "BtnCheck", "BtnDetails",
       "QuestProfileText", "QuestVrText", "BtnEditVr", "BtnSetupVr", "QuestLastText", "QuestConfig", "BtnBuildApk",
       "BtnInstall", "BtnCheckQuest", "WebLastText", "WebChecksText", "WebConfig", "BtnBuildWeb", "BtnPlayWeb",
       "BtnWebTools", "BtnQuestProfile", "BtnOutput", "StatusText",
       "ThreeText", "ThreeDetailText", "BtnThreeExport", "BtnThreePreview", "BtnThreeQuest", "BtnThreeSite",
       "BtnGrabAdd", "BtnGrabRemove", "BtnVariantAdd",
       "BakeAuditText", "BakeLastText", "BakeTestText", "BakeQualityText", "BtnBakeAudit", "BtnBakeApply",
       "BtnBakeReports", "BakeGateValue", "LightSky", "LightBackdrop", "LightSun", "LightExposure", "LightRotation",
       "LightCurrentValue", "BtnLightApply", "BakeRunBackend", "BakeRunQuality", "BakeRunText", "BtnBakeRun",
       "GpuBox", "GpuText", "BtnGpuSave", "BtnGpuReset",
       "StMargin", "StRing", "StQuality", LAYOUT_MARK]
    + [f"St{k}Text" for k, _t in START_STEPS] + [b[0] for k, _t in START_STEPS for b in START_BUTTONS[k]]
    + [f"Gpu{n}{part}" for n, *_rest in GPU_FIELDS for part in ("", "Note")]
    + [f"Bake{k}Value" for k, _l in BAKE_ROWS]
    + [f"{p}{i}" for i in range(len(SETUP_ROWS)) for p in ("Dot", "Name", "Detail")]
)


def implied(name: str) -> tuple | None:
    """(role, colour) the suffix convention gives a name; None: no suffix, styled by class."""
    for suf, rc in SUFFIX_ROLES.items():
        if name.endswith(suf):
            return rc
    return None


def split_color(token: str) -> tuple[str, int]:
    """'Foreground@60' -> ('Foreground', 60); 'Panel' -> ('Panel', 100)."""
    base, _, alpha = token.partition("@")
    return base, int(alpha) if alpha.isdigit() else (100 if not alpha else -1)


def restyle_nodes(spec: Spec | None = None) -> list[dict]:
    """The contract widgets whose look the panel code re-applies after the editor style pass on every open: their
    names carry no suffix, so the by-class pass would give a detail text body size or a primary button the default
    style. Widgets outside NAMES are left to the suffix convention (and to the designer)."""
    spec = spec or panel()
    names = set(NAMES)
    by_class = {"TextBlock": ("NormalText", BODY), "Button": ("Button", None)}
    return [n for n in spec.nodes if n["name"] in names and n["class"] in by_class and implied(n["name"]) is None
            and (n["role"], n["color"]) != by_class[n["class"]]]


def dump(path: str, records: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"layout_mark": LAYOUT_MARK, "trees": records}, f, indent=1, ensure_ascii=False)
        f.write("\n")
