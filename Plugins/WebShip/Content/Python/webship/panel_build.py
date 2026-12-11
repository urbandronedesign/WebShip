"""Builds the WebShip panel asset, /WebShip/EUW_WebShip (an Editor Utility Widget in the plugin's content).

The layout is written into a normal UMG widget tree, so it can be restyled in the UMG designer. The panel code
(panel.py) finds widgets by the names in NAMES: keep those names when restyling. Rebuilding (build(force=True))
throws designer changes away.

The asset is editor-only (Editor Utility Widget) and the plugin is editor-only; it never reaches a packaged build.
"""

from __future__ import annotations

import unreal

ASSET_DIR = "/WebShip"
ASSET_NAME = "EUW_WebShip"
ASSET_PATH = f"{ASSET_DIR}/{ASSET_NAME}"

# Widgets the panel code reads or writes. The test checks they all exist in the asset.
# Bump when the layout changes without new names: the asset rebuilds itself when a name is missing.
LAYOUT_MARK = "LayoutV2"
SETUP_ROWS = ("Android toolchain", "Web toolchain", "Project", "Quest headset")
NAMES = (
    ["TabShip", "TabGuide", "VersionText", "Pages", "GuideBrowser", "ProjectText", "MapText", "BtnCheck", "BtnDetails",
     "QuestProfileText", "QuestVrText", "BtnEditVr", "BtnSetupVr", "QuestLastText", "QuestConfig", "BtnBuildApk",
     "BtnInstall", "BtnCheckQuest", "WebLastText", "WebChecksText", "WebConfig", "BtnBuildWeb", "BtnPlayWeb",
     "BtnQuestProfile", "BtnOutput", "StatusText",
     "ThreeText", "ThreeDetailText", "BtnThreeExport", "BtnThreePreview", "BtnThreeQuest", "BtnThreeSite",
     "BtnGrabAdd", "BtnGrabRemove", "BtnVariantAdd", "BtnThreeEditVr",
     "BakeAuditText", "BakeLastText", "BakeTestText", "BakeQualityText", "BtnBakeAudit", "BtnBakeApply", "BtnBakeReports",
     LAYOUT_MARK]
    + [f"{p}{i}" for i in range(len(SETUP_ROWS)) for p in ("Dot", "Name", "Detail")]
)

BG = unreal.LinearColor(0.012, 0.012, 0.012, 1.0)
CARD = unreal.LinearColor(0.028, 0.028, 0.028, 1.0)
HEADER = unreal.LinearColor(0.55, 0.55, 0.55, 1.0)
MUTED = unreal.LinearColor(0.45, 0.45, 0.45, 1.0)


class _Builder:
    def __init__(self, bp):
        self.bp = bp
        self.lib = unreal.EditorUtilityLibrary

    def add(self, cls, name: str, parent: str | None, padding=None, fill: bool = False, halign=None, valign=None):
        w = self.lib.add_source_widget(self.bp, cls, name, parent or "")
        if w is None:
            raise RuntimeError(f"add_source_widget failed for {name} ({cls.__name__}) under {parent}")
        slot = w.get_editor_property("slot")
        if slot is not None:
            if padding is not None and hasattr(slot, "set_padding"):
                slot.set_padding(unreal.Margin(*padding) if isinstance(padding, tuple) else unreal.Margin(padding, padding, padding, padding))
            if fill and hasattr(slot, "set_size"):
                size = unreal.SlateChildSize()
                size.set_editor_property("size_rule", unreal.SlateSizeRule.FILL)
                size.set_editor_property("value", 1.0)
                slot.set_size(size)
            if halign is not None and hasattr(slot, "set_horizontal_alignment"):
                slot.set_horizontal_alignment(halign)
            if valign is not None and hasattr(slot, "set_vertical_alignment"):
                slot.set_vertical_alignment(valign)
        return w

    def text(self, name, parent, text, size=10, bold=False, color=None, wrap=False, **slot):
        t = self.add(unreal.TextBlock, name, parent, **slot)
        t.set_editor_property("text", unreal.Text(text))
        font = t.get_editor_property("font")
        font.set_editor_property("size", size)
        if bold:
            font.set_editor_property("typeface_font_name", "Bold")
        t.set_editor_property("font", font)
        if color is not None:
            c = unreal.SlateColor()
            c.set_editor_property("specified_color", color)
            t.set_editor_property("color_and_opacity", c)
        if wrap:
            t.set_editor_property("auto_wrap_text", True)
        return t

    def button(self, name, parent, label, **slot):
        b = self.add(unreal.Button, name, parent, **slot)
        self.text(f"{name}Label", name, label, size=10)
        return b

    def border(self, name, parent, color, pad=8, **slot):
        b = self.add(unreal.Border, name, parent, **slot)
        b.set_editor_property("brush_color", color)
        b.set_editor_property("padding", unreal.Margin(pad, pad, pad, pad))
        return b

    def hbox(self, name, parent, **slot):
        return self.add(unreal.HorizontalBox, name, parent, **slot)

    def row(self, name, parent, **slot):
        """A row of buttons that wraps onto the next line when the panel is narrow (UX audit F01)."""
        w = self.add(unreal.WrapBox, name, parent, **slot)
        w.set_editor_property("inner_slot_padding", unreal.Vector2D(4, 4))
        return w

    def vbox(self, name, parent, **slot):
        return self.add(unreal.VerticalBox, name, parent, **slot)

    def spacer(self, name, parent, fill=True, **slot):
        return self.add(unreal.Spacer, name, parent, fill=fill, **slot)

    def combo(self, name, parent, options, selected, **slot):
        c = self.add(unreal.ComboBoxString, name, parent, **slot)
        c.set_editor_property("default_options", list(options))
        c.set_editor_property("selected_option", selected)
        try:                                     # same size as the rest of the panel (UX audit F09)
            font = c.get_editor_property("font")
            font.set_editor_property("size", 10)
            c.set_editor_property("font", font)
        except Exception as e:  # noqa: BLE001 - cosmetic
            unreal.log_warning(f"WebShip panel: combo font not set ({e})")
        return c


def _layout(b: _Builder) -> None:
    left, center = unreal.HorizontalAlignment.H_ALIGN_LEFT, unreal.VerticalAlignment.V_ALIGN_CENTER
    b.border("Background", None, BG, pad=0)
    b.vbox("Main", "Background")
    b.add(unreal.Spacer, LAYOUT_MARK, "Main")      # layout version marker (invisible)

    # Tab bar: [Ship] [Guide] ............ v0.1
    b.hbox("TabBar", "Main", padding=(8, 6, 8, 6))
    b.button("TabShip", "TabBar", "Ship", padding=(0, 0, 4, 0))
    b.button("TabGuide", "TabBar", "Guide")
    b.spacer("TabSpacer", "TabBar")
    b.text("VersionText", "TabBar", "v0.1", size=9, color=MUTED, valign=center)

    pages = b.add(unreal.WidgetSwitcher, "Pages", "Main", fill=True)
    pages.set_editor_property("active_widget_index", 0)

    # ---- Ship page
    b.add(unreal.ScrollBox, "ShipScroll", "Pages")
    b.vbox("Ship", "ShipScroll", padding=(10, 4, 10, 10))
    b.border("ProjectCard", "Ship", CARD, padding=(0, 0, 0, 8))
    b.vbox("ProjectBox", "ProjectCard")
    b.text("ProjectText", "ProjectBox", "PROJECT  -", size=11, bold=True)
    b.text("MapText", "ProjectBox", "MAP  -", size=9, color=MUTED)

    # three.js / WebXR first (user, 2026-11-13): the viewer for web + Quest Browser
    b.border("ThreeCard", "Ship", CARD, padding=(0, 0, 0, 8))
    b.vbox("ThreeBox", "ThreeCard")
    b.text("ThreeTitle", "ThreeBox", "THREE.JS / WEBXR  (web + Quest Browser)", size=10, bold=True, color=HEADER,
           padding=(0, 0, 0, 4))
    b.text("ThreeText", "ThreeBox", "Last export: -", size=10, wrap=True)
    b.text("ThreeDetailText", "ThreeBox", "", size=9, color=MUTED, wrap=True, padding=(0, 0, 0, 6))
    b.row("ThreeButtons", "ThreeBox")
    b.button("BtnThreeExport", "ThreeButtons", "Export + preview", padding=(0, 0, 4, 0))
    b.button("BtnThreePreview", "ThreeButtons", "Preview in browser", padding=(0, 0, 4, 0))
    b.button("BtnThreeQuest", "ThreeButtons", "Preview on Quest", padding=(0, 0, 4, 0))
    b.button("BtnThreeSite", "ThreeButtons", "Web site folder...")
    b.text("InteractTitle", "ThreeBox", "Grab and variants (from the selection; three.js + Quest APK)", size=9,
           color=MUTED, padding=(0, 8, 0, 2))
    b.row("InteractButtons", "ThreeBox")
    b.button("BtnGrabAdd", "InteractButtons", "Make grabbable", padding=(0, 0, 4, 0))
    b.button("BtnGrabRemove", "InteractButtons", "Not grabbable", padding=(0, 0, 4, 0))
    b.button("BtnVariantAdd", "InteractButtons", "Add variant group", padding=(0, 0, 4, 0))
    b.button("BtnThreeEditVr", "InteractButtons", "Edit variants.json")

    # Light baking: what the last audit / bake / test bake said (files only; the actions are the Light baking menu's)
    b.border("BakeCard", "Ship", CARD, padding=(0, 0, 0, 8))
    b.vbox("BakeBox", "BakeCard")
    b.text("BakeTitle", "BakeBox", "BAKE  (light baking)", size=10, bold=True, color=HEADER, padding=(0, 0, 0, 4))
    b.text("BakeAuditText", "BakeBox", "Last audit: -", size=10, wrap=True)
    b.text("BakeLastText", "BakeBox", "Last bake: -", size=10, wrap=True)
    b.text("BakeTestText", "BakeBox", "Last test bake: -", size=10, wrap=True)
    b.text("BakeQualityText", "BakeBox", "Lightmap quality: -", size=9, color=MUTED, wrap=True, padding=(0, 0, 0, 6))
    b.row("BakeButtons", "BakeBox")
    b.button("BtnBakeAudit", "BakeButtons", "Run bake audit", padding=(0, 0, 4, 0))
    b.button("BtnBakeApply", "BakeButtons", "Apply fixes", padding=(0, 0, 4, 0))
    b.button("BtnBakeReports", "BakeButtons", "Open reports")

    b.border("SetupCard", "Ship", CARD, padding=(0, 0, 0, 8))
    b.vbox("SetupBox", "SetupCard")
    b.hbox("SetupHead", "SetupBox", padding=(0, 0, 0, 4))
    b.text("SetupTitle", "SetupHead", "SETUP", size=10, bold=True, color=HEADER, valign=center)
    b.spacer("SetupSpacer", "SetupHead")
    b.button("BtnDetails", "SetupHead", "Details", padding=(0, 0, 4, 0))
    b.button("BtnCheck", "SetupHead", "Check again")
    for i, label in enumerate(SETUP_ROWS):
        b.hbox(f"Row{i}", "SetupBox", padding=(0, 1, 0, 1))
        b.text(f"Dot{i}", f"Row{i}", "●", size=11, color=MUTED, padding=(0, 0, 6, 0), valign=center)
        b.add(unreal.SizeBox, f"NameBox{i}", f"Row{i}", valign=center).set_min_desired_width(140)
        b.text(f"Name{i}", f"NameBox{i}", label, size=10)
        b.text(f"Detail{i}", f"Row{i}", "checking...", size=9, color=MUTED, wrap=True, fill=True, valign=center)

    # Two cards side by side; a WrapBox stacks them when the tab is narrow.
    wrap = b.add(unreal.WrapBox, "Columns", "Ship", padding=(0, 0, 0, 8))
    wrap.set_editor_property("inner_slot_padding", unreal.Vector2D(8, 8))
    for side, title in (("Quest", "META QUEST 3 (VR)"), ("Web", "WEB (WebGPU)")):
        b.add(unreal.SizeBox, f"{side}Size", "Columns").set_min_desired_width(330)
        b.border(f"{side}Card", f"{side}Size", CARD, pad=10)
        b.vbox(f"{side}Box", f"{side}Card")
        b.text(f"{side}Title", f"{side}Box", title, size=10, bold=True, color=HEADER, padding=(0, 0, 0, 6))

    b.text("QuestProfileText", "QuestBox", "Project set up for Quest: -", size=10)
    b.text("QuestVrText", "QuestBox", "Grab and variants: -", size=10, padding=(0, 2, 0, 4))
    b.row("VrButtons", "QuestBox", padding=(0, 0, 0, 8))
    b.button("BtnEditVr", "VrButtons", "Edit variants.json", padding=(0, 0, 4, 0))
    b.button("BtnSetupVr", "VrButtons", "Set up VR")
    b.text("QuestLastTitle", "QuestBox", "Last APK", size=9, color=MUTED)
    b.text("QuestLastText", "QuestBox", "-", size=10, wrap=True, padding=(0, 0, 0, 8))
    b.hbox("QuestCfgRow", "QuestBox", padding=(0, 0, 0, 6))
    b.text("QuestCfgLabel", "QuestCfgRow", "Build:", size=10, padding=(0, 0, 6, 0), valign=center)
    b.combo("QuestConfig", "QuestCfgRow", ("Development", "Shipping"), "Shipping", fill=True)
    b.button("BtnBuildApk", "QuestBox", "Build APK", padding=(0, 0, 0, 4))
    b.button("BtnInstall", "QuestBox", "Install & launch", padding=(0, 0, 0, 4))
    b.button("BtnCheckQuest", "QuestBox", "Check connection")

    b.text("WebLastTitle", "WebBox", "Last build", size=9, color=MUTED)
    b.text("WebLastText", "WebBox", "-", size=10, wrap=True)
    b.text("WebChecksText", "WebBox", "", size=9, color=MUTED, wrap=True, padding=(0, 0, 0, 8))
    b.hbox("WebCfgRow", "WebBox", padding=(0, 0, 0, 6))
    b.text("WebCfgLabel", "WebCfgRow", "Build:", size=10, padding=(0, 0, 6, 0), valign=center)
    b.combo("WebConfig", "WebCfgRow", ("Development", "Shipping"), "Shipping", fill=True)
    b.button("BtnBuildWeb", "WebBox", "Build web", padding=(0, 0, 0, 4))
    b.button("BtnPlayWeb", "WebBox", "Play last build")

    b.row("Footer", "Ship", padding=(0, 0, 0, 6))
    b.button("BtnQuestProfile", "Footer", "Set up project for Quest...", padding=(0, 0, 4, 0))
    b.button("BtnOutput", "Footer", "Open output folder")
    b.text("StatusText", "Ship", "", size=9, color=MUTED, wrap=True)

    # ---- Guide page
    browser = b.add(unreal.WebBrowser, "GuideBrowser", "Pages")
    browser.set_editor_property("initial_url", "about:blank")


def _set_tab_title(bp) -> None:
    """The docked tab shows "WebShip" instead of the asset name "EUW Web Ship" (UX audit F07)."""
    try:
        cdo = unreal.get_default_object(bp.generated_class())
        cdo.set_editor_property("tab_display_name", unreal.Text("WebShip"))
    except Exception as e:  # noqa: BLE001 - cosmetic; older engines may not have the property
        unreal.log_warning(f"WebShip panel: tab title not set ({e})")


def _asset_file() -> str:
    import os
    plugin_dir = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
    return os.path.join(plugin_dir, "Content", f"{ASSET_NAME}.uasset")


def _file_locked() -> bool:
    """True when another process holds the asset file (Windows sharing violation): it can't be deleted."""
    import os
    p = _asset_file()
    if not os.path.isfile(p):
        return False
    tmp = p + ".locktest"
    try:
        os.rename(p, tmp)          # needs delete access: fails (sharing violation) while another editor has it open
    except OSError:
        return True
    os.rename(tmp, p)
    return False


def asset_file_exists() -> bool:
    import os
    plugin_dir = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
    return os.path.isfile(os.path.join(plugin_dir, "Content", f"{ASSET_NAME}.uasset"))


def build(force: bool = False) -> unreal.EditorUtilityWidgetBlueprint:
    """Create (or with force, recreate) the panel asset. Returns it."""
    if not hasattr(unreal, "WebBrowser"):
        raise RuntimeError("the Web Browser plugin isn't loaded (WebShip.uplugin depends on WebBrowserWidget): restart the editor")
    eal = unreal.EditorAssetLibrary
    # The file, not the asset registry: right after start (and in commandlets) the registry may not have scanned
    # the plugin's content yet.
    existing = unreal.load_asset(ASSET_PATH) if asset_file_exists() else None
    if existing is not None:
        missing = [n for n in NAMES if unreal.EditorUtilityLibrary.find_source_widget_by_name(existing, n) is None]
        if missing and not force:
            # The layout gained widgets (e.g. the three.js card): rebuild. Designer edits are lost, so say so.
            unreal.log_warning(f"WebShip: panel layout changed ({len(missing)} new widgets: {missing[:4]}...): "
                               f"rebuilding {ASSET_PATH}; restyling done in the UMG designer is reset")
            force = True
        if not force:
            return existing
        # Another editor sharing the plugin (junction) may have the panel open: its file is then locked and can't
        # be replaced (this process's own handle is released by the delete). Keep the old panel rather than failing.
        eal.delete_loaded_asset(existing)
        if asset_file_exists():
            unreal.log_warning("WebShip: the panel layout is outdated but its file is in use by another editor; "
                               "close the WebShip panel in every open editor (or the editors), then reopen it")
            return unreal.load_asset(ASSET_PATH) or existing
    factory = unreal.EditorUtilityWidgetBlueprintFactory()
    bp = unreal.AssetToolsHelpers.get_asset_tools().create_asset(ASSET_NAME, ASSET_DIR, unreal.EditorUtilityWidgetBlueprint, factory)
    if bp is None:
        raise RuntimeError(f"could not create {ASSET_PATH}")
    _layout(_Builder(bp))
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    _set_tab_title(bp)
    eal.save_loaded_asset(bp, False)
    unreal.log(f"WebShip: panel asset built ({ASSET_PATH})")
    return bp
