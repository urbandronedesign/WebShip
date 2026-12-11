#include "WebShipMenuWidget.h"

#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Components/WrapBox.h"
#include "Components/WrapBoxSlot.h"
#include "Fonts/SlateFontInfo.h"
#include "Styling/CoreStyle.h"
#include "Styling/SlateBrush.h"

namespace
{
	constexpr float PanelRadius = 8.f;      // px
	constexpr float PanelPadding = 16.f;    // 8 px grid, like the editor panel
	constexpr float ButtonPadding = 8.f;
	constexpr float ButtonGap = 4.f;

	FSlateBrush RoundedBrush(const FLinearColor& Color, float Radius)
	{
		FSlateBrush Brush;
		Brush.DrawAs = ESlateBrushDrawType::RoundedBox;
		Brush.TintColor = FSlateColor(Color);
		Brush.OutlineSettings.CornerRadii = FVector4(Radius, Radius, Radius, Radius);
		Brush.OutlineSettings.RoundingType = ESlateBrushRoundingType::FixedRadius;
		return Brush;
	}

	FButtonStyle MakeButtonStyle(bool bChosen, bool bHovered)
	{
		using P = FWebShipPalette;
		const FLinearColor Normal = P::ToLinear(bChosen ? P::Primary : (bHovered ? P::Hover : P::Header));
		FButtonStyle Style;
		Style.SetNormal(RoundedBrush(Normal, 4.f));
		Style.SetHovered(RoundedBrush(P::ToLinear(bChosen ? P::Primary : P::Hover), 4.f));
		Style.SetPressed(RoundedBrush(P::ToLinear(P::Primary), 4.f));
		Style.SetDisabled(RoundedBrush(P::ToLinear(P::Header, 0.5f), 4.f));
		Style.SetNormalPadding(FMargin(ButtonPadding));
		Style.SetPressedPadding(FMargin(ButtonPadding));
		return Style;
	}

	FSlateFontInfo Font(bool bBold, int32 Size)
	{
		return FCoreStyle::GetDefaultFontStyle(bBold ? "Bold" : "Regular", Size);   // Roboto, a core font (also on Android)
	}
}

void UWebShipMenuButton::HandleClick()
{
	if (UWebShipMenuWidget* Widget = Owner.Get())
	{
		Widget->HandleOptionClicked(Group, Option);
	}
}

void UWebShipMenuWidget::HandleOptionClicked(int32 Group, int32 Option)
{
	OnOptionPressed.Broadcast(Group, Option);
}

void UWebShipMenuWidget::Build(const TArray<FWebShipMenuGroup>& InGroups)
{
	using P = FWebShipPalette;
	Groups = InGroups;
	Options.Reset();
	Options.SetNum(Groups.Num());
	if (!WidgetTree)
	{
		WidgetTree = NewObject<UWidgetTree>(this, TEXT("WidgetTree"), RF_Transient);
	}

	UBorder* Panel = WidgetTree->ConstructWidget<UBorder>(UBorder::StaticClass(), TEXT("Panel"));
	Panel->SetBrush(RoundedBrush(P::ToLinear(P::Panel, 0.92f), PanelRadius));
	Panel->SetPadding(FMargin(PanelPadding));
	WidgetTree->RootWidget = Panel;

	UVerticalBox* Column = WidgetTree->ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(), TEXT("Column"));
	Panel->SetContent(Column);

	UTextBlock* TitleText = WidgetTree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), TEXT("Title"));
	TitleText->SetText(FText::FromString(Title));
	TitleText->SetFont(Font(true, TitleSize));
	TitleText->SetColorAndOpacity(FSlateColor(P::ToLinear(P::Foreground)));
	if (UVerticalBoxSlot* BoxSlot = Column->AddChildToVerticalBox(TitleText))
	{
		BoxSlot->SetPadding(FMargin(0.f, 0.f, 0.f, 12.f));
	}

	// Size estimate for the widget component (a UMG widget has no desired size before it is drawn): Roboto averages
	// ~0.55 em per character.
	const float InnerWidth = PanelWidth - 2.f * PanelPadding;
	float Height = 2.f * PanelPadding + TitleSize * 1.4f + 12.f;
	const float ButtonHeight = OptionSize * 1.4f + 2.f * ButtonPadding;

	for (int32 G = 0; G < Groups.Num(); ++G)
	{
		const FWebShipMenuGroup& Group = Groups[G];
		UVerticalBox* Row = WidgetTree->ConstructWidget<UVerticalBox>(UVerticalBox::StaticClass(), *FString::Printf(TEXT("Group_%d"), G));
		if (UVerticalBoxSlot* BoxSlot = Column->AddChildToVerticalBox(Row))
		{
			BoxSlot->SetPadding(FMargin(0.f, 0.f, 0.f, 12.f));
		}

		UTextBlock* Label = WidgetTree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), *FString::Printf(TEXT("Label_%d"), G));
		Label->SetText(FText::FromString(Group.Name));
		Label->SetFont(Font(false, LabelSize));
		Label->SetColorAndOpacity(FSlateColor(P::ToLinear(P::Foreground, 0.6f)));   // muted
		if (UVerticalBoxSlot* BoxSlot = Row->AddChildToVerticalBox(Label))
		{
			BoxSlot->SetPadding(FMargin(0.f, 0.f, 0.f, 4.f));
		}

		UWrapBox* Wrap = WidgetTree->ConstructWidget<UWrapBox>(UWrapBox::StaticClass(), *FString::Printf(TEXT("Options_%d"), G));
		Wrap->SetInnerSlotPadding(FVector2D(ButtonGap, ButtonGap));
		Wrap->SetExplicitWrapSize(true);
		Wrap->SetWrapSize(InnerWidth);
		Row->AddChildToVerticalBox(Wrap);

		float LineX = 0.f;
		int32 Lines = 1;
		for (int32 O = 0; O < Group.Options.Num(); ++O)
		{
			UWebShipMenuButton* Button = WidgetTree->ConstructWidget<UWebShipMenuButton>(UWebShipMenuButton::StaticClass(), *FString::Printf(TEXT("Option_%d_%d"), G, O));
			Button->Group = G;
			Button->Option = O;
			Button->Owner = this;
			Button->OnClicked.AddDynamic(Button, &UWebShipMenuButton::HandleClick);

			UTextBlock* Text = WidgetTree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), *FString::Printf(TEXT("OptionText_%d_%d"), G, O));
			Text->SetText(FText::FromString(Group.Options[O]));
			Text->SetFont(Font(false, OptionSize));
			Button->SetContent(Text);
			Wrap->AddChildToWrapBox(Button);
			Options[G].Add({ Button, Text });

			const float W = Group.Options[O].Len() * OptionSize * 0.55f + 2.f * ButtonPadding + ButtonGap;
			if (LineX > 0.f && LineX + W > InnerWidth) { ++Lines; LineX = 0.f; }
			LineX += W;
		}
		Height += LabelSize * 1.4f + 4.f + Lines * (ButtonHeight + ButtonGap) + 12.f;
	}

	DrawSize = FVector2D(PanelWidth, FMath::CeilToFloat(Height));
	RefreshStyles();
}

void UWebShipMenuWidget::SetChosen(int32 Group, int32 Option)
{
	if (Groups.IsValidIndex(Group))
	{
		Groups[Group].Chosen = Option;
		RefreshStyles();
	}
}

void UWebShipMenuWidget::SetHovered(int32 Group, int32 Option)
{
	const FIntPoint New(Group, Option);
	if (Hovered != New)
	{
		Hovered = New;
		RefreshStyles();
	}
}

void UWebShipMenuWidget::RefreshStyles()
{
	using P = FWebShipPalette;
	for (int32 G = 0; G < Options.Num(); ++G)
	{
		for (int32 O = 0; O < Options[G].Num(); ++O)
		{
			const bool bChosen = Groups[G].Chosen == O;
			const bool bHovered = Hovered.X == G && Hovered.Y == O;
			if (UWebShipMenuButton* Button = Options[G][O].Button.Get())
			{
				Button->SetStyle(MakeButtonStyle(bChosen, bHovered));
			}
			if (UTextBlock* Text = Options[G][O].Text.Get())
			{
				Text->SetColorAndOpacity(FSlateColor(P::ToLinear(bChosen || bHovered ? P::ForegroundHover : P::Foreground)));
			}
		}
	}
}
