# A native Quest app from the three.js viewer (webxr-to-native)

The web viewer (THREE_VIEWER.md), with the scene inside, as an ordinary Quest APK: no browser, no server, no
certificate warning, installable by sideloading or through the Horizon Store. It uses
[webxr-to-native](https://github.com/Srile/webxr-to-native) (MIT): V8 runs the viewer's JavaScript, WebGL 2 goes
straight to the Quest's GLES driver, and WebXR is IWER driven by OpenXR. What you see is exactly what the web page
shows in VR: the same lightmaps, probes, sky, locomotion, grab and menu.

This is **experimental**: webxr-to-native is young, and the viewer's patched lightmap shaders and planar mirrors
were not written for it. Check a build on the headset before handing it out.

| | Web page (Quest Browser) | Native APK (this page) | Unreal APK (WebShipXR) |
| --- | --- | --- | --- |
| How the visitor gets it | a link | sideload / Horizon Store | sideload / Horizon Store |
| Renderer | three.js | the same three.js | Unreal |
| Internet needed | yes (three.js from the CDN) | no | no |
| Starts in VR | after **ENTER VR** | at launch | at launch |

## 1. What it needs

- The export (`export-all.ps1`: collision, lit scene, `scene_c/`), as for the web page.
- **Linux** for the build: webxr-to-native builds Quest APKs on macOS or x86_64 Linux only. On this PC that is a
  Docker container (`ubuntu:24.04`); Docker Desktop keeps its data on the drive set in its settings
  (here `D:\DockerData`).
- The Quest in developer mode, on USB, with **Allow USB debugging** accepted, to install.

## 2. Make the app folder (Windows)

```powershell
cd Tools\three
npm install                                  # once: esbuild is a dev dependency
node native\build.mjs --project E:\UE5Projects\Serre_GRP01 --name "Serre"
```

It writes `<project>\WebShip\three\native\` (next to the export, never in the repo):

| | |
| --- | --- |
| `dist\index.html` | the viewer's page without the CDN import map (the host draws no HTML) |
| `dist\main.js`, `chunk-*.js` | the viewer bundled with three.js and three-mesh-bvh from `node_modules`, flagged native |
| `dist\basis\` | the KTX2 transcoder, served from the APK |
| `dist\scene\` | the export: collision, probes, lights, sky, variants, `scene_c\` |
| `host.json` | the app: name, package id (`com.webship.<project>`), `xr.autoEnter`, `local-floor`, 72 Hz |

Options: `--package <id>` (Android application id; keep it once the app is installed or published), `--rate 90`,
`--out <dir>`. The folder also runs in a desktop browser (`python -m http.server -d dist`), which is a quick check
that nothing still comes from the CDN.

Native mode (`globalThis.WS_NATIVE`, set by the bundle) changes only three things in the viewer: the transcoder
comes from `basis/`, there is no ENTER VR button, and the app asks for the VR session at launch (`offerSession`,
which `xr.autoEnter` grants) and quits when the session ends.

## 3. The build container (once)

```powershell
docker volume create w2n-work
docker run -d --name w2n -v w2n-work:/work ubuntu:24.04 sleep infinity
docker exec w2n bash -c "apt-get update && apt-get install -y curl ca-certificates git unzip xz-utils cmake ninja-build python3 build-essential && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y nodejs"
docker exec w2n bash -c "cd /work && git clone https://github.com/Srile/webxr-to-native.git && cd webxr-to-native && npm ci && ./tools/setup.sh"
```

`setup.sh` downloads a JDK, the Android SDK + NDK, V8 and the other native libraries into the volume (several GB,
all inside Docker's disk). Running it accepts the Android SDK licence (https://developer.android.com/studio/terms).
After a restart of the PC: `docker start w2n`.

## 4. Build the APK

```powershell
$app = "E:\UE5Projects\Serre_GRP01\WebShip\three\native"
docker exec w2n rm -rf /work/apps-in/serre
docker exec w2n mkdir -p /work/apps-in /work/out
docker cp $app w2n:/work/apps-in/serre
docker exec w2n bash -c "cd /work/webxr-to-native && source tools/env.sh && node tools/pack.mjs /work/apps-in/serre/host.json --out /work/out/serre.apk"
docker cp w2n:/work/out/serre.apk "$app\serre.apk"
```

This is a debug-signed build (fine for sideloading). A store build is `--release --keystore <file>` with
`KEYSTORE_PASS` / `KEYSTORE_ALIAS` set (webxr-to-native's README, "Release builds").

## 5. Install and run (Windows adb)

```powershell
adb install -r -g "$app\serre.apk"
adb shell am start -n com.webship.serregrp01/android.app.NativeActivity
```

In the headset it is under **Library ▸ Unknown sources**. The app only renders while the headset is worn. Controls
are the web page's (THREE_VIEWER.md section 3); leaving VR (the Meta button ▸ Quit) closes the app.

## 6. Problems

| Symptom | Cause / fix |
| --- | --- |
| Black, the app stays in its loading void | The session was not granted: `host.json` needs `"xr": {"autoEnter": true}`. Read the log: `adb logcat -s webxr-host` (the viewer's console lines start with `js:`). |
| Grey or untextured meshes | The KTX2 transcoder didn't load: `dist/basis/` missing (rebuild the folder). |
| Wrong colours / missing lightmaps | A shader the WebGL layer doesn't handle: compare with the Quest Browser and report with the log. |
| `adb: no devices` | USB debugging not accepted in the headset, or the cable is charge-only. |
