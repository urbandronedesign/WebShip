---
name: webship
description: Ship the open Unreal project as a Meta Quest 3 VR APK or a web (Wasm/WebGPU) build with the WebShip toolset; start with doctor.
---

# WebShip

WebShip is an internal, editor-only plugin. It turns one project into a **standalone Meta Quest 3 APK** (Android +
OpenXR) and a **web build** (Wasm/WebGPU, no VR). The Quest APK comes first.

## Start with `doctor`

Call the `doctor` tool of the WebShip toolset before anything else. It returns JSON with `android`, `web` and
`project` sections; each check is `ok`, `warn` or `fail`.

- `fail` blocks a build. Fix it first; the `detail` says how.
- `warn` doesn't block a build. A missing Quest under `Quest (adb)` only matters for installing.
- `JDK` set to `warn` means the JDK is newer than 21. That's unverified with UE 5.9; if Gradle fails, use JDK 21.

## Light baking tools

- `bake_audit` (read-only): checks the open map against the bake rules and writes `WebShip/reports/bake_audit.md`.
  `by_severity.fail` / `fails` are problems only the source (Twinmotion, SketchUp, the DCC) can fix.
- `bake_report`: reads the newest bake in the editor logs and writes `WebShip/reports/bake_report.md`.
- Applying the audit's fixes is the `audit` step of `Tools\tm-step.ps1` (headless) or WebShip > Light baking in the editor.

## Rules

- Never add a WebShip or ToolsetRegistry entry without `"TargetAllowList": ["Editor"]`: it crashes a Wasm cook.
- XR plugins go in the `.uproject` with `"PlatformAllowList": ["Win64", "Android"]`, so no VR reaches the web build.
- Builds run headless from `Tools\webship.ps1` (`-Target Quest` or `-Target Web`), not inside the editor. Web
  builds always pass `Templates\Web\NeverCook.txt` and are checked with the engine's `check_stage.py`.
- People do the same steps from the **WebShip** menu in the editor menu bar (`Docs\USER_GUIDE.md`); point them
  there rather than to Python commands.
