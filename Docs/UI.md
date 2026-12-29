# WebShip UI

How WebShip looks and behaves inside the Unreal Editor: the editor's own design system (icons, theme colours,
toasts), not a private one.

## Style library

WebShip's panels use the Unreal Editor's own look (Starship theme) instead of a private palette. The C++ side is
`UWebShipEditorStyle` (`Plugins/WebShip/Source/WebShipEditor`); the Python side is `webship/style.py`, which adds
fallbacks for when the module is not compiled. Background and caveats: HANDOFF_ARCHIVE.md, "WebShipEditorStyle".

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

## The panel

Verified in the WebShipHost editor right after generation (editor captures stay local under `Docs/ux/shots/after/`, they are
not committed): editor panel greys, one primary button per card, bold 10 pt
section titles, muted details, status colours from the theme. The WebShip toolbar button sits in the toolbar's User section
(after the play controls).


The panel is the Editor Utility Widget `/WebShip/EUW_WebShip` (`Plugins/WebShip/Content/EUW_WebShip.uasset`).

- **Layout:** described as data in `webship/panel_spec.py`.
- **Generation:** `webship/panel_build.py` builds the asset from that description, **once**. After that, the asset
  belongs to the UMG designer.
- **Logic:** `webship/panel.py` fills the panel in and wires its buttons.

### What's in it

| Part | Contents |
| --- | --- |
| Tab bar | Eight tab buttons (`TabStart`, `TabSetup`, `TabWebXR`, `TabQuest`, `TabWeb`, `TabVR`, `TabBake`, `TabGuide`; a wrap row, so they flow onto a second line when the panel is narrow) and the version. The selected tab wears the `PrimaryButton` style, the others `Button`: `panel._show_page` sets it, so it is not in the spec. The tab is remembered for the session. |
| **Start** | Six cards, one per step of the route (`panel_spec.START_STEPS`, `START_BUTTONS`): **Import**, **Area** (`area.py`; the boxes `StMargin`, `StRing`), **Prepare** (`prepare.py`; the combo `StQuality`), **Look**, **Export**, **Headset**. `guided.py` gives every card's text, state and enabled buttons from files only. |
| **Setup** | **Project** card (name, map, whether it is set up for Quest) · **Setup** card (four status rows by purpose, `panel.setup_groups`: WebXR export, Unreal web build, Quest app, Quest headset; **Details**, **Check again**) · footer buttons (**Install missing tools...**, **Set up project for Quest...**, **Open output folder**). |
| **WebXR (three.js)** | The **three.js / WebXR** card: last export, **Export + preview**, **Preview in browser**, **Preview on Quest**, **Web site folder...**. |
| **Quest APK** | The **Meta Quest 3** card: last APK, Build combo, **Build APK**, **Install and launch**, **Check connection**. |
| **Web** | The **Web** card: last build, checks, Build combo, **Build web**, **Play last build**. |
| **VR interaction** | The **Grab and variants** card: the VR status text, **Make grabbable**, **Not grabbable**, **Add variant group**, **Edit variants.json**, **Set up VR**. |
| **Audits & Baking** | Five cards. **Bake lighting** sits second, under Lighting: the combos `BakeRunBackend` (CPU Lightmass / GPU Lightmass) and `BakeRunQuality` (Preview, Medium, High, Production), the note `BakeRunText` (where the bake will run) and **Bake lighting** (`BtnBakeRun`, primary; `panel.bake_run`). CPU builds the lighting in this editor; GPU launches GPU Lightmass in this editor when the session has it (`panel._gpu_subsystem`), else it offers to save, close and reopen the editor with it (`tm-step.ps1 -Step gpuopen`). The choice is written to `intake.json` `lighting.backend` / `bake_quality`. Between the combos and the button, the **GPU Lightmass settings** section (`GpuBox`, title `GpuSection_Bold`, note `GpuText`; `panel_gpu.py` holds its logic, pure Python): one row per `panel_gpu.FIELDS` entry, a 144 px muted label, then a combo (`GpuIrrCache`, `GpuLeakPrevent`, `GpuRayGuiding`: On / Off; `GpuDenoiser`: Intel OIDN / Firefly removal only / None; `GpuCompress`: Auto / On / Off; combos rather than check boxes: the card's existing widget, and Compress has three states) or a 96 px text box (`GpuGiSamples`, `GpuShadowSamples`, `GpuIrrQuality`, `GpuIrrSpacing`, `GpuIrrCorner`, `GpuVlmQuality`, `GpuVlmCell`), and under it `Gpu<name>Note` (SmallText, muted, indented 144 px: what it trades, prefixed "Pinned ..." when the owner set it), 4 px between rows; then **Save settings** (`BtnGpuSave`, `panel.gpu_save`) and **Reset to quality** (`BtnGpuReset`, `panel.gpu_reset`), plain buttons (Bake lighting stays the card's one primary). Filled on bind (`panel._gpu_init`) and when the Quality combo changes (`panel._gpu_watch`, every tick: two combo reads); `GpuBox` is disabled with the reason in `GpuText` when the Lightmass combo says CPU. Added 2026-12-12 under LayoutV6: a panel built before needs Rebuild panel. **Lighting** comes first (`panel_lighting.py` holds its logic, pure Python): the **Sky** combo `LightSky` (Automatic backdrop (<the preset the last run matched>), Engine sky, the lighting presets by their menu names, Twinmotion HDRI, Poly Haven..., Custom .hdr...), the **Backdrop** combo `LightBackdrop` (Auto (<what it gives>),
Ground-projected, Plain dome: `backdrop_mode`; added 2026-12-12, a panel built before needs Rebuild panel), the **Sun** combo `LightSun` (Twinmotion date and site, Aligned to the HDRI sun, Default, Hand-set (keep)), the boxes `LightExposure` (EV) and `LightRotation` (degrees, blank = automatic), the **Current** row `LightCurrentValue` (what the last setup used: sky, sun source, exposure, the turn applied) and **Apply lighting** (`BtnLightApply`, primary; `panel.light_apply`). The combos are filled from `intake.json` when the tab binds and after Apply (`panel._light_init`), never on the per-tick refresh. Then **Bake audit** (last audit, the three buttons) · **Last bake** (summary, then key/value rows `BakeLightmassValue`, `BakeMapsValue`, `BakeBuiltValue`, `BakeUvValue`, `BakeOracleValue`) · **Test bake and lightmap quality** (test bake, `BakeGateValue`, quality). The facts come from `panel.collect_bake`. |
| **Guide** | The user guide (a `WebBrowser`, last child of the `Pages` switcher). |
| Under every tab | The status line (`StatusText`), outside the switcher. |

Each tab is a `ScrollBox` (`<Name>Scroll`) holding a `VerticalBox` (`<Name>Page`); `panel_spec.TABS` lists tab button
and page in order, and page *i* of `Pages` belongs to tab *i*.

### The widget library

`/WebShip/UI/` holds five User Widgets. They are generated together with the panel when they are missing.

| Asset | What it is |
| --- | --- |
| `WBP_WS_Card` | A `*_Card` border with 12 px padding. Inside: a vertical box, a bold title `Title_Bold` and a `Content` named slot. |
| `WBP_WS_SectionHeader` | A bold title and an optional muted detail. |
| `WBP_WS_StatusRow` | A dot, a name (144 px column) and a muted detail. The panel code colours the dot by state. |
| `WBP_WS_KeyValue` | A muted label (144 px column) and a value. |
| `WBP_WS_ButtonRow` | A wrap box with 8 px gaps, holding an example primary button and an example default button. |

**The panel is not made of these widgets.** It is built from the same primitives, with the same spacing, by the
same functions in `panel_spec.py`. Two reasons:

- Python can't put content into a User Widget's named slot. `AddSourceWidget` only accepts a panel widget as the
  parent, and `SetContentForSlot` isn't exposed to scripts.
- The panel code finds its widgets by name in the panel's own tree. It can't see inside a User Widget.

Use the library when you edit by hand in the designer: drag a `WBP_WS_Card` in and fill its **Content** slot.

### Naming: the widgets the code uses, and style suffixes

The code uses the widgets listed in `panel_build.NAMES`: buttons such as `BtnThreeExport`, texts such as
`ThreeText` and `Detail0`, and the layout mark `LayoutV5`.

- **Keep these names** when you restyle, or that part of the panel stops updating.
- Their look (role) is set again every time the panel opens. To change it, change the widget's role in
  `panel_spec.py`.

Every other widget carries a **style suffix** (the table in "Name suffixes `ApplyEditorStyle` understands" above).
The editor style pass reads the suffix every time the panel opens, so you can restyle these widgets freely. Widgets
with no suffix get the editor's default style for their class.

### The 8 px grid and the type scale

**Spacing:**

| Where | Size |
| --- | --- |
| Around the page | 16 px |
| Inside a card | 12 px |
| Between cards | 8 px |
| Between buttons | 8 px |
| Between text rows | 4 px |

Every padding is a multiple of 4.

**Text** (four sizes only):

| Use | Style |
| --- | --- |
| Card titles | NormalText bold, 10 |
| Project name | HeadingExtraSmall, 15 |
| Body | NormalText, 10 |
| Details, the version | SmallText, 8 |

Write titles in sentence case, with single spaces.

**Buttons:** one primary button per card, for the card's main action: **Export + preview**, **Run bake audit**,
**Build APK**, **Build web**. Each one has an editor icon (Export, Audit, Package). All other buttons use the
default style.

**Colours:** only editor style colour names (EStyleColor):

| Meaning | Colour |
| --- | --- |
| OK | AccentGreen |
| Warning | AccentYellow |
| Blocks a build | AccentRed |
| Unknown, secondary text | Foreground at 60 % |

The panel picks each colour up from the current theme (**Editor Preferences ▸ Appearance**) every time it opens, so
it follows a theme change.

If the style library isn't loaded (for example, its module isn't built), the panel uses the colours of the default
dark theme. Buttons then keep UMG's editor default, and the primary buttons show no icon.

### Restyling in the designer

1. Open `/WebShip/EUW_WebShip` in the UMG designer: double-click it in the Content Browser (Plugins ▸ WebShip
   Content).
2. Change layout, padding and styles.
3. Save. Your changes stay: WebShip never rebuilds the panel by itself.

### When the panel is out of date: Rebuild panel

When a WebShip update adds widgets that the code needs, the Output Log names the missing ones:

`WebShip: the panel asset ... lacks N widget(s) ...`

Those parts of the panel stay empty until you rebuild it.

**WebShip ▸ Rebuild panel (reset design)** (`panel.rebuild_panel`):

- regenerates the panel from `panel_spec.py`;
- **throws away your designer changes**, so it asks first;
- keeps the widget library and only creates the library widgets that are missing.

In Python: `panel_build.build(force=True)`. This is the only way the panel gets rebuilt.

**LayoutV3 to LayoutV4 (the tab split), LayoutV4 to LayoutV5 (the Lighting card), LayoutV5 to LayoutV6 (the Bake lighting card) and LayoutV6 to LayoutV7 (the Start tab) need this rebuild, and so do rows added within LayoutV6 (`LightBackdrop`, the `Gpu*` GPU Lightmass settings): the log names them as missing until then.** The layout mark
is only checked by name: an asset without `LayoutV7` (and without the `Light*` widgets) is kept and logs the missing
widgets, it is not rebuilt. The committed `EUW_WebShip.uasset` is already LayoutV7; an editor with an older copy runs
**Rebuild panel**.

### The Lighting card

A front for the intake `"lighting"` keys the lighting step already reads; it adds no precedence of its own.
`panel_lighting.plan()` turns the two combos and two boxes into the new `"lighting"` dict (writing or removing keys),
asks `sun.resolve` what the rules make of it and refuses only an impossible combination, with the reason (the Twinmotion
HDRI with none extracted; the date's sun with no date and site, which the combo does not offer; the HDRI's sun on the
engine sky). The sun combo is the explicit intake key `"lighting"."sun"` (`"twinmotion"` | `"hdri"` | `"default"`),
which `sun.resolve` honours right after a hand-set `sun_rotation` and before the hand-edited pitch / yaw, the Twinmotion
sky's matching and the preset rule; absent, the old precedence holds. A custom file's sun is found by
`hdri.ensure_sidecar` (Tools/hdri_sun.py's analysis) when it has no `<file>.json` yet. **Automatic backdrop** is the
default (`backdrop.wanted`: no sky chosen and no `"sky": "engine"`); the combo labels it with the preset the last run
matched (`"hdri_auto"`), and the sun check sees it as an image (`backdrop.sun_lighting`), so **Aligned to the HDRI sun**
works with it. **Engine sky** writes `"sky": "engine"` (else the backdrop would come back) and takes an earlier HDRI off
the map: `lighting.setup` calls `hdri.remove` (deletes `WS_HDRISky`, the sky light captures the scene again, the engine
sky sphere comes back) whenever no HDRI applies. The layout did not change for it (the combo is filled at bind time):
still LayoutV6.
`lighting_presets.apply_lighting()` then saves it and runs `lighting.setup` (the path `apply_preset` uses too: one undo
step, map saved). Tests: `Tests/test_panel_lighting.py` (choices to keys and back).

| Sky | Keys written |
| --- | --- |
| Automatic backdrop (...) | no `hdri`, no `sky`; the other skies' keys removed (a hand-set `backdrop` record stays); exposure in `hdri_exposure` (blank box = the matched preset's) |
| Engine sky | `sky: engine`, no `hdri`; its own sky keys removed; exposure in `exposure_bias` |
| a preset | the preset's keys + `preset` (same as the menu entry) |
| Twinmotion HDRI | `tm_hdri.lighting_for`: `hdri`, `hdri_source` `twinmotion`, its angle and exposure (a hand-tuned value stays); `hdri_sun_matching` true for Aligned, false otherwise |
| Custom .hdr | `hdri` = the file (an earlier `hdri_polyhaven` removed) |
| Poly Haven... / Poly Haven: <name> (2k) | `hdri` = the downloaded file (`WebShip/hdri/<id>_<res>.hdr`, project-relative) + `hdri_polyhaven` (`id`, `name`, `res`, `sky_only`, `url`, `hdri`): the gallery (`polyhaven_gallery.py`, shown in `GuideBrowser`) picks and downloads, `panel._polyhaven_tick` applies |

| Backdrop | Key written |
| --- | --- |
| Auto (ground-projected / plain dome / no HDRI) | no `backdrop_mode` (`backdrop.decide`: a photo ground projected, a sky-only image, a preset and the Twinmotion sky plain, the automatic backdrop projected) |
| Ground-projected | `backdrop_mode: on` |
| Plain dome | `backdrop_mode: off` |

Any choice but Engine sky removes `sky`. The Current row adds, for a ground-projected sky (`"backdrop_applied"`, the
automatic backdrop before that key existed), the projection height above the ground and the radius (`"backdrop"`).

| Sun | Key written | `sun_source` it gives |
| --- | --- | --- |
| Twinmotion date and site | `sun: twinmotion` | `twinmotion` (the sky turns to it through the sun-alignment turn) |
| Aligned to the HDRI sun | `sun: hdri` | `preset`, `twinmotion_hdri`, or `hdri` for a custom file |
| Default | `sun: default` | `default`, even with a site |
| Hand-set (keep) | none (a hand-set `sun_rotation` stays) | `user` |

`Tools/editor/ws_panel_lighting_check.py` proves the real Apply on a throwaway map (Day + Aligned, then Engine sky +
Default; `WS_PANEL_LIGHTING PASS`).

A key the combos cannot express (a hand-set `sun_rotation`, `sun_pitch` or `sun_yaw`) shows as **Hand-set (keep)** and
is left alone until another sun is chosen. Leaving a preset takes its own keys with it, but only those still at the
preset's value. An exposure box left as it was filled lets the new sky bring its own exposure; an edited one wins. The
custom file comes from the Windows Open dialog (`panel_lighting.pick_file`, ctypes: the engine's Python has no file
dialog).

## Headset menu

The variant menu in the Quest build (`Plugins/WebShipXR`) is a UMG widget, not meshes and 3D text: `UWebShipMenuWidget`
shows a rounded panel (Panel colour, 92 % opaque, 8 px corners), a title, and per variant group a muted label with a
wrapping row of option buttons. Buttons are Header grey, Hover when the ray is on them, Primary blue while pressed;
the **chosen** option is Primary blue with white text (the three.js menu in the browser and headset uses the same
blue, so a chosen option reads the same everywhere). The pointer ray turns AccentGreen over a menu button or a valid
teleport spot and AccentRed over an invalid one.

The widget builds its tree in code (`Build`), so no asset is needed; subclass it in a Blueprint to change sizes or
text, or rebuild the tree. A `UWidgetComponent` shows it in world space (1 UMG px = 0.5 mm, 50 cm in front of the
viewer) and a `UWidgetInteractionComponent` turns the pointer ray into hover and clicks.

**Palette sharing rule.** The editor reads its colours live from the theme (`WebShipEditorStyle`); the runtime module
has no editor theme, so `FWebShipPalette` (`WebShipMenuWidget.h`) holds a copy of the Starship values. They must match
this table; `Tests/test_xr_palette.py` parses both and fails on a difference. Change a value in both places.

| Name | sRGB | Used for |
|---|---|---|
| `Background` | `#151515` | reserved (darkest surface) |
| `Panel` | `#242424` | menu panel |
| `Header` | `#2F2F2F` | option button |
| `Foreground` | `#C0C0C0` | text, group label (60 %) |
| `ForegroundHover` | `#FFFFFF` | text on a chosen or hovered option |
| `Primary` | `#0070E0` | chosen option, pressed |
| `AccentBlue` | `#26BBFF` | reserved |
| `AccentGreen` | `#8BC24A` | ray on a menu button / valid teleport |
| `AccentYellow` | `#FFDC1A` | reserved |
| `AccentRed` | `#FF4040` | ray on an invalid teleport |
| `Hover` | `#575757` | hovered option button |

## Style lint

`webship/ui_lint.py` checks a widget tree without Unreal. It fails on any of these:

- a colour that isn't an editor colour name (an opacity is allowed only as `@60`);
- a text role other than SmallText, NormalText, NormalBold, ButtonText or HeadingExtraSmall;
- a font size other than 8, 10 or 15;
- an unknown button style or border role;
- a suffix that doesn't match the widget's role or colour;
- a padding or gap that isn't a multiple of 4;
- a duplicate name;
- a double space in a text.

Each build writes what it built to `Plugins/WebShip/Content/UI/EUW_WebShip.layout.json` and lints it. Problems
appear in the Output Log as `WebShip UI lint: ...`.

```
python Tests/test_ui_lint.py                    # the lint on the recorded fixture, and on a deliberately wrong tree
python -m webship.ui_lint <layout.json>         # from Plugins/WebShip/Content/Python
```

To check the asset itself in Unreal, run the headless test `Tests/test_m5_panel.py`. To regenerate the panel first,
set `WEBSHIP_TEST_REBUILD=1`.

## Button test

`Tools\test-ui.ps1 -Project <uproject>` clicks every button of the panel (every `panel.ACTIONS` entry: 22 action
buttons and the 7 tabs) in a real editor and checks that each click has its effect. Close the project's editor first;
an editor window opens and quits by itself (about 15 s here, editor start included). The script prints one line,
`WS_UI_CLICK PASS 29 buttons (7 of them tabs; 4 rounds, 116 clicks, rebinds 0)` or `WS_UI_CLICK FAIL <round>:
<buttons>`, and exits 1 unless that line says PASS **and** `Saved\WebShip\reports\ui_click_test.json` exists with
`"result": "PASS"`. For each click the report holds the page, the geometry, whether the delegate said it was bound,
and what the hit test found at the button's centre.

**What it proves.** The clicks go through Slate's real input path: `unreal.WebShipUiTestLibrary.click_widget` (C++,
`WebShipUiTestLibrary.h`) sends a mouse move, down and up through `FSlateApplication` at the button's centre, so
the window lookup, the hit-test grid, every widget above the button and the button's hover and capture rules all
apply. The OS cursor does not move. Every action is replaced by a recording stub first, so nothing real runs (no
dialogs, consoles or builds), and every button is forced on. The tabs are not stubbed: they run the real
`panel._show_page`, and a tab click passes when the page switcher shows its page. A button on a hidden page has no
geometry, so each action button is clicked on its own page (found from `panel_spec.panel()`), after the real
`_show_page` switched to it. The test passes on the effect, never on the click function's return value. It clicks
everything four times: right after binding, after a garbage collection, after the tab is closed and reopened (the
panel's own tick binds the new instance), and after a second garbage collection. Each collection is synchronous
(`obj gc`) and checked twice: a canary object must be gone, and `panel._bindings_lost()` must be empty right
after it, before any tick could let the panel bind again. The panel's repair counter `_S["rebinds"]` must still be 0
at the end, so a pass never comes from the repair path. When the run ends every patch is undone and the panel is
bound to the real actions again (`WS_UI_CLICK_KEEP_OPEN=1` leaves the editor open with a working panel).

**The bug it found.** A button's click stopped working at the editor's first garbage collection, about a minute after
the panel opened. No log line, no error. The owner saw it with **Preview in browser**. `on_clicked.add_callable` binds
the delegate to a proxy object, and only a live Python wrapper of the button keeps that proxy alive (the delegate holds
it weakly). `panel._bind` dropped the wrappers, so the next collection destroyed every proxy, while
`on_clicked.is_bound()` still returned True. Measured with the wrappers dropped: 28 of 28 clicks worked, then 0 of 28
after a collection, the tabs included. `_bind` now keeps every button wrapper and its callable in `_S["bound"]`, and
the panel's tick checks them with `contains_callable` every second and binds again if one is lost (counted in
`_S["rebinds"]`).

**What it can't prove.** It doesn't run the real actions (the menu functions have their own tests and logs). It
can't drag the tab to dock it: that needs mouse drags across windows. Closing and reopening the tab is the nearest
step it can take. It can't test an editor that is already open. It needs a GUI editor: with `-NullRHI` nothing is laid
out, and the test fails on "never laid out", geometry (0, 0, 0, 0). A tab hidden behind another tab has no geometry
either. The enable rules (Preview needs `WebShip/three/collision.glb`) are checked without Unreal:
`python Tests/test_panel_enable.py`.
