// Clicks on editor widgets the way the OS would deliver them, for the panel button test (Tools/editor/ui_click_test.py,
// Tools/test-ui.ps1, Docs/UI.md "Button test").
//
// A Python call to a button's on_clicked.broadcast() proves only that the delegate is bound. A real click has to get
// through Slate first: the hit-test grid of the window under the point, every widget above the button, the button's
// hover + capture logic (SButton fires OnClicked on mouse UP, and only while hovered and capturing). ClickWidget sends
// a synthetic move + down + up through FSlateApplication's own entry points (ProcessMouseMoveEvent /
// ProcessMouseButtonDownEvent / ProcessMouseButtonUpEvent) at the widget's centre in desktop coordinates, so the click
// takes that whole path. The OS cursor is not moved: Slate re-synthesizes a move at the real cursor on its next tick,
// which only resets hover.
//
// Python: ok = unreal.WebShipUiTestLibrary.click_widget(button)              # False: no Slate widget or zero size
//         g  = unreal.WebShipUiTestLibrary.geometry_of(button)               # Vector4(x, y, w, h), desktop pixels
//         s  = unreal.WebShipUiTestLibrary.widget_at(button, unreal.Vector2D(g.x + g.z / 2, g.y + g.w / 2))
//              # "HIT <window>: <top widget> < <parent> < ..." or "MISS ..." (MISS: the click lands on another widget)
// ClickWidget's return says the events were sent, not that anything happened: a test asserts on the callback's effect.
// Editor only, like the rest of this module; a GUI editor (widgets laid out and painted), not a commandlet.
#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "WebShipUiTestLibrary.generated.h"

class UWidget;

UCLASS()
class WEBSHIPEDITOR_API UWebShipUiTestLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * Left click at the widget's centre through Slate's input path (move, down, up; hit test, hover, capture), without
	 * moving the user's cursor. False when the widget has no live Slate widget or a zero-size cached geometry (never
	 * laid out); true means the events were processed, not that the click reached anything.
	 */
	UFUNCTION(BlueprintCallable, Category = "WebShip|UI Test")
	static bool ClickWidget(UWidget* Widget);

	/**
	 * What receives a click at an absolute (desktop) point: "HIT" or "MISS" (is Context's Slate widget on the hit
	 * path?), the window title, then the topmost widget and its parents (type, UMG name, source). "NO WINDOW" when no
	 * Slate window is under the point.
	 */
	UFUNCTION(BlueprintCallable, Category = "WebShip|UI Test")
	static FString WidgetAt(UWidget* Context, FVector2D Absolute);

	/** The widget's cached geometry in desktop pixels: (x, y, width, height). Zero when it was never laid out. */
	UFUNCTION(BlueprintPure, Category = "WebShip|UI Test")
	static FVector4 GeometryOf(UWidget* Widget);
};
