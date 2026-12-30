# Publishing a WebShip three.js / WebXR scene on GitHub Pages

This guide puts the WebShip viewer and one exported scene on the web, where a desktop browser or a Quest 3 opens it
from a link. The viewer is in `Tools\three\viewer`. It has walk, teleport, grab, the variant menu and VR. It needs
no PC, cable or adb.

> **Start with [UE_TO_WEBXR.md](UE_TO_WEBXR.md)**: the whole path in order, using the one-click export
> (`export-all.ps1`) and the site-folder helper (`three.py site`). This page keeps the step-by-step manual commands,
> the size limits, the URL options, private-link options and the problems table.

## 1. Before anything else: may this scene be published?

A published scene is **downloadable by anyone**. The browser has to fetch the compressed scene (`scene_c/`), so the meshes, textures
and lightmaps can be saved and opened in Blender in a minute. A GitHub Pages site is **always public**, even when its
repo is private.

- **Your own models** (e.g. SUITE_1 from your SketchUp file) are fine.
- **Marketplace / Fab packs** (e.g. ArchVizInteriorVol3) are usually **not** allowed. Their licences allow them inside
  a compiled game (the APK, the Unreal web build), but not as raw assets. Don't publish them unless the licence says
  you may.
- Check client projects with the client. A public link can be found and shared.

You need a private link instead? See section 7.

## 2. How it works

| Part | Where it runs |
| --- | --- |
| Hosting | GitHub Pages: static files over **HTTPS** (WebXR only works on HTTPS or localhost). |
| Rendering | **On the visitor's device**: the Quest 3 chip in the headset, the GPU on a desktop. GitHub only sends files. |
| Libraries | three.js 0.186.1 and three-mesh-bvh from **cdn.jsdelivr.net**, plus the KTX2 decoder and the hand/controller models from public CDNs. The visitor needs internet. |
| Scene | The `scene/` folder next to the viewer. The viewer uses relative URLs, so it works at `https://<account>.github.io/<repo>/`. |

## 3. Export the scene from Unreal (once per scene, editor closed)

Run these from `E:\UE5Projects\WebShip`. Close the project's editor first: the exports are read-only, but they load
the project and map headless. Set the map with `$env:WEBSHIP_MAP`.

```powershell
$UE   = "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
$Proj = "E:\UE5Projects\SUITE_1"                       # the scene's project
$UP   = (Get-ChildItem $Proj -Filter *.uproject).FullName
$env:WEBSHIP_MAP = "/Game/Maps/SUITE_1"                # the map to publish (the baked one)
$Common = "-unattended", "-nop4", "-nosplash", "-stdout"

# collision (walk + teleport): collision.glb + collision.json (start point)
& $UE $UP -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/ws_collision.py" -nullrhi @Common
# lit scene with UE lightmaps: scene.glb (needs a renderer: NO -nullrhi)
& $UE $UP -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/ws_gltf.py" -AllowCommandletRendering @Common
# reflection probes + planar mirrors, and the lights the lightmaps don't hold
& $UE $UP -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/ws_probes.py" -nullrhi @Common
& $UE $UP -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/ws_lights.py" -nullrhi @Common
# GPU compression (KTX2 + meshopt): scene.glb -> scene_c\ (scene.gltf + .bin parts + tex\*.ktx2; checks the limits below)
cd Tools\three; node compress.mjs $Proj; cd ..\..
```

Each step logs `PASS` / `FAIL`. The files land in `<Project>\WebShip\three\`.

Interaction comes from `<Project>\WebShip\variants.json`, the same file the Quest APK uses. It holds the grabbable
name patterns and the variant groups. Without it, the scene still works, but nothing can be grabbed and there is no
menu.

**Check locally before publishing:**
1. Start the viewer:
   ```powershell
   python Tools\three\serve.py --project <Project>
   ```
   The `python` here is the engine one: `C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe`.
2. Open http://127.0.0.1:8960/.
3. Check that the HUD lists the lightmapped meshes, the grabbables and the variants.
4. Walk, press F, press V.

## 4. Assemble the site folder

The site is the viewer plus a `scene/` folder. Keep it **outside** the WebShip folder: WebShip is the internal tool
and stays private. The public repo only holds the site.

```powershell
$Proj = "E:\UE5Projects\SUITE_1"
$Site = "E:\WebShipSites\suite1"                       # one folder (= one repo) per published scene
New-Item -ItemType Directory -Force "$Site\scene" | Out-Null
Copy-Item E:\UE5Projects\WebShip\Tools\three\viewer\* $Site -Force
$src = "$Proj\WebShip\three"
foreach ($f in "collision.glb", "collision.json", "probes.json", "lights.json", "sky.hdr") {
  if (Test-Path "$src\$f") { Copy-Item "$src\$f" "$Site\scene\" -Force }
}
Copy-Item "$src\scene_c" "$Site\scene\" -Recurse -Force
if (Test-Path "$src\scene_c_hd") { Copy-Item "$src\scene_c_hd" "$Site\scene\" -Recurse -Force }   # the desktop tier (intake web tiers: true); it points at scene_c\ files, so both go
if (Test-Path "$Proj\WebShip\variants.json") { Copy-Item "$Proj\WebShip\variants.json" "$Site\scene\" -Force }
New-Item -ItemType File -Force "$Site\.nojekyll" | Out-Null   # serve the files as they are (no Jekyll)
```

| Copy | Never copy |
| --- | --- |
| `scene_c\` (compressed: `scene.gltf`, `scene_<n>.bin`, `tex\`) | `scene.glb` (uncompressed, ~500 MB) |
| `collision.glb` | `collision_raw.glb` (a test reference) |

The viewer loads `scene_c/scene.gltf` (on a desktop GPU `scene_c_hd/scene.gltf` when the export has that tier), else an older single `scene_c.glb`, else `scene.glb`.

**Hard limits, enforced by the export** (`compress.mjs` exits with code 3 and names the culprit; `three.py site`
refuses too):
- **100 MB per file**: GitHub refuses larger files. The compressed scene is written in parts (geometry in `.bin`
  files of ~40 MB before compression, every texture its own file), so only a single huge file can still trip it:
  `collision.glb` (raise `"web": {"collision_tolerance_cm"}`) or one texture (lower `"texture_cap"`).
- **1 GB for the whole site** (scene + collision + json + sky + viewer): lower `"texture_cap"` / `"normal_cap"`,
  `"grass_keep"` or `"max_tris"`, then export again.
- Both in `WebShip\intake.json`: `"web": {"file_limit_mb": 100, "site_limit_mb": 1024}`; lower values tighten
  them, higher ones are ignored (GitHub's limits are the ceiling). One-off: `node compress.mjs <Project>
  --file-limit-mb 50 --site-limit-mb 500`.
- Serre_GRP01: 548 scene files, biggest `collision.glb` 37.6 MB, site 185 MB.

Also from GitHub: a warning from 50 MB per file; bandwidth **100 GB / month** (soft), about 500 full loads of a
185 MB site. The **repo** should stay under 1 GB too: every re-publish adds the changed files to its history, so
replace the history now and then (orphan branch + force push) rather than letting it grow.
**Don't use Git LFS:** Pages doesn't serve LFS files, so the browser would get a text pointer instead of the file.

## 5. Create the repo and turn Pages on

Do this once per site. `gh` is the GitHub CLI; it is logged in on this PC. Choose the account or organisation and
the repo name. The URL becomes `https://<account>.github.io/<repo>/`.

```powershell
cd E:\WebShipSites\suite1
git init -b main
git add .
git commit -m "SUITE_1 WebXR walkthrough"
gh repo create <account>/<repo> --public --source . --push
gh api -X POST "repos/<account>/<repo>/pages" -f "source[branch]=main" -f "source[path]=/"
```

You can also turn Pages on on github.com: repo **Settings → Pages → Build and deployment → Deploy from a branch →
main / (root) → Save**.

The first deployment takes 1–2 minutes. Follow it in the repo's **Actions** tab ("pages build and deployment").
`gh api repos/<account>/<repo>/pages` shows the URL and the status.

## 6. Open it

- **Desktop:** open the URL in Chrome / Edge / Firefox. Walk with WASD and the mouse. F picks up, V opens the menu.
- **Phone or tablet:** open the same URL. Circle = walk, drag = look, tap the floor = go there, **Menu** button.
- **Quest 3:**
  1. In the headset, open the **Browser** and type the URL. A QR code or a bookmark helps; you can also send the
     link from the phone app.
  2. Wait for the page to load (65 MB the first time; the browser caches it afterwards).
  3. Press **ENTER VR** (top right) and allow the hand-tracking prompt if it appears.
  4. Controllers: left stick = walk (click it to run), right stick forward = teleport, left/right = turn, grip =
     grab, left X = menu, trigger = press a button. Hands: right pinch = teleport or
     grab; left palm to the face, then touch the wrist button = menu; touch a button to press it.
     The menu opens on **Rooms** when the export has rooms: press a room to go there.
- **Loading screen and title:** the page opens on black with the project title (intake `"name"`, written to
  `site.json` by the site step) and a progress bar in MB. For a picture on it, save a JPEG (about 1200 x 630 px) as
  `<Project>\WebShip\thumb.jpg` before assembling the site. On the desktop, **Open on the Quest** (bottom right)
  shows the page's link as a QR code to scan from the headset.
- **Frame rate on the Quest:**
  - With the headset connected to the PC (`adb`): `adb logcat -s VrApi`.
  - Without the PC: the headset's Developer settings → Performance overlay.
- **Tuning by URL** (add to the link):

  | Parameter | Effect |
  | --- | --- |
  | `?xrscale=0.8` | Lower eye resolution |
  | `?foveation=1` | Strongest foveation |
  | `?lights=0` | No live sun |
  | `?mirrors=0` | No planar mirror |
  | `?probes=0` | No local reflections |
  | `?exposure=1.3` | Brighter |

  Combine them with `&`: `...?xrscale=0.8&mirrors=0`.

## 7. Updating, and private links

- **Update the scene or the viewer:**
  1. Redo section 3 (only the steps that changed).
  2. Re-run the copy in section 4.
  3. Commit and push:
     ```powershell
     git add .
     git commit -m "update"
     git push
     ```

  Pages redeploys in ~1 minute. Browsers may keep the old files up to 10 minutes (Pages' cache time); reload or wait.
  Every push keeps old versions in the repo history. When the repo grows too big, recreate it.
- **Take it down:**
  ```powershell
  gh api -X DELETE repos/<account>/<repo>/pages   # site off, repo kept
  gh repo delete <account>/<repo>                 # everything
  ```
  Copies already downloaded by visitors can't be recalled.
- **Private link needed** (client review, licensed assets): GitHub Pages can't do it on a normal plan. Options:
  - **GitHub Enterprise Cloud:** Pages with access control.
  - **Cloudflare Pages + Cloudflare Access:** an email / one-time-code login in front of the same files.
  - A password-protected hosting.

  All of these still deliver the files to whoever logs in, so licence rules still apply.

## 8. Problems

| Symptom | Cause / fix |
| --- | --- |
| Page loads, no ENTER VR button, or "VR NOT SUPPORTED" | Not HTTPS (use the github.io link, not http), or a desktop browser without a headset. |
| Stuck on "Loading the lit scene…" | Slow network (the whole scene loads first). Or a 404: check `https://<...>/scene/scene_c/scene.gltf` opens. |
| A `.bin` or `.ktx2` is a tiny text file on the site | It went through Git LFS: remove LFS and commit the real file. |
| Black or grey scene | Wrong scene file (uncompressed `scene.glb` missing its lightmaps?) or exposure: try `?exposure=1.5`. |
| Push refused: "file exceeds 100 MB" | A raw `scene.glb` / `collision_raw.glb` got copied: delete it, amend the commit, push. |
| Changes don't show | Pages cache (10 min) or the deployment is still running (Actions tab). |
| Menu option greyed "(n/a)" | That variant material does not exist in the project (an option material used nowhere in the map is carried by the export's material library): fix the path in variants.json, or export the scene again after adding the option. |
| Low frame rate in the headset | Use the URL parameters in section 6, then re-export with smaller textures (`--cap 1024`). |
