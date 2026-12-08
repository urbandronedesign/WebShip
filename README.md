# WebShip

Two Unreal Engine 5.9 plugins that ship one project as a **web build** (Wasm/WebGPU) and a **Meta Quest 3 VR app**.

| Plugin | What it is | Platforms |
|---|---|---|
| **WebShip** | Editor-only tooling, written in Python (no compiled module): checks the project, plans and runs the web and Quest builds. | Editor |
| **WebShipXR** | Runtime VR walkthrough for the Quest builds: hand-pinch teleport and select, a variant menu, floor spawn. | Win64, Android |

Status: experimental, version 0.1.0.

## Install

1. Download the zips for your engine version from [Releases](../../releases).
2. Unzip each into your project's `Plugins/` folder, so you get `Plugins/WebShip/WebShip.uplugin` and `Plugins/WebShipXR/WebShipXR.uplugin`.
3. Open the project. WebShip needs the **Python Editor Script Plugin** and **Editor Scripting Utilities**, both of which ship with the engine.

The WebShipXR zip includes prebuilt binaries for UE 5.9.0. On another engine version, build it from source: put this repo's `WebShipXR/` folder in a C++ project's `Plugins/` folder and compile.

## License

[MIT](LICENSE). The bundled sky HDRI (`WebShip/Templates/HDRI/`) is from Poly Haven under CC0; see its own `LICENSE.txt`.
