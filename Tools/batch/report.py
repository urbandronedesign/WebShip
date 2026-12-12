"""The batch report: <data_root>/jobs/<batch>/report.json + report.html, rewritten after every stage change so it is
live. Plain HTML, no script, no external resource (it opens from a NAS share or a mail attachment as it is).
Best effort by contract: a missing bake report or export file leaves a cell empty, never fails the report.
"""

from __future__ import annotations

import html
import os
import time
from pathlib import Path

from helpers import bake_info, outputs
from state import STAGES, atomic_write_json

COLOURS = {"done": "#1d7a3a", "skipped": "#777", "failed": "#b3261e", "running": "#0b57d0", "pending": "#999"}


def _minutes(st: dict) -> str:
    try:
        a = time.mktime(time.strptime(st["start"], "%Y-%m-%dT%H:%M:%S"))
        b = time.mktime(time.strptime(st["end"], "%Y-%m-%dT%H:%M:%S")) if st.get("end") else time.time()
        m = (b - a) / 60
        return f"{m:.0f} min" if m >= 1 else f"{(b - a):.0f} s"
    except (TypeError, ValueError, KeyError):
        return ""


def project_row(ps) -> dict:
    d = ps.data
    stages = {s: {k: d["stages"][s].get(k) for k in ("status", "start", "end", "exit_code", "log", "attempts",
                                                      "reason", "notes")} for s in STAGES}
    reached = None
    for s in STAGES:
        if stages[s]["status"] in ("done", "running", "failed"):
            reached = s
    pdir = d.get("project_dir")
    row = {"name": ps.name, "tm": d["job"].get("tm"), "status": ("done" if ps.finished() else
           "failed" if ps.failed_stage() else "running" if any(v["status"] == "running" for v in stages.values())
           else "pending"), "reached": reached, "stages": stages, "project_dir": pdir,
           "versions": d.get("versions") or {}, "scene": d.get("scene") or {}, "collected": d.get("collected")}
    if pdir:
        row["bake"] = bake_info(pdir)
        row["outputs"] = outputs(pdir, ps.name)
    return row


def build(batch: str, states: list, machine: dict | None = None) -> dict:
    rows = [project_row(ps) for ps in states]
    return {"batch": batch, "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "machine": {k: (machine or {}).get(k) for k in ("role", "max_editors", "gpus", "twinmotion_version")},
            "projects": rows, "all_done": bool(rows) and all(r["status"] == "done" for r in rows)}


def _link(path: str | None, text: str) -> str:
    if not path:
        return ""
    return f'<a href="{html.escape(Path(path).as_uri() if Path(path).is_absolute() else path)}">{html.escape(text)}</a>'


def to_html(rep: dict) -> str:
    e = html.escape
    head = "".join(f"<th>{s}</th>" for s in STAGES)
    body = []
    for r in rep["projects"]:
        cells = []
        for s in STAGES:
            st = r["stages"][s]
            colour = COLOURS.get(st["status"], "#999")
            tip = e(st.get("reason") or "")
            notes = "<br>".join(e(n) for n in (st.get("notes") or []))
            extra = f"<br><small>{_minutes(st)}</small>" if st.get("start") else ""
            if st.get("attempts", 0) > 1:
                extra += f"<br><small>{st['attempts']} tries</small>"
            if st.get("log"):
                extra += "<br><small>" + _link(st["log"], "log") + "</small>"
            if st["status"] in ("failed", "skipped") and tip:
                extra += f"<br><small>{tip}</small>"
            if notes:
                extra += f"<br><small>{notes}</small>"
            cells.append(f'<td><b style="color:{colour}">{e(st["status"])}</b>{extra}</td>')
        b = r.get("bake") or {}
        bake = " ".join(x for x in (b.get("backend", "").upper(), f"{b['vram_peak_mb']} MB VRAM" if b.get("vram_peak_mb")
                                    else "", f"{b['lightmass_seconds'] / 60:.0f} min" if isinstance(
                                        b.get("lightmass_seconds"), (int, float)) else "") if x)
        o = r.get("outputs") or {}
        size = o.get("site_mb") or o.get("web_mb")
        links = " ".join(x for x in (_link(o.get("site"), "site"), _link(o.get("apk"), "APK"),
                                     _link(o.get("native"), "app folder"), _link(o.get("reports"), "reports"),
                                     _link(o.get("export_report"), "export report"),
                                     _link((r.get("collected") or {}).get("dest"), "out")) if x)
        body.append(f"<tr><td><b>{e(r['name'])}</b><br><small>{e(r.get('tm') or '')}</small></td>"
                    f'<td style="color:{COLOURS.get(r["status"], "#999")}"><b>{e(r["status"])}</b>'
                    f"<br><small>{e(r.get('reached') or '')}</small></td>{''.join(cells)}"
                    f"<td>{e(bake)}</td><td>{f'{size} MB' if size else ''}</td><td>{links}</td></tr>")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>WebShip batch {e(rep['batch'])}</title>
<style>body{{font:14px system-ui,sans-serif;margin:20px;color:#222}}table{{border-collapse:collapse}}
td,th{{border:1px solid #ccc;padding:4px 8px;vertical-align:top;text-align:left}}th{{background:#f3f3f3}}
small{{color:#555}}</style></head><body>
<h1>WebShip batch {e(rep['batch'])}</h1>
<p>Updated {e(rep['updated'])}. {sum(1 for r in rep['projects'] if r['status'] == 'done')} of {len(rep['projects'])}
projects done. Machine: {e(str(rep.get('machine') or {}))}</p>
<table><tr><th>Project</th><th>Status</th>{head}<th>Bake</th><th>Web size</th><th>Results</th></tr>
{''.join(body)}
</table></body></html>
"""


def write(batch_dir: str | Path, batch: str, states: list, machine: dict | None = None) -> dict:
    rep = build(batch, states, machine)
    d = Path(batch_dir)
    atomic_write_json(d / "report.json", rep)
    tmp = d / ".report.html.tmp"
    tmp.write_text(to_html(rep), encoding="utf-8")
    os.replace(tmp, d / "report.html")
    return rep


def exit_code(rep: dict) -> int:
    return 0 if rep.get("all_done") else 1

