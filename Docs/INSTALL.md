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

## 2. What else you need

**Required:**

| What | Why |
| --- | --- |
| Windows 10 or 11, 64-bit | WebShip's scripts and the GPU baker are Windows-only |
| Unreal Engine **5.9** from the Epic Games Launcher | The plugins are built for it. The scripts expect it in `C:\Program Files\Epic Games\UE_5.9`; elsewhere, pass `-EngineDir` to them |
| [Node.js](https://nodejs.org) 20 or newer (LTS) | The three.js export: compression, lightmap processing, the viewer's local server |
| [7-Zip](https://www.7-zip.org) | Only for the setup script, to unpack the texture compressor |

**Recommended or needed for some features:**

| What | Needed for |
| --- | --- |
| NVIDIA RTX graphics card, 8 GB or more | Fast light baking on the GPU (GPU Lightmass). Without one, WebShip bakes on the CPU, which is much slower on big scenes |
| Visual Studio 2022 with **Game development with C++** | Building WebShip's fixed GPU Lightmass on the first GPU bake (about 2 minutes, once per engine install), rebuilding the plugins for another engine build, and the native Quest app |
| Google Chrome | Automatic screenshots of the web export, and plant stand-in cards for distant vegetation |
| Twinmotion 2025.2 | Starting from a Twinmotion scene (USER_GUIDE chapter 6) |
| Android SDK, NDK and JDK 21, and the engine's Android support | The native Quest app only: [ANDROID_QUEST_SETUP.md](ANDROID_QUEST_SETUP.md). The three.js page needs none of this: the Quest Browser opens it |

## 3. Install the toolkit (once per PC)

1. **Download** `WebShip-<version>-UE<engine>-Toolkit.zip`.
2. **Unblock it** before unzipping. Windows marks downloaded files, and some scripts and DLLs then refuse to run.
   Right-click the zip ▸ **Properties** ▸ tick **Unblock** ▸ **OK**, or in PowerShell:

   ```powershell
   Unblock-File "$env:USERPROFILE\Downloads\WebShip-0.2.0-UE5.9.0-Toolkit.zip"
   ```

3. **Unzip it** to a short path that you'll keep. The zip holds one `WebShip` folder: extracted to `C:\`, it gives
   `C:\WebShip`, the path used on this page. Every project links to this folder, so don't leave it in Downloads or
   move it later.
4. **Run the setup script** in PowerShell:

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\setup-pc.ps1
   ```

   It checks Node.js and Chrome, and installs the rest:
   - the three.js packages, in `Tools\three\node_modules`;
   - KTX-Software 4.4.2, the texture compressor;
   - Open Image Denoise 2.5.1, the lightmap denoiser.

   Both tools are downloaded from their official GitHub releases, checked against a fixed SHA-256 and unpacked into
   `%LOCALAPPDATA%\WebShip`, with nothing added to the system. Each line says OK, WARN (optional, missing) or FAIL
   (required, missing, with what to do). It ends with `WEBSHIP_SETUP PASS`. Run it again at any time; it skips what
   is already there. `-CheckOnly` reports without downloading.

## 4. Add WebShip to a project

**From a Twinmotion scene:** WebShip creates the Unreal project for you, with the plugin already linked. Close
Twinmotion's export dialog, then:

```powershell
C:\WebShip\Tools\tm-intake.ps1 -Tm D:\Scenes\MyScene.tm -Projects D:\UnrealProjects
```

`-Projects` is the folder the new project goes into (default `E:\UE5Projects`). See USER_GUIDE chapter 6.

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

1. Close every editor that uses WebShip.
2. Rename your current folder (for example `C:\WebShip` → `C:\WebShip-old`).
3. Unblock the new toolkit and unzip it to the same place (`C:\`, so it becomes `C:\WebShip` again), then run
   `Tools\setup-pc.ps1` again.

The projects' links point at the path, so they pick up the new version with nothing to redo. Your projects'
WebShip settings and exports stay in each project's own `WebShip` folder, which an update doesn't touch. When the
new version works, delete the old folder.

## 7. Uninstall

From a project, with its editor closed:

```powershell
C:\WebShip\Tools\install-into-project.ps1 -Project D:\UnrealProjects\MyProject -Uninstall
```

This removes the link and the `.uproject` entry, never the plugin's files. Then delete `C:\WebShip` and
`%LOCALAPPDATA%\WebShip`. A project that ran a GPU bake also has a `Plugins\GPULightmass` link (WebShip's fixed GPU
baker); remove it with `cmd /c rmdir "D:\UnrealProjects\MyProject\Plugins\GPULightmass"`.

## 8. If something goes wrong

| What you see | What to do |
| --- | --- |
| No WebShip menu, and the Output Log says the plugin's module could not be loaded | The plugins were built for another engine version. Open the project and accept the offer to rebuild (needs Visual Studio), or download the release for your engine version |
| "Tools/webship.ps1 not found" when using a menu entry | The plugin was installed from the plugin-only zip. Install the toolkit and link the project to it (section 4) |
| A script window flashes and closes, or says it's "not digitally signed" | The zip wasn't unblocked: `Get-ChildItem C:\WebShip -Recurse \| Unblock-File`, then try again |
| The export's compress step fails on `ktx` | Run `Tools\setup-pc.ps1` again, and check that its KTX-Software line says OK |
| The GPU bake falls back to the CPU | The bake's output says why (no RTX card, Visual Studio missing, scene too big for the card, or the GPU bake failed). USER_GUIDE, "Bake backend: GPU first" |
| The engine isn't in `C:\Program Files\Epic Games\UE_5.9` | Pass `-EngineDir "D:\Epic\UE_5.9\Engine"` to the scripts |

More problems and fixes: USER_GUIDE chapter 7.
