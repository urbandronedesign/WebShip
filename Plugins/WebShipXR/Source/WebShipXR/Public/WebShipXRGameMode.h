#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "WebShipXRVisuals.h"
#include "WebShipXRGameMode.generated.h"

class UWebShipVariantSet;
class AWebShipVariantMenu;

/**
 * Quest game mode. Set only in Config/Android/AndroidEngine.ini (through a Blueprint subclass that webship/vr.py
 * creates, so the pawn, variant set and visuals are cooked for Android).
 *
 * - Spawns DefaultPawnClass (the template BP_XRPawn) with its origin on the floor under the PlayerStart: the XR pawn
 *   uses a floor tracking origin, so spawning at the PlayerStart's capsule centre would lift the viewer ~90 cm.
 * - Prefers a PlayerStart tagged VRPlayerStartTag, so VR can start elsewhere than the web/desktop build.
 * - Adds UWebShipHandInteraction to the pawn and spawns the variant menu.
 */
UCLASS()
class WEBSHIPXR_API AWebShipXRGameMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "WebShip")
	TObjectPtr<UWebShipVariantSet> VariantSet;

	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "WebShip")
	FWebShipXRVisuals Visuals;

	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "WebShip")
	FName VRPlayerStartTag = TEXT("VR");

	/** Static mesh asset names (wildcards, e.g. "SM_Vase_*") whose components can be picked up. */
	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "WebShip")
	TArray<FString> GrabbableMeshes;

	virtual AActor* ChoosePlayerStart_Implementation(AController* Player) override;
	virtual APawn* SpawnDefaultPawnAtTransform_Implementation(AController* NewPlayer, const FTransform& SpawnTransform) override;
	virtual void RestartPlayer(AController* NewPlayer) override;

private:
	UPROPERTY()
	TObjectPtr<AWebShipVariantMenu> Menu;
};
