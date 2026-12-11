# WebShip editor UI: the style API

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

## Name suffixes `ApplyEditorStyle` understands

| Widget | Suffix | Result |
|---|---|---|
| Button | none / `_Primary` / `_Secondary` / `_Simple` | Button / PrimaryButton / SecondaryButton / SimpleButton |
| Text Block | none / `_Small` / `_Heading` / `_Bold` / `_Muted` | NormalText (10) / SmallText (8) / HeadingExtraSmall (BoldCondensed 15) / NormalFontBold (10, card and section titles) / NormalText with Foreground at 60% alpha |
| Border | `_Card` / `_Recessed` / `_Header` / `_Background` | brush colour Panel / Recessed / Header / Background |
| Combo box, text box, check box, progress bar, scroll box | none | the matching editor style |

## Python

```python
from webship import style
style.available()                 # the C++ module is loaded
style.color("Panel")              # LinearColor; dark-theme table when the module is absent
style.notify("Baked 3 maps", "success")
style.apply(root_widget)          # 0 without the module
```

## In commandlets

Under `-run=pythonscript` / `-nullrhi` the editor style set is registered too (probed: colours, `Brushes.*`, `Icons.*`,
fonts and the widget styles all resolve), so a generated asset gets the right look headless. The Heading names are fonts
(BoldCondensed 15 / 21 / 33), not text styles; `GetTextStyle` derives them from NormalText.
