"""Twinmotion fidelity survey: what a Datasmith export holds, what the project's .tm holds besides, and which Twinmotion
features the Unreal / web result will lose (Docs/TWINMOTION_FIDELITY.md). Plain Python, no Unreal; engine Python or any
3.9+ Python:

    python tm_survey.py <file.udatasmith> [<file.tm>] [--out survey.json]
    python tm_survey.py --project <Project>            # reads WebShip/intake.json "source" + "twinmotion"."path"

--project writes <Project>/WebShip/reports/tm_survey.json (+ tm_survey.md) and records the inventory summary in
intake.json "twinmotion"."inventory" (tm-step.ps1 -Step survey runs it before the editor survey). Without --project and
--out, the JSON goes next to nothing: it is only printed as a table. A .tm that cannot be read costs its half of the
survey, never the run; the compressed .tm objects need Oodle (oo2core, found in the Twinmotion / UE installs, or
WEBSHIP_OODLE_DLL), else they are counted as undecoded.

Prints one result line last (the step scans for it): "WEBSHIP_TMSURVEY PASS ...", "WEBSHIP_TMSURVEY SKIP <why>"
(--project whose Datasmith source is not on this machine: a notice, the editor survey still runs), "WEBSHIP_TMSURVEY
FAIL <why>" (the .udatasmith cannot be parsed, or nothing was given: the step fails) or "WEBSHIP_TMSURVEY ERROR <class>"
(a bug in the survey itself: a notice for the step, never a reason to block the editor survey).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

WEBSHIP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEBSHIP / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import fidelity, tm_hdri, tmfile  # noqa: E402


def survey(udatasmith: str | None, tm: str | None) -> dict:
    out: dict = {"made": time.strftime("%Y-%m-%d %H:%M"), "udatasmith": None, "tm": None, "tm_error": None}
    if udatasmith:
        out["udatasmith"] = fidelity.survey_udatasmith(udatasmith)
    if tm:
        try:
            out["tm"] = {"info": {k: v for k, v in tmfile.tm_info(tm).items() if k != "path"},
                         **tmfile.inventory(tm)}
        except Exception as e:  # noqa: BLE001 - an unreadable .tm only loses the .tm half
            out["tm_error"] = tm_error_text(e)
    out["lost"] = fidelity.lost_issues(out["udatasmith"] or {}, out["tm"])
    return out


def hdri_record(intake: dict, inv: dict, tm: str, project: Path) -> None:
    """The Twinmotion HDRI sky (webship/tm_hdri.py): intake "twinmotion"."inventory"."hdri", and "lighting" when the
    scene's sky is that image. The inventory summary was just rewritten, so the record is rebuilt with it (else it
    would vanish on every survey). Its failure costs the sky, never the survey: the reason is recorded."""
    try:
        rec = tm_hdri.record(intake, inv, tm, project)
        if rec:
            print(f"WebShip survey: HDRI sky: {rec['reason']}" + (f"; extracted {Path(rec['extracted']).name}"
                                                                    if rec.get("extracted") else ""))
    except Exception as e:  # noqa: BLE001 - see above
        intake["twinmotion"]["inventory"]["hdri"] = {"extracted": None, "reason": tm_error_text(e).replace(
            "the .tm could not be read", "the HDRI could not be extracted")}


def tm_error_text(e: BaseException) -> str:
    """What a report keeps of a .tm read error: the class and a fixed reason. Never str(e): sqlite and OS errors carry
    the file path (the user folder, the project), and this text goes into tm_survey.json/.md and intake.json."""
    return f"{type(e).__name__}: the .tm could not be read"


def write_json_atomic(path: Path, data: dict) -> None:
    """intake.json is read by every step: write a temp file next to it and os.replace it, so a crash mid-write never
    leaves half a file (load_intake would then return {} and the next step lose "map")."""
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _rows(title: str, d: dict, limit: int = 40) -> list:
    lines = [f"\n{title}", "-" * len(title)]
    for k, v in list(d.items())[:limit]:
        lines.append(f"  {str(k)[:48]:48} {v}")
    if len(d) > limit:
        lines.append(f"  ... {len(d) - limit} more (see the JSON)")
    return lines


def to_text(s: dict) -> str:
    """The console table: element kinds, attribute and metadata keys with counts and examples, the .tm classes and
    decoded settings, and the lost features."""
    lines = []
    u = s.get("udatasmith")
    if u:
        lines.append(f"Datasmith: {u['file']} by {u['product']} {u['product_version']} (SDK {u['sdk']}, format {u['format_version']})")
        lines.append(f"\n{'element':28} {'count':>7}  attributes (count, examples)")
        for tag, b in u["elements"].items():
            attrs = "; ".join(f"{k} {a['count']} [{', '.join(a.get('examples', []))}]" for k, a in b["attrs"].items())
            lines.append(f"{tag:28} {b['count']:>7}  {attrs[:150]}")
        lines += _rows("metadata keys (MetaData blocks)", {k: f"{m['count']} x {m['type']} [{', '.join(m.get('examples', []))}]"
                                                        for k, m in u["metadata_keys"].items()})
        lines += _rows("material masters (materials, parameters)", {k: f"{m['materials']} materials, {len(m['params'])} parameters"
                                                                 for k, m in u["material_masters"].items()})
        lines += _rows("material feature flags (materials with the toggle on)", u["material_flags"])
        lines += _rows("tags", u["tags"]) + _rows("layers", u["layers"]) + _rows("lights (type|units|IES)", u["lights"])
        lines += _rows("cameras", {c["label"]: f"{c['focal_mm']} mm, DOF {c['dof']}, post settings {c['post_settings']}"
                                   for c in u["cameras"]})
        lines += _rows("empty tagged actors by layer (anchors)", u["empty_anchors_by_layer"])
        lines.append(f"\ngeolocation: {u['geolocation']}")
    t = s.get("tm")
    if t:
        lines.append(f"\n.tm: Twinmotion {t['info'].get('version')}, {t['objects']} objects ({t['decoded']} decoded, "
                     f"{t['binary']} binary, {t['compressed_undecoded']} compressed not decoded, Oodle {t['oodle']})")
        lines += _rows(".tm object classes", t["kinds"]) + _rows("hidden (not exported)", t["hidden"])
        lines += _rows("library items by category", t["library"])
        for sec in ("weather", "sun", "exposure", "camera", "ocean", "scene_environment"):
            if t.get(sec):
                lines += _rows(f".tm {sec}", {k: json.dumps(v)[:90] for k, v in t[sec].items()})
        lines += _rows("animated people", {f"{p['name']} ({p['guid'][:8]})": p["asset"].rsplit("/", 1)[-1] for p in t["people_animated"]})
        lines += _rows("media", {m["name"]: f"{m['kind']}, {m['tracks']} settings, pose {'yes' if 'pose' in m else 'no'}"
                                 for m in t["media"]})
    elif s.get("tm_error"):
        lines.append(f"\n.tm not read: {s['tm_error']}")
    lines.append("\nLost in Unreal / on the web (tm-lost-*)")
    lines += [f"  {i['code']:28} {i['count']:>5}  {i['message']}" for i in s["lost"]] or ["  none"]
    return "\n".join(lines)


def to_markdown(s: dict) -> str:
    lines = ["# Twinmotion fidelity survey", "",
             "What the Datasmith export and the .tm hold, and what Unreal and the web page lose. "
             "Plan and mechanisms: Docs/TWINMOTION_FIDELITY.md in WebShip.", "", "## Lost features", ""]
    lines += [f"- **{i['code']}** ({i['count']}, from the {i['source']}): {i['message']}" for i in s["lost"]] or ["- none"]
    t = s.get("tm")
    if t:
        lines += ["", "## Decoded from the .tm", ""]
        if t.get("scene_environment"):
            lines.append("- scene: " + ", ".join(f"{k[1:]} = {json.dumps(v)}" for k, v in t["scene_environment"].items()))
        for sec in ("weather", "sun", "exposure", "camera"):
            if t.get(sec):
                lines.append(f"- {sec}: " + ", ".join(f"{k[1:]} = {json.dumps(v)}" for k, v in t[sec].items()
                                                      if not isinstance(v, dict) or "by_media" not in v))
    elif s.get("tm_error"):
        lines += ["", f"The .tm could not be read: {s['tm_error']}"]
    return "\n".join(lines) + "\n"


def _intake(project: Path) -> tuple[Path, dict]:
    p = project / "WebShip" / "intake.json"
    # utf-8-sig: PowerShell 5.1 writes a BOM (intake.load_intake has the same note)
    return p, json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("udatasmith", nargs="?")
    ap.add_argument("tm", nargs="?")
    ap.add_argument("--project", help="a WebShip project folder: sources from its intake.json, report into WebShip/reports")
    ap.add_argument("--out", help="write the survey JSON here")
    ap.add_argument("--quiet", action="store_true", help="no table, only the result line")
    args = ap.parse_args(argv)
    intake_path, intake = (None, {})
    if args.project:
        intake_path, intake = _intake(Path(args.project))
        args.udatasmith = args.udatasmith or intake.get("source")
        args.tm = args.tm or (intake.get("twinmotion") or {}).get("path")
    if args.udatasmith and not os.path.isfile(args.udatasmith):
        if args.project:   # an export moved or on another machine: the step goes on with the editor survey
            print("WEBSHIP_TMSURVEY SKIP the Datasmith source named in intake.json is not on this machine")
            return 0
        print("WEBSHIP_TMSURVEY FAIL the Datasmith file given is missing")
        return 1
    if not args.udatasmith and not args.tm:
        if args.project:
            print("WEBSHIP_TMSURVEY SKIP intake.json names no Datasmith source and no .tm")
            return 0
        print("WEBSHIP_TMSURVEY FAIL nothing to survey: give a .udatasmith and/or a .tm (or --project)")
        return 1
    tm_missing = bool(args.tm) and not os.path.isfile(args.tm)
    if tm_missing:
        print("WebShip survey: the project's .tm is not on this machine; Datasmith half only")
        args.tm = None
    try:
        s = survey(args.udatasmith, args.tm)
    except (ET.ParseError, OSError) as e:      # the export itself is unreadable: the one real FAIL
        print(f"WEBSHIP_TMSURVEY FAIL the .udatasmith could not be parsed ({type(e).__name__})")
        return 1
    if tm_missing:
        s["tm_error"] = "FileNotFoundError: the .tm is not on this machine"
    if not args.quiet:
        print(to_text(s))
    out = args.out
    if args.project and not out:
        out = str(Path(args.project) / "WebShip" / "reports" / "tm_survey.json")
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
            f.write("\n")
        Path(out).with_suffix(".md").write_text(to_markdown(s), encoding="utf-8")
    if args.project and intake_path and intake_path.is_file():
        tw = intake.get("twinmotion") if isinstance(intake.get("twinmotion"), dict) else None
        if tw is not None:
            if s.get("tm"):
                tw["inventory"] = tmfile.inventory_summary(s["tm"])
                hdri_record(intake, s["tm"], args.tm, Path(args.project))
            else:
                tw.pop("inventory", None)     # a stale inventory would disagree with check.tm_lost below
        chk = intake.setdefault("check", {})
        chk["tm_lost"] = [i["code"] for i in s["lost"]]
        if s.get("tm_error"):
            chk["tm_error"] = s["tm_error"]
        else:
            chk.pop("tm_error", None)
        write_json_atomic(intake_path, intake)
    print(f"WEBSHIP_TMSURVEY PASS {len(s['lost'])} lost features "
          f"({', '.join(i['code'][8:] for i in s['lost'])}){': ' + out if out else ''}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001 - a bug here must not block the step's editor survey (tm-step.ps1)
        print(f"WEBSHIP_TMSURVEY ERROR {type(e).__name__} (the fidelity survey itself failed)")
        sys.exit(2)
