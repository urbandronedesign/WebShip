#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "Engine/HitResult.h"
#include "InputCoreTypes.h"
#include "WebShipXRVisuals.h"
#include "WebShipHandInteraction.generated.h"

class AWebShipVariantMenu;
class UStaticMeshComponent;
class UMaterialInstanceDynamic;
class UCameraComponent;
class UMotionControllerComponent;
class UWidgetInteractionComponent;
class APlayerController;

/**
 * Added to the VR pawn by AWebShipXRGameMode. Works next to the template pawn's own controller logic.
 *
 * Hands (OpenXR hand tracking):
 *   - right pinch on a menu button: select it (the ray is forwarded to the menu widget by a UWidgetInteractionComponent);
 *   - right pinch elsewhere: aim a ray, release on a floor to teleport (projected on the NavMesh when there is one);
 *   - left pinch: open/close the variant menu.
 * Controllers (the template handles teleport/turn/grab):
 *   - left X: open/close the variant menu;
 *   - right trigger while the menu is open: select the button under the right aim ray.
 */
UCLASS(ClassGroup = (WebShip), meta = (BlueprintSpawnableComponent))
class WEBSHIPXR_API UWebShipHandInteraction : public UActorComponent
{
	GENERATED_BODY()

public:
	UWebShipHandInteraction();

	void Setup(const FWebShipXRVisuals& InVisuals, AWebShipVariantMenu* InMenu, const TArray<UStaticMeshComponent*>& InGrabbables);

	virtual void BeginPlay() override;
	virtual void TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction) override;

	/** Thumb-index distance (cm) below which a pinch starts, and above which it ends. */
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float PinchStart = 1.5f;
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float PinchEnd = 3.0f;
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float RayLength = 1000.f;
	/** Minimum floor normal Z for a teleport target. */
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float FloorNormalZ = 0.7f;
	/** How close (cm, to the object's bounding box) a pinch / controller grip must be to grab. */
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float HandGrabReach = 5.f;
	UPROPERTY(EditAnywhere, Category = "WebShip")
	float ControllerGrabReach = 10.f;

private:
	struct FRay { FVector Origin = FVector::ZeroVector; FVector Direction = FVector::ForwardVector; bool bValid = false; };
	struct FGrab { TWeakObjectPtr<UStaticMeshComponent> Held; FTransform Relative; bool bByHand = false; };

	/** Grab point of a hand (pinch midpoint, palm rotation) or controller (grip pose). */
	bool HandGrabPoint(bool bRight, FTransform& Out) const;
	bool ControllerGrabPoint(bool bRight, FTransform& Out) const;
	UStaticMeshComponent* FindGrabbable(const FVector& Point, float Reach) const;
	bool TryGrab(int32 Hand, const FTransform& Point, float Reach, bool bByHand);
	void Release(int32 Hand);
	/** Grab/hold/release for one hand. Returns true if this frame's pinch was used to grab. */
	bool UpdateGrab(int32 Hand, bool bHandTracked, bool bPinchPressed, bool bPinching);

	bool UpdatePinch(bool bRight, bool& bOutTracked, bool& bOutPressed, bool& bOutReleased);
	FRay HandRay(bool bRight) const;
	FRay ControllerRay(bool bRight) const;
	bool Trace(const FRay& Ray, FHitResult& OutHit) const;
	bool FindTeleportTarget(const FHitResult& Hit, FVector& OutTarget) const;
	void TeleportTo(const FVector& FloorTarget);
	void ToggleMenu();
	void ShowRay(const FRay& Ray, float Length, const FLinearColor& Color);
	void HideVisuals();
	UStaticMeshComponent* MakeShape(const FLinearColor& Color, UMaterialInstanceDynamic*& OutMid);
	APlayerController* GetPlayerController() const;
	bool KeyPressedThisFrame(const FKey& Key);
	/** Menu pointer: hover = the ray's hit on the menu widget (none: clears), press = a left-click on the widget under it. */
	void PointMenu(const FHitResult* Hit, bool bPress);

	FWebShipXRVisuals Visuals;

	UPROPERTY()
	TObjectPtr<AWebShipVariantMenu> Menu;
	UPROPERTY()
	TObjectPtr<UCameraComponent> Camera;
	UPROPERTY()
	TObjectPtr<UMotionControllerComponent> RightAim;
	UPROPERTY()
	TObjectPtr<UMotionControllerComponent> Grips[2];
	UPROPERTY()
	TArray<TObjectPtr<UStaticMeshComponent>> Grabbables;
	/** Custom-source widget interaction: our own ray trace is fed to it, it drives Slate hover/click on the menu widget. */
	UPROPERTY()
	TObjectPtr<UWidgetInteractionComponent> MenuPointer;
	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> RayMesh;
	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Marker;
	UPROPERTY()
	TObjectPtr<UMaterialInstanceDynamic> RayMid;
	UPROPERTY()
	TObjectPtr<UMaterialInstanceDynamic> MarkerMid;

	bool bPinching[2] = { false, false };   // [0] left, [1] right
	FGrab Grabs[2];
	bool bMenuPointerDown = false;   // a left-click is held on the menu pointer; released at the start of the next tick
	bool bAimingTeleport = false;
	bool bTeleportValid = false;
	FVector TeleportTarget = FVector::ZeroVector;
	TSet<FKey> KeysDown;
};
