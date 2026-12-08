"""Estimators (AutoPrep, M7). Plain Python, no Unreal: they work on a recorded scene model (survey.scene_model),
so the planner can try lever combinations in milliseconds and the tests run without the editor.

  measure(model)            what the scene costs now around the player: triangles + draw calls per target (360
                            degrees, LOD by distance, culling, Quest minimum LOD / vegetation cap / far components),
                            texture Mpix per target cap. survey.around_player uses this same code.
  predict(model, settings)  apply_rules (what prep.optimize would do with these settings, on a copy) then measure.

Model (JSON-able):
  meshes:     {path: {name, tris [per LOD], screen [LOD screen sizes], radius (cm), sections, quest_min_lod,
                      nanite (bool), veg (bool)}}
  components: [{mesh, kind single|veg|ism, high (detail mode High+: not on Quest), end_cull (cm, 0 = none),
                dist (cm from the play box, -1 unknown), zone (ism: from its label), mats (key), points [[x,y,z,s]]}]
  textures:   [[w, h], ...] as imported
  center:     [x, y, z] player position; quest_veg_cull_cm; settings (prep settings when recorded)
"""

from __future__ import annotations

import copy
import math
import statistics

TARGETS = ("web", "quest")
DEFAULT_QUEST_VEG_CULL_CM = 8000
DEFAULT_AUTO_SCREENS = [1.0, 0.45, 0.25, 0.12]   # used when the model has no auto-LOD mesh to calibrate from
ZONE_RANK = {"play": 0, "mid": 1, "far": 2}


def _lod_for(screen: float, sizes: list[float], n: int) -> int:
    """As ComputeStaticMeshLOD: the highest LOD whose screen size is still above the object's screen size."""
    for i in range(min(len(sizes), n) - 1, -1, -1):
        if screen < sizes[i]:
            return i
    return 0


def measure(model: dict, center: list[float] | None = None, top: int = 8) -> dict:
    cx, cy, cz = center or model["center"]
    quest_cap = model.get("quest_veg_cull_cm", DEFAULT_QUEST_VEG_CULL_CM)
    out = {t: {"triangles": 0, "draw_calls": 0} for t in TARGETS}
    by_mesh = {t: {} for t in TARGETS}
    meshes = model["meshes"]
    for comp in model["components"]:
        mesh = meshes[comp["mesh"]]
        tris, sizes = mesh["tris"], mesh["screen"]
        n = len(tris)
        if n == 0:
            continue
        radius = mesh["radius"]
        qmin = min(max(0, mesh.get("quest_min_lod", 0)), n - 1)
        for target in TARGETS:
            if target == "quest" and comp.get("high"):
                continue
            cull = comp.get("end_cull") or 0
            if target == "quest" and comp["kind"] == "veg":
                cull = min(cull, quest_cap) if cull else quest_cap
            drawn, total = 0, 0
            for x, y, z, s in comp["points"]:
                d = max(1.0, math.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2))
                if cull and d > cull:
                    continue
                lod = _lod_for(radius * s / d, sizes, n)
                if target == "quest":
                    lod = max(lod, qmin)
                total += tris[lod]
                drawn += 1
            if drawn:
                out[target]["triangles"] += total
                out[target]["draw_calls"] += mesh["sections"]
                by_mesh[target][mesh["name"]] = by_mesh[target].get(mesh["name"], 0) + total
    caps = {"web": model.get("settings", {}).get("web_texture_cap", 2048),
            "quest": model.get("settings", {}).get("quest_texture_cap", 2048)}
    for target in TARGETS:
        cap = caps[target] or 2048
        out[target]["texture_mpix"] = round(sum(min(w, cap) * min(h, cap) for w, h in model.get("textures", [])) / 1e6, 1)
        out[target]["top"] = sorted(by_mesh[target].items(), key=lambda kv: -kv[1])[:top]
    return out


def auto_screens(model: dict, n: int) -> list[float]:
    """LOD screen sizes the engine auto-computes for an n-LOD chain, calibrated on the model's meshes that have one
    (median per LOD index); DEFAULT_AUTO_SCREENS otherwise."""
    rows = [m["screen"] for m in model["meshes"].values() if len(m["tris"]) == n and len(m["screen"]) >= n and not m.get("nanite")]
    if len(rows) >= 3:
        return [1.0] + [statistics.median(r[i] for r in rows) for i in range(1, n)]
    return (DEFAULT_AUTO_SCREENS + [0.05] * n)[:n]


def zone_of(dist_cm: float, mid_radius_m: float) -> str:
    if dist_cm is None or dist_cm <= 0:
        return "play"
    return "mid" if dist_cm <= mid_radius_m * 100 else "far"


def apply_rules(model: dict, cfg: dict) -> dict:
    """A copy of the model as prep.optimize would leave it with these settings (same rules, see prep.py)."""
    m2 = copy.deepcopy(model)
    meshes, comps = m2["meshes"], m2["components"]
    mid_r = cfg.get("mid_radius_m", 400.0)
    # zones per component
    for c in comps:
        if c["kind"] == "ism":
            c["zone"] = c.get("zone") or "play"
        elif c["kind"] == "veg":
            c["zone"] = "play"
        else:
            c["zone"] = zone_of(c.get("dist", -1), mid_r)
    # identical materials merged (matdedupe): fewer distinct materials per merged cell, more instancing groups
    if cfg.get("dedupe_materials") and model.get("material_alias"):
        alias = model["material_alias"]
        for c in comps:
            if c.get("mats"):
                c["mats"] = "|".join(alias.get(m, m) for m in c["mats"].split("|"))
    # dense play-zone meshes capped (interiors: SketchUp objects of 20-170 k triangles in a 8 x 10 m suite)
    pmax = cfg.get("play_max_tris") or 0
    if pmax:
        in_play = {c["mesh"] for c in comps if c["zone"] == "play" and c["kind"] != "veg"
                   and not str(c.get("label", "")).startswith("WS_")}   # merged cells aren't capped (prep.reduce_dense)
        for path in in_play:
            mesh = meshes[path]
            if mesh["tris"][0] > pmax * 1.2:
                if (mesh.get("source_tris") or mesh["tris"][0]) > cfg.get("nanite_above_tris", 200_000) or mesh.get("nanite"):
                    mesh["tris"], mesh["screen"], mesh["nanite"] = [pmax], [1.0], True
                else:
                    k = pmax / mesh["tris"][0]
                    mesh["tris"] = [max(1, int(t * k)) for t in mesh["tris"]]
    # instancing repeated singles (play/mid)
    groups: dict[tuple, list] = {}
    for c in comps:
        if c["kind"] == "single" and c["zone"] != "far":
            groups.setdefault((c["mesh"], c.get("mats", ""), c["zone"]), []).append(c)
    merged_ids = set()
    for (mesh, mats, zone), items in groups.items():
        if len(items) >= cfg.get("instance_min", 4):
            merged_ids.update(id(c) for c in items)
            comps.append({"mesh": mesh, "kind": "ism", "high": items[0].get("high", False), "end_cull": 0, "dist": 0,
                          "zone": zone, "mats": mats, "points": [p for c in items for p in c["points"]]})
    comps[:] = [c for c in comps if id(c) not in merged_ids]
    # merging small static objects per cell of the play zone (interiors: SketchUp gives one mesh per component)
    cell_m = cfg.get("merge_cell_m") or 0
    if cell_m > 0:
        max_cm = cfg.get("merge_max_m", 2.5) * 100
        cells: dict[tuple, list] = {}
        for c in comps:
            if c["kind"] == "single" and c["zone"] == "play" and not c.get("merged") \
                    and 0 < c.get("size", 1e9) <= max_cm and not str(c.get("label", "")).startswith("WS_"):
                x, y, _z, _s = c["points"][0]
                cells.setdefault((int(x // (cell_m * 100)), int(y // (cell_m * 100))), []).append(c)
        gone = set()
        for (ix, iy), items in cells.items():
            if len(items) < 2:
                continue
            gone.update(id(c) for c in items)
            pts = [c["points"][0] for c in items]
            cx, cy, cz = (sum(p[i] for p in pts) / len(pts) for i in range(3))
            radius = max(math.sqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] - cz) ** 2) + c.get("size", 0) / 2
                         for p, c in zip(pts, items))
            mats = {m for c in items for m in c.get("mats", "").split("|") if m}
            tris0 = sum(meshes[c["mesh"]]["tris"][0] for c in items)
            path = f"merged:{ix}_{iy}"
            meshes[path] = {"name": f"WS_Merged_{ix}_{iy}", "tris": [tris0], "screen": [1.0], "radius": radius,
                            "sections": max(1, len(mats)), "quest_min_lod": 0, "nanite": False, "source_tris": tris0}
            comps.append({"mesh": path, "kind": "single", "high": False, "end_cull": 0, "dist": 0, "zone": "play",
                          "mats": "|".join(sorted(mats)), "points": [[cx, cy, cz, 1.0]], "size": 2 * radius,
                          "merged": True, "label": f"WS_Merged_{ix}_{iy}"})
        comps[:] = [c for c in comps if id(c) not in gone]
    # per-component settings
    for c in comps:
        if c["kind"] == "veg":
            c["end_cull"] = int(cfg.get("veg_cull_end_m", 200.0) * 100)
        elif c["zone"] == "far":
            c["high"] = not cfg.get("far_on_quest", True)
    m2["quest_veg_cull_cm"] = int(cfg.get("quest_veg_cull_m", 80.0) * 100)
    # per-mesh: zone, reduction, LOD chain, Quest min LOD
    zone_uses: dict[str, dict] = {}
    for c in comps:
        u = zone_uses.setdefault(c["mesh"], {"zone": "far", "uses": {"play": 0, "mid": 0, "far": 0}, "veg": False})
        if c["kind"] == "veg":
            u["veg"] = True
            u["zone"] = "play"
            continue
        if ZONE_RANK[c["zone"]] < ZONE_RANK[u["zone"]]:
            u["zone"] = c["zone"]
        u["uses"][c["zone"]] += len(c["points"])
    percents = cfg.get("lod_percents", [1.0, 0.5, 0.25, 0.12])
    for path, mesh in meshes.items():
        u = zone_uses.get(path)
        if not u:
            continue
        zone = u["zone"]
        if zone == "mid" and u["uses"]["far"] >= cfg.get("far_share", 0.75) * max(1, sum(u["uses"].values())):
            zone = "far"
        limit = {"far": cfg.get("far_max_tris", 10_000), "mid": cfg.get("mid_max_tris", 60_000)}.get(zone)
        tris = mesh["tris"]
        source = mesh.get("source_tris") or tris[0]
        if limit and (tris[0] > limit * 1.2 or (mesh.get("nanite") and tris[0] < limit * 0.5)):
            if source > cfg.get("nanite_above_tris", 200_000) or mesh.get("nanite"):
                mesh["tris"], mesh["screen"], mesh["nanite"] = [limit], [1.0], True
            else:
                k = limit / tris[0]
                mesh["tris"] = [max(1, int(t * k)) for t in tris]
        tris = mesh["tris"]
        if len(tris) <= 1 and tris[0] > cfg.get("lod_min_tris", 5000) and not mesh.get("nanite"):
            mesh["tris"] = [max(1, int(tris[0] * p)) for p in percents]
            mesh["screen"] = auto_screens(model, len(percents))
        n = len(mesh["tris"])
        qlod = min(cfg.get("quest_min_lod", 1), n - 1)
        if zone == "far" and cfg.get("far_on_quest", True):
            qlod = n - 1
        if (mesh["tris"][0] > cfg.get("quest_min_lod_tris", 10_000) or u["veg"] or zone == "far") and n > 1:
            mesh["quest_min_lod"] = max(mesh.get("quest_min_lod", 0), qlod)
    m2["settings"] = {**model.get("settings", {}), **cfg}
    return m2


def predict(model: dict, cfg: dict) -> dict:
    return measure(apply_rules(model, cfg))


def grade(result: dict, budgets: dict) -> dict:
    """{target: {metric: ratio}} value / budget (> 1 = over)."""
    return {t: {k: result[t][k] / budgets[t][k] for k in ("triangles", "draw_calls", "texture_mpix")} for t in budgets}
