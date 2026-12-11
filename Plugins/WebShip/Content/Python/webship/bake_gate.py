"""The measured bake gate: does the test bake's lightmap score stay inside the profile's test_bake thresholds?

Pure Python, stdlib only, no Unreal (the engine's python.exe runs it from tm-step.ps1, the tests too):

    python bake_gate.py <ProjectDir> [--audit path/to/lightmap_audit.json]
        ->  WEBSHIP_TESTBAKE_GATE PASS black 0.0021 <= 0.03, noise p90 0.0113 <= 0.08 ...   (exit 0)
            WEBSHIP_TESTBAKE_GATE FAIL <reasons>; report: <path>                              (exit 1)

Why it exists: the profiles have carried test_bake {quality, black_share_max, noise_max} since the measured loop
landed, and nothing read them: a Preview test bake with black or noisy lightmaps still let `-Step all` go on to the
30+ minute Production bake. Opt in with intake.json "lighting": {"bake_gate": "measured"}; tm-step.ps1 then runs
testbake + this gate before bake and stops on FAIL.

The two statistics, both over the lightmapped nodes lightmap_audit.mjs scored, WEIGHTED BY THE TEXELS EACH NODE
COVERS (its UVs' footprint), because a median per node counts a 10-texel soda can like a whole floor, BUT WITH EACH
NODE'S WEIGHT CAPPED at NODE_WEIGHT_CAP of the total (see there: one big structure with legitimately dark undersides
carried 43 % of Serre_GRP01's weight and failed a bake the owner judged good; capped, the weights are renormalised by
their own sum):
  - black_share: capped-covered-weighted mean of per-node blackShare = the share of all used lightmap texels that came out
    black (a missed-light / unlit-leak signal). A mean, not a percentile: it is the quantity "3 % of the scene's
    lightmap is black" means, and one fully black big mesh must move it.
  - noise_p90: capped-covered-weighted 90th percentile of per-node noise. A percentile, not a mean: Preview noise is
    patchy (a few nodes grainy, most clean) and a mean would hide exactly the nodes a viewer sees; p90 and not the
    max so one 4-texel prop cannot fail a scene. Nodes with no noise sample (noise null) are left out of this one.
Blockiness is deliberately NOT gated: on small-tile atlases 1.3 to 1.5 is the tile/gutter pattern, not DXT
(known, see lightmap_audit.mjs); the exporter's DXT readback is handled by compress_lightmaps_web, not by a gate.
Missing numbers FAIL with a plain reason: a gate that passes because the scorer wrote nothing would be no gate.
"""

from __future__ import annotations

import json
import os
import sys
import time

try:                                  # beside profiles.py as a script, or as webship.bake_gate
    from . import profiles
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from webship import profiles

TAG = "WEBSHIP_TESTBAKE_GATE"
# Per-node weight cap, as a share of the total covered texels. Serre_GRP01 (446 nodes): Group_1021 alone covers 728,702
# texels, 54 % black (a big structure, its undersides are legitimately dark) = 43 % of the weight; uncapped, black share
# 0.274 (Production) / 0.266 (Preview) failed a bake judged good by eye; capped at 0.02: 0.108 / 0.095. 45 nodes there
# are over 50 % black (water cylinders, elevator interiors, rock undersides): the table in the report lets a person tell.
NODE_WEIGHT_CAP = 0.02


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def _weighted_percentile(pairs: list[tuple[float, float]], q: float) -> float:
    """pairs = (value, weight). The smallest value whose cumulative weight reaches q of the total."""
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total:
            return v
    return pairs[-1][0]


def _capped(pairs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """(value, covered) -> (value, min(covered, NODE_WEIGHT_CAP * total covered)), so no node outweighs 2 % of the scene."""
    cap = NODE_WEIGHT_CAP * sum(c for _, c in pairs)
    return [(v, min(c, cap)) for v, c in pairs]


def evaluate(audit_json: dict, thresholds: dict) -> dict:
    """{"passed": bool, "reasons": [str], "metrics": {...}}. thresholds: profiles bake_settings()["test_bake"]."""
    reasons: list[str] = []
    metrics: dict = {"nodes": 0, "black_share": None, "noise_p90": None, "black_share_max": thresholds.get("black_share_max"),
                     "noise_max": thresholds.get("noise_max")}
    nodes = audit_json.get("nodes") if isinstance(audit_json, dict) else None
    if not isinstance(nodes, list) or not nodes:
        return {"passed": False, "reasons": ["the lightmap audit has no scored nodes (was the scene exported and scored?)"],
                "metrics": metrics}
    black = [(n["blackShare"], n["covered"]) for n in nodes
             if isinstance(n, dict) and _num(n.get("blackShare")) and _num(n.get("covered")) and n["covered"] > 0]
    noise = [(n["noise"], n["covered"]) for n in nodes
             if isinstance(n, dict) and _num(n.get("noise")) and _num(n.get("covered")) and n["covered"] > 0]
    metrics["nodes"] = len(black)
    metrics["black_nodes_over_half"] = sum(1 for b, _ in black if b > 0.5)
    metrics["top_black"] = [{"node": n["node"], "covered": n["covered"], "blackShare": n["blackShare"]} for n in
                            sorted((n for n in nodes if isinstance(n, dict) and _num(n.get("blackShare")) and _num(n.get("covered"))
                                    and n["covered"] > 0), key=lambda n: -n["covered"] * n["blackShare"])[:10]]
    black, noise = _capped(black) if black else black, _capped(noise) if noise else noise
    if not black:
        reasons.append("no node has a blackShare and covered-texel count in the audit: nothing to gate on")
    else:
        w = sum(c for _, c in black)
        metrics["black_share"] = round(sum(b * c for b, c in black) / w, 5)
    if not noise:
        reasons.append("no node has a noise measure in the audit: nothing to gate on")
    else:
        metrics["noise_p90"] = round(_weighted_percentile(noise, 0.9), 5)
    bmax, nmax = thresholds.get("black_share_max"), thresholds.get("noise_max")
    for name, limit in (("black_share_max", bmax), ("noise_max", nmax)):
        if not _num(limit):
            reasons.append(f"threshold {name} is missing from the profile's test_bake")
    if metrics["black_share"] is not None and _num(bmax) and metrics["black_share"] > bmax:
        reasons.append(f"black share {metrics['black_share']:.4g} of the lightmapped texels is above the limit {bmax:g}")
    if metrics["noise_p90"] is not None and _num(nmax) and metrics["noise_p90"] > nmax:
        reasons.append(f"noise (p90 over nodes) {metrics['noise_p90']:.4g} is above the limit {nmax:g}")
    return {"passed": not reasons, "reasons": reasons, "metrics": metrics}


def _read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def thresholds_for(project_dir: str) -> dict:
    """The profile's test_bake, then the owner's intake.json lighting.test_bake keys. Intake is read directly (intake.py
    imports unreal); overrides are passed to bake_settings so it does not try either."""
    try:
        intake = _read_json(os.path.join(project_dir, "WebShip", "intake.json"))
    except (OSError, ValueError):
        intake = {}
    overrides = {k: v for k, v in (intake.get("lighting") or {}).items() if k == "test_bake"}
    try:
        t = profiles.bake_settings(intake.get("profile"), overrides)["test_bake"]
    except ValueError:                 # an unknown profile name in intake.json: the fallback is the contract
        t = profiles.bake_settings(None, overrides)["test_bake"]
    return {**profiles.BAKE_FALLBACK["test_bake"], **(t or {})}


def run(project_dir: str, audit_path: str | None = None) -> tuple[dict, str]:
    """Evaluate the test bake's audit, write reports/testbake_gate.md, record intake.json steps.testbake_gate."""
    project_dir = os.path.normpath(project_dir)
    audit_path = audit_path or os.path.join(project_dir, "WebShip", "three", "testbake", "lightmap_audit.json")
    th = thresholds_for(project_dir)
    try:
        res = evaluate(_read_json(audit_path), th)
    except (OSError, ValueError) as e:
        res = {"passed": False, "reasons": [f"cannot read the lightmap audit {audit_path}: {e}"],
               "metrics": {"nodes": 0, "black_share": None, "noise_p90": None,
                               "black_share_max": th.get("black_share_max"), "noise_max": th.get("noise_max")}}
    m = res["metrics"]
    reports = os.path.join(project_dir, "WebShip", "reports")
    os.makedirs(reports, exist_ok=True)
    report = os.path.join(reports, "testbake_gate.md")
    lines = [f"# Measured bake gate: {'PASS' if res['passed'] else 'FAIL'}", "",
             f"{time.strftime('%Y-%m-%d %H:%M')}. Read from `{os.path.basename(audit_path)}` "
             f"({m.get('nodes', 0)} lightmapped nodes with a score), weighted by covered texels.", "",
             "| Metric | Measured | Limit |", "| --- | ---: | ---: |",
             f"| Black share (weighted mean) | {m.get('black_share')} | {th.get('black_share_max')} |",
             f"| Noise (weighted p90 over nodes) | {m.get('noise_p90')} | {th.get('noise_max')} |", "",
             f"Weights are capped at {NODE_WEIGHT_CAP:.0%} of the covered texels per node. {m.get('black_nodes_over_half', 0)} node(s) "
             "are over 50 % black; the biggest black areas (undersides and interiors are legitimately dark, a leak is not):", "",
             "| Node | Covered texels | Black share |", "| --- | ---: | ---: |"]
    lines += [f"| {t['node']} | {t['covered']} | {t['blackShare']} |" for t in m.get("top_black", [])]
    lines += [""]
    lines += [f"- {r}" for r in res["reasons"]] or ["Inside the limits: the Production bake can go on."]
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    path = os.path.join(project_dir, "WebShip", "intake.json")   # same shape as intake.save_intake (indent 2, final newline)
    try:
        intake = _read_json(path)
    except (OSError, ValueError):
        intake = {}
    intake.setdefault("steps", {})["testbake_gate"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "passed": res["passed"],
                                                       "metrics": m, "reasons": res["reasons"], "report": report}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(intake, f, indent=2)
        f.write("\n")
    return res, report


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    audit = argv[argv.index("--audit") + 1] if "--audit" in argv else None
    try:
        res, report = run(os.path.abspath(argv[0]), audit)
    except Exception as e:  # the tag line is what tm-step.ps1 and a person read
        print(f"{TAG} FAIL {e}")
        return 1
    m = res["metrics"]
    nums = f"black {m['black_share']} (limit {m.get('black_share_max')}), noise p90 {m['noise_p90']} (limit {m.get('noise_max')})"
    if res["passed"]:
        print(f"{TAG} PASS {nums}; report: {report}")
        return 0
    print(f"{TAG} FAIL {'; '.join(res['reasons'])} [{nums}]; report: {report}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
