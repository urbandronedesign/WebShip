"""Pre-import scene check, USD reader (B3, Docs/PLAN_BLENDER.md): the sibling of check.py's Datasmith reader.
check.check() dispatches here for .usd / .usda / .usdc / .usdz and gets back the SAME facts dictionary, so classify,
the planner, `plan`, `survey` and the batch's prepare stage run unchanged.

Two sources, merged:
  - the sidecar `webship_blender.json` next to the stage (Tools/blender/webship_export/sidecar.py, schema 1): host
    version, objects + roles, lights, materials and the textures they wrote, cameras, sounds. Always there for an
    export from the add-on; without it the check still runs from the stage alone (host "USD").
  - the stage itself (usd_stage.py): triangles, placement, bounds, cameras' positions, mirrored copies. In process when
    `import pxr` works; else out of process through the python Blender bundles (it has pxr; Unreal's has none); else the
    facts fall back to the sidecar and the file size and `facts["stage_read"]` says so ("pxr", "blender", "none").

Triangles are exact when the stage was read, an ESTIMATE (file size) when not. Lightmap UVs are not checked: the USD
intake generates them (usd_intake.lightmap_uvs).
"""

from __future__ import annotations

import glob
import json
import math
import os
import statistics
import subprocess
import sys
from pathlib import Path

USD_EXTS = (".usd", ".usda", ".usdc", ".usdz")
SIDECAR_NAME = "webship_blender.json"
SIDECAR_SCHEMA = 1
BYTES_PER_TRI = 16          # usdc of the Classroom: 18.99 MB for 1.2 M placed / ~0.45 M unique triangles; rough, flagged
LIGHT_KINDS = {"POINT": "PointLight", "SPOT": "SpotLight", "SUN": "DirectionalLight", "AREA": "AreaLight"}
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".exr", ".hdr", ".webp", ".tif", ".tiff")


def is_usd(path) -> bool:
    return str(path).lower().endswith(USD_EXTS)


def _read_sidecar(usd: Path) -> tuple[dict | None, str | None]:
    side = usd.parent / SIDECAR_NAME
    if not side.is_file():
        return None, None
    try:
        return json.loads(side.read_text(encoding="utf-8-sig")), None
    except (OSError, ValueError) as e:
        return None, f"{SIDECAR_NAME} unreadable ({type(e).__name__})"


def _blender_pythons() -> list[str]:
    """The python.exe Blender bundles (it has pxr), newest first. WEBSHIP_BLENDER_PYTHON overrides."""
    env = os.environ.get("WEBSHIP_BLENDER_PYTHON")
    if env:
        return [env] if os.path.isfile(env) else []
    roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")]
    found = []
    for r in filter(None, roots):
        found += glob.glob(os.path.join(r, "Blender Foundation", "Blender *", "*", "python", "bin", "python.exe"))
    return sorted(found, reverse=True)


def read_stage(usd: Path) -> tuple[dict | None, str]:
    """(stage facts, how): how is "pxr", "blender" or "none"."""
    try:
        import pxr  # noqa: F401
        from webship import usd_stage
        return usd_stage.read(str(usd)), "pxr"
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - a stage pxr cannot open: try the other reader, then give up
        return None, "none"
    script = str(Path(__file__).with_name("usd_stage.py"))
    for py in _blender_pythons():
        try:
            out = subprocess.run([py, "-I", script, str(usd)], capture_output=True, text=True, timeout=300, check=True)
            return json.loads(out.stdout.strip().splitlines()[-1]), "blender"
        except Exception:  # noqa: BLE001 - next python, or none
            continue
    return None, "none"


def _images(node) -> set:
    """Every image path a sidecar materials / material_atlases structure names."""
    found: set = set()
    if isinstance(node, str):
        if node.lower().endswith(IMAGE_EXTS):
            found.add(node)
    elif isinstance(node, dict):
        for v in node.values():
            found |= _images(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            found |= _images(v)
    return found


def check(usd_path: str | Path) -> dict:
    # a lazy import: check.py dispatches here, and its helpers are the Datasmith reader's own
    from webship import check as base

    usd = Path(usd_path)
    root_dir = usd.parent
    side, side_error = _read_sidecar(usd)
    side = side or {}
    stage, how = read_stage(usd) if usd.is_file() else (None, "none")
    issues: list[dict] = []

    def issue(severity, code, message, auto=False):
        issues.append({"severity": severity, "code": code, "message": message, "auto": auto})

    facts: dict = {"file": str(usd), "host": "Blender" if side else "USD",
                   "host_version": side.get("blender") or "?", "sdk": f"USD (sidecar schema {side.get('schema', '-')})",
                   "stage_read": how, "scene": side.get("scene")}

    # --- units placed in the stage (cm), else the sidecar's objects
    objects = side.get("objects") or {}
    units = (stage or {}).get("units")
    if units is not None:
        placed = len(units)
        meshes_unique = stage["meshes_unique"]
        tris_placed = sum(u["tris"] for u in units)
        per_mesh = {}
        for u in units:
            key = u["proto"] or u["name"]
            r = per_mesh.setdefault(key, {"mesh": key.rsplit("/", 1)[-1], "tris_est": u["tris"], "copies": 0})
            r["copies"] += 1
        tris_exact = True
    else:
        placed = len(objects)
        meshes_unique = len({o.get("instance_of") or o.get("mesh_prim") or n for n, o in objects.items()})
        usd_bytes = usd.stat().st_size if usd.is_file() else 0
        tris_placed = usd_bytes // BYTES_PER_TRI
        per_mesh = {}
        tris_exact = False

    # --- roles from the sidecar (vegetation, glass, backdrop, hide)
    by_role: dict[str, list] = {}
    for name, o in objects.items():
        by_role.setdefault(o.get("role") or "none", []).append(name)
    veg_names = by_role.get("vegetation", [])
    veg_components = len({objects[n].get("instance_of") or objects[n].get("mesh_prim") or n for n in veg_names})

    # --- cameras (sidecar order: the active one first; positions from the stage when read)
    stage_cams = {c["name"]: c["pos_cm"] for c in (stage or {}).get("cameras", [])}
    cameras = []
    for c in side.get("cameras") or []:
        prim_name = (c.get("prim") or "").rsplit("/", 1)[-1]
        pos = stage_cams.get(prim_name) or (c.get("position_m") and [round(v * 100) for v in c["position_m"]]) or [0, 0, 0]
        cameras.append({"label": c.get("name") or prim_name, "pos": [round(v) for v in pos]})
    if not cameras:
        cameras = [{"label": c["name"], "pos": [round(v) for v in c["pos_cm"]]} for c in (stage or {}).get("cameras", [])]
    positioned = how != "none" or any(c["pos"] != [0, 0, 0] for c in cameras)

    # --- lights (the sidecar's own conversion data; counts by the Datasmith light kinds)
    lights: dict[str, int] = {}
    for lt in (side.get("lights") or {}).values():
        kind = LIGHT_KINDS.get(str(lt.get("type", "")).upper(), "Light")
        lights[kind] = lights.get(kind, 0) + 1

    # --- materials and textures (what the exporter wrote, and whether the files are there)
    mats = side.get("materials") or {}
    kinds: dict[str, int] = {}
    for m in mats.values():
        kinds[m.get("kind", "?")] = kinds.get(m.get("kind", "?"), 0) + 1
    glass = sorted({m for m, d in mats.items() if (d.get("constants") or {}).get("opacity", 1.0) < 0.99}
                   | {objects[n].get("blender_object") or n for n in by_role.get("glass", [])})
    referenced = _images(side.get("materials")) | _images(side.get("material_atlases"))
    tex_missing = sorted(p for p in referenced if not (root_dir / p).is_file())
    textures = []
    for p in sorted(referenced - set(tex_missing)):
        wh = base.png_size(root_dir / p)
        textures.append({"label": p, "w": wh[0] if wh else 0, "h": wh[1] if wh else 0})

    # --- extents (signals for classify.py), from the stage when read
    near, backdrops = [], sorted({u["name"].rsplit("/", 1)[-1] for u in units or []
                                  if u["size_cm"] >= base.BACKDROP_SIZE_CM})
    backdrops = sorted(set(backdrops) | {n.rsplit("/", 1)[-1] for n in by_role.get("backdrop", [])})
    for u in units or []:
        if u["size_cm"] < base.BACKDROP_SIZE_CM:
            near.append(tuple(u["pos_cm"][:2]))
    if cameras and positioned:
        cx = [c["pos"][0] for c in cameras]
        cy = [c["pos"][1] for c in cameras]
        cam_span = [round((max(cx) - min(cx)) / 100, 1), round((max(cy) - min(cy)) / 100, 1)]
        center = (sum(cx) / len(cx), sum(cy) / len(cy))
    else:
        cam_span = [0.0, 0.0]
        center = (statistics.median([p[0] for p in near]), statistics.median([p[1] for p in near])) if near else (0.0, 0.0)
    dists = sorted(math.hypot(x - center[0], y - center[1]) for x, y in near)

    def pct(q):
        return round(dists[min(len(dists) - 1, int(q * len(dists)))] / 100, 1) if dists else 0.0

    mirrored = [u["name"].rsplit("/", 1)[-1] for u in units or [] if u["mirrored"]]
    duplicates = base._find_duplicates([(u["name"].rsplit("/", 1)[-1], u["proto"], tuple(u["pose"]))
                                        for u in units or [] if u["proto"]])
    heaviest = sorted(per_mesh.values(), key=lambda r: -r["tris_est"] * max(1, r["copies"]))[:10]
    facts.update({
        "meshes": meshes_unique, "placed_copies": placed, "veg_components": veg_components,
        "veg_instances": len(veg_names), "triangles_placed_est": tris_placed, "triangles_exact": tris_exact,
        "heaviest": heaviest, "cameras": cameras, "camera_span_m": cam_span, "lights": lights, "decals": 0,
        "materials": len(mats), "material_parents": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
        "glass_materials": glass, "textures": len(textures),
        "texture_mpix": round(sum(t["w"] * t["h"] for t in textures) / 1e6, 1),
        "textures_over_4k": sum(1 for t in textures if max(t["w"], t["h"]) > 4096),
        "backdrops": backdrops, "radius_m": {"p50": pct(0.5), "p90": pct(0.9), "p100": pct(1.0)},
        "uses_twinmotion_content": False, "mirrored": mirrored, "mirrored_count": len(mirrored),
        "duplicates": duplicates, "duplicate_count": len(duplicates), "light_intensity": {},
        "effect_anchors": [], "sounds": len(side.get("sounds") or []), "usd_instances": sum(1 for u in units or [] if u["proto"]),
    })

    # --- issues (the Datasmith vocabulary where it applies)
    if not usd.is_file():
        issue("fail", "missing-files", f"the USD stage {usd.name} is missing: export again")
    if tex_missing:
        issue("fail", "missing-files", f"{len(tex_missing)} texture files named by the sidecar are missing "
              f"(first: {tex_missing[0]}): export again")
    if side_error:
        issue("warn", "usd-sidecar", f"{side_error}: roles, lights and materials come from the stage alone")
    elif not side:
        issue("info", "usd-sidecar", f"no {SIDECAR_NAME} next to the stage (not exported by the WebShip add-on): "
              "no roles, lights or material data; the stage alone is read")
    elif side.get("schema") != SIDECAR_SCHEMA:
        issue("warn", "usd-sidecar", f"sidecar schema {side.get('schema')} (this reader knows {SIDECAR_SCHEMA}): "
              "update WebShip or the add-on")
    if how == "none" and usd.is_file():
        issue("info", "usd-stage-unread", "the stage was not read (no pxr here and no Blender found): triangles are "
              "estimated from the file size and placements are unknown; the import survey gives exact numbers")
    if not cameras:
        issue("warn", "no-cameras", "no cameras: the start point and play zone fall back to the scene centre; "
              "add a camera at the start view in Blender and export again")
    huge = [m for m in per_mesh.values() if m["tris_est"] > base.HUGE_MESH_TRIS]
    if huge:
        issue("warn", "huge-meshes", f"{len(huge)} meshes over 1 M triangles: "
              + ", ".join(f"{m['mesh']} {m['tris_est'] / 1e6:.1f} M" for m in huge[:5])
              + " (reduced through the Nanite fallback when outside the play zone; inside it, simplify in Blender)", auto=True)
    if backdrops:
        issue("info", "backdrops", f"{len(backdrops)} meshes larger than 500 m (background, ground): {', '.join(backdrops[:5])}", auto=True)
    if facts["textures_over_4k"]:
        issue("info", "big-textures", f"{facts['textures_over_4k']} textures over 4K (capped at 2048 in both builds)", auto=True)
    if glass:
        issue("warn", "glass", f"{len(glass)} glass/transparent materials ({', '.join(glass[:4])}): converted to the "
              "opaque/masked masters for now; check them")
    if kinds.get("fallback"):
        issue("warn", "usd-material-fallback", f"{kinds['fallback']} materials the exporter could not bake fell back to "
              "a constant colour (see the export report)")
    if side and not lights:
        issue("info", "no-lights", "no lights in the Blender scene: the lighting step creates sun and sky", auto=True)
    if mirrored:
        issue("warn", "mirrored-actors", f"{len(mirrored)} mirrored placements (negative scale: {', '.join(mirrored[:5])}): "
              "they bake black unless the audit un-mirrors them; else apply the scale in Blender (Object > Apply > Scale)",
              auto=False)
    if duplicates:
        issue("warn", "coplanar-duplicates", f"{len(duplicates)} duplicated instance(s) sitting on a twin "
              f"(e.g. {duplicates[0][0]} / {duplicates[0][1]}): z-fighting and lightmap bleed; the audit hides one, "
              "or delete it in Blender", auto=False)
    if veg_names:
        issue("info", "vegetation", f"{len(veg_names)} objects with the vegetation role in {veg_components} groups: "
              "culled by distance (web) and closer on Quest", auto=True)
    facts["issues"] = issues
    facts["status"] = "fail" if any(i["severity"] == "fail" for i in issues) else (
        "warn" if any(i["severity"] == "warn" for i in issues) else "ok")
    return facts
