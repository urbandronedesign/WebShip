// The Unreal Editor's own look (FAppStyle, the Starship theme) handed to Widget Blueprints and Python, so WebShip's
// panels (webship/panel_build.py) match the editor around them and follow the user's theme, instead of carrying a
// copy of its colours. Everything here reads the live style set; nothing is cached, so a theme change shows on the
// next call. Editor-only, like the rest of this module.
//
// Python: c = unreal.WebShipEditorStyle.get_color("Panel")                    # unreal.LinearColor
//         h = unreal.WebShipEditorStyle.get_color_hex("AccentBlue")           # "#rrggbb" (sRGB)
//         n = unreal.WebShipEditorStyle.apply_editor_style(root_widget)       # widgets styled
//         unreal.WebShipEditorStyle.notify("Done", unreal.WebShipNotify.SUCCESS, 4.0)
//         webship/style.py wraps these with fallbacks for when the module is absent.
//
// Names: colours are EStyleColor enumerator names (Panel, Recessed, Header, Background, Foreground, Primary,
// AccentBlue, ...); brushes, fonts and widget styles are the names registered in FAppStyle ("Brushes.Panel",
// "Icons.Audit", "NormalFont", "NormalText", "PrimaryButton", "ComboBox", ...). A missing name logs one warning
// (LogWebShipStyle) and returns a default; it never throws.
// The editor style set is registered in commandlets too (probed: Icons.* and Brushes.* resolve under -nullrhi).
// HeadingExtraSmall / HeadingSmall / HeadingMedium are fonts, not text styles: GetTextStyle returns NormalText with
// that font (also for NormalFont, NormalFontBold, SmallFont, SmallFontBold).
#pragma once

#include "CoreMinimal.h"
#include "Fonts/SlateFontInfo.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "Styling/SlateBrush.h"
#include "Styling/SlateColor.h"
#include "Styling/SlateTypes.h"
#include "WebShipEditorStyle.generated.h"

class UWidget;

/** Which notification toast Notify raises. */
UENUM(BlueprintType)
enum class EWebShipNotify : uint8
{
	Info,
	Success,
	Warning,
	Error
};

UCLASS()
class WEBSHIPEDITOR_API UWebShipEditorStyle : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	// ---- colours (EStyleColor, resolved through the active theme) ----

	/** The theme colour named after an EStyleColor enumerator. Unknown name: one warning, then Foreground. */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FLinearColor GetColor(FName Name);

	/** The same as a FSlateColor that keeps following the theme (an EStyleColor reference, not a snapshot). */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FSlateColor GetSlateColor(FName Name);

	/** The same as an sRGB "#rrggbb" string (for HTML / the glTF viewer / logs). */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FString GetColorHex(FName Name);

	// ---- brushes, fonts, widget styles (FAppStyle) ----

	/** A registered brush ("Brushes.Panel", "Icons.Audit"). Missing: one warning, then an empty brush. */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FSlateBrush GetBrush(FName Name);

	/** Whether FAppStyle has a brush of that name (no warning). */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static bool HasBrush(FName Name);

	/** A registered font ("NormalFont", "SmallFont", "NormalFontBold"). */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FSlateFontInfo GetFont(FName Name);

	/**
	 * "NormalText", "SmallText", "ButtonText", ... Missing: one warning, then NormalText. A font name (HeadingExtraSmall,
	 * HeadingSmall, HeadingMedium, NormalFont, NormalFontBold, SmallFont, SmallFontBold) gives NormalText with that font.
	 */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FTextBlockStyle GetTextStyle(FName Name);

	/** "Button", "PrimaryButton", "SecondaryButton", "SimpleButton", ... Missing: one warning, then Button. */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FButtonStyle GetButtonStyle(FName Name);

	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FComboBoxStyle GetComboBoxStyle(FName Name = "ComboBox");

	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FEditableTextBoxStyle GetEditableTextBoxStyle(FName Name = "NormalEditableTextBox");

	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FCheckBoxStyle GetCheckBoxStyle(FName Name = "Checkbox");

	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FProgressBarStyle GetProgressBarStyle(FName Name = "ProgressBar");

	/** The editor registers it as "Scrollbar" (names are case-insensitive). */
	UFUNCTION(BlueprintPure, Category = "WebShip|Style")
	static FScrollBarStyle GetScrollBarStyle(FName Name = "ScrollBar");

	// ---- applying the style to a widget tree ----

	/**
	 * Styles Root and everything under it (panel children, a content widget's content, a UserWidget's WidgetTree),
	 * by class and by the widget's name suffix. Returns how many widgets were styled; calling it again changes nothing.
	 *   UButton            Button;  *_Primary PrimaryButton;  *_Simple SimpleButton;  *_Secondary SecondaryButton
	 *   UTextBlock         NormalText font + colour (10);  *_Small SmallText (8);  *_Heading HeadingExtraSmall (BoldCondensed 15);
	 *                      *_Bold NormalFontBold (10, the editor's section-header weight);
	 *                      *_Muted NormalText with the Foreground colour at 60% alpha (a snapshot, not theme-following)
	 *   UComboBoxString    ComboBox + ComboBox.Row (its font is construction-time only in UMG: not touched)
	 *   UEditableTextBox   NormalEditableTextBox      UCheckBox  Checkbox      UProgressBar  ProgressBar
	 *   UScrollBox         Scrollbar
	 *   UBorder            *_Card brush colour Panel;  *_Recessed Recessed;  *_Header Header;  *_Background Background
	 * The caller marks the Widget Blueprint dirty / saves it.
	 */
	UFUNCTION(BlueprintCallable, Category = "WebShip|Style")
	static int32 ApplyEditorStyle(UWidget* Root);

	// ---- toasts ----

	/**
	 * The editor's corner notification (the one "Compile successful" uses). Seconds is how long it stays before it
	 * fades. Does nothing without Slate (-nullrhi, commandlets): it then logs the text instead.
	 */
	UFUNCTION(BlueprintCallable, Category = "WebShip|Style")
	static void Notify(const FText& Text, EWebShipNotify State, float Seconds = 4.f);
};
