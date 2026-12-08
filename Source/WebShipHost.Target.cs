// Game target. A minimal C++ module, because the UE 5.9 web (Wasm) preview doesn't support content-only projects.
using UnrealBuildTool;
using System.Collections.Generic;

public class WebShipHostTarget : TargetRules
{
	public WebShipHostTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		ExtraModuleNames.AddRange( new string[] { "WebShipHost" } );
	}
}
