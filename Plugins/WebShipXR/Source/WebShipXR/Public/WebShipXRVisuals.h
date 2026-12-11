#pragma once

#include "CoreMinimal.h"
#include "WebShipXRVisuals.generated.h"

class UStaticMesh;
class UMaterialInterface;

/**
 * Assets the runtime pieces draw with. They are set on the game mode Blueprint (webship/vr.py), so the cooker sees
 * hard references and cooks them for Android.
 */
USTRUCT(BlueprintType)
struct FWebShipXRVisuals
{
	GENERATED_BODY()

	/** Ray and teleport marker; expects /Engine/BasicShapes/Cylinder (100 cm tall along Z, 100 cm wide). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UStaticMesh> Cylinder = nullptr;

	/** Ray and marker material with a "Color" vector parameter; expects /Engine/BasicShapes/BasicShapeMaterial.
	 *  (The variant menu is a UMG widget since UI-3 and needs no mesh, material or font here.) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UMaterialInterface> ShapeMaterial = nullptr;

};
