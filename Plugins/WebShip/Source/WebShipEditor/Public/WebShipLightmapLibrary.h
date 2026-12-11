// Lightmap data the glTF exporter leaves out, for the web export (webship/gltf_scene.py, add_directional_lightmaps).
//
// UE's glTF exporter (GLTFLightMapConverters.cpp) writes, per lightmapped static mesh component, the HQ lightmap
// texture, coefficient 0's scale / add and the coordinate scale / bias. The HQ texture also holds coefficient 1
// (its bottom half: the directional SH), whose scale / add (FLightMap2D ScaleVectors[1] / AddVectors[1]) the viewer
// needs for directional lightmaps (Tools/three/viewer/lightmap_decode.js). Not reflected anywhere, hence C++.
// GetLightmapCoefficients reads them exactly the way the exporter reads coefficient 0, so the two line up.
//
// Python: c = unreal.WebShipLightmapLibrary.get_lightmap_coefficients(component, 0)
//         The binding folds the bool return into the out struct: c is the struct when true, None when false.
//         c.texture_name, c.scale0, c.add0, c.scale1, c.add1 (unreal.Vector4), c.coordinate_scale / _bias
//         (unreal.Vector2D), c.valid
//
// Build (with the editor closed; the module is compiled with the host project, Binaries/ is gitignored):
//   "C:\Program Files\Epic Games\UE_5.9\Engine\Build\BatchFiles\Build.bat" WebShipHostEditor Win64 Development
//     -Project="<WebShip>\WebShipHost.uproject" -WaitMutex
// A project that has WebShip through the junction and its own C++ module builds it with its own editor target.
#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "WebShipLightmapLibrary.generated.h"

class UStaticMeshComponent;

/** One component's 2D lightmap, as the renderer's HQ interaction holds it. */
USTRUCT(BlueprintType)
struct FWebShipLightmapCoefficients
{
	GENERATED_BODY()

	/** Object path of the HQ lightmap texture (the glTF image is named after its short name). */
	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FString TextureName;

	/** Coefficient 0 (the exporter's lightmapScale / lightmapAdd). */
	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector4 Scale0 = FVector4(0, 0, 0, 0);

	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector4 Add0 = FVector4(0, 0, 0, 0);

	/** Coefficient 1, the directional SH (w: 0 / 0.282095, forced by Lightmass). */
	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector4 Scale1 = FVector4(0, 0, 0, 0);

	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector4 Add1 = FVector4(0, 0, 0, 0);

	/** The component's rectangle in the lightmap atlas (the exporter's coordinateScaleBias). */
	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector2D CoordinateScale = FVector2D(1, 1);

	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	FVector2D CoordinateBias = FVector2D(0, 0);

	/** False when the component has no LOD data, no built lightmap, no 2D lightmap or no HQ texture. */
	UPROPERTY(BlueprintReadOnly, Category = "WebShip")
	bool bValid = false;
};

UCLASS()
class WEBSHIPEDITOR_API UWebShipLightmapLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * The component's lightmap coefficients for LODIndex (the glTF exporter always uses 0). Returns Out.bValid.
	 * Needs a renderer (not -nullrhi): the interaction requires the texture's resource, as in the exporter.
	 */
	UFUNCTION(BlueprintCallable, Category = "WebShip")
	static bool GetLightmapCoefficients(UStaticMeshComponent* Component, int32 LODIndex, FWebShipLightmapCoefficients& Out);
};
