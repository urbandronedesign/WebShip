"""The machine report: what this PC has installed, as one JSON + one HTML page, and the fleet page over all of them.

    <data_root>\\machines\\<host>.json   facts + one PASS/WARN/FAIL line per check (machine-readable)
    <data_root>\\machines\\<host>.html   the same, readable, no external resource
    <data_root>\\machines\\index.html    one row per <host>.json in that folder: "is every PC on the same versions?"

Pure Python, no unreal import: runs from the engine Python (`doctor.py --machine`, which Install-WebShip.ps1 calls at
its last step), from a plain Python, and in the tests. Docs/PLAN_PIPELINE.md, W2 step 8 + "Fleet view".
Every check is {"name", "status": "ok" | "warn" | "fail", "detail"}; one "fail" makes the report FAIL.
"""

from __future__ import annotations

import datetime as _dt
import html
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

from webship import machine as _machine

MIN_NODE = (22, 12)   # puppeteer-core asks for it; the same number is in Install-WebShip.ps1 and setup-pc.ps1
MIN_VRAM_MB = 8000
MIN_FREE_GB = 100
SUPPORTED_TWINMOTION = ("2027.1", "2026.2", "2025.2")   # versions the intake can read
REQUIRED_TWINMOTION = "2027.1"   # ENFORCED (owner, 2026-12-20): every machine has it, whatever older one is installed too;
#                                  Install-WebShip.ps1 $TwinmotionTarget. The automatic .tm export drives the newest version
#                                  that has a driver profile (Tools/twinmotion/profiles: 2027.1 since 2026-12-23).
VERSION_FILE = ".webship-version"                  # written by Install-WebShip.ps1 next to the engine plugin
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _check(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def _run(argv: list[str], timeout: float = 20.0) -> str | None:
    """stdout + stderr of a command, None when it cannot run. Never raises."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return None


def _which(*names: str) -> str | None:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def _read_json(path: Path) -> dict | None:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def uplugin_version(plugin_dir: Path) -> str | None:
    d = _read_json(plugin_dir / "WebShip.uplugin")
    return d.get("VersionName") if d else None


def ue_version(engine_dir: Path) -> str | None:
    d = _read_json(engine_dir / "Build" / "Build.version")
    if not d:
        return None
    return f"{d.get('MajorVersion')}.{d.get('MinorVersion')}.{d.get('PatchVersion')}"


def find_twinmotion(exe_hint: str | None = None, launcher_dat: str | None = None, roots: list[str] | None = None) -> dict | None:
    """{exe, version, folder} of the best installed Twinmotion, or None: the newest of all_twinmotion()."""
    found = all_twinmotion(exe_hint, launcher_dat, roots)
    return found[0] if found else None


TM_VERSION_FILE = ("Twinmotion", "Binaries", "Win64", "StaticConfig", "online.cloudpublishing")


def twinmotion_folder_version(folder: Path) -> str | None:
    """The version an install really is ("2027.1"), from the one-line file every install carries
    (Twinmotion/Binaries/Win64/StaticConfig/online.cloudpublishing, "2027.1.0"); None when it is not there.
    The folder name is no proof: the Epic Games Launcher updates an install IN PLACE, so on AN-5090-1 (2026-12-22)
    C:\\Program Files\\Epic Games\\Twinmotion2026.2 held 2027.1 (Twinmotion's own log: AppVersion="2027.1.0")."""
    try:
        text = Path(folder).joinpath(*TM_VERSION_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.match(r"\s*(\d{4}\.\d+)", text)
    return m.group(1) if m else None


def all_twinmotion(exe_hint: str | None = None, launcher_dat: str | None = None, roots: list[str] | None = None) -> list[dict]:
    """Every installed Twinmotion as {exe, version, folder}, newest first: machine.json's twinmotion_exe, the Epic
    launcher's list of installs (LauncherInstalled.dat), the standard folders."""
    found: list[dict] = []

    def add(folder: Path, version: str | None = None):
        exe = next(iter(sorted(folder.glob("Twinmotion/Binaries/Win64/TwinmotionCookedEditor-Win64-Shipping.exe"))), None)
        if exe is None:
            exe = next(iter(sorted(folder.glob("**/TwinmotionCookedEditor-Win64-Shipping.exe"))), None) if folder.is_dir() else None
        if exe is None:
            return
        # the install's own version file first, then the Launcher's list, then the folder name
        version = twinmotion_folder_version(folder) or version
        if not version:
            m = re.search(r"(\d{4}\.\d+)", folder.name)
            version = m.group(1) if m else None
        found.append({"exe": str(exe), "version": version, "folder": str(folder)})

    if exe_hint and Path(exe_hint).is_file():
        m = re.search(r"Twinmotion(\d{4}\.\d+)", exe_hint)
        hint_parents = Path(exe_hint).parents          # <folder>\Twinmotion\Binaries\Win64\<exe>
        real = twinmotion_folder_version(hint_parents[3]) if len(hint_parents) > 3 else None
        found.append({"exe": exe_hint, "version": real or (m.group(1) if m else None), "folder": str(Path(exe_hint).parent)})
    dat = Path(launcher_dat or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Epic",
                                            "UnrealEngineLauncher", "LauncherInstalled.dat"))
    d = _read_json(dat) or {}
    for item in d.get("InstallationList", []):
        loc = item.get("InstallLocation") or ""
        if "twinmotion" in Path(loc).name.lower():
            m = re.search(r"(\d{4}\.\d+)", item.get("AppVersion") or "")
            add(Path(loc), m.group(1) if m else None)
    for root in roots if roots is not None else [os.environ.get("ProgramFiles", r"C:\Program Files")]:
        for base in (Path(root) / "Epic Games", Path(root)):
            if base.is_dir():
                for f in sorted(base.glob("Twinmotion*")):
                    add(f)
    seen, unique = set(), []
    for f in found:
        if f["exe"].lower() not in seen:
            seen.add(f["exe"].lower())
            unique.append(f)
    unique.sort(key=lambda f: [int(x) for x in re.findall(r"\d+", f["version"] or "0")], reverse=True)
    return unique


def _free_gb(path: str) -> float | None:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1024 ** 3
    except OSError:
        return None


def collect(settings: dict | None = None, engine_dir: str | None = None, run=None, launcher_dat: str | None = None,
            program_roots: list[str] | None = None) -> dict:
    """Run every check. run: a test hook, (argv) -> stdout text or None, standing for nvidia-smi / node / docker /..."""
    s = dict(settings if settings is not None else _machine.load())
    if engine_dir:
        s["engine_dir"] = engine_dir
    runner = run or _run
    engine = Path(s["engine_dir"])
    engine_root = engine.parent                               # <...>\UE_5.9 (engine_dir is its Engine folder)
    checks: list[dict] = []
    versions: dict = {}

    # toolkit + plugin
    try:
        root = _machine.webship_root(s)
        tk = uplugin_version(Path(root) / "Plugins" / "WebShip")
        versions["webship_toolkit"] = tk
        checks.append(_check("WebShip toolkit", "ok", f"{root} (version {tk})"))
    except RuntimeError as e:
        root = None
        checks.append(_check("WebShip toolkit", "fail", str(e)))
    ep = engine / "Plugins" / "Marketplace" / "WebShip"
    ev = None
    if (ep / VERSION_FILE).is_file():
        ev = (ep / VERSION_FILE).read_text(encoding="utf-8-sig").strip()
    versions["webship_engine_plugin"] = ev
    if ev:
        stale = versions.get("webship_toolkit") and ev != versions["webship_toolkit"]
        checks.append(_check("WebShip engine plugin", "warn" if stale else "ok",
                             f"{ep} (version {ev})" + (f"; toolkit is {versions['webship_toolkit']}: run Install-WebShip.ps1 -Update" if stale else "")))
    else:
        checks.append(_check("WebShip engine plugin", "warn", f"not installed in {ep} (projects then link the plugin from the toolkit)"))

    # Unreal
    uv = ue_version(engine)
    versions["unreal"] = uv
    py = _machine.engine_python(engine)
    if uv is None:
        checks.append(_check("Unreal Engine", "fail", f"no Engine\\Build\\Build.version in {engine}: install UE 5.9 from the Epic Games Launcher"))
    elif not uv.startswith("5.9"):
        checks.append(_check("Unreal Engine", "fail", f"{uv} in {engine}: WebShip is built for 5.9"))
    else:
        checks.append(_check("Unreal Engine", "ok", f"{uv} ({engine})"))
    checks.append(_check("engine Python", "ok" if py.is_file() else "fail", str(py) if py.is_file() else f"missing {py}"))

    # Twinmotion
    tm = find_twinmotion(s.get("twinmotion_exe"), launcher_dat, program_roots)
    versions["twinmotion"] = tm["version"] if tm else None
    if tm is None:
        checks.append(_check("Twinmotion", "warn", "not found: install Twinmotion %s from the Epic Games Launcher (needed to start from a .tm)" % s["twinmotion_version"]))
    elif tm["version"] not in SUPPORTED_TWINMOTION:
        checks.append(_check("Twinmotion", "warn", f"{tm['version']} ({tm['exe']}): supported versions are {', '.join(SUPPORTED_TWINMOTION)}"))
    elif tm["version"] != s["twinmotion_version"]:
        checks.append(_check("Twinmotion", "ok", f"{tm['version']} ({tm['folder']}); the pinned version for automation is {s['twinmotion_version']}"))
    else:
        checks.append(_check("Twinmotion", "ok", f"{tm['version']} ({tm['folder']})"))
    req = [t for t in all_twinmotion(s.get("twinmotion_exe"), launcher_dat, program_roots) if t["version"] == REQUIRED_TWINMOTION]
    checks.append(_check(f"Twinmotion {REQUIRED_TWINMOTION} (required)", "ok", req[0]["folder"]) if req else
                  _check(f"Twinmotion {REQUIRED_TWINMOTION} (required)", "fail",
                         f"not installed: Install-WebShip.ps1 installs it (Epic Games Launcher > Twinmotion > {REQUIRED_TWINMOTION})"))

    # Blender (optional: only a .blend job needs it) and the WebShip Export add-on in it
    bl = _machine.find_blender(s)
    versions["blender"] = ".".join(map(str, bl["version"])) if bl and bl.get("version") else None
    if bl is None:
        checks.append(_check("Blender", "warn", "not found (4.2 or newer): only a .blend scene needs it. "
                             "Install-WebShip.ps1 installs it (winget BlenderFoundation.Blender), or set blender_exe in machine.json"))
    else:
        checks.append(_check("Blender", "ok", f"{versions['blender'] or '?'} ({bl['exe']}, from {bl['source']})"))
        if bl.get("version"):
            mm = f"{bl['version'][0]}.{bl['version'][1]}"
            ext = Path(os.environ.get("APPDATA", "")) / "Blender Foundation" / "Blender" / mm / "extensions" / "user_default" / "webship_export"
            every = Path(bl["exe"]).parent / mm / "extensions" / "system" / "webship_export"      # installed by an administrator
            if not ext.is_dir() and every.is_dir():
                ext = every
            checks.append(_check("WebShip Export add-on", "ok" if ext.is_dir() else "warn",
                                 str(ext) if ext.is_dir() else "not installed in this Blender (the batch and the intake export "
                                 "without it; the panel button needs it): Install-WebShip.ps1 installs it"))

    # GPU
    gpus = []
    out = runner(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    for line in (out or "").splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) >= 3:
            try:
                gpus.append({"name": f[0], "vram_mb": int(float(f[1])), "driver": f[2]})
            except ValueError:
                pass
    versions["gpu"] = [f"{g['name']} {g['vram_mb']} MB, driver {g['driver']}" for g in gpus]
    if not gpus:
        checks.append(_check("NVIDIA GPU", "fail" if s["role"] == "buildnode" else "warn", "no NVIDIA card or no nvidia-smi: install the NVIDIA driver (RTX card, 8 GB or more)"))
    for g in gpus:
        ok = "RTX" in g["name"].upper() and g["vram_mb"] >= MIN_VRAM_MB
        checks.append(_check("NVIDIA GPU", "ok" if ok else "warn",
                             f"{g['name']}, {g['vram_mb']} MB, driver {g['driver']}" + ("" if ok else " (RTX with 8 GB or more recommended: the bake falls back to the CPU)")))

    # tools
    node_out = runner(["node", "-v"])
    nv = (node_out or "").strip().lstrip("v")
    versions["node"] = nv or None
    try:
        node = tuple(int(x) for x in nv.split(".")[:2])
    except ValueError:
        node = ()
    checks.append(_check("Node.js", "ok", nv) if node >= MIN_NODE else
                  _check("Node.js", "fail", f"{nv or 'not found'}: install Node.js {".".join(map(str, MIN_NODE))} or newer (LTS)"))
    for label, argv, optional_note in (("Git", ["git", "--version"], ""), ("Docker", ["docker", "--version"], "build node only")):
        o = runner(argv)
        v = (o or "").strip().splitlines()[0] if o and o.strip() else ""
        versions[label.lower()] = v or None
        if label == "Docker" and s["role"] != "buildnode":
            if v:
                checks.append(_check(label, "ok", v))
            continue
        checks.append(_check(label, "ok", v) if v else _check(label, "warn" if label == "Git" else "fail", f"not found ({optional_note or 'install it'})"))
    z = _which("7z") or next((p for p in (os.path.join(os.environ.get("ProgramFiles", ""), "7-Zip", "7z.exe"),) if os.path.isfile(p)), None)
    checks.append(_check("7-Zip", "ok", z) if z else _check("7-Zip", "warn", "not found (setup-pc.ps1 needs it to unpack KTX-Software)"))
    chrome = next((p for p in (os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
                               os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
                               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe")) if os.path.isfile(p)), None)
    checks.append(_check("Google Chrome", "ok", chrome) if chrome else _check("Google Chrome", "warn", "not found (export screenshots, plant impostors)"))
    adb = _which("adb")
    checks.append(_check("adb (platform-tools)", "ok", adb) if adb else _check("adb (platform-tools)", "warn", "not found (Quest install; winget Google.PlatformTools)"))

    # viewer tools (setup-pc.ps1)
    if root:
        nm = Path(root) / "Tools" / "three" / "node_modules" / "@gltf-transform"
        checks.append(_check("three.js packages", "ok", "Tools\\three\\node_modules") if nm.is_dir() else
                      _check("three.js packages", "warn", "missing: run Tools\\setup-pc.ps1"))
        gb = None
        try:
            from webship import gpu_bake as gb
        except Exception:                                   # noqa: BLE001 - optional check
            pass
        if gb and gpus:
            try:
                if gb.upstream_fixed(str(engine)):
                    checks.append(_check("GPU Lightmass patch", "ok", "not needed: this engine's plugin has Epic's fix (5.9 CL 61469031+)"))
                elif gb.fixed_build_ready(root, str(engine)):
                    checks.append(_check("GPU Lightmass patch", "ok", "fixed build ready for this engine"))
                elif not gb.engine_plugin_present(str(engine)):
                    checks.append(_check("GPU Lightmass patch", "warn", "the engine's GPU Lightmass plugin is not installed"))
                else:
                    checks.append(_check("GPU Lightmass patch", "warn", "not built yet: built once on the first GPU bake (needs Visual Studio C++ tools), or shipped prebuilt in the toolkit"))
            except Exception as e:                           # noqa: BLE001
                checks.append(_check("GPU Lightmass patch", "warn", f"check failed: {e!r}"))

    # folders + space
    for key in ("data_root", "projects_root"):
        p = s[key]
        free = _free_gb(p)
        if Path(p).is_dir():
            checks.append(_check(key, "ok", p))
        else:
            checks.append(_check(key, "warn", f"{p} does not exist yet"))
        if free is not None:
            checks.append(_check(f"free space ({key})", "ok" if free >= MIN_FREE_GB else "warn",
                                 f"{free:.0f} GB free" + ("" if free >= MIN_FREE_GB else f" (under {MIN_FREE_GB} GB: a bake can fill it)")))
    mdir = Path(s["data_root"]) / "machines"
    checks.append(_check("fleet folder", "ok" if mdir.is_dir() else "warn", str(mdir) if mdir.is_dir() else f"{mdir} does not exist (Install-WebShip.ps1 creates it)"))

    host = socket.gethostname()
    # the machine self-test (Tools/install/Test-WebShipMachine.ps1): the template's scene baked and exported on this PC,
    # its selftest.json under <data_root>/machines/selftest/<computer>. Not run: a WARN; run and failed: a FAIL (this
    # machine cannot take a scene through the pipeline, whatever the lines above say).
    st_file = Path(s["data_root"]) / "machines" / "selftest" / (os.environ.get("COMPUTERNAME") or host) / "selftest.json"
    st = None
    if st_file.is_file():
        try:
            st = json.loads(st_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            st = None
    if st is None:
        versions["selftest"] = None
        checks.append(_check("Machine self-test", "warn", "not run: Tools\\install\\Test-WebShipMachine.ps1 (or Install-WebShip.ps1 -SelfTest) "
                             "bakes and exports the template's scene"))
    else:
        bk = st.get("backend")
        if isinstance(bk, dict) and isinstance(bk.get("bake"), dict):
            bk = bk["bake"]        # self-tests before 0.6.3 stored intake.json's bake_backend whole: {"bake": {...}}
        used = (bk.get("used") if isinstance(bk, dict) else bk) or "?"
        mins = (st.get("steps") or {})
        detail = (f"{st.get('date', '?')}: bake {(mins.get('bake') or {}).get('minutes', '?')} min ({used}), export "
                  f"{(mins.get('export') or {}).get('minutes', '?')} min, WebShip {st.get('webship')}, {st.get('engine')}")
        versions["selftest"] = ("PASS " if st.get("ok") else "FAIL ") + str(st.get("date", ""))[:10]
        checks.append(_check("Machine self-test", "ok", detail) if st.get("ok") else
                      _check("Machine self-test", "fail", detail + "; failed: " + "; ".join(st.get("failed") or ["?"])))
    return {
        "schema": 1, "host": host, "role": s["role"],
        "date": _dt.datetime.now().replace(microsecond=0).isoformat(),
        "ok": all(c["status"] != "fail" for c in checks),
        "versions": versions,
        "paths": {k: s.get(k) for k in ("webship_root", "engine_dir", "twinmotion_exe", "projects_root", "data_root")},
        "pinned_twinmotion": s["twinmotion_version"],
        "checks": checks,
    }


_CSS = ("body{font:14px/1.45 Segoe UI,Arial,sans-serif;margin:24px;color:#1b1f23;background:#fafafa}"
        "h1{font-size:20px;margin:0 0 4px}table{border-collapse:collapse;margin:12px 0;background:#fff}"
        "th,td{border:1px solid #d0d7de;padding:5px 10px;text-align:left;vertical-align:top}th{background:#f0f2f4}"
        ".ok{color:#116329;font-weight:600}.warn{color:#8a5a00;font-weight:600}.fail{color:#b3261e;font-weight:600}"
        ".pass{background:#dafbe1}.failbg{background:#ffebe9}.muted{color:#57606a}code{font-family:Consolas,monospace}")
_LABEL = {"ok": "PASS", "warn": "WARN", "fail": "FAIL"}


def _page(title: str, body: str) -> str:
    return (f"<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"<style>{_CSS}</style></head><body>{body}</body></html>\n")


def to_html(rep: dict) -> str:
    e = html.escape
    rows = "".join(f"<tr><td class=\"{c['status']}\">{_LABEL[c['status']]}</td><td>{e(c['name'])}</td><td>{e(c['detail'])}</td></tr>"
                   for c in rep["checks"])
    vers = "".join(f"<tr><td>{e(k)}</td><td>{e(', '.join(v) if isinstance(v, list) else str(v))}</td></tr>"
                   for k, v in rep["versions"].items() if v)
    paths = "".join(f"<tr><td>{e(k)}</td><td><code>{e(str(v))}</code></td></tr>" for k, v in rep["paths"].items() if v)
    body = (f"<h1>{e(rep['host'])} <span class=\"{'ok' if rep['ok'] else 'fail'}\">{'PASS' if rep['ok'] else 'FAIL'}</span></h1>"
            f"<div class=\"muted\">role {e(rep['role'])}, report of {e(rep['date'])}. <a href=\"index.html\">All machines</a></div>"
            f"<h2>Checks</h2><table><tr><th>State</th><th>Check</th><th>Detail</th></tr>{rows}</table>"
            f"<h2>Versions</h2><table>{vers}</table><h2>Paths</h2><table>{paths}</table>")
    return _page(f"WebShip machine {rep['host']}", body)


def index_html(reports: list[dict]) -> str:
    e = html.escape
    cols = ("webship_toolkit", "webship_engine_plugin", "unreal", "twinmotion", "node", "selftest")
    head = "".join(f"<th>{e(c.replace('_', ' '))}</th>" for c in cols)
    # a column whose versions differ across the fleet is the thing to look at: highlight it
    differs = {c: len({str(r["versions"].get(c)) for r in reports}) > 1 for c in cols}
    rows = []
    for r in sorted(reports, key=lambda r: r["host"].lower()):
        cells = "".join("<td%s>%s</td>" % (' class="warn"' if differs[c] else "", e(str(r["versions"].get(c) or "-")))
                        for c in cols)
        gpu = e("; ".join(r["versions"].get("gpu") or []) or "-")
        fails = sum(c["status"] == "fail" for c in r["checks"])
        warns = sum(c["status"] == "warn" for c in r["checks"])
        rows.append(f"<tr class=\"{'pass' if r['ok'] else 'failbg'}\"><td><a href=\"{e(r['host'])}.html\">{e(r['host'])}</a></td>"
                    f"<td>{'PASS' if r['ok'] else 'FAIL'}</td><td>{e(r['role'])}</td>{cells}<td>{gpu}</td>"
                    f"<td>{fails} fail, {warns} warn</td><td>{e(r['date'])}</td></tr>")
    body = ("<h1>WebShip machines</h1><div class=\"muted\">One row per machine report in this folder. A highlighted version "
            "means the machines do not agree.</div>"
            f"<table><tr><th>Host</th><th>State</th><th>Role</th>{head}<th>GPU</th><th>Checks</th><th>Report of</th></tr>{''.join(rows)}</table>")
    return _page("WebShip machines", body)


def write(rep: dict, machines_dir: str | Path) -> dict:
    """<host>.json + <host>.html, then the index over every <host>.json there. Returns the paths written."""
    d = Path(machines_dir)
    d.mkdir(parents=True, exist_ok=True)
    jp, hp = d / f"{rep['host']}.json", d / f"{rep['host']}.html"
    with open(jp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=2)
        f.write("\n")
    hp.write_text(to_html(rep), encoding="utf-8", newline="\n")
    return {"json": str(jp), "html": str(hp), "index": rebuild_index(d)}


def rebuild_index(machines_dir: str | Path) -> str:
    d = Path(machines_dir)
    reports = []
    for p in sorted(d.glob("*.json")):
        r = _read_json(p)
        if r and "host" in r and "checks" in r and "versions" in r:     # install logs / other json are ignored
            reports.append(r)
    ip = d / "index.html"
    ip.write_text(index_html(reports), encoding="utf-8", newline="\n")
    return str(ip)


def format_text(rep: dict) -> str:
    mark = {"ok": "[ OK ]", "warn": "[WARN]", "fail": "[FAIL]"}
    lines = [f"{mark[c['status']]} {c['name']}: {c['detail']}" for c in rep["checks"]]
    lines.append(f"WEBSHIP_MACHINE_REPORT {'PASS' if rep['ok'] else 'FAIL'} ({rep['host']})")
    return "\n".join(lines)


def run(settings: dict | None = None, engine_dir: str | None = None, data_root: str | None = None) -> tuple[dict, dict]:
    """collect + write under <data_root>\\machines. Returns (report, paths)."""
    s = dict(settings if settings is not None else _machine.load())
    if data_root:
        s["data_root"] = data_root
    rep = collect(s, engine_dir)
    return rep, write(rep, Path(s["data_root"]) / "machines")
