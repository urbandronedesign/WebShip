#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "Components/Button.h"
#include "WebShipMenuWidget.generated.h"

class UBorder;
class UTextBlock;
class UWrapBox;

/**
 * The colours of the headset menu: the Starship theme's values (the same ones the editor panel shows, Docs/UI.md).
 * The editor side reads them live from FAppStyle / the active theme (UWebShipEditorStyle); the runtime module has no
 * FAppStyle (no editor, no theme), so the Starship defaults are copied here as sRGB hex.
 * Tests/test_xr_palette.py parses this block and compares it with the palette table in Docs/UI.md: change both or neither.
 */
struct WEBSHIPXR_API FWebShipPalette
{
	// sRGB 0xRRGGBB. One name per EStyleColor / accent used in Docs/UI.md "Headset menu".
	static constexpr uint32 Background = 0x151515;
	static constexpr uint32 Panel = 0x242424;
	static constexpr uint32 Header = 0x2F2F2F;
	static constexpr uint32 Foreground = 0xC0C0C0;
	static constexpr uint32 ForegroundHover = 0xFFFFFF;
	static constexpr uint32 Primary = 0x0070E0;
	static constexpr uint32 AccentBlue = 0x26BBFF;
	static constexpr uint32 AccentGreen = 0x8BC24A;
	static constexpr uint32 AccentYellow = 0xFFDC1A;
	static constexpr uint32 AccentRed = 0xFF4040;
	static constexpr uint32 Hover = 0x575757;

	/** sRGB hex to a linear colour (what Slate and materials take). */
	static FLinearColor ToLinear(uint32 Rgb, float Alpha = 1.f)
	{
		FLinearColor C = FLinearColor::FromSRGBColor(FColor((Rgb >> 16) & 0xFF, (Rgb >> 8) & 0xFF, Rgb & 0xFF));
		C.A = Alpha;
		return C;
	}
};

/** One group of the menu: a label and its options, one of them chosen. */
USTRUCT(BlueprintType)
struct WEBSHIPXR_API FWebShipMenuGroup
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	FString Name;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	TArray<FString> Options;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	int32 Chosen = 0;
};

DECLARE_DYNAMIC_MULTICAST_DELEGATE_TwoParams(FWebShipOptionPressed, int32, Group, int32, Option);

/** A UButton that knows which option it is: UButton's click delegate carries no arguments. */
UCLASS()
class WEBSHIPXR_API UWebShipMenuButton : public UButton
{
	GENERATED_BODY()

public:
	int32 Group = 0;
	int32 Option = 0;
	TWeakObjectPtr<class UWebShipMenuWidget> Owner;

	UFUNCTION()
	void HandleClick();
};

/**
 * The headset variant menu as UMG: a rounded panel, a title and one row per group (a muted label + a wrapping row of
 * option buttons). The tree is built in code by Build(), so it needs no asset; a Blueprint subclass can restyle it
 * (subclass it in a Blueprint and set the size and text properties below, or rebuild the tree) and WebShip's editor panel shares the look through FWebShipPalette.
 * Shown by AWebShipVariantMenu in a world-space UWidgetComponent and clicked through a UWidgetInteractionComponent.
 */
UCLASS(BlueprintType, Blueprintable)
class WEBSHIPXR_API UWebShipMenuWidget : public UUserWidget
{
	GENERATED_BODY()

public:
	/** Builds (or rebuilds) the whole tree. Call before the widget is handed to a UWidgetComponent. */
	UFUNCTION(BlueprintCallable, Category = "WebShip")
	void Build(const TArray<FWebShipMenuGroup>& InGroups);

	/** Marks Option as the chosen one of Group (Primary background, ForegroundHover text). */
	UFUNCTION(BlueprintCallable, Category = "WebShip")
	void SetChosen(int32 Group, int32 Option);

	/** Highlights an option as hovered without a pointer over it (-1 clears). A real pointer hovers by itself. */
	UFUNCTION(BlueprintCallable, Category = "WebShip")
	void SetHovered(int32 Group, int32 Option);

	/** Fired when an option button is clicked (group, option). */
	UPROPERTY(BlueprintAssignable, Category = "WebShip")
	FWebShipOptionPressed OnOptionPressed;

	/** Size in UMG pixels that holds the content, estimated at Build (the widget component's DrawSize). */
	UFUNCTION(BlueprintCallable, Category = "WebShip")
	FVector2D GetDrawSize() const { return DrawSize; }

	/** Fixed width of the panel in UMG pixels; heights follow from the number of rows. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	float PanelWidth = 720.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	int32 TitleSize = 22;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	int32 LabelSize = 16;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	int32 OptionSize = 20;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "WebShip")
	FString Title = TEXT("Variants");

	void HandleOptionClicked(int32 Group, int32 Option);

private:
	struct FOption
	{
		TWeakObjectPtr<UWebShipMenuButton> Button;
		TWeakObjectPtr<UTextBlock> Text;
	};

	void RefreshStyles();

	TArray<FWebShipMenuGroup> Groups;
	TArray<TArray<FOption>> Options;
	FIntPoint Hovered = FIntPoint(-1, -1);
	FVector2D DrawSize = FVector2D(720.0, 200.0);
};
