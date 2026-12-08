// Editor target (made by WebShip).
using UnrealBuildTool;
using System.Collections.Generic;

public class __NAME__EditorTarget : TargetRules
{
	public __NAME__EditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.V8;
		ExtraModuleNames.AddRange( new string[] { "__NAME__" } );
	}
}
