"""The Unreal Editor's own look for WebShip's UI: a thin wrapper over the C++ module's WebShipEditorStyle.

The C++ side (Source/WebShipEditor, UWebShipEditorStyle) reads the live Starship theme (FAppStyle, EStyleColor). This
file only adds what Python needs around it: a presence check, and fallbacks for the case where the module is not
there (a project that has not compiled the plugin yet, a stale Binaries/): colours come from a table of the dark
theme's defaults, notifications fall back to a modal message box, apply() reports 0 widgets styled.

Nothing here raises for a missing module; callers need no try / except.
"""

import unreal

# EStyleColor name -> sRGB hex of the Starship DARK theme default (USlateThemeManager::InitializeDefaults in
# Engine/Source/Runtime/SlateCore/Private/Styling/StyleColors.cpp, UE 5.9). Fallback only: with the module present
# the colour is read live and follows the user's chosen theme.
_FALLBACK_HEX = {
    "Black": "#000000",           # InitializeDefaults
    "Background": "#151515",
    "Title": "#151515",
    "WindowBorder": "#0F0F0F",
    "Foldout": "#0F0F0F",
    "Input": "#0F0F0F",
    "InputOutline": "#383838",
    "Recessed": "#1A1A1A",
    "Panel": "#242424",
    "Header": "#2F2F2F",
    "Dropdown": "#383838",
    "DropdownOutline": "#4C4C4C",
    "Hover": "#575757",
    "Hover2": "#808080",
    "White": "#FFFFFF",
    "Highlight": "#0070E0",
    "Primary": "#0070E0",
    "PrimaryHover": "#0E86FF",
    "PrimaryPress": "#0050A0",
    "Secondary": "#383838",
    "Foreground": "#C0C0C0",
    "ForegroundHover": "#FFFFFF",
    "ForegroundInverted": "#0F0F0F",  # defaults to Input
    "ForegroundHeader": "#C8C8C8",
    "Select": "#0070E0",              # defaults to Primary
    "SelectInactive": "#40576F",
    "SelectParent": "#2C323A",
    "SelectHover": "#242424",         # defaults to Panel
    "Notifications": "#464B50",
    "AccentBlue": "#26BBFF",
    "AccentPurple": "#A139BF",
    "AccentPink": "#FF729C",
    "AccentRed": "#FF4040",
    "AccentOrange": "#FE9B07",
    "AccentYellow": "#FFDC1A",
    "AccentGreen": "#8BC24A",
    "AccentBrown": "#804D39",
    "AccentBlack": "#242424",
    "AccentGray": "#808080",
    "AccentWhite": "#FFFFFF",
    "AccentFolder": "#B68F55",
    "Warning": "#FFB800",
    "Error": "#EF3535",
    "Success": "#1FE44B",
}

_MODULE = "WebShipEditorStyle"
_STATES = ("info", "success", "warning", "error")


def available():
    """True when the C++ module is loaded (unreal.WebShipEditorStyle exists)."""
    return hasattr(unreal, _MODULE)


def _srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def fallback_hex(name):
    """The dark-theme hex for an EStyleColor name; unknown names give Foreground's (like the C++ side)."""
    return _FALLBACK_HEX.get(name, _FALLBACK_HEX["Foreground"])


def color(name):
    """unreal.LinearColor for an EStyleColor name (Panel, Recessed, Primary, AccentBlue, ...)."""
    if available():
        return getattr(unreal, _MODULE).get_color(name)
    h = fallback_hex(name).lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return unreal.LinearColor(_srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b), 1.0)


def color_hex(name):
    """The colour as sRGB '#rrggbb' (lower case from the module, upper case from the fallback table)."""
    if available():
        return getattr(unreal, _MODULE).get_color_hex(name)
    return fallback_hex(name)


def notify(text, state="info", seconds=4.0):
    """The editor's corner toast; without the module, a modal message box (which blocks until dismissed).

    state is "info" / "success" / "warning" / "error" (case-insensitive)."""
    key = str(state).lower()
    if key not in _STATES:
        key = "info"
    if available():
        enum = unreal.WebShipNotify
        getattr(unreal, _MODULE).notify(text, getattr(enum, key.upper()), float(seconds))
        return
    unreal.EditorDialog.show_message(unreal.Text("WebShip"), unreal.Text(str(text)), unreal.AppMsgType.OK)


def apply(root):
    """Style a widget tree like the editor (see WebShipEditorStyle.h for the class / name-suffix rules). Returns the
    number of widgets styled; 0 without the module (the widgets keep UMG's own look)."""
    if available():
        return int(getattr(unreal, _MODULE).apply_editor_style(root))
    return 0
