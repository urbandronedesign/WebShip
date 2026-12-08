"""Strategy planner (AutoPrep, M7). Plain Python, no Unreal.

plan(model, profile) picks the prep settings: it starts from the profile's settings and, while a target is over its
budget, takes the first lever (profile order = least visible first) whose next step improves the worst over-budget
ratio, on the estimates (estimate.predict: milliseconds per try). Mesh builds then happen once, when prep applies
the plan. Each step keeps its reason ("Quest triangles 1.53 M > 1 M: vegetation cull on Quest 80 -> 60 m").
Still over budget with every lever at its limit: the plan says so and lists what to simplify in the source.
"""

from __future__ import annotations

from webship import estimate, profiles

METRIC_LABEL = {"triangles": "triangles", "draw_calls": "draw calls", "texture_mpix": "texture Mpix"}


TOLERANCE = 0.05   # estimates are +-; 2% over a texture budget isn't worth halving every texture (Desert, Quest 255.6/250)


def _excess(ratios: dict) -> float:
    """Sum of over-budget ratios beyond the tolerance (0 when everything fits)."""
    return sum(max(0.0, r - 1.0 - TOLERANCE) for per_target in ratios.values() for r in per_target.values())


def _worst(ratios: dict) -> tuple[str, str, float]:
    return max(((t, k, r) for t, per in ratios.items() for k, r in per.items()), key=lambda x: x[2])


def _fmt(v) -> str:
    if isinstance(v, (int, float)) and v >= 10_000:
        return f"{v / 1e6:.2f} M" if v >= 1e6 else f"{v / 1e3:.0f} k"
    return f"{v:g}" if isinstance(v, float) else str(v)


def summary(result: dict) -> dict:
    return {t: {k: result[t][k] for k in ("triangles", "draw_calls", "texture_mpix")} for t in estimate.TARGETS}


def plan(model: dict, profile: dict | str, overrides: dict | None = None, max_steps: int = 30) -> dict:
    profile = profiles.load(profile) if isinstance(profile, str) else profile
    budgets = profile["budgets"]
    cfg = {**(model.get("settings") or {}), **profiles.settings_for(profile, overrides)}
    pinned = set(overrides or {})          # the user's own values: never moved by the planner
    current = estimate.predict(model, cfg)
    initial = summary(current)
    ratios = estimate.grade(current, budgets)
    steps = []
    for _ in range(max_steps):
        if _excess(ratios) <= 0:
            break
        over_targets = {t for t, per in ratios.items() if any(r > 1 + TOLERANCE for r in per.values())}
        # candidate next steps, cheapest look first: visual cost = lever rank in the profile + steps already taken on
        # it, so levers take turns (80 -> 70 m vegetation, then Quest LOD1 from 5k triangles, then 70 -> 60 m...)
        # instead of one lever going to its limit before the next is tried
        candidates = []
        for rank, lever in enumerate(profile.get("levers", [])):
            key = lever["key"]
            if key in pinned or not over_targets & set(lever["targets"]):
                continue
            values = lever["steps"]            # in order of visual cost; the next one is one step further
            cur = cfg.get(key, values[0])
            if cur in values:
                done = values.index(cur)
            else:   # a value between steps (e.g. a user default): the first step beyond it in the lever's direction
                down = values[-1] < values[0]
                done = sum(1 for v in values if (v >= cur if down else v <= cur)) - 1
            if done + 1 >= len(values):
                continue
            nxt = values[done + 1]
            candidates.append((rank + done, rank, lever, cur, nxt))
        taken = False
        for _cost, _rank, lever, cur, nxt in sorted(candidates, key=lambda c: (c[0], c[1])):
            key = lever["key"]
            trial_cfg = {**cfg, key: nxt}
            trial = estimate.predict(model, trial_cfg)
            trial_ratios = estimate.grade(trial, budgets)
            if _excess(trial_ratios) < _excess(ratios) - 1e-6:
                # the over-budget metric this step improved most
                t, k = max(((t, k) for t in ratios for k in ratios[t] if ratios[t][k] > 1 + TOLERANCE),
                           key=lambda tk: ratios[tk[0]][tk[1]] - trial_ratios[tk[0]][tk[1]])
                steps.append({"lever": key, "from": cur, "to": nxt, "why": lever.get("why", ""),
                              "because": f"{t} {METRIC_LABEL[k]} {_fmt(current[t][k])} > {_fmt(budgets[t][k])}, "
                                         f"now {_fmt(trial[t][k])}",
                              "after": summary(trial)})
                cfg, current, ratios = trial_cfg, trial, trial_ratios
                taken = True
                break
        if not taken:
            break
    within = _excess(ratios) <= 0
    advice = []
    if not within:
        for t, per in ratios.items():
            for k, r in per.items():
                if r > 1 + TOLERANCE:
                    top = ", ".join(f"{n} {_fmt(v)}" for n, v in current[t].get("top", [])[:4]) if k == "triangles" else ""
                    advice.append(f"{t} {METRIC_LABEL[k]} still {_fmt(current[t][k])} > {_fmt(budgets[t][k])} with every "
                                  f"lever at its limit" + (f"; most triangles: {top} (simplify these in the source "
                                                            "or move the cameras)" if top else ""))
    return {"profile": profile["name"], "settings": cfg, "steps": steps, "initial": initial,
            "predicted": summary(current), "top": {t: current[t].get("top", []) for t in estimate.TARGETS},
            "budgets": budgets, "within_budget": within, "advice": advice}


def to_markdown(p: dict, classification: dict | None = None) -> str:
    lines = [f"# Preparation plan ({p['profile']})", ""]
    if classification:
        lines += [f"Scene type **{classification['profile']}** (confidence {classification['confidence']:.0%}): "
                  + "; ".join(classification["reasons"]), ""]
    lines += ["| Target | Metric | Budget | Before plan | Predicted |", "| --- | --- | --- | --- | --- |"]
    for t in estimate.TARGETS:
        for k in ("triangles", "draw_calls", "texture_mpix"):
            b, a, pr = p["budgets"][t][k], p["initial"][t][k], p["predicted"][t][k]
            lines.append(f"| {t} | {METRIC_LABEL[k]} | {_fmt(b)} | {_fmt(a)} | {_fmt(pr)}{'' if pr <= b else ' (over)'} |")
    lines += ["", "Before plan = the profile's starting settings applied (estimate, 360 degrees around the start point).",
              "", "## Levers taken", ""]
    lines += [f"{i}. **{s['lever']} {_fmt(s['from'])} -> {_fmt(s['to'])}**: {s['why']} (because {s['because']})"
              for i, s in enumerate(p["steps"], 1)] or ["- none needed: the profile's settings fit the budgets"]
    if p["advice"]:
        lines += ["", "## Still over budget", ""] + [f"- {a}" for a in p["advice"]]
    keys = sorted(k for k in p["settings"] if not isinstance(p["settings"][k], (list, dict)))
    lines += ["", "## Settings for the optimize step", "", "`" + ", ".join(f"{k}={p['settings'][k]}" for k in keys) + "`"]
    return "\n".join(lines) + "\n"
