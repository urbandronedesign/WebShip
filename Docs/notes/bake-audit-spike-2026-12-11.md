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
