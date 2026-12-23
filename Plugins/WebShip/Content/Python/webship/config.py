"""Profile writers. Plain Python: runs in the editor and from the command line. Close the project's editor first.

Quest profile (M1): XR plugins limited to Win64 + Android, Android-only ini files (VR game mode, Quest packaging,
standalone-VR rendering) and the VR template content (XRFramework + XRMannequins). Nothing here reaches the web build.

CLI (engine Python):
    python config.py quest <project> [--package-name com.x.y] [--app-name "Name"] [--engine <Engine dir>]
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webship import project as _project  # noqa: E402
from webship.doctor import DEFAULT_ENGINE_DIR  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[3]
TEMPLATES_DIR = PLUGIN_DIR / "Templates"
XR_PLUGIN_NAME = "WebShipXR"                      # runtime VR logic (C++), shared through a junction like WebShip
MANAGED_MARKER = "webship-managed"

# Plugins the Quest build needs; PlatformAllowList keeps them out of the web (Wasm) build.
XR_PLUGINS = ("OpenXR", "OpenXRHandTracking", "WebShipXR")
XR_PLATFORMS = ["Win64", "Android"]

# Game mode Blueprint created by webship/vr.py (a WebShipXRGameMode subclass holding the pawn, variants and visuals).
QUEST_GAME_MODE = "/Game/WebShip/VR/BP_WebShipXRGameMode.BP_WebShipXRGameMode_C"
LEGACY_QUEST_GAME_MODE = "/Game/WebShip/BP_WebShipXRGameMode.BP_WebShipXRGameMode_C"   # projects set up before (Vol3)


def quest_game_mode(project_dir: Path) -> str:
    legacy = Path(project_dir) / "Content" / "WebShip" / "BP_WebShipXRGameMode.uasset"
    return LEGACY_QUEST_GAME_MODE if legacy.exists() else QUEST_GAME_MODE

# Shared packs of TP_VirtualRealityBP. BP_XRPawn only references these two (checked against the 5.9 packs).
XR_CONTENT_PACKS = ("XRFramework", "XRMannequins")


# Written into Config/DefaultEngine.ini: the cooker reads this section from the editor's engine config, not from
# Config/Android (bBuildForES31 there would be ignored and GL shaders cooked). Only Android reads the section.
ANDROID_RUNTIME_SECTION = "/Script/AndroidRuntimeSettings.AndroidRuntimeSettings"
QUEST_ANDROID_RUNTIME = {
    "PackageName": "{package_name}",
    "ApplicationDisplayName": "{app_name}",
    "StoreVersion": "1",
    "VersionDisplayName": "1.0",
    "MinSDKVersion": "32",
    "bPackageForMetaQuest": "True",       # arm64 + Vulkan, VR manifest entries, no splash (UEDeployAndroid.cs)
    "bPackageForOpenXRImmersive": "True",
    "bBuildForArm64": "True",
    "bBuildForX8664": "False",
    "bSupportsVulkan": "True",
    "bBuildForES31": "False",             # no OpenGL ES shaders: Quest runs Vulkan
    "bFullScreen": "True",
    "bPackageDataInsideApk": "True",      # one self-contained APK: 'adb install' is enough, no OBB
}


def set_ini_keys(path: Path, section: str, keys: dict[str, str]) -> bool:
    """Set plain 'Key=Value' lines in one section of an ini, keeping everything else as is. Returns True if changed."""
    raw = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    header = f"[{section}]"
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == header)
    except StopIteration:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(header)
        start = len(lines) - 1
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    remaining = dict(keys)
    for i in range(start + 1, end):
        key = lines[i].split("=", 1)[0].strip()
        if "=" in lines[i] and key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = [f"{k}={v}" for k, v in remaining.items()]
    text = newline.join(lines) + newline
    if text == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return True


def set_ini_section(path: Path, section: str, body: list[str]) -> bool:
    """Replace one section's whole body (array keys like +TextureLODGroups allowed), keep the rest of the file."""
    raw = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    header = f"[{section}]"
    start = next((i for i, l in enumerate(lines) if l.strip() == header), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [header] + body
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        lines[start + 1:end] = body
    text = newline.join(lines) + newline
    if text == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return True


def quest_texture_caps() -> list[str]:
    """[Android DeviceProfile] body from Templates/Android/AndroidTextureCaps.ini (comments kept)."""
    text = (TEMPLATES_DIR / "Android" / "AndroidTextureCaps.ini").read_text(encoding="utf-8-sig")
    return [l for l in text.splitlines() if l.strip()]


def default_package_name(project_name: str) -> str:
    return "com.webship." + (re.sub(r"[^a-z0-9]", "", project_name.lower()) or "app")


def cap_texture_groups(lines_text: str, cap: int | None) -> str:
    """Lower every +TextureLODGroups MaxLODSize above `cap` to `cap` (None or >= 2048: unchanged)."""
    if not cap:
        return lines_text
    return re.sub(r"(\+TextureLODGroups=\(.*?MaxLODSize=)(\d+)",
                  lambda m: m.group(1) + str(min(int(m.group(2)), int(cap))), lines_text)


def apply_plan_device_settings(project: str | Path, quest_texture_cap: int | None = None,
                               web_texture_cap: int | None = None, quest_veg_cull_m: float | None = None) -> list[str]:
    """Per-project values of the AutoPrep plan (planner.py) in the device profiles, from the templates each time (so a
    plan can also raise a cap back): Quest texture cap + vegetation cull distance in DefaultDeviceProfiles.ini
    [Android DeviceProfile]; web texture cap in Config/Wasm/WasmDeviceProfiles.ini."""
    project_dir = _project.find_uproject(project).parent
    changes = []
    body = "\n".join(quest_texture_caps())
    body = cap_texture_groups(body, quest_texture_cap)
    if quest_veg_cull_m:
        body = re.sub(r"foliage\.MaxEndCullDistance=\d+", f"foliage.MaxEndCullDistance={int(quest_veg_cull_m * 100)}", body)
    if set_ini_section(project_dir / "Config" / "DefaultDeviceProfiles.ini", "Android DeviceProfile", body.splitlines()):
        changes.append(f"Quest device profile: texture cap {quest_texture_cap or 2048}, vegetation cull "
                       f"{quest_veg_cull_m or 80} m")
    web = project_dir / "Config" / "Wasm" / "WasmDeviceProfiles.ini"
    if web.exists() and write_managed_ini(web, TEMPLATES_DIR / "Wasm" / "WasmDeviceProfiles.ini", {},
                                          transform=lambda t: cap_texture_groups(t, web_texture_cap)):
        changes.append(f"web device profile: texture cap {web_texture_cap or 2048}")
    return changes


def write_managed_ini(dest: Path, template: Path, values: dict[str, str], transform=None) -> bool:
    """Write a template to dest. Refuses to overwrite a file WebShip didn't write. Returns True if it changed."""
    text = template.read_text(encoding="utf-8").format(**values)
    if transform:
        text = transform(text)
    if dest.exists():
        old = dest.read_text(encoding="utf-8-sig")
        if MANAGED_MARKER not in old:
            raise RuntimeError(f"{dest} exists and wasn't written by WebShip; merge it by hand or move it away")
        if old == text:
            return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return True


def xr_plugin_dir() -> Path:
    """The WebShipXR plugin: beside this one (repo / toolkit), else in the toolkit (WebShip installed in the engine)."""
    beside = PLUGIN_DIR.parent / XR_PLUGIN_NAME
    if beside.is_dir():
        return beside
    from webship import machine
    found = Path(machine.webship_root()) / "Plugins" / XR_PLUGIN_NAME
    if not found.is_dir():
        raise FileNotFoundError(f"{found} not found: reinstall the WebShip toolkit")
    return found


def ensure_plugin_junction(project_dir: Path, source: Path) -> bool:
    """Link <Project>/Plugins/<name> to the shared plugin folder (a junction: no admin rights needed)."""
    link = project_dir / "Plugins" / source.name
    if os.path.lexists(link):
        if Path(os.path.realpath(link)) != source.resolve():
            raise RuntimeError(f"{link} exists and doesn't point at {source}")
        return False
    link.parent.mkdir(parents=True, exist_ok=True)
    import _winapi
    _winapi.CreateJunction(str(source.resolve()), str(link))
    return True


def copy_xr_content(project_dir: Path, engine_dir: Path) -> list[str]:
    """Copy the VR template packs to Content/<Pack> (= /Game/<Pack>), like 'Add Feature Pack'. Skips existing packs."""
    copied = []
    for pack in XR_CONTENT_PACKS:
        src = engine_dir.parent / "Templates" / "TemplateResources" / "Standard" / pack / "Content"
        dst = project_dir / "Content" / pack
        if dst.exists():
            continue
        if not src.is_dir():
            raise FileNotFoundError(f"VR template pack not found: {src}")
        shutil.copytree(src, dst)
        copied.append(pack)
    return copied


def apply_quest_profile(project: str | Path, package_name: str | None = None, app_name: str | None = None,
                        engine_dir: str | Path | None = None) -> dict:
    """Make the project build as a standalone Meta Quest APK without touching the web build. Idempotent."""
    uproject = _project.find_uproject(project)
    project_dir = uproject.parent
    engine = Path(engine_dir) if engine_dir else DEFAULT_ENGINE_DIR
    values = {"package_name": package_name or default_package_name(uproject.stem),
              "app_name": app_name or uproject.stem,
              "game_mode": quest_game_mode(project_dir)}
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+", values["package_name"]):
        raise ValueError(f"invalid Android package name: {values['package_name']}")

    changes = []
    if ensure_plugin_junction(project_dir, xr_plugin_dir()):
        changes.append(f"Plugins/{XR_PLUGIN_NAME} (junction)")
    for name in XR_PLUGINS:
        if _project.ensure_plugin_entry(uproject, name, True, platform_allow_list=XR_PLATFORMS):
            changes.append(f".uproject: {name} (Win64, Android)")
    for name in _project.restrict_xr_plugins(uproject):   # XR plugins added by hand or by the editor
        changes.append(f".uproject: {name} limited to Win64, Android")
    data = _project.load_uproject(uproject)
    platforms = data.get("TargetPlatforms")
    if platforms is not None and "Android" not in platforms:
        data["TargetPlatforms"] = platforms + ["Android"]
        _project.save_uproject(uproject, data)
        changes.append(".uproject: TargetPlatforms + Android")

    runtime = {k: v.format(**values) for k, v in QUEST_ANDROID_RUNTIME.items()}
    if set_ini_keys(project_dir / "Config" / "DefaultEngine.ini", ANDROID_RUNTIME_SECTION, runtime):
        changes.append("Config/DefaultEngine.ini: [AndroidRuntimeSettings] (Quest packaging)")

    for ini in ("AndroidEngine.ini", "AndroidGame.ini"):
        if write_managed_ini(project_dir / "Config" / "Android" / ini, TEMPLATES_DIR / "Android" / ini, values):
            changes.append(f"Config/Android/{ini}")

    # Texture caps: the Android device profile is built from the editor platform's DeviceProfiles hierarchy
    # (DeviceProfileManager::LoadProfiles), so Config/Android/AndroidDeviceProfiles.ini is never read for it.
    if set_ini_section(project_dir / "Config" / "DefaultDeviceProfiles.ini", "Android DeviceProfile", quest_texture_caps()):
        changes.append("Config/DefaultDeviceProfiles.ini: [Android DeviceProfile] texture caps")
    stale = project_dir / "Config" / "Android" / "AndroidDeviceProfiles.ini"
    if stale.exists() and MANAGED_MARKER in stale.read_text(encoding="utf-8-sig"):
        stale.unlink()
        changes.append("removed Config/Android/AndroidDeviceProfiles.ini (had no effect)")

    changes += [f"Content/{p} (VR template)" for p in copy_xr_content(project_dir, engine)]
    return {"project": str(uproject), "package_name": values["package_name"], "changes": changes}


def _main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="WebShip profile writers")
    sub = ap.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("quest")
    q.add_argument("project")
    q.add_argument("--package-name")
    q.add_argument("--app-name")
    q.add_argument("--engine")
    args = ap.parse_args(argv)
    result = apply_quest_profile(args.project, args.package_name, args.app_name, args.engine)
    print(f"{result['project']} ({result['package_name']})")
    print("\n".join(f"  changed: {c}" for c in result["changes"]) or "  unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())


WEB_GAME_MODE = "/Game/FirstPerson/Blueprints/BP_FirstPersonGameMode.BP_FirstPersonGameMode_C"
# (source under <Engine>/../Templates, destination under Content/): the first-person template and its shared packs
WEB_WALK_CONTENT = (("TP_FirstPersonBP/Content/FirstPerson", "FirstPerson"),
                    ("TemplateResources/High/Characters/Content", "Characters"),
                    ("TemplateResources/High/Input/Content", "Input"))


def copy_web_walk_content(project_dir: Path, engine_dir: Path) -> list[str]:
    """Walking for the web build: the engine's first-person template (WASD + mouse, gravity, collision, touch
    joysticks). Without it the web build used the engine's default free camera (Desert 2026-11-12: "I can't move")."""
    copied = []
    for src_rel, dst_name in WEB_WALK_CONTENT:
        src = engine_dir.parent / "Templates" / Path(src_rel)
        dst = project_dir / "Content" / dst_name
        if dst.exists():
            continue
        if not src.is_dir():
            raise FileNotFoundError(f"first-person template content not found: {src}")
        shutil.copytree(src, dst)
        copied.append(dst_name)
    return copied


def apply_web_profile(project: str | Path, engine_dir: str | Path | None = None) -> dict:
    """Web (Wasm) settings for a project WebShip made: Config/Wasm/WasmDeviceProfiles.ini (texture caps 2048, the web
    quality profile) and Config/Wasm/WasmEngine.ini (desktop tier at Epic, CSM instead of VSM, no fog reprojection, no
    motion blur), from Templates/Wasm (same as ArchvizInteriorvol3). Refuses to overwrite files WebShip didn't write.
    Without the caps, Desert's first web build shipped its 4K textures (390 MB download)."""
    uproject = _project.find_uproject(project)
    project_dir = uproject.parent
    engine = Path(engine_dir) if engine_dir else DEFAULT_ENGINE_DIR
    changes = []
    for name in ("WasmDeviceProfiles.ini", "WasmEngine.ini"):
        if write_managed_ini(project_dir / "Config" / "Wasm" / name, TEMPLATES_DIR / "Wasm" / name, {}):
            changes.append(f"Config/Wasm/{name}")
    # Web renderer tiers: the desktop tier (SP_WEBGPU_SM5) on capable GPUs, the mobile tier as fallback. Without
    # bTargetDesktopTier the build has the mobile tier only (Desert's first web build: mobile renderer on an RTX).
    default_engine = project_dir / "Config" / "DefaultEngine.ini"
    if set_ini_keys(default_engine, "/Script/WasmTargetPlatform.WasmTargetSettings",
                    {"bTargetDesktopTier": "True", "MaxDevicePixelRatio": "2.0", "PageTitle": uproject.stem}):
        changes.append("DefaultEngine.ini: web desktop tier on, device pixel ratio 2, page title")
    for pack in copy_web_walk_content(project_dir, engine):
        changes.append(f"Content/{pack} (first-person template)")
    if set_ini_keys(default_engine, "/Script/EngineSettings.GameMapsSettings", {"GlobalDefaultGameMode": WEB_GAME_MODE}):
        changes.append("DefaultEngine.ini: GlobalDefaultGameMode = first-person (Quest overrides it in Config/Android)")
    return {"project": str(project_dir), "changes": changes}
