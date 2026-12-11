# From an Unreal scene to a WebXR experience (local network or GitHub Pages)

This is the whole path, start to finish: an Unreal 5.9 map becomes a web page that runs in a desktop browser **and in
VR in the Quest 3 Browser** (ENTER VR). You host it either on this PC for the local network, or on GitHub Pages
for a public link. Each step gives the editor menu and the PowerShell command; use whichever suits.

Details live elsewhere and are linked where they matter: viewer reference [THREE_VIEWER.md](THREE_VIEWER.md),
publishing details [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md).

## 0. Which web export? Only one does VR

WebShip makes two different web outputs. They are easy to confuse.

| | **three.js / WebXR viewer** (this guide) | Unreal web build (Wasm/WebGPU) |
| --- | --- | --- |
| VR in the Quest Browser | **Yes** (ENTER VR) | **No, never**: Unreal 5.9's web platform has no XR |
| What it is | The map exported to glTF (with its baked lightmaps), shown by a small three.js app | The whole game compiled to WebAssembly |
| Size (Vol3) | ~67 MB | ~470 MB |
| Made by | **WebShip ▸ three.js / WebXR ▸ Export** (`Tools\three\export-all.ps1`) | **WebShip ▸ Build web** (`webship.ps1 -Target Web`) |
| Folder | `<Project>\WebShip\three\` | `<Project>\Build\Web\Wasm`, `Saved\WebShip\Web-*` |

If a page opens in the headset as a flat window with no ENTER VR, check first that it's the three.js viewer.

```
Twinmotion / Datasmith import
  └─ tm-step: plan ... lighting ─► AUDIT (fixes + fails on "fix in the source") ─► [testbake + testbake_gate] ─► bake ─► bakereport
                                                                                   (opt-in measured gate)
Unreal map (baked)                         <Project>\WebShip\three\
  ├─ collision  ──►  collision.glb/.json      walk, teleport, start point
  ├─ gltf       ──►  scene.glb + scene.json   lit scene with the baked lightmaps
  ├─ denoise    ──►  scene.glb (+ scene_raw.glb)  lightmaps denoised + dilated
  ├─ audit      ──►  lightmap_audit.json      scores the lightmaps (reports\bake_quality.md)
  ├─ probes     ──►  probes.json              reflections, mirrors
  ├─ lights     ──►  lights.json (+ sky.hdr, effects.json)  lights not baked into the lightmaps, the sky, particle anchors
  ├─ tour       ──►  tour.json                Twinmotion cameras as tour stops
  ├─ compress   ──►  scene_c/ (KTX2 + meshopt; every file < 100 MB, site < 1 GB; opt-in scene_c_hd/ for desktops)
  └─ shots      ──►  shots/<date>/            headless screenshots for the visual regression check (optional)
tm-step -Step bakelayers (after the export) ──►  scene_c/layers.json + scene_c/layers/   light switches + lighting scenarios
<Project>\WebShip\variants.json               grabbable objects + variant menu (optional)
          │
          ├─► this PC / local network: serve_https.py  ──►  https://<PC address>:8960/   (section 5)
          └─► GitHub Pages: site folder + repo        ──►  https://<account>.github.io/<repo>/  (section 6)
```

## 1. Once per PC

| What | Why | Check / install |
| --- | --- | --- |
| Unreal 5.9 | runs the exporters headless | `C:\Program Files\Epic Games\UE_5.9` |
| Node.js | the compression step | `node --version` |
| Packages in `Tools\three` | the compression step | `cd E:\UE5Projects\WebShip\Tools\three; npm ci` |
| KTX-Software 4.4.2 | texture compression | in `%LOCALAPPDATA%\WebShip\KTX-Software-4.4.2` ([THREE_VIEWER.md](THREE_VIEWER.md) §1) |
| Open Image Denoise 2.x (optional) | lightmap denoising before compression | the Windows x64 zip of [github.com/RenderKit/oidn/releases](https://github.com/RenderKit/oidn/releases) unzipped into `%LOCALAPPDATA%\WebShip\` (`oidn-2.5.1.x64.windows\bin\oidnDenoise.exe`); without it the export only dilates the lightmap charts ([THREE_VIEWER.md](THREE_VIEWER.md) §1) |
| Git for Windows | its `openssl` makes the HTTPS certificate (section 5); `git` for section 6 | `git --version` |
| GitHub CLI `gh`, logged in | GitHub Pages only (section 6) | `gh auth status` |

**Check it all at once** (the editor's **WebShip ▸ Check setup** shows the same "three.js: ..." rows):

```powershell
$Py = "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
& $Py E:\UE5Projects\WebShip\Plugins\WebShip\Content\Python\webship\three.py check E:\UE5Projects\<Project>
```

All lines should say `OK` (Open Image Denoise is optional: a warning only).

## 2. Once per project

1. **Link WebShip into the project** (editor closed). The exporters import WebShip's Python from the project.
   ```powershell
   E:\UE5Projects\WebShip\Tools\install-into-project.ps1 -Project E:\UE5Projects\<Project>
   ```
2. **Enable the GeometryScripting plugin** (Edit ▸ Plugins), editor-only; the collision export needs it.
3. **Audit, then bake the lighting** of the map. The web scene's light *is* the lightmaps: an unbaked map exports
   flat and dark. Bake problems (lightmaps on soda cans, overlapping lightmap UVs, 8192-pixel grass atlases) used to
   show only after a bake of 20 minutes to 2 hours, so check first:
   - **WebShip ▸ Light baking ▸ Bake audit: what to keep out of the light bake** lists them, **Apply bake audit
     advice** fixes the ones WebShip can fix (one undo step). A Twinmotion project does this by itself: the `audit`
     step of `tm-step.ps1 -Step all` runs before the bake and fails only on what the source model must fix
     (the report's "Fix in the source").
   - **Optional, to try settings fast:** a **test bake** (`tm-step.ps1 -Step testbake`, editor closed) bakes a copy of
     the map at Preview quality and scores it; `-Compare 1,2` compares two runs. See USER_GUIDE section 6.3.
     To make the numbers a **gate**, put `"lighting": {"bake_gate": "measured"}` in `WebShip\intake.json`: `-Step all`
     then runs `testbake` and `testbake_gate` before the Production bake and **stops** when the black share or the noise
     of the Preview lightmaps is above the profile's `test_bake` limits (`reports\testbake_gate.md` has the numbers).
     Off by default; `-Step testbake_gate` alone re-checks the last test bake. The default black-share limit 0.15 is
     calibrated on one scene (Serre_GRP01, capped black share 0.095 Preview / 0.108 Production, judged good by eye);
     tighten per project with intake `lighting.test_bake.black_share_max`. The noise limit (0.08) only bites with
     `test_bake.quality` Medium or above: a Preview test bake reports noise 0.
   - Then **Build ▸ Build Lighting Only** (Production quality for the final one), or `tm-step.ps1 -Step bake`.
     After a bake, `tm-step.ps1 -Step bakereport` (no editor) reads the bake's log into `reports\bake_report.md`
     (result, Lightmass time, lightmap sizes, meshes Lightmass warned about); `-Step all` runs it by itself.
     Save afterwards. Compress Lightmaps must stay **off** for the web (the audit turns it off): the exporter reads the
     lightmaps back from the GPU, so compression blocks would end up in the web scene.
4. **Place a PlayerStart** where the visitor should appear, facing the way they should look. VR starts there.
5. *(Optional)* **Grabbable objects and the variant menu**: **WebShip ▸ Grab and variants** with a selection
   (USER_GUIDE, "three.js / WebXR"). They go to `<Project>\WebShip\variants.json`, read live by the viewer: no
   re-export needed after a change, just reload the page.

## 3. Export

**In the editor:** open the map, then **WebShip ▸ three.js / WebXR ▸ Export for three.js / WebXR (and preview)**. It
saves, exports in its own window, and opens the desktop preview when it's done.

**Or from PowerShell** (the editor may stay open; it exports what is **saved on disk**):

```powershell
E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\<Project> [-Map /Game/Maps/MyMap]
```

- Map: `-Map`, else the project's Game Default Map.
- One step only: `-Only collision,gltf,denoise,audit,probes,lights,tour,compress,shots` (e.g. `-Only gltf,denoise,audit,compress` after a re-bake).
- Time: a few minutes. Vol3: collision 156 s, lit scene 117 s, probes 11 s, lights 12 s, compress 36 s.

**The steps, in order, and what each writes** (all under `<Project>\WebShip\three\` unless noted):

| Step | What it does | Writes |
| --- | --- | --- |
| `collision` | Walkable and solid geometry | `collision.glb`, `collision.json` |
| `gltf` | The lit scene with the baked lightmaps (and, when the editor module is built, each lightmap's directional term). Each material is baked once, not once per mesh (a scene with 140 computed materials went from over 48 minutes to 12) | `scene.glb`, `scene.json` |
| `denoise` | Open Image Denoise on the lightmap atlases plus chart dilation (dilation only without the denoiser; off with `"web": {"denoise": false}`) | `scene.glb` rewritten, the export kept as `scene_raw.glb` |
| `audit` | Scores the baked lightmaps (waste, black share, noise, clipping, seams) | `lightmap_audit.json`, `WebShip\reports\bake_quality.md` |
| `probes` | Reflection captures and planar mirrors | `probes.json` |
| `lights` | Lights that are not in the lightmaps, the sky, the Twinmotion effect anchors | `lights.json`, `sky.hdr`, `effects.json` (copied from the Effects step) |
| `tour` | The map's cameras, the Twinmotion images the export dropped (from the `.tm` pose) and the PlayerStart as tour stops (those outside the scene are skipped) | `tour.json` |
| `compress` | KTX2 + meshopt, instancing, draw-call merge, distance culling of small props, quality tiers and budget check | `scene_c/` (and `scene_c_hd/`, `scene_c.json`, `manifest.json`) |
| `shots` | Optional, needs Chrome and `puppeteer-core`: headless screenshots at the start and the tour stops, to compare two exports | `shots\<date>\*.png`, `shots.json` |

Light switches and lighting scenarios are **not** an export step: after the export, `tm-step.ps1 -Step bakelayers`
bakes the layers on a copy of the map and writes `scene_c\layers.json` and `scene_c\layers\` (USER_GUIDE 6.2).
The audit and the lights need no layers: the viewer shows its normal lighting without them.

**Check the result:** `<Project>\WebShip\three\ExportReport.txt` has one line per step, and every one must say `PASS`.
Logs: `<Project>\Saved\WebShip\Logs\three-*.log`.

**Score the lightmaps:** the `audit` step (after `gltf`) measures the baked lightmaps in the exported scene and writes
`<Project>\WebShip\reports\bake_quality.md` (menu: **WebShip ▸ Light baking ▸ Open lightmap quality report**): wasted
texels, black areas, noise, clipping, seams, and compression blockiness, per mesh and overall, with the 20 worst of each.
A FAIL there does not stop the export; it means the scorer could not run. How to read the numbers: USER_GUIDE
section 6.3, "The measured loop". A scene that looks black or blotchy: open this report before re-baking.

**Known caveat: blockiness on small atlases.** The report's *blockiness* column is meant to reveal compressed
lightmaps (4 x 4 blocks). On atlases made of small tiles it reads 1.3 to 1.5 whatever the compression setting, because the tile
and gutter pattern of the atlas itself puts light steps on the block grid. That is **not** DXT compression: do not read it as evidence of compression, and do not re-bake because of it
alone. To know whether the world compresses its lightmaps, read the `compress-lightmaps` row of the bake audit
report: it reads the setting itself (and the audit turns it off).

## 4. Look at it on this PC

```powershell
E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\<Project> -ServeOnly
```

It opens http://127.0.0.1:8960/ in the desktop browser. Walk with WASD + mouse, **F** pick up, **V** variant menu,
**R** back to start. Fix what's wrong here before going to the headset: it's much faster to iterate on the desktop.

## 5. Quest 3 on the local network (no publishing, no cable)

**Why HTTPS:** the Quest Browser offers ENTER VR only on a *secure* page: `https://...` or `http://localhost`. A
page at `http://<PC address>` loads, but stays flat. So the PC serves the scene over HTTPS with its own certificate.

1. On the PC:
   ```powershell
   E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\<Project> -ServeOnly -Lan
   ```
   It prints the address to type, e.g. **`https://192.168.0.20:8960/`**. The first address listed is the right one
   in almost every case (the `172.x` ones are virtual switches for Hyper-V / WSL).
2. In the headset, open the **Browser** and type that address.
3. A warning page says the connection isn't private (the certificate is this PC's own, not from an authority).
   Choose **Advanced ▸ Proceed to ...**. You'll see it again about once per browser session.
4. Wait for the scene, then press **ENTER VR**.

Keep the window open while you use it; closing it stops the server. Anyone on the same network can open the scene
while it runs.

| Problem | Fix |
| --- | --- |
| The page doesn't open in the headset | Same network as the PC? Then Windows Firewall: allow `python.exe` on **Private** networks when Windows asks, or add an inbound rule for TCP 8960. Opening the same `https://` address on the PC proves the server side. |
| Page opens, no ENTER VR | The address is `http://` instead of `https://`, or the warning was closed instead of passed (Advanced ▸ Proceed). |
| Stuck on loading | The headset needs **internet** too: three.js loads from cdn.jsdelivr.net. |
| "port 8960 is already in use" | Another preview is still running: close its window, or pass `-Port 8962`. |

The certificate is made once per PC in `%LOCALAPPDATA%\WebShip\cert\` and remade by itself when the PC's addresses
change. **Other way, with adb:** if the headset is connected and authorized for USB debugging, `-Quest` instead of
`-Lan` serves `http://localhost:8960/` through the cable, with no certificate warning ([THREE_VIEWER.md](THREE_VIEWER.md) §2).

## 6. GitHub Pages (a public link, no PC needed)

**First: may this scene be public?** A Pages site is **always public** (even from a private repo), and the browser
downloads the meshes and textures, so anyone can save them. Your own models are fine. **Marketplace / Fab packs (e.g.
ArchVizInteriorVol3) usually are not.** Client work: ask the client. Private-link options are in
[PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md) §7.

GitHub Pages serves HTTPS, so ENTER VR works there with no warning page.

1. **Make the site folder**: the viewer plus a `scene/` folder, without the uncompressed files. In the editor:
   **WebShip ▸ three.js / WebXR ▸ Prepare web site folder**, or:
   ```powershell
   & $Py E:\UE5Projects\WebShip\Plugins\WebShip\Content\Python\webship\three.py site E:\UE5Projects\<Project>
   ```
   It writes `<Project>\Saved\WebShip\Three-Site` (or a folder you add as a third argument) and fails with a
   reason if a file is over GitHub's 100 MB, or the site is over 1 GB. A scene too big: re-export the compress
   step with a lower texture cap (`cd Tools\three; node compress.mjs <Project> --cap 1024`).
2. **Create the repo and turn Pages on** (once per site):
   ```powershell
   cd E:\UE5Projects\<Project>\Saved\WebShip\Three-Site
   git init -b main
   git add .
   git commit -m "WebXR walkthrough"
   gh repo create <account>/<repo> --public --source . --push
   gh api -X POST "repos/<account>/<repo>/pages" -f "source[branch]=main" -f "source[path]=/"
   ```
   Do **not** use Git LFS: Pages doesn't serve LFS files.
3. **Open it** after 1–2 minutes (the repo's **Actions** tab shows the deployment):
   `https://<account>.github.io/<repo>/`. In the headset: Browser ▸ that link ▸ **ENTER VR**. A QR code or sending
   the link from the phone app saves typing.
4. **Update**: re-export (section 3), redo step 1 (the folder is refreshed and its `.git` kept), then
   `git add .; git commit -m "update"; git push`. Browsers may show the old version for up to 10 minutes.
5. **Take it down**: `gh api -X DELETE repos/<account>/<repo>/pages` (site off, repo kept), or
   `gh repo delete <account>/<repo>`. Copies people already downloaded can't be recalled.

## 7. In the headset

Controllers: left stick = walk where you look (click it to run); right stick forward = aim the teleport arc,
release = go; left/right = 45° turn; grip = grab; left
**X** = variant menu, trigger = press a button. Hands: right pinch held = teleport; pinch near an object = grab;
left pinch = menu.

Too slow? Add options to the link, combined with `&`: `?xrscale=0.8` (lower eye resolution), `?foveation=1`,
`?mirrors=0`, `?lights=0`. Full list: [THREE_VIEWER.md](THREE_VIEWER.md) §4.

## 8. Which server is which

Several local servers look alike. Each runs until its window closes.

| Started by | Port (default) | Serves | VR? |
| --- | --- | --- | --- |
| `export-all.ps1 -ServeOnly` (or `Tools\three\serve.py`) | 8960 | three.js viewer, http, **this PC only** | desktop only |
| `export-all.ps1 -ServeOnly -Lan` (or `Tools\three\serve_https.py`) | 8960 | three.js viewer, **https, whole network** | **yes** |
| `export-all.ps1 -ServeOnly -Quest` | 8960 | three.js viewer, http, through adb to the headset | **yes** |
| `Build\Web\Play_<Project>.bat`, `webship.ps1 -Target Web -ServeOnly` (engine `serve.py --root Wasm`) | 8978 / 8952 | Unreal web build | **never** |

To stop one left running in the background:
`Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object CommandLine -like '*serve*' | Select ProcessId, CommandLine`,
then `Stop-Process -Id <id>`.
