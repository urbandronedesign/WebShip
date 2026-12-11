#include "WebShipLightmapLibrary.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/MapBuildDataRegistry.h"
#include "Engine/Texture2D.h"
#include "LightMap.h"
#include "RHIFeatureLevel.h"
#include "StaticMeshComponentLODInfo.h"

bool UWebShipLightmapLibrary::GetLightmapCoefficients(UStaticMeshComponent* Component, int32 LODIndex, FWebShipLightmapCoefficients& Out)
{
	Out = FWebShipLightmapCoefficients();
	if (Component == nullptr || !Component->LODData.IsValidIndex(LODIndex))
	{
		return false;
	}

	// The same chain as FGLTFLightMapConverter::Convert (GLTFLightMapConverters.cpp): build data -> FLightMap2D ->
	// the interaction at GMaxRHIFeatureLevel -> the HQ texture and its scale / add arrays.
	const FStaticMeshComponentLODInfo& LODInfo = Component->LODData[LODIndex];
	const FMeshMapBuildData* BuildData = Component->GetMeshMapBuildData(LODInfo);
	if (BuildData == nullptr || BuildData->LightMap == nullptr)
	{
		return false;
	}
	const FLightMap2D* LightMap2D = BuildData->LightMap->GetLightMap2D();
	if (LightMap2D == nullptr)
	{
		return false;
	}

	// None when the texture or its resource is missing (-nullrhi). GetTexture() check()s for LMIT_Texture, so test
	// the type first. A virtual-texture lightmap is LMIT_Texture with no HQ texture: rejected, as by the exporter.
	const FLightMapInteraction Interaction = LightMap2D->GetInteraction(GMaxRHIFeatureLevel);
	// Low quality (a mobile max feature level) would pair the HQ texture with the LQ arrays: not the web data.
	if (Interaction.GetType() != LMIT_Texture || !Interaction.AllowsHighQualityLightmaps())
	{
		return false;
	}
	const ULightMapTexture2D* Texture = Interaction.GetTexture(true);
	const FVector4f* Scales = Interaction.GetScaleArray();
	const FVector4f* Adds = Interaction.GetAddArray();
	if (Texture == nullptr || Scales == nullptr || Adds == nullptr || Interaction.GetNumLightmapCoefficients() < 2)
	{
		return false;
	}

	Out.TextureName = Texture->GetPathName();
	Out.Scale0 = FVector4(Scales[0]);
	Out.Add0 = FVector4(Adds[0]);
	Out.Scale1 = FVector4(Scales[1]);
	Out.Add1 = FVector4(Adds[1]);
	Out.CoordinateScale = LightMap2D->GetCoordinateScale();
	Out.CoordinateBias = LightMap2D->GetCoordinateBias();
	Out.bValid = true;
	return true;
}
