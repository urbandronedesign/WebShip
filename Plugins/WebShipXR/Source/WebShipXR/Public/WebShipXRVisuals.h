#pragma once

#include "CoreMinimal.h"
#include "WebShipXRVisuals.generated.h"

class UStaticMesh;
class UMaterialInterface;
class UFont;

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

	/** Menu buttons; expects /Engine/BasicShapes/Cube (100 cm). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UStaticMesh> Cube = nullptr;

	/** Material with a "Color" vector parameter; expects /Engine/BasicShapes/BasicShapeMaterial. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UMaterialInterface> ShapeMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UMaterialInterface> TextMaterial = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Visuals")
	TObjectPtr<UFont> TextFont = nullptr;
};
