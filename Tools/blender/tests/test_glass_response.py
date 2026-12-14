"""Pure-Python tests (no bpy) for webship_export/glass_response.py (Docs/PLAN_BLENDER_BAKE.md "W + G"): the response
of the Pavilion's two glasses read from duck-typed node trees, the Fresnel against known values, the factor nodes, and
what is refused.

    python Tools/blender/tests/test_glass_response.py
"""
import os
import sys
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import glass_response as G  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


class Inputs(list):
    """bpy's node inputs: by index and by name"""
    def get(self, name):
        return next((s for s in self if s.name == name), None)

    def __getitem__(self, k):
        return self.get(k) if isinstance(k, str) else list.__getitem__(self, k)


def sock(name, value=None, src=None, out="BSDF"):
    s = NS(name=name, default_value=value, is_linked=src is not None, links=[])
    if src is not None:
        s.links = [NS(from_node=src, from_socket=NS(name=out))]
    return s


def node(type_, *inputs):
    return NS(type=type_, inputs=Inputs(inputs))


def output(src):
    return node("OUTPUT_MATERIAL", sock("Surface", None, src))


def mat(out):
    return NS(use_nodes=True, node_tree=NS(nodes=[out]))


# the Pavilion's glass_architectural: Mix(Layer Weight Facing (blend 0.2), Add(Transparent 0.97, Glossy 0.011), Glossy 0.8)
transp = node("BSDF_TRANSPARENT", sock("Color", (0.966, 0.97, 0.931, 1)))
g1 = node("BSDF_GLOSSY", sock("Color", (0.011, 0.011, 0.011, 1)), sock("Roughness", 0.0))
add = node("ADD_SHADER", sock("Shader", None, transp), sock("Shader", None, g1))
g2 = node("BSDF_GLOSSY", sock("Color", (0.8, 0.8, 0.8, 1)), sock("Roughness", 0.0), sock("Normal", None, node("BUMP"), "Normal"))
lw = node("LAYER_WEIGHT", sock("Blend", 0.2), sock("Normal", (0.0, 0.0, 0.0)))
mix = node("MIX_SHADER", sock("Fac", None, lw, "Facing"), sock("Shader", None, add), sock("Shader", None, g2))
r = G.glass_response(mat(output(mix)))
check(r is not None and r["model"] == "mix" and r["factor"] == {"kind": "facing", "blend": 0.2}
      and abs(r["t"][0] - 0.9663) < 1e-3 and r["t"][1] == 0.0 and abs(r["r"][0] - 0.011) < 1e-3 and abs(r["r"][1] - 0.8) < 1e-6,
      "fake glass read: %s" % r)
t, rr = G.transmit_reflect(r, 1.0)
check(abs(t - 0.9663) < 1e-3 and abs(rr - 0.011) < 1e-3, "head-on: 97 %% through, the 0.011 glossy: %s %s" % (t, rr))
t, rr = G.transmit_reflect(r, 0.5)
f = 1 - 0.5 ** 0.4
check(abs(t - 0.9663 * (1 - f)) < 1e-3 and abs(rr - (0.011 * (1 - f) + 0.8 * f)) < 1e-3, "N.V 0.5 (Blender's facing, blend 0.2)")
check(abs(G.factor_value({"kind": "facing", "blend": 0.5}, 0.3) - 0.7) < 1e-9, "facing at blend 0.5 is 1 - N.V")

# the pool's water: a Glass BSDF, IOR 1.1, white
glass = node("BSDF_GLASS", sock("Color", (1, 1, 1, 1)), sock("Roughness", 0.055), sock("IOR", 1.1))
w = G.glass_response(mat(output(glass)))
check(w == {"model": "fresnel", "ior": 1.1, "tint": [1.0, 1.0, 1.0], "roughness": 0.055, "scatter": False}, "water read: %s" % w)
# the pool's own bump (0.01 x 0.001 over an image) leaves it clear; the Classroom's frostedGlass (0.06 x 0.1) scatters
wb = node("BSDF_GLASS", sock("Color", (1, 1, 1, 1)), sock("Roughness", 0.055), sock("IOR", 1.1),
          sock("Normal", None, node("BUMP", sock("Strength", 0.01), sock("Distance", 0.001)), "Normal"))
check(G.glass_response(mat(output(wb)))["scatter"] is False, "a still pool's bump: clear")
fr = node("BSDF_GLASS", sock("Color", (1, 1, 1, 1)), sock("Roughness", 0.0), sock("IOR", 1.45),
          sock("Normal", None, node("BUMP", sock("Strength", 0.06), sock("Distance", 0.1)), "Normal"))
check(G.glass_response(mat(output(fr)))["scatter"] is True, "frosted by its bump")
nm = node("BSDF_GLASS", sock("Color", (1, 1, 1, 1)), sock("IOR", 1.5),
          sock("Normal", None, node("NORMAL_MAP", sock("Strength", 1.0)), "Normal"))
check(G.glass_response(mat(output(nm)))["scatter"] is True, "frosted by a normal map")
# Fresnel: normal incidence ((n - 1) / (n + 1))^2, grazing 1, and a value worked by hand (n 1.1 at 86 deg: 0.51)
check(abs(G.fresnel_dielectric(1.0, 1.5) - 0.04) < 1e-9 and abs(G.fresnel_dielectric(1.0, 1.1) - (0.1 / 2.1) ** 2) < 1e-9,
      "Fresnel at normal incidence")
check(G.fresnel_dielectric(0.0, 1.5) > 0.999, "Fresnel at grazing")
check(abs(G.fresnel_dielectric(0.0698, 1.1) - 0.51) < 0.02, "Fresnel n 1.1 at 86 deg: %s" % G.fresnel_dielectric(0.0698, 1.1))
t, rr = G.transmit_reflect(w, 0.26)
check(abs(rr - G.fresnel_dielectric(0.26, 1.1)) < 1e-12 and abs(t + rr - 1) < 1e-12, "a clear glass: T = 1 - R")

# Principled transmission glass
pr = node("BSDF_PRINCIPLED", sock("Base Color", (0.9, 0.95, 1, 1)), sock("Metallic", 0.0), sock("IOR", 1.45),
          sock("Transmission Weight", 1.0))
p = G.glass_response(mat(output(pr)))
check(p is not None and p["model"] == "fresnel" and p["ior"] == 1.45, "Principled glass: %s" % p)

# refused: an opaque Principled, a diffuse mix, a textured factor, no transmission at all, no node tree
check(G.glass_response(mat(output(node("BSDF_PRINCIPLED", sock("Base Color", (1, 1, 1, 1)), sock("Metallic", 0.0),
                                                                sock("IOR", 1.5), sock("Transmission Weight", 0.0))))) is None,
      "opaque Principled: none")
dif = node("BSDF_DIFFUSE", sock("Color", (0.5, 0.5, 0.5, 1)))
check(G.glass_response(mat(output(node("MIX_SHADER", sock("Fac", 0.5), sock("Shader", None, dif),
                                         sock("Shader", None, g2))))) is None, "a diffuse coat: none")
check(G.glass_response(mat(output(node("MIX_SHADER", sock("Fac", None, node("TEX_NOISE"), "Fac"),
                                         sock("Shader", None, transp), sock("Shader", None, g2))))) is None, "a textured factor: none")
check(G.glass_response(mat(output(node("MIX_SHADER", sock("Fac", 0.3), sock("Shader", None, g1),
                                         sock("Shader", None, g2))))) is None, "nothing transmitted: none")
check(G.glass_response(NS(use_nodes=True, node_tree=None)) is None and G.glass_response(None) is None, "no tree: none")
# a constant mix of a cut-out leaf (Transparent + Glossy) is still read: t and r lerped
cm = G.glass_response(mat(output(node("MIX_SHADER", sock("Fac", 0.25), sock("Shader", None, transp), sock("Shader", None, g2)))))
check(cm["factor"] == {"kind": "constant", "value": 0.25} and G.transmit_reflect(cm, 0.7)[1] == 0.25 * 0.8,
      "a constant mix: %s" % cm)

print("WEBSHIP_GLASS_RESPONSE_TEST", "FAIL (%d)" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
