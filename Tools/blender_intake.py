"""Blender scene (.usd / .usdc / .usda / .usdz exported from Blender; a .blend in step 2) -> WebShip project with the
scene imported, flattened, given lightmap UVs and saved. The Blender sibling of tm_intake.py (Docs/PLAN_BLENDER.md B1).
Run with the engine Python:

    python blender_intake.py <scene.usdc> [--name Name] [--project <folder or .uproject>] [--projects <dir>]
                             [--map /Game/Maps/Name] [--content /Game/Blender/Name] [--profile interior] [--replace]

What happens:
  1. A .blend is exported to USD first (export_from_blender: the WebShip Export add-on, step 2; not here yet).
  2. --project: that project (it must be closed: one Unreal per project). Else <projects>\\<Name>, created from the
     WebXR (WebShip) template like tm_intake (USDImporter enabled in its .uproject).
  3. Headless editor (Tools/editor/usd_import.py): the stage into a NEW map (default /Game/Maps/<Name>, assets under
     /Game/Blender/<Name>), every mesh component flattened into a StaticMeshActor (USD hierarchy = Outliner folders),
     lightmap UVs on every static mesh, saved; reports\\import.md.
  4. A second fresh headless editor loads the map FROM DISK and counts it (the importer's actors were once not written:
     spike SB1); the counts must match what the import saved.
  5. intake.json: source, host "Blender", map, content, profile (default interior), steps.import.
Last line: WEBSHIP_USD_INTAKE PASS|FAIL. Next: tm-step.ps1 -Project <folder> -Step all -From lighting.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

WEBSHIP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEBSHIP / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(WEBSHIP / "Tools"))

import tm_intake  # noqa: E402 - ensure_project, set_engine, the engine paths
from webship import machine, usd_intake  # noqa: E402

TAG = "WEBSHIP_USD_INTAKE"
USD_SUFFIXES = (".usd", ".usda", ".usdc", ".usdz")
say = tm_intake.say


def export_from_blender(blend: str | Path) -> Path:
    """The .blend route (step 2, Docs/PLAN_BLENDER.md B2): Blender headless (-b -Y) with the WebShip Export add-on
    writes <export folder>/<name>.usdc, its textures and webship_blender.json; returns the .usdc."""
    raise NotImplementedError("a .blend needs the WebShip Export add-on (Docs/PLAN_BLENDER.md step 2): export the scene "
                              "to USD from Blender and give the .usdc")


def ensure_usd_plugin(uproject: Path) -> bool:
    """USDImporter enabled in the .uproject (the WebXR template does not enable it yet: plan B4). True if changed."""
    data = json.loads(uproject.read_text(encoding="utf-8-sig"))
    plugins = data.setdefault("Plugins", [])
    for p in plugins:
        if p.get("Name") == "USDImporter":
            if p.get("Enabled"):
                return False
            p["Enabled"] = True
            break
    else:
        plugins.append({"Name": "USDImporter", "Enabled": True})
    uproject.write_text(json.dumps(data, indent="\t") + "\n", encoding="utf-8")
    return True


def editor_running_on(uproject: Path) -> list[int]:
    """Process ids of Unreal editors whose command line names this project (never two editors on one project)."""
    ps = ("Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | "
          "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    want = str(uproject.resolve()).lower()
    pids = []
    for line in out.splitlines():
        pid, _, cmd = line.partition("\t")
        if want in cmd.lower().replace("/", "\\") and pid.strip().isdigit():
            pids.append(int(pid))
    return pids


def _editor(uproject: Path, env: dict, what: str) -> list[str]:
    """One headless editor run of Tools/editor/usd_import.py; the log lines of this run (the log is per project and
    rewritten by the next run, so it is read right away)."""
    script = (WEBSHIP / "Tools" / "editor" / "usd_import.py").as_posix()
    cmd = [str(tm_intake.EDITOR_CMD), str(uproject), "-run=pythonscript", f"-script={script}",
           "-AllowCommandletRendering", "-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab"]
    t0 = time.time()
    say(f"{what} (headless editor, no window) ...")
    subprocess.run(cmd, env=dict(os.environ, **env), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = uproject.parent / "Saved" / "Logs" / f"{uproject.stem}.log"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []
    say(f"  {time.time() - t0:.0f} s")
    return lines


def _result(lines: list[str], tag: str, log_hint: str) -> dict:
    data, ok, fail = None, False, None
    for l in lines:
        if f"{tag} {{" in l:
            data = json.loads(l.split(f"{tag} ", 1)[1])
        elif f"{tag} PASS" in l:
            ok = True
        elif f"{tag} FAIL" in l:
            fail = l.split(f"{tag} FAIL", 1)[1].strip()
        elif "No module named 'webship.usd_intake'" in l or "cannot import name 'usd_intake'" in l:
            fail = ("the engine's WebShip plugin has no usd_intake.py: update the installed plugin "
                    "(Plugins/WebShip/Content/Python/webship)")
    if not ok:
        raise RuntimeError(f"{tag}: " + (fail or f"no result in the log ({log_hint})")[:3000])
    return data or {}


def remove_previous(uproject: Path, map_path: str, content: str) -> list[str]:
    """--replace: the earlier import's map, built data and content folder deleted ON DISK (the editor is closed,
    checked by the caller; see usd_intake.import_usd for why not from inside the editor). Returns what was deleted."""
    import shutil
    gone = []
    for p in usd_intake.replace_files(str(uproject.parent), map_path, content):
        if os.path.isdir(p):
            shutil.rmtree(p)
            gone.append(p)
        elif os.path.isfile(p):
            os.remove(p)
            gone.append(p)
    return gone


def run_import(uproject: Path, usd: Path, map_path: str, content: str) -> dict:
    env = {"WEBSHIP_USD": str(usd), "WEBSHIP_USD_MAP": map_path, "WEBSHIP_USD_CONTENT": content,
           "WEBSHIP_USD_MODE": "import"}
    lines = _editor(uproject, env, f"Importing {usd.name} into {map_path}")
    return _result(lines, "WEBSHIP_USD_IMPORT", f"{uproject.parent / 'Saved' / 'Logs'}")


def run_prove(uproject: Path, map_path: str, expected: dict) -> dict:
    env = {"WEBSHIP_USD_MAP": map_path, "WEBSHIP_USD_MODE": "prove", "WEBSHIP_USD_EXPECT": json.dumps(expected)}
    lines = _editor(uproject, env, f"Reloading {map_path} from disk (proof)")
    return _result(lines, "WEBSHIP_USD_PROVE", f"{uproject.parent / 'Saved' / 'Logs'}")


def resolve_project(p: str) -> Path:
    path = Path(p)
    if path.suffix.lower() == ".uproject":
        return path
    found = sorted(path.glob("*.uproject"))
    if not found:
        raise FileNotFoundError(f"no .uproject in {path}")
    return found[0]


def sidecar_counts(result: dict) -> dict:
    """steps.import: what the sidecar brought (lights converted, roles tagged, sounds), None-free: zeros when there was
    no sidecar."""
    li, ro, so = result.get("lights") or {}, result.get("roles") or {}, result.get("sounds") or {}
    return {"sidecar": result.get("sidecar"),
            "lights": li.get("converted", 0), "light_units": li.get("units"),
            "light_per_watt": (li.get("scale") or {}).get("per_watt"), "lights_dropped": li.get("dropped") or [],
            "lights_unmatched": len(li.get("actors_without_row") or []) + len(li.get("rows_without_actor") or []),
            "roles": sum(v for k, v in (ro.get("by_role") or {}).items()), "roles_by_kind": ro.get("by_role") or {},
            "roles_no_consumer": ro.get("no_consumer") or [], "hidden_deleted": ro.get("destroyed", 0),
            "sounds": so.get("speakers", 0), "sounds_missing": len(so.get("missing") or [])}


def write_intake(uproject: Path, source: Path, usd: Path, result: dict, proof: dict, profile: str | None,
                 blend: Path | None) -> Path:
    """intake.json: what the import made (the steps after it read "map"); an existing profile is kept unless one is
    asked for (default interior when there is none)."""
    f = uproject.parent / "WebShip" / "intake.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {}
    now = time.strftime("%Y-%m-%d %H:%M")
    data.update({"source": str(source), "host": "Blender", "name": Path(result["map"]).name, "map": result["map"],
                 "content": result["content"], "imported": now})
    if blend:
        data["source_blend"] = str(blend)
        data["source_usd"] = str(usd)
    data["profile"] = profile or data.get("profile") or "interior"
    c, lm = proof.get("counts", {}), result.get("lightmap", {})
    data.setdefault("steps", {})["import"] = {
        "done": now, "report": result.get("report"), "importer": "usd", "seconds": result.get("seconds"),
        "static_mesh_actors": c.get("static_mesh_actors"), "meshes": c.get("meshes"),
        "lightmap_ready": c.get("lightmap_ready"), "lightmap_from_uv0": lm.get("from_uv0"),
        "lightmap_from_geometry": lm.get("from_geometry"), "lightmap_left_to_audit": lm.get("left_to_audit"),
        "skeletal": len(result.get("flatten", {}).get("skeletal", [])), "map_bytes": proof.get("bytes"),
        **sidecar_counts(result)}
    f.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="the scene: .usd/.usdc/.usda/.usdz exported from Blender (a .blend: step 2)")
    ap.add_argument("--name", help="project / map name (default: from the file name)")
    ap.add_argument("--project", help="import into this existing project (folder or .uproject) instead of creating one")
    mach = machine.load()
    ap.add_argument("--projects", default=mach["projects_root"], help="where a new project is created")
    ap.add_argument("--map", help="the new map (default /Game/Maps/<Name>)")
    ap.add_argument("--content", help="the imported assets' folder (default /Game/Blender/<Name>)")
    ap.add_argument("--profile", help="intake profile (default: the project's, else interior)")
    ap.add_argument("--replace", action="store_true", help="delete an existing map and content folder of that name first")
    ap.add_argument("--engine", help="the Engine folder (default: machine.json engine_dir)")
    ap.add_argument("--cpp", action="store_true", help="a C++ project instead of the WebXR template")
    ap.add_argument("--no-open", action="store_true", help="don't open the import report at the end (batch runs)")
    args = ap.parse_args(argv)
    if args.engine:
        tm_intake.set_engine(args.engine)

    source = Path(args.source).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    blend = None
    if source.suffix.lower() == ".blend":
        blend, usd = source, export_from_blender(source)
    elif source.suffix.lower() in USD_SUFFIXES:
        usd = source
    else:
        raise ValueError(f"{source.name}: give a .blend or a USD file ({', '.join(USD_SUFFIXES)})")
    name = args.name or usd_intake.name_for(str(blend or usd))
    default_map, default_content = usd_intake.default_paths(name)
    map_path, content = args.map or default_map, args.content or default_content

    if args.project:
        uproject = resolve_project(args.project)
    else:
        uproject = tm_intake.ensure_project(Path(args.projects), name[:20], name, cpp=args.cpp)
    if ensure_usd_plugin(uproject):
        say(f"USDImporter enabled in {uproject.name}")
    busy = editor_running_on(uproject)
    if busy:
        raise RuntimeError(f"an Unreal editor has {uproject.name} open (pid {busy}): close it first "
                           "(one Unreal per project)")
    say(f"Blender scene: {usd} -> {uproject} {map_path}")
    if args.replace:
        for p in remove_previous(uproject, map_path, content):
            say(f"  replaced: deleted {p}")
    result = run_import(uproject, usd, map_path, content)
    fl, lm = result["flatten"], result["lightmap"]
    if result.get("lights"):
        li = result["lights"]
        say(f"  lights: {li['converted']} converted ({li['units']}), unmatched actors {li['actors_without_row']}, "
            f"rows {li['rows_without_actor']}, dome removed {li['removed']['dome']}, sun removed {li['removed']['sun']}")
    say(f"  {result['import']['imported']} imported actors -> {fl['static_mesh_actors']} StaticMeshActors; "
        f"lightmap UVs: {lm['from_uv0']} from UV0, {lm['from_geometry']} from geometry, {lm['already']} already, "
        f"{lm['left_to_audit']} left to the audit; skeletal left: {len(fl['skeletal'])}")
    proof = run_prove(uproject, map_path, {k: result["counts"][k] for k in ("static_mesh_actors", "lightmap_ready")})
    c = proof["counts"]
    intake_file = write_intake(uproject, blend or usd, usd, result, proof, args.profile, blend)
    say(f"intake: {intake_file}")
    say(f"Next: {WEBSHIP / 'Tools' / 'tm-step.ps1'} -Project {uproject.parent} -Step all -From lighting")
    if not args.no_open and result.get("report"):
        try:
            os.startfile(result["report"])  # noqa: S606
        except OSError:
            pass
    sc = sidecar_counts(result)
    say(f"{TAG} PASS {map_path}: {c['static_mesh_actors']} StaticMeshActors, {c['meshes']} meshes, "
        f"{c['lightmap_ready']} with lightmap UVs ({usd_intake.share(c['lightmap_ready'], c['meshes']):.0%}), "
        f"{c['skeletal']} skeletal, {proof['bytes'] // 1024} KB on disk; sidecar: {sc['lights']} lights "
        f"({sc['light_units']}), {sc['roles']} roles, {sc['sounds']} sounds")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001 - shown in the console window
        say(f"{TAG} FAIL {type(e).__name__}: {e}")
        sys.exit(1)
