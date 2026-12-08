"""Scene type (AutoPrep, M7): interior / exterior / large_site / product, from measurable signals, with a confidence
and the reasons. Plain Python.

Signals come from the pre-import check (check.py: extents, camera spread, vegetation, lights, backdrops) and, once
imported, from survey.camera_ceilings (share of cameras with geometry above them, a line trace up from each one),
which is the strongest interior signal. Below MIN_CONFIDENCE, or for a "mixed" ceiling share (a house with a
garden), the user is asked; their choice is saved in intake.json "profile" and wins from then on.
"""

from __future__ import annotations

MIN_CONFIDENCE = 0.6


def classify(facts: dict, ceiling_ratio: float | None = None) -> dict:
    score = {"interior": 0.0, "exterior": 0.0, "large_site": 0.0, "product": 0.0}
    reasons: dict[str, list[str]] = {k: [] for k in score}

    def add(kind, pts, why):
        score[kind] += pts
        reasons[kind].append(why)

    r90 = facts.get("radius_m", {}).get("p90", 0.0)
    r100 = facts.get("radius_m", {}).get("p100", 0.0)
    span = max(facts.get("camera_span_m") or [0.0])
    veg = facts.get("veg_instances", 0)
    lights = facts.get("lights") or {}
    local_lights = sum(n for k, n in lights.items() if "Directional" not in k and "Sky" not in k)
    backdrops = facts.get("backdrops") or []

    if ceiling_ratio is not None:
        if ceiling_ratio >= 0.6:
            add("interior", 4, f"{ceiling_ratio:.0%} of the cameras have a ceiling above them")
        elif ceiling_ratio <= 0.3:
            for k, pts in (("exterior", 2.5), ("large_site", 1.5), ("product", 1.0)):
                add(k, pts, f"{ceiling_ratio:.0%} of the cameras have something above them (open sky)")
    if r90 and r90 <= 40:
        add("interior", 2, f"90% of the objects are within {r90} m of the cameras")
    if r90 > 60:
        add("exterior", 2, f"objects spread far: 90% within {r90} m of the cameras")
    if veg >= 500:
        add("exterior", 2, f"{veg:,} vegetation instances")
        add("large_site", 1, f"{veg:,} vegetation instances")
    elif veg < 100:
        add("interior", 0.5, "little or no instanced vegetation")
    if backdrops:
        add("exterior", 1, f"background meshes over 500 m ({', '.join(backdrops[:3])})")
    if local_lights >= 3:
        add("interior", 1.5, f"{local_lights} exported lamps (point/spot/area lights)")
    if span >= 200:
        add("large_site", 4, f"the cameras are spread over {span} m")
    elif span >= 100:
        add("large_site", 1.5, f"the cameras are spread over {span} m")
    if r90 >= 400:
        add("large_site", 1.5, f"90% of the objects within {r90} m")
    n_meshes = facts.get("meshes", 0)
    if r100 and r100 <= 15 and span <= 15:
        if n_meshes <= 150:
            add("product", 4, f"everything within {r100} m and only {n_meshes} meshes (a single object or small group)")
        else:
            # SUITE_1 (SketchUp flat, 2026-11-12): all within 7.2 m but 1,508 meshes = a furnished room, not an object
            add("interior", 2, f"room-sized ({r100} m) with {n_meshes} meshes (furnished space)")

    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    best, best_score = ranked[0]
    positive = sum(max(0.0, s) for s in score.values()) or 1.0
    confidence = max(0.0, best_score) / positive
    mixed = ceiling_ratio is not None and 0.3 < ceiling_ratio < 0.6
    out = {"profile": best if best_score > 0 else "exterior", "confidence": round(confidence, 2),
           "scores": {k: round(v, 1) for k, v in ranked},
           "reasons": reasons[best] or ["no strong signal: default"],
           "ceiling_ratio": ceiling_ratio,
           "ask": confidence < MIN_CONFIDENCE or mixed or best_score <= 0}
    if mixed:
        out["reasons"] = out["reasons"] + [f"mixed: {ceiling_ratio:.0%} of the cameras are under a roof"]
    return out
