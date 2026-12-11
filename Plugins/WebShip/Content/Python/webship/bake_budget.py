"""Lightmap density and the texel budget (bake audit v2, step 5b): how big each lightmap should be, and what to give up
when the whole level is over its texel budget. bake_rules.py imports this module last, like bake_rules_scene, and its
rules / labels register into bake_rules.RULES / CATEGORY_LABEL then. Plain Python: the rules read only the Ctx.

Density = texels per metre of a component's lightmap: res / sqrt(surface_m2 x scale_area), the measure lighting's
quest bake has always sized by (res = lightmap_density x sqrt(area), a power of two). What changes is WHO decides: one
number for everything (10 texels/m) became a band per class, from the scene profile's "bake" density_texels_per_m:
  structure  >= 2 m (walls, floors, counters): where a coarse lightmap shows (shadow lines, contact darkening)
  prop       under 2 m (tables, benches, shelves)
  mid / far  backdrops by zone: barely looked at, so the bands are a few texels per metre
  foliage / small / detailed: no band, they leave the bake (bake_rules' volumetric categories)
Evidence (Serre_GRP01, 2026-12-11, Tests/fixtures/bake_facts_serre.json): after the quest sizing every structure sits
near 10 texels/m (5-14, from lightmap_density 10; before it, Datasmith had 1024 x 1024 on 10 cm soda cans), and the
whole level is 2.9 M texels against the interior web budget of 24 M. So the interior structure band [16, 40] is
deliberately ABOVE what the quest sizing gave: a 10 m2 floor at 32 (10 texels/m) is "under" and gets 64; 10 texels/m
is coarse for a room seen from a metre away, and the budget has room for it (the plan below prices it). The bands
stay as the profiles have them: the Serre numbers say the quest sizing was cheap, not that the bands are wrong.

  density(cf), class_band(cf, cfg), target_res(cf, cfg)   the per-component decision (lighting._lightmap_density
                                                          applies target_res during setup: one place decides)
  rule_density        under the band -> warn raise_res; over it -> info lower_res; inside it -> nothing
  plan_texel_budget   predicted total after the density rows vs texel_budget_m[target]; over budget, the levers
                      (far -> mid -> prop -> structure, never foliage) lower a class's band one power of two at a time,
                      each step recorded with its "because", as planner.py does for the prep levers
  rule_texel_budget   one world row per target with the plan; bake_rules.rule_texel_total keeps reporting the
                      current total (this rule does not repeat it)

Rows here, like bake_rules_scene's, carry no index: resizing a lightmap keeps the component IN the bake, so
rule_texel_total's "kept out" accounting and audit()'s "components to keep out" must not count them. They carry their
component (run_actions dedupes by it in Unreal) and their current texels (the report's column).
"""

from __future__ import annotations

import math

from webship import bake_rules

# lighting.DEFAULTS' quest sizing (lighting.py imports unreal: Tests/test_bake_budget.py holds these equal to it)
LIGHTMAP_DENSITY, LIGHTMAP_MIN, LIGHTMAP_MAX = 10.0, 32, 1024
BAND_CLASSES = ("structure", "prop", "mid", "far")
LEVER_ORDER = ("far", "mid", "prop", "structure")     # least looked-at first; foliage never (no lightmaps there)
TARGETS = ("web", "apk")
MAX_HALVINGS = 8                                     # per class: a backstop, "no texel saved" stops a lever first

CATEGORY_LABEL = {"density": "Lightmap density"}
ACTION_LABEL: dict = {}                              # raise_res / lower_res: bake_rules' own labels and act_set_res


# --------------------------------------------------------------------------------------------- the decision

def _limits(cfg: dict) -> tuple:
    """[lightmap_min, lightmap_max]: lighting passes its own (an owner's intake "lighting" values); an audit has the
    bake settings only, whose min_lightmap_resolution is the same 32."""
    lo = int(cfg.get("lightmap_min") or cfg.get("min_lightmap_resolution") or LIGHTMAP_MIN)
    return lo, int(cfg.get("lightmap_max") or LIGHTMAP_MAX)


def _pow2s(cfg: dict) -> list:
    lo, hi = _limits(cfg)
    out, p = [], 1
    while p <= hi:
        if p >= lo:
            out.append(p)
        p *= 2
    return out or [lo]


def _pow2(x: float) -> int:
    """= lighting._pow2 (nearest power of two): the legacy formula must round the same way."""
    return 2 ** max(0, round(math.log2(max(x, 1.0))))


def _side(cf: dict) -> float | None:
    """sqrt of the component's surface in m2 (mesh surface x scale_area), None when unknown or 0."""
    s = cf["mf"].surface_m2
    a = (s or 0.0) * (cf.get("scale_area") if cf.get("scale_area") is not None else 1.0)
    return math.sqrt(a) if a > 0 else None


def density(cf: dict, res: int | None = None) -> float | None:
    """Texels per metre of a component's lightmap at `res` (default: its current resolution)."""
    side = _side(cf)
    return None if side is None else (cf["res"] if res is None else res) / side


def class_band(cf: dict, cfg: dict) -> tuple | None:
    """(low, high) texels/m for cf["class"] from the profile, None for foliage / small / detailed / no class / a
    profile without that band."""
    if cf.get("class") not in BAND_CLASSES:
        return None
    b = (cfg.get("density_texels_per_m") or {}).get(cf["class"])
    return (float(b[0]), float(b[1])) if b else None


def band_res(res: int, side: float, band: tuple, cfg: dict) -> int:
    """The lightmap resolution a band asks of a component of this size now at `res`. Inside the band: res, never
    moved. Under it: the smallest power of two in [min, max] reaching the low end (max if none does). Over it: the
    largest power of two whose density stays under the high end, but never under the low end (an interior band is
    2.5x wide, so one power of two always fits; a narrower one keeps the low end) and never under lightmap_min."""
    lo, hi = band
    d = res / side
    pows = _pow2s(cfg)
    reach = next((p for p in pows if p / side >= lo), pows[-1])
    if d < lo:
        return reach
    if d > hi:
        fit = max((p for p in pows if p / side <= hi), default=pows[0])
        return max(fit, reach) if fit / side < lo else fit
    return res


def legacy_res(cf: dict, cfg: dict) -> int:
    """lighting's quest sizing before the bands: lightmap_density x sqrt(area), nearest power of two, clamped."""
    lo, hi = _limits(cfg)
    s = cf["mf"].surface_m2 or 0.0
    area = s * (cf.get("scale_area") if cf.get("scale_area") is not None else 1.0)
    return min(hi, max(lo, _pow2(math.sqrt(max(area, 0.0)) * float(cfg.get("lightmap_density", LIGHTMAP_DENSITY)))))


def target_res(cf: dict, cfg: dict) -> int:
    """THE sizing of one plain lightmapped component: its class band when the settings have one (and the surface is
    known), else the legacy lightmap_density formula. lighting._lightmap_density drops the bands from cfg when the
    project has no scene profile, so such a project sizes exactly as before."""
    band, side = class_band(cf, cfg), _side(cf)
    if band and side:
        return band_res(int(cf["res"]), side, band, cfg)
    return legacy_res(cf, cfg)


# ------------------------------------------------------------------------------------------------ facts used

_OUT_ACTIONS = ("movable", "volumetric")


def _out_of_bake(ctx) -> set:
    """Indices other rules take out of the bake (Movable / volumetric lightmap): they get no lightmap to size and
    count for no texels. Every registered rule but this module's and rule_texel_total (which would recurse here)."""
    own = (rule_density, rule_texel_budget, bake_rules.rule_texel_total)
    return {r["index"] for rule in bake_rules.RULES if rule not in own for r in rule(ctx)
            if r["action"] in _OUT_ACTIONS and r["index"] is not None}


def _eligible(cf: dict) -> bool:
    """Plain Static lightmapped components (not instanced, so not prep's instancers; not volumetric)."""
    return bake_rules._baked_single(cf) and cf["mobility"] == "static"


def _sized(ctx, out: set | None = None) -> list:
    """(index, cf, band, side) of every component the density rule sizes. None when the project's lightmaps are sized
    by the Lightmap Density view (density_sizing "view", set by lightmap_density.run): the class bands would undo it
    (SUITE_1 copy 2026-12-12: an audit after the equalisation proposed 240 resizes back to the bands), so the rule
    stays quiet and the texel budget counts every component at its resolution."""
    if ctx.cfg.get("density_sizing") == "view":
        return []
    out = _out_of_bake(ctx) if out is None else out
    res = []
    for i, cf in enumerate(ctx.components):
        if i in out or not _eligible(cf):
            continue
        band, side = class_band(cf, ctx.cfg), _side(cf)
        if band and side:
            res.append((i, cf, band, side))
    return res


def _fmt_band(b) -> str:
    return f"{b[0]:g}-{b[1]:g}"


def _row(cf, i, rule, severity, reason, action, metrics) -> dict:
    r = bake_rules.row(cf, None, rule, "density", severity, "both", reason, action, metrics)
    r["slot"] = i                                    # its ctx.components index, without claiming it out of the bake
    return r


def _density_row(i, cf, band, side, target, cls_band=None) -> dict | None:
    """A raise_res / lower_res row moving cf to `target`, None when it stays. cls_band: the band it was sized
    against (the plan's lowered one), for the reason."""
    res = int(cf["res"])
    if target == res:
        return None
    b = cls_band or band
    up = target > res
    reason = (f"{res / side:.0f} texels/m at {res}, {cf['class']} band {_fmt_band(b)}: {target}"
              + ("" if cls_band is None else f" (budget: band lowered from {_fmt_band(band)})"))
    return _row(cf, i, "density", "warn" if up else "info", reason, "raise_res" if up else "lower_res",
                {"class": cf["class"], "density": round(res / side, 2), "band": list(b),
                 "target_res": int(target), "target_density": round(target / side, 2),
                 "surface_m2": round(side * side, 3)})


# --------------------------------------------------------------------------------------------------- rules

def rule_density(ctx) -> list:
    """Each plain Static lightmapped component against its class band (see the module doc). Under it: warn,
    raise_res (a coarse lightmap shows as smeared shadow lines); over it: info, lower_res (texels nobody sees, and
    the budget pays for them). Components with no recorded surface are skipped (nothing to measure)."""
    out = []
    for i, cf, band, side in _sized(ctx):
        r = _density_row(i, cf, band, side, band_res(int(cf["res"]), side, band, ctx.cfg))
        if r:
            out.append(r)
    return out


def _fm(v: float) -> str:
    return f"{v / 1e6:.2f} M"              # 2 decimals: a prop step can save 0.02 M on a 8 M total


def plan_texel_budget(ctx, target: str) -> dict:
    """Predicted lightmap texels after the density rows, against texel_budget_m[target] (millions); over it, lower
    one class's band a power of two at a time (LEVER_ORDER), each lever until within budget or until a step saves
    nothing (every component of the class at lightmap_min, or none outside its lowered band). Like planner.plan:
    predicted, never applied here; every step says why and "because". rows: the resulting raise_res / lower_res rows
    (the density rule's, with the levered classes' rows replaced)."""
    out = _out_of_bake(ctx)
    sized = _sized(ctx, out)
    sized_idx = {i for i, *_ in sized}
    fixed = sum(bake_rules.texels(cf) for i, cf in enumerate(ctx.components)
                if bake_rules._lightmapped(cf) and i not in out and i not in sized_idx)
    current = fixed + sum(bake_rules.texels(cf) for _i, cf, _b, _s in sized)
    halved = dict.fromkeys(BAND_CLASSES, 0)

    def band_of(cls, band):
        k = 2 ** halved[cls]
        return (band[0] / k, band[1] / k)

    def final():
        return {i: band_res(int(cf["res"]), side, band_of(cf["class"], band), ctx.cfg) for i, cf, band, side in sized}

    def total(res_by):
        return fixed + sum(int(cf["instances"] or 1) * res_by[i] ** 2 for i, cf, _b, _s in sized)

    res_by = final()
    before = total(res_by)
    budget = (ctx.cfg.get("texel_budget_m") or {}).get(target)
    steps, now = [], before
    if budget is not None:
        for cls in LEVER_ORDER:
            band0 = (ctx.cfg.get("density_texels_per_m") or {}).get(cls)
            if not band0 or not any(cf["class"] == cls for _i, cf, _b, _s in sized):
                continue
            while now / 1e6 > budget and halved[cls] < MAX_HALVINGS:
                frm = band_of(cls, band0)
                halved[cls] += 1
                trial = final()
                t = total(trial)
                if t >= now:                         # at the class minimum: nothing left to save here
                    halved[cls] -= 1
                    break
                steps.append({"lever": f"density_texels_per_m.{cls}", "from": list(frm),
                              "to": list(band_of(cls, band0)),
                              "why": f"{cls} lightmaps one power of two coarser",
                              "because": f"{target} texels {_fm(now)} > {budget:g} M, now {_fm(t)}",
                              "after_m": round(t / 1e6, 3)})
                res_by, now = trial, t
            if now / 1e6 <= budget:
                break
    rows = []
    for i, cf, band, side in sized:
        r = _density_row(i, cf, band, side, res_by[i], band_of(cf["class"], band) if halved[cf["class"]] else None)
        if r:
            rows.append(r)
    return {"target": target, "current_m": round(current / 1e6, 3), "before_m": round(before / 1e6, 3),
            "after_m": round(now / 1e6, 3), "budget_m": budget,
            "within": budget is None or now / 1e6 <= budget, "steps": steps, "rows": rows,
            "final_res": res_by,
            "bands": {c: list(band_of(c, (ctx.cfg.get("density_texels_per_m") or {})[c]))
                      for c in BAND_CLASSES if (ctx.cfg.get("density_texels_per_m") or {}).get(c)}}


def _plan_metrics(p: dict) -> dict:
    """The plan, JSON-safe: rows as {label, class, res, target_res, action} (no Unreal references)."""
    m = {k: v for k, v in p.items() if k not in ("rows", "final_res")}
    m["rows"] = [{"label": r["label"], "class": r["metrics"]["class"], "res": r["metrics"]["res"],
                  "target_res": r["metrics"]["target_res"], "action": r["action"]} for r in p["rows"]]
    return m


def rule_texel_budget(ctx) -> list:
    """One world row per target in texel_budget_m: info when the density rows keep the level within its budget,
    warn when the levers had to lower bands (the steps are in the reason) or could not get under it. Never "fail":
    an over-budget bake still works, it is only heavier. Today's total is rule_texel_total's row (texel-total)."""
    budgets = ctx.cfg.get("texel_budget_m") or {}
    out = []
    for target in [t for t in TARGETS if t in budgets] + sorted(t for t in budgets if t not in TARGETS):
        p = plan_texel_budget(ctx, target)
        if not p["steps"] and p["within"]:
            sev = "info"
            reason = (f"{target}: {p['before_m']:.1f} M texels after the density rows, within the {p['budget_m']:g} M "
                      f"budget (today's total: texel-total)")
        else:
            sev = "warn"
            levers = ", ".join(f"{s['lever'].rsplit('.', 1)[-1]} {_fmt_band(s['from'])} -> {_fmt_band(s['to'])}"
                               for s in p["steps"]) or "no lever left"
            reason = (f"{target}: {p['before_m']:.1f} M texels after the density rows > {p['budget_m']:g} M budget; "
                      f"{levers}: {p['after_m']:.1f} M" + ("" if p["within"] else " (still over: fewer lightmapped "
                                                                                   "objects, or a larger budget)"))
        r = bake_rules.row(None, None, "texel-budget", "texels", sev, target, reason, None, {"plan": _plan_metrics(p)})
        r["metrics"].pop("instances"), r["metrics"].pop("res")
        out.append(r)
    return out


RULES = [rule_density, rule_texel_budget]


def register() -> None:
    """Add the rules (before rule_texel_total, so the report's total stays last in its group) and the labels."""
    for rule in RULES:
        if rule not in bake_rules.RULES:
            at = bake_rules.RULES.index(bake_rules.rule_texel_total) if bake_rules.rule_texel_total in bake_rules.RULES \
                else len(bake_rules.RULES)
            bake_rules.RULES.insert(at, rule)
    for k, v in CATEGORY_LABEL.items():
        bake_rules.CATEGORY_LABEL.setdefault(k, v)
    for k, v in ACTION_LABEL.items():
        bake_rules.ACTION_LABEL.setdefault(k, v)


register()
