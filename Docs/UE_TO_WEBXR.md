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
| KTX-Software 4.4.2 | texture compression | put there by `Tools\setup-pc.ps1`: `%LOCALAPPDATA%\WebShip`, or `C:\Program Files\WebShip\tools` for every account when run as administrator ([THREE_VIEWER.md](THREE_VIEWER.md) §1) |
| Open Image Denoise 2.x (optional) | lightmap denoising before compression | the Windows x64 zip of [github.com/RenderKit/oidn/releases](https://github.com/RenderKit/oidn/releases) unzipped into `%LOCALAPPDATA%\WebShip\` (`oidn-2.5.1.x64.windows\bin\oidnDenoise.exe`); without it the export only dilates the lightmap charts ([THREE_VIEWER.md](THREE_VIEWER.md) §1) |
| Git for Windows | its `openssl` makes the HTTPS certificate (section 5); `git` for section 6 | `git --version` |
| GitHub CLI `gh`, logged in | GitHub Pages only (section 6) | `gh auth status` |

**Check it all at once** (the editor's **WebShip ▸ Check setup** shows the same "three.js: ..." rows):

```powershell
$Py = "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe"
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
| `lights` | Lights that are not in the lightmaps, the sky (and its ground projection: section 10), the Twinmotion effect anchors | `lights.json`, `sky.hdr`, `effects.json` (copied from the Effects step) |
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
**R** back to the start. A phone or tablet gets touch controls by itself. Fix what's wrong here before going to the headset: it's much faster to iterate on the desktop.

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
**X** = menu, right trigger = press a button. Hands: right pinch held = teleport; pinch near an object = grab;
left palm to the face, then touch the wrist button = menu (it stays at the left hand); touch a button with the right index finger.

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

## 9. Glass (thin walls)

Twinmotion (and most archviz exports through Datasmith) models glazing as **thin single-sided panes**: one quad per
pane, no thickness. Serre_GRP01's greenhouse film is that, and its west and north walls face outward, so from inside
the greenhouse they are back faces and the wall is not drawn at all. Other cases: opacity 0 glass (`MI_GlassSide`), which
renders nothing, and glass shaded as a tinted mirror (Twinmotion's glass is Metallic 1).

### Best practice (what the sources say)

| Topic | Practice | Source |
| --- | --- | --- |
| Single plane or two panes | A single pane must be drawn **two-sided** (or it vanishes from behind); glass that has its own back faces (a slab, two back-to-back sheets) stays one-sided, or every pane draws twice | Epic, [Using colored translucent shadows](https://dev.epicgames.com/documentation/en-us/unreal-engine/using-colored-translucent-shadows-in-unreal-engine) ("enable Two Sided if viewers may see the back of the mesh"); [Twinmotion glass materials](https://dev.epicgames.com/documentation/twinmotion/glass-materials); Unreal forum, [Glass window material](https://forums.unrealengine.com/t/glass-window-material/672922) |
| Lighting mode | **Surface ForwardShading** for glass: per-pixel lighting and specular from every light. The default translucency volume is coarse and blurry. Turn on the material's Screen Space Reflections for SSR on it | Epic, [Lit translucency](https://dev.epicgames.com/documentation/en-us/unreal-engine/lit-translucency-in-unreal-engine); [TranslucencyLightingMode](https://docs.unrealengine.com/PythonAPI/class/TranslucencyLightingMode.html) |
| Shading model | UE's physically based thin glass is **Thin Translucent** (Surface ForwardShading, tint from the Thin Translucent output) | Epic, [Lit translucency](https://dev.epicgames.com/documentation/en-us/unreal-engine/lit-translucency-in-unreal-engine); [Improved shading models in 4.25](https://www.unrealengine.com/en-US/tech-blog/improved-shading-models-in-unreal-engine-4-25-and-beyond) |
| Refraction | None for a thin pane: it shifts the view by its thickness only. glTF calls this "thin-walled": transmission without `KHR_materials_volume` ("infinitely thin, no refraction") | [KHR_materials_transmission](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_transmission/README.md), [KHR_materials_volume](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_volume/README.md) |
| Metal | Glass is a dielectric. A metal transmits nothing: "for metallicFactor 1.0 the value of transmissionFactor doesn't matter" | [KHR_materials_transmission](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_transmission/README.md) |
| Reflection vs opacity | A translucent surface's specular is scaled by its opacity, so the classic UE glass raises the opacity toward 1 at grazing angles (Fresnel). Thin Translucent does it physically | Epic, [Using transparency](https://dev.epicgames.com/documentation/en-us/unreal-engine/using-transparency-in-unreal-engine-materials) |
| glTF alpha vs transmission | `alphaMode` is coverage, not physical transparency: a transmissive glass is `OPAQUE` unless it also has cut-outs | [KHR_materials_transmission](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_transmission/README.md) |
| Baked shadows | Lightmass lets light through translucent materials, tinted by Base Color in proportion to Opacity (0 = no shadow, 1 = blocks all). **Cast Shadow as Masked** turns that into an on/off mask | Epic, [Using colored translucent shadows](https://dev.epicgames.com/documentation/en-us/unreal-engine/using-colored-translucent-shadows-in-unreal-engine); engine source `LightmassRender.cpp` |

What the engine source (5.9) adds:
- **CPU Lightmass** exports a translucent material's transmission as `lerp(1, saturate(BaseColor), Opacity)`
  (`Editor/UnrealEd/Private/Lightmass/LightmassRender.cpp`, `MP_Opacity`). Its material compiler fixes the camera
  vector to +Z, so a Fresnel term would read 1 on every vertical pane and make the wall opaque to the bake. The
  Opacity there goes through the Lightmass compiler, so a **LightmassReplace** node gives its `Lightmass` input. The
  BaseColor does **not** (it is compiled with the plain compiler), so it is the realtime base colour.
- **GPU Lightmass** passes `1 - Opacity` through a translucent hit, and for Thin Translucent `Transmission^(1/cos)`
  (`Shaders/Private/PathTracing/PathTracingGPULightmassMaterialHitShader.usf`). It ignores the base colour there, and
  its simplified material takes the `Lightmass` input of a LightmassReplace node.
- **The glTF exporter** writes `KHR_materials_transmission` only for Thin Translucent **and**
  `bExportThinTranslucentMaterials` (off by default), and then as `transmissionFactor = 1 - Opacity`. That is the
  opposite of Thin Translucent's own meaning (Opacity = coverage, 1 for a whole pane), so a correct Thin Translucent
  pane would export as no transmission. It writes `KHR_materials_ior` from the Refraction input only when the material
  uses Index Of Refraction refraction, otherwise ior 1.0. It writes `doubleSided` from the instance's
  `IsTwoSided()`, so instance overrides count. Its material bake replaces the camera vector by the vertex normal
  (`MaterialBaking/Private/ExportMaterialProxy.h`): a Fresnel term with base reflect fraction 0 bakes to 0, so the
  exported opacity is the head-on opacity.

### What WebShip does

**Thin Translucent is not used.** CPU Lightmass ignores the shading model and blocks light by `Opacity`, so a
Thin Translucent pane at opacity 1 would turn the glass opaque in the default bake. The exporter's mapping is also
inverted (above), and Quest support would need its own test. The glass master is the default-lit equivalent instead.

`M_WS_Glass` (built by the Materials step, `materials.py`):
- Translucent, **Surface ForwardShading**, Screen Space Reflections on, **no refraction**.
- **Dielectric:** Metallic 0, Specular 0.5 (F0 0.04, ior 1.5), base colour black. `GlassDiffuse` (default 0) keeps a
  share of the tint as diffuse colour.
- **Opacity** = `lerp(OpacityAmount, 1, Fresnel x FresnelOpacity)` in real time (`FresnelOpacity` 1, 0 = the old flat
  opacity). Through a LightmassReplace, both bakes see `OpacityAmount x (1 - luminance(tint))` with no Fresnel. With
  the black base colour, both bakes then let `1 - op + op x lum(tint)` through. That is the grey level the old
  white-diffuse master let through in CPU Lightmass: white glass casts no baked shadow, and dark glass casts a grey one.
  GPU Lightmass now agrees with CPU (it used to take `1 - OpacityAmount` whatever the tint). The tint's colour does not
  reach the bake. Measured on Serre: with the plain opacity, the 0.42 greenhouse film took 30 % of the floor's light
  (Preview bake, same settings). Do not turn on Cast Shadow as Masked.

The **glass rule** (`materials.glass_rule`, run by the Materials step, idempotent, every change read back):
- **Two-sided per instance**, from the geometry. A triangle counts as single-faced when its surface is open (it has a
  boundary edge once the vertices are welded) and no triangle faces back at it within 5 cm. An instance whose
  placed surface is at least half single-faced gets the instance override Two Sided. A slab or a back-to-back pair stays
  one-sided. `intake.json` `"materials": {"glass": {"two_sided": "auto" | "all" | "none"}}`.
- **Opacity floor:** `OpacityAmount` below 0.05 is raised to 0.05 (`"min_opacity"`). Real clear glass dims what is
  behind it by a few percent, and at 0 it renders nothing in UE.
- **Clear glass is see-through:** clear glass (no opacity map, a near-white tint: luminance 0.8 or more) over 0.15 is
  lowered to 0.15 (`"max_opacity"`, `null` = no cap). Twinmotion authors greenhouse film and display glass at
  0.25-0.42, which reads as frosted panes. Tinted glass, dark glass and water keep their own opacity.
- **Reflection like real glass:** `SpecularAmount` 0.5 on every WebShip glass (`"specular"`; 0.5 = F0 0.04, ior 1.5;
  Twinmotion sets 1, twice as reflective) and `FresnelOpacity` 0.5 (`"fresnel"`: the opacity rises halfway to 1 at
  grazing angles, so a greenhouse roof seen low no longer reads as a white mirror; 1 = all the way, the physical
  value). `null` keeps each instance's own value.
- A lower opacity lets more light through in the bake too (`OpacityAmount x (1 - luminance(tint))`): re-bake after
  the Materials step changes it.
- The report (`reports\materials.md`, section *Glass (thin walls)*) lists each placed glass instance: two-sided or
  not, the single-faced share, and its area.

**Blender scenes (USD intake).** Unreal's USD importer makes every Blender material an instance of a `/USDCore`
UsdPreviewSurface master, so window glass arrives as a generic translucent surface. The Materials step reads the
export's sidecar (`webship_blender.json`) and judges each material (`webship/usd_glass.py`, the same rule the
pre-import check lists, so the plan and the step name the same glass):
- **glass**: Blender called it glass (a Glass / Refraction BSDF: the row's `glass`; a Principled with `transmission`
  over 0.5), or its opacity is under 0.99 (constant, or an opacity map's mean). The USD instance is re-parented **in
  place** to `M_WS_Glass` (every component and mesh slot using it follows): tint = the constant base colour (a base
  colour map goes to `ColorMap`, as for Twinmotion; the viewer's marker then carries a white tint), `OpacityAmount` =
  the row's constant (the exporter's tiny opacity tile is ignored), roughness, normal map. Then the glass rule above
  runs unchanged. The importer's normal maps are `TC_Normalmap`; the step makes them TC_Default linear (the masters
  unpack x2-1) when only converted instances use them.
- **cut-out**: the opacity comes from a map whose texels are mostly 0 or 1 (80 % or more, at least 1 % cut): a wire
  mesh, torn paper, leaves. Re-parented to `M_WS_Masked` (two-sided when Blender's was), not glass.
- **hidden**: opacity 0 everywhere and not glass in Blender: a Cycles helper such as the Classroom's light portals.
  Actors whose only material it is are deleted.
- The report (`reports\materials.md`, *Blender materials*) lists each decision and each converted instance.

Not done (doubts):
- **Translucency sort priority** is per component, not per material. Glass behind glass sorts by distance. WebShip
  sets no priorities.
- **Lumen** High Quality Translucency Reflections does not apply: WebShip projects use lightmaps with SSR and captures.

### The export contract (for the viewer)

`gltf_scene.tag_glass` runs after the export and writes, for every glTF material whose UE instance is an `M_WS_Glass`
instance (matched by name; a mesh-data bake's `<material>_<mesh>` names match too):

- `doubleSided`: true exactly when the instance is two-sided (the exporter already wrote it from `IsTwoSided()`).
- `extensions.KHR_materials_ior.ior`: the instance's `IndexOfRefraction` (the exporter alone writes 1.0).
- `extras.webship_glass`, **version 1**:

```json
{"webship_glass": {"v": 1, "thin": true, "double_sided": true, "ior": 1.52, "tint": [0.8, 0.9, 1.0],
                   "opacity": 0.05, "fresnel": 1.0, "roughness": 0.02, "specular": 0.5}}
```

| Key | Meaning |
| --- | --- |
| `v` | 1. A higher version adds keys and never changes these. A reader that does not know the version uses the keys it knows |
| `thin` | Always true: a pane with no thickness, glTF thin-walled (no `KHR_materials_volume`), no refraction offset |
| `double_sided` | true: the pane is **one sheet of triangles**. Draw it two-sided and **never** duplicate it or draw it twice. false: the glass has its own back faces, so draw it one-sided |
| `ior` | For the Fresnel term only (same value as `KHR_materials_ior`) |
| `tint` | Linear RGB 0..1, the transmission tint (`TintColor`). The exported `baseColorFactor` is black (clear dielectric) |
| `opacity` | Head-on opacity, the same as the exported base colour alpha (measured on Serre: alpha 0.4196 for 0.42, 0.098 for 0.1, 0.051 for 0.05: 8-bit) |
| `fresnel` | 0..1: how far UE raises the opacity toward 1 at grazing angles |
| `roughness`, `specular` | The instance's roughness **scalar** (`max(RoughnessAmount, RoughnessMin)`, before the roughness map), so use the glTF `roughnessFactor` for the effective value: Serre's `MI_GlassSide` has 1.0 here and 0.498 there. `specular` is UE specular (0.5 = F0 0.04; Twinmotion glass carries 1.0) |

No `KHR_materials_transmission` is written. The material stays `alphaMode` BLEND (the exporter's mapping of UE
translucency), and a viewer that wants real transmission builds it from the marker.

**Precedence rule for the viewer:** when `extras.webship_glass` is present, it is the **source of truth** for that
material. Use its `double_sided`, `opacity`, `fresnel`, `tint` and `roughness`, and skip every heuristic: flatness or
name tests for double-siding, the clear-glass recognition, opacity or roughness thresholds, Fresnel alpha added on
top. When it is absent (an older export, a glTF from somewhere else, a material WebShip does not treat as glass), the
viewer's heuristics apply as before. A material is therefore handled by **one** rule set, never both: in particular, a
pane already exported `doubleSided` must not also be duplicated or flipped by the viewer.

**Viewer side: done** (three.js viewer, `Tools\three\viewer\transparency.js` `glassRule` / `glassMarker`, `lightmap.js`
`makeClearGlass`; Docs/THREE_VIEWER.md section 8 "Transparency"). A marked material is drawn from the marker alone: its
`double_sided` (two-sided in **one** draw, never duplicated; false = one-sided), its `opacity` (no cap: the film's 0.42
as UE draws it), its `fresnel` as UE's `lerp(opacity, 1, Fresnel(5, 0) x fresnel)` and nothing else on top (the pane's light weighed by
that alpha, as UE blends a translucent surface), the glTF
`roughnessFactor`, F0 = 0.08 x `specular` at the marker's `ior`, black (UE's realtime glass is black with `GlassDiffuse`
0; `tint` is kept for the Glass tab's presets). Without the marker, the heuristics as before; `?glassmarker=0` ignores it
for a before / after on one export. compress.mjs keeps `extras.webship_glass` and `KHR_materials_ior` (glTF-Transform's
dedup compares extras, so two materials differing only in the marker stay apart; merge_static.mjs never merges
materials and leaves BLEND ones alone).

## 10. The HDRI backdrop (sky and ground)

**In Unreal** the lighting step can ground-project the sky's HDRI: the dome `WS_HDRISky` is centred on the main building
at the ground, and its material (`M_WS_HDRIBackdrop`) shows the image's lower half as a ground seen from where people
stand, not a picture at infinity (USER_GUIDE, the Lighting card: **Backdrop**, and **Poly Haven...** to pick an HDRI
from Poly Haven inside the panel). It is automatic for a scene with no sky of its own (a bundled sky with a synthetic
ground) and, with `"backdrop_mode": "auto"`, for any HDRI that has a real ground (a Poly Haven photograph, a custom file);
`webship/backdrop.py` decides it and finds the centre, the radius and the projection height (the weighted median eye
height of the player start and the tour cameras).

**On the web** the `lights` step reads the projection back from the dome (`lights.json` `"sky"` `"backdrop"`: projection
centre, ground height, height and radius, in the glTF frame of every light position) and the viewer rebuilds it with
three.js's `GroundedSkybox` around the same point, turned and exposed like the plain sky it replaces (THREE_VIEWER.md,
the `lights.json` contract). A photographed ground only: a sky-only image's synthetic ground stays UE's, and the viewer
shows that sky as before. `?backdrop=0` shows the plain background to compare; lighting scenarios bring their own.
Re-run **Apply lighting** (or the lighting step), then the `lights` export step, after changing it.
