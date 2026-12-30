# WebShip user guide

WebShip turns one Unreal Engine 5.9 project into:

- a **Meta Quest 3 VR app** (an APK installed on the headset): walk around with teleport, use controllers or bare
  hands, pick up small objects, and switch materials from a menu;
- a **web version** (WebGPU, desktop Chrome/Edge), with no VR;
- a **three.js / WebXR version**: one web page that runs on the desktop **and** in the Quest Browser (VR, hands,
  grab, variants), with no APK and no install. It's the first section of the menu and of the panel.

The two builds use the same project and the same map. The VR settings only apply to the Quest build, so the web
version stays as it is.

Everything is in the **WebShip** menu of the editor's menu bar, and in the **WebShip panel** (**WebShip ▸ Open
WebShip panel**), a tab you can dock anywhere. Builds run in a separate window, so you can keep working in the editor.

The menu sections are **three.js / WebXR**, **Light baking**, **Grab and variants**, **Setup**, **Meta Quest 3**, **Web**
and **Help**; each entry has an editor icon, and a **WebShip** button in the Level Editor toolbar opens the panel.
Short results (done, nothing to do, a warning) appear as a **toast** in the corner and fade; errors, and results you
have to act on (a command to paste, a restart), stay as a dialog. Actions that take a while show a progress bar.

Starting from **Twinmotion**? See chapter 6: WebShip makes the Unreal project for you.

## The WebShip panel

The panel uses the editor's own look: the same colours, fonts and buttons, and it follows the editor theme. The main
action of each card is the blue button.

The panel has one tab per job. Pick a tab at the top (the tabs wrap onto a second line when the panel is narrow; the
selected tab is the blue one, and the panel remembers it until you close the editor). The status line at the bottom
stays under every tab: it says when a build is running and when it's done.

- **Setup:** the project's name and game default map, and whether it is set up for Quest. Then one line each for the
  WebXR export, the Unreal web build, the Quest app and the headset: green is ready, yellow is a warning, red blocks a
  build, grey is optional and not set up.
  **Details** shows every check; **Check again** reruns them. The headset line updates by itself every 10 seconds.
  Buttons: **Install missing tools...** (what the WebXR export lacks on this PC), **Set up project for Quest...** and
  **Open output folder**.
- **WebXR (three.js):** the last export (scene size, date, map, variant groups, grabbable patterns). Buttons:
  **Export + preview**, **Preview in browser**, **Preview on Quest**, **Web site folder...**.
- **Quest APK:** the last APK. Pick Development or Shipping, then **Build APK**, **Install and launch** or **Check
  connection**.
- **Web:** the last web build (download size, checks). Pick Development or Shipping, then **Build web** or **Play last
  build**.
- **VR interaction:** whether the APK has the current grab and variants. Working on the editor selection: **Make
  grabbable**, **Not grabbable**, **Add variant group**, **Edit variants.json** (the same file for three.js and the
  Quest APK), and **Set up VR** for the APK. See the next section.
- **Audits & Baking:** the light baking, in five cards. **Bake lighting** (second): choose **Auto (GPU first)** (the
  default), **CPU Lightmass** or **GPU Lightmass** and the quality, then **Bake lighting** bakes the open map in this
  editor with its progress shown. Auto uses GPU Lightmass when this PC can and the open map fits the card, and CPU
  Lightmass otherwise; the line above the button says which and why. GPU Lightmass needs an editor opened with it: when
  this one was not, the button offers to save, close and reopen the editor with GPU Lightmass (WebShip prepares its fixed
  copy of the plugin first, about 2 minutes once; with Auto, **No** bakes on CPU here instead); press Bake lighting again
  when it is back. Save the map after a GPU bake. Its **GPU Lightmass settings** section shows and pins the GPU
  samples, irradiance cache, denoiser, volumetric lightmap and compression (see "GPU Lightmass settings" below). The choice is kept in `intake.json` `lighting.backend` (absent for
  Auto) and `bake_quality`, which `tm-step.ps1 -Step bake` uses too. **Lighting** (first): choose the **Sky** (**Automatic backdrop**, the
  default when the scene brings no sky: a ground-projected HDRI matched to the sun and centred on the building, its label
  naming the preset the last run picked; Engine sky, a lighting
  preset, the Twinmotion scene's own HDRI when it had one, **Poly Haven...** (below) or a **Custom .hdr...** file), the
  **Backdrop** (**Auto**, its label saying what it gives the chosen sky; **Ground-projected**; **Plain dome**: see below),
  the **Sun** (Twinmotion date
  and site, aligned to the HDRI's sun, default; **Hand-set (keep)** appears when you set a sun by hand in `intake.json`),
  the **Exposure** in EV and the **Sky rotation** in degrees (blank = automatic), then **Apply lighting**: the lighting
  setup runs again on the open map (one undo step, map saved) and **Current** shows what it used. Every sky takes every
  sun it can have (the date's sun is offered only when the scene has a date and site); **Engine sky** also takes an
  earlier HDRI (or the automatic backdrop) off the map and stays chosen. **Current** shows, for the automatic backdrop,
  the preset it matched and the projection (height above the ground, radius). Only an impossible choice is refused, with the reason. The chosen sky shows on the map
  in a baked interior and in a dynamic exterior alike (an exterior needs no bake for it; Lightmass Portals stay baked-only).
  Bake afterwards when the map is baked.
  **A Poly Haven HDRI:** choose **Sky ▸ Poly Haven...** and press **Apply lighting**. The panel's Guide tab turns into a
  gallery of Poly Haven's HDRIs (all CC0): thumbnails, a search box (name, tag, author), a category filter and the
  **Resolution** (1k, **2k** by default, 4k; a larger file is a sharper sky and a slower import). Click one: WebShip
  downloads the `.hdr` into `<Project>\WebShip\hdri\`, checks it against the size and checksum Poly Haven lists, finds its
  sun, adds its photographer to the viewer's Credits page (`WebShip\credits.json`), then applies it with the card's
  sun, exposure, rotation and backdrop, and the panel returns to this tab. The Sky combo then shows
  **Poly Haven: <name> (2k)**. A file already downloaded is not downloaded again. Without a network: one message, nothing
  changed (the list is kept for 12 hours in `<Project>\Saved\WebShip\`, so a list seen once still browses offline; a
  new file still needs the network). The gallery opens in your web browser when the panel is closed. Images marked
  **sky only** have no ground (the bundled presets are such skies).
  **The backdrop** is the sky ground-projected around the building: the lower half of the image becomes a ground
  under it, seen in perspective from where people stand, instead of a picture at infinity. **Auto** (the default) does it
  for an image with a real ground (a Poly Haven photograph, a custom file) and not for a sky-only one (Poly Haven's pure
  skies, a file name with `puresky`, the presets) nor for the Twinmotion sky; the automatic backdrop stays projected,
  as before. **Ground-projected** forces it (a sky-only image then gets WebShip's synthetic ground, as the automatic
  backdrop has); **Plain dome** never. The centre, radius and projection height are found the same way for every sky
  (the automatic backdrop, below) and kept in `intake.json` `"lighting"` `"backdrop"`, where you can edit them. The
  web viewer shows the same projection (Docs/THREE_VIEWER.md, `?backdrop=0` to compare). A panel built before this
  version has no Backdrop row: **WebShip ▸ Rebuild panel (reset design)** adds it (it resets designer changes to the panel); until
  then `intake.json` `"lighting": {"backdrop_mode": "auto" | "on" | "off"}` does the same. **Bake audit:** the last audit; buttons **Run bake audit**,
  **Apply fixes**, **Open reports**. **Last bake:** the result, then one row each for the Lightmass time, the lightmaps,
  the size of the BuiltData asset, the UV overlap and the overlap warnings the engine gave that the audit did not
  handle (the oracle). **Test bake and lightmap quality:** the last test bake, the measured gate's verdict
  (PASS or FAIL; "none yet" until you turn the gate on) and the lightmap quality summary.
- **Guide:** this guide.

A grayed-out button tells you why when you hover it (for example "No Shipping APK yet").

You can restyle the panel in the UMG designer: [UI.md](UI.md). WebShip never resets your changes by itself.

When a WebShip update needs widgets your panel doesn't have, the Output Log says which ones. To get them, use
**WebShip ▸ Rebuild panel (reset design)**. It resets your designer changes, so it asks first. The update that split
the panel into tabs is one of these: a panel from before it keeps its old single page (the Output Log
names the missing tab buttons) until you rebuild it.

## three.js / WebXR: web + Quest Browser from one export

**Step by step, from the map to the headset or a public link: [UE_TO_WEBXR.md](UE_TO_WEBXR.md).**

The quickest way to show a scene: a web page that runs in a desktop browser **and** in VR in the Quest Browser.
Lighting comes from the project's bake (Unreal lightmaps), so it looks like the Quest APK. Use **WebShip ▸ three.js /
WebXR** (or the panel's **WebXR (three.js)** tab):

| Menu | What it does |
| --- | --- |
| **Export for three.js / WebXR (and preview)** | Saves, then exports **the open map** in its own window: collision (walk / teleport), lit scene with lightmaps, reflections, lights, then GPU compression. Takes a few minutes. Opens the browser when it's done. The map must be **baked**. |
| **Preview three.js in the browser** | Opens the last export (local server). WASD walk, F pick up, V variant menu (materials, glass tint, photo), K photo (PNG + share link), R back to start. On a phone or tablet the published page shows touch controls. |
| **Preview three.js on Quest (Browser, WebXR)** | Serves it and connects the headset (`adb reverse`, over USB or Wi-Fi adb). In the headset: **Browser** → `http://localhost:8960/` → **ENTER VR**. |
| **Preview three.js on Quest (network, no cable)** | Serves it over HTTPS on this PC's network address; the window that opens prints it, e.g. `https://192.168.0.20:8960/`. In the headset: **Browser** → that address → warning page → **Advanced** → **Proceed** → **ENTER VR**. No adb, no USB debugging prompt. Headset and PC on the same network. See [THREE_VIEWER.md](THREE_VIEWER.md) section 2. |
| **Prepare web site folder (GitHub Pages)...** | Copies the viewer and the export into `<Project>\Saved\WebShip\Three-Site` and checks GitHub's size limits. Nothing is uploaded: publishing is in [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md). |

- Grab and the variant menu come from the same `variants.json` as the Quest APK. Set them up from the selection
  (menu **WebShip ▸ Grab and variants**, or the panel's **VR interaction** tab):

  | Menu / button | How |
  | --- | --- |
  | **Make selected objects grabbable** | Select objects in the viewport, click. |
  | **Make selected objects not grabbable** | Same. A wildcard pattern that also covers other objects (`SM_Orange*`) is kept and named in the message: edit it by hand. |
  | **Add variant group from selection** | Select the object in the viewport (e.g. the floor) **and** the materials to offer in the Content Browser (Ctrl+click), click. If the object has several materials (a sofa: fabric, legs, cushions), also select the one to swap. The surface again = more options in its group. |
  | **Undo last grab / variant change** | Restores variants.json as it was before the last button. Again = redo. |
  | **Edit variants.json** | Rename groups and options, edit wildcards. |

  Then **reload the browser preview**: no export needed, except for an option material used nowhere in the map (the
  message says so): the three.js export carries it on a hidden swatch (the material library), so export again. For the
  Quest APK: **Set up VR for this map**, then build. A Blender scene's groups are made in Blender instead (the add-on's
  **Variants** section) and reach variants.json at the import.
- The export only reads the map, so the editor stays usable. It saves first, because it exports what's on disk.
  Closing a preview window stops its server.
- Once per PC: Node.js and the compression tools. **Check setup** shows them as "three.js: ..." lines
  (THREE_VIEWER.md section 1). The project needs the GeometryScripting plugin (editor-only).
- Results: `<Project>\WebShip\three\`. `ExportReport.txt` there lists each step (PASS/FAIL, time, sizes); logs are in
  `<Project>\Saved\WebShip\Logs\three-*.log`.
- Everything about the viewer (controls, URL options, how it works): [THREE_VIEWER.md](THREE_VIEWER.md).

**What the viewer can do** (for the visitor and for you, the operator; URL options are added to the address with `?` and `&`):

| Feature | How the visitor uses it | What you prepare |
| --- | --- | --- |
| **Light switches** | **V** (menu) ▸ **Lights**: each lamp group is a switch or a dimmer. Start with some off: `?lights=<group>:0` | Run **Light layers** (6.2) after the export; name the groups in `intake.json` `"lights"` |
| **Lighting scenarios** | **V** ▸ **Scenes**: the same room at golden hour or at night; sun, sky, lamps and reflections follow. Start in one: `?scene=night` | `"lighting": {"scenarios": [...]}` in `intake.json`, then **Light layers** |
| **Guided tour** | Keys **1-9** jump to a camera, **N** / **P** next / previous, or the menu's **Tour** page (headset). `?tour=auto` plays it in a loop (`?dwell=<s>` per stop). A stop carries its Twinmotion image's exposure (brighter or darker than the rest of the scene, in stops) and white balance: the view changes on arrival (`?exposure=` pins the exposure; in a headset the exposure change waits for the session's end, the white balance is desktop only) | The Twinmotion cameras, plus every Twinmotion **image** that has no camera in the exported map (Twinmotion's Datasmith export can drop some: Serre lost Image6 and Image7), placed from the pose saved in the `.tm`; a camera or image outside the scene is skipped. The images need the project to have been made from a `.tm` (the intake keeps the poses) |
| **Credits** | The menu's **Credits** page (V on the desktop, the panel in a headset) lists the Sketchfab models used in the scene: name, author and licence (CC BY needs the author named). It only appears when `WebShip\credits.json` exists: `tm_intake` writes it from the `.udatasmith`, the export copies it next to `tour.json`, **Publish** puts it in the site's `scene\` folder. A scene with no Sketchfab props has no page. For a project imported before this existed: `python Plugins\WebShip\Content\Python\webship\credits.py <file.udatasmith> <Project>\WebShip\credits.json`, then export again | The Credits page in the menu |
| **Photo mode** | **K** (or **V** ▸ **Photo**): saves a PNG of the view and shows a link and QR code that reopens the same view | Nothing |
| **Glass tints** | **V** ▸ **Glass**: clear, light grey, bronze, blue-green, dark. Start with one: `?glass=bronze` | Nothing (glass materials only) |
| **Variants and grab** | **V** ▸ **Options**: swap materials; **F** picks up a grabbable object | **Grab and variants** menu (above) |
| **Loading screen and QR** | A progress bar with the project title while it loads; **Open on the Quest** (bottom right) shows a QR code of the page | Optional `WebShip\thumb.jpg` for the title picture |
| **Adaptive quality** | Automatic: the headset lowers or raises foveation to hold its frame rate. `?foveation=<0..1>` pins it, `?adapt=0` turns it off | Nothing |
| **Quality tiers** | A desktop gets the sharper textures, a headset or phone the lighter set. `?tier=quest` or `?tier=hd` forces one | `"web": {"tiers": true}` in `intake.json`, then export |
| **Effects** | Fire, smoke, water and weather from the Twinmotion effect anchors. `?fx=0` turns them off | The **Effects** step (6.2); the web viewer draws its own particles. In Unreal the same anchors play copies of WebShip's Niagara library ([Effects in Unreal](#effects-in-unreal-the-niagara-library)) |
| **Developer view** | `?debug=1` or the backtick key: frame rate, triangles, probes | Nothing |


### What the web export does for size and plants

- **Size.** Near colour textures are ranked by how large and how close they are: the biggest visible surfaces keep the high-quality format (UASTC), small props get the smaller one (ETC1S) first. `intake.json` `"web"`: `near_colour_mb` (default 60) is that budget, `normal_px_per_m` (default 256) sizes each normal map to its surface. The collision file is packed (Serre: 37 → 5 MB). Serre went from 283 to 200 MB. Every export checks that no object changed size on the way (the scale check) and stops if one did.
- **Light switches.** The baked lamp layers load when you first flip a switch if the scene starts with its lamps as they were baked; otherwise they load at start. Add `?lights=baked` to the address to start with the lamps as baked (smaller first download).
- **Plants.** Leaves are cut out of their cards (the colour texture's alpha, kept in the high-quality format), lit through the leaf by the sun, and each plant takes its ambient light and its sky reflection from where it stands (darker under a canopy, read from the baked floor below it). `?leaflight=0` and `?plantamb=0` show the old look for comparison. What is measured, fixed and planned: [VEGETATION.md](VEGETATION.md).

## 1. Once per PC

Installing WebShip itself (the download, `Tools\setup-pc.ps1`, linking it into a project): [INSTALL.md](INSTALL.md). The table below is what the **Quest app** and the **Unreal web build** need on top.

| Needed for | What | How |
| --- | --- | --- |
| Quest | Android SDK, NDK, JDK 21 | [ANDROID_QUEST_SETUP.md](ANDROID_QUEST_SETUP.md) (about 1 hour) |
| Quest | Engine Android support | Epic Games Launcher → Library → 5.9 ▾ → Options → tick **Android** |
| Quest | Headset in developer mode | [ANDROID_QUEST_SETUP.md §4](ANDROID_QUEST_SETUP.md#4-prepare-the-quest-3) |
| Web | Emscripten (`EMSDK`) | `E:\UE5Projects\webproject\RUNBOOK.md` §2.1 |
| Both | Visual Studio 2022 with C++ | the project must be a C++ project (it compiles the WebShip VR code) |

Then open your project and choose **WebShip ▸ Check setup**. Every FAIL line says what's missing.

## 2. Once per project

1. **Add WebShip to the project.** Close the editor, then in PowerShell:

   ```powershell
   E:\UE5Projects\WebShip\Tools\install-into-project.ps1 -Project E:\UE5Projects\MyProject
   ```

   This links the plugins into the project (all projects share one copy) and enables WebShip for the editor only.
   Open the project: the **WebShip** menu appears.

2. **WebShip ▸ Set up project for Quest...** closes Unreal, adds a C++ module, the VR plugins (Windows + Android
   only), the Quest and web settings and the template content, compiles, and opens Unreal again. If it fails, the
   project is put back as it was. Needs Visual Studio 2022 with C++.

3. **Open the map you want in VR.** It must be the map the app starts on: *Project Settings → Maps & Modes → Game
   Default Map*.

4. **WebShip ▸ Edit variants.json** creates `<Project>\WebShip\variants.json` from the open map and opens it. Review it:
   - `groups`: the variant menu. Each group lists the `targets` (the materials the meshes **actually use**: a
     material instance, not its parent) and the `options` to switch to (`null` = the original material).
     The draft only proposes the 3 largest surfaces; add options by hand.
   - `grabbable`: the static mesh names that can be picked up (`*` wildcard). The draft lists every small mesh
     (≤ 40 cm). Remove lamps, sockets, anything fixed.

5. **WebShip ▸ Set up VR for this map** puts that file into the Quest APK (its variant menu and grabbable objects, through the VR game mode), and adds a NavMesh
   bounds volume if the map has none (needed for teleport). Run it again after every change to `variants.json`.

Example `variants.json`: `E:\UE5Projects\ArchvizInteriorvol3\WebShip\variants.json`. Instead of editing it by hand,
use **WebShip ▸ Grab and variants** with a selection (see "three.js / WebXR" above).

## 3. Build and test

| Menu | What you get |
| --- | --- |
| **Build Quest APK (Development)** | For testing: has logs and the console. Bigger. |
| **Build Quest APK (Shipping)** | The APK to hand out. |
| **Install and launch on Quest** | Installs the newest APK on the headset (USB cable) and starts it. |
| **Check Quest connection** | Shows whether the PC sees the headset in developer mode. |
| **Build web (Development) and play** | Builds the web version and opens it in the browser. |
| **Build web (Shipping)** | The web version to publish. |
| **Play last web build** | Serves the newest web build locally and opens it. |
| **Open output folder** | `<Project>\Saved\WebShip`: APKs, web builds, logs, reports. |

Builds save unsaved work first (a save dialog appears) because they use what's on disk. The first build takes
5–15 minutes; later ones take 1–5 minutes. Each build ends with a report (sizes, checks) in its window and in
`WebShipReport.txt` next to the output.

Web builds also run Epic's stage check, and fail if any VR content got into the web build.

To publish the web version, upload the contents of `Saved\WebShip\Web-Shipping\Wasm\`. The host must send the
cross-origin headers listed in `RUNBOOK.md` §6.

## 4. In the headset

This section is about the native Unreal APK. In the three.js / WebXR version the menu is at the left hand and opens differently:
[THREE_VIEWER.md](THREE_VIEWER.md), "Quest (WebXR)".

- **Controllers:** walk with the **left** stick (click it to run); push the **right** stick forward to aim a
  teleport and release to go, push it left or right to turn; grip picks up objects;
  **X** (left) opens the variant menu, the right trigger selects.
- **Hands:** pinch thumb and index of the **right** hand: on a menu button it selects; elsewhere hold the pinch to
  aim, release to teleport. Pinch near a small object to pick it up. Pinch with the **left** hand to open or close
  the menu. The menu is a panel in front of you: point the ray at an option (it highlights) and pinch or press the
  trigger; the chosen option is blue.

### 4.1 Connecting the headset (first time, then Wi-Fi)

1. **Developer mode** (once per headset): on a phone, **Meta Horizon** app signed in with the headset's account →
   Devices → the Quest → Headset settings → **Developer mode** on. Restart the headset. (Your developer account must
   belong to an organization on developers.meta.com; organization *verification* and the "platform utility token"
   are only for publishing on the Store, not needed here.)
2. Plug a **data** USB-C cable straight into the PC, Quest Link off, put the headset on and accept **Allow USB
   debugging → Always allow**. `adb devices` must show the headset as `device`.
3. **If big transfers stall over USB** (install fails with an empty reason, `offline`, the headset vanishes from
   `adb devices` while Windows still sees it): switch to **Wi-Fi** while the cable still answers:
   ```powershell
   adb shell ip route            # the address after "src", e.g. 192.168.0.10
   adb tcpip 5555
   adb connect 192.168.0.10:5555
   $env:ANDROID_SERIAL = "192.168.0.10:5555"   # then webship.ps1 -InstallOnly -Launch works over Wi-Fi
   ```
   The cable can then be unplugged. Wi-Fi debugging lasts until the headset restarts (then plug in once again).
   Keep the headset **awake** (on your head) during an install: if it sleeps, the transfer dies.

### 4.2 Testing and tuning on the headset

- **Frame rate**, any build (also Shipping): `adb logcat -s VrApi` prints one line per second:
  `FPS=72/72` (must stay at 72), `App=10.1ms` (GPU time per frame; the budget at 72 Hz is 13.9 ms), `GPU%`,
  `Fov=0` (foveation off).
- **Live settings, Development builds only:** `Tools\quest-cmd.ps1 "<setting> <value>"` changes a setting in the
  running app over Wi-Fi/USB, no rebuild (a restart resets it). Useful ones: `r.ExposureOffset 1` (brightness, in
  stops), `xr.SecondaryScreenPercentage.HMDRenderTarget 120` (eye resolution %, sharper edges, costs GPU),
  `r.MipMapLODBias 1` (softer textures: removes sparkling thin lines), `viewmode unlit` / `viewmode lit`,
  `ShowFlag.Specular 0`, `r.MSAACount 1`. Write the values you keep into the project's
  `Config\DefaultDeviceProfiles.ini`, section `[Android DeviceProfile]`, as `+CVars=<setting>=<value>` (Quest
  only, kept by Shipping).
- **Restart the app:** `adb shell am force-stop <package>` then `webship.ps1 ... -InstallOnly -Launch`, or start it
  from the headset's Library (Unknown sources).

### 4.3 Headset problems seen on Vol3 and their fixes

| Symptom in the headset | Cause | Fix |
| --- | --- | --- |
| Light patches blink lit/dark | Stationary sun / sky light: real-time direct light and cascaded shadows on Quest | Make every light **Static** and re-bake: `Tools\editor\ws_static_lights.py` (env `WEBSHIP_MAP`) |
| Black dotted lines on a wood floor (plank grooves) | Thin dark texture lines undersampled; the Quest has no temporal AA | `+CVars=r.MipMapLODBias=1` (or 0.5 with trilinear `MipFilter=linear`) in `[Android DeviceProfile]`; now in WebShip's Quest template |
| Dotted line along a rug's edge | The rug's underside lies exactly on the floor (z-fighting) | Lift it a few mm: `Tools\editor\ws_lift.py` (env `WEBSHIP_LIFT_MESH=SM_Carpet*`, `WEBSHIP_LIFT_CM=0.5`), re-bake |
| You can teleport onto the ceiling | The NavMesh box goes above the ceiling | `Tools\editor\ws_navmesh_floor.py`: box from 50 cm under to 2.2 m over the floor. **Not less**: with 30 cm the floor got no NavMesh at all |
| Much darker than in the editor | The post-process volume is bounded: outside its box the engine's default exposure applies | Make it unbound: `Tools\editor\ws_ppv_unbound.py` |
| Textures soft | Quest caps (2048) and ASTC 6x6 | Higher quality: caps 4096 + `MipFilter=linear` in `[Android DeviceProfile]`, `[/Script/UnrealEd.CookerSettings] DefaultASTCQualityBySize=4` in `DefaultEngine.ini` (bigger APK, slower cook) |

All `ws_*.py` scripts run headless (`UnrealEditor-Cmd <uproject> -run=pythonscript -script=<file> -unattended
-nullrhi`, editor closed) or in the editor (`py "<file>"`), and save the map; they print a `WEBSHIP_...` PASS/FAIL
line. Moved objects and changed light mobility need a new bake (`tm-step.ps1 -Step bake`, or Build ▸ Build
Lighting Only).

## 5. Without the editor (scripts, CI)

The menu runs these commands; you can run them yourself:

```powershell
$W = "E:\UE5Projects\WebShip"
& "$W\Tools\webship.ps1" -Target Quest -Project E:\UE5Projects\MyProject -Config Shipping
& "$W\Tools\webship.ps1" -Target Quest -Project E:\UE5Projects\MyProject -Config Shipping -InstallOnly -Launch
& "$W\Tools\webship.ps1" -Target Web   -Project E:\UE5Projects\MyProject -Config Shipping
& "$W\Tools\webship.ps1" -Target Web   -Project E:\UE5Projects\MyProject -Config Development -Serve
```

`-Map` picks other maps (default: the Game Default Map); `-Clean` rebuilds everything.

three.js / WebXR (the menu's first section):

```powershell
& "$W\Tools\three\export-all.ps1" -Project E:\UE5Projects\MyProject [-Map /Game/...] [-Only gltf,compress] [-Serve]
& "$W\Tools\three\export-all.ps1" -Project E:\UE5Projects\MyProject -ServeOnly [-Quest]
```

Without `-Map`: intake.json `ship_map`, else its `map`, else the Game Default Map.

Checks without the editor:

```powershell
$Py = "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe"
& $Py "$W\Plugins\WebShip\Content\Python\webship\doctor.py" --project E:\UE5Projects\MyProject
```

## 6. From a Twinmotion project

WebShip turns a Twinmotion project (`.tm`, Twinmotion 2025.x or 2026.x) or a **SketchUp model (`.skp`, through
Twinmotion)** into a new Unreal project ready for the web and the Quest. It works by steps, each with a report, so you can check before going on. Example made this way:
`E:\UE5Projects\Desert` (Twinmotion's "Desert" template).

**What carries over:** meshes, materials (textures, colours, tiling), cameras, decals, vegetation scattering.
**What doesn't:** Twinmotion's sky, sun, weather, seasons, wind and animated objects (WebShip adds its own sun and
sky); landscapes come as plain meshes; colour corrections (gamma/gain/lift) are dropped; animated people and cars
are static or missing.

### 6.1 Import: one action in Twinmotion, the rest is automatic

Unreal can't read `.tm` files and Twinmotion can't be scripted, so Twinmotion's own exporter must run once.

1. Start it: **WebShip ▸ New project from Twinmotion...** in any WebShip project, or in PowerShell:
   `E:\UE5Projects\WebShip\Tools\tm-intake.ps1 -Tm "D:\path\MyScene.tm"` (without `-Tm`: a file picker; if the
   project is already open in Twinmotion, WebShip uses it). A SketchUp model: `tm-intake.ps1 -Tm "D:\path\Model.skp"`:
   Twinmotion starts empty with the `.skp` path on the clipboard: **Import**, Ctrl+V, Open, Import. When the
   import is done (WebShip watches Twinmotion's log), the clipboard switches to the export folder: go on with step 2.
2. Twinmotion opens the project, and the export **folder** is on the clipboard. In Twinmotion:
   **File ▸ Export to Datasmith file ▸ Optimized**. In the window, click the address bar, **Ctrl+V**, Enter (you are
   now **inside** the folder), file name: the project name, **Save**.
   Twinmotion only accepts a folder that contains a `Content` subfolder ("Please select the root folder of your
   Unreal Engine project"): WebShip creates it for you.
3. Wait. WebShip sees the export finish, **checks it** (seconds: missing files, huge meshes, decals, glass, a first
   guess of the scene type; it stops if the export is broken), creates `E:\UE5Projects\<Name>` (C++ project, set up for web + Quest),
   compiles it (a few minutes the first time), imports the scene into `/Game/Maps/<Name>` and opens the import
   report.

### 6.2 Prepare: one command per step

Close the project's editor, then in PowerShell (`$P = "E:\UE5Projects\<Name>"`):

| Step | Command | What it does | Time (Desert) |
| --- | --- | --- | --- |
| Survey | `tm-step.ps1 -Project $P -Step survey` | Report only: triangles, draw calls, textures vs. the budgets. First, without the editor, the Twinmotion fidelity survey: what the export and the `.tm` hold and which Twinmotion features are lost (`reports\tm_survey.md` / `.json`; [TWINMOTION_FIDELITY.md](TWINMOTION_FIDELITY.md)) | 1 min |
| **Plan** | `tm-step.ps1 -Project $P -Step plan` | **Scene type** (interior / exterior / large site / product) and the **strategy within budget** (which levers, how far), predicted numbers; `reports\plan.md`. Read-only: Optimize applies it | < 1 min |
| Optimize | `tm-step.ps1 -Project $P -Step optimize` | Zones, LODs, huge meshes reduced, identical materials merged, vegetation culling; with `"prep_stage": "edit"` (see below) objects stay separate | 2–4 min |
| Materials | `tm-step.ps1 -Project $P -Step materials` | Twinmotion materials → light WebShip materials (same textures and values). **Glass** becomes thin-wall glass: clear dielectric, reflections rising at grazing angles, no refraction, and **two-sided when it is a single sheet of triangles** (a pane seen from behind no longer vanishes); opacity 0 glass is raised to 0.05, and **clear glass is see-through and reflects like real glass**: clear (untinted) glass is capped at 0.15 opacity, and every glass gets reflection strength 0.5 and a half grazing-angle rise (tinted glass and water keep their opacity). Light passes it in the bake as before: clear glass casts no baked shadow, and dark glass casts a grey one; re-bake after a change. `intake.json` `"materials": {"glass": {"two_sided": "auto" \| "all" \| "none", "min_opacity": 0.05, "max_opacity": 0.15, "specular": 0.5, "fresnel": 0.5}}` (`null` keeps each glass's own value). **One object, one material:** `"materials": {"assign": {"Silver": "white_aluminium", ...}}` reassigns named materials (the names in the Materials report and the export) to a WebShip preset (`white_aluminium`, `brushed_aluminium`, `black_matte`) or a `/Game/...` material, in every mesh and override of the map, at each Materials run: for a frame that came in as a mirror chrome, a car paint and a default grey; the export tells the viewer the same (`extras.webship_glass`, [UE_TO_WEBXR.md](UE_TO_WEBXR.md) section 9) | 4 min |
| Impostors | `tm-step.ps1 -Project $P -Step impostors` | Every plant of 5,000+ triangles gets an impostor: 3 crossed cards textured with renders of the plant, used as its farthest LOD (it replaces a LOD that reduction squashed to a few dozen triangles, else it is added last). Unreal targets only: the three.js export uses the full mesh | 1–3 min |
| Lighting | `tm-step.ps1 -Project $P -Step lighting` | Sun, sky, exposure. **In the panel:** the **Lighting** card (Audits & Baking tab) chooses the sky (engine sky, a preset, the Twinmotion scene's HDRI, a custom `.hdr`), the sun, the exposure and the sky rotation and runs this step; the keys below are what it writes. Every scene type is baked (interior, product, exterior, large site). `"lighting": {"exterior_mode": "dynamic"}` in `WebShip\intake.json` keeps an open-air scene unbaked (Movable sun and sky). **The automatic backdrop** (no Twinmotion HDRI, no preset, no `"hdri"` of yours, and not `"sky": "engine"`): the step puts up an HDRI backdrop by itself, a bundled CC0 sky (`Templates\HDRI`) matched to the sun: night when the sun is below the horizon (or switched off), golden hour under 15 degrees, overcast when the `.tm` says cloud cover 0.75 or more or rain, the clear sky for a known clear sky, else day; the sun's height comes from the `.tm` date and site, a hand-set sun, else WebShip's default sun (40 degrees: day). The image is **ground-projected**: the dome is centred on the main building (the largest enclosed structure a viewpoint stands in, then one in the play zone; never the terrain, a backdrop mountain, a fence or a prop; on a landscape with no building, where the viewpoints are), its floor is the ground around the building's base, and the image is projected from the eye height where people stand (the player start counts twice, every tour camera counts as a visitor standing on the floor under it: about 1.7 m for a pavilion, the upper floors' eye height when most viewpoints are up there), so the horizon stays at eye level and the ground keeps its perspective. The radius holds every walkable point three times over and every mesh that is not a flat ground (at least 1 km, at most 5 km). The report lists the heights found and the values chosen; `intake.json` `"lighting"` records `"hdri_source": "auto"`, `"hdri_auto"` (the preset, the file, the exposure, why) and `"backdrop": {"center": [x, y], "radius", "ground_z", "projection_height", "why", "auto"}` (metres, Unreal world). **Edit any of the four values there** and the next run keeps yours (a value that differs from `"auto"` is yours); `"hdri_exposure"` set by hand beats the preset's. Choose **Engine sky** in the panel (or set `"lighting": {"sky": "engine"}`) to have no backdrop. A scene with only the engine sky before this version gets the backdrop on its next lighting run. For another HDRI sky, add `"lighting": {"hdri": true, "hdri_exposure": 0}` (`"hdri"` can also be the path of another `.hdr`; the panel's **Poly Haven...** downloads one and writes `"hdri"` and `"hdri_polyhaven"`: its id, name, resolution and whether it is a pure sky). **`"backdrop_mode"`** (`"auto"`, the default, `"on"`, `"off"`; the panel's Backdrop combo) decides whether that sky is ground-projected the same way: `auto` projects an image with a ground (a Poly Haven HDRI that is not a pure sky, a custom file whose name has no `puresky`) as photographed, and leaves a sky-only image, a preset and the Twinmotion sky on a view-direction dome; `on` projects any HDRI (a sky-only one with the synthetic ground); `off` none, the automatic backdrop included. The lighting report says which and why; `"backdrop_applied"` records it. Bake modes, `"lighting": {"bake": ...}`: `"full"` (default), `"fast"` (a quick test: the Twinmotion lamps switched off, sun + sky only, lightmaps in the play zone only, Medium quality) or `"quest"` (the fast bake's scene at Production quality, lightmaps sized by surface, ~10 texels per metre, plants and small objects lit by the volumetric lightmap). `"bake_quality"` overrides the quality  **The sun follows the Twinmotion date and site**: when the `.tm` was read (`intake.json` `twinmotion.inventory`), WS_Sun is aimed from the scene's date and coordinates (NOAA solar position), unless you chose a lighting preset or set `"lighting": {"sun_rotation": [pitch, yaw]}` yourself; a sun below the horizon (a night date) is switched off. The date is read as the site's local clock time: WebShip looks the zone up from the coordinates in a small table (Europe, the Gulf, the US zones, China, Japan, Australia, New Zealand) and applies summer time for that date; anywhere else it uses the zone nominal for the longitude, without summer time. Set `"utc_offset_hours"` if the real zone differs (the log names the zone it used); the table's borders can be an hour off, and `"north_yaw"` (degrees; default 0 = +X is north) if the model is turned. The sun's colour follows the `.tm` when it sets one in Kelvin and you set no `"sun_temperature"`; its intensity follows as a ratio to Twinmotion's stock sun (100,000 lux) applied to WebShip's own sun, unless you set `"sun_intensity"`. **Twinmotion's lamps are turned down to suit that sun**: a lamp still at its exported value gets 1/30 of it (a 750 lm spot becomes 25). For brighter or dimmer lamps set `"lamp_scale"` (`0.0333` is the default, `1` the exported values), run the step and bake again. A lamp you changed in Unreal is never touched; the lighting report says how many were set and how many kept. The sky turns with the sun: the HDRI's sun is brought under the sun's azimuth on the dome and the sky light (the elevation cannot change; the lighting report says by how much it differs); set `"hdri_rotation_deg"` to turn the sky yourself. **A Twinmotion scene whose sky is an HDRI** (sky dome or backdrop): the intake (and the survey) extracts that image to `WebShip\hdri\<name>.hdr` (+ `<name>.json`, its sun) and sets `"hdri"`, `"hdri_exposure"` (1.5 + log2 of Twinmotion's sky intensity), `"twinmotion_sky_angle_deg"` (Twinmotion's angle: the sky turns by it unless you set `"hdri_rotation_deg"` or aim the sun yourself with `"sun_rotation"`, then the sky follows your sun) and `"hdri_source": "twinmotion"` itself, unless you already chose a preset or your own `"hdri"`; a hand-tuned `"hdri_exposure"` or `"hdri_sun_matching"` is kept on later runs; it is applied to dynamic exteriors too; with Twinmotion's sun matching on, the sun then follows that image's sun instead of the date (`"sun_source": "twinmotion_hdri"`). `"twinmotion"."inventory"."hdri"` says what was found and why. A Twinmotion backdrop's own ground projection is not reproduced: the image is used as a sky dome (the automatic backdrop above is WebShip's, not Twinmotion's; `"backdrop_mode": "on"` projects the Twinmotion image WebShip's way). `"sun_source"` in `"lighting"` records which rule applied (`twinmotion`, `twinmotion_hdri`, `preset`, `user`, `default`). **The first Twinmotion image's look** sets the post-process volume: its exposure relative to the scene (`"look_ev"`) and white balance (`"white_temp"`), both overridable in `"lighting"`. | 1 min |
| Bake | `tm-step.ps1 -Project $P -Step bake` | **Interiors only**: baked lighting (the ship map when there is one). **GPU first**: GPU Lightmass when this PC can and the map fits the card, CPU Lightmass otherwise or when the GPU bake fails; `"lighting": {"backend": "cpu"}` or `"gpu"` in `intake.json` forces one (Test bake and Light layers follow the same rule; see "Bake backend: GPU first" below) | 20–30 min (SUITE_1: 6 min CPU, 7 min GPU) |
| **Bake report** | `tm-step.ps1 -Project $P -Step bakereport` | After the bake, **no editor needed**: reads the bake's log (result, Lightmass time, lightmap sizes, meshes Lightmass warned about) into `reports\bake_report.md` and `intake.json` `"bake_last"`. Its last line says how many of the meshes Lightmass warned about the audit had not fixed (`oracle: N overlap warnings left (names)`, also `steps.bakereport.oracle_left`): those are for the next audit, the step still passes. When the three.js export is newer than the bake, it also scores the lightmaps (`reports\bake_quality.md`, 6.3). Runs in `all` | < 1 min |
| **Test bake** | `tm-step.ps1 -Project $P -Step testbake` | **Not in `all`.** Bakes a **copy** of the map at Preview quality, exports and scores it, and keeps it as numbered run *n* in `reports\testbake\`. Its export is **lightmaps-only** (the run report says so). Your map and its lighting are not touched. `-Step testbake -Compare 1,2` compares two runs without baking (6.3, "The measured loop") | minutes (SUITE_1: 2 min 40 s of bake), plus the export |
| **Measured gate** | `tm-step.ps1 -Project $P -Step testbake_gate` | After a test bake, **no editor needed**: holds its lightmap score (`three\testbake\lightmap_audit.json`) against the profile's `test_bake` limits (`black_share_max`, `noise_max`; your own in `intake.json` `"lighting": {"test_bake": {...}}`). Black share is the share of all used lightmap texels that came out black; noise is the 90th percentile over nodes, both weighted by the texels a node covers. Blockiness is not gated. Writes `reports\testbake_gate.md` and `intake.json` `steps.testbake_gate`. **In `all` only when** `intake.json` has `"lighting": {"bake_gate": "measured"}`: `testbake` and `testbake_gate` then run before `bake` (adds a Preview bake of a copy) and a FAIL stops the run with the numbers and the report path; fix the lighting or relax the limit, then `-From testbake` | < 1 s |
| **Audit** | `tm-step.ps1 -Project $P -Step audit` | **Bake audit, gate + auto-fix** (after Lighting): checks the edit map against the bake rules (6.3, "What the bake audit checks"), **applies every fix WebShip can make safely** (instanced grass Movable, small and plant objects on the volumetric lightmap, lightmap UVs regenerated, lightmap sizes from the density bands, duplicates hidden, Compress Lightmaps off, ...), saves, checks again and writes `reports\bake_audit.md`. **Fails only on what the source must fix** ("Fix in the source" in the report). Runs in `all` | a few minutes |
| **Density** | `tm-step.ps1 -Project $P -Step density` | **Not in `all`.** Makes every lightmapped object show **green** in Unreal's **Lightmap Density** view: measures each one as the view colours it (from its lightmap UVs, its size and its lightmap resolution), sets each one's lightmap resolution so it sits on the project's ideal density (20 texels per metre by default), measures again, up to 6 passes. Limits: the smallest and largest lightmap sizes, a mesh's own packing (a mesh packed for a finer grid is repacked for the smaller one) and the texel budget (over it, the target is lowered for everything). Objects too small for the smallest lightmap stay red ("pinned"); objects whose lightmap UVs give some parts many more texels than others are **flagged**: `$env:WEBSHIP_DENSITY_REGEN = "1"` before the step regenerates their lightmap UVs and runs again. Saves the map; writes `reports\lightmap_density.md` (blue / green / red before and after, the passes, the pinned and flagged objects) and `intake.json` `steps.density`. It also writes `"lighting": {"density_sizing": "view"}` into `intake.json`: from then on the Audit and Lighting steps keep the resolutions it set instead of going back to the class bands (delete the key to go back). Objects whose lightmap UVs are **collapsed** (they cover under 5 % of the lightmap: blue at any size) are left as they are and listed with the uneven ones. **Objects on the volumetric lightmap** (the Audit sends small objects there) keep a colour in the view: Unreal paints them by a lightmap size it never bakes, so read them as "not lightmapped", not as a problem. Run it **after Audit, before Bake**, then bake | under 1 min (SUITE_1 after the audit: 591 objects) |
| GPU editor | `tm-step.ps1 -Project $P -Step gpuopen` | **Not in `all`.** Opens the project's editor with GPU Lightmass loaded, so a GPU bake runs in the editor with its progress shown (the panel's **Bake lighting** card does this for you when you choose GPU Lightmass in an editor opened without it). Waits for the project's editor to close, prepares GPU Lightmass (WebShip's fixed copy of the plugin, about 2 minutes once; DX12, SM6 and ray tracing in the project, which recompiles the Windows shaders once), then opens the editor on the map (`$env:WEBSHIP_GPU_MAP`, else the default map) | 1–3 min |
| Start | `tm-step.ps1 -Project $P -Step start` | Player start: below a Twinmotion camera, or (no cameras) the most open floor spot | 1 min |
| VR | `tm-step.ps1 -Project $P -Step vr` | Quest game mode, teleport area | 1 min |
| **Ship** | `tm-step.ps1 -Project $P -Step ship` | Makes **`<Map>_Ship`**, the optimized copy (merged areas, instancing) that builds cook and the bake lights | 3–5 min |
| **Effects** | `tm-step.ps1 -Project $P -Step effects` | Twinmotion particle and sound anchors (fire, smoke, water, rain...): places a Niagara actor `FX_<type>_<n>` (plus a small light `FX_<type>_<n>_Light` for fire and candles) from WebShip's Niagara library (copied into the project's `/Game/WebShip/FX` first) and writes `WebShip\effects.json`, which the three.js viewer draws without Unreal. A system that is missing is reported, never a failure ([Effects in Unreal](#effects-in-unreal-the-niagara-library)). Runs in `all` (after Audit) | < 1 min |
| **Light layers** | `tm-step.ps1 -Project $P -Step bakelayers [-Quality Preview]` | **Not in `all`; after the three.js export.** Light switches for the web viewer: bakes a **copy** of the exported map once for the base light (sun and sky) and once per lamp group, and extracts each bake's lightmaps next to the export (`three\scene_c\layers`). With `"lighting": {"scenarios": ["golden_hour", "night"]}` in `intake.json` it also bakes the base once per lighting preset, which the viewer offers as scenarios. Lamp groups: `intake.json` `"lights": {"groups": {...}}`, else one per lamp (up to 8), else by label prefix. Your map and its lighting are not touched. See [THREE_VIEWER.md](THREE_VIEWER.md) | one bake per layer and scenario (Production: plan 20 min or more each; Serre_GRP01 at Preview: 21 min in all) |

**From Unreal:** the panel's **Start** tab, **Prepare the scene**, does the same as the command below without PowerShell (it closes Unreal, runs the steps, opens it again; `Tools\prepare.ps1`, state in `WebShip\prepare.json`).

**All at once:** `tm-step.ps1 -Project $P -Step all` runs Plan, Optimize, Materials, Impostors, Lighting, **Audit**, Effects, Start, VR, Ship, Bake and **Bake report** in that order (Ship before Bake, so the bake lights the ship map). It skips Ship when there is no `"prep_stage": "edit"` and skips Bake and Bake report when Lighting chose dynamic lighting (`exterior_mode` `dynamic`). **Test bake**, **Measured gate** (unless opted in, below) and **Light layers** are never part of `all`. The audit comes before the bake on purpose: it fixes what it can and fails only on problems in the source model, so a failure there costs minutes, not a bake.

**With the measured gate** (`"lighting": {"bake_gate": "measured"}` in `intake.json`) `all` inserts **Test bake** and **Measured gate** before Bake: a Preview bake of a copy is exported and scored, and a FAIL stops the run before the Production bake, with the numbers and the report path (`reports\testbake_gate.md`). Fix the lighting or relax the limit, then resume with `-Step all -From testbake`.

**Bake backend: GPU first.** Bake, Test bake and Light layers bake with **GPU Lightmass** whenever they can, and with
CPU Lightmass (Swarm) when they cannot, so a bake never just stops. Each run prints its choice and the reason, for
example `bake backend: GPU Lightmass (auto: NVIDIA GeForce RTX 5090, 31 GB; fixed GPU Lightmass built)`.
- **How the choice is made** (`"lighting" "backend"` absent, or `"auto"`): GPU when the PC has an NVIDIA RTX card with
  at least 8 GB and can build or already has WebShip's fixed GPU Lightmass (Visual Studio's C++ tools, below; not needed
  since the 5.9 hotfix of 2026-12-14, whose own GPU Lightmass has the fix: the reason then says `fixed upstream`). Then a
  **size check**: from the map's numbers (triangles, instances, the volumetric lightmap's volume) against the card's free
  memory. When the map only just fits, the bake runs with a smaller working set (same quality, slower); when it does not
  fit at all, CPU Lightmass bakes it. The first GPU bake of a map measures it inside the bake window; later runs decide
  before opening anything (`WebShip\reports\gpu_scene.json`).
- **When the GPU bake fails** (out of video memory, a driver reset, a crash, a hang, nothing saved, or the lightmaps
  do not load back), the same map is baked again with CPU Lightmass at the same quality, and the step says why
  (`GPU Lightmass did not produce the lightmaps (out_of_memory: ...). Falling back to CPU Lightmass`).
- **To force one:** `"lighting": {"backend": "cpu"}` (always CPU) or `"lighting": {"backend": "gpu"}` (always GPU: a
  too-big map bakes anyway with the smaller working set, and a failure stops the step with no CPU fallback). Any other
  value stops the step. In the panel: the Lightmass box.
- **What baked is recorded:** `intake.json` `"bake_backend"` (per step: asked, chosen, used, why, the GPU failure a
  fallback came from), and Bake report's "Backend choice" line. The peak video memory of every GPU bake goes to
  `WebShip\reports\gpu_vram.jsonl` (it tunes the size check).

**GPU Lightmass** bakes on the graphics card instead of Swarm, and writes the same `_BuiltData`, so Bake report, the
three.js export, the lightmap score and the measured gate work unchanged. What changes for you:
- **The GPU bake saves your map** (the map and its `_BuiltData`, nothing else; the CPU bake does the same through
  ResavePackages). The plugin's hidden settings actor is removed before the save.
- **An editor window opens** for the bake (GPU Lightmass needs a ray-tracing renderer, so it cannot run in the
  background like the CPU bake) and **closes itself** when the bake is saved; then a background check reloads the map
  and counts the lightmaps. Leave it alone; nothing else may use the project meanwhile. One GPU bake at a time on a PC.
- **Requirements:** Windows, an RTX-class card (DXR), DX12, and Visual Studio 2022 with "Game development with C++"
  (the step says so when it is missing). The first GPU bake on a PC builds WebShip's fixed copy of the GPU Lightmass
  plugin (about 2 minutes, again after an engine update or a WebShip patch change; the plugin as shipped in 5.9 crashes every bake)
  and links it into the project as `Plugins\GPULightmass` (off unless a GPU bake enables it).
- **Project settings it writes** (`Config\DefaultEngine.ini`, once): DX12, Windows shader format SM6 only, ray tracing
  on, skin cache shaders. The **first editor open afterwards recompiles the Windows shaders** (minutes, one-off), and so does the
  first of every rendering commandlet (three.js export, captures), which now runs on DX12 / SM6 too. The
  web build (Wasm/WebGPU) and the Quest APK (Android/Vulkan) use their own platforms' shader formats and are not
  affected. To bake from the editor yourself: enable the GPU Lightmass plugin (Edit > Plugins), restart, Build > GPU
  Lightmass.
- **Quality** maps to GPU samples (WebShip's table; Production = 1024 GI samples, Preview = 64), with irradiance
  caching on for interiors and off for exteriors (the scene profile's `"bake"` `"gpu"` key). Your own values: the
  card's **GPU Lightmass settings** (below), which write `"lighting": {"gpu": {"gi_samples": 2048}}`, or per quality
  `{"gpu": {"quality": {"Production": {"gi_samples": 2048}}}}`.
- **What Bake report cannot say for a GPU bake:** error / warning counts and lightmap UV overlap warnings (GPU
  Lightmass logs none): the oracle line reads `n/a`. The bake audit's own UV rules still run before the bake.
- **Speed:** measured on one scene so far (SUITE_1, details in PLAN_BAKE_AUDIT "GPU Lightmass backend"): a Preview
  GPU bake takes under a minute, a Production one about 5 minutes against 45 s of CPU Lightmass; on scenes where Swarm
  is the slow part (Serre_GRP01: over 2 h on CPU) the GPU is the point. GPU first is the default anyway (the owner's
  rule); force `"cpu"` on a small scene when the 45 s matter more.

**GPU Lightmass settings (the Bake lighting card).** Under the Lightmass and Quality boxes, the settings of GPU Lightmass
that matter most, each with a line saying what it trades. They show the values the next GPU bake will use at the
quality chosen above (WebShip's quality table, your scene profile, then your own values), so switching the quality
changes the sample counts you see. Greyed when CPU Lightmass is chosen (CPU bakes use the lighting quality presets).

| Setting | What it trades | Range | Interior (typical) | Exterior (typical) |
| --- | --- | --- | --- | --- |
| GI samples | Noise in the bounce light against bake time (time grows with it) | 32–65536 | quality's (512 High, 1024 Production); 2048+ for dark rooms that stay blotchy | quality's; bounce light matters less outdoors |
| Shadow samples | Smoothness of stationary lights' soft shadow edges | 32–65536 | quality's | quality's; raise for a big sun-shadowed facade |
| Irradiance cache | On: brighter, faster bounce light with a slight bias; Off: unbiased, darker, slower | On / Off | On | Off (Epic's advice; the exterior profile does it) |
| Cache quality | Samples per cache cell: blotches in dim corners against time | 4–65536 | 256+ | (cache off) |
| Cache cell size | Smaller: finer bounce detail and fewer leaks, slower | 4–1024 | 32 (16 for small rooms) | (cache off) |
| Corner rejection | Higher: fewer leaks and blotches in corners, more noise | 0–8 | 1 to 2 | (cache off) |
| Leak prevention | Aggressive: stops light leaking under walls and ceilings, more fireflies | On / Off | On when light leaks (with cache quality 256+) | Off |
| Ray guiding | First-bounce guiding: rooms lit through windows converge faster; costs trial samples | On / Off | On for window-lit rooms | Off |
| Denoiser | Intel OIDN: clean, can smear fine detail; Firefly removal only: keeps detail and grain; None: raw | 3 choices | Intel OIDN | Intel OIDN |
| Volumetric quality | Samples of the volumetric lightmap (lighting on moving objects, foliage) | 1–256 | quality's | quality's |
| Volumetric cell (cm) | Blank: the world's setting. Smaller: finer, but halving it can take 8x memory and time | 1–20000 | blank (the lighting preset's) | blank, or 200+ on a big site |
| Compress lightmaps | Auto: the bake mode's choice (the final bake turns it off for the web). Off: no block artefacts, 4x on disk | Auto / On / Off | Auto | Auto |

- **Changing a value pins it** (it is yours, the quality no longer sets it) and the line under it says "Pinned". The
  four sample counts (GI, shadow, cache quality, volumetric quality) are pinned **for the chosen quality only**, so
  Preview stays fast after you raise Production's GI samples. Everything else is pinned **for every quality** (it is a
  choice about the scene, not about how long to sample). Typing the quality's own value back unpins it.
- **Saved** when you press **Bake lighting** or **Save settings**, into `intake.json` `"lighting": {"gpu": {...}}`
  (sample counts under `"quality": {"Production": {...}}`), which the GPU bake in the editor and `tm-step.ps1 -Step bake`
  both read. A value outside its range is refused with one message naming every bad box, and nothing is saved.
- **Reset to quality** removes all your pins of these settings, for every quality, at once; nothing else in
  `intake.json` changes.
- **The size check** never touches these settings. When a map only just fits the card it lowers the tile pool and the
  tiles per tick (not in the panel). If you pinned one of those by hand above the reduction, the size check wins and
  says so (`your pin lightmap_tile_pool_size 64 lowered to 32 ...`): the alternative is a bake that runs out of memory.

**What the audit does with what it finds** (the Audit step, and the `all` run):
- **Fixes:** every safe change is applied, the map is saved and checked again. The result line counts them.
- **Fallbacks to the volumetric lightmap:** an object whose lightmap UVs cannot be rebuilt into a usable layout (collapsed charts, too dense for any sane map size, or a regenerated layout that stays collapsed) is lit by the volumetric lightmap instead. They are counted apart ("fallbacks"), the step passes, and an instancer gets a warning without a change. Such an object looks smoother in the shadow, not black. A Blueprint-built object (Datasmith's area lights) gets no change at all: the row says why.
- **"Fix in the source" rows stop the run:** a mirrored object (negative scale), a mesh over 25 % degenerate triangles, or a mesh whose lightmap UVs overlap and that regeneration could not improve (the original is kept). The step fails, `all` stops and the report lists them; fix them in Twinmotion / SketchUp / the DCC and import again.
- Everything else (`warn`, `info`) passes and stays in the report. It stops at the first step that fails; fix it, then resume with `-Step all -From <step>`. An interior takes about 30–45 min, most of it the bake.

(`tm-step.ps1` is in `E:\UE5Projects\WebShip\Tools`.) Each step writes a report in `<Project>\WebShip\reports\`.
Only one step at a time per project (the script refuses if another one is still running).

**Edit map and ship map (interiors with many small objects, e.g. SketchUp).** Merging small objects per area is
what gets a SketchUp interior under the Quest draw-call budget, but a merged map can't be edited (one object per
area). So, with `"prep_stage": "edit"` in `intake.json`:
- **you edit `<Map>`**: every object stays separate; Optimize only changes mesh settings (LODs, triangle caps);
- **Ship** makes `<Map>_Ship` from it: merged areas, instancing. Builds cook it and the bake lights it.
**Re-run Ship after every change to the map**, then Bake, then build. The editor still opens on your map.
Without `"prep_stage"` (exteriors such as Desert) there is one map, optimized in place.

**Plan.** The scene type comes with its reasons in `plan.md` (e.g. "0% of the cameras have a ceiling above them,
25,411 vegetation instances"). If WebShip is unsure, or you disagree, set it yourself in `intake.json`:
`"profile": "interior"` and `"profile_source": "user"`, then run Plan again. The planner starts from the profile
(`Plugins\WebShip\Templates\Profiles\<type>.json`: budgets, lighting, zone sizes, levers and their limits) and
takes the least visible levers in turn until both targets fit (5% tolerance): vegetation closer on Quest, Quest
drawing meshes from LOD1/LOD2, far scenery reduced, mid zone smaller, lower texture caps. A value you set in
`intake.json` `"prep"` is never moved. On Desert its predictions were within 0.5% of the measured result.

**Zones (exteriors).** WebShip splits the scene: the **play zone** (where people walk: around the Twinmotion
cameras + 30 m), the **mid zone** (to 400 m) and the **far zone**. Far scenery is reduced (both targets draw it at its
coarsest LOD). You can change the zone sizes in `<Project>\WebShip\intake.json` (`"zones"`) and run
Optimize again.

### 6.3 In the editor (look, horizon, start)

Open the project. Check the look (Twinmotion camera: right-click it in the Outliner ▸ **Pilot**). Then, in
**Output Log ▸ Cmd**:

1. *(Optional, not used by default)* **Quest horizon**: `py "E:/UE5Projects/WebShip/Tools/editor/tm_horizon.py"`
   puts a photographed panorama of the far scenery on a big sphere drawn on Quest only. Desert doesn't use it: on
   Quest, beyond the mid zone you see the sky.
2. **Start point**: `py "E:/UE5Projects/WebShip/Tools/editor/tm_start.py"`. The visit starts on the floor below a
   Twinmotion camera. To choose the camera, write its name in `intake.json` (`"start_camera": "Desert_A_01"`) and
   run it again.
3. **VR setup**: `py "E:/UE5Projects/WebShip/Tools/editor/tm_vr.py"` (Quest game mode, teleport area).

**Light baking menu (WebShip ▸ Light baking, open editor):**

| Entry | What it does |
| --- | --- |
| **Bake audit: what to keep out of the light bake** | Checks the open map against the bake rules (the table below), selects the actors that have an advised change and writes `WebShip\reports\bake_audit.md`. **Changes nothing.** Reads every mesh's lightmap UVs, so a big map takes a while. |
| **Apply bake audit advice** | Makes the advised changes of the last audit (asks first; runs the audit if there is none). One undo step. It never touches the "Fix in the source" rows. Then rebuild the lighting. |
| **Open last bake audit report** | Opens `reports\bake_audit.md`: every finding with its rule, reason, lightmap texels and advised change, then **Fix in the source**, then the bake settings it saw. |
| **Equalise lightmap density** | The Density step in the open editor (asks first): every lightmapped object's lightmap resolution set so the **Lightmap Density** view (viewport **Lit ▸ Optimization Viewmodes ▸ Lightmap Density**) shows it green, measured again until it does or a limit holds it. One undo step for the resolutions; meshes it repacks for a smaller lightmap are saved (not undone). When some objects have uneven lightmap UVs it offers to regenerate them and run again. Opens `reports\lightmap_density.md`. Then rebuild the lighting. |
| **Open lightmap quality report** | Opens `reports\bake_quality.md`: how well the baked lightmaps are used, per mesh and overall (6.3, "The measured loop"). Needs a three.js export of the baked map first. |
| **Open bake report** | Opens `reports\bake_report.md`: result, Lightmass time, lightmap sizes, the meshes whose lightmap UVs Lightmass flagged. Written by the `bakereport` step. |
| **Test bake (headless): copy the command** | Puts the PowerShell command of the **test bake** on the clipboard and shows it. Close the editor, paste it into PowerShell. It bakes a copy of your map at Preview quality; your map and its lighting are not changed. Results in `WebShip\reports\testbake`. |
| **Lighting preset: ...** | (The panel's **Lighting** card, Audits & Baking tab, does this and more: sky, sun, exposure, rotation.) Day, partly cloudy · Day, clear sky · Overcast (soft, no hard shadows) · Golden hour (low warm sun) · Night (Twinmotion lamps on). Each sets the sky (a Poly Haven CC0 HDRI in `Templates\HDRI`), the sun (intensity, colour temperature, none at night), the exposure and whether Twinmotion's lamps light the bake (always for Night; for the others in a full bake, not in a fast, quest or final one). Saved in `intake.json` `"lighting"` (`"preset"`, `"hdri"`, `"hdri_exposure"`, `"sun_intensity"`, `"sun_temperature"`, `"sky_intensity"`, `"twinmotion_lights"`), then the lighting setup runs again (one undo step, map saved). Bake afterwards. |
| **Remove Twinmotion lighting...** | Deletes the imported lamps, sun, sky light, fog, atmosphere, clouds and post-process volumes (everything not `WS_*`). One undo step; a Datasmith reimport brings them back. |
| **Bake lighting now (in the editor)** | Build Lighting (Production) in the open editor. With the editor closed: `tm-step.ps1 -Step bake`. |

The panel's **Audits & Baking** tab shows the same facts without opening a report: the last audit (when, how many fixes
it applied, warnings and infos left, failures), the last bake (result, Lightmass time, lightmap sizes, BuiltData size,
UV overlap, oracle warnings left), the last test bake (its run number and headline numbers), the measured gate's verdict
and the lightmap quality summary. Its buttons: **Run bake audit** and
**Apply fixes** (the two first menu entries) and **Open reports** (the `WebShip\reports` folder).

### Effects in Unreal: the Niagara library

The **Effects** step places one Niagara actor per effect anchor. WebShip carries a library of 13 systems, one per type
(fire, candle, smoke, steam, water jet, fountain, waterfall, fog, dust, falling leaves, confetti, rain, snow), in the
plugin's content folder **WebShip Content ▸ FX** (`/WebShip/FX/NS_<Type>`). A flame card (a thin "flame" plane from
SketchUp) gets the fire system with the card's smaller size.

- **Copies in your project, not the plugin's assets.** WebShip is an editor-only plugin: its content is not in a
  packaged Quest APK or web build, so a map must never point at `/WebShip/FX`. The **Effects** step therefore copies
  each system it uses, and its material, into your project, **Content ▸ WebShip ▸ FX** (`/Game/WebShip/FX/NS_<Type>`,
  `/Game/WebShip/FX/Materials/MI_WS_FX_*`), and places the copy. Commit these copies with the project. They are
  marked as WebShip's copies (asset metadata `WebShipFXCopy` = the library version) and are refreshed only when a
  newer WebShip brings a new library version.
- **What each placed effect gets:** the colour, the spawn rate, the size and the speed of its type, from
  `Plugins\WebShip\Templates\Particles\catalog.json` (`"defaults"`), set on the actor (Details ▸ **User Parameters**:
  `Colour`, `SpawnRate`, `Size` in metres, `Speed` in m/s). Change them there for one effect. Fire and candles also
  get a small point light (no shadows, no flicker); the lighting steps, the bake audit, light layers and the three.js
  export leave these lights alone.
- **Meant for the Quest, not yet run on one.** The systems simulate on the CPU, and each one limits its **spawn rate**
  so that, at a steady rate, it holds no more particles than the catalog's `"quest"."max_particles"` for its type,
  whatever `SpawnRate` says. That is a spawn-rate limit, not a hard particle cap. No headset run, and no Quest or web
  build with these effects, has been made yet.
- **Your own system for a type:** save it in your project as `/Game/WebShip/FX/<the same name>` (for example
  `/Game/WebShip/FX/NS_Fire`), then run the **Effects** step again. A system there that WebShip did not copy is yours:
  it is used as is and never replaced. Give it the same user parameters (`Colour`, `SpawnRate`, `Size`, `Speed`) if
  you want the catalog values; any it doesn't have are skipped (the Output Log says which).
- **Rebuild the library:** **WebShip ▸ Rebuild Niagara library** (Setup section) builds the 13 plugin systems again from
  the engine's Niagara templates and checks them. It refuses while the open map has unsaved changes, and while anything
  outside the library uses the plugin's systems directly (it names them): a rebuild deletes the old assets first and
  would empty those references. Your project's copies are not changed by a rebuild. With the editor closed:
  `UnrealEditor-Cmd.exe E:\UE5Projects\WebShip\WebShipHost.uproject -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/ws_fx_library.py --force" -nullrhi -unattended`
  (`WS_FX_LIBRARY PASS 13 systems` at the end of the log). Without `--force` it only builds the missing ones. It
  needs the engine's **Niagara Toolsets** plugin, which WebShip enables for the editor (restart once after updating
  WebShip); without it the library can't be rebuilt and effects can't be copied, but WebShip still loads.
- **The look is a starting point, and not yet reviewed in a viewport.** The systems are the engine's template emitters
  re-aimed and sized for each type, with the engine's plain round sprite (no flame or smoke texture). Make your own
  when a type matters for a project.

### What the bake audit checks

Run by the **Audit** step (fixes applied) or the **Bake audit** menu entry (nothing changed). Every row of the report
has a rule name, a severity and an advised change. Severity:

| Severity | Meaning |
| --- | --- |
| `info` | Worth knowing; the scene still bakes fine. Often a fix that saves bake time or texels. |
| `warn` | Something will look wrong or cost a lot (blotchy, black, huge atlases). WebShip fixes it when it can; what stays is listed. |
| `fail` | Only the **source model** can fix it. The Audit step fails and `all` stops. Listed under **Fix in the source** in the report. |

| Group (report heading) | Rule | What it finds, and why it matters | What the audit does |
| --- | --- | --- | --- |
| Instanced vegetation | `instanced-vegetation` (warn) | Grass / plants placed as instances: Lightmass gives **each instance its own lightmap** (Serre: three 8192² atlases, 400 of 555 MB of baked data) | Makes the component **Movable** (never lightmapped; no runtime cost on Quest with a static sun) |
| Foliage | `foliage` (warn) | Objects on the plant material: their lightmap UVs overlap (trees up to 83 %) | Lights them from the **volumetric lightmap** instead |
| Small objects | `small` (info) | Objects under 0.6 m (`volumetric_below_m`): a soda can does not need its own map (Datasmith gave them 1024²) | Volumetric lightmap |
| Detailed objects (people...) | `detailed` (warn) | Dense objects under 3 m (≥ 5,000 triangles, over 1,500 per m²): Twinmotion's people got 32² for 40–160 k triangles and came out blotchy; bigger maps only sharpened the blotches | Volumetric lightmap |
| Lightmapped instancers (web export) | `instancer-web` (info) | WebShip's own merged-prop instancers: their per-instance lightmap cannot be read or exported to the web, so the props came out unlit | Nothing: the `"quest"` bake mode expands them (6.2, Lighting) |
| Outside the Lightmass Importance Volume | `outside-importance-volume` (info) | A lightmapped object outside the bake volume is baked at low quality | Nothing (the volumetric lightmap exists only inside the volume): move it, or extend the play zone |
| Broken lightmap UVs | `uv-channel`, `uv-nan` (warn) | No lightmap UV channel, or NaN values: the object bakes black | Volumetric lightmap (instancers: nothing) |
| Broken lightmap UVs | `uv-overlap` (warn) | Lightmap charts really overlapping over 5 % (`overlap_max`): the faces share texels, dark or smeared patches | **Regenerates the lightmap UVs** with xatlas (see the note below) |
| Broken lightmap UVs | `uv-range` (warn) | UVs outside 0 to 1 ("wrapping"): the texels wrap onto the other side of the map | Regenerates the lightmap UVs |
| Broken lightmap UVs | `uv-islands-tiny` (warn) | Most of the surface in charts smaller than 2 × 2 texels: they bleed or bake black. **The case Lightmass logs as "12 to 33 % overlapping"** on Serre's rocks, bridge and play structure: a collapsed layout using 1–3 % of the map | Collapsed layout: regenerates the UVs. Otherwise one step more lightmap resolution, else volumetric |
| Lightmap UV layout | `uv-utilisation` (info) | UVs using under 35 % of the map: the rest is paid for and never lit | One step less resolution when the density stays in its band |
| Lightmap UV layout | `uv-stretch` (info) | Very uneven texel density across the mesh (P90 over 4 × P10) | Nothing: often deliberate |
| Lightmap UV layout | `degenerate-tris` (warn / **fail**) | Zero-area triangles take texels and bake nothing. Over 0.1 % warns; **over 25 % fails** | Warn: nothing. Fail: **clean the model in the source** |
| Lightmap UV layout | `padding` (info) | UVs packed for a finer grid (Datasmith: 64) than they are lit with (32): neighbouring charts share texels | Sets each mesh's "Min Lightmap Resolution" to the size it is lit at (one row for the whole level) |
| Lightmap density | `density` (warn / info) | Texels per metre against the band of the object's class (structure, prop, mid, far; 6.3 profiles). Under the band shows as smeared shadow lines; over it is texels nobody sees | Raises (warn) or lowers (info) the lightmap resolution to the band, in powers of two |
| Lightmap density | `texel-budget` (info / warn) | The level's total lightmap texels against the web and APK budgets | Reports the plan (which class band to lower, predicted total). Does not change anything itself |
| Lightmap texel total | `texel-total` (info) | One line: how many texels stay baked, how many were kept out | Nothing |
| Geometry | `mirrored` (**fail**) | A negative scale (mirrored copy): the faces are inside out, Lightmass lights the back, the mesh bakes **black** | **Fix in the source**: mirror the object there, not by scaling −1 |
| Geometry | `coplanar-duplicate` (warn) | Two objects of the same mesh at the same pose: z-fighting and lightmap bleed | Hides the second one |
| Geometry | `two-sided-plane` (info) | A thin open sheet (≤ 12 triangles, under 2 cm): lit on one side only | Two-sided lighting on it |
| Lights and emissive surfaces | `emissive-not-baking` (info) | A material that emits light but does not light the bake (a lamp shade) | Turns "Use Emissive for Static Lighting" on |
| Lights and emissive surfaces | `lamp-radius`, `lamp-intensity`, `lamp-no-shadows` (info) | Lamp radius larger than the play area (slow bake); intensity over 10 × the dimmest lamp of its type (a unit slip); a lamp that casts no shadows (lights through walls) | Radius: clamped to the play area. The others are listed for you |
| Lights and emissive surfaces | `stationary-overlap` (info, APK only) | More than 4 Stationary lights reaching one area: the fifth has no shadows | Nothing (APK is not tuned) |
| Materials | `albedo-range` (info) | A plain colour over 0.9 or under 0.03 on more than 5 m²: blows out or eats the bounce light | Nothing: change the colour in the source |
| Bake settings | `compress-lightmaps` (warn, web) | The world compresses lightmaps: the web export reads them back compressed and bakes 4 × 4 blocks into the picture | Turns Compress Lightmaps **off** |
| Lightmap UV layout / Web export | `lod-uv-follow` (warn) | A lightmapped mesh whose lower detail levels (LODs) have lightmap UVs of their own instead of the full one's: the bake lights each LOD with its own layout (an overlap warning can come from a LOD), and the web export draws such a LOD **unlit** | Copies the full mesh's lightmap UVs onto each LOD (projected point by point, on the face pointing the same way), keeps a LOD only if it then follows, no part of it is squeezed flat and its overlap did not grow, saves the mesh once (one row per mesh, however many times it is placed). Also runs after the audit regenerates a mesh's full-detail lightmap UVs. Impostor cards and LODs too far from the full shape are left as they are, with the reason. A LOD that cannot follow stays listed; the run goes on. **Bake again** afterwards |

Notes:
- **Regenerating lightmap UVs** is saved only when the measured result is better, and the mesh keeps its material slots
  and triangles; otherwise the original is put back. A mesh still over its limit afterwards becomes **Fix in the
  source**. Regeneration changes the mesh asset (every placement of it), so **the map must be baked again** afterwards:
  a scene that was baked before and goes black or patchy after a regeneration needs a new bake.
- **Objects built by a Blueprint** (Datasmith's area lights, `DatasmithAreaLight_C`) get **no change**: Unreal rebuilds
  them when the map loads, so a change would be gone after the save. The row says so: change it in the Blueprint, or
  convert the actor to a Static Mesh Actor.
- Rows with a change that WebShip cannot make safely stay in the report as information; the **Fix in the source**
  section lists only `fail` rows: mirrored objects, meshes with over 25 % degenerate triangles, and UV problems that
  regeneration could not bring under their limit.

**Profiles: the thresholds.** The scene types (`Plugins\WebShip\Templates\Profiles\interior.json`, `exterior`,
`large_site`, `product`) each have a `"bake"` key. Interior values shown; the other types differ in the density bands and
the budgets. A value in `intake.json` `"lighting"` with the same name (for example `"overlap_max": 0.1`) **pins** it
for that project.

| Key | Interior | What it sets |
| --- | --- | --- |
| `density_texels_per_m` | structure 16–40, prop 8–20, mid 2–6, far 1–2, foliage none | Wanted lightmap texels per metre, per class. **structure** = 2 m and over (walls, floors, counters), **prop** = under 2 m, **mid** / **far** = backdrops by zone. A lightmap under the low end is raised, over the high end lowered (powers of two, within 32–1024) |
| `texel_budget_m` | web 24, apk 16 | Millions of lightmap texels the level may hold, per target (checked by `texel-budget`) |
| `overlap_max` | 0.05 | Share of really overlapping lightmap UV samples that counts as a problem (`uv-overlap`) |
| `tiny_island_texels` | 2 | A UV chart under this many texels on a side is "tiny" |
| `utilisation_min` | 0.35 | Share of the map the UVs should use (`uv-utilisation`) |
| `stretch_p90_p10_max` | 4.0 | Texel-density spread that `uv-stretch` reports |
| `min_lightmap_resolution` | 32 | Smallest lightmap size; also the floor of the padding setting |
| `density_target` | none | Texels per metre the **Density** step aims every object at; none = the project's `IdealLightMapDensity` (`[/Script/Engine.Engine]` in `DefaultEngine.ini`, 0.2 per cm = 20 per metre by default): the density the Lightmap Density view paints pure green |
| `density_band` | 0.7–1.4 | Around the target, what counts as done (0.7 is where the view turns from green to blue) |
| `density_sizing` | class | Who sets the lightmap sizes: `class` = the density bands above (Audit, Lighting); `view` = the **Density** step (it writes `view` into `intake.json` `"lighting"` when it runs) |
| `density_spread_max` | none | An object whose lightmap texel density varies more than this (90th / 10th percentile) is flagged for new lightmap UVs; none = the band's own ratio, 2 |
| `compress_lightmaps_web` | false | Whether Compress Lightmaps may stay on for the web export (`false` = the audit turns it off) |
| `volumetric_below_m` | 0.6 | Objects smaller than this go to the volumetric lightmap (`small`) |
| `detail_tris_m2`, `detail_below_m`, `detail_min_tris` | 1500, 3.0, 5000 | What counts as a **detailed** object (people): triangles per m², largest size in metres, smallest triangle count |
| `test_bake` | Preview, black 0.15, noise 0.08 | The test bake's quality and the black-share / noise limits the **measured gate** holds its score against (`testbake_gate`, opt-in: 6.2). The black-share limit is calibrated on one scene only; a Preview test bake reports noise 0, so the noise limit bites only from Medium quality. The quality is set per project with `intake.json` `"lighting": {"test_quality": "Medium"}` (default Preview); your own limits go in `"lighting": {"test_bake": {"black_share_max": 0.1}}` |

### The measured loop: test bake, score, compare

A Production bake takes 20 min to 2 h and the result used to be judged by eye in the headset. The loop puts numbers on it:

1. **Preview test bake:** `tm-step.ps1 -Project $P -Step testbake`, editor closed. It copies the edit map to
   `<Map>_TestBake`, bakes the copy at Preview quality, exports its lit scene to `WebShip\three\testbake` and scores
   the lightmaps. The real map, its lighting and its `scene.glb` are never written. The copy stays on disk; the next
   test bake overwrites it. The glTF export is a **lightmaps-only export** (no materials: it only feeds the scorer, it is not
   a viewer scene), so it takes seconds, not the minutes the real export needs for baking materials (section 7).
2. **Read the run:** `reports\testbake\<n>.md` (what the bake log says next to what the scorer measured, and the
   lighting settings in force) and `reports\testbake\<n>_quality.md` (the scorer's own report, the same as `bake_quality.md`).
3. **Change one thing** (a Lightmass quality, a density band in `intake.json` `"lighting"`, Compress Lightmaps), then
   test bake again: run *n+1*.
4. **Compare:** `tm-step.ps1 -Project $P -Step testbake -Compare 1,2` (no bake, the editor may stay open) prints a table of the two runs
   and writes `reports\testbake\compare_1_2.md`: Lightmass time, baked data size, texels allocated and covered,
   median waste, black share, noise and blockiness, number of atlases, meshes with UV warnings, and the lighting settings that
   differ.
5. **When the numbers are right,** run the Production bake (`-Step bake`, or `all`).

`-Step bakereport` does the scoring part for the Production bake. The three.js export (`export-all.ps1`) has the same
scorer as its **audit** step (after **gltf**), so every export leaves a fresh `reports\bake_quality.md`; the
step is skipped when there is no `scene.glb`.

**Reading `bake_quality.md`.** One line of medians for the whole scene, a table per lightmap atlas, then the **20 worst
nodes** for each measure. All figures are shares from 0 to 1 unless noted.

| Measure | What it is | Bad when | What to do |
| --- | --- | --- | --- |
| **Waste** | Allocated lightmap texels no triangle uses | High on a big tile: resolution paid for and never seen | Pack the UVs tighter, or lower that mesh's lightmap resolution |
| **Black share** | Texels that decoded to (almost) no light | High: inverted or back-facing faces, geometry buried in another, a part no light reaches | Check the mesh in Unreal (mirrored? two-sided?) before raising quality |
| **Noise** | How much each texel differs from the median of its 3 × 3 neighbours | High: Lightmass had too few samples for that resolution | Raise the Lightmass quality, not the resolution |
| **Clipped** | Texels whose colour hit 255 (saturated) | Not zero: hue lost | Lower the light or the exposure at the source |
| **Islands** (per 1000 triangles) and **seam texels** | UV charts, and texels on a chart edge | Many: many seams where light can jump between faces | Regenerate that mesh's UVs |
| **Blockiness** | Light steps on 4-texel block edges against steps inside blocks | Over 1. **Not conclusive on its own:** on atlases of small tiles 1.3–1.5 is the tile and gutter pattern, not compression (Serre scored 1.4–1.6 before the audit turned Compress Lightmaps off) | Read the `compress-lightmaps` row of the bake audit: it reads the setting itself. If it is on, turn it off (the audit does) and bake again |

The scorer reads the **uncompressed** `scene.glb`: after `compress` the lightmaps are re-encoded and would measure
the encoder, not the bake.

The `"quest"` bake also puts dense person-size objects on the volumetric lightmap (by surface they got 32 x 32 lightmaps:
blotchy) and turns prep's lightmapped instancers back into one actor per copy, so each copy's lightmap reaches the
web export (which instances them again).

**Lighting tools (open editor, Output Log ▸ Cmd, `py "E:/UE5Projects/WebShip/Tools/editor/<script>"`):** each one
is one undo step and saves nothing.

| Script | What it does |
| --- | --- |
| `ws_preview_bake.py` | Preview-quality bake: the real baked look, grainy, in 3–6 min instead of 20–30 |
| `ws_exposure.py [value]` | Lists the lights; with a value, sets the fixed exposure (higher = brighter). No re-bake needed |
| `ws_sun.py [lux]` | Adds or re-aims the sun (Stationary, aimed like the HDRI sun) |
| `ws_hdri.py [exposure] [bake]` | HDRI sky dome + sky light from the HDRI + sun + portals on the wall openings (tried on SUITE_1, not kept) |
| `ws_remove_lights.py` | Deletes every light and portal |

In this kind of project **bounce light only comes from the bake** (real-time GI is off: the web and Quest can't run
it). So: lights **Static or Stationary** (a **Movable** light never bakes: no bounce, e.g. a black ceiling), then
`ws_preview_bake.py` to judge, then Bake.

If the editor offers to enable a plugin (e.g. *OpenXREyeTracker*), you can accept: the web build limits XR plugins
to Windows and Android by itself (or run `project.py restrict-xr`, see Problems).

### 6.4 Build

As for any project: **WebShip ▸ Build web / Build Quest APK**, or `webship.ps1 -Target Web|Quest -Project $P`.

### 6.5 Budgets

| Around a player (360°) | Quest 3 | Web |
| --- | --- | --- |
| Triangles | 1 M | 2.5 M |
| Draw calls | 400 | 1,500 |
| Textures (after the 2048 cap) | 250 Mpix | 300 Mpix |

Desert after Plan + Optimize: web 2.02 M triangles, 85 draw calls, 256 Mpix; Quest 1.04 M (one view sees about a
third), 85 draw calls (vegetation to 50 m on Quest, heavy meshes from LOD2). Measured on the headset later.

### 6.6 Undo

Optimize changes build settings (LOD0 reduction, Nanite fallback) that can be set back on each mesh. Before
Materials, a copy of the imported content is kept in `<Project>\Saved\WebShipBackup\`. To start over from scratch,
delete the project and run the import again (the Twinmotion export is kept in `E:\UE5Projects\TwinmotionExports`).

### 6.7 three.js / WebXR version on the web (GitHub Pages)

The three.js viewer (walk, grab, variant menu, VR in the Quest Browser) can be published as a link anyone can open,
with no APK and no PC. **WebShip ▸ Prepare web site folder** makes the folder. The rest (repo, Pages, test on the
Quest) is in [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md). **Only publish scenes you have the rights to:** marketplace
packs such as Vol3 can't be put on a public site.

How the viewer works (local run, desktop and Quest controls, URL parameters, `variants.json`, tests):
[THREE_VIEWER.md](THREE_VIEWER.md).

## 7. Problems

| Symptom | Fix |
| --- | --- |
| Twinmotion: "Please select the root folder of your Unreal Engine project" | The export folder needs a `Content` subfolder: use the folder WebShip put on the clipboard and go **inside** it. |
| Materials grey or with no texture after Materials | The WebShip master materials didn't compile: run `py "E:/UE5Projects/WebShip/Tools/editor/tm_fix_masters.py"` in the editor; it says what failed. |
| Decals missing | Run the Materials step again (WebShip ≥ 2026-11-12 handles Twinmotion decal opacity). |
| Leaves and grass drawn as whole rectangles (cards) | Run the Materials step again, then the export (WebShip ≥ 2026-12-12 cuts Twinmotion foliage out of its colour map's alpha; `reports\materials.md` says how many plants it switched on). Then the Impostors step, so the far plant cards are captured with their leaves cut out. |
| Glass walls invisible from one side, or glass that looks like a mirror | Run the Materials step again, then bake and export (WebShip ≥ 2026-12-12: thin-wall glass, [UE_TO_WEBXR.md](UE_TO_WEBXR.md) section 9). `reports\materials.md` section *Glass (thin walls)* says which glass became two-sided. |
| A tm-step says "editor is open" | Headless steps write the map: close the project's editor first. |
| A tm-step says "another headless step is still running" | A stopped step can keep running in the background: wait, or end `UnrealEditor-Cmd.exe` in the Task Manager. |
| Can't select or move furniture (one big object per area) | The map was optimized in place. Set `"prep_stage": "edit"` and restore the map from `Saved\WebShipBackup\before_optimize` (see 6.2, edit map and ship map). |
| **Audit** fails with "Fix in the source" | The model itself is wrong and WebShip does not change it. Open `reports\bake_audit.md`, section **Fix in the source**: each line names the object and why. **Mirrored** (negative scale): mirror it in Twinmotion / SketchUp so it is a true mirrored copy, or rebuild it, then export and import again. **Over 25 % degenerate triangles**: clean or rebuild that model (explode, merge vertices, remove zero-area faces). **UVs regeneration could not fix**: remodel the object more simply (fewer tiny parts) or replace it. Re-import, then `-Step all -From plan` (or `-From audit` if only the map changed). |
| The bake report says low-quality (LQ) lightmaps | The bake also wrote the set the **Quest APK** uses; it is normal. Only the APK shows the simpler lighting. The web / three.js export reads the high-quality set, so ignore it for the web. |
| The scene is black or patchy after the audit regenerated lightmap UVs | A regeneration changes a mesh's lightmap layout, so the old bake no longer fits it. Bake again (`-Step bake`), then export again. |
| The real three.js export takes very long (tens of minutes) | Material baking dominates. Each material is now baked once (not once per mesh); the test bake skips materials altogether (lightmaps-only). If it is still slow, merge identical materials first: `"dedupe_materials": 1` in `intake.json` `"prep"` (or the Plan step's lever), then Optimize again. |
| Ceiling / rooms black after a bake | The lights are **Movable** (no bake) or there's no light inside: make them Stationary/Static, bake again. |
| Lit view all dark after the Lighting step (interior without lamps) | Twinmotion exports no sun and SketchUp interiors often no lamps: add lights, or raise the exposure (`ws_exposure.py 5`). |
| You start outside the house / can't move in the web build | The start was inside furniture. Run the Start step again (it picks the most open floor spot), or move `WS_PlayerStart` and put its location in `intake.json` `"start_point"`. |
| No **WebShip** menu | Plugin not enabled: run `install-into-project.ps1`, check the Output Log for "WebShip:". Python Editor Script Plugin must be on. |
| three.js export FAIL on "gltf" | See its log (`Saved\WebShip\Logs\three-gltf-*.log`). The map must be baked. |
| three.js scene black or grey | Map not baked (no lightmaps): Build ▸ Build Lighting, then export again. Or exposure: add `?exposure=1.5` to the URL. |
| Preview on Quest: "No Quest in adb devices" | Connect adb first (4.1: USB, or Wi-Fi `adb connect <ip>:5555`). |
| Panel buttons do nothing | Close the tab and open it again from **WebShip ▸ Open WebShip panel**. Check the Output Log for "WebShip panel". |
| "WebShipXR plugin isn't loaded" | Run Set up project for Quest (it compiles the plugin and opens Unreal again). |
| Install: "No authorized device" | Developer mode is off, the cable is power-only, or the USB debugging prompt in the headset wasn't accepted. **Check Quest connection**. |
| Build fails in Gradle | JDK must be 17–23 (21 recommended), not Android Studio's JDK 25. **Check setup**. |
| A material fails to compile for Quest | Variant targets must be the materials the meshes use. Don't list a parent material that nothing uses directly. |
| Web: "VR content found" | Something new references VR assets from a web map; see `Plugins\WebShip\Templates\Web\NeverCook.txt`. |
| Web page doesn't load from disk | It must be served: use **Play last web build**. |

Full technical state and decisions: [HANDOFF.md](HANDOFF.md).
