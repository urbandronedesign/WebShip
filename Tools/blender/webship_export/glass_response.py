"""How a Blender glass material splits light between what it lets through and what it mirrors, as a function of the
view angle: the viewer draws Cycles' glass with it (Docs/PLAN_BLENDER_BAKE.md "W + G"). Pure (duck-typed nodes: `type`,
`inputs` by name with `default_value` / `is_linked` / `links`, `blend_type` ...), so it is tested without Blender.

The export's glass marker (extras.webship_glass) speaks UE's realtime glass: a constant opacity lerped to 1 by
Fresnel^5, the light weighed by that alpha. Cycles' glass is something else, and on the Pavilion garden the difference
was the measured gap: the glazing's "fake glass" (Mix(Facing, Add(Transparent 0.97, Glossy 0.011), Glossy 0.8)) lets
97 % through head-on and mirrors 0.8 x (1 - N.V) of the sky at an angle, the pool's Glass BSDF (IOR 1.1) is a single
interface with the exact Fresnel. A response is

    {"model": "fresnel", "ior": n, "tint": [r, g, b], "roughness": r, "scatter": b}
                                                         Glass / Refraction BSDF, Principled transmission (scatter: frosted
                                                         by a bump / normal map, see scatters())
    {"model": "mix", "factor": F, "t": [t0, t1], "r": [r0, r1], "tint": [r, g, b]}

for the mix: T(ndv) = t0 (1 - f) + t1 f and R(ndv) = r0 (1 - f) + r1 f, f the Mix Shader's factor:
F = {"kind": "constant", "value": x} | {"kind": "facing", "blend": b} | {"kind": "fresnel", "blend": b} (Layer Weight's two
outputs) | {"kind": "ior", "ior": n} (a Fresnel node). Closures: Transparent (t = its colour), Glossy / Anisotropic /
Metallic (r = its colour), Glass / Refraction (t = 1 - R, r = R: only as a whole material, not inside a mix), Add (sums),
Mix (one level, the factor above). Anything else (a diffuse closure, a textured colour, a nested factor): None, and the
viewer keeps the marker's look. Colours are reduced to their Rec.709 luminance; `tint` is the transmitted colour."""

LUMA = (0.2126, 0.7152, 0.0722)
GLOSSY = {"BSDF_GLOSSY", "BSDF_ANISOTROPIC", "BSDF_METALLIC"}
GLASS = {"BSDF_GLASS", "BSDF_REFRACTION"}


def _lum(c):
    return sum(float(c[i]) * LUMA[i] for i in range(3))


def _src(sock):
    """(node, output socket name) feeding an input, through reroutes; None when unlinked."""
    hops = 0
    while sock is not None and getattr(sock, "is_linked", False) and hops < 16:
        l = sock.links[0]
        n = l.from_node
        if n.type == "REROUTE":
            sock = n.inputs[0]
            hops += 1
            continue
        return n, l.from_socket.name
    return None


def _const(node, name):
    """An unlinked input's value (a colour as a 3-tuple), or None when linked / missing."""
    s = node.inputs.get(name) if hasattr(node.inputs, "get") else None
    if s is None or getattr(s, "is_linked", False):
        return None
    v = s.default_value
    try:
        return tuple(float(x) for x in list(v)[:3])
    except TypeError:
        return float(v)


def _factor(sock):
    """The Mix Shader factor as a factor dict, or None when it is something this module does not read."""
    if not getattr(sock, "is_linked", False):
        return {"kind": "constant", "value": max(0.0, min(1.0, float(sock.default_value)))}
    got = _src(sock)
    if got is None:
        return None
    n, out = got
    nrm = n.inputs.get("Normal") if hasattr(n.inputs, "get") else None
    if n.type == "LAYER_WEIGHT" and _const(n, "Blend") is not None and not getattr(nrm, "is_linked", False):
        if out == "Facing":
            return {"kind": "facing", "blend": round(_const(n, "Blend"), 4)}
        if out == "Fresnel":
            return {"kind": "fresnel", "blend": round(_const(n, "Blend"), 4)}
    if n.type == "FRESNEL" and _const(n, "IOR") is not None:
        return {"kind": "ior", "ior": _const(n, "IOR")}
    return None


def _leaf(node):
    """(t, r, tint) of one closure, or None."""
    t = node.type
    if t == "BSDF_TRANSPARENT":
        c = _const(node, "Color")
        return None if c is None else (_lum(c), 0.0, c)
    if t in GLOSSY:
        c = _const(node, "Color") if t != "BSDF_METALLIC" else _const(node, "Base Color")
        return None if c is None else (0.0, _lum(c), None)
    return None


def _sum(node, depth=0):
    """(t, r, tint) of a closure made of Transparent / Glossy leaves and Add Shaders, or None."""
    if depth > 8:
        return None
    if node.type == "ADD_SHADER":
        parts = []
        for i in (0, 1):
            g = _src(node.inputs[i])
            if g is None:
                continue
            p = _sum(g[0], depth + 1)
            if p is None:
                return None
            parts.append(p)
        tint = next((p[2] for p in parts if p[2] is not None), None)
        return (sum(p[0] for p in parts), sum(p[1] for p in parts), tint)
    return _leaf(node)


SCATTER_BUMP = 1e-3            # a Bump's strength x distance from here on frosts a glass (the Classroom's frostedGlass:
                               # 0.06 x 0.1 over an image; the Pavilion pool's 0.01 x 0.001 is a still surface)
SCATTER_NORMAL_MAP = 0.2       # a Normal Map's strength from here on does the same


def scatters(node):
    """True when a glass closure's Normal is driven hard enough by a bump / normal map to scatter what it lets through
    (frosted glass): a blend cannot blur the view behind, so the viewer keeps the UE look for it."""
    s = node.inputs.get("Normal") if hasattr(node.inputs, "get") else None
    got = _src(s) if s is not None else None
    if got is None:
        return False
    n = got[0]
    if n.type == "BUMP":
        st, di = _const(n, "Strength"), _const(n, "Distance")
        return st is None or di is None or st * di >= SCATTER_BUMP
    if n.type == "NORMAL_MAP":
        st = _const(n, "Strength")
        return st is None or st >= SCATTER_NORMAL_MAP
    return True                    # something else bends the normal: assume it scatters


def response_of_nodes(out_node):
    """The response of the closure tree feeding a Material Output node (see the module docstring), or None."""
    got = _src(out_node.inputs["Surface"]) if out_node is not None else None
    if got is None:
        return None
    n = got[0]
    if n.type in GLASS:
        ior, col, rough = _const(n, "IOR"), _const(n, "Color"), _const(n, "Roughness")
        if ior is None or col is None:
            return None
        return {"model": "fresnel", "ior": round(ior, 4), "tint": [round(x, 4) for x in col],
                "roughness": round(rough, 4) if isinstance(rough, float) else None, "scatter": scatters(n)}
    if n.type == "BSDF_PRINCIPLED":
        tw = _const(n, "Transmission Weight")
        if tw is None:
            tw = _const(n, "Transmission")
        ior, col, met, rough = _const(n, "IOR"), _const(n, "Base Color"), _const(n, "Metallic"), _const(n, "Roughness")
        if tw is None or tw < 0.99 or ior is None or col is None or (met or 0.0) > 0.0:
            return None
        return {"model": "fresnel", "ior": round(ior, 4), "tint": [round(x, 4) for x in col],
                "roughness": round(rough, 4) if isinstance(rough, float) else None, "scatter": scatters(n)}
    if n.type == "MIX_SHADER":
        f = _factor(n.inputs[0])
        sides = []
        for i in (1, 2):
            g = _src(n.inputs[i])
            sides.append((0.0, 0.0, None) if g is None else _sum(g[0]))
        if f is None or any(s is None for s in sides):
            return None
        if sides[0][0] == 0.0 and sides[1][0] == 0.0:
            return None                       # nothing transmitted: not glass
        tint = next((s[2] for s in sides if s[2] is not None), (1.0, 1.0, 1.0))
        return {"model": "mix", "factor": f, "t": [round(sides[0][0], 4), round(sides[1][0], 4)],
                "r": [round(sides[0][1], 4), round(sides[1][1], 4)], "tint": [round(x, 4) for x in tint]}
    if n.type == "ADD_SHADER":
        s = _sum(n)
        if s is None or s[0] == 0.0:
            return None
        return {"model": "mix", "factor": {"kind": "constant", "value": 0.0}, "t": [round(s[0], 4)] * 2,
                "r": [round(s[1], 4)] * 2, "tint": [round(x, 4) for x in (s[2] or (1.0, 1.0, 1.0))]}
    return None


def glass_response(mat):
    """A Blender material's response, or None (not glass, or not readable): the active Material Output's tree."""
    nt = getattr(mat, "node_tree", None) if mat is not None and getattr(mat, "use_nodes", True) else None
    if nt is None:
        return None
    outs = [n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"]
    out = next((n for n in outs if getattr(n, "is_active_output", False)), outs[0] if outs else None)
    try:
        return response_of_nodes(out)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return None


# ---- the viewer's twin (Tools/three/viewer/transparency.js responseTR), for the tests ----

def fresnel_dielectric(cos_i, eta):
    """Unpolarised Fresnel reflectance of a dielectric interface (Cycles' fresnel_dielectric_cos), entering from air."""
    c = abs(cos_i)
    g = eta * eta - 1.0 + c * c
    if g <= 0.0:
        return 1.0
    g = g ** 0.5
    a = (g - c) / (g + c)
    b = (c * (g + c) - 1.0) / (c * (g - c) + 1.0)
    return 0.5 * a * a * (1.0 + b * b)


def factor_value(f, ndv):
    """Blender's Layer Weight / Fresnel node at N.V = ndv."""
    k = f["kind"]
    if k == "constant":
        return f["value"]
    if k == "facing":
        b, x = f["blend"], abs(ndv)
        if b != 0.5:
            b = min(max(b, 0.0), 1.0 - 1e-5)
            b = 2.0 * b if b < 0.5 else 0.5 / (1.0 - b)
            x = x ** b
        return 1.0 - x
    if k == "fresnel":
        return fresnel_dielectric(ndv, 1.0 / max(1.0 - f["blend"], 1e-5))
    if k == "ior":
        return fresnel_dielectric(ndv, max(f["ior"], 1.00001))
    raise ValueError(k)


def transmit_reflect(resp, ndv):
    """(T, R) of a response at N.V = ndv."""
    if resp["model"] == "fresnel":
        r = fresnel_dielectric(ndv, resp["ior"])
        return (1.0 - r) * _lum(resp["tint"]), r
    f = factor_value(resp["factor"], ndv)
    t0, t1 = resp["t"]
    r0, r1 = resp["r"]
    return t0 * (1.0 - f) + t1 * f, r0 * (1.0 - f) + r1 * f
