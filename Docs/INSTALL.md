# Installing WebShip

WebShip runs on **Windows** with **Unreal Engine 5.9**. It turns a Twinmotion or Unreal scene into a light-baked
Unreal project, a three.js / WebXR web page that also opens in the Meta Quest Browser, and an optional Quest app.

This page covers what to download, what else to install, how to add WebShip to a project, and how to check that it
works. Once it's installed, read the manual: in Unreal, **WebShip ▸ Help ▸ Open WebShip guide** (English or French), or
[manual_en.md](../Plugins/WebShip/Content/Docs/manual_en.md) / [manual_fr.md](../Plugins/WebShip/Content/Docs/manual_fr.md). The detailed reference is [USER_GUIDE.md](USER_GUIDE.md).

## 1. Choose a download

Releases are on the repository's [Releases](../../../releases) page. Each release is built for one engine version,
which is part of the file name.

| Download | What's in it | Choose it when |
| --- | --- | --- |
| `WebShip-<version>-UE<engine>-Toolkit.zip` | Everything: both plugins, already compiled, plus the `Tools` folder (export, bake and build scripts, the three.js viewer) and the docs | **You want WebShip to work.** This is the normal choice. |
| `WebShip-<version>-UE<engine>.zip` | The WebShip editor plugin only, compiled | You only want the plugin's own editor features in a project. The menu entries that export, bake or build run scripts from the toolkit's `Tools` folder and fail without it. |
| `WebShipXR-<version>-UE<engine>.zip` | The VR walkthrough plugin for the native Quest app, compiled for Windows and Android | You build the native Quest app and manage plugins by hand. The toolkit already contains it. |

The plugins are compiled for the engine version in the file name. With another 5.9 hotfix, Unreal offers to rebuild
them when you open the project; that needs Visual Studio (section 2).

You can also clone the repository instead of downloading the toolkit: it's the same folder layout, but the plugins
are not compiled, so Visual Studio is required.

**No scene of your own yet?** The [G4 gallery scene](https://github.com/urbandronedesign/WebShip/releases/tag/g4-gallery-scene-1)
(Twinmotion 2027.1, 130 MB) is a separate download: a gallery and its surroundings, ready to export with WebShip.

## 2. What else you need

**Required:**

| What | Why |
| --- | --- |
| Windows 10 or 11, 64-bit | WebShip's scripts and the GPU baker are Windows-only |
| Unreal Engine **5.9** from the Epic Games Launcher | The plugins are built for it. The scripts expect it in `C:\Program Files\Epic Games\UE_5.9`; elsewhere, pass `-EngineDir` to them |
| [Node.js](https://nodejs.org) 22.12 or newer (LTS) | The three.js export: compression, lightmap processing, the viewer's local server |
| [7-Zip](https://www.7-zip.org) | Only for the setup script, to unpack the texture compressor |

**Recommended or needed for some features:**

| What | Needed for |
| --- | --- |
| NVIDIA RTX graphics card, 8 GB or more | Fast light baking on the GPU (GPU Lightmass). Without one, WebShip bakes on the CPU, which is much slower on big scenes |
| Visual Studio 2022 with **Game development with C++** | Building WebShip's fixed GPU Lightmass on the first GPU bake (about 2 minutes, once per engine install; not on the 5.9 hotfix of 2026-12-14 and later), rebuilding the plugins for another engine build, and the native Quest app |
| Google Chrome | Automatic screenshots of the web export, and plant stand-in cards for distant vegetation |
| Twinmotion **2027.1** (required on every machine) | Starting from a Twinmotion scene (USER_GUIDE chapter 6). The installer installs 2027.1 and fails without it; an older Twinmotion may stay installed beside it but does not count. The **automatic** `.tm` export drives Twinmotion through a step table per version (`Tools\twinmotion\profiles`), 2027.1 included (English interface). In another language (not tested) the menu checks should stop it before the export: do that one by hand |
| Blender 4.2 LTS or newer | Starting from a `.blend` scene (manual chapter 4b). The installer adds the latest Blender with winget when there is none (an installed one is kept; `-UpgradeBlender` updates it), and installs the WebShip for Blender add-on |
| Android SDK, NDK and JDK 21, and the engine's Android support | The native Quest app only: [ANDROID_QUEST_SETUP.md](ANDROID_QUEST_SETUP.md). The three.js page needs none of this: the Quest Browser opens it |

## 3. Install on a machine (once per PC)

**The easy way: a window.** Download
[WebShip-Setup.cmd](https://github.com/urbandronedesign/WebShip/releases/latest/download/WebShip-Setup.cmd), double-click it and answer
**Yes** to Windows' administrator question. If Windows says it protected your PC: **More info > Run anyway**.
The window lists what WebShip left on the PC. Old installs are ticked; projects, Twinmotion exports and the WebShip in use are not. Tick what
to remove, keep **Install or update WebShip** ticked, press the blue button. When Unreal 5.9 or Twinmotion 2027.1 is missing, the Epic Games
Launcher opens: sign in and install them, the window waits up to 4 hours and goes on by itself. What is left to do by hand is listed at
the end; **Copy the text** copies everything for whoever helps you. Removing is final (no Recycle Bin).
It drives the two scripts described here and in section 7; use those directly for many PCs or without a window.

**From nothing, one script.** Download `Tools/install/Get-WebShip.ps1` from the repository (it is also in every toolkit)
and run it from an **administrator** PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1                    # add -WaitForEpic 240 to wait for the Epic downloads
```

It downloads the latest release toolkit from GitHub, checks its SHA-256 (the digest GitHub publishes and the release's
`SHA256SUMS.txt`), unblocks and unzips it, then runs the installer below. It goes where WebShip already is on this PC, else
to `C:\WebShip` (`-Dest` for another place). A toolkit already there is kept when it is the same version and **renamed** to
`C:\WebShip-<version>-<date>` when it is older (never deleted), once the new one is downloaded and checked: when the
download fails, or a program holds the folder, nothing is changed. The installer runs with `-Update`, so running the script again finishes an update that was
interrupted. A git checkout there is never touched. `-Tag
v0.6.12-ue5.9.0` takes a given release, `-NoInstall` only downloads. It passes `-Role`, `-DataRoot`, `-ProjectsRoot`,
`-UnrealInstaller`, `-TwinmotionInstaller`, `-WaitForEpic`, `-SkipWinget` and `-SkipEpic` on to the installer.

**With the toolkit already unzipped** (steps 1-3 of "By hand" below: download, **unblock**, unzip to a short path such as
`C:\WebShip`), run the installer from an **administrator** PowerShell (the engine plugin goes into the engine's folder):

```powershell
powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1
```

It is safe to run again at any time: it skips what is already done. Options:

| Option | Meaning |
| --- | --- |
| `-CheckOnly` | Report only: changes nothing (no copy, no download, no folder). Missing required tools show as `[FAIL]` |
| `-Role Workstation` / `-Role BuildNode` | Without it the machine keeps the role it has (Workstation on a new PC). A build node also needs Twinmotion and Docker, and prints the auto-logon steps |
| `-Update` | Replace the engine plugin with this toolkit's when this one is newer |
| `-SkipWinget` | Do not install anything with winget; report what is missing |
| `-UnrealInstaller <file.msi>` | Install Unreal 5.9 **unattended** from Epic's offline installer `UnrealEngineInstaller.msi` (Epic Developer Portal ▸ your organization ▸ Unreal Engine ▸ Downloads ▸ Offline Installer; only organization admins with Unreal seats can download it). Silent `msiexec /qn` into `C:\Program Files\Epic Games\UE_5.9`, with the engine source and Android, without debug symbols and the other platforms. Leaving it in `<DataRoot>\installers\UE_5.9\` works too |
| `-ShareTwinmotion` | On the machine that installed Twinmotion 2027.1 with the Epic Games Launcher: **publish** it to `<DataRoot>\installers\Twinmotion2027.1` (about 9 GB). From then on, every machine that runs the installer and lacks 2027.1 gets it **by copy, with no click** (see "Twinmotion with no click" below) |
| `-TwinmotionInstaller <file>` | A Twinmotion 2027.1 installer: an `.msi` is installed silently, an `.exe` is opened and waited for. Or leave it in `<DataRoot>\installers\Twinmotion2027.1\` |
| `-WaitForEpic <minutes>` | When the Epic Games Launcher had to be opened, wait up to that long for its downloads to finish (it checks every 30 s), then go on with the steps that need the engine |
| `-UpgradeBlender` | Bring an installed Blender to the latest release (by default an installed Blender is kept) |
| `-SelfTest` | At the end (step 9), run the **machine self-test** below, then write the machine report again with its result |
| `-SkipEpic` | Do not install or open the Epic Games Launcher and run no Epic installer: Unreal and Twinmotion are only checked |
| `-EngineDir`, `-DataRoot`, `-ProjectsRoot`, `-WebShipRoot` | Where the engine, the shared data (default `C:\WebShipData`), new projects (default `C:\WebShipProjects`) and the toolkit are |

One line per check: `[ OK ]`, `[WARN]` (optional, missing), `[FAIL]` (required, missing: it says what to do) or
`[TODO]` (something only you can do). The last line is `WEBSHIP_INSTALL PASS` or `WEBSHIP_INSTALL FAIL`
(exit code 0 or 1). A log goes to `<DataRoot>\machines\install-<computer>-<date>.log`.

**What it does, in order** (the same steps as "By hand"):

| Step | What |
| --- | --- |
| 0 | Checks Windows 11, the NVIDIA card (RTX, 8 GB or more) and driver, and 100 GB of free disk |
| 1 | Looks for **Unreal Engine 5.9** and **Twinmotion 2027.1** (the Epic launcher's list and the standard folders). **What is already installed is kept and the script goes on**: any 5.9 is kept. **Twinmotion 2027.1 is enforced**: an older Twinmotion (2026.2, 2025.2) stays installed but does not count, so 2027.1 is installed beside it, and the run ends in FAIL until it is there. A Twinmotion's version is read from the install itself (`Twinmotion\Binaries\Win64\StaticConfig\online.cloudpublishing`), not from its folder name: the Launcher updates an install in place, so a folder named `Twinmotion2026.2` can hold 2027.1, and it then counts as 2027.1. The machine report has a **Twinmotion 2027.1 (required)** line. When one is missing it runs the offline installer if you gave one (`-UnrealInstaller`, `-TwinmotionInstaller`, or a file in `<DataRoot>\installers\`), or for Twinmotion **copies it from the studio share** when a machine has published it (`-ShareTwinmotion`, below); otherwise it installs the **Epic Games Launcher** (winget `EpicGames.EpicGamesLauncher`) if needed and **opens it**, and a line says what to click: the Launcher has no unattended install for the engine or Twinmotion. Sign in, install, then run the script again, or start it with `-WaitForEpic 240` so that it waits. It also says which Twinmotion the automatic `.tm` export will run (the newest one with a step table) |
| 2 | Installs with winget what is missing: Git, Node.js LTS, 7-Zip, Google Chrome, Android platform-tools, FFmpeg, Blender (`BlenderFoundation.Blender`; Chrome, platform-tools, FFmpeg and Blender are optional). Everything already installed is kept (an installed Blender too: `-UpgradeBlender` brings it to the latest release). Then builds the **WebShip for Blender** add-on with Blender's own `extension build` and installs it into every Blender 4.2 or newer it finds (`blender --command extension install-file`); a version already installed is left alone. Run as administrator, it installs the add-on for every account of the PC (Blender's `extensions\system` folder) and switches it on for the account that runs it; each other account ticks it once in **Edit ▸ Preferences ▸ Add-ons**. No Blender: it warns, and only `.blend` scenes need it |
| 3 | Checks the toolkit (`Tools\webship.ps1`) |
| 4 | Copies the plugin to `<Engine>\Plugins\Marketplace\WebShip` and writes `.webship-version` (only from a release toolkit: compiled plugin; when the plugin is made for another build of Unreal 5.9 it is not copied, and a `[FAIL]` line says what to update), and the WebXR project template to `<Engine>\..\Templates\TP_WebXR_BP`. The plugin adds the **WebShip** tile to Unreal's Project Browser |
| 5 | Runs `Tools\setup-pc.ps1` (npm packages, KTX-Software, Open Image Denoise). As administrator the last two go into `C:\Program Files\WebShip\tools`, where every account finds them |
| 6 | Reports the state of the GPU Lightmass patch (it is built on the first GPU bake, never by the installer; "not needed" on the 5.9 hotfix of 2026-12-14 and later, which fixed the crash itself) |
| 7 | Build node only: checks Docker Desktop and prints the auto-logon steps (changes no logon setting) |
| 8 | Writes `%ProgramData%\WebShip\machine.json`, creates `<DataRoot>\inbox`, `jobs`, `out`, `machines`, and writes the **machine report** |

**The engine plugin and the WebXR template (step 4).** Besides the plugin in `<Engine>\Plugins\Marketplace\WebShip`, step 4 copies the WebXR project template to `<Engine>\..\Templates\TP_WebXR_BP` (the engine's own `Templates` folder, so that WebShip is not enabled in every project). To see it, restart Unreal: the Project Browser's **New Project** column has a **WebShip** tile, which holds **WebXR (WebShip)** (it is also under **Architecture**). The tile is defined by `Templates\TemplateCategories.ini` inside the engine plugin: Unreal reads one from every plugin it finds, enabled or not, so WebShip stays off in other projects. Without the engine plugin (a git checkout) the template shows under Architecture only. A template installed before the tile existed gets its `TemplateDefs.ini` refreshed. A project made from it has baked lighting, a starter map with the day sky and the Datasmith tools, and opens the WebShip panel on first run. `-CheckOnly` reports whether the template is installed. The same step 1 check warns when the Epic launcher has updated the Fab plugin apart from the engine (Unreal then stops on `Plugin Fab failed to load`): in the launcher, Verify 5.9.

**Twinmotion with no click.** The Epic Games Launcher cannot install Twinmotion unattended, and Epic's offline installers
need an Epic Developer Portal organization. So one machine installs Twinmotion 2027.1 with the Launcher (sign in, Install,
open it once), then runs `Install-WebShip.ps1 -ShareTwinmotion`: `Tools\install\Copy-Twinmotion.ps1` mirrors the install to
`<DataRoot>\installers\Twinmotion2027.1` (without the Launcher's `.egstore` records) and writes `share.json` (file count
and size). On every other machine, step 1 finds it there and copies it to `C:\Program Files\Epic Games\Twinmotion2027.1`
(administrator PowerShell). It refuses a share changed since it was published, checks every file of the copy, installs
the Visual C++ runtime that comes with Twinmotion, and adds a **Twinmotion 2027.1** Start menu shortcut. Two things a copy
does not do: the Launcher does not list it or update it (for a new version, publish again from a Launcher machine), and
each person still signs in with an Epic account when Twinmotion first starts. Put `<DataRoot>` on a shared folder so
every machine sees the same share.

**The machine self-test.** The template's starter map is a small test scene: a pavilion of engine shapes (slab, four
columns, two walls, a roof, a sphere, a cylinder and a cone) on a 50 m ground, lit by the "day" preset with the sky as a
**ground-projected HDRI backdrop**. `Tools\install\Test-WebShipMachine.ps1` (or `Install-WebShip.ps1 -SelfTest`) makes a
project from the installed template, bakes it (Preview quality, GPU first, CPU fallback: the same choice as a real bake),
exports it to three.js, and checks that the export passed and carries the backdrop. Every PC runs the same scene through
the same steps, so the results compare. It takes a few minutes; a GPU bake opens an editor window that closes itself.
The result is `<DataRoot>\machines\selftest\<computer>\selftest.json` (bake backend, minutes per step, export steps,
sizes) and the line `WEBSHIP_SELFTEST PASS` or `FAIL`. The machine report gets a **Machine self-test** line (WARN when
never run, FAIL when it failed) and the fleet page a **selftest** column. Under `Install-WebShip.ps1 -SelfTest` the test
runs in its own hidden console and its output, shown as it comes, is also kept in `selftest-run.log` next to
`selftest.json`: if the test is stopped or crashes, the install still ends, with a FAIL that points to that log. `-Serve` opens the export in the browser after
a PASS; `-Quality Medium|High|Production` bakes at another quality.

**The machine report.** `<DataRoot>\machines\<computer>.html` (and `.json`) lists this PC's versions (WebShip,
Unreal, Twinmotion, Node.js, GPU and driver), paths and free space, PASS or FAIL per line. `index.html` in the same
folder is the **fleet page**: one row per machine report there, so "is every PC on the same versions?" is one look. Point
`data_root` at a shared folder to collect the whole team's. Rewrite it any time with
`<Engine>\Binaries\ThirdParty\Python3\3.13\Win64\python.exe C:\WebShip\Plugins\WebShip\Content\Python\webship\doctor.py --machine`. (5.9 installs from before the 2026-12-14 hotfix keep it in `Python3\Win64\python.exe`; the WebShip scripts find either.)

**`machine.json`** holds every path that belongs to one PC (engine, Twinmotion, `blender_exe` (the newest Blender 4.2+, unless you set one), new-projects folder, data folder,
`max_editors`, `gpus`). The scripts read their defaults from it, so `tm-intake.ps1` puts new projects in `projects_root`
without `-Projects`. An explicit parameter always wins; without the file the defaults apply. Edit it by hand if a path
changes.

### By hand (when scripts are not allowed)

The same steps, in the same order.

1. **Download** `WebShip-<version>-UE<engine>-Toolkit.zip`.
2. **Unblock it** before unzipping. Windows marks downloaded files, and some scripts and DLLs then refuse to run.
   Right-click the zip ▸ **Properties** ▸ tick **Unblock** ▸ **OK**, or in PowerShell:

   ```powershell
   Unblock-File "$env:USERPROFILE\Downloads\WebShip-0.6.12-UE5.9.0-Toolkit.zip"
   ```

3. **Unzip it** to a short path that you'll keep. The zip holds one `WebShip` folder: extracted to `C:\`, it gives
   `C:\WebShip`, the path used on this page. Don't leave it in Downloads or move it later.
4. **Step 0, check the machine:** Windows 11; `nvidia-smi` shows an RTX card with 8 GB or more; at least 100 GB free.
5. **Step 1, Unreal Engine 5.9 and Twinmotion:** in the Epic Games Launcher install Unreal Engine **5.9** and, to start
   from a `.tm` file, Twinmotion **2027.1**; open Twinmotion once and sign in. Unattended, for the engine:
   `msiexec /i UnrealEngineInstaller.msi /qn /norestart INSTALLLOCATION="C:\Program Files\Epic Games\UE_5.9"`.
6. **Step 2, the tools:** install Git, Node.js 22.12 or newer (LTS), 7-Zip, Google Chrome, the Android platform-tools, FFmpeg and (only for `.blend` scenes) Blender 4.2 or newer,
   from their sites or with winget:

   ```powershell
   winget install --id Git.Git --exact
   winget install --id OpenJS.NodeJS.LTS --exact
   winget install --id 7zip.7zip --exact
   winget install --id Google.Chrome --exact
   winget install --id Google.PlatformTools --exact
   winget install --id Gyan.FFmpeg --exact
   winget install --id BlenderFoundation.Blender --exact
   winget upgrade --id BlenderFoundation.Blender --exact     # optional: an installed Blender, to the latest
   ```

   With Blender in place, install the **WebShip for Blender** add-on by hand: build its package with
   `blender -b --command extension build --source-dir C:\WebShip\Tools\blender\webship_export --output-filepath webship_export.zip`,
   then in Blender **Edit ▸ Preferences ▸ Get Extensions ▸** the arrow menu at the top right **▸ Install from Disk**, and pick the zip
   (or `blender -b --command extension install-file -r user_default -e webship_export.zip`).

7. **Step 3, the toolkit** is the folder you unzipped: check that `C:\WebShip\Tools\webship.ps1` exists.
8. **Step 4, the engine plugin:** copy `C:\WebShip\Plugins\WebShip` to
   `C:\Program Files\Epic Games\UE_5.9\Engine\Plugins\Marketplace\WebShip` (administrator; skip it when
   `Plugins\WebShip\Binaries\Win64` is empty). Create a file `.webship-version` in the copy holding the plugin's
   version (the `VersionName` in `WebShip.uplugin`, for example `0.6.12`).
9. **Step 5, the viewer tools:** `powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\setup-pc.ps1`. It checks
   Node.js and Chrome, and installs the three.js packages, KTX-Software 4.4.2 and Open Image Denoise 2.5.1 (SHA-256
   checked, unpacked into `C:\Program Files\WebShip\tools` for every account when run as administrator, else into
   `%LOCALAPPDATA%\WebShip` for this account; nothing added to the system). Each line says OK, WARN or FAIL. It ends
   with `WEBSHIP_SETUP PASS`; run it again at any time. `-CheckOnly` reports without downloading.
10. **Step 6, GPU Lightmass:** nothing to do. The fixed GPU baker is built on the first GPU bake (Visual Studio with
    **Game development with C++**, about 2 minutes, once per engine install).
11. **Step 7, build node only:** install Docker Desktop and start it once. Create a local, non-administrator Windows
    account for the batch; sign in once, open Twinmotion and sign in; set automatic sign-in for it (`netplwiz`, or
    Sysinternals Autologon, which stores the password encrypted); set the screen never to turn off and the PC never to
    sleep; no lock screen on wake-up.
12. **Step 8, `machine.json` and the report:** create `C:\WebShipData` with the folders `inbox`, `jobs`, `out`, `machines`.
    Write `%ProgramData%\WebShip\machine.json` as UTF-8 **without** a BOM (Notepad's "UTF-8" is fine, PowerShell's
    `Set-Content -Encoding UTF8` is not):

    ```json
    {
      "role": "workstation",
      "webship_root": "C:\\WebShip",
      "engine_dir": "C:\\Program Files\\Epic Games\\UE_5.9\\Engine",
      "projects_root": "C:\\WebShipProjects",
      "data_root": "C:\\WebShipData"
    }
    ```

    Every key is optional (`role` is `workstation` or `buildnode`). Then write the report with the `doctor.py --machine`
    command above and open `C:\WebShipData\machines\<computer>.html`.

## 4. Add WebShip to a project

**With buttons, no PowerShell:** in Unreal, **New Project ▸ WebShip ▸ WebXR (WebShip)**. The WebShip panel opens on its
**Start** tab: import the Datasmith file exported from Twinmotion, then follow the six steps down to the web page and the
headset (USER_GUIDE chapter 6).

**From a Twinmotion scene, with PowerShell:** WebShip creates the Unreal project for you, with the plugin already linked. Close
Twinmotion's export dialog, then:

```powershell
C:\WebShip\Tools\tm-intake.ps1 -Tm D:\Scenes\MyScene.tm -Projects D:\UnrealProjects
```

`-Projects` is the folder the new project goes into (default: `projects_root` in `machine.json`, else `C:\WebShipProjects`). See USER_GUIDE chapter 6.

**An existing Unreal project:** close its editor, then:

```powershell
C:\WebShip\Tools\install-into-project.ps1 -Project D:\UnrealProjects\MyProject
```

This creates `MyProject\Plugins\WebShip` as a **link** to `C:\WebShip\Plugins\WebShip`, so all your projects share
one copy and an update reaches them all. It also enables WebShip in the `.uproject` for the editor only, which keeps
it out of the web and Quest builds. The project gets no copy of the plugin: if you send it to someone, they install
WebShip too.

**Plugin zips only** (no toolkit): unzip each into `MyProject\Plugins\`, so you get `MyProject\Plugins\WebShip\WebShip.uplugin`.
Enable the engine plugins **Python Editor Script Plugin** and **Editor Scripting Utilities** (Edit ▸ Plugins), then
restart the editor.

## 5. Check that it works

1. Open the project. The **Output Log** shows `WebShip: toolsets registered`.
2. A **WebShip** menu appears in the editor's menu bar, and a **WebShip** button in the Level Editor toolbar.
3. **WebShip ▸ Check setup (doctor)** lists every requirement as PASS, WARN or FAIL, including the "three.js: ..." lines for
   Node.js, the packages, KTX-Software and Open Image Denoise. Each FAIL line says what's missing.
4. Optional end-to-end test: **WebShip ▸ Export for three.js / WebXR (and preview)**. A console window runs the export
   and your browser opens the scene.

## 6. Update to a new release

1. Close every Unreal window. The installer stops with a message while one is open: Unreal keeps the plugin's files in use.
2. Rename your current folder (for example `C:\WebShip` → `C:\WebShip-old`).
3. Unblock the new toolkit and unzip it to the same place (`C:\`, so it becomes `C:\WebShip` again), then run
   `Tools\install\Install-WebShip.ps1 -Update` (from an administrator PowerShell). By hand: repeat steps 4, 8 and 9 above.

Or double-click `C:\WebShip\Tools\install\WebShip-Setup.cmd` (section 3), or run `C:\WebShip\Tools\install\Get-WebShip.ps1` (administrator): they do steps 2 and 3 for you and run the installer with
`-Update`, wherever your WebShip folder is. The new version is downloaded and checked before the old folder is renamed.

The projects' links point at the path, so they pick up the new version with nothing to redo. Your projects'
WebShip settings and exports stay in each project's own `WebShip` folder, which an update doesn't touch. When the
new version works, delete the old folder.

## 7. Uninstall

From a project, with its editor closed:

```powershell
C:\WebShip\Tools\install-into-project.ps1 -Project D:\UnrealProjects\MyProject -Uninstall
```

This removes the link and the `.uproject` entry, never the plugin's files.

**Clean a PC: old installs, projects, or all of WebShip.** With a window: `WebShip-Setup.cmd` (section 3), untick **Install or
update WebShip** to only remove. By script: copy `Tools\install\Clean-WebShip.ps1` to the PC (it works alone), close
Unreal, Twinmotion and Blender, and run it from an **administrator** PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\Clean-WebShip.ps1                              # list, choose, type DELETE
powershell -ExecutionPolicy Bypass -File .\Clean-WebShip.ps1 -ListOnly -Look D:\Students  # only look, in one more folder
```

It lists what it found with size and date, then asks: numbers (`1,3-5`), `old` (toolkits an update set aside, unfinished downloads,
the plugin in an engine no longer used), `projects` (made from the WebShip template), `exports` (Twinmotion exports) or `install` (the
WebShip in use, to start again from nothing). **Deleting is final: students' work included.** A project WebShip only imported a scene
into goes by number only. It never deletes git checkouts, network folders, the shared data folder, or Unreal, Twinmotion,
Blender and the other programs. For many PCs, without questions: `-Select old,projects -OlderThanDays 30 -Yes`.

By hand, instead of `install`: delete `C:\WebShip`, `%LOCALAPPDATA%\WebShip`, `C:\Program Files\WebShip`, `C:\ProgramData\WebShip` and, in
the engine, `Plugins\Marketplace\WebShip` and `Templates\TP_WebXR_BP`. A project that ran a GPU bake also has a `Plugins\GPULightmass` link (WebShip's fixed GPU
baker); remove it with `cmd /c rmdir "D:\UnrealProjects\MyProject\Plugins\GPULightmass"`.

## 8. If something goes wrong

| What you see | What to do |
| --- | --- |
| No WebShip menu, and the Output Log says the plugin's module could not be loaded | The plugins were built for another engine version. Open the project and accept the offer to rebuild (needs Visual Studio), or download the release for your engine version |
| "Tools/webship.ps1 not found" when using a menu entry | The plugin was installed from the plugin-only zip. Install the toolkit and link the project to it (section 4) |
| A script window flashes and closes, or says it's "not digitally signed" | The zip wasn't unblocked: `Get-ChildItem C:\WebShip -Recurse \| Unblock-File`, then try again |
| The export's compress step fails on `ktx` | Run `Tools\install\Install-WebShip.ps1` (or `Tools\setup-pc.ps1`) again, and check that its KTX-Software line says OK |
| The GPU bake falls back to the CPU | The bake's output says why (no RTX card, Visual Studio missing, scene too big for the card, or the GPU bake failed). USER_GUIDE, "Bake backend: GPU first" |
| The engine isn't in `C:\Program Files\Epic Games\UE_5.9` | Pass `-EngineDir "D:\Epic\UE_5.9\Engine"` to the scripts |

More problems and fixes: USER_GUIDE chapter 7.
