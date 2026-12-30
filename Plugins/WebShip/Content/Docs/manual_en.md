# WebShip user manual

WebShip is an Unreal Engine 5.9 editor plugin for architects and archviz artists. It takes a Twinmotion, SketchUp or
Datasmith scene into Unreal, prepares it (materials, plants, effects, sky and sun, baked light), and publishes it as an
interactive walkthrough: a web page for the desktop browser and the Meta Quest Browser, a Quest app, or the classic
Unreal builds.

This manual is for the person who prepares and presents the scene. It describes what to click and where the results
go. Everything here is done from the **WebShip** menu, the **WebShip panel**, or a few PowerShell commands.

## 1. What WebShip does

WebShip is a chain of steps. Each step writes a short report, so you can check the result before going on.

```
Twinmotion (.tm) or SketchUp (.skp)
   │  one export in Twinmotion: File ▸ Export to Datasmith file
   ▼
New Unreal project, scene imported                (WebShip makes the project for you)
   │  prepare: optimise, materials, plants, effects, sky and sun
   ▼
Light bake (GPU Lightmass first, CPU as fallback) + bake audit
   │
   ├──► three.js / WebXR export ──► desktop browser
   │                              ──► Quest Browser (ENTER VR)
   │                              ──► public link (GitHub Pages)
   │                              ──► native Quest app (APK built from the same viewer)
   │
   └──► Unreal builds (older route): Quest APK, web build (WebGPU, no VR)
```

Which output to choose:

| Output | What the visitor needs | VR | Notes |
| --- | --- | --- | --- |
| **three.js / WebXR viewer** | a link | yes, in the Quest Browser | The recommended route. Light comes from your Unreal bake. A few minutes to export |
| **Quest app from the viewer** | the APK installed on the headset | yes, starts in VR | The same page packed as an app: no browser, no internet |
| **Unreal Quest APK** | the APK installed on the headset | yes | Built by Unreal. Longer builds |
| **Unreal web build** | a link | never | WebGPU, desktop Chrome or Edge only |

What carries over from Twinmotion: geometry, materials (textures, colours, tiling), cameras, decals, vegetation,
the date and site of the sun, the sky image, effect anchors (fire, smoke, water, rain...). What does not: weather,
seasons, wind, animated people and cars, Twinmotion's colour grading. WebShip adds its own sun and sky.

## 2. Installing WebShip

WebShip runs on **Windows 10 or 11** with **Unreal Engine 5.9**.

### What you need

| What | Required? | Why |
| --- | --- | --- |
| Unreal Engine 5.9 (Epic Games Launcher) | required | The plugins are built for it |
| [Git](https://git-scm.com) | required | The installer and the toolkit updates |
| [Node.js](https://nodejs.org) 22.12 or newer (LTS) | required | The web export: compression, lightmap processing, the local preview server |
| [7-Zip](https://www.7-zip.org) | required once | The setup script uses it to unpack the texture compressor |
| NVIDIA RTX card, 8 GB or more | recommended | Fast light baking on the graphics card. Without one, WebShip bakes on the processor (slower) |
| Visual Studio 2022 with **Game development with C++** | recommended | The first GPU bake (about 2 minutes, once), the Unreal Quest APK, rebuilding the plugins for another engine build |
| Google Chrome | optional | Screenshots of the export and plant impostor cards |
| [FFmpeg](https://ffmpeg.org) | optional | Compresses the Twinmotion sounds for the web (about 10 times smaller). Without it the original WAV files are shipped |
| Twinmotion **2027.1** | required | Starting from a Twinmotion or SketchUp scene. The automatic `.tm` export drives 2027.1 with its interface in English; in another language, export to Datasmith by hand |
| Blender 4.2 LTS or newer | optional | Starting from a `.blend` scene (chapter 4b). The installer adds the latest Blender when there is none (an installed one is kept) and the WebShip for Blender add-on |
| Android SDK, NDK and JDK 21 | optional | Only for the Unreal Quest APK. The web page needs none of it |

**No scene of your own yet?** Download the [G4 gallery scene](https://github.com/urbandronedesign/WebShip/releases/tag/g4-gallery-scene-1)
(Twinmotion 2027.1, 130 MB): a gallery and its surroundings, ready to export. Unzip the whole folder, then open `G4_gallery.tm`.

### Install on a machine (once per PC)

**The easy way:** download [WebShip-Setup.cmd](https://github.com/urbandronedesign/WebShip/releases/latest/download/WebShip-Setup.cmd), double-click it and answer **Yes** to Windows. A window shows the old
installs and projects on this PC, removes the ones you tick and installs or updates WebShip.

**With PowerShell:** download `Get-WebShip.ps1` from the repository's `Tools/install` folder and run it in an administrator
PowerShell (`powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1`). It downloads the latest toolkit, checks it,
unzips it to `C:\WebShip` (or where WebShip already is on this PC) and runs the installer: steps 1 to 4 below in one go. If it is interrupted, run it again.
On a shared PC, an administrator account can install for the others: they find the tools with nothing to do.

1. Download the toolkit, `WebShip-<version>-UE<engine>-Toolkit.zip`, from the releases page of the WebShip repository. It holds
   both plugins (already compiled), the `Tools` folder and the documentation.
2. **Unblock it** before unzipping: right-click the zip ▸ **Properties** ▸ tick **Unblock** ▸ **OK**. Without this,
   Windows may refuse to run the scripts.
3. **Unzip it** to a short path you will keep, for example `C:\WebShip`. Every project links to this folder: do not
   leave it in Downloads and do not move it later.
4. **Run the installer** in an administrator PowerShell (it copies the plugin into the engine's folder):

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1
   ```

It prints one line per check, `[ OK ]`, `[WARN]` (optional, missing), `[FAIL]` (required, missing, with what to do) or
`[TODO]` (for you to do), and ends with `WEBSHIP_INSTALL PASS` or `WEBSHIP_INSTALL FAIL`. Run it again any time: it skips
what is done. `-CheckOnly` reports without changing anything, `-Role BuildNode` sets up a build node, `-Update` replaces
the engine plugin by a newer one, `-SkipWinget` installs nothing with winget. `-WaitForEpic 240` waits up to 240 minutes for the Epic Games Launcher downloads;
`-UnrealInstaller <UnrealEngineInstaller.msi>` installs Unreal 5.9 with no click (Epic's offline installer, from the Epic
Developer Portal).

What it does, in this order:

1. Checks Windows 11, the NVIDIA RTX card (8 GB or more) and its driver, and 100 GB of free disk.
2. Looks for **Unreal Engine 5.9** and **Twinmotion 2027.1**. What is already installed is kept (any 5.9). Twinmotion **2027.1**
   is required: an older Twinmotion stays but does not count, and the installer fails until 2027.1 is there. Install it
   with the Launcher on one machine and run the installer there with `-ShareTwinmotion`: the other machines then get it
   from the shared data folder by copy, with no click (INSTALL.md, "Twinmotion with no click"). When one is missing, it runs Epic's offline installer if you
   gave one; otherwise it installs and opens the **Epic Games Launcher**, and the line says what to click there (the
   Launcher cannot install them without you). Sign in, install, open Twinmotion once, then run the installer again.
3. Installs with winget what is missing: Git, Node.js LTS, 7-Zip, Google Chrome, Android platform-tools, FFmpeg, Blender
   (optional; an installed one is kept), then installs the WebShip for Blender add-on into every Blender 4.2 or newer it finds.
4. Checks the toolkit (`Tools\webship.ps1`).
5. Copies the plugin to `Plugins\Marketplace\WebShip` in the engine's folder, and records its version. Only a release
   toolkit has the compiled plugin. It also copies the **WebXR (WebShip)** project template to `Templates\TP_WebXR_BP`
   next to the engine's folder (chapter 4).
6. Runs `Tools\setup-pc.ps1`: the three.js packages, the texture compressor (KTX-Software) and the lightmap denoiser
   (Open Image Denoise).
7. Reports the GPU Lightmass patch (built on the first GPU bake; not needed on the 5.9 hotfix of 2026-12-14 and later).
8. Build node only: checks Docker Desktop and prints the auto-logon account steps (it changes no logon setting).
9. Writes `%ProgramData%\WebShip\machine.json` (the engine, projects and data folders of this PC: the scripts take their
   defaults from it), creates `C:\WebShipData` (`inbox`, `jobs`, `out`, `machines`) and the **machine report**.

**The machine report** is `C:\WebShipData\machines\<computer>.html`: versions (WebShip, Unreal, Twinmotion, Node.js, GPU
and driver), paths and free space, PASS or FAIL per line. `index.html` in the same folder lists every machine report
found there: one look tells whether all the PCs run the same versions.

**Without scripts**, do the same by hand in the same order: the step-by-step procedure is the section "By hand" of
`Docs/INSTALL.md` in the repository. Other downloads on the releases page: `WebShip-<version>-UE<engine>.zip` is the
editor plugin alone (the export, bake and build entries then fail, because they need the `Tools` folder), and
`WebShipXR-<version>-UE<engine>.zip` is the VR plugin of the Unreal Quest APK (already inside the toolkit).

### Add WebShip to a project

- **From a Twinmotion or SketchUp scene:** WebShip creates the project for you, with the plugin already linked
  (chapter 4).
- **An existing Unreal project:** close its editor, then:

```powershell
C:\WebShip\Tools\install-into-project.ps1 -Project D:\Projects\MyProject
```

This links the plugin into the project (all projects share one copy, so an update reaches them all) and enables it
for the editor only, so it never ends up in a packaged build. Someone you send the project to installs WebShip too.

### Check that it works

1. Open the project. The **Output Log** shows `WebShip: toolsets registered`.
2. A **WebShip** menu appears in the editor's menu bar, and a **WebShip** button in the Level Editor toolbar.
3. **WebShip ▸ Setup ▸ Check setup (doctor)** lists every requirement as OK, WARN or FAIL. Each FAIL line says what is
   missing. The "three.js: ..." lines cover the web export.

### Update and uninstall

- **Update:** close every editor that uses WebShip, rename the old folder (`C:\WebShip-old`), unzip the new toolkit to
  the same place, run `Install-WebShip.ps1 -Update` again. Projects pick it up with nothing to redo; their settings and exports stay
  in each project's own `WebShip` folder.
- **Uninstall from a project:** `install-into-project.ps1 -Project <folder> -Uninstall` (editor closed). It removes
  the link, never your files.
- **Clean a PC** of old installs and projects: double-click `Tools\install\WebShip-Setup.cmd`, or run `Tools\install\Clean-WebShip.ps1` from an administrator PowerShell. It lists what
  it found and deletes only what you choose, for good.

## 3. WebShip in the Unreal editor

### The WebShip menu

The **WebShip** menu in the menu bar has seven sections. Every entry has a tooltip that says what it does.

| Section | Entries |
| --- | --- |
| **three.js / WebXR** | Export for three.js / WebXR (and preview) · Preview three.js in the browser · Preview three.js on Quest (Browser, WebXR) · Preview three.js on Quest (network, no cable) · Prepare web site folder (GitHub Pages)... |
| **Light baking** | Bake audit: what to keep out of the light bake · Apply bake audit advice · Open last bake audit report · Equalise lightmap density · Open lightmap quality report · Open bake report · Test bake (headless): copy the command · Lighting preset: (five presets) · Remove Twinmotion lighting... · Bake lighting now (in the editor) |
| **Grab and variants** | Make selected objects grabbable · Make selected objects not grabbable · Add variant group from selection (object + materials) · Undo last grab / variant change · Edit variants.json (rename groups, options, wildcards) |
| **Setup** | Open WebShip panel · New project from Twinmotion / SketchUp... · Import Twinmotion project into this project... · Import Datasmith file into this project... · Import Blender scene into this project... · Prepare the scene (optimize, light, bake)... · Check setup (doctor) · Rebuild panel (reset design) · Rebuild Niagara library |
| **Meta Quest 3** | Set up project for Quest... · Set up VR for this map · Build Quest APK (Development) · Build Quest APK (Shipping) · Install and launch on Quest · Check Quest connection |
| **Web** | Build web (Development) and play · Build web (Shipping) · Play last web build |
| **Help** | Open output folder · Open WebShip guide · Guide WebShip (français) · Open guide in web browser |

Short results appear as a notification in the corner of the editor and fade away. Errors, and results you must act
on (a command to paste, a restart), stay as a dialog. Long actions show a progress bar. Exports and builds run in
their own console window, so you can keep working in the editor.

### The WebShip panel

Open it with the **WebShip** button of the toolbar, or **WebShip ▸ Setup ▸ Open WebShip panel**. It is an editor tab
you can dock anywhere, and it follows the editor's theme. The main action of each card is the highlighted button. A
greyed-out button tells you why when you hover it. The status line at the bottom says when a build is running and
when it is done.

| Tab | What it shows | Buttons |
| --- | --- | --- |
| **Start** | The whole way in six numbered steps: import, best-quality area, prepare and bake, look and light, web export, headset. Each says where it stands (chapter 4) | **Import Datasmith file...**, **Use selection**, **Show area**, **Automatic**, **Prepare the scene**, **Resume**, **Lighting and bake**, **Open reports**, **Export + preview**, **Preview in browser**, **Show on Quest (network)** |
| **Setup** | The project, its map, whether it is set up for Quest; one status line each for the WebXR export, the Unreal web build, the Quest app and the headset (green ready, yellow warning, red blocks a build, grey optional and not set up). For WebXR, only the first line matters | **Details**, **Check again**, **Install missing tools...** (what the WebXR export lacks on this PC), **Set up project for Quest...**, **Open output folder** |
| **WebXR (three.js)** | The last export: size, date, map, variant groups, grabbable objects | **Export + preview**, **Preview in browser**, **Preview on Quest**, **Web site folder...** |
| **Quest APK** | The last Unreal Quest APK; a Development / Shipping choice | **Build APK**, **Install and launch**, **Check connection** |
| **Web** | The last Unreal web build; a Development / Shipping choice | **Build web**, **Play last build** |
| **VR interaction** | Whether the Quest APK has the current grab and variants | **Make grabbable**, **Not grabbable**, **Add variant group**, **Edit variants.json**, **Set up VR** |
| **Audits & Baking** | Five cards: **Lighting**, **Bake lighting** (with its **GPU Lightmass settings**), **Bake audit**, **Last bake**, **Test bake and lightmap quality** | **Apply lighting**, **Save settings**, **Reset to quality**, **Bake lighting**, **Run bake audit**, **Apply fixes**, **Open reports** |
| **Guide** | This manual, inside the editor | none |

The **Guide** tab shows this manual. At the top of the page, the **English / Français** switch changes its language.
To open it:

- **WebShip ▸ Help ▸ Open WebShip guide** opens the panel on its **Guide** tab, in the editor's language (French when the editor runs in French, English otherwise).
- **WebShip ▸ Help ▸ Guide WebShip (français)** opens it in French.
- **WebShip ▸ Help ▸ Open guide in web browser** opens both languages in your web browser, as a page you can keep, print or send (it is saved in the project's `Saved/WebShip/guide` folder).

When an update of WebShip adds widgets to the panel (for example the **Start** tab),
a panel built earlier does not have them yet: the Output Log names what is missing. **WebShip ▸ Setup ▸ Rebuild panel
(reset design)** adds them. It resets any restyling you did in the UMG designer, so it asks first.

### Where files go

| Folder | What is in it |
| --- | --- |
| `<Project>\WebShip\intake.json` | The project's WebShip settings (chapter 13) |
| `<Project>\WebShip\reports\` | One report per step: import, plan, materials, lighting, bake audit, bake report, lightmap quality, test bakes |
| `<Project>\WebShip\three\` | The web export (`ExportReport.txt` lists each step and its result) |
| `<Project>\WebShip\variants.json` | Grabbable objects and the variant menu |
| `<Project>\Saved\WebShip\` | Logs, the web site folder, Unreal APKs and web builds (**Open output folder**) |

## 4. From Twinmotion or SketchUp to Unreal

Unreal cannot read a `.tm` file and Twinmotion cannot be scripted, so you click Twinmotion's exporter once; WebShip
does the rest.

### Create the project

1. Start the intake: **WebShip ▸ Setup ▸ New project from Twinmotion / SketchUp...** from any project that has
   WebShip, or in PowerShell:

   ```powershell
   C:\WebShip\Tools\tm-intake.ps1 -Tm "D:\Scenes\MyScene.tm" -Projects D:\Projects
   ```

   Without `-Tm`, a file picker opens. `-Projects` is the folder the new project goes into. `-Name` gives the project
   another name.
2. **A SketchUp model** (`.skp`): Twinmotion starts empty with the model's path on the clipboard. Click **Import**,
   paste with **Ctrl+V**, **Open**, **Import**. When the import is done, WebShip puts the export folder on the
   clipboard: go on with step 3.
3. Twinmotion opens the scene with the export **folder** on the clipboard. In Twinmotion choose
   **File ▸ Export to Datasmith file ▸ Optimized**. Click the address bar, paste (**Ctrl+V**), press Enter (you are now inside the folder),
   type the project name as the file name, **Save**.
4. Wait. WebShip sees the export finish, checks it (missing files, huge meshes, decals, glass), creates the Unreal
   project, compiles it (a few minutes the first time), imports the scene into `/Game/Maps/<Name>` and opens the
   import report.

### The WebXR project template

Instead of the intake above, you can start from an empty project that is already set up for WebShip.

1. In Unreal's Project Browser choose **New Project ▸ WebShip ▸ WebXR (WebShip)** (it is also under **Architecture**).
   The **WebShip** tile appears once the installer has run (chapter 2); restart Unreal if it was open.
2. The new project already has what a WebShip project needs: **baked lighting** (lightmaps, no Lumen, no Nanite), a
   starter map with a small **test scene** (a pavilion of simple shapes on a ground) under the **day sky** shown as a
   ground-projected **HDRI backdrop** (bake and export it to see the whole route work; the machine self-test,
   `Tools\install\Test-WebShipMachine.ps1`, does exactly that), the **Datasmith** import tools, and no C++ (no Visual Studio needed). **Fab is
   turned off** in it, because a Fab plugin that the Epic Games Launcher updated apart from the engine stops Unreal from
   starting (chapter 15).
3. The first time the project opens, the WebShip panel opens too and says what to do: bring your scene in. It shows
   once; after the first import it is not shown again.
4. Bring the scene into **this** project, from **WebShip ▸ Setup**:
   - **Import Twinmotion project into this project...** picks a `.tm` file. WebShip exports it **by itself** from
     Twinmotion, in a console window of its own, then imports the result here. Save your scene and close Twinmotion
     first, and leave the mouse alone while it clicks (about a minute). It works on a copy of your `.tm`. Do it again
     after a change: the scene comes in as a new map (`<name>_2`), the earlier one stays.
   - **Import Datasmith file into this project...** picks a `.udatasmith` file you already exported. Keep its
     `_Assets` and `Content` folders next to it.

   Both run the same checks as a new project from the intake (missing files, huge meshes, decals, glass) and write the
   same import report.

**If WebShip says the scene may be too heavy.** Before the import it compares the scene with the memory your PC has
free. When it may not fit, a window names the heaviest groups (often trees) and asks **Import it anyway?** Answer **No**,
hide those groups in Twinmotion (hidden objects are not exported), save, then export and import again. The amount is a
rough estimate. If you answer Yes and memory runs out, Unreal closes and the import is lost.

**While Twinmotion exports.** The driver operates Twinmotion's own **File ▸ Export to Datasmith file ▸ Optimized** for
you: **it moves the mouse and types**. Leave mouse and keyboard alone for a few minutes, and do not use another
program on top of Twinmotion. The original `.tm` is never opened: the driver works on a copy.

**If a step fails** (Twinmotion shows a window the driver does not know, or the interface changed), the driver does not
give up: it asks **you** to click **File ▸ Export to Datasmith file ▸ Optimized** yourself, fills in the Save dialog,
checks the result and carries on with the import. Its screenshots are in
`<Project>\WebShip\twinmotion_export\<Name>\_driver`.

From here the preparation is the same as for a project made by the intake (next section).

### The Start tab: from the export to the headset with buttons

The first tab of the WebShip panel holds the whole way, one card per step. A greyed-out button says what it waits for.

1. **Import the scene.** In Twinmotion 2027.1, export by hand: **File ▸ Export to Datasmith file ▸ Optimized**, into a
   folder that contains an empty folder named `Content`. Then press **Import Datasmith file...** and pick the
   `.udatasmith`.
2. **Best-quality area.** Full detail, collision and sharp lightmaps are kept inside this area; around it, objects are
   simplified. Three ways to set it:
   - **In Twinmotion:** put a **box** around the building (Objects ▸ Primitives) and name it `WebShip_Area_15m`. The
     number is the margin in metres that WebShip adds around the box; without a number, the box itself is the area.
     The import reads the box, then removes it from the Unreal scene. Keep it visible when you export.
   - **In Unreal:** select the building, type a margin, press **Use selection**. If the scene came with a
     Twinmotion box, WebShip asks before it replaces the box's area.
   - **Automatic:** WebShip chooses from the cameras or the whole scene.

   **Choose where the visit starts (recommended).** Drag a **Player Start** (Place Actors ▸ Basic) onto the floor where the
   visitor should appear, blue arrow towards the first view, before you press Prepare. WebShip keeps it, and asks
   you first if it is outside the area. Without a box or a selection it also helps WebShip choose the area.

   **Show area** draws it in the viewport, seen from above. The **reduced ring** is the distance around the area where
   objects are kept but simplified; beyond it they are simplified most.
3. **Prepare and bake.** Choose the quality of the light bake and press **Prepare the scene**. WebShip saves your work,
   **closes Unreal**, runs every step below in its own window, then opens Unreal again and says how it went. If a step
   failed, the card names it and the reason: fix it and press **Resume**.
4. **Look and light.** Check the materials, the start point and the lamps. After a change: **Bake lighting**, then save
   the map.
5. **Web export.** **Export + preview** makes the web scene and opens it in the browser.
6. **Headset.** **Show on Quest (network)** opens a window with the address to type in the Quest Browser. Headset and PC
   must be on the same network. Accept the certificate warning (**Advanced ▸ Proceed**), then **ENTER VR**.

**The area is fixed once the scene is prepared,** because objects outside it were simplified. To change it, export
again from Twinmotion under another name and import that file.

### What Prepare does

The **Prepare the scene** button runs these steps. To run them without the panel, close the project's editor and use
PowerShell (chapter 14 lists the steps):

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all
```

| Step | What it does for you |
| --- | --- |
| **Plan** | Decides the scene type (interior, exterior, large site, product) and how far to optimise to fit the budgets. Read-only; the reasons are in `plan.md` |
| **Optimize** | Zones, levels of detail, huge meshes reduced, identical materials merged, vegetation culling |
| **Materials** | Twinmotion materials become light WebShip materials with the same textures and values; glass rule; your material reassignments (chapter 5) |
| **Impostors** | Far plants become textured cards (chapter 8) |
| **Lighting** | Sky, sun, exposure, bake volume (chapter 6) |
| **Audit** | The bake audit, which fixes what it safely can (chapter 7) |
| **Effects** | Fire, smoke, water and weather placed from the Twinmotion anchors (chapter 8) |
| **Start** | The player start: yours when you placed one, else below a Twinmotion camera or on the most open floor spot |
| **VR** | The Quest game mode and teleport area |
| **Ship** | An optimised copy of the map for builds, only when you edit with separate objects (chapter 13, `prep_stage`) |
| **Bake** and **Bake report** | The light bake and its summary (every scene type) |

`all` stops at the first step that fails; fix the problem, then resume with `-From <step>`. An interior takes about
30 to 45 minutes, most of it the bake.

**The scene type.** If WebShip guesses wrong, set it yourself in `intake.json`: `"profile": "interior"` and
`"profile_source": "user"`, then run the Plan step again. Every scene type is baked. To keep an open-air scene unbaked
(dynamic sun and sky), add `"exterior_mode": "dynamic"` under `"lighting"`.

**Check the look** in the editor: in the Outliner, right-click a Twinmotion camera ▸ **Pilot**.

## 4b. Preparing a Blender scene

A scene built in Blender goes through WebShip the way a Twinmotion scene does: the same preparation, the same bake,
the same web page and Quest app. Only the way in differs. This chapter is for the person who builds the scene in
Blender; the rest of the manual starts after the scene is in Unreal.

### What WebShip takes from Blender

WebShip does not read the `.blend` itself. The **WebShip for Blender** add-on, which runs inside Blender, writes the scene as a
**USD** file with its textures, plus a small companion file, `webship_blender.json`, for what USD cannot carry (roles,
lamp values, sounds, which materials were baked, lightmap sizes). WebShip imports the USD into Unreal as ordinary static
meshes, uses the lightmap UVs the add-on made (see Lightmap UVs), converts the lamps, and the usual steps run from there.

- **Blender 4.2 LTS or newer.** On 4.2 the exporter writes repeated objects (the same chair twenty times) as separate
  copies: the scene works but the files are bigger and the import slower. A newer Blender keeps them as one object
  placed many times.
- The add-on **never saves your `.blend`**: it works on a copy in memory and puts everything back.
- Not taken: animation, live link between Blender and Unreal, Blender-only render effects (volumes, EEVEE bloom), Grease
  Pencil, simulations. Rigged and curved objects are frozen (see below).

### Install the add-on

`Install-WebShip.ps1` does it (chapter 2): it installs Blender with winget when it is missing and puts the add-on into
every Blender 4.2 or newer it finds. Nothing to do if you ran the installer. If someone else ran it as administrator on this
PC, tick **WebShip** once in Blender: **Edit ▸ Preferences ▸ Add-ons**.

By hand, for one Blender:

1. Build the package from the toolkit's add-on folder (the zip must hold `blender_manifest.toml` at its top level):
   `blender -b --command extension build --source-dir C:\WebShip\Tools\blender\webship_export --output-filepath webship_export.zip`
2. In Blender: **Edit ▸ Preferences ▸ Get Extensions**, open the arrow menu at the top right, **Install from Disk**, pick the zip.

### Export from Blender

In the 3D Viewport, open the sidebar (**N**) and the **WebShip** tab. Choose an **output folder** and press
**Export for WebShip**. A message reports what was exported, frozen, and how many UV maps were added.

The folder gets: `<scene>.usdc`, `textures/`, `audio/` (speaker sounds), `webship_blender.json`, and
`export_report.md` / `export_report.json` (what was baked, frozen, given a UV map or skipped: read it).

Without opening Blender (what the batch does), the same export runs headless; `-Y` keeps scripts inside a downloaded
`.blend` from running by themselves:

```powershell
blender -b -Y D:\Scenes\Loft.blend --python C:\WebShip\Tools\blender\export_blend.py -- --out D:\Exports\Loft
```

Options after `--`: `--scene <name>`, `--no-bake` (skip the material bake), `--bake-variants N`, `--bake-cache <folder>`,
`--bake-device AUTO|GPU|CPU`, `--lightmap-settings <interior|exterior|large_site|product or a profile .json>`,
`--no-lightmap-uvs` (see Lightmap UVs below). The last line it prints is `WEBSHIP_BLENDER_EXPORT PASS` or `FAIL` with the
reason.

### How the scene looks on the web

The web page shows a Blender scene **the way Blender displays it**: the export records the scene's colour management
(**Render Properties ▸ Color Management**: view transform such as Standard, Filmic or AgX, look, exposure, gamma, curves,
white balance) and Blender itself turns it into a small colour table, `look_lut.png`, that the viewer applies to every
pixel, on the desktop and in the headset alike. The brightness is Blender's exposure, fixed, as in your render: the
viewer's automatic exposure is off for these scenes. Twinmotion and Unreal scenes keep their usual filmic look.

- Set the look you want in Blender before exporting; there is nothing to set in WebShip.
- The **compositor is not reproduced** (glare, vignette, colour grading nodes): the export report lists what it found.
  Grade with the view transform, look and curves instead if the web page must show it.
- To compare with the old look, add `?look=aces` to the page's address; `?autoexp=1` brings automatic exposure back.
- An export made before this existed has no look: export again, or run `Tools\blender\look_blend.py` on the `.blend`
  (Tools/blender/README.md).

### What to do in Blender

- **Metric units.** Set the scene's unit system to Metric with unit scale 1 (**Scene Properties ▸ Units**) and model at
  real size: the player's height, the doors and the teleport rely on metres.
- **Principled BSDF when you can.** A Principled BSDF fed by image textures goes out as it is, and is what the viewer
  shows most faithfully. **Any other material is baked automatically**: the add-on renders it in Cycles into plain
  textures (base colour, roughness, metallic, normal, emission, opacity) and exports a Principled material using them. You
  do not have to rebuild old node setups. Things worth knowing:
  - A shiny (Glossy) closure becomes **metal only when its colour is bright**; a black glossy plastic stays plastic and
    chrome is metal.
  - **Per-object variation** (a node using the object's Random, Location or Color, or an attribute) is kept in at most 4
    variants per group of identical objects, each baked once; instanced collections get one copy per variant. Raise it
    with `--bake-variants` if four is too few.
  - Bakes are kept in a cache, so a second export of the same scene is much faster.
  - A material that cannot be baked (no UVs to bake on, a volume) falls back to its base colour and is listed in the report.
- **UV maps.** A mesh with none gets one automatically (smart UV project); the bake and the lightmaps need it. Make your
  own for anything where the texture layout matters.
- **Rigs, shape keys, hooks, lattices, curves, text.** They are **frozen** at the current frame into plain meshes
  (armatures and lattices are left out). Animation is not exported: pose the scene at the frame you want first.
- **Linked libraries.** If the `.blend` links other files (a linked asset library) and one cannot be found, the export
  **stops** with the list of missing files: restore them, or **File ▸ External Data ▸ Find Missing Files**, and export
  again. Nothing is half-exported.
- **Cameras.** Every camera exports. The scene's **active camera** is the start point; the others become tour stops.
  Put it where the visitor should stand, at eye height.
- **Speakers.** Blender **Speaker** objects (with a sound, packed or on disk) become ambient sounds: the sound file is
  copied into the project, played in the web viewer and the Quest app, and fades out at the speaker's maximum
  distance (15 m when none is set). A speaker with no sound is reported and skipped. Use WAV for the sound you also want
  to hear in the Unreal editor.
- **Hidden objects.** Objects hidden in the viewport or switched off for rendering are not exported.

### Lightmap UVs

Baked light is stored in a second UV map with no overlapping parts: the **lightmap UVs**. The add-on makes it at
export, as a UV map named **wsLightmap** on every mesh, and WebShip's import uses it as the lightmap channel in Unreal
instead of generating one. The light is then baked into the layout made in Blender (by Lightmass today, by Cycles
later), and the same layout reaches the web page.

- **Size.** Each mesh gets a lightmap resolution from the scene profile's texel density, the rule WebShip's lighting
  step uses (interior: walls and floors 2 m or more at 16-40 texels per metre, smaller objects at 8-20). The parts are
  kept **2 texels apart** at the smallest size any copy of that mesh gets, and the result is checked texel by texel,
  in Blender and again on the exported USD.
- **Objects placed many times share one layout** (twenty chairs, one lightmap UV map).
- **Modifiers that copy faces** (Array, Mirror, Solidify, Geometry Nodes, Boolean...) would stack copies on the same
  spot: such objects are frozen at export, so every copy gets its own space. Subdivision and deforming modifiers stay;
  a Subdivision Surface is exported **applied at its Render level** (what Cycles renders), so a high Render level adds
  triangles to the web scene: lower it on small props if the import report shows too many.
- **How a layout is made.** Each mesh is tried several ways (an automatic unwrap, its own texture UV map repacked, one
  square per face) and the cleanest layout that uses the most of the square wins. A mesh made of hundreds of small
  pieces (text, a crumpled sheet) gets more texels when its pieces need them.
- **Linked library meshes** are exported from a local copy (the library files are not touched).
- A mesh the add-on cannot lay out cleanly gets no wsLightmap: Unreal generates its lightmap UVs as before, and the
  export report lists it under **Lightmap UVs**.

To see or edit the layout, press **Make lightmap UVs** in the **WebShip** tab (choose the density under **Lightmaps**:
Interior, Exterior, Large site, Product): every mesh gets wsLightmap in the open file, which you can look at in the UV
Editor, adjust and save. The export keeps a wsLightmap that still has no overlap at its size and makes the others
again. Do not give your own texture UV map the name wsLightmap.

Turning it off: `--no-lightmap-uvs` on the headless export (or `blender_intake.py`), or `"blender_lightmap_uvs":
false` in the `"lighting"` block of `intake.json` before the import (the wsLightmap UVs are then ignored and Unreal
generates every lightmap channel).

### Baking the lighting in Cycles

The add-on can bake the scene's own lighting (your lamps, sun, world and emissive portals) with **Cycles** into
lightmaps that use the same wsLightmap layout, and the web export can ship them in place of Unreal's (see "Cycles
lightmaps on the web page" below).

In the **WebShip** tab, choose the **Bake** settings and press **Bake lighting (Cycles)**. The bake runs in a second
Blender in the background, on a saved copy of the file: your scene is not changed, you can keep working, and the status
bar shows the progress. The result goes into `<output folder>\cycles`.

| Bake | Samples | For |
| --- | --- | --- |
| Scene render (default) | your render's | the bake you ship, made with your own Render Properties, with the light's direction (below) |
| Preview | 64 | a quick look, judging lightmap sizes (minutes) |
| Production | 512 | a fixed quality, with the light's direction |
| Final | 2048 | the highest fixed quality, with the light's direction |

**Scene render** bakes with what you set in **Render Properties**, the way your F12 render is made: the samples, the
device (GPU or CPU, and the GPU type chosen in Blender's preferences), denoising on or off, the light paths (total,
diffuse, glossy, transmission and transparent bounces), the clamps, caustics and Filter Glossy. The panel lists them
under the choice; change them in Render Properties, not in the panel. Two differences with a render: a bake has no
adaptive sampling, so every texel takes your maximum samples (the noise threshold and minimum samples are for camera
renders only), and denoising is done per lightmap part by the bake itself, not by the render's denoiser. With Preview,
Production or Final the samples and denoising come from the preset; the light paths and clamps are always your scene's.

What it does: every placement of an object gets its own square in the lightmap atlas, even when twenty chairs share
one mesh and one layout; Cycles bakes the light falling on each surface (without the surface's colour, so textures stay
sharp); the result is denoised, the gaps around each part are filled so no black creeps in at the edges, and texels
buried inside other objects (a table leg in the floor) are filled from their neighbours. Glass, lamps and portals are
not lightmapped but still light and shadow the room. Normal maps are left out of this bake.

Production and Final also record **where the light comes from** at every texel: Cycles bakes the light three more times
with the surface turned a little (45 degrees) in three directions, and the difference tells which way the light leans.
On the web page a normal-mapped wall, floor or desk then catches more light on the bumps that face the light and less on
the others, and rough surfaces get a soft highlight from that direction. It takes about three times as long as the
light alone (the Classroom: 85 s instead of 28 s) and adds about 1 MB to the download.

Each part of an object (each island of its lightmap layout) is denoised on its own, so no part takes light from its
neighbour in the atlas.

Very small objects (under 10 cm across: thumbtacks, chair feet, paper balls, small hardware) get no square in the
atlas: their light is measured in the same bake and kept as one colour plus the direction it comes from, so they are
lit from above and darker underneath like the rest, and the atlas keeps its texels for the larger surfaces.

The `cycles` folder gets `lightmaps\WSLM_<n>.exr` (the atlases, linear), `WSLM_<n>_preview.png` (a viewable version),
`WSLM_<n>_mask.png` (the texels a surface covers), `WSLM_<n>_dir.exr` (the light's direction, Production and Final)
and `bake.json` (every placement's square, the bake's settings, times,
device, quality scores and warnings).

Without opening Blender:

```powershell
blender -b -Y D:\Scenes\Loft.blend --python C:\WebShip\Tools\blender\bake_blend.py -- D:\Exports\Loft\bake_job.json
```

The job file names at least the output folder: `{"out_dir": "D:\\Exports\\Loft\\cycles"}` (the scene's render
settings) or `{"out_dir": "...", "preset": "production"}`; other keys (`atlas_max`, the largest atlas side, 2048 by
default; `texel_budget`; `lightmaps`, the density profile; `device`; `compute_type`, the GPU type: a background Blender
does not read your preferences) are listed in `Tools\blender\README.md`. The last line is `WEBSHIP_BLENDER_LIGHTBAKE
PASS` or `FAIL` with the reason. The bake uses the graphics card when there is one (OptiX, else CUDA) and says which;
`bake.json` records the samples, light paths and clamps it used and where each came from.

### Cycles lightmaps on the web page

To ship the Cycles light instead of Unreal's, set the baker in the project's `WebShip\intake.json` (edit it with a text
editor that saves UTF-8 without BOM):

```json
"lighting": { "baker": "cycles", "cycles": { "preset": "scene" } }
```

`"scene"` (also what a Blender import writes, and what an absent preset means) bakes with the render settings the
add-on's export recorded in `webship_blender.json`; `"preview"`, `"production"` or `"final"` use that preset instead.

The default stays `"lightmass"` for now. With `"cycles"`, the web export gets one more step, **cyclesmaps**, right after
the lit scene is exported: it bakes in Blender when there is no bake yet or when the `.blend` or the `cycles` settings
changed (in `<project>\WebShip\cycles\`), then puts the Cycles lightmaps into the exported scene in Unreal's own
lightmap format, so the web page and the Quest app show them with nothing else to change. It needs the `.blend` the
scene came from (`source_blend`, written by the Blender import, or `"blend"` inside `"cycles"`) and Blender 4.2 or newer.
When the scene was exported with the add-on, the bake reuses the export's lightmap UVs and skips most of that work.

Each object of the Unreal level is matched to its Cycles square by position, shape and lightmap UVs. An object that
does not match (for example one whose lightmap UVs Unreal made itself) keeps its Unreal lightmap, so nothing is left
unlit; the list and the reason for each is in `WebShip\three\cyclesmaps.json`, and the step's result line counts them.
Glass and objects that only glow (lamp shades) get no light in a Cycles bake: on the web page they show their own glass
or glowing material, with no lightmap. Objects hidden from the camera in Blender (a window's light portal) are not
drawn. With the Cycles baker, the bake audit no longer turns small objects into volumetric-lit ones nor remakes
their lightmap UVs (each of them has its own Cycles square); it still lists them.
The Unreal export is kept as `scene_lightmass.glb`; set the baker back to `"lightmass"` and run the step (or the whole
export) to go back. Cycles lightmaps are already denoised, so the export's own lightmap denoiser is skipped unless
`"web": {"denoise": true}`.

Not yet: light switches. To compare without the light's direction on the web page, add `?lmdir=0` to the page's address
(`?shspec=0` turns off only the soft highlight it gives rough surfaces).

### Reflections from Blender

Glossy surfaces (varnished desks, chrome, a polished floor) reflect **reflection probes**: points in the scene that
record what they see all around. For a Blender scene the web export places them and, with the Cycles baker, renders
what each one sees in Cycles, so the reflections show the room as Cycles lights it: lamps, sun, other glossy surfaces.

- **Where.** If your scene has **light probes** (Add ▸ Light Probe ▸ **Sphere**), WebShip uses them: the probe's position,
  its **influence** (box or ellipsoid, scaled with the object) and, when **Custom Parallax** is on, its parallax shape.
  Put one in the middle of each room at eye height and size its influence to the room. Without any, WebShip finds the
  rooms itself from the floors and walls (one probe per room, more along a long room or over open ground) and the
  reflections are corrected to each room's walls. Plants and people (by their role) do not count as walls.
- **When.** The web export's step **blenderprobes** does it after the probes step, in a background Blender, and again
  only when the `.blend` changed. With `"baker": "cycles"` it also renders the probes (a few seconds each on a GPU,
  about 1.4 MB per probe on the web page and 0.35 MB on the Quest); with `"lightmass"` it only places them and the
  page draws them itself. Settings go in `intake.json` `"lighting": {"probes": {...}}`: `"bake": true|false`,
  `"samples"` (256), `"place": {"spacing_m": 8, "max_probes": 32}`.
- **Checking.** `?bprobes=0` on the page's address shows the reflections without them, `?bprobes=place` with the
  placement only. A Twinmotion or Unreal scene is not affected.

### Roles: telling WebShip what an object is

Give an object a **role** in one of two ways: put it in a collection whose **name contains** the role word
(`hide`, `glass`, `vegetation`, `people`, `grabbable`, `backdrop`; the nearest collection wins), or add a custom
property **`webship_role`** to the object with that word as its value (`none` cancels a role the collection gave). The
role of an instanced collection covers everything it brings.

| Role | What it does today |
| --- | --- |
| `grabbable` | The object can be picked up in the web viewer and the Quest app (added to `variants.json`; it is left out of collision) |
| `hide` | The object is **not imported**: scaffolding, reference meshes, anything not part of the show |
| `glass`, `vegetation`, `people`, `backdrop` | Only **tagged** for now (`webship-role-<role>` on the actor), so a later step or you can find them. WebShip already finds glass and plants from their materials, and a backdrop from its size |

### Variants: material choices and grabbable objects

The web viewer's menu (and the Quest app) can switch a surface between materials, and visitors can pick up small
objects. For a Blender scene you set both up in Blender, in the sidebar's **WebShip** tab, section **Variants**; they are
saved in the `.blend` and reach `<Project>\WebShip\variants.json` when the scene is imported (chapter 8, "Grab and
variants", says how the menu works).

| Button | How |
| --- | --- |
| **Add group from selection** | Select the object and, in its material slots, the material to swap (the floor's, the sofa's fabric). Every surface wearing that material changes together. The group is named after the material; rename it in the list. Its first option, **Original**, is the material as it is |
| **Add** (beside a material picker) | Adds the picked material as an option. It does not have to be on any object |
| **Add from selected objects** | Adds the materials of the selected objects as options |
| Arrows, **-**, tick | Reorder, remove, and **Set as default**: the option shown when the scene opens |
| **Grabbable on / off** | Makes the selected objects grabbable in VR, or not. You can also type a wildcard in the list (`Cup*`) |

The baked lighting stays when a visitor switches: the light is baked on the surface, the material only changes its
colour and shine. Procedural materials are baked to textures like the scene's own. An option material that is on no
object still travels: the export carries it on a small hidden sample that never shows. A scene that came from Unreal
through `from_webship.py` keeps the Unreal project's groups and grabbable objects here, ready to edit.

### Lights and the sky

Blender's lamp numbers (watts) are not Unreal's. The import converts each lamp in one documented way, by default
**keeping every lamp's strength relative to Blender's sun**, with Blender's sun landing on WebShip's sun: the scene
keeps the balance you built, and an interior is not white-clipped. Types come through as point, spot, rectangle (area)
and directional (sun) lights, with their colour, cone and size.

**The sun and the sky come from WebShip's lighting preset** (chapter 6), not from Blender: Blender's world and sun are
removed so the preset drives them. Set these in the `"lighting"` block of `intake.json` (chapter 13) before the import:

| Key | Effect |
| --- | --- |
| `"blender_light_units"` | `"sun_matched"` (default, above); `"spec"`: watts times 683, the physical reading, bright (for a scene whose sun is also kept and exposure set by hand); `"scene"`: watts taken as lumens, lux for the sun |
| `"keep_blender_sun"`: `true` | Keep Blender's sun instead of WebShip's |
| `"drop_blender_lights"`: `["Name", ...]` | Remove these Blender lamps at import |

**Sky stand-ins.** An interior is often lit in Blender by a big area light outside the window that fakes the sky. WebShip's
own sky already lights the room, so that lamp counts twice and the room comes out too bright. List its Blender name in
`drop_blender_lights`. From the command line the same is `--drop-blender-light <name>` (repeatable).

### Bring it into Unreal

Three ways, all ending in the same project; Blender 4.2 or newer must be on the PC (the installer sets it up).

1. **From a new project.** Create a project from **New Project ▸ WebShip ▸ WebXR (WebShip)**. At first open, a
   message tells you to bring the scene in: choose **WebShip ▸ Setup ▸ Import Blender scene into this
   project...** and pick the `.blend`. A `.usd` / `.usdc` you already exported is imported straight away.
2. **In any WebShip project:** the same menu entry. Blender exports in its own console window (a few minutes, up to
   several for a big scene), then the editor imports the result into a new map and opens the import report.
3. **From PowerShell**, creating the project for you (with the engine's Python, as for the Twinmotion intake):

   ```powershell
   & "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe" `
       C:\WebShip\Tools\blender_intake.py D:\Scenes\Loft.blend --name Loft --drop-blender-light exterior_fillLight
   ```

   `--help` lists the options: `--out` chooses the export folder, `--blender` the Blender to use, `--project` imports
   into an existing project (closed), `--replace` replaces an earlier import of the same name.

After the import, run the steps from **Lighting** on, as for any scene (chapter 4, "What happens next"):
`tm-step.ps1 -Project <folder> -Step all -From lighting`. Check the look in the
editor; the import report lists what was converted, tagged, dropped and played.

An older project made before Blender support may stop at import saying the **USDImporter** plugin is not enabled. The
import enables it in the project's `.uproject` itself; restart the editor if it was open.

**In a batch.** Put the `.blend` as `tm` in the batch file (chapter 14); Blender exports headless, then the same chain runs.
Add `"intake": {"lighting": {"drop_blender_lights": ["Name"]}}` to the job for a sky stand-in. A `.blend` dropped in the
`inbox` folder is picked up alone: use a job file when it links other files.

### If something is off

| Symptom | What to do |
| --- | --- |
| The **WebShip** tab is not in Blender's sidebar | The add-on is not installed or not enabled: run `Install-WebShip.ps1`, or install it from disk (above), then **Edit ▸ Preferences ▸ Get Extensions** and make sure it is on. Press **N** in the 3D Viewport |
| The export stops with "Missing linked libraries" | Restore the linked files, or **File ▸ External Data ▸ Find Missing Files**, export again |
| Blender is "not found" | Install Blender 4.2+ (`winget install --id BlenderFoundation.Blender --exact`), or set `blender_exe` in `%ProgramData%\WebShip\machine.json` |
| No sound | The speaker has no sound file or it was not found (see the export report). Play WAV files; check the file is where the report says |
| Walls look patchy or flat | The material was not a Principled BSDF and the bake could not follow a complex node setup: read the report's material list; make that material a Principled BSDF with image textures and export again |
| The room is too dark | Lamps carried over weak: set `"blender_light_units": "spec"` and re-import, or raise **Exposure** in the Lighting card (chapter 6) |
| The room is too bright | A sky stand-in lamp: put its name in `drop_blender_lights` and re-import |
| Objects missing | They were hidden in Blender, or have the role `hide` |
| "USDImporter" not enabled | See above: older project; the import turns it on, then restart the editor |
| A big scene takes very long | Material baking dominates: the second export reuses the cache; use `--no-bake` for a quick test (materials fall back to their colour) |
| The bake warns "Lightmap UV are overlapping" on a Blender mesh | Read **Lightmap UVs** in the export report: a mesh listed there got no wsLightmap and Unreal generated its UVs. Press **Make lightmap UVs**, check that mesh in the UV Editor (overlapping parts, thousands of tiny pieces), simplify or unwrap it yourself into wsLightmap, export again |

## 5. Materials and glass

The **Materials** step replaces Twinmotion's heavy master materials with light WebShip materials that keep the same
textures, colours and tiling. A copy of the imported content is kept first in `<Project>\Saved\WebShipBackup\`. The
report `reports\materials.md` lists what changed.

### Glass

Twinmotion models glazing as thin single sheets with no thickness. WebShip's glass rule makes them read as real glass:

- **Two-sided when needed:** a pane that is a single sheet is drawn from both sides, so a glass wall no longer vanishes
  when seen from behind. A closed glass slab stays one-sided.
- **See-through:** clear (untinted) glass is limited to 15 % opacity; invisible glass (opacity 0) is raised to 5 %.
  Tinted glass and water keep their own opacity.
- **Reflects like glass:** a normal glass reflection strength, rising at grazing angles but not into a mirror.
- **In the bake:** clear glass casts no shadow, dark glass a grey one. Bake again after a change.

The web viewer receives the same information, so glass looks the same there. In the viewer, visitors can also try
glass tints (chapter 11). To change the rule for one project, edit `"materials": {"glass": {...}}` in `intake.json`
(chapter 13): `two_sided` (`auto`, `all` or `none`), `min_opacity`, `max_opacity`, `specular`, `fresnel`.

### One object, one material: reassignment presets

A Twinmotion or SketchUp object often arrives made of several unrelated materials: a greenhouse frame may come in as
a mirror chrome, a car paint and a default grey, so its beams look white, green or black depending on the angle. You
fix it once, in the project's settings, by reassigning materials by name:

```json
"materials": {
  "assign": {
    "Silver": "white_aluminium",
    "Car_paint_Black_Matte_2": "white_aluminium",
    "Default_material": "white_aluminium"
  }
}
```

- The **names** on the left are the material names as the Materials report and the export show them.
- The **targets** are one of WebShip's presets, or the path of one of your own materials (`/Game/...`):

| Preset | Look |
| --- | --- |
| `white_aluminium` | White painted metal (lacquered frame): looks the same from every angle |
| `brushed_aluminium` | Bare brushed metal |
| `black_matte` | Matte black |

Every mesh and override in the map that uses a named material is re-pointed, at each run of the Materials step, so it
survives a re-run. A re-import brings the old materials back, and the next Materials run assigns them again. A
misspelt preset stops the step with a message rather than silently keeping the old material.

## 6. Lighting: sky, HDRI, backdrop and sun

### The Lighting card

Open the panel's **Audits & Baking** tab. The first card, **Lighting**, chooses the sky and sun for the next lighting
setup:

| Row | Choices |
| --- | --- |
| **Sky** | **Automatic backdrop** (the default when the scene brings no sky; its label names the preset it last chose) · **Engine sky** · a lighting preset · **Twinmotion HDRI** (the scene's own sky image, when it had one) · **Poly Haven...** · **Custom .hdr...** |
| **Backdrop** | **Auto** · **Ground-projected** · **Plain dome** |
| **Sun** | **Twinmotion date and site** · **Aligned to the HDRI sun** · **Default** · **Hand-set (keep)** (appears when you set the sun by hand in `intake.json`) |
| **Exposure (EV)** | A number from -10 to 10 (higher is brighter). Left as shown, a newly chosen sky brings its own exposure |
| **Sky rotation (deg)** | A number; blank = automatic (the sky turns so its sun matches the scene's sun) |

Press **Apply lighting**. The lighting setup runs again on the open map (one undo step, the map is saved), and the
**Current** row shows what it used. Only an impossible combination is refused, with the reason (for example the date's
sun when the scene has no date and site). Then bake (chapter 7) if the map is baked. An exterior with dynamic light
shows the change at once.

### Lighting presets

Five presets, each a bundled sky image (Poly Haven, CC0) with its sun, exposure and lamps. Pick one in the **Sky** row,
or use **WebShip ▸ Light baking ▸ Lighting preset: ...**:

| Preset | Use |
| --- | --- |
| **Day, partly cloudy** | The everyday daylight |
| **Day, clear sky** | Strong sun, blue sky |
| **Overcast (soft, no hard shadows)** | Soft, even light |
| **Golden hour (low warm sun)** | Low warm sun, long shadows |
| **Night (Twinmotion lamps on)** | No sun; the Twinmotion lamps light the bake |

**Remove Twinmotion lighting...** deletes the lamps, sun, sky light, fog and post-process volumes the import brought
(everything not made by WebShip), in one undo step. Use it when you want only WebShip's sky and sun.

### A Poly Haven HDRI

Choose **Sky ▸ Poly Haven...** and press **Apply lighting**. The panel's **Guide** tab turns into a gallery of Poly
Haven's HDRIs (all free, CC0): thumbnails, a search box (name, tag, author), a category filter and the **Resolution**
(1k, **2k** by default, 4k; a larger file gives a sharper sky and a slower import). Click an image: WebShip downloads it
into `<Project>\WebShip\hdri\`, checks it, finds its sun, adds the photographer to the viewer's Credits page, applies it
with the card's sun, exposure, rotation and backdrop, and returns to the **Audits & Baking** tab. The Sky row then shows
**Poly Haven: <name> (2k)**.

- A file already downloaded is not downloaded again.
- Without a network nothing changes, and one message says so. The list is kept for 12 hours, so it still browses
  offline once seen.
- When the panel is closed, the gallery opens in your web browser instead.
- Images marked **sky only** have no ground in the photo (the bundled presets are such skies).

### The backdrop

The backdrop projects the sky image onto the ground around the building: the lower half of the photo becomes a ground
seen in perspective from where visitors stand, instead of a picture at infinity.

- **Auto** (default): projected for a photo with a real ground (most Poly Haven images, your own file), not for a
  sky-only image, a preset or the Twinmotion sky. The automatic backdrop is always projected.
- **Ground-projected:** always (a sky-only image gets WebShip's synthetic ground).
- **Plain dome:** never.

WebShip centres the projection on the main building and finds its radius and height by itself. The values are stored
in `intake.json` under `"lighting"` ▸ `"backdrop"`; edit them there and the next run keeps yours. The web viewer shows
the same projection.

### The sun

- **Twinmotion date and site:** the sun is aimed from the scene's date, time and geographic location, as in Twinmotion.
  A night date switches it off. If the time zone or north direction is wrong, set `utc_offset_hours` or `north_yaw` in
  `"lighting"` (chapter 13).
- **Aligned to the HDRI sun:** the sun follows the sun visible in the sky image.
- **Default:** WebShip's default sun, 40 degrees high.

The sky always turns so that its sun sits under the scene's sun. To turn it yourself, type an angle in **Sky rotation
(deg)**.

## 7. Baking the light

On the web and on the Quest there is no real-time bounce light: **all the soft indirect light comes from the bake**.
An unbaked map exports flat and dark. Lights must be **Static** or **Stationary**; a **Movable** light never bakes.

### Bake from the panel

In the **Audits & Baking** tab, the **Bake lighting** card:

1. **Lightmass**: **Auto (GPU first)** (the default), **CPU Lightmass** or **GPU Lightmass**.
2. **Quality**: **Preview**, **Medium**, **High** or **Production** (use Production for the final bake).
3. Press **Bake lighting**. The line above the button says which baker will run, and why.

How **Auto** decides: GPU Lightmass when this PC has an NVIDIA RTX card (8 GB or more), can build WebShip's fixed copy
of GPU Lightmass (Visual Studio, about 2 minutes once; not needed since the 5.9 hotfix of 2026-12-14, whose own GPU
Lightmass has the fix), and the map fits the card's memory (a size check). Otherwise,
CPU Lightmass. If a GPU bake fails (out of video memory, driver reset, crash), the same map is baked again on the CPU at
the same quality, and the message says why. A bake never just stops.

GPU Lightmass needs an editor opened with it. When this editor was opened without it, **Bake lighting** offers to save,
close and reopen the editor with GPU Lightmass; press **Bake lighting** again when it is back. With **Auto**, answering
**No** bakes on the CPU here instead. The first time, the project's Windows shaders recompile once (several minutes).
**Save the map after a GPU bake.**

**WebShip ▸ Light baking ▸ Bake lighting now (in the editor)** is the quick route: CPU, Production quality, here and
now. With the editor closed, `tm-step.ps1 -Step bake` does the same headless, GPU first.

### GPU Lightmass settings

Under the Lightmass and Quality boxes, the **GPU Lightmass settings** show the values the next GPU bake will use at the
chosen quality. Each row has a short note saying what it trades. The section is greyed out when **CPU Lightmass** is
chosen.

| Setting | What it trades | Interior (typical) | Exterior (typical) |
| --- | --- | --- | --- |
| **GI samples** | Noise in the bounce light against bake time | the quality's (2048+ for dark, blotchy rooms) | the quality's |
| **Shadow samples** | Smoothness of soft shadow edges | the quality's | the quality's |
| **Irradiance cache** | On: brighter, faster bounce light, slight bias | On | Off |
| **Cache quality** | Fewer blotches in dim corners against time | 256 or more | (cache off) |
| **Cache cell size** | Smaller: finer bounce detail, fewer leaks, slower | 32 (16 for small rooms) | (cache off) |
| **Corner rejection** | Higher: fewer leaks in corners, more noise | 1 to 2 | (cache off) |
| **Leak prevention** | Stops light leaking under walls; more fireflies | On when light leaks | Off |
| **Ray guiding** | Rooms lit through windows converge faster | On for window-lit rooms | Off |
| **Denoiser** | Intel OIDN: clean; Firefly removal only: keeps grain; None: raw | Intel OIDN | Intel OIDN |
| **Volumetric quality** | Light on moving objects and plants | the quality's | the quality's |
| **Volumetric cell (cm)** | Blank: the world's setting. Halving it can cost 8x memory and time | blank | blank, or 200+ on a big site |
| **Compress lightmaps** | Auto: the bake's choice. Off: no block artefacts, 4x on disk | Auto | Auto |

- **Changing a value pins it**: the note says "Pinned". The four sample counts are pinned for the chosen quality only,
  so Preview stays fast after you raise Production. The other settings are pinned for every quality. Typing the
  quality's own value back unpins it.
- **Save settings** (or **Bake lighting**) writes them to `intake.json`; the headless bake reads the same values. A
  value out of range is refused with one message naming every wrong box, and nothing is saved.
- **Reset to quality** removes all your pins at once.

### The bake audit: check before you bake

A Production bake takes 20 minutes to 2 hours. The bake audit finds, in a few minutes, what would make it slow or ugly:
instanced grass that would get one lightmap per blade cluster, soda cans with their own lightmap, overlapping or broken
lightmap UVs, mirrored objects that bake black, compressed lightmaps that show blocks on the web.

- **Run bake audit** (panel) or **WebShip ▸ Light baking ▸ Bake audit: what to keep out of the light bake**: lists the
  problems, selects the objects concerned and writes `reports\bake_audit.md`. **It changes nothing.**
- **Apply fixes** or **Apply bake audit advice**: applies the safe changes (asks first, one undo step). Then bake again.
- **Open reports** or **Open last bake audit report**: each finding with its reason and the advised change.

Severities: `info` (worth knowing), `warn` (will look wrong or cost a lot; WebShip fixes it when it can), `fail` (only
the **source model** can fix it). The `fail` rows are listed under **Fix in the source**: a mirrored object (negative
scale), a mesh mostly made of degenerate triangles, lightmap UVs no regeneration could repair. Fix them in Twinmotion or
SketchUp and import again.

When run as the **Audit** step of `tm-step.ps1 -Step all`, the audit applies every safe fix itself and stops the run
only on "Fix in the source", before the long bake.

**Equalise lightmap density** sets each object's lightmap resolution so Unreal's **Lightmap Density** view shows it
green (asks first, one undo step). Use it after the audit, before the bake.

### Reports and the test bake

| Report | Menu entry | What it says |
| --- | --- | --- |
| `bake_report.md` | **Open bake report** | Result, Lightmass time, lightmap sizes, meshes Lightmass warned about |
| `bake_quality.md` | **Open lightmap quality report** | How well the lightmaps are used: wasted texels, black areas, noise, blockiness, per mesh. Written by each web export |
| `bake_audit.md` | **Open last bake audit report** | The audit's findings |

The panel's **Last bake** card shows the same facts (Lightmass time, lightmaps, BuiltData asset size, UV overlap,
engine warnings left) without opening a file.

**The test bake** tries settings quickly: it bakes a **copy** of your map at Preview quality, scores it and keeps it as a
numbered run. Your map is never touched. **WebShip ▸ Light baking ▸ Test bake (headless): copy the command** puts the
command on the clipboard; close the editor and paste it into PowerShell. Change one thing, test bake again, then
compare two runs with `tm-step.ps1 -Project <folder> -Step testbake -Compare 1,2`. The **Test bake and lightmap quality**
card shows the last run. When the numbers are right, run the Production bake.

To make the test bake a gate before every Production bake, set `"lighting": {"bake_gate": "measured"}` in
`intake.json`: `-Step all` then stops when the Preview lightmaps are too black or too noisy.

## 8. Plants, effects, interaction and light switches

### Plants

- **Leaves are cut out** of their cards (from the colour texture's transparency), on the Unreal side and on the web.
- **Impostors:** the **Impostors** step gives every plant of 5,000 triangles or more a far version made of three crossed
  cards textured with renders of the plant. This is for the Unreal builds; the web export has its own impostors.
- On the web, leaves are lit through by the sun and take their ambient light from where they stand (darker under a
  canopy). Grass thins out with distance on the Quest.
- The bake audit keeps instanced grass and plants out of the lightmaps: they are lit by the volumetric lightmap instead.

### Effects

The **Effects** step reads the Twinmotion effect anchors and places one Niagara effect per anchor from WebShip's library
of 13: fire, candle, smoke, steam, water jet, fountain, waterfall, fog, dust, falling leaves, confetti, rain, snow. Fire
and candles also get a small light. The effects are copied into your project (**Content ▸ WebShip ▸ FX**), so commit
them with the project.

- **Change one effect:** select it, **Details ▸ User Parameters**: `Colour`, `SpawnRate`, `Size` (metres), `Speed` (m/s).
- **Your own system for a type:** save it as `/Game/WebShip/FX/<the same name>` (for example `/Game/WebShip/FX/NS_Fire`)
  and run the Effects step again; WebShip never replaces it.
- **WebShip ▸ Setup ▸ Rebuild Niagara library** rebuilds the plugin's 13 systems. It refuses while the open map has
  unsaved changes.
- The web viewer draws its own particles from the same anchors.

The effects are a starting point (plain round sprites): make your own when an effect matters for a project.

### Sounds

Twinmotion's sound emitters come through too. The Datasmith export drops them (they arrive as empty markers), so WebShip
reads the project's **.tm** to learn which sound each marker is, and its volume and range. Each distinct sound becomes a
WAV in the project (`WebShip/audio/`), a looping sound asset under **Content ▸ WebShip ▸ Audio**, and one ambient
sound actor per emitter (`WS_Sound_<name>`) that fades out at the emitter's range. The web export plays the same
files from `effects.json`.

- **Where the audio comes from:** Twinmotion's own library cache on this PC (`%LOCALAPPDATA%\Twinmotion\Library`). A sound is
  there only if you have used or downloaded it in Twinmotion on this machine.
- **A sound that is not on this PC** is reported as missing by the Effects step; the emitter stays in `effects.json`
  without a file and nothing is placed for it. Open the project in Twinmotion here, add or preview the sound once so it
  downloads, then run the Effects step again.
- **Without the .tm** (an export imported from a `.udatasmith` alone) the emitters are only recognised by their name and
  carry no audio. In a batch job give the `.tm` as `source_tm` next to the `.udatasmith`.
- Volume and range are the ones set in Twinmotion; when they cannot be read, WebShip uses volume 1 and a range of 15 to
  20 m.
- The sounds are Epic's Twinmotion library sounds: they stay in your project folder and are not part of WebShip.

### Grab and variants

Visitors can pick up small objects and switch materials from a menu. Both the web viewer and the Unreal Quest APK read
the same file, `<Project>\WebShip\variants.json`. Set it up from the selection, with **WebShip ▸ Grab and variants** or
the panel's **VR interaction** tab:

| Menu entry (panel button) | How |
| --- | --- |
| **Make selected objects grabbable** (**Make grabbable**) | Select objects in the viewport, click |
| **Make selected objects not grabbable** (**Not grabbable**) | Same. A wildcard pattern that also covers other objects is kept and named in the message: edit it by hand |
| **Add variant group from selection (object + materials)** (**Add variant group**) | Select the object in the viewport (the floor, a sofa) **and** the materials to offer in the Content Browser (Ctrl+click). If the object has several materials, also select the one to swap. Repeat on the same surface to add options |
| **Undo last grab / variant change** | Restores the file as it was before the last change. Again = redo |
| **Edit variants.json (rename groups, options, wildcards)** (**Edit variants.json**) | Opens the file. With no file yet, it offers a draft from the open map |

After a change, **reload the web preview**: no new export is needed, except after adding an option whose material is
used nowhere in the map: the web export carries such materials on hidden samples, so export again. For the Unreal Quest
APK, run **Set up VR for this map**, then build. A Blender scene's groups are made in Blender (chapter 4b, "Variants").

### Light switches and lighting scenarios (web viewer)

In the web viewer, visitors can switch or dim lamp groups (menu **Lights**) and change the whole lighting (menu
**Scenes**: the same room at golden hour or at night). This needs one extra bake per lamp group and per scenario, made
on a copy of the map after the export:

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step bakelayers
```

- **Lamp groups:** name them in `intake.json`, for example `"lights": {"groups": {"Kitchen": ["Spot_Kitchen*"]}}`
  (patterns on the lamps' names). Without groups, each lamp is a switch (up to 8).
- **Scenarios:** `"lighting": {"scenarios": ["golden_hour", "night"]}` (preset ids: `day`, `clear`, `overcast`,
  `golden_hour`, `night`).
- Plan time: one bake per group and scenario. `-Quality Preview` makes a fast first try.

### Guided tour and credits

The Twinmotion cameras (and the Twinmotion images that have no camera in the export) become the stops of a guided tour
in the viewer, each with its image's exposure and white balance. Models from Sketchfab used in the scene, and the
Poly Haven sky, are listed on the viewer's **Credits** page with their author and licence.

## 9. Export to the web and the Quest Browser (three.js / WebXR)

The three.js / WebXR viewer is a web page that runs in a desktop browser **and in VR in the Quest Browser**, with no
install. Its light is your Unreal bake.

### Before the first export

- The map is **baked** (chapter 7) and saved. Compress Lightmaps stays off (the bake audit turns it off).
- A **PlayerStart** stands where the visitor should appear, facing the right way.
- The project has the **GeometryScripting** plugin enabled (Edit ▸ Plugins), for the collision export.
- **WebShip ▸ Setup ▸ Check setup (doctor)**: the "three.js: ..." lines say OK.

### Export and preview on the desktop

**WebShip ▸ three.js / WebXR ▸ Export for three.js / WebXR (and preview)**, or **Export + preview** in the panel's
**WebXR (three.js)** tab. WebShip saves, exports the open map in its own window (a few minutes: collision, lit scene,
reflections, lights, tour, compression) and opens the scene in your browser.

- **Check the result:** `<Project>\WebShip\three\ExportReport.txt` has one line per step; every one should say `PASS`.
- **Preview again later:** **Preview three.js in the browser** (**Preview in browser**). Closing its window stops the
  local server.
- Fix what is wrong on the desktop first: it is much faster than in the headset.

### Preview on the Quest Browser

The Quest Browser offers **ENTER VR** only on a secure page. Two ways:

- **With a cable or Wi-Fi adb:** **Preview three.js on Quest (Browser, WebXR)** (**Preview on Quest**). In the headset:
  **Browser**, go to `http://localhost:8960/`, then **ENTER VR**. The headset must have accepted **Allow USB debugging**
  for this PC (chapter 12).
- **Over the network, no cable:** in PowerShell,
  `C:\WebShip\Tools\three\export-all.ps1 -Project <folder> -ServeOnly -Lan`. The window prints an address such as
  `https://<PC address>:8960/`. In the headset: **Browser**, that address, the warning page ▸ **Advanced** ▸
  **Proceed**, then **ENTER VR**. The headset must be on the same network and have internet access. If the page does
  not open, allow Python through the Windows Firewall on private networks.

Keep the window open while you present; anyone on the same network can open the scene while it runs.

### Publish a public link (GitHub Pages)

**First: may this scene be public?** Everything on the site can be downloaded by anyone: meshes, textures, lightmaps.
Your own models are fine. Marketplace or Fab packs usually are not. For client work, ask the client.

1. **WebShip ▸ three.js / WebXR ▸ Prepare web site folder (GitHub Pages)...** (**Web site folder...**) copies the
   viewer and the export into `<Project>\Saved\WebShip\Three-Site` and checks GitHub's limits (100 MB per file, 1 GB
   per site). Nothing is uploaded.
2. Put that folder in a **public** GitHub repository and turn on **Pages** (needs Git and the GitHub CLI `gh`):

   ```powershell
   cd D:\Projects\MyScene\Saved\WebShip\Three-Site
   git init -b main
   git add .
   git commit -m "WebXR walkthrough"
   gh repo create <account>/<repo> --public --source . --push
   gh api -X POST "repos/<account>/<repo>/pages" -f "source[branch]=main" -f "source[path]=/"
   ```

3. After a minute or two, open `https://<account>.github.io/<repo>/`. In the headset: **Browser**, that link,
   **ENTER VR**. The loading screen's **Open on the Quest** button shows a QR code of the link.
4. **To update:** export again, redo step 1, then `git add .`, `git commit -m "update"`, `git push`.

Do not use Git LFS (Pages does not serve it). Too big? Re-export with a lower texture size (`"texture_cap"`, chapter 13).

### Lighter and sharper scenes

- **Quality tiers:** `"web": {"tiers": true}` in `intake.json` makes a sharper set of textures for desktops; headsets
  and phones keep the lighter set.
- **Thumbnail:** put a `thumb.jpg` in `<Project>\WebShip\` to show it on the loading screen.

## 10. The Quest app built from the viewer

The web page, with the scene inside, can also become an ordinary Quest app (APK): no browser, no server, no
certificate warning, no internet, and it starts straight in VR. It is built with the open-source tool
[webxr-to-native](https://github.com/Srile/webxr-to-native) and is **one to one with the Quest Browser version**: the
same files and code, so the same light, menus, grab and locomotion. This route is **experimental**: always check a
build on the headset before handing it out.

### What you need

- A finished web export (chapter 9).
- **Docker Desktop**: webxr-to-native builds on Linux only, so the build runs in a Linux container on your PC. Its
  one-time setup downloads several GB.
- The Quest in developer mode, on USB, with **Allow USB debugging** accepted, and `adb` (Android platform tools).
- Internet for the first build (it downloads the controller and hand models once).

### Build

1. **Make the app folder** (Windows):

   ```powershell
   cd C:\WebShip\Tools\three
   npm install
   node native\build.mjs --project D:\Projects\MyScene --name "My scene"
   ```

   It writes `<Project>\WebShip\three\native\`. Options: `--package <id>` (the app's id: keep it the same once
   installed), `--rate 90` (refresh rate), `--query "tour=auto"` (start options, as on the web page).
2. **Prepare the build container** once, then **build the APK** inside it: the exact commands are in the WebShip
   documentation, `Docs\THREE_NATIVE.md`, sections 3 and 4. The result is a test-signed APK, fine for sideloading.

### Install and run

```powershell
adb install -r -g "D:\Projects\MyScene\WebShip\three\native\myscene.apk"
```

In the headset the app is under **Library ▸ Unknown sources**. Controls are those of the web page (chapter 11).
Leaving VR (Meta button ▸ Quit) closes the app.

### Same as the web page

The app answers every device question exactly as the Quest Browser does (texture tier, plants, reflections, glass,
particles). The only differences are those that cannot be avoided: the files come from the app instead of the
internet, there is no ENTER VR button, leaving VR closes the app, and the photo's share link does not open outside the
app. To check parity, `node native\parity.mjs <Project>` renders the web page and the app folder from the same views
and compares the pictures; it fails when they differ.

### Ambient sounds

If your Twinmotion scene places ambient sounds (a fountain, a forest, a crowd...), the viewer plays them, positioned in
the 3D space: you hear a fountain louder as you walk up to it, and it fades out about 15 metres away (the sound's own
range). Export them with the `audio` step (it runs with the others; with ffmpeg installed the sounds are compressed to a
small Ogg file, without it the original WAV files are used and the export says so). Browsers do not allow sound before
you interact with the page: the sounds start at your **first click or key press**, or when you press **ENTER VR**. To
mute them press **X** on the desktop, or open the menu (**V**) and use the **Sound** tab, also in the headset; the choice
is remembered. Add `?audio=0` to the link to turn sound off completely. A scene without sounds has no Sound tab.

## 11. Viewer controls

### On the desktop

Visitors see a clean page with a short **Controls (?)** box. Press **?** to open or close it.

| Key | Action |
| --- | --- |
| click | Capture the mouse (walk mode); in the menu, click a button |
| W A S D, Shift, Space | Move, run, jump |
| Tab | Switch between walking and orbiting |
| E | Teleport where you look |
| R | Back to the start |
| F | Pick up or drop the object you look at |
| T | Put every grabbed object back |
| V | Open the menu: **Options** (variants), **Tour**, **Lights**, **Scenes**, **Glass**, **Photo**, **Credits** |
| X | Sound on or off (scenes with ambient sounds) |
| K | Photo: saves a PNG of the view and shows a link and QR code that reopens the same view |
| 1 to 9, N, P | Guided tour: jump to a stop, next, previous |
| `[` and `]` | Darker, brighter |

On the loading screen, **Open on the Quest** shows the page's link as a QR code for the headset or a phone.

### On a phone or tablet

The same link works without VR. The controls appear by themselves:

| Touch | Action |
| --- | --- |
| Circle, bottom left | Walk; push it further to go faster |
| Drag anywhere else | Look around (also while walking, with a second finger) |
| Tap the floor | Go there |
| Tap an object that can be moved | Pick it up; **Put down** lets it go |
| **Start point** | Back to the start |
| **Menu** | The same menu as on the desktop; tap beside it to close it |

A site made with an older version must be made again with **Web site folder...** to get these controls. No new export is needed.

### In the headset

Press **ENTER VR** (top right). You start at the start point, on the floor.

| | Controllers | Hands |
| --- | --- | --- |
| Teleport | Right stick forward to aim the arc, release to go | Hold a right-hand pinch (thumb to index) to aim, release to go |
| Walk | Left stick walks where you look; click it to run | (teleport) |
| Turn | Right stick left or right: 45° steps | Turn your body |
| Grab | Grip near the object; release to drop | Pinch near the object; release to drop |
| Menu (at the left hand) | **X** (left controller) opens and closes it; point the right controller and pull the trigger to press a button | Turn the left palm toward your face, then touch the round button at the wrist; touch a button with the right index finger to press it |
| Photo | Menu ▸ **Photo** ▸ **Take photo** | the same |

The teleport arc refuses ceilings, tables and roofs. While moving with the stick, a dark vignette closes in at the
edges of the view for comfort.

### Options in the link

Add options to the address after `?`, joined with `&`, for example `?tour=auto&glass=bronze`:

| Option | Effect |
| --- | --- |
| `tour=auto` | Plays the guided tour in a loop (`dwell=8` seconds per stop) |
| `glass=bronze` | Starts with a glass tint: `clear`, `light_grey`, `bronze`, `blue_green`, `dark` |
| `scene=night` | Starts in a lighting scenario |
| `audio=0` | No ambient sounds |
| `lights=Kitchen:0` | Starts with a lamp group off |
| `exposure=1.5` | Fixed brightness |
| `turn=smooth` | Smooth turning in VR instead of 45° steps |
| `move=teleport` | VR: teleport only, no stick walking |
| `xrscale=0.8`, `mirrors=0` | Lighter for the headset if it stutters |
| `debug=1` | Developer view: frame rate, triangles, position (also the backtick key) |

## 12. The Unreal builds: Quest APK and web (older route)

Before the three.js viewer, WebShip shipped scenes as Unreal builds. They are still available. They need more tools
and longer builds; prefer the web viewer and its Quest app unless you need Unreal's own renderer.

### Once per PC and per project

- **Quest APK:** Android SDK, NDK and JDK 21 (about an hour to install), the engine's Android support (Epic Games
  Launcher ▸ Library ▸ 5.9 ▸ Options ▸ **Android**), Visual Studio 2022 with C++. **Web build:** Emscripten.
- **WebShip ▸ Meta Quest 3 ▸ Set up project for Quest...** (panel: **Set up project for Quest...**): for the
  Quest app and the Unreal web build. WebShip saves, closes Unreal, adds a small C++ module, the VR plugins, the Quest
  and web settings and the template content, compiles (a few minutes), then opens Unreal again and says how it went. If
  it fails, the project is put back as it was. It needs Visual Studio 2022 with C++, and a project name with only
  letters without accents, digits and _.
- Open the map the app should start on (it must be the project's Game Default Map), set up grab and variants
  (chapter 8), then **Set up VR for this map** (adds a NavMesh for teleport). Run it again after every change to
  `variants.json`.

### Headset connection

1. **Developer mode**, once per headset: in the **Meta Horizon** phone app, Devices ▸ your Quest ▸ Headset settings ▸
   **Developer mode** on, then restart the headset.
2. Plug a **data** USB-C cable into the PC, Quest Link off, put on the headset and accept
   **Allow USB debugging ▸ Always allow**.
3. **Check Quest connection** (panel: **Check connection**) says whether the PC sees the headset.

### Build, install, play

| Menu entry (panel button) | What you get |
| --- | --- |
| **Build Quest APK (Development)** / **(Shipping)** (**Build APK**) | Development has logs and a console; Shipping is the one to hand out |
| **Install and launch on Quest** (**Install and launch**) | Installs the newest APK over USB and starts it |
| **Build web (Development) and play** / **Build web (Shipping)** (**Build web**) | The Unreal web version (WebGPU, desktop Chrome or Edge, no VR) |
| **Play last web build** (**Play last build**) | Serves the newest web build locally and opens it |

Builds save your work first and run in their own window. The first build takes 5 to 15 minutes, later ones 1 to 5.
Each ends with a report (sizes, checks). Results are in `<Project>\Saved\WebShip\` (**Open output folder**).

## 13. The project settings file (intake.json)

Each project keeps its WebShip settings in `<Project>\WebShip\intake.json`. The intake writes it, the panel's cards
edit parts of it, and every step reads it. Edit it with a text editor when a chapter tells you to; keep it valid JSON
(commas, quotes). When a setting is in the file, WebShip keeps your value on later runs.

### A small example

```json
{
  "name": "Greenhouse",
  "profile": "interior",
  "profile_source": "user",
  "start_camera": "Camera_Entrance",
  "lighting": {
    "preset": "golden_hour",
    "backend": "gpu",
    "bake_quality": "Production",
    "scenarios": ["night"]
  },
  "materials": {
    "assign": { "Silver": "white_aluminium" },
    "glass": { "max_opacity": 0.12 }
  },
  "lights": { "groups": { "Kitchen": ["Spot_Kitchen*", "Pendant_*"] } },
  "web": { "tiers": true, "texture_cap": 2048 }
}
```

### The keys you are most likely to edit

| Key | What it sets |
| --- | --- |
| `name` | The project title on the viewer's loading screen |
| `profile`, `profile_source` | The scene type (`interior`, `exterior`, `large_site`, `product`); `"profile_source": "user"` makes WebShip keep your choice |
| `start_camera` | The Twinmotion camera the visit starts under |
| `start_point` | A start location of your own (when the automatic one lands inside furniture) |
| `prep_stage` | `"edit"`: you keep editing a map with every object separate; the Ship step makes the optimised copy for the builds. Run Ship again after each change |
| `zones` | Sizes of the play, mid and far zones (exteriors) |
| `lighting` ▸ `preset`, `hdri`, `hdri_exposure`, `sun`, `hdri_rotation_deg` | Sky and sun (the **Lighting** card writes them) |
| `lighting` ▸ `backdrop_mode`, `backdrop` | The ground projection: `auto`, `on`, `off`; its centre, radius and height |
| `lighting` ▸ `utc_offset_hours`, `north_yaw` | Correct the sun's time zone and the model's north |
| `lighting` ▸ `backend`, `bake_quality`, `gpu` | Baker (`cpu`, `gpu`; absent = Auto), quality, your GPU Lightmass pins (the **Bake lighting** card writes them) |
| `lighting` ▸ `bake` | `"full"` (default), `"fast"` (quick test: sun and sky only, Medium quality) or `"quest"` |
| `lighting` ▸ `bake_gate`, `test_quality`, `test_bake` | The measured gate and the test bake's quality and limits |
| `lighting` ▸ `scenarios` | Lighting scenarios for the viewer (chapter 8) |
| `materials` ▸ `assign`, `glass` | Material reassignment and the glass rule (chapter 5) |
| `lights` ▸ `groups` | Lamp groups for the viewer's light switches |
| `web` ▸ `tiers`, `texture_cap`, `near_colour_mb` | Web export quality and size |

The scene-type defaults (budgets, zone sizes, bake thresholds) come from the profiles in the plugin's
`Templates\Profiles` folder: `interior`, `exterior`, `large_site`, `product`. A key of the same name in `intake.json`
overrides them for one project.

## 14. Command line (tm-step.ps1, export-all.ps1)

Everything the menu does can also run without the editor, for long jobs or automation. Close the project's editor
before a `tm-step.ps1` step (they write the map); the web export can run with the editor open. Each step writes a
report in `<Project>\WebShip\reports\`.

### tm-step.ps1: one preparation step, or all of them

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all -From lighting
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step bake -Quality Preview
```

| Option | Values |
| --- | --- |
| `-Step` | `survey`, `plan`, `optimize`, `materials`, `impostors`, `lighting`, `audit`, `density`, `effects`, `bake`, `bakereport`, `start`, `vr`, `ship`, `testbake`, `testbake_gate`, `bakelayers`, `refshots`, `gpuopen`, `all` |
| `-From` | With `all`: resume from this step after a failure |
| `-Quality` | `Preview`, `Medium`, `High`, `Production` (for `bake`, `testbake`, `bakelayers`) |
| `-Compare` | With `testbake`: two run numbers, for example `1,2` (no bake, just the comparison) |
| `-EngineDir` | When Unreal is not in its default folder |

`all` runs plan, optimize, materials, impostors, lighting, audit, effects, start, vr, ship (only with `prep_stage`
`edit`), bake and bakereport. Not in `all`: `survey` (report only), `density`, `testbake`, `testbake_gate` (unless the
measured gate is on), `bakelayers`, `refshots`, and `gpuopen` (opens the editor with GPU Lightmass loaded). Only one
step runs at a time per project.

### export-all.ps1: the web export

```powershell
C:\WebShip\Tools\three\export-all.ps1 -Project D:\Projects\MyScene -Serve
C:\WebShip\Tools\three\export-all.ps1 -Project D:\Projects\MyScene -ServeOnly -Lan
```

| Option | What it does |
| --- | --- |
| `-Map /Game/...` | Another map. Default: `ship_map` in `intake.json`, else `map`, else the Game Default Map |
| `-Only gltf,compress` | Only some steps (`collision`, `gltf`, `denoise`, `audit`, `probes`, `lights`, `tour`, `audio`, `compress`, `impostors`, `shots`) |
| `-Serve` | After the export, open it in the browser |
| `-ServeOnly` | No export: serve the last one |
| `-Quest` | With `-ServeOnly`: serve to the headset over adb (`http://localhost:8960/`) |
| `-Lan` | With `-ServeOnly`: serve over HTTPS on the network, no cable |
| `-Port` | Another port than 8960 |

### webship-batch.ps1: several projects, unattended

A batch takes a list of Twinmotion projects (or Datasmith exports) through the whole chain, one after the other or
side by side, with nobody at the machine, and writes one report. Every stage calls a tool that also works on its own
(`tm-intake`, `tm-step.ps1`, `export-all.ps1`), so a stage that fails can be run and read by hand.

**The job file.** `batch.json`:

```json
{
  "batch": "week50",
  "defaults": {"profile": null, "quality": "Production", "outputs": ["web", "quest_app"]},
  "projects": [
    {"tm": "D:\\Scenes\\Serre\\Serre.tm", "name": "Serre"},
    {"tm": "D:\\Exports\\Loft\\Loft.udatasmith", "name": "Loft", "quality": "Medium"}
  ]
}
```

Or a `batch.csv` filled in a spreadsheet (only `tm` is required; an empty cell takes the default; a CSV has no
`defaults` block: pass `--defaults defaults.json`):

```
tm,name,profile,quality,outputs
D:\Scenes\Serre\Serre.tm,Serre,,Production,web;quest_app
```

| Key | Meaning | Default |
| --- | --- | --- |
| `tm` | the `.tm`, or a `.udatasmith` (then there is no export stage). Keep its `_Assets` and `Content` folders next to it | required |
| `name` | the Unreal project's name: a letter, then letters, digits or `_`, 20 characters at most; unique in the batch | from the file name |
| `profile` | `exterior`, `interior`, `large_site`, `product` (kept as your choice in `intake.json`); `null` lets the plan step decide | `null` |
| `quality` | bake quality: `Preview`, `Medium`, `High`, `Production` | the project's own |
| `outputs` | `web` (site folder) and / or `quest_app` (Quest app) | both |
| `intake` | anything to merge into the project's `intake.json` before the preparation (chapter 13) | none |
| `timeout_min` | minutes per stage, for example `{"bake": 480}` | export 60, import 120, prepare 240, bake 240 (or from the scene size), web 120, app 30, publish 30 |
| `reuse_project` | `true` allows a project folder that already exists | `false` |
| `publish`, `publish_command` | `"site"` and an argument list, to run your own publishing command | off |

The file is checked before anything starts; an error names the row.

**Running it**, in PowerShell:

```powershell
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --dry-run
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --from bake
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --only web
C:\WebShip\Tools\batch\webship-batch.ps1 status week50
C:\WebShip\Tools\batch\webship-batch.ps1 watch
```

`--dry-run` prints every command and changes nothing. `--from <stage>` runs that stage and every stage after it again;
`--only <stage>` runs that stage alone, again. `--collect` copies finished results to `<data_root>\out\<name>\`.
`run` ends with exit code 0 when every project is done, 1 otherwise.

**The stages**, in order:

| Stage | What runs |
| --- | --- |
| `export` | The Twinmotion driver turns the `.tm` into a `.udatasmith`. Skipped when the job gives a `.udatasmith` |
| `import` | Scene check, new project in `projects_root`, headless import |
| `prepare` | The job's `profile` and `intake` go into `WebShip\intake.json`, then the `tm-step.ps1` steps up to the bake (`ship` only with `"prep_stage": "edit"`) |
| `bake` | `tm-step.ps1` bake and bakereport; a test bake and its gate first when `lighting.bake_gate` is `measured`. Skipped for dynamic lighting (`exterior_mode` `dynamic`) |
| `web` | `export-all.ps1`, then the site folder (`<Project>\Saved\WebShip\Three-Site`) |
| `app` | The Quest app folder; the APK too where Docker has the `w2n` container (chapter 10). Without it, the stage passes with the note "APK not packed" |
| `publish` | Off. Putting a site on GitHub Pages stays a person's decision; it runs your `publish_command` only when the job sets `"publish": "site"` |

**The drop folder.** `watch` looks at `<data_root>\inbox` every 10 seconds. A `.tm` file, a `.udatasmith` file (with its
`_Assets` folder) or a whole Twinmotion export folder dropped there, and left alone for 30 seconds, becomes a new batch
whose results are copied to `<data_root>\out\<name>\`. `inbox\defaults.json` (the same keys as a `defaults` block)
applies to everything dropped. Leave `watch` running in a scheduled task on the build node.

**Where things go.**

| Where | What |
| --- | --- |
| `<data_root>\jobs\<batch>\report.html` | The live report, rewritten after each stage: one row per project, the status and time of each stage, the bake report, links to the results and to the logs. Open it while the batch runs |
| `<data_root>\jobs\<batch>\<name>\logs\<stage>-<try>.log` | Everything a stage printed |
| `<projects_root>\<name>\` | The Unreal project, with its `WebShip\reports\` and `WebShip\three\` as by hand |
| `<data_root>\out\<name>\` | With `--collect` or `watch`: the site, the APK, the reports |

**When a project fails.** A stage that fails is tried once more by itself. If it fails again, that project stops
there, with its reason in the report, and the other projects carry on. A stage that runs past its time limit is stopped
and not retried: raise its `timeout_min`. **To resume, run the same command again**: every project restarts at its
first stage that is not done (inside `prepare` and `bake`, at the step that failed); finished projects are not
touched. **Ctrl+C** stops the running stages and puts them back to pending.

**Slot limits.** Limits hold across every batch running on the machine: one Twinmotion at a time (the `export`
stage), at most `max_editors` headless editors at once (`import`, `prepare`, `web`), one bake per GPU (`gpus`). Both
numbers come from the machine's `machine.json`. Two stages of the same project never run together.

**The build node.** The `export` stage drives Twinmotion's window, so the machine needs a **logged-in, unlocked
desktop**: no lock screen, no screen saver, no sleep. The installer's build-node step prints how to set up a local
non-administrator **auto-logon account** for the batch (chapter 2); sign in to Twinmotion once with it. Every other
stage runs without a window. With a `.udatasmith` in the job, nothing needs the desktop.

### The Twinmotion driver and tm_intake.py

These run with the engine's Python (`<Engine>\Binaries\ThirdParty\Python3\3.13\Win64\python.exe`).

- `driver.py export <file.tm> <out_dir>` (in `Tools\twinmotion`): the export without a click, checked against the
  `.tm`. Options: `--version 2026.2` (Twinmotion profile; `2025.2` also exists), `--assisted` (you click, it fills the
  Save dialog), `--fallback-assisted` (assisted when a step fails), `--unattended` (build node: no wait for your own
  input, Twinmotion is closed on failure), `--timeout <seconds>`.
- `driver.py probe`: lists the windows of a running Twinmotion, to see what the driver sees.
- `driver.py calibrate --version <profile>`: with Twinmotion open, a person records the reference crops of a new Twinmotion
  version.
- `tm_intake.py <file.tm> --auto` (in `Tools`): the new-project intake with the driver doing the export, and the
  assisted mode when a step fails. Same with `tm-intake.ps1 -Tm <file.tm> -Auto`.
- `tm_intake.py --cpp`: a C++ project (for the Unreal Quest and web builds) instead of a project from the WebXR
  template. `--no-open`: do not open the import report at the end. `--engine <Engine folder>`: another engine.

### Other scripts

- `Tools\webship.ps1 -Target Quest -Project <folder> -Config Shipping`: the Unreal builds (`-Target Web`;
  `-InstallOnly -Launch` installs the last APK).
- `Tools\install-into-project.ps1`, `Tools\tm-intake.ps1`, `Tools\setup-pc.ps1`: chapters 2 and 4.

## 15. Troubleshooting

| Symptom | What to do |
| --- | --- |
| No **WebShip** menu | Run `install-into-project.ps1` for the project; check the Output Log for "WebShip:". The plugins may have been built for another engine version: accept the offer to rebuild (Visual Studio), or download the release for your version |
| "Tools/webship.ps1 not found" from a menu entry | The plugin came from the plugin-only zip: install the toolkit and link the project to it |
| A script window flashes and closes, or says "not digitally signed" | The zip was not unblocked: unblock the files of the WebShip folder and try again |
| Panel buttons do nothing | Close the panel tab and open it again from **WebShip ▸ Setup ▸ Open WebShip panel** |
| A panel row or button described here is missing | **WebShip ▸ Setup ▸ Rebuild panel (reset design)** |
| Twinmotion: "Please select the root folder of your Unreal Engine project" | Paste the folder WebShip put on the clipboard and go **inside** it before saving |
| A step says "editor is open" | Close the project's editor; headless steps write the map |
| A step says "another headless step is still running" | Wait, or end `UnrealEditor-Cmd.exe` in the Task Manager |
| Leaves and grass drawn as rectangles | Run the Materials step again, then Impostors, then export |
| Glass invisible from one side, or like a mirror | Run the Materials step again, then bake and export |
| A frame or object shows several unrelated materials | Reassign them by name in `materials.assign` (chapter 5), then run Materials |
| The audit fails with "Fix in the source" | Open `bake_audit.md`, section **Fix in the source**. Mirrored object: mirror it properly in the source. Broken mesh: clean or remodel it. Import again, then `-Step all -From plan` |
| Unreal stops with "Plugin Fab failed to load" | The Epic Games Launcher updated Fab apart from the engine. In the Launcher: Unreal Engine ▸ Library ▸ 5.9 ▸ the arrow ▸ **Verify**, then update. Projects from the WebXR template have Fab turned off and open anyway. `Install-WebShip.ps1` warns about the mismatch |
| The WebXR tile is missing in New Project | Restart Unreal. Run `Install-WebShip.ps1` again (administrator PowerShell). Check that the folder `<Engine>\..\Templates\TP_WebXR_BP` exists |
| The Twinmotion export stops on a window it does not know | Open the driver's screenshots in `<out>\_driver`. `driver.py probe` lists the windows Twinmotion shows. Use assisted mode: `--assisted`, or `--fallback-assisted` (the import menu entries already do), then click **File ▸ Export to Datasmith file ▸ Optimized** yourself |
| A batch project failed | Open `report.html` of the batch (`<data_root>\jobs\<batch>`): it names the stage and the reason; the stage's log is in the project's `logs` folder. Fix the cause, then run the same command again: it resumes at the failed stage |
| Ceilings or rooms black after a bake | The lights are **Movable**, or no light reaches inside: make them Static or Stationary and bake again |
| Black or patchy after the audit regenerated lightmap UVs | The old bake no longer fits: bake again, then export again |
| Interior all dark after the Lighting step | No lamps and no sun inside: add lights, or raise the **Exposure** in the Lighting card |
| The GPU bake fell back to the CPU | The message says why: no RTX card, Visual Studio missing, scene too big for the card, or the GPU bake failed |
| You start outside the house, or inside furniture | Run the Start step again, or set `start_camera` / `start_point` in `intake.json` |
| Can't select single objects (one big object per area) | The map was optimised in place: use `"prep_stage": "edit"` (chapter 13) |
| The web export fails on "gltf" | Read its log in `<Project>\Saved\WebShip\Logs\`. The map must be baked |
| Web scene black or grey | The map is not baked: bake, then export again. Or add `?exposure=1.5` to the address |
| Very long web export | Material baking dominates: merge identical materials (`"prep": {"dedupe_materials": 1}`), then Optimize again |
| The page does not open in the headset | Same network? Allow Python through the Windows Firewall on private networks |
| Page opens in the headset but no ENTER VR | The address starts with `http://` instead of `https://`, or the warning page was closed instead of passed (Advanced ▸ Proceed) |
| Stuck on loading in the headset | The headset needs internet (the viewer loads three.js online) |
| "port 8960 is already in use" | Another preview is still running: close its window, or use `-Port 8962` |
| A variant button shows "n/a" | Its material is not in the project, or the option was added after the last export: check the name in variants.json, export again |
| "No Quest in adb devices" | Developer mode off, charge-only cable, or **Allow USB debugging** not accepted in the headset |
| Native app stays black | Read `adb logcat -s webxr-host`; rebuild the app folder with `build.mjs` |
| Native app: controllers or hands invisible | The first build was offline: build once with internet |
| Unreal Quest build fails in Gradle | Use JDK 21 (17 to 23 work), not Android Studio's JDK 25. **Check setup (doctor)** |

Every report and log is in `<Project>\WebShip\reports\` and `<Project>\Saved\WebShip\Logs\`; read them before
changing settings.

## 16. Glossary

| Term | Meaning |
| --- | --- |
| **APK** | An Android app file. The Quest installs apps from APKs |
| **adb** | Android's command-line tool that talks to the headset over USB or Wi-Fi |
| **Bake** | Pre-computing light (with its bounces and soft shadows) into textures, so it costs nothing at view time |
| **Bake audit** | WebShip's check of a map before the bake: what would make it slow or ugly, and how to fix it |
| **Backdrop** | The sky image projected onto the ground around the building |
| **Datasmith** | Epic's format for bringing a Twinmotion or SketchUp scene into Unreal |
| **ENTER VR** | The viewer's button that starts the VR session in the Quest Browser |
| **GPU Lightmass / CPU Lightmass** | Unreal's light bakers, on the graphics card (fast) or the processor |
| **HDRI** | A 360° photo of a sky with real light values, used as sky and light source |
| **Impostor** | A flat, textured stand-in for a distant plant, much cheaper to draw |
| **intake.json** | The project's WebShip settings file |
| **Lightmap** | A texture that holds the baked light of a surface |
| **Lightmap UVs** | How a surface is unfolded onto its lightmap; overlaps give dark or smeared patches |
| **Niagara** | Unreal's particle system (fire, smoke, rain) |
| **Poly Haven** | A free library of CC0 HDRIs and assets |
| **Profile** | A scene type (interior, exterior, large site, product) with its budgets and thresholds |
| **Quest Browser** | The web browser of the Meta Quest headsets; it supports WebXR |
| **Sideloading** | Installing an APK yourself, outside the Horizon Store |
| **three.js** | The JavaScript 3D library WebShip's web viewer is built on |
| **Test bake** | A quick Preview bake of a copy of the map, scored with numbers |
| **Variant** | An alternative material the visitor can switch to from the menu |
| **Volumetric lightmap** | Baked light stored in a 3D grid, used for small objects, plants and moving things |
| **WebXR** | The web standard that lets a page run in VR |
| **webxr-to-native** | The open-source tool that packs the web viewer as a native Quest app |
