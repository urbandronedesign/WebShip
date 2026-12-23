"""Pre-import scene check (AutoPrep, M7): reads a Datasmith export (.udatasmith XML + its asset files) in seconds,
without Unreal, and lists what the preparation will face. Plain Python.

    facts = check.check(r"<projects_root>\\TwinmotionExports\\Desert\\desert.udatasmith")
    check.to_markdown(facts)

facts: inventory (meshes, placed copies, vegetation instances, cameras, lights, decals, materials by Twinmotion
master, textures with sizes), signals for classify.py (extents, camera spread) and "issues": each with a severity
(info / warn / fail), a code, a message and whether a WebShip step fixes it ("auto").

Triangle counts are ESTIMATES from the .udsmesh file sizes (no mesh reader): tris ~ 0.00118 x bytes^1.196, fitted on
Desert's 41 meshes (159 to 8.4 M triangles; within ~40%). The import survey gives exact numbers.
"""

from __future__ import annotations

import math
import statistics
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

HUGE_MESH_TRIS = 1_000_000
BACKDROP_SIZE_CM = 50_000          # a single mesh bigger than 500 m: background mountains, sky dome, ground plane
LIGHT_TAGS = {"Light", "PointLight", "SpotLight", "DirectionalLight", "AreaLight", "LightmassPortal", "SkyLight"}


def estimate_triangles(udsmesh_bytes: int) -> int:
    return int(0.00118 * max(udsmesh_bytes, 1) ** 1.196)


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return struct.unpack(">II", head[16:24])
    return None


def _pos(t) -> tuple[float, float, float, float]:
    """(x, y, z, scale) of a <Transform> (world space, cm)."""
    if t is None:
        return 0.0, 0.0, 0.0, 1.0
    g = lambda k, d=0.0: float(t.get(k, d))  # noqa: E731
    return g("tx"), g("ty"), g("tz"), max(abs(g("sx", 1)), abs(g("sy", 1)), abs(g("sz", 1)))


def _walk(elem):
    for child in elem:
        yield child
        kids = child.find("children")
        if kids is not None:
            yield from _walk(kids)


DUP_CM = 1.0      # "sitting on its twin": translation within 1 cm (Datasmith units are cm)
DUP_EPS = 1e-3    # rotation quaternion and scale tolerance


def _pose(t) -> tuple:
    """(tx, ty, tz, qx, qy, qz, qw, sx, sy, sz) of a <Transform>; a missing attribute is the identity default."""
    if t is None:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0)
    g = lambda k, d: float(t.get(k, d))  # noqa: E731
    return (g("tx", 0), g("ty", 0), g("tz", 0), g("qx", 0), g("qy", 0), g("qz", 0), g("qw", 1),
            g("sx", 1), g("sy", 1), g("sz", 1))


def _mirrored(p) -> bool:
    """A negative scale product is a mirrored copy: its faces are inside out, and Lightmass lights the back face so
    the mesh bakes black. Serre_GRP01 (944 ActorMesh, 18k transforms) has none, so this is for other exports."""
    return p[7] * p[8] * p[9] < 0


def _same_placement(p, q) -> bool:
    if any(abs(p[i] - q[i]) >= DUP_CM for i in range(3)):
        return False
    if any(abs(p[i] - q[i]) >= DUP_EPS for i in range(7, 10)):
        return False
    # q and -q are the same rotation, so a quaternion sign flip is still the same placement
    same = all(abs(p[i] - q[i]) < DUP_EPS for i in range(3, 7))
    flip = all(abs(p[i] + q[i]) < DUP_EPS for i in range(3, 7))
    return same or flip


def _find_duplicates(actors: list) -> list:
    """[(label, mesh, pose)] -> [(kept_label, duplicate_label)]. A grid of 1 cm cells per mesh: an actor is only
    compared with the 27 cells around it, not with every other actor, so it stays O(n) on a 900+ actor export.
    The duplicate is not stored, so a third twin pairs with the one kept actor."""
    grid: dict = {}
    pairs: list = []
    for label, mesh, p in actors:
        cx, cy, cz = (math.floor(v) for v in p[:3])
        twin = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for kept, q in grid.get((mesh, cx + dx, cy + dy, cz + dz), ()):
                        if twin is None and _same_placement(p, q):
                            twin = kept
        if twin is None:
            grid.setdefault((mesh, cx, cy, cz), []).append((label, p))
        else:
            pairs.append((twin, label))
    return pairs


def _heavy_groups(scene, meshes: dict) -> list[dict]:
    """The groups that hold the triangles, heaviest first: [{"label", "tris_est", "meshes"}], to say what to hide in
    Twinmotion. Starts at the top of the scene; a group with over half of all the triangles gives way to its own groups
    while one of them holds several objects (Trees and plants -> Street trees, not one line per tree). A mesh used
    twice counts once, where it is met first: it is imported once."""
    seen: set = set()

    def read(elem) -> dict:
        ref = elem.find("mesh")
        name = ref.get("name") if ref is not None else None
        own = name in meshes and name not in seen
        if own:
            seen.add(name)
        kids = elem.find("children")
        kids = [read(k) for k in kids] if kids is not None else []
        # Twinmotion's labels arrive with _ for spaces and brackets
        label = " ".join((elem.get("label") or elem.get("name") or "?").replace("_", " ").split())
        return {"label": label, "kids": kids, "tris_est": (meshes[name]["tris_est"] if own else 0) + sum(k["tris_est"] for k in kids),
                "meshes": int(own) + sum(k["meshes"] for k in kids)}

    groups = [read(e) for e in scene if e.tag.startswith("Actor")]
    total = sum(g["tris_est"] for g in groups)
    while True:
        big = next((g for g in groups if g["tris_est"] > total / 2 and any(k["meshes"] > 1 for k in g["kids"])), None)
        if big is None:
            break
        groups.remove(big)
        groups += big["kids"]
    return [{k: g[k] for k in ("label", "tris_est", "meshes")}
            for g in sorted(groups, key=lambda g: -g["tris_est"])[:10] if g["tris_est"]]


def check(udatasmith: str | Path, tm_path: str | Path | None = None, tm_inventory: dict | None = None,
          tm_error: str | None = None) -> dict:
    """tm_path: the project's .tm, read for the "tm-lost-<feature>" issues (fidelity.lost_issues); tm_inventory: an
    inventory already read (tm_intake reads it once for intake.json too); tm_error: why the caller could not read it
    (class + fixed reason, no path), reported as "tm-unreadable". None of them: only what the XML shows."""
    if str(udatasmith).lower().endswith((".usd", ".usda", ".usdc", ".usdz")):
        from webship import check_usd       # the USD reader (B3): same facts dictionary, from the sidecar + the stage
        return check_usd.check(udatasmith)
    path = Path(udatasmith)
    root_dir = path.parent
    scene = ET.parse(path).getroot()
    host = scene.findtext("Host") or "?"
    app = scene.find("Application")
    facts: dict = {"file": str(path), "host": host,
                   "host_version": app.get("ProductVersion") if app is not None else "?",
                   "sdk": scene.findtext("SDKVersion") or "?"}
    issues: list[dict] = []

    def issue(severity, code, message, auto=False):
        issues.append({"severity": severity, "code": code, "message": message, "auto": auto})

    # --- meshes (assets)
    meshes, missing = {}, []
    for m in scene.findall("StaticMesh"):
        f = m.find("file")
        fpath = root_dir / f.get("path") if f is not None else None
        size = m.find("Size")
        nbytes = fpath.stat().st_size if fpath and fpath.is_file() else 0
        if fpath and not nbytes:
            missing.append(str(fpath))
        dims = [float(size.get(k, 0)) for k in ("x", "y", "z")] if size is not None else [0, 0, 0]
        uv = m.find("LightmapUV")   # an Element without children is falsy: compare with None
        meshes[m.get("name")] = {"label": m.get("label") or m.get("name"), "bytes": nbytes,
                                 "tris_est": estimate_triangles(nbytes) if nbytes else 0, "size_cm": dims,
                                 "lightmap_uv": int(float(uv.get("value", -1))) if uv is not None else -1,
                                 "copies": 0, "veg_instances": 0}

    # --- actors (world-space transforms; nested under <children>)
    placed, veg_instances, decals, cameras, lights, points = 0, 0, 0, [], {}, []
    mirrored, actor_meshes, intensities = [], [], {}
    anchor_labels: list[tuple[str, str]] = []      # (label, ResourceID guid)
    for a in _walk(scene):
        tag = a.tag
        if tag == "ActorMesh":
            ref = a.find("mesh")
            m = meshes.get(ref.get("name")) if ref is not None else None
            label = a.get("label") or a.get("name") or "?"
            pose = _pose(a.find("Transform"))
            if _mirrored(pose):
                mirrored.append(label)
            if ref is not None:
                actor_meshes.append((label, ref.get("name"), pose))
            x, y, z, s = _pos(a.find("Transform"))
            if m:
                m["copies"] += 1
                placed += 1
                points.append((x, y, z, m, s))
        elif tag == "ActorHierarchicalInstancedStaticMesh":
            ref = a.find("mesh")
            m = meshes.get(ref.get("name")) if ref is not None else None
            inst = a.find("Instances")
            if m is not None and inst is not None:
                for t in inst.findall("Transform"):
                    if _mirrored(_pose(t)):
                        mirrored.append(a.get("label") or a.get("name") or "?")
                    x, y, z, s = _pos(t)
                    m["veg_instances"] += 1
                    veg_instances += 1
                    points.append((x, y, z, m, s))
        elif tag == "Camera":
            x, y, z, _s = _pos(a.find("Transform"))
            cameras.append({"label": a.get("label") or a.get("name"), "pos": [round(x), round(y), round(z)]})
        elif tag == "DecalActor":
            decals += 1
        elif tag == "Actor":
            # an empty Actor with a Twinmotion.ResourceID tag and nothing under it: a particle effect or a sound emitter
            # (a Twinmotion GROUP has the same tag and children, so it is not one)
            kids = a.find("children")
            rid = [t.get("value", "") for t in a.findall("tag") if (t.get("value") or "").startswith("Twinmotion.ResourceID.")]
            if rid and (kids is None or len(kids) == 0):
                anchor_labels.append((a.get("label") or a.get("name") or "?", rid[0][len("Twinmotion.ResourceID."):].replace("-", "").lower()))
        elif tag in LIGHT_TAGS:
            kind = a.get("type") or tag
            lights[kind] = lights.get(kind, 0) + 1
            # <Intensity value="..."/> is a CHILD element (Serre_GRP01: 14 lights, values 36.5 to 583.9 lm)
            inten = a.find("Intensity")
            if inten is not None and float(inten.get("value", 0)) > 0:
                intensities.setdefault(kind, []).append(float(inten.get("value")))

    duplicates = _find_duplicates(actor_meshes)
    light_intensity = {k: {"min": round(min(v), 2), "max": round(max(v), 2), "count": len(v)}
                       for k, v in intensities.items()}

    # --- materials and textures
    parents: dict[str, int] = {}
    glass = []
    for mi in scene.findall("MaterialInstance"):
        parent = (mi.get("PathName") or "?").rsplit("/", 1)[-1].split(".")[0]
        parents[parent] = parents.get(parent, 0) + 1
        label = mi.get("label") or ""
        if any(k in (parent + label).lower() for k in ("glass", "transparent", "water", "verre")):
            glass.append(label)
    plain_materials = len(scene.findall("Material")) - sum(len(m.findall("Material")) for m in scene.findall("StaticMesh"))
    textures, tex_missing = [], []
    for t in scene.findall("Texture"):
        tpath = root_dir / (t.get("file") or "")
        wh = png_size(tpath) if tpath.is_file() else None
        if not tpath.is_file():
            tex_missing.append(str(tpath))
        textures.append({"label": t.get("label"), "w": wh[0] if wh else 0, "h": wh[1] if wh else 0})
    uses_tm_content = any((mi.get("PathName") or "").startswith("/Game/Twinmotion") for mi in scene.findall("MaterialInstance"))

    # --- extents (signals for classify.py)
    backdrops = sorted({m["label"] for m in meshes.values()
                        if max(m["size_cm"]) >= BACKDROP_SIZE_CM and (m["copies"] or m["veg_instances"])})
    near = [(x, y, z) for x, y, z, m, s in points if max(m["size_cm"]) * s < BACKDROP_SIZE_CM]
    if cameras:
        cx = [c["pos"][0] for c in cameras]
        cy = [c["pos"][1] for c in cameras]
        cam_span = [round((max(cx) - min(cx)) / 100, 1), round((max(cy) - min(cy)) / 100, 1)]
        center = (sum(cx) / len(cx), sum(cy) / len(cy))
    else:
        cam_span = [0.0, 0.0]
        center = (statistics.median([p[0] for p in near]), statistics.median([p[1] for p in near])) if near else (0.0, 0.0)
    dists = sorted(math.hypot(x - center[0], y - center[1]) for x, y, _z in near)

    def pct(q):
        return round(dists[min(len(dists) - 1, int(q * len(dists)))] / 100, 1) if dists else 0.0

    tris_placed = sum(m["tris_est"] * (m["copies"] + m["veg_instances"]) for m in meshes.values())
    facts.update({
        "meshes": len(meshes), "placed_copies": placed, "veg_components": sum(1 for m in meshes.values() if m["veg_instances"]),
        "veg_instances": veg_instances, "triangles_placed_est": tris_placed,
        "mesh_triangles_est": sum(m["tris_est"] for m in meshes.values()),      # what the import holds in memory
        "mesh_groups": _heavy_groups(scene, meshes),
        "heaviest": sorted(({"mesh": m["label"], "tris_est": m["tris_est"], "copies": m["copies"] + m["veg_instances"]}
                            for m in meshes.values()), key=lambda r: -r["tris_est"] * max(1, r["copies"]))[:10],
        "cameras": cameras, "camera_span_m": cam_span,
        "lights": lights, "decals": decals,
        "materials": len(scene.findall("MaterialInstance")) + max(0, plain_materials),
        "material_parents": dict(sorted(parents.items(), key=lambda kv: -kv[1])), "glass_materials": glass,
        "textures": len(textures), "texture_mpix": round(sum(t["w"] * t["h"] for t in textures) / 1e6, 1),
        "textures_over_4k": sum(1 for t in textures if max(t["w"], t["h"]) > 4096),
        "backdrops": backdrops,
        "radius_m": {"p50": pct(0.5), "p90": pct(0.9), "p100": pct(1.0)},
        "uses_twinmotion_content": uses_tm_content,
        "mirrored": mirrored, "mirrored_count": len(mirrored),
        "duplicates": duplicates, "duplicate_count": len(duplicates),
        "light_intensity": light_intensity, "effect_anchors": anchor_labels,
    })

    # --- issues
    if missing or tex_missing:
        issue("fail", "missing-files", f"{len(missing)} mesh and {len(tex_missing)} texture files referenced by the export "
              f"are missing (first: {(missing + tex_missing)[0]}): export again")
    if uses_tm_content and not (root_dir / "Content" / "Twinmotion").is_dir():
        issue("fail", "no-twinmotion-content", "the export uses /Game/Twinmotion materials but has no Content/Twinmotion "
              "folder: export with Twinmotion into a folder that contains a Content subfolder")
    if not cameras:
        issue("warn", "no-cameras", "no cameras: the start point and play zone fall back to the scene centre; "
              "add a camera at the start view in Twinmotion and export again")
    huge = [m for m in meshes.values() if m["tris_est"] > HUGE_MESH_TRIS]
    if huge:
        issue("warn", "huge-meshes", f"{len(huge)} meshes over ~1 M triangles (estimated): "
              + ", ".join(f"{m['label']} ~{m['tris_est'] / 1e6:.1f} M" for m in huge[:5])
              + " (reduced through the Nanite fallback when outside the play zone; inside it, simplify in the source)", auto=True)
    if backdrops:
        issue("info", "backdrops", f"{len(backdrops)} meshes larger than 500 m (background, ground): {', '.join(backdrops[:5])}", auto=True)
    if facts["textures_over_4k"]:
        issue("info", "big-textures", f"{facts['textures_over_4k']} textures over 4K (capped at 2048 in both builds)", auto=True)
    if decals:
        issue("warn", "decals", f"{decals} decals: drawn on the web; the Quest renderer (mobile forward) probably "
              "doesn't draw them (check on the headset)")
    if glass:
        issue("warn", "glass", f"{len(glass)} glass/transparent materials ({', '.join(glass[:4])}): converted to the "
              "opaque/masked masters for now; check them")
    if not lights and host == "Twinmotion":
        issue("info", "no-lights", "no lights exported (Twinmotion's sun and sky don't export): the lighting step creates them", auto=True)
    if mirrored:
        issue("warn", "mirrored-actors", f"{len(mirrored)} mirrored actors (negative scale: {', '.join(mirrored[:5])}): "
              "they bake black unless the audit un-mirrors them; else mirror the object in the source instead of scaling by -1",
              auto=False)   # auto=True once the audit step's fix_mirrored action exists (bake audit v2, step 5a)
    if duplicates:
        issue("warn", "coplanar-duplicates", f"{len(duplicates)} duplicated actor(s) sitting on a twin "
              f"(e.g. {duplicates[0][0]} / {duplicates[0][1]}): z-fighting and lightmap bleed; the audit hides one, "
              "or delete it in the source", auto=False)   # auto=True once the audit's hide_duplicate action exists (step 5a)
    # Lamps of one type spread over more than 10x (36 vs 584 lm in Serre_GRP01) come from mixed units in the source
    for kind, r in light_intensity.items():
        if r["max"] / r["min"] > 10:
            issue("info", "lamp-units", f"{kind} intensities range {r['min']:.0f} to {r['max']:.0f} ({r['count']} lamps): "
                  "mixed units from the source; check them after the bake")
    if anchor_labels:
        # classified by label here: the .tm is read at import (tm_intake.py), where the verified classification is
        from webship import effects
        cat = effects.load_catalog()
        kinds = [effects.classify_label(lbl, cat) for lbl, _g in anchor_labels]
        types = sorted({k["type"] for k in kinds if k["kind"] == "particle"})
        sounds = sum(1 for k in kinds if k["kind"] == "audio")
        fx = sum(1 for k in kinds if k["kind"] == "particle")
        if fx or sounds:        # an anchor the labels don't name is not reported: the .tm may know it at import
            issue("info", "effects-anchors", f"{fx} effect anchors ({', '.join(types)}) and {sounds} sound anchors: WebShip "
                  "places the effects (step effects); Twinmotion's cloud sounds do not export", auto=True)
    if veg_instances:
        issue("info", "vegetation", f"{veg_instances:,} vegetation instances in {facts['veg_components']} instanced "
              "groups: culled by distance (web) and closer on Quest", auto=True)
    if any(m["lightmap_uv"] < 0 for m in meshes.values()) and lights:
        issue("info", "lightmap-uvs", "meshes have no lightmap UVs: the import generates them (needed for a bake)", auto=True)
    # What Twinmotion authored that the export loses (Docs/TWINMOTION_FIDELITY.md): info only, one per feature. Never
    # allowed to break the check: a .tm we cannot read only costs these lines.
    if host == "Twinmotion" or tm_path or tm_inventory or tm_error:
        from webship import fidelity, tmfile
        try:
            if tm_inventory is None and tm_path and not tm_error:
                tm_inventory = tmfile.inventory(tm_path)
        except Exception as e:  # noqa: BLE001 - an unreadable .tm is not a broken export
            tm_error = f"{type(e).__name__}: the .tm could not be read"     # never str(e): it holds the path
            tm_inventory = None
        if tm_error:
            issue("info", "tm-unreadable", f"{tm_error}: lost features from the export only")
        lost = fidelity.lost_issues(fidelity.survey_udatasmith(path, scene), tm_inventory)
        issues.extend({k: i[k] for k in ("severity", "code", "message", "auto")} for i in lost)
        facts["tm_lost"] = {i["code"]: i["count"] for i in lost}
    facts["issues"] = issues
    facts["status"] = "fail" if any(i["severity"] == "fail" for i in issues) else (
        "warn" if any(i["severity"] == "warn" for i in issues) else "ok")
    return facts


def to_markdown(facts: dict, classification: dict | None = None) -> str:
    mark = {"ok": "OK", "warn": "WARN", "fail": "FAIL", "info": "info"}
    lines = [f"# Scene check: {Path(facts['file']).name} ({mark[facts['status']]})", "",
             (f"Exported by {facts['host']} {facts['host_version']} ({facts['sdk']}). Triangle counts are "
              + ("exact (read from the stage)." if facts.get("triangles_exact") else "estimates from the file size.")
              + " The import survey gives the final numbers.") if facts.get("sdk", "").startswith("USD") else
             (f"Exported by {facts['host']} {facts['host_version']} (Datasmith SDK {facts['sdk']}). Triangle counts are "
              "estimates from file sizes (about +-40%); the import survey gives exact numbers."), ""]
    if classification:
        lines += [f"**Scene type: {classification['profile']}** (confidence {classification['confidence']:.0%})"
                  + (" - please confirm" if classification.get("ask") else ""), ""]
        lines += [f"- {r}" for r in classification["reasons"]] + [""]
    lines += ["## Issues", ""]
    lines += [f"- **{mark[i['severity']]}** {i['message']}" + (" *(fixed by WebShip)*" if i["auto"] else "")
              for i in facts["issues"]] or ["- none"]
    if facts["mirrored"] or facts["duplicates"]:
        lines += ["", "## Fix in the source", ""]
        lines += [f"- mirrored (negative scale): {label}" for label in facts["mirrored"][:20]]
        lines += [f"- duplicate on its twin: {kept} / {dup}" for kept, dup in facts["duplicates"][:20]]
    lines += ["", "## Inventory", "",
              f"- Meshes: {facts['meshes']} unique, {facts['placed_copies']:,} placed copies, "
              f"{facts['veg_instances']:,} vegetation instances; ~{facts['triangles_placed_est'] / 1e6:.1f} M triangles placed" + ("" if facts.get("triangles_exact") else " (estimate)"),
              f"- Cameras: {len(facts['cameras'])} ({', '.join(c['label'] for c in facts['cameras'][:8])}), "
              f"spread {facts['camera_span_m'][0]} x {facts['camera_span_m'][1]} m",
              f"- Scene radius around the cameras (without backdrops): half the objects within {facts['radius_m']['p50']} m, "
              f"90% within {facts['radius_m']['p90']} m, all within {facts['radius_m']['p100']} m",
              f"- Lights: {facts['lights'] or 'none'}; decals: {facts['decals']}",
              f"- Materials: {facts['materials']} (parents: {facts['material_parents']})",
              f"- Textures: {facts['textures']} ({facts['texture_mpix']} Mpix as exported, {facts['textures_over_4k']} over 4K)",
              "", "## Heaviest meshes (estimated triangles x copies)", ""]
    lines += [f"- {m['mesh']}: ~{m['tris_est']:,} x {m['copies']}" for m in facts["heaviest"]]
    return "\n".join(lines) + "\n"
