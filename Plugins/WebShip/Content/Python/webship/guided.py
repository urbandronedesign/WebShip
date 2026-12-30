"""The Start tab: what each of the six steps shows, from files only (no unreal). panel.py writes it into the widgets.

rows(...) -> {step: (state, text)} with state ok | warn | fail | unknown, and buttons(...) -> {button: (enabled, tip)}.
A step is usable when the one before it is done; nothing is hidden, a disabled button says what it waits for.
"""

from __future__ import annotations

from webship import area as _area
from webship import prepare as _prepare

IMPORT_FIRST = "Import the scene first (step 1)."
PREPARE_FIRST = "Prepare the scene first (step 3)."
EXPORT_FIRST = "Export for the web first (step 5)."


def facts(intake: dict, prep: dict | None, three: dict, baked: bool, prep_view: dict | None = None) -> dict:
    v = prep_view or _prepare.view(prep)
    return {"imported": bool(intake.get("map")), "intake": intake, "prep": prep or {}, "view": v,
            "locked": _area.locked(intake), "baked": baked, "exported": bool(three.get("exported")), "three": three,
            # prepared: by the button, or by PowerShell in an older project (its bake is recorded in the intake)
            "prepared": v["state"] == "done" or (v["state"] == "none" and baked)}


def rows(f: dict) -> dict:
    i, v, t = f["intake"], f["view"], f["three"]
    out = {}
    out["Import"] = (("ok", f"{i.get('name') or i['map'].rsplit('/', 1)[-1]}, imported {i.get('imported', '')}".rstrip(", "))
                     if f["imported"] else
                     ("warn", "Export the scene from Twinmotion (File > Export to Datasmith file > Optimized), then "
                              "pick its .udatasmith file here."))
    if not f["imported"]:
        out["Area"] = ("unknown", IMPORT_FIRST)
    elif f["locked"]:
        out["Area"] = ("ok", _area.describe(i.get("zones")) + ". Locked: the scene was prepared for it.")
    elif i.get("zones"):
        out["Area"] = ("ok", _area.describe(i["zones"]) + ".")
    else:
        out["Area"] = ("warn", "Not set: " + _area.describe(None)[0].lower() + _area.describe(None)[1:] + ". To limit it, "
                       "select the building and press Use selection.")
    step = _prepare.LABELS.get(v["step"], v["step"])
    if v["state"] == "running":
        out["Prepare"] = ("warn", f"Running in its own window: {step}. Close this editor.")
    elif v["state"] == "failed":
        out["Prepare"] = ("fail", f"Stopped at {step}: {v['reason']}")
    elif f["prepared"]:
        done = f["prep"].get("finished")
        out["Prepare"] = ("ok", f"Done {done} ({_prepare.summary(f['prep'])})." if done else "Done.")
    else:
        out["Prepare"] = (("warn", "Not done yet. Unreal closes while it runs, then opens again.") if f["imported"]
                          else ("unknown", IMPORT_FIRST))
    out["Look"] = (("ok", "Check the materials, the start point and the light. After a change: Bake lighting, then save "
                          "the map.") if f["prepared"] else ("unknown", PREPARE_FIRST))
    if not f["exported"]:
        out["Export"] = ("warn", "Not exported yet.") if f["prepared"] else ("unknown", PREPARE_FIRST)
    elif t.get("ok") is False:
        out["Export"] = ("fail", "The export failed: " + ", ".join(t.get("failed") or []) + ".")
    elif t.get("stale"):
        out["Export"] = ("warn", "Out of date: the map was saved after the last export.")
    elif t.get("warnings"):
        out["Export"] = ("warn", "Exported, but look at it: " + " ".join(t["warnings"]))
    else:
        out["Export"] = ("ok", "Exported.")
    out["Headset"] = (("ok", "Headset and PC on the same network. The window shows the address to open in the Quest "
                             "Browser.") if f["exported"] else ("unknown", EXPORT_FIRST))
    return out


def buttons(f: dict) -> dict:
    free = f["imported"] and not f["locked"] and f["view"]["state"] != "running"
    why = (IMPORT_FIRST if not f["imported"] else "Locked: the scene was prepared for this area. To change it, export "
           "again from Twinmotion under another name and import that file." if f["locked"] else "Prepare is running.")
    idle = f["imported"] and f["view"]["state"] != "running"
    failed = f["view"]["state"] == "failed"
    has_zone = bool((f["intake"].get("zones") or {}).get("play"))
    return {
        "BtnStImport": (True, "Pick the .udatasmith file exported by Twinmotion. Keep its _Assets folder beside it."),
        "BtnStAreaUse": (free, "Measure the selected objects, add the margin, and use that as the best-quality area."
                         if free else why),
        "BtnStAreaShow": (has_zone, "Draw the area in the viewport for a minute, seen from above." if has_zone
                          else "No area set yet."),
        "BtnStAreaAuto": (free and has_zone, "Forget the area: WebShip chooses it." if free and has_zone else
                          why if not free else "Already automatic."),
        "BtnStPrepare": (idle, "Optimize the scene, set up materials and light, bake. Closes Unreal, then opens it again."
                         if idle else IMPORT_FIRST if not f["imported"] else "Prepare is running."),
        "BtnStResume": (failed, "Go on from the step that failed." if failed else "Nothing to resume."),
        "BtnStLook": (f["imported"], "Sky, sun, exposure and Bake lighting." if f["imported"] else IMPORT_FIRST),
        "BtnStReports": (f["imported"], "Open WebShip/reports." if f["imported"] else IMPORT_FIRST),
        "BtnStExport": (f["prepared"], "Export the open map and show it in the browser." if f["prepared"] else PREPARE_FIRST),
        "BtnStPreview": (f["exported"], "Open the last export in the browser." if f["exported"] else EXPORT_FIRST),
        "BtnStHeadset": (f["exported"], "Serve the last export on the network, no cable needed." if f["exported"]
                         else EXPORT_FIRST),
    }
