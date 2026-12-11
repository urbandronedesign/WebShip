#include "WebShipEditorStyle.h"

#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/CheckBox.h"
#include "Components/ComboBoxString.h"
#include "Components/ContentWidget.h"
#include "Components/EditableTextBox.h"
#include "Components/PanelWidget.h"
#include "Components/ProgressBar.h"
#include "Components/ScrollBox.h"
#include "Components/TextBlock.h"
#include "Framework/Application/SlateApplication.h"
#include "Framework/Notifications/NotificationManager.h"
#include "Styling/AppStyle.h"
#include "Styling/StyleColors.h"
#include "UObject/Package.h"
#include "Widgets/Notifications/SNotificationList.h"

DEFINE_LOG_CATEGORY_STATIC(LogWebShipStyle, Log, All);

namespace
{
	/** One warning per bad name, not one per frame of a panel that asks every tick. */
	void WarnOnce(const TCHAR* What, FName Name)
	{
		static TSet<FString> Seen;
		const FString Key = FString::Printf(TEXT("%s:%s"), What, *Name.ToString());
		bool bAlready = false;
		Seen.Add(Key, &bAlready);
		if (!bAlready)
		{
			UE_LOG(LogWebShipStyle, Warning, TEXT("No %s named '%s' in the editor style; using the default."), What, *Name.ToString());
		}
	}

	/** The enumerator's value, or false for a name that is not an EStyleColor. */
	bool ResolveStyleColor(FName Name, EStyleColor& Out)
	{
		const UEnum* Enum = StaticEnum<EStyleColor>();
		const int64 Value = Enum ? Enum->GetValueByNameString(Name.ToString()) : INDEX_NONE;
		if (Value == INDEX_NONE)
		{
			return false;
		}
		Out = static_cast<EStyleColor>(Value);
		return true;
	}

	EStyleColor ColorOrForeground(FName Name)
	{
		EStyleColor Id;
		if (ResolveStyleColor(Name, Id))
		{
			return Id;
		}
		WarnOnce(TEXT("colour"), Name);
		return EStyleColor::Foreground;
	}

	/** GetWidgetStyle<T> with a quiet existence check; Fallback names the style to use instead (and then the type's default). */
	template <typename T>
	T StyleOrFallback(FName Name, const TCHAR* What, FName Fallback)
	{
		const ISlateStyle& Style = FAppStyle::Get();
		if (Style.HasWidgetStyle<T>(Name))
		{
			return Style.GetWidgetStyle<T>(Name);
		}
		WarnOnce(What, Name);
		if (Fallback != NAME_None && Style.HasWidgetStyle<T>(Fallback))
		{
			return Style.GetWidgetStyle<T>(Fallback);
		}
		return T::GetDefault();
	}

	bool Ends(const UWidget* W, const TCHAR* Suffix)
	{
		return W->GetName().EndsWith(Suffix, ESearchCase::IgnoreCase);
	}

	/** The text style to read font + colour from: the registered FTextBlockStyle, else NormalText. */
	FTextBlockStyle TextStyleFor(FName Name)
	{
		const ISlateStyle& Style = FAppStyle::Get();
		if (Style.HasWidgetStyle<FTextBlockStyle>(Name))
		{
			return Style.GetWidgetStyle<FTextBlockStyle>(Name);
		}
		// HeadingExtraSmall / HeadingSmall / HeadingMedium (BoldCondensed 15 / 21 / 33, StarshipCoreStyle.cpp) are
		// registered as FONTS, not as text styles, so they are not found above. Derive the text style: NormalText with
		// that font. The font names below are all in the core style, so they exist in a commandlet too.
		static const TCHAR* FontNames[] = { TEXT("HeadingExtraSmall"), TEXT("HeadingSmall"), TEXT("HeadingMedium"),
			TEXT("NormalFont"), TEXT("NormalFontBold"), TEXT("SmallFont"), TEXT("SmallFontBold") };
		for (const TCHAR* FontName : FontNames)
		{
			if (Name == FName(FontName))
			{
				FTextBlockStyle Derived = StyleOrFallback<FTextBlockStyle>("NormalText", TEXT("text style"), NAME_None);
				Derived.SetFont(Style.GetFontStyle(Name));
				return Derived;
			}
		}
		return StyleOrFallback<FTextBlockStyle>(Name, TEXT("text style"), "NormalText");
	}

	bool StyleOne(UWidget* W)
	{
		if (UButton* Button = Cast<UButton>(W))
		{
			FName Style = "Button";
			if (Ends(W, TEXT("_Primary"))) Style = "PrimaryButton";
			else if (Ends(W, TEXT("_Secondary"))) Style = "SecondaryButton";
			else if (Ends(W, TEXT("_Simple"))) Style = "SimpleButton";
			Button->SetStyle(UWebShipEditorStyle::GetButtonStyle(Style));
			return true;
		}
		if (UTextBlock* Text = Cast<UTextBlock>(W))
		{
			FName Style = "NormalText";
			if (Ends(W, TEXT("_Small"))) Style = "SmallText";
			else if (Ends(W, TEXT("_Heading"))) Style = "HeadingExtraSmall"; // BoldCondensed 15: HeadingSmall (21) is too big for a dockable tab
			else if (Ends(W, TEXT("_Bold"))) Style = "NormalFontBold";       // NormalText at weight bold, 10: card / section titles
			const FTextBlockStyle TS = TextStyleFor(Style);
			Text->SetFont(TS.Font);
			if (Ends(W, TEXT("_Muted")))
			{
				// A snapshot of the Foreground colour at 60% alpha: FSlateColor cannot express "theme colour with alpha".
				FLinearColor Muted = USlateThemeManager::Get().GetColor(EStyleColor::Foreground);
				Muted.A *= 0.6f;
				Text->SetColorAndOpacity(FSlateColor(Muted));
			}
			else
			{
				Text->SetColorAndOpacity(TS.ColorAndOpacity);
			}
			return true;
		}
		if (UComboBoxString* Combo = Cast<UComboBoxString>(W))
		{
			Combo->SetWidgetStyle(UWebShipEditorStyle::GetComboBoxStyle());
			Combo->SetItemStyle(StyleOrFallback<FTableRowStyle>("ComboBox.Row", TEXT("row style"), NAME_None));
			return true;
		}
		if (UEditableTextBox* Edit = Cast<UEditableTextBox>(W))
		{
			Edit->SetWidgetStyle(UWebShipEditorStyle::GetEditableTextBoxStyle());
			return true;
		}
		if (UCheckBox* Check = Cast<UCheckBox>(W))
		{
			Check->SetWidgetStyle(UWebShipEditorStyle::GetCheckBoxStyle());
			return true;
		}
		if (UProgressBar* Bar = Cast<UProgressBar>(W))
		{
			Bar->SetWidgetStyle(UWebShipEditorStyle::GetProgressBarStyle());
			return true;
		}
		if (UScrollBox* Scroll = Cast<UScrollBox>(W))
		{
			Scroll->SetWidgetBarStyle(UWebShipEditorStyle::GetScrollBarStyle());
			return true;
		}
		if (UBorder* Border = Cast<UBorder>(W))
		{
			const TCHAR* Role = nullptr;
			if (Ends(W, TEXT("_Card"))) Role = TEXT("Panel");
			else if (Ends(W, TEXT("_Recessed"))) Role = TEXT("Recessed");
			else if (Ends(W, TEXT("_Header"))) Role = TEXT("Header");
			else if (Ends(W, TEXT("_Background"))) Role = TEXT("Background");
			if (Role)
			{
				Border->SetBrushColor(UWebShipEditorStyle::GetColor(Role));
				return true;
			}
		}
		return false;
	}

	void Walk(UWidget* W, TSet<UWidget*>& Seen, int32& Count)
	{
		if (!W || Seen.Contains(W))
		{
			return;
		}
		Seen.Add(W);
		if (StyleOne(W))
		{
			++Count;
		}
		if (UPanelWidget* Panel = Cast<UPanelWidget>(W))
		{
			for (int32 i = 0; i < Panel->GetChildrenCount(); ++i)
			{
				Walk(Panel->GetChildAt(i), Seen, Count);
			}
		}
		else if (UContentWidget* Content = Cast<UContentWidget>(W))
		{
			Walk(Content->GetContent(), Seen, Count);
		}
		else if (UUserWidget* User = Cast<UUserWidget>(W))
		{
			if (User->WidgetTree)
			{
				TArray<UWidget*> All;
				User->WidgetTree->GetAllWidgets(All);
				for (UWidget* Child : All)
				{
					Walk(Child, Seen, Count);
				}
			}
		}
	}
}

FLinearColor UWebShipEditorStyle::GetColor(FName Name)
{
	return USlateThemeManager::Get().GetColor(ColorOrForeground(Name));
}

FSlateColor UWebShipEditorStyle::GetSlateColor(FName Name)
{
	return FSlateColor(ColorOrForeground(Name));
}

FString UWebShipEditorStyle::GetColorHex(FName Name)
{
	// ToFColor(true) is the sRGB conversion; ToHex is RRGGBBAA, the alpha is dropped.
	return TEXT("#") + GetColor(Name).ToFColor(true).ToHex().Left(6);
}

FSlateBrush UWebShipEditorStyle::GetBrush(FName Name)
{
	if (const FSlateBrush* Brush = FAppStyle::Get().GetOptionalBrush(Name, nullptr, nullptr))
	{
		return *Brush;
	}
	WarnOnce(TEXT("brush"), Name);
	return FSlateBrush();
}

bool UWebShipEditorStyle::HasBrush(FName Name)
{
	return FAppStyle::Get().GetOptionalBrush(Name, nullptr, nullptr) != nullptr;
}

FSlateFontInfo UWebShipEditorStyle::GetFont(FName Name)
{
	// ISlateStyle has no "has font"; an unknown name makes the style set log its own warning and return a default.
	return FAppStyle::GetFontStyle(Name);
}

FTextBlockStyle UWebShipEditorStyle::GetTextStyle(FName Name)
{
	return TextStyleFor(Name);
}

FButtonStyle UWebShipEditorStyle::GetButtonStyle(FName Name)
{
	return StyleOrFallback<FButtonStyle>(Name, TEXT("button style"), "Button");
}

FComboBoxStyle UWebShipEditorStyle::GetComboBoxStyle(FName Name)
{
	return StyleOrFallback<FComboBoxStyle>(Name, TEXT("combo box style"), "ComboBox");
}

FEditableTextBoxStyle UWebShipEditorStyle::GetEditableTextBoxStyle(FName Name)
{
	return StyleOrFallback<FEditableTextBoxStyle>(Name, TEXT("editable text box style"), "NormalEditableTextBox");
}

FCheckBoxStyle UWebShipEditorStyle::GetCheckBoxStyle(FName Name)
{
	return StyleOrFallback<FCheckBoxStyle>(Name, TEXT("check box style"), "Checkbox");
}

FProgressBarStyle UWebShipEditorStyle::GetProgressBarStyle(FName Name)
{
	return StyleOrFallback<FProgressBarStyle>(Name, TEXT("progress bar style"), "ProgressBar");
}

FScrollBarStyle UWebShipEditorStyle::GetScrollBarStyle(FName Name)
{
	return StyleOrFallback<FScrollBarStyle>(Name, TEXT("scroll bar style"), "Scrollbar");
}

int32 UWebShipEditorStyle::ApplyEditorStyle(UWidget* Root)
{
	int32 Count = 0;
	TSet<UWidget*> Seen;
	Walk(Root, Seen, Count);
	return Count;
}

void UWebShipEditorStyle::Notify(const FText& Text, EWebShipNotify State, float Seconds)
{
	if (!FSlateApplication::IsInitialized())
	{
		UE_LOG(LogWebShipStyle, Log, TEXT("%s"), *Text.ToString());
		return;
	}
	FNotificationInfo Info(Text);
	Info.ExpireDuration = Seconds;
	Info.bFireAndForget = true;
	SNotificationItem::ECompletionState Completion = SNotificationItem::CS_None;
	switch (State)
	{
	case EWebShipNotify::Success:
		Completion = SNotificationItem::CS_Success;
		break;
	case EWebShipNotify::Error:
		Completion = SNotificationItem::CS_Fail;
		break;
	case EWebShipNotify::Warning:
		// The toast has no warning state; the warning icon stands in for it.
		Info.Image = FAppStyle::Get().GetOptionalBrush("Icons.WarningWithColor", nullptr, nullptr);
		break;
	default:
		break;
	}
	if (TSharedPtr<SNotificationItem> Item = FSlateNotificationManager::Get().AddNotification(Info))
	{
		Item->SetCompletionState(Completion);
	}
}
