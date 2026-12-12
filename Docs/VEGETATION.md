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

- Plan items 6, 5 and 3 (2026-12-12, below): the same method, plus a far-grass view
  (`pos=133.6,80.9,248.8&dir=-0.70,-0.10,-0.70`, the tall grass under the deck 10-20 m away), shots by `shots.mjs`
  (`--stops 0 --params`) in `<Project>\WebShip\three\shots\20261212-vegplan\<stage>\<view>\00_start.png`, stages
  `before`, `after6`, `after5`, `after3` (each includes the earlier items), views `start`, `palm`, `fargrass`. The ID mask now
  keeps the cut-out (the colour map + alpha test), so its grass pixels measure coverage; a third render of the mask with
  every map sampled at level 0 only (no mips: aliased but unbiased) is the reference coverage.
- Plan item 8 (2026-12-12, below): the same three views, **as a Quest proxy on the desktop**: the Quest 3 Browser's user
  agent (`shots.mjs --ua quest`, so the viewer takes its headset paths) and `?tier=quest`; stages `base8` (`?grassthin=0`) and
  `after8` in `<Project>\WebShip\three\shots\20261212-vegplan\`, each view folder also holding `overdraw_test.png` /
  `overdraw_all.png` (the `?overdraw` heat views).
- Plan item 2 (2026-12-12, below): the same three views and method, stage `after2` (includes 6, 5 and 3), against `after3`.
- Plan item 4 (2026-12-12, below): the same three views and method on the re-export of 2026-12-12 08:38, stages `base4`
  (`?canopy=0`, so items 6, 5, 3, 2 on the new export) and `after4`. Plus a measure of **volume**: a third render of the
  same camera gives each plant (a glTF mesh's non-bark foliage primitives, per instance) its own flat colour, cut-out
  kept, everything else black as occluder. Each plant's pixels are split by the line through its projected canopy centre
  (the bounds' centre of those primitives) perpendicular to the projected sun direction; **C = (L_sun - L_shade) /
  (L_sun + L_shade)**, L = the mean linear luminance of the shot in that half. Plants with at least 3000 px and 600 px a
  side; the view's figure is the pixel-weighted mean of its largest (up to 8) plants. 1 = the shade side black, 0 = flat,
  negative = the shade half brighter (back-lit toward the sun).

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
   alpha-tested too). The far grass then thinned out (alpha in the mips fell under the clip: fixed by plan 6,
   coverage-preserving mips), and open: the impostor cards were captured with the old constant mask (re-run the impostors step, then export).
4. **Plant ambient is the open room's.** The probes sit 1.2 m above the floor in open cells; nothing darkens the inside
   of a canopy or the underside of a bush (no AO, no sky visibility). Some plants' SH is blue (boxwood b/r 1.5).
   Addressed by plan item 2 (a visibility per plant from the baked floor under it, below).
5. **Grass is bright rather than off-hue** (hue 64-68, saturation equal to its texture's 0.27-0.31 at v 0.7): sunlit
   blades at the measured exposure, compressed by ACES. Judged by plan item 9 (UE reference views, below): UE's grass
   is darker and warmer (v 0.30-0.40, hue 45-49); the cause is the plants' ambient.

Ruled out by measurement: double sRGB or linear-flagged colour textures (every colour map's DFD says sRGB, the viewer
map is `srgb`, means survive transcode within 1/255); an ETC1S colour shift (same means); vertex colours (no COLOR_0
on any foliage primitive); metalness (the packed B channel is 0); missing season tint (the instances reference
`T_Foliage_SeasonColorNone` / `SeasonMaskNone`: no tint in this scene); impostors lit under another light (not in the
web export at all).

## What was fixed (viewer: `lightmap.js`, `foliage.js`; plan item 6a in the export)

For foliage materials without a lightmap (`isFoliage`, `wind.js`: the `wsWind` tag of `M_WS_Foliage` descendants,
merged copies included, or an `MI_Imp_*` card), under the shadowed baked sun:

- **Light through the leaf** (`LEAF_GLSL`, define `WS_TRANSLUCENT`): in three's directional-light loop, after its own
  `RE_Direct`, `light x 0.35 x saturate(-N.L) x albedo / PI`, shadowed like the lit side (replaced by plan item 3 below:
  UE's wrapped term and scatter lobe). `?leaflight=0` turns it off.
- **Shadow lookup on the sun's side** (`LEAF_SHADOW_GLSL`): the shadow normal offset is turned toward the sun, so it
  lands in front of the leaf on both faces. Same switch.
- **Probe reflection at 0.25 on foliage** (`LM_OPTS.leafSpec`, `?leafspec=<k>`, 1 = as before). A measured stopgap for
  cause 1, not a model. Replaced by plan item 2 (below): the default is now 1 x UE's capture mixing per plant; the 0.25
  comes back only with `?plantamb=0`, and `?leafspec=<k>` stays as an override.
- Tests: `tests/foliage_light.test.mjs` (the foliage predicate, the shader wiring, untouched non-foliage / lightmapped
  materials).

### Plan items 6, 5 and 3 (2026-12-12; `viewer/foliage.js`, `alpha_mips.mjs`)

Numbers: sRGB mean · hue · saturation · value of a mask region at the pinned exposure; "far grass" = the grass under the
deck in the far-grass view (rect 370-900 x 320-400 px), coverage = the mask's grass pixels weighted by their resolved
coverage. Draw calls and triangles unchanged in every stage (402 / 2.87 M at the start view).

**6a. Coverage-preserving alpha mips** (`compress.mjs` + `alpha_mips.mjs`, re-export). Each cut-out colour map (the 50
`alpha_uastc` textures) gets its mip chain built before the encoding (box filter in linear light, colour weighted by
alpha), every level's alpha scaled so the alpha test keeps the top level's fraction (Castano's binary search), and
`ktx create --levels N` encodes that chain as given. The fraction is counted on **bilinear samples** (2 x 2 per texel, as
NVTT does): counting texels only, the far grass came back to 57 % of the reference, because the GPU tests bilinear blends
and a one-texel blade blends with the transparent texels beside it.

| | plain mips (before) | texel-counted | bilinear-counted (shipped) | level 0 only (reference) |
|---|---|---|---|---|
| far grass coverage, px | 2038 (36 %) | 3224 (57 %) | 5861 (103 %) | 5677 |
| grass pixels in the far-grass / start view | 4085 / 6552 | | 5272 / 9118 | 5037 / |

Per texture (compress log): the thinnest level of at least 16 x 16 keeps 91.5 % of the top's coverage on a plain chain
(mean of 50; worst `MI_LongGrass04` 0 %, `MI_TallGrass04` 1 % at 64 px and 0 from 32 px), 99.9 % now (largest gap 0.1 %).
Read back after UASTC transcode, `MI_TallGrass04` keeps 3.0 / 3.1 / 2.9 / 3.2 / 2.3 % at 1024 / 256 / 64 / 32 / 16 px. At
Serre's 1/3 cutoff a plain chain first WIDENS the blades a little (palms 23 -> 32 % at 32 px) before dropping them, so the
mid levels now lose a little coverage: the palm region in the far-grass view 40883 -> 38286 px (reference 37110).
Download: 50 textures -0.33 MB (scene_c 200.2 -> 199.9 MB), compress 46 -> 47 s. `"web" alpha_coverage_mips false` or
`--no-coverage-mips` restores toktx's own mips.

**6b. Alpha-to-coverage** with MSAA (desktop canvas `antialias`, and the WebXR layer, which three creates with the same
attribute: 4 samples), `?a2c=0` off. three's own A2C test, `smoothstep(cutoff, cutoff + fwidth(a), a)`, starts the ramp
AT the cutoff: tried first, the far grass vanished (grass saturation 0.29 -> 0.22, the blades a faint haze). Replaced by
Ben Golus's ramp centred on the cutoff, `(a - cutoff) / fwidth(a) + 0.5`, which keeps the alpha test's edge and only
anti-aliases it. The shadow map keeps the alpha test at the material's cutoff (three substitutes a fixed 0.5 for an A2C
material in its depth pass; the material reports `alphaToCoverage` false while the shadow map renders).

| stage `after6` vs `before` | start, all foliage | palm view, all foliage | far grass |
|---|---|---|---|
| before | 131,126,79 · h54 s0.40 v0.51 | 115,117,72 · h62 s0.38 v0.46 | 167,173,121 · h67 s0.30 |
| after 6 | 140,135,86 · h55 s0.39 v0.55 | 122,124,79 · h63 s0.36 v0.49 | 172,173,112 · h61 s0.35 |

The far grass reads as a field instead of scattered specks (`fargrass`), leaf and frond edges are smooth. The foliage
means rise a little: anti-aliased edges now mix with the bright sky / gravel behind them. The start view's auto exposure
moved 7.33 -> 6.51 with all three items (A2C and the variation off: 6.54, so neither is the cause; the denser grass and
foliage of 6a and the item 3 term are).

**5. Per-plant variation + inner-canopy darkening** (`?leafvar=0` off, `?leafvar=<k>` scales). A hue rotation of up to
+-5.7 degrees and a value jitter of +-8 % per plant, from a pcg3d hash of the plant's pivot (instance x node origin, in
centimetres: deterministic and stable under instance reordering), and the INDIRECT light darkened toward the plant's
base, to 65 % at the base (1 - 0.35 x depth^2; depth = 1 - the height fraction within the mesh's bounds, a Uint8 vertex
attribute). The sun is left alone: its shadow map already darkens the inner canopy. Merged meshes (many plants, one origin)
are skipped. `foliage.js` `LEAF_VAR`.

| value of all foliage | start | palm view | far-grass view |
|---|---|---|---|
| after 6 | 0.55 | 0.49 | 0.51 |
| after 5 | 0.53 (-3.6 %) | 0.48 (-2 %) | 0.49 (-4 %) |

Hue and saturation within 1 degree / 0.01. An AO of 0.45 measured -5.5 % at the start view: 0.35 shipped.

**3. Light through the leaf** (`?leaflight=0` off, as before). UE's two-sided foliage shape (`TwoSidedBxDF`) instead of the
constant 0.35 x saturate(-N.L): `T x saturate((-N.L + 0.5) / 1.5^2) x (1 + 3 pow(saturate(V . -L), 6))`, T the transmittance
per class (grass 0.6, leaves 0.5, impostor cards 0.3; by material name). Seen from the side, a back-lit leaf gets 0.33 (the
old 0.35); looking into the sun through it, 4x that; the grazing terminator gets some light (the wrap). Same place as
before: three's directional loop, with the sun's shadow.

| | palm view, palms | palm view, other foliage | start, all foliage | far-grass, all foliage |
|---|---|---|---|---|
| after 5 | 112,121,67 · h70 s0.44 v0.47 | 126,124,86 · h57 s0.32 v0.50 | v0.53 | v0.49 |
| after 3 | 115,123,71 · h69 s0.42 v0.48 | 137,133,89 · h55 s0.35 v0.54 | v0.54 | v0.51 |

The fig's back-lit leaves toward the sun turn warm and brighter; the palms in the palm view barely change (their fronds
there face the sun or sit in shadow). Still short of the UE fronds (h42 s0.67 v0.54): cause 1 (the sky veil) is what holds
the colour back, plan item 2.

Tests: `tests/alpha_mips.test.mjs` (coverage within 1 % at every level, bilinear and texel counts, cutoffs 1/3 and 0.5,
and a plain chain thinning on the same texture), `tests/foliage_light.test.mjs` (the through-light's shape, the jitter
deterministic / bounded / zero-mean, the AO attribute, A2C on / off and the shadow pass).

Not covered: the WebGPU path (`?post=`, `lightmap_node.js`) keeps the old foliage look (no A2C, variation or new term).
Nothing of 6b / 5 / 3 was looked at on a Quest.

### Plan item 2 (2026-12-12; `viewer/plant_ambient.js`, `probes.js`, `lightmap.js`): occluded plant ambient

`?plantamb=0` restores the `after3` look (measured: identical region means in all three views). Viewer only, no re-export.

- **Probe SH per plant.** An `InstancedMesh` (Serre: 5 grass / weed / clover meshes of 507-508 instances, plus small
  groups) used to get one SH, the mean of up to 64 of its instances. Each instance now gets its own band 0 (the mean
  irradiance) from the probe grid; the mesh's SH keeps the shape (bands 1-2). One instanced `vec4` per plant
  (`wsPlantAmb`: rgb = the instance's band 0 over the mesh's, clamped 0.25-4, x the visibility; a = the mixing weight); a
  plain mesh gets the same as a uniform. 2756 plants in 207 meshes on Serre.
- **Visibility from the baked floor.** From each plant's bounds (centre in x / z, 0.3 m above its lowest point) a ray
  straight down finds the first lightmapped surface (three-mesh-bvh on the lightmapped meshes whose bounds the ray crosses;
  per instance for instanced copies, per vertex entries for merged meshes); one Points draw decodes that texel of every
  plant at once (UE's HQ decode with the directional term on the surface's normal) into a float target, read back once.
  The ratio floor / (the probes' SH on the same surface, same normal) is divided by the same ratio measured under the
  probes (they stand in open cells: the "open room"), clamped to [0.3, 1] (`PLANT_AMB.visMin`: no plant black; a dense
  canopy still gets bounce the floor reading cannot see) and averaged with neighbours within 0.5 m. Serre: 2724 of 2756
  plants hit a floor (the rest keep 1), the open ratio is 0.497 (median of 16 probes; the probes' own ratios spread 0.08 -
  6.0: sun patches and tree shade under the "open" cells), visibility p10 0.41, median 1.0, 117 plants at the 0.3 floor.
- **UE's capture mixing** on the probe reflection: weight = the plant's baked level over the capture's average brightness,
  both band 0, faded in by roughness 0.1 -> 0.3 as UE; the baked level = probe band 0 x visibility x the open ratio
  (the bake is about half the runtime probes' level here). Capped at 1. `leafspec` defaults to 1 (an override now).
  Tried first: the mixing at the probes' level (no open ratio): the open plants' weight came out ~1, more sky veil than
  the 0.25 stopgap (palm view palms saturation 0.42 -> 0.34); dropped.

| region, pinned exposure | after3 | after2 (shipped) | `?plantamb=bake` |
|---|---|---|---|
| start, palms | 128,137,72 · h68 s0.47 v0.54 | 128,134,78 · h66 s0.42 v0.53 | 109,109,66 · h59 s0.40 v0.43 |
| start, other foliage | 130,119,72 · h49 s0.44 v0.51 | 121,108,66 · h45 s0.46 v0.48 | 103,88,52 · h43 s0.50 v0.40 |
| start, grass | 178,178,118 · h60 s0.34 v0.70 | 138,138,85 · h60 s0.38 v0.54 | 115,112,68 · h56 s0.41 v0.45 |
| palm view, palms (UE 137,110,45 · h42 s0.67 v0.54) | 115,123,71 · h69 s0.42 v0.48 | 94,96,56 · h64 s0.42 v0.38 | 81,80,49 · h58 s0.40 v0.32 |
| palm view, other foliage | 137,133,89 · h55 s0.35 v0.54 | 132,127,91 · h52 s0.31 v0.52 | 126,118,84 · h48 s0.33 v0.49 |
| far-grass view, palms | 110,120,62 · h70 s0.48 v0.47 | 89,94,49 · h66 s0.47 v0.37 | 76,75,42 · h59 s0.45 v0.30 |
| far-grass view, grass | 180,179,119 · h59 s0.34 v0.71 | 129,130,79 · h61 s0.39 v0.51 | 104,103,62 · h58 s0.41 v0.41 |
| far grass (rect) | 171,170,108 · h60 s0.36 v0.67 | 137,139,87 · h62 s0.37 v0.54 | 118,115,70 · h57 s0.40 v0.46 |

What it does on screen: the grass and the plants under trees and decks sit in their shade (grass value 0.70 -> 0.54 at the
start view: the brightest, most washed region before), the inner bushes darken, the hue moves a few degrees warmer
everywhere. What it does not do: **the palms do not get to UE's colour.** Hue 69 -> 64 (UE 42), saturation unchanged at
0.42 (UE 0.67), and darker at the pinned exposure (v 0.48 -> 0.38). The fronds' texture itself is h63 s0.61, so UE's
h42 is most likely the golden-hour sun (3200 K) outweighing the ambient on the fronds (not measured in UE); here the
ambient (bluish probe SH) still dominates where the shadow map leaves the fronds unlit. `?plantamb=bake` (the plants' diffuse ambient at the bake's level
too) goes further in hue (58) and darker; not the default: it changes the level of every plant at once, on one scene's
calibration. The start view's auto exposure: 6.51 -> 6.89 (`bake`: not measured). Draw calls and triangles unchanged
(402 / 2.87 M).

Load-time cost (Serre, the RTX desktop, headless Chrome): the visibility pass 226 ms (rays incl. the BVH builds 90 ms,
the GPU decode + read-back 12 ms, the probes' SH at 2746 floor points 118 ms), the per-instance values +5 ms (they reuse
the band 0 the pass read; 47 -> 52 ms for the whole `attachIrradiance`). One `vec4` varying and a few ALU per foliage
pixel; one extra instanced attribute per instanced plant mesh.

Doubts: the open ratio rests on the probes' floors (16 points, spread 0.08-6.0); a scene whose probes all stand in shade
would brighten every plant's visibility to 1, one with probes in sun patches would darken the plants. A tall plant reads
the floor under its own canopy, so its crown gets its own shade (the palms above), not the sky it sees. A plant moved by
grab.js keeps its load-time visibility; a lighting scenario re-evaluates the probes' part but keeps the real bake's
visibility. Lighting layers (lamps) are not in the floor reading (the base bake only). Not looked at on a Quest. The
WebGPU path (`?post=`, `lightmap_node.js`) keeps the per-mesh SH and the full reflection.

### Plan item 4 (2026-12-12; `viewer/canopy.js`, `lightmap.js`): canopy normals

`?canopy=0` restores the item 2 look (measured: the same shader text, `tests/canopy_normals.test.mjs`; on screen
`base4`). Viewer only, WebGL path; no re-export.

- **The canopy** of a plant = the bounds of its leaf primitives in the mesh's local frame (a multi-primitive glTF mesh: the
  union of its leaf primitives, so a tree with leaves + fruit has one canopy); per instance through the instance matrix.
  Leaf = a foliage material (`isFoliage`) that is a cut-out or two-sided and whose name is not bark (`Bark`, `Trunk`,
  `Branch`, `Stem`, `Root`): on Serre **every** foliage material is MASK + two-sided, bark included (97 of 97), so the flags
  alone would have bent the trunks. Merged meshes (one bounds for many plants) are skipped.
- **The normal**: the ellipsoid's, `(p - c) / h^2` (each half extent at least 1/4 of the largest), computed once at load
  per geometry into a normalized Int8 vec3 attribute (`wsCanopyN`, 3 bytes a vertex; 100 leaf geometries on Serre), turned
  to view space per vertex as three turns its own normal. In the fragment: `bent = normalize(mix(card, canopy, w))`, card =
  the face-flipped vertex normal, then the normal map's detail is carried over by the shortest rotation card -> bent
  (Rodrigues), so the relief keeps its full strength in every direction (adding the map's offset instead flattened the
  relief along the bend: caught by the test).
- **Weight per class**: trees, bushes, palms 0.6; grass 0 (measured: 0.3 with the clump's normal half toward world up moved
  the grass by +0.01 in value and nothing else; blades have no volume to show); impostor cards and bark none.
- **Only where the canopy faces the viewer**: `w x smoothstep(-0.1, 0.4, canopy . V)`. Measured without it first: in the
  palm view (looking up into a tree toward the low sun), the far side's leaves, whose BACKS the viewer sees, became
  sun-facing fronts: other foliage 133,127,91 · s0.31 v0.52 -> 173,165,135 · s0.22 v0.68, the tree pale and washed. With
  the fade 135,128,91 · s0.32 v0.53. A looser fade (-0.3, 0.1) measured between (s0.30 v0.57, washing visible at the
  bottom of that tree) for a little more volume (start C 0.44 instead of 0.38); not shipped.
- **What sees the bent normal**: the probes' SH (bands 1-2 of the plant ambient, item 2: the point of it), the fill, and
  the sun in three's directional loop (so also its small direct specular: three computes both from one normal).
  **What keeps the card**: the light through the leaf (item 3; transmission is one thin leaf's angle to the sun, and with
  the canopy normal the whole shade half would glow and undo the volume; the shadow map already says which leaves the sun
  reaches) and the probe reflection (direction, the specular occlusion's N.V, three's energy terms): a glint is per leaf,
  and the ellipsoid's grazing silhouette would put a Fresnel rim of sky around every tree, the veil item 2 took off.

Volume, C per plant (definition above), `base4` (`?canopy=0`) -> `after4`:

| view | plants (largest first) | C per plant, base4 | C per plant, after4 | weighted mean |
|---|---|---|---|---|
| start | `Growth_1_22`, `Growth_1_8`, `Growth_1_2` (trees) | 0.36, 0.16, 0.21 | 0.46, 0.30, 0.37 | **0.255 -> 0.379** |
| far-grass | `Cat_palm_1_2`, `Growth_1_22`, `Tropical_palm_1_12`, `Growth_1_2`, `Growth_1_10`, `Tropical_palm_1_11` | 0.23, 0.41, -0.19, 0.12, 0.16, 0.07 | 0.17, 0.50, -0.20, 0.17, 0.19, 0.09 | 0.174 -> 0.165 |
| palm (toward the sun) | 5 palms, 2 bananas | -0.10, 0.19, 0.25, -0.09, 0.03, -0.16, -0.27 | -0.13, 0.15, 0.38, 0.02, 0.01, -0.09, -0.22 | -0.015 -> 0.008 |

Other weights (same method; `canopy=<k>` or the fade): w 0.8 start 0.417, far-grass 0.165, palm 0.011, grass value +0.02 to
+0.05 (its 0.8 too); without the view fade w 0.6 start 0.519, far-grass 0.250, palm 0.094 (and the wash above), w 0.4
0.420 / 0.199 / 0.063.

Regions at the pinned exposure (7.1295), `base4` -> `after4`:

| region | base4 | after4 |
|---|---|---|
| start, palms | 128,134,78 · h66 s0.42 v0.53 | 123,130,71 · h67 s0.46 v0.51 |
| start, other foliage | 122,108,66 · h45 s0.46 v0.48 | 117,103,59 · h46 s0.49 v0.46 |
| start, grass | 138,138,85 · h60 s0.38 v0.54 | 138,138,85 · h60 s0.38 v0.54 |
| palm view, palms | 94,96,56 · h64 s0.42 v0.38 | 92,96,54 · h65 s0.43 v0.38 |
| palm view, other foliage | 133,127,91 · h52 s0.31 v0.52 | 135,128,91 · h51 s0.32 v0.53 |
| far-grass view, palms | 89,94,49 · h66 s0.47 v0.37 | 87,92,47 · h66 s0.49 v0.36 |
| far-grass view, other foliage | 118,107,68 · h48 s0.42 v0.46 | 118,108,66 · h49 s0.44 v0.46 |
| far-grass view, grass | 129,130,79 · h61 s0.39 v0.51 | 129,130,79 · h61 s0.39 v0.51 |

On screen: the trees of the start view get a darker shade side and lower crown and a brighter sun side (C +0.10 to +0.16
per tree), the palm at the right of the start view a shaded left half; a little more saturation (+0.03) and a little
darker on average (the shade side loses more than the sun side gains). The palms in the palm and far-grass views barely
change: their fronds are long, thin and mostly seen edge-on or against the sun, where the fade hands them back to the
card. The effect is modest by design; trees read as more of a volume in the start view, not dramatically so. The start
view's auto exposure 6.89 -> 6.97. Draw calls and triangles unchanged (402 / 2.87 M at the start). Shots:
`<Project>\WebShip\three\shots\20261212-vegplan\{base4,after4}\{start,palm,fargrass,auto}\00_start.png` (`auto` = the
start view at its own exposure).

Cost: one Int8 vec3 attribute per leaf vertex (Serre: 750,902 vertices in the leaf primitives of `scene_c`, 2.3 MB), computed at load in 34 ms (100 geometries); per vertex a
mat3 and two normalisations; per leaf pixel a mix, a smoothstep and one rotation (about 20 ALU). One extra program per
foliage variant (cache key `-cn`).

Doubts: the measure splits a plant by a straight line through its bounds' centre, so a lopsided crown or a plant half
hidden counts its visible part only; the palm view's plants sit across the sun direction and their C swings in sign with
little meaning. Looking up from under a canopy is still the weak case (the fade helps; a looser fade washes it). Palm
fronds: a palm's canopy is a flat wide disc, the ellipsoid gives the fronds' tips an outward normal, which is right, but
the measured change is small. Direct specular follows the bent normal (not separated from three's RE_Direct). A plant
moved by grab.js keeps its canopy (the attribute is in its own frame: correct). Not looked at on a Quest. The WebGPU path
(`?post=`, `lightmap_node.js`) has no canopy normals (`?canopy` is forced off there).

### Plan item 7, export half (2026-12-12; `impostor_bake.mjs`, `viewer/impostor_math.js`, `viewer/instance_clusters.js`)

This step writes the atlases and their contract, and gives the viewer the cluster split (the viewer half below draws them). Nothing in `scene_c` that existed before is changed: the step only adds `scene_c/impostors/` and
`scene_c/impostors.json` (and compress re-creates `scene_c`, so the step runs after it).

**Survey of Serre's `scene_c`** (`node impostor_bake.mjs <Project> --survey`): 4.51 M triangles placed in all, 1.58 M of
them foliage, in 56 species (a species = meshes with identical decoded geometry, indices and material names: the nine
`Tropical_palm_1_*` meshes are one species with 12 placements). Start-view numbers below: the placements whose bounding
sphere touches the viewer's 75 degree frustum from the PlayerStart eye (1.7 m), and the screen area those spheres cover at
1920 x 1080 (an upper bound of the overdraw, not a measurement on screen).

| | triangles x placements | radius | start: nearest / median | start: in view, area |
|---|---|---|---|---|
| grass, 5 instanced species (`Tall_grass_01/04`, `Long_grass_04`, `Weed_03`, `Clovers_01`) | 734 k (230-388 per clump x 507-508) | 0.19-0.83 m | 2.2-3.1 m / 18 m | 188-199 clumps each (~277 k triangles), 1.6 Mpx |
| trees (`Growth_*`, 21 species) | ~700 k; one tree (`Growth_2_2`) 136 k on its own | 2-7.7 m | 5-26 m | 1-2 each; `Growth_1_8` 1.3 Mpx, `Growth_1_14` 1.0 Mpx (5 m away) |
| palms, ferns, shrubs, small plants (30 species) | ~150 k | 0.3-2.7 m | 4-21 m | a few each, < 0.2 Mpx each |

So at the start the grass dominates the triangles in view (thousands of small instances, one InstancedMesh per species,
each spanning the greenhouse), and the nearby trees dominate the overdraw. Three merged meshes of plants
(`merge_static.mjs`, `extras.wsSources`) are not species: one mesh, many plants, one origin.

**The bake.** Per species, in headless Chrome (puppeteer-core, as `tests/visual/shots.mjs`), three's own GLTFLoader on
`scene_c/scene.gltf` (KTX2 + meshopt, so mesh and node indices are the viewer's), one mesh decoded at a time (the glTF's
scene list is emptied before parsing). 8 x 8 views of 128 px (1024 px atlases), rendered at 2x and box-filtered down
(anti-aliased silhouette; colour weighted by coverage), colour dilated 4 texels past the silhouette inside its own cell then
a flat fill, coverage-preserving alpha mips (`alpha_mips.mjs`, at the impostor's cutoff 0.5), 6 levels (down to 4 px cells:
a level never mixes two cells), KTX2 UASTC + zstd 18 with `ktx create` (albedo sRGB with RDO as compress does; normal
linear, no RDO). Captured unlit: albedo = base colour x colour map; normal = the plant-space geometric normal, flipped
toward the camera on a back face, depth in its alpha. Default selection: the 24 species with the most triangles x placements,
at least 4000 of them and a radius of at least 0.3 m (`--max-species`, `--min-worth`, `--min-radius`, `--only`).

| Serre_GRP01, 2026-12-12 | |
|---|---|
| species baked / atlases | 24 / 48 (albedo + normal), 1024 px, 8 x 8 views |
| bytes added to `scene_c` | 18.65 MB (0.47-1.06 MB a species; `scene_c` 200 -> 211 MB with the step's files) |
| time | 45 s (read 0.4 s, render 13 s, encode 33 s); the first version, which dilated over the whole empty cell, took 76 s for 26.2 MB |
| coverage (texels kept at 0.5) | grass 1.6-2.8 %, trees 6-25 %, palm 16 % |
| suggested switch (`switch_m`) | grass 3-8.5 m, palm 14.6 m, ferns / shrubs 6-9 m, trees 20-78 m |

Checked by eye (`--png <dir>` writes level 0 as PNG, plus a copy on grey; the KTX2 transcoded back with `ktx extract`):
the palm, tall grass and a `Growth_1_17` tree. Silhouettes and leaf cut-outs are clean, the border ring is side views and
the centre the view from above, as the layout says; no dark rim on grey at level 0 or level 3 (16 px cells).

**The cluster split for culling** (`viewer/instance_clusters.js`, pure, no three import). Serre's five grass
InstancedMeshes have one bounding sphere of 37-38 m radius each (never culled); with the defaults (k-d median split, at most
64 instances, at most 12 m across) each becomes 21-22 clusters of 8-32 clumps, radius 2.8-9 m, in under 2 ms.

#### The `impostors.json` contract (version 1)

`scene_c/impostors.json`; paths relative to `scene_c`. Top level: `version` 1, `layout` `"hemi-octahedral"`, `frame`
`"gltf-metres"`, `conventions` (the file that defines them: `viewer/impostor_math.js`), `alpha_cutoff` (0.5: the impostor's
own test, not the plant's), `switch_rule` (`texelPx`, `screenPx`, `fovDeg`: how `switch_m` was computed), `source`
(`scene.gltf`), `source_sha1`, `created`, `species`. Per species:

| key | meaning |
|---|---|
| `id` | file-safe name (the prototype mesh's, lower case) |
| `albedo`, `normal` | the two KTX2 atlases: albedo sRGB RGBA (alpha = coverage); normal linear RGBA = plant-space normal x 0.5 + 0.5, alpha = depth01 |
| `grid`, `cell_px`, `atlas_px`, `levels` | N x N frames of `cell_px`, atlas `grid x cell_px` square, mip levels in the file |
| `center`, `radius`, `half` | plant-space centre and radius of the bounding sphere (metres); each frame spans `[-half, +half]` on its right and up axes |
| `geometry_to_plant` | 16 numbers, column-major: glTF mesh geometry -> plant space. Plant space = the world axes of the species' first placement, origin at its pivot |
| `meshes`, `mesh_indices` | the glTF meshes this species replaces (names and indices in `scene.gltf`; all share one geometry) |
| `nodes` | the glTF node indices that place them (an instanced node counts once; its instances are placements) |
| `materials`, `placements`, `triangles` | for reports: material names, placements in the scene, triangles per placement |
| `switch_m` | suggested mesh -> impostor distance for one placement of the prototype's size: where one atlas texel covers `texelPx` screen pixels (1.5 of 1080 at 60 degrees) |
| `coverage`, `bytes` | fraction of texels kept at the cutoff; the two files' size |

The frame conventions (all in `impostor_math.js`, used by the bake, tested in `tests/impostor_bake.test.mjs`):

- A placement with world matrix `W` (three: `object.matrixWorld`, times `instanceMatrix` for an instance) draws the
  impostor with `plantToWorld = W x inverse(geometry_to_plant)`; its centre is `plantToWorld x center`, its size scales
  with that matrix (instances carry their own scale). The node is found through GLTFLoader's
  `parser.associations.get(object).nodes`; a node whose `json.meshes[mesh_indices[k]].name` is not `meshes[k]` means
  the file is stale (skip it).
- The view direction is FROM the centre TOWARD the camera, in plant space (`inverse(plantToWorld)` applied to the camera
  position, minus `center`, normalised). `hemiOctEncode` -> uv in [0, 1]; frames sit at the grid points uv = (i, j) / (N - 1),
  so the outer ring of cells is the horizon and the centre straight above; `nearestFrame` picks one, `frameWeights` the
  three to blend (weights sum to 1). Below the horizon folds onto it.
- Cell (i, j) = column i from the left, row j from the top of the image (texture v = image y / height, three's KTX2
  textures are not flipped). Inside a frame the camera's right / up are `frameBasis(dir)`; a cell pixel (s, t), t from
  the top of the cell, is the plant-space point `framePoint(s, t, depth01, center, dir, half)`.

The cluster API (`viewer/instance_clusters.js`):

- `clusterInstances(count, matrices, { baseMatrix?, localBounds?, attributes?, method: 'kd' | 'grid', maxInstances: 64,
  maxExtentM: 12, cellM: 8, axes: 'xz' })` -> `[{ indices: Uint32Array, matrices: Float32Array, attributes: { name:
  { array, itemSize } }, bounds: { min, max }, center, radius }]`. Matrices column-major, 16 per instance (three's
  `instanceMatrix.array`); `baseMatrix` = the mesh's world matrix (bounds come out in world space); `localBounds` = the
  geometry's box (the bounds then hold whole members, not only pivots). Every attribute is copied by index, its typed-array
  type kept. Every instance lands in exactly one cluster; clusters are ordered by their first index.
- `clusterInstancedMesh(mesh, opts)`: the same on a three InstancedMesh, duck-typed: every geometry attribute flagged
  `isInstancedBufferAttribute` and `instanceColor` are carried; call `updateMatrixWorld` and `computeBoundingBox` first.

Doubts and what is not done:

- **The switch distances do not fit Serre's trees.** At 128 px cells a tree's texel is 4-12 cm, so the 1.5 px rule puts the
  switch at 20-78 m, past most of the greenhouse (the trees are 5-26 m from the start). Grass (3-8.5 m against a median of
  18 m) is where the impostors would change the frame. Trees need 256 px cells (4x the bytes) or a looser rule, judged on
  screen; `switch_m` is a suggestion and `switch_rule` says how it was made.
- **Grass impostors are thin.** Blades are narrower than a texel of a 1 m frame at 128 px, so the atlas keeps 1.6-2.8 % of
  its texels; whether a far impostor field matches the mesh field's coverage is not measured (the ID-mask method above
  can do it once the viewer draws them).
- **Unlit, no normal maps, no wind.** The normal atlas is the geometric normal (leaf normal maps are not baked in), the
  albedo has no per-plant variation (`?leafvar`) and the impostor will not sway; the viewer step decides what to carry over.
- **Bounding sphere frames.** The sphere is around the box centre, so a tall narrow tree uses about 2/3 of its cell's
  width; a per-axis frame would fit tighter at the cost of a second size in the contract.
- **Tilted prototypes.** Plant space takes the first placement's world axes, so a plant placed tilted is captured tilted
  (the palm prototype: its top views sit off the atlas centre). Correct for every placement through `plantToWorld`, but the
  horizon ring then is not that plant's own side view.
- **Not covered:** the HD tier (`scene_c_hd`), the WebGPU path, merged plant meshes, and anything on a Quest.

### Plan item 7, viewer half (2026-12-12; `viewer/impostors.js`, wired in `main.js`)

`?imp=0&clusters=0` is the viewer before item 7 (nothing is touched). WebGL path only: the WebGPU path (`?post=`) has
neither (a stated gap). Viewer only, no re-export.

**Clusters** (`?clusters=0` off). Every foliage InstancedMesh with more than 16 instances whose pivots span more than 12 m is
drawn as k-d clusters of at most 64 instances / 12 m (`instance_clusters.js`), one InstancedMesh each with its own bounding
sphere. Serre: the 5 grass / weed / clover meshes -> 107 clusters, 7 ms at load. The source InstancedMesh stays in the scene,
hidden, so everything keyed on it keeps working: the lightmap entries, probes.js's per-mesh SH and its onBeforeRender material
swap (a cluster forwards it), plant_ambient.js's `wsPlantAmb`. A cluster draws with the source's material (a getter), shares
its vertex data, and copies the source's per-instance attributes (every instanced attribute, `instanceColor`) BY INDEX from
the source whenever it writes its list, so a re-evaluated attribute (a lighting scenario bumps `wsPlantAmb.version`) is
copied again. Item 5's jitter comes from the pivot (the instance matrix, carried), item 4's canopy and item 5's base AO are
vertex attributes (shared). **Checked on screen: `?imp=0` against `?imp=0&clusters=0` gives the same region means to the
hundredth of a level (all regions, all three views) and the same grass coverage** (runs `clus` / `base7` below).

**Impostors** (`?imp=0` off, `?imp=<k>` x every switch distance, `?impgrass=0|1`, `?impblend=1`). Per species of
`impostors.json`, past `switch_m` a placement is one camera-facing quad sampling the hemi-octahedral atlas:
- **Frames:** Brucks's 3-frame blend (`frameWeights`, chosen per instance in the vertex shader; each frame's cell coordinates
  projected from the quad's plane), colour / normal / depth blended by weight x coverage. Chosen over the nearest frame with a
  dither (`?impblend=1`, one fetch per atlas instead of three) because the nearest frame pops as the head moves; measured the
  3-frame blend costs no more on the desktop (below) and its coverage is closer to the meshes' (the nearest frame keeps more
  alpha: far-grass +20 % coverage, +39 % in the rect). No parallax: the depth atlas is used to rebuild each pixel's point.
- **Lit like the plant.** The impostor material is a copy of the plant's own lit leaf material (`makeImpostorMaterial`: its
  program pieces and its uniforms by reference): the per-mesh probe SH, the probe and its box, the sun and its shadow map, the
  item 3 light through the leaf (the plant's transmittance, not the old card class), item 2's per-plant ambient + capture mixing
  (`wsPlantAmb` per instance, copied from the source), item 5's colour jitter (the same pivot hash: the impostor's instance
  matrix is the source's x inverse(geometry_to_plant), whose translation is the pivot). Changed: the colour = the albedo atlas,
  the normal = the normal atlas (plant space -> view per pixel, the cofactor of the instance matrix: any instance scale), and the
  depth atlas rebuilds the pixel's plant-space point, which feeds item 5's base darkening (its height in the plant), item 4's
  canopy normal (the same ellipsoid around the same leaf bounds, so trees keep their volume across the switch) and the **sun's
  shadow lookup** (read at the rebuilt point with the normal offset toward the sun: the quad's own plane through the plant's
  middle lies inside the plant's own shadow). Alpha test at the contract's 0.5 + the same A2C ramp as the meshes (MSAA).
  Impostors cast no shadow: the frozen shadow map holds the full meshes.
- **Switch:** a dithered cross-fade over 20 % of the switch distance (at least 0.5 m) centred on it, from the head-to-pivot
  distance: the mesh keeps a pixel where interleaved gradient noise of `gl_FragCoord` >= f, the impostor where it is < f, so the
  two always cover complementary pixels (no hole, no double), and f is a function of the distance only (no hysteresis, no
  state). Tested (`tests/impostors.test.mjs`): exactly one side per pixel at every f, the impostor's share = f.
- **Meshes past the band are not drawn:** per instance their vertices leave the clip volume in the vertex shader (always:
  correctness), and once the frozen shadow map is drawn the cluster lists are rebuilt without them (cost) when the head has
  moved 0.5 m; the lists are conservative by 1 m so the shader's exact test does the rest. Rebuild 0.1-1.7 ms (CPU, desktop,
  only on a move). Plain placements (trees, palms, ferns: one node each) are hidden / shown whole. One impostor InstancedMesh per
  (species, instanced source) with the union of its clusters' lists (one draw), one per plain placement (its own material:
  its own SH). Until the shadow map is frozen, and while a lighting scenario redraws it and the probes (`hold`), every mesh
  instance is drawn (the shaders alone switch, or no impostor at all while holding).
- **VR:** the quad faces the HEAD (the XR camera's centre between the eyes, taken in `scene.onBeforeRender` after three's XR
  camera update), not each eye, so both eyes see one quad and one frame blend (no stereo mismatch); the fade and the lists use
  the same point. Multiview: one uniform for both views. Not looked at on a Quest.
- **Stale files:** a species whose `json.meshes[mesh_indices[k]].name` is not `meshes[k]`, or whose nodes do not place those
  meshes, is skipped (`checkSpecies`); so is everything with `?irr=0` (the impostor needs the plant's per-mesh SH material).
- Loading: clusters at once; `impostors.json` + the atlases after the fade-in, in the background (Serre: the 20 non-grass species,
  the plants draw as meshes until they are in).

**Defaults: impostors for the trees, palms, ferns and shrubs (20 species, `switch_m` 5.9-78 m); NOT for the grass and clover (4
species: grass by name, clover added as ground cover): `?impgrass=1` turns them on.** Judged on screen (crops of the far-grass and start views, the grass in the band 3-8.5
m): the grass impostors read as discrete dark-green clumps and blots on the gravel where the meshes are a fine, wispy field of
thin blades (the clovers 5-10 m away worst: dark smudges). By the numbers the field's coverage is kept (fractional ID-mask
coverage, alpha test, far-grass view: 9843 px against 10126, -3 %; in the far rect 6491 against 5868, +11 %) and the grass
mean colour moves by 2-5 levels (135,134,81 h59 s0.40 v0.53 against 130,130,79 h61 s0.39 v0.51), but the texture is wrong: a 1 m
frame at 128 px cannot hold a blade, so the coverage-preserving mips turn each clump into a solid blob, and its rebuilt point
sits in the clump's own shadow more often than the blades' tips do. On the desktop they also cost more than they save (far-grass
GPU 0.75 -> 1.00 ms median). Not shipped as the default: a worse look.

Measured: Serre_GRP01, headless Chrome on the RTX desktop (ANGLE D3D11, 1280 x 720, MSAA), `wind=0&fx=0&adapt=0`, exposure
7.1295, 300 frames each after the load: CPU = `render()` returning (incl. `veg.update`), full = render + a 1 px read-back (waits
for the GPU), GPU = `EXT_disjoint_timer_query_webgl2`. **Desktop numbers: the Quest is not measured.**

| view | run | draws | triangles | CPU ms med / p90 | full ms med | GPU ms med / p90 |
|---|---|---|---|---|---|---|
| start | base7 (`imp=0&clusters=0`) | 402 | 2.87 M | 2.5 / 2.9 | 3.3 | 0.62 / 0.93 |
| start | clusters only (`imp=0`) | 449 | 2.53 M | 2.3 / 3.0 | 3.0 | 0.68 / 1.65 |
| start | base7, repeated | 402 | 2.87 M | 2.1 / 2.3 | 2.7 | 0.55 / 2.07 |
| start | **default** (impostors without grass / clover) | 452 | 2.52 M | 2.4 / 2.7 | 3.0 | 0.65 / 1.02 |
| start | + grass / clover impostors (`impgrass=1`) | 422 | 2.22 M | 2.7 / 3.3 | 3.4 | 0.65 / 0.91 |
| palm | base7 | 193 | 1.74 M | 1.0 / 1.1 | 1.9 | 0.19 / 1.00 |
| palm | clusters only | 219 | 1.20 M | 1.2 / 1.5 | 2.1 | 0.16 / 0.47 |
| palm | **default** | 224 | 1.19 M | 1.3 / 1.9 | 2.1 | 0.16 / 0.78 |
| palm | + grass impostors | 214 | 1.05 M | 1.2 / 1.4 | 2.0 | 0.15 / 0.75 |
| far grass | base7 | 427 | 2.92 M | 2.3 / 2.6 | 3.0 | 0.71 / 1.08 |
| far grass | clusters only | 477 | 2.62 M | 2.4 / 2.8 | 3.1 | 0.75 / 1.16 |
| far grass | **default** | 485 | 2.59 M | 2.6 / 3.0 | 3.3 | 0.87 / 1.88 |
| far grass | + grass impostors | 453 | 2.27 M | 3.2 / 6.5 | 3.9 | 1.00 / 1.73 |
| far grass | + grass, nearest frame (`impblend=1`) | 453 | 2.27 M | 3.0 / 3.7 | 3.7 | 0.88 / 1.23 |

So: the clusters cut the triangles drawn by 12 % (start), 31 % (palm view: the grass behind the visitor culled) and 10 % (far
grass) for 26-50 more draw calls, frame time within the noise on this GPU (a repeat of one run moves by 0.4 ms; one start run of the
defaults read 3.9 ms CPU, its repeat 2.4). The tree / palm / fern impostors take 0.5-1 % more triangles off; the frame time on the desktop does not improve (the RTX is nowhere near vertex-bound; each plain placement's
impostor is its own draw and material). Whether they pay on the Quest's tiled GPU (vertex work saved vs alpha-tested quad
overdraw) is not measured: item 8.

Region means (ID mask with the real materials, alpha test; linear mean back to sRGB), `base7` -> default:

| region | base7 | default |
|---|---|---|
| start, palms | 123,130,71 · h67 s0.46 v0.51 | 123,130,71 · h67 s0.46 v0.51 |
| start, other foliage | 117,103,59 · h46 s0.49 v0.46 | 117,103,59 · h46 s0.49 v0.46 |
| start, grass | 138,138,85 · h60 s0.38 v0.54 | 138,138,85 · h60 s0.38 v0.54 |
| palm view, palms | 92,96,54 · h65 s0.43 v0.38 | 92,96,54 · h65 s0.43 v0.38 |
| palm view, other foliage | 135,128,91 · h51 s0.32 v0.53 | 135,128,91 · h51 s0.32 v0.53 |
| far grass, palms | 87,92,47 · h66 s0.49 v0.36 | 89,95,50 · h67 s0.47 v0.37 |
| far grass, other foliage | 118,108,66 · h49 s0.44 v0.46 | 118,108,66 · h49 s0.44 v0.46 |
| far grass, grass | 130,130,79 · h61 s0.39 v0.51 | 130,130,79 · h61 s0.39 v0.51 |

The grass is untouched by the defaults (the same coverage to the pixel: 10127 against 10126 far-grass, 16473 both at the start).
The far palms (past 14.6 m in the far-grass view) come out 2-3 levels brighter as impostors, the rest within one level.
**The switch on screen** (far-grass view, right edge: a palm in its band, ferns past theirs): colours carry across; the band's
screen door is visible as a fine stipple when looked for at 2x (no temporal AA to resolve it); a fern as an impostor at 10-12 m
is softer and a little flatter (less of its dark underside) than the mesh, which reads as distance blur, not as a pop. Shots:
`<Project>\WebShip\three\shots\20261212-vegplan\{base7,after7,after7grass}\{start,palm,fargrass}\00_start.png` (`after7` = the
defaults, `after7grass` = `impgrass=1`).

Doubts and what is not done:
- **The trees rarely switch in Serre** (20-78 m against a greenhouse of about 50 m): at the start view no tree is in or past its
  band; the ferns (9 m), the rhapis (5.9 m), boxwood (8.4 m) and the palms (14.6 m) are the impostors that actually draw. The
  tree path (canopy normal from the depth atlas, the per-pixel shadow) is tested for wiring, looked at only with `?imp=0.3`.
- **Grass impostors** need another atlas (more frames' texels per blade, or cards instead of a hemi-octahedral capture) before
  they can replace the field; off by default for that.
- **Seen from close** (`?imp=0.3`) an impostor is the 128 px frame: soft, and a grass clump loses its thin tall blades.
- Wind: the quad sways as one card from the template's wind code, the frames do not; at 9-78 m the sway is below a pixel.
- The box-projected probe position (`vWsPos`) of an instanced plant mesh is `modelMatrix x position` without the instance
  matrix (lightmap.js, before this item: every grass clump reflects as if at the mesh's origin); the impostor copies that to
  match the mesh rather than fix it here.
- A material shared by two species (only with `?irr=0`, where impostors are off) would take the first species' band.
- HD tier (`scene_c_hd`): the contract is read from `scene_c`; the stale-name rule decides whether its species apply.
- Not looked at on a Quest; the WebGPU path (`?post=`) has neither clusters nor impostors.

### Plan item 9 (2026-12-12; `Tools/editor/tm_refshots.py`, `webship/refshots.py`): UE reference views

Measure only: no viewer change. The first comparison of the web vegetation against Unreal **at the viewer's own cameras**;
before it, every UE number came from one editor screenshot (`ws_fx_2.png`) that matches no viewer view.

**Method.** `.\Tools\tm-step.ps1 -Project <Project> -Step refshots` (headless, read-only: the map the export reads,
intake `map`, is loaded and nothing is saved; one SceneCapture2D is spawned in the loaded world and destroyed). Per view:
the viewer camera's eye and direction (read from the running viewer after `placeOnFloor`, so the eye height is the
viewer's own; glTF -> UE as `(X, Y, Z) = 100 (x, z, y)`), roll 0, horizontal FOV 107.51 degrees (three's 75 degrees is
vertical, at 16:9), 1280x720, the static lighting as built, TemporalAA and MotionBlur off (one still, no history),
texture streaming off (every mip resident). Outputs in
`<Project>\WebShip\three\shots\20261212-vegplan\ue\<view>\`: `hdr.f32` (scene colour, linear float), `00_start.png`,
`ue_final.png`, `ue_map.png`, `basecolor.f32`, `depth.f32`, `view.json`; side-by-side sheets `ue\cmp_<view>.png` (viewer,
viewer `?plantamb=bake`, UE), the numbers `ue\compare_main.json` / `compare_plantamb_bake.json`. The viewer side (main
`6855c89`, fresh shots `viewer9\<view>\00_start.png`) was dumped by the same camera: the screen, linear float renders (as
shown, without the real-time sun, without any reflection), the albedo (colour map x colour, unlit, cut-out kept) and the
ID mask of "How it was measured" (palms / grass / other foliage).

- **Exposure.** `00_start.png` = UE's linear scene colour through **the viewer's own tone map** (three's
  `ACESFilmicToneMapping`, x 7.1295 / 0.6, sRGB; `Tests/test_refshots.py` holds the Python twin to `photo.js`'s bytes), so
  a difference against a viewer shot is light, not tone. This is exact, not a mapping: the capture's HDR is in absolute
  units (two manual exposures 4 stops apart read back the same values, x1.000), and the viewer's lightmaps decode to UE's
  scale. Cross-check: the viewer's own linear render through the same Python map lands within 1-3 levels of its screenshot.
  UE's own look is kept beside it: `ue_final.png` = UE's filmic tone curve at the same input scale (manual, bias
  `log2(7.1295 / 0.6 x 1.282)` = +3.93, physical camera off) and `ue_map.png` = the map's own setting. **There is no eye
  adaptation to match**: Serre's `WS_PostProcess` is unbound, manual exposure, bias +1.5, physical camera off (the table
  above says "eye adaptation": the editor shows a fixed exposure, 2.4 stops under the viewer's pinned one in input scale).
- **Alignment.** The ID masks are the viewer's (same camera = same pixels): UE's scene depth (planar, turned into distance)
  against the viewer's distance on solid non-foliage pixels has its best agreement at offset 0 of +-3 px in every view,
  median relative error 0.04-0.05 %. No UE ID pass was needed.
- **Light vs texture.** Per pixel, light = scene colour / base colour (UE: the GBuffer base colour; viewer: the albedo
  render). The base colours agree: median UE / viewer 0.89-1.04 on grass and palms (blue 1.26-1.32 on grass: the darkest
  channel of a yellow-green texture), 1.000 on the floor. So every difference below is light.
- **Sun estimate.** In each region, the mean light of its brightest 10 % minus its median light ("the sun as each renderer
  shows it", reflections off in the viewer), and the pixels where the viewer's real-time sun is at least 60 % of the
  pixel (the render without it).

**UE vs viewer, region means** (sRGB from linear means, h s v; the viewer tone map at 7.1295 on both):

| view, region | viewer (main) | viewer `?plantamb=bake` | **UE** | light UE / viewer, r g b (median, viewer without reflection) |
|---|---|---|---|---|
| start, grass | 138,138,85 · h60 s0.38 v0.54 | 115,112,68 · h56 s0.41 v0.45 | **102,95,75 · h46 s0.26 v0.40** | 0.36 0.32 0.26 |
| grass, grass | 115,115,67 · h60 s0.42 v0.45 | 96,92,52 · h54 s0.46 v0.38 | **76,67,30 · h49 s0.61 v0.30** | 0.57 0.42 0.28 |
| far-grass, grass | 129,130,79 · h61 s0.39 v0.51 | 104,103,61 · h58 s0.41 v0.41 | **97,92,75 · h45 s0.23 v0.38** | 0.35 0.33 0.27 |
| start, palms | 123,130,71 · h67 s0.46 v0.51 | 102,103,57 · h61 s0.44 v0.40 | **103,98,74 · h51 s0.28 v0.40** | 0.59 0.45 0.31 |
| palm, palms | 92,96,54 · h65 s0.43 v0.38 | 79,79,47 · h59 s0.41 v0.31 | **57,51,14 · h52 s0.75 v0.22** | 0.22 0.17 0.11 |
| grass, palms | 91,99,55 · h71 s0.44 v0.39 | 73,77,46 · h68 s0.40 v0.30 | **42,41,16 · h59 s0.61 v0.16** | 0.30 0.19 0.12 |
| far-grass, palms | 87,92,47 · h66 s0.49 v0.36 | 73,73,39 · h60 s0.47 v0.29 | **65,60,29 · h52 s0.55 v0.25** | 0.45 0.35 0.21 |
| start, other foliage | 116,103,60 · h46 s0.49 v0.46 | 100,85,48 · h43 s0.52 v0.39 | **119,104,74 · h40 s0.38 v0.47** | 0.84 0.86 0.80 |
| palm, other foliage | 134,128,91 · h51 s0.32 v0.53 | 128,119,85 · h47 s0.34 v0.50 | **75,71,57 · h48 s0.24 v0.29** | 0.17 0.15 0.10 |
| grass, other foliage | 121,118,67 · h57 s0.44 v0.47 | 100,94,54 · h52 s0.45 v0.39 | **66,59,23 · h50 s0.64 v0.26** | 0.24 0.18 0.12 |
| far-grass, other foliage | 120,110,68 · h49 s0.43 v0.47 | 108,94,56 · h44 s0.48 v0.42 | **102,89,58 · h42 s0.43 v0.40** | 0.69 0.62 0.50 |

Control, the lightmapped floor (the bottom band of the start, grass and far-grass views; the same lightmaps on both
sides): light UE / viewer 0.45-0.58 r, 0.49-0.63 g, 0.40-0.55 b as shown; 0.58-0.70 / 0.69-0.81 / 0.68-0.80 against the
viewer without its probe reflection; and with UE's SSAO off as well 0.63-0.77 / 0.75-0.89 / 0.74-0.88. So even where both
read the same bake, the viewer is ~1.2-1.6x brighter and a little redder: the probe reflection is a fifth to a quarter of
the viewer's floor, the rest is not explained here (a doubt below). The plants' gap is far larger than that.
**Since explained and fixed: the export's lightmap RGB is sRGB-encoded** ("Floor brightness: viewer vs UE" below).

Shaded light (the region's median, reflections off in the viewer) and the sun estimate, chroma as g/r, b/r:

| | UE | viewer |
|---|---|---|
| grass, median light (the ambient) | 0.050-0.063 r; g/r 0.78-0.83, **b/r 0.57-0.68** (warm) | 0.10-0.17 r; g/r 0.88-1.07, **b/r 0.84-1.23** (neutral to blue) |
| palms, median light | 0.018-0.075 r; g/r 0.70-0.81, b/r 0.36-0.66 | 0.07-0.14 r; g/r 1.05-1.18, **b/r 1.24-1.53** (blue) |
| floor, median light (lightmap) | g/r 0.87-0.90, b/r 0.77-0.83 | g/r 0.81-0.82, b/r 0.78 (the same chroma) |
| other foliage, brightest 10 % minus median (the sun) | g/r 0.53-0.61, b/r 0.23-0.36 | g/r 0.38-0.58, b/r 0.31-0.40 |
| grass, the same | 0.29-0.38 r; g/r 0.58-0.64, b/r 0.32-0.40 | 0.50-0.69 r; g/r 0.63-0.75, b/r 0.52-0.70 |
| palms, brightest 10 % | sun-warm: g/r 0.57-0.64, b/r 0.27-0.41 (grass view 0.84, 0.73: those palms are all in shade) | start / grass views: **sky-blue**, g/r 1.00-1.18, b/r 1.60-2.05 |
| the sun's colour as set (3200 K) | `MakeFromColorTemperature`: 1.679, 0.866, 0.325 (g/r 0.516, b/r 0.193), **luminance 1** | Tanner Helland fit (`kelvinToRGB`): 1, 0.477, 0.198 (g/r 0.477, b/r 0.198), luminance 0.568 |

**The sun is not the palm gap.** Its colour agrees within 8 % in g/r (the viewer's is slightly *redder*, which would move
the palms toward UE's hue, not away), and the brightest foliage pixels carry the same warm chroma on both sides where the
viewer's brightest are sun-lit (other foliage). What differs is the **shade**: UE's plant ambient (the volumetric lightmap,
Lightmass bounce) is warm (b/r ~0.6) and 2-3x darker than the viewer's (the probes' SH, b/r 0.84-1.53: the probes see the
sky through the glass); where the viewer's brightest palm pixels are sky-lit (start and grass views) they are blue, UE's
are sun-lit and warm. One unit difference does exist, the other way: UE normalises a colour temperature to luminance 1,
the viewer's `kelvinToRGB` to its largest channel, so the viewer's real-time sun on unlightmapped meshes (plants, people)
is 0.57x UE's at 3200 K. It is not what the screen shows (the viewer's sun-lit grass is already 1.5-2x UE's, whose grass
gets the sun through the volumetric lightmap: low resolution, shadowed by the canopy), so correcting it alone would push
the plants away from UE.

**Conclusion for item 9: a change is justified, and it is the plants' ambient, not a grass colour.** UE's grass is darker
(v 0.30-0.40 vs 0.45-0.54) and warmer (hue 45-49 vs 60-61) in all three views that show it; light, not texture. The
viewer's own `?plantamb=bake` (item 2: the plants' diffuse ambient scaled to the bake's level, 0.5 on Serre; built, not the
default) closes most of the value gap (grass v 0.45 / 0.38 / 0.41 against UE's 0.40 / 0.30 / 0.38; palms 0.40 / 0.31 /
0.30 / 0.29 against 0.40 / 0.22 / 0.16 / 0.25) and a quarter to a half of the hue gap (grass h 56 / 54 / 58, palms 59-68); it
overshoots on the start view's trees (other foliage v 0.39 against 0.47). The rest of the hue gap is the ambient's chroma:
with `bake` the light ratio stays bluest in blue (UE / viewer b about half of r), because the level is scaled but the
probes' sky-blue SH is kept.

Proposed (viewer; done since, "Plant ambient from the bake" below): (1) make `plantamb=bake` the default for the grass class at least (measured above);
(2) take the plants' ambient **chroma** from the baked floor under each plant, not from the probes: `plant_ambient.js`
already decodes that floor texel per plant (for the visibility, luminance only); keep its rgb ratio and scale the SH's band
0 to it (the floor's chroma matches UE's on both sides, b/r 0.78, against the probes' 0.84-1.53; UE's plants are warmer
still, b/r ~0.6). Unmeasured; one uniform per instance, no new texture. (3) Leave the sun's colour normalisation as it is
until the ambient is fixed; it is a real unit difference (0.57x) but fixing it first brightens the already too bright
sun-lit blades.

Doubts: (a) **the UE captures have no reflection term**: turning ReflectionEnvironment, ScreenSpaceReflections or Specular
off changes no pixel in a commandlet capture (all lights are static, so no direct specular either); either the reflection
captures are not loaded headless or they add nothing here. Hence the "viewer without reflection" column. (b) The
lightmapped floor itself reads 1.2-1.6x brighter in the viewer (above); unexplained, and it inflates every absolute ratio
(relative to the floor, the viewer's grass is still 1.9-2.9x too bright in g and b). **Explained and fixed** below. (c) UE draws more grass than the web
export (denser beds under the deck: the export culls), so a grass region partly covers different blades; the region means
are robust to it, single pixels are not. (d) UE's climbing wall in the palm and far-grass views renders black, the
viewer's bright: a separate lightmap question, outside the foliage masks. (e) The editor screenshot `ws_fx_2` (palm fronds
h42 s0.67 v0.54) is a close, sun-lit frond; the palm view's fronds measure h52 s0.75 v0.22 in UE: the hue direction
agrees, the value was that frame's, not the scene's.

#### Floor brightness: viewer vs UE (2026-12-12; cause found, fixed in the viewer)

**Cause: UE's glTF exporter writes the lightmap atlas with its RGB sRGB-encoded; the viewer read it as linear.** Both
halves are affected (coefficient 0's sqrt UVW and coefficient 1's directional SH); the alpha (LogL) is UE's own byte.
Measured with a refshots diagnosis (`WEBSHIP_REFSHOTS_DUMP_TEX=HQ_Lightmap0_1`: the atlas drawn 1:1 into a float target,
i.e. as UE's GPU samples it) against the same atlas in `scene_raw.glb`: on all 4.2 M texels of the 2048 x 2048 atlas,
UE's RGB = the sRGB EOTF of the exported RGB within 1.16 / 255 (mean 0.4 / 255), alpha identical (0 difference).

The arithmetic, start view pixel (1168, 568), gravel floor, entry scale (1.519, 0.667, 0.812, 6.366), add (0.976, 0.382,
0.188, -5.750), coefficient 1 scale (0.925, 0.504, 0.952), add (-0.454, 0, -0.481, 0.282):

| | exported bytes, read as linear (the viewer until now) | UE's texel (= sRGB-decoded export) |
|---|---|---|
| coefficient 0 / 1 bytes | (139, 249, 249, 169) / (187, 219, 187, 178) | (66, 241, 241, 169) / (127, 181, 127, 178) |
| L = 2^LogL - 0.0186 (alpha: the same) | 0.329 | 0.329 |
| UVW = rgb^2 scale + add | 1.428, 1.018, 0.962 | 1.078, 0.978, 0.913 |
| Directionality = dot(SH, (N.yzx, 1)), UE's shading normal (`WEBSHIP_REFSHOTS_NORMAL`, n.z 0.99) | 0.742 | 0.637 |
| light = L x Dir x UVW | 0.349, 0.249, 0.235 (1.53, 1.20, 1.23 x UE) | 0.226, 0.205, 0.191 |
| UE's rendered light (hdr / basecolor, SSAO off) | | 0.227, 0.208, 0.191 (within 1.4 %) |

Over all 767 gravel floor samples of the start, grass and far-grass views, UE's light / the decode is 0.674, 0.857, 0.846
from the exported bytes and **1.000, 1.000, 1.000** from UE's texels. The red is hit hardest because the 3200 K sun makes
the floor's UVW red-heavy (red byte high, where the sRGB curve departs most from the identity in UVW).

**Fix** (viewer only): the lightmap textures are uploaded as sRGB textures (`lightmap_decode.js`
`LIGHTMAP_COLOR_SPACE`, used by `lightmap.js` and `light_layers.js`): the GPU decodes RGB before filtering, as UE filters
its own linear texels, and keeps alpha as is; no shader change, no cost, KTX2 (BC7 / ASTC / ETC2 have sRGB forms) and PNG
alike, WebGL and WebGPU. `plant_ambient.js` reads the floor through the same textures, so its floor light follows.
Pinned by `tests/lightmap_srgb.test.mjs` on the numbers above.

**The Node tools read the bytes the same way now** (2026-12-12). Until then three of them took the exported RGB as linear:
- `lightmap_codec.mjs` (the texel codec of `denoise_lightmaps.mjs`) decodes RGB through the sRGB EOTF before the HQ decode and
  writes `round(255 * OETF(sqrt(t)))` back; alpha is untouched. All 256 codes round-trip; a texel the denoiser did not
  change keeps its original bytes (float32 cannot resolve sRGB codes 0..3 against a large Add, so such a texel is not
  re-encoded at all). `tests/denoise.test.mjs`: the 8-bit tolerance of "a new colour encodes within the quantisation"
  now follows the sRGB step (1/12.92 of a code in the dark, 2.28 / 255 in linear near white, so the half step at the
  top of the UVW range is about 0.0043 in sqrt UVW instead of 0.0020), derived from the curve, not widened by hand.
- `lightmap_audit.mjs` measures the decoded light (luminance, black share, noise, blockiness) from the sRGB-decoded RGB. On
  Serre's `scene.glb` the node medians are unchanged to the printed digits (black 0.0107, noise 0, waste 0.570, islands 20, seam
  0.471; blockiness 0.938 -> 0.939), the per-node luminance median p50 moves 0.1008 -> 0.0920 (-9 %: the old read was the
  same too bright everywhere), and the thresholds (black = luminance under max(0.002, 1 % of the node's p95), noise, block
  edge) keep meaning the same, so they stay.
- `compress.mjs` encodes the lightmaps in their own step (`lightmap_ktx.mjs`): `ktx create --format R8G8B8A8_SRGB
  --assign-tf srgb`, mips by ktx. toktx (@gltf-transform) could not do it: a lightmap has no material slot, so it
  tagged the KTX2 linear (UNORM) and averaged the codes in the mip chain. Now the RGB mips are filtered in linear light and alpha
  (LogL) is averaged as is (an sRGB format's alpha is linear by definition; UE builds no lightmap mips, so there is no
  engine behaviour to copy). The KTX2's DFD says sRGB, which is what the viewer sets anyway: no change in the viewer, and
  three's KTX2Loader picks the sRGB GPU format on its own. On Serre's biggest atlas (HQ_Lightmap0_1, 2048 x 2048): the
  64 x 64 mip's mean linear RGB was 0.31 / 0.35 / 0.41 (codes averaged), is 0.52 / 0.57 / 0.62 (light averaged): distant
  lightmaps were far too dark and too grey; the file is 3.00 -> 2.91 MB. `tests/lightmap_ktx.test.mjs` pins it (checker
  of black and white texels: mip code 188 = linear 0.5, alpha 128; DFD sRGB).

Denoise on a copy of Serre's `scene_raw.glb` (OIDN, defaults), both measured with the corrected audit: mean per-node noise
0.0058 raw -> 0.0032 (codec read as linear) / 0.0030 (sRGB-aware); total decoded light 1751181 raw -> 1751141 / 1751722 (the
sRGB-aware codec keeps it within 0.03 %). More texels' hue now needs the split moved (clamped hue: 16283 vs 8459 in
HQ_Lightmap0_1, 82578 vs 42376 in HQ_Lightmap0_3 of 224052 covered): the denoiser's blends probably fall outside the entry's UVW range
more often once UVW is read correctly. They are written at the nearest in-range colour and counted in the log line.

**Floor ratio UE / viewer** (light = colour / base colour, medians r g b over the floor samples of each view; "lamps off"
= `?lights=baked`, the bake's own state: Serre's map was baked with every lamp off):

| view | | as shown | viewer without reflection | + UE SSAO off |
|---|---|---|---|---|
| start | before, lamps off | 0.46 0.51 0.41 | 0.63 0.79 0.79 | 0.68 0.86 0.86 |
| | **after, lamps off** | 0.60 0.57 0.44 | 0.96 0.96 0.96 | **1.04 1.04 1.03** |
| | before, default | 0.42 0.44 0.38 | 0.57 0.68 0.68 | 0.60 0.73 0.73 |
| | after, default | 0.47 0.44 0.39 | 0.68 0.73 0.77 | 0.73 0.77 0.83 |
| grass | before, lamps off | 0.49 0.57 0.48 | 0.65 0.81 0.81 | 0.69 0.88 0.86 |
| | **after, lamps off** | 0.68 0.65 0.55 | 0.94 0.95 0.94 | **1.02 1.02 1.02** |
| | before, default | 0.54 0.58 0.49 | 0.74 0.84 0.81 | 0.82 0.93 0.91 |
| | after, default | 0.61 0.59 0.52 | 0.87 0.88 0.89 | 0.97 0.98 0.99 |
| far-grass | before, lamps off | 0.50 0.57 0.46 | 0.65 0.81 0.81 | 0.69 0.87 0.87 |
| | **after, lamps off** | 0.67 0.65 0.52 | 0.98 0.98 0.98 | **1.03 1.04 1.04** |
| | before, default | 0.45 0.49 0.41 | 0.58 0.67 0.68 | 0.62 0.75 0.73 |
| | after, default | 0.51 0.52 0.45 | 0.71 0.73 0.77 | 0.77 0.78 0.82 |

With the bake's own lighting the floor now matches UE within 2-4 % and with no colour cast. Two differences remain, both
outside the decode: (1) **the viewer's default turns the lamp layers on** (IES and Spots at 1, `light_layers.js`) while
the map was baked with them off, so the default viewer's floor is 1.1-1.4x the bake's (the start and far-grass views most) where UE's reference has no lamps
(`?lights=baked` for a like-for-like comparison); (2) **the probe reflection** is now 40-55 % of the viewer's floor as
shown (bluest in blue), and UE's commandlet capture has no reflection term at all (doubt (a)): unresolved which side is right there.

Eliminated on the way (measured, not the cause): UE's HQ decode (5.9 `LightmapCommon.ush` = the viewer's, line for line);
an extra term in the viewer (the viewer's render = the JS decode of the texel it samples, exactly, with lights, emissive
and reflection toggled one at a time); mips (UE matches the top mip best); the denoise / KTX2 steps (`scene_raw.glb`,
`scene.glb` and the KTX2 give the same decode at the gravel texels: that entry was kept as baked); exposure, indirect
lighting intensity (1) and UE's normals (the normal map barely tilts the floor). The item 9 numbers for the
plants above were measured before this fix and are not re-measured here; `?plantamb=bake` and the plant visibility read the
floor, now 0.65-0.85x its old level and less red.

Not changed (follow-ups): `lightmap_codec.mjs` (the export's denoise step) and `lightmap_audit.mjs` still read the
exported bytes as linear. The denoiser re-encodes with the same mapping, so a kept texel stays byte-identical and a
denoised one is a blend taken in the encoded space (second order); the audit's statistics are in that space. Making the
codec sRGB-aware is a small change, but it coarsens the encode quantisation near the top (sRGB steps are up to 2.2x
coarser there in linear terms), which `tests/denoise.test.mjs` pins and would need re-deriving. `compress.mjs` builds the
lightmaps' mips from the encoded bytes (a small bias at distance only).

### Plan item 8 (2026-12-12; `viewer/grass_thin.js`, `viewer/overdraw.js`, `impostors.js`, `web_tiers.mjs`): Quest budget

**No Quest was connected.** Every number below is the RTX desktop in headless Chrome (ANGLE D3D11, 1280 x 720, MSAA) taking
the Quest's code paths: the Quest 3 Browser user agent (wind cap, 128 px probes, 4 light layers, clear glass, the Quest foliage
budget) and `?tier=quest` (Serre has one tier: `scene_c/` loads everywhere). What is a property of the scene (layers per
pixel, fragment shares, draw calls, triangles, coverage) carries over to the headset; frame times do not (the RTX is not
fill-bound here and the medians move by 0.5-4 ms between two runs of the same URL). Not reproduced: the Quest's eye
resolution (Quest 3 2064 x 2208 per eye at `xrscale` 1.0), multiview, fixed foveation, the tiler's binning.

**1. The overdraw measure** (`?overdraw=1|all`, `overdraw.js`). Every fragment adds one to a count target (grass, other
foliage + impostors, the rest in three channels), shown as a heat map; `measure()` reads it back. Two modes bound a tiled GPU's
cost: `1` (`test`) = the fragments drawn with the real alpha and depth test in three's draw order, a lower bound (a discarded
fragment ran its shader and is not counted); `all` = foliage with its alpha test and depth write off, every blade card's
fragment in front of the solid scene, an upper bound (Adreno / Mali give a discarding draw no early depth write, so layers
behind a cut-out leaf are shaded too). `drawSplit()` counts one render's draw calls and triangles by class.

| view (`base8`) | foliage covers | foliage layers / covered px, mean (test / all) | p95 (test / all) | max (all) | foliage share of all fragments (test / all) | grass share of the foliage fragments (test / all) |
|---|---|---|---|---|---|---|
| start | 11 / 17 % of the frame | 1.69 / 3.58 | 4 / 11 | 46 | 18 / 40 % | 12 / 19 % |
| palm | 19 / 31 % | 1.43 / 2.03 | 3 / 5 | 23 | 19 / 34 % | 0 / 0 % |
| far grass | 15 / 26 % | 1.88 / 3.87 | 4 / 13 | 47 | 22 / 48 % | 5 / 8 % |

All layers of every class, whole frame: 1.08 / 1.51 (start), 1.40 / 1.85 (palm), 1.35 / 2.09 (far grass) per pixel.
**The overdraw is the trees' and palms' crowns, not the grass**: the heat maps (`all`) are white (10+) in the near palm crowns and the
tree canopy, the grass band a thin mix of blue to red; the impostor quads show as flat blue cards (one layer each). The grass is 0-19 % of the foliage fragments.

Draw calls and triangles by class (`base8`; the clusters split the grass into ~55 draws):

| view | draws: other / plants / grass / impostors | triangles: other / plants / grass |
|---|---|---|
| start | 322 / 70 / 54 / 6 = 452 | 1.72 M / 403 k / 399 k = 2.52 M |
| palm | 132 / 53 / 31 / 8 = 224 | 0.77 M / 227 k / 197 k = 1.19 M |
| far grass | 335 / 77 / 56 / 17 = 485 | 1.86 M / 298 k / 428 k = 2.59 M |

**2. Grass density by distance** (`?grassthin`, `grass_thin.js`; on by default on the Quest tier, off on a desktop GPU).
- **Which clumps:** a threshold h in [0, 1) per clump, pcg3d of its pivot in world centimetres (the third word; item 5's colour
  jitter takes the first two: tested uncorrelated), so the same clumps go at the same distance on every frame and reload,
  whatever the instance order. Drawn while h < T(d), d the head-to-pivot distance.
- **The curve (Quest):** T = 1.15 to 6 m (every clump), smoothstep down to 0.55 at 18 m (55 % of the clumps), `?grassthin=<k>`
  scales both distances. A clump is not dropped at once: its scale fades with (T - h) / 0.15, so it shrinks away over a few
  metres (no pop; tested continuous). An optional hard cap (`capM`, off) is there as a distance budget for a larger site.
- **Coverage compensation:** the clumps that stay scale by 1 / sqrt(A), A = the expected area left (each clump's area goes as
  its scale squared; closed form of the fade, tested against integration), capped at 1.5x: the expected covered area stays
  1 up to 18 m (1.5^2 x 0.45 = 1.0 at the floor).
- **Cost where it saves:** the vertex shader does the exact test every frame (a hash and a smoothstep per vertex); the saving
  comes from item 7's clusters: once the frozen shadow map is drawn (it keeps the full field's shadows), each grass cluster's
  list is rebuilt without the clumps the shader surely drops (h >= T(d - 1 m): conservative, tested never to miss a drawn
  clump), on the same 0.5 m head moves as the impostor lists. Serre: 1724-1740 of the 2539 clumps listed.
- Tried first, `minT` 0.45 and a 1.45x cap (expected area 0.74 at range): far-grass coverage -13 % (whole frame) / -8 % (the far
  rect), visible as a sparser band under the deck. Shipped: 0.55 / 1.5x.

| | base8 (`grassthin=0`) | after8 (default) | `grassthin=0.7` (first curve) | `grassthin=1.5` (first curve) |
|---|---|---|---|---|
| grass triangles drawn, start / palm / far grass | 399 k / 197 k / 428 k | **269 k / 148 k / 282 k** (-33 / -25 / -34 %) | 212 k / 116 k / 222 k | 310 k / 180 k / 326 k |
| grass coverage (ID mask, alpha test), start | 16473 px | **16433** (-0.2 %) | 15135 | 16260 |
| far-grass view, whole frame / far rect | 10127 / 5868 | **9562 / 5983** (-5.6 / +2.0 %) | 8664 / 5321 | 9964 / 5751 |
| foliage fragments (all), start / far grass | 555 k / 916 k | 546 k / 909 k (-1.6 / -0.8 %) | 532 k / 900 k | 549 k / 912 k |
| layers per covered px (test), all views | 1.69 / 1.43 / 1.88 | the same | | |

Grass colour unchanged (far-grass region 129,130,79 -> 129,131,79). By eye (`base8` vs `after8`, the far grass zoomed 2x): fewer,
slightly larger clumps in the 10-20 m band when the two are flipped; the field reads the same, no gaps. **It saves vertices, not
fill:** a third of the grass triangles (5-6 % of the frame's), the foliage fragments by 1-2 %.

**3. Impostors per tier.** From the same runs (`noimp` = `imp=0&grassthin=0`, `impgrass` = `impgrass=1&grassthin=0`):

| far-grass view | no impostors | trees / palms / ferns (default) | + grass impostors |
|---|---|---|---|
| draws / triangles | 477 / 2.62 M | 485 / 2.59 M | 453 / 2.27 M |
| foliage fragments test / all | 273 k / 809 k | 269 k / 916 k | 267 k / 1470 k |
| layers per covered px test / all, p95 all | 1.91 / 4.16, 14 | 1.88 / 3.87, 13 | 1.89 / 5.60, 20 |
| start: foliage fragments all | 534 k | 555 k | 1421 k (p95 25) |

- **Trees, palms, ferns, shrubs: kept on the Quest tier.** On Serre they are 6-17 draws a view; they save 1 % of the
  triangles and move the fragments by -2 % (lower bound) to +4..+13 % (upper bound: an impostor quad with its alpha test off is
  a full card): neutral within the bounds. They are what a larger site needs (Serre's trees switch past 20-78 m, the greenhouse
  is ~50 m), so the default stays as item 7 left it; `?imp=0` remains the escape.
- **Grass impostors: off on the Quest tier too** (`FOLIAGE_BUDGET.quest.impGrass` false, as on the desktop). They cut the grass
  triangles by 75 % but the upper bound of the foliage fragments by +60 % (far grass) to +156 % (start: p95 11 -> 25 layers),
  each fragment fetching six atlas texels, and item 7 judged them blotchy. The grass thinning takes a third of the grass
  vertices without either cost.

**4. The export's budgets** (`compress.mjs`, `web_tiers.mjs foliageSplit`). Serre's last export reported `draw_calls 910/900 OVER`
and `mpix 259.3/120 OVER`. Both are **scene totals, not a frame**: draw_calls = every primitive of every mesh node (an instanced
node once), mpix = the texels of every non-normal, non-lightmap texture after the cap (colour, metal / roughness, occlusion:
GPU memory, not screen pixels). Split by material (foliage = `extras.wsWind` or `MI_Imp_*`, bark included; grass by name):

| Serre_GRP01 scene_c | grass | other plants (leaves + bark) | the rest | total / budget |
|---|---|---|---|---|
| draw calls (primitives) | 7 | 200 (131 leaf, 69 bark) | 703 | 910 / 900 |
| Mpix | 10.5 (5.2 colour + 5.2 roughness) | 53.7 (26.4 leaf colour, 18.5 bark, 8.7 roughness) | 195.2 (133.3 colour, 58.2 metal / roughness, 3.7 occlusion) | 259.3 / 120 |

So the Mpix overrun is not the foliage (the rest alone is 1.6x the budget: archviz surfaces' colour and packed roughness maps);
the draw-call total passes the budget by 10 only because of the foliage's 207 primitives, but a frame draws 224-485 of the
viewer's calls (above), half the budget, so this is not a frame problem either. Nothing to fix in the foliage for these two
items; what the summary lacked was the split. `compress.mjs` now prints it under the budget line and writes
`scene_c.json` `budgetsFoliage` (`{draw_calls: {grass, plant, other}, mpix: {...}}`). The overdraw is not in the export summary:
it needs a render (the viewer's `?overdraw=1`).

**5. Fixed foveation:** already the Quest default (`quality.js`: `setFoveation(0.5)` before the session, adaptive 0.3-1.0 on
the measured frame time, `?foveation=` pins it). Not duplicated. It cuts the periphery's shading rate, which is where the
grass at range mostly sits in a level view.

Frame time, desktop proxy (medians of 300 frames; CPU = `render()`, full = render + a 1 px read-back, GPU = timer query):

| view | base8 run 1 | base8 run 2 | after8 | no impostors | + grass impostors |
|---|---|---|---|---|---|
| start CPU / full / GPU ms | 2.7 / 3.4 / 0.80 | 2.3 / 3.0 / 0.65 | 3.5 / 4.2 / 0.90 | 4.2 / 4.9 / 1.06 | 3.0 / 3.8 / 0.75 |
| palm | 1.4 / 2.2 / 0.14 | 1.2 / 2.0 / 0.16 | 1.7 / 2.7 / 0.15 | 1.3 / 2.1 / 0.15 | 1.4 / 2.3 / 0.30 |
| far grass | 2.8 / 3.5 / 0.93 | 7.1 / 7.7 / 2.05 | 3.3 / 4.0 / 0.96 | 3.2 / 4.0 / 0.96 | 2.7 / 3.4 / 0.86 |

Within the noise on this GPU (two runs of `base8` differ by up to 4 ms on the far-grass view): the desktop says nothing about
the Quest's fill rate, which is why the overdraw and triangle counts above are the item's evidence.

**Per-tier defaults** (`FOLIAGE_BUDGET`; the tier is the device's, `foliageTier`: a headset, phone or software renderer =
quest, a desktop GPU = hd, `?tier=` forces it): Quest: grass thinning on (6-18 m, 55 %, 1.5x), tree / palm / fern impostors on,
grass impostors off, foveation 0.5 adaptive; desktop: no thinning (`?grassthin=1` turns it on), the same impostors.

**To check on a real Quest** (Quest Browser over `serve_https.py`, `?debug=1`, the perf panel): the frame time with
`?grassthin=0` against the default at the three views (vertex-bound or not: the item's bet is that the tiler's binning pass
pays for the grass vertices); `?imp=0` against the default (the fragment bounds straddle zero); whether the thinned band
under the deck is visible in the headset (it was not at 1280 x 720; the Quest's eye is 1.6x wider); that a clump shrinking at
its distance is not seen as motion in stereo (it scales about its own pivot, both eyes from one head distance); the
foveation level the adaptation settles at. The heat maps (`?overdraw`) are a desktop tool: in VR the view is not drawn.

Tests: `tests/quest_budget.test.mjs` (9: the tier defaults and switches, the hash's stability / uniformity / independence from
the colour jitter, the density curve, the coverage compensation by integration and over hashed clumps, the conservative lists,
the vertex patch's place and cache key, the grass clusters' lists on a real three scene incl. hold and `?grassthin=0`, the
overdraw statistics, the export's foliage split).

Not covered: the WebGPU path (`?post=`), grass impostor species (`?impgrass=1`: not thinned), merged grass meshes.

### Plant ambient from the bake (item 9 follow-up; 2026-12-12; `viewer/plant_ambient.js`, `probes.js`, `lights.js`)

Viewer only, WebGL path, no re-export. Item 9's proposals, measured one at a time against its UE views, on top of the
lightmap sRGB fix. `?plantamb=item2` gives back item 2 as it shipped and `?kelvin=fit` the old sun colour (together:
the region means of main before this change, identical to the last digit in all four views); `?plantamb=0` is still the look before item 2.

**What changed (the new default, `?plantamb=floor`):**

- **The plant's ambient colour comes from the baked floor under it.** The item 2 pass already decoded that floor texel
  per plant (rgb, for its luminance only); now its chroma (rgb over luminance) is kept too, smoothed over neighbours
  within 0.5 m like the visibility, and each plant's band 0 takes that chroma at its own luminance (`ambientColour`).
  The per-plant rgb scale the shader already had (`wsPlantAmb`: the SH x rgb) then carries it: the whole SH is scaled
  per channel, so bands 1-2 keep their shape relative to band 0 and no shader changed. Serre's floor under the plants:
  median g/r 0.78, b/r 0.64 (lamps off), against the probes' band 0 b/r 1.1-1.5 (sky through the glass).
- **At the bake's level** (`bakeDiffuse`, item 2's `?plantamb=bake`, reconsidered): the probes' band 0 x visibility x
  the open room's floor / probe ratio (0.46 on Serre). With the floor's colour it no longer overshoots the start view's
  trees once the sun is fixed (below); at the probes' level the grass stays 1.5-3x too bright (`?plantamb=c1,lprobe`:
  grass v 0.53 / 0.44 / 0.51 against UE's 0.40 / 0.30 / 0.38).
- **A plant sunk below the floor now finds it.** The floor ray starts just above the plant's lowest point; four of
  Serre's 22 palms (and 13 other plants) reach below the floor (a planter bed), so they read nothing and kept the open
  room's light and the probes' sky-blue: those missed plants now ask again from their bounds' centre (`retryCentre`;
  2724 -> 2741 of 2756 plants read a floor). This was most of the palms' remaining colour gap.
- **A plain mesh takes its band 0 from the floor point too** (`plainFloor`), as an instance's always did. A tree's
  crown, evaluated at its bounds' centre 3-7 m up, read an SH of 0.2-0.3 where the floor's was 1.2-1.5 (the collider
  hides most probes from inside a canopy): the start view's trees UE / viewer 1.39 -> 1.11.
- **The floor's colour is the shade's, not the sun's.** Where the floor is sun-lit its texel holds the bake's direct
  3200 K sun (b/r ~0.2), and the plant already gets that sun live: counted twice, it turned a plant over a sun patch
  rusty (the far-grass view's `Growth_1_10`, h35 s0.62, UE h42 s0.51). Each reading is now held within 25 % (`chromaCap`)
  of the shaded floor's colour in g/r and b/r (`shadeRef`: the median over the readings below the open room's level;
  Serre g/r 0.85, b/r 0.76; `shadeChroma`).
- **The sun's colour temperature as UE gives it** (`lights.js kelvinToRGB` = UE's `MakeFromColorTemperature`,
  luminance 1; below).

**Method.** Item 9's, unchanged (`ue\<view>\` reference, the viewer dumped by the same camera, the ID mask, light =
colour / base colour, the viewer tone map at 7.1295 on both sides). Viewer runs with `?lights=baked` (the bake's own
state: Serre was baked with every lamp off; UE's reference has no lamps) and with the default lamps.

Region means (sRGB from linear means, h s v) on main after the sRGB fix (the re-measure of item 9's table), this change, and UE:

| view, region | main (lamps default) | main `lights=baked` | **after** (lamps default) | **after** `lights=baked` | **UE** |
|---|---|---|---|---|---|
| start, grass | 136,137,84 · h61 s0.39 v0.54 | 131,132,80 · h61 s0.39 v0.52 | 121,115,68 · h53 s0.43 v0.47 | 117,110,66 · h52 s0.44 v0.46 | **101,95,75 · h46 s0.26 v0.40** |
| grass, grass | 112,112,64 · h61 s0.43 v0.44 | 104,105,58 · h60 s0.45 v0.41 | 102,93,52 · h50 s0.49 v0.40 | 96,87,47 · h49 s0.51 v0.38 | **76,67,30 · h48 s0.61 v0.30** |
| fargrass, grass | 128,129,77 · h61 s0.40 v0.51 | 124,125,75 · h61 s0.40 v0.49 | 108,103,60 · h54 s0.44 v0.42 | 104,99,58 · h53 s0.44 v0.41 | **97,92,75 · h45 s0.23 v0.38** |
| start, palms | 121,129,70 · h68 s0.46 v0.50 | 116,124,68 · h69 s0.45 v0.49 | 67,63,34 · h53 s0.49 v0.26 | 64,59,32 · h51 s0.50 v0.25 | **102,98,73 · h51 s0.28 v0.40** |
| palm, palms | 91,95,53 · h65 s0.44 v0.37 | 87,91,49 · h66 s0.46 v0.36 | 77,74,50 · h54 s0.35 v0.30 | 73,70,47 · h55 s0.35 v0.28 | **56,51,14 · h52 s0.75 v0.22** |
| grass, palms | 90,98,54 · h72 s0.45 v0.39 | 84,94,51 · h73 s0.46 v0.37 | 48,47,28 · h57 s0.42 v0.19 | 42,41,23 · h58 s0.45 v0.17 | **42,42,17 · h59 s0.60 v0.16** |
| fargrass, palms | 90,93,53 · h64 s0.43 v0.36 | 80,84,43 · h65 s0.48 v0.33 | 77,73,45 · h51 s0.41 v0.30 | 68,64,35 · h53 s0.49 v0.27 | **65,60,30 · h52 s0.54 v0.25** |
| start, other foliage | 117,104,63 · h45 s0.46 v0.46 | 111,96,57 · h44 s0.49 v0.43 | 115,102,60 · h46 s0.48 v0.45 | 110,97,56 · h46 s0.49 v0.43 | **120,105,76 · h39 s0.37 v0.47** |
| palm, other foliage | 137,131,94 · h51 s0.32 v0.54 | 129,121,83 · h50 s0.36 v0.51 | 149,138,93 · h49 s0.38 v0.58 | 142,131,83 · h49 s0.42 v0.56 | **74,70,56 · h48 s0.24 v0.29** |
| grass, other foliage | 120,113,69 · h51 s0.42 v0.47 | 102,94,56 · h49 s0.45 v0.40 | 105,92,61 · h41 s0.42 v0.41 | 94,80,52 · h40 s0.44 v0.37 | **63,56,23 · h50 s0.64 v0.25** |
| fargrass, other foliage | 124,114,76 · h47 s0.39 v0.49 | 111,98,61 · h44 s0.45 v0.44 | 127,113,73 · h45 s0.42 v0.50 | 117,102,62 · h44 s0.47 v0.46 | **105,92,64 · h41 s0.39 v0.41** |

Light UE / viewer (median r g b of scene colour / base colour; `lights=baked`; 1 = the same light), as shown and with the
viewer's probe reflection off (UE's capture has none, item 9 doubt (a)):

| view, region | main, as shown | main, no reflection | after, as shown | after, no reflection |
|---|---|---|---|---|
| start, grass | 0.37 0.34 0.26 | 0.37 0.34 0.27 | 0.65 0.67 0.55 | 0.68 0.68 0.65 |
| grass, grass | 0.62 0.47 0.3 | 0.64 0.47 0.32 | 1.07 0.94 0.69 | 1.11 0.98 0.77 |
| fargrass, grass | 0.36 0.34 0.26 | 0.36 0.34 0.28 | 0.69 0.69 0.57 | 0.7 0.7 0.64 |
| start, palms | 0.51 0.42 0.23 | 0.66 0.49 0.33 | 2.56 2.72 1.91 | 3.19 3.16 3.53 |
| palm, palms | 0.21 0.17 0.07 | 0.27 0.2 0.12 | 0.38 0.34 0.13 | 0.53 0.43 0.34 |
| grass, palms | 0.26 0.18 0.08 | 0.34 0.22 0.13 | 1.11 0.95 0.61 | 1.37 1.14 1.13 |
| fargrass, palms | 0.49 0.39 0.12 | 0.68 0.53 0.3 | 0.75 0.72 0.33 | 1.32 1.26 0.66 |
| start, other foliage | 0.93 0.94 0.61 | 1.04 1.07 0.95 | 1.12 1.22 0.99 | 1.26 1.4 1.4 |
| palm, other foliage | 0.15 0.13 0.06 | 0.19 0.17 0.12 | 0.12 0.11 0.08 | 0.14 0.14 0.15 |
| grass, other foliage | 0.42 0.37 0.1 | 0.64 0.51 0.21 | 0.49 0.55 0.12 | 0.87 0.99 0.3 |
| fargrass, other foliage | 0.83 0.78 0.44 | 1.04 0.97 0.71 | 1.09 1.16 0.82 | 1.32 1.46 1.32 |
| start, floor | 0.66 0.62 0.51 | 0.96 0.96 0.96 | 0.66 0.62 0.52 | 0.97 0.97 0.97 |
| grass, floor | 0.69 0.65 0.58 | 0.96 0.95 0.95 | 0.68 0.64 0.58 | 0.96 0.96 0.96 |
| fargrass, floor | 0.65 0.61 0.52 | 0.97 0.97 0.97 | 0.66 0.61 0.52 | 0.98 0.98 0.98 |

The re-measure first: the sRGB fix moved the floor (now UE / viewer 0.96-0.98 without reflection) but barely the plants
(grass v 0.52-0.54 at the start view, as before the fix): item 2's visibility is a floor / probe ratio over the open
room's, so the floor's level divides out. The plants' gap stood as item 9 measured it.

Step by step (`lights=baked`, hue / value, region means):

| step | start grass | grass grass | far-grass grass | palms (start / palm / grass / far-grass) | other foliage (start / palm / grass / far-grass) |
|---|---|---|---|---|---|
| main (item 2) | h61 v0.52 | h60 v0.41 | h61 v0.49 | h69 v0.49 / h66 v0.36 / h73 v0.37 / h65 v0.33 | h44 v0.43 / h50 v0.51 / h49 v0.40 / h44 v0.44 |
| bake level (`?plantamb=bake`) | h56 v0.42 | h54 v0.34 | h58 v0.38 | h60 v0.38 / h59 v0.29 / h71 v0.28 / h58 v0.27 | h41 v0.38 / h46 v0.48 / h42 v0.35 / h41 v0.41 |
| floor colour, probe level | h55 v0.53 | h51 v0.44 | h55 v0.51 | h68 v0.49 / h64 v0.36 / h73 v0.37 / h62 v0.33 | h42 v0.44 / h47 v0.51 / h45 v0.42 / h40 v0.45 |
| floor colour, bake level | h51 v0.44 | h47 v0.36 | h52 v0.40 | h60 v0.38 / h58 v0.29 / h70 v0.28 / h56 v0.27 | h40 v0.38 / h45 v0.49 / h40 v0.36 / h39 v0.41 |
| + sunk plants retried | h51 v0.44 | h47 v0.36 | h52 v0.40 | h50 v0.23 / h54 v0.27 / h57 v0.16 / h50 v0.24 | h40 v0.38 / h45 v0.49 / h39 v0.36 / h39 v0.41 |
| + UE sun colour | h52 v0.46 | h48 v0.38 | h53 v0.41 | h51 v0.25 / h55 v0.28 / h57 v0.16 / h53 v0.27 | h44 v0.43 / h49 v0.56 / h41 v0.38 / h43 v0.46 |
| + plain meshes' floor band 0 | h52 v0.46 | h48 v0.38 | h53 v0.41 | h51 v0.25 / h55 v0.29 / h57 v0.17 / h52 v0.27 | h46 v0.43 / h49 v0.56 / h39 v0.37 / h43 v0.46 |
| + the floor colour held near the shade's (**shipped**) | h52 v0.46 | h49 v0.38 | h53 v0.41 | h51 v0.25 / h55 v0.28 / h58 v0.17 / h53 v0.27 | h46 v0.43 / h49 v0.56 / h40 v0.37 / h44 v0.46 |
| **UE** | h46 v0.40 | h48 v0.30 | h45 v0.38 | h51 v0.40 / h52 v0.22 / h59 v0.16 / h52 v0.25 | h39 v0.47 / h48 v0.29 / h50 v0.25 / h41 v0.41 |

**Result.** The grass reaches UE's hue in the grass view (48) and comes 8-9 degrees warmer in the other two (52-53
against 45-46), and its value most of the way (0.46 / 0.38 / 0.41 against 0.40 / 0.30 / 0.38). The palms reach UE's
hue in all four views (51-57 against 51-59; main 65-73) and UE's value in three (0.29 / 0.17 / 0.27 against 0.22 / 0.16
/ 0.25); in the start view they go too dark (0.25 against 0.40): there UE lights that palm with its sun (UE's brightest
palm pixels minus the median: 0.24 r) and the viewer's shadow map leaves it in shade (0.02 r), a sun / shadow
difference this change cannot reach. Their saturation stays under UE's (0.36-0.50 against 0.54-0.75: the probe
reflection, sky-blue, b/r 2-4 on the palms, is now the largest blue term left; UE's capture shows none). Other foliage
moves little: it is sun-dominated (the start trees: sun 0.13 r of 0.17), and the palm view's back-lit tree, already
5x UE's light through the leaf (item 3), gets brighter with the sun's colour fix (v 0.51 -> 0.56 against UE's 0.29).
The lightmapped floor does not move (UE / viewer 0.97 0.97 0.97 without reflection, as before). With the default lamps the same
pattern holds, each value 0.01-0.03 higher (the lamp layers brighten the floor reading). The start view's auto exposure:
7.33 on main (after the sRGB fix, `?plantamb=item2&kelvin=fit`) -> 7.66 (the plants a little darker overall).

**Tall plants (measured, not shipped).** A crown sees more than the floor under its base: `?plantamb=floor,h<h0>-<h1>-<w>`
blends a plant's visibility toward the open room and its colour toward the probes' with its height (weight `w` from h0
to h1 metres; `heightWeight`, `crownAdjust`). h3-8-0.5: the palms brighter and greener (grass view v 0.17 -> 0.19, h57,
far-grass h52 -> 54, UE / viewer 0.75 -> 0.67), the trees unchanged (start other foliage v 0.43 both, UE / viewer 1.11
both). Earlier, h2-6-0.5 on the floor colour without the retry: palms 0.28 -> 0.30, trees +0.01. Away from UE on the
palms and nothing on the trees, so off; the trees' real gap was their crown SH (fixed above by `plainFloor`). Sampling
the floor at the crown's footprint edge was not tried: the palms, the tallest class here, are already at UE's level
from their own floor.

**Volume (item 4's C, default lamps, pinned exposure).** base = `?plantamb=item2&kelvin=fit` (reproduces item 4's
`after4`: 0.383 / 0.174 / 0.009 against 0.379 / 0.165 / 0.008):

| view | C per plant, base | C per plant, after | weighted mean |
|---|---|---|---|
| start | 0.46, 0.31, 0.37 | 0.57, 0.61, 0.42 | **0.383 -> 0.567** |
| far-grass | 0.16, 0.51, -0.15, 0.16, 0.20, 0.09 | 0.12, 0.62, -0.20, 0.25, 0.25, 0.19 | 0.174 -> 0.181 |
| palm (toward the sun) | -0.13, 0.15, 0.38, 0.03, -0.10, -0.22, 0.01 | -0.18, 0.12, 0.43, 0.07, -0.13, -0.34, 0.01 | 0.009 -> -0.014 |

The volume holds and grows on the trees (a darker ambient under a brighter sun: the shade side loses, the sun side
gains); the palm view stays near 0 (its plants sit across the sun, as item 4 noted).

**The sun's colour temperature (step 3): applied.** UE gives a light at a colour temperature its colour at luminance 1
(`FLinearColor::MakeFromColorTemperature`: the Planckian locus in CIE 1960 UCS, XYZ -> linear BT.709; 3200 K = 1.679,
0.866, 0.325, as item 9 read it); the viewer's Tanner Helland fit was scaled to its largest channel (1, 0.477, 0.198,
luminance 0.568). The tint agrees within 8 %, the level was 0.57x. `kelvinToRGB` is now UE's formula (blue clamped at 0
under ~1900 K), the fit stays as `kelvinFit` behind `?kelvin=fit`. Where it acts: every live light with a temperature
(`lights.js` Stationary / Movable lights, the lighting scenarios' directional lights in `main.js`) and the Static sun on
the meshes without a lightmap (`lightmap.js setUnlitSun`: plants, people, small props). The lightmapped surfaces carry
their sun baked (with UE's own colour) and skip the real-time one, so the floor does not move (measured: the floor rows
above, identical). It moves the sun-lit regions toward UE where the sun is the light (start trees UE / viewer 1.61 ->
1.39, far-grass trees 1.17 -> 0.98, start palms 2.60 -> 2.53, grass view grass 1.07 -> 1.03) and
away in the back-lit palm view (other foliage v 0.49 -> 0.56, UE 0.29; that view's light through the leaf is already
far above UE's). Applied because it is a unit correctness (the bake's sun and the live sun come from the same
`lights.json` entry, and only one of them had UE's colour) and the measured sum moves toward UE. A check on the floor
itself (the bake's sun patches against the live sun's shadow map on a white floor) was not usable: the viewer's shadow
map and Lightmass disagree on where a 6-degree sun lands inside the greenhouse (most of the floor sun-lit in the shadow
map, a step of 0.03-0.1 in the bake), so it measures the shadows, not the colour.

Shots: `<Project>\WebShip\three\shots\20261212-vegplan\afterAmb\{start,palm,grass,fargrass}\00_start.png` (pinned
7.1295, default lamps) and `afterAmb\auto\00_start.png` (the start view at its own exposure); side by side with UE:
`afterAmb\cmp_<view>.png` (main, this change, UE; the viewer at `lights=baked`).

What it looks like (the sheets, by eye): the grass under the deck loses its cyan-green cast and sits warmer and darker,
closer to UE's golden beds though still lighter; the palms' fronds lose the sky-blue sheen and read olive / yellow-green
in shade as UE's do; the start view's trees keep their sun side and get a darker inside. A plant over a sun patch of the floor
(the far-grass view's `Growth_1_10`) first turned rusty brown; held near the shade's colour it reads olive-yellow as in UE
(below). The glass, the sky and the floor do not change.

**The sun patch's colour, measured** (`Growth_1_10`, far-grass view, its pixels from the plant id mask, `lights=baked`):
main 98,92,52 · h52 s0.47 v0.38; floor colour unheld 112,83,43 · **h35 s0.62** v0.44; held at 25 % 103,87,46 · **h43 s0.55**
v0.40 (15 %: h45 s0.55); **UE 68,57,33 · h42 s0.51 v0.27**. With the default lamps it reads h52 s0.44 either way (the
lamp-lit floor is within the hold). Option (b), a sun-lit fallback (`sun<k>`: a reading above k x the open room's level
takes the shade's colour outright), was measured too: at 1.5x it caught 995 of 2756 plants (a luminance test cannot
tell a sun patch from a bright open floor) and moved no region or this plant measurably beyond the hold (h44), so it is
off. The region tables above are with the hold; against the unheld floor colour every region moved by at most 1 degree
of hue, 0.03 of saturation and 0.01 of value, and the volume figures are identical (0.567 / 0.181 / -0.014).

Cost: the pass's rays +25 ms (the retried plants; Serre: 89 -> 115 ms, the whole pass 233 -> 273 ms), the chroma
smoothing < 5 ms; per plant the same vec4 as before (no new attribute, uniform or shader).

Doubts: (a) the floor's chroma still carries a little of the bake's sun where the floor is sun-lit: the hold keeps it
within 25 % of the shade's colour, it does not remove it; and the shade's colour is one value for the whole scene. (b) With the default lamps the floor reading includes the lamp layers (the
floor's chroma g/r 0.86, b/r 0.77 against 0.78 / 0.64 lamps off), so the plants follow the lamps' colour at load but
not a later switch. (c) UE's capture has no reflection term (item 9 doubt (a)); the viewer's probe reflection is now
the bluest term on the palms. (d) The start view's palm is a shadow mismatch (UE lights it, the shadow map does not).
(e) The colour temperature change brightens every live temperature-tinted light in other projects too (by 1 / the
fit's luminance: 1.76x at 3200 K, 1.19x at 4500 K, 1.0 at 6500 K): correct against UE, but a project tuned by eye on
the old look will look brighter. (f) One scene, measured; not looked at on a Quest. The WebGPU path keeps the per-mesh
SH (no plant ambient at all there).

## Plan for the rest, ranked

Effort: S < 1 day, M 1-3 days, L a week or more. Quest cost: per-pixel cost on the headset's tiled GPU.

| # | Item | Value | Effort | Quest cost | Where |
|---|---|---|---|---|---|
| 1 | **DONE 2026-12-12 (cause 3).** **Leaf opacity from the colour map's alpha**: `M_WS_Foliage` opacity = lerp(ColorMap.A, OpacityMap.R, UseOpacityMap) as the decal master already does; re-run the materials step and the export (the exporter then keeps PNG with alpha), check the cut-out in the editor first | very high: real leaf silhouettes instead of quads, in UE too | S (+ a re-export) | none (alpha test is already on) | export (materials.py) |
| 2 | **DONE 2026-12-12 (above), partly: grass and inner plants sit in their shade, the palms' colour is not reached. Follow-up DONE 2026-12-12 ("Plant ambient from the bake"): the ambient's colour from the floor at the bake's level, sunk plants found; palms at UE's hue in all four views.** **Occluded plant ambient**: probe SH per instance (today `probes.js` gives one SH per *mesh* at its bounds centre: an InstancedMesh of grass spread over the greenhouse gets one value) times a sky-visibility factor from the ground lightmap sampled under the plant's base (shadow of the canopy and roof already baked there), then UE's capture mixing so the reflection follows it and `leafspec` goes away | high: dark inner canopies, no sky veil, plants sit in their light | M | one uniform per instance, nothing per pixel | viewer (+ the base positions from the export) |
| 3 | **DONE 2026-12-12 (above).** **Foliage shading term**: wrap diffuse + a view-dependent transmission lobe toward the sun (`pow(saturate(dot(V, -L)), n)`), thickness from the alpha / a mask; replaces today's constant 0.35 through-light | high under a low sun (the UE reference's glowing fronds) | S-M | a few ALU per pixel | viewer |
| 4 | **DONE 2026-12-12 (above): start-view trees' sun / shade contrast 0.26 -> 0.38, palms barely change.** **Canopy normals**: per-plant spherical / bent normals from the instance pivot blended with the card normal, so a tree reads as a volume and its shadowed side darkens | high on trees and bushes | M | none per pixel (vertex) | viewer |
| 5 | **DONE 2026-12-12 (above).** **Per-instance colour variation + inner-canopy darkening**: a small hue / value jitter from the instance id, and a gradient from the pivot (height or distance) as cheap AO | medium-high: breaks the cloned look of 16,932 instances | S | negligible | viewer |
| 6 | **DONE 2026-12-12 (above): far grass 36 -> 103 % of its coverage, -0.33 MB.** **Alpha quality**: alpha-to-coverage with MSAA in WebXR (the Quest supports it); coverage-preserving alpha mipmaps (scale each mip's alpha so the alpha-test coverage matches the top mip, in `compress.mjs`) so far leaves don't thin out; UASTC for foliage colour + alpha (done: `alpha_uastc`); coverage-preserving mips now matter most (far grass thins out since item 1) | high once item 1 brings the alpha back | M | A2C cheap with MSAA on; UASTC costs download (about 4x ETC1S) | viewer + compress |
| 7 | **DONE 2026-12-12 (above): export 24 species, 18.7 MB; viewer: clusters (triangles -10 to -31 %), impostors for trees / palms / ferns / shrubs by default, grass impostors off (blotchy; `?impgrass=1`).** **Impostors for the web**: the far plants are full meshes today (impostors are UE-only). Octahedral (hemi-octahedral) impostors with normal + depth atlases and a dithered cross-fade, rendered under the baked light; plus spatially clustered `InstancedMesh` so frustum culling works (one InstancedMesh's bounding sphere spans the whole greenhouse and never culls) | high for frame time; medium for the look | L | saves vertex work and overdraw at range | export + viewer |
| 8 | **DONE 2026-12-12 (above), desktop proxy, no Quest measured: the foliage overdraw is the tree / palm crowns (grass 0-19 % of the foliage fragments); grass thinned by distance on the Quest tier (-25 to -34 % grass triangles, coverage kept); grass impostors off there too; the export's budget overruns are not foliage.** **Quest budget**: overdraw / alpha test is the limiter on tile GPUs: budget foliage layers, grass density by distance, fixed foveation | needed before a Quest sign-off | M | the point of it | viewer (+ intake `grass_keep`) |
| 9 | **MEASURED 2026-12-12 (above): a change is justified; the cause is the plants' ambient (too bright, sky-blue), not the grass colour or the sun. Proposals DONE 2026-12-12 ("Plant ambient from the bake"): grass h61 -> 48-53 (UE 45-48), palms h65-73 -> 51-57 (UE 51-59), sun colour at UE's luminance; open: the probe reflection's blue on palms.** **Grass tone**: compare against a UE view of the same grass before changing anything (cause 5). (Done: the plant ambient's colour from the floor lightmap at the bake's level.) | medium-high (grass, palms) | S | none | viewer |

Season tint from the `.tm` is not needed for Serre_GRP01 (no season set); it matters only for a project whose
Twinmotion scene sets one.
