// Editor target.
using UnrealBuildTool;
using System.Collections.Generic;

public class WebShipHostEditorTarget : TargetRules
{
	public WebShipHostEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		ExtraModuleNames.AddRange( new string[] { "WebShipHost" } );
	}
}
