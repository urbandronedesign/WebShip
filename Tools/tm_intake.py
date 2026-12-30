"""Twinmotion project (.tm) or SketchUp model (.skp) -> new WebShip project with the scene imported. Run with the engine Python:

    python tm_intake.py [<file.tm>] [--name Name] [--projects <dir>] [--exports <dir>]   (defaults: machine.json projects_root, <projects_root>\\TwinmotionExports)

What happens:
  1. Reads the .tm (Twinmotion version, date). Without a .tm: the project open in the running Twinmotion.
  2. Opens it in Twinmotion and copies the export file path to the clipboard. The ONE manual action:
     in Twinmotion, File > Export to Datasmith file (Optimized), go into the folder on the clipboard, Save.
     (Twinmotion has no command line or scripting: its own exporter must run in its window.)
  3. Waits for the export to finish (the folder stops changing).
  4. Creates <projects>\\<Name> (C++ project, WebShip + Datasmith editor-only, baked lighting, Quest profile) and
     compiles it, unless it exists already.
  5. Imports the export headless into /Game/Maps/<Name> and writes <Project>\\WebShip\\reports\\import.md.

A .skp: Twinmotion starts empty; you import the model (clipboard = .skp path), then export (clipboard switches to
the export folder when the log shows the import). Twinmotion 2025.2 reads .skp with its own SketchUp SDK (23.1).

--udatasmith <file> skips steps 2-3 (an export you already have).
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

from webship import check, classify, config, credits, machine, newproject, tm_hdri, tmfile  # noqa: E402

ENGINE = Path(machine.load()["engine_dir"])            # this PC's engine (machine.json); --engine overrides
EDITOR_CMD = ENGINE / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"


def set_engine(engine: str | Path) -> None:
    """--engine: another engine than machine.json's (the module-level ENGINE / EDITOR_CMD every step reads)."""
    global ENGINE, EDITOR_CMD
    ENGINE = Path(engine)
    EDITOR_CMD = ENGINE / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"


def say(msg: str = "") -> None:
    print(msg, flush=True)


def set_clipboard(text: str) -> None:
    quoted = "'" + text.replace("'", "''") + "'"
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"Set-Clipboard -Value {quoted}"], check=False)


def folder_signature(folder: Path) -> tuple[int, int]:
    # Twinmotion creates and deletes scratch folders (TempTexturesFolder) DURING the export, so anything listed can be
    # gone a moment later. A vanished entry just changes the signature (= still busy); it must not end the wait
    # (2026-12-08, Serre_GRP01: FileNotFoundError 12 min into a 3.8 GB export killed the intake).
    count, size = 0, 0
    for root, _dirs, names in os.walk(folder):        # os.walk skips folders that vanish (onerror default: ignore)
        for n in names:
            try:
                size += os.stat(os.path.join(root, n)).st_size
                count += 1
            except OSError:
                pass
    return count, size


def wait_for_export(folder: Path, since: float, timeout_s: int = 3600, settle_s: int = 15, tick=None) -> Path:
    """The newest .udatasmith in folder written after `since`, once the folder hasn't changed for settle_s.
    `tick()` (optional) runs every second while waiting."""
    say(f"Waiting for the Datasmith export in {folder} ...")
    t0 = time.time()
    last_sig, stable_since, dots = None, None, 0
    while time.time() - t0 < timeout_s:
        if tick:
            tick()
        found = [p for p in folder.glob("*.udatasmith") if p.stat().st_mtime >= since - 5]
        if found:
            sig = folder_signature(folder)
            if sig != last_sig:
                last_sig, stable_since = sig, time.time()
            elif time.time() - stable_since >= settle_s:
                newest = max(found, key=lambda p: p.stat().st_mtime)
                say(f"\nExport found: {newest} ({sig[0]} files, {sig[1] / 2**20:.0f} MB)")
                return newest
        dots += 1
        if dots % 10 == 0:
            print(".", end="", flush=True)
        time.sleep(1)
    raise TimeoutError(f"no export in {folder} after {timeout_s // 60} min")


class SkpImportWatch:
    """Watches Twinmotion's log for the .skp import; once the model is mentioned and the log is quiet for a few
    seconds, puts the export folder on the clipboard and prints the export step."""

    def __init__(self, skp: Path, export_dir: Path, name: str, launched_at: float | None):
        self.skp, self.export_dir, self.name = skp, export_dir, name
        self.log = tmfile.twinmotion_log()
        self.launched_at = launched_at
        self.offset = None if launched_at else self._size()
        self.seen_at = None
        self.done = False
        self.last_size = None

    def _size(self) -> int:
        try:
            return self.log.stat().st_size
        except OSError:
            return 0

    def __call__(self) -> None:
        if self.done:
            return
        if self.offset is None:  # we started Twinmotion: wait for its new log
            try:
                st = self.log.stat()
            except OSError:
                return
            if st.st_ctime < self.launched_at - 2:
                return
            self.offset = 0
        size = self._size()
        if size < self.offset:  # log restarted
            self.offset = 0
        if self.seen_at is None:
            try:
                with self.log.open("rb") as f:
                    f.seek(self.offset)
                    new = f.read().decode("utf-8", errors="replace")
            except OSError:
                return
            hits = [l for l in new.splitlines() if self.skp.name.lower() in l.lower() or self.skp.stem.lower() in l.lower()]
            if hits:
                self.seen_at = time.time()
                say(f"\nTwinmotion is importing the model ({hits[-1].strip()[:160]})")
            self.last_size = size
            return
        if size != self.last_size:
            self.last_size, self.seen_at = size, time.time()
        elif time.time() - self.seen_at >= 10:
            self.done = True
            set_clipboard(str(self.export_dir))
            say("")
            say("=" * 78)
            say(" Import looks finished. Step 2 in Twinmotion (clipboard now holds the export folder):")
            say("   File > Export to Datasmith file  (Optimized)")
            say("   paste the folder in the address bar (Ctrl+V, Enter) to go INSIDE it,")
            say(f"   file name: {self.name}, Save.   ({self.export_dir})")
            say("=" * 78)


def ensure_project(projects: Path, name: str, app_name: str, cpp: bool = False) -> Path:
    uproject = projects / name / f"{name}.uproject"
    if uproject.exists():
        say(f"Project exists: {uproject} (reused)")
        return uproject
    tpl = newproject.template_dir(ENGINE)
    if not cpp and (tpl / f"{newproject.TEMPLATE_NAME}.uproject").is_file():
        # the WebXR (WebShip) template: Blueprint-only, nothing to compile, WebShip from the engine (Docs/PLAN_PIPELINE.md W1)
        say(f"Creating project {uproject} from the WebXR (WebShip) template ...")
        return newproject.create_from_template(projects, name, tpl, fresh=False)
    say(f"Creating project {uproject} (C++: {'asked' if cpp else 'no WebXR template installed at ' + str(tpl)}) ...")
    uproject = newproject.create_project(projects, name)
    result = config.apply_quest_profile(uproject.parent, None, app_name, ENGINE)
    say("Quest profile: " + "; ".join(result.get("changes", [])))
    say("Web profile: " + "; ".join(config.apply_web_profile(uproject.parent)["changes"]))
    say("Compiling the editor (a few minutes the first time) ...")
    if newproject.build_editor(uproject, ENGINE) != 0:
        raise RuntimeError("editor build failed (see above)")
    return uproject


def copy_twinmotion_assets(udatasmith: Path, project_dir: Path) -> None:
    """Twinmotion writes Unreal assets the .udatasmith refers to into <export root>/Content/Twinmotion (/Game/Twinmotion).
    When the export root isn't the project itself, copy that folder into the project's Content first. Only what is new
    or changed: with a scene already in the project, the open editor holds some of these shared files, and Windows
    refuses to write over them (WinError 32) even with the same bytes."""
    import filecmp
    import shutil
    src = udatasmith.parent / "Content" / "Twinmotion"
    dst = project_dir / "Content" / "Twinmotion"
    if not src.is_dir() or src.resolve() == dst.resolve():
        return
    todo = []
    for p in (p for p in src.rglob("*") if p.is_file()):
        q = dst / p.relative_to(src)
        if not (q.is_file() and filecmp.cmp(p, q, shallow=False)):
            todo.append((p, q))
    say(f"Copying Twinmotion assets ({len(todo)} new or changed files) to {dst} ...")
    kept = []
    for p, q in todo:
        q.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(p, q)
        except PermissionError:
            if not q.is_file():
                raise
            kept.append(q.relative_to(dst).as_posix())       # open in Unreal: the project's own version stays
    if kept:
        say(f"  {len(kept)} kept as they are in the project, Unreal has them open: {', '.join(kept[:5])}")


def run_import(uproject: Path, udatasmith: Path, name: str) -> dict:
    env = dict(os.environ, WEBSHIP_UDATASMITH=str(udatasmith), WEBSHIP_MAP_NAME=name)
    script = (WEBSHIP / "Tools" / "editor" / "tm_import.py").as_posix()
    cmd = [str(EDITOR_CMD), str(uproject), "-run=pythonscript", f"-script={script}",
           "-unattended", "-nop4", "-nosplash", "-nullrhi", "-DisablePlugins=Fab"]   # Fab: see tm-step.ps1
    say("Importing (headless editor, no window) ...")
    t0 = time.time()
    subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = uproject.parent / "Saved" / "Logs" / f"{uproject.stem}.log"
    lines = [l for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if "WEBSHIP_IMPORT" in l]
    for l in lines:
        if "WEBSHIP_IMPORT {" in l:
            result = json.loads(l.split("WEBSHIP_IMPORT ", 1)[1])
            say(f"Import done in {time.time() - t0:.0f} s: map {result['map']}")
            return result
    raise RuntimeError("import failed: " + (next((l for l in lines if "FAIL" in l), "") or f"see {log}")[:2000])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tm", nargs="?", help="the Twinmotion project (.tm) or a SketchUp model (.skp)")
    ap.add_argument("--name")
    mach = machine.load()           # this PC's settings (webship.machine); no file = the defaults
    ap.add_argument("--projects", default=mach["projects_root"])
    ap.add_argument("--exports", default=str(Path(mach["projects_root"]) / "TwinmotionExports"))
    ap.add_argument("--udatasmith", help="use this export instead of opening Twinmotion")
    ap.add_argument("--engine", help="the Engine folder (default: machine.json engine_dir)")
    ap.add_argument("--cpp", action="store_true", help="a C++ project (the Unreal Quest / Wasm builds) instead of the WebXR template")
    ap.add_argument("--no-open", action="store_true", help="don't open the import report at the end (batch runs)")
    ap.add_argument("--auto", action="store_true", help="export from Twinmotion with the driver (no click), assisted if a step fails")
    args = ap.parse_args(argv)
    if args.engine:
        set_engine(args.engine)
    if args.tm and args.tm.lower().endswith(".skp") and not args.udatasmith:
        return main_skp(args)
    already_open = tmfile.open_project_in_twinmotion()
    if not args.tm and not args.udatasmith:
        if not already_open:
            ap.error("give a .tm file (or --udatasmith), or open the project in Twinmotion first")
        args.tm = already_open
        say(f"Using the project open in Twinmotion: {already_open}")

    info = tmfile.tm_info(args.tm) if args.tm else None
    name = args.name or tmfile.project_name_for(args.tm or args.udatasmith)
    if info:
        say(f"Twinmotion project: {info['path']} (Twinmotion {info['version']}, saved {info['saved']}, {info['size_mb']} MB)")

    if args.udatasmith:
        udatasmith = Path(args.udatasmith)
    elif getattr(args, "auto", False):
        udatasmith = export_with_driver(args.tm, Path(args.exports) / name)
    else:
        export_dir = Path(args.exports) / name
        # Twinmotion's "Export to Datasmith file" only accepts an Unreal project root, i.e. a folder with a Content
        # subfolder ("Please select the root folder of your Unreal Engine project"); it also writes its assets
        # into Content/Twinmotion.
        (export_dir / "Content").mkdir(parents=True, exist_ok=True)
        export_file = export_dir / f"{name}.udatasmith"
        set_clipboard(str(export_dir))
        started = time.time()
        if already_open and Path(already_open).resolve() == Path(args.tm).resolve():
            say("This project is already open in Twinmotion: switch to its window.")
        else:
            tmfile.open_in_twinmotion(args.tm)
        say("")
        say("=" * 78)
        say(" In Twinmotion (your project). ONE action, then WebShip continues alone:")
        say("   File > Export to Datasmith file  (Optimized)")
        say("   In the window: paste the folder in the address bar (Ctrl+V, Enter) to go INSIDE it,")
        say(f"   file name: {name}, Save.   (clipboard: {export_dir})")
        say("=" * 78)
        udatasmith = wait_for_export(export_dir, started)

    # "source_tm": the .tm this project came from, for the steps after the import that read it again (effects: the sound
    # emitters' assets and settings). "twinmotion"."path" is the same file; the dedicated key survives a hand edit of it.
    src = {"twinmotion": info, "source_tm": info["path"]} if info else {}
    return finish(args, name, udatasmith, info and Path(args.tm).stem or name, src)


def export_with_driver(tm: str, export_dir: Path, unattended: bool = False) -> Path:
    """The Twinmotion export with nobody clicking (Tools/twinmotion/driver.py, Docs/PLAN_PIPELINE.md W3); when a UI
    step fails the driver falls back to assisted mode (a person clicks File > Export, the driver does the rest)."""
    sys.path.insert(0, str(WEBSHIP / "Tools" / "twinmotion"))
    import driver  # noqa: PLC0415 - only when asked: it drives the desktop
    r = driver.export(str(tm), str(export_dir), log=say, fallback_assisted=not unattended, unattended=unattended)
    if not r.get("ok"):
        raise RuntimeError(f"Twinmotion export failed: {r.get('reason')} (screenshots in {export_dir / '_driver'})")
    say(f"Twinmotion export: {r['udatasmith']}{' (assisted)' if r.get('assisted') else ''}")
    return Path(r["udatasmith"])


def import_into_project(uproject: str | Path, udatasmith: str | Path, tm: str | None = None, importer=None,
                        name: str | None = None) -> int:
    """The template's first run: the same check, assets, facts and credits as a new project, into an EXISTING project
    (normally the one open in the editor, with `importer` doing the import in that editor)."""
    uproject = Path(uproject)
    info = tmfile.tm_info(tm) if tm else None
    name = name or tmfile.project_name_for(tm or str(udatasmith))
    args = argparse.Namespace(no_open=True)
    return finish(args, name, Path(udatasmith), info and Path(tm).stem or name,
                  {"twinmotion": info, "source_tm": info["path"]} if info else {}, uproject=uproject, importer=importer)


def main_skp(args) -> int:
    """SketchUp model -> Twinmotion (import + Datasmith export: two actions in its window) -> new project."""
    skp = Path(args.tm).resolve()
    info = tmfile.skp_info(skp)
    name = args.name or tmfile.project_name_for(skp)
    api = tmfile.twinmotion_sketchup_api()
    say(f"SketchUp model: {skp} (SketchUp {info['sketchup_year'] or '?'} / {info['sketchup_version']}, {info['size_mb']} MB)")
    say(f"Twinmotion's SketchUp reader: {api or 'not found'}   Project name: {name}")
    export_dir = Path(args.exports) / name
    (export_dir / "Content").mkdir(parents=True, exist_ok=True)
    set_clipboard(str(skp))
    started = time.time()
    launched_at = None
    if tmfile.twinmotion_running():
        say("Twinmotion is already running: use its window (File > New project first if a project is open).")
    else:
        tmfile.open_twinmotion()
        launched_at = started
        say("Starting Twinmotion ...")
    say("")
    say("=" * 78)
    say(" Step 1 in Twinmotion (clipboard holds the .skp path):")
    say("   new project (any template, e.g. empty), then Import (File > Import, or the Import panel)")
    say("   paste the path in the file name (Ctrl+V), Open; keep the default options, Import.")
    say(" WebShip watches Twinmotion's log and gives you step 2 (export) when the import is done.")
    say(f" (If it doesn't: step 2 = File > Export to Datasmith file, Optimized, into {export_dir}, name {name}.)")
    say("=" * 78)
    watch = SkpImportWatch(skp, export_dir, name, launched_at)
    udatasmith = wait_for_export(export_dir, started, tick=watch)
    return finish(args, name, udatasmith, skp.stem, {"sketchup": info, "twinmotion_sketchup_api": api})


def effect_anchors(tm: dict | None, facts: dict) -> dict:
    """intake "effects": how many particle / sound anchors the export holds and by which route they were classified:
    "tm" = through the project's .tm (the asset path behind each ResourceID: verified), "labels" = the catalog's label
    patterns (no .tm, or the .tm could not be read). Only a count: the effects step places them in the map."""
    from webship import effects
    catalog = effects.load_catalog()
    found, source = None, "labels"
    if tm and tm.get("path"):
        try:
            found = tmfile.anchors(tm["path"])
            source = "tm"
        except Exception as e:  # noqa: BLE001 - an unreadable .tm only costs the verified route
            say(f"  effects: the .tm could not be read ({e}); anchors classified by label")
    labels = facts.get("effect_anchors", [])         # [(label, resource guid)] of the export's empty tagged Actors
    by_type: dict = {}
    audio = 0
    for label, guid in labels:
        c = None
        if found is not None and guid in found:
            c = tmfile.classify(found[guid]["asset"], catalog)
        if c is None or (c["kind"] == "particle" and c["type"] is None):
            c = effects.classify_label(found[guid]["name"] if found and guid in found else label, catalog)
        if c["kind"] == "audio":
            audio += 1
        elif c["kind"] == "particle" and c["type"]:
            by_type[c["type"]] = by_type.get(c["type"], 0) + 1
    return {"anchors": sum(by_type.values()) + audio, "by_type": by_type, "audio": audio, "source": source}


def tm_inventory(tm: dict | None) -> tuple[dict | None, str | None]:
    """(tmfile.inventory of the project's .tm, None) — what the Datasmith export drops: weather, sun, camera looks,
    media, animated people...; Docs/TWINMOTION_FIDELITY.md. Under a second on Serre (430 MB). (None, error text) when
    the .tm cannot be read: the text is the class and a fixed reason, never the path (it goes into intake.json and
    the check report). (None, None) without a .tm."""
    if not tm or not tm.get("path"):
        return None, None
    try:
        return tmfile.inventory(tm["path"]), None
    except Exception as e:  # noqa: BLE001 - only the fidelity lines are lost
        err = f"{type(e).__name__}: the .tm could not be read"
        say(f"  fidelity: {err}; lost features from the export only")
        return None, err


def finish(args, name: str, udatasmith: Path, app_name: str, source: dict, uproject: Path | None = None,
           importer=None) -> int:
    """Check, project, import, facts. `uproject`: import into this existing project (the WebXR template's first run,
    from the open editor) instead of creating one; `importer(uproject, udatasmith, name) -> {"map", "report", ...}`
    replaces the headless import (the editor calls webship.intake.import_datasmith itself)."""
    # AutoPrep pre-import check (seconds, no Unreal): stop before making a project from a broken export
    inv, tm_err = tm_inventory(source.get("twinmotion"))
    facts = check.check(udatasmith, tm_inventory=inv, tm_error=tm_err)
    cls = classify.classify(facts)
    say("")
    say(f"Scene check: {facts['status'].upper()}; looks like: {cls['profile']} ({cls['confidence']:.0%}, "
        "confirmed after the import)")
    for i in facts["issues"]:
        if i["severity"] != "info":
            say(f"  {i['severity'].upper()}: {i['message']}")
    if facts["status"] == "fail":
        raise RuntimeError("the export can't be used (see above)")
    if importer is None:                 # the open editor asks its user before it gets here (firstrun._fits_in_memory)
        from webship import import_memory   # here: an open editor may run an older installed plugin without it
        heavy = import_memory.warning(facts)
        if heavy:
            say(f"  WARN: {heavy}")

    if uproject is None:
        uproject = ensure_project(Path(args.projects), name, app_name, cpp=getattr(args, "cpp", False))
    copy_twinmotion_assets(udatasmith, uproject.parent)
    result = (importer or run_import)(uproject, udatasmith, name)

    reports = uproject.parent / "WebShip" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "check.md").write_text(check.to_markdown(facts, cls), encoding="utf-8")
    intake_file = uproject.parent / "WebShip" / "intake.json"
    data = json.loads(intake_file.read_text(encoding="utf-8")) if intake_file.exists() else {}
    data.update(source)
    if isinstance(data.get("twinmotion"), dict):
        if inv is not None:
            data["twinmotion"]["inventory"] = tmfile.inventory_summary(inv)  # the full dump: tm-step.ps1 -Step survey
            # the Twinmotion HDRI sky (plan item 9): extracted to WebShip/hdri and set as intake "lighting" "hdri" when
            # it is the scene's sky and the user chose no sky; a failure only costs the sky (the preset stays)
            try:
                rec = tm_hdri.record(data, inv, data["twinmotion"]["path"], uproject.parent)
                if rec:
                    say(f"  HDRI sky: {rec['reason']}; lighting: {rec['lighting']}")
            except Exception as e:  # noqa: BLE001 - see above
                data["twinmotion"]["inventory"]["hdri"] = {"extracted": None,
                                                           "reason": f"{type(e).__name__}: not extracted"}
        else:
            data["twinmotion"].pop("inventory", None)    # stale from an earlier run: would contradict check.tm_lost
    n = credits.write(udatasmith, uproject.parent / "WebShip" / credits.FILE_NAME)   # CC-BY attribution for the viewer's Credits page
    say(f"  credits: {n} Sketchfab credit(s) -> WebShip/{credits.FILE_NAME}" if n else "  credits: no Sketchfab props")
    data["effects"] = effect_anchors(source.get("twinmotion"), facts)
    data["check"] = {"status": facts["status"], "issues": [i["code"] for i in facts["issues"]],
                     "guess": cls["profile"], "confidence": cls["confidence"],
                     "tm_lost": list(facts.get("tm_lost", {})),
                     **({"tm_error": tm_err} if tm_err else {})}
    intake_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    report = result["report"]
    say("")
    say(f"Done. Project: {uproject}")
    say(f"Import report: {report}")
    say(f"Scene check: {uproject.parent / 'WebShip' / 'reports' / 'check.md'}")
    say(f"Next: {WEBSHIP / 'Tools' / 'tm-step.ps1'} -Project {uproject.parent} -Step all   (plan, optimize, materials, lighting, start, vr, ship, bake; or one -Step at a time)")
    if not getattr(args, "no_open", False):
        try:
            os.startfile(report)  # noqa: S606
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001 - shown in the console window
        say(f"\nFAILED: {e}")
        sys.exit(1)
