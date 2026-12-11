#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "WebShipXRVisuals.h"
#include "WebShipVariantMenu.generated.h"

class UWebShipVariantSet;
class UWebShipMenuWidget;
class UWidgetComponent;
class UPrimitiveComponent;
class UMaterialInterface;

/**
 * World-space menu built at runtime from a UWebShipVariantSet: one row per group, one button per option, as a UMG
 * widget (UWebShipMenuWidget) in a UWidgetComponent. Selecting an option swaps the materials of every mesh slot that
 * used one of the group's target materials at startup. The pointer reaches the widget through the hand interaction's
 * UWidgetInteractionComponent (the menu itself does no hit-testing).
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

	/** True if Component is this menu's widget component (what a pointer ray hits). */
	bool IsMenuComponent(const UPrimitiveComponent* Component) const;

	void ApplyOption(int32 GroupIndex, int32 OptionIndex);

private:
	struct FSlotRef
	{
		TWeakObjectPtr<UPrimitiveComponent> Component;
		int32 SlotIndex = 0;
		TObjectPtr<UMaterialInterface> Original = nullptr;
	};

	UFUNCTION()
	void HandleOptionPressed(int32 Group, int32 Option);

	UPROPERTY()
	TObjectPtr<USceneComponent> Root;

	UPROPERTY()
	TObjectPtr<UWebShipVariantSet> Set;

	UPROPERTY()
	TObjectPtr<UWidgetComponent> WidgetComponent;

	UPROPERTY()
	TObjectPtr<UWebShipMenuWidget> Widget;

	TArray<TArray<FSlotRef>> GroupSlots;
	TArray<int32> Selected;
	bool bOpen = false;
};
