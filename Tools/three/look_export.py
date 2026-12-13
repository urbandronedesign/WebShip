"""The Blender look for the three.js viewer (Docs/PLAN_BLENDER_BAKE.md 6d, L1): export-all step `look`.

    python look_export.py <Project>

A Blender scene's sidecar (intake.json steps.import.sidecar, else webship_blender.json next to intake.json's source)
carries a `look` row and, next to it, `look_lut.png`: Blender's display chain as a 3D LUT (webship_export/look.py).
This writes <Project>/WebShip/three/look.json and copies the LUT to three/look_lut.png. The viewer then tone maps with
them (viewer/look.js) instead of ACES.

look.json:
    {"version": 1, "source": "blender", "view_transform", "look", "display_device", "gamma", "exposure" (Blender's,
     stops), "per_watt" (intake blender_lights.per_watt: the export's light is Cycles' x per_watt, C3),
     "exposure_scale" (what the viewer multiplies scene values by before the LUT: 2^exposure / per_watt, or 1 / per_watt
     when the LUT already holds the exposure), "lut": {"file": "look_lut.png", "size", "shaper", "encoding",
     "includes_exposure"}, "film_transparent", "glare": [the compositor's Glare nodes when the render uses it, else []],
     "not_reproduced": [what the viewer leaves out, with why]}

No look (a Twinmotion / Unreal scene, or an export from before L1): a stale look.json / look_lut.png is removed and the
viewer keeps ACES. Last line WEBSHIP_LOOK PASS|SKIP|FAIL <summary>; exit 0 (PASS, SKIP) or 1.
"""
import json
import os
import shutil
import sys

TAG = "WEBSHIP_LOOK"
OUT_JSON, OUT_LUT = "look.json", "look_lut.png"


def find_sidecar(webship_dir, intake):
    """The sidecar this project was imported from, or None."""
    imp = ((intake.get("steps") or {}).get("import") or {})
    cands = [imp.get("sidecar")]
    for k in ("source", "source_usd"):
        if intake.get(k):
            cands.append(os.path.join(os.path.dirname(intake[k]), "webship_blender.json"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def look_json(row, per_watt):
    """The viewer's look.json from the sidecar's look row (pure: tests/test_look_export.py)."""
    lut = row.get("lut")
    if not lut:
        raise ValueError("the sidecar's look has no LUT (its bake failed in Blender: see export_report.json)")
    pw = float(per_watt or 1.0)
    if not pw > 0:
        raise ValueError("per_watt must be over 0, got %r" % per_watt)
    ex = float(row.get("exposure") or 0.0)
    scale = (1.0 if lut.get("includes_exposure") else 2.0 ** ex) / pw
    comp = row.get("compositor") or {}
    glare = [g for g in comp.get("glare") or [] if not g.get("muted")] if comp.get("used") else []
    nr = []
    if comp.get("used") and comp.get("not_reproduced"):
        nr.append({"what": "compositor nodes", "nodes": comp["not_reproduced"],
                   "why": "only the compositor's glare has a viewer twin (desktop post, optional)"})
    if row.get("display_device") not in ("sRGB", None):
        nr.append({"what": "display device %s" % row["display_device"],
                   "why": "the browser shows sRGB: the LUT's values are written to an sRGB canvas"})
    if row.get("film_transparent"):
        nr.append({"what": "film transparent", "why": "the viewer draws its sky behind the windows"})
    return {"version": 1, "source": "blender", "view_transform": row["view_transform"], "look": row["look"],
            "display_device": row["display_device"], "gamma": row["gamma"], "exposure": ex, "per_watt": pw,
            "exposure_scale": round(scale, 8),
            "lut": {"file": OUT_LUT, "size": lut["size"], "shaper": lut["shaper"], "encoding": lut["encoding"],
                    "includes_exposure": bool(lut.get("includes_exposure"))},
            "film_transparent": bool(row.get("film_transparent")), "glare": glare, "not_reproduced": nr}


def run(project):
    webship = os.path.join(project, "WebShip")
    three = os.path.join(webship, "three")
    if not os.path.isdir(three):
        return 1, "FAIL nothing exported yet (%s)" % three
    intake = {}
    ip = os.path.join(webship, "intake.json")
    if os.path.isfile(ip):
        with open(ip, encoding="utf-8-sig") as f:
            intake = json.load(f)
    side = find_sidecar(webship, intake) if intake.get("host") == "Blender" else None
    row = None
    if side:
        with open(side, encoding="utf-8") as f:
            row = json.load(f).get("look")
    if not row:
        gone = [n for n in (OUT_JSON, OUT_LUT) if os.path.exists(os.path.join(three, n))]
        for n in gone:
            os.remove(os.path.join(three, n))
        why = "not a Blender scene" if intake.get("host") != "Blender" else (
            "no sidecar found" if not side else "the sidecar has no look (exported before L1: Tools/blender/look_blend.py adds it)")
        return 0, "SKIP %s: the viewer keeps ACES%s" % (why, " (removed %s)" % ", ".join(gone) if gone else "")
    per_watt = (intake.get("blender_lights") or {}).get("per_watt") or 1.0
    out = look_json(row, per_watt)
    src = os.path.join(os.path.dirname(side), row["lut"]["file"])
    if not os.path.isfile(src):
        return 1, "FAIL the LUT %s is missing next to the sidecar" % src
    shutil.copyfile(src, os.path.join(three, OUT_LUT))
    with open(os.path.join(three, OUT_JSON), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return 0, "PASS %s / %s, exposure %g stops, per_watt %g -> scale %.4f, LUT %d^3%s" % (
        out["view_transform"], out["look"], out["exposure"], out["per_watt"], out["exposure_scale"],
        out["lut"]["size"], "; not reproduced: " + ", ".join(n["what"] for n in out["not_reproduced"])
        if out["not_reproduced"] else "")


def main(argv):
    if len(argv) != 1:
        print("%s FAIL usage: python look_export.py <Project>" % TAG)
        return 1
    try:
        code, text = run(os.path.abspath(argv[0]))
    except Exception as e:  # noqa: BLE001 - always the result line
        code, text = 1, "FAIL %s: %s" % (type(e).__name__, e)
    print("%s %s" % (TAG, text))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
