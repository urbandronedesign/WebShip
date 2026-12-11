# "Lightmap UV are overlapping by N%": what the engine does (UE 5.9 install, read-only)

Engine root: `C:\Program Files\Epic Games\UE_5.9\Engine` (abbrev. `E:`).

## 0. Headline: the percentage is NOT computed in any source we can read
* The text is in the **UnrealLightmass.exe** binary (found by scanning its UTF-16 strings):
  `Lightmap UV are overlapping by %0.1f%%. Please adjust content - Enable Error Coloring to visualize.`
  Same exe holds the key `LightmassError_ObjectOverlappedUVs`.
* The editor only registers the localized short texts, `E:\Source\Editor\UnrealEd\Private\Lightmass\Lightmass.cpp:2764-2765`
  (`LightmassError_ObjectWrappedUVs` = "Object has wrapping UVs.", `LightmassError_ObjectOverlappedUVs` = "Object has overlapping UVs.").
  Lightmass sends these as Swarm messages after the bake; the editor merely displays them.
* The Lightmass solver source is not shipped: `E:\Source\Programs\UnrealLightmass\` holds only `Public\*.h` (ImportExport.h, MeshExport.h,
  SceneExport.h ...) and a TPS file. grep for overlap/wrap there: nothing. `grep -c "overlapping by"` over UnrealEditor-UnrealEd.dll
  and UnrealEditor-Engine.dll: only UnrealLightmass.exe has the "overlapping by %0.1f%%" string.
* So the exact normalisation (denominator, padding, thresholds for overlap vs wrap) CANNOT be quoted from source here.
  A web search found nothing authoritative either (a UDN/forum answer says it is "all in the Lightmass source"; one answer
  suggests it uses the build's texels). Everything in section 2 is therefore inference + what the shipped code proves; calibrate
  against real bakes before trusting the number.

## 1. What IS provable from shipped source
1. **Which UV channel**: `StaticMesh->GetLightMapCoordinateIndex()` (UV set, usually 1 or 2 for Datasmith: importer sets index 2
   default, `DatasmithStaticMeshImporter.cpp:586`). Sent to Lightmass as `FStaticMeshData.LightmapCoordinateIndex`
   (`Lightmass.cpp:1348`). Invalid index (>= LOD0 NumTexCoords) -> warning "StaticMesh has invalid LightMapCoordinateIndex."
   (`Lightmass.cpp:1322-1332`, checks LOD0 only).
2. **All LODs are exported** to Lightmass (`Lightmass.cpp:1351` loops `LODResources`), each with the same coordinate index. Instanced
   meshes warn that LOD1+ may be wrong unless lightmap UVs are the same across LODs (`InstancedStaticMesh.cpp:2914`). Which LODs Lightmass
   rates for the percentage is unknown (closed source); the editor's own helper below checks every LOD. A web hit claims LOD0 drives the bake.
3. **Resolution per component**: `UStaticMeshComponent::GetLightMapResolution` (`StaticMeshComponent.cpp:2672-2690`):
   `bOverrideLightMapRes ? OverriddenLightMapRes : StaticMesh->GetLightMapResolution()`, square (W = H), returns bPadded = true
   (padding is on for static meshes; `StaticMeshLight.cpp:270` `GAllowLightmapPadding ? LMPT_NormalPadding : LMPT_NoPadding`).
   Component override is forced to a multiple of 4, min 4 (`StaticMeshComponent.cpp:1969-1970, 2283-2285`).
   Mesh res 0 means "no lightmap" (`StaticMeshLight.cpp:543/566/607/628`).
4. **Instanced static mesh components**: one texture mapping per (LOD, instance) with the component's W x H each
   (`InstancedStaticMesh.cpp:2858, 2934`, `FStaticLightingTextureMapping_InstancedStaticMesh`); the instance grid is packed into one big
   lightmap and reduced automatically if too big (warnings `2888-2904`). Every instance shares the mesh's UVs, so a mesh-level UV check
   covers all of them; the percentage is per mesh/component mapping, not per instance.
5. **The editor's own triangle-level checker** (not the Map Check percentage, different output): `UStaticMesh::CheckLightMapUVs`,
   `E:\Source\Runtime\Engine\Private\StaticMesh.cpp:10267`, local `CheckLODLightMapUVs` at `10385-10443`:
   * every LOD (`for CurLODModelIndex < NumLods`, ~10456); UV channel = `GetLightMapCoordinateIndex()`, falling back to 1 if <= 0 and >1 texcoords (~10460-10462);
   * a triangle pair overlaps if the **centroid of A is inside B or centroid of B is inside A** (`IsPointInTriangle`, lines ~10428-10436);
     each overlapping pair adds 2 to the count and each triangle is counted once as "already overlapping" (`TriangleOverlapCounts`, O(n^2));
   * out of range = any UV outside 0..1 (`AreUVsOutOfRange`) -> "out-of-bound UVs" (this is the closest engine analogue of "wrapping");
   * output is a triangle count: `"[%ls, LOD %i] %i triangles with overlapping UVs (of %i) (UV set %i)"` (line ~10492). Not a percentage, no resolution, no texels.
   Reachable from FBX import only (`FbxStaticMeshImport.cpp:2113`, behind `bWarnOnBadLightmapUVs = false`, line 2107), plus a UFUNCTION-less static (callable from C++).

## 2. Best reconstruction of the Lightmass percentage (UNVERIFIED, see section 0)
Known behaviour of Lightmass texture mappings: it rasterises each mapped triangle into a W x H texel grid (W,H = component lightmap res
from item 3, i.e. padding texels are an extra border on the packed lightmap, not in the grid being measured), flags a texel as
**overlapped** when it is claimed by more than one triangle that is not an adjacent sibling in the same chart, and flags **wrapping** when
UVs leave 0..1 (the "Object has wrapping UVs" message). `%` is most probably `100 * overlapped_texels / mapped_texels` (texels covered at all),
printed with one decimal. Whether the denominator is mapped texels or W*H, whether a coverage threshold or conservative rasterisation
is used, and the message gating threshold are unknown. Treat as an estimate to calibrate (see doubts).

```python
def lightmap_overlap_pct(tris_uv1, res):            # tris_uv1: [(uv_a, uv_b, uv_c)] for the LIGHTMAP channel; res = int
    # res = comp.overridden_light_map_res if comp.override_light_map_res else mesh.light_map_resolution  (square)
    owner = {}                                      # (x, y) -> triangle id that claimed the texel
    overlapped = set(); mapped = set()
    for t, (a, b, c) in enumerate(tris_uv1):
        if any(not (0.0 <= p.x <= 1.0 and 0.0 <= p.y <= 1.0) for p in (a, b, c)):
            wrapping = True                         # -> "Object has wrapping UVs"
        for (x, y) in rasterize_texels(a * res, b * res, c * res):   # texel centres inside the triangle, plus edge coverage
            mapped.add((x, y))
            if (x, y) in owner and owner[(x, y)] != t and not same_chart_neighbours(owner[(x, y)], t):
                overlapped.add((x, y))              # second triangle on a texel
            owner.setdefault((x, y), t)
    return 100.0 * len(overlapped) / max(1, len(mapped))
```
Inputs needed per component: lightmap UV channel index (mesh `light_map_coordinate_index`), the triangle list of that channel (LOD0, and LODs if
checking all), and `res` as above. Instanced components: same mesh result; resolution = component's own res.
Cross-check: also reproduce the engine's centroid-in-triangle test (item 5) as a pure-engine reference.

## C1. glTF exporter lightmap readback
`E:\Plugins\Enterprise\GLTFExporter\Source\GLTFExporter\Private\Tasks\GLTFDelayedTextureTasks.cpp:109-118`:
```
void FGLTFDelayedTextureLightMapTask::Process()
{
	FGLTFTextureUtilities::FullyLoad(LightMap);
	const FIntPoint Size = FGLTFTextureUtilities::GetInGameSize(LightMap);
	UTextureRenderTarget2D* RenderTarget = FGLTFTextureUtilities::CreateRenderTarget(Size, false);
	// TODO: preserve maximum image quality (avoid compression artifacts) by copying source data (and adjustments) to a temp texture
	FGLTFTextureUtilities::DrawTexture(RenderTarget, LightMap);
	... ReadPixels(RenderTarget, *Pixels)
```
It does NOT read source data: it draws the in-game (platform, possibly compressed, streamed-in) `ULightMapTexture2D` into a render target and reads
that back (the TODO says so; same pattern for ordinary textures, line 32-35). The texture used is `LightMapInteraction.GetTexture(true)` of LOD index 0 only
(`GLTFLightMapConverters.cpp:36-59`, "TODO: why is this zero?"), with scale/add/coordinate bias exported as metadata (`:67-78`). Consequently
`LightmassWorldInfoSettings.compress_lightmaps` (which controls the block-compression of the baked lightmap texture) DOES change what is exported:
compressed -> DXT/BC artefacts baked into the glTF image. (I did not trace where compress_lightmaps is consumed; the inference rests on the above code.)
Also GLTFExportOptions.export_lightmaps exists (SPIKE: present).

## C2. Datasmith / Twinmotion .udatasmith import defaults
`E:\Plugins\Enterprise\DatasmithContent\Source\DatasmithContent\Private\DatasmithImportOptions.cpp:129-133`:
```
FDatasmithStaticMeshImportOptions::FDatasmithStaticMeshImportOptions()
	: MinLightmapResolution( EDatasmithImportLightmapMin::LIGHTMAP_64 )
	, MaxLightmapResolution( EDatasmithImportLightmapMax::LIGHTMAP_512 )
	, bGenerateLightmapUVs( true )
	, bRemoveDegenerates( true )
```
=> min 64, max 512, generate lightmap UVs = true (the UI may override in the import dialog). Per-mesh resolution
(`DatasmithStaticMeshImporter.cpp:578-586`): `LightmapSize = GetLightmapSize(LightmapWeight, Min, Max)`, `StaticMeshTemplate->LightMapResolution = LightmapSize`,
`LightMapCoordinateIndex = 2` default; `GetLightmapSize` (`:58-71`): `WeightedSize = Min*(1-w) + w*Max; size = Min; while (WeightedSize > size) size *= 2; clamp 0..4096`
(so powers of two from Min). The weight is per scene (`CalculateMeshesLightmapWeights`, `:707-750`): `weight = (sqrt(area/MaxArea) + sqrt(Surface2D/MaxSurface2D)) / MaxWeight`
over all meshes of the scene (area and bbox dims come from the Datasmith mesh element). Build settings (`:671-674`): `bGenerateLightmapUVs` as option unless the file brings its own lightmap UV channel
(`MeshElement->GetLightmapCoordinateIndex()` has data -> imported lightmap kept, generation off, `:607-614`), `SrcLightmapIndex` = lightmap source UV or first open channel, `DstLightmapIndex` = first open channel, `MinLightmapResolution = Min` (64 default).
Separate Dataprep helper `UDatasmithStaticMeshBlueprintLibrary::ComputeLightmapResolution` (`DatasmithBlueprintLibrary.cpp:1065-1123`): `floor(UVDensity * IdealRatio)` rounded up to a multiple of 4, min 4 (IdealRatio default 0.2).

## Calibration (step 3, 2026-12-11): section 2's reconstruction does NOT reproduce Lightmass
Data: `Tools/editor/ws_uv_dump.py` on Serre_GRP01 (LOD0..n render-data triangles of the lightmap channel, 3D corners, build
settings) for the four meshes Lightmass reported in `Tests/fixtures/lightmass_serre.log` and seven it did not. All 11 have
`min_lightmap_resolution` 64 and `generate_lightmap_u_vs` on (src = dst channel). Component resolutions are today's; the coordinator
confirmed at most one component was resized after the bake. Candidates measured on LOD0 at the component resolution (charts = triangles
joined by an edge with the same UVs AND the same 3D corners; "covered" = denominator of texels touched at all):

| candidate | Kids_Game_P7Z @32 | Rock_3 @64 | Rock_5 @64 | Bridge_01 @64 | BackyardTable @32 (not reported) | Kids_Game_S25 @32 (not reported) |
| --- | --- | --- | --- | --- | --- | --- |
| **Lightmass** | **33.3** | **14.5** | **14.2** | **12.5** | < ~1 | < ~1 |
| legacy: centre sampling, 128 grid, per triangle (old audit) | 0.0 | 0.7 | 0.4 | 0.8 | - | - |
| texel centres at res, per chart | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| texel footprint (triangle touches the texel square), per chart, / covered | 8.0 | 0.1 | 0.1 | 0.4 | 25.3 | 7.8 |
| same, / res x res | 7.5 | 0.0 | 0.0 | 0.2 | 24.3 | 7.4 |
| same on the padded grid (res - 2 inner + 1-texel border) | 18.5 | 0.1 | 0.1 | 0.5 | 25.6 | 19.7 |
| footprint grown by 0.5 texel | 99.2 | 9.6 | 17.0 | 11.4 | 85.9 | 95.5 |
| footprint + 1-texel padding border per chart | 100 | 76.8 | 78.3 | 76.5 | 97.6 | 99.7 |
| texel centres + 1-texel padding border, / covered-with-border | 34.2 | 15.4 | 2.6 | 28.6 | 64.8 | 20.6 |
| padded grid, 5 samples per texel (centre + corners), per chart | 33.3 | 0.0 | 0.0 | 0.0 | 23.5 | 8.3 |
| per triangle instead of per chart (any of the above) | footprint: 100 / 84 / 75 / 99.5 on the four, 95 on the table | | | | | |
| **kept: real overlap, one owner per sample (half-open scanline), 256 grid (texel grid above 256, at most 512), per triangle** | 0.37 (0.19 on the quantised fixture) | 0.47 | 0.89 | 0.17 | 0.00 | 0.00 |

Best max error over the four: 14.5 points (padded 5-sample: Kids exact, the rocks and the bridge 0). No candidate lands within
+-3 points on all four, and none can, for two measured reasons:
* **Rock_5 and Rock_5_2 are identical** (same 13,998 triangles, same lightmap UVs, same 3D positions, both lit at 64, both Static,
  overridden) and Lightmass reported Rock_5 at 14.2 % and Rock_5_2 not at all. Kids_Game_S25 vs Kids_Game_P7Z is nearly the same
  pair (both at 32, same layout defect, 2.7 % vs 0.8 % of the square used). Whatever decides the percentage is not in (UVs, resolution).
* **Texel footprints are not what Lightmass counts:** the table (100 normal charts, 40 % of the square, lit at 32) shares texel
  footprints on 23-31 % of its texels under every footprint candidate, and Lightmass did not report it.
* LODs do not settle it either: Rock_5's other values (1.9 / 1.6 / 1.1 %) do look like its LOD1-3 mappings (the coordinator's reading),
  but no candidate gives 14.2 / 1.9 / 1.6 / 1.1 on Rock_5's LOD0-3 (footprint grown 0.5: 17.0 / 24.9 / 14.4 / 0.8), and every candidate
  rates Kids_Game_P7Z's LOD1 (64 texels, all shared) at 100 % while Lightmass sent one Kids message.

What the four DO share, and the seven do not (except the two twins above): a **collapsed layout**. Each has 800-1,750 charts
(LOD0) shrunk to sub-texel dots on a grid of 4/124 of the square (2 texels at 64, 1 at 32), using 0.6-2.7 % of the map:

| mesh @res | Lightmass | UV area used (256 grid) | islands | surface in islands under 2x2 texels at res | at 2 x res |
| --- | --- | --- | --- | --- | --- |
| Kids_Game_P7Z @32 | 33.3 | 0.008 | 1,751 | 100 % | 100 % |
| Rock_3 @64 | 14.5 | 0.006 | 1,140 | 100 % | 96 % |
| Rock_5 @64 | 14.2 | 0.012 | 1,155 | 61 % | 47 % |
| Bridge_01 @64 | 12.5 | 0.027 | 818 | 100 % | 56 % |
| Rock_5_2 @64 (identical to Rock_5) | - | 0.012 | 1,155 | 61 % | 47 % |
| Kids_Game_S25 @32 | - | 0.026 | 773 | 100 % | 82 % |
| Rock_8 @256 | - | 0.126 | 672 | 4 % | 2 % |
| BackyardTable21Bench_02_8 @32 | - | 0.399 | 100 | 27 % | 3 % |
| Wooden_Planks @32 | - | 0.351 | 143 | 11 % | 4 % |
| Rock_7 @32 / @64 | - | 0.609 | 57 | 3 % | 2 % |
| Cylinder_1m_2 @32 | - | 0.726 | 6 | 0 % | 0 % |

So bake_rules (step 3) does this, conservatively:
* `MeshFacts.overlap(res)` = the kept row above (real overlap; flags nothing on these 11 at overlap_max 5 %, so no false alarm);
  the profiles' overlap_max went to 0.05.
* `uv-islands-tiny` (warn) fires when over `TINY_SHARE_MAX` = 40 % of the surface is in islands under `tiny_island_texels`^2 texels
  at the component's resolution (four: 61-100 %; the unflagged normal layouts: 0-27 %); a collapsed layout (`UV_COLLAPSED`: under
  5 % of the map used) gets `regen_uvs`, because raising the resolution does not help (47-100 % still tiny at twice the resolution).
  It flags all four meshes Lightmass reported, plus Rock_5_2 and Kids_Game_S25, which carry the same defect (Lightmass' silence
  on them is the unexplained part).
* Test data: `Tests/fixtures/uv_serre_four.json.gz` (LOD0 of the four + the table, indexed, UV x 1e5 and 0.1 mm integers, 2.0 MB);
  `Tests/test_bake_uv.py` pins these decisions.
* Cost (pure Python, engine interpreter): 0.8 s for Kids_Game_P7Z's 85 k triangles (islands + utilisation + overlap), 0.1 s for a
  14 k-triangle rock. Serre's deep audit checks 263 meshes / 732 k LOD0 triangles: ~6 s of measures plus the triangle read
  (ws_uv_dump: 10-30 k triangles/s with get_triangle_u_vs, i.e. 25-75 s), about 1-1.5 min in all (estimate, not timed in Unreal).

## Regen gate (2026-12-11): xatlas keeps a dense mesh collapsed; PatchBuilder sized for the map

The first `regen_uvs` gate (a COPY of Rock_5, res 64) ran end to end in 1.2 s with no API error, but xatlas cut the
13,998-triangle rock into 1,000 charts, all sub-texel on 64 x 64 = 4,096 texels: before {util 0.012, islands 1,155,
tiny 1,153 (61 %)}, after {util 0.022, islands 1,000, tiny 1,000 (100 %)}. A collapsed layout stays collapsed while the
chart COUNT is over what the map can carry, so `regen_lightmap_uvs` now picks the generator by the resolution:
* over res^2 / 8 triangles (64 px: 512) -> `auto_generate_patch_builder_mesh_u_vs`, `initial_patch_count` =
  clamp((res / 8)^2, 6, 256) (64 px -> 64), `min_patch_size` = triangles / (4 x patches), `patch_merging_metric_thresh`
  3.0 and `patch_merging_angle_thresh` 90 (defaults 1.5 / 45: merge aggressively), `auto_pack` at res; under it xatlas.
  Then the usual repack for res.
* the result is MEASURED in memory before anything is written (islands, tiny share at res): still over `TINY_SHARE_MAX`
  -> once more at half the patch count (min 4; xatlas falls back to PatchBuilder at the full count first); still
  collapsed -> nothing written, the hard rows "fail" (fix in the source) with the tries in reason + metrics.
* over res^2 / 2 triangles (even 6 patches would be sub-texel) the mesh is packed for the largest of `mesh_res` (the
  density rule's target) and the reason says so.
* metrics: `generator`, `patches`, `uv_tries`, `pack_res`. Not yet run in Unreal: the gate has to re-run on the Rock_5
  copy to see whether 64 (or 32) PatchBuilder patches actually clear 40 % tiny at 64 px.

## Regen gate result, PatchBuilder (2026-12-11, orchestrator)

A copy of Serre_GRP01's Rock_5 (13,998 triangles, lit at 64 px), `bake_rules.regen_lightmap_uvs(copy, 64)` on main
after step 3b: before {utilisation 0.012, islands 1155, tiny (1153, 61 %)}, after {utilisation 0.371, islands 52,
tiny (0, 0 %)}, stretch 1.48 -> 2.85, real overlap unchanged (0.9 %), 0.5 s; saved (`save_loaded_asset` True), and
the reloaded asset reads the same facts (build settings: generate_lightmap_u_vs False, src = dst = channel 3,
min 64). xatlas alone had left 1,000 sub-texel charts: the generator choice by resolution is what makes the repair
work. Still to see in a bake: whether a 52-chart layout at 64 px lights the rock without seams (step 7).

## Fallback, not failure (2026-12-11, after Serre_GRP01's tm-step all)

The audit step stopped the run: "WEBSHIP_AUDIT FAIL 0 fixes applied, then: 3 of 13 bake changes failed (10 applied)".
Kids_Game_P7Z (85,717 triangles at 64) and Group_2_2 (32) stayed collapsed after PatchBuilder (46 % / 100 % tiny);
Kids_Game_S25 (68,672 triangles) came back from the write with 68,654 (18 degenerate triangles dropped) and the strict
count check restored and raised. Effects / start / vr / bake never ran. The owner's rule (PLAN_BAKE_AUDIT.md) is that
only what the source must fix stops the run, so:
* collapsed after regen (`UVCollapsed`) -> `_collapse_fallback`: the mesh's plain components get `volumetric`, applied
  in the same `run_actions` (`fallback_rows`, appended to the rows, `fallback_applied` on those that ran), severity
  warn, reason "... charts cannot fit a lightmap at <res>: lit by the volumetric lightmap"; instancers stay warn with
  no action (Lightmass ignores Force volumetric on them); "fail" + raise only for a row that covers no component
  (no `targets`). The rules now give every regen row its `targets` (component, kind) and `lightmap_max`.
* pre-check: LOD0 triangles over lightmap_max^2 / 2 -> the same fallback without generating (at 1024 that is over
  524,288 triangles: none of Serre's three meshes, which take the regen-then-fallback path).
* `write_check`: material slots equal, at most 0.1 % triangles dropped (`TRI_DROP_MAX`, none added); the count is in
  `metrics.dropped_tris` and the reason.
* tm_audit: `audit_outcome` decides; PASS "<n> fixes, <m> fallbacks (volumetric), <k> warn, <i> info remain", FAIL only
  on "fail" rows or a real action error. The post-fix report keeps the fallback rows (`with_carried`: once volumetric
  they leave the UV rules), labelled "Force volumetric lightmap (fallback)"; it is rebuilt whenever there are any,
  even when only an instancer fell back (nothing applied), and a re-audit row on the same (rule, component) is
  dropped (a fallen-back instancer stays lightmapped, so the re-audit fires on it again). A component another row
  already made volumetric in the same run still counts as a fallback (once). Not yet run in Unreal.

## "Identical before and after" is PatchBuilder's own overlap (2026-12-11, after 3c)

`tm-step audit` failed on Bridge_01 (uv-overlap "0.1039 after regenerating (was 0.1039; PatchBuilder 256 patches, packed
for 128): original kept"), Triangle_Net_01 (0.736, PatchBuilder 64) and Rope_3D_Model_01 (0.528, PatchBuilder 16). The
suspicion was a write that never reached the render data. It is not (diagnostic on copies, worktree code):
* Bridge_01 is not Nanite, LOD0 reduction 100 %, 4 LODs, build settings already `generate_lightmap_u_vs` False and
  src = dst = 1; Rock_5 the same (channel 3). Source model, render data, max available and hi-res read the same layout
  (102 islands, utilisation 0.3956, overlap 0.104), before and after the regen.
* The DynamicMesh `_generate_lightmap_uvs` produced, BEFORE any write, is already identical to the asset's layout
  (same UV hash). Started from an xatlas layout instead, PatchBuilder 256 (3.0 / 90) gives back the same hash: the
  generator is deterministic and the mesh already carries its output. Bridge_01, Triangle_Net_01, Rope_3D_Model_01
  and Rock_5 were all saved at 14:03 today by an earlier audit run.
* That run fired on uv-islands-tiny (Bridge_01 at 64 in the recorded fixture: 818 islands, 100 % tiny, real overlap
  0.17 %) and kept PatchBuilder's layout because the tiny share improved; nothing measured its overlap. The next audit
  fired uv-overlap on PatchBuilder's own folds, regenerated the same layout, and "no improvement" restored it.
* PatchBuilder overlaps at every setting tried: Bridge_01 at 128, 256 patches 10.4 % (defaults 1.5 / 45: 10.0 %),
  128 patches 15 %, 64 patches 81 %; Triangle_Net_01 at 64, 74-85 %; Rope_3D_Model_01 at 32, 53-64 %. xatlas: 0 % on
  all three, tiny 8 % / 7 % / 100 %.

So:
* `_generate_lightmap_uvs` measures each try's real overlap at the packing resolution and rejects one over
  `overlap_max` (metrics `overlap_max` on every regen row, `OVERLAP_MAX_DEFAULT` 0.05 without one); a PatchBuilder try
  rejected for overlap adds xatlas as the last try. All rejected -> `UVCollapsed` ("collapsed or overlapping"), the
  volumetric fallback as before. Each try in `uv_tries` carries `overlap` and `rejected`.
* `regen_lightmap_uvs` checks the effect: the generated layout equal to the one the mesh has -> `UVNotFixed`, nothing
  written; after the write the RENDER DATA is re-read and must show the generated islands / utilisation
  (`same_layout`), else restored + `UVNotFixed` ("the engine did not apply the written lightmap UVs").
* `act_regen_uvs`: no lower metric, or another hard rule pushed over its limit by the regen (`_regressed`, the
  mistake that saved Bridge_01's 10 %), restores with `UVNotFixed`. Not fixed is not an action error: every row of the
  mesh keeps its metric, turns "fail" ("...: fix in the source", `not_fixed`), counts no fix; `carried_rows` keeps them
  over the re-audit's plain warn, so the gate lists them and tm_audit FAILs with "N source-side problems".
* `dispatch` raises `ApplyError` with `.applied`; tm_audit's FAIL line reads it (it said "0 fixes applied" while 6 had
  been).

Gate on copies (worktree code, regen then save, measured again in a NEW process after a reload from disk):

| Copy | Before | After (and reloaded) |
| --- | --- | --- |
| Bridge_01 @128 | overlap 0.104, util 0.396, 102 islands, stretch 9.32 | xatlas (PatchBuilder 256 / 128 rejected: 10.4 / 15.1 %): overlap 0, util 0.331, 969 islands, tiny 8 %, stretch 1.44 |
| Triangle_Net_01 @64 | overlap 0.736, util 0.175, 64 islands, stretch 34 | xatlas (PatchBuilder 64 / 32 rejected: 74 / 81 %): overlap 0, util 0.106, 103 islands, tiny 7 %, stretch 7.96 |
| Rope_3D_Model_01 @32 | overlap 0.528, util 0.191, 18 islands | `UVCollapsed`, nothing written (PatchBuilder 53 / 59 % overlap, xatlas 100 % tiny): the volumetric fallback |

The render data re-read matched the generated layout on both written copies (969 / 0.3309, 103 / 0.1064). Serre's
three real assets still carry the 14:03 PatchBuilder layouts; the next audit with this code replaces Bridge_01's and
Triangle_Net_01's and sends Rope_3D_Model_01 to the volumetric lightmap. Not yet seen: a bake of the xatlas layouts.

Tolerances (fix-up): the render-data re-read matches the generated layout within max(2, 1 %) islands and 0.01 utilisation,
because the engine's build drops degenerate triangles (write_check allows 0.1 %) and that can split or remove an island.
A regression needs the rule over its limit AND worse by max(0.005, 10 %): the accept test runs on the packing grid, the
audit on each component's grid (finer above 256), so a layout accepted at 0.048 can read 0.052 later.

## 3e: the overlap warnings after the first full run (2026-12-11, after Serre_GRP01's Production bake)

The bake (Production, 7 min 53 s, 22 warnings) no longer warned on the four original meshes, and warned on four
others: DishCabinet01Washer 32.3 %, Cabinet_028 21.7 %, Kitchen_Trolley_MHP 8.0 %, Rock_5 1.6 %. The 14:48 audit had
listed the first two only as uv-islands-tiny **information** (density-sized), the trolley only as uv-utilisation info,
Rock_5 not at all. Data (read headless, worktree code, map and assets untouched): every LOD of the four meshes and of
Rock_5_2 (render data, lightmap channel, 3D), every component using them, and their build settings read on copies.
Recorded in `Tests/fixtures/uv_serre_3e.json.gz` (LODs, engine values); the log lines in
`Tests/fixtures/lightmass_serre_1211.log`.

What the bake log says per mesh: one line per (component, LOD) mapping, deduplicated values only.

| Mesh | Components @res | LODs | Lines | Values |
| --- | --- | --- | --- | --- |
| DishCabinet01Washer | 1 @32 | 5 | 3 | 32.3, 24.7, 2.4 |
| Cabinet_028 | 2 @32 (same scale) | 5 | 9 | 21.7, 13.5, 12.9, 10.4 (twice each), 12.6 (once) |
| Kitchen_Trolley_MHP | 1 @32 | 5 | 1 | 8.0 |
| Rock_5 | 2 @128 (scale 0.66, 0.58) | 4 | 8 | 1.6 (x4), 1.1 (x4) |
| Rock_5_2 (identical to Rock_5, every LOD) | 1 @128 (scale 0.77) | 4 | 0 | - |

**The layouts are the engine's own, not PatchBuilder's.** On copies, the three meshes read `generate_lightmap_u_vs`
True, `min_lightmap_resolution` 32 (regen_uvs writes False): Unreal's generator packed them for 32 (consistent with the
padding rule's `set_min_lightmap_res`). Only Rock_5's LOD0 is a PatchBuilder result (184 islands at 128); its LOD1-3
are the imported originals (579 / 280 / 22 islands, 17 % / 6 % / 0 % tiny at 128), which regen_uvs never touches.

**The hypothesis (sub-texel charts packed closer than a texel share texels) is refuted by measurement.** At the baked
32, the charts' texel footprints (triangle touches the texel square) share at most 6 of the 380-650 texels they touch
(0-1.5 %) on every LOD of the three meshes; texel centres are never claimed by two charts. The engine's generator keeps a gutter of at
least one texel, even between sub-texel charts. Candidates (LOD0 / worst LOD, % of covered texels, charts = islands
with 3D corners):

| Mesh @res | Lightmass | real overlap, 256 grid (kept) | centres, per chart | footprint, per chart | footprint, padded grid | 5 samples, padded grid | footprint grown 0.5 texel | footprint at res/2, padded |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DishCabinet01Washer @32 | 32.3 | 0.0 / 0.3 | 0 / 0 | 1.5 / 1.5 | 1.2 / 1.2 | 0 / 0 | 10.6 / 15.6 | 25.5 / 33.9 |
| Cabinet_028 @32 | 21.7 | 0.0 / 0.1 | 0 / 0 | 0.5 / 0.5 | 0.6 / 0.6 | 0 / 0 | 8.8 / 13.7 | 26.7 / 28.7 |
| Kitchen_Trolley_MHP @32 | 8.0 | 0.6 / 0.6 | 0 / 0 | 0.8 / 0.8 | 0.9 / 0.9 | 0 / 0 | 4.3 / 16.5 | 29.3 / 31.6 |
| Rock_5 @128 | 1.6 | 0.5 / 1.1 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 2.1 / 2.1 | 3.7 / 3.7 |
| Kids_Game_P7Z @32 (12-10) | 33.3 | 0.2 | 0 | 8.0 | 18.4 | 33.3 | 99.2 | 100 |
| Rock_3 @64 (12-10) | 14.5 | 0.5 | 0 | 0.1 | 0.1 | 1.2 | 9.6 | 22.8 |
| Rock_5 @64 (12-10) | 14.2 | 0.9 | 0 | 0.1 | 0.1 | 0.8 | 17.0 | 26.4 |
| Bridge_01 @64 (12-10) | 12.5 | 0.2 | 0 | 0.4 | 0.5 | 0.4 | 11.4 | 21.1 |

A systematic search over 80 variants (charts with / without 3D corners x grid res / padded res-2 x fill rule: centre,
centre + 4 corners, 4 and 9 sub-samples, footprint x denominator: covered by that rule / centre-covered x LOD0 / worst
LOD) found none within 3 points on the seven meshes: best worst-case error **30.8 points** (footprint per chart, which
reads the three new meshes at 0.5-1.5 %). The other variants tried above do no better. So: **no parity, and our
measure is unchanged** (no fill rule matched, so none was implemented; the cost stays as in step 3, 0.6 s for
Kids_Game_P7Z's 85,717 triangles, measured again today). Why it cannot be reached from (UVs, resolution):
* Rock_5 and Rock_5_2 are identical on every LOD, lit at the same 128: 8 lines against none, the 12-10 asymmetry again.
* The same bake did NOT warn on 14 BackyardTable meshes (100 % of their surface in tiny islands at 32), Pub_counter_15
  and _17 (79 %), or the 7 %-utilisation Group meshes, while it warned on DishCabinet01Washer (85 %) and
  Kitchen_Trolley_MHP (33 %, 4.7 % used). Neither tiny share nor utilisation separates warned from silent meshes.
* What the engine's lines do show: one value per LOD mapping (Cabinet_028's five values, twice, for two identical
  components), so the LODs are rated too; the worst value is not always LOD0's.
The Lightmass source is not shipped (step 0), so the numerator is unknown. The engine stays the oracle: the bake
report's new line lists its warnings the audit did not act on (below), and Tests/test_bake_uv.py pins the non-parity.

Rule (`rule_uv_islands_tiny`): **stays informational** where it was. A first version of 3e made every row over
TINY_SHARE_MAX act (regen_uvs on density-sized components and at lightmap_max); it was reverted, because the
measurement above refutes the premise it rested on: the engine's warning does not follow the tiny share (14 tables at
100 % tiny baked silent, Kitchen_Trolley_MHP at 33 % warned), so acting on it would regenerate or send to the
volumetric lightmap 25 meshes of the 14:48 report of which the engine complained about 2. Density-sized rows keep
action None, their reason now ending "the engine's overlap warning does not follow this share (3e: 14 tables at 100 %
tiny baked silent)"; raise_res stays where the resolution is the component's own, volumetric / nothing at
lightmap_max as before. Checked by replaying recorded facts through main's and the amended rules
(`bake_facts_serre.json`, `_mini`, `_scene`, and the 3e + four-mesh UVs as structure / prop / unclassed components):
the same rows, rule, label, action and severity, every one; only the density-sized tiny reason text differs. The 14:48
facts themselves were not recorded, but its 25 uv-islands-tiny rows were all density-sized information rows, the
branch whose action is unchanged.
The likelier source of the remaining engine warnings is the LODs: Lightmass rates every LOD mapping (Cabinet_028's
five values) and regen_uvs writes LOD0 only; Rock_5's 1.6 / 1.1 % come with its untouched imported LOD1-3, and
`lod_uv_copy` (LOD0's lightmap UVs to the LODs) is not built.
Kept from 3e: `regen_pack_res` steps up through the mesh's resolutions (now and the density target) to the first one
PatchBuilder's charts fit (triangles <= res^2 / 2), else the largest; a generated layout's tiny share is judged at the
**smallest baked resolution** (`tiny_res`; before, at the packing resolution, which let a layout packed for a bigger
map pass while it was tiny where it is baked); none passes -> UVCollapsed -> the volumetric fallback (plain
components), warn without action (instancers). These apply whenever regen_uvs runs (collapsed layouts, uv-overlap,
uv-range).

Gate on copies (`/Game/TM/Serre_GRP01/_AuditGate/`, worktree code, `regen_lightmap_uvs(copy, regen_pack_res(...),
tiny_res=32)`, saved, re-read in a new process, deleted; run with the first, acting version of the rule, so it shows
what regen_uvs does with these meshes, not what the audit now asks for):

| Copy @32 | Before (overlap at 32, utilisation, islands, tiny) | Tries | Outcome (re-read after reload) |
| --- | --- | --- | --- |
| DishCabinet01Washer, 5,468 tris | 0.03 %, 0.058, 209, 85 % | PatchBuilder 16: 3 % tiny but 40 % overlap; 8: 86 % overlap; xatlas: 434 islands, 79 % tiny | UVCollapsed: nothing written, the volumetric fallback; unchanged |
| Cabinet_028, 5,784 tris | 0.03 %, 0.054, 227, 48 % | PatchBuilder 16: 43 % overlap; 8: 48 %; xatlas: 302 islands, 100 % tiny | UVCollapsed: volumetric fallback; unchanged |
| Kitchen_Trolley_MHP, 1,916 tris (the rule does not fire: 33 %) | 0.62 %, 0.047, 155, 33 % | PatchBuilder 16: 24 % overlap; 8: 75 %; xatlas kept | 0 %, 0.050, 160, 33 %, stretch 1.96 -> 1.24, generation off; same after reload. Its LOD1-4 kept their UVs |

0.3-0.4 s per mesh. The engine's number after these changes is **unverified** (no bake was allowed: the map and the
real assets were not touched). At 64 the existing layouts would clear the limit (Dish 19 %, Cabinet 25 % tiny); the
density rule chose 32. Under the amended rule neither mesh is regenerated (information).

Oracle line (`bake_log.oracle_left`): after a bake, `WEBSHIP_BAKEREPORT PASS ... oracle: N overlap warnings left
(names)`, N in intake `steps.bakereport.oracle_left`: the meshes Lightmass warned on that the audit did not turn into a
fix or fallback, read from intake `steps.audit.uv_handled` (tm_audit now records `bake_rules.uv_handled`: meshes a
regen / volumetric / resolution action ran on) or, for older runs, from bake_audit.md's Action column. Today's bake:
4 left (DishCabinet01Washer 32.3 %, Cabinet_028 21.7 %, Kitchen_Trolley_MHP 8.0 %, Rock_5 1.6 %). Exit 0 always.

Found on the way: Serre_GRP01's intake.json (rewritten 15:44) starts with a UTF-8 BOM, which `intake.load_intake` and
bake_log read as `{}` (the tm steps lose "map"; `bakereport` would have rewritten intake.json with bake_last alone).
Both now read utf-8-sig, and bake_log refuses to rewrite an intake.json it cannot parse.
Open: regen_uvs writes LOD0 only, while Lightmass bakes and warns per LOD (Rock_5's 1.6 / 1.1 % come with its untouched
imported LOD1-3); `lod_uv_copy` is still not built.

## 3f: `lod_uv_copy`, LOD0's lightmap UVs onto the LODs (2026-12-11)

Built: `bake_rules.act_lod_uv_copy` (was a stub) and the rule `lod-uv-follow` widened from "the meshes the web trim
swaps" to every lightmapped multi-LOD mesh, because Lightmass bakes and rates every (component, LOD) mapping (3e).
Reworked the same day after review (back faces, collapsed UV triangles, LODs of a regenerated LOD0, reload instead of
restore, one row per mesh, query cost); the numbers below are the reworked code's.

**Method.** "Follows" (`lod_follow`, pure Python): at each LOD n triangle's centroid, the LOD's UV (mean of its
corners) against LOD0's UV at the nearest point of LOD0's surface **facing the same way** (closest point on a LOD0
triangle, its three UVs interpolated by the barycentrics; among LOD0 triangles within `facing_tol` of the nearest,
1 cm or 10 % of a grid cell, at most 2 % of the diagonal, one whose normal agrees with the LOD triangle's wins: a
decimated face of a 2 cm shelf can sit nearer the back face; on a UV seam the smallest of the equally near answers).
A triangle is also off when its UVs are **collapsed or flipped** against the chart its centroid lies in (UV area under
1 % of its 3D area x the chart's UV density, or wound against the chart). Weighted by 3D area; a LOD follows when at
most 5 % of its surface is off (UV distance over 0.02, `LOD_FOLLOW_UV` = `web_trim.LM_UV_MATCH`, or collapsed).
Centroids, not corners: a decimated LOD's vertices sit on LOD0's seams, where a corner has one right answer per chart.
The copy (`lod_uv_transfer`): the corners of up to 200 triangles first decide whether the LOD is a decimation at all;
then per LOD triangle, the centroid's nearest same-facing LOD0 triangle picks ONE chart, and each corner takes LOD0's
interpolated UV at its nearest point on that chart (a sub-index per chart; a corner past the chart's edge is clamped
onto it). Per-corner nearest points would give a seam-straddling triangle corners in two charts and stretch it across
the atlas. Spatial queries: a uniform grid on LOD0's triangles (median edge x 2 per cell, triangles covering over 4,000
cells in a list tested on every query), searched from the first ring that reaches the grid, with a box test before the
exact closest point (`SurfaceIndex`, ~0.25 ms a query on Kids_Game_P7Z's 85,717 triangles; the first version took
3 ms). Geometry Script's own `TransferMeshUVsByProjection` projects along one direction and transfers no seams, so it
was not used; `GeometryScript_MeshSpatial` was not needed.

Unreal side (`copy_lod_lightmap_uvs`): per LOD n, the render data measured first (follows -> nothing; our impostor
cards, over 60,000 triangles, unreadable -> kept, nothing written). An imported LOD (it has a source model): LOD0's
render-data UVs projected onto the source triangles; not a decimation (corners' P90 distance to LOD0's surface over
10 % of its diagonal) -> kept; the projected UVs are **judged before the write** (`lod_copy_verdict`: lower off share,
at most 5 % of the surface collapsed or flipped, overlap not pushed over `overlap_max`) and every triangle must have
taken them in memory. Then build settings `generate_lightmap_u_vs` False, src = dst = the lightmap channel (asserted
again after the write), the LOD written (keeping its recompute settings), and the render data re-read and judged
again. A failure there is **not** undone by re-writing the original source model (the engine does not give it back
bit for bit: a re-written Kids_Game_P7Z LOD3 read 1,520 islands instead of 1,499): the asset is **reloaded from disk**
(`EditorLoadingAndSavingUtils.reload_packages`), every unsaved change dropped, and the pass runs again without that
LOD; a reload that fails means the mesh is never saved (an action error). A LOD the build reduces from LOD0 (no source
model): only its build settings (writing it would freeze the reduction: `CopyMeshToStaticMesh` resets a written LOD's
reduction settings); no such LOD was met, so that path is **untested**. Saved once per mesh when a LOD changed. A
mesh where no LOD changed keeps a "warn" row marked `unchanged`: no fix counted, not carried, not listed as "fix in
the source", never a "fail".

The rule: ONE row per mesh (on its first component, "(x N components)"), so a mesh placed 50 times is one fix and one
report row. It also fires on every multi-LOD mesh whose LOD0 this run's `regen_uvs` rewrites, whatever the facts say
(they were measured against the old LOD0), and `run_actions` runs `lod_uv_copy` rows after every other action, so the
copy reads the new LOD0; a mesh whose regen fell back to the volumetric lightmap is left alone.
`web_trim.lightmap_uvs_match` uses the same measure (sampled on 400 triangles) and drops LOD0's reference after use,
so a LOD the audit copied is one the web trim keeps lit (the old nearest-corner median said "no" on Bridge_01's LOD3,
which follows: 1.3 % off).

Gate on copies (`/Game/TM/Serre_GRP01/_AuditGate/`, worktree code, saved, re-read in a NEW process after the reload,
deleted; off = share of the LOD's surface off LOD0's layout, collapsed included; overlap and tiny share at the baked
resolution):

| Copy @res | LOD (tris) | Before: off / overlap / islands | After, reloaded: off (collapsed) / overlap / islands / tiny |
| --- | --- | --- | --- |
| Rock_5 @128 | 1 (6,998) | 99.1 % / 0.89 % / 579 | 1.3 % (1.3 %) / 0.45 % / 208 / 0.6 % |
| | 2 (3,500) | 97.3 % / 1.11 % / 280 | 1.2 % (1.2 %) / 0.47 % / 253 / 2.7 % |
| | 3 (140) | 100 % / 0.57 % / 22 | 25.9 % (1.4 %) / 0.32 % / 95 / 4.9 % (kept: better, still "not following") |
| Bridge_01 @128 | 1-3 | 0.1 / 0.6 / 1.3 % off: already follows | unchanged (nothing written) |
| Triangle_Net_01 @64 | - | one LOD only | nothing to do |
| Kids_Game_P7Z @32 | 1-4 | 99.99 / 77 / 79 / 79 % off; LOD1 overlap 76 % | **unchanged**: refused before the write, 11 / 7 / 7 / 7 % of the surface would be collapsed or flipped (its LOD0 is itself collapsed: 100 % tiny at 32, the volumetric fallback's case) |
| Cabinet_028 @32 | 1 | 1.5 %: already follows | unchanged |
| | 2 / 3 / 4 | 41 / 99.7 / 99.9 % off, overlap 0.02-0.05 % | 0.05 / 0.03 / 0.04 % off, overlap 0.03 / 0 / 0 % |
| DishCabinet01Washer @32 | 1 / 2 / 3 / 4 | 32 / 99.9 / 97.5 / 100 % off, overlap 0.31 / 0.03 / 0.02 / 0 % | 0.2 / 0.07 / 0.05 / 0.2 % off, overlap 0.03 % on each |
| Cabinet_028, post-write failure forced on LOD3 | 3 | 99.7 % off, 218 islands | reverted by the reload: 99.7 % off, 218 islands, overlap 0.05 %, generation on, exactly the original; LOD2 / LOD4 copied again after the reload and saved |

What the review fixes changed in these numbers: before them DishCabinet01Washer's small LODs came out at 3.5-4 % real
overlap and Cabinet_028 LOD2 at 2.3 % (the back faces of the thin cabinet walls captured front triangles); now
0.03 % and 0.03 %. Kids_Game_P7Z's LODs had been written (0 % off by the centroid alone) with 7-11 % of their surface
squeezed or flipped; now refused. Rock_5 LOD1/2 read 1.3 / 1.2 % off instead of 0 %: their squeezed seam slivers now
count.
The brief's premise was half right: Rock_5's LOD1-3 are the imported originals (`generate_lightmap_u_vs` True), but
Bridge_01's LODs already follow its regenerated LOD0 and Triangle_Net_01 has no LOD. The tiny share of a copied LOD is
LOD0's (DishCabinet01Washer: LOD0 85 % tiny at 32, so are the LODs now); it is reported, not judged.
Found on the way: Kids_Game_P7Z's imported LOD1-4 render data hold 22 / 17 / 17 / 17 more triangles than their source
models, before any write; the write is checked against the triangles written (`write_check`, same 0.1 % tolerance).

Cost (headless, the action alone): Rock_5 3.9 s for 3 LODs, Cabinet_028 3.7 s, DishCabinet01Washer 2.8 s, Bridge_01
5.1 s (measuring only), Kids_Game_P7Z **136 s** for 4 LODs (82,300 triangles), nothing written: measuring, projecting
and judging. The same-facing preference widens each query's reach to `facing_tol`, so the box test lets more
triangles through than in the first version (57 s on Kids_Game_P7Z, writing). `LOD_COPY_MAX_TRIS` 60,000 caps a LOD.
The audit's fact (`lod_follow_of`, 400 sampled triangles per LOD) on the whole Serre_GRP01 map, read-only, measured
with the FIRST version of the measure: 71 lightmapped multi-LOD meshes (220 components), 283 LODs in 13.3 s; 69
meshes / 217 components have a LOD that does not follow (224 of the 283 LODs over 90 % off). With one row per mesh
that is about 69 rows; the scan was not re-run with the reworked measure. Copying all of them was not run.

**The engine's number after the copy is unverified**: no bake was allowed (the map and real assets were not touched),
so whether Lightmass' per-LOD warnings (Rock_5 1.6 / 1.1 %, Cabinet_028's five values, DishCabinet01Washer's three) go
away is not known; the bake report's oracle line will say after the next audit + bake.
