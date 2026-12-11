"""Builds the WebShip panel asset /WebShip/EUW_WebShip and its User Widget library /WebShip/UI/WBP_WS_* (Editor
Utility Widgets in the plugin's content), from the specs in panel_spec.py.

Generated ONCE, then owned by the UMG designer (owner's decision, Phase 3): build() creates what is missing and never
rebuilds by itself. When the asset lacks widgets the code uses (a newer layout, or a designer renamed one), it logs
a warning naming them and points at "Rebuild panel (reset design)" (panel.rebuild_panel -> build(force=True)), the
only rebuild; it throws designer changes away.

The panel code (panel.py) finds widgets by the names in NAMES: keep those names when restyling. Widgets outside NAMES
carry a name suffix (*_Card, *_Bold, *_Muted, ...) that the editor style pass (webship.style.apply) reads.

The assets are editor-only (Editor Utility Widgets) and the plugin is editor-only; they never reach a packaged build.
"""

from __future__ import annotations

import json
import os

import unreal

from webship import panel_spec as _spec
from webship import style as _style
from webship import ui_lint as _lint

ASSET_DIR = _spec.ASSET_DIR
ASSET_NAME = _spec.ASSET_NAME
ASSET_PATH = _spec.ASSET_PATH
UI_DIR = _spec.UI_DIR
LAYOUT_MARK = _spec.LAYOUT_MARK
SETUP_ROWS = _spec.SETUP_ROWS
NAMES = _spec.NAMES
LIBRARY = tuple(_spec.library())                     # WBP_WS_Card, _SectionHeader, _StatusRow, _KeyValue, _ButtonRow

# The engine's Roboto font asset (the UMG default) has Regular, Bold, Italic, BoldItalic, Light; the editor's
# HeadingExtraSmall is BoldCondensed, which it lacks: the widget keeps its own font asset (a FSlateFontInfo copied from
# FAppStyle carries a transient composite font that is lost on save), with the role's size and this typeface.
_TYPEFACE = {"Regular": "Regular", "Bold": "Bold", "BoldCondensed": "Bold"}


def _halign(v):
    return {"left": unreal.HorizontalAlignment.H_ALIGN_LEFT, "center": unreal.HorizontalAlignment.H_ALIGN_CENTER,
            "right": unreal.HorizontalAlignment.H_ALIGN_RIGHT, "fill": unreal.HorizontalAlignment.H_ALIGN_FILL}[v]


def _valign(v):
    return {"top": unreal.VerticalAlignment.V_ALIGN_TOP, "center": unreal.VerticalAlignment.V_ALIGN_CENTER,
            "bottom": unreal.VerticalAlignment.V_ALIGN_BOTTOM, "fill": unreal.VerticalAlignment.V_ALIGN_FILL}[v]


# ============================================================================================ styling (build + open)
# Only available / color / apply of webship.style are used (the names UI-0's full style.py keeps); the widget styles
# and brushes come straight from unreal.WebShipEditorStyle when it is loaded.

def _lib_get(fn: str, name: str):
    lib = getattr(unreal, "WebShipEditorStyle", None)
    if lib is None:
        return None
    try:
        if fn == "get_brush" and not lib.has_brush(name):
            return None
        return getattr(lib, fn)(name)
    except Exception as e:  # noqa: BLE001 - an unknown name or an older library: leave the widget as it is
        unreal.log_warning(f"WebShip panel: WebShipEditorStyle.{fn}({name}) failed ({e})")
        return None


def linear_color(token: str) -> unreal.LinearColor:
    """A colour token ('AccentGreen', 'Foreground@60') in the current editor theme."""
    base, alpha = _spec.split_color(token)
    c = _style.color(base)
    if alpha != 100:
        c = unreal.LinearColor(c.r, c.g, c.b, c.a * max(alpha, 0) / 100.0)
    return c


def slate_color(token: str) -> unreal.SlateColor:
    c = unreal.SlateColor()
    c.set_editor_property("specified_color", linear_color(token))
    return c


def style_text(w, role: str | None, color: str | None) -> None:
    """Font size / typeface of a text role and a colour token, on a TextBlock (template or live)."""
    if role in _spec.TEXT_ROLES:
        typeface, size = _spec.TEXT_ROLES[role]
        font = w.get_editor_property("font")
        font.set_editor_property("size", size)
        font.set_editor_property("typeface_font_name", _TYPEFACE.get(typeface, "Regular"))
        try:
            w.set_font(font)
        except Exception:  # noqa: BLE001 - older API: the property
            w.set_editor_property("font", font)
    if color:
        w.set_color_and_opacity(slate_color(color))


def style_button(w, role: str) -> None:
    """An editor button style (Button / PrimaryButton / ...). Without the library: UMG's editor default."""
    bs = _lib_get("get_button_style", role)
    if bs is None:
        return
    try:
        w.set_style(bs)
    except Exception:  # noqa: BLE001
        w.set_editor_property("widget_style", bs)


def style_border(w, role: str) -> None:
    """The role's colour as the border's brush colour, as ApplyEditorStyle does for *_Card / *_Recessed / ... (a
    brush from Brushes.* on top would multiply the tint twice once the style pass sets the brush colour)."""
    w.set_brush_color(linear_color(_spec.BORDER_ROLES[role][1]))


def restyle(find) -> int:
    """Re-apply the look of the contract widgets after the editor style pass (see panel_spec.restyle_nodes).
    `find(name)` returns a live widget or None. Only when the style library is loaded: without it the style pass
    does nothing and the asset keeps what the build (or the designer) set. Returns the widgets touched."""
    if not _style.available():
        return 0
    n = 0
    for node in _spec.restyle_nodes():
        w = find(node["name"])
        if w is None:
            continue
        if node["class"] == "TextBlock":
            style_text(w, node["role"], node["color"])
        else:
            style_button(w, node["role"])
        n += 1
    return n


# ============================================================================================ the builder

class _Builder:
    def __init__(self, bp, asset: str):
        self.bp = bp
        self.asset = asset
        self.lib = unreal.EditorUtilityLibrary
        self.record: list[dict] = []

    def _add(self, node: dict):
        cls = getattr(unreal, node["class"])
        w = self.lib.add_source_widget(self.bp, cls, node["name"], node["parent"] or "")
        if w is None:
            raise RuntimeError(f"add_source_widget failed for {node['name']} ({node['class']}) under {node['parent']}")
        slot = w.get_editor_property("slot")
        if slot is not None:
            if node["padding"] is not None and hasattr(slot, "set_padding"):
                slot.set_padding(unreal.Margin(*node["padding"]))
            if node["fill"]:
                if hasattr(slot, "set_size"):
                    size = unreal.SlateChildSize()
                    size.set_editor_property("size_rule", unreal.SlateSizeRule.FILL)
                    size.set_editor_property("value", 1.0)
                    slot.set_size(size)
                elif hasattr(slot, "set_fill_empty_space"):          # WrapBox slot
                    slot.set_fill_empty_space(True)
            if node["halign"] and hasattr(slot, "set_horizontal_alignment"):
                slot.set_horizontal_alignment(_halign(node["halign"]))
            if node["valign"] and hasattr(slot, "set_vertical_alignment"):
                slot.set_vertical_alignment(_valign(node["valign"]))
        return w

    def _configure(self, w, node: dict, rec: dict) -> None:
        cls, p, role = node["class"], node["props"], node["role"]
        if cls == "TextBlock":
            w.set_editor_property("text", unreal.Text(p.get("text", "")))
            if p.get("wrap"):
                w.set_editor_property("auto_wrap_text", True)
            style_text(w, role, node["color"])
        elif cls == "Button":
            style_button(w, role)
        elif cls == "Border":
            style_border(w, role)
            w.set_editor_property("padding", unreal.Margin(*p["pad"]))
        elif cls == "Image":
            b = _lib_get("get_brush", p["brush"])
            rec["icon_found"] = b is not None
            if b is not None:
                w.set_brush(b)
            else:                                # no library or no such icon: no icon rather than a white square
                w.set_visibility(unreal.SlateVisibility.COLLAPSED)
        elif cls == "WrapBox":
            w.set_editor_property("inner_slot_padding", unreal.Vector2D(*p["inner_padding"]))
        elif cls == "SizeBox":
            w.set_min_desired_width(p["min_width"])
        elif cls == "ComboBoxString":
            w.set_editor_property("default_options", p["options"])
            w.set_editor_property("selected_option", p["selected"])
            try:                                 # same size as the rest of the panel (UX audit F09)
                font = w.get_editor_property("font")
                font.set_editor_property("size", _spec.TEXT_ROLES["NormalText"][1])
                w.set_editor_property("font", font)
                cs = _lib_get("get_combo_box_style", "ComboBox")
                if cs is not None:
                    w.set_editor_property("widget_style", cs)
            except Exception as e:  # noqa: BLE001 - cosmetic
                unreal.log_warning(f"WebShip panel: combo style not set ({e})")
        elif cls == "EditableTextBox":
            w.set_editor_property("hint_text", unreal.Text(p.get("hint", "")))
            try:                                 # the editor's text input style (the style pass sets it by class too)
                es = _lib_get("get_editable_text_box_style", "NormalEditableTextBox")
                if es is not None:
                    w.set_editor_property("widget_style", es)
            except Exception as e:  # noqa: BLE001 - cosmetic
                unreal.log_warning(f"WebShip panel: text box style not set ({e})")
        elif cls == "WidgetSwitcher":
            w.set_editor_property("active_widget_index", p.get("active_index", 0))
        elif cls == "ScrollBox":
            sb = _lib_get("get_scroll_bar_style", "ScrollBar")
            if sb is not None:
                try:
                    w.set_editor_property("widget_bar_style", sb)
                except Exception as e:  # noqa: BLE001 - cosmetic
                    unreal.log_warning(f"WebShip panel: scroll bar style not set ({e})")
        elif cls == "WebBrowser":
            w.set_editor_property("initial_url", p.get("initial_url", "about:blank"))

    def build(self, spec: _spec.Spec) -> dict:
        for node in spec.nodes:
            w = self._add(node)
            rec = dict(node)
            rec["built_class"] = w.get_class().get_name()
            rec["built_name"] = w.get_name()        # add_source_widget renames on a clash: the lint/test would see it
            self._configure(w, node, rec)
            self.record.append(rec)
        root = unreal.EditorUtilityLibrary.find_source_widget_by_name(self.bp, spec.nodes[0]["name"])
        styled = _style.apply(root)                 # the designer preview shows the editor style too
        if styled:
            restyle(lambda n: unreal.EditorUtilityLibrary.find_source_widget_by_name(self.bp, n))
        return {"asset": spec.asset, "style_library": _style.available(), "styled_by_library": styled,
                "nodes": self.record}


# ============================================================================================ files

def _plugin_dir() -> str:
    return os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))


def _asset_file(folder: str = "", name: str = ASSET_NAME) -> str:
    return os.path.join(_plugin_dir(), "Content", *([folder] if folder else []), f"{name}.uasset")


def asset_file_exists() -> bool:
    return os.path.isfile(_asset_file())


def layout_json_path() -> str:
    return os.path.join(_plugin_dir(), "Content", "UI", _spec.LAYOUT_JSON)


def missing_names(bp) -> list[str]:
    return [n for n in NAMES if unreal.EditorUtilityLibrary.find_source_widget_by_name(bp, n) is None]


def _set_tab_title(bp) -> None:
    """The docked tab shows "WebShip" instead of the asset name "EUW Web Ship" (UX audit F07)."""
    try:
        cdo = unreal.get_default_object(bp.generated_class())
        cdo.set_editor_property("tab_display_name", unreal.Text("WebShip"))
    except Exception as e:  # noqa: BLE001 - cosmetic; older engines may not have the property
        unreal.log_warning(f"WebShip panel: tab title not set ({e})")


def _create(folder: str, name: str, spec: _spec.Spec) -> tuple:
    factory = unreal.EditorUtilityWidgetBlueprintFactory()
    bp = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.EditorUtilityWidgetBlueprint,
                                                                 factory)
    if bp is None:
        raise RuntimeError(f"could not create {folder}/{name}")
    record = _Builder(bp, name).build(spec)
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    return bp, record


def build_library(force: bool = False) -> list[dict]:
    """Create the missing WBP_WS_* User Widgets (with force: recreate them). Returns their recorded trees."""
    eal = unreal.EditorAssetLibrary
    records = []
    for name, spec in _spec.library().items():
        path = f"{UI_DIR}/{name}"
        if os.path.isfile(_asset_file("UI", name)):
            if not force:
                continue
            old = unreal.load_asset(path)
            if old is not None:
                eal.delete_loaded_asset(old)
            if os.path.isfile(_asset_file("UI", name)):
                unreal.log_warning(f"WebShip: {path} is in use by another editor: kept as it is")
                continue
        bp, record = _create(UI_DIR, name, spec)
        eal.save_loaded_asset(bp, False)
        records.append(record)
        unreal.log(f"WebShip: UI library asset built ({path})")
    return records


def _write_layout(records: list[dict]) -> list[str]:
    path = layout_json_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _spec.dump(path, records)
    problems = _lint.lint({"trees": records})
    for p in problems:
        unreal.log_warning(f"WebShip UI lint: {p}")
    unreal.log(f"WebShip: layout recorded ({path}); UI lint {'PASS' if not problems else f'{len(problems)} problems'}")
    return problems


def _unload(asset_path: str) -> bool:
    """Unload the asset's package and collect garbage, so nothing holds the asset when it is deleted. Returns whether it is
    gone from memory. Deleting a LOADED Editor Utility Widget Blueprint asserts in the engine (Blutility's asset-removed
    handler, SharedPointer IsValid; seen in the headless editor, 2026-12-11), which no Python try / except can catch."""
    asset = unreal.find_object(None, f"{asset_path}.{asset_path.rsplit('/', 1)[-1]}")
    if asset is None:
        return True
    try:
        unreal.EditorLoadingAndSavingUtils.unload_packages([asset.get_outermost()])
    except Exception as e:  # noqa: BLE001 - older / different signature: the collection below may still release it
        unreal.log_warning(f"WebShip panel: could not unload {asset_path} ({e})")
    del asset
    unreal.SystemLibrary.collect_garbage()
    return unreal.find_object(None, f"{asset_path}.{asset_path.rsplit('/', 1)[-1]}") is None


def delete_panel() -> bool:
    """Remove the panel asset so build() can create it again. The tab must be closed first (panel.rebuild_panel does).
    Order: unload + garbage collection; then delete_asset on the (now unloaded) asset; if the file is still there, remove
    it on disk and rescan its folder. Returns whether the file is gone."""
    eal = unreal.EditorAssetLibrary
    gone = _unload(ASSET_PATH)
    if not gone:
        unreal.log_warning(f"WebShip panel: {ASSET_PATH} is still loaded after a collection: it is removed on disk")
    if gone and asset_file_exists() and eal.does_asset_exist(ASSET_PATH):    # an unknown asset only logs an Error
        try:
            eal.delete_asset(ASSET_PATH)
        except Exception as e:  # noqa: BLE001
            unreal.log_warning(f"WebShip panel: delete_asset failed ({e})")
    if asset_file_exists():
        try:
            os.remove(_asset_file())
        except OSError as e:
            unreal.log_warning(f"WebShip panel: could not remove {_asset_file()} ({e}); another editor may have it open")
            return False
        try:
            unreal.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous([ASSET_DIR], True)
        except Exception as e:  # noqa: BLE001 - the registry catches up by itself
            unreal.log_warning(f"WebShip panel: registry rescan failed ({e})")
    return not asset_file_exists()


def build(force: bool = False) -> unreal.EditorUtilityWidgetBlueprint:
    """Create the panel asset when it doesn't exist, or with force recreate it (designer changes are lost). Returns it.

    Never rebuilds on its own: an asset that lacks widgets the code uses is kept, with a warning."""
    if not hasattr(unreal, "WebBrowser"):
        raise RuntimeError("the Web Browser plugin isn't loaded (WebShip.uplugin depends on WebBrowserWidget): restart the editor")
    eal = unreal.EditorAssetLibrary
    # The file, not the asset registry: right after start (and in commandlets) the registry may not have scanned
    # the plugin's content yet.
    existing = unreal.load_asset(ASSET_PATH) if asset_file_exists() and not force else None   # force: never load it to delete it
    if existing is not None and not force:
        missing = missing_names(existing)
        if missing:
            unreal.log_warning(
                f"WebShip: the panel asset {ASSET_PATH} lacks {len(missing)} widget(s) the panel code uses: "
                f"{', '.join(missing)}. Those parts of the panel stay empty or inert. To regenerate it, run "
                f"WebShip > Rebuild panel (reset design); that resets any restyling done in the UMG designer.")
        return existing
    if force and asset_file_exists():
        # Another editor sharing the plugin (junction) may have the panel open: its file is then locked and can't
        # be replaced. Keep the old panel rather than failing. (delete_panel: unload, collect, delete; never deletes a
        # loaded asset, which crashes the editor.)
        delete_panel()
        if asset_file_exists():
            unreal.log_warning("WebShip: the panel's file is in use by another editor; close the WebShip panel in "
                               "every open editor (or the editors), then run Rebuild panel again")
            return unreal.load_asset(ASSET_PATH)
    records = build_library(force=False)
    built = {r["asset"] for r in records}
    # library assets that already existed: their spec (what they were generated from), marked as such
    records += [dict(spec.record(), from_spec=True) for name, spec in _spec.library().items() if name not in built]
    bp, record = _create(ASSET_DIR, ASSET_NAME, _spec.panel())
    _set_tab_title(bp)
    eal.save_loaded_asset(bp, False)
    _write_layout([record] + records)
    unreal.log(f"WebShip: panel asset built ({ASSET_PATH}, {LAYOUT_MARK})")
    return bp
