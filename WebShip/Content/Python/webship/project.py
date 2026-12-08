"""Reads and edits a project's .uproject file. Plain Python: runs in the editor and from the command line.

CLI (engine Python):
    python project.py ensure-plugin <project> <PluginName> [--target-allow Editor] [--platform-allow Win64 Android]
    python project.py remove-plugin <project> <PluginName>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def find_uproject(project: str | Path) -> Path:
    """Return the .uproject path for a project directory or a .uproject file."""
    p = Path(project)
    if p.suffix.lower() == ".uproject":
        if not p.is_file():
            raise FileNotFoundError(f"{p} not found")
        return p
    found = sorted(p.glob("*.uproject"))
    if len(found) != 1:
        raise FileNotFoundError(f"expected exactly one .uproject in {p}, found {len(found)}")
    return found[0]


def load_uproject(project: str | Path) -> dict:
    with open(find_uproject(project), encoding="utf-8-sig") as f:
        return json.load(f)


def save_uproject(project: str | Path, data: dict) -> Path:
    """Write the .uproject back in the editor's style (tab indent, trailing newline)."""
    path = find_uproject(project)
    text = json.dumps(data, indent="\t", ensure_ascii=False) + "\n"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)
    return path


def get_plugin_entry(data: dict, name: str) -> dict | None:
    for entry in data.get("Plugins", []):
        if entry.get("Name") == name:
            return entry
    return None


def ensure_plugin_entry(project: str | Path, name: str, enabled: bool = True,
                        target_allow_list: list[str] | None = None,
                        platform_allow_list: list[str] | None = None) -> bool:
    """Add or update a plugin entry in the .uproject. Returns True if the file changed.

    Allow lists are only written when given; an existing entry keeps any keys it already has.
    """
    data = load_uproject(project)
    entry = get_plugin_entry(data, name)
    before = json.dumps(entry, sort_keys=True)
    if entry is None:
        entry = {"Name": name}
        data.setdefault("Plugins", []).append(entry)
    entry["Enabled"] = enabled
    if target_allow_list is not None:
        entry["TargetAllowList"] = list(target_allow_list)
    if platform_allow_list is not None:
        entry["PlatformAllowList"] = list(platform_allow_list)
    if json.dumps(entry, sort_keys=True) == before:
        return False
    save_uproject(project, data)
    return True


def remove_plugin_entry(project: str | Path, name: str) -> bool:
    """Remove a plugin entry from the .uproject. Returns True if the file changed."""
    data = load_uproject(project)
    plugins = data.get("Plugins", [])
    kept = [e for e in plugins if e.get("Name") != name]
    if len(kept) == len(plugins):
        return False
    data["Plugins"] = kept
    save_uproject(project, data)
    return True


def has_code_module(project: str | Path) -> bool:
    """True if the .uproject declares a module and its Source folder exists (needed for Wasm and Android)."""
    path = find_uproject(project)
    data = load_uproject(path)
    modules = data.get("Modules") or []
    return bool(modules) and all((path.parent / "Source" / m["Name"]).is_dir() for m in modules)


# XR plugins must never be enabled for the web build. The editor itself can add one: on 2026-11-12 it added
# "OpenXREyeTracker" (no platform list) to Vol3 when the VR template content was loaded, which linked OpenXR into the
# Wasm game (+1.1 MB of code).
XR_PREFIXES = ("OpenXR", "OculusXR", "OculusVR", "MetaXR", "SteamVR", "PICOXR")
XR_NAMES = {"XRBase", "WebShipXR"}
XR_PLATFORMS = ["Win64", "Android"]


def is_xr_plugin(name: str) -> bool:
    return name in XR_NAMES or name.startswith(XR_PREFIXES)


def unrestricted_xr_plugins(data: dict) -> list[str]:
    """Enabled XR plugin entries that the web (Wasm) build would also get (no PlatformAllowList, or one with Wasm)."""
    out = []
    for p in data.get("Plugins") or []:
        if p.get("Enabled") and is_xr_plugin(p.get("Name", "")):
            allow = p.get("PlatformAllowList")
            if allow is None or "Wasm" in allow:
                out.append(p["Name"])
    return out


def restrict_xr_plugins(project: str | Path) -> list[str]:
    """Limit every enabled XR plugin entry to Win64 + Android. Returns the names changed."""
    data = load_uproject(project)
    names = unrestricted_xr_plugins(data)
    for name in names:
        ensure_plugin_entry(project, name, True, platform_allow_list=XR_PLATFORMS)
    return names


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rx = sub.add_parser("restrict-xr", help="limit every enabled XR plugin to Win64 + Android (keeps them out of the web build)")
    rx.add_argument("project")
    ens = sub.add_parser("ensure-plugin")
    ens.add_argument("project")
    ens.add_argument("name")
    ens.add_argument("--target-allow", nargs="+")
    ens.add_argument("--platform-allow", nargs="+")
    rem = sub.add_parser("remove-plugin")
    rem.add_argument("project")
    rem.add_argument("name")
    args = ap.parse_args(argv)

    if args.cmd == "restrict-xr":
        names = restrict_xr_plugins(args.project)
        print(f"{find_uproject(args.project)}: " + (f"limited to Win64+Android: {', '.join(names)}" if names
                                                     else "no XR plugin enabled for the web"))
        return 0
    if args.cmd == "ensure-plugin":
        changed = ensure_plugin_entry(args.project, args.name, True, args.target_allow, args.platform_allow)
    else:
        changed = remove_plugin_entry(args.project, args.name)
    print(f"{find_uproject(args.project)}: {'updated' if changed else 'unchanged'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
