// WebShip's one C++ module: editor-only (Type "Editor" in WebShip.uplugin, so UBT compiles it into editor targets
// only and a game / Wasm / Android build never sees it). It exists so Python can read what UE's glTF exporter
// doesn't write; see WebShipLightmapLibrary.h.
using UnrealBuildTool;

public class WebShipEditor : ModuleRules
{
	public WebShipEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine" });
		// RHI: GMaxRHIFeatureLevel, the feature level the glTF exporter reads the lightmap interaction with
		PrivateDependencyModuleNames.AddRange(new string[] { "RHI", "UnrealEd" });
	}
}
