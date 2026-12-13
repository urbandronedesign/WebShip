"""Batch job files (batch.json or batch.csv) -> one normalised job list. Engine Python, stdlib only, no Unreal.

batch.json:
    {
      "batch": "Week50",                                 # optional: the batch name (default: the file name)
      "defaults": {"profile": "exterior", "quality": "Production", "outputs": ["web", "quest_app"]},
      "projects": [
        {"tm": "D:\\\\Scenes\\\\Serre\\\\Serre.tm", "name": "Serre"},
        {"tm": "D:\\\\Exports\\\\Loft\\\\Loft.udatasmith", "name": "Loft", "quality": "Medium",
         "intake": {"lighting": {"preset": "golden_hour"}}}
      ]
    }

batch.csv: a header row with the columns tm,name,profile,quality,outputs (only tm is required); outputs separated by
";" or spaces ("web;quest_app"). An empty cell = the default. A CSV has no defaults block: pass --defaults <file>.

Keys (defaults block and per project; a project key wins, "intake" and "timeout_min" are merged key by key):
    tm             the Twinmotion project (.tm), a Datasmith export (.udatasmith: the export stage is skipped), a Blender
                   scene (.blend: the export stage runs Blender headless) or a USD already exported from Blender
                   (.usd, .usdc, .usda, .usdz: no export stage)
    source_tm      optional, with a .udatasmith "tm": the .tm that export came from. It is recorded in intake.json
                   ("source_tm") so the Twinmotion sounds (and the inventory) can be read; without it the sound emitters
                   are found by label only and carry no audio file
    name           the Unreal project name (newproject.NAME_RE: a letter, then letters / digits / _, 20 at most);
                   default: from the file name, as tm-intake does
    profile        scene profile (Plugins/WebShip/Templates/Profiles: exterior, interior, ...) written to intake.json
                   "profile" as the user's choice; null = AutoPrep decides
    quality        bake quality (Preview, Medium, High, Production) = tm-step -Quality; null = the project's own
    outputs        ["web", "quest_app"]: the site folder and the native Quest app (decision D8: both by default)
    publish        false (default, D8) or "site": runs "publish_command" after the web stage
    publish_command  argv list; {site}, {project}, {name} are replaced. No command = the stage is skipped (manual)
    intake         a dict merged (deep) into the project's WebShip/intake.json before the prepare stage
    timeout_min    {"export": 60, "bake": 240, ...} per stage, in minutes (see state.DEFAULT_TIMEOUT_MIN)
    reuse_project  true: an existing <projects_root>/<name> may be used (default: refused, it isn't the batch's)
"""

from __future__ import annotations

import copy
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEBSHIP = HERE.parents[1]
sys.path.insert(0, str(WEBSHIP / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import newproject, profiles  # noqa: E402  (both plain Python)

NAME_RE = newproject.NAME_RE
QUALITIES = ("Preview", "Medium", "High", "Production")
OUTPUTS = ("web", "quest_app")
PUBLISH = (False, "site")
CSV_COLUMNS = ("tm", "name", "profile", "quality", "outputs", "source_tm")
PROJECT_ONLY = ("tm", "name", "source_tm")
USD_KINDS = (".usd", ".usdc", ".usda", ".usdz")
SOURCE_KINDS = {".tm": "tm", ".udatasmith": "udatasmith", ".blend": "blend", **{k: "usd" for k in USD_KINDS}}
SHARED_KEYS = ("profile", "quality", "outputs", "publish", "publish_command", "intake", "timeout_min", "reuse_project")
BUILTIN_DEFAULTS: dict = {
    "profile": None,
    "quality": None,
    "outputs": ["web", "quest_app"],
    "publish": False,
    "publish_command": None,
    "intake": {},
    "timeout_min": {},
    "reuse_project": False,
}
BATCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


class JobSpecError(ValueError):
    """A job file that can't be run, with the row / project it is about."""


def deep_merge(base: dict, over: dict) -> dict:
    """A copy of base with over merged in, dicts key by key (an intake override touches only the keys it names)."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def name_from_path(path: str) -> str:
    """The project name tm-intake gives a file (tmfile.project_name_for, repeated here: tmfile imports sqlite3 and
    subprocess helpers the batch does not need)."""
    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(path.replace("\\", "/")).stem).strip("_") or "Twinmotion"
    if not stem[0].isalpha():
        stem = "TM_" + stem
    return stem[:20]


def _split_outputs(text: str) -> list[str]:
    return [t for t in re.split(r"[;,|\s]+", text.strip()) if t]


def _check_shared(where: str, d: dict, stages: tuple[str, ...]) -> None:
    """Type / value checks of the keys a defaults block and a project share."""
    if "profile" in d and d["profile"] is not None:
        known = profiles.names()
        if d["profile"] not in known:
            raise JobSpecError(f"{where}: profile {d['profile']!r} is not a scene profile (known: {', '.join(known)})")
    if "quality" in d and d["quality"] is not None and d["quality"] not in QUALITIES:
        raise JobSpecError(f"{where}: quality {d['quality']!r} must be one of {', '.join(QUALITIES)}")
    if "outputs" in d:
        o = d["outputs"]
        if not isinstance(o, list) or any(x not in OUTPUTS for x in o):
            raise JobSpecError(f"{where}: outputs must be a list of {', '.join(OUTPUTS)}, not {o!r}")
    if "publish" in d and d["publish"] not in PUBLISH and d["publish"] is not None:
        raise JobSpecError(f"{where}: publish must be false or \"site\", not {d['publish']!r}")
    pc = d.get("publish_command")
    if pc is not None and (not isinstance(pc, list) or not pc or not all(isinstance(x, str) for x in pc)):
        raise JobSpecError(f"{where}: publish_command must be a list of strings (argv), not {pc!r}")
    if "intake" in d and not isinstance(d["intake"], dict):
        raise JobSpecError(f"{where}: intake must be an object (merged into intake.json), not {type(d['intake']).__name__}")
    if "timeout_min" in d:
        t = d["timeout_min"]
        if not isinstance(t, dict):
            raise JobSpecError(f"{where}: timeout_min must be an object {{stage: minutes}}")
        for k, v in t.items():
            if k not in stages:
                raise JobSpecError(f"{where}: timeout_min has unknown stage {k!r} (stages: {', '.join(stages)})")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                raise JobSpecError(f"{where}: timeout_min.{k} must be a number of minutes > 0, not {v!r}")
    if "reuse_project" in d and not isinstance(d["reuse_project"], bool):
        raise JobSpecError(f"{where}: reuse_project must be true or false")


def normalise(raw: dict, source: str = "job", defaults: dict | None = None, check_files: bool = True,
              batch_name: str | None = None) -> dict:
    """{"batch", "defaults", "projects": [...]} with every project complete (defaults applied). Raises JobSpecError."""
    from state import STAGES  # noqa: PLC0415  (sibling module; jobspec stays importable alone for the key list)
    if not isinstance(raw, dict):
        raise JobSpecError(f"{source}: expected a JSON object with \"projects\"")
    unknown = sorted(set(raw) - {"batch", "defaults", "projects"})
    if unknown:
        raise JobSpecError(f"{source}: unknown top-level keys {unknown} (known: batch, defaults, projects)")
    base = dict(BUILTIN_DEFAULTS)
    for label, block in (("--defaults", defaults or {}), ("defaults", raw.get("defaults") or {})):
        if not isinstance(block, dict):
            raise JobSpecError(f"{source}: {label} must be an object")
        bad = sorted(set(block) - set(SHARED_KEYS))
        if bad:
            hint = " (tm and name belong to a project, not to the defaults)" if set(bad) & set(PROJECT_ONLY) else ""
            raise JobSpecError(f"{source}: {label} has unknown keys {bad}{hint} (known: {', '.join(SHARED_KEYS)})")
        _check_shared(f"{source} {label}", block, STAGES)
        base = deep_merge(base, block)
    projects = raw.get("projects")
    if not isinstance(projects, list) or not projects:
        raise JobSpecError(f"{source}: \"projects\" must be a non-empty list")
    batch = batch_name or raw.get("batch") or Path(source).stem
    if not BATCH_RE.fullmatch(str(batch)):
        raise JobSpecError(f"{source}: batch name {batch!r}: letters, digits, _ . - only (64 at most)")
    out, seen = [], {}
    for i, p in enumerate(projects, 1):
        where = f"{source} project {i}" + (f" ({p.get('name') or p.get('tm')})" if isinstance(p, dict) else "")
        if not isinstance(p, dict):
            raise JobSpecError(f"{where}: expected an object")
        bad = sorted(set(p) - set(SHARED_KEYS) - set(PROJECT_ONLY))
        if bad:
            raise JobSpecError(f"{where}: unknown keys {bad} (known: {', '.join(PROJECT_ONLY + SHARED_KEYS)})")
        tm = p.get("tm")
        if not tm or not isinstance(tm, str):
            raise JobSpecError(f"{where}: \"tm\" is required (a .tm, .udatasmith, .blend or .usd/.usdc)")
        kind = Path(tm.replace("\\", "/")).suffix.lower()
        if kind not in SOURCE_KINDS:
            raise JobSpecError(f"{where}: {tm} is not a .tm, .udatasmith, .blend or USD file ({', '.join(USD_KINDS)})")
        if check_files and not Path(tm).is_file():
            raise JobSpecError(f"{where}: file not found: {tm}")
        _check_shared(where, p, STAGES)
        stm = p.get("source_tm")
        if stm is not None:
            if kind != ".udatasmith":
                raise JobSpecError(f"{where}: source_tm is for a .udatasmith job (a .tm job already is the .tm)")
            if not isinstance(stm, str) or Path(stm.replace("\\", "/")).suffix.lower() != ".tm":
                raise JobSpecError(f"{where}: source_tm {stm!r} is not a .tm file")
            if check_files and not Path(stm).is_file():
                raise JobSpecError(f"{where}: file not found: {stm}")
        name = p.get("name") or name_from_path(tm)
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise JobSpecError(f"{where}: name {name!r} must be a letter then letters, digits or _, 20 characters at "
                               "most (it becomes the Unreal project and its C++ module)")
        key = name.lower()                               # Windows folders: Serre and serre are the same project
        if key in seen:
            raise JobSpecError(f"{where}: name {name!r} is already used by project {seen[key]} (names must be unique)")
        seen[key] = i
        job = deep_merge(base, {k: v for k, v in p.items() if k not in PROJECT_ONLY})
        job["publish"] = job.get("publish") or False
        job.update({"tm": str(tm), "name": name, "source": SOURCE_KINDS[kind], "row": i})
        if stm:
            job["source_tm"] = str(stm)
        out.append(job)
    return {"batch": str(batch), "defaults": base, "projects": out}


def read_csv(path: Path) -> dict:
    """batch.csv -> the raw {"projects": [...]} of a batch.json (empty cells left out: the default applies)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise JobSpecError(f"{path}: empty")
    header = [h.strip().lower() for h in rows[0]]
    bad = [h for h in header if h not in CSV_COLUMNS]
    if bad or "tm" not in header:
        raise JobSpecError(f"{path}: header {header}: columns are {', '.join(CSV_COLUMNS)} (tm required)")
    projects = []
    for n, r in enumerate(rows[1:], 2):
        if len(r) > len(header):
            raise JobSpecError(f"{path} row {n}: {len(r)} cells for {len(header)} columns (a comma in a path? quote it)")
        cells = {h: r[j].strip() for j, h in enumerate(header) if j < len(r) and r[j].strip()}
        if "outputs" in cells:
            cells["outputs"] = _split_outputs(cells["outputs"])
        projects.append(cells)
    return {"projects": projects}


def load(path: str | Path, defaults_file: str | Path | None = None, check_files: bool = True) -> dict:
    """A batch.json / batch.csv -> normalise(). Errors name the file and the row."""
    p = Path(path)
    if not p.is_file():
        raise JobSpecError(f"job file not found: {p}")
    if p.suffix.lower() == ".csv":
        raw = read_csv(p)
    else:
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as e:
            raise JobSpecError(f"{p}: not valid JSON ({e})") from None
    extra = None
    if defaults_file:
        try:
            extra = json.loads(Path(defaults_file).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as e:
            raise JobSpecError(f"defaults file {defaults_file}: {e}") from None
    return normalise(raw, source=p.name, defaults=extra, check_files=check_files, batch_name=None)
