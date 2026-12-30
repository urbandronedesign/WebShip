# A native Quest app from the three.js viewer (webxr-to-native)

The web viewer (THREE_VIEWER.md), with the scene inside, as an ordinary Quest APK: no browser, no server, no
certificate warning, installable by sideloading or through the Horizon Store. It uses
[webxr-to-native](https://github.com/Srile/webxr-to-native) (MIT): V8 runs the viewer's JavaScript, WebGL 2 goes
straight to the Quest's GLES driver, and WebXR is IWER driven by OpenXR. The rule: **the APK is one to one with the
web page in the Quest Browser** — the same files, the same code, the same decisions, so the same lightmaps, probes,
sky, foliage budget, locomotion, grab and menu. Section 7 says what is the same, what can still differ and why, and how
it is checked.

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
  (it can be another drive).
- The Quest in developer mode, on USB, with **Allow USB debugging** accepted, to install.

## 2. Make the app folder (Windows)

```powershell
cd Tools\three
npm install                                  # once: esbuild is a dev dependency
node native\build.mjs --project <Project> --name "Serre"
```

It writes `<project>\WebShip\three\native\` (next to the export, never in the repo):

| | |
| --- | --- |
| `dist\index.html` | the viewer's page without the CDN import map (the host draws no HTML) |
| `dist\main.js`, `chunk-*.js` | the viewer bundled with three.js and three-mesh-bvh from `node_modules`, flagged native |
| `dist\basis\` | the KTX2 transcoder, served from the APK |
| `dist\profiles\` | the controller and hand models (WebXR input profiles) the web page takes from a CDN; downloaded once from the same pinned URL into a cache, so the first build needs the internet |
| `dist\scene\` | the export, by `Tools/three/publish_files.json` (below) |
| `dist\site.json` | the loading screen's title and picture, as the site's |
| `host.json` | the app: name, package id (`com.webship.<project>`), `xr.autoEnter`, `local-floor`, 72 Hz, canvas text |

Options: `--package <id>` (Android application id; keep it once the app is installed or published), `--rate 90`,
`--query "tour=auto"` (the page's `?` parameters, see section 7), `--out <dir>`. The folder also runs in a desktop
browser (`python -m http.server -d dist`), which is a quick check that nothing still comes from the CDN.

**One list of files.** `Tools/three/publish_files.json` says what the viewer reads and where each file comes from
(fallbacks included: the project's `WebShip/variants.json` and `thumb.jpg`). The site (`webship/three.py` make_site),
this build, the preview server (`serve.py`) and the screenshot gate (`tests/visual/shots.mjs`) all read it, and
`tests/publish_files.test.mjs` scans the viewer's sources and fails on a path the list does not account for. A new
file the viewer learns to read goes into that list once, and every package carries it.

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
$app = "<Project>\WebShip\three\native"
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
| Controllers or hands invisible | The build could not download the input profiles (offline, nothing cached): it says so with a WARNING. Build once online. |
| Menu / loading panel without text | `host.json` lacks `"web": {"canvasText": true}` (rebuild the folder: build.mjs sets it). |

## 7. Same as the web page: what, what can differ, how it is checked

**Native mode** (`globalThis.WS_NATIVE`, set by the bundle; `viewer/native.js`) changes only what cannot be the same (and leaves out
the page's touch controls, `touch.js`: the app draws no page):

| Difference | Why it cannot be avoided |
| --- | --- |
| three.js, the transcoder (`basis/`) and the controller / hand models (`profiles/`) come from the app, not a CDN | no network in the app (`network.allow` is empty); the files are three's own and the same pinned registry, so the bytes are the same |
| no ENTER VR button; the app offers the session at launch (`xr.autoEnter` grants it) with the button's features (`local-floor`, `bounded-floor`, `layers`, `hand-tracking`) | the host draws no HTML; `layers` keeps the projection layer and the one-pass multiview the browser uses (without it the host renders side by side) |
| leaving VR quits the app (`window.close()`) | the host would otherwise show an empty flat window in the headset |
| the user agent the viewer reads says **Quest 2** on an Adreno 6xx | the host says "Quest 3" on every headset; the Quest 2 Browser gets a 0.85 framebuffer scale, the Quest 3's 1.0 |
| the controllers are shown as **Touch Plus** on an Adreno 7xx | the host reports Touch v3 (the Quest 2's controllers) everywhere; the Quest 3 Browser reports Touch Plus |

Everything else is the browser's path because the host is built to look like the Quest Browser: its user agent
contains `OculusBrowser` and `Quest`, so every device test (scene tier, foliage budget and grass thinning, SSR off,
wind cap, 128 px probes, light layers, clear glass, particles) answers as on the headset's browser, and
`tests/native.test.mjs` holds those answers to the Quest Browser's.

**Parameters.** The APK has no address bar: `location.search` is `host.json` `web.query`, empty by default, so the app
gets the bare page's defaults — the same as the site's link. `--query` sets others (a share link's `pos`/`yaw`, `tour=auto`,
`hz=90`...), read exactly as in the browser.

**What webxr-to-native supports** (read from its source; the details are in its README):

| Viewer feature | In the app |
| --- | --- |
| WebGL 2, three r186, ASTC / ETC2 KTX2, `WEBGL_debug_renderer_info` (the driver's real GPU name) | supported (no BC formats on a Quest: the transcoder picks ASTC, as in the browser) |
| `OCULUS_multiview` / `OVR_multiview2`, MSAA multiview | supported when the driver has them (the Quest's does), through projection layers only |
| WebXR projection layers, `scaleFactor`, `fixedFoveation` (`XR_FB_foveation`, nearest of 4 levels), `updateTargetFrameRate` | supported (frame-rate control untested upstream) |
| controllers (xr-standard, haptics pulse), hand joints, select / squeeze | supported |
| KTX2 transcoding in workers (blob URL worker + wasm), `createImageBitmap` with options, `fetch` + HEAD + 404 | supported (each worker is a 512 MB V8 isolate; `hardwareConcurrency` is always 4, which is the viewer's Quest cap anyway) |
| dynamic `import()`, top-level await | supported (bundled by esbuild; no import maps) |
| Canvas 2D text (menu, loading panel, tour, HUD) | shim: `web.canvasText` in host.json (off by default: no text at all) |
| CDN files (three, transcoder, input profiles) | shim: carried in `dist/` |
| `navigator.clipboard` (photo mode's share link), `MutationObserver` (the VR button's texts) | missing; the first is guarded (the link still shows on the panel), the second is never used in the app |
| photo mode: download (`<a download>`) and share link | the PNG is likely not saved (no download folder in the host, not verified); the share link / QR code is built from `location` = `https://app.local/...`, which opens nothing outside the app (a known difference: a public site URL for it would be a new build option) |
| loading progress | one jump to 100 % per file (the host reads a body in one chunk); the totals are the same |

**What can still differ** (only the headset can tell): the GLES driver compiles the viewer's shaders directly (the
browser validates them first: a quirk of Adreno's compiler can show only in one), the default refresh rate (72 Hz is
asked for, as the browser's WebXR default; check `session.frameRate` in the log), foveation steps, a Quest Pro (Adreno
650 like a Quest 2: it gets the Quest 2's 0.85 scale where its browser gives 1.0, and Touch v3 models instead of
Touch Pro), the canvas fonts (the platform's sans-serif; `monospace` in the debug HUD may fall back to it), and the
frame time.

**The parity check** (`Tools/three/native/parity.mjs`):

```powershell
cd Tools\three
node native\build.mjs --project <Project>
node native\parity.mjs <Project>                       # --stops N, --threshold 0.98, --out <dir>
```

It serves (a) the web viewer as published (`publish_files.json`, three from the CDN) with the Quest 3 Browser's user
agent and (b) `dist/` as packed, with webxr-to-native's user agent, renders the start and every `tour.json` stop in
one desktop Chrome at 1280x720, and compares the pictures (SSIM, PSNR), draw calls, triangles, exposure and the
viewer's own decisions (every `[webship]` line that says what it chose, timings blanked), plus which files were
missing. Exit 1 when a view is under the threshold or anything differs. `--web-ua desktop` is the negative control
(the desktop tier on the web side): it must fail. A desktop Chrome is not the Quest's GLES: this checks the code and
the files, the headset checks the rest. On Serre (2026-12-12): both views SSIM 1.0000 (identical pixels), 439 draw
calls and 2.40 M triangles on both sides, exposure 8.228 on both, all 16-17 logged decisions identical; the negative control: SSIM
0.934 and 10 differing decisions (SSR, foliage tier, grass thinning, exposure).
