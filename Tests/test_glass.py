"""Thin-wall glass (webship/glass.py), no Unreal. Run with the engine Python:

    python Tests/test_glass.py

Shapes: a single pane (Serre_GRP01's greenhouse film: one quad per pane), a closed slab, a slab whose edge strips are
another material (Twinmotion's MI_GlassSide), a back-to-back pair of sheets, a greenhouse wall of panes facing out, and
a pane whose vertices are split at a UV seam.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import glass as G  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def quad(p0, p1, p2, p3):
    """Two triangles, counter-clockwise p0 p1 p2 p3 (normal by the right-hand rule)."""
    return [(p0, p1, p2), (p0, p2, p3)]


def box(x0, y0, z0, x1, y1, z1):
    """A closed box, outward normals: 12 triangles, faces in the order -x +x -y +y -z +z (2 triangles each)."""
    v = lambda x, y, z: (x, y, z)  # noqa: E731
    return (quad(v(x0, y0, z0), v(x0, y0, z1), v(x0, y1, z1), v(x0, y1, z0)) +
            quad(v(x1, y0, z0), v(x1, y1, z0), v(x1, y1, z1), v(x1, y0, z1)) +
            quad(v(x0, y0, z0), v(x1, y0, z0), v(x1, y0, z1), v(x0, y0, z1)) +
            quad(v(x0, y1, z0), v(x0, y1, z1), v(x1, y1, z1), v(x1, y1, z0)) +
            quad(v(x0, y0, z0), v(x0, y1, z0), v(x1, y1, z0), v(x1, y0, z0)) +
            quad(v(x0, y0, z1), v(x1, y0, z1), v(x1, y1, z1), v(x0, y1, z1)))


# a 1 x 2 m pane in the x = 0 plane, normal -x (facing out of a greenhouse whose inside is +x)
pane = quad((0, 0, 0), (0, 0, 200), (0, 100, 200), (0, 100, 0))
check("single pane: every triangle single-faced", G.single_faced(pane) == [True, True], G.single_faced(pane))

slab = box(0, 0, 0, 1, 100, 200)        # 1 cm thick
check("closed 1 cm slab: none single-faced", not any(G.single_faced(slab)), G.single_faced(slab))

# slab: faces (x) = glass id 0, the four edge strips = id 1 (MI_GlassSide); topology over the whole mesh closes it
ids = [0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1]
st = G.section_stats(slab, ids, {0})
check("slab faces with edge strips in another material: 0 single-faced", st[0][0] == 0 and st[0][1] > 0, st)

back = quad((1, 0, 0), (1, 100, 0), (1, 100, 200), (1, 0, 200))     # facing +x, 1 cm behind the pane
check("back-to-back sheets (no edges): twins, none single-faced", not any(G.single_faced(pane + back)),
      G.single_faced(pane + back))
far = quad((30, 0, 0), (30, 100, 0), (30, 100, 200), (30, 0, 200))   # 30 cm away: another pane, not a twin
check("a back-facing pane 30 cm away is not a twin", G.single_faced(pane + far) == [True] * 4, G.single_faced(pane + far))
beside = quad((1, 300, 0), (1, 400, 0), (1, 400, 200), (1, 300, 200))  # facing back, 1 cm off, but 2 m sideways
check("a back-facing pane beside it (no overlap) is not a twin", all(G.single_faced(pane + beside)))

# a greenhouse wall: 10 panes side by side sharing edges (one open surface), all facing out
wall = []
for k in range(10):
    wall += quad((0, k * 100, 0), (0, k * 100, 200), (0, k * 100 + 100, 200), (0, k * 100 + 100, 0))
check("wall of 10 panes sharing edges: open surface, all single-faced", all(G.single_faced(wall)))

# UV seam: the second triangle's copy of the shared diagonal is 0.1 mm off (split vertices): still one surface
seam = [((0, 0, 0), (0, 0, 200), (0, 100, 200)), ((0, 0.01, 0.01), (0, 100, 200.01), (0, 100, 0))]
check("split vertices at a seam are welded", G.single_faced(seam) == [True, True])
check("a degenerate triangle is not single-faced", G.single_faced([((0, 0, 0), (0, 0, 0), (1, 0, 0))]) == [False])

# decisions
st = {"/Game/A": [9.0e4, 1.0e5], "/Game/B": [0.0, 2.0e4], "/Game/C": [0.0, 0.0], "/Game/D": [5.0e3, 1.0e4]}
d = G.decide(st)
check("auto: 90 % single-faced -> two-sided", d["/Game/A"] == {"two_sided": True, "share": 0.9, "m2": 10.0}, d["/Game/A"])
check("auto: closed glass -> one-sided", d["/Game/B"]["two_sided"] is False)
check("auto: no geometry -> one-sided, share None", d["/Game/C"] == {"two_sided": False, "share": None, "m2": 0.0})
check("auto: exactly THIN_SHARE -> two-sided", d["/Game/D"]["two_sided"] is True)
check("all / none override the geometry", G.decide(st, "all")["/Game/B"]["two_sided"] and not G.decide(st, "none")["/Game/A"]["two_sided"])

check("opacity floor: 0 -> 0.05, 0.03 -> 0.05, 0.2 untouched",
      G.floored_opacity(0.0) == 0.05 and G.floored_opacity(0.03) == 0.05 and G.floored_opacity(0.2) is None
      and G.floored_opacity(0.05) is None)

c = G.config({"glass": {"two_sided": "all", "min_opacity": 0.1}})
check("config: intake values", c == {"two_sided": "all", "min_opacity": 0.1, "max_opacity": 0.15, "specular": 0.5,
                                     "fresnel": 0.5}, c)
check("config: defaults", G.config(None) == {"two_sided": "auto", "min_opacity": 0.05, "max_opacity": 0.15,
                                             "specular": 0.5, "fresnel": 0.5}, G.config(None))
c = G.config({"glass": {"max_opacity": None, "specular": None, "fresnel": 1}})
check("config: null keeps the instance's value", c["max_opacity"] is None and c["specular"] is None and c["fresnel"] == 1.0, c)

# clear-glass cap: Serre's film (white tint, 0.42) and clear panes (0.25) come down to 0.15; its water (blue tint 0.3),
# its dark item glass (0.2, tint 0.003) and panes already under the cap are left alone
check("cap: white film 0.42 -> 0.15", G.capped_opacity(0.42, (1, 1, 1)) == 0.15)
check("cap: clear pane 0.25 -> 0.15", G.capped_opacity(0.25, (1, 1, 1)) == 0.15)
check("cap: pane at 0.1 untouched", G.capped_opacity(0.1, (1, 1, 1)) is None)
check("cap: water tint keeps its 0.3", G.capped_opacity(0.3, (0.0883, 0.1412, 0.3177)) is None)
check("cap: dark glass keeps its 0.2", G.capped_opacity(0.2, (0.003, 0.003, 0.003)) is None)
check("cap: no cap (null)", G.capped_opacity(0.9, (1, 1, 1), None) is None)
check("clear: a faint tint is still clear", G.is_clear((0.9, 0.95, 1.0)) and not G.is_clear((0.0974, 0.3698, 0.0)))
for bad in ({"two_sided": "yes"}, {"min_opacity": 2}, {"specular": 1.5}, {"max_opacity": 0.01}, {"fresnel": -1}):
    try:
        G.config({"glass": bad})
        check(f"config rejects {bad}", False)
    except ValueError:
        check(f"config rejects {bad}", True)

# export contract
m = G.marker(True, 1.52, (0.8, 0.9, 1.0, 1.0), 0.05, 0.02)
check("marker v1", m == {"v": 1, "thin": True, "double_sided": True, "ior": 1.52, "tint": [0.8, 0.9, 1.0],
                         "opacity": 0.05, "fresnel": 1.0, "roughness": 0.02, "specular": 0.5}, m)
gltf = {"materials": [{"name": "MI_Glass"}, {"name": "MI_Glass_SM_Pane_3"}, {"name": "MI_Wood"},
                      {"name": "MI_GlassSide", "doubleSided": True}],
        "extensionsUsed": ["EPIC_lightmap_textures"]}
markers = {"MI_Glass": m, "MI_GlassSide": G.marker(False, 1.5, None, 0.05, 0.5)}
r = G.patch_gltf(gltf, markers)
mats = gltf["materials"]
check("patch: exact and mesh-data-baked names tagged, others not", r["tagged"] == 3 and "extras" not in mats[2], r)
check("patch: doubleSided + KHR_materials_ior + marker",
      mats[0]["doubleSided"] is True and mats[0]["extensions"]["KHR_materials_ior"] == {"ior": 1.52}
      and mats[0]["extras"]["webship_glass"]["v"] == 1, mats[0])
check("patch: the longest UE name wins (MI_GlassSide is not MI_Glass_...)", mats[3]["extras"]["webship_glass"]["double_sided"] is False
      and "doubleSided" not in mats[3], mats[3])
check("patch: extensionsUsed lists KHR_materials_ior once",
      gltf["extensionsUsed"].count("KHR_materials_ior") == 1)
G.patch_gltf(gltf, markers)
check("patch: idempotent", gltf["extensionsUsed"].count("KHR_materials_ior") == 1 and mats[0]["extras"]["webship_glass"] == m)

print("\nFAILED: " + ", ".join(failures) if failures else "\nAll passed.")
sys.exit(1 if failures else 0)
