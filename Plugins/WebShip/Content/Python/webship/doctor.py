"""Toolchain and project checks for WebShip. Plain Python: runs in the editor and from the command line.

CLI (engine Python):
    python doctor.py [--project <dir|.uproject>] [--engine <Engine dir>] [--no-device] [--json]
    python doctor.py --machine [--engine <Engine dir>] [--data-root <dir>] [--json]
        the machine report (webship.machine_report): this PC's versions and paths -> <data_root>\\machines\\<host>.json/.html
        + the fleet page index.html. Pure Python: no editor needed. Exit 0 = PASS, 1 = FAIL.

Each check is {"name", "status": "ok" | "warn" | "fail", "detail"}. "fail" blocks a build; "warn" doesn't.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make the webship package importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webship import project as _project  # noqa: E402

DEFAULT_ENGINE_DIR = Path(r"C:\Program Files\Epic Games\UE_5.9\Engine")
# UBT uses AGP 8.13 + the Gradle 8.13 wrapper, which runs on JDK 17..23. Measured 2026-11-12: Android Studio's
# bundled JDK 25 fails ("Unsupported class file major version 69"); JDK 21 is the one to use.
KNOWN_GOOD_JDK = (17, 23)

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flash from inside the editor


def _check(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def _run(cmd: list[str], timeout: float = 15.0) -> tuple[int, str]:
    """Run a command and return (exit code, stdout + stderr). Never raises."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)


def _user_env(name: str) -> str | None:
    """The persisted user variable (what SetupAndroid.bat writes) on Windows, else the process variable."""
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            pass
    return os.environ.get(name)


def _env_check(name: str, must_exist: bool = True) -> tuple[dict, Path | None]:
    persisted = _user_env(name)
    if not persisted:
        return _check(name, "fail", "not set (run Engine\\Extras\\Android\\SetupAndroid.bat)"), None
    path = Path(persisted)
    if must_exist and not path.exists():
        return _check(name, "fail", f"{persisted} does not exist"), None
    process = os.environ.get(name)
    if process is not None and Path(process) != path:
        return _check(name, "warn", f"{persisted} (this process still sees {process}: restart it)"), path
    if process is None:
        return _check(name, "warn", f"{persisted} (not visible to this process yet: restart it)"), path
    return _check(name, "ok", persisted), path


def _engine_dir(engine_dir: str | Path | None) -> Path:
    if engine_dir:
        return Path(engine_dir)
    try:
        import unreal  # only inside the editor
        return Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir()))
    except ImportError:
        return DEFAULT_ENGINE_DIR


def android_requirements(engine_dir: Path) -> dict:
    """The exact SDK versions this engine wants (Engine\\Config\\Android\\Android_SDK.json)."""
    with open(engine_dir / "Config" / "Android" / "Android_SDK.json", encoding="utf-8-sig") as f:
        return json.load(f)


def check_android(engine_dir: Path, check_device: bool = True) -> list[dict]:
    checks: list[dict] = []
    # A Launcher engine ships Android build support as an optional component (BaseEngine.ini RequiredFile).
    target = engine_dir / "Binaries" / "Android" / "UnrealGame.target"
    checks.append(_check("engine Android component", "ok", str(target)) if target.is_file() else
                  _check("engine Android component", "fail",
                         "not installed: Epic Games Launcher > UE 5.9 > Options > Target Platforms > Android"))
    try:
        req = android_requirements(engine_dir)
    except OSError as e:
        return checks + [_check("Android_SDK.json", "fail", str(e))]

    c, sdk = _env_check("ANDROID_HOME")
    checks.append(c)
    c, ndkroot = _env_check("NDKROOT")
    if ndkroot is not None and ndkroot.name != req["ndk"]:
        c = _check("NDKROOT", "fail", f"{ndkroot} is not NDK {req['ndk']}")
    checks.append(c)

    if sdk is not None:
        for label, sub in (("NDK", f"ndk/{req['ndk']}"), ("build-tools", f"build-tools/{req['build-tools']}"),
                           ("platform", f"platforms/{req['platforms']}"), ("cmake", f"cmake/{req['cmake']}"),
                           ("cmdline-tools", "cmdline-tools/latest")):
            p = sdk / sub
            checks.append(_check(label, "ok" if p.is_dir() else "fail",
                                 str(p) if p.is_dir() else f"missing {p} (SDK Manager, 'Show Package Details')"))

    c, java_home = _env_check("JAVA_HOME")
    if java_home is not None:
        java = java_home / "bin" / ("java.exe" if os.name == "nt" else "java")
        code, out = _run([str(java), "-version"])
        m = re.search(r'version "(\d+)', out)
        if code != 0 or not m:
            c = _check("JDK", "fail", f"{java} -version failed: {out.strip()[:200]}")
        else:
            major = int(m.group(1))
            if KNOWN_GOOD_JDK[0] <= major <= KNOWN_GOOD_JDK[1]:
                c = _check("JDK", "ok", f"JDK {major} ({java_home})")
            else:
                c = _check("JDK", "fail", f"JDK {major} ({java_home}): Gradle 8.13 (UE 5.9) needs JDK 17-23. "
                                          "Install JDK 21 and point JAVA_HOME at it.")
    checks.append(c)

    adb = (sdk / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")) if sdk else None
    if adb is None or not adb.is_file():
        checks.append(_check("adb", "fail", "platform-tools/adb not found"))
    elif check_device:
        checks.append(check_quest(adb))
    else:
        checks.append(_check("adb", "ok", str(adb)))
    return checks


def check_quest(adb: Path) -> dict:
    """adb devices: ok with one authorized device; warn otherwise (a device isn't needed to build)."""
    code, out = _run([str(adb), "devices", "-l"], timeout=20)
    if code != 0:
        return _check("Quest (adb)", "warn", f"adb devices failed: {out.strip()[:200]}")
    lines = [l for l in out.splitlines()[1:] if l.strip() and not l.startswith("*")]
    ready = [l for l in lines if re.search(r"\sdevice(\s|$)", l)]
    if ready:
        return _check("Quest (adb)", "ok", "; ".join(" ".join(l.split()) for l in ready))
    if any("unauthorized" in l for l in lines):
        return _check("Quest (adb)", "warn", "unauthorized: accept 'Allow USB debugging' in the headset")
    return _check("Quest (adb)", "warn", "no device (plug in the Quest, developer mode on)")


def check_editor_module() -> dict:
    """WebShipEditor (the one C++ module: lightmap coefficient 1 for directional lightmaps in the three.js export).
    Warn only: without it the export still works, with UE's constant directionality."""
    try:
        import unreal
        if hasattr(unreal, "WebShipLightmapLibrary"):
            return _check("WebShipEditor module", "ok", "loaded")
    except ImportError:
        pass
    dll = Path(__file__).resolve().parents[3] / "Binaries" / "Win64" / "UnrealEditor-WebShipEditor.dll"
    if dll.is_file():
        return _check("WebShipEditor module", "ok", f"built ({dll.name})")
    return _check("WebShipEditor module", "warn",
                  "not built: the three.js export keeps constant lightmap directionality. Build the WebShip host "
                  "editor target (Build.bat WebShipHostEditor Win64 Development -Project=<WebShip>\\WebShipHost.uproject)")


def check_web() -> list[dict]:
    c, _ = _env_check("EMSDK")
    return [c, check_editor_module()]


def check_project(project_dir: str | Path) -> list[dict]:
    checks: list[dict] = []
    try:
        uproject = _project.find_uproject(project_dir)
        data = _project.load_uproject(uproject)
    except (OSError, ValueError) as e:
        return [_check("project", "fail", str(e))]
    checks.append(_check("project", "ok", str(uproject)))

    checks.append(_check("C++ module", "ok", ", ".join(m["Name"] for m in data["Modules"]))
                  if _project.has_code_module(uproject)
                  else _check("C++ module", "warn", "none. Only the Quest app and the Unreal web build need one: "
                              "Set up project for Quest adds it"))

    platforms = data.get("TargetPlatforms")  # absent = all platforms
    for plat in ("Android", "Wasm"):
        if platforms is None or plat in platforms:
            checks.append(_check(f"TargetPlatforms {plat}", "ok", "listed" if platforms else "all platforms"))
        else:
            checks.append(_check(f"TargetPlatforms {plat}", "warn", f"not in {platforms}"))

    xr = _project.unrestricted_xr_plugins(data)
    checks.append(_check("XR plugins web-safe", "fail",
                         f"{', '.join(xr)} enabled for every platform: VR code would go into the web build. "
                         "Fix: Set up project for Quest (or: project.py restrict-xr <project>)") if xr
                  else _check("XR plugins web-safe", "ok", "all limited to Win64 + Android"))

    entry = _project.get_plugin_entry(data, "WebShip")
    if entry is None:
        checks.append(_check("WebShip entry", "warn", "no .uproject entry (Tools\\install-into-project.ps1 adds it)"))
    elif entry.get("TargetAllowList") != ["Editor"]:
        checks.append(_check("WebShip entry", "fail",
                             "missing TargetAllowList [\"Editor\"]: ToolsetRegistry would crash a Wasm cook"))
    else:
        checks.append(_check("WebShip entry", "ok", "editor-only"))
    return checks


def doctor(project_dir: str | Path | None = None, engine_dir: str | Path | None = None,
           check_device: bool = True) -> dict:
    """Run every check. Inside the editor, project_dir defaults to the open project."""
    if project_dir is None:
        try:
            import unreal
            project_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
        except ImportError:
            pass
    engine = _engine_dir(engine_dir)
    sections = {"android": check_android(engine, check_device), "web": check_web()}
    if project_dir is not None:
        sections["project"] = check_project(project_dir)
    try:   # three.js / WebXR viewer tools (warn only: optional)
        from webship import three as _three
        sections["web"] += _three.checks(str(project_dir) if project_dir is not None else None)
    except Exception as e:  # noqa: BLE001 - a broken optional check must not break doctor
        sections["web"].append(_check("three.js tools", "warn", f"check failed: {e!r}"))
    ok = all(c["status"] != "fail" for checks in sections.values() for c in checks)
    return {"ok": ok, "engine": str(engine), **sections}


def format_report(result: dict) -> str:
    mark = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    lines = [f"WebShip doctor: {'OK' if result['ok'] else 'FAILED'}  (engine {result['engine']})"]
    for section in ("android", "web", "project"):
        if section in result:
            lines.append(f"[{section}]")
            lines += [f"  {mark[c['status']]} {c['name']}: {c['detail']}" for c in result[section]]
    return "\n".join(lines)


def _main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="WebShip toolchain and project checks")
    ap.add_argument("--project")
    ap.add_argument("--engine")
    ap.add_argument("--no-device", action="store_true", help="skip 'adb devices'")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--machine", action="store_true", help="machine report + fleet page (see machine_report.py)")
    ap.add_argument("--data-root", help="with --machine: where machines\\ goes (default: machine.json data_root)")
    args = ap.parse_args(argv)
    if args.machine:
        from webship import machine_report
        rep, paths = machine_report.run(engine_dir=args.engine, data_root=args.data_root)
        print(json.dumps({**rep, "files": paths}, indent=2) if args.json else
              machine_report.format_text(rep) + "\n" + "\n".join(f"  {k}: {v}" for k, v in paths.items()))
        return 0 if rep["ok"] else 1
    result = doctor(args.project, args.engine, not args.no_device)
    print(json.dumps(result, indent=2) if args.json else format_report(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
