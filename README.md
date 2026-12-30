# WebShip

Unreal Engine 5.9 tooling that turns a **Twinmotion** (or SketchUp) scene into an optimized, light-baked Unreal
project, then ships it as a **web build** (Wasm/WebGPU or a three.js/WebXR viewer) and for the **Meta Quest 3**.

| Folder | What it is |
|---|---|
| `Plugins/WebShip` | Editor-only plugin, mostly Python, plus one small editor-only C++ module (`WebShipEditor`: the editor's styles and toasts for the panel): the scene check, planner, optimizer, material and lighting steps, the bake audit, the WebShip menu and panel. |
| `Plugins/WebShipXR` | Runtime C++ module for the native Quest build: hand-pinch teleport and select, a variant menu, floor spawn (Win64 + Android). |
| `Tools/` | The headless pipeline: `setup-pc.ps1` (once per PC), `install-into-project.ps1`, `tm-intake.ps1` (Twinmotion → new project), `tm-step.ps1` (one prep step, or all of them), `webship.ps1` (builds), `three/` (three.js/WebXR export and viewer). |
| `Plugins/WebShip/Content/Docs/` | The manual, in English ([manual_en.md](Plugins/WebShip/Content/Docs/manual_en.md)) and French ([manual_fr.md](Plugins/WebShip/Content/Docs/manual_fr.md)). In Unreal: **WebShip ▸ Help ▸ Open WebShip guide**. |
| `Docs/` | `INSTALL.md` (install), `USER_GUIDE.md` (reference), the three.js viewer, Quest setup, plans and design notes. |
| `Tests/` | Plain-Python tests for the parts that run without the editor. `Tools\test.ps1` runs them all, with the viewer's Node tests. |
| `WebShipHost.uproject`, `Source/`, `Config/` | A minimal host project the plugins compile in. |

**Blender scenes work too**: the WebShip for Blender add-on writes a USD that the same pipeline takes through to the web page and the Quest app (manual: [Preparing a Blender scene](Plugins/WebShip/Content/Docs/manual_en.md#4b-preparing-a-blender-scene)).

Status: experimental, version 0.6.12, Windows only, Unreal Engine 5.9.

## Twinmotion → baked Unreal project

**With buttons:** in a new **WebXR (WebShip)** project, the WebShip panel's **Start** tab goes from the Datasmith file to the
web page and the headset: import, best-quality area, prepare and bake, look, export, headset. **From PowerShell:**

```powershell
# 1. Import: one manual click in Twinmotion (File > Export to Datasmith), the rest is automatic
Tools\tm-intake.ps1 -Tm D:\Scenes\MyScene.tm

# 2-3. Optimize and bake, headless (close the project's editor first)
Tools\tm-step.ps1 -Project E:\UE5Projects\MyScene -Step all
```

`-Step all` runs plan, optimize, materials, lighting, start, vr, ship and bake. It skips the bake when the scene got
dynamic lighting (`exterior_mode` `dynamic`). It stops at the first step that fails; resume with `-From <step>`. Each step can also
be run on its own, with a report in `<Project>\WebShip\reports\`. Details: [Docs/USER_GUIDE.md](Docs/USER_GUIDE.md), section 6.

## Install

Download **`WebShip-<version>-UE5.9.0-Toolkit.zip`** from [Releases](../../releases), unblock it, unzip it to a short
path such as `C:\WebShip`, and run `Tools\setup-pc.ps1` once. Then link the plugin into a project with
`Tools\install-into-project.ps1 -Project <your project>`, or start from Twinmotion with `Tools\tm-intake.ps1`.
Requirements, the plugin-only zips, updating and uninstalling: **[Docs/INSTALL.md](Docs/INSTALL.md)**.

Cloning this repo works too: the same layout, but the plugins aren't compiled, so you need Visual Studio 2022 with C++.

## Try it with a ready-made scene

[**G4 gallery scene**](https://github.com/urbandronedesign/WebShip/releases/tag/g4-gallery-scene-1): a Twinmotion 2027.1 scene (130 MB) of a gallery and its
surroundings, with 10 spotlights and the best-quality area already set. Unzip the folder, open `G4_gallery.tm`, then follow
the panel's **Start** tab.

## License

[MIT](LICENSE). The bundled sky HDRI (`Plugins/WebShip/Templates/HDRI/`) is from Poly Haven under CC0; see its own
`LICENSE.txt`.
