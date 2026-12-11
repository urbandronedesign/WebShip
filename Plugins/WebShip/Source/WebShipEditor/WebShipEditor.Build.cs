// WebShip's one C++ module: editor-only (Type "Editor" in WebShip.uplugin, so UBT compiles it into editor targets
// only and a game / Wasm / Android build never sees it). It exists so Python can read what UE's glTF exporter
// doesn't write (WebShipLightmapLibrary.h), the editor's own style (WebShipEditorStyle.h) and synthetic clicks for the
// panel button test (WebShipUiTestLibrary.h).
using UnrealBuildTool;

public class WebShipEditor : ModuleRules
{
	public WebShipEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "Slate", "SlateCore" });
		// RHI: GMaxRHIFeatureLevel, the feature level the glTF exporter reads the lightmap interaction with;
		// UMG + EditorStyle: WebShipEditorStyle (the editor's FAppStyle handed to Widget Blueprints). Slate/SlateCore are
		// public because its header exposes FSlateBrush / FButtonStyle ... to every includer. InputCore: EKeys for the
		// synthetic mouse events of WebShipUiTestLibrary.
		PrivateDependencyModuleNames.AddRange(new string[] { "RHI", "UnrealEd", "UMG", "EditorStyle", "InputCore" });
	}
}
