"""Small batch steps run as their own process (so the runner's timeout, log and kill rules apply to them too), plus the
best-effort readers the runner and the report use. Engine Python, stdlib only.

    python helpers.py export --tm <file.tm> --out <dir> --timeout <s> --result <result.json>
    python helpers.py merge-intake --project-dir <UE project> --state <state.json>

export: the Twinmotion driver (Tools/twinmotion/driver.py, contract below; WEBSHIP_TM_DRIVER=<file.py> points at
another, e.g. the tests' fake). No driver = exit 3 ("retrying cannot help"), reason "Twinmotion driver not installed".
    export(tm_path: str, out_dir: str, timeout_s: int, log: callable) -> {"ok", "udatasmith", "reason", "assisted"}
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEBSHIP = HERE.parents[1]
sys.path.insert(0, str(HERE))

from jobspec import deep_merge  # noqa: E402
from state import atomic_write_json, read_json  # noqa: E402

EXIT_NO_RETRY = 3
DRIVER_FILE = WEBSHIP / "Tools" / "twinmotion" / "driver.py"


def say(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------------------------------------ export
def driver_path() -> Path:
    return Path(os.environ.get("WEBSHIP_TM_DRIVER") or DRIVER_FILE)


def load_driver():
    """The driver module, imported lazily from its file (its own folder on sys.path for its siblings); None if absent."""
    p = driver_path()
    if not p.is_file():
        return None
    sys.path.insert(0, str(p.parent))
    spec = importlib.util.spec_from_file_location("webship_tm_driver", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not callable(getattr(mod, "export", None)):
        raise RuntimeError(f"{p} has no export() function")
    return mod


def driver_version() -> str | None:
    """The driver's __version__ / VERSION line, read from the file (no import: the report must not start Twinmotion)."""
    try:
        for line in driver_path().read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith(("__version__", "VERSION")) and "=" in s:
                return s.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        return None
    return "present"


def cmd_export(a) -> int:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        drv = load_driver()
    except Exception as e:  # noqa: BLE001 - a broken driver is a failed stage with its reason
        res = {"ok": False, "udatasmith": None, "reason": f"Twinmotion driver failed to load: {type(e).__name__}: {e}",
               "assisted": False}
        atomic_write_json(a.result, res)
        say(f"WEBSHIP_BATCH_EXPORT FAIL {res['reason']}")
        return 1
    if drv is None:
        res = {"ok": False, "udatasmith": None, "assisted": False,
               "reason": f"Twinmotion driver not installed ({driver_path()}): give the job a .udatasmith instead"}
        atomic_write_json(a.result, res)
        say(f"WEBSHIP_BATCH_EXPORT FAIL {res['reason']}")
        return EXIT_NO_RETRY
    t0 = time.time()
    try:
        res = drv.export(a.tm, str(out), int(a.timeout), say)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "udatasmith": None, "reason": f"driver raised {type(e).__name__}: {e}", "assisted": False}
    res = dict(res or {})
    res.setdefault("assisted", False)
    res["seconds"] = round(time.time() - t0)
    u = res.get("udatasmith")
    if res.get("ok") and not (u and Path(u).is_file()):
        res.update(ok=False, reason=f"the driver reported success but {u} does not exist")
    atomic_write_json(a.result, res)
    if not res.get("ok"):
        say(f"WEBSHIP_BATCH_EXPORT FAIL {res.get('reason') or 'no reason given'}")
        return 1
    say(f"WEBSHIP_BATCH_EXPORT PASS {u} in {res['seconds']} s" + (" (assisted)" if res.get("assisted") else ""))
    return 0


# ------------------------------------------------------------------------------------------------ intake overrides
def merge_intake(project_dir: str | Path, job: dict) -> list[str]:
    """The job's "intake" dict merged (deep) into <project>/WebShip/intake.json, and its "profile" set as the user's
    choice (tm_plan keeps a profile with "profile_source": "user"). Returns the top-level keys touched."""
    path = Path(project_dir) / "WebShip" / "intake.json"
    data = read_json(path)
    if data is None:
        raise FileNotFoundError(f"{path} missing or unreadable: the import stage did not finish")
    over = dict(job.get("intake") or {})
    if job.get("profile"):
        over.update(profile=job["profile"], profile_source="user")
    if over:
        atomic_write_json(path, deep_merge(data, over))      # UTF-8, no BOM (PowerShell and Node read it too)
    return sorted(over)


def cmd_merge_intake(a) -> int:
    st = read_json(a.state)
    if not st:
        say(f"WEBSHIP_BATCH_INTAKE FAIL no state file {a.state}")
        return 1
    try:
        keys = merge_intake(a.project_dir, st["job"])
    except (OSError, ValueError) as e:
        say(f"WEBSHIP_BATCH_INTAKE FAIL {e}")
        return 1
    say("WEBSHIP_BATCH_INTAKE PASS " + (", ".join(keys) if keys else "nothing to merge"))
    return 0


# ------------------------------------------------------------------------------------------------ best-effort readers
def import_stats(project_dir: str | Path, name: str) -> dict:
    """{"triangles", "meshes", "instances"} from the import's "WEBSHIP_IMPORT stats {...}" log line (tm_import.py; the
    survey's meshes: tris_lod0 x instances). {} when the log is gone or holds no such line."""
    logs = Path(project_dir) / "Saved" / "Logs"
    for log in [logs / f"{name}.log"] + sorted(logs.glob(f"{name}-backup-*.log"), reverse=True):
        try:
            text = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = [l for l in text.splitlines() if "WEBSHIP_IMPORT stats " in l]
        if not lines:
            continue
        try:
            stats = json.loads(lines[-1].split("WEBSHIP_IMPORT stats ", 1)[1])
        except (ValueError, IndexError):
            return {}
        meshes = stats.get("meshes") or {}
        tris = sum(int(m.get("tris_lod0") or 0) * max(1, int(m.get("instances") or 0)) for m in meshes.values())
        return {"triangles": tris, "meshes": len(meshes),
                "instances": sum(int(m.get("instances") or 0) for m in meshes.values())}
    return {}


def bake_info(project_dir: str | Path) -> dict:
    """What the bake report recorded: intake.json "bake_last" (bake_log.py) + the last GPU bake's VRAM peak
    (reports/gpu_vram.jsonl, tm-step). Never raises."""
    out = {}
    try:
        d = read_json(Path(project_dir) / "WebShip" / "intake.json", {}) or {}
        last = d.get("bake_last") or {}
        for k in ("backend", "result", "lightmass_seconds", "lightmap_mb", "report"):
            if last.get(k) is not None:
                out[k] = last[k]
        choice = (d.get("bake_backend") or {}).get("bake") or {}
        if choice.get("reason"):
            out["backend_reason"] = choice["reason"]
        jl = Path(project_dir) / "WebShip" / "reports" / "gpu_vram.jsonl"
        if jl.is_file():
            rows = [l for l in jl.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
            if rows:
                r = json.loads(rows[-1])
                if r.get("peak_mb") not in (None, ""):
                    out["vram_peak_mb"] = r["peak_mb"]
    except Exception:  # noqa: BLE001 - best effort by contract
        pass
    return out


def folder_mb(folder: Path) -> float | None:
    if not folder.is_dir():
        return None
    total = 0
    for root, _d, names in os.walk(folder):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return round(total / 2**20, 1)


def outputs(project_dir: str | Path, name: str) -> dict:
    """Where the results are (paths that exist) and the web size."""
    p = Path(project_dir)
    three = p / "WebShip" / "three"
    site = p / "Saved" / "WebShip" / "Three-Site"
    native = three / "native"
    apk = native / f"{''.join(ch for ch in name.lower() if ch.isalnum()) or 'app'}.apk"
    o = {}
    if (three / "export.json").is_file():
        o["export_report"] = str(three / "ExportReport.txt")
    if site.is_dir():
        o["site"] = str(site)
        o["site_mb"] = folder_mb(site)
    elif (three / "scene_c").is_dir():
        o["web_mb"] = folder_mb(three / "scene_c")
    if (native / "host.json").is_file():
        o["native"] = str(native)
    if apk.is_file():
        o["apk"] = str(apk)
    if (p / "WebShip" / "reports").is_dir():
        o["reports"] = str(p / "WebShip" / "reports")
    return o


def collect(project_dir: str | Path, name: str, dest: str | Path) -> dict:
    """Copy the results to <data_root>/out/<name>/: site/, the APK, reports/. Returns what was copied."""
    o = outputs(project_dir, name)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    done = {}
    for key, sub in (("site", "site"), ("reports", "reports")):
        if key in o:
            target = dest / sub
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(o[key], target, ignore=shutil.ignore_patterns(".git"))
            done[key] = str(target)
    if "apk" in o:
        done["apk"] = shutil.copy2(o["apk"], dest / Path(o["apk"]).name)
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--tm", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--timeout", type=int, default=3600)
    e.add_argument("--result", required=True)
    m = sub.add_parser("merge-intake")
    m.add_argument("--project-dir", required=True)
    m.add_argument("--state", required=True)
    a = ap.parse_args(argv)
    return {"export": cmd_export, "merge-intake": cmd_merge_intake}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
