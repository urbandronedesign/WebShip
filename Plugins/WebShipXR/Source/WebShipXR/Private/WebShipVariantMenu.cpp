#include "WebShipVariantMenu.h"

#include "WebShipMenuWidget.h"
#include "WebShipVariantSet.h"
#include "Blueprint/UserWidget.h"
#include "Components/StaticMeshComponent.h"
#include "Components/WidgetComponent.h"
#include "EngineUtils.h"
#include "Engine/World.h"

namespace WebShipMenuLayout
{
	// Centimetres.
	constexpr float Distance = 50.f;       // in front of the viewer
	constexpr float BelowEyes = 15.f;
	constexpr float CmPerPixel = 0.05f;    // 1 UMG px = 0.5 mm at 50 cm: a 20 px label is 1 cm tall (~1.1 degrees)
}

AWebShipVariantMenu::AWebShipVariantMenu()
{
	PrimaryActorTick.bCanEverTick = false;
	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	RootComponent = Root;

	WidgetComponent = CreateDefaultSubobject<UWidgetComponent>(TEXT("MenuWidget"));
	WidgetComponent->SetupAttachment(Root);
	WidgetComponent->SetWidgetSpace(EWidgetSpace::World);
	WidgetComponent->SetGeometryMode(EWidgetGeometryMode::Plane);
	WidgetComponent->SetPivot(FVector2D(0.5, 0.5));
	WidgetComponent->SetTwoSided(false);
	WidgetComponent->SetRelativeScale3D(FVector(WebShipMenuLayout::CmPerPixel));
	// Only the visibility channel sees it: the pointer ray's trace (and the widget interaction) hits it, nothing else.
	WidgetComponent->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
	WidgetComponent->SetCollisionResponseToAllChannels(ECR_Ignore);
	WidgetComponent->SetCollisionResponseToChannel(ECC_Visibility, ECR_Block);
	WidgetComponent->SetCastShadow(false);
}

void AWebShipVariantMenu::Init(UWebShipVariantSet* InSet, const FWebShipXRVisuals& /*Visuals*/)
{
	using namespace WebShipMenuLayout;
	Set = InSet;
	if (!Set)
	{
		return;
	}

	// Record every material slot that uses a target material, with its original material.
	const int32 NumGroups = Set->Groups.Num();
	GroupSlots.SetNum(NumGroups);
	Selected.Init(0, NumGroups);
	for (TActorIterator<AActor> It(GetWorld()); It; ++It)
	{
		if (*It == this)
		{
			continue;
		}
		TInlineComponentArray<UStaticMeshComponent*> Meshes(*It);
		for (UStaticMeshComponent* Mesh : Meshes)
		{
			for (int32 Slot = 0; Slot < Mesh->GetNumMaterials(); ++Slot)
			{
				UMaterialInterface* Mat = Mesh->GetMaterial(Slot);
				for (int32 G = 0; G < NumGroups; ++G)
				{
					if (Mat && Set->Groups[G].TargetMaterials.Contains(Mat))
					{
						GroupSlots[G].Add({ Mesh, Slot, Mat });
					}
				}
			}
		}
	}

	// The menu itself is UMG: one row per group, built from the same variant data.
	TArray<FWebShipMenuGroup> MenuGroups;
	for (int32 G = 0; G < NumGroups; ++G)
	{
		FWebShipMenuGroup& Out = MenuGroups.AddDefaulted_GetRef();
		Out.Name = FString::Printf(TEXT("%s (%d)"), *Set->Groups[G].Name, GroupSlots[G].Num());
		for (const auto& Option : Set->Groups[G].Options)
		{
			Out.Options.Add(Option.Name);
		}
		Out.Chosen = 0;
	}
	Widget = CreateWidget<UWebShipMenuWidget>(GetWorld(), UWebShipMenuWidget::StaticClass());
	Widget->Build(MenuGroups);
	Widget->OnOptionPressed.AddDynamic(this, &AWebShipVariantMenu::HandleOptionPressed);
	WidgetComponent->SetDrawSize(FVector2D(Widget->GetDrawSize()));
	WidgetComponent->SetWidget(Widget);

	SetActorHiddenInGame(true);
	SetActorEnableCollision(false);
	UE_LOG(LogTemp, Log, TEXT("WebShipXR: variant menu with %d groups (UMG, %.0f x %.0f px)"), NumGroups, Widget->GetDrawSize().X, Widget->GetDrawSize().Y);
}

void AWebShipVariantMenu::Toggle(const FVector& ViewLocation, const FRotator& ViewRotation)
{
	using namespace WebShipMenuLayout;
	bOpen = !bOpen;
	if (bOpen)
	{
		const FRotator Yaw(0.f, ViewRotation.Yaw, 0.f);
		const FVector Location = ViewLocation + Yaw.Vector() * Distance - FVector(0.f, 0.f, BelowEyes);
		SetActorLocationAndRotation(Location, FRotator(0.f, ViewRotation.Yaw + 180.f, 0.f));   // the widget plane's front is +X: it faces the viewer
	}
	SetActorHiddenInGame(!bOpen);
	SetActorEnableCollision(bOpen);
}

bool AWebShipVariantMenu::IsMenuComponent(const UPrimitiveComponent* Component) const
{
	return Component && Component == WidgetComponent;
}

void AWebShipVariantMenu::HandleOptionPressed(int32 Group, int32 Option)
{
	ApplyOption(Group, Option);
}

void AWebShipVariantMenu::ApplyOption(int32 GroupIndex, int32 OptionIndex)
{
	if (!Set || !Set->Groups.IsValidIndex(GroupIndex) || !Set->Groups[GroupIndex].Options.IsValidIndex(OptionIndex))
	{
		return;
	}
	UMaterialInterface* Material = Set->Groups[GroupIndex].Options[OptionIndex].Material;
	for (const FSlotRef& Ref : GroupSlots[GroupIndex])
	{
		if (UPrimitiveComponent* Component = Ref.Component.Get())
		{
			Component->SetMaterial(Ref.SlotIndex, Material ? Material : Ref.Original.Get());
		}
	}
	Selected[GroupIndex] = OptionIndex;
	if (Widget) { Widget->SetChosen(GroupIndex, OptionIndex); }
}
