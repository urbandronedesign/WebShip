"""First run of a project made from the WebXR (WebShip) template (Docs/PLAN_PIPELINE.md W1).

The template ships <Project>/WebShip/template.json {"fresh": true}. At editor start (init_unreal.py) a fresh project
opens the WebShip panel and says what to do first: bring the scene in, from a Twinmotion project or a Datasmith file,
into THIS project (the editor is open on it, so the import runs here, not headless). The same checks, assets, facts
and credits as a new project from Tools/tm_intake.py run first (tm_intake.import_into_project); once a scene is in,
the marker is set to "fresh": false and the welcome is not shown again.

A Blender scene (.blend) is exported by Blender headless (Tools/blender_intake.py --export-only, in its own console
window, the same Slate-tick watcher as Twinmotion) and the USD it writes is imported here (webship.usd_intake: flatten,
lightmap UVs, saved). A .usd/.usdc already exported skips the Blender run. The USDImporter plugin must be enabled in
the project (the template since this version; blender_intake.ensure_usd_plugin does it for an older project).

A Twinmotion project goes through the export driver (Tools/twinmotion/driver.py) in its own console window, because it
drives Twinmotion for minutes; the editor watches the driver's result file on a Slate tick and imports when it lands.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time

import unreal

MARKER = os.path.join("WebShip", "template.json")
_W: dict = {"tick": None, "proc": None, "result": None, "tm": None, "out": None, "started": 0.0, "next": 0.0}
TWINMOTION_TIMEOUT_S = 3 * 3600
BLENDER_TIMEOUT_S = 3 * 3600
USD_SUFFIXES = (".usd", ".usdc", ".usda", ".usdz")
SCENE_FILTER = "Blender or USD scene (*.blend;*.usd;*.usdc;*.usda;*.usdz)|*.blend;*.usd;*.usdc;*.usda;*.usdz"


def _project_dir() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))


def _uproject() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.get_project_file_path()))


def _marker_path() -> str:
    return os.path.join(_project_dir(), MARKER)


def marker() -> dict | None:
    try:
        with open(_marker_path(), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_fresh() -> bool:
    m = marker()
    return bool(m and m.get("fresh"))


def mark_done(source: str) -> None:
    m = marker() or {}
    m.update({"fresh": False, "first_import": source, "first_import_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    with open(_marker_path(), "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, indent=2)
        f.write("\n")


def _say(kind: str, text: str) -> None:
    from webship import menu
    menu._say(kind, "First steps", text)


def on_startup() -> bool:
    """init_unreal.py: a fresh template project opens the panel and says what to do. False when not fresh."""
    if not is_fresh():
        return False
    try:
        from webship import menu
        menu.open_panel()
    except Exception as e:  # noqa: BLE001 - the welcome must never block the editor
        unreal.log_warning(f"WebShip: panel not opened at first run ({e!r})")
    _say("info", "New WebXR project. Export your scene from Twinmotion (File > Export to Datasmith file > Optimized), "
                 "then press Import Datasmith file on the WebShip panel's Start tab and follow its steps. A Blender "
                 "scene: WebShip > Setup > Import Blender scene into this project.")
    return True


def pick_file(title: str, filter_: str) -> str | None:
    """The Windows file dialog (the editor's own is not exposed to Python), in a PowerShell child. None if cancelled."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; "
          f"$d.Title = '{title}'; $d.Filter = '{filter_}'; "
          "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.FileName) }")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    path = r.stdout.strip()
    return path or None


def _tm_intake():
    from webship import menu
    tools = os.path.join(menu.webship_root(), "Tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import tm_intake  # noqa: PLC0415
    return tm_intake


def _editor_importer(uproject, udatasmith, name):
    from webship import intake
    return intake.import_datasmith(str(udatasmith), name)


def _fits_in_memory(path: str) -> bool:
    """Before the import: an export too heavy for this PC's free memory is said, with what to hide, and the user chooses.
    True: go on. A session without a user is never stopped here."""
    from webship import check, import_memory
    try:
        text = import_memory.warning(check.check(path))
    except Exception as e:  # noqa: BLE001 - a broken export: the import's own check says what is wrong
        unreal.log_warning(f"WebShip: memory not checked before the import ({e!r})")
        return True
    if not text:
        return True
    unreal.log_warning(f"WebShip: {text}")
    if unreal.SystemLibrary.is_unattended():
        return True
    from webship import menu
    return menu._ask("Heavy scene", text + "\n\nImport it anyway?")


def import_datasmith_here(path: str | None = None, tm: str | None = None) -> bool:
    """Import a .udatasmith into the open project, with tm_intake's checks and facts. True when it is in."""
    path = path or pick_file("WebShip: a Datasmith file to import into this project", "Datasmith (*.udatasmith)|*.udatasmith")
    if not path:
        return False
    if not _fits_in_memory(path):
        _say("info", f"Nothing was imported. The export is still there: {path}")
        return False
    from webship import tmfile
    # the same scene imported again after a change: a new map (<name>_2), the earlier one stays
    name = _unique_map(tmfile.project_name_for(tm or path))[0].rsplit("/", 1)[-1]
    with unreal.ScopedSlowTask(1, "WebShip: importing the scene into this project") as task:
        task.make_dialog(False)
        task.enter_progress_frame(1, os.path.basename(path))
        try:
            _tm_intake().import_into_project(_uproject(), path, tm=tm, importer=_editor_importer, name=name)
        except Exception as e:  # noqa: BLE001 - say it, never crash the editor
            unreal.log_error(f"WebShip: import failed: {e!r}")
            _say("error", f"The import failed: {e}")
            return False
    mark_done(tm or path)
    from webship import area, intake
    zones = intake.load_intake().get("zones")
    try:
        from webship import panel
        panel.open_panel()
        panel.show_start()
    except Exception as e:  # noqa: BLE001 - the scene is in, whatever the panel does
        unreal.log_warning(f"WebShip: panel not opened after the import ({e!r})")
    _say("success", "Scene imported. "
         + (f"Best-quality area: {area.describe(zones)}. " if zones else "")
         + "Next, on the panel's Start tab: check the area, then Prepare. The import report is in WebShip/reports.")
    return True


def _export_folder(root: str, name: str) -> str:
    """The first folder of this scene without an export in it: the driver never writes over one, so exporting the
    same .tm again after a change goes to <name>_2, _3..."""
    n, taken = name, 1
    while glob.glob(os.path.join(glob.escape(os.path.join(root, n)), "*.udatasmith")):
        taken += 1
        n = f"{name}_{taken}"
    return os.path.join(root, n)


def import_twinmotion_here() -> bool:
    """Pick a .tm; the driver exports it from Twinmotion in its own window (no click; assisted if a step fails); the
    editor imports the result when the driver writes it (a Slate tick watches the file)."""
    if _W["tick"] is not None:
        _say("warning", "A Twinmotion export is already running for this project.")
        return False
    from webship import tmfile
    if tmfile.twinmotion_running():
        _say("error", "Twinmotion is open. Save your scene, close Twinmotion, then choose this again: WebShip starts "
                      "Twinmotion itself, on a copy of your scene.")
        return False
    tm = pick_file("WebShip: a Twinmotion project to import into this project", "Twinmotion (*.tm)|*.tm")
    if not tm:
        return False
    from webship import machine, menu
    name = os.path.splitext(os.path.basename(tm))[0].replace(" ", "_")
    out = _export_folder(os.path.join(_project_dir(), "WebShip", "twinmotion_export"), name)
    os.makedirs(out, exist_ok=True)
    result = os.path.join(out, "_driver", "driver.json")
    if os.path.isfile(result):
        os.remove(result)                                     # a previous attempt's result must not be read as this one
    py = str(machine.engine_python(machine.load()["engine_dir"]))
    driver = os.path.join(menu.webship_root(), "Tools", "twinmotion", "driver.py")
    proc = subprocess.Popen([py, "-I", "-B", driver, "export", tm, out, "--fallback-assisted"],
                            creationflags=subprocess.CREATE_NEW_CONSOLE)
    _W.update(kind="twinmotion", proc=proc, result=result, tm=tm, out=out, started=time.time(), next=0.0)
    _W["tick"] = unreal.register_slate_post_tick_callback(_watch)
    _say("info", "Leave the mouse and keyboard alone until Twinmotion shows its export window (a minute or so). "
                 "The scene is imported here when the export is done.")
    return True


def _stop_watch() -> None:
    if _W["tick"] is not None:
        unreal.unregister_slate_post_tick_callback(_W["tick"])
        _W["tick"] = None


def _watch(_dt: float) -> None:
    now = time.time()
    if now < _W["next"]:
        return
    _W["next"] = now + 3.0
    blender = _W.get("kind") == "blender"
    if now - _W["started"] > (BLENDER_TIMEOUT_S if blender else TWINMOTION_TIMEOUT_S):
        _stop_watch()
        _say("error", "The Blender export did not finish in 3 hours: see its window." if blender else
             "The Twinmotion export did not finish in 3 hours: see its window and the screenshots in "
             f"{os.path.join(_W['out'], '_driver')}.")
        return
    # asked before the file is looked for: the program writes its result, then ends
    ended = _W["proc"] is not None and _W["proc"].poll() is not None
    if not os.path.isfile(_W["result"]):
        if ended:                                            # its window was closed, or it crashed: no result will come
            _stop_watch()
            _say("error", "The Blender export stopped before it finished (its window was closed?). Import the scene again."
                 if blender else
                 "The Twinmotion export stopped before it finished (its window was closed?). If Twinmotion is still open, "
                 "close it without saving: it only holds WebShip's copy of your scene. Then import the scene again.")
        return
    try:
        with open(_W["result"], encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError) as e:
        if ended:
            _stop_watch()
            _say("error", f"The export's result could not be read ({type(e).__name__}): {_W['result']}. Import the scene again.")
        return                                               # still being written
    _stop_watch()
    if blender:
        if not r.get("ok"):
            _say("error", f"The Blender export failed: {r.get('reason')}")
            return
        import_usd_here(r["usd"], source=_W["tm"])
        return
    if not r.get("ok"):
        _say("error", f"The Twinmotion export failed: {r.get('reason')}. Screenshots: {os.path.join(_W['out'], '_driver')}")
        return
    import_datasmith_here(r["udatasmith"], tm=_W["tm"])


def _unique_map(name: str) -> tuple[str, str]:
    """(map, content folder) for a scene name, a new one when an earlier import of that name is in the project (the
    editor cannot replace a map it has open; the headless blender_intake.py --replace does it with the editor closed)."""
    from webship import usd_intake
    n, taken = name, 1
    while unreal.EditorAssetLibrary.does_asset_exist(usd_intake.default_paths(n)[0]):
        taken += 1
        n = f"{name}_{taken}"
    return usd_intake.default_paths(n)


def import_usd_here(usd: str, source: str | None = None) -> bool:
    """Import an exported USD (a .usdc from Blender) into the open project: a new map, flattened to StaticMeshActors,
    lightmap UVs, saved, intake.json written (host Blender). source: the .blend it came from. True when it is in."""
    from webship import usd_intake
    if not hasattr(unreal, "UsdStageImportOptions"):
        _say("error", "The USD Importer plugin is not loaded in this project. Enable it (Edit > Plugins > USD Importer), "
                      "restart the editor, then import again. Projects made from the WebXR template of this version have it.")
        return False
    blend = source if source and source.lower().endswith(".blend") else None
    map_path, content = _unique_map(usd_intake.name_for(source or usd))
    with unreal.ScopedSlowTask(1, "WebShip: importing the Blender scene into this project") as task:
        task.make_dialog(False)
        task.enter_progress_frame(1, os.path.basename(usd))
        try:
            result = usd_intake.run(usd, map_path, content)
            sys.path.insert(0, os.path.join(_toolkit(), "Tools"))
            import blender_intake  # noqa: PLC0415
            from pathlib import Path
            blender_intake.write_intake(Path(_uproject()), Path(source or usd), Path(usd), result,
                                        {"counts": result["counts"], "bytes": None}, None, Path(blend) if blend else None)
        except Exception as e:  # noqa: BLE001 - say it, never crash the editor
            unreal.log_error(f"WebShip: USD import failed: {e!r}")
            _say("error", f"The import failed: {e}")
            return False
    mark_done(source or usd)
    c = result["counts"]
    _say("success", f"Scene imported into {map_path}: {c['static_mesh_actors']} StaticMeshActors, {c['lightmap_ready']} of "
                    f"{c['meshes']} meshes with lightmap UVs. Next, in the WebShip panel: lighting, bake, then export. "
                    "The import report is in WebShip/reports.")
    return True


def _toolkit() -> str:
    from webship import menu
    return menu.webship_root()


def import_blender_here(path: str | None = None) -> bool:
    """Pick a .blend (Blender exports it headless, in its own console window; the editor imports the USD when the result
    file lands) or a .usd/.usdc already exported (imported right away). Blender comes from machine.json blender_exe, else
    the newest 4.2+ in Program Files."""
    if _W["tick"] is not None:
        _say("warning", "An export (Twinmotion or Blender) is already running for this project.")
        return False
    path = path or pick_file("WebShip: a Blender scene (.blend) or an exported USD to import into this project", SCENE_FILTER)
    if not path:
        return False
    if os.path.splitext(path)[1].lower() in USD_SUFFIXES:
        return import_usd_here(path)
    if not path.lower().endswith(".blend"):
        _say("error", "Pick a .blend, or a .usd / .usdc exported from Blender.")
        return False
    from webship import machine
    if not machine.find_blender():
        _say("error", "Blender 4.2 or newer was not found. Install it (Install-WebShip.ps1 does), or set blender_exe in "
                      "machine.json.")
        return False
    name = os.path.splitext(os.path.basename(path))[0].replace(" ", "_")
    out = os.path.join(_project_dir(), "WebShip", "blender_export", name)
    os.makedirs(out, exist_ok=True)
    result = os.path.join(out, "result.json")
    if os.path.isfile(result):
        os.remove(result)                                     # a previous attempt's result must not be read as this one
    py = str(machine.engine_python(machine.load()["engine_dir"]))
    script = os.path.join(_toolkit(), "Tools", "blender_intake.py")
    proc = subprocess.Popen([py, "-I", "-B", script, path, "--export-only", "--out", out, "--result", result, "--no-open"],
                            creationflags=subprocess.CREATE_NEW_CONSOLE)
    _W.update(kind="blender", proc=proc, result=result, tm=path, out=out, started=time.time(), next=0.0)
    _W["tick"] = unreal.register_slate_post_tick_callback(_watch)
    _say("info", "Blender is exporting your scene headless in its own window (a few minutes; it never saves your .blend). "
                 "The scene is imported here when the export is done.")
    return True
