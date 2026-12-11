#include "WebShipHandInteraction.h"

#include "WebShipVariantMenu.h"
#include "WebShipMenuWidget.h"
#include "IHandTracker.h"
#include "HeadMountedDisplayTypes.h"
#include "MotionControllerComponent.h"
#include "Camera/CameraComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/WidgetInteractionComponent.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Features/IModularFeatures.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "InputCoreTypes.h"
#include "NavigationSystem.h"
#include "Engine/World.h"

namespace
{
	IHandTracker* GetHandTracker()
	{
		IModularFeatures& Features = IModularFeatures::Get();
		if (!Features.IsModularFeatureAvailable(IHandTracker::GetModularFeatureName()))
		{
			return nullptr;
		}
		return &Features.GetModularFeature<IHandTracker>(IHandTracker::GetModularFeatureName());
	}

	bool GetKeypointTransform(IHandTracker* Tracker, bool bRight, EHandKeypoint Keypoint, FTransform& OutTransform)
	{
		float Radius = 0.f;
		// World space: OpenXRHandTracking applies the tracking-to-world transform.
		return Tracker && Tracker->GetKeypointState(bRight ? EControllerHand::Right : EControllerHand::Left, Keypoint, OutTransform, Radius)
			&& !OutTransform.GetLocation().IsNearlyZero();
	}

	bool GetKeypoint(IHandTracker* Tracker, bool bRight, EHandKeypoint Keypoint, FVector& OutLocation)
	{
		FTransform Transform;
		if (GetKeypointTransform(Tracker, bRight, Keypoint, Transform))
		{
			OutLocation = Transform.GetLocation();
			return true;
		}
		return false;
	}

	const FKey& GripKey(bool bRight)
	{
		return bRight ? EKeys::OculusTouch_Right_Grip_Click : EKeys::OculusTouch_Left_Grip_Click;
	}

	const FLinearColor RayIdle(0.6f, 0.8f, 1.0f);
	// The panel's status colours (FWebShipPalette: AccentGreen / AccentRed), so ray and menu read as one UI.
	const FLinearColor RayValid = FWebShipPalette::ToLinear(FWebShipPalette::AccentGreen);
	const FLinearColor RayInvalid = FWebShipPalette::ToLinear(FWebShipPalette::AccentRed);
}

UWebShipHandInteraction::UWebShipHandInteraction()
{
	PrimaryComponentTick.bCanEverTick = true;
	PrimaryComponentTick.TickGroup = TG_PostPhysics;
}

void UWebShipHandInteraction::Setup(const FWebShipXRVisuals& InVisuals, AWebShipVariantMenu* InMenu, const TArray<UStaticMeshComponent*>& InGrabbables)
{
	Visuals = InVisuals;
	Menu = InMenu;
	Grabbables.Reset();
	for (UStaticMeshComponent* Mesh : InGrabbables)
	{
		Grabbables.Add(Mesh);
	}
}

UStaticMeshComponent* UWebShipHandInteraction::MakeShape(const FLinearColor& Color, UMaterialInstanceDynamic*& OutMid)
{
	UStaticMeshComponent* Mesh = NewObject<UStaticMeshComponent>(GetOwner());
	Mesh->SetStaticMesh(Visuals.Cylinder);
	Mesh->SetUsingAbsoluteLocation(true);
	Mesh->SetUsingAbsoluteRotation(true);
	Mesh->SetUsingAbsoluteScale(true);
	Mesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Mesh->SetCastShadow(false);
	Mesh->SetupAttachment(GetOwner()->GetRootComponent());
	OutMid = Visuals.ShapeMaterial ? UMaterialInstanceDynamic::Create(Visuals.ShapeMaterial, this) : nullptr;
	if (OutMid)
	{
		OutMid->SetVectorParameterValue(TEXT("Color"), Color);
		Mesh->SetMaterial(0, OutMid);
	}
	Mesh->SetVisibility(false);
	Mesh->RegisterComponent();
	return Mesh;
}

void UWebShipHandInteraction::BeginPlay()
{
	Super::BeginPlay();
	AActor* Owner = GetOwner();
	Camera = Owner->FindComponentByClass<UCameraComponent>();
	TInlineComponentArray<UMotionControllerComponent*> Controllers(Owner);
	for (UMotionControllerComponent* Controller : Controllers)
	{
		const FName Source = Controller->GetTrackingMotionSource();
		if (Source == FName(TEXT("RightAim"))) { RightAim = Controller; }
		else if (Source == FName(TEXT("LeftGrip")) || Source == FName(TEXT("Left"))) { Grips[0] = Controller; }
		else if (Source == FName(TEXT("RightGrip")) || Source == FName(TEXT("Right"))) { Grips[1] = Controller; }
	}
	// Our own trace decides what the ray hits (the teleport needs it anyway); the interaction component only turns the
	// hit on the menu widget into hover and clicks, so the source is Custom and the tick feeds it SetCustomHitResult.
	MenuPointer = NewObject<UWidgetInteractionComponent>(Owner, TEXT("WebShipMenuPointer"));
	MenuPointer->SetupAttachment(Owner->GetRootComponent());
	MenuPointer->InteractionSource = EWidgetInteractionSource::Custom;
	MenuPointer->InteractionDistance = RayLength;
	MenuPointer->PointerIndex = 0;
	MenuPointer->RegisterComponent();
	if (Visuals.Cylinder)
	{
		UMaterialInstanceDynamic* Mid = nullptr;
		RayMesh = MakeShape(RayIdle, Mid);
		RayMid = Mid;
		Marker = MakeShape(RayValid, Mid);
		MarkerMid = Mid;
	}
	UE_LOG(LogTemp, Log, TEXT("WebShipXR: hand interaction on %s (camera %s, right aim %s, grips %s/%s, hand tracker %s, %d grabbables)"),
		*Owner->GetName(), Camera ? TEXT("yes") : TEXT("no"), RightAim ? TEXT("yes") : TEXT("no"),
		Grips[0] ? TEXT("yes") : TEXT("no"), Grips[1] ? TEXT("yes") : TEXT("no"),
		GetHandTracker() ? TEXT("yes") : TEXT("no"), Grabbables.Num());
}

APlayerController* UWebShipHandInteraction::GetPlayerController() const
{
	const APawn* Pawn = Cast<APawn>(GetOwner());
	return Pawn ? Cast<APlayerController>(Pawn->GetController()) : nullptr;
}

bool UWebShipHandInteraction::KeyPressedThisFrame(const FKey& Key)
{
	const APlayerController* PC = GetPlayerController();
	const bool bDown = PC && PC->IsInputKeyDown(Key);
	const bool bWasDown = KeysDown.Contains(Key);
	if (bDown) { KeysDown.Add(Key); } else { KeysDown.Remove(Key); }
	return bDown && !bWasDown;
}

bool UWebShipHandInteraction::UpdatePinch(bool bRight, bool& bOutTracked, bool& bOutPressed, bool& bOutReleased)
{
	bOutPressed = bOutReleased = false;
	IHandTracker* Tracker = GetHandTracker();
	FVector Thumb, Index;
	bOutTracked = Tracker && Tracker->IsHandTrackingStateValid()
		&& GetKeypoint(Tracker, bRight, EHandKeypoint::ThumbTip, Thumb)
		&& GetKeypoint(Tracker, bRight, EHandKeypoint::IndexTip, Index);
	bool& bPinch = bPinching[bRight ? 1 : 0];
	if (!bOutTracked)
	{
		bOutReleased = bPinch;
		bPinch = false;
		return false;
	}
	const float Distance = FVector::Dist(Thumb, Index);
	if (!bPinch && Distance < PinchStart) { bPinch = true; bOutPressed = true; }
	else if (bPinch && Distance > PinchEnd) { bPinch = false; bOutReleased = true; }
	return bPinch;
}

UWebShipHandInteraction::FRay UWebShipHandInteraction::HandRay(bool bRight) const
{
	// Ray from an estimated shoulder through the index knuckle: steadier than the finger direction.
	FRay Ray;
	FVector Knuckle;
	if (!Camera || !GetKeypoint(GetHandTracker(), bRight, EHandKeypoint::IndexProximal, Knuckle))
	{
		return Ray;
	}
	const FRotator Yaw(0.f, Camera->GetComponentRotation().Yaw, 0.f);
	const FVector Side = FRotationMatrix(Yaw).GetScaledAxis(EAxis::Y) * (bRight ? 15.f : -15.f);
	const FVector Shoulder = Camera->GetComponentLocation() + Side - FVector(0.f, 0.f, 25.f);
	Ray.Origin = Knuckle;
	Ray.Direction = (Knuckle - Shoulder).GetSafeNormal();
	Ray.bValid = !Ray.Direction.IsNearlyZero();
	return Ray;
}

UWebShipHandInteraction::FRay UWebShipHandInteraction::ControllerRay(bool bRight) const
{
	FRay Ray;
	if (bRight && RightAim && RightAim->IsTracked())
	{
		Ray.Origin = RightAim->GetComponentLocation();
		Ray.Direction = RightAim->GetForwardVector();
		Ray.bValid = true;
	}
	return Ray;
}

bool UWebShipHandInteraction::HandGrabPoint(bool bRight, FTransform& Out) const
{
	IHandTracker* Tracker = GetHandTracker();
	FTransform Palm;
	FVector Thumb, Index;
	if (!GetKeypointTransform(Tracker, bRight, EHandKeypoint::Palm, Palm)
		|| !GetKeypoint(Tracker, bRight, EHandKeypoint::ThumbTip, Thumb)
		|| !GetKeypoint(Tracker, bRight, EHandKeypoint::IndexTip, Index))
	{
		return false;
	}
	Out = FTransform(Palm.GetRotation(), (Thumb + Index) * 0.5f);
	return true;
}

bool UWebShipHandInteraction::ControllerGrabPoint(bool bRight, FTransform& Out) const
{
	const UMotionControllerComponent* Grip = Grips[bRight ? 1 : 0];
	if (!Grip || !Grip->IsTracked())
	{
		return false;
	}
	Out = Grip->GetComponentTransform();
	Out.SetScale3D(FVector::OneVector);
	return true;
}

UStaticMeshComponent* UWebShipHandInteraction::FindGrabbable(const FVector& Point, float Reach) const
{
	UStaticMeshComponent* Best = nullptr;
	float BestDistSq = Reach * Reach;
	for (UStaticMeshComponent* Mesh : Grabbables)
	{
		if (!Mesh || Grabs[0].Held == Mesh || Grabs[1].Held == Mesh)
		{
			continue;
		}
		const float DistSq = Mesh->Bounds.GetBox().ComputeSquaredDistanceToPoint(Point);
		if (DistSq <= BestDistSq)
		{
			BestDistSq = DistSq;
			Best = Mesh;
		}
	}
	return Best;
}

bool UWebShipHandInteraction::TryGrab(int32 Hand, const FTransform& Point, float Reach, bool bByHand)
{
	UStaticMeshComponent* Mesh = FindGrabbable(Point.GetLocation(), Reach);
	if (!Mesh)
	{
		return false;
	}
	// Only grabbed objects become movable: everything else keeps its baked lighting.
	Mesh->SetSimulatePhysics(false);
	if (Mesh->Mobility != EComponentMobility::Movable)
	{
		Mesh->SetMobility(EComponentMobility::Movable);
	}
	FGrab& Grab = Grabs[Hand];
	Grab.Held = Mesh;
	Grab.Relative = Mesh->GetComponentTransform().GetRelativeTransform(Point);
	Grab.bByHand = bByHand;
	return true;
}

void UWebShipHandInteraction::Release(int32 Hand)
{
	FGrab& Grab = Grabs[Hand];
	if (UStaticMeshComponent* Mesh = Grab.Held.Get())
	{
		if (Mesh->GetBodySetup())   // drop it, if it has collision; otherwise it stays where it was let go
		{
			Mesh->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
			Mesh->SetSimulatePhysics(true);
		}
	}
	Grab.Held.Reset();
}

bool UWebShipHandInteraction::UpdateGrab(int32 Hand, bool bHandTracked, bool bPinchPressed, bool bPinch)
{
	const bool bRight = Hand == 1;
	const bool bGripPressed = KeyPressedThisFrame(GripKey(bRight));   // called every frame: keeps the edge state right
	FGrab& Grab = Grabs[Hand];
	FTransform Point;

	if (Grab.Held.IsValid())
	{
		const APlayerController* PC = GetPlayerController();
		const bool bHolding = Grab.bByHand
			? (bHandTracked && bPinch && HandGrabPoint(bRight, Point))
			: (PC && PC->IsInputKeyDown(GripKey(bRight)) && ControllerGrabPoint(bRight, Point));
		if (bHolding)
		{
			Grab.Held->SetWorldTransform(Grab.Relative * Point);
		}
		else
		{
			Release(Hand);
		}
		return false;
	}
	if (bHandTracked && bPinchPressed && HandGrabPoint(bRight, Point))
	{
		return TryGrab(Hand, Point, HandGrabReach, true);
	}
	if (!bHandTracked && bGripPressed && ControllerGrabPoint(bRight, Point))
	{
		TryGrab(Hand, Point, ControllerGrabReach, false);
	}
	return false;
}

bool UWebShipHandInteraction::Trace(const FRay& Ray, FHitResult& OutHit) const
{
	FCollisionQueryParams Params(TEXT("WebShipRay"), false, GetOwner());
	return GetWorld()->LineTraceSingleByChannel(OutHit, Ray.Origin, Ray.Origin + Ray.Direction * RayLength, ECC_Visibility, Params);
}

bool UWebShipHandInteraction::FindTeleportTarget(const FHitResult& Hit, FVector& OutTarget) const
{
	if (Hit.ImpactNormal.Z < FloorNormalZ)
	{
		return false;
	}
	OutTarget = Hit.ImpactPoint;
	if (UNavigationSystemV1* Nav = FNavigationSystem::GetCurrent<UNavigationSystemV1>(GetWorld()))
	{
		if (Nav->GetDefaultNavDataInstance(FNavigationSystem::DontCreate))
		{
			FNavLocation Projected;
			if (!Nav->ProjectPointToNavigation(Hit.ImpactPoint, Projected, FVector(50.f, 50.f, 150.f)))
			{
				return false;
			}
			OutTarget = Projected.Location;
		}
	}
	return true;
}

void UWebShipHandInteraction::TeleportTo(const FVector& FloorTarget)
{
	AActor* Owner = GetOwner();
	// Keep the viewer's offset from the pawn origin (room-scale), put the pawn origin on the floor.
	FVector Offset = Camera ? Camera->GetComponentLocation() - Owner->GetActorLocation() : FVector::ZeroVector;
	Offset.Z = 0.f;
	Owner->TeleportTo(FloorTarget - Offset, Owner->GetActorRotation(), false, true);
}

void UWebShipHandInteraction::ToggleMenu()
{
	if (Menu && Camera)
	{
		Menu->Toggle(Camera->GetComponentLocation(), Camera->GetComponentRotation());
	}
}

void UWebShipHandInteraction::PointMenu(const FHitResult* Hit, bool bPress)
{
	if (!MenuPointer)
	{
		return;
	}
	if (bMenuPointerDown)   // release what an earlier tick pressed (a click needs the press and the release on the widget)
	{
		MenuPointer->ReleasePointerKey(EKeys::LeftMouseButton);
		bMenuPointerDown = false;
	}
	MenuPointer->SetCustomHitResult(Hit ? *Hit : FHitResult());
	if (Hit && bPress)
	{
		MenuPointer->PressPointerKey(EKeys::LeftMouseButton);
		bMenuPointerDown = true;
	}
}

void UWebShipHandInteraction::ShowRay(const FRay& Ray, float Length, const FLinearColor& Color)
{
	if (!RayMesh)
	{
		return;
	}
	// Engine cylinder: 100 cm along Z, 100 cm wide, pivot at the centre.
	RayMesh->SetWorldLocationAndRotation(Ray.Origin + Ray.Direction * (Length * 0.5f), FRotationMatrix::MakeFromZ(Ray.Direction).Rotator());
	RayMesh->SetWorldScale3D(FVector(0.006f, 0.006f, Length / 100.f));
	RayMesh->SetVisibility(true);
	if (RayMid) { RayMid->SetVectorParameterValue(TEXT("Color"), Color); }
}

void UWebShipHandInteraction::HideVisuals()
{
	if (RayMesh) { RayMesh->SetVisibility(false); }
	if (Marker) { Marker->SetVisibility(false); }
}

void UWebShipHandInteraction::TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction)
{
	Super::TickComponent(DeltaTime, TickType, ThisTickFunction);

	bool bLeftTracked, bLeftPressed, bLeftReleased, bRightTracked, bRightPressed, bRightReleased;
	const bool bLeftPinch = UpdatePinch(false, bLeftTracked, bLeftPressed, bLeftReleased);
	const bool bRightPinch = UpdatePinch(true, bRightTracked, bRightPressed, bRightReleased);

	// Grabbing comes first: a pinch (or grip) next to a grabbable object picks it up instead of anything else.
	const bool bLeftGrabbed = UpdateGrab(0, bLeftTracked, bLeftPressed, bLeftPinch);
	const bool bRightGrabbed = UpdateGrab(1, bRightTracked, bRightPressed, bRightPinch);

	// Menu toggle: left pinch (hands) or left X (controllers).
	const bool bXPressed = KeyPressedThisFrame(EKeys::OculusTouch_Left_X_Click);
	const bool bTriggerPressed = KeyPressedThisFrame(EKeys::OculusTouch_Right_Trigger_Click);
	if ((bLeftPressed && !bLeftGrabbed && !Grabs[0].Held.IsValid()) || bXPressed)
	{
		ToggleMenu();
	}

	// Holding something with the right hand: no ray, no teleport.
	if (bRightGrabbed || Grabs[1].Held.IsValid())
	{
		bAimingTeleport = false;
		PointMenu(nullptr, false);
		HideVisuals();
		return;
	}

	// Pick the pointing ray: tracked right hand first, else the right controller while the menu is open.
	FRay Ray;
	bool bSelectPressed = false;
	if (bRightTracked)
	{
		Ray = HandRay(true);
		bSelectPressed = bRightPressed;
	}
	else if (Menu && Menu->IsOpen())
	{
		Ray = ControllerRay(true);
		bSelectPressed = bTriggerPressed;
	}
	if (!Ray.bValid)
	{
		bAimingTeleport = false;
		PointMenu(nullptr, false);
		HideVisuals();
		return;
	}

	FHitResult Hit;
	const bool bHit = Trace(Ray, Hit);
	const bool bOnButton = bHit && Menu && Menu->IsOpen() && Menu->IsMenuComponent(Hit.GetComponent());
	PointMenu(bOnButton ? &Hit : nullptr, bOnButton && bSelectPressed);
	const float Length = bHit ? Hit.Distance : RayLength;

	if (bOnButton)
	{
		bAimingTeleport = false;
		ShowRay(Ray, Length, RayValid);
		if (Marker) { Marker->SetVisibility(false); }
		return;
	}

	// Hands only: pinch-hold aims a teleport, release jumps.
	if (bRightTracked && bRightPressed)
	{
		bAimingTeleport = true;
	}
	if (bAimingTeleport)
	{
		bTeleportValid = bHit && FindTeleportTarget(Hit, TeleportTarget);
		ShowRay(Ray, Length, bTeleportValid ? RayValid : RayInvalid);
		if (Marker)
		{
			Marker->SetVisibility(bTeleportValid);
			Marker->SetWorldLocationAndRotation(TeleportTarget + FVector(0.f, 0.f, 1.f), FRotator::ZeroRotator);
			Marker->SetWorldScale3D(FVector(0.4f, 0.4f, 0.01f));
		}
		if (!bRightPinch || bRightReleased)
		{
			if (bTeleportValid) { TeleportTo(TeleportTarget); }
			bAimingTeleport = false;
			HideVisuals();
		}
		return;
	}

	ShowRay(Ray, Length, RayIdle);
	if (Marker) { Marker->SetVisibility(false); }
}
