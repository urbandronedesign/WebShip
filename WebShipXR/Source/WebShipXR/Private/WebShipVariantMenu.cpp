#include "WebShipVariantMenu.h"

#include "WebShipVariantSet.h"
#include "Components/StaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "EngineUtils.h"
#include "Engine/World.h"

namespace WebShipMenuLayout
{
	// Centimetres, menu-local: +X faces the viewer, the viewer's right is -Y, Z is up.
	constexpr float ButtonWidth = 14.f;
	constexpr float ButtonHeight = 5.f;
	constexpr float ButtonDepth = 1.f;
	constexpr float ColumnStep = 16.f;
	constexpr float RowStep = 8.f;
	constexpr float LabelWidth = 16.f;
	constexpr float TextSize = 2.2f;
	constexpr float Distance = 50.f;       // in front of the viewer
	constexpr float BelowEyes = 15.f;

	const FLinearColor Idle(0.12f, 0.12f, 0.15f);
	const FLinearColor Hover(0.20f, 0.32f, 0.60f);
	const FLinearColor Chosen(0.08f, 0.45f, 0.22f);
}

AWebShipVariantMenu::AWebShipVariantMenu()
{
	PrimaryActorTick.bCanEverTick = false;
	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	RootComponent = Root;
}

void AWebShipVariantMenu::Init(UWebShipVariantSet* InSet, const FWebShipXRVisuals& Visuals)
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

	// One row per group: label on the left, then one button per option.
	auto MakeText = [&](const FString& Text, const FVector& Location)
	{
		UTextRenderComponent* Label = NewObject<UTextRenderComponent>(this);
		Label->SetupAttachment(Root);
		Label->SetRelativeLocation(Location);
		Label->SetText(FText::FromString(Text));
		Label->SetWorldSize(TextSize);
		Label->SetHorizontalAlignment(EHTA_Center);
		Label->SetVerticalAlignment(EVRTA_TextCenter);
		Label->SetTextRenderColor(FColor::White);
		if (Visuals.TextMaterial) { Label->SetTextMaterial(Visuals.TextMaterial); }
		if (Visuals.TextFont) { Label->SetFont(Visuals.TextFont); }
		Label->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Label->RegisterComponent();
		Owned.Add(Label);
		return Label;
	};

	const float Top = (NumGroups - 1) * RowStep * 0.5f;
	for (int32 G = 0; G < NumGroups; ++G)
	{
		const FWebShipVariantGroup& Group = Set->Groups[G];
		const float Z = Top - G * RowStep;
		const float RowWidth = LabelWidth + Group.Options.Num() * ColumnStep;
		const float Left = RowWidth * 0.5f;   // +Y is the viewer's left
		MakeText(FString::Printf(TEXT("%s (%d)"), *Group.Name, GroupSlots[G].Num()), FVector(0.f, Left - LabelWidth * 0.5f, Z));

		for (int32 O = 0; O < Group.Options.Num(); ++O)
		{
			const float Y = Left - LabelWidth - (O + 0.5f) * ColumnStep;
			UStaticMeshComponent* Mesh = NewObject<UStaticMeshComponent>(this);
			Mesh->SetupAttachment(Root);
			Mesh->SetStaticMesh(Visuals.Cube);
			Mesh->SetRelativeLocation(FVector(0.f, Y, Z));
			Mesh->SetRelativeScale3D(FVector(ButtonDepth, ButtonWidth, ButtonHeight) / 100.f);
			Mesh->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
			Mesh->SetCollisionResponseToAllChannels(ECR_Ignore);
			Mesh->SetCollisionResponseToChannel(ECC_Visibility, ECR_Block);
			Mesh->SetCastShadow(false);
			UMaterialInstanceDynamic* Mid = Visuals.ShapeMaterial ? UMaterialInstanceDynamic::Create(Visuals.ShapeMaterial, this) : nullptr;
			if (Mid) { Mesh->SetMaterial(0, Mid); }
			Mesh->RegisterComponent();
			Owned.Add(Mesh);
			if (Mid) { Owned.Add(Mid); }

			UTextRenderComponent* Label = MakeText(Group.Options[O].Name, FVector(ButtonDepth * 0.5f + 0.2f, Y, Z));
			Buttons.Add({ Mesh, Label, Mid, G, O });
		}
	}

	SetActorHiddenInGame(true);
	SetActorEnableCollision(false);
	RefreshColors();
	UE_LOG(LogTemp, Log, TEXT("WebShipXR: variant menu with %d groups, %d buttons"), NumGroups, Buttons.Num());
}

void AWebShipVariantMenu::Toggle(const FVector& ViewLocation, const FRotator& ViewRotation)
{
	using namespace WebShipMenuLayout;
	bOpen = !bOpen;
	if (bOpen)
	{
		const FRotator Yaw(0.f, ViewRotation.Yaw, 0.f);
		const FVector Location = ViewLocation + Yaw.Vector() * Distance - FVector(0.f, 0.f, BelowEyes);
		SetActorLocationAndRotation(Location, FRotator(0.f, ViewRotation.Yaw + 180.f, 0.f));   // +X faces the viewer
	}
	SetActorHiddenInGame(!bOpen);
	SetActorEnableCollision(bOpen);
	SetHovered(nullptr);
}

bool AWebShipVariantMenu::IsButton(const UPrimitiveComponent* Component) const
{
	return Component && Buttons.ContainsByPredicate([Component](const FButton& B) { return B.Mesh == Component; });
}

void AWebShipVariantMenu::SetHovered(const UPrimitiveComponent* Component)
{
	if (Hovered.Get() != Component)
	{
		Hovered = Component;
		RefreshColors();
	}
}

bool AWebShipVariantMenu::Press(const UPrimitiveComponent* Component)
{
	const FButton* Button = Buttons.FindByPredicate([Component](const FButton& B) { return B.Mesh == Component; });
	if (!Button)
	{
		return false;
	}
	ApplyOption(Button->Group, Button->Option);
	return true;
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
	RefreshColors();
}

void AWebShipVariantMenu::RefreshColors()
{
	using namespace WebShipMenuLayout;
	for (const FButton& B : Buttons)
	{
		if (B.Material)
		{
			const bool bChosen = Selected.IsValidIndex(B.Group) && Selected[B.Group] == B.Option;
			const FLinearColor Color = (Hovered.Get() == B.Mesh) ? Hover : (bChosen ? Chosen : Idle);
			B.Material->SetVectorParameterValue(TEXT("Color"), Color);
		}
	}
}
