"""WebShip panel: a dockable editor tab with the project's Quest/web status and the WebShip actions.

The tab is the Editor Utility Widget /WebShip/EUW_WebShip (layout: panel_spec.py, built once by panel_build.py; restyle
it in the UMG designer, keeping the widget names in panel_build.NAMES). Colours are editor style tokens (webship.style),
so the tab follows the editor theme; the style pass runs on every open. This module fills it in and wires its buttons; the actions are the same functions as the
WebShip menu (menu.py). Nothing here blocks the editor: the setup checks and the headset check run in threads, the
builds in their own windows.

State shown comes from files (collect_files: pure Python, testable headless) and from doctor() (thread).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

import unreal

from webship import area as _area
from webship import doctor as _doctor
from webship import guided as _guided
from webship import guide_html as _guide
from webship import menu as _menu
from webship import panel_build as _pb
from webship import panel_gpu as _pg
from webship import panel_lighting as _pl
from webship import panel_spec as _spec
from webship import prepare as _prepare
from webship import style as _style
from webship import three as _three
from webship import testbake as _testbake

FILES_EVERY_S = 2.0      # re-read build outputs / config files
QUEST_EVERY_S = 10.0     # adb devices
LOOK_EVERY_S = 1.0       # is the tab open? (it can be restored by the editor layout at start)

# state -> editor colour token (AccentGreen / AccentYellow / AccentRed / Foreground at 60 %), resolved in the theme
STATE_COLORS = _spec.STATE_COLORS
CHECK, CROSS = "✓", "✗"

_S: dict = {
    "widget": None, "bp": None, "tick": None, "last_look": 0.0, "last_files": 0.0, "last_quest": 0.0,
    "doctor": None, "doctor_busy": False, "quest": None, "quest_busy": False, "dirty": True,
    "files": None, "build": None, "guide_loaded": False, "error_logged": False,
    "light": {},         # the Lighting card: "custom" (a .hdr picked), "exposure_shown" (the box as filled), "init"
    "ph": None,          # the Poly Haven gallery: {"server", "gallery", "project", "choices", "tick"} (_polyhaven_open)
    "gpu": None,         # the Bake card's GPU Lightmass settings: {"quality", "backend", "prof", "own"} (_gpu_init)
    "tab": 0,            # the tab shown (an index into panel_spec.TABS); kept for the session, so a re-bind restores it
    "bound": {},   # widget name -> (button wrapper, callable): kept so a GC can't unbind the clicks (see _bind)
    "rebinds": 0,  # times _tick found a lost binding and bound again (Tools/test-ui.ps1 requires 0)
}


# ============================================================================================ state from files

def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _ini_value(path: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}=(.*)$", _read(path), re.M)
    return m.group(1).strip() if m else None


def _newest(folder: str, pattern: str) -> str | None:
    best = None
    for dirpath, _dirs, files in os.walk(folder):
        for f in files:
            if re.search(pattern, f):
                p = os.path.join(dirpath, f)
                if best is None or os.path.getmtime(p) > os.path.getmtime(best):
                    best = p
    return best


def when(t: float | None) -> str:
    if not t:
        return "-"
    lt = time.localtime(t)
    return time.strftime("today %H:%M" if time.strftime("%Y%m%d", lt) == time.strftime("%Y%m%d") else "%d/%m %H:%M", lt)


def _json_file(path: str) -> dict:
    try:
        return json.loads(_read(path)) or {}
    except ValueError:
        return {}


def collect_bake(project_dir: str) -> dict:
    """The Audits & Baking tab's facts, from files only: intake.json "steps"."audit" (else the report's Findings line),
    "bake_last", "bakereport" (oracle) and "testbake_gate", the highest reports/testbake/<n>.json, and the first
    paragraph of reports/bake_quality.md."""
    web = os.path.join(project_dir, "WebShip")
    reports = os.path.join(web, "reports")
    intake = _json_file(os.path.join(web, "intake.json"))
    out: dict = {"audit": None, "bake": None, "test": None, "quality": None, "oracle": None, "gate": None}
    steps = intake.get("steps") or {}
    a = steps.get("audit")
    audit_md = _read(os.path.join(reports, "bake_audit.md"))
    m = re.search(r"^Findings: (.*)$", audit_md, re.M)
    if a:
        out["audit"] = {"done": a.get("done"), "applied": a.get("applied"), "sev": a.get("remaining_by_severity") or {},
                        "fails": len(a.get("fails") or [])}
    elif m:                       # the menu's Bake audit writes the report but not the step record
        sev = {k: int(n) for n, k in re.findall(r"(\d+) (\w+)", m.group(1))}
        out["audit"] = {"done": when(os.path.getmtime(os.path.join(reports, "bake_audit.md"))), "applied": None,
                        "sev": sev, "fails": sev.get("fail", 0)}
    out["bake"] = intake.get("bake_last") or None
    o = steps.get("bakereport")              # bake_log: meshes the engine warned on that the audit did not handle
    if o:
        out["oracle"] = {"left": o.get("oracle_left"), "names": o.get("oracle_names") or [],
                         "source": o.get("oracle_source")}
    g = steps.get("testbake_gate")           # bake_gate: the measured gate's verdict (opt-in step)
    if g:
        out["gate"] = {"done": g.get("done"), "passed": bool(g.get("passed")), "reasons": g.get("reasons") or []}
    runs = _testbake.run_numbers(project_dir)
    if runs:
        run = _json_file(os.path.join(_testbake.runs_dir(project_dir), f"{runs[-1]}.json"))
        try:
            line = _testbake.summary_line(run)
        except (KeyError, TypeError):
            line = f"{run.get('quality', '?')}"
        out["test"] = {"n": runs[-1], "time": run.get("time"), "line": line}
    q = _read(os.path.join(reports, "bake_quality.md"))
    if q:
        para = []
        for ln in q.splitlines():
            if ln.startswith("#") or not ln.strip():
                if para:
                    break
                continue
            para.append(ln.strip())
        out["quality"] = " ".join(para)[:300] or "report written"
    return out


def collect_lighting(project_dir: str) -> dict:
    """The Lighting card's facts: intake.json "lighting" (what the user and the last setup set) and the Twinmotion
    inventory (its sky, its date and site). Files only."""
    intake = _json_file(os.path.join(project_dir, "WebShip", "intake.json"))
    inv = (intake.get("twinmotion") or {}).get("inventory")
    return {"keys": intake.get("lighting") or {}, "inventory": inv if isinstance(inv, dict) else None}


def collect_files(project_dir: str) -> dict:
    """Everything the panel shows that comes from files. No editor calls: safe in tests and threads."""
    uprojects = [f for f in os.listdir(project_dir) if f.endswith(".uproject")]
    name = os.path.splitext(uprojects[0])[0] if uprojects else os.path.basename(project_dir)
    try:
        uproject = json.loads(_read(os.path.join(project_dir, uprojects[0]))) if uprojects else {}
    except ValueError:
        uproject = {}
    plugins = {p.get("Name"): p for p in uproject.get("Plugins", [])}
    default_map = _ini_value(os.path.join(project_dir, "Config", "DefaultEngine.ini"), "GameDefaultMap") or ""
    out = {
        "name": name,
        "map": re.sub(r"\.[^/]+$", "", default_map),
        "quest_profile": "WebShipXR" in plugins and "webship-managed" in _read(
            os.path.join(project_dir, "Config", "Android", "AndroidEngine.ini")),
        "cpp": bool(uproject.get("Modules")),
        "variants": None, "vr_applied": None, "apk": None, "web": None,
        "three": _three.status(project_dir),
        "bake": collect_bake(project_dir),
        "lighting": collect_lighting(project_dir),
        "start": None,
    }
    intake = _json_file(os.path.join(project_dir, "WebShip", "intake.json"))
    out["start"] = _guided.facts(intake, _prepare.read(project_dir), out["three"], bool(intake.get("bake_last")))

    vpath = os.path.join(project_dir, "WebShip", "variants.json")
    if os.path.exists(vpath):
        try:
            spec = json.loads(_read(vpath))
            out["variants"] = {"groups": len(spec.get("groups", [])), "grabbable": len(spec.get("grabbable", [])),
                               "mtime": os.path.getmtime(vpath)}
        except ValueError as e:
            out["variants"] = {"error": f"variants.json is not valid JSON ({e})", "mtime": os.path.getmtime(vpath)}
        gm = os.path.join(project_dir, "Content", "WebShip", "BP_WebShipXRGameMode.uasset")
        out["vr_applied"] = os.path.exists(gm) and os.path.getmtime(gm) >= out["variants"]["mtime"] - 1

    saved = os.path.join(project_dir, "Saved", "WebShip")
    for cfg in ("Development", "Shipping"):
        apk = _newest(os.path.join(saved, f"Quest-{cfg}"), r"\.apk$")
        if apk:
            item = {"config": cfg, "path": apk, "mb": os.path.getsize(apk) / 2**20, "mtime": os.path.getmtime(apk)}
            out.setdefault("apks", {})[cfg] = item
            if out["apk"] is None or item["mtime"] > out["apk"]["mtime"]:
                out["apk"] = item
        index = os.path.join(saved, f"Web-{cfg}", "Wasm", "index.html")
        if os.path.exists(index):
            report = _read(os.path.join(saved, f"Web-{cfg}", "WebShipReport.txt"))
            m = re.search(r"([\d.]+) MB downloaded", report)
            item = {"config": cfg, "mtime": os.path.getmtime(index), "mb": float(m.group(1)) if m else None,
                    "no_vr": True if "OK: no never-cook" in report else (False if "FAIL: never-cook" in report else None),
                    "stage_ok": True if "check_stage.py: passed" in report else (False if "check_stage.py: FAILED" in report else None)}
            out.setdefault("webs", {})[cfg] = item
            if out["web"] is None or item["mtime"] > out["web"]["mtime"]:
                out["web"] = item
    return out


# ============================================================================================ doctor summaries

def _worst(checks: list[dict]) -> str:
    order = {"ok": 0, "warn": 1, "fail": 2}
    return max((c["status"] for c in checks), key=lambda s: order.get(s, 0), default="unknown")


def headset_label(adb_detail: str) -> str:
    """'192.168.0.10:5555 device product:eureka model:Quest_3 ...' -> 'Quest 3 over Wi-Fi (192.168.0.10)' (F10)."""
    labels = []
    for dev in adb_detail.split(";"):
        parts = dev.split()
        if not parts:
            continue
        serial = parts[0]
        model = next((p.split(":", 1)[1] for p in parts if p.startswith("model:")), "headset").replace("_", " ")
        ip = re.match(r"^(\d+\.\d+\.\d+\.\d+):\d+$", serial)
        labels.append(f"{model} over Wi-Fi ({ip.group(1)})" if ip else f"{model} over USB")
    return ", ".join(labels) or adb_detail


WEB_TOOLS = ("three.js: packages", "three.js: KTX-Software", "three.js: Open Image Denoise")   # what setup-pc.ps1 fetches


def setup_groups(doctor: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """doctor()'s checks by what they are needed for: the WebXR export, the Unreal web build, the Quest app."""
    project = {c["name"]: c for c in doctor.get("project", [])}
    web = doctor.get("web", [])
    pick = lambda *names: [project[n] for n in names if n in project]
    webxr = [c for c in web if c["name"] != "EMSDK"] + pick("project", "WebShip entry")
    unreal_web = pick("C++ module", "TargetPlatforms Wasm", "XR plugins web-safe") + [c for c in web if c["name"] == "EMSDK"]
    quest = pick("C++ module", "TargetPlatforms Android") + [c for c in doctor.get("android", []) if c["name"] != "Quest (adb)"]
    return webxr, unreal_web, quest


def missing_web_tools(doctor: dict | None) -> list[str]:
    return [c["name"].split(": ", 1)[1] for c in (doctor or {}).get("web", []) if c["name"] in WEB_TOOLS and c["status"] != "ok"]


def _setup_row(checks: list[dict], optional: bool) -> tuple[str, str]:
    bad = [c for c in checks if c["status"] != "ok"]
    if not checks:
        return "unknown", "not checked"
    if not bad:
        return "ok", "Ready"
    if optional and not any(c["name"] == "XR plugins web-safe" for c in bad):
        # a project nobody set up for the Unreal builds has no problem: grey, never red (WebXR needs none of it)
        return "unknown", "Optional, not set up. WebXR doesn't need it"
    worst = _worst(checks)
    first = next(c for c in bad if c["status"] == worst)
    more = f" (+{len(bad) - 1} more: Details)" if len(bad) > 1 else ""
    word = "Blocks builds" if worst == "fail" else "Warning"               # not by colour alone (F11)
    return worst, f"{word}: {first['name']}: {first['detail']}{more}"


def summarize(doctor: dict | None, quest: dict | None) -> list[tuple[str, str]]:
    """(status, detail) for the 4 setup rows: WebXR export, Unreal web build, Quest app, Quest headset."""
    if doctor is None:
        rows = [("unknown", "checking...")] * 3
    elif "error" in doctor:
        rows = [("fail", f"check failed: {doctor['error']}")] * 3
    else:
        # without a C++ module neither Unreal build was ever set up here: both are optional
        optional = any(c["name"] == "C++ module" and c["status"] != "ok" for c in doctor.get("project", []))
        webxr, unreal_web, quest_app = setup_groups(doctor)
        rows = [_setup_row(webxr, False), _setup_row(unreal_web, optional), _setup_row(quest_app, optional)]
        if quest is None:
            quest = next((c for c in doctor.get("android", []) if c["name"] == "Quest (adb)"), None)
    if quest is None:
        rows.append(("unknown", "checking..."))
    elif quest["status"] == "ok":
        rows.append(("ok", "Connected: " + headset_label(quest["detail"])))
    else:
        rows.append(("warn", quest["detail"][:1].upper() + quest["detail"][1:]))
    return rows


# ============================================================================================ threads

def _paths() -> tuple[str, str]:
    return _menu._project_dir(), _menu._engine_dir()


def run_doctor_async() -> None:
    if _S["doctor_busy"]:
        return
    _S["doctor_busy"], _S["doctor"], _S["quest"], _S["dirty"] = True, None, None, True
    project_dir, engine_dir = _paths()

    def work():
        try:
            result = _doctor.doctor(project_dir, engine_dir, check_device=True)
        except Exception as e:  # noqa: BLE001 - shown in the panel
            result = {"error": repr(e)}
        _S["doctor"], _S["doctor_busy"], _S["dirty"] = result, False, True
        _S["last_quest"] = time.time()

    threading.Thread(target=work, name="WebShipDoctor", daemon=True).start()


def _poll_quest_async() -> None:
    if _S["quest_busy"] or _S["doctor_busy"]:
        return
    sdk = _doctor._user_env("ANDROID_HOME")
    if not sdk:
        return
    adb = os.path.join(sdk, "platform-tools", "adb.exe")
    _S["quest_busy"] = True

    def work():
        try:
            from pathlib import Path
            _S["quest"] = _doctor.check_quest(Path(adb))
        except Exception as e:  # noqa: BLE001
            _S["quest"] = {"name": "Quest (adb)", "status": "warn", "detail": f"adb failed: {e!r}"}
        _S["quest_busy"], _S["dirty"] = False, True

    threading.Thread(target=work, name="WebShipQuest", daemon=True).start()


# ============================================================================================ UI helpers

def _w(name: str):
    w = _S["widget"]
    return w.find_child_widget_by_name(name) if w is not None else None


def _set_text(name: str, text: str, state: str | None = None) -> None:
    """Set a text; with a state (ok / warn / fail / unknown) or a colour token, colour it from the editor style."""
    t = _w(name)
    if t is None:
        return
    t.set_text(unreal.Text(text))
    if state is not None:
        t.set_color_and_opacity(_pb.slate_color(STATE_COLORS.get(state, state)))


def _set_button(name: str, enabled: bool, tip: str) -> None:
    b = _w(name)
    if b is not None:
        b.set_is_enabled(enabled)
        b.set_tool_tip_text(unreal.Text(tip))


def _combo(name: str, default: str = "Shipping") -> str:
    c = _w(name)
    return (c.get_selected_option() if c is not None else "") or default


def _text(name: str) -> str:
    t = _w(name)
    return str(t.get_text()).strip() if t is not None else ""


def _lp():
    from webship import lighting_presets      # imports unreal's lighting classes: only when the card is used
    return lighting_presets


def _light_init(files: dict | None = None) -> None:
    """Fill the Lighting card from the intake: the combos' options and selections, the two boxes. On bind and after
    Apply only: refresh_ui runs every tick and must not overwrite what the user is choosing."""
    lt = (files or {}).get("lighting") or {}
    lp = _lp()
    init = _pl.initial(lt.get("keys"), lt.get("inventory"), lp.PRESETS, _menu._project_dir())
    _S["light"] = {"custom": init["custom"], "exposure_shown": init["exposure"], "init": init}
    for name, options, selected in (("LightSky", init["sky_options"], init["sky"]),
                                    ("LightBackdrop", init["backdrop_options"], init["backdrop"]),
                                    ("LightSun", init["sun_options"], init["sun"])):
        c = _w(name)
        if c is None:
            continue
        c.clear_options()
        for o in options:
            c.add_option(o)
        c.set_selected_option(selected)
    for name, value in (("LightExposure", init["exposure"]), ("LightRotation", init["rotation"])):
        t = _w(name)
        if t is not None:
            t.set_text(unreal.Text(value))


def _lightmap_mb(bl: dict) -> str:
    """"14 MB", or "n/a (GPU)": GPU Lightmass logs no lightmap texture memory line (bake_log), which is not unknown."""
    if bl.get("lightmap_mb") is not None:
        return f"{bl['lightmap_mb']} MB"
    return "n/a (GPU)" if bl.get("backend") == "gpu" else "? MB"


def _bake_rows(bl: dict | None, oracle: dict | None) -> None:
    """The last bake's key / value rows (Audits & Baking tab): what bake_log recorded, one fact per row."""
    if not bl:
        for key, _label in _spec.BAKE_ROWS:
            _set_text(f"Bake{key}Value", "-", "unknown")
        return
    secs, built, uv = bl.get("lightmass_seconds"), bl.get("built_data_bytes"), bl.get("uv_meshes") or 0
    worst = bl.get("worst_overlap_pct")
    _set_text("BakeLightmassValue", "unknown" if secs is None else f"{secs / 60:.0f} min", "ok" if secs else "unknown")
    _set_text("BakeMapsValue", f"{bl.get('meshes', '?')} meshes · {_lightmap_mb(bl)} of lightmap textures")
    _set_text("BakeBuiltValue", "not found" if not built else f"{built / 2**20:.0f} MB", "unknown" if not built else "ok")
    _set_text("BakeUvValue", "no UV warnings" if not uv else f"{uv} mesh(es) with overlap warnings" +
              ("" if worst is None else f", worst {worst:g} %"), "ok" if not uv else "warn")
    if not oracle:
        _set_text("BakeOracleValue", "no bake report yet", "unknown")
    elif oracle.get("left") is None and oracle.get("source") == "n/a":
        # GPU Lightmass logs no overlap warnings (bake_log): there is no oracle, which is not the same as "none left"
        _set_text("BakeOracleValue", "n/a (GPU Lightmass logs no overlap warnings)", "unknown")
    else:
        left = oracle.get("left") or 0
        names = oracle.get("names") or []
        _set_text("BakeOracleValue", "none left" if not left else
                  f"{left} left: " + ", ".join(names[:5]) + (" ..." if len(names) > 5 else ""), "ok" if not left else "warn")


def _light_choices() -> dict:
    """The Lighting card as it is now. backdrop None: a panel built before the Backdrop combo (Rebuild panel adds it),
    so "backdrop_mode" stays as the intake has it."""
    bd = _w("LightBackdrop")
    return {"sky": _combo("LightSky", ""), "sun": _combo("LightSun", ""), "exposure": _text("LightExposure"),
            "exposure_shown": (_S["light"] or {}).get("exposure_shown", ""), "rotation": _text("LightRotation"),
            "backdrop": (bd.get_selected_option() or None) if bd is not None else None}


def light_apply() -> None:
    """Apply lighting: the Lighting card's choices -> the intake "lighting" keys (panel_lighting.plan: the existing
    rules decide, a combination they cannot give is refused with the reason) -> the same save-and-run path as the
    menu's presets (lighting_presets.apply_lighting: one undo step, the map saved) -> a toast -> the card re-read.
    Sky "Poly Haven...": the gallery opens first (_polyhaven_open), and its choice comes back through _polyhaven_tick."""
    lp = _lp()
    project = _menu._project_dir()
    files = collect_files(project)
    lt = files.get("lighting") or {}
    ch = _light_choices()
    sky, sun = ch["sky"], ch["sun"]
    if sky == _pl.POLYHAVEN_NEW:
        _polyhaven_open(ch)
        return
    custom = (_S["light"] or {}).get("custom")
    if sky == _pl.CUSTOM_NEW:
        start = os.path.dirname(custom) if custom else os.path.join(project, "WebShip")
        custom = _pl.pick_file("WebShip: choose an HDRI (.hdr)", start)
        if not custom:
            _menu._say("info", "Lighting", "No file chosen: the lighting is unchanged.")
            return
        _S["light"]["custom"] = custom
    new, why = _pl.plan(lt.get("keys"), lt.get("inventory"), lp.PRESETS, sky, sun, ch["exposure"],
                        ch["exposure_shown"], ch["rotation"], custom, project, backdrop=ch["backdrop"])
    if new is None:
        _menu._say("warning", "Lighting", why)
        return
    _run_lighting(new, sky, project)


def _run_lighting(new: dict, sky: str, project: str) -> bool:
    """The intake "lighting" `new` saved and the lighting step run (lighting_presets.apply_lighting), the card re-read,
    a toast. False (and a warning, nothing changed) when a custom file's sun cannot be found."""
    lp = _lp()
    kind, path = _pl.sky_kind(new, lp.PRESETS)
    if kind == "custom":                 # a picked file has no sun file yet: made here, or said why it cannot be
        from webship import hdri
        try:
            hdri.ensure_sidecar(hdri.resolve_hdr(path, project))
        except RuntimeError as e:
            _menu._say("warning", "Lighting", f"The lighting is unchanged. {e}")
            return False
    warn = []
    p = lp.PRESETS.get(new.get("preset"))
    if p and p["twinmotion_lights"] == "on" and not lp.twinmotion_lighting(_menu._editor_world())["lamps"]:
        warn.append("this preset expects the Twinmotion lamps, but the map has none (removed?): only the night sky lights it")
    with _menu._progress(f"lighting: {sky}", 2) as task:
        task.enter_progress_frame(1, "Setting up the sky, sun and lamps")
        r = lp.apply_lighting(new, _menu._editor_world(), warn, sky)
        task.enter_progress_frame(1, "Saving the map")
    after = collect_files(project)
    _light_init(after)
    lt = after.get("lighting") or {}
    now = _pl.describe(lt.get("keys"), lt.get("inventory"), lp.PRESETS)
    extra = ("\n\nWarning: " + "\n".join(warn)) if warn else ""
    _menu._say("warning" if warn else "success", "Lighting", f"{now}\nReport: {r['report']}{extra}\n\n"
               "Bake to see it: WebShip > Bake lighting now.")
    return True


# ============================================================================================ Poly Haven gallery

def _polyhaven_open(choices: dict) -> None:
    """Sky "Poly Haven..." + Apply lighting: start the gallery (webship/polyhaven_gallery.py: a local page and server,
    the download in a worker thread) and show it in the panel's web browser (the Guide tab's), else in the system
    browser. The card's other choices (sun, exposure, rotation, backdrop) are kept for when an HDRI is chosen."""
    from webship import hdri
    from webship import polyhaven_gallery as phg
    project = _menu._project_dir()
    st = _S["ph"]
    if st is not None and st["project"] != project:          # another project opened: a fresh gallery
        st["server"].stop()
        st = _S["ph"] = None
    if st is None:
        gallery = phg.Gallery(project, os.path.join(project, "Saved", "WebShip"), sidecar=hdri.ensure_sidecar)
        try:
            server = phg.Server(gallery)
        except OSError as e:
            _menu._say("warning", "Lighting", f"The Poly Haven gallery could not start a local server ({e}).")
            return
        st = _S["ph"] = {"server": server, "gallery": gallery, "project": project, "tick": None}
    st["choices"] = dict(choices)
    if st["tick"] is None:
        st["tick"] = unreal.register_slate_post_tick_callback(_polyhaven_tick)
    browser = _w("GuideBrowser")
    if browser is not None:
        _S["guide_loaded"] = True                              # _show_page must not load the guide over the gallery
        _show_page(_spec.GUIDE_INDEX)
        browser.load_url(st["server"].url)
        where = "in the Guide tab"
    else:
        import webbrowser
        webbrowser.open(st["server"].url)
        where = "in your web browser"
    _menu._say("info", "Lighting", f"Poly Haven gallery open {where}: click an HDRI to download it (1k / 2k / 4k) and "
               "apply it with the card's sun, exposure, rotation and backdrop.")


def _polyhaven_tick(_delta: float) -> None:
    """On the game thread: a download the gallery finished (polyhaven_gallery.Gallery.ready) -> the intake and the
    lighting run (_polyhaven_apply) -> the answer back to the page (finish)."""
    st = _S["ph"]
    if st is None:
        return
    try:
        item = st["gallery"].ready.get_nowait()
    except Exception:  # noqa: BLE001 - queue.Empty: nothing chosen yet
        return
    try:
        ok, msg = _polyhaven_apply(item, st.get("choices") or {})
    except Exception as e:  # noqa: BLE001 - the page must hear about it, and the editor log too
        ok, msg = False, f"Applying it failed: {type(e).__name__}: {e}"
        unreal.log_error(f"WebShip Poly Haven: {msg}")
    st["gallery"].finish(item["seq"], ok, msg)
    if ok:
        _S["guide_loaded"] = False                             # the Guide tab shows the guide again next time
        _show_page(_spec.TAB_BUTTONS.index("TabBake"))


def _polyhaven_apply(item: dict, ch: dict) -> tuple:
    """(ok, message): the downloaded HDRI as the sky (panel_lighting.plan with its Poly Haven record), with the card's
    sun; a sun the rules cannot give with it (the date's sun without a site) falls back to the HDRI's own."""
    lp = _lp()
    project = _menu._project_dir()
    lt = collect_files(project).get("lighting") or {}
    args = (lt.get("keys"), lt.get("inventory"), lp.PRESETS, _pl.POLYHAVEN_NEW)
    kw = dict(custom_path=item["rel"], project_dir=project, backdrop=ch.get("backdrop"), polyhaven=item["record"])
    rest = (ch.get("exposure", ""), ch.get("exposure_shown", ""), ch.get("rotation", ""))
    new, why = _pl.plan(*args, ch.get("sun") or _pl.SUN_HDRI, *rest, **kw)
    if new is None:
        new, why = _pl.plan(*args, _pl.SUN_HDRI, *rest, **kw)
    if new is None:
        return False, why
    label = _pl.custom_label(item["rel"], item["record"])
    if not _run_lighting(new, label, project):
        return False, "The sun of the HDRI could not be found: the lighting is unchanged (see the editor)."
    return True, f"{label} applied. Bake to see it (Bake lighting)."


def _build_running() -> bool:
    b = _S["build"]
    return bool(b) and b["proc"].poll() is None and not _build_output_newer(b)


def _build_output_newer(b: dict) -> bool:
    files = _S["files"] or {}
    if b["target"] == "Three":
        report = os.path.join(_three.out_dir(_menu._project_dir()), "export.json")   # written when the export ends
        return os.path.exists(report) and os.path.getmtime(report) > b["started"]
    item = (files.get("apks" if b["target"] == "Quest" else "webs") or {}).get(b["config"])
    return bool(item) and item["mtime"] > b["started"]


def refresh_ui() -> None:
    """Write the current state into the tab. Main thread only."""
    if _S["widget"] is None:
        return
    f = _S["files"] or collect_files(_menu._project_dir())
    _S["files"] = f
    xr_loaded = hasattr(unreal, "WebShipVariantSet")

    _set_text("VersionText", "v" + __import__("webship").__version__)
    _set_text("ProjectText", f["name"])
    _set_text("MapText", f"Map: {f['map']} (game default map)" if f["map"] else "Map: no Game Default Map set")

    for i, (status, detail) in enumerate(summarize(_S["doctor"], _S["quest"])):
        _set_text(f"Dot{i}", "●", status if status in STATE_COLORS else "unknown")
        _set_text(f"Detail{i}", detail)
    quest_ok = (_S["quest"] or {}).get("status") == "ok" or (
        _S["quest"] is None and any(c["name"] == "Quest (adb)" and c["status"] == "ok"
                                    for c in (_S["doctor"] or {}).get("android", [])))

    # ---- Start tab
    st = f.get("start")
    if st:
        for key, (state, text) in _guided.rows(st).items():
            _set_text(f"St{key}Text", text, state)
        for name, (enabled, tip) in _guided.buttons(st).items():
            _set_button(name, enabled, tip)

    # ---- three.js card
    t = f.get("three") or {}
    if not t.get("exported"):
        _set_text("ThreeText", "Not exported yet: Export + preview (the map must be baked)", "warn")
        _set_text("ThreeDetailText", "")
    else:
        sc = t["files"].get("scene_c") or t["files"].get("scene_c.glb") or t["files"].get("scene.glb")
        size = f"{sc['mb']:.0f} MB scene" + ("" if t["compressed"] else " (not compressed)") if sc else "no lit scene"
        bad = t.get("ok") is False
        stale = t.get("stale") and not bad
        head = ("Export FAILED (" + ", ".join(t["failed"]) + ")" if bad else
                "Out of date: the map was saved after this export" if stale else "Last export")
        text = f"{head} · {size} · {when(t['mtime'])}" + (" · Export again to update" if stale else "")
        _set_text("ThreeText", text, "fail" if bad else "warn" if stale or not t["compressed"] else "ok")
        bits = []
        if t.get("map"):
            bits.append(t["map"].rsplit("/", 1)[-1])
        if t.get("groups") or t.get("grabbable"):
            bits.append(f"{t['groups']} variant groups · {t['grabbable']} grabbable patterns")
        if t.get("site"):
            bits.append("site folder ready")
        _set_text("ThreeDetailText", " · ".join(bits))

    # ---- Lighting card: what the last setup used (the combos are filled by _light_init, not here)
    lt = f.get("lighting") or {}
    keys = lt.get("keys") or {}
    if keys.get("sun_source") or keys.get("hdri") or keys.get("preset"):
        _set_text("LightCurrentValue", _pl.describe(keys, lt.get("inventory"), _lp().PRESETS),
                  "ok" if keys.get("sun_source") else "unknown")
    else:
        _set_text("LightCurrentValue", ("Automatic backdrop" if _pl.sky_kind(keys, _lp().PRESETS)[0] == "auto"
                                        else "Engine sky") + ", no lighting setup run yet", "unknown")

    # ---- Bake card
    bk = f.get("bake") or {}
    au, bl, tb = bk.get("audit"), bk.get("bake"), bk.get("test")
    if not au:
        _set_text("BakeAuditText", "Last audit: none yet (Run bake audit, or step audit)", "unknown")
    else:
        sev = au["sev"]
        fixes = "" if au["applied"] is None else f"{au['applied']} fixes applied · "
        _set_text("BakeAuditText", f"Last audit {au['done']}: {fixes}{sev.get('warn', 0)} warn · {sev.get('info', 0)} info · "
                  f"{au['fails']} to fix in the source",
                  "fail" if au["fails"] else "warn" if sev.get("warn") else "ok")
    if not bl:
        _set_text("BakeLastText", "Last bake: none yet", "unknown")
    else:
        secs = bl.get("lightmass_seconds")
        lm = "Lightmass time unknown" if secs is None else f"Lightmass {secs / 60:.0f} min"
        uv = bl.get("uv_meshes") or 0
        _set_text("BakeLastText", f"Last bake {bl.get('done', '-')}: {bl.get('result') or 'no result'} · {lm} · "
                  f"{bl.get('meshes', '?')} meshes · {_lightmap_mb(bl)} lightmaps · {uv} mesh(es) with UV warnings",
                  "ok" if bl.get("result") == "success" and not uv else "warn" if bl.get("result") == "success"
                  else "fail")
    _bake_rows(bl, bk.get("oracle"))
    gt = bk.get("gate")
    if not gt:
        _set_text("BakeGateValue", "none yet (opt-in: intake lighting.bake_gate = measured)", "unknown")
    else:
        why = "" if gt["passed"] or not gt["reasons"] else ": " + gt["reasons"][0]
        _set_text("BakeGateValue", f"{'PASS' if gt['passed'] else 'FAIL'} ({gt.get('done') or '-'}){why}",
                  "ok" if gt["passed"] else "fail")
    _set_text("BakeTestText", "Last test bake: none yet (Test bake, headless: copy the command)" if not tb else
              f"Test bake {tb['n']} ({tb.get('time') or '-'}): {tb['line']}", "unknown" if not tb else "ok")
    _set_text("BakeQualityText", "Lightmap quality: " + (bk.get("quality") or
              "no report yet (export the bake, then score it: step audit / export-all)"))

    # ---- Quest card
    if not f["quest_profile"]:
        _set_text("QuestProfileText", "Quest app: not set up (optional, WebXR doesn't need it)", "unknown")
    elif not xr_loaded:
        _set_text("QuestProfileText", "Set up for Quest: restart the editor (compiles WebShipXR)", "warn")
    else:
        _set_text("QuestProfileText", f"Project set up for Quest {CHECK}", "ok")
    v = f["variants"]
    if v is None:
        _set_text("QuestVrText", "Grab and variants: no variants.json yet (Edit variants.json makes a draft)", "warn")
    elif "error" in v:
        _set_text("QuestVrText", "variants.json: " + v["error"], "fail")
    elif f["vr_applied"]:
        _set_text("QuestVrText", f"Grab and variants in the APK: {v['groups']} groups · {v['grabbable']} grabbable patterns {CHECK}", "ok")
    else:
        _set_text("QuestVrText", f"Grab and variants: {v['groups']} groups · {v['grabbable']} grabbable patterns, "
                                 "changed, press Set up VR", "warn")
    apk = f["apk"]
    _set_text("QuestLastText", f"{apk['config']} · {apk['mb']:.0f} MB · {when(apk['mtime'])}" if apk else "none yet")

    # ---- Web card
    web = f["web"]
    if web:
        size = f"{web['mb']:.0f} MB download" if web["mb"] else "size unknown"
        _set_text("WebLastText", f"{web['config']} · {size} · {when(web['mtime'])}")
        marks = []
        for key, label in (("stage_ok", "stage check"), ("no_vr", "no VR content")):
            if web[key] is not None:
                marks.append(f"{CHECK if web[key] else CROSS} {label}")
        bad = web["stage_ok"] is False or web["no_vr"] is False
        _set_text("WebChecksText", " · ".join(marks) or "(built before WebShip checks)",
                  "fail" if bad else "ok" if marks else "unknown")
    else:
        _set_text("WebLastText", "none yet")
        _set_text("WebChecksText", "")

    # ---- Buttons
    running = _build_running()
    busy_tip = "A build is running in its own window."
    profile_ready = f["quest_profile"] and xr_loaded
    _set_button("BtnSetupVr", profile_ready and v is not None and "error" not in (v or {}),
                "Apply variants.json to the Quest APK (variant menu, grabbable objects) and add NavMesh bounds to the map."
                if profile_ready and v else "Needs: Set up project for Quest (and an editor restart), then Edit variants.json.")
    _set_button("BtnEditVr", True, "Open variants.json: rename groups and options, edit wildcards (a draft is made "
                "from the open map if missing). Used by three.js and the Quest APK.")
    can_apk = f["quest_profile"] and f["cpp"]
    _set_button("BtnBuildApk", can_apk and not running,
                busy_tip if running else ("Build the APK in its own window (saves first)." if can_apk
                                          else "Needs: Set up project for Quest."))
    cfg = _combo("QuestConfig")
    has_apk = cfg in (f.get("apks") or {})
    _set_button("BtnInstall", has_apk and quest_ok,
                f"Install the last {cfg} APK on the Quest and start it." if has_apk and quest_ok else
                (f"No {cfg} APK yet: build one." if not has_apk else "The Quest isn't connected (developer mode, USB debugging)."))
    _set_button("BtnCheckQuest", True, "Show what the PC sees of the headset (adb, USB).")
    _set_button("BtnBuildWeb", f["cpp"] and not running,
                busy_tip if running else "Build the web version in its own window (saves first)." if f["cpp"]
                else "Needs: Set up project for Quest (Setup tab). For the web, the WebXR export doesn't need it.")
    _set_button("BtnPlayWeb", web is not None, "Serve the newest web build and open it in the browser." if web
                else "No web build yet.")
    exported = bool((f.get("three") or {}).get("exported"))
    _set_button("BtnThreeExport", not running, busy_tip if running else
                "Export the open map for the three.js viewer (own window, a few minutes; saves first), then open it.")
    _set_button("BtnThreePreview", exported, "Open the last export in the browser." if exported else "Export first.")
    _set_button("BtnThreeQuest", exported and quest_ok,
                "Serve it and adb reverse; then in the headset Browser open http://localhost:8960/ and ENTER VR."
                if exported and quest_ok else ("Export first." if not exported else "The Quest isn't connected (adb)."))
    _set_button("BtnThreeSite", exported, "Copy viewer + scene into Saved/WebShip/Three-Site for GitHub Pages."
                if exported else "Export first.")
    _set_button("BtnLightApply", True, "Set the sky, sun and exposure chosen above and re-run the lighting setup on the "
                "open map (one undo step, map saved). Bake afterwards.")
    _set_button("BtnBakeRun", True, "Bake the open map with the Lightmass and quality chosen above (Auto: GPU first, "
                "CPU when this machine or map cannot; GPU: here when this editor has GPU Lightmass, else it offers to "
                "reopen with it).")
    _set_text("BakeRunText", _bake_run_text())
    _set_button("BtnBakeAudit", True, "Check the open map against the bake rules and write WebShip/reports/bake_audit.md.")
    _set_button("BtnBakeApply", True, "Apply the audit's safe fixes to the open map (one undo step), then rebuild the lighting.")
    _set_button("BtnBakeReports", True, "Open WebShip/reports: bake audit, bake report, lightmap quality, test bakes.")
    _set_button("BtnGrabAdd", True, "Select objects in the viewport, then click: they can be picked up (three.js + APK).")
    _set_button("BtnGrabRemove", True, "Select objects in the viewport, then click: they can't be picked up any more.")
    _set_button("BtnVariantAdd", True, "Select the object (viewport) and the new materials (Content Browser), "
                "then click: adds a material swap to the variant menu.")
    lacking = missing_web_tools(_S["doctor"])
    _set_button("BtnWebTools", bool(lacking), f"Download and install: {', '.join(lacking)}." if lacking
                else "Nothing to install: the WebXR export has its tools.")
    _set_button("BtnQuestProfile", True, "Only for the Quest app (APK) and the Unreal web build: adds the C++ module and "
                "the settings, compiles, opens Unreal again (asks first).")
    _set_button("BtnOutput", True, "Open Saved/WebShip: APKs, web builds, logs, reports.")
    _set_button("BtnCheck", not _S["doctor_busy"], "Run the setup checks again.")
    _set_button("BtnDetails", _S["doctor"] is not None, "Full report of every check.")

    # ---- Status line
    b = _S["build"]
    if b is None:
        status = ""
    elif _build_output_newer(b):
        status = f"{CHECK} {b['label']} finished {when(time.time())}. You can close its window."
    elif b["proc"].poll() is None:
        status = f"{b['label']} running in its own window (started {when(b['started'])})..."
    else:
        status = f"{b['label']}: window closed with no new output. If it failed, see Saved/WebShip/Logs."
    _set_text("StatusText", status)
    _S["dirty"] = False



# ============================================================================================ the Bake card

def _gpu_subsystem():
    """The editor world's GPU Lightmass subsystem, or None: the plugin is loaded only in a session opened with it
    (WebShip's fixed copy, Tools/tm-step.ps1 -Step gpuopen) and ray tracing on. No getter in 5.9 Python: iterate."""
    cls = getattr(unreal, "GPULightmassSubsystem", None)
    if cls is None:
        return None
    world = _menu._editor_world()
    for sub in unreal.ObjectIterator(cls):
        try:
            if sub.get_outer() == world or sub.get_world() == world:
                return sub
        except Exception:  # noqa: BLE001 - a subsystem of another (preview) world
            continue
    return None


_BACKEND_LABEL = {"auto": "Auto (GPU first)", "cpu": "CPU Lightmass", "gpu": "GPU Lightmass"}


def _bake_choice() -> tuple[str, str]:
    """("auto" | "cpu" | "gpu", quality) from the combos. An unknown label (an older built panel) reads as auto."""
    label = _combo("BakeRunBackend", _BACKEND_LABEL["auto"])
    backend = "gpu" if label.startswith("GPU") else "cpu" if label.startswith("CPU") else "auto"
    return backend, _combo("BakeRunQuality", "Production") or "Production"


def _bake_init() -> None:
    """The Bake card's combos from the intake (lighting.backend, bake_quality); on bind only. A panel asset built before
    GPU first has no "Auto" option: it is added here (the widget's own list; a rebuild bakes it into the asset)."""
    from webship import intake as _in
    lt = _in.load_intake().get("lighting") or {}
    c = _w("BakeRunBackend")
    # find_option_index is -1 when absent; anything that is not an int (a stub, an API change) reads as absent too
    idx = c.find_option_index(_BACKEND_LABEL["auto"]) if c is not None else 0
    if c is not None and not (isinstance(idx, int) and idx >= 0):
        c.add_option(_BACKEND_LABEL["auto"])
    want = _BACKEND_LABEL.get(str(lt.get("backend") or "auto").lower(), _BACKEND_LABEL["auto"])
    for name, value in (("BakeRunBackend", want), ("BakeRunQuality", lt.get("bake_quality") or "Production")):
        c = _w(name)
        if c is not None and value:
            c.set_selected_option(value)


def _gpu_auto() -> tuple[str, str]:
    """Auto's machine check for this editor (gpu_bake.decide_auto: an RTX card, the engine's plugin, WebShip's fixed
    build linked into this project or MSVC to build it), cached for the session: nvidia-smi and vswhere are processes,
    and the panel refreshes every second."""
    if "gpu_auto" not in _S:
        from webship import gpu_bake
        eng = unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir())
        up = gpu_bake.upstream_fixed(eng)
        ready = up or gpu_bake.project_build_ready(_menu._project_dir(), eng)
        _S["gpu_auto"] = gpu_bake.decide_auto(gpu_bake.bake_gpu(gpu_bake.query_gpus()),
                                              gpu_bake.engine_plugin_present(eng), ready,
                                              ready or gpu_bake.msvc_available(), upstream=up)
    return _S["gpu_auto"]


def _gpu_here() -> bool:
    """GPU Lightmass usable in THIS session: loaded, and WebShip's fixed copy (_gpu_fixed_loaded, the crash guard)."""
    return _gpu_subsystem() is not None and _gpu_fixed_loaded()


def _bake_run_text() -> str:
    backend, _q = _bake_choice()
    if backend == "cpu":
        return "CPU Lightmass runs here, in this editor."
    if _gpu_here():
        return "GPU Lightmass is loaded in this editor: the bake runs here" + (
            " (after the size check: too big for the card bakes on CPU)." if backend == "auto" else ".")
    if backend == "gpu":
        return "GPU Lightmass is not loaded in this editor: Bake lighting offers to reopen it with GPU Lightmass."
    b, why = _gpu_auto()
    return (f"Auto: GPU Lightmass ({why}); Bake lighting offers to reopen this editor with it." if b == "gpu"
            else f"Auto: CPU Lightmass here ({why}).")


def _gpu_size_check(quality: str, cfg: dict) -> tuple[str, str]:
    """The size preflight on the open map, in this session (gpu_bake.plan in_session: the editor's own memory is already
    in nvidia-smi's "used"). Returns (verdict, reason); "reduced" writes its overrides into cfg. A check that fails for
    itself says "unknown" and the bake goes ahead, as tm-step's runner does."""
    from webship import gpu_bake
    try:
        scene = gpu_bake.scene_from_world(_menu._editor_world())
        gpu_bake.write_json(gpu_bake.scene_file(_menu._project_dir()), scene)
        p = gpu_bake.plan(scene, cfg, gpu_bake.bake_gpu(gpu_bake.query_gpus()), in_session=True)
    except Exception as e:  # noqa: BLE001
        return "unknown", f"size check failed: {e}"
    reason = p["reason"]
    if p["verdict"] in ("reduced", "cpu"):
        # as ceilings (gpu_bake.apply_reduced): an owner pin above the reduction is lowered, and said
        own = gpu_bake.project_layers(_menu._project_dir())[1]
        notes = gpu_bake.apply_reduced(cfg, p["overrides"], own, quality)
        if notes:
            reason += "; " + "; ".join(notes)
    unreal.log(f"WebShip Bake lighting: size preflight {p['verdict']}: {reason}")
    return p["verdict"], reason


def _gpu_fixed_loaded() -> bool:
    """True when this session's GPU Lightmass is WebShip's FIXED copy (the project's Plugins/GPULightmass junction, with
    its patch stamp), not the engine's own: a project that enables GPULightmass in its .uproject loads the engine's
    plugin, whose VoxelizeScene crashes the editor in 5.9 (EXCEPTION_ACCESS_VIOLATION in UnrealEditor_GPULightmass;
    seen on ArchvizInteriorvol3 from this card, 2026-12-12). Read from the session log, as tm-step.ps1 checks it.
    On an engine with Epic's own fix (gpu_bake.upstream_fixed, 5.9 CL 61469031+) the engine's plugin IS the fixed one."""
    import re
    from webship import gpu_bake
    if gpu_bake.upstream_fixed(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir())):
        return True
    proj = _menu._project_dir()
    if not os.path.isfile(os.path.join(proj, "Plugins", "GPULightmass", "WEBSHIP_GPULIGHTMASS_PATCH.txt")):
        return False
    log = os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_log_dir()),
                       unreal.SystemLibrary.get_game_name() + ".log")
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return False
    return re.search(r"InternalLoadLibrary: 'GPULightmass' \('[^']*Plugins/GPULightmass/Binaries", text) is not None


# ---- the GPU Lightmass settings section (panel_gpu.py: the fields, the pin rules, the ranges)
# The section edits a DRAFT of the owner's intake "lighting" "gpu" (_S["gpu"]["own"], read when the panel binds): the
# fields show the effective values for the Quality combo's quality, and their edits go into the draft when the quality
# changes (they belong to the quality they were typed for), on Save settings and on Bake lighting, which also write the
# draft to the intake (gpu_bake.for_project reads it there: this editor's GPU bake and tm-step's). Reset writes at once.

def _gpu_quality(q: str) -> str:
    """The Quality combo's value, or Production for anything else (an older asset, a test stub)."""
    from webship import gpu_bake
    return q if q in gpu_bake.QUALITY else "Production"


def _gpu_init() -> None:
    """On bind: the draft from the intake, the fields for the chosen quality, enabled by the chosen Lightmass."""
    from webship import gpu_bake
    backend, q = _bake_choice()
    try:
        prof, own = gpu_bake.project_layers(_menu._project_dir())
    except Exception as e:  # noqa: BLE001 - an unreadable intake: say it in the section, never break the bind
        _S["gpu"] = None
        _set_text("GpuText", f"Could not read the GPU settings: {e}", "warn")
        return
    _S["gpu"] = {"quality": _gpu_quality(q), "backend": None, "prof": prof, "own": own}
    _gpu_load(_S["gpu"]["quality"])
    _gpu_enable(backend)


def _gpu_default_text(q: str) -> str:
    return (f"The values the next GPU bake uses at {q}. Change one to pin it (sample counts for this quality only, the "
            "rest for every quality); typing the quality's own value back unpins it. Saved on Bake lighting or Save "
            "settings.")


def _gpu_load(q: str, message: str | None = None) -> None:
    """Fill the rows for quality q from the draft (panel_gpu.rows: the effective value + the pinned note)."""
    g = _S["gpu"]
    g["quality"] = q
    try:
        rows = _pg.rows(q, g["prof"], g["own"])
    except ValueError as e:           # an unknown key in the intake (typed by hand): show it, change nothing
        _set_text("GpuText", f'intake.json "lighting" "gpu": {e}', "warn")
        return
    for r in rows:
        w = _w(f"Gpu{r['name']}")
        if w is not None:
            if r["kind"] == "choice":
                w.set_selected_option(r["text"])
            else:
                w.set_text(unreal.Text(r["text"]))
        _set_text(f"Gpu{r['name']}Note", r["note"])
    _set_text("GpuText", message or _gpu_default_text(q), "warn" if message else _spec.MUTED)


def _gpu_enable(backend: str) -> None:
    """Greyed on CPU Lightmass, with the reason; Auto and GPU both may bake on GPU, so both edit."""
    g = _S["gpu"]
    g["backend"] = backend
    box = _w("GpuBox")
    if box is not None:
        box.set_is_enabled(backend != "cpu")
    if backend == "cpu":
        _set_text("GpuText", "CPU Lightmass is chosen above: these settings are GPU Lightmass's (Auto or GPU "
                  "Lightmass). CPU bakes use the lighting quality presets.", _spec.MUTED)
    else:
        _set_text("GpuText", _gpu_default_text(g["quality"]), _spec.MUTED)


def _gpu_commit() -> str | None:
    """The fields -> the draft (panel_gpu.edits, at the quality they show). Returns None, or the one message naming
    every bad field (then the draft is unchanged). A panel asset without the rows (built before them) commits nothing."""
    g = _S["gpu"]
    if g is None or _w(f"Gpu{_pg.FIELDS[0].name}") is None:
        return None
    texts = {f.name: (_combo(f"Gpu{f.name}", "") if f.kind == "choice" else _text(f"Gpu{f.name}")) for f in _pg.FIELDS}
    try:
        g["own"] = _pg.edits(texts, g["quality"], g["prof"], g["own"])
    except ValueError as e:
        return str(e)
    return None


def _gpu_write(data: dict) -> dict:
    """The draft into an intake dict ("lighting" "gpu", or no "gpu" when empty; the other keys kept). Returns data."""
    data["lighting"] = _pg.store(data.get("lighting"), _S["gpu"]["own"])
    return data


def _gpu_watch() -> None:
    """Every tick (two combo reads): the Lightmass combo enables / greys the section, the Quality combo reloads it
    (after keeping the edits typed for the previous quality in the draft)."""
    g = _S["gpu"]
    if g is None or _w("GpuBox") is None:
        return
    backend, q = _bake_choice()
    q = _gpu_quality(q)
    if q != g["quality"]:
        err = _gpu_commit()
        _gpu_load(q, f"{err} (those edits were dropped; {q} shown)" if err else None)
        if err:
            return
    if backend != g["backend"]:
        _gpu_enable(backend)


def gpu_save() -> None:
    """Save settings: the fields -> intake "lighting" "gpu" (nothing written when a field is bad)."""
    from webship import intake as _in
    if _S["gpu"] is None:
        return
    err = _gpu_commit()
    if err:
        _set_text("GpuText", err, "warn")
        _menu._say("warning", "GPU Lightmass settings", err)
        return
    _in.save_intake(_gpu_write(_in.load_intake()))
    _gpu_load(_S["gpu"]["quality"])
    _set_text("StatusText", "GPU Lightmass settings saved (intake.json lighting.gpu): the next GPU bake uses them, "
              "here or from tm-step.")


def gpu_reset() -> None:
    """Reset to quality: every owner pin of these settings removed (all qualities); other intake keys kept."""
    from webship import intake as _in
    if _S["gpu"] is None:
        return
    _S["gpu"]["own"] = _pg.reset(_S["gpu"]["own"])
    _in.save_intake(_gpu_write(_in.load_intake()))
    _gpu_load(_S["gpu"]["quality"])
    _set_text("StatusText", "GPU Lightmass settings reset: each quality bakes with its own values again.")


def bake_run() -> None:
    """Bake lighting (the Bake card). CPU: Build Lighting here, with the editor's own progress. GPU: GPU Lightmass here
    when this session has it (WebShip's settings for the quality applied to the map's GPU Lightmass settings, then
    Launch: the editor shows "Building lighting N%"; save the map when it ends). Without it in this session: offer to save,
    close and reopen this editor with GPU Lightmass (tm-step -Step gpuopen), then press Bake lighting again.
    The choice is kept in intake.json lighting.backend / bake_quality, which tm-step's bake step reads too.
    Auto (the default, GPU first): GPU Lightmass when this editor has WebShip's fixed copy loaded and the open map fits
    the card (the size preflight), CPU here when this machine cannot or the map is too big (the reason is shown); when
    the machine can but this session has no GPU Lightmass, the reopen is offered, and No bakes on CPU here instead."""
    from webship import intake as _in
    backend, quality = _bake_choice()
    gpu_err = _gpu_commit() if backend != "cpu" else None
    if gpu_err:                          # a bad GPU field: nothing written, nothing baked (one message)
        _set_text("GpuText", gpu_err, "warn")
        _menu._say("warning", "Bake lighting", gpu_err)
        return
    data = _in.load_intake()
    lt = data.setdefault("lighting", {})
    gpu_changed = False
    if backend != "cpu" and _S["gpu"] is not None and (lt.get("gpu") or {}) != _S["gpu"]["own"]:
        lt = _gpu_write(data)["lighting"]    # the card's GPU settings, read below by gpu_bake.for_project
        gpu_changed = True
    stored = "auto" if backend == "auto" else backend
    if (lt.get("backend") or "auto") != stored or lt.get("bake_quality") != quality or gpu_changed:
        if backend == "auto":
            lt.pop("backend", None)          # absent = auto: the intake stays as tm-intake wrote it
        else:
            lt["backend"] = backend
        lt["bake_quality"] = quality
        _in.save_intake(data)
    cpu_why = ""
    reopen_ok = False        # Auto's own dialog already asked to reopen: the GPU route below must not ask again
    if backend == "auto":
        if not _gpu_here():
            b, why = _gpu_auto()
            if b == "cpu":
                backend, cpu_why = "cpu", why
            elif _menu._ask("Bake lighting: Auto (GPU first)", (
                    f"GPU Lightmass can bake this map ({why}), but this editor session was opened without it.\n\n"
                    "Yes: save, close and reopen this editor with GPU Lightmass (WebShip prepares it first; press Bake "
                    "lighting again when it is back).\nNo: bake with CPU Lightmass here, now.")):
                backend, reopen_ok = "gpu", True
            else:
                backend, cpu_why = "cpu", "you chose CPU here instead of reopening with GPU Lightmass"
        else:
            backend = "gpu"
    if backend == "cpu":
        if cpu_why:
            unreal.log(f"WebShip Bake lighting: Auto chose CPU Lightmass: {cpu_why}")
        from webship import lighting_presets as _lp_
        if not _menu._ask("Bake lighting", (f"Auto chose CPU Lightmass: {cpu_why}.\n\n" if cpu_why else "") +
                          f"Build the lighting of this map now with CPU Lightmass ({quality})? "
                          "The editor stays busy until it is done."):
            return
        with _menu._progress(f"baking the lighting (CPU Lightmass, {quality})") as task:
            task.enter_progress_frame(1, "Building the lighting: the editor is busy until it is done")
            _lp_.bake_now(quality)
        _menu._say("success", "Bake lighting", f"CPU Lightmass {quality} done. Save the map to keep it.")
        return
    sub = _gpu_subsystem()
    if sub is not None and not _gpu_fixed_loaded():
        sub = None          # the engine's own GPU Lightmass: it crashes the editor in 5.9, never bake with it
        _why = ("This editor session loaded the engine's own GPU Lightmass (the project enables it), which crashes the "
                "editor in UE 5.9. WebShip bakes only with its fixed copy.\n\n")
    else:
        _why = "This editor session was opened without GPU Lightmass.\n\n"
    if sub is None:
        if not reopen_ok and not _menu._ask("Bake lighting: GPU Lightmass", (
                _why +
                "Save, close and reopen this editor with GPU Lightmass now? WebShip prepares it first (its fixed copy "
                "of the plugin, about 2 minutes the first time; DX12 / SM6 / ray tracing in the project, which "
                "recompiles the Windows shaders once). When the editor is back, press Bake lighting again.")):
            return
        if not unreal.EditorLoadingAndSavingUtils.save_dirty_packages_with_dialog(True, True):
            _menu._say("warning", "Bake lighting", "Not saved: the editor stays open, nothing changed.")
            return
        os.environ["WEBSHIP_GPU_MAP"] = _menu._open_map_path()
        _menu._open_console(["tm-step.ps1", "-Project", _menu._project_dir(), "-Step", "gpuopen"],
                            "reopen with GPU Lightmass")
        unreal.SystemLibrary.quit_editor()
        return
    if sub.is_running():
        _menu._say("info", "Bake lighting", "GPU Lightmass is already baking: see its progress at the bottom right.")
        return
    from webship import gpu_bake
    settings = sub.get_settings()
    if settings is None:
        _menu._say("error", "Bake lighting", "This map has no GPU Lightmass settings (GPULightmassSubsystem.get_settings "
                   "is None): open Window > GPU Lightmass once, then try again.")
        return
    cfg = gpu_bake.for_project(_menu._project_dir(), quality)
    verdict, why = _gpu_size_check(quality, cfg)
    if verdict == "cpu" and (lt.get("backend") or "auto") == "auto":
        # too big for the card even reduced: GPU first means CPU here, never a bake that dies mid-way
        from webship import lighting_presets as _lp_
        if not _menu._ask("Bake lighting", f"This map is too big for GPU Lightmass on this card ({why}).\n\n"
                          f"Build the lighting now with CPU Lightmass ({quality})? The editor stays busy until it is done."):
            return
        with _menu._progress(f"baking the lighting (CPU Lightmass, {quality})") as task:
            task.enter_progress_frame(1, "Building the lighting: the editor is busy until it is done")
            _lp_.bake_now(quality)
        _menu._say("success", "Bake lighting", f"CPU Lightmass {quality} done. Save the map to keep it.")
        return
    applied = gpu_bake.apply(settings, cfg, _menu._editor_world())
    # what this bake really uses, read back from the settings object (the card's pins included), as the runner logs it
    unreal.log("WebShip Bake lighting: GPU settings " + json.dumps({"quality": quality, **applied}, sort_keys=True,
                                                                    default=str))
    sub.set_realtime(False)                  # the full-speed workload, as tm-step's runner does
    sub.launch()
    if not sub.is_running():
        _menu._say("error", "Bake lighting", "GPU Lightmass did not start (see LogGPULightmass in the Output Log: ray "
                   "tracing off, or a dialog answered No).")
        return
    _menu._say("success", "Bake lighting", f"GPU Lightmass {quality} started: the progress is at the bottom right. "
               + (f"Reduced settings for this card ({why}). " if verdict == "reduced" else "")
               + "Save the map when it ends (File > Save Current Level).")

# ============================================================================================ actions

def _after(fn):
    """Menu action, then refresh the panel."""
    def run():
        fn()
        _S["files"] = None
        refresh_ui()
    run.__name__ = getattr(fn, "__name__", "action")
    return _menu._guard(run)


def _start_build(target: str, combo: str) -> None:
    cfg = _combo(combo)
    proc = _menu._build(target, cfg)
    if proc is not None:
        _S["build"] = {"proc": proc, "target": target, "config": cfg, "started": time.time(),
                       "label": f"{'Quest APK' if target == 'Quest' else 'Web'} {cfg} build"}


def _three_export() -> None:
    proc = _menu.export_three(serve=True)
    if proc is not None:
        _S["build"] = {"proc": proc, "target": "Three", "config": "", "started": time.time(),
                       "label": "three.js export"}


def show_start() -> None:
    """Bring the Start tab to the front (after an import, after Prepare)."""
    _S["files"] = collect_files(_menu._project_dir())
    _start_init(_S["files"])
    _show_page(_spec.TAB_BUTTONS.index("TabStart"))
    refresh_ui()


def _start_init(files: dict) -> None:
    """The Start tab's fields when the tab binds: the project's own margin, ring and bake quality."""
    i = (files.get("start") or {}).get("intake") or {}
    z = i.get("zones") or {}
    for name, value in (("StMargin", z.get("play_margin_m", _area.DEFAULT_MARGIN_M)),
                        ("StRing", z.get("mid_radius_m", _area.DEFAULT_RING_M))):
        w = _w(name)
        if w is not None:
            w.set_text(unreal.Text(f"{value:g}"))
    q = (i.get("lighting") or {}).get("bake_quality")
    c = _w("StQuality")
    if c is not None and q in _prepare.QUALITIES:
        c.set_selected_option(q)


def _start_area_ask(question: str) -> bool:
    return _menu._ask("Best-quality area", question)


def _start_area_use() -> None:
    try:
        margin = _area.number(_text("StMargin"), _area.DEFAULT_MARGIN_M, _area.MAX_MARGIN_M, "Margin")
        ring = _area.number(_text("StRing"), _area.DEFAULT_RING_M, _area.MAX_RING_M, "Reduced ring")
        zones = _area.use_selection(margin, ring, confirm=_start_area_ask)
    except (ValueError, RuntimeError) as e:
        _menu._say("warning", "Best-quality area", str(e))
        return
    if zones is None:
        _menu._say("info", "Best-quality area", "Kept the area of the box made in Twinmotion.")
        return
    _area.show(_menu._editor_world(), zones)
    _menu._say("success", "Best-quality area", _area.describe(zones))


def _start_area_show() -> None:
    from webship import intake
    zones = intake.load_intake().get("zones")
    if not zones:
        _menu._say("info", "Best-quality area", "No area set yet.")
        return
    _area.show(_menu._editor_world(), zones)


def _start_area_auto() -> None:
    try:
        _area.use_automatic(confirm=_start_area_ask)
    except RuntimeError as e:
        _menu._say("warning", "Best-quality area", str(e))


def _start_prepare() -> None:
    from webship import intake
    data, world = intake.load_intake(), _menu._editor_world()
    if not _area.locked(data) and world and world.get_path_name().split(".")[0] == data.get("map"):
        question = _area.start_outside(world, data.get("zones"))
        if question and not _menu._ask("Prepare the scene", question):
            return
    _prepare.start(_combo("StQuality", "Production"))


def _start_resume() -> None:
    _prepare.resume(_combo("StQuality", "Production"))


def _start_look() -> None:
    _show_page(_spec.TAB_BUTTONS.index("TabBake"))


def _open_reports() -> None:
    folder = os.path.join(_menu._project_dir(), "WebShip", "reports")
    os.makedirs(folder, exist_ok=True)
    os.startfile(folder)  # noqa: S606


def _install() -> None:
    cfg = _combo("QuestConfig")
    _menu._open_console(["-Target", "Quest", "-Project", _menu._uproject(), "-Config", cfg, "-InstallOnly", "-Launch"],
                        f"install {cfg} APK")


def _details() -> None:
    d = _S["doctor"]
    text = _doctor.format_report(d) if d and "error" not in d else str(d)
    unreal.EditorDialog.show_message("WebShip: setup details", text, unreal.AppMsgType.OK)


def _check_quest() -> None:
    _menu.check_quest()
    _poll_quest_async()


def _show_page(index: int) -> None:
    """Show tab `index` (panel_spec.TABS): switch the page, mark the tab (the selected one wears the primary button
    style, the others the plain one), remember it, and load the guide the first time its tab opens."""
    index = max(0, min(int(index), len(_spec.TABS) - 1))
    _S["tab"] = index
    pages = _w("Pages")
    if pages is not None:
        pages.set_active_widget_index(index)
    for i, button in enumerate(_spec.TAB_BUTTONS):
        b = _w(button)
        if b is not None:
            _pb.style_button(b, "PrimaryButton" if i == index else "Button")
    if index == _spec.GUIDE_INDEX and not _S["guide_loaded"]:
        load_guide()


def load_guide(lang: str | None = None) -> bool:
    """Put the manual in the Guide tab: English and French on one page with a switch at the top, `lang` (default: the
    editor's language) shown first. Falls back to the repo's Docs/USER_GUIDE.md when the manual files are missing."""
    browser = _w("GuideBrowser")
    if browser is None:
        return False
    manuals = _guide.read_manuals()
    if manuals:
        page = _guide.bilingual_html(manuals, lang or _guide.editor_language())
    else:
        md = _read(os.path.join(_menu.webship_root(), "Docs", "USER_GUIDE.md"))
        if not md:
            return False
        page = _guide.markdown_to_html(md)
    browser.load_string(page, "https://webship.local/guide.html")
    _S["guide_loaded"] = True
    return True


ACTIONS = {
    "BtnStImport": _menu.import_datasmith_here,
    "BtnStAreaUse": _start_area_use,
    "BtnStAreaShow": _start_area_show,
    "BtnStAreaAuto": _start_area_auto,
    "BtnStPrepare": _start_prepare,
    "BtnStResume": _start_resume,
    "BtnStLook": _start_look,
    "BtnStReports": _open_reports,
    "BtnStExport": _three_export,
    "BtnStPreview": _menu.three_preview,
    "BtnStHeadset": _menu.three_preview_lan,
    "BtnThreeExport": _three_export,
    "BtnThreePreview": _menu.three_preview,
    "BtnThreeQuest": _menu.three_preview_quest,
    "BtnThreeSite": _menu.three_site,
    "BtnLightApply": light_apply,
    "BtnBakeRun": bake_run,
    "BtnGpuSave": gpu_save,
    "BtnGpuReset": gpu_reset,
    "BtnBakeAudit": _menu.bake_audit,
    "BtnBakeApply": _menu.bake_audit_apply,
    "BtnBakeReports": _open_reports,
    "BtnGrabAdd": _menu.grab_add_selected,
    "BtnGrabRemove": _menu.grab_remove_selected,
    "BtnVariantAdd": _menu.variant_add_from_selection,
    **{button: (lambda i=i: _show_page(i)) for i, button in enumerate(_spec.TAB_BUTTONS)},
    "BtnCheck": run_doctor_async,
    "BtnDetails": _details,
    "BtnEditVr": _menu.edit_variants,
    "BtnSetupVr": _menu.setup_vr,
    "BtnBuildApk": lambda: _start_build("Quest", "QuestConfig"),
    "BtnInstall": _install,
    "BtnCheckQuest": _check_quest,
    "BtnBuildWeb": lambda: _start_build("Web", "WebConfig"),
    "BtnPlayWeb": _menu.play_web,
    "BtnWebTools": _menu.install_web_tools,
    "BtnQuestProfile": _menu.apply_quest_profile,
    "BtnOutput": _menu.open_output_folder,
}


def _bind(widget) -> None:
    """Wire the buttons. add_callable binds the delegate to a proxy UObject (UPythonCallableForDelegate) that only a
    live Python wrapper of the BUTTON keeps alive (the delegate itself holds it weakly). Dropping the wrapper, as a
    local here once did, let the editor's next garbage collection (about once a minute) destroy every proxy: each
    click then went nowhere, silently, while on_clicked.is_bound() still said True. Measured by
    Tools/test-ui.ps1 with the wrappers dropped: 28/28 clicks (tabs included) before a GC, 0/28 after. So the wrappers
    are kept in _S["bound"] for as long as the widget is the bound one, and _bindings_lost() checks them every
    LOOK_EVERY_S (a repair counts in _S["rebinds"]; the test requires 0)."""
    _S["widget"], _S["guide_loaded"], _S["files"], _S["bound"] = widget, False, None, {}
    for name, fn in ACTIONS.items():
        b = widget.find_child_widget_by_name(name)
        if b is None:
            unreal.log_warning(f"WebShip panel: no widget named {name} (renamed in the designer?)")
            continue
        cb = _after(fn)
        b.on_clicked.clear()
        b.on_clicked.add_callable(cb)
        _S["bound"][name] = (b, cb)
    if _S["doctor"] is None and not _S["doctor_busy"]:
        run_doctor_async()
    # the Build combos start on the configuration built last (F09), not always Shipping
    files = collect_files(_menu._project_dir())
    for combo, key in (("QuestConfig", "apk"), ("WebConfig", "web")):
        c = widget.find_child_widget_by_name(combo)
        if c is not None and files.get(key):
            c.set_selected_option(files[key]["config"])
    _S["files"] = files
    _start_init(files)
    _light_init(files)
    _bake_init()
    _gpu_init()                              # after _bake_init: it reads the Lightmass and Quality combos
    _show_page(_S["tab"])                    # the tab the operator was on (the style pass has just reset the buttons)
    refresh_ui()
    unreal.log("WebShip: panel ready")


def _bindings_lost() -> list[str]:
    """The buttons whose click no longer reaches its callback (proxy collected, or cleared by someone else)."""
    return [name for name, (b, cb) in _S["bound"].items() if not b.on_clicked.contains_callable(cb)]


# ============================================================================================ tick / open

def _find_open_widget():
    if _S["bp"] is None:
        if not _pb.asset_file_exists():
            return None
        _S["bp"] = unreal.load_asset(_pb.ASSET_PATH)
        if _S["bp"] is None:
            return None
    return unreal.get_editor_subsystem(unreal.EditorUtilitySubsystem).find_utility_widget_from_blueprint(_S["bp"])


def _tick(_delta: float) -> None:
    try:
        now = time.time()
        if now - _S["last_look"] >= LOOK_EVERY_S:
            _S["last_look"] = now
            w = _find_open_widget()
            if w is None:
                _S["widget"], _S["bound"] = None, {}
                return
            if _S["widget"] is None or w != _S["widget"]:
                _style_widget(w)              # restored by the editor layout: same theme pass as open_panel
                _bind(w)
            else:
                lost = _bindings_lost()
                if lost:                      # should not happen with the wrappers kept; never leave dead buttons
                    _S["rebinds"] += 1
                    unreal.log_warning(f"WebShip panel: {len(lost)} button(s) lost their click binding "
                                       f"({', '.join(lost[:4])}...): binding again")
                    _bind(w)
        if _S["widget"] is None:
            return
        _gpu_watch()
        if now - _S["last_files"] >= FILES_EVERY_S:
            _S["last_files"], _S["files"], _S["dirty"] = now, collect_files(_menu._project_dir()), True
        if now - _S["last_quest"] >= QUEST_EVERY_S:
            _S["last_quest"] = now
            _poll_quest_async()
        if _S["dirty"]:
            refresh_ui()
    except Exception as e:  # noqa: BLE001 - never spam: log the first error only
        if not _S["error_logged"]:
            _S["error_logged"] = True
            unreal.log_error(f"WebShip panel: {e!r}")


def ensure_tick() -> None:
    """Keep the panel alive: binds it when it opens (or is restored by the editor layout) and refreshes it."""
    if _S["tick"] is None:
        _S["tick"] = unreal.register_slate_post_tick_callback(_tick)


def _style_widget(widget) -> None:
    """The editor style pass on the open tab (every open; idempotent): the editor's styles by class and name suffix
    (webship.style.apply), then the contract widgets' own roles (panel_build.restyle). So a panel built before the
    style library existed, or under another theme, follows the current one. Then refresh: the pass resets colours."""
    if widget is None:
        return
    root = None
    try:
        root = widget.get_editor_property("widget_tree").get_editor_property("root_widget")
    except Exception:  # noqa: BLE001 - not readable from Python: the root by name (LayoutV4, then Background)
        pass
    for name in (_spec.panel().nodes[0]["name"], "Background"):
        root = root or widget.find_child_widget_by_name(name)
    if _style.apply(root):
        _pb.restyle(widget.find_child_widget_by_name)
    _S["dirty"] = True


def open_panel() -> None:
    bp = _pb.build()   # creates the asset the first time; never rebuilds it (rebuild_panel does)
    _S["bp"] = bp
    widget = unreal.get_editor_subsystem(unreal.EditorUtilitySubsystem).spawn_and_register_tab(bp)
    ensure_tick()
    _style_widget(widget)
    if widget is not None and widget != _S["widget"]:
        _bind(widget)


def rebuild_panel() -> None:
    """Rebuild the WebShip panel from its generator (panel_spec.py). Resets restyling done in the UMG designer."""
    if unreal.EditorDialog.show_message(
            "WebShip: rebuild panel",
            "Regenerate the WebShip panel (/WebShip/EUW_WebShip) from its layout?\n\n"
            "Changes made to it in the UMG designer are lost. The widget library (/WebShip/UI) is kept; missing "
            "library widgets are created.",
            unreal.AppMsgType.YES_NO) != unreal.AppReturnType.YES:
        return
    sub = unreal.get_editor_subsystem(unreal.EditorUtilitySubsystem)
    bp = _S["bp"] or (unreal.load_asset(_pb.ASSET_PATH) if _pb.asset_file_exists() else None)
    if bp is not None:                       # close our tab first: an open instance keeps the old asset alive
        try:
            tab = sub.get_tab_id_from_blueprint(bp)
            if tab and not tab.is_none():
                sub.close_tab_by_id(tab)
        except Exception as e:  # noqa: BLE001 - the delete still works when the tab is closed by hand
            unreal.log_warning(f"WebShip panel: could not close the tab before the rebuild ({e})")
    bp = None                                # no Python wrapper may keep the old asset alive: build() unloads it
    _S["widget"], _S["bp"], _S["bound"] = None, None, {}
    bp = _pb.build(force=True)
    _S["bp"] = bp
    missing = _pb.missing_names(bp)
    if missing:
        _style.notify(f"Panel rebuilt, but {len(missing)} widget(s) are missing: {', '.join(missing)}", "warning", 8.0)
    else:
        _style.notify("WebShip panel rebuilt", "success")
    open_panel()
