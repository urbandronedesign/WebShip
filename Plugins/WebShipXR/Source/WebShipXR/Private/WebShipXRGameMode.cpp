#include "WebShipXRGameMode.h"

#include "WebShipHandInteraction.h"
#include "WebShipVariantMenu.h"
#include "EngineUtils.h"
#include "Engine/World.h"
#include "GameFramework/PlayerStart.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/Controller.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"

AActor* AWebShipXRGameMode::ChoosePlayerStart_Implementation(AController* Player)
{
	if (!VRPlayerStartTag.IsNone())
	{
		for (TActorIterator<APlayerStart> It(GetWorld()); It; ++It)
		{
			if (It->PlayerStartTag == VRPlayerStartTag)
			{
				return *It;
			}
		}
	}
	return Super::ChoosePlayerStart_Implementation(Player);
}

APawn* AWebShipXRGameMode::SpawnDefaultPawnAtTransform_Implementation(AController* NewPlayer, const FTransform& SpawnTransform)
{
	// Put the pawn origin on the floor below the start point.
	FTransform Floor = SpawnTransform;
	const FVector Start = SpawnTransform.GetLocation();
	FHitResult Hit;
	FCollisionQueryParams Params(TEXT("WebShipFloor"), false);
	if (GetWorld()->LineTraceSingleByChannel(Hit, Start, Start - FVector(0.f, 0.f, 500.f), ECC_Visibility, Params))
	{
		Floor.SetLocation(Hit.ImpactPoint);
	}
	else
	{
		Floor.SetLocation(Start - FVector(0.f, 0.f, 90.f));   // typical PlayerStart capsule half height
	}
	Floor.SetRotation(FRotator(0.f, SpawnTransform.Rotator().Yaw, 0.f).Quaternion());
	UE_LOG(LogTemp, Log, TEXT("WebShipXR: spawning VR pawn at %s (start %s)"), *Floor.GetLocation().ToString(), *Start.ToString());

	FActorSpawnParameters SpawnInfo;
	SpawnInfo.Instigator = GetInstigator();
	SpawnInfo.ObjectFlags |= RF_Transient;
	SpawnInfo.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	return GetWorld()->SpawnActor<APawn>(GetDefaultPawnClassForController(NewPlayer), Floor, SpawnInfo);
}

void AWebShipXRGameMode::RestartPlayer(AController* NewPlayer)
{
	Super::RestartPlayer(NewPlayer);
	APawn* Pawn = NewPlayer ? NewPlayer->GetPawn() : nullptr;
	if (!Pawn || Pawn->FindComponentByClass<UWebShipHandInteraction>())
	{
		return;
	}
	if (!Menu && VariantSet)
	{
		FActorSpawnParameters SpawnInfo;
		SpawnInfo.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		Menu = GetWorld()->SpawnActor<AWebShipVariantMenu>(SpawnInfo);
		Menu->Init(VariantSet, Visuals);
	}
	TArray<UStaticMeshComponent*> Grabbables;
	if (GrabbableMeshes.Num() > 0)
	{
		for (TActorIterator<AActor> It(GetWorld()); It; ++It)
		{
			TInlineComponentArray<UStaticMeshComponent*> Meshes(*It);
			for (UStaticMeshComponent* Mesh : Meshes)
			{
				const FString Name = Mesh->GetStaticMesh() ? Mesh->GetStaticMesh()->GetName() : FString();
				if (!Name.IsEmpty() && GrabbableMeshes.ContainsByPredicate([&Name](const FString& P) { return Name.MatchesWildcard(P); }))
				{
					Grabbables.Add(Mesh);
				}
			}
		}
		UE_LOG(LogTemp, Log, TEXT("WebShipXR: %d grabbable components"), Grabbables.Num());
	}

	UWebShipHandInteraction* Interaction = NewObject<UWebShipHandInteraction>(Pawn, TEXT("WebShipHandInteraction"));
	Interaction->Setup(Visuals, Menu, Grabbables);
	Interaction->RegisterComponent();   // BeginPlay runs now: the pawn has already begun play
}
