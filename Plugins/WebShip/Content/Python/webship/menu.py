"""The WebShip menu in the Level Editor menu bar. Each entry calls one function below; nothing here needs Claude/MCP.

Builds don't run inside the editor: they open a PowerShell window running Tools/webship.ps1 (the same script used
headless), so the editor stays usable and the build log stays visible.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess

import unreal

from webship import config as _config
from webship import doctor as _doctor
from webship import style as _style
from webship import three as _three
from webship import vr as _vr

MENU_PARENT = "LevelEditor.MainMenu"
MENU_NAME = "WebShip"


# --------------------------------------------------------------------------------------------- helpers

def _project_dir() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))


def _engine_dir() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir()))


def _uproject() -> str:
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.get_project_file_path()))


def webship_root() -> str:
    """The WebShip toolkit folder (Tools/, Docs/): machine.json's webship_root (an engine-installed plugin), else the
    folder the plugin sits in (repo / toolkit layout, through a junction). See webship/machine.py."""
    from webship import machine
    return machine.webship_root(plugin_file=__file__)


TITLE_PREFIX = "WebShip: "
TOAST_MAX = 420        # characters of a toast; the full text always goes to the Output Log


def _title(title: str) -> str:
    """The ONE place a dialog title gets its "WebShip: " prefix: call sites pass the bare topic ("Bake audit")."""
    t = title.strip()
    if t.lower().startswith("webship:"):
        t = t[len("webship:"):].strip()
    return TITLE_PREFIX + t


def _toast_seconds(kind: str, text: str) -> float:
    """Long enough to read: ~18 characters a second, at least 4 s (8 s for a warning), at most 20."""
    floor = 4.0 if kind in ("info", "success") else 8.0
    return min(20.0, max(floor, len(text) / 18.0))


def _say(kind: str, title: str, text: str, modal: bool = False) -> None:
    """Tell the user something. kind: "info" | "success" | "warning" | "error".
    Errors, and results the user has to read and act on (modal=True: a command to paste, a restart to do), are modal
    dialogs; everything else is a toast that doesn't block the editor. The full text is always logged."""
    unreal.log(f"{_title(title)}\n{text}")
    if kind == "error" or modal:
        unreal.EditorDialog.show_message(_title(title), text, unreal.AppMsgType.OK)
        return
    body = text if len(text) <= TOAST_MAX else text[:TOAST_MAX].rstrip() + "... (full text in the Output Log)"
    _style.notify(f"{title.strip()}\n{body}", kind, _toast_seconds(kind, body))


def _ask(title: str, text: str) -> bool:
    unreal.log(f"{_title(title)}\n{text}")
    return unreal.EditorDialog.show_message(_title(title), text, unreal.AppMsgType.YES_NO) == unreal.AppReturnType.YES


@contextlib.contextmanager
def _progress(label: str, steps: int = 1, can_cancel: bool = False):
    """A ScopedSlowTask around a blocking menu action: the editor shows a progress bar instead of looking frozen.
    The body calls task.enter_progress_frame(1, "what it does now") once per step. can_cancel only where the work can
    stop between steps without leaving the map half changed; none of the actions here can, so it is False."""
    with unreal.ScopedSlowTask(steps, f"WebShip: {label}...") as task:
        task.make_dialog(can_cancel)
        yield task


def _guard(fn):
    """Menu actions report errors in a dialog instead of a Python traceback in the log only."""
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - shown to the user
            _say("error", "Error", f"{fn.__name__} failed:\n\n{e}")
    run.__name__ = fn.__name__
    run.__doc__ = fn.__doc__
    return run


def _editor_world() -> unreal.World:
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def _save_before_build() -> bool:
    """Builds cook what's on disk: offer to save unsaved changes first."""
    return unreal.EditorLoadingAndSavingUtils.save_dirty_packages_with_dialog(True, True)


def _open_console(args: list[str], title: str) -> subprocess.Popen:
    """Run Tools/webship.ps1 (or a .cmd) in a new console window that stays open at the end."""
    root = webship_root()
    if args[0].endswith(".cmd"):
        cmd = ["cmd.exe", "/k", os.path.join(root, "Tools", args[0]), *args[1:]]
    else:
        script = "webship.ps1"
        if args[0].endswith(".ps1"):            # another script under Tools/ (e.g. three/export-all.ps1)
            script, args = args[0], args[1:]
        ps_cmd = "& '{}' {}; Write-Host ''; Write-Host 'Done. Close this window when finished.'".format(
            os.path.join(root, "Tools", script), " ".join(_ps_quote(a) for a in args))
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-Command",
               f"$Host.UI.RawUI.WindowTitle = 'WebShip: {title}'; {ps_cmd}"]
    proc = subprocess.Popen(cmd, cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)
    unreal.log(f"WebShip: started '{title}' in a new window: {' '.join(cmd)}")
    return proc


def _ps_quote(a: str) -> str:
    return a if a.startswith("-") and " " not in a else "'" + a.replace("'", "''") + "'"


def _has_app(ext: str) -> bool:
    """Does Windows have an app for this file type? (Without one, os.startfile shows the "pick an app" dialog.)"""
    import ctypes
    size = ctypes.c_ulong(260)
    buf = ctypes.create_unicode_buffer(260)
    # AssocQueryStringW(ASSOCF_INIT_IGNOREUNKNOWN, ASSOCSTR_EXECUTABLE, ext, "open", ...) == S_OK
    return ctypes.windll.shlwapi.AssocQueryStringW(0x400, 2, ext, "open", buf, ctypes.byref(size)) == 0


def open_text_file(path: str) -> None:
    """Open with the app Windows has for the file type; otherwise VS Code if installed, else Notepad."""
    import shutil
    if _has_app(os.path.splitext(path)[1]):
        unreal.log(f"WebShip: opening {path} with its default app")
        os.startfile(path)  # noqa: S606
        return
    code = shutil.which("code.cmd") or shutil.which("code")
    unreal.log(f"WebShip: opening {path} with {'VS Code' if code else 'Notepad'} (no default app for this file type)")
    subprocess.Popen([code, path] if code else ["notepad.exe", path], creationflags=subprocess.CREATE_NO_WINDOW)


def _newest(paths: list[str]) -> str | None:
    found = [(os.path.getmtime(p), p) for p in paths if os.path.exists(p)]
    return max(found)[1] if found else None


def _last_quest_config() -> str | None:
    """Development or Shipping: whichever has the newest APK."""
    best = None
    for cfg in ("Development", "Shipping"):
        folder = os.path.join(_project_dir(), "Saved", "WebShip", f"Quest-{cfg}")
        for dirpath, _dirs, files in os.walk(folder):
            for f in files:
                if f.endswith(".apk"):
                    t = os.path.getmtime(os.path.join(dirpath, f))
                    if best is None or t > best[0]:
                        best = (t, cfg)
    return best[1] if best else None


def _last_web_config() -> str | None:
    pick = _newest([os.path.join(_project_dir(), "Saved", "WebShip", f"Web-{c}", "Wasm", "index.html")
                    for c in ("Development", "Shipping")])
    return None if pick is None else ("Shipping" if "Web-Shipping" in pick else "Development")


# --------------------------------------------------------------------------------------------- actions: three.js / WebXR

THREE_SCRIPT = os.path.join("three", "export-all.ps1")


def _open_map_path() -> str:
    return _vr.map_path(_editor_world())


def export_three(serve: bool = False) -> subprocess.Popen | None:
    """Export the open map for the three.js / WebXR viewer (collision, lit scene with lightmaps, reflections, lights,
    GPU compression) in its own window. Saves first; the editor stays usable."""
    if not _save_before_build():
        return None
    current = _open_map_path()
    extra = ["-Serve"] if serve else []
    return _open_console([THREE_SCRIPT, "-Project", _uproject(), "-Map", current, *extra], "three.js export")


@_guard
def three_export():
    """Export the open map for the three.js / WebXR viewer (web + Quest Browser): collision, lit scene with UE
    lightmaps, reflection probes, lights, then GPU compression. Runs in its own window (a few minutes); the map must
    be baked. Opens the browser when done."""
    export_three(serve=True)


def _need_export() -> bool:
    if _three.status(_project_dir())["exported"]:
        return True
    _say("warning", "three.js", "Nothing exported yet for this project: use WebShip > Export for three.js / WebXR first.")
    return False


@_guard
def three_preview():
    """Open the last three.js export in the browser (local server; WASD walk, F grab, V variant menu)."""
    if _need_export():
        _open_console([THREE_SCRIPT, "-Project", _uproject(), "-ServeOnly"], "three.js viewer")


@_guard
def three_preview_quest():
    """Show the last three.js export on the Quest: local server + adb reverse; then in the headset open the Browser at
    http://localhost:8960/ and press ENTER VR (adb over USB or Wi-Fi)."""
    if _need_export():
        _open_console([THREE_SCRIPT, "-Project", _uproject(), "-ServeOnly", "-Quest"], "three.js on Quest")


@_guard
def three_preview_lan():
    """Show the last three.js export on the Quest over the network, no cable: the window that opens shows the address to
    type in the Quest Browser (https), then ENTER VR. Headset and PC on the same network."""
    if _need_export():
        _open_console([THREE_SCRIPT, "-Project", _uproject(), "-ServeOnly", "-Lan"], "three.js on the network")


@_guard
def prepare_scene():
    """Prepare the imported scene: optimize, materials, light, start point, bake. Closes Unreal while it runs, then opens
    it again (the panel's Start tab, step 3)."""
    from webship import intake, prepare
    prepare.start((intake.load_intake().get("lighting") or {}).get("bake_quality") or "Production")


@_guard
def three_site():
    """Assemble the static web site (viewer + scene + .nojekyll) for GitHub Pages in Saved/WebShip/Three-Site and
    check GitHub's size limits. Publishing it stays manual (Docs/PUBLISH_THREE_WEBXR.md)."""
    if not _need_export():
        return
    if not _ask("Prepare web site folder", (
            "Copies the three.js viewer and this project's last export into\n"
            f"{_three.default_site_dir(_project_dir())}\n\n"
            "Only publish scenes you have the rights to: everything in the site can be downloaded "
            "(marketplace packs can't go on a public site). Nothing is uploaded. Continue?")):
        return
    with _progress("preparing the web site folder", 2) as task:
        task.enter_progress_frame(1, "Copying the viewer and the export")
        r = _three.make_site(_project_dir())
        task.enter_progress_frame(1, "Checking GitHub's size limits")
    head = "Ready." if r["ok"] else "Made, but NOT publishable as is:\n- " + "\n- ".join(r["problems"])
    _say("success" if r["ok"] else "warning", "Prepare web site folder", f"{head}\n\n{r['site']}\n{r['mb']:.0f} MB, scene: {', '.join(r['files'])}\n\n"
         "To publish: Docs/PUBLISH_THREE_WEBXR.md section 5 (one public repo per scene).", modal=not r["ok"])
    os.startfile(r["site"])  # noqa: S606


# --------------------------------------------------------------------------------------------- actions: grab / variants

def _spec_for_edit():
    from webship import variants_edit as ve
    path = _vr.variants_path(_project_dir())
    current = _open_map_path()
    spec = ve.load_spec(path, current)
    if spec.get("map") and spec["map"] != current:
        if not _ask("Grab and variants", f"variants.json is for {spec['map']}, but the open map is {current}.\n\n"
                                "Switch the file to the open map?"):
            return None, None
        spec["map"] = current
    return spec, path


_NEXT = ("Next: reload the three.js preview (no export needed). For the Quest APK: Set up VR for this map, then "
         "build.\nUndo: WebShip > Undo last grab / variant change.")


@_guard
def variants_undo():
    """Undo the last change made by the grab / variant buttons (restores the previous variants.json; again = redo)."""
    from webship import variants_edit as ve
    path = _vr.variants_path(_project_dir())
    if ve.undo_last(path):
        _say("success", "Grab and variants", "Last change undone (variants.json restored). Doing it again redoes it.\n\n"
             "Reload the three.js preview to see it.")
    else:
        _say("info", "Grab and variants", "Nothing to undo yet.")


@_guard
def grab_add_selected():
    """Make the objects selected in the viewport grabbable (Quest APK + three.js): adds them to variants.json."""
    from webship import variants_edit as ve
    objs = ve.selected_objects()
    if not objs:
        _say("warning", "Grabbable", "Select the objects to pick up in the viewport (static meshes) first.")
        return
    spec, path = _spec_for_edit()
    if spec is None:
        return
    added = ve.add_grabbable(spec, objs)
    ve.save_spec(path, spec)
    names = ", ".join(o["label"] for o in objs[:8]) + (" ..." if len(objs) > 8 else "")
    body = ("Added: " + ", ".join(added)) if added else "Already grabbable: nothing to add."
    _say("success", "Grabbable", f"{len(objs)} selected ({names}).\n\n{body}\n\n"
         f"{len(spec['grabbable'])} patterns in variants.json.\n\n{_NEXT}")


@_guard
def grab_remove_selected():
    """Make the objects selected in the viewport not grabbable any more (removes their names from variants.json)."""
    from webship import variants_edit as ve
    objs = ve.selected_objects()
    if not objs:
        _say("warning", "Grabbable", "Select the objects in the viewport first.")
        return
    spec, path = _spec_for_edit()
    if spec is None:
        return
    removed, kept = ve.remove_grabbable(spec, objs)
    ve.save_spec(path, spec)
    text = ("Removed: " + ", ".join(removed)) if removed else "Nothing removed."
    if kept:
        text += ("\n\nStill grabbable through these wildcard patterns (they also cover other objects; edit them in "
                 "Edit variants.json): " + ", ".join(kept))
    _say("success", "Grabbable", f"{text}\n\n{_NEXT}")


@_guard
def variant_add_from_selection():
    """Add a variant (material swap) group: select the object in the viewport and the new materials in the Content
    Browser. If the object has several materials, also select the one to swap. Running it again with the same
    surface adds options to its group."""
    from webship import variants_edit as ve
    objs, picked = ve.selected_objects(), ve.selected_materials()
    if not objs or not picked:
        _say("warning", "Variant group", "Select:\n1. in the viewport, the object whose surface switches (e.g. the floor);\n"
                              "2. in the Content Browser, the materials to offer (Ctrl+click several).\n\n"
                              "If the object has several materials, also select the one to swap in the Content Browser.")
        return
    target, options, problem = ve.pick_target(objs, picked)
    if problem:
        _say("warning", "Variant group", problem)
        return
    if not options:
        _say("warning", "Variant group", f"Swaps {ve.short_name(target)}: select at least one other material in the Content "
                              "Browser to offer.")
        return
    spec, path = _spec_for_edit()
    if spec is None:
        return
    r = ve.add_variant_group(spec, target, options)
    ve.save_spec(path, spec)
    used = ve.materials_in_map(_editor_world())
    unused = [ve.short_name(m) for m in r["added"] if m not in used]
    group = next(g for g in spec["groups"] if g["name"] == r["group"])
    lines = [f"{'New group' if r['created'] else 'Group'} \"{r['group']}\" swaps {ve.short_name(target)}.",
             "Options: " + ", ".join(o["name"] for o in group["options"])]
    if not r["added"]:
        lines.append("(those materials were already in the group)")
    if unused:
        lines.append("\nNot used anywhere in this map: " + ", ".join(unused) + ". The Quest APK is fine. The three.js "
                     "export carries them on hidden swatches (the material library): export the scene again.")
    lines.append("\nRename the group or options with Edit variants.json.\n\n" + _NEXT)
    _say("success", "Variant group", "\n".join(lines))


# --------------------------------------------------------------------------------------------- actions

@_guard
def run_doctor():
    """Check the machine (Android SDK, JDK, Emscripten, headset) and this project."""
    with _progress("checking the setup") as task:
        task.enter_progress_frame(1, "Checking the machine, the project and the headset")
        result = _doctor.doctor(_project_dir(), _engine_dir(), check_device=True)
    full = _doctor.format_report(result)
    unreal.log(full)
    problems = [l for l in full.splitlines() if l.strip().startswith(("FAIL", "WARN"))]
    n_ok = sum(1 for l in full.splitlines() if l.strip().startswith("OK"))
    head = "Everything needed is in place." if result["ok"] else "Something blocks a build (FAIL lines)."
    body = "\n".join(problems) if problems else "No warnings."
    kind = "error" if not result["ok"] else ("warning" if problems else "success")
    _say(kind, "Doctor", f"{head}\n\n{body}\n\n{n_ok} checks OK. Full report in the Output Log.")


_last_audit: dict = {}


@_guard
def bake_audit():
    """List the meshes that should stay out of the light bake (instanced grass, plants, small objects, people,
    broken lightmap UVs), select them in the level and write WebShip/reports/bake_audit.md. Changes nothing."""
    from webship import bake_audit as _ba
    with _progress("bake audit", 2) as task:
        task.enter_progress_frame(1, "Checking lightmap UVs and instancing")
        r = _ba.audit(_editor_world())
        task.enter_progress_frame(1, "Selecting the meshes")
        _last_audit.clear()
        _last_audit.update(r)
        n = _ba.select(r["rows"])
    counts = {}
    for row in r["rows"]:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
    lines = [f"{_ba.CATEGORY_LABEL[k]}: {v}" for k, v in counts.items()]
    nl = "\n"
    _say("info", "Bake audit", f"{r['summary']}{nl}{nl}{nl.join(lines)}{nl}{nl}{n} actors selected. "
         f"Details: {r['report']}{nl}{nl}WebShip > Apply bake audit advice makes the change "
         "(one undo step); then rebuild the lighting.")
    open_text_file(r["report"])


@_guard
def bake_audit_apply():
    """Apply the last bake audit: instanced vegetation Movable, the other listed meshes on the volumetric lightmap.
    One undo step. Rebuild the lighting afterwards."""
    from webship import bake_audit as _ba
    if not _last_audit:
        bake_audit()
        if not _last_audit:
            return
    todo = [r for r in _last_audit["rows"] if r["action"]]
    if not todo:
        _say("info", "Bake audit", "Nothing to change.")
        return
    nl = "\n"
    if not _ask("Bake audit", f"Keep {len(todo)} components out of the light bake?{nl}{nl}"
                f"{_last_audit['summary']}{nl}{nl}One undo step (Ctrl+Z). Then rebuild the lighting."):
        return
    with _progress("applying the bake audit advice") as task:
        task.enter_progress_frame(1, f"Changing {len(todo)} components (one undo step)")
        n = _ba.apply(_editor_world(), todo)
    _last_audit.clear()
    note = _ba.not_fixed_note(todo)
    _say("success", "Bake audit", f"{n} components changed. Rebuild the lighting (Build > Build Lighting Only) to see it."
         + (f"\n\n{note}" if note else ""))


@_guard
def density_equalise():
    """Lightmap density equalisation (webship/lightmap_density.py): measure every lightmapped component the way the
    Lightmap Density view colours it, then set each one's resolution so it shows green (the project's ideal density),
    within the profile's limits and texel budget, and measure again, up to 6 passes. One undo step for the resolutions;
    a mesh repacked for a smaller lightmap is a saved asset change. Writes WebShip/reports/lightmap_density.md."""
    from webship import lightmap_density as _ld
    nl = "\n"
    if not _ask("Equalise lightmap density", "Set the lightmap resolution of every lightmapped component in the open "
                f"map so the Lightmap Density view shows it green?{nl}{nl}One undo step (Ctrl+Z) for the resolutions. "
                "Meshes packed for a finer lightmap grid than they need are repacked and saved (not undone). "
                "Rebuild the lighting afterwards."):
        return
    with _progress("equalising lightmap density", 1) as task:
        task.enter_progress_frame(1, "Measuring lightmap UVs, solving resolutions, measuring again")
        r = _ld.run(_editor_world())
    flagged = sorted({x["mesh"] for x in r["rows_after"] if _ld.needs_uvs(x)})
    _say("success", "Lightmap density", f"{r['outcome']}.{nl}{nl}Report: {r['report']}")
    if flagged and _ask("Equalise lightmap density",
                        f"{len(flagged)} meshes have lightmap UVs no resolution can fix (collapsed, or uneven "
                        f"texel density): {', '.join(flagged[:12])}{' ...' if len(flagged) > 12 else ''}.{nl}{nl}"
                        "Regenerate their lightmap UVs (xatlas; measured before anything is written, saved) and run "
                        "the equalisation again?"):
        with _progress("regenerating lightmap UVs", 1) as task:
            task.enter_progress_frame(1, f"New lightmap UVs for {len(flagged)} meshes, then equalising again")
            r = _ld.run(_editor_world(), regen=True)
        kept = [k for k, v in (r.get("regen") or {}).items() if not v.startswith("regenerated")]
        _say("success", "Lightmap density", f"{r['outcome']}.{nl}{nl}"
             + (f"Kept their UVs (see the report): {', '.join(kept[:12])}{nl}{nl}" if kept else "")
             + f"Report: {r['report']}")
    open_text_file(r["report"])


@_guard
def bake_audit_report():
    """Open the last bake audit report (WebShip/reports/bake_audit.md): every finding with its rule, reason, lightmap
    texels and advised action, what to fix in the source, and the Lightmass settings."""
    from webship import bake_audit as _ba
    path = _ba.report_path()
    if not os.path.isfile(path):
        _say("warning", "Bake audit", "No bake audit report yet: run WebShip > Bake audit first.")
        return
    open_text_file(path)


def _open_report(name: str, how: str) -> None:
    """Open <project>/WebShip/reports/<name>, or say how to make it."""
    path = os.path.join(_project_dir(), "WebShip", "reports", name)
    if not os.path.isfile(path):
        _say("warning", "Report", f"No {name} yet: {how}")
        return
    open_text_file(path)


@_guard
def bake_quality_report():
    """Open the lightmap quality report (reports/bake_quality.md): how well the baked lightmaps are used (wasted
    texels, black areas, noise, blockiness) per mesh and overall."""
    _open_report("bake_quality.md", "export the lit scene (three.js export, or export-all.ps1 / step audit) after a "
                 "bake, which scores the lightmaps.")


@_guard
def bake_report_open():
    """Open the bake report (reports/bake_report.md): result, Lightmass time, lightmap atlases and the meshes whose
    lightmap UVs overlap."""
    _open_report("bake_report.md", "bake the lighting first (step bake, then bakereport).")


def test_bake_command() -> str:
    """The exact PowerShell command of the headless test bake for this project (tm-step.ps1 ... -Step testbake)."""
    return f'& "{os.path.join(webship_root(), "Tools", "tm-step.ps1")}" -Project "{_project_dir()}" -Step testbake'


def _copy_to_clipboard(text: str) -> bool:
    """Windows clipboard through clip.exe (unreal has no clipboard API in Python). False when it isn't there."""
    try:
        subprocess.run(["clip"], input=text.encode("mbcs", "replace"), check=True, timeout=10,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        return True
    except Exception:  # noqa: BLE001 - the dialog then shows the command only
        return False


@_guard
def test_bake_headless():
    """Test bake (headless): shows the PowerShell command that bakes a COPY of the map at Preview quality, scores the
    lightmaps and keeps the run for comparison, and copies it to the clipboard. The real map is never touched."""
    cmd = test_bake_command()
    copied = _copy_to_clipboard(cmd)
    nl = "\n"
    _say("info", "Test bake", f"Close this editor first (the test bake runs without a window and writes the "
         f"project), then run this in PowerShell:{nl}{nl}{cmd}{nl}{nl}"
         + ("The command is copied: paste it into PowerShell." if copied else "(It could not be copied: select it above.)")
         + f"{nl}{nl}It bakes a copy of your map; your real map and its lighting are not changed. "
         "Results: WebShip/reports/testbake.", modal=True)


def _preset_entry(name: str):
    from webship import lighting_presets as _lp
    p = _lp.PRESETS[name]

    @_guard
    def run():
        if not _ask("Lighting preset", f"Light this map as: {p['label']}?" + chr(10) + chr(10) +
                    f"Sky {p['hdri']}, exposure {p['hdri_exposure']:+.1f}, sun "
                    f"{'off' if not p['sun_intensity'] else str(p['sun_intensity']) + ' lux'}, Twinmotion lamps "
                    f"{p['twinmotion_lights']}. Re-runs the lighting setup (one undo step) and saves the map; "
                    "then bake (WebShip > Bake lighting now)."):
            return
        with _progress(f"lighting preset {p['label']}", 2) as task:
            task.enter_progress_frame(1, "Setting up the sky, sun and lamps")
            r = _lp.apply_preset(name, _editor_world())
            task.enter_progress_frame(1, "Saving the map")
        warn = (chr(10) + chr(10) + "Warning: " + chr(10).join(r["warnings"])) if r["warnings"] else ""
        _say("warning" if r["warnings"] else "success", "Lighting preset", f"{r['preset']} set up. Report: {r['report']}{warn}" + chr(10) + chr(10) +
             "Bake to see it: WebShip > Bake lighting now.")
    run.__name__ = f"lighting_preset_{name}"
    run.__doc__ = (f"Lighting preset: {p['label']}. Sky {p['hdri']} (Poly Haven, CC0), exposure "
                   f"{p['hdri_exposure']:+.1f}, Twinmotion lamps {p['twinmotion_lights']}. Saved in intake.json "
                   "lighting, re-runs the lighting setup; bake afterwards.")
    globals()[run.__name__] = run
    return run


@_guard
def remove_twinmotion_lighting():
    """Delete the lighting the Twinmotion import brought (lamps, sun, sky light, fog, atmosphere, post-process): all
    but WebShip's own (WS_*). One undo step. The presets then light the map with the sky and WebShip's sun only."""
    from webship import lighting_presets as _lp
    found = _lp.twinmotion_lighting(_editor_world())
    n = len(found["lamps"]) + len(found["environment"])
    if not n:
        _say("info", "Twinmotion lighting", "There is no imported lighting left in this map.")
        return
    names = sorted({a.get_class().get_name() for a in found["lamps"] + found["environment"]})
    if not _ask("Twinmotion lighting", f"Delete {len(found['lamps'])} lamps and {len(found['environment'])} "
                f"other lighting actors ({', '.join(names)})?" + chr(10) + chr(10) +
                "One undo step (Ctrl+Z). A Datasmith reimport would bring them back. Then pick a lighting preset "
                "and bake."):
        return
    with _progress("removing the Twinmotion lighting") as task:
        task.enter_progress_frame(1, f"Deleting {n} actors (one undo step)")
        out = _lp.remove_twinmotion_lighting(_editor_world())
    _say("success", "Twinmotion lighting", f"{len(out)} actors deleted. Pick a lighting preset, then bake.")


@_guard
def bake_lighting_now():
    """Build the lighting of the open map here in the editor (Production quality). A big map can take a while;
    Tools/tm-step.ps1 -Step bake does the same headless with the editor closed."""
    from webship import lighting_presets as _lp
    if not _ask("Bake lighting", "Build the lighting of this map now (Production quality)? The editor stays busy "
                "until it's done."):
        return
    with _progress("baking the lighting (Production quality)") as task:
        task.enter_progress_frame(1, "Building the lighting: the editor is busy until it is done")
        _lp.bake_now("Production")


@_guard
def apply_quest_profile():
    """Set the project up for Quest (XR plugins, Android config, VR template content). Web build unaffected."""
    if not _ask("Set up for Quest", (
            "This changes the project for a Meta Quest 3 build, without changing the web build:\n\n"
            "- .uproject: OpenXR, OpenXRHandTracking and WebShipXR (Windows + Android only)\n"
            "- Config/DefaultEngine.ini: Android packaging settings (Quest, Vulkan, arm64)\n"
            "- Config/DefaultDeviceProfiles.ini: Android texture size caps\n"
            "- Config/Android/*.ini: VR game mode and mobile VR rendering\n"
            "- Content: copies the VR template packs (XRFramework, XRMannequins)\n\n"
            "Run it again at any time; it only rewrites WebShip's own settings. Continue?")):
        return
    with _progress("setting up the project for Quest") as task:
        task.enter_progress_frame(1, "Writing the plugins, config and VR template content")
        result = _config.apply_quest_profile(_project_dir(), None, None, _engine_dir())
    changes = "\n".join(f"- {c}" for c in result.get("changes", [])) or "- nothing (already set up)"
    _say("success", "Set up for Quest", f"Package: {result.get('package_name')}\n\n{changes}\n\n"
         "Restart the editor now (it will offer to compile WebShipXR: answer Yes). "
         "Then: WebShip > Edit variants.json, and WebShip > Set up VR for this map.", modal=True)


@_guard
def edit_variants():
    """Open <Project>/WebShip/variants.json; if missing, write a draft from the open map first."""
    path = _vr.variants_path(_project_dir())
    if not os.path.exists(path):
        world = _editor_world()
        if not _ask("Edit variants.json", (
                f"No variants.json yet. Make a draft from the open map ({_vr.map_path(world)})?\n\n"
                "It lists the 3 largest materials as variant groups and the small meshes as grabbable. "
                "Review it before running Set up VR.")):
            return
        spec = _vr.draft_variants(world)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(spec, f, indent=2)
            f.write("\n")
        unreal.log(f"WebShip: draft written to {path}")
    open_text_file(path)


@_guard
def setup_vr():
    """Apply variants.json to the Quest APK (its variant menu and grabbable objects) and add NavMesh bounds to the open map."""
    path = _vr.variants_path(_project_dir())
    if not os.path.exists(path):
        _say("warning", "Set up VR", "No variants.json yet: use WebShip > Edit variants.json first.")
        return
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    world = _editor_world()
    current = _vr.map_path(world)
    if spec.get("map") and spec["map"] != current:
        _say("warning", "Set up VR", f"variants.json is for {spec['map']}, but the open map is {current}.\n\n"
             "Open that map first, or change \"map\" in variants.json.")
        return
    if not _ask("Set up VR", (
            f"Writes the Quest variant menu and the VR game mode (/Game/WebShip/VR) from variants.json "
            f"({len(spec.get('groups', []))} variant groups, {len(spec.get('grabbable', []))} grabbable patterns).\n\n"
            f"If {current} has no NavMesh bounds yet, adds one (for teleport) and saves the map. Continue?")):
        return
    with _progress("setting up VR for this map") as task:
        task.enter_progress_frame(1, "Writing the variant menu, the VR game mode and the NavMesh")
        summary = _vr.setup_from_spec(spec, world)
    _say("success", "Set up VR", "Done.\n\n" + "\n".join(f"{k}: {v}" for k, v in summary.items()) +
         "\n\nNext: WebShip > Build Quest APK.")


def _build(target: str, config: str, *extra: str) -> subprocess.Popen | None:
    """Save (dialog), then run the build in its own window. None if the save was cancelled."""
    if not _save_before_build():
        return None
    return _open_console(["-Target", target, "-Project", _uproject(), "-Config", config, *extra],
                         f"{target} {config} build")


@_guard
def build_quest_development():
    """Build the Quest APK (Development: logs and console, bigger) in a separate window."""
    _build("Quest", "Development")


@_guard
def build_quest_shipping():
    """Build the Quest APK (Shipping: the one to hand out) in a separate window."""
    _build("Quest", "Shipping")


@_guard
def install_quest():
    """Install the newest APK on the Quest over USB and start it."""
    cfg = _last_quest_config()
    if not cfg:
        _say("warning", "Install on Quest", "No APK yet: build one first.")
        return
    _open_console(["-Target", "Quest", "-Project", _uproject(), "-Config", cfg, "-InstallOnly", "-Launch"],
                  f"install {cfg} APK")


@_guard
def check_quest():
    """Is the headset reachable over USB (developer mode, USB debugging)?"""
    _open_console(["quest-check.cmd"], "Quest connection")


@_guard
def new_from_twinmotion():
    """Pick a Twinmotion project (.tm) or a SketchUp model (.skp): WebShip opens it in Twinmotion for the Datasmith export (one action), then
    creates a new web + Quest project and imports the scene (Tools/tm-intake.ps1)."""
    root = webship_root()
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-File",
           os.path.join(root, "Tools", "tm-intake.ps1")]
    subprocess.Popen(cmd, cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)
    unreal.log("WebShip: started Twinmotion intake in a new window")


@_guard
def import_twinmotion_here():
    """Import a Twinmotion project (.tm) into THIS project: Twinmotion exports it by itself (the export driver), then the
    scene is imported here with the same checks as a new project."""
    from webship import firstrun
    firstrun.import_twinmotion_here()


@_guard
def import_datasmith_here():
    """Import a Datasmith file (.udatasmith) into THIS project, with the same checks, assets and credits as a new project."""
    from webship import firstrun
    firstrun.import_datasmith_here()


@_guard
def import_blender_here():
    """Import a Blender scene (.blend, exported headless by Blender) or an exported .usd/.usdc into THIS project: flattened to
    static meshes with lightmap UVs, saved. Needs Blender 4.2 or newer for a .blend."""
    from webship import firstrun
    firstrun.import_blender_here()


@_guard
def build_web_development():
    """Build the web version (Development: console and stats) and open it in the browser."""
    _build("Web", "Development", "-Serve")


@_guard
def build_web_shipping():
    """Build the web version to publish (Shipping), checked and measured."""
    _build("Web", "Shipping")


@_guard
def play_web():
    """Serve the newest web build locally and open it in the browser."""
    cfg = _last_web_config()
    if not cfg:
        _say("warning", "Play web build", "No web build yet: build one first.")
        return
    _open_console(["-Target", "Web", "-Project", _uproject(), "-Config", cfg, "-ServeOnly"], f"serve web {cfg}")


@_guard
def open_output_folder():
    """Open <Project>/Saved/WebShip (APKs, web builds, logs, reports)."""
    folder = os.path.join(_project_dir(), "Saved", "WebShip")
    os.makedirs(folder, exist_ok=True)
    os.startfile(folder)  # noqa: S606


@_guard
def open_panel():
    """Open the WebShip panel: status of the project, Quest and web builds, and every action as a button."""
    from webship import panel   # lazy: panel imports this module
    panel.open_panel()


def _open_guide_in_panel(lang: str | None) -> None:
    from webship import panel, panel_spec
    panel.open_panel()
    panel.load_guide(lang)          # first: the tab then finds it loaded and keeps the language asked for
    panel._show_page(panel_spec.GUIDE_INDEX)


@_guard
def open_guide():
    """Open the WebShip guide in the panel's Guide page, in the editor's language (English or French, switch at the top)."""
    _open_guide_in_panel(None)


@_guard
def open_guide_fr():
    """Ouvrir le guide WebShip en français (page Guide du panneau ; bouton English en haut pour l'anglais)."""
    _open_guide_in_panel("fr")


@_guard
def open_guide_browser():
    """Open the WebShip guide (English and French) in your web browser, as a page you can keep, print or send."""
    from webship import guide_html
    manuals = guide_html.read_manuals()
    if not manuals:
        _say("error", "Guide", f"The manual is missing from the plugin ({guide_html.MANUAL_DIR}). Reinstall WebShip.")
        return
    folder = os.path.join(_project_dir(), "Saved", "WebShip", "guide")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(guide_html.bilingual_html(manuals, guide_html.editor_language()))
    os.startfile(path)  # noqa: S606


# --------------------------------------------------------------------------------------------- menu

# (section, label, function); the tooltip is the function's docstring.
def rebuild_panel():
    """Rebuild the WebShip panel from its layout (panel_build; resets any restyling done in the UMG designer)."""
    from webship import panel
    panel.rebuild_panel()


@_guard
def rebuild_fx_library():
    """Rebuild the WebShip Niagara library (fire, smoke, water, weather...) in the plugin from the engine's templates."""
    from webship import fx_library
    # The rebuild deletes every library asset first, and EditorAssetLibrary.delete_asset is a force delete: anything
    # still pointing at them would be nulled without a prompt. So refuse up front: an unsaved map (the user's work), or
    # any package outside the library that references it (placed effects normally reference the project copies).
    dirty = [str(p.get_name()) for p in unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages()]
    if dirty:
        _say("error", "Niagara library", "Save or discard the open map first (unsaved: " + ", ".join(dirty) + ").")
        return
    refs = fx_library.library_referencers()
    if refs:
        lines = [f"{a}:\n    " + "\n    ".join(r) for a, r in refs.items()]
        _say("error", "Niagara library", "Not rebuilt: these packages use the plugin's library directly, and a rebuild "
             "would empty them. Run the Effects step on those maps first (it places project copies), or remove the "
             "effects:\n\n" + "\n".join(lines))
        return
    rows = fx_library.plan()
    with _progress("Rebuilding the Niagara library", 2) as task:
        task.enter_progress_frame(1, f"Building {len(rows)} systems from the engine's Niagara templates")
        res = fx_library.build(force=True)
        task.enter_progress_frame(1, "Reading them back")
        checked = fx_library.check()
    bad = [r for r in checked if not r["ok"]]
    if res["failed"] or bad:
        lines = [f"{f['type']}: {f['error']}" for f in res["failed"]] + [f"{r['type']}: {'; '.join(r['why'])}" for r in bad]
        _say("error", "Niagara library", "Some systems did not build:\n\n" + "\n".join(lines))
        return
    _say("success", "Niagara library", f"{len(checked)} systems rebuilt in {fx_library.FX_DIR} (plugin content). The "
         "Effects step copies them into each project (/Game/WebShip/FX) when the library version changes; a project's "
         "own system there is never replaced.")


ENTRIES = [
    ("Three", "Export for three.js / WebXR (and preview)", three_export),
    ("Three", "Preview three.js in the browser", three_preview),
    ("Three", "Preview three.js on Quest (Browser, WebXR)", three_preview_quest),
    ("Three", "Preview three.js on Quest (network, no cable)", three_preview_lan),
    ("Three", "Prepare web site folder (GitHub Pages)...", three_site),
    ("Interact", "Make selected objects grabbable", grab_add_selected),
    ("Interact", "Make selected objects not grabbable", grab_remove_selected),
    ("Interact", "Add variant group from selection (object + materials)", variant_add_from_selection),
    ("Interact", "Undo last grab / variant change", variants_undo),
    ("Interact", "Edit variants.json (rename groups, options, wildcards)", edit_variants),
    ("Setup", "Open WebShip panel", open_panel),
    ("Setup", "New project from Twinmotion / SketchUp...", new_from_twinmotion),
    ("Setup", "Import Twinmotion project into this project...", import_twinmotion_here),
    ("Setup", "Import Datasmith file into this project...", import_datasmith_here),
    ("Setup", "Import Blender scene into this project...", import_blender_here),
    ("Setup", "Prepare the scene (optimize, light, bake)...", prepare_scene),
    ("Setup", "Check setup (doctor)", run_doctor),
    ("Setup", "Rebuild panel (reset design)", rebuild_panel),
    ("Setup", "Rebuild Niagara library", rebuild_fx_library),
    ("Lighting", "Bake audit: what to keep out of the light bake", bake_audit),
    ("Lighting", "Apply bake audit advice", bake_audit_apply),
    ("Lighting", "Open last bake audit report", bake_audit_report),
    ("Lighting", "Equalise lightmap density", density_equalise),
    ("Lighting", "Open lightmap quality report", bake_quality_report),
    ("Lighting", "Open bake report", bake_report_open),
    ("Lighting", "Test bake (headless): copy the command", test_bake_headless),
    *[("Lighting", "Lighting preset: " + __import__("webship.lighting_presets", fromlist=["PRESETS"]).PRESETS[n]["label"],
       _preset_entry(n)) for n in ("day", "clear", "overcast", "golden_hour", "night")],
    ("Lighting", "Remove Twinmotion lighting...", remove_twinmotion_lighting),
    ("Lighting", "Bake lighting now (in the editor)", bake_lighting_now),
    ("Quest", "Set up project for Quest...", apply_quest_profile),
    ("Quest", "Set up VR for this map", setup_vr),
    ("Quest", "Build Quest APK (Development)", build_quest_development),
    ("Quest", "Build Quest APK (Shipping)", build_quest_shipping),
    ("Quest", "Install and launch on Quest", install_quest),
    ("Quest", "Check Quest connection", check_quest),
    ("Web", "Build web (Development) and play", build_web_development),
    ("Web", "Build web (Shipping)", build_web_shipping),
    ("Web", "Play last web build", play_web),
    ("Help", "Open output folder", open_output_folder),
    ("Help", "Open WebShip guide", open_guide),
    ("Help", "Guide WebShip (français)", open_guide_fr),
    ("Help", "Open guide in web browser", open_guide_browser),
]
SECTION_LABELS = {"Three": "three.js / WebXR", "Lighting": "Light baking", "Interact": "Grab and variants",
                  "Setup": "Setup", "Quest": "Meta Quest 3", "Web": "Web", "Help": "Help"}

# The editor's own icons (style set "EditorStyle", which falls back to CoreStyle), one per entry. Every name below was
# checked in Engine/Source/Editor/EditorStyle/Private/StarshipStyle.cpp or Runtime/SlateCore/Private/Styling/
# StarshipCoreStyle.cpp (UE 5.9); Tests/test_menu_style.py holds the same allowlist and fails on any other name.
ICON_SET = "EditorStyle"
ICON_LIGHTS = "PlacementBrowser.Icons.Lights"
ICONS = {
    "three_export": "Icons.Export", "three_preview": "Icons.OpenInBrowser", "three_preview_quest": "Icons.Visibility",
    "three_site": "Icons.Package", "three_preview_lan": "Icons.Visibility", "prepare_scene": "Icons.Play",
    "grab_add_selected": "Icons.Plus", "grab_remove_selected": "Icons.Delete", "variant_add_from_selection": "Icons.Link",
    "variants_undo": "Icons.Refresh", "edit_variants": "Icons.Edit",
    "open_panel": "Icons.Details", "new_from_twinmotion": "Icons.Import",
    "import_twinmotion_here": "Icons.Import", "import_datasmith_here": "Icons.Import", "import_blender_here": "Icons.Import", "run_doctor": "Icons.Tools",
    "rebuild_panel": "Icons.Refresh", "rebuild_fx_library": "Icons.Refresh",
    "bake_audit": "Icons.Audit", "bake_audit_apply": "Icons.Check", "bake_audit_report": "Icons.Documentation",
    "density_equalise": "Icons.Adjust",
    "bake_quality_report": "Icons.Documentation", "bake_report_open": "Icons.Documentation",
    "test_bake_headless": "Icons.Clipboard", "remove_twinmotion_lighting": "Icons.Delete", "bake_lighting_now": "Icons.Play",
    "apply_quest_profile": "Icons.Settings", "setup_vr": "Icons.Adjust", "build_quest_development": "Icons.Tools",
    "build_quest_shipping": "Icons.Package", "install_quest": "Icons.Download", "check_quest": "Icons.Search",
    "build_web_development": "Icons.Tools", "build_web_shipping": "Icons.Package", "play_web": "Icons.Play",
    "open_output_folder": "Icons.FolderOpen", "open_guide": "Icons.Documentation",
    "open_guide_fr": "Icons.Documentation", "open_guide_browser": "Icons.OpenInBrowser",
}
LIGHTING_PRESET_ICON = ICON_LIGHTS      # lighting_preset_<name>
TOOLBAR_MENU = "LevelEditor.LevelEditorToolBar.User"     # the Level Editor toolbar section meant for plugins
TOOLBAR_ICON = "Icons.Package"


def icon_for(fn_name: str) -> str:
    return LIGHTING_PRESET_ICON if fn_name.startswith("lighting_preset_") else ICONS[fn_name]


def _register_toolbar(menus) -> bool:
    """A WebShip button in the Level Editor toolbar that opens the panel. Only logs when the toolbar isn't there."""
    try:
        bar = menus.find_menu(TOOLBAR_MENU)
        if bar is None:
            unreal.log_warning(f"WebShip: toolbar menu {TOOLBAR_MENU} not found, no toolbar button")
            return False
        entry = unreal.ToolMenuEntry(name="WebShip.OpenPanelButton", type=unreal.MultiBlockType.TOOL_BAR_BUTTON)
        entry.set_label("WebShip")
        entry.set_tool_tip("Open the WebShip panel: status, builds and every action as a button.")
        entry.set_icon(ICON_SET, TOOLBAR_ICON)
        entry.set_string_command(unreal.ToolMenuStringCommandType.PYTHON, "",
                                 "import webship.menu; webship.menu.open_panel()")
        bar.add_section("WebShip")
        bar.add_menu_entry("WebShip", entry)
        return True
    except Exception as e:  # noqa: BLE001 - the menu works without the button
        unreal.log_warning(f"WebShip: toolbar button not added ({e!r})")
        return False


def register(parent_name: str = MENU_PARENT) -> bool:
    """Adds the WebShip submenu to the Level Editor menu bar. False when there's no Level Editor (commandlet)."""
    menus = unreal.ToolMenus.get()
    parent = menus.find_menu(parent_name)
    if parent is None:
        return False
    menu = parent.add_sub_menu(parent.get_name(), "", MENU_NAME, "WebShip",
                               "Build this project for Meta Quest 3 (VR) and the web")
    for section in SECTION_LABELS:
        menu.add_section(section, SECTION_LABELS[section])
    icon_failed = False
    for section, label, fn in ENTRIES:
        entry = unreal.ToolMenuEntry(name=f"WebShip.{fn.__name__}", type=unreal.MultiBlockType.MENU_ENTRY)
        entry.set_label(label)
        entry.set_tool_tip((fn.__doc__ or "").strip())
        try:
            entry.set_icon(ICON_SET, icon_for(fn.__name__))
        except Exception as e:  # noqa: BLE001 - an icon is decoration: never lose the entry over it
            if not icon_failed:
                unreal.log_warning(f"WebShip: menu icons not set ({e!r})")
            icon_failed = True
        entry.set_string_command(unreal.ToolMenuStringCommandType.PYTHON, "",
                                 f"import webship.menu; webship.menu.{fn.__name__}()")
        menu.add_menu_entry(section, entry)
    if parent_name == MENU_PARENT:        # the test registers on a stand-in parent: no toolbar there
        _register_toolbar(menus)
    menus.refresh_all_widgets()
    return True
