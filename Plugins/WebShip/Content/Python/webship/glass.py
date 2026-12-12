"""Thin-wall glass: which WebShip glass instances are single panes (drawn two-sided), the opacity floor, and what the
glTF export carries for the viewer. Pure data + logic (no `unreal`), so Tests/test_glass.py runs under plain Python;
materials.py (glass_rule) and gltf_scene.py (tag_glass) apply it. Docs/UE_TO_WEBXR.md "Glass (thin walls)".

Why: Twinmotion glass comes through Datasmith as thin single-sided panes. Serre_GRP01's greenhouse film is one quad
per pane, and the west / north walls face outward, so from inside the greenhouse they are back faces: culled, the
wall is simply not there. A closed slab (front + back + edges) must stay one-sided, or every pane draws twice.

The test is geometric, per mesh section: a triangle is SINGLE-FACED when (1) its connected surface is open (it has a
boundary edge once the vertices are welded by position: Datasmith splits vertices at UV seams) and (2) no triangle
faces back at it within TWIN_CM along its normal (a pane modelled as two back-to-back sheets is two faces already).
A glass instance is thin (two-sided) when at least THIN_SHARE of its surface is single-faced.

The export contract (extras.webship_glass, version 1) is MARKER below; the viewer reads it before any heuristic.
"""

from __future__ import annotations

import math

GLASS_MASTER = "M_WS_Glass"
MARKER_KEY = "webship_glass"
MARKER_VERSION = 1
WELD_CM = 0.05          # vertices closer than 0.5 mm are one vertex (Datasmith splits them at UV seams / hard edges)
TWIN_CM = 5.0           # a triangle facing back within 5 cm along the normal = the other side of the same pane
THIN_SHARE = 0.5        # share of a material's surface that must be single-faced for the material to be two-sided
MIN_OPACITY = 0.05      # glass below this opacity is raised to it: Serre's MI_GlassSide is 0 (invisible in UE)
TWO_SIDED_MODES = ("auto", "all", "none")
# Clear glass is see-through glass (owner, 2026-12-12: "the glass should be transparent and less reflective"). Twinmotion
# authors greenhouse film and display glass at 0.25-0.42 opacity, which read as frosted panes in UE and the viewer:
# - max_opacity: clear glass (no opacity map, a near-white tint) is capped here; tinted glass, water and dark glass
#   keep their own opacity (their tint IS their look). null = no cap.
# - specular: UE specular of every WebShip glass; 0.5 = F0 0.04 = real glass (ior 1.5). Twinmotion sets 1 (F0 0.08,
#   twice as reflective as glass). null = keep the instance's value.
# - fresnel: FresnelOpacity, how far the opacity rises toward 1 at grazing angles (1 = all the way, physical; the roof
#   of a greenhouse seen at a low angle then reads as a white mirror). null = keep the instance's value.
MAX_OPACITY = 0.15
CLEAR_TINT_MIN = 0.8    # tint luminance at or above this = clear glass (Serre's film and panes: 1.0; its water: 0.13)
DEFAULTS = {"min_opacity": MIN_OPACITY, "two_sided": "auto", "max_opacity": MAX_OPACITY, "specular": 0.5,
            "fresnel": 0.5}


def config(intake_materials: dict | None) -> dict:
    """intake.json "materials": {"glass": {"min_opacity": 0.05, "two_sided": "auto" | "all" | "none",
    "max_opacity": 0.15 | null, "specular": 0.5 | null, "fresnel": 0.5 | null}} -> the settings.
    A bad value raises (a typo must not quietly change every pane)."""
    g = dict(DEFAULTS)
    g.update(((intake_materials or {}).get("glass") or {}))
    if g["two_sided"] not in TWO_SIDED_MODES:
        raise ValueError(f'materials.glass.two_sided must be one of {", ".join(TWO_SIDED_MODES)}, not {g["two_sided"]!r}')
    for k in ("min_opacity", "max_opacity", "specular", "fresnel"):
        if g[k] is None and k != "min_opacity":
            continue
        g[k] = float(g[k])
        if not 0.0 <= g[k] <= 1.0:
            raise ValueError(f"materials.glass.{k} must be within 0..1 (or null), not {g[k]}")
    if g["max_opacity"] is not None and g["max_opacity"] < g["min_opacity"]:
        raise ValueError(f"materials.glass.max_opacity {g['max_opacity']} is below min_opacity {g['min_opacity']}")
    return g


def is_clear(tint) -> bool:
    """A near-white tint (Rec. 709 luminance >= CLEAR_TINT_MIN): clear glass, not tinted glass or water."""
    r, g, b = (list(tint) + [1.0, 1.0, 1.0])[:3]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b >= CLEAR_TINT_MIN


def capped_opacity(value: float, tint, cap: float | None = MAX_OPACITY) -> float | None:
    """The opacity to set for clear glass over the cap, or None (tinted glass, no cap, or already at or under it)."""
    if cap is None or not is_clear(tint):
        return None
    return cap if value > cap + 1e-6 else None


# ---- geometry ------------------------------------------------------------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _key(p, step=WELD_CM):
    return (round(p[0] / step), round(p[1] / step), round(p[2] / step))


def single_faced(tris: list) -> list:
    """tris: [(a, b, c)] vertex positions (cm, one mesh, any frame). Returns one bool per triangle: single-faced (an open
    surface with nothing facing back at it within TWIN_CM). Degenerate triangles are False."""
    n_tri = len(tris)
    keys = [tuple(_key(p) for p in t) for t in tris]
    edges: dict = {}
    for i, (ka, kb, kc) in enumerate(keys):
        for e in ((ka, kb), (kb, kc), (kc, ka)):
            if e[0] == e[1]:
                continue
            edges.setdefault(e if e[0] < e[1] else (e[1], e[0]), []).append(i)
    # connected surfaces (union-find over shared edges); open = holds a boundary edge (used by one triangle only)
    parent = list(range(n_tri))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for users in edges.values():
        r0 = find(users[0])
        for u in users[1:]:
            ru = find(u)
            if ru != r0:
                parent[ru] = r0
    open_roots = {find(users[0]) for users in edges.values() if len(users) == 1}

    # back-facing twins: bucket by quantized normal and a coarse cell (size from the biggest triangle, so a twin's
    # centroid is always in a neighbouring cell)
    geo = []
    biggest = 1.0
    for a, b, c in tris:
        cr = _cross(_sub(b, a), _sub(c, a))
        ln = math.sqrt(_dot(cr, cr))
        if ln < 1e-9:
            geo.append(None)
            continue
        n = (cr[0] / ln, cr[1] / ln, cr[2] / ln)
        cen = ((a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3)
        reach = max(math.dist(a, b), math.dist(b, c), math.dist(c, a))
        biggest = max(biggest, reach)
        geo.append((n, cen, reach, ln / 2))
    cell = max(biggest, TWIN_CM)
    buckets: dict = {}

    def nkey(n):
        return (round(n[0] * 4), round(n[1] * 4), round(n[2] * 4))
    for i, g in enumerate(geo):
        if g is None:
            continue
        n, cen = g[0], g[1]
        buckets.setdefault((nkey(n), _key(cen, cell)), []).append(i)

    out = []
    for i, g in enumerate(geo):
        if g is None or find(i) not in open_roots:
            out.append(False)
            continue
        n, cen, reach, _area = g
        neg = nkey((-n[0], -n[1], -n[2]))
        ck = _key(cen, cell)
        twin = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in buckets.get((neg, (ck[0] + dx, ck[1] + dy, ck[2] + dz)), ()):
                        n2, c2, reach2, _a2 = geo[j]
                        if _dot(n, n2) > -0.95:
                            continue
                        d = _sub(c2, cen)
                        along = _dot(d, n)
                        if abs(along) > TWIN_CM:
                            continue
                        side = _sub(d, (n[0] * along, n[1] * along, n[2] * along))
                        if math.sqrt(_dot(side, side)) <= max(reach, reach2):
                            twin = True
                            break
                    if twin:
                        break
                if twin:
                    break
            if twin:
                break
        out.append(not twin)
    return out


def area(t) -> float:
    a, b, c = t
    cr = _cross(_sub(b, a), _sub(c, a))
    return math.sqrt(_dot(cr, cr)) / 2


def section_stats(tris: list, material_ids: list, wanted: set) -> dict:
    """One mesh: {material id: [single-faced area, total area]} (cm2) for the ids in `wanted` (the glass slots).
    The topology and twin tests run over ALL the mesh's triangles: a slab's edge strip in another material still
    closes its faces."""
    if not wanted:
        return {}
    flags = single_faced(tris)
    out: dict = {}
    for t, mid, single in zip(tris, material_ids, flags):
        if mid in wanted:
            row = out.setdefault(mid, [0.0, 0.0])
            a = area(t)
            row[1] += a
            if single:
                row[0] += a
    return out


def decide(stats: dict, mode: str = "auto") -> dict:
    """stats: {material path: [single area, total area]} summed over the meshes using it.
    -> {path: {"two_sided": bool, "share": single / total (None without geometry), "m2": total m2}}."""
    out = {}
    for path, (single, total) in stats.items():
        share = (single / total) if total > 0 else None
        if mode == "all":
            two = True
        elif mode == "none":
            two = False
        else:
            two = share is not None and share >= THIN_SHARE
        out[path] = {"two_sided": two, "share": None if share is None else round(share, 3), "m2": round(total / 1e4, 2)}
    return out


def floored_opacity(value: float, floor: float = MIN_OPACITY) -> float | None:
    """The opacity to set, or None when the value is already at or above the floor."""
    return None if value >= floor - 1e-6 else floor


# ---- the export contract -------------------------------------------------------------------------------------------

def marker(two_sided: bool, ior: float, tint, opacity: float, roughness: float, specular: float = 0.5,
           fresnel: float = 1.0) -> dict:
    """extras.webship_glass (version 1) for one glTF material. All values are the UE instance's own (not baked):
      v            1
      thin         True: a single pane with no thickness (glTF thin-walled: transmission without KHR_materials_volume;
                   no refraction offset). WebShip glass is always thin: the master has no volume / refraction.
      double_sided the material is drawn from both sides (the glTF doubleSided flag says the same). True = the pane is
                   ONE sheet of triangles: draw it two-sided, never duplicate it. False = the glass has its own back
                   faces (a slab or a back-to-back pair): draw one-sided.
      ior          index of refraction (also in KHR_materials_ior), for the Fresnel term only
      tint         [r, g, b] linear, 0..1: the transmission tint (TintColor); the exported baseColor is black
      opacity      the head-on opacity (coverage at normal incidence; UE raises it to 1 at grazing angles)
      fresnel      0..1: how far UE raises the opacity toward 1 at grazing angles (FresnelOpacity)
      roughness    the instance's roughness scalar (before the roughness map: the glTF roughnessFactor is the effective one)
      specular     UE specular (0.5 = F0 0.04 = ior 1.5)
    """
    t = list(tint)[:3] if tint is not None else [1.0, 1.0, 1.0]
    return {"v": MARKER_VERSION, "thin": True, "double_sided": bool(two_sided),
            "ior": round(float(ior), 4), "tint": [round(float(c), 4) for c in t],
            "opacity": round(float(opacity), 4), "fresnel": round(float(fresnel), 4),
            "roughness": round(float(roughness), 4), "specular": round(float(specular), 4)}


def _match(name: str, markers: dict):
    """The marker for a glTF material name: exact, or the exporter's mesh-data bake name '<material>_<mesh>'
    (GLTFDelayedMaterialTasks.cpp GetMaterialName); the longest material name wins."""
    if name in markers:
        return markers[name]
    best = None
    for m in markers:
        if name.startswith(m + "_") and (best is None or len(m) > len(best)):
            best = m
    return markers[best] if best else None


def patch_gltf(gltf: dict, markers: dict) -> dict:
    """Write the glass description into a glTF JSON (in place): for every material matching a marker (by UE instance
    name), doubleSided = the marker's, KHR_materials_ior.ior = its ior (the exporter writes 1.0 unless the material
    refracts, and WebShip glass does not), extras.webship_glass = the marker. Idempotent.
    Returns {"tagged": n, "names": [...]}."""
    names = []
    for mat in gltf.get("materials", []):
        m = _match(mat.get("name") or "", markers)
        if m is None:
            continue
        if m["double_sided"]:
            mat["doubleSided"] = True
        else:
            mat.pop("doubleSided", None)
        mat.setdefault("extensions", {})["KHR_materials_ior"] = {"ior": m["ior"]}
        mat.setdefault("extras", {})[MARKER_KEY] = dict(m)
        names.append(mat.get("name"))
    if names:
        used = gltf.setdefault("extensionsUsed", [])
        if "KHR_materials_ior" not in used:
            used.append("KHR_materials_ior")
    return {"tagged": len(names), "names": names}
