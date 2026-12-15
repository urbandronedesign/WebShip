# WebShip three.js viewer (web + Quest WebXR): reference

The three.js viewer shows an Unreal scene exported by WebShip in a browser: a desktop browser, or a Quest 3 through
WebXR. It has the Quest APK's features: start on the floor, teleport and snap turn, grab, the variant menu, and hands,
plus stick walking with collision (stairs, gravity), run, optional smooth turn and a comfort vignette.

Plain three.js **0.186.1** and three-mesh-bvh **0.9.16** load from the jsDelivr CDN (import map in `index.html`).
There is no bundler, and no npm in the browser. `npm` is used only for the headless tests and `compress.mjs`.

Other docs:
- **The whole path, start to finish (UE map → local network or GitHub Pages): [UE_TO_WEBXR.md](UE_TO_WEBXR.md).**
- Plan and history: [PLAN_THREE_APP.md](PLAN_THREE_APP.md) (option B: no IWSDK).
- Publishing on GitHub Pages: [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md).
- Measured facts and the current state: [HANDOFF.md](HANDOFF.md), "Facts" and "three.js app".

## 1. Pipeline at a glance

```
Unreal project (baked map)
  ├─ ws_collision.py ─► collision.glb + collision.json   walk / teleport / grab drop; start point
  ├─ ws_gltf.py ──────► scene.glb + scene.json           lit scene with UE lightmaps (EPIC_lightmap_textures)
  ├─ cycles_lightmaps.mjs ► scene.glb (+ scene_lightmass.glb)  Blender scenes, intake lighting.baker "cycles": the
  │                                                      Cycles bake encoded into UE's HQ format and swapped in (step cyclesmaps)
  ├─ denoise_lightmaps.mjs ► scene.glb (+ scene_raw.glb)  lightmap atlases denoised (Open Image Denoise) + dilated
  ├─ lightmap_audit.mjs ► lightmap_audit.json            measures the lightmaps of scene.glb (reports\bake_quality.md)
  ├─ ws_probes.py ────► probes.json                      reflection captures + planar mirrors
  ├─ ws_lights.py ────► lights.json                      lights NOT in the lightmaps (Stationary / Movable)
  └─ ws_tour.py ──────► tour.json                        cameras + PlayerStart as tour stops (optional)
compress.mjs: scene.glb ─► scene_c/scene.gltf            KTX2 textures + meshopt geometry, in files < 100 MB
rooms_export.mjs ─► rooms.json                            the rooms found in collision.glb, named (the Rooms list)
impostor_bake.mjs ─► scene_c/impostors.json               foliage impostor atlases (hemi-octahedral, KTX2), opt-in;
                   + scene_c/impostors/*.ktx2              the viewer draws the far plants with them (impostors.js, VEGETATION.md item 7)
tm-step.ps1 -Step bakelayers ─► scene_c/layers.json      light switches: one bake per lamp group on a map copy, their
                              + scene_c/layers/<id>/*    lightmaps (extract_layer.mjs); optional, after the export;
                                                         + one base per lighting scenario (scenario_<preset>, its
                                                         lights.json + sky.hdr): day / golden hour / night (opt-in)
<Project>\WebShip\variants.json                          grabbables + variant groups (shared with the APK)
            │
            ▼
serve.py ──► http://127.0.0.1:8960/   (viewer at /, files at /scene/)
```

All exports are **read-only** on the project and land in `<Project>\WebShip\three\`.

**One click:** the editor's **WebShip ▸ three.js / WebXR** menu (first section) or the panel's first card. Both run
**`Tools\three\export-all.ps1`**, which you can also run by hand:

```powershell
Tools\three\export-all.ps1 -Project <dir> [-Map /Game/...] [-Only collision,gltf,denoise,audit,probes,lights,tour,compress,rooms,impostors,shots] [-Serve] [-Quest]
Tools\three\export-all.ps1 -Project <dir> -ServeOnly [-Quest | -Lan] [-Port 8960]
```

- **Map:** `-Map` (the menu passes the open map), else intake.json `ship_map`, else its `map`, else `GameDefaultMap`.
- Each exporter runs headless with `-abslog`. A step passes on its `WEBSHIP_<STEP> PASS` line; stdout misses the
  Python lines.
- Output: `export.json` and `ExportReport.txt` next to the files. The panel reads `export.json`. Logs:
  `<Project>\Saved\WebShip\Logs\three-<step>-*.log`.
- The project's editor may stay open: the exporters only read, but they read the map from disk, so the menu saves
  first.
- `-Quest`: `adb reverse` on the first adb device (or `$env:ANDROID_SERIAL`), then serve.
- `-Lan`: serve over HTTPS on the network instead (`serve_https.py`): the headset opens `https://<PC address>:<port>/`,
  no adb. See section 2.
- Setup checks: `doctor` adds "three.js: ..." rows to the web section (Node.js, `Tools\three\node_modules`,
  KTX-Software, Open Image Denoise, GeometryScripting in the project). They are warn only.
- Site folder: `webship\three.py` `make_site()` (menu **Prepare web site folder**; CLI `python three.py site
  <project> [dir]`). It writes `<Project>\Saved\WebShip\Three-Site`, which has a `.webship-site` marker and keeps a
  `.git` folder there. It fails on files over 100 MB or a site over 1 GB.

The step-by-step commands (without the script) are in [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md) section 3.

| Export | Runner | Flags | Notes |
| --- | --- | --- | --- |
| Collision | `Tools\editor\ws_collision.py` | `-nullrhi` | Needs GeometryScripting (editor-only). Meshes are simplified within 2 cm, or kept lossless. Vol3: 4.6 MB, 147 s. |
| Lit scene | `Tools\editor\ws_gltf.py` | `-AllowCommandletRendering`, **no** `-nullrhi`; `--lightmaps-only` (env `WEBSHIP_GLTF_LIGHTMAPS_ONLY=1`); env `WEBSHIP_GLTF_BAKE=mesh` | The exporter reads lightmaps back from the GPU. Vol3: 141.6 MB, 192 s. Materials the exporter cannot copy are baked to textures **once per material on a flat quad** (`GLTFMaterialBakeMode.SIMPLE`, set in `gltf_scene.options`; the exporter's default bakes once per mesh that uses the material: 1,367 evaluations for 140 materials on SUITE_1). `WEBSHIP_GLTF_BAKE=mesh` restores the per-mesh mode. **`--lightmaps-only`** disables material baking (lightmaps, `TEXCOORD_1` and the `EPIC_lightmap_textures` extension stay): 9 s instead of 12 min on SUITE_1, for the test bake only; its report and `scene.json` say "lightmaps-only export" and the file is not a viewer scene. `scene.json` also records `bake_mode`, `exporter_seconds` and the materials whose graph reads mesh data. |
| Probes | `Tools\editor\ws_probes.py` | `-nullrhi` | Box/sphere captures, planar reflections. |
| Blender probes | `python Tools\three\blender_probes.py plan <Project>` + `blender -b -Y <.blend> --python Tools\blender\probes_blend.py -- <job>` | intake.json `"lighting": {"probes": {...}}` (`bake`, `place`, `samples`, `size`, `max_probes`) | Step `blenderprobes` of `export-all.ps1`, after `probes`, for a scene that came from Blender (`source_blend`; else SKIP). Writes `probes_blender.json` + `probes_blender\` (section 8, "Blender probes"): the scene's light probe objects, else one per room from the geometry; with `lighting.baker` `"cycles"` (or `probes.bake` true) a Cycles panorama per probe (Classroom: 4 probes, 8 s, 5.4 MB desktop + 1.4 MB Quest). Runs again only when the `.blend` or the job changed (`WebShip\cycles\probes_job.json`, `probes_stamp.json`). No Unreal. |
| Vegetation volume | `python Tools\three\veg_volume.py plan <Project>` + `blender -b -Y <.blend> --python Tools\blender\vegvolume_blend.py -- <job>` + `node Tools\three\veg_vertex.mjs <three> <work>` | intake.json `"lighting": {"vegetation": {...}}` (`place`, `samples`, `ao_samples`, `fine_box`), `"vegetation_volume": false` off | Step `vegvolume` of `export-all.ps1`, after `blenderprobes` (after `gltf` / `cyclesmaps`, which rewrite scene.glb; before `compress`), for a scene that came from Blender (else SKIP). Writes `vegetation.json` + `vegetation\volume.bin` (section 8, "Vegetation volume") and, into scene.glb, each plant mesh's per-vertex sky occlusion (`_WS_VEGAO`; Blender's `vertex_ao.*` stay in `WebShip\cycles\veg\`). Blender runs again when the `.blend`, the job or scene.glb's plant meshes changed (`WebShip\cycles\veg_job.json`, `veg_stamp.json`); a scene.glb rewritten by gltf / cyclesmaps with the same plant meshes only gets the attribute back. No Unreal. |
| Lights | `Tools\editor\ws_lights.py` | `-nullrhi` | All lights with mobility; the viewer adds only the unbaked ones. |
| Effects | `Tools\tm-step.ps1 -Step effects` (`Tools\editor\tm_effects.py`) | `-nullrhi` | Not an exporter here: the Twinmotion intake step writes `<Project>\WebShip\effects.json` (particle + sound anchors); `export-all.ps1` copies it next to `lights.json` when the `lights` step runs. The viewer draws it (`particles.js`); no file = no effects. |
| Audio | `node Tools\three\audio_export.mjs <Project>` | `--no-encode` (ship the WAVs as they are) | Step `audio` of `export-all.ps1`, after `tour` (also `-Only audio`). Reads the `audio` list of `<Project>\WebShip\effects.json` (`file` = `audio\<id>.wav` relative to `WebShip\`), encodes each referenced WAV once (emitters share files) to **mono Ogg Opus, 80 kbps** with ffmpeg (`$env:FFMPEG`, PATH, `C:\ffmpeg\bin`, `C:\Program Files\ffmpeg\bin`, chocolatey, WinGet, scoop; nothing is downloaded) into `WebShip\three\audio\` and writes `audio\audio.json`. No ffmpeg: the WAVs ship as they are and the line carries a `WARN`. No sound anchor with a file (old `effects.json`, or none): `SKIP`, and a stale `audio\` folder is removed. The folder is published like `scene_c` (`publish_files.json` dirs, marker `audio.json`: site, native app, preview). A set over 25 MB warns. |
| Rooms | `node Tools\three\rooms_export.mjs <Project>` | `--png <file>` (a top view to check), `--cell <m>` (0.1; a large site widens it to 1/450 of its longest side), `--out <file>`, `--verbose`, `--debug` | Step `rooms` of `export-all.ps1`, after `compress` (also `-Only rooms`; seconds, no Unreal). Finds the rooms in `collision.glb` and names them for the viewer's **Rooms** list (section 8, "Rooms"): `three\rooms.json`, and `WebShip\reports\rooms.png` (rooms coloured, names, areas, the standing points and their facing, the tour stops). Names come from `scene.glb`'s node / mesh / material names (`scene_c\scene.gltf` without it); `<Project>\WebShip\rooms.json` renames, moves, hides or adds rooms (section 7). No `collision.glb`: `SKIP` (and a stale `rooms.json` is removed). Vol3 (BlendVol3): Living room 23 m², Kitchen & dining room 24 m², Bedroom 27 m², Balcony 4 m², 0.5 s. |
| Lightmap denoise | `node Tools\three\denoise_lightmaps.mjs <Project>` (`npm run denoise -- <Project>`) | `--strength 1` `--no-dilate` `--radius 8` `--dry` `--glb f` `--restore`; measuring: `--no-guard`, `--guard-seam 1` (default; 0.6 = also keep seam-dominated entries), `--islands` \| `--no-islands` (default) | Step `denoise` of `export-all.ps1`, between `gltf` and `audit` (so the score is the denoised atlas). node finds `oidnDenoise.exe` (`$env:WEBSHIP_OIDN`, which must exist if set; else the newest `%LOCALAPPDATA%\WebShip\oidn-*\bin`; else PATH); without it the step only dilates the charts. intake.json `"web"` `denoise` `false`: no denoising, and a `scene.glb` an earlier run denoised is put back to the export (`--restore`). Keeps the export as `scene_raw.glb` (a re-run starts again from it, same bytes) and rewrites `scene.glb`; prints the noise per atlas before / after, the entries kept as baked by the guard, and `WEBSHIP_DENOISE PASS/FAIL` (the PASS line carries `kept N entries`). A FAIL marks the step, the next ones still run. Serre_GRP01 (4 atlases, 1-2k): about 6 s |
| Lightmap audit | `node Tools\three\lightmap_audit.mjs <Project>` | `--glb f` `--out f` `--report f` `--worst 20` | Step `audit` of `export-all.ps1`, after `gltf`: reads the **uncompressed** `scene.glb` (not `scene_c`: compression re-encodes the lightmaps). Writes `lightmap_audit.json` and `WebShip\reports\bake_quality.md`; prints `WEBSHIP_LMAUDIT PASS/FAIL`. A FAIL marks the step but the next ones still run. How to read it: USER_GUIDE section 6.3 |
| Light layers | `Tools\tm-step.ps1 -Project <dir> -Step bakelayers [-Quality Preview\|Medium\|High\|Production]` | not in `-Step all` | Light switches (section 8): per layer a copy + light state (`tm_layers.py`), a bake of `<Map>_Layer`, an export to `WebShip\three\layers\<id>` and `node extract_layer.mjs <Project> <id>`, then `extract_layer.mjs <Project> --finish` writes `scene_c\layers.json`. One `WEBSHIP_BAKELAYER PASS <id>` line per bake. 1 + groups (+ merged) bakes, + 1 per lighting scenario (`scenario_<id>`, section 8): at Production, plan the time. `compress.mjs` keeps `scene_c\layers` across a re-compress |
| Compression | `node Tools\three\compress.mjs <Project>` | `--cap 2048 --normal-cap 1024 --color etc1s\|uastc --no-ktx --no-meshopt --out f` | Needs KTX-Software 4.4.2 at `%LOCALAPPDATA%\WebShip\KTX-Software-4.4.2`. Vol3: 141.6 → 65.3 MB, 34 s. |
| Impostors | `node Tools\three\impostor_bake.mjs <Project>` | `--grid 8` `--cell 128` `--ss 2` `--max-species 24` `--min-worth 4000` `--min-radius 0.3` `--only id,id` `--png <dir>` (level 0 as PNG, for a look) `--survey` (the species table only) `--no-ktx` | Step `impostors` of `export-all.ps1`, after `compress`, **opt-in**: `-Only impostors`, or intake.json `"web"` `"impostors": true` to run it with every export. Needs Chrome + puppeteer-core (as `shots`) and KTX-Software. Groups the foliage meshes of `scene_c` into species, renders each in headless Chrome (`impostor_capture.js`, three's GLTFLoader) into an albedo and a normal + depth atlas, writes `scene_c\impostors\<id>_albedo.ktx2` / `_normal.ktx2` and `scene_c\impostors.json` (contract: VEGETATION.md "Plan item 7, export half"). Adds files only; compress re-creates `scene_c`, so re-run it after every compress. Prints `WEBSHIP_IMPOSTORS PASS/FAIL`. Serre_GRP01: 24 species, 18.7 MB, 45 s. The site step publishes them with `scene_c` |
| Scale check | `node Tools\three\scale_check.mjs <Project>` | `--glb f` (a single output, relative to `three\`) `--src f` (default `scene.glb`) `--tol 0.01` | Step `compress` of `export-all.ps1` runs it after the compression and FAILS the step on `WEBSHIP_SCALECHECK FAIL`: every named node's world box per material and every material's world triangle area, against `scene.glb`, within 1 %. Serre_GRP01: a few seconds |

`WEBSHIP_MAP` (environment) picks the map; the default is the project's `GameDefaultMap`.

### Lighter scenes for the Quest: intake.json `"web"`

The lit-scene export runs `webship\web_trim.py` first, **in memory only** (the map isn't saved). It changes what the
glTF exporter sees. The collision export and `compress.mjs` read the same block:

| Key | Default | Effect |
| --- | --- | --- |
| `max_tris` | 20000 | Non-foliage meshes above it are exported at their first LOD under it |
| `grass_keep` | 0.15 | Share of the grass instances kept, play zone only, at their lightest real LOD |
| `play_plant_lod` | 2 | LOD of impostor plants in the play zone; outside it they export as their impostor cards |
| `texture_cap` | 2048; the profile's when it has one (interior: 1024) | Largest texture side after compression (`--cap` wins). A profile's `"web"` section (`Templates/Profiles/<profile>.json`) gives defaults for any key of this table, e.g. interior's `texture_cap` 1024 and `normal_cap` 512; intake.json `"web"` wins key by key, so a project made by the batch, which has no `"web"`, still gets the Quest caps |
| `instance_min` | 4 | Fewest copies of a mesh under one parent that `compress.mjs` turns into one `EXT_mesh_gpu_instancing` node (`--instance-min` wins) |
| `near_radius_m` | 20 | Radius around the start point, in metres, within which geometry counts as "near" in `scene_c/manifest.json` (the loading screen's near-first figures; `--near-m` wins) |
| `file_limit_mb`, `site_limit_mb` | 100, 1024 | The GitHub Pages limits `compress.mjs` checks after the write (a published file, the whole site); exit 3 when over. `--file-limit-mb` / `--site-limit-mb` win |
| `normal_cap` | 1024 | Same for normal maps of far materials (`--normal-cap` wins) |
| `uastc_near` | true | Colour maps of materials drawn inside the play zone (`zones.play` shrunk by `zones.play_margin_m`, prep's culling margin) are UASTC (RDO, zstd) instead of ETC1S: sharper, about 4x larger. A texture shared with a far material counts as near |
| `uastc_materials` | `[]` | Material name globs (`*`, `?`, case-insensitive) forced to UASTC and to the near normal cap, wherever they are: floors, counters |
| `etc1s_quality` | 255 | ETC1S quality (1-255) of the far colour maps |
| `uastc_rdo` | 2 | UASTC RDO lambda of the colour maps (higher: smaller, blurrier) |
| `normal_cap_near` | = `normal_cap` | Largest side of the normal maps of near materials. Not set: same as `normal_cap` (no automatic upsizing); set it higher to opt in |
| `near_colour_mb` | 60 | Budget of the near UASTC colour set (pixels x 1 byte). Beyond it the least visible textures fall back to ETC1S: ranked by near meshes drawing them x their material's world size (the largest object, or all its objects as one square: tiles read as a surface), then pixels; `uastc_materials` are kept and count first. Was 120 ranked by mesh count alone, which kept 0.1 m props in UASTC and demoted the gravel under the start point. `scene_c.json` `nearColourDemotedNames` lists the demoted ones |
| `normal_px_per_m` | 256 | Normal-map cap by size: about this many texels per metre of the material's world size (power of two, at least `normal_cap_min`, never above the class cap); floors, walls and tiled surfaces keep the class cap, pinned materials are exempt, the HD tier ignores it; 0 = off. `scene_c.json` `normalsSized` lists the capped ones |
| `normal_cap_min` | 128 | Smallest normal-map cap `normal_px_per_m` gives |
| `mip_filter` | `lanczos4` | Filter that builds the mip chain of every KTX2 (`lanczos` = `lanczos4`; also `mitchell`, `kaiser`, `box`...) |
| `alpha_uastc` | `true` | Colour maps with a cut-out (the PNG base colour of an alpha-tested material: foliage cards) are UASTC near or far, outside `near_colour_mb`; `false` = the near / far rules (ETC1S codes alpha as a second low-quality slice: leaf edges block) |
| `alpha_coverage_mips` | `true` | (`--no-coverage-mips` turns it off) The cut-out colour maps get coverage-preserving alpha mips (`alpha_mips.mjs`): each level's alpha scaled so the alpha test keeps as much of the leaf as at full size (counted on bilinear samples), encoded by `ktx create --levels` from the prebuilt chain. Without it the far grass thins out to nothing; download about the same (Serre -0.33 MB). See [VEGETATION.md](VEGETATION.md) item 6 |
| `toksvig_mips` | `false` | (`--toksvig` turns it on; off by default until a full compress run is measured on Serre) A metallicRoughness texture paired with exactly one normal map gets Toksvig roughness mips (`toksvig_mips.mjs`): each level's roughness widened by how much the normal map's normals spread under it, so a bumpy glossy surface stays as rough from afar as its bumps made it (less sparkle). Logged per texture, with the ones left on toktx's chain and why. See section 8 "Specular anti-aliasing" |
| `merge_cell_m` | 8 | Draw-call merge cell (`compress.mjs`, `--merge-cell-m` wins; 0 or not a number = off), capped at the automatic probes' cell (2-6 m; without `collision.json`: 6 m) |
| `merge_max_verts` | 65536 | Most vertices per merged mesh (above 65535: 32-bit indices) |
| `merge_shared_max_verts` | 1000 | (`--merge-shared-max-verts` wins) Shared geometry (a mesh several nodes draw, or one model under several materials) is merged only up to this many vertices per primitive: merging copies it per use |
| `cull_small_m` | 0.35 | Distance cull (`compress.mjs`, `--cull-small-m` wins): a static node whose world bounds are under this (largest side, metres) is a small prop and gets `extras.wsCullDistance` |
| `cull_distance_m` | 12 | (`--cull-distance-m` wins; 0 or not a number = no cull) The distance past which a small prop is not drawn, times its size class: tiny (under a third of `cull_small_m`) x0.5, small (under two thirds) x0.75, the rest x1 |
| `wind` | `{"amplitude_m": 0.03, "speed": 1.0}` | Foliage wind sway (`webship\gltf_scene.py` `tag_foliage`, at export; `viewer/wind.js`): `amplitude_m` is the largest sway in metres at 1 m above a plant's base and higher, `speed` scales the time; `amplitude_m` 0 = no tag, no sway. A Quest caps it at 0.02 m |
| `tiers` | false | `true` (or `compress.mjs --tiers`; `--no-tiers` wins): also write `scene_c_hd/`, the desktop tier (see "Quality tiers and web budgets" below) |
| `texture_cap_hd` | 2048 | Largest colour-map side of the HD tier (`--cap-hd` wins) |
| `normal_cap_hd` | 1024 | Largest normal-map side of the HD tier, near and far (`--normal-cap-hd` wins). 1024, not 2048: a desktop at 1080p-1440p sees little from 2048 normals on archviz surfaces, and on Serre_GRP01 they were 410 MB of a 685 MB HD tier (site 859 of 1024 MB) against 152 MB / 438 MB / 613 MB at 1024. Raise it for a project that wants it and has the room |
| `near_colour_mb_hd` | 400 | Budget of the HD tier's UASTC colour set, near AND far (`--near-colour-mb-hd` wins); the rest falls back to ETC1S, near meshes first |
| `budgets` | the profile's | Overrides of the profile's web budgets (`download_mb`, `draw_calls`, `mpix`), one item or all |
| `collision_tolerance_cm` | 1 | Collision simplification tolerance (env `WEBSHIP_COLLISION_TOLERANCE_CM` wins). Tried first, then the finer 1 / 0.3 / 0.1 cm rungs; a raw point may drift max(2 cm, 1.5 x tolerance). Before 2026-12-12 a request above 1 cm was never tried. `compress.mjs` then packs `collision.glb` (`collision_pack.mjs`: 16-bit positions in one volume, meshopt; `collision.json` `packed`), the viewer bakes it back to float world positions (`viewer/collision_load.js`) |
| `denoise` | true | `false`: no denoising or dilation (the lightmaps go out as baked; a `scene.glb` denoised by an earlier export is restored from `scene_raw.glb`) |
| `denoise_strength` | 1 | Blend of the denoised lightmap with the baked one (0..1; `--strength` of `denoise_lightmaps.mjs`) |

Also:
- **LOD lightmaps:** a lightmapped component drawn at a lower LOD keeps its lightmap only if that LOD's lightmap
  UVs follow LOD0's (the exporter always writes the LOD0 lightmap); otherwise it goes out unlit and the viewer's fill
  lights it.
- **Lightmapped instancing:** copies of a mesh that share a lightmap texture become one `EXT_mesh_gpu_instancing` node
  with their lightmap entries per instance (`_LM_SB`, `_LM_SCALE`, `_LM_ADD`); `lightmap.js` reads them as instance
  attributes. Instanced components exported by UE carry no per-instance lightmap, hence the quest bake's expanded
  instancers.
- **Sky:** `lights.json` `"sky"` names `sky.hdr` (the dome's HDRI, copied by the lights export) and its sun pixel; the
  viewer turns it so that pixel faces the baked sun. When the UE dome is ground-projected (`"sky"` `"backdrop"`, a
  photographed ground), the viewer shows the same projection with `GroundedSkybox` (`backdrop.js`) instead of the plain
  background.
- **Collision** leaves foliage out.
- **Light layers load on the first switch** when the switches start where the bake had its lamps (`lights.json`
  `affects_world` per group); otherwise (lamps off in the bake but switches at 1, unknown state, `?scene=`, `?layers=eager`)
  at start as before. `?lights=baked` starts every switch at the bake's state. Each layer atlas is fetched once even when
  read through two UV channels.
- **Texture encoding** (`compress.mjs`, policy in `texture_policy.mjs`): lightmaps UASTC full size without RDO; normal maps
  UASTC capped at `normal_cap_near` / `normal_cap`; colour maps UASTC when near (or pinned by `uastc_materials`), ETC1S
  when far or over the `near_colour_mb` budget; colour maps with a cut-out (alpha-tested foliage) UASTC everywhere
  (`alpha_uastc`, printed apart by compress). "Near" = a mesh using the material has bounds that meet the play zone shrunk by its margin (instanced meshes: any instance).
  Every KTX2 carries its full mip chain (`ktx --generate-mipmap`, filter `mip_filter`), and the viewer sets maximum
  anisotropy on colour and normal maps. `compress.mjs` prints the count and MB per class and stores them in
  `scene_c.json` (`textureClasses`); `inspect_textures.mjs` shows the codec (ETC1S / UASTC), supercompression and mip
  count of each texture. UASTC normals ignore RDO (ktx does not apply it to normal maps).
- **Quality tiers and web budgets** (`compress.mjs`, `web_tiers.mjs`; E2). One document, two outputs. `scene_c/` is the **Quest
  tier** and what every export has: colour cap `texture_cap` (1024 on a Quest project), ETC1S far colour, UASTC near colour within
  `near_colour_mb`. With `"tiers": true`, the same run also writes `scene_c_hd/`, the **desktop tier**: colour cap `texture_cap_hd`,
  UASTC for near *and* far colour within `near_colour_mb_hd`, normal maps `normal_cap_hd` (1024; Serre_GRP01: HD tier 438 MB of which 89 MB shared, site 613 MB). The two tiers share what they share:
  the geometry is the same bytes, so `scene_c_hd/scene.gltf` points at `../scene_c/scene_<n>.bin`, and so does every texture
  both tiers encode identically (lightmaps always; a colour map smaller than both caps). A texture is encoded once per distinct
  (class, codec, size) setting, not once per tier, so the extra time is the colour maps that really change. The side files (light layers,
  probes, lights, collision, tour, effects, particles) are not copied: the viewer reads them from `scene_c/` and `scene/` whichever
  tier it loaded. The viewer finds the tier through `tiers.hd.dir` in the published `scene_c/manifest.json` (`scene_c.json` is
  not published), and picks it on a desktop GPU: not a headset, not a phone or tablet (user agent or a coarse pointer), not a
  software renderer (SwiftShader, llvmpipe). `?tier=quest|hd` overrides, and the choice is logged once (`[webship] tier hd: a desktop
  GPU`). `scene_c.json` `"tiers"` holds both tiers' caps, sizes (`MB`, `ownMB`, `sharedMB`), colour Mpix and draw calls. Without
  `tiers` a stale `scene_c_hd/` is deleted at the next compress. The site publishes `scene_c_hd/` with `scene_c/`.
  **Web budgets:** each profile (`Templates\Profiles\<profile>.json`, `"web": {"budgets": {...}}`) lists `download_mb`, `draw_calls` and
  `mpix` for the Quest tier: interior 250 / 900 / 120, exterior and large_site 350 / 1200 / 160, product 150 / 400 / 60. They are
  **starting points, not measured limits**; tune them per project with intake `"web": {"budgets": {...}}`. Downloaded MB =
  `scene_c/` without the light layers (loaded on demand) plus collision, probes, lights and the sky; draw calls = primitives of
  the final mesh nodes (an instanced node is one); Mpix = the colour maps' pixels after the cap. `compress.mjs` checks them
  after the write like the GitHub limits, but an item over its budget only prints a `WARN budgets over` line and records
  `scene_c.json` `budgets: {item: {limit, value, over}}`; the step still passes and `export-all.ps1` shows the verdicts. The
  GitHub limits keep their exit 3. No profile in `intake.json` (or an unknown one): interior's numbers. Draw calls and Mpix
  are **scene totals, not a frame**: every primitive of the scene (the viewer draws a fraction after culling; its grass
  clusters split 5 instanced primitives into ~100 draws) and every non-normal, non-lightmap texel (colour, metal / roughness,
  occlusion: memory, not screen pixels). `scene_c.json` `budgetsFoliage` (and a second console line) splits both into grass,
  other plants and the rest (VEGETATION.md item 8: on Serre the foliage is 207 of the 910 draw calls and 64 of the 259 Mpix;
  what is over is the rest). Overdraw needs a render: the viewer's `?overdraw=1`.
- **Lightmap denoising** (`denoise_lightmaps.mjs`, before compression): each atlas's covered texels (every
  lightmapped node's lightmap UVs rasterised, as the audit does) are decoded to linear colour (`lightmap_codec.mjs`:
  UE's HQ decode with the directionality left out). Each lightmap entry's charts are put in a tile of their own and
  dilated from themselves (a chart denoised among the atlas's unrelated neighbours takes their light); `--islands`
  tiles each 8-connected island instead and lets islands under 4x4 texels skip the denoiser. Open Image Denoise's
  `RTLightmap` filter (HDR; `RT` if it fails) runs on that mosaic, the result is blended (`--strength`), and then a
  **per-entry guard** keeps the baked texels of any lightmap entry the denoiser made noisier (the audit's noise on the
  entry's own texels, judged on the 8-bit values that would be written), that is tiny (under 64 texels) or that has
  no 3x3 window of its own to judge by (a strip 1-2 texels thick). Default: whole-entry tiles and no seam rule,
  because on Serre_GRP01 that shipped zero regressions with 46 of the 79 noisy nodes improved, where the seam rule
  (`--guard-seam 0.6`) kept 261 of 442 entries and improved 1, and island tiles made thin charts worse. Then the
  charts are dilated into the padding (8 texels: what bilinear and mip sampling at a chart edge read; the padding also
  takes its source's directional SH) and re-encoded with each entry's own scale / add: coefficient 0 and LogL's low
  bits in coefficient 1's alpha. The GLB's binary chunk is edited in place, so every glTF field the tool does not know
  survives. Without the OIDN binary the tool only dilates.
- **`compress.mjs`** turns 4 or more copies of a mesh under one parent into one `EXT_mesh_gpu_instancing` node.
  Lightmapped, skinned and parent nodes are left alone.
- **Draw-call merge** (`merge_static.mjs`, after instancing, before the texture policy and the near-first split):
  the static nodes left over that share a material, a lightmap texture and its UV channel, and a grid cell of
  `merge_cell_m`, become one mesh in world space named `merge_<cell>_<n>`. Each source's lightmap entry goes per vertex
  (`_LM_SB`, `_LM_SCALE`, `_LM_ADD`, plus `_LM_SCALE1` / `_LM_ADD1` when the bake is directional), and `lightmap.js` /
  `lightmap_node.js` read them like the per-instance ones. Kept apart: instanced, skinned, morphed or animated nodes,
  grabbables and variant targets (`variants.json`; unreadable = none, with a warning), the material library's swatches
  (`WS_MatLib_*`, also kept out of the instancing and the cull, their materials pinned), BLEND materials (sorted per
  object), mirror-like materials (the planar mirror looks for one flat mesh), nodes with a camera or another extension,
  nodes larger than a cell, and shared geometry over `merge_shared_max_verts`. The viewer picks one reflection probe and
  one irradiance per mesh at its bounds centre, so the cell is capped at the automatic probes' cell (`autoCell` of
  `collision.json`'s bounds, else its 6 m maximum). The cap matches the automatic probes only: they may grow their cell
  to stay under `autoprobes`, and `probes.json` boxes or `?probecell=` don't follow it. Merged attributes outside
  [-1, 1] stay float: the quantize step counts them in one `quantize:` line.
  With light layers (`three/layers/layers.json` planned or `scene_c/layers.json` extracted) the lightmapped nodes stay
  apart: a layer's entries are per node, a merged mesh has none. Layers baked after a merge: re-run `compress.mjs`.
  A merged mesh carries `extras.wsSources` (its source count); the texture policy weighs it by that in the
  `near_colour_mb` ranking. A merged lightmapped node lists its sources' keys in `extras.wsMergedKeys` (informational,
  nothing reads it). `scene_c.json` `"merge"` has the counts. Serre_GRP01 (6 m cells): 182 nodes into 65 meshes,
  1,039 to 880 primitives, +3.0 MB (geometry +2.4).
- **Distance culling of small props** (`cull_small.mjs`, after the merge; `viewer/lod.js`): the exporter writes ONE LOD
  per mesh (`web_trim.py` picks it), so the file has no lower LOD to switch to and **LOD levels wait for the exporter**:
  what ships is a cull. A static node under `cull_small_m` gets `extras.wsCullDistance`; the viewer wraps it in a
  `THREE.LOD` (the object from 0, an empty level from that distance, 10 % hysteresis) that the renderer updates itself
  with the camera of `render(scene, camera)` (in WebXR the XR camera at the head). Never culled: grabbables and what is
  under them, variant targets (`variants.json`), light-layer keyed lightmapped nodes, mirror-like surfaces, merged
  meshes (`extras.wsSources`), instanced, skinned and animated nodes, nodes with children, anything at or over
  `cull_small_m` (the walls and floors). The Static sun's shadow map is rendered once and frozen: the viewer wraps the
  props only after that render, so a culled caster keeps its shadow; with live shadow lights (redrawn every frame) it
  does not cull at all. `?cull=0` turns it off; `?debug=1` shows "N of M small props hidden". `scene_c.json` `"cull"` has
  the counts per class and the reasons for the nodes kept. Serre_GRP01 (with its light layers): 78 of 720 mesh nodes get a
  distance (tiny 8, small 53, medium 17); kept: 261 in light layers, 261 not small, 42 merged, 34 with children, 23
  mirror-like, 21 instanced; +4 KB of glTF JSON. The distance is measured from the node's pivot.
- **Foliage wind sway** (`wind.js`; `gltf_scene.py` `tag_foliage`): the exporter writes `extras.wsWind = {amplitude_m, speed}` on every glTF
  material whose UE instance descends from `M_WS_Foliage` (the master the impostor cards use too), taken from intake `"web"`
  `wind`; the viewer also treats an `MI_Imp_*` material as foliage, for an export made before the tag. `makeMaterial`
  calls `applyWind` last: it chains the material's `onBeforeCompile` (the lightmap, light-layer and probe patches run first) and
  appends `-wind` to `customProgramCacheKey`, so the lightmapped, instanced, merged and layered variants each get their own program.
  The vertex shader moves the point after `project_vertex`, in world space along a fixed wind axis: weight = (height above the
  object's origin, per instance, over 1 m) squared, so a trunk stays and a tip moves; phase from the instance's world x / z, so a
  field of copies does not nod together; normals, lightmap UVs and `vWsPos` are untouched (a few centimetres, no relighting). Two
  sines, never more than `amplitude_m`. Shadows: the frozen Static sun map is rendered once and stays static, and a shadow caster
  is drawn with three's depth material, not this one, so a live shadow light sees the resting pose. A Quest keeps it, capped at
  0.02 m. `?wind=0` off, `?wind=<m>` overrides the amplitude; `?debug=1` shows the count of foliage materials. WebGPU
  (`post=`) materials do not sway yet (`lightmap_node.js` has no hook). Merged foliage does not sway (a merged mesh, `extras.wsSources`,
  has no per-plant origin): keep foliage out of the merge with `web` `merge_cell_m` 0, or leave it instanced.
- **Contact shadow of grabbed objects** (`contact_shadow.js`): a grabbed object has left its baked lightmap and floats, so it
  casts nothing. Each frame, for every held item, a ray goes down from its bounds centre against the collision mesh (as
  `grab.js` lands objects); a flat plane with a radial gradient is laid on the hit, sized to the object's footprint (wider as it
  rises), multiply-blended (`dst * src`), no depth write, `renderOrder` 10 after the opaque pass. Opacity is 0.55 on the surface and
  falls smoothly to 0 at 1 m; after a drop it fades out in 0.3 s and the plane is removed. Desktop and VR (it follows `held`).
  `?contactshadow=0` turns it off.

Serre_GRP01 (`texture_cap` 1024, `normal_cap` 512, `collision_tolerance_cm` 5):
- lit scene 392 → 146.5 MB, 17,878 → 713 mesh nodes;
- collision 572 → 39.4 MB.

## 2. Running it locally

```powershell
$Py = "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe"
& $Py E:\UE5Projects\WebShip\Tools\three\serve.py --project E:\UE5Projects\<Project> [--port 8960]
```

Open http://127.0.0.1:8960/. `serve.py` serves the viewer at `/` and `<Project>\WebShip\three\` at `/scene/`.
`/scene/variants.json` falls back to `<Project>\WebShip\variants.json`.

**Only one server per port.** A server started in the background can survive the task that started it. If the HUD
shows the wrong scene or 0 grabbables, look for an old `serve.py` holding the port and stop it.

### On the Quest, without publishing

**ENTER VR needs a secure context.** The Quest Browser offers WebXR only on `https://...` or `http://localhost`.
On `http://<this PC's address>:8960/` the page loads and runs, but as a flat page with no VR. There are two ways to
give the headset a secure page; both serve the same files as `serve.py`.

**A. Over the network, HTTPS (no adb, no cable). Verified on the Quest 3 with Vol3, 2026-12-07.**

```powershell
Tools\three\export-all.ps1 -Project E:\UE5Projects\<Project> -ServeOnly -Lan [-Port 8960]
# or directly:
& $Py E:\UE5Projects\WebShip\Tools\three\serve_https.py --project E:\UE5Projects\<Project> [--port 8960]
```

1. The console prints the address to type, e.g. `https://192.168.0.20:8960/`. The first address listed is the one
   on the PC's route to the internet; the others (`172.x` = Hyper-V / WSL switches) are rarely the right one.
2. In the headset: **Browser** → that address → the warning page → **Advanced** → **Proceed to ...**. This warning
   comes back about once per browser session (self-signed certificate).
3. Wait for the scene, then **ENTER VR**.

- `serve_https.py` reuses `serve.py`'s `Handler` (same files, same refusals), bound to **all interfaces**: anyone on
  the network can load the scene while it runs. Close the window when you're done.
- **Certificate:** made once per PC with `openssl` (on PATH, else Git for Windows' copy) in
  `%LOCALAPPDATA%\WebShip\cert\`, naming every address of the PC plus `localhost`, valid 825 days. It's remade by
  itself when the PC's addresses change (the browser checks the address against the certificate). Your own
  certificate: `--cert <pem> --key <pem>`.
- **Needs:** the headset on the same network as the PC, and internet on the headset (three.js loads from jsDelivr).
- **The page doesn't open in the headset:** Windows Firewall. On first run Windows may ask to allow `python.exe`:
  allow it on **Private** networks. On a network Windows calls *Public* or *Domain*, add an inbound rule for the port.
  From the PC, `https://<address>:8960/` opening in a desktop browser proves the server side.
- **The page opens but no ENTER VR:** the URL is `http://`, not `https://`, or the warning was dismissed instead
  of passed (Advanced → Proceed).

**B. Over adb (`-Quest`).** With adb connected and authorized (USB or Wi-Fi, USER_GUIDE 4.1):
`export-all.ps1 -Project <dir> -ServeOnly -Quest`, or by hand `adb reverse tcp:8960 tcp:8960`. Then open
`http://localhost:8960/` in the Quest Browser and press ENTER VR. `localhost` is a secure context, so no certificate
and no warning page. It needs the headset to have accepted **Allow USB debugging** for this PC; if that prompt never
appears (the device stays `unauthorized` in `adb devices`), use A.

**Where it runs:** all rendering happens on the device that opens the page (the Quest's XR2 Gen 2, or the desktop's
GPU). The PC only serves files. Rendering on the PC's GPU would need Quest Link + a desktop browser instead.

## 3. Controls

### Desktop

Visitors see a clean page: no HUD, a short **Controls (?)** box (folded on phones; `?` opens / closes it), messages
as a toast at the bottom, a VR button that says what to do when there's no headset. Options whose material isn't in
the export are hidden. **Developer view:** `?debug=1` in the URL or the <code>`</code> key shows the HUD (map,
triangles, fps, position, probes), the debug keys below and the "n/a" options.

| Key | Action |
| --- | --- |
| click | Capture the mouse (walk mode); clicks a menu button when the menu is open |
| WASD, Shift, Space | Move, run, jump |
| Tab | Walk / orbit |
| E | Teleport where you look (walkable and room to stand only); double-click in orbit mode |
| R | **Rooms** list (only when the export has rooms, `rooms.json`): one button per room, click = go there (fade, feet on the floor, facing the room); its last button is **Back to start**; R or Esc closes it. Without rooms, R goes back to the start |
| F | Pick up / drop what you look at (grabbables) |
| T | All grabbed objects back in place |
| V | Variant menu (releases the mouse; click a button). Tabs: **Rooms** (first, when there are rooms), Options, Tour, Lights, Scenes, **Glass** (tint presets), **Photo**, **Credits** (Sketchfab models: name, author, licence; only when `credits.json` exists) |
| X | Sound on / off (only when the scene has sounds; remembered in the browser as `localStorage['webship.sound']`). The menu (V) has the same switch on its **Sound** tab, also in VR |
| K | Photo mode: a still of the current view as a PNG (default 3840 x 2160) + a share link with a QR code (section 8) |
| 1 / 2 / 3 / 5 | Collision view: shaded / wireframe / walkable in green / normal colours |
| 4 | Hide the ceiling above you |
| 6 | Lit scene / collision |
| `[` `]` | Exposure down / up (x 1.25) |
| P | Probe reflections / generic environment |
| M | Planar mirrors on / off |
| L | Unbaked lights (sun) on / off |
| 1-9, N, P | Guided tour (only when the map has cameras, `tour.json`): jump to stop 1-9, next, previous. In `?debug=1` the digits and P keep their developer meaning above; N still works |
| G, `,` `.`, H | With `?post=`: effect on / off, strength, show one buffer |

### Quest (WebXR)

Press **ENTER VR** (top right). The visitor starts on the floor at the start point, facing the same way as on the
desktop.

| | Controllers | Hands |
| --- | --- | --- |
| Teleport | Right stick forward = aim the arc, release = go | Right pinch held (not on an object or button) = aim along shoulder → knuckle, release = go |
| Walk | Left stick = walk where you look (1.6 m/s); click the left stick = run (3 m/s) until the stick is released. Walls stop you, stairs and slopes are climbed, a drop is fallen down (the desktop's capsule walker) | (teleport) |
| Turn | Right stick left / right = 45° snap (`?turn=smooth`: 120°/s smooth) | (turn your body) |
| Grab | Grip within 10 cm of an object's bounds; release = drop | Pinch within 5 cm of an object's bounds; release = drop |
| Menu | Left X toggles; point + trigger presses a button | Left pinch toggles; pinch on a button, or right ray + pinch |
| Rooms | Menu, **Rooms** tab (the first one, the page the menu opens on): one button per room, the trigger goes there | Pinch on a room's button |
| Photo | Menu, **Photo** tab, **Take photo**: a 2048 x 2048 still from the head pose; the panel says "Saved" and shows the share link as a QR code | the same |

Pinch = thumb tip to index tip under **1.5 cm**; release over **3.0 cm** (same as `UWebShipHandInteraction`).
Teleport targets must be walkable **and** have room to stand (`physics.teleportTarget` / `standProblem`), so the arc
refuses ceilings, tables and roof tops. With rooms (`rooms.json`), the name of the room the arc lands in floats over the
green ring while you aim. The first time VR starts in a browser, a note in front of you says how the menu opens (left X,
or a left-hand pinch) for 9 s (`localStorage['webship.menuHint']` remembers it was shown).

**Comfort:** while the stick walks or smooth-turns you, a dark vignette closes in on the edges of the view (sharper
when running) and fades out when you stop. Turning always pivots on your head, not on the play-area centre. Only
the stick's movement is checked against walls: walking around the room physically is never pushed back. Falling
10 m under the model's lowest floor returns you to the start point. Options: `move`, `turn`, `snap`, `vignette`
in section 4.

## 4. URL parameters

Combine with `&`, e.g. `?xrscale=0.8&mirrors=0`.

| Parameter | Default | Effect |
| --- | --- | --- |
| `file=<name>` | `scene_c/scene.gltf`, then `scene_c.glb`, then `scene.glb` | Lit scene file to load from `/scene/` |
| `raw=1` | | Load the uncompressed `scene.glb` |
| `tier=quest\|hd` | by device | Quality tier (an export made with `"tiers": true`): `hd` loads `scene_c_hd/`, `quest` loads `scene_c/`. Default: `hd` on a desktop GPU, `quest` on a headset, a phone or tablet, or a software renderer. Ignored without an HD tier |
| `view=scene\|collision` | `scene` when there is one | Start view |
| `exposure=<x>` | auto | Tone-mapping exposure. Default: measured once at the start view (log average of the middle 80 % of the linear luminance, set to 0.18; clamped 0.25-64), like UE's eye adaptation. With the Blender look: Blender's own, fixed (look.json `exposure_scale`) |
| `autoexposure=0` | on | Exposure 1.0 instead of the measured one |
| `look=aces\|blender` | `blender` when the export has `look.json` | `aces`: three's ACES filmic curve (the Twinmotion / Unreal default) on a Blender scene. `blender`: Blender's display transform as baked by Blender (see 8, "Blender look") |
| `autoexp=1` (or `autoexposure=1`) | off with the Blender look | Auto exposure on a Blender-look scene too (it replaces Blender's exposure); `autoexp=0` = `autoexposure=0` |
| `fill=0` | on | No sun / sky fill on the meshes without a lightmap (they get the probe's diffuse only) |
| `irr=0` | on | The meshes without a lightmap keep the one sun / sky fill measured at the start point (default: each gets the reflection probes' irradiance at its own position, see 8) |
| `dirlm=0` | on | UE's constant lightmap Directionality 0.6 instead of the directional term (A/B; the directional term needs coefficient 1's scale / add in the export, see 8) |
| `bicubic=0` | on | Bilinear lightmap sampling. Default: a cubic B-spline (`lightmap_bicubic.js`, 4 bilinear taps per coefficient, each tap decoded and the taps weighted in linear light, taps clamped to the lightmap tile), WebGL, WebXR / Quest and the WebGPU path alike (see 8, "Bicubic lightmaps") |
| `sunshadow=0` | on | The baked sun lights the meshes without a lightmap unshadowed (default: a real light with a static shadow map, for those meshes only; lightmapped materials skip directional lights) |
| `sunmask=0\|flat` | on (an export whose bake masked its sun) | X1 (Docs/PLAN_BLENDER_BAKE.md "X1 sun"): `0` = the sun live but unmasked (V = 1, no shadow at all: debug); `flat` = the sun not added (the masked atlases lack it: debug only). Exports without a sun mask (Lightmass, interiors) never take this path |
| `sunnear=<radius m>[,<map px>[,<fade>]]` | off | X1: a real-time shadow map of the sun re-centred on the viewer (the baked sun light's ortho box, half-width 1.3 x radius, rendered again when the viewer has moved a quarter radius) over the baked mask within `radius` (blend over the outer `fade`, default 0.3); refracting Cycles glass (the pool's water) casts, transparent panes do not. Measured worse than the mask alone on the Pavilion (THREE_VIEWER.md section 8, "Sun as a shadowmask"): kept as an option |
| `sunspec=<k>` | 1 | X1: the live sun's GGX specular x k on masked materials (0 = diffuse sun only; measured: 1 is closest) |
| `leaflight=0` | on | Foliage under the shadowed baked sun: no light through the leaf (UE's two-sided foliage shape: a wrapped back face, a scatter lobe toward the sun, a transmittance per material class) and three's own shadow offset (a double-sided leaf whose front faces away from the sun then shadows itself); see [VEGETATION.md](VEGETATION.md) |
| `leafvar=0\|<k>` | on (1) | Foliage without a lightmap: no per-plant colour variation (hue +-5.7 degrees, value +-8 %, from a hash of the plant's position) and no darkening of the indirect light toward the plant's base; a number scales both (2 = twice as strong) |
| `a2c=0` | on with MSAA | Foliage cut-outs alpha-tested only. Default: alpha-to-coverage when the renderer draws with MSAA (the desktop canvas, the WebXR layer), with the ramp centred on the cutoff; the shadow map keeps the alpha test |
| `plantamb=0\|item2\|bake[,<tweak>...]` | floor | Foliage without a lightmap (WebGL path). Default (`floor`): each plant's ambient (the probes' SH, per instance) takes its colour from the baked floor under it (held near the shaded floor's colour), at the bake's level, times a visibility read once at load from that floor (0.3..1), with UE's capture mixing on the probe reflection; a plant sunk below the floor reads it from its centre. `item2` = plan item 2 as first shipped (the probes' colour and level), `bake` = item 2 at the bake's level, `0` = the plants' ambient as before item 2 (one probe SH per mesh, no visibility, the probe reflection at the old 0.25). Tweaks after the mode, comma separated: `c<k>` the floor colour's mix 0..1, `lbake`/`lprobe` the level, `pf`/`nopf` plain meshes' band 0 from the floor point, `retry`/`noretry`, `cap<k>` how far the floor colour may stray from the shaded floor's (default 0.25, `cap0` none), `sun<k>` sun-lit readings take the shade's colour (off), `h<h0>-<h1>-<w>` blend tall plants' crowns toward the open room (measured, off); see [VEGETATION.md](VEGETATION.md) |
| `kelvin=fit` | UE | Colour temperature of lights (`lights.json` `temperature`: the Static sun on meshes without a lightmap, live lights): default UE's `MakeFromColorTemperature` (luminance 1, as the bake used); `fit` = the viewer's old fit scaled to its largest channel (0.57x at 3200 K), for comparison |
| `canopy=0\|<k>\|<leaf>,<grass>` | on (trees / bushes / palms 0.6, grass 0) | Foliage leaf cards without a lightmap (WebGL path): each card's normal bent toward the direction from its plant's canopy centre (an ellipsoid around the plant's leaves, per instance), so a tree shades as a volume: sun side brighter, shade side darker in the probes' ambient and the sun. Only where the canopy faces the viewer; the light through the leaf and the reflection keep the card's normal. `0` = off (the look before plan item 4), `<k>` = the weight of every class (0..1), `<leaf>,<grass>` each; bark and impostor cards never; see [VEGETATION.md](VEGETATION.md) |
| `imp=0\|<k>` | on (1) | Foliage impostors (WebGL path; `scene_c/impostors.json`, absent = none): past a species' switch distance (`switch_m` of the contract x k) a plant is drawn as one camera-facing quad sampling its hemi-octahedral atlas (3-frame blend), lit like the plant (its own probe SH, sun + shadow, the light through the leaf, the per-plant ambient and colour jitter), with a dithered cross-fade over 20 % of the switch distance (at least 0.5 m). Grass is left out by default (`impgrass`). `0` = every plant as its mesh; `<k>` scales every switch distance (2 = twice as far). Needs `irr` on; see [VEGETATION.md](VEGETATION.md) item 7 |
| `impgrass=0\|1` | off | The grass and ground-cover species' impostors (off by default: they read as dark blots instead of a blade field, VEGETATION.md); the trees, palms, ferns and shrubs keep theirs |
| `impblend=1` | 3 | The impostor samples the nearest atlas frame only (one fetch per atlas instead of three; frame pops as the head moves) |
| `grassthin=0\|<k>` | on on the Quest tier, off on a desktop GPU | Grass density by distance (WebGL path; [VEGETATION.md](VEGETATION.md) item 8): past 6 m the grass and clover clumps thin out (a stable per-clump hash of the pivot: the same clumps go at the same distance, nothing flickers) down to 55 % of them at 18 m, each shrinking away over a few metres instead of popping, and the clumps that stay scale up (at most 1.5x) so the field keeps its coverage. The tier is the DEVICE's (a headset, phone or software renderer = Quest; `?tier=quest\|hd` forces it, also on an export with one tier). `0` = off; `<k>` = on at any tier with every distance x k (2 = thinning starts twice as far). Saves grass vertices (a quarter to a third of the grass triangles drawn on Serre), not overdraw (the grass is 0-19 % of the foliage fragments); grass impostor species (`impgrass=1`) are not thinned |
| `overdraw=1\|all` | off | Desktop debug view: foliage overdraw as a heat map (black 0, blue 1, cyan 2, green 3, yellow 4-5, red 6-9, white 10+ layers per pixel), the rest in grey. `1` counts the fragments drawn with the real alpha and depth test (a lower bound of the shading work), `all` every foliage fragment in front of the solid scene, alpha test and depth write off (an upper bound: a tiled GPU loses its early depth test on discarding draws); with `debug=1` the HUD shows the mean and p95 layers and the foliage share of the fragments ([VEGETATION.md](VEGETATION.md) item 8) |
| `clusters=0` | on | Every foliage InstancedMesh drawn as exported (one bounding sphere: never culled). Default: those with more than 16 instances over more than 12 m are split into spatial clusters of at most 64 instances / 12 m, each culled on its own (`imp=0&clusters=0` = the viewer before item 7) |
| `leafspec=<k>` | 1 (0.25 with `plantamb=0`) | Override: the probe reflection on foliage without a lightmap x k, on top of the capture mixing (`plantamb=0`: the old 0.25 stopgap is the default) |
| `shadow=<px>` | 4096 | Shadow map size (baked sun for unlit meshes, unbaked lights) |
| `sky=0` | on | No HDRI background (`sky.hdr` from lights.json `"sky"`) |
| `backdrop=0\|1` | on for a photographed ground | The ground-projected sky (`lights.json` `sky.backdrop`, `backdrop.js`): `0` = the plain background, to compare; `1` = also for a sky-only image (its ground in UE is synthetic, so the mirrored sky would lie on the floor here) |
| `skykey=0` | on | The sky at the interior's exposure (default: the background alone dimmed until the HDRI's median sits at 0.6 after exposure; never brightened) |
| `probes=0` | on | No reflection probes (generic environment) |
| `probesize=<px>` | 256 desktop, 128 in a headset or on the Quest tier (`?tier=quest`) | Probe cube size (the SH irradiance of the probes comes from a separate 32 px cube) |
| `autoprobes=<n>` | 24 | Most automatic probes over the walkable floor (0 = none); the cell grows until at most n cells have floor |
| `probecell=<m>` | floor's longest side / 6, 2-6 m | Cell size of the automatic probes |
| `cull=0` | on | No distance culling of small props (`lod.js`) |
| `wind=0\|<m>` | on | `0`: no foliage wind sway (`wind.js`); a number is the amplitude in metres for every foliage material (a Quest still caps it at 0.02) |
| `contactshadow=0` | on | No contact shadow under grabbed objects (`contact_shadow.js`) |
| `wsterm=d\|s\|e\|r\|t` | off | Debug: one term of the shading alone (lightmap.js termDebug): `d` the diffuse (lightmap / fill / SH x albedo, transmission included), `s` the specular (probes, SSR, lights), `e` the emissive; on Cycles glass `r` its reflection (the white mirror x R) and `t` what it lets through (x T). Used to find that Vol3's pendant bells are all specular: a heuristic clear glass reflecting the kitchen probe unscaled |
| `lmset=quest\|desktop` | the device's tier | Which lightmap set a Cycles export with two draws (`cycles_lightmaps.mjs` / `lightmap_quest.mjs`: each lightmap entry carries `webshipQuest`, the Quest tier's own atlases from the bake's per-tier allocation; per-instance / per-vertex entries `_LMQ_*` beside `_LM_*`). Only the chosen set's textures are requested, so each device downloads only its own (Vol3: desktop 163.3 MB, Quest 152.2 MB; the textures both sets share, e.g. an atlas whose tiles kept their size, once). A single-set export (Lightmass, older Cycles exports) is drawn as before on both tiers. The console says `lightmap set: Quest / desktop of the export's two` |
| `specocc=<k>` | 1 (0 on a Cycles-lightmapped scene reflecting Cycles panoramas) | Specular occlusion of the probe reflections in dim corners: 0 = off, k scales the effect. A Blender probe's panorama already holds its room's occlusion and probe normalisation scales it by the lightmap, so the default is off there (Vol3: dark walls -0.6..-1.4 -> -0.0..-0.9 stop, the oven -2.5 -> +0.6) |
| `probenorm=0\|<lo>,<hi>[,<glossy>]` | on (0.25, 1, 0.3) | Probe normalisation (section 8 "Probe normalisation"): on lightmapped surfaces the probe reflection is scaled by the lightmap's irradiance over the probe's own (calibrated) SH irradiance, clamped to `lo`..`hi`, with the exponent `glossy` on mirror-like surfaces. `0` = off (the materials compile as before) |
| `bprobes=0\|place` | on (`probes_blender.json` when the export has one) | Blender's probes (section 8, "Blender probes"): `0` ignores the file (the viewer as before L5), `place` keeps their placement and parallax boxes but captures them here (no Cycles panoramas) |
| `bprobek=cal\|<k>` | `cal` | Probe normalisation's factor on a probe drawn from its Cycles panorama: `cal` = calibrated on the floor like any probe (measured best), `<k>` = a fixed factor (1 = trust the units) |
| `ssrbaked=<r0>,<r1>` | `0.1,0.25` | SSR's roughness fade on surfaces whose probe is a Cycles panorama (full below r0, none from r1); `0.3,0.6` = as any other surface |
| `veg=0` | on (`vegetation.json` when the export has one) | A Blender scene's plants lit by the vegetation volume (section 8, "Vegetation volume"): `0` = as before X2 (the light bake's one colour + direction per plant, the unlit fill for the trees without a lightmap). WebGL path only |
| `vegao=<k>[,n]` | 0.8 | The plants' per-vertex sky occlusion (`_WS_VEGAO`) x k (0 = off; 0.8 measured: the grid's probes in a crown already hold part of it); `,n` divides it by its material's mean (`materials[].ao_mean`): only its variation, the grid keeping the crown's level |
| `vegtrans=<k>` | 1 | x every plant material's translucency (the light through the back of a leaf; 0 = none) |
| `specaa=0\|<sigma2>[,<kappa>]` | on (0.5, 0.3) | Geometric specular anti-aliasing (section 8): the roughness widened by the screen-space variance of the shading normal (Tokuyoshi-Kaplanyan, Filament's `specularAntiAliasing`), in place of three's own geometric term. `0` = three's term (the text as before) |
| `mirrors=0` | on | No planar mirrors (saves one scene render per frame, per eye in VR) |
| `bmirrors=0\|1` | 1 (both tiers; owner, 2026-12-15) | A Blender scene's own mirrors (probes_blender.json `planar`) as planar reflections, or left to the reflection probes; UE's planar actors stay. Quest: one more scene render while the mirror is in view (Vol3's bedroom on the RTX at the Quest tier: GPU 0.32 -> 1.33 ms, CPU 0.4 -> 2.5 ms) |
| `mirrorres=<px>` | Blender mirror: by roughness; UE: 1024 | The planar reflection's render target size (`mirrors.js mirrorRes`: 1024 x 0.025 / roughness, a power of two, 128..1024; the magnified target is the rough mirror's blur) |
| `lights=0` | on | No unbaked lights |
| `ssr=0\|1` | on for the desktop tier, off for the Quest tier | Screen-space reflections (WebGL path; section 8 "Screen-space reflections"): on smooth surfaces (roughness below 0.6, not foliage) the probe reflection is replaced by what the screen shows where a ray finds it, the probe kept where it doesn't. The tier is the DEVICE's (a headset, phone or software renderer = Quest; `?tier=quest\|hd` forces it). `1` forces it on (also on the Quest tier), `0` off. Never in a WebXR session (the march is skipped), never with `?post=` (its own SSR) |
| `ssrq=half\|full` | `full` | SSR quality: `half` marches against a half-resolution history with at most 32 steps instead of 64 (see the cost table in section 8) |
| `glass=old` | | The glass as before the transparency fixes of 2026-12-12 (section 8 "Transparency"): single-sided, the constant 0.08 dimming at every angle, the narrower glass rule, three's own transparent sort, the export's glass marker ignored. `ssr=0&glass=old` is the viewer before SSR |
| `glassmarker=0` | on | Ignore the export's glass marker (`extras.webship_glass`, section 8 "Transparency") and draw that glass by the heuristics, as the viewer did before the marker: a before / after on one export |
| `glasscycles=0` | on | A Blender scene's glass by the marker's UE look instead of Cycles' response (`extras.webship_glass.cycles`, section 8 "Transparency", *Cycles glass*): a before / after on one export |
| `glasslinear=0\|1` | 1 (both tiers; owner, 2026-12-15: Quest pays the pass, about twice the draw calls) | Cycles glass composited in linear light through three's transmission pass, or not (`0`: the UE look); section 8 "Transparency", *Cycles glass* |
| `glassm2=<m2>` | 2 | The surface (m2, summed over the material's meshes) under which a Cycles glass skips the transmission pass (`GLASS_LINEAR_MIN_M2`), for measuring |
| `glasslinearres=<0.25..1>` | 1 | The transmission pass's resolution (three's `transmissionResolutionScale`) for the linear composite of Cycles glass |
| `glass=real\|clear` | `clear` in a headset, `real` on the desktop | Materials with `KHR_materials_transmission`: `real` keeps three's transmission pass, `clear` replaces it by the clear-glass look (opacity + Fresnel, no full-screen pass) |
| `glass=<preset>` | none (the material's own look) | A glass tint preset from `Templates\Glass\presets.json`: `clear`, `light_grey`, `bronze`, `blue_green`, `dark` (or the label, `Blue-green`). Any value other than `real` / `clear` is read as a preset id; an unknown one is ignored. Chosen later in the menu's Glass tab; the choice survives a variant or lighting scenario switch (section 8) |
| `lights=<group>:<w>,...` | every group 1 | Light switches (with `scene_c/layers.json`): initial weight 0..1 (or `50%`) per lamp group, by name or id; `all:<w>` sets every group. Entries without `:` are ignored, so `lights=0` keeps its meaning above |
| `scene=<id>` | the real bake | Lighting scenario to start in (with `scene_c/layers.json` "scenarios"): a preset id (`golden_hour`, `night`) or its label (`Golden hour`); `base` or the real bake's label = the real bake. Unknown: the real bake, and the console lists the scenarios |
| `post=gtao,ssr,ssgi` | none | Switch to WebGPURenderer with those effects (desktop only; no VR) |
| `strength=<x>` | effect default | Post effect strength |
| `foveation=<0..1>` | 0.5, adaptive 0.3-1.0 | WebXR fixed foveation (1 = strongest). Giving it pins the value: no adaptation |
| `xrscale=<x>` | by headset: Quest 3 / Pro 1.0, Quest 2 0.85, other 0.9 | WebXR framebuffer scale (eye resolution), fixed at ENTER VR |
| `hz=72\|90\|120` | the browser's | VR: ask the headset for this refresh rate (only if the session lists it) |
| `adapt=0` | on | Measure only: no foveation / pixel-ratio changes |
| `debug=1` | off | Developer HUD; also shows the perf panel (top right on the desktop, a small panel at the bottom of the view in VR) and logs one `[webship] perf` line a minute |
| `move=teleport` | `both` | VR: teleport only, no walking with the left stick |
| `turn=smooth` | `snap` | VR: smooth turn with the right stick instead of snap turns |
| `snap=<deg>` | 45 | VR: snap turn angle |
| `vignette=<0..1>` | 0.85 | VR: comfort vignette strength while moving (0 = off) |
| `tour=auto\|0\|<n>` | stops listed | `auto`: play the tour in a loop until any key, click or wheel (`dwell=<s>` per stop, default 8); `0`: no tour UI; `<n>`: open at stop n |
| `dwell=<s>` | 8 | With `tour=auto`: seconds spent at each stop |
| `rooms=0` | rooms listed | No Rooms list, no Rooms tab, no room name over the teleport arc (`rooms.json` is not fetched) |
| `room=<id\|n>` | the start | Open in that room (its `id` in `rooms.json`, e.g. `bedroom-2`, or its number in the list, 1-based), no fade |
| `audio=0` | sounds on | `0`: no ambient sounds (nothing is fetched or decoded) |
| `fx=0\|rain\|snow\|rain,snow` | effects.json only | `0`: no particle effects. `rain` / `snow`: add the scene-wide weather around the visitor (Twinmotion keeps it in the scene settings, not as an actor: nothing exports it yet) |
| `pos=x,y,z` / `dir=x,y,z` | start point | Camera position (placed on the floor) and look direction, glTF metres. Used for headless screenshots |
| `yaw=<deg>` / `pitch=<deg>` | start direction | Look direction in degrees: yaw 0 looks along -Z and positive turns left, pitch 0 is level and positive looks up (clamped to +-89). With `pos=` (the feet), this is the share link photo mode writes; they win over `dir=`. A part that isn't a number is ignored, the others still apply |

**Loading screen** (`viewer\loading.js`). The page opens on black with the project title (`site.json`, written by
`three.py site` from intake `"name"`) and, when `WebShip\thumb.jpg` exists, its thumbnail (copied to `scene/thumb.jpg`).
A bar shows MB loaded / total and the step: collision, scene, textures, probes, lights, effects. The totals come from
`scene_c/manifest.json` (written by `compress.mjs`: size of every `.bin` part and texture, the parts ordered by distance
to the start point, textures flagged near / far); the bytes are counted on every response while it loads (three's
GLTFLoader reports progress for the `.gltf` file only, not for the `.bin` / `.ktx2` files it pulls in, and shows nothing
until the whole scene has loaded and decoded: no partial scene). When it is ready the page fades in over 600 ms
from black into the start view and the Controls box folds. If a headset session starts before that, a progress panel
floats 1.5 m ahead. On the desktop, **Open on the Quest** (bottom right) shows this page's link as a QR code to scan
with the headset or the phone app. The KTX2 transcoder uses one worker per core (4 at most on the Quest, 8 elsewhere).

**Foliage impostors and clusters at load** (`viewer\impostors.js`, [VEGETATION.md](VEGETATION.md) item 7). After the probes'
irradiance (the plants' own materials are the impostors' templates) and before the fade-in, the foliage InstancedMeshes that
qualify are split into clusters (Serre: 5 grass meshes -> 107 clusters, 7 ms; the source meshes stay in the scene, hidden,
so everything keyed on them keeps working). The impostors come after the fade-in, without holding the load:
`scene_c/impostors.json` is fetched, every species whose meshes' names no longer match `scene.gltf` is skipped (a stale
file: the export changed since the bake), the grass / ground-cover species are left out unless `?impgrass=1`, and the
atlases of the rest load in the background (Serre: 20 of the 24 species, 40 KTX2 files, about 1-3 s locally); until they
are in, every plant draws as its mesh. The atlases are not in the loading bar's
total. The instance lists start being cut once the frozen sun shadow map has been drawn (as `lod.js`); a lighting scenario
switch holds every plant as its mesh until its shadow map and probes are redrawn. `?debug=1` shows the counts in the HUD.

## 5. Renderer paths

| Path | When | What it does |
| --- | --- | --- |
| **WebGL** (default) | Desktop, and always in VR | `WebGLRenderer({ antialias: true, multiviewStereo: true })`: MSAA, one pass for both eyes on Quest (OCULUS_multiview). Lightmaps through `onBeforeCompile` patches. On the desktop tier, screen-space reflections (`ssr.js`): the scene into an offscreen 4x MSAA target, a history copy, a copy to the canvas (section 8). |
| **WebGPU** | `?post=...` on desktop | `WebGPURenderer` + node materials (`lightmap_node.js`) + GTAO / SSR / SSGI + TRAA (`post.js`). No ENTER VR. |

Why WebGL in VR: in three r186, WebXR with WebGPURenderer only works on its WebGL2 backend, and Quest Browser's
WebGPU-in-WebXR is still experimental. Screen-space effects are not for Quest: they cost a full-screen pass per eye,
and the Lightmass bake already has the bounce and AO.

## 6. Files

### Viewer (`Tools\three\viewer\`)

| File | Role |
| --- | --- |
| `index.html` | Import map (three 0.186.1, three-mesh-bvh 0.9.16), HUD, help line |
| `main.js` | Loads everything, desktop walk / orbit, keys, the render loop, the WebXR block; `window.__app` for tests |
| `vegetation.js` | The vegetation volume (section 8): `loadVegetation` (vegetation.json + the RGBA8 `Data3DTexture`, shared uniforms), `prepareVegetation` (`_ws_vegao` -> `wsVegAo`), `isVegMaterial` / `materialStem` (Unreal's MI_<stem>[__<mesh>]_<n>[_TwoSided] back to the Blender material), the GLSL lightmap.js puts in a plant's material (`VEG_FRAG_DECL`, `VEG_GLSL`); pure `decodeProbe` / `cascadeUniforms` / `vegOptions` (`tests\vegetation.test.mjs`) |
| `look.js` | The Blender look: `look.json` + `look_lut.png` as three's `CustomToneMapping` (a 3D texture sampled through a log2 shaper), the TSL twin for `?post=`, the CPU lookup (photo mode) and the grey-axis inverse (SSR history) |
| `physics.js` | Capsule walker (three-mesh-bvh shapecast on "solid"), `teleportTarget`, `standProblem` |
| `lightmap.js` | Decodes `EPIC_lightmap_textures` (UE `GetLightMapColorHQ`) for WebGL; `makeMaterial`, `applyEpicLightmaps`, `assignMaterials`. One lightmap texture copy per UV channel (UE packs UV1 and UV2 meshes into one atlas). `FILL`: meshes without a lightmap (UE lights them from the volumetric lightmap, not exported) get the Static sun from `lights.json`, unshadowed, plus a sky/ground fill measured at eye height over the start (`setUnlitSun`, `setUnlitFill`). WebGL only |
| `material_features.js` | After load: clearcoat roughness floor 0.15, default sheen roughness 0.5, transmission -> clear glass on a headset (`?glass=`) |
| `lightmap_node.js` | Same decode as TSL node materials for WebGPU (`makeNodeMaterial`) |
| `reflections.js` | Renders one HDR cube per probe from the lightmapped scene, or draws it from a Blender probe's Cycles panorama (`loadBlenderProbes`, `loadBakedProbes`, `useBaked`); box projection on the probe's parallax box; `probePicker` (smallest influence box containing a point); `autoProbes` (the floor grid, only where no Blender probe reaches; a probe at its cell centre while that centre is indoors, a ceiling above it, else over the cell's nearest floor point) |
| `mirrors.js` | Replaces the mirror-like surface at each planar reflection actor (UE's, and a Blender scene's own mirrors) by a live planar reflection: three's Reflector, given the look's LUT uniform (its shader tone-maps), for a Blender mirror its base colour as the reflectance (`mirrorTint`) and a target sized by its roughness (`mirrorRes`); the reflection is skipped while no ray from the eye reaches the mirror through the collision mesh (`mirrorSeen`; `tests\mirrors.test.mjs`) |
| `lights.js` | Adds Stationary / Movable lights from `lights.json` (sun with shadows, spots, points; rect lights not yet) |
| `backdrop.js` | The ground-projected sky: `backdropParams` (the `sky.backdrop` contract, `?backdrop=`, the radius kept under the far plane), `makeBackdrop` (three's `GroundedSkybox` at the projection centre, drawn first without depth, like a background), `syncBackdrop` (the background's turn and intensity) |
| `post.js` | GTAO / SSR / SSGI pipelines (WebGPU only) |
| `ssr.js` | Screen-space reflections on the WebGL path (`?ssr=`, `?ssrq=`): the switches per tier (`ssrOptions`), the march (GLSL, run inside the lit materials where the probe reflection is), the pipeline (`createSSR`: offscreen MSAA target, history, canvas copy), the ACES inverse of the history pass; pure weights and helpers for the tests (`tests\ssr.test.mjs`) |
| `transparency.js` | Glass and blended materials (`?glass=old`, `?glassmarker=0`, `?glasscycles=0`): the export's glass marker and the precedence rule (`glassRule`), Cycles' glass response of a Blender scene (`glassResponse`, `responseTR`, `GLASS_CYCLES_GLSL`), the clear-glass heuristics, the pane's Fresnel alpha (heuristic and marker), the world-distance transparent sort, the per-mesh single pass of flat double-sided panes (`tests\transparency.test.mjs`, `tests\glass_marker.test.mjs`, `tests\glass_cycles.test.mjs`) |
| `xr.js` | WebXR: rig on `local-floor`, controllers, hands, pinch, teleport arc, stick walking (capsule walker), snap / smooth turn, comfort vignette, grab and menu input |
| `lod.js` | Distance culling: wraps the nodes carrying `extras.wsCullDistance` in a `THREE.LOD` once the frozen sun shadow map has been rendered; `shadowState`, `installLod` |
| `grab.js` | Grabbables: matching, pick, drop with a ballistic fall against "solid", reset |
| `wind.js` | Foliage wind sway: `applyWind` chains a world-space vertex displacement onto the material `makeMaterial` made; pure `swayWeight` / `windAmplitude` / `swayAmount` (`tests\wind_contact.test.mjs`) |
| `contact_shadow.js` | Blob shadow under a grabbed object: `createContactShadows`; pure `contactOpacity` / `contactScale` / `fadeStep` |
| `variants.js` | Variant groups, material swaps that keep the lightmap, 3D canvas-button menu; tabs Options / Tour / Lights, pages added by `setPage` (`first: true` puts a page's tab first: Rooms), `follow()` (an open panel comes along after a jump); the pure `variantModel` (`tests\variants_library.test.mjs`) |
| `material_library.js` | The variant options' material library: `takeLibrary` takes the materials off the `WS_MatLib_` swatches and removes them at load |
| `glass.js` | Glass tint presets: recognition, the pure `applyPreset`, the controller + the hook `lightmap.js` calls for every glass material it makes (`setGlassHook`) |
| `photo.js` | Photo mode: offscreen render, CPU tone map, PNG, the share link + QR (`drawQr` of `loading.js`); `pose.js`: the pure `?pos= ?yaw= ?pitch=` encode / decode / `shareUrl` |
| `lightmap_decode.js` | UE's HQ lightmap decode shared by `lightmap.js` (GLSL), `lightmap_node.js` (TSL) and the tests (a JS twin); no three.js import |
| `loading.js` | Loading screen: byte-exact progress aggregator, overlay (title, thumbnail, bar, step), VR progress panel, the "Open on the Quest" QR code (section 4) |
| `particles.js` | GPU particle library for the Twinmotion effects of `effects.json` (one instanced quad batch per effect, simulated in the shader); `?fx=` |
| `quality.js` | Adaptive quality + perf HUD (Quest first): fixed foveation and pixel ratio follow the measured frame time; `?foveation=` `?adapt=` `?hz=` `?debug=1` |
| `audio.js` | Ambient sounds (`audio/audio.json`): the pure `parseAudio` / `distanceModel` / `pickSupport`, and `createAudio` (one `THREE.AudioListener` on the camera, one `PositionalAudio` per emitter, one decoded buffer per file) |
| `credits.js` | Credits page of the menu from `credits.json`: the pure `parseCredits` / `pageItems` (six entries a page, then More) and the page definition for `variants.setPage('credits', ...)`; no file or no entry = no tab |
| `tour.js` | Guided tour from `tour.json`: keys 1-9 / N / P, the Tour page of the menu, `?tour=` `?dwell=`; the jump (`jumperFor`, one per viewer, shared with `rooms.js`) fades through black and places the visitor on the floor |
| `rooms.js` | The Rooms list from `rooms.json`: the pure `parseRooms` / `decodeGrid` / `roomIndexAt` / `roomFromParam`, the R panel and the help box's list, the menu's Rooms tab (first), the room name over the VR teleport arc (`xr.setAimLabel`), the first-VR menu note; `?rooms=0`, `?room=` |
| `pose.js` | Camera pose in the URL: the pure `?pos= ?yaw= ?pitch=` encode / decode and the photo share link (used by `main.js` and `photo.js`) |
| `impostor_math.js` | Hemi-octahedral impostor maths shared by the bake and the viewer: direction <-> atlas cell, frame axes, blend weights, depth, the suggested switch distance; no imports |
| `instance_clusters.js` | Splits one InstancedMesh's instances into spatial clusters (k-d or grid), carrying every per-instance attribute, with world bounds; no imports |
| `impostors.js` | Foliage clusters (`?clusters=`) and impostors (`?imp=`): `installVegetation` (after the probes' irradiance), the cross-fade's mesh side (`patchMeshFade`) and the impostor material built on the plant's own lit material (`makeImpostorMaterial`), the per-frame instance lists (`update`, `hold`; also the grass units' thinned lists); pure `fadeBand` / `fadeFraction` / `ign` / `splitLists` / `checkSpecies` (`tests\impostors.test.mjs`) |
| `grass_thin.js` | The foliage budget per device tier (`FOLIAGE_BUDGET`, `foliageTier`, `?grassthin=`): the grass density curve, the per-clump threshold hash, the coverage compensation, the conservative cluster lists and the vertex patch (`tests\quest_budget.test.mjs`) |
| `overdraw.js` | `?overdraw=1\|all`: the foliage overdraw count pass, its heat view and statistics; `drawSplit` (draw calls / triangles of one render by class) |
| `light_layers.js` + `light_layers_plan.js` | Light switches: loads `scene_c/layers.json`, binds the base + up to K layer lightmaps per material, the switches (shared uniforms), lamp shades and live lamps; lighting scenarios (`setScenario`: swaps the base under the same layers, `initialScenario` for `?scene=`); `light_layers_plan.js` is the pure part (`?lights=` / `?scene=` parsing, K-slot plan, per-node choice, sampler room, instance rows, a scenario's lights and base slot) |

### Tools (`Tools\three\`)

| File | Role |
| --- | --- |
| `serve.py` | Local server (`--project`, `--port`); sends `Cache-Control: no-store` |
| `look_export.py` | export-all step `look`: a Blender scene's sidecar `look` row + `look_lut.png` -> `three/look.json` + `look_lut.png` (SKIP otherwise, a stale pair removed) |
| `serve_https.py` | The same server over HTTPS on all interfaces, for the Quest Browser without adb (`--project`, `--port`, `--cert`/`--key`); makes a per-PC self-signed certificate (section 2) |
| `cull_small.mjs` | Distance-cull policy of `compress.mjs`: size class and `extras.wsCullDistance` per small static node, and the nodes it leaves alone |
| `web_tiers.mjs` | Quality tiers (`compress.mjs`): the encoding key that decides which textures the two tiers share, the file sharing (`../scene_c/` URIs) and the per-profile budget check |
| `texture_policy.mjs` | Per-texture KTX2 encoding policy of `compress.mjs` (near / far, UASTC / ETC1S, caps, `near_colour_mb` budget, mip filter); pure, tested on an in-memory scene |
| `merge_static.mjs` | Draw-call merge of `compress.mjs`: static nodes per material + lightmap texture + grid cell become one world-space mesh (section 1, "Draw-call merge") |
| `compress.mjs` + `epic_lightmaps.mjs` | glTF-Transform compression that keeps the UE lightmap extension and the lightmap UVs |
| `extract_layer.mjs <Project> <id> [--png]` / `--finish` | Light layers: a layer export's lightmaps to `scene_c\layers\<id>\lm_<k>.ktx2` (UASTC, mips, like compress) + `scene_c\layers\<id>.json` (per node key); `--finish` writes `scene_c\layers.json` |
| `impostor_bake.mjs <Project>` + `impostor_capture.js` | Foliage impostor atlases (section 1 table, "Impostors"); `impostor_capture.js` is the page half that runs in headless Chrome |
| `inspect_textures.mjs <glb>` | Texture bytes by slot (base colour, normal, lightmap, ...) |
| `denoise_lightmaps.mjs <Project>` + `lightmap_codec.mjs` | Denoises (Open Image Denoise) and dilates the lightmap atlases of `scene.glb` before compression (section 1); `lightmap_codec.mjs` is UE's HQ lightmap texel decode and its exact inverse |
| `cycles_lightmaps.mjs <Project>` + `cyclesmaps.py` | Step `cyclesmaps` (Docs/PLAN_BLENDER_BAKE.md C3): `cyclesmaps.py plan` decides whether Blender bakes again (`<Project>\WebShip\cycles\`: job.json, bake.json, stamp.json), `cyclesmaps.py match` pairs bake.json placements with scene.glb nodes (world matrix, local box, lightmap UV signature), and the .mjs encodes each EXR atlas into UE's HQ lightmap format (coefficient 0 = colour x per_watt / 0.6; coefficient 1 neutral until C4: no `lightmapScale1`, the viewer's constant 0.6) and swaps it in. The Unreal export is kept as `scene_lightmass.glb`; nodes that do not match keep their Lightmass lightmap (`three\cyclesmaps.json` lists them and why); tiny placements (L2) and vegetation (bake job `vegetation` "constant") go into `Lightmap_Cycles_tiny` as constant directional tiles (see 8, "Tiny props"); a node with NO Lightmass lightmap (an exterior profile lights the Unreal level dynamically, so there is no Lightmass bake at all) is paired on the TEXCOORD set carrying the bake's layout and gets a new `EPIC_lightmap_textures` entry (`new_entry`; the extension is added when the scene has none); after the `lights` step, `cyclesmaps.py lights` marks every light of a Cycles scene baked (`mobility` static, `mobility_unreal` kept, `baked_by` cycles): the bake holds the sun and the world, and the viewer must not add the Movable sun of a dynamic exterior on top; `--restore` puts the export back |
| `lightmap_audit.mjs <Project>` | Scores the baked lightmaps per lightmapped node and per atlas: waste (allocated texels no triangle uses), black share, noise, clipping, UV islands, seam texels and DXT blockiness. It rasterises each node's lightmap UVs into its atlas region (`coordinateScaleBias`) and decodes the texels like `viewer\lightmap.js` (UE `GetLightMapColorHQ`, directionality 0.6, no normal needed). The thresholds and definitions are in `THRESHOLDS` at the top of the file. Also run by `tm-step.ps1` (steps `bakereport`, `testbake`) |
| `veg_volume.py plan\|stamp <Project>` + `veg_vertex.mjs <three> <work>` | Step `vegvolume` (Docs/PLAN_BLENDER_BAKE.md X2): the job from intake.json, whether Blender must bake again or only the occlusion must go back into scene.glb; `veg_vertex.mjs` adds / replaces `_WS_VEGAO` (VEC2 UNSIGNED_BYTE normalized, stride 4) per plant primitive, refusing a scene.glb whose vertex counts differ from the bake's |
| `blender_probes.py plan\|stamp <Project>` | Step `blenderprobes` (Docs/PLAN_BLENDER_BAKE.md L5): the job from intake.json, whether `probes_blender.json` is stale |
| `score_regions.mjs <regions.json> <out> label=shot.png ...` | Region scores against a reference render (section 9, "Region scores"): whole frame, named regions, crops; `.json`, `.md` table, 2x crop sheet, side by side; `--ratio a/b` |
| `view_shots.mjs <project> <views\|regions.json> <out> --variants "tag=params;..."` | Headless viewer shots from reference cameras for `score_regions.mjs`: one page load per variant, a shot per view, load time, MB downloaded, the probe list, GPU timer medians (`--frames`), `--serve` another checkout's viewer for a before / after |
| `rooms_export.mjs <Project>` + `rooms_plan.mjs` | Step `rooms`: the floor sampled from `collision.glb` (`sampleFloor`, `sightFn`), the scene's objects from the glTF JSON (`objectsOf`), the check picture; `rooms_plan.mjs` is the pure half (segmentation, standing point, names, overrides, the grid), tested in `tests\rooms.test.mjs` |
| `test_walk.mjs <Project> [collision\|collision_raw] [x,y,z]` | Headless walker test: settle, 16 directions x 8 s, wall-crossing check, teleport |
| `compare_collision.mjs` | Gap between `collision.glb` and the unsimplified `collision_raw.glb` |
| `package.json` | Same three / three-mesh-bvh versions as the CDN, plus glTF-Transform, meshoptimizer, sharp (tests and compression only) |

### Unreal side

- `webship\collision_export.py`, `gltf_scene.py`, `probes_export.py`, `lights_export.py`: the export logic.
- `Tools\editor\ws_collision.py`, `ws_gltf.py`, `ws_probes.py`, `ws_lights.py`: headless runners. Each writes a report
  in `<Project>\WebShip\reports\`.
- The bake audit (before the bake) and the test bake: `webship\bake_rules.py`, `bake_rules_scene.py`, `bake_budget.py`,
  `bake_log.py`, `testbake.py`; runners `Tools\editor\tm_audit.py`, `tm_testbake.py`. Plan: [PLAN_BAKE_AUDIT.md](PLAN_BAKE_AUDIT.md).
- Light layers: `webship\light_layers.py` (groups, light states, `layers.json`, lighting scenarios `scenario_state`),
  `webship\map_copy.py` (the map copy, shared with the test bake), `webship\lighting_presets.py` (`preset_settings`,
  `apply_settings`: a preset's light on the copy without intake.json); runner `Tools\editor\tm_layers.py` (env
  `WEBSHIP_LAYER`, `WEBSHIP_SCENARIO`); `Tools\editor\ws_lights.py` takes `WEBSHIP_THREE_OUT` for a scenario's lights.

## 7. Data contract

**Coordinates:** glTF frame = UE `(X, Z, Y) / 100` (metres, +Y up). All JSON files and the URL `pos`/`dir` use it.

**`collision.glb`:** two meshes on one vertex buffer.
- `solid` = everything the visitor collides with.
- `walkable` = triangles facing up within 45° (includes roof tops and furniture tops; `standProblem` filters them).

**`tour.json`** (`ws_tour.py`, optional, copied to the site): `{"stops": [...], "frame": "gltf-metres"}`. One stop per `CameraActor` (Twinmotion cameras keep their names, `"source": "camera"`; plus each Twinmotion image of the `.tm` that has no CameraActor of that name, from its pose track in the UE frame (cm, quaternion) through the same `to_gltf`, `"source": "tm"`, same scene check; a label starting with `_` is skipped), the PlayerStart first as `"Start"`: `name`, `position` (the EYE, metres), `direction` (unit forward vector), `fov` (horizontal degrees, informational: the viewer keeps its own), `order` (position in the list). Order = the label's trailing number (`Camera 2` before `Camera 10`), then labels without one. Same conversion as every export (`collision_export.to_gltf`). Fewer than two stops: no tour. A camera with no scene within 30 m, or no floor under its eye, is not a stop: it is listed under `skipped` (name, reason) and logged as `WEBSHIP_TOUR skipped:`.

**`rooms.json`** (`rooms_export.mjs`, step `rooms`, optional, copied to the site): `{"version": 1, "frame": "gltf-metres",
"rooms": [...], "grid": {...}, "stats": {...}}`. A room: `id` (a slug of its name: `kitchen`, `bedroom-2`), `name`,
`kind` (`living`, `kitchen`, `dining`, `bedroom`, `bathroom`, `office`, `classroom`, `laundry`, `hall`, `terrace`,
`garden`, `outside`, `room`), `area_m2`, `stand` (the FEET, metres: a point `physics.teleportTarget` accepts),
`direction` (unit, horizontal: the facing on arrival), `floor_y` ([lowest, highest] floor of the room), `bounds`
(`min` / `max`, x and z), `open` (true: most of it under the sky), `why` (the words that named it), `auto_name` (when
the owner renamed it), `manual` (a room the owner added). The list is in the viewer's order: living spaces first,
outdoors last (an override's `order` first). `grid`: `origin` ([x, z] of cell (0, 0)'s corner), `cell` (m), `w`, `h`,
`layers` (one per floor depth, bottom up; each run-length coded `[value, run, value, run, ...]` over the `w x h` cells
row by row, value = room index + 1, 0 = none): the viewer's lookup for the name over the teleport arc.

**`<Project>\WebShip\rooms.json`** (the owner's, optional; read by the `rooms` step, not published): corrections applied
after the automatic names, `{"rooms": [ ... ]}`, each entry picking a room by `"id"` (as the last export named it) or
by `"at": [x, y, z]` (glTF metres, any point in the room: survives a re-segmentation), then any of `"name"`, `"stand"`
([x, y, z], the feet), `"direction"`, `"order"` (a number: lower first), `"hide": true`. An `"at"` in no room, with a
`"name"`, adds a room there (standing at `"at"`). Example: `{"rooms": [{"id": "balcony", "name": "Loggia"},
{"at": [-5.2, 0, 1.1], "name": "Master bedroom"}, {"id": "room-1", "hide": true}]}`. The step's log lists what each
entry did (or that it matched nothing).

**`credits.json`** (`webship\credits.py`, written by `tm_intake` from the `.udatasmith` into `<Project>\WebShip\`, optional; `export-all.ps1` copies it next to `tour.json`, the site step into `scene\`): `{"credits": [{"name", "author", "licence" (CC BY, CC BY-SA...; an unknown slug as is), "slug", "url"?, "count"}]}`, one entry per author + model name (case-insensitive; `count` = placed copies), every licence listed. No Sketchfab props: no file, no Credits tab (the 404 is silent).

**`lights.json` `"sky"`** (`webship\lights_export.py`, the `lights` step): `{"hdri": "sky.hdr", "source": <the .hdr's
name>, "intensity", "rotation_deg"?, "sun_uv"?: [u, v from the top], "backdrop"?}`. `"rotation_deg"` is the UE dome's
`Rotation` (`hdri.py`; the sky moved to a larger UE yaw); the viewer turns the background by `90 - rotation_deg` degrees
about +Y when the sky has no `sun_uv` (a sun-free Blender world: the sun is a lamp), else to the sun. A Blender world's
Mapping Z turn reaches it as turn + 90 (`usd_intake.dome_rotation`: Blender's equirect starts its azimuth at +X, UE's at
-Y; X3, `Docs/PLAN_BLENDER_BAKE.md`): an export made before 2026-12-14 carries the bare turn and shows a Blender sky a
quarter turn off until its `lighting` and `lights` steps run again. `"backdrop"`, present when the UE dome is
ground-projected (its material has `GroundZ` / `ProjectionCenter`, `webship\backdrop.py viewer_backdrop`):
`{"projection_center": [x, y, z], "ground_y", "height", "radius", "photo_ground"}`, metres in the coordinates above (the
same `(X, Z, Y) / 100` as every light's position): P = the projection centre (the visitors' eye height above the ground
at the building's centre), `ground_y` the ground plane, `height` = P's height above it, `radius` the UE dome's (1-5 km;
the viewer keeps it under 0.9 x its far plane), `photo_ground` false for a sky-only image whose ground UE synthesises
(desaturated, warmed, blurred: the viewer then shows the plain background unless `?backdrop=1`). The viewer puts
`GroundedSkybox(sky.hdr, height, radius)` at P, turned with `backgroundRotation` and dimmed with `backgroundIntensity`
(the sky key), drawn first with no depth so every mesh draws over it; it takes the background's place (the clear colour
behind it), is hidden for the auto exposure measure and the collision view, and is seen by the reflection probes. A
lighting scenario's `lights.json` brings its own (`root + data.sky.hdri`, rebuilt on the switch).

**`effects.json`** (`webship\effects.py`, Twinmotion intake step `effects`, optional, copied to the site): `{"frame": "gltf-metres", "effects": [...], "audio": [...]}`. Per effect: `type` (a `Templates\Particles\catalog.json` type: `fire`, `candle`, `smoke`, `steam`, `fountain`, `water_jet`, `waterfall`, `fog`, `dust`, `leaves`, `rain`, `snow`, `confetti`), `name`, `position` (metres, the anchor; a flame card: its base centre), `rotation_yaw` (degrees about +Y, right-handed: UE's yaw negated, so the anchor's forward, UE's actor X, is glTF `(cos, 0, -sin)`), `scale` (largest axis), `params` = the catalog defaults of the type (`size_m`, `rate`, `speed`, `colour` linear, `light` `{colour, intensity_cd, flicker}` or null, `sprite`), `niagara_present`. The viewer drops entries with an unknown type or a bad position and fills missing params from its own copy of the catalog defaults (`particles.js` `TYPES`, kept equal by `tests\particles.test.mjs`). `audio` (`name`, `position`, `asset`, `sound`, `file` = `audio/<id>.wav` relative to `WebShip\` or null, `volume` 0..1 (1), `radius_m` (15), `loop` (true), `source`) is what the `audio` step encodes and `audio.js` plays: see "Ambient sounds" below. An old file with only `{name, position, asset}` simply has no sound.

**`collision.json`:** `start` (point and facing, from the PlayerStart), `bounds_gltf`, `play_box_cm`, and the export
statistics (triangles before / after, `left_out`, `tolerance_cm`, `seconds`).

**`scene_c.glb` / `scene.glb`:**
- glTF node names = **UE actor labels**.
- Baked material instances are named `<MaterialInstance>_<Mesh>` (one per mesh); variant matching uses the prefix.
- Lightmaps: root `extensions.EPIC_lightmap_textures.lightmaps[]` + a per-node reference; TEXCOORD_1 = lightmap UVs.
  One entry per lightmapped component (UE's exporter): `name` (the component's object name), `texture`,
  `lightmapScale` / `lightmapAdd` (coefficient 0), `coordinateScaleBias`, and WebShip's own optional
  **`lightmapScale1` / `lightmapAdd1`** (coefficient 1, the directional SH, 4-vectors; w = 0 / 0.282095). The export
  adds them after UE's exporter (`gltf_scene.add_directional_lightmaps`, through the `WebShipEditor` C++ module);
  an entry is only given them when its component is confirmed (node name, entry name, texture, coefficient 0 and
  the atlas rectangle all equal). `compress.mjs` carries them through (`epic_lightmaps.mjs`). Absent = constant
  directionality 0.6. The scene report says "N of M entries carry coefficient 1".

**Light layers** (`tm-step.ps1 -Step bakelayers`, optional; no `scene_c/layers.json` = no switches):
- Groups: intake.json `"lights": {"groups": {"Kitchen": ["Spot_Kitchen*", "Pendant_*"], ...}}`, fnmatch patterns
  (case-insensitive) on the lamps' actor labels, the first group a lamp matches wins; lamps in no group stay in the base.
  Without it: one group per Twinmotion lamp (point / spot / rect light not named `WS_*`) up to 8, else one per label
  prefix (trailing digits, `_N`, ` (N)` stripped).
- `scene_c/layers.json`: `{"version": 1, "map", "base": "layers/base.json", "groups": [{"name", "id", "lamps": [labels],
  "shade_materials": [material names], "layer": "layers/<id>.json" | null}], "merged": [{"id": "_merged_<K>", "k": K,
  "groups": [names], "layer"}]}`. A merged layer (groups K..n baked together) exists for K = 4 and 8 when there are
  more groups.
- `scene_c/layers/<id>.json`: `{"id", "textures": ["<id>/lm_0.ktx2", ...], "nodes": {"<key>": {"t", "uv", "s", "a", "sb",
  "s1"?, "a1"?, "peak"}}}`: texture index, lightmap UV channel, `lightmapScale`, `lightmapAdd`, `coordinateScaleBias`,
  coefficient 1's scale / add when the export has them, and an upper bound of the decoded luminance (from s / a: 0 =
  black on that node). Textures: UE's HQ encoding, as the scene's lightmaps.
- Node key = the glTF node name, `#k` added for the k-th repeat of a name (node order). `compress.mjs` writes it on each
  lightmapped node as `extras.wsKey`, and on an instanced node the copies' keys in instance order as
  `extras.wsInstanceOf`, so the keys survive instancing. A scene compressed before this has no keys: the viewer shows no
  switches and says to recompress (matching by name order would give repeated names another node's entry). An
  instanced mesh with more copies than the GPU's texture size has rows stays as baked.
- The raw layer exports stay in `WebShip\three\layers\<id>\scene.glb` (not published); `layers\layers.json` there is
  the groups as `light_layers.py` wrote them.
- Lighting scenarios (opt-in): intake.json `"lighting": {"scenarios": ["golden_hour", "night"]}` (ids of
  `lighting_presets.PRESETS`; not a list, or an unknown id, fails the base run before any bake; the preset the real map is lit with,
  `"lighting" "preset"`, is dropped: it is the real base). `layers\layers.json` then carries `"base_label"` (the real
  bake's preset label, else "Day"), `"base_exposure"` (its preset's `hdri_exposure`, else intake `"hdri_exposure"`, else
  2.0, `lighting.setup`'s default) and `"scenarios": [{"id", "label", "layer_id": "scenario_<id>", "exposure"}]`; `scene_c/layers.json` carries
  `"base_label"`, `"base_exposure"` and `"scenarios": [{"id", "label", "layer": "layers/scenario_<id>.json", "lights":
  "layers/scenario_<id>/lights.json" | null, "sky": "layers/scenario_<id>/sky.hdr" | null, "exposure": EV | null}]`
  (paths relative to scene_c, only the scenarios extracted). A scenario's `lights.json` is `lights_export.py`'s format for that bake (its sun, sky
  intensity, `sky.hdri` relative to its own folder); every light carries `"affects_world"` (a night preset turns the
  sun off that way and keeps its intensity). No `scenarios` key = no Scenes page. The scenario's light-state step runs
  with `-nullrhi` like the other layer steps (it imports an HDRI cube and compiles the dome material); if it fails there,
  drop `-nullrhi` for that step only (`Invoke-Layer`'s step 1 when `$Scenario` is set).

**`vegetation.json`** (`Tools/blender/webship_export/veg_volume.py`, optional; no file = the plants as before X2): `version` 1,
`frame` (glTF, metres), `units` (the lightmaps': Blender's DIFFUSE bake x `gain` = per_watt; the viewer x pi), `volume`
{`file` (`vegetation/volume.bin`), `format` "rgba8", `size` [W, H, D], `scale`, `cascades` [{`origin`, `cell`, `dims` [nx, ny,
nz], `slice`}] (fine first when there is one; probe (i, j, k) at origin + (i, j, k) x cell, i along x, j up, k along z; texel
(x = i, y = k, z = slice + j) of slab 0 = (sqrt(rgb / scale), sun visibility V), slice + ny + j of slab 1 = (d / 2 + 1 / 2, 1)),
`bytes`}, `sun` {`to_sun` (glTF), `rgb` (the unoccluded sun on a facing surface, same units)}, `materials` {stem:
{`translucency`, `ao_mean` [front, back], `blender`}}, `vertex` ({`attribute` "_WS_VEGAO", `primitives`, `vertices`,
`samples`, `mean`} or null), `stats`, `bake`. The viewer reads `E(n) = rgb (1 + d . n) + sun V max(0, n . s)` per pixel.

**`scene_c/impostors.json`** (`impostor_bake.mjs`, optional; no file = no impostors): foliage species -> their two KTX2 atlases,
frame size, the geometry -> plant matrix, the glTF meshes / nodes they replace and a suggested switch distance. The full
contract and the frame conventions: [VEGETATION.md](VEGETATION.md), "Plan item 7, export half".

**`variants.json`** (same file as the APK, `<Project>\WebShip\variants.json`):

```json
{
  "map": "/Game/ArchVizInteriorVol3/Maps/Interior",
  "grabbable": ["SM_Cup", "SM_Orange*", "SM_Vase_4"],
  "groups": [
    { "name": "Floor",
      "targets": ["/Game/ArchVizInteriorVol3/Materials/M_Floor.M_Floor"],
      "options": [ { "name": "Oak", "material": null },
                   { "name": "Marble", "material": "/Game/.../M_Marble.M_Marble" } ] }
  ]
}
```

- Material paths are UE object paths; the viewer uses their base name (`M_Floor`). `"material": null` = the
  original material. `"default": n` (optional, an option index) = the option shown when the scene opens.
- **Editing from the editor selection:** `webship\variants_edit.py`, menu **WebShip ▸ Grab and variants** and the
  panel's first card. **Make grabbable** adds the static mesh name (for the APK). It also adds the sanitized actor
  label when that name wouldn't match in three.js. **Add variant group** works like this:
  - the target = the selected object's material that is also selected in the Content Browser, or its only material;
  - the other selected materials become options;
  - it warns when an option is used nowhere in the map (missing from the glTF).

  Tests: `Tests\test_variants_edit.py` (no Unreal).
- **Grabbable patterns** are `*` / `?` wildcards matched (case-insensitive) on glTF node names. A trailing copy
  number is ignored, so `SM_Vase_4` matches `SM_Vase_4` and `SM_Vase_4_2`.
- **Variant targets** are the materials the meshes actually use (not their parent material; see HANDOFF M3).
- **The material library** (an option no mesh wears). UE's glTF exporter writes only the materials meshes wear. For the
  export only, `gltf_scene.py` `material_library` puts every option material of `variants.json` that no static mesh of
  the map wears on a **swatch**: an engine plane 1 cm wide at the origin, named `WS_MatLib_<n>`, no shadow, no collision,
  destroyed right after the export (the map is never saved with it; `scene.json` / the report list them). The viewer's
  `material_library.js` takes their materials and removes the swatches right after the scene file loads, before the
  lightmaps, probes, mirrors, shadows and the LOD cull see anything; `variants.js` resolves an option among the scene's
  materials, then the library's. `collision.glb` is exported from the map, where swatches never are. `compress.mjs`
  keeps them out of the instancing, the merge and the cull, and encodes their textures like pinned hero materials
  (`uastc_materials`): a 1 cm swatch would otherwise size them as a tiny prop's. An option still shows **"(n/a)"** when
  its material does not exist in the project (the report's "not loaded"). Adding an option needs the scene exported
  again (gltf + compress); a variants.json edit that only renames does not.
- **From a Blender scene.** The add-on's **Variants** section (Tools/blender/README.md) is exported in the sidecar
  (`variants`: groups by Blender material name, grabbable patterns, the option materials' swatches) and the USD intake
  (`usd_intake.apply_variants`) writes it into `variants.json`, merged by `variants_edit.merge_groups` (an existing group
  of the same name or target is extended, never replaced): the targets are every instance the import made for the
  target (`MI_<name>`, `MI_<name>_<n>_TwoSided`, a per-mesh bake's atlas instances), an option is the instance its
  swatch wore (the Blender swatch is deleted at the intake). An Unreal scene brought into Blender by
  `Tools/blender/from_webship.py` keeps its groups and grabbables there (from its `variants.json`), so they come back
  through the Blender route and can be edited in Blender.

## 8. How the features work

**Material features from Twinmotion.** `materials.py` converts a Twinmotion material to one of the WebShip masters;
`materials_features.py` decides which glTF feature it can carry (the exporter reads clearcoat only from the Clear Coat
shading model, sheen only from Cloth, `ior` only from an index-of-refraction translucent material). A Material Instance
cannot change its parent's shading model, so there are separate masters: `M_WS_ClearCoat` (Twinmotion `UseClearCoat` on,
`ClearCoatAmount`, `ClearCoatRoughness`; car paint always) and `M_WS_Cloth` (`M_TMStdFabric` with `FuzzynessAmount` > 0,
sheen colour from `TintColor`); the glass master writes `ior` from `IndexOfRefraction`. Everything else converts as before.
The exporter writes `KHR_materials_transmission` only for a Thin Translucent shading model with its export option on
(off by default), so glass reaches the viewer as an alpha-blend material, drawn as clear glass (`lightmap.js`); a
headset also replaces any transmission material by that look (`?glass=real` keeps it).

**Glass tint presets.** `Plugins\WebShip\Templates\Glass\presets.json` lists `clear`, `light_grey`, `bronze`,
`blue_green`, `dark`: `tint` and `attenuationColor` (sRGB hex), `opacity` (0-1), `attenuationDistance` (m), `roughness`.
`clear` has no fields: it puts the material's own look back. The viewer carries the same list (`DEFAULT_PRESETS` in
`glass.js`, a test keeps the two equal); a project that wants its own list puts a copy at `<project>\WebShip\three\glass_presets.json`
(served as `scene/glass_presets.json`) and that file wins. **What counts as glass:** a material with
`KHR_materials_transmission` (desktop, real mode), or one the viewer drew as clear glass (`userData.wsGlass`: UE's
translucent glass, marked by the export's `extras.webship_glass` or recognised by `lightmap.js` as a see-through
low-roughness material), or any glTF material with `extras.webship_glass` or `extras.wsGlass`. The export marks every
`M_WS_Glass` instance; for an older export it is the heuristic recognition that decides; the
**Glass** tab appears only when the scene has such a material (always under `?debug=1`). With transmission the preset sets
colour, attenuation colour and distance, roughness (and a 2 cm thickness when the material has none). Without it (the
clear look, always on a headset) only colour + opacity apply: the colour is the tint x opacity because the clear look blends
premultiplied. The preset is applied to the scene's glass and to every glass material made afterwards, so a variant or
lighting scenario switch keeps it. It applies to **all** glass at once (no per-material-group choice yet).

**Screen-space reflections (desktop WebGL, `ssr.js`, `?ssr=0|1`, `?ssrq=half|full`).** The probes stay the base of
every reflection (box-projected, specular-occluded, as above); SSR replaces them where the screen shows what the
reflection would see. The probe reflection is 40-55 % of Serre's floor as shown and UE's capture shows none
([VEGETATION.md](VEGETATION.md) "Floor brightness"), so reflections are a large part of the look; a probe is one point
of view per room, though, and it cannot know that a step sits under a deck or that a steel counter faces a wooden
wall. Owner decision 2026-12-12: SSR on the desktop, probes on the Quest.

- *Forward, in the material.* The march runs inside each lit material's fragment shader, at the line where the
  specular-occlusion chunk adds the probe's radiance (`lightmap_decode.js` `SPEC_OCC_GLSL`). There the shader has its
  own shading normal (normal map included), roughness and the world position, and three's `RE_IndirectSpecular` then
  applies the BRDF (F0, metalness, Fresnel, multi-scattering) to whatever is in `radiance`: the probe's specular-occluded
  radiance becomes `mix(probe, ssr, confidence)`. A lightmapped material's baked diffuse is untouched, so nothing is
  counted twice, and there is no G-buffer or MRT (every material would have had to write it). With `?ssr=0` the materials
  compile to exactly the text they did before (a test holds the SSR text = the plain text + the march).
- *The previous frame.* The march reads a **history**: last frame's lit colour (linear HDR, rgb) and linear depth
  (alpha, metres), one RGBA16F texture with mipmaps (one sampler: the light layers' texture-unit budget reserves it).
  The ray starts at the fragment's world position and is walked in the history camera's screen space (cut at its near
  plane and the screen edge, depth interpolated as 1/w): one step per 6 pixels of the ray on screen, 12 to 64 steps
  (`half`: 8 to 32), then 6 bisection steps (`half` 5), so a moving camera needs no motion vectors: a static scene
  reprojects exactly, a moving object lags one frame. A step hits when the ray's depth over the step brackets the
  scene's front within a thickness of 4 cm + 1 % of the depth (a pole does not smear a streak behind it). The first step
  starts at a per-pixel fraction of a step (interleaved gradient noise of the pixel: stable, so no temporal noise without
  TAA): with even steps from 0 for every pixel, whole bands of neighbouring rays sampled the same depths and found the
  same blade or edge, the blocky bands and rectangular smears of the first glass-wall shot. The rough blur comes from the
  history's mips (trilinear) along the reflection cone (roughness^2 wide), plus a foreshortening term
  (`log2(1 / N.V) - 1.5` mips) so a glass wall seen at grazing blurs instead of aliasing.
- *Confidence.* The product of: a hit at all; how well the bisection pinned it (the ray's remaining depth gap at the hit,
  0.25 -> 1 thickness); a depth edge or blade around the hit (the second difference of 1 / depth over +-2 history pixels,
  relative: 0 on any plane however slanted, so floors and counters keep their reflection while hits on leaves, grass
  and silhouettes fade, 0.03 -> 0.25); a hit only 2 -> 10 pixels from where the ray left the surface (a frame bar beside
  a pane); roughness (full below 0.3, gone at 0.6: above it the march is skipped and
  the probe is alone; a deck at 0.55 gets 7 %); the screen edge (the last 8 %); rays turning toward the camera (view z
  0.15 -> 0.6: what they would hit is behind the history's view); the march's far end (18 -> 30 m). Foliage never marches
  (cards, the most fragments of a plant scene, roughness 0.37+). Planar mirrors (`mirrors.js`) are their own material
  and keep their live reflection.
- *Pipeline (`createSSR`, desktop only).* The scene is drawn into an offscreen target (half float, 4x MSAA, depth
  texture) instead of the canvas, then one quad pass writes the history (full or half size) and one copies the target to
  the canvas. The target is flagged as one of three's XR targets (`isXRRenderTarget`, the only kind of target three tone
  maps into; r186 `WebGLPrograms`, guarded by a test), so it holds what the canvas would (ACES + sRGB) and the MSAA
  resolve averages display values exactly as the canvas's did. Resolved in linear HDR, a palm frond against the bright
  sky lost its anti-aliasing (the sky's HDR samples win every edge pixel: measured, 20 % of the start view's pixels
  moved). The history pass undoes the sRGB curve, the ACES fit (per channel the positive root of a quadratic) and the
  exposure; past the curve's white (about 6 stops over middle grey) it is clipped, which only dims the reflection of a
  light. The uniform that turns the march on is 1 only during that one render: probe captures, the auto exposure, the
  mirrors' own renders and every WebXR frame see 0 (and skip it). Photo mode marches too (desktop: the same pose as the
  history; not the VR still).
- *Cost (RTX 5090, headless Chrome, ANGLE D3D11; GPU = timer query around the frame, median of 300 frames; two runs).*
  See the table below. `?ssrq=half` halves the history and takes at most 32 steps.
- *Quest.* Off by default on the Quest tier (`?tier=quest`, a headset UA): no offscreen target, the canvas as before,
  the materials compiled without the march. `?ssr=1` would build it, but a WebXR frame never marches (stereo would need
  a history per eye); the probes are the reflections there.

| Serre view, size | before (`ssr=0&glass=old`) | glass only (`ssr=0`) | SSR full (default) | SSR half (`ssrq=half`) |
|---|---|---|---|---|
| start, 1280x720 | GPU 1.99 / 2.01 ms, CPU 2.8 / 2.7, 452 draws | 2.86 / 2.21, CPU 4.0 / 3.1, 478 | 2.64 / 2.41, CPU 3.6 / 3.3 | 2.79 / 2.38, CPU 3.8 / 3.3 |
| start, 1920x1080 | 2.60 / 1.92, CPU 3.7 / 2.6 | 2.23 / 2.13, CPU 3.1 / 3.0 | 2.47 / 2.53, CPU 3.3 / 3.3 | 2.38 / 2.46, CPU 3.1 / 3.3 |
| glass wall, 1280x720 | 0.88 / 0.86, CPU 1.3 / 1.4, 244 | 0.99 / 0.92, CPU 1.6 / 1.5, 247 | 1.06 / 1.02, CPU 1.5 / 1.4 | 1.02 / 1.03, CPU 1.5 / 1.5 |
| glass wall, 1920x1080 | 1.00 / 0.86, CPU 1.4 / 1.2 | 1.03 / 0.99, CPU 1.5 / 1.4 | 1.26 / 1.17, CPU 1.6 / 1.4 | 1.14 / 1.13, CPU 1.4 / 1.4 |
| deck kitchen, 1280x720 | 2.33 / 2.17, CPU 3.3 / 3.0, 521 | 2.39 / 2.33, CPU 3.4 / 3.3, 525 | 2.55 / 2.47, CPU 3.5 / 3.5 | 2.62 / 2.45, CPU 3.6 / 3.4 |
| deck kitchen, 1920x1080 | 2.26 / 2.13, CPU 3.2 / 3.0 | 2.45 / 2.38, CPU 3.5 / 3.4 | 2.49 / 2.46, CPU 3.4 / 3.2 | 2.50 / 2.41, CPU 3.4 / 3.2 |

After the artefact fixes (adaptive steps up to 64, the per-pixel start, the softer confidence), one run, GPU median ms
(p95), before (`ssr=0&glass=old`) -> now: start 1.95 (2.26) -> 2.46 (2.89) at 720p, 1.88 (2.46) -> 2.56 (3.47) at 1080p;
glass wall 0.85 -> 1.07 / 0.94 -> 1.28; deck kitchen 2.35 -> 2.48 / 2.30 -> 2.54; palm 0.80 -> 1.13 / 0.78 -> 1.23. CPU
+0.1-0.7 ms (start: 2.6 -> 3.3). Shots of this state in `shots\20261212-ssr\fixed\<view>\` (pixels changed against
`before`: start 17.4 %, glass wall 15.7 %, deck kitchen 10.2 %, palm 5.1 %) and a 2x crop of the glass wall's left pane,
before / first SSR / fixed, in `shots\20261212-ssr\glasswall_crop_2x.png`.

Run 1 / run 2 medians (GPU = timer query around one frame's render calls, CPU = the JS time of the same calls, vsync
off, `adapt=0`). On this GPU the frame is not fill-bound (1080p costs what 720p does), so read it as: SSR adds about
0.1-0.4 ms of GPU, the glass about 0.05-0.2 ms (26 more draws on the start view), and run-to-run noise is up to 0.7 ms
(start view, before: 2.60 then 1.92). `half` saves nothing measurable here; it is kept for weaker desktop GPUs, where
the march's texture reads matter, and not measured on one. Shots (`shots.mjs --stops 0`, exposure 7.1295, wind=0, fx=0):
`<Serre>\WebShip\three\shots\20261212-ssr\{before,after}\{start,glasswall,deck,palm}\00_start.png`; pixels changed
by more than 8 levels, before -> after: start 18.0 %, glass wall 23.8 %, deck kitchen 18.7 %, palm 7.0 % (Vol3 interior
start view: 0.7 %, little smooth surface in view). Views: glass wall `pos=145.4,80.9,244.9&dir=0.5,0.02,0.86` (along the
east wall), deck kitchen `pos=118.5,81.5,241.0&dir=0.55,-0.35,0.76` (the treehouse deck's steel counters), palm as in
VEGETATION.md.

**Transparency (glass and blended materials, `transparency.js`; desktop and Quest; `?glass=old` = before).** Audited
on Serre_GRP01 (143 glass meshes: the greenhouse film `plastic_serre6`, bottles, wine glasses, a pond):
- *Both sides.* The greenhouse film is one single-sided quad per pane, and the west and north walls' quads face out:
  from inside, those walls had no glass at all (no reflection, no dimming) while the east and south walls had. The
  clear-glass look is now double-sided; three draws a double-sided blended material back faces first, then front faces
  (two draws). A mesh whose normals are all parallel cannot show both kinds at once, so it is drawn in one pass
  (`forceSinglePass`, set per mesh just before its draw: one material is shared by flat panes and a bent roof mesh).
  Serre: 113 of 143 glass meshes flat; start view 452 -> 478 draw calls. UE's material is single-sided too, but its
  start view shows the west wall as milky glass, as the viewer does now.
- *The pane's Fresnel.* The clear look blends premultiplied (src ONE, dst 1 - alpha): alpha is how much of the view
  behind is lost. It was 0.08 at every angle while the reflection on top rose to the full probe at grazing, so along a
  glass wall the pane added a mirror's light and still let 92 % through. Now alpha = max(opacity, 2F / (1 + F)), the
  reflectance of a thin pane's two faces, F Schlick at ior 1.5 with the roughness: 0.077 head-on (the old 0.08 still
  wins there), 1 at grazing. With SSR, a glass wall seen along its length now mirrors the room.
- *The glass rule.* Besides see-through + untextured + roughness below 0.3, a material NAMED as glass (glass / glas /
  verre / vitre / window) gets the clear look up to roughness 0.6: Serre's wine glasses (`MI_GlassSide`: opacity 0,
  roughness 0.5) were drawn with three's plain blending at alpha 0, i.e. not at all.
- *Sort.* three sorts blended draws by the NDC z of each bounding-sphere centre; a big pane whose centre is behind the
  camera (a wall beside the visitor) projects with w < 0 and lands at the wrong end. Sorted now far to near by the world
  distance to that centre (renderOrder and groups first, as three). With the constant 0.08 the order hardly showed; with
  the Fresnel alpha it does at grazing.
- *Kept, checked:* depthWrite off on every blended glTF material (GLTFLoader), on the clear look, the particles and the
  contact shadow; the clear look already blends premultiplied (the tint presets scale the colour by the opacity); foliage
  edges are alpha-to-coverage cut-outs (opaque pass, `foliage.js`), not blended, so the sort does not concern them.
- *Cost:* the sort is CPU only (about 150 blended draws on Serre's start view); the Fresnel is a few ALU in the glass
  fragment; the double-sided non-flat glass adds a draw each (26 on Serre's start view). All of it applies on the Quest.
- *The export's glass marker (source of truth).* An export from the current plugin carries `extras.webship_glass` v1
  (plus `doubleSided` and `KHR_materials_ior`) on every material of its glass master (Docs/UE_TO_WEBXR.md section 9).
  **When it is there it is the only rule for that material** (`transparency.js` `glassRule` returns `'marker'`); every
  bullet above is the fallback for a material without it (an older export, a glTF from elsewhere), unchanged.
  `?glassmarker=0` (and `?glass=old`) ignore the marker for a before / after on one export. From the marker:
  - *Sides:* `double_sided` true = two-sided in **one** draw (`forceSinglePass` on the material: the contract says one
    sheet of triangles, so no flatness test and never two passes); false = one-sided (a slab or back-to-back panes keep
    their own back faces). The viewer never adds sides of its own to a marked pane.
  - *Opacity:* the marker's (the film 0.42, clear glass 0.05), no 0.08 cap. UE now draws the same value, and measured
    against UE's renders of the marked export the film does not read too dense: the brightness through the glass,
    relative to the interior in the same frame, is 1.01 in the viewer vs 0.99 in UE looking at the west wall (1.29 with
    the heuristics' 0.08), 1.60 vs 1.55 north-west and up (1.76), 1.43 vs 1.13 north (1.64). The skies differ (the
    viewer's HDRI backdrop vs UE's sky), so the absolute means are not comparable.
  - *Fresnel:* UE's own `lerp(opacity, 1, Fresnel(5, 0) x fresnel)` and nothing added (no `2F / (1 + F)` floor), and UE's
    blend: the pane's light is weighed by that alpha. With the heuristics' unweighted reflection the 0.42 film mirrored
    the (dark) interior over the sky UE shows through it (in_west 1.12 instead of 0.99 above).
  - *Colour, roughness, F0:* black (UE's realtime glass is black, `GlassDiffuse` 0; the marker's `tint` only reaches the
    bake, and the Glass tab's presets treat a marked material as glass), the glTF `roughnessFactor` (not the marker's
    pre-map scalar: Serre's `MI_GlassSide` 0.498, not 1.0), F0 = 0.08 x `specular` at the marker's `ior` (three's
    `specularColor` 2.0 for Twinmotion's specular 1.0 at ior 1.5).
  - *Water:* Serre's pool water uses the glass master, so it carries the marker (opacity 0.3, roughness 1). It is drawn
    as that glass: black at 0.3 with a rough probe reflection and no SSR (roughness above 0.6), which still reads as dark
    water; the heuristics did not treat it as glass at all (roughness 1, not named glass).
  - compress.mjs keeps the marker and `KHR_materials_ior` (glTF-Transform's dedup compares extras: two materials differing
    only in the marker stay apart; merge_static.mjs never merges materials and leaves BLEND ones alone).
  - *Cycles glass (a Blender scene, Docs/PLAN_BLENDER_BAKE.md "W + G").* The Blender export reads, per glass material, how
    Cycles splits the light between what it lets through (T) and what it mirrors (R) as a function of N.V
    (`Tools/blender/webship_export/glass_response.py`, the sidecar's `glass_response`); the `cyclesmaps` step puts it in
    the marker as `extras.webship_glass.cycles` (`cyclesmaps.py glass_by_leaf`, `cycles_lightmaps.mjs injectGlass`, by
    the instance name `MI_<material prim leaf>`). Two models: `fresnel` (a Glass / Refraction BSDF or a Principled with
    transmission: R the exact dielectric Fresnel at the material's IOR, one interface, T = (1 - R) x the tint's
    luminance) and `mix` (a Mix Shader of Transparent / Glossy closures by a Layer Weight Facing / Fresnel, a Fresnel
    node or a constant f: T = t0 (1 - f) + t1 f, R = r0 (1 - f) + r1 f; the "fake glass" idiom). With it the pane is a
    white mirror (metalness 1: its outgoing light is the probe's / SSR's reflection at full strength, on the geometric
    normal: no normal map, and no live sun, whose glints on a mirror read the Pavilion's panes white) weighed by R in the
    fragment; both faces are drawn (a slab pane is crossed twice in Cycles: back faces then front, two passes; a sheet
    such as a pool's surface, marker `double_sided`, one pass, with a polygon offset so what floats on it wins).
    **Desktop tier (`?glasslinear=1`): composited in linear light.** three tone-maps and sRGB-encodes in every material's
    shader, so a blended pane would add its reflection to the view behind in display space (a concave curve: up to a stop
    too bright on the Pavilion's pool). The material takes three's transmission (`transmission` 1, `thickness` 0: the
    transmission pass renders the opaque scene once more into a linear target: on the Pavilion's pool view 1.7 -> 3.4 ms
    on the RTX at 1280 x 720 and 130 -> 266 draw calls; `?glasslinearres=0.5` halves its resolution, about 0.5 ms; glass
    whose meshes hold under `GLASS_LINEAR_MIN_M2`, 2 m2, never takes it; `?glassm2=<m2>` moves that floor, for measuring)
    and writes R x reflection + T x the scene behind before
    the tone curve, alpha 1; three's own transmission term is removed. A glass loaded as a `MeshStandardMaterial` (no
    `KHR_materials_*` extension: Vol3's pendant bells) is made a `MeshPhysicalMaterial` first (`lightmap.js needsPhysical`):
    on a standard material `transmission` does nothing, the view behind read black and the bells were dark smoked glass
    (kitchen lamps -1.5 stops; now +0.24). **Quest tier: the marker's UE look** (below) is
    kept: blended, the response measured worse than it (`?glasscycles=blend` draws it, for measuring). UE's model (the bullets above) dimmed what is behind by the opacity and gave back an F0
    0.04 reflection weighed by that alpha: a pane removed light. Not drawn this way: a rough glass (`roughness` over
    0.3) or one frosted by a bump / normal map (`scatter`: the Classroom's `frostedGlass`), since a blend cannot blur
    the view behind; a coloured tint is reduced to its luminance (the blend cannot tint per channel and add the
    reflection); there is no refraction offset (the pool's IOR 1.1 shifts its bed by a few centimetres). `?glasscycles=0`
    draws the marker's UE look. A scene without the entry (Twinmotion, an older Blender export) is drawn exactly as
    before (Serre_GRP01's start view pixel-identical on both tiers).
  Checked on six views (start, inside toward the west, north and north-west walls, the glass-wall grazing view,
  outside): Serre's live export (no marker) renders pixel-identical to the viewer before the marker, and the marked
  export with `?glassmarker=0` within 1 level of 255. Start view draw calls 449 -> 434 with the marker (the film's
  single pass).

**Photo mode (K, or the menu's Photo tab).** One still of the current view: rendered into an offscreen half-float target
(4x MSAA where the browser allows), with the live scene, pose, field of view and exposure; the pixels are read back and tone
mapped on the CPU with the ACES curve and the live exposure + sRGB (a render target skips three's own tone mapping), so the
PNG matches the screen. The live canvas is not resized and the render target, XR and exposure state are put back. Desktop:
3840 x 2160 (scaled down if the GPU's textures are smaller), saved as `<scene>_<yyyymmdd-hhmmss>.png` through the browser's
download, the share link copied to the clipboard and shown with a QR code. VR: a mono 2048 x 2048 still (80 degrees) from the head
pose; the panel shows "Saved <name>" and the QR code. **A headset browser may block the file download**: the panel
still says what it saved, and the share link / QR works either way (open it on the desktop for a full-size photo). The share
link is the page URL with `pos` (feet, glTF metres), `yaw` and `pitch` (degrees) set, every other parameter (`scene`,
`glass`...) kept, and is read at load. A link longer than 213 bytes does not fit the QR code (the panel says so). With
`?post=` (WebGPU) photo mode is off: it needs the standard renderer.


**Start.** Desktop: the walker is placed on the floor at the start point. VR: on `sessionstart`, the rig is moved so
that the head is above the walker's feet and faces the same way. On `sessionend`, the walker continues from where the
head was.

**Rig.** A `Group` holds the camera and both controllers / hands. The reference space is `local-floor`, so the rig's
origin is the floor under the visitor. Teleport moves the rig so the **head** lands over the target. Snap turn rotates
the rig around the head.

**Teleport arc.** Parabola with speed 7 m/s, step 0.03 s, up to 2 s. Each segment is raycast against `solid`; the hit
must pass `teleportTarget` (walkable triangle + `standProblem`: 3 of 4 floor points within 15 cm around 20 cm, and the
capsule clear). The arc is green when valid, red when not.

**Grab.**
- Pick: the object is re-parented to a holder (the hand, the controller grip, or the camera on desktop), keeping its
  world transform.
- At its first pick, the object **drops its lightmap** and is lit by its probe only, like UE turning it Movable.
  Otherwise its baked shadows would travel with it.
- Drop: the object falls with the hand's velocity (capped at 4 m/s). Each frame, a horizontal ray stops it at walls,
  and a downward ray lands it on `solid`. Below y = -20 m it goes back to its start.

**Directional lightmaps.** UE's HQ lightmap stores, besides the colour (coefficient 0), a luminance SH per texel
(coefficient 1, the bottom half of the texture). The engine (`GetLightMapColorHQ` in `LightmapCommon.ush`) scales the
colour by `Directionality = max(0, dot(SH, (WorldNormal.yzx, 1)))`, with `SH = Lightmap1 * LightMapScale[1] +
LightMapAdd[1]`; the viewer does the same (`viewer/lightmap_decode.js`, both renderer paths) with the shading normal,
after the normal map, so normal maps and bevels respond to the baked light direction (UE's (X, Y, Z) is glTF's
(x, z, y), so `N.yzx` becomes `n.zyx`). Lightmass normalises that SH so that, at the vertex normal, Directionality
times the colour's own scale gives back exactly the baked irradiance. The constant 0.6 (UE's value when the term is
off) is therefore not the same brightness: relative to the directional result at the vertex normal it is 0.71 for
light straight along the normal, about 0.9 for an evenly lit hemisphere, and above 1 for grazing light (1.3 for a low
sun on a floor). Coefficient 1's scale / add are per lightmap (the bake's min / max) and UE's glTF exporter writes
only coefficient 0's (`lightmapScale` / `lightmapAdd`); WebShip's export adds them afterwards through its
`WebShipEditor` C++ module (section 7; without the module built, the export leaves them out). The viewer reads them as
`lightmapScale1` / `lightmapAdd1` on the lightmap entry (w defaults to UE's forced 0 / 0.282095); entries without
them keep the constant; instanced and merged copies carry them per instance / per vertex when every source entry has
them (`compress.mjs`, `merge_static.mjs`). The console says how many entries carry them. `?dirlm=0` forces the constant
everywhere (on a Cycles scene it means `?lmdir=0`: see below).

**Bicubic lightmaps** (`viewer/lightmap_bicubic.js`, Docs/PLAN_BLENDER_BAKE.md L2). The lightmap is sampled with a cubic
B-spline: 4 bilinear taps (Sigg & Hadwiger's fast filter) for each of the two coefficients, 8 fetches instead of 2. Each
tap is decoded on its own (L x UVW) and the taps are weighted afterwards, in linear light: weighting the encoded texels
(sqrt UVW, LogL) blurs in the log domain and darkened sun edges and contact shadows (Classroom: -0.05 stop over the
frame, -0.19 stop on the alphabet strip). Taps are clamped to the lightmap tile (the entry's scale / bias plus the
one-texel padding), so the next placement's tile is never read; inside a tile the B-spline reaches at most 1/48 of a
texel two texels past a chart, and the bake fills each chart's gutter from the chart itself. The taps use the UV's own
derivatives for the mip (`textureGrad`). The lightmap decode chunk is rewritten (`bicubicChunk`), not edited; the WebGPU
path calls `bicubicSampleNode`. Cost measured on an RTX 5090 (WebGL2 / D3D11, a full-screen decode at a Quest 3 eye's
2064 x 2208): 0.016 ms bilinear, 0.061-0.065 ms bicubic (about 4x the decode, not the whole material); on Quest it is 6
more texture fetches and 3 more `exp2` per lightmapped pixel, not measured on the headset yet. `?bicubic=0` turns it off.

**Tiny props (Cycles lightmaps, L2).** Placements under the bake's `tiny_m` (default 10 cm: thumbtacks, chair feet,
paper balls) have no tile: bake.json gives each one colour and an L1 direction, and `cycles_lightmaps.mjs` writes them
into one small atlas, `Lightmap_Cycles_tiny`, a 4 x 4 constant tile each (one UASTC / BC block), with
`coordinateScaleBias` = [0, 0, the tile's centre]: every UV of the mesh reads that one point (mip 0 always). The
direction rides on coefficient 1 (this atlas carries `lightmapScale1` / `lightmapAdd1`; the colour is encoded / SH_DC
instead of / 0.6), so the viewer's own directional decode gives rgb x (1 + d . n); `compress.mjs` keeps coefficient 1 per
instance when it instances such copies, and the lightmap audit reads them as constant entries. Nothing new in the
viewer: they are ordinary lightmapped nodes.

**Cycles lightmaps: MonoSH (Docs/PLAN_BLENDER_BAKE.md C4, 6e item 6; `?lmdir=`, `?shspec=`).** The Cycles bake
(`light_bake.py`, presets Production and Final) bakes the irradiance against the surface normal n0 and against three
normals tilted 45 degrees from it (azimuths 0 / 120 / 240 in the texel's tangent frame; a node group gives the BSDFs the
tilted normal on camera rays only, so the bounce light is the untilted scene's), denoises the four alike, and solves per
texel E(n) = A + B . n (the L1 cosine-convolved form). What is stored is u = the TANGENTIAL part of B / E(n0)
(`WSLM_<n>_dir.exr`); the normal part is dropped on purpose: with it the colour would carry E(n0) / (1 + d . n0), and a
texel read against another normal (bilinear and bicubic taps around a chair tube, mips of a thin frame) lost up to 0.3
stop (measured: chair legs, window frames); without it the level at n0 does not depend on d at all, and only the
second-order response u_n (cos(tilt) - 1) is lost (under 2 % at a 15-degree normal-map tilt). `cycles_lightmaps.mjs`
`encodeDirAtlas` writes it as Unreal's HQ coefficient 1, exactly in Lightmass' layout: colour = E(n0) / SH_DC,
SH.xyz = SH_DC x d (glTF (z, y, x)), per-atlas `lightmapScale1` / `lightmapAdd1` from the 0.1 / 99.9th percentiles,
sRGB-encoded like the rest of the atlas; the viewer's existing decode then gives E(n0) (1 + d . n) (round trip:
`tests/cycles_monosh.test.mjs`). The tiny-prop atlas was already this convention (its fit now also sees the tilted
bakes). Reconstruction, `LM_OPTS.dirMode` (`lightmap_decode.js`): `?lmdir=1` (default) UE's linear term at the shading
normal; `?lmdir=0` at the geometric normal (`nonPerturbedNormal`: the baked value, no normal-map response, the A/B
baseline); `?lmdir=nl` Geomerics / Hazel's non-linear L1, scaled to the linear value at the geometric normal (no
negative lobe; measured equal to linear here, so not the default). **SH specular** (`SH_SPEC`, Cycles scenes only,
`asset.extras.webship_cycles`): the L1 as one directional light, direction n0 + d, irradiance A |d|, through three's
`BRDF_GGX`, weight smoothstep(0.4, 0.7, roughness) of the material's OWN roughness (factor x map, three's
`roughnessFactor`; the lobe keeps the roughness specular AA widened); the probe's radiance is lowered by the same weight
x |d| / (1 + |d|) so the two keep the energy (`?shspec=k,rough0,rough1,share`; `?shspec=0` off; `?shspecaa=1` gates on
the AA-widened roughness as C4 first did). Why the authored one (Fidelity pass, PLAN_BLENDER_BAKE): the Classroom's chair
tubes are polished chrome (authored roughness 0.13), but specular AA widens a thin curved tube to 0.5-1, so the gate took
them for rough; the light n0 + d leans over every texel (right on a flat wall or floor, wrong around a tube), and at a
metal's F0 it lit the whole viewer-facing side: the chair metal's median +0.44 stop over the render, +0.06 without it
(L5: 0.00). Lightmass scenes compile exactly the text
they had (Serre_GRP01: pixel-identical). WebGPU (`?post=`): the same modes in TSL; merged / instanced copies of a Cycles
scene take the constant SH_DC (their exact level at n0) instead of the per-vertex coefficient 1, because those two
attributes take a normal-mapped merged mesh past WebGPU's 8 vertex buffers. Measured on the Classroom (renderCam vs the
Cycles render, desktop; PLAN_BLENDER_BAKE C4): whole SSIM 0.7747 (L5) -> 0.7809, median -0.149 -> -0.094 stop, front wall
-0.262 -> -0.188, floor -0.148 -> -0.086, desk tops -0.208 -> -0.236; GPU per frame +0.01 ms; download +0.9 MB.

**Instanced copies reflect from where they stand (Fidelity pass).** The lit materials' world position `vWsPos` (the
probe's box projection and SSR's ray origin; `lightmap_decode.js` `WS_POS_VERT`, written after three's `worldpos_vertex`)
is `modelMatrix x instanceMatrix x` the vertex on an InstancedMesh (`USE_INSTANCING`), `modelMatrix x` the vertex
otherwise; impostor cards use their own placement (`wsImpPW`). Before, it left `instanceMatrix` out, so every copy that
`compress.mjs` instanced (4+ copies of a mesh: the Classroom's desks and chairs, Serre's fences and posts) projected its
reflection as if it stood at the mesh's origin, while `?raw=1` (no instancing) did it right: the Classroom's desk tops
read 0.11 stop darker compressed than raw. Fixed: compressed desk tops -0.236 -> -0.128 stop (raw -0.109).
Serre_GRP01's start view moves with it (2.6 % of its pixels by more than 8 levels, mean luma 145.3 -> 145.0): its
instanced fence rails and posts, light poles and trunk sections, now reflecting from their own place.

**Lightmap texels are sRGB-encoded.** UE's glTF exporter writes the lightmap atlas with its RGB (both coefficients)
sRGB-encoded and its alpha (LogL) linear; the viewer therefore loads every lightmap and lighting-layer texture as an sRGB
texture (`lightmap_decode.js` `LIGHTMAP_COLOR_SPACE`), so the GPU hands the decode UE's own values. Read as linear, the
lit floor came out 1.2-1.5x UE's and redder (measured against UE renders of the same cameras: Docs/VEGETATION.md,
"Floor brightness: viewer vs UE").

**Probe irradiance.** The meshes without a lightmap (foliage, small props) and grabbed objects once they drop their
lightmap are lit, for their ambient part, by the reflection probes instead of one sun / sky fill measured at the start
point. Each probe's HDR cube (the one the reflections use) gives a 9-coefficient SH (`LightProbeGenerator`). At a
point, the probes are blended with a tent of one box size around each probe on each axis (on the automatic probe grid:
bilinear between the four cells around the point), weighted by 1 / the box's floor area so that a small UE box inside
a big UE sphere wins where both reach. The point is clamped to the box of the probe positions first (outside the grid:
the edge value), and probes hidden from it by `solid` drop out (no light through a wall from the next room) unless
that hides them all. Each such mesh gets its own material copy (`uniform vec3 wsSh[9]`, `shGetIrradianceAt` with the
shading normal), evaluated once at its bounds centre (an instanced mesh: the mean over its instances); a mesh that
moves more than 20 cm is evaluated again (grab). The baked sun's direct light and shadow map are unchanged. Both
renderer paths. Cost: about 50 ms of CPU per 256 px probe at load (the cube's read-back). `?irr=0` keeps the fill.

**Foliage clusters and impostors (`impostors.js`, VEGETATION.md item 7).** Clusters: a qualifying foliage InstancedMesh is
replaced on screen by k-d clusters drawing the source's material (a getter) and copies of its per-instance attributes by
index; the source stays hidden in the scene for everything keyed on it. Impostors: one quad per far placement, facing the
head (in WebXR the XR camera's centre: both eyes see the same quad), sampling three hemi-octahedral frames, lit through a
copy of the plant's own lit material (SH, sun + shadow read at the pixel's point rebuilt from the depth atlas, light
through the leaf, per-plant ambient, colour jitter, canopy normal). The switch is a screen-door cross-fade with one noise
on both sides (complementary pixels, no state); meshes past the band are collapsed in the vertex shader and, once the
frozen shadow map exists, dropped from the cluster lists (rebuilt every 0.5 m of head movement). Impostors cast no shadow.

**Variants.**
- Each group lists its **slots**: every glTF primitive whose source material matches a target.
- Selecting an option gives those slots the option's material, rebuilt with **the slot's own lightmap and probe**, so
  baked lighting stays.
- The menu is a 3D panel of canvas-texture buttons (0.56 m wide, up to 4 buttons per row). It opens 0.6 m in front of
  the head. The same panel is used on desktop (V, then click).

**Tour (`tour.js`).** A jump fades to black in 350 ms, places the visitor, fades back in. Placement: the feet on the floor
under the stop's eye (a ray down, 4 m, through `teleportTarget`: walkable and room to stand), else the eye's height
minus 1.65 m (gravity does the rest); facing the stop's direction. On the desktop the camera takes the whole direction
(pitch included). In VR the rig is only ever turned about the vertical axis (`xr.turnBy`, about the head, by the
shortest angle from the head's heading to the stop's), then `xr.teleportTo` puts the head over the target: the horizon
never tilts. The VR fade is a black quad on the camera (`xr.setFade`) with the comfort vignette closing in with it. Desktop: the
stops are listed in the help box (click = go); in VR a **Tour** tab in the variant menu lists them with Previous /
Next (the menu follows the visitor after a jump). Autoplay (`?tour=auto`) waits the dwell after each *arrival*, loops,
and stops on any key, click or wheel (and when a VR session starts).

**Rooms (`rooms_export.mjs` + `rooms_plan.mjs`, `rooms.js`).** Found once at export, so the headset only reads a small
JSON. *Floor:* a grid over `collision.glb` (10 cm; at most 450 cells along the longest side), a ray down each column
keeping every walkable surface that is not inside a closed solid, with its free height (open sky = none). A surface with
1.9 m over it is standable; the others (under a table or a bed, a wall's foot) belong to the room around them but are
never stood on. *Walls:* two neighbouring cells join unless a horizontal ray between them is blocked both at 2.2 m (85 %
of the free height under a low ceiling) **and** at 1.2 m; blocked only at 2.2 m is a door head when walls hold that line
at both ends (a pendant lamp's ring is not). *Zones:* the joined standable floor; a zone lying 0.2-1.6 m over another
floor (a bed, a table top), an open zone over another floor (a roof), or one no visitor can climb to is no room.
*Rooms:* in each zone, the distance to the walls and door heads (furniture is not an edge) is a watershed field: its
cores (at least 0.55 m from any edge, 0.8 m² or more) seed rooms, every cell goes to the core it reaches first, so a
doorway (under 1.1 m, or any width under a door head) splits two rooms and an L-shaped room stays one. Pieces under 2 m²
or with nowhere to stand go to their neighbour; whole zones under 2 m² (a closet) and strips under 0.8 m wide are
dropped. *Open plans:* a room holding uses of two families (cooking: kitchen, dining; sitting: living; working;
sleeping; washing) 3 m or more apart, 16 m² or more, is split between them (every cell to the use whose objects it
reaches first). *Standing point:* the standable cell farthest from anything that is not standable floor of the room
(then nearest its widest point) that `teleportTarget` accepts. *Facing:* towards what named the room (the kitchen
units, the bed, the sofa), else what the nearest tour stop in the room looks at, else the longest open view (72 rays,
judged over ±10°). *Names:* words of the node, mesh and material names of every object standing in the room (camelCase
split and joined: `blackBoard` -> blackboard), weighted by the object's size (small decor counts little) and counted for
at most two objects per word: oven / hob / fridge / sink with a kitchen -> **Kitchen**; bed -> **Bedroom**; sofa, TV,
armchair -> **Living room**; bath, shower, toilet, WC -> **Bathroom**; desk -> **Office**; a blackboard -> **Classroom**;
a table (not a coffee or bedside one) with two chairs -> **Dining room**; two strong uses in one room share the name
(**Kitchen & dining room**, **Kitchen & living room**). A tour stop named with a room word ("Kitchen view") names its
room. A room under a roof that sees a third of the horizon or more from its standing eye is a **Balcony** (20 m² or less)
or a **Terrace**; one under the sky is a **Terrace** (60 m² or less), a **Garden** (plants, a lawn) or **Outside**; a
narrow empty one (under 1.8 m wide, 15 m²) a **Hallway**; else **Room**. Two of a name are numbered, largest first
(Bedroom 1, Bedroom 2; Room 1 always). *Viewer:* the jump is the tour's (`jumperFor`, a room is a stop whose eye is
1.65 m over its standing point): fade, feet on the floor, level horizon, head over the target in VR; a room jump ends
the tour's stop (its look goes back to the scene's). The menu follows the visitor after a jump.

**Particle effects (`particles.js`).** One system per `effects.json` entry (the water types add a second one: a
splash where the jet lands, mist at the foot of a waterfall), each a single instanced quad batch (one draw call) whose
shader computes every particle from time alone: per instance only a seed, a birth phase, a lifetime, an origin and a
launch velocity, written once at load. Each frame sets uniforms (time, camera, light flicker) and per system a LOD
state; no particle is touched on the CPU. Particles are camera-facing sprites (droplets and rain stretched along their
motion), from one canvas atlas drawn at load (soft disc, smoke puff, streak, flake, leaf, card, flame, droplet); no
depth write, no soft-particle depth fade. Fire and candle are additive and emissive, at a fixed brightness before tone
mapping (scaled by 1 / exposure, so auto exposure does not blow them out or hide them); everything else is alpha
blended and lit by the probe irradiance at the emitter (the SH at an up normal, E / PI x 0.8; scene-wide weather: at
the visitor, once a second; no probe SH: a neutral grey). Water jets and fountains are ballistic arcs landing
`size_m` below the nozzle (fountain: six arcs around the anchor, steeper); a waterfall is a band `size_m` wide along
the anchor's local Z, leaving forward and falling `size_m`. Rain and snow fill a 20 m column around the visitor with
world-anchored positions (the column follows, the rain does not slide with it); they ignore roofs. Fire lights: a
fixed pool of PointLights (4 on the Quest, 8 on the desktop, never more than there are fires, no shadows) moved to the
fires nearest the visitor twice a second, flickering at 8-12 Hz; the count never changes, so no material recompiles.
Budget: per type the catalog's Quest `max_particles` (desktop twice that), shared out of a global cap (4,000 Quest,
12,000 desktop) by distance at load (full within 10 m, then 10 / d of it; over the cap all scale down). LOD: beyond
40 m half the particles (the instances are ordered so any prefix is spread evenly over the cycle), beyond 80 m asleep
(not drawn), with a 2 m hysteresis; scene-wide weather never sleeps. The "Quest" flag is the Quest Browser's user
agent or the native app. WebGLRenderer only (none with `?post=`). `?fx=0` turns them off.
**Ambient sounds (`audio.js`, step `audio`).** The sound anchors of `effects.json` (fountain, forest, crowd...) play in the viewer, positioned in 3D, in the browser (desktop and Quest Browser, in and out of VR) and in the native app. Data: `scene/audio/audio.json` = `{frame, codec, audio: [{name, position, file, volume, radius_m, loop}]}` (`file` relative to `scene/audio/`; written by `audio_export.mjs`, which is the only thing that reads `effects.json`'s `audio`), plus one file per sound. *Codec:* mono **Ogg Opus 80 kbps**: Opus carries its own pre-skip, so `decodeAudioData` gives a gapless loop (AAC/`.m4a` pads both ends and clicks at the loop point), it is small (a 60 s loop is ~600 KB) and Chromium, the Quest Browser and Firefox decode it. Safari decodes Ogg Opus only from 18.4: there `audio.js` checks `canPlayType` and stays silent for that file instead of failing. Without ffmpeg the WAVs ship (big, but universal). *Playing:* one `THREE.AudioListener` on the camera (in WebXR the camera is the head, so it follows it), one `PositionalAudio` per emitter sharing one decoded `AudioBuffer` per file, looping. Distance model **linear**: full volume inside `radius_m / 4`, falling evenly to silence at `radius_m` (the inverse model never reaches zero, so every fountain would stay faintly audible everywhere). *Browser rules:* an `AudioContext` starts suspended; `audio.js` resumes it on the first pointer / key / touch, on the VR session start and on a controller's select / squeeze, whichever comes first (a context the browser already runs is left alone), suspends it when the tab is hidden or muted, and decodes **after** the scene is visible (nearest emitter first), never blocking the first frame. *Mute:* `X`, or the **Sound** tab of the V menu (works with the VR pointer too); remembered in `localStorage['webship.sound']`; `?audio=0` loads nothing. A scene without sounds has no tab and no key. *Native app:* `audio/` is copied like `scene_c` (the manifest's `dirs`), and the page's code is the same; whether the app's host provides Web Audio is not verified here: without it `audio.js` logs `no Web Audio here: sounds off` and carries on silently.

**Light switches (lighting layers, `light_layers.js`).** Lighting is linear, so the scene lit by sun + sky + lamp groups
is the sum of separate bakes: a **base** (sun + sky, every lamp group off, the groups' lamp meshes baking no emissive
light; sun, sky and lamps in no group as the map has them) and one **layer** per group (its lamps alone, every
directional light off, the sky light at intensity 0, the HDRI dome hidden, Lightmass's environment colour black, only
that group's lamp meshes baking emissive light). A shade's emissive thus counts once, in its group's layer. Only a
**Static** lamp is wholly in its layer: a Stationary lamp's layer holds its bounce only, its direct light stays live
(`lights.json`, `lights.js`) and follows the same switch; `tm_layers.py` logs every grouped lamp's mobility and warns for
the non-Static ones. The viewer shows `base + Σ wᵢ · layerᵢ`, wᵢ the switch (0 / 1) or the dimmer
(0 / 50 / 100 %). It is exact, bounce included, because Lightmass is linear in the lights; the sum is in decoded
irradiance (the lightmaps' own units, the same as the single bake), never in the encoded texels: each layer is decoded
with its own scale / add (its own LogL range) and only then added (GLSL `layerGLSL` in `lightmap_decode.js`, TSL
`decodeHQ` in `lightmap_node.js`). All bakes are of one copy of the exported map (`<Map>_Layer`), so the UVs and the
node keys are the scene's; the base replaces the scene's own lightmap on every node it has (a node missing from the
base keeps the real bake and gets no layers). Per material: the base plus up to **K** layers (K = 4 on the Quest, 8 on
the desktop), only those that light the node (`peak`), brightest first, and only as many as the material has texture
units left: the GPU's `MAX_TEXTURE_IMAGE_UNITS` (16 on most, and on the Quest) minus its own maps (plus three's
transmission sampler on a transmissive material), the base lightmap, the probe cube, the shadow maps of the live lights
and of the baked sun, and, on instanced copies, one data texture. The WebGPU path (`?post=`) counts two units per layer
until measured on an adapter. More groups than K:
groups K..n share the last slot through the merged bake and switch together ("Other lights" in the menu); without that
bake they stay off (as in the base) and the console says so. Instanced copies (`compress.mjs` instancing) take every
layer's entry, the base's too, per copy from a float data texture (row = the copy, three texels per layer: sb, scale,
add), read in the fragment shader at the instance index; this assumes the copies of one instanced mesh sit in one atlas
in each layer (they do in the real bake, which `compress.mjs` requires to instance them, and a layer bake is the same
map at the same lightmap sizes); a layer where they don't is left off that mesh with a warning. The menu (V) has a
**Lights** page: per switch a toggle and 0 / 50 / 100 %, then All on / All off; `?lights=` sets the start. Each group's
`shade_materials` (the emissive materials found on its lamps' meshes, best effort) get `emissiveIntensity × w`, and the
live (Stationary / Movable) lights of `lights.json` whose label is a lamp of a group follow its switch. Not following the
switches: the reflection probes (captured once, at the start weights) and the probes' irradiance on the meshes without a
lightmap.

**Lighting scenarios (day / golden hour / night, `setScenario`).** The lamp layers don't depend on the sky (no sun, black
sky in a layer bake), so a scenario is just another base: `bakelayers` bakes the base once more per scenario of
intake.json `"lighting" "scenarios"`, on the same `<Map>_Layer` copy with that preset's HDRI, sun (aimed at the HDRI's
sun, intensity, colour temperature), sky light and exposure (`light_layers.scenario_state`: `lighting_presets.apply_settings`
on the copy, nothing written to intake.json, the dome on its own material `M_WS_HDRISky_<id>`, an already imported HDRI
cube reused; then the base state). Not `lighting.setup`: the lightmap sizes and instancers stay as the copy has them, so
every base shares the layers' layout. Each scenario adds one bake (`scenario_<id>`) plus its `lights.json` + `sky.hdr`
(`ws_lights.py` with `WEBSHIP_THREE_OUT`), no lamp bakes. The menu's **Scenes** page has one button per scenario, the
real bake first; `?scene=` sets the start: the load is the real bake's (its exposure measured on it like every load,
its probes not captured yet), then one switch to the scenario at the end of the load captures the probes once and
scales the exposure by 2^(EV scenario − EV real). A switch
replaces only the base slot: per node the base texture and its scale / add / scale-bias (+ coefficient 1), held in one
object every material made from the node shares (WebGL uniforms and `lightMap`, TSL uniforms and texture nodes), and
for instanced copies the first three texels of each data-texture row; the lamp layers keep their slots and weights, so
nothing is re-made or recompiled. Night is nothing special: a dark base, the lamps make the light. Then, from the
scenario's `lights.json` (the lamps stay the scene's own, its directional lights and sky replace the scene's): the
background HDRI and the fallback environment, the baked sun of the meshes without a lightmap (direction, colour,
intensity; its shadow map re-rendered once; 0 when the scenario has none), the live directional lights; the reflection
probes are captured again into their own render targets (same cost as at load: per probe 6 scene renders at the probe
size + 6 at 32 px + one PMREM, then the probes' SH and every lightmap-less mesh's irradiance), the unlit fill is
measured again and the sky key redone. The exposure is not measured again (that would bring a night to middle grey):
it is multiplied by 2^(EV new − EV old), the two bakes' preset exposure bias (`exposure` / `base_exposure`), as UE's
manual exposure differs between the presets; unknown on either side = unchanged, `?exposure=` pins it, and a switch
made in VR applies its factor when the session ends. Before the probes are captured again, the meshes without a
lightmap drop the old probes' light (their SH zeroed), so the new probes don't see day-lit plants at night. Each
scenario's sky and its filtered environment are decoded once and kept, so switching back neither reloads nor
re-filters them. The console logs the switch time and the probes' share of it. A scenario's lightmaps are loaded on
first use and kept on the desktop; on the Quest at most 2 scenarios' sets stay resident (the real bake's always does):
entering a third releases the least recently used other one (logged), which reloads from the browser cache on return.
A scenario's unbaked (Stationary / Movable) sun is updated live (direction, colour, intensity) but never gets a runtime
shadow of its own, and lamps in no group stay as the map has them in every scenario. A directional light switched off
in its bake (`"affects_world": false` in `lights.json`) is read as intensity 0; a lamp keeps its authored intensity
(the Lights switches multiply it); an export without the key has every light on. The meshes without a lightmap get
their sun from shader paths fixed when their materials compile: when the real bake has no Static sun (a night real
bake) and a scenario has one, the viewer reads the scenarios' `lights.json` before the materials are built and sets the
fill and the shadowed baked-sun light up at 0, so a sunny scenario still reaches them. WebGPU (`?post=`) has no such
path: scenario suns do not reach the unlit meshes there.

**Adaptive quality (`quality.js`).** Frame times come from the render-loop deltas, as a rolling median / p95 over 1 s
(gaps over 1 s, e.g. a paused tab, are ignored). The target is the real refresh rate (VR: `session.frameRate`, or the
`?hz=` rate once granted; desktop: 60). Over target by 10 % for 1 s, quality drops one step (at most one per second);
it rises one step after 3 s of meeting the target, and every raise that gets undone within 10 s doubles the wait before
the next (no oscillation). What can change live differs: on the desktop the pixel ratio (0.75 to min(devicePixelRatio, 2),
steps of 0.125); in VR only the fixed foveation (0.3 to 1.0, steps of 0.1, start 0.5), because the WebXR framebuffer
scale is fixed when the session starts (three: "Cannot change framebuffer scale while presenting"), so it is chosen
from the headset before ENTER VR (Quest 3 1.0, Quest 2 0.85, other 0.9). Meta's advice is the same order: measure,
change one thing, resolution last. `?debug` shows ms median / p95, fps, scale, foveation, draw calls, triangles,
textures and geometries.

**Specular occlusion and probe placement.** A probe cube is captured in the middle of its room, so on a surface in a dark corner its reflection would still show the bright room. The probe radiance (the only indirect specular) is multiplied by Lagarde's `saturate( pow( ao + N.V, exp2( -16 roughness - 1 ) ) - 1 + ao )`, in both renderer paths (GLSL in `lightmap_decode.js` `SPEC_OCC_GLSL`, appended to three's `lights_fragment_maps` after the diffuse indirect is known; TSL in `lightmap_node.js`, on the probe node). `ao` = the luminance of the surface's diffuse indirect (the decoded lightmap, or the probes' SH for meshes without one) over the level that exposes to middle grey on a 0.5 albedo, `0.36 PI / exposure`, set once at load from the exposure. The automatic probes take their cell from the room (floor's longest side / 6, 2-6 m), sit 1.2 m above the floor at the cell centres, slide to a free neighbouring cell (or are dropped) when the centre lies inside a collision solid, and their boxes run from the floor to the ceiling found by rays against the collider.

**Probe normalisation (Docs/PLAN_BLENDER_BAKE.md 6e item 4; `lightmap_decode.js` `PROBE_NORM`, `probes.js` `calibrateProbeNorm`; `?probenorm=`).** Call of Duty's recipe (Black Ops II, Infinite Warfare): a probe is one point of view at one level of light, the lightmap knows the level at every texel, so on a lightmapped surface the probe's specular radiance is multiplied by `ratio = lum(lightmap irradiance at the shading normal) / lum(the probe's own SH irradiance at that normal)`, clamped to 0.25..1 (it only darkens; see below). Mirror-like surfaces take less of it (the clamped ratio to the power 0.3 at roughness 0.05, rising to 1 at 0.35: their reflection is the probe's box-projected content, whose level matters less than its parallax). Meshes without a lightmap are lit by the probes' SH already (ratio 1): not compiled in. Both renderer paths (GLSL after the specular occlusion's `soAo`, TSL on the probe node), no extra pass and no sampler: the probe's SH reaches the material as `uniform vec3 wsProbeSh[9]` (one array per probe, updated in place on a scenario switch), so it fits the Quest's texture-unit budget.
- *Calibration.* The lightmap holds every baked lamp's and the sun's DIRECT light; a probe's capture sees lit surfaces but not the lamps (no emissive mesh) nor the sun's disc, so the raw ratio is biased (Classroom: 10-20 on the open floor, every reflection at the clamp). Per probe, at load and after every re-capture, a 3 x 3 grid around the probe (a third of its box apart) casts rays down to the first lightmapped surface (the open floor or a desk top), one GPU read-back decodes the lightmap there (plant_ambient.js's pass; WebGPU: `readFloorIrradianceNode`), and the median of lightmap / probe SH is the probe's factor `k` (at least 3 readings, else the median of all probes; Classroom 1.2-2.4, one probe 6.7). The uniform holds SH x k; an uncalibrated probe has a zero array and the shader leaves its reflection as it is. Cost: about 35 ms at load (Classroom, 19 probes, WebGL).
- *With specular occlusion.* Lagarde's `ao` was the lightmap's level over the exposure's middle grey: the same quantity normalisation now applies, so both would darken a dim corner twice and darken every reflection in a room the probe already saw dim. With normalisation the occlusion takes what normalisation has NOT applied, `ao = ratio / factor` (the part cut by the clamp or by the glossy exponent): a rough surface ends at exactly the ratio, a glossy one at ratio^w x Lagarde's cone term on the rest.
- *Why 1, not Call of Duty's 4.* The lightmap's direct sun is in the ratio too, and a sun streak on a floor does not make the room it reflects any brighter. At 4 the Classroom's floor median came to the Cycles render's (it reflected the streaks) but the regions under the desks overshot by 0.4 stop; on Serre_GRP01 at 2 the sunlit gravel and the trunks moved 0.12-0.18 stop further from UE's render of the same camera, while the shaded floor moved 0.19 stop toward it. At 1 the shaded floor keeps that gain and nothing sunlit moves (`?probenorm=0.25,2` brightens too). Open: a scenario switch calibrates against the base bake's lightmap (the floor read-back uses the entries' textures).

**Blender probes (Docs/PLAN_BLENDER_BAKE.md L5; `probes_blender.json`, `reflections.js` `loadBlenderProbes` / `loadBakedProbes`; `?bprobes=`, `?bprobek=`, `?ssrbaked=`).** For a Blender scene the export's step `blenderprobes` writes the probes Blender knows about (`Tools/blender/README.md`, "Reflection probes"): the artist's light probe objects, else one per room found in the geometry by the add-on (rooms from the walkable floor and the walls, a probe per tile of at most 8 m, 24 m over open ground, at 1.5 m). Each carries an **influence box** (the tile: `probePicker` takes the smallest box holding a mesh's centre, so a room's probe wins over UE's big sphere capture) and a **parallax box** (the room: the box projection's walls; UE's probes have none and project on their influence box as before). They come first; UE's probes.json stays; the automatic floor grid (`autoProbes`) only fills cells whose probe point no Blender influence box holds.
- *Cycles panoramas.* With the Cycles baker each probe also has an equirectangular panorama rendered by Cycles from its point (every lamp, the sun, glossy interreflection, the world), in the export's units (x per_watt), as Radiance RGBE: 1024 x 512 for the desktop tier, 512 x 256 for the Quest tier (the DEVICE's tier, `?tier=` forces it; the probe cubes follow it too: 128 px on the Quest tier, 256 elsewhere). At load the files are decoded by the HDRLoader the sky uses (half float, no float-texture filtering needed), drawn into the probe's cube with `fromEquirectangularTexture` instead of six renders of the lightmapped scene, and pre-filtered by the same PMREM, so the SH irradiance, the calibration and the box projection are unchanged; the 32 px irradiance cube is drawn from a 128 x 64 box-filtered copy (drawn from the full panorama it aliased the lamps in and out of the SH). A probe whose file fails is captured live. *Lighting scenarios:* a panorama is used for the lighting it was baked under (the real bake; `scenarios` in the file is reserved for one set per scenario, none written yet); any other scenario re-captures that probe live, and the panorama comes back with the real bake.
- *Normalisation.* The calibration stays on (`?bprobek=cal`): a panorama is in the lightmap's units, but the lightmap's floor holds the sun streaks a probe 1.5 m up does not see, so the measured factor is 1.1-1.5 for the Classroom's corridor-side probes and 2.8-3.8 by the windows; a fixed 1 (`?bprobek=1`) left the chrome +0.58 stop over Cycles and lowered every region's SSIM. The clamp stays darken-only (0.25..1): allowing 2 brought the floor's median to Cycles' (+0.04 stop) but the regions under the desks 0.32 stop over and the chrome's SSIM down (PLAN_BLENDER_BAKE L5 table).
- *SSR.* Where a surface's probe is a panorama, SSR marches only near-mirrors (roughness full below 0.1, gone at 0.25, `ssr.js` `SSR_ROUGH_BAKED`): the screen it reads is the viewer's own frame (lightmaps, no chrome in what it reflects), which pulled the Classroom's desk tops 0.14 stop under the panorama and further from Cycles (SSIM 0.803 -> 0.782). The agreement check is `score_regions.mjs --ratio ssr_on/ssr_off`: with the range the ratio is 0.00 on every Classroom region (it was -0.14 on the desks). Other surfaces and other scenes keep 0.3..0.6.
- *Cost.* Classroom: 4 probes, +5.4 MB download desktop, +1.4 MB Quest; decode + draw 100 ms desktop, 40 ms Quest tier (local server); GPU per frame unchanged (no new sampler or pass: the panorama becomes the probe's own cube).

**Specular anti-aliasing (6e item 7; `lightmap_decode.js` `SPEC_AA`, `toksvig_mips.mjs`; `?specaa=`).** A glossy surface whose normal turns faster than a pixel (a chrome tube, a bevel, a normal map seen from afar) samples a different highlight per pixel and per frame, and WebXR has no TAA to hide it. In the material (both paths, no pass): Tokuyoshi & Kaplanyan 2019 as Filament ships it, `alpha'^2 = saturate(alpha^2 + min(2 sigma2 (|dN/dx|^2 + |dN/dy|^2), kappa))` on the SHADING normal (after the normal map), alpha = roughness^2; it replaces three's own geometric term (the largest derivative of the non-perturbed normal added to the perceptual roughness, blind to normal maps); the 0.0525 floor stays. Filament's 0.15 / 0.2 barely moved the Classroom (shimmer on the chrome tubes -2 %); 0.5 / 0.3 smooths the tubes' speckled edge (-13 %) with no loss of SSIM against the Cycles render. At export (`compress.mjs` step `toksvig`, off by default: `"web" toksvig_mips true` or `--toksvig` on): a metallicRoughness texture paired with exactly one normal map (same UV set, no transform, roughnessFactor 1, same aspect) gets its own mip chain with the roughness widened per level by the averaged normal's length (vMF fit: `alpha^2 += 2 / kappa`, kappa = (3r - r^3) / (1 - r^2), capped 0.25), encoded as its policy says (ETC1S / UASTC, linear); the others keep toktx's chain and are listed. On the Classroom 7 of 8 qualify (one is shared by two normal maps) and only the waste-bin grille's changes noticeably (level 3 roughness 0.14 -> 0.21; the chair tubes' normal map is nearly flat); on Serre_GRP01 64 of 75 would (10 have no normal map, 1 is shared), not yet re-exported or measured there.

**Vegetation volume (Docs/PLAN_BLENDER_BAKE.md X2; `vegetation.js`, `vegetation.json`; `?veg=`, `?vegao=`, `?vegtrans=`).** A
Blender scene's plants are lit per pixel by a grid of irradiance probes Cycles baked over the site (Tools/blender/README.md,
"Vegetation irradiance volume"; export-all step `vegvolume`), not by one colour + one direction per plant (the light bake's
`vegetation` "constant": every leaf of a tree as bright as its mean, the crown's inside as its rim) nor, for the trees no
lightmap layout can hold (the jacaranda's 1.5 M faces), by the unlit fill (the probes' SH + the frozen sun shadow at 27 cm a
texel over the 800 m site). Which materials: those whose stem (Unreal's `MI_<stem>[__<mesh>]_<n>[_TwoSided]`) is listed in
`materials`, i.e. every material of an object with the vegetation role, bark and trunks included; their lightmap entry,
the fill, the probes' SH and three's directional lights are left aside (`WS_VEG`, `WS_NO_DIRECT`).
- *The lookup*: the pixel's world position into the fine cascade (the play zone, 0.5 m) or the coarse one (every plant,
  1 m), a 2-cell fade between; two trilinear fetches of one RGBA8 `Data3DTexture` (four in the fade band; `textureLod`,
  no derivatives in the branches). No pass, no render target: WebXR and Quest alike.
- *The light*: `irradiance += pi (front + T back)`, front = `rgb (1 + d . n) ao.front + sun V max(0, n . s) ao.front`,
  back = the same at -n with `ao.back` (n: the shading normal on the face the camera sees). The sun is exact in direction
  and shadowed at the grid's size (a probe in a crown, or in a tree's shadow, has a low V); T = the material's
  `translucency` (Cycles' Translucent BSDF weight: Poly Haven's leaves 0.3-1, bark 0): a leaf lit from behind glows.
- *The vertex occlusion* (`_WS_VEGAO`, when the geometry has it): the sky's visibility through the plant's own leaves on
  each face side, baked in Blender on the export's geometry; it darkens a crown's inside below the grid's cell (`?vegao=`).
- The probe reflection stays (leaf roughness), dimmed by Lagarde's specular occlusion on the volume's irradiance; no SSR
  on plants; foliage cut-outs alpha-to-coverage with MSAA (`?a2c=`), as M_WS_Foliage.
- Not on the WebGPU path (`?post=`): the light bake's constants there.

**Sun as a shadowmask (Docs/PLAN_BLENDER_BAKE.md "X1 sun"; `lightmap_decode.js` `SUN_MASK`; `?sunmask=`, `?sunnear=`, `?sunspec=`).**
An exterior's Cycles bake (light_bake.py job `sun_mask`, on by default for the `exterior` profile with a Sun lamp) takes
the sun's DIRECT light out of the atlases (colour and MonoSH direction: they hold the sky, every bounce and the other
lamps) and bakes its visibility V per atlas at `sun_mask_scale` x the lightmap's density (default 2), same UVs: one more
texture per atlas, `Lightmap_Cycles_<n>_sun` (8-bit linear grey PNG in scene.glb; UASTC linear in scene_c, compress.mjs
class `sunmask`), named by each lightmap entry as `webshipSunMask { index, texCoord }`; the bake's sun is
`asset.extras.webship_cycles.sun` (`to_sun` glTF frame, `irradiance` three's units = strength x colour x per_watt,
`mask_scale`). What the viewer does, WebGL path, no pass and one more sampler per masked material:
- *The sun is live*: the scene's baked-sun light (lights.json's Static sun, `WS_BakedSun_unlit`, already there for the
  meshes without a lightmap) lights the masked materials too (no `WS_NO_DIRECT` for them) through three's own directional
  loop, so the shading normal, normal maps and GGX specular see it; its shadow line is replaced by
  `uWsSunK x mix(V, shadow map, w)` (`sunMaskBegin`): V = the mask at `vLightMapUv x sb.xy + sb.zw` (instanced and merged
  copies alike: the same scale-bias the lightmap uses), w = the near weight (0 without `?sunnear`), uWsSunK = the bake's
  sun irradiance over the light's (logged; 1.000 on the Pavilion: the intake converted the same Blender sun).
- *Its BRDF as the lightmap's was*: the GGX lobe at the material's OWN roughness (`roughnessFactor`), not the one
  specular AA widened (thin polished frames otherwise caught the sun's disc along their whole side), and its diffuse x
  (1 - the specular layer's albedo at N.V), the split three's indirect diffuse has (the sun inside the lightmap had it;
  without it a glossy floor at a grazing view read 0.09 stop over).
- *Everything that read the lightmap's level still sees the sun*: probe normalisation's ratio and specular occlusion's
  ao use lightmap + E V max(0, n . s) (`PN_RAW_SUN`, `SO_AO_SUN`), and the calibration's floor readings add the same
  (plant_ambient.js `FLOOR_SUN`). Measured: with a sun-less ratio the calibration fell and the reflections in shade
  brightened (the glass regions, which look at the glossy interior, +0.1 to +0.2 stop).
- The tiny props and the plants keep their sun (their constants; the vegetation volume already adds it with its own V);
  a Lightmass scene, an interior and an export without masks compile exactly as before.
- WebGPU (`?post=`): the masked sun is added as diffuse irradiance x V (`lightmap_node.js`), no sun specular.
Cost on the Pavilion (RTX 5090, 1280 x 720): +0.02-0.03 ms a frame on either tier; download +8.6 MB at x2 (x1 +3.5,
x4 +19.5). The near shadow map (`?sunnear`) was measured worse than the mask (plants' cut-outs at the shadow map's
alpha test and its bias against Cycles' own visibility; it also costs a shadow render each re-centring): an option.

### Blender look (Docs/PLAN_BLENDER_BAKE.md L1)

A Blender scene is shown the way Blender displays it. The Blender export bakes Blender's own display chain (view transform,
look, curves, white balance, gamma, display: Standard, Filmic, AgX, anything Blender's OCIO config has) into a 65^3 LUT
(`Tools/blender/webship_export/look.py`, Tools/blender/README.md "Look"); export-all's `look` step writes
`three/look.json` (`view_transform`, `look`, `exposure`, `per_watt`, `exposure_scale`, `lut`, `glare`, `not_reproduced`)
and copies `look_lut.png`. With `look.json` present (and not `?look=aces`):

- **Tone mapping** is `THREE.CustomToneMapping`, in the material shaders like ACES (no extra pass, no render target:
  WebXR multiview on the Quest included): scene linear x `toneMappingExposure` -> `t = (log2 x + 15) / 24` -> one
  trilinear fetch of the LUT (an RGBA8 `Data3DTexture`, 1.1 MB) -> the display value Blender writes, decoded to linear
  because three's output step encodes it again. The LUT reaches every program through each `ShaderLib` entry's
  uniforms (its `clone()` returns itself: one texture); ShaderMaterials that include `<tonemapping_fragment>` spread
  `LOOK_UNIFORMS` (particles). Cost per pixel: a log2 and one 3D texture fetch, against ACES' two 3x3 matrices and a
  rational fit.
- **Exposure** = `exposure_scale` = 2^(Blender exposure) / `per_watt` (the Cycles lightmaps are in Unreal's units x
  `per_watt`, PLAN_BLENDER_BAKE C3), so the values Cycles rendered reach the LUT. Auto exposure is off (Blender's exposure
  is fixed, as in the Cycles render) unless `?autoexp=1`; `?exposure=` still pins and `[ ]` still adjust; scenario and tour
  exposure changes multiply it as before.
- **SSR** undoes the look in its history pass along the LUT's grey axis (exact for Standard, a per-channel curve; the
  neutral axis's inverse for Filmic / AgX). **Photo mode** applies the LUT on the CPU (trilinear, as the GPU).
- **WebGPU** (`?post=`): no CustomToneMapping there; the renderer's tone mapping is `NoToneMapping` and post.js applies
  the same chain in TSL (`texture3D`) on the pipeline's output (off in the collision view).
- The compositor (`look.json glare`, `not_reproduced`) is listed, not applied: a desktop-only bloom matching Glare is
  optional and not built (the Classroom's render does not run its compositor). `film_transparent` is not reproduced:
  the viewer draws its sky behind the windows.

Classroom (`renderCam`, 1280x720, the C3 export, compared with the Cycles render by compare6.py): ACES with auto exposure
(what the viewer showed) median 0.203 (+0.65 stop), SSIM 0.635; LinearToneMapping x 1/per_watt (the comparisons' trick)
0.102 (-0.33), 0.706; the Blender look as the browser shows it 0.103 (-0.32), 0.707. The remaining gap is the lighting
(C3's open items), not the curve.

## 9. Testing

- **Vegetation volume:** `tests\vegetation.test.mjs` (the stem rule, the probe decode against veg_place.py's encode, the
  cascades, loading a synthetic volume, lightmap.js's plant path, the occlusion attribute, veg_vertex.mjs's injection);
  `tests\test_veg_volume.py` (plan / stamp); Blender side: Tools/blender/README.md "Tests".

- **Walker / collision:** `node Tools\three\test_walk.mjs <Project>`. PASS on Vol3 and SUITE_1.
- **Rooms:** `tests\rooms.test.mjs` (synthetic floors: two rooms through a doorway, a wide doorway with and without a door
  head, an L-shaped room, a closet dropped, a bed that is no room, the standing point and the teleport check, names from
  object names, numbering, balconies, overrides, the grid round trip, the viewer's parsing, an open plan split by use).
  On an export: `node Tools\three\rooms_export.mjs <Project> --png rooms.png` and look at the picture.
- **Lightmap scorer:** `npm test` in `Tools\three` (`node --test tests/`) includes `tests\lightmap_audit.test.mjs`, which runs the
  scorer on a small fixture glb with known waste, black, noisy and blocky nodes. The bake audit rules have plain-Python tests on
  recorded facts (`Tests\test_bake_rules.py`, `test_bake_rules_scene.py`, `test_bake_budget.py`, `test_bake_uv.py`,
  `test_bake_log.py`, `test_testbake.py`): no Unreal needed.
- **Quest foliage budget:** `tests\quest_budget.test.mjs` (the tier defaults, the threshold hash's stability and uniformity, the
  density curve, the coverage compensation by numeric integration and over hashed clumps, the lists never missing a clump the
  shader draws, the vertex patch's place, the grass clusters' lists on a real three scene, the overdraw statistics, the export's
  foliage split).
- **Impostors and clusters:** `tests\impostor_bake.test.mjs` (the hemi-octahedral mapping round trip and frame <-> cell, the
  frame axes against three's `lookAt`, the atlas layout, species grouping on an in-memory document, dilation, the
  `impostors.json` contract), `tests\instance_clusters.test.mjs` (a partition, bounds holding every member, attributes
  carried, a real InstancedMesh) and `tests\impostors.test.mjs` (the viewer half: the switches, the cross-fade maths and its
  complementary screen door, the conservative lists, the stale-file rule, the impostor shader on the plant's own material,
  the mesh side's fade, and on a three scene the clusters carrying every per-instance attribute by index, the impostor rows,
  the lists by distance, `hold`): no browser.
- **SSR and transparency:** `tests\ssr.test.mjs` (the switches per tier, the fade / blend weights, the screen clip and
  hit test, the cone + grazing mip, the ACES inverse against three's own chunk, the three internals the pipeline relies on,
  and the shader wiring: `?ssr=0` materials carry no trace of the march, an SSR material is exactly that text + the march)
  and `tests\transparency.test.mjs` (the glass rule, the pane alpha, the sort order incl. a pane centred behind the camera
  on a three scene, the flat-pane flags per mesh, the wiring with and without `?glass=old`) and `tests\glass_marker.test.mjs`
  (the export's glass marker: read and cleaned, the precedence rule both ways, UE's Fresnel opacity, the material wiring
  with and without the marker and with `?glassmarker=0`, no double-siding twice, the Glass tab, and the marker +
  `KHR_materials_ior` through compress.mjs's dedup and write): no browser.
- **Cycles glass:** `tests\glass_cycles.test.mjs` (the marker's `cycles` response read and cleaned, frosted and rough glass
  refused, the Fresnel and Blender's facing factor against the Blender side's numbers, T and R, the uniforms, the wiring
  with and without `?glasscycles=0`, `injectGlass` by instance name, the response through compress.mjs's dedup + write),
  `tests\test_cyclesmaps.py` (`glass_by_leaf`, `sidecar_of`) and, Blender side, `Tools\blender\tests\test_glass_response.py`
  (plain Python: the Pavilion's two glasses from duck-typed node trees, the Fresnel, what is refused).
- **Glass presets, photo, pose:** `tests\glass_photo.test.mjs` (pose encode / decode / share link, preset application on a
  material-like object, the presets file against the built-in list, the photo file name + sizes + tone map): no browser.
- **Quality tiers and budgets:** `tests\tiers.test.mjs` (the tier choice by user agent / GPU / `?tier=`, the budget check and the
  four profiles' numbers, the texture-sharing key, the progress keys of the HD manifest, and two small `compress.mjs --no-ktx` runs:
  the two-tier output with its shared `.bin`, and an over-budget WARN that still exits 0).
- **Light layers:** `tests\light_layers.test.mjs` (extract_layer's mapping on a two-node fixture glb, `?lights=` parsing,
  the K-slot plan and its merged slot, per-node slot choice, the sampler room, the instance rows, and both shader paths
  building with layers; the lighting scenarios: `--finish`'s `scenarios` from synthetic folders, the scenario list,
  `?scene=`, the lights a scenario brings, the base slot of the instance rows, the shared base holder in both shader
  paths) and `Tests\test_light_layers.py` (groups, default grouping, base / layer / merged light states on fake lights,
  `layers.json`, scenario ids against the presets and the `scenarios` entries) + `Tests\test_lighting_presets.py`
  (`preset_settings` = the data `apply_preset` writes): no Unreal, no browser.
- **Screenshots and interaction (headless Chrome):** puppeteer-core drives Chrome with a real GPU (ANGLE D3D11, or
  `--enable-unsafe-webgpu` for `?post=`). The page exposes `window.__app = { THREE, scene, rig, camera, renderer,
  walker, grab, variants, xr, collider }`. Scripts used so far live in session scratchpads, not in the repo.
- **Visual regression gate:** `npm run shots -- <Project>` (in `Tools\three`, needs Chrome + `puppeteer-core` from `npm install`) serves the export
  with `serve.py`, loads the viewer in headless Chrome at 1280x720 once for the start view and once per stop of `tour.json`, and writes
  `<view>.png` + `shots.json` (seconds, draw calls, triangles, exposure, console errors) to `<Project>\WebShip\three\shots\<date-time>\`.
  The exposure the first view measures is passed as `?exposure=` to the others, so shots are comparable. `npm run compare -- <dirA> <dirB>
  [--threshold 0.97]` scores each view (SSIM on grey 8x8 windows, PSNR), writes `diff_<view>.png` and `compare.md` into `<dirB>`, lists the
  calls / triangles / seconds deltas, and exits 1 when a view falls under the threshold. Two runs of one unchanged export score SSIM 1.0000
  (the VR button, whose position races a timer, is hidden for the shot). `export-all.ps1` runs it as the optional last step `shots`; the
  SSIM maths is tested in `tests\visual.test.mjs`.
- **Vol3 results (desktop, headless):** 281 lightmapped meshes, 41 grabbables (= the APK's 41); Floor 3/3 options,
  Walls 4/4 (3 slots), Sofa 3/4 (Linen n/a); swaps keep the lightmap; a vase lifted 0.5 m and dropped landed in 19
  frames, 3.4 cm above its start; 60 fps (vsync) on the RTX 5090.
- **Not tested yet:** anything in VR (needs the headset). There's no XR emulator without npm (IWER was rejected with
  IWSDK).
- **Frame rate on the headset:** `adb logcat -s VrApi` (FPS, App GPU ms, GPU %). Compare with the UE APK on Vol3:
  72 fps, 10.1 ms.

- **Region scores (Docs/PLAN_BLENDER_BAKE.md L5(a), the gate tool for look and light work).** A scene's regions live in a
  JSON next to its reference render (`<reference>.regions.json`): `reference` (the PNG, relative), `size`, `views` (the
  reference camera: `name`, `eye`, `dir`, `vfov`, `aspect` in the glTF frame), `extra_views` (walk-path views shot but not
  scored: seams), `regions` (`name: [[x0, y0, x1, y1], ...]`) and `crops` (`name: [x0, y0, x1, y1]`). Shots:
  `node Tools\three\view_shots.mjs <project> <regions.json> <out> --variants "L2=bprobes=0;L5=;L5q=tier=quest" --frames 200`
  (one page load per variant, `<tag>__<view>.png` + `<tag>.json` with load time, MB, the probe list, GPU medians).
  Scores: `node Tools\three\score_regions.mjs <regions.json> <out prefix> L2=<png> L5=<png> [--ratio a/b]`: whole
  frame, each region (median display-linear luma in stops against the reference, SSIM on the sRGB-encoded luma: the
  mean of the whole frame's SSIM map over the region) and each crop (SSIM of the crop alone), as `.json`, a markdown
  table, a 2x crop sheet and a side by side. Desktop and Quest tier are two variants (`tier=quest`). Tests:
  `tests\blender_probes.test.mjs` (the scorer on synthetic images, the Blender probes' loading, `useBaked`, the
  equirect downsample, the grid's `covered`, the parallax box and SSR range in the materials).

## 10. Known limits and open items

| Item | State |
| --- | --- |
| XR on the headset | Runs on the Quest 3 (Vol3, 2026-12-07, over `serve_https.py`); controls, frame rate and quality not yet checked |
| Vol3 exports | `scene.glb` / `lights.json` predate the full bake (sun now Static): re-export with the editor closed |
| Variant materials unused in the map | Carried by the export's material library (swatches, section 7 `variants.json`); "(n/a)" only for a material the project lacks |
| Rect lights | Not added by `lights.js` (Vol3's are all Static, so baked) |
| Plants | Colour and quality: measured, partly fixed, ranked plan in [VEGETATION.md](VEGETATION.md) (canopy occlusion open; impostors drawn on the WebGL path only, not on `?post=`, not looked at on a Quest) |
| Grab physics | Ballistic fall + rays, no rotation or bounce, no object-to-object collision |
| Quest quality pass (90 Hz, foveation, scale defaults) | Needs headset measurements |
| One-click export | Built: menu + panel (first) → `export-all.ps1`. Not in `webship.ps1 -Target` (separate script) |
| Light switches | Built (D7): not yet baked and checked on a real scene; probes and unlit meshes don't follow the switches |
| Publishing | Only scenes you own; see [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md) |
| SSR (desktop WebGL) | Built 2026-12-12. Screen-space only: what is off screen or behind an object falls back to the probe (the confidence fades it over a depth edge, but a mirror-smooth pane still shows the sharp outline of what it reflects:
the white beam in Serre's curved roof, palm view). Foliage and grass are mostly left to the probe (their hits are all
depth edges): along Serre's east glass wall the reflection is now faint, mostly the deck and the trunk. Rough surfaces (above 0.6, Serre's gravel and decks) keep the probe: SSR does not change the floor's 40-55 % probe share. Not compared against UE with reflections on (the refshots capture has no reflection term). Uses three's `isXRRenderTarget` flag on a plain target (test-guarded) |
