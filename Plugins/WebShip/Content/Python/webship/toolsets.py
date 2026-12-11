"""MCP toolsets. Thin wrappers over the plain-Python functions in webship/*.py: the toolset API is experimental."""

import json

import unreal

import toolset_registry
from toolset_registry.registration import Registration

from webship import config as _config
from webship import doctor as _doctor


@unreal.uclass()
class WebShipTools(unreal.ToolsetDefinition):
    """WebShip: ship this project as a web build (Wasm/WebGPU) and a Meta Quest 3 VR APK."""

    @toolset_registry.tool_call(mode=unreal.ToolAccessMode.READ)
    @staticmethod
    def doctor(check_device: bool = True) -> str:
        """Checks the Android/Quest toolchain, the web toolchain (EMSDK) and the open project.

        Args:
            check_device: Also run 'adb devices' to look for a connected Quest.

        Returns:
            JSON: {"ok": bool, "engine": str, "android": [...], "web": [...], "project": [...]}, where each check
            is {"name", "status": "ok" | "warn" | "fail", "detail"}. "fail" blocks a build; "warn" doesn't.
        """
        return json.dumps(_doctor.doctor(check_device=check_device), indent=1)

    @toolset_registry.tool_call(mode=unreal.ToolAccessMode.READ)
    @staticmethod
    def bake_audit(deep: bool = True) -> str:
        """Audits the open map against the light-bake rules (what stays out of the bake, broken lightmap UVs, budgets).
        Changes nothing; writes WebShip/reports/bake_audit.md.

        Args:
            deep: Also read every mesh's lightmap UVs (slower; off = a quick pass without the UV rules).

        Returns:
            JSON: {"summary", "by_severity": {"fail", "warn", "info"}, "fails": [labels to fix in the source], "report"}.
        """
        from webship import bake_audit as _ba
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        r = _ba.audit(world, deep=deep)
        return json.dumps({"summary": r["summary"], "by_severity": r["by_severity"],
                           "fails": [str(x["label"] or x["mesh_name"]) for x in r["fails"]], "report": r["report"]})

    @toolset_registry.tool_call(mode=unreal.ToolAccessMode.EXECUTE)
    @staticmethod
    def bake_report() -> str:
        """Reads the newest bake in the editor logs and writes WebShip/reports/bake_report.md (and intake.json
        "bake_last"): result, Lightmass time, lightmap atlases, meshes whose lightmap UVs overlap.

        Returns:
            JSON: {"result", "lightmass_seconds", "atlases", "uv_meshes", "report"}; an error text when no log holds a bake.
        """
        from webship import bake_log as _bl
        project_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
        p = _bl.report(project_dir)
        return json.dumps({"result": p["result"], "lightmass_seconds": p["lightmass_seconds"],
                           "atlases": len(p["atlases"]), "uv_meshes": len({w["mesh"] for w in p["uv_warnings"]}),
                           "report": p["report"]})

    @toolset_registry.tool_call(mode=unreal.ToolAccessMode.EXECUTE)
    @staticmethod
    def apply_quest_profile(package_name: str = "", app_name: str = "") -> str:
        """Sets up the open project for a standalone Meta Quest APK without touching the web build.

        Adds OpenXR + OpenXRHandTracking (Win64, Android only) to the .uproject, writes Config/Android/AndroidEngine.ini
        and AndroidGame.ini (VR game mode, Quest packaging, mobile-VR rendering) and copies the VR template content to
        /Game/XRFramework and /Game/XRMannequins. Idempotent. The editor must be restarted for the plugin changes.

        Args:
            package_name: Android package name, e.g. com.studio.project. Empty: com.webship.<project>.
            app_name: Name shown in the Quest library. Empty: the project name.

        Returns:
            JSON: {"project", "package_name", "changes": [...]}.
        """
        project_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
        engine_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir())
        return json.dumps(_config.apply_quest_profile(project_dir, package_name or None, app_name or None, engine_dir))


_registration = Registration([WebShipTools])


def register() -> bool:
    return _registration.register()
