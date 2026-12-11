using UnrealBuildTool;

public class WebShipXR : ModuleRules
{
	public WebShipXR(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "InputCore" });
		PrivateDependencyModuleNames.AddRange(new string[] { "HeadMountedDisplay", "NavigationSystem", "UMG", "Slate", "SlateCore" });
	}
}
