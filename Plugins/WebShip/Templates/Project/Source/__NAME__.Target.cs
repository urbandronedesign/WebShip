// Game target (made by WebShip). A C++ module is required: the UE 5.9 web (Wasm) preview rejects content-only projects.
using UnrealBuildTool;
using System.Collections.Generic;

public class __NAME__Target : TargetRules
{
	public __NAME__Target(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		ExtraModuleNames.AddRange( new string[] { "__NAME__" } );
	}
}
