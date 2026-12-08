#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "WebShipXRVisuals.h"
#include "WebShipVariantMenu.generated.h"

class UWebShipVariantSet;
class UStaticMeshComponent;
class UTextRenderComponent;
class UMaterialInstanceDynamic;
class UPrimitiveComponent;
class UMaterialInterface;

/**
 * World-space menu built at runtime from a UWebShipVariantSet: one row per group, one button per option. Selecting a
 * button swaps the materials of every mesh slot that used one of the group's target materials at startup.
 */
UCLASS(NotPlaceable)
class WEBSHIPXR_API AWebShipVariantMenu : public AActor
{
	GENERATED_BODY()

public:
	AWebShipVariantMenu();

	/** Scans the level for the target materials and builds the buttons. Call once after spawning. */
	void Init(UWebShipVariantSet* InSet, const FWebShipXRVisuals& InVisuals);

	/** Show the menu in front of the viewer (or hide it). */
	void Toggle(const FVector& ViewLocation, const FRotator& ViewRotation);
	bool IsOpen() const { return bOpen; }

	/** True if Component is one of this menu's buttons. */
	bool IsButton(const UPrimitiveComponent* Component) const;
	/** Highlight the hovered button (nullptr: none). */
	void SetHovered(const UPrimitiveComponent* Component);
	/** Apply the option behind a button. Returns false if Component isn't a button. */
	bool Press(const UPrimitiveComponent* Component);

	void ApplyOption(int32 GroupIndex, int32 OptionIndex);

private:
	struct FSlotRef
	{
		TWeakObjectPtr<UPrimitiveComponent> Component;
		int32 SlotIndex = 0;
		TObjectPtr<UMaterialInterface> Original = nullptr;
	};

	struct FButton
	{
		TObjectPtr<UStaticMeshComponent> Mesh = nullptr;
		TObjectPtr<UTextRenderComponent> Label = nullptr;
		TObjectPtr<UMaterialInstanceDynamic> Material = nullptr;
		int32 Group = 0;
		int32 Option = 0;
	};

	void RefreshColors();

	UPROPERTY()
	TObjectPtr<USceneComponent> Root;

	UPROPERTY()
	TObjectPtr<UWebShipVariantSet> Set;

	/** Keeps the runtime-created components and materials alive (they're also owned by this actor). */
	UPROPERTY()
	TArray<TObjectPtr<UObject>> Owned;

	TArray<TArray<FSlotRef>> GroupSlots;
	TArray<int32> Selected;
	TArray<FButton> Buttons;
	TWeakObjectPtr<const UPrimitiveComponent> Hovered;
	bool bOpen = false;
};
