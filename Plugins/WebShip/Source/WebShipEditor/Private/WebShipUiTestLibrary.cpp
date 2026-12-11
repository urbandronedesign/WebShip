#include "WebShipUiTestLibrary.h"

#include "Components/Widget.h"
#include "Framework/Application/SlateApplication.h"
#include "GenericPlatform/GenericWindow.h"
#include "InputCoreTypes.h"
#include "Layout/WidgetPath.h"
#include "Types/ReflectionMetadata.h"
#include "Widgets/SWindow.h"

namespace
{
	// Tick-space geometry is in desktop pixels (paint space is window-relative): the coordinates FPointerEvent's
	// ScreenSpacePosition and the hit-test grid use. Null when the UMG widget has no Slate widget (never shown).
	TSharedPtr<SWidget> SlateOf(UWidget* Widget)
	{
		return Widget != nullptr ? Widget->GetCachedWidget() : nullptr;
	}

	FPointerEvent MouseEvent(const FVector2D& At, const TSet<FKey>& Pressed)
	{
		// The cursor's own user and pointer index, so Slate treats it as the mouse (not a touch / virtual user).
		return FPointerEvent(FSlateApplication::CursorUserIndex, FSlateApplication::CursorPointerIndex, At, At,
			Pressed, EKeys::LeftMouseButton, 0.f, FModifierKeysState());
	}
}

FVector4 UWebShipUiTestLibrary::GeometryOf(UWidget* Widget)
{
	const TSharedPtr<SWidget> Slate = SlateOf(Widget);
	if (!Slate.IsValid())
	{
		return FVector4(0, 0, 0, 0);
	}
	const FGeometry& G = Slate->GetTickSpaceGeometry();
	const FVector2D Pos = FVector2D(G.GetAbsolutePosition());
	const FVector2D Size = FVector2D(G.GetAbsoluteSize());
	return FVector4(Pos.X, Pos.Y, Size.X, Size.Y);
}

bool UWebShipUiTestLibrary::ClickWidget(UWidget* Widget)
{
	const TSharedPtr<SWidget> Slate = SlateOf(Widget);
	if (!Slate.IsValid() || !FSlateApplication::IsInitialized())
	{
		return false;
	}
	const FVector4 G = GeometryOf(Widget);
	if (G.Z <= 0 || G.W <= 0)
	{
		return false;
	}
	const FVector2D Centre(G.X + G.Z * 0.5, G.Y + G.W * 0.5);
	FSlateApplication& App = FSlateApplication::Get();

	// The native window of the widget's SWindow: Slate captures the mouse to it on button down (as for an OS click).
	TSharedPtr<FGenericWindow> Native;
	if (const TSharedPtr<SWindow> Window = App.FindWidgetWindow(Slate.ToSharedRef()))
	{
		Native = Window->GetNativeWindow();
	}

	// Move first: SButton only fires OnClicked on mouse up while hovered, and hover comes from a move event. All three
	// in one call, so no Slate tick (and its synthesized move at the real cursor) runs in between.
	App.ProcessMouseMoveEvent(MouseEvent(Centre, {}));
	App.ProcessMouseButtonDownEvent(Native, MouseEvent(Centre, { EKeys::LeftMouseButton }));
	App.ProcessMouseButtonUpEvent(MouseEvent(Centre, {}));
	return true;
}

FString UWebShipUiTestLibrary::WidgetAt(UWidget* Context, FVector2D Absolute)
{
	if (!FSlateApplication::IsInitialized())
	{
		return TEXT("NO SLATE");
	}
	FSlateApplication& App = FSlateApplication::Get();
	// The same lookup a mouse event does: topmost interactive window under the point, then its hit-test grid.
	const FWidgetPath Path = App.LocateWindowUnderMouse(Absolute, App.GetInteractiveTopLevelWindows(), false,
		FSlateApplication::CursorUserIndex);
	if (!Path.IsValid())
	{
		return FString::Printf(TEXT("NO WINDOW under (%.0f, %.0f)"), Absolute.X, Absolute.Y);
	}
	const TSharedPtr<SWidget> Target = SlateOf(Context);
	const bool bHit = Target.IsValid() && Path.ContainsWidget(Target.Get());

	// Topmost first, up to 8 levels: enough to see what sits above the button (its own content, then the button).
	FString Chain;
	for (int32 i = Path.Widgets.Num() - 1, n = 0; i >= 0 && n < 8; --i, ++n)
	{
		const SWidget& W = Path.Widgets[i].Widget.Get();
		Chain += (n ? TEXT(" < ") : TEXT("")) + FReflectionMetaData::GetWidgetDebugInfo(W);
	}
	return FString::Printf(TEXT("%s %s: %s"), bHit ? TEXT("HIT") : TEXT("MISS"),
		*Path.GetWindow()->GetTitle().ToString(), *Chain);
}
