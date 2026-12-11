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
