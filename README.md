# WebShip

Unreal Engine 5.9 tooling that turns a **Twinmotion** (or SketchUp) scene into an optimized, light-baked Unreal
project, then ships it as a **web build** (Wasm/WebGPU or a three.js/WebXR viewer) and for the **Meta Quest 3**.

| Folder | What it is |
|---|---|
| `Plugins/WebShip` | Editor-only plugin, written in Python (no compiled module): the scene check, planner, optimizer, material and lighting steps, the WebShip menu and panel. |
| `Plugins/WebShipXR` | Runtime C++ module for the native Quest build: hand-pinch teleport and select, a variant menu, floor spawn (Win64 + Android). |
| `Tools/` | The headless pipeline: `tm-intake.ps1` (Twinmotion → new project), `tm-step.ps1` (one prep step, or all of them), `webship.ps1` (builds), `three/` (three.js/WebXR export and viewer). |
| `Docs/` | `USER_GUIDE.md` (start here), the three.js viewer, Quest setup, plans and design notes. |
| `Tests/` | Plain-Python tests for the parts that run without the editor. |
| `WebShipHost.uproject`, `Source/`, `Config/` | A minimal host project the plugins compile in. |

Status: experimental, version 0.1.0, Windows only.

## Twinmotion → baked Unreal project

```powershell
# 1. Import: one manual click in Twinmotion (File > Export to Datasmith), the rest is automatic
Tools\tm-intake.ps1 -Tm D:\Scenes\MyScene.tm

# 2-3. Optimize and bake, headless (close the project's editor first)
Tools\tm-step.ps1 -Project E:\UE5Projects\MyScene -Step all
```

`-Step all` runs plan, optimize, materials, lighting, start, vr, ship and bake. It skips the bake when the scene got
dynamic lighting (exteriors). It stops at the first step that fails; resume with `-From <step>`. Each step can also
be run on its own, with a report in `<Project>\WebShip\reports\`. Details: [Docs/USER_GUIDE.md](Docs/USER_GUIDE.md), section 6.

## Install

**Whole toolkit:** clone this repo. The scripts default to the engine at `C:\Program Files\Epic Games\UE_5.9`
(override with `-EngineDir`) and create projects in `E:\UE5Projects` (override with `-Projects`). Projects created by
`tm-intake.ps1` link the plugin from here. For the three.js tools, run `npm install` in `Tools/three`.

**Plugins only:** download the zips from [Releases](../../releases) and unzip each into a project's `Plugins/`
folder. WebShip needs the engine's **Python Editor Script Plugin** and **Editor Scripting Utilities**. The menu's
pipeline actions need the `Tools/` folder of this repo.

## License

[MIT](LICENSE). The bundled sky HDRI (`Plugins/WebShip/Templates/HDRI/`) is from Poly Haven under CC0; see its own
`LICENSE.txt`.
