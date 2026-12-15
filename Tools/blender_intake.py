"""Blender scene (.usd / .usdc / .usda / .usdz exported from Blender; a .blend in step 2) -> WebShip project with the
scene imported, flattened, given lightmap UVs and saved. The Blender sibling of tm_intake.py (Docs/PLAN_BLENDER.md B1).
Run with the engine Python:

    python blender_intake.py <scene.usdc> [--name Name] [--project <folder or .uproject>] [--projects <dir>]
                             [--map /Game/Maps/Name] [--content /Game/Blender/Name] [--profile interior] [--replace]
    python blender_intake.py <scene.blend> [--out <export folder>] [--blender <blender.exe>] [--scene <name>]
                             [--bake-variants ...] [--no-bake] [--bake-cache <dir>] [--drop-blender-light <light>]
                             [--keep-blender-sun] [--baker cycles|lightmass]   (intake lighting, set before the import)
    python blender_intake.py <scene.blend> --export-only --result <result.json> --out <export folder>   (batch)

What happens:
  1. A .blend is exported to USD first (export_from_blender: Blender headless, -b -Y, with Tools/blender/export_blend.py;
     the WEBSHIP_BLENDER_EXPORT / _BAKE / _LIGHTMAPS lines are echoed; the wsLightmap UVs are sized by the profile's
     density bands, --no-lightmap-uvs leaves them out). Blender: --blender, else machine.json
     blender_exe, else the newest 4.2+ in Program Files. The export goes to <data_root>\\exports\\<Name>\\ unless --out.
     --usd <file> reuses an export already made (the batch: its export stage ran Blender).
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
import re
import subprocess
import sys
import threading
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


EXPORT_SCRIPT = WEBSHIP / "Tools" / "blender" / "export_blend.py"
EXPORT_TIMEOUT_S = 3 * 3600
ECHO_TAGS = ("WEBSHIP_BLENDER_EXPORT", "WEBSHIP_BLENDER_BAKE", "WEBSHIP_BLENDER_LIGHTMAPS")
PROFILES_DIR = WEBSHIP / "Plugins" / "WebShip" / "Templates" / "Profiles"


def lightmap_settings_arg(profile: str | None) -> str | None:
    """--lightmap-settings for the export: the scene profile's .json (its "bake" density bands size the lightmap UVs
    the add-on makes, as the lighting step will size the lightmaps), else None (the add-on's interior defaults)."""
    f = PROFILES_DIR / f"{profile or 'interior'}.json"
    return str(f) if f.is_file() else None


def blender_command(blender_exe: str | Path, blend: Path, out_dir: Path, scene: str | None = None,
                    bake_variants: str | None = None, no_bake: bool = False, bake_cache: str | None = None,
                    lightmap_settings: str | None = None, no_lightmap_uvs: bool = False) -> list[str]:
    """The headless export command. ALWAYS -b (no window) and -Y (auto-run scripts off: a downloaded .blend can carry
    Python); the export script's own options come after "--"."""
    cmd = [str(blender_exe), "-b", "-Y", str(blend), "--python", str(EXPORT_SCRIPT), "--", "--out", str(out_dir)]
    if scene:
        cmd += ["--scene", scene]
    if bake_variants:
        cmd += ["--bake-variants", bake_variants]
    if no_bake:
        cmd += ["--no-bake"]
    if bake_cache:
        cmd += ["--bake-cache", str(bake_cache)]
    if no_lightmap_uvs:
        cmd += ["--no-lightmap-uvs"]
    elif lightmap_settings:
        cmd += ["--lightmap-settings", str(lightmap_settings)]
    return cmd


def run_blender_export(blend: str | Path, out_dir: str | Path, blender_exe: str | Path | None = None,
                       timeout_s: int = EXPORT_TIMEOUT_S, **options) -> dict:
    """Blender headless on the .blend: {"usd": Path, "export": <PASS line>, "bake": [<BAKE lines>], "lines": [...]}.
    Raises RuntimeError with Blender's own FAIL line (or why there is none). options: scene, bake_variants, no_bake,
    bake_cache, lightmap_settings, no_lightmap_uvs (passed to Tools/blender/export_blend.py)."""
    blend, out_dir = Path(blend), Path(out_dir)
    if blender_exe is None:
        found = machine.find_blender()
        if not found:
            raise RuntimeError("Blender 4.2 or newer not found: install it (Install-WebShip.ps1 does, winget "
                               "BlenderFoundation.Blender) or set blender_exe in machine.json / pass --blender")
        blender_exe = found["exe"]
    if not Path(blender_exe).is_file():
        raise FileNotFoundError(f"Blender not found: {blender_exe}")
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = blender_command(blender_exe, blend, out_dir, **options)
    say(f"Blender export: {blend.name} -> {out_dir} ({Path(blender_exe).parent.name}, headless)")
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    timer = threading.Timer(timeout_s, proc.kill)
    timer.start()
    lines = []
    try:
        for raw in proc.stdout:
            line = raw.rstrip()
            lines.append(line)
            if line.startswith(ECHO_TAGS):
                say("  " + line)
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
    say(f"  {time.time() - t0:.0f} s")
    return export_result(lines, out_dir, proc.returncode, time.time() - t0 >= timeout_s)


def export_result(lines: list[str], out_dir: Path, returncode: int, timed_out: bool = False) -> dict:
    """The WEBSHIP_BLENDER_EXPORT / _BAKE lines of a Blender run -> {"usd", "export", "bake", "lines"} or a RuntimeError.
    (Split from the run so a test can feed it lines without Blender.)"""
    export = [l for l in lines if l.startswith("WEBSHIP_BLENDER_EXPORT")]
    bake = [l for l in lines if l.startswith("WEBSHIP_BLENDER_BAKE")]
    last = export[-1] if export else ""
    if timed_out:
        raise RuntimeError(f"Blender did not finish in the time allowed and was stopped (exit {returncode})")
    if not last.startswith("WEBSHIP_BLENDER_EXPORT PASS"):
        why = last or "no WEBSHIP_BLENDER_EXPORT line (Blender failed before the export script: " + \
            " | ".join(l for l in lines[-6:] if l.strip())[:600] + ")"
        raise RuntimeError(f"Blender export failed (exit {returncode}): {why}")
    scene = re.search(r"\bscene=(\S+)", last)
    usd = out_dir / f"{scene.group(1)}.usdc" if scene else None
    if not (usd and usd.is_file()):
        cands = sorted(out_dir.glob("*.usdc"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not cands:
            raise RuntimeError(f"Blender reported PASS but there is no .usdc in {out_dir}")
        usd = cands[0]
    return {"usd": usd, "export": last, "bake": bake, "lines": lines}


def export_from_blender(blend: str | Path, out_dir: str | Path, blender_exe: str | Path | None = None,
                        **options) -> Path:
    """The .blend route (Docs/PLAN_BLENDER.md B2/B4): Blender headless (-b -Y) with the WebShip export script writes
    <out_dir>/<scene>.usdc, its textures and webship_blender.json; returns the .usdc. options: scene, bake_variants,
    no_bake, bake_cache, timeout_s."""
    return run_blender_export(blend, out_dir, blender_exe, **options)["usd"]


def default_export_dir(name: str, data_root: str | None = None) -> Path:
    """<data_root>\\exports\\<name>: where a .blend's export goes unless --out says otherwise."""
    return Path(data_root or machine.load()["data_root"]) / "exports" / name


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


def write_result(path: str | Path, data: dict) -> None:
    """The batch export stage's result file (UTF-8, no BOM)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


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


def seed_lighting(intake_file: Path, keep_sun: bool = False, baker: str | None = None) -> dict | None:
    """intake.json "lighting" keys the IMPORT reads (usd_intake.run): written before the import, so that a new project
    keeps Blender's sun (keep_blender_sun; without it the import removes the sun and the lighting step puts WebShip's
    preset sun in its place) and bakes with the baker asked for ("cycles": cyclesmaps in export-all, preset "scene" =
    the .blend's own render settings, unless the intake has a preset). Docs/PLAN_BLENDER_BAKE.md "Vol3 through Blender": a fresh BlendVol3 lost its
    sun because the key could only be set by hand after the project existed. Returns the lighting written, or None when
    nothing was asked for (the file is then not touched)."""
    if not keep_sun and not baker:
        return None
    intake_file.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(intake_file.read_text(encoding="utf-8-sig")) if intake_file.is_file() else {}
    lt = data.setdefault("lighting", {})
    if keep_sun:
        lt["keep_blender_sun"] = True
    if baker:
        lt["baker"] = baker
        if baker == "cycles":
            lt.setdefault("cycles", {}).setdefault("preset", "scene")
    intake_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return lt


def write_intake(uproject: Path, source: Path, usd: Path, result: dict, proof: dict, profile: str | None,
                 blend: Path | None, drop_lights: list[str] | None = None) -> Path:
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
    if drop_lights:                                  # lighting.drop_blender_lights: Blender lights the lighting step removes
        lt = data.setdefault("lighting", {})
        lt["drop_blender_lights"] = sorted(set(lt.get("drop_blender_lights") or []) | set(drop_lights))
    c, lm = proof.get("counts", {}), result.get("lightmap", {})
    data.setdefault("steps", {})["import"] = {
        "done": now, "report": result.get("report"), "importer": "usd", "seconds": result.get("seconds"),
        "static_mesh_actors": c.get("static_mesh_actors"), "meshes": c.get("meshes"),
        "lightmap_ready": c.get("lightmap_ready"), "lightmap_from_blender": lm.get("from_blender", 0),
        "lightmap_from_uv0": lm.get("from_uv0"),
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
    ap.add_argument("--out", help="a .blend: the export folder (default <data_root>\\\\exports\\\\<Name>)")
    ap.add_argument("--blender", help="a .blend: blender.exe (default: machine.json blender_exe, else the newest 4.2+)")
    ap.add_argument("--scene", help="a .blend: the Blender scene to export (default: the active one)")
    ap.add_argument("--bake-variants", help="a .blend: passed to the export script (material bake variants)")
    ap.add_argument("--no-bake", action="store_true", help="a .blend: no material bake")
    ap.add_argument("--bake-cache", help="a .blend: the export script's bake cache folder")
    ap.add_argument("--no-lightmap-uvs", action="store_true",
                    help="a .blend: no wsLightmap UVs from Blender (Unreal generates every lightmap channel, as before)")
    ap.add_argument("--usd", help="a .blend whose export already exists: import this .usdc, run no Blender (the batch)")
    ap.add_argument("--export-only", action="store_true", help="a .blend: export and stop (the batch's export stage)")
    ap.add_argument("--result", help="with --export-only: write {ok, usd, reason} here (the batch reads it)")
    ap.add_argument("--drop-blender-light", action="append", default=[], metavar="LIGHT",
                    help="intake lighting.drop_blender_lights: a Blender light the lighting step removes (repeatable)")
    ap.add_argument("--keep-blender-sun", action="store_true",
                    help="intake lighting.keep_blender_sun before the import: Blender's sun and world stay (the Cycles route)")
    ap.add_argument("--baker", choices=("cycles", "lightmass"),
                    help="intake lighting.baker before the import (cycles: export-all bakes the lightmaps in Cycles)")
    ap.add_argument("--no-open", action="store_true", help="don't open the import report at the end (batch runs)")
    args = ap.parse_args(argv)
    if args.engine:
        tm_intake.set_engine(args.engine)

    source = Path(args.source).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    blend = None
    if source.suffix.lower() == ".blend":
        blend = source
        if args.usd:
            usd = Path(args.usd).resolve()
            if not usd.is_file():
                raise FileNotFoundError(usd)
        else:
            out = Path(args.out) if args.out else default_export_dir(args.name or usd_intake.name_for(str(source)))
            try:
                usd = export_from_blender(source, out, args.blender, scene=args.scene, bake_variants=args.bake_variants,
                                          no_bake=args.no_bake, bake_cache=args.bake_cache,
                                          lightmap_settings=lightmap_settings_arg(args.profile),
                                          no_lightmap_uvs=args.no_lightmap_uvs)
            except Exception as e:  # noqa: BLE001 - the batch reads the reason from the result file
                if args.result:
                    write_result(args.result, {"ok": False, "usd": None, "udatasmith": None, "reason": str(e)[:1500]})
                raise
        if args.export_only:
            if args.result:
                write_result(args.result, {"ok": True, "usd": str(usd), "udatasmith": None, "reason": None})
            say(f"{TAG} EXPORT {usd}")
            return 0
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
    seeded = seed_lighting(uproject.parent / "WebShip" / "intake.json", args.keep_blender_sun, args.baker)
    if seeded:
        say(f"intake lighting before the import: keep_blender_sun {bool(seeded.get('keep_blender_sun'))}, "
            f"baker {seeded.get('baker', 'lightmass (default)')}")
    result = run_import(uproject, usd, map_path, content)
    fl, lm = result["flatten"], result["lightmap"]
    if result.get("lights"):
        li = result["lights"]
        say(f"  lights: {li['converted']} converted ({li['units']}), unmatched actors {li['actors_without_row']}, "
            f"rows {li['rows_without_actor']}, dome removed {li['removed']['dome']}, sun removed {li['removed']['sun']}")
    say(f"  {result['import']['imported']} imported actors -> {fl['static_mesh_actors']} StaticMeshActors; "
        f"lightmap UVs: {lm.get('from_blender', 0)} from Blender, {lm['from_uv0']} from UV0, "
        f"{lm['from_geometry']} from geometry, {lm['already']} already, "
        f"{lm['left_to_audit']} left to the audit; skeletal left: {len(fl['skeletal'])}")
    proof = run_prove(uproject, map_path, {k: result["counts"][k] for k in ("static_mesh_actors", "lightmap_ready")})
    c = proof["counts"]
    intake_file = write_intake(uproject, usd, usd, result, proof, args.profile, blend, args.drop_blender_light)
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
