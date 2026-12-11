# Vegetation in the three.js viewer: findings, fixes, plan

Owner's report (Serre_GRP01, 2026-12-11): "the vegetation needs better rendering quality, and the colours are not ok at
all". UE reference: the editor viewport, Lit, baked, golden-hour sun (palm fronds warm yellow-green). Viewer: pale,
washed, cyan-ish palms and grass. This page holds the measurements, what was fixed in the viewer, and a ranked plan
for the rest. Everything below was measured; what was not is marked as such.

## How it was measured

- Views: the start view, a palm view (`pos=135.5,80.9,243.5&dir=0.35,0.55,-0.76`, looking toward the low sun through
  palms, a fig and ferns) and a grass view (`pos=130.5,80.2,246.0&dir=-0.2,-0.45,-0.87`), each loaded headless like
  `tests/visual/shots.mjs` (`wind=0&fx=0`), exposure pinned at 7.1295 (the start view's auto exposure) so runs compare.
- After each shot the same camera renders an ID mask (flat colours per material class: palms = `*Palm*`, grass =
  `*Grass*` / `*Weed*`, other foliage = leaf / fern / banana / ... names). Region colour = the mean over the mask's
  pixels, averaged in linear light, reported back as sRGB + HSV.
- UE reference region: the fronds of `ws_fx_2.png` (top-left 900x700 px, almost all frond).
- Texture means: the glTF images decoded with sharp; the KTX2 files decoded after transcode; the KTX2 header and DFD
  read directly (supercompression, colour model, transfer function).
- Shots and per-region numbers of every run: `<Project>\WebShip\three\shots\20261212-vegetation\measure\` (`base`,
  `leaf_only`, `nospec`, `fix2` = shipped), plus the standard `shots.mjs` run of the fixed viewer in the same folder
  (`compare.md` against `20261211-2313`).

## Measurements (Serre_GRP01)

### Four foliage materials, export to screen

| | Palm frond `MI_TropicalPalm01_14` | Grass `MI_TallGrass01` | Shrub leaf `MI_BoxwoodLeaves01` | Banana `MI_Banana01_4` |
|---|---|---|---|---|
| scene.glb `baseColorFactor` | none (1) | none (1) | none (1) | none (1) |
| base colour texture, mean sRGB | 119,125,49 (h63 s0.61) | 87,91,63 | 59,64,46 | 85,86,45 |
| image | JPEG 2048, **no alpha** | JPEG 1024, no alpha | JPEG 512x1024, no alpha | JPEG 2048, no alpha |
| alphaMode / doubleSided | MASK 0.333 / yes | MASK 0.333 / yes | MASK 0.333 / yes | MASK 0.333 / yes |
| COLOR_0 | no | no | no | no |
| extensions | none (extras `wsWind`) | `KHR_materials_specular` 0.25 | none | none |
| metallic / roughness | 1 x B (B = 0) / 1 x G (G = 0.62) | 1 x B (0) / 1 x G (0.49) | 0 / 0.996 | 1 x B (0) / 1 x G |
| lightmap | none (1 node) | none (508 instanced) | none | none |
| scene_c codec, transfer | UASTC (zstd), **sRGB** | ETC1S, **sRGB** | ETC1S, sRGB | UASTC, sRGB |
| scene_c size (cap 1024) | 1024, 11 mips | 1024 | 512x1024 | 1024 |
| mean after transcode | 119,125,49 | 87,91,63 | 59,64,45 | 84,85,45 |
| viewer `map.colorSpace` / vertexColors | srgb / false | srgb / false | srgb / false | srgb / false |
| viewer lighting path | probe SH (`irr`), shadowed baked sun, probe reflection (box) | same, instanced | same | same |
| per-mesh SH band 0 (r,g,b) | 1.36, 1.15, 1.05 | 1.39, 1.34, 1.42 | 0.75, 0.89, 1.15 (blue) | 1.23, 1.05, 0.99 |

Impostor cards (`MI_Imp_*`): **none in the web export** (neither scene.glb nor scene_c): `impostors.py` appends them as
a mesh's last LOD and the glTF export writes LOD0 only, so the far plants are full meshes on the web.

Lighting and tone, viewer vs UE:

| | Viewer | UE (editor viewport) |
|---|---|---|
| Sun on plants | Static sun as a real `DirectionalLight`, 6 lux x 3200 K = (1, 0.477, 0.198), shadow map 4096 px over 142 m, `normalBias` 0.03 | the same sun through the volumetric lightmap (direct + indirect, smooth, Lightmass-shadowed) |
| Ambient on plants | probes' SH9 at the mesh's bounds centre (21 probes: 1 from UE + 20 automatic at 1.2 m) | volumetric lightmap |
| Reflection on plants | the box probe, unscaled (`envMapIntensity` 1) | SSR + one sphere capture (radius 68 m, 11.6 m above the floor), scaled by the volumetric lightmap over the capture's average brightness on rough surfaces (`r.ReflectionMethod=2`, no Lumen) |
| Tone map | three ACES filmic, auto exposure 7.13 (start), 9.84 (palm view, own measure) | UE filmic (ACES-like), eye adaptation |

### The colour on screen (pinned exposure 7.1295)

| Region | base | leaf light only | shipped (leaf light + leafspec 0.25) | no probe reflection at all (ceiling) |
|---|---|---|---|---|
| UE reference, fronds (`ws_fx_2`) | 137,110,45 · h42 s0.67 v0.54 | | | |
| palm view, palms | 117,123,98 · h76 **s0.20** | 111,116,86 · h70 s0.26 | 101,106,64 · h68 **s0.39** | 85,93,40 · h70 s0.57 |
| palm view, other foliage | 104,112,103 · **h113 s0.08** | 122,121,99 · h58 s0.18 | 109,105,69 · **h54 s0.37** | 71,74,43 · h66 s0.42 |
| palm view, all foliage | 112,119,100 · h82 s0.16 | 115,118,91 · h66 s0.23 | 104,106,66 · h63 s0.38 | 80,87,41 · h69 s0.52 |
| start view, palms | 122,132,102 · h81 s0.22 | 121,131,102 · s0.22 | 110,122,83 · h78 s0.32 | 104,117,73 · s0.37 |
| start view, other foliage | 102,101,81 · h59 s0.21 | 104,99,69 · h51 s0.34 | 98,92,56 · h52 s0.43 | 81,78,39 · s0.52 |
| start view, grass | 183,187,141 · h65 s0.24 v0.73 | 187,189,144 · s0.24 | 183,186,138 · h64 s0.26 | 179,184,135 · s0.26 |
| grass view, grass | 165,171,125 · h68 s0.27 | | 165,171,121 · h67 s0.29 | |

Hue toward UE's 42 and saturation toward 0.67 is the direction. The "leaf light only" run also carried the tried and dropped capture mixing (cause 1), whose weight measured ~1. Draw calls and triangles are unchanged (402 /
2.87 M); the start view's auto exposure moved 7.13 -> 7.30 (the foliage is a little darker overall).

## Causes, ranked

1. **The probe reflection veils the leaves (largest colour cause).** A leaf (F0 0.04, roughness 0.5-0.6) reflects the
   probe, and a greenhouse probe is mostly sky through clear glass: about 3x the light the leaf's own diffuse gets. The
   sky's reflection then outweighs the leaf's colour: palm saturation 0.61 in the texture, 0.20 on screen, 0.57 with
   the probe reflection removed. Not the normal maps (flattened: 0.26 -> 0.28). UE does not show it because it scales
   its captures by the pixel's volumetric lightmap over the capture's average (`ComputeMixingWeight`), and the
   volumetric lightmap is dark inside a canopy. The viewer cannot do that faithfully yet: the plants' SH is
   interpolated from the same probes, so that ratio comes out ~1 (tried, measured as no change, removed).
2. **Leaves facing away from the sun got no sun at all.** Two parts: (a) three offsets the shadow lookup along the
   *vertex* normal, which a double-sided card never flips, so every card whose front faces away from the sun looked
   3 cm behind itself and shadowed itself, lit side included; (b) under the shadowed baked sun (the default) there was
   no light through the leaf (the 0.35 wrap existed only for the unshadowed fill sun). Those leaves were lit by the
   probes' SH alone, mostly sky: grey-blue (other foliage at hue 113, saturation 0.08 looking toward the sun).
3. **The leaf opacity was lost (FIXED 2026-12-12, UE and web).** Verified in the editor (headless, read-only): every
   one of Serre's 244 `M_WS_Foliage` instances from Twinmotion had an effective OpacityMap of `T_Generic_M` (209 foliage,
   a 1x1 RGB texture) or the master's white placeholder (7 `M_TMGrass` grass instances), except the 28 billboards
   (`T_Billboard_Opacity`). The colour maps are BGRA8 with a real cut-out (palm `T_TropicalPalm_BC` 77 % of the texels
   below the 1/3 clip, banana 18 %, boxwood 38 %, tall grass 91 %), while the asset registry's `HasAlphaChannel` tag reads
   False on all of them (it comes from platform data), so it cannot decide. The Twinmotion source says why: in the
   `.udatasmith`, 209 `M_TMStdFoliage` instances carry `UseMask 1, UseOpacityMap 0` and no OpacityMap (Twinmotion then
   masks with the colour alpha), 28 carry `UseOpacityMap 1` + an OpacityMap; `M_TMGrass` is BLEND_MASKED with no opacity
   parameter at all. Fix: `M_WS_Foliage` opacity mask = lerp(OpacityMap.R, ColorMap.A, `UseColorAlpha`) (a scalar, one
   shader); the materials step's `materials.color_alpha` sets it per instance (generic OpacityMap and a colour map whose
   source alpha cuts at least 0.1 % of the texels, read from a TGA export of the source; `webship/foliage_alpha.py`,
   `Tests/test_foliage_alpha.py`), idempotent (a second run changed 0). Serre: on for 124 instances (117 foliage + 7
   grass), off for 167 (bark, branches and a few leaf meshes with RGB colour maps, billboards, 47 impostor cards). The glTF
   exporter (SIMPLE bake) then bakes the mask into the base colour's alpha by itself: **scene.glb 0 -> 124 of the 197 MASK
   materials with a cut-out alpha** (PNG), **scene_c 0 -> 50 of 99** (KTX2 UASTC RGBA; compress dedups and merges).
   `texture_policy.mjs` keeps a cut-out colour map UASTC near or far, outside `near_colour_mb` (`"web" alpha_uastc`):
   50 textures, 14.2 MB as KTX2. Cost: scene.glb 514.7 -> 552.6 MB (PNG instead of JPEG), scene_c 242.8 -> 252.9 MB
   (textures 149.2 -> 159.3 MB: the cut-outs no longer use the near budget, so 42 more near colour maps got UASTC), site
   273.3 -> 282.9 MB. Draw calls and triangles unchanged (402 / 2.87 M at the start view). Shots:
   `<Project>\WebShip\three\shots\20261212-0035` (start view; before = `20261211-2313`); the palm view leaves are cut
   out (fronds, fig and fern silhouettes), and more sun reaches the floor through the canopy (the shadow map is
   alpha-tested too). Open: the far grass thins out (alpha in the mips falls under the clip: plan 6, coverage-preserving
   mips), and the impostor cards were captured with the old constant mask (re-run the impostors step, then export).
4. **Plant ambient is the open room's.** The probes sit 1.2 m above the floor in open cells; nothing darkens the inside
   of a canopy or the underside of a bush (no AO, no sky visibility). Some plants' SH is blue (boxwood b/r 1.5).
5. **Grass is bright rather than off-hue** (hue 64-68, saturation equal to its texture's 0.27-0.31 at v 0.7): sunlit
   blades at the measured exposure, compressed by ACES. No UE view matches the grass views, so this is not judged.

Ruled out by measurement: double sRGB or linear-flagged colour textures (every colour map's DFD says sRGB, the viewer
map is `srgb`, means survive transcode within 1/255); an ETC1S colour shift (same means); vertex colours (no COLOR_0
on any foliage primitive); metalness (the packed B channel is 0); missing season tint (the instances reference
`T_Foliage_SeasonColorNone` / `SeasonMaskNone`: no tint in this scene); impostors lit under another light (not in the
web export at all).

## What was fixed (viewer only, `lightmap.js`; no re-export)

For foliage materials without a lightmap (`isFoliage`, `wind.js`: the `wsWind` tag of `M_WS_Foliage` descendants,
merged copies included, or an `MI_Imp_*` card), under the shadowed baked sun:

- **Light through the leaf** (`LEAF_GLSL`, define `WS_TRANSLUCENT`): in three's directional-light loop, after its own
  `RE_Direct`, `light x 0.35 x saturate(-N.L) x albedo / PI`, shadowed like the lit side. `?leaflight=0` turns it off.
- **Shadow lookup on the sun's side** (`LEAF_SHADOW_GLSL`): the shadow normal offset is turned toward the sun, so it
  lands in front of the leaf on both faces. Same switch.
- **Probe reflection at 0.25 on foliage** (`LM_OPTS.leafSpec`, `?leafspec=<k>`, 1 = as before). A measured stopgap for
  cause 1, not a model: replace it when the plants get an occluded irradiance (plan 4), then UE's mixing can do it.
- Tests: `tests/foliage_light.test.mjs` (the foliage predicate, the shader wiring, untouched non-foliage / lightmapped
  materials).

Not covered: the WebGPU path (`?post=`, `lightmap_node.js`) keeps the old foliage look.

## Plan for the rest, ranked

Effort: S < 1 day, M 1-3 days, L a week or more. Quest cost: per-pixel cost on the headset's tiled GPU.

| # | Item | Value | Effort | Quest cost | Where |
|---|---|---|---|---|---|
| 1 | **DONE 2026-12-12 (cause 3).** **Leaf opacity from the colour map's alpha**: `M_WS_Foliage` opacity = lerp(ColorMap.A, OpacityMap.R, UseOpacityMap) as the decal master already does; re-run the materials step and the export (the exporter then keeps PNG with alpha), check the cut-out in the editor first | very high: real leaf silhouettes instead of quads, in UE too | S (+ a re-export) | none (alpha test is already on) | export (materials.py) |
| 2 | **Occluded plant ambient**: probe SH per instance (today `probes.js` gives one SH per *mesh* at its bounds centre: an InstancedMesh of grass spread over the greenhouse gets one value) times a sky-visibility factor from the ground lightmap sampled under the plant's base (shadow of the canopy and roof already baked there), then UE's capture mixing so the reflection follows it and `leafspec` goes away | high: dark inner canopies, no sky veil, plants sit in their light | M | one uniform per instance, nothing per pixel | viewer (+ the base positions from the export) |
| 3 | **Foliage shading term**: wrap diffuse + a view-dependent transmission lobe toward the sun (`pow(saturate(dot(V, -L)), n)`), thickness from the alpha / a mask; replaces today's constant 0.35 through-light | high under a low sun (the UE reference's glowing fronds) | S-M | a few ALU per pixel | viewer |
| 4 | **Canopy normals**: per-plant spherical / bent normals from the instance pivot blended with the card normal, so a tree reads as a volume and its shadowed side darkens | high on trees and bushes | M | none per pixel (vertex) | viewer |
| 5 | **Per-instance colour variation + inner-canopy darkening**: a small hue / value jitter from the instance id, and a gradient from the pivot (height or distance) as cheap AO | medium-high: breaks the cloned look of 16,932 instances | S | negligible | viewer |
| 6 | **Alpha quality**: alpha-to-coverage with MSAA in WebXR (the Quest supports it); coverage-preserving alpha mipmaps (scale each mip's alpha so the alpha-test coverage matches the top mip, in `compress.mjs`) so far leaves don't thin out; UASTC for foliage colour + alpha (done: `alpha_uastc`); coverage-preserving mips now matter most (far grass thins out since item 1) | high once item 1 brings the alpha back | M | A2C cheap with MSAA on; UASTC costs download (about 4x ETC1S) | viewer + compress |
| 7 | **Impostors for the web**: the far plants are full meshes today (impostors are UE-only). Octahedral (hemi-octahedral) impostors with normal + depth atlases and a dithered cross-fade, rendered under the baked light; plus spatially clustered `InstancedMesh` so frustum culling works (one InstancedMesh's bounding sphere spans the whole greenhouse and never culls) | high for frame time; medium for the look | L | saves vertex work and overdraw at range | export + viewer |
| 8 | **Quest budget**: overdraw / alpha test is the limiter on tile GPUs: budget foliage layers, grass density by distance, fixed foveation | needed before a Quest sign-off | M | the point of it | viewer (+ intake `grass_keep`) |
| 9 | **Grass tone**: compare against a UE view of the same grass before changing anything (cause 5) | unknown | S | none | measure first |

Season tint from the `.tm` is not needed for Serre_GRP01 (no season set); it matters only for a project whose
Twinmotion scene sets one.
