#pragma once

#include "CoreMinimal.h"
#include "Engine/DataAsset.h"
#include "WebShipVariantSet.generated.h"

class UMaterialInterface;

/** One choice in a group. A null Material restores the original materials. */
USTRUCT(BlueprintType)
struct FWebShipVariantOption
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	FString Name;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	TObjectPtr<UMaterialInterface> Material = nullptr;
};

/** A group swaps every mesh material slot that uses one of TargetMaterials (no map edits needed). */
USTRUCT(BlueprintType)
struct FWebShipVariantGroup
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	FString Name;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	TArray<TObjectPtr<UMaterialInterface>> TargetMaterials;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	TArray<FWebShipVariantOption> Options;
};

/** The material sets offered by the VR variant menu. Created and edited by WebShip (webship/vr.py) or by hand. */
UCLASS(BlueprintType)
class WEBSHIPXR_API UWebShipVariantSet : public UDataAsset
{
	GENERATED_BODY()

public:
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Variant")
	TArray<FWebShipVariantGroup> Groups;
};
