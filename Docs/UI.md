# WebShip UI

How WebShip looks and behaves inside the Unreal Editor: the editor's own design system (icons, theme colours,
toasts), not a private one.

## Style library

WebShip's panels use the Unreal Editor's own look (Starship theme) instead of a private palette. The C++ side is
`UWebShipEditorStyle` (`Plugins/WebShip/Source/WebShipEditor`); the Python side is `webship/style.py`, which adds
fallbacks for when the module is not compiled. Background and caveats: HANDOFF.md, "WebShipEditorStyle".

Python names are the snake_case of the C++ ones (`unreal.WebShipEditorStyle.get_color`).

| Function | Returns | Notes |
|---|---|---|
| `GetColor(Name)` | `LinearColor` | `Name` is an `EStyleColor` enumerator: Panel, Recessed, Header, Background, Title, Input, InputOutline, Dropdown, DropdownOutline, Hover, Hover2, Select, SelectInactive, SelectHover, Foreground, ForegroundHover, ForegroundHeader, ForegroundInverted, Primary, PrimaryHover, PrimaryPress, Secondary, Accent*, Warning, Error, Success, Notifications, White, Black. Unknown: warning once, Foreground. |
| `GetSlateColor(Name)` | `SlateColor` | Follows the theme (an `EStyleColor` reference). |
| `GetColorHex(Name)` | `str` | sRGB `#rrggbb`. |
| `GetBrush(Name)` / `HasBrush(Name)` | `SlateBrush` / `bool` | `Brushes.Panel`, `Icons.Audit`, ... |
| `GetFont(Name)` | `SlateFontInfo` | `NormalFont`, `SmallFont`, `NormalFontBold`. |
| `GetTextStyle(Name)` | `TextBlockStyle` | `NormalText`, `SmallText`, `ButtonText`, ...; a font name (`HeadingExtraSmall` 15, `HeadingSmall` 21, `HeadingMedium` 33, `NormalFontBold`, ...) gives NormalText with that font. |
| `GetButtonStyle(Name)` | `ButtonStyle` | `Button`, `PrimaryButton`, `SecondaryButton`, `SimpleButton`. |
| `GetComboBoxStyle` / `GetEditableTextBoxStyle` / `GetCheckBoxStyle` / `GetProgressBarStyle` / `GetScrollBarStyle` | the matching style struct | Default names `ComboBox`, `NormalEditableTextBox`, `Checkbox`, `ProgressBar`, `ScrollBar`. |
| `ApplyEditorStyle(Root)` | `int` | Styles a widget tree by class and name suffix; returns the number of widgets styled; idempotent. |
| `Notify(Text, State, Seconds=4)` | none | Corner toast; `State` is `WebShipNotify` Info / Success / Warning / Error. |

### Name suffixes `ApplyEditorStyle` understands

| Widget | Suffix | Result |
|---|---|---|
| Button | none / `_Primary` / `_Secondary` / `_Simple` | Button / PrimaryButton / SecondaryButton / SimpleButton |
| Text Block | none / `_Small` / `_Heading` / `_Bold` / `_Muted` | NormalText (10) / SmallText (8) / HeadingExtraSmall (BoldCondensed 15) / NormalFontBold (10, card and section titles) / NormalText with Foreground at 60% alpha |
| Border | `_Card` / `_Recessed` / `_Header` / `_Background` | brush colour Panel / Recessed / Header / Background |
| Combo box, text box, check box, progress bar, scroll box | none | the matching editor style |

### Python

```python
from webship import style
style.available()                 # the C++ module is loaded
style.color("Panel")              # LinearColor; dark-theme table when the module is absent
style.notify("Baked 3 maps", "success")
style.apply(root_widget)          # 0 without the module
```

### In commandlets

Under `-run=pythonscript` / `-nullrhi` the editor style set is registered too (probed: colours, `Brushes.*`, `Icons.*`,
fonts and the widget styles all resolve), so a generated asset gets the right look headless. The Heading names are fonts
(BoldCondensed 15 / 21 / 33), not text styles; `GetTextStyle` derives them from NormalText.

## Menu and dialogs

**Icons.** Every entry of the WebShip menu has an icon from the editor's style set (`EntryName -> icon` in
`menu.py` `ICONS`; `entry.set_icon("EditorStyle", "<name>")`). Only names that exist in the engine source are allowed
(`StarshipStyle.cpp`, and its parent `StarshipCoreStyle.cpp`); `Tests/test_menu_style.py` holds the allowlist and fails
on any other name. A **WebShip** button in the Level Editor toolbar (`LevelEditor.LevelEditorToolBar.User`) opens the
panel; if the toolbar isn't there, only a line is logged.

**Toasts vs modal dialogs.** `menu._say(kind, title, text, modal=False)`:

| Kind | Shown as | For |
| --- | --- | --- |
| `info`, `success` | toast, 4 s or longer for long text | a result, "nothing to do" |
| `warning` | toast, 8 s or longer | a missing precondition ("select objects first", "no APK yet") |
| `error` | **modal dialog** | an action failed; also `doctor` when a check FAILs |
| any, `modal=True` | modal dialog | a result you must read and act on: the test-bake command, "restart the editor", a site that can't be published |

Questions (`_ask`) are always modal. Toast text is cut at about 400 characters; the full text is always in the Output
Log. Titles: call sites pass the bare topic ("Bake audit"); `_title()` adds "WebShip: " once.

**Progress.** `menu._progress(label, steps)` wraps an action that blocks the editor in a `ScopedSlowTask`: bake audit,
apply bake audit advice, lighting presets, remove Twinmotion lighting, bake lighting now, set up for Quest, set up VR,
prepare web site folder, check setup (doctor). None can be cancelled: they change the map or the project in one call,
so stopping halfway would leave it half done.

**Guide page.** `guide_html.css()` fills the page CSS with the theme colours from `webship/style.py` (Background, Panel,
Header, Foreground, AccentBlue for links, Input for code); without the C++ module the engine's Dark defaults
(`StyleColors.cpp`) are used. Fonts: Roboto, Normal = 10 pt, headings 21 / 15 / 12 pt (Starship heading sizes).
