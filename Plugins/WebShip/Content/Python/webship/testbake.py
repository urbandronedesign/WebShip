"""The measured loop's test bake: numbered runs of "bake a COPY of the map at Preview quality, export it, score it".

Pure Python, stdlib only, no Unreal (the engine's python.exe runs it from tm-step.ps1, the tests too):

    python testbake.py finish  <ProjectDir> <copyMapPath> [--n N] [--quality Preview]   ->  WEBSHIP_TESTBAKE PASS run N: ...
    python testbake.py compare <ProjectDir> <a> <b>                                       ->  the table, + reports/testbake/compare_a_b.md
    python testbake.py refini write|restore <ProjectDir>                                  ->  WEBSHIP_REFINI <what was done>

Why numbered runs: Serre_GRP01, 2026-12-10/11: every bake setting (quality, lightmap resolution, compression) was judged
by eye in the headset after a 30-minute Production bake, and "better" was never written down. A run keeps what the
bake log says (Lightmass time, BuiltData size, atlases, UV warnings) next to what lightmap_audit.mjs measured on the
exported scene (waste, black, noise, blockiness), plus the lighting settings in force, so two runs are one table.

Files, all under <Project>/WebShip/reports/testbake/: <n>.json (the run), <n>.md (readable), <n>_quality.md (the scorer's
own report, written by tm-step.ps1), compare_<a>_<b>.md. The scorer's raw output stays in WebShip/three/testbake/.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

try:                                  # beside bake_log.py as a script, or as webship.testbake
    from . import bake_log
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import bake_log

DEFAULT_QUALITY = "Preview"


def runs_dir(project_dir: str) -> str:
    return os.path.join(os.path.normpath(project_dir), "WebShip", "reports", "testbake")


def run_numbers(project_dir: str) -> list[int]:
    d = runs_dir(project_dir)
    if not os.path.isdir(d):
        return []
    return sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.fullmatch(r"(\d+)\.json", f)))


def next_run(project_dir: str) -> int:
    return max(run_numbers(project_dir), default=0) + 1


def _json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _quality_of(log_text: str, map_name: str) -> str | None:
    found = None
    for m in re.finditer(r"-buildlighting.*", log_text):
        if re.search(r"-map=" + re.escape(map_name) + r"(\s|$)", m.group(0)):
            q = re.search(r"-quality=(\w+)", m.group(0))
            found = q.group(1) if q else None
    return found


def _audit_summary(audit: dict) -> dict:
    s = audit["summary"]
    t = s["totals"]
    return {"lightmapped": s["lightmapped"], "audited": s["audited"], "medians": s["medians"], "totals": t,
            "waste_overall": round(1 - t["covered"] / t["allocated"], 4) if t.get("allocated") else None,
            "atlases": [{"texture": a["texture"], "size": a["size"], "coveredShare": a["coveredShare"],
                         "allocatedShare": a["allocatedShare"], "blockiness": a["blockiness"]}
                        for a in audit.get("atlases", [])]}


def finish(project_dir: str, copy_map_path: str, n: int | None = None, quality: str | None = None) -> dict:
    """Collect one run: the bake log of the copy + the scorer's JSON -> reports/testbake/<n>.json and <n>.md.
    Raises FileNotFoundError / RuntimeError with a plain message (the CLI prints it behind WEBSHIP_TESTBAKE FAIL)."""
    project_dir = os.path.normpath(project_dir)
    map_name = copy_map_path.rsplit("/", 1)[-1]
    found = bake_log.find_run(project_dir, map_name)
    if found is None:
        raise FileNotFoundError(f"no bake of {map_name} in the logs under {os.path.join(project_dir, 'Saved', 'Logs')}")
    parsed, log = found
    if parsed["result"] != "success":
        raise RuntimeError(f"the bake of {map_name} did not finish cleanly ({parsed['result'] or 'no result line'}): read {log}")
    audit_path = os.path.join(project_dir, "WebShip", "three", "testbake", "lightmap_audit.json")
    if not os.path.isfile(audit_path):
        raise FileNotFoundError(f"no {audit_path}: the scorer did not run")
    audit = _json(audit_path)
    with open(log, encoding="utf-8", errors="replace") as f:
        log_quality = _quality_of(f.read(), map_name)
    if parsed.get("backend") == "gpu":     # GPU Lightmass: no -quality= command line, its START line says it
        log_quality = (parsed.get("gpu") or {}).get("quality") or log_quality
    intake = {}
    try:
        intake = _json(os.path.join(project_dir, "WebShip", "intake.json"))
    except (OSError, ValueError):
        pass
    built = bake_log.built_data_size(project_dir, parsed["built_package"] or copy_map_path)
    export = {}                                          # what the scorer was fed: a lightmaps-only export has no materials
    try:
        e = _json(os.path.join(project_dir, "WebShip", "three", "testbake", "scene.json"))
        export = {"lightmaps_only": bool(e.get("lightmaps_only")), "bake_mode": e.get("bake_mode"),
                  "exporter_seconds": e.get("exporter_seconds"), "seconds": e.get("seconds")}
    except (OSError, ValueError):
        pass
    pcts = [w["overlap_pct"] for w in parsed["uv_warnings"] if w["overlap_pct"] is not None]
    run = {"n": n or next_run(project_dir), "time": time.strftime("%Y-%m-%d %H:%M"), "map": copy_map_path,
           "quality": log_quality or quality or DEFAULT_QUALITY,
           "lightmass_seconds": parsed["lightmass_seconds"], "built_data_bytes": built,
           "atlases": len(parsed["atlases"]), "uv_warning_count": len({w["mesh"] for w in parsed["uv_warnings"]}),
           "worst_overlap": max(pcts, default=None), "lightmap_audit": _audit_summary(audit),
           "lighting": intake.get("lighting") or {}, "log": os.path.basename(log),
           "backend": parsed.get("backend") or "cpu"}
    if export:
        run["export"] = export
    d = runs_dir(project_dir)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{run['n']}.json"), "w", encoding="utf-8") as f:
        json.dump(run, f, indent=2)
        f.write("\n")
    with open(os.path.join(d, f"{run['n']}.md"), "w", encoding="utf-8") as f:
        f.write(to_markdown(run))
    return run


def _mb(b: float | None) -> str:
    return "unknown" if b is None else f"{b / 2**20:.1f} MB"


def _f(v, digits: int = 4) -> str:
    return "-" if v is None else (str(v) if isinstance(v, int) else f"{v:.{digits}g}")


def summary_line(run: dict) -> str:
    m = run["lightmap_audit"]["medians"]
    return (f"{run['quality']}, Lightmass {bake_log._dur(run['lightmass_seconds'])}, BuiltData {_mb(run['built_data_bytes'])}, "
            f"{run['atlases']} atlases, waste {_f(m['waste'])}, black {_f(m['blackShare'])}, noise {_f(m['noise'])}, "
            f"blockiness {_f(m['blockiness'])}, {run['uv_warning_count']} mesh(es) with UV warnings")


def to_markdown(run: dict) -> str:
    a = run["lightmap_audit"]
    t, m = a["totals"], a["medians"]
    lines = [f"# Test bake {run['n']}: {run['map']}", "",
             f"{run['time']}, quality **{run['quality']}**. Compare two runs with `tm-step.ps1 -Step testbake -Compare {run['n']},<other>`.", "",
             f"- Lightmass time: {bake_log._dur(run['lightmass_seconds'])}",
             f"- BuiltData asset: {_mb(run['built_data_bytes'])}",
             f"- Lightmap atlases: {run['atlases']}",
             f"- Meshes with lightmap UV warnings: {run['uv_warning_count']}"
             + (f" (worst overlap {run['worst_overlap']}%)" if run["worst_overlap"] is not None else ""), "",
             "## Lightmap quality (lightmap_audit.mjs, on the exported scene)", ""]
    ex = run.get("export") or {}
    if ex.get("lightmaps_only"):
        lines += ["Scored on a **lightmaps-only export** (material baking disabled, "
                  f"{ex.get('seconds')} s): it measures lightmaps, it is not a viewer scene.", ""]
    lines += [
             f"{a['audited']} of {a['lightmapped']} lightmapped nodes audited; their UVs cover {t['covered']:,} texels of "
             f"{t['allocated']:,} allocated ({_f(a['waste_overall'])} wasted overall).", "",
             "| Median per node | Value |", "| --- | ---: |"]
    lines += [f"| {k} | {_f(m.get(k))} |" for k in ("waste", "blackShare", "noise", "clipShare", "islands", "edgeShare", "blockiness")]
    lines += ["", "| Atlas | Size | Covered | Allocated | Blockiness |", "| --- | --- | ---: | ---: | ---: |"]
    lines += [f"| {x['texture']} | {x['size']} | {_f(x['coveredShare'])} | {_f(x['allocatedShare'])} | {_f(x['blockiness'])} |"
              for x in a["atlases"]]
    lines += ["", "## Lighting settings in force (intake.json \"lighting\")", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(run["lighting"].items())] or ["none recorded"]
    return "\n".join(lines) + "\n"


# (label, getter, kind): kind "s" seconds, "b" bytes, "n" number, "x" ratio
_METRICS = (
    ("Lightmass time", lambda r: r["lightmass_seconds"], "s"),
    ("BuiltData", lambda r: r["built_data_bytes"], "b"),
    ("Total texels allocated", lambda r: r["lightmap_audit"]["totals"]["allocated"], "n"),
    ("Total texels covered", lambda r: r["lightmap_audit"]["totals"]["covered"], "n"),
    ("Waste (median)", lambda r: r["lightmap_audit"]["medians"]["waste"], "x"),
    ("Black share (median)", lambda r: r["lightmap_audit"]["medians"]["blackShare"], "x"),
    ("Noise (median)", lambda r: r["lightmap_audit"]["medians"]["noise"], "x"),
    ("Blockiness (median)", lambda r: r["lightmap_audit"]["medians"]["blockiness"], "x"),
    ("Atlases", lambda r: r["atlases"], "n"),
    ("Meshes with UV warnings", lambda r: r["uv_warning_count"], "n"),
)


def _fmt(v, kind: str) -> str:
    if v is None:
        return "-"
    return {"s": lambda: bake_log._dur(v), "b": lambda: _mb(v), "n": lambda: f"{v:,}", "x": lambda: _f(v)}[kind]()


def _delta(a, b, kind: str) -> tuple[str, str]:
    if a is None or b is None:
        return "-", "-"
    d = b - a
    sign = "+" if d > 0 else "-" if d < 0 else ""
    mag = {"s": lambda: bake_log._dur(abs(d)), "b": lambda: _mb(abs(d)), "n": lambda: f"{abs(d):,}",
           "x": lambda: _f(abs(d))}[kind]()
    pct = f"{sign}{abs(d) / abs(a) * 100:.0f}%" if a else ("0%" if d == 0 else "n/a")
    return (sign + mag if d else "0"), pct


def compare_runs(ra: dict, rb: dict) -> str:
    """Markdown table, b relative to a: a "+" is b larger (for every row here, larger is worse or neutral)."""
    lines = [f"# Test bake {ra['n']} vs {rb['n']}", "",
             f"Run {ra['n']}: {ra['time']}, {ra['quality']}. Run {rb['n']}: {rb['time']}, {rb['quality']}. "
             f"Change is run {rb['n']} against run {ra['n']}; for every row a smaller number is better except Total texels covered.", "",
             f"| Metric | Run {ra['n']} | Run {rb['n']} | Change | % |", "| --- | ---: | ---: | ---: | ---: |"]
    for label, get, kind in _METRICS:
        va, vb = get(ra), get(rb)
        d, p = _delta(va, vb, kind)
        lines.append(f"| {label} | {_fmt(va, kind)} | {_fmt(vb, kind)} | {d} | {p} |")
    la, lb = ra.get("lighting") or {}, rb.get("lighting") or {}
    diff = sorted(k for k in set(la) | set(lb) if la.get(k) != lb.get(k))
    lines += ["", "## Lighting settings that differ", ""]
    lines += [f"- {k}: {la.get(k, '-')} -> {lb.get(k, '-')}" for k in diff] or ["none: the same settings in both runs"]
    return "\n".join(lines) + "\n"


def compare(project_dir: str, a: int, b: int) -> str:
    d = runs_dir(project_dir)
    runs = []
    for n in (a, b):
        p = os.path.join(d, f"{n}.json")
        if not os.path.isfile(p):
            raise FileNotFoundError(f"no test bake run {n} ({p}); runs: {', '.join(map(str, run_numbers(project_dir))) or 'none'}")
        runs.append(_json(p))
    text = compare_runs(*runs)
    with open(os.path.join(d, f"compare_{a}_{b}.md"), "w", encoding="utf-8") as f:
        f.write(text)
    return text


# ------------------------------------------------------------------------------------------------ the reference bake's ini
# The CPU Lightmass reference bake (Docs/PLAN_BLENDER_BAKE.md 6b; intake "lighting" "bake": "reference", lighting.py
# "reference_lightmass") also raises Lightmass's PER-PROJECT sample scales, which only Config/DefaultLightmass.ini holds
# (no world setting reaches them). Engine defaults (BaseLightmass.ini, 5.9): NumHemisphereSamplesScale 8,
# NumShadowRaysScale 8, NumPenumbraShadowRaysScale 32 in the Production section; photon densities 600 / 300.
# tm-step writes the file for the bake of the test copy only and restores the project's own after it (a file that was
# there is kept aside as DefaultLightmass.ini.webship-ref-backup and put back; none = the file is deleted), so no other
# bake of the project ever runs with these numbers.
REFERENCE_LIGHTMASS_INI = {
    "DevOptions.StaticLightingProductionQuality": {"NumHemisphereSamplesScale": "16", "NumShadowRaysScale": "16",
                                                   "NumPenumbraShadowRaysScale": "64"},
    "DevOptions.PhotonMapping": {"IndirectPhotonDensity": "2400", "IndirectIrradiancePhotonDensity": "1200"},
}
REFINI_MARK = "; webship-reference-bake: written by tm-step testbake for the reference bake; removed after it"
REFINI_BACKUP = ".webship-ref-backup"


def reference_ini_text(sections: dict | None = None) -> str:
    sections = REFERENCE_LIGHTMASS_INI if sections is None else sections
    lines = [REFINI_MARK]
    for sec, keys in sections.items():
        lines += ["", f"[{sec}]"] + [f"{k}={v}" for k, v in keys.items()]
    return "\n".join(lines) + "\n"


def write_reference_ini(project_dir: str) -> str:
    """Config/DefaultLightmass.ini := the reference values (the project's own file, if any, kept aside first)."""
    ini = os.path.join(os.path.normpath(project_dir), "Config", "DefaultLightmass.ini")
    os.makedirs(os.path.dirname(ini), exist_ok=True)
    kept = ""
    if os.path.isfile(ini):
        with open(ini, encoding="utf-8-sig") as f:
            own = f.read()
        if REFINI_MARK not in own:                       # a leftover of an interrupted reference bake is not "own"
            os.replace(ini, ini + REFINI_BACKUP)
            kept = f"; the project's own kept as {os.path.basename(ini)}{REFINI_BACKUP}"
    with open(ini, "w", encoding="utf-8") as f:
        f.write(reference_ini_text())
    return f"wrote {ini}{kept}"


def restore_reference_ini(project_dir: str) -> str:
    """Undo write_reference_ini: the project's own file back, or none (only a file WE wrote is deleted)."""
    ini = os.path.join(os.path.normpath(project_dir), "Config", "DefaultLightmass.ini")
    done = []
    if os.path.isfile(ini):
        with open(ini, encoding="utf-8-sig") as f:
            ours = REFINI_MARK in f.read()
        if ours:
            os.remove(ini)
            done.append("removed the reference ini")
    if os.path.isfile(ini + REFINI_BACKUP):
        os.replace(ini + REFINI_BACKUP, ini)
        done.append("the project's own DefaultLightmass.ini restored")
    return "; ".join(done) or "nothing to restore"


def _main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "refini" and argv[1] in ("write", "restore"):
        fn = write_reference_ini if argv[1] == "write" else restore_reference_ini
        print("WEBSHIP_REFINI " + fn(os.path.abspath(argv[2])))
        return 0
    if len(argv) < 3 or argv[0] not in ("finish", "compare", "next"):
        print(__doc__)
        return 2
    cmd, project = argv[0], os.path.abspath(argv[1])
    try:
        if cmd == "next":
            print(next_run(project))
            return 0
        if cmd == "finish":
            opt = lambda k: argv[argv.index(k) + 1] if k in argv else None   # noqa: E731
            n = opt("--n")
            run = finish(project, argv[2], int(n) if n else None, opt("--quality"))
            print(f"WEBSHIP_TESTBAKE PASS run {run['n']}: {summary_line(run)}; report: {os.path.join(runs_dir(project), str(run['n']) + '.md')}")
            return 0
        text = compare(project, int(argv[2]), int(argv[3]))
        print(text)
        print(f"WEBSHIP_TESTBAKE_COMPARE PASS {argv[2]} vs {argv[3]}: {os.path.join(runs_dir(project), f'compare_{argv[2]}_{argv[3]}.md')}")
        return 0
    except Exception as e:  # the tag line is what tm-step.ps1 and a person read
        print(f"WEBSHIP_TESTBAKE FAIL {e}")
        return 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
