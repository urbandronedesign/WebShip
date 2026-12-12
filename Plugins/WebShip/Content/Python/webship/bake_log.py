"""Lightmass bake audit: read what a headless bake (ResavePackages -buildlighting, CPU Lightmass) wrote in the editor log.

Pure Python, no Unreal (so tm-step.ps1 can run it with the engine's python.exe, and the tests can too):

    python bake_log.py <ProjectDir> [/Game/Maps/Map]      ->  WEBSHIP_BAKEREPORT PASS ... | WEBSHIP_BAKEREPORT FAIL ...

The PASS line ends with "oracle: N overlap warnings left (names)": the meshes Lightmass warned on that the bake audit
had not turned into a fix or fallback (intake steps.audit.uv_handled, else reports/bake_audit.md), N also in intake
steps.bakereport.oracle_left. It never fails the step: the bake is done, the line is for the next audit.

Why a log reader: the bake step only prints "Success - 0 error(s), 20 warning(s)", yet the log also says which meshes
have overlapping lightmap UVs, how big the atlases are and which ones are low quality. Serre_GRP01, 2026-12-10: five
bakes in one morning, every one "Success", and the 20 warnings were four meshes whose lightmap UVs overlap (Rock_5
14.2%, Rock_3 14.5%, Kids_Game_P7Z 33.3%, Bridge_01 12.5%): dark smears nobody saw until the headset.

parse(text) reads the LAST bake run of a log. Real lines it relies on (all from Serre_GRP01, 2026-12-10; the leading
"[2026.12.10-08.36.37:682][  0]" stamp is stripped, and the end-of-run summary repeats warnings behind "LogInit: Display: "):

  "LogInit: Command Line: ... -run=resavepackages -buildlighting -quality=Production -map=Serre_GRP01 ..."   map, evidence
  "LightingResults: New Page: Lighting Build - 10 déc. 2026, 09:30:47"                                      run start
  "LogStaticLightingSystem: Running Lightmass w/ ImmediateImport mode ENABLED" (5 lines)                       run start
  "LightingResults: <mesh> Lightmap UV are overlapping by 14.2%. Please adjust content - ..."                   uv_warnings kind overlap
  "LightingResults: Warning: <mesh> Object has overlapping UVs."                                               kind overlapping_uvs
  "LightingResults: Warning: <mesh> Object has wrapping UVs."   (UE source text; not seen in Serre)           kind wrapping_uvs
  "LightingResults: Warning: <mesh> Instanced meshes don't yet support unique static lighting for each LOD..."  other_results
  "LogVolumetricLightmapImport:      Indirection Texture 32x32x16 = 0.1Mb" / "BrickData (all levels) 4.4Mb" /
                                     "<Level>   1082 bricks   100.0% (Persistent Level)"                       volumetric
  "LogTexture: Display: Building texture TwoD: /Game/Maps/X_BuiltData.X_BuiltData:HQ_Lightmap0_1 (TFO_AutoDXT, 2048x2048 x1x1x1) ..."
                                     (LQ ones: ...:LQ_Lightmap_0_1 (TFO_DXT1, ...))                            atlases
  "Lightmass on <host>: 5:40 min total, 8.43 sec importing, ... [1087/2779 mappings]. Threads: ..."            lightmass_seconds
  "LogStaticLightingSystem: X_BuiltData storing lightmap data for 1087 meshes in 4 LightmapResourceClusters (...)"  meshes, clusters
  "LogStaticLightingSystem: Illumination: 5:49 min (...)"                                                      fallback time
  "LogStaticLightingSystem: Lightmap texture memory:  14.2 MB (...), 8 textures" / "Shadowmap texture memory: 0.0 MB (...), 0 textures"
  "LogSavePackage: Moving output files for package: /Game/Maps/Serre_GRP01_BuiltData"                           built_package
  "LogInit: Display: Success - 0 error(s), 20 warning(s)"   (or "Failure - ...")                               result, errors, warnings

GPU Lightmass (intake "lighting": {"backend": "gpu"}; webship/gpu_bake.py, Tools/editor/tm_bake_gpu.py) writes none of the
lines above except the saved package and the texture builds: no Swarm, no LightingResults page, no Success/Failure tally.
parse() takes the LAST run of either kind; a GPU run (backend "gpu") is read from the runner's own lines and the plugin's:

  "LogPython: WEBSHIP_GPU_BAKE SETTINGS {...json...}"                                                         gpu.settings
  "LogPython: WEBSHIP_GPU_BAKE START /Game/Maps/X quality Production"                                         run start, map
  "LogGPULightmass: Volumetric lightmap NumTotalBricks = 1082"                                                volumetric bricks
  "LogPython: WEBSHIP_GPU_BAKE BAKED in 312.4 s"                                                              lightmass_seconds
  "LogGPULightmass: Total lighting time: 5:14 min"                                                            gpu.total_seconds
  "LogPython: WEBSHIP_GPU_BAKE STATS {"lightmapped_components": 2660, ...}"                                   meshes_stored
  "LogPython: WEBSHIP_GPU_BAKE SAVED ..." / "LogPython: Error: WEBSHIP_GPU_BAKE FAIL ..."                      result
Fields the GPU log cannot give stay None: errors, warnings (no tally), clusters, lightmap_texture_mb, lightmap_textures,
shadowmap_mb; uv_warnings is empty because GPU Lightmass logs no lightmap UV overlap at all (measured on SUITE_1,
2026-12-11), so the oracle line says "n/a" instead of "0 left".
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime

_STAMP = re.compile(r"^\[(\d{4})\.(\d\d)\.(\d\d)-(\d\d)\.(\d\d)\.(\d\d):(\d+)\]\[[^\]]*\]")
_PREFIX = re.compile(r"^\[[^\]]*\]\[[^\]]*\]")
_RESULT = re.compile(r"\b(Success|Failure) - (\d+) error\(s\), (\d+) warning\(s\)")
_LIGHTMASS_ON = re.compile(r"^Lightmass on [^:]+: ([0-9:.]+) (hours|min|sec) total")
_ILLUM = re.compile(r"Illumination: ([0-9:.]+) (hours|min|sec)")
_STORING = re.compile(r"(\S+?)_BuiltData storing lightmap data for (\d+) meshes in (\d+) LightmapResourceClusters")
_LM_MEM = re.compile(r"Lightmap texture memory:\s*([0-9.]+) MB .*?, (\d+) textures")
_SM_MEM = re.compile(r"Shadowmap texture memory:\s*([0-9.]+) MB")
_TEXTURE = re.compile(r"Building texture TwoD: (\S+?):((?:HQ|LQ)_Lightmap\w*) \((\w+), (\d+)x(\d+)")
_RESULTS = re.compile(r"LightingResults: (?:(?:Warning|Error): )?(.*)$")
_OVERLAP = re.compile(r"^(\S+) Lightmap UV are overlapping by ([0-9.]+)%")
_MESH = re.compile(r"^(/\S+)\s+(.*)$")
_GPU = "WEBSHIP_GPU_BAKE"
_GPU_START = re.compile(r"WEBSHIP_GPU_BAKE START (/\S+)(?: quality (\w+))?")
_GPU_TOTAL = re.compile(r"LogGPULightmass: Total lighting time: ([0-9:.]+) (hours|min|sec)")
_GPU_BRICKS = re.compile(r"LogGPULightmass: Volumetric lightmap NumTotalBricks = (\d+)")
_GPU_BAKED = re.compile(r"WEBSHIP_GPU_BAKE BAKED in ([0-9.]+) s")
_GPU_JSON = re.compile(r"WEBSHIP_GPU_BAKE (SETTINGS|STATS) (\{.*\})\s*$")


def _seconds(val: str, unit: str) -> float | None:
    # "5:40 min" = m:ss, "2:01:04 hours" = h:mm:ss, "8.43 sec" = s (Lightmass FPlatformTime::PrettyTime style)
    try:
        parts = [float(p) for p in val.split(":")]
    except ValueError:
        return None
    mult = {"hours": (3600, 60, 1), "min": (60, 1), "sec": (1,)}[unit]
    if len(parts) > len(mult):
        return None
    mult = mult[len(mult) - len(parts):] if len(parts) < len(mult) else mult
    return sum(p * m for p, m in zip(parts, mult))


def _stamp(line: str) -> datetime | None:
    m = _STAMP.match(line)
    if not m:
        return None
    y, mo, d, h, mi, s, ms = (int(g) for g in m.groups())
    return datetime(y, mo, d, h, mi, s, ms * 1000)


def find_bake_logs(project_dir: str) -> list[str]:
    """Saved/Logs/<Project>.log and <Project>-backup-*.log, newest first (a running or last session overwrites the
    plain name; every earlier session is rotated to a -backup- file, so an old bake survives only there)."""
    project_dir = os.path.normpath(project_dir)
    name = os.path.basename(project_dir)
    for f in os.listdir(project_dir) if os.path.isdir(project_dir) else []:
        if f.endswith(".uproject"):
            name = f[:-len(".uproject")]
            break
    logs = os.path.join(project_dir, "Saved", "Logs")
    if not os.path.isdir(logs):
        return []
    found = [os.path.join(logs, f) for f in os.listdir(logs)
             if f.endswith(".log") and (f == name + ".log" or (f.startswith(name + "-backup-")))]
    return sorted(found, key=os.path.getmtime, reverse=True)


def parse(text: str, map_name: str | None = None) -> dict:
    """Parse the LAST bake run in `text`. Fields (None / empty when the log does not say):

    bake_found       a bake run was seen (Running Lightmass / -buildlighting); everything below is empty when False
    map              map name: argument, else "-map=" of the command line, else <Map>_BuiltData of the storing line
    result           "success" | "failure" | None (no Success/Failure line: the editor died mid-bake)
    errors, warnings counts from "Success - 0 error(s), 20 warning(s)"
    lightmass_seconds, how   Lightmass wall time and where it came from: the "Lightmass on <host>: 5:40 min total" line
                      (largest when several agents report), else the "Illumination: 5:49 min" line, else the log
                      timestamps from "Running Lightmass" to "storing lightmap data"
    meshes_stored, clusters  "storing lightmap data for 1087 meshes in 4 LightmapResourceClusters"
    lightmap_texture_mb, lightmap_textures, shadowmap_mb   the two "texture memory" lines
    built_package    "/Game/Maps/Serre_GRP01_BuiltData" (the saved package), for built_data_size()
    atlases          [{name, kind HQ|LQ, format, w, h}] one per built lightmap texture, deduplicated by name
    volumetric       {bricks (all levels), brick_data_mb, indirection ("32x32x16"), indirection_mb}
    uv_warnings      [{mesh (full path), mesh_name, overlap_pct, kind overlap|overlapping_uvs|wrapping_uvs|other,
                      message}] deduplicated per (mesh, kind, pct): the engine logs every line several times, and the
                      same mesh reports one overlap % per component that uses it (Rock_5: 1.1, 1.6, 1.9 and 14.2 in
                      one run), so a mesh can have several entries
    other_results    the remaining LightingResults lines ({mesh, message}), deduplicated
    lines_scanned    lines in the run
    """
    out: dict = {"bake_found": False, "map": map_name, "result": None, "errors": None, "warnings": None,
                 "lightmass_seconds": None, "how": None, "meshes_stored": None, "clusters": None,
                 "lightmap_texture_mb": None, "lightmap_textures": None, "shadowmap_mb": None,
                 "built_package": None, "atlases": [], "volumetric": {}, "uv_warnings": [],
                 "other_results": [], "lines_scanned": 0, "backend": None, "gpu": None}
    lines = text.splitlines()
    anchor = next((i for i in range(len(lines) - 1, -1, -1) if "Running Lightmass w/" in lines[i]), None)
    gpu = next((i for i in range(len(lines) - 1, -1, -1) if _GPU_START.search(lines[i])), None)
    cpu_cmd = next((i for i in range(len(lines) - 1, -1, -1) if "-buildlighting" in lines[i]), None)
    if gpu is not None and gpu > max(x for x in (anchor, cpu_cmd, -1) if x is not None):
        return _parse_gpu(lines, gpu, out)
    out["backend"] = "cpu"
    if anchor is None:
        # a bake that died before Lightmass started still says what it was asked to do
        cmd = next((i for i in range(len(lines) - 1, -1, -1) if "-buildlighting" in lines[i]), None)
        if cmd is None:
            return out
        start = cmd
        m = re.search(r"-map=(\S+)", lines[cmd])
        out["map"] = out["map"] or (m.group(1) if m else None)
    else:
        while anchor > 0 and "Running Lightmass w/" in lines[anchor - 1]:
            anchor -= 1
        pages = [i for i in range(anchor) if "LightingResults: New Page: Lighting Build" in lines[i]]
        start = pages[-1] if pages else anchor
    out["bake_found"] = True
    run = lines[start:]
    out["lines_scanned"] = len(run)
    for ln in lines[:start]:     # the command line is far above the run start
        m = re.search(r"-buildlighting.*?-map=(\S+)", ln)
        if m:
            out["map"] = out["map"] or m.group(1)
    t_start = t_stored = None
    lm_times: list[float] = []
    illum: float | None = None
    bricks = 0
    seen_atlas: set[str] = set()
    seen_uv: set[tuple] = set()
    seen_other: set[tuple] = set()
    for raw in run:
        line = _PREFIX.sub("", raw, count=1).strip()
        if "Running Lightmass w/" in line and t_start is None:
            t_start = _stamp(raw)
        m = _LIGHTMASS_ON.match(line)
        if m:
            s = _seconds(m.group(1), m.group(2))
            if s is not None:
                lm_times.append(s)
            continue
        m = _ILLUM.search(line)
        if m and "Illumination:" in line and "LogStaticLightingSystem" in line:
            illum = _seconds(m.group(1), m.group(2))
            continue
        m = _STORING.search(line)
        if m:
            out["map"] = out["map"] or m.group(1)
            out["meshes_stored"], out["clusters"] = int(m.group(2)), int(m.group(3))
            t_stored = _stamp(raw)
            continue
        m = _LM_MEM.search(line)
        if m:
            out["lightmap_texture_mb"], out["lightmap_textures"] = float(m.group(1)), int(m.group(2))
            continue
        m = _SM_MEM.search(line)
        if m:
            out["shadowmap_mb"] = float(m.group(1))
            continue
        m = _TEXTURE.search(line)
        if m and m.group(2) not in seen_atlas:
            seen_atlas.add(m.group(2))
            out["atlases"].append({"name": m.group(2), "kind": m.group(2)[:2], "format": m.group(3),
                                   "w": int(m.group(4)), "h": int(m.group(5))})
            continue
        if "LogVolumetricLightmapImport" in line:
            v = out["volumetric"]
            m = re.search(r"Indirection Texture (\d+x\d+x\d+) = ([0-9.]+)Mb", line)
            if m:
                v["indirection"], v["indirection_mb"] = m.group(1), float(m.group(2))
            m = re.search(r"BrickData \(all levels\) ([0-9.]+)Mb", line)
            if m:
                v["brick_data_mb"] = float(m.group(1))
            m = re.search(r"\s(\d+) bricks\s", line)
            if m:
                bricks += int(m.group(1))
                v["bricks"] = bricks
            continue
        m = re.search(r"Moving output files for package: (/Game/\S+_BuiltData)\s*$", line)
        if m:
            out["built_package"] = m.group(1)
            continue
        m = _RESULT.search(line)
        if m:
            out["result"] = m.group(1).lower()
            out["errors"], out["warnings"] = int(m.group(2)), int(m.group(3))
            continue
        m = _RESULTS.search(line)
        if m and not m.group(1).startswith("New Page"):
            body = m.group(1)
            ov = _OVERLAP.match(body)
            if ov:
                mesh, pct, kind, msg = ov.group(1), float(ov.group(2)), "overlap", body
            else:
                mm = _MESH.match(body)
                mesh, msg = (mm.group(1), mm.group(2)) if mm else ("", body)
                pct = None
                low = msg.lower()
                kind = ("overlapping_uvs" if "overlapping uvs" in low else
                        "wrapping_uvs" if "wrapping uvs" in low else "other")
            if kind == "other":
                key = (mesh, msg)
                if key not in seen_other:
                    seen_other.add(key)
                    out["other_results"].append({"mesh": mesh, "message": msg})
                continue
            key = (mesh, kind, pct)
            if key not in seen_uv:
                seen_uv.add(key)
                out["uv_warnings"].append({"mesh": mesh, "mesh_name": mesh.rsplit(".", 1)[-1].rsplit("/", 1)[-1],
                                           "overlap_pct": pct, "kind": kind, "message": msg})
    if lm_times:
        out["lightmass_seconds"], out["how"] = max(lm_times), "the 'Lightmass on <host>: ... total' line"
    elif illum is not None:
        out["lightmass_seconds"], out["how"] = illum, "the 'Illumination:' line"
    elif t_start and t_stored:
        out["lightmass_seconds"] = (t_stored - t_start).total_seconds()
        out["how"] = "log timestamps, 'Running Lightmass' to 'storing lightmap data'"
    return out


def _parse_gpu(lines: list[str], start: int, out: dict) -> dict:
    """The GPU Lightmass run that starts at lines[start] (its START line; the SETTINGS line just above belongs to it).
    Same shape as a CPU run; what this log cannot say stays None (see the module docstring)."""
    # the runner logs SETTINGS just before launch(); the plugin's own setup lines come between it and START
    for i in range(start - 1, max(start - 200, -1), -1):
        if _GPU + " SETTINGS" in lines[i]:
            start = i
            break
        if _GPU_START.search(lines[i]) or "-buildlighting" in lines[i]:
            break
    run = lines[start:]
    out.update({"bake_found": True, "backend": "gpu", "lines_scanned": len(run),
                "gpu": {"settings": None, "quality": None, "total_seconds": None, "stats": None, "fail": None}})
    g = out["gpu"]
    seen_atlas: set[str] = set()
    for raw in run:
        line = _PREFIX.sub("", raw, count=1).strip()
        m = _GPU_JSON.search(line)
        if m:
            try:
                data = json.loads(m.group(2))
            except ValueError:
                data = None
            g["settings" if m.group(1) == "SETTINGS" else "stats"] = data
            if m.group(1) == "STATS" and data:
                out["meshes_stored"] = data.get("lightmapped_components")
            continue
        m = _GPU_START.search(line)
        if m:
            out["map"] = out["map"] or m.group(1).rsplit("/", 1)[-1]
            g["quality"] = m.group(2)
            continue
        m = _GPU_BAKED.search(line)
        if m:
            out["lightmass_seconds"], out["how"] = float(m.group(1)), "the runner's 'BAKED in' line (launch to 100 %)"
            continue
        m = _GPU_TOTAL.search(line)
        if m:
            g["total_seconds"] = _seconds(m.group(1), m.group(2))
            continue
        m = _GPU_BRICKS.search(line)
        if m:
            out["volumetric"]["bricks"] = int(m.group(1))
            continue
        if _GPU + " SAVED" in line:
            out["result"] = "success"
            continue
        if _GPU + " FAIL" in line:
            out["result"] = "failure"
            g["fail"] = line.split(_GPU + " FAIL", 1)[1].strip()[:400]
            continue
        m = _TEXTURE.search(line)
        if m and m.group(2) not in seen_atlas:
            seen_atlas.add(m.group(2))
            out["atlases"].append({"name": m.group(2), "kind": m.group(2)[:2], "format": m.group(3),
                                   "w": int(m.group(4)), "h": int(m.group(5))})
            continue
        m = re.search(r"Moving output files for package: (/Game/\S+_BuiltData)\s*$", line)
        if m:
            out["built_package"] = m.group(1)
    if out["lightmass_seconds"] is None and g["total_seconds"] is not None:
        out["lightmass_seconds"], out["how"] = g["total_seconds"], "the 'LogGPULightmass: Total lighting time' line"
    return out


def run_map(text: str) -> str | None:
    """Map name of the LAST bake run in a log, either backend: "-buildlighting ... -map=X" (CPU) or the GPU runner's
    "WEBSHIP_GPU_BAKE START /Game/.../X" line, whichever comes later."""
    last, where = None, -1
    for m in re.finditer(r"-buildlighting.*?-map=(\S+)", text):
        if m.start() > where:
            last, where = m.group(1), m.start()
    for m in _GPU_START.finditer(text):
        if m.start() > where:
            last, where = m.group(1).rsplit("/", 1)[-1], m.start()
    return last


def find_run(project_dir: str, map_name: str) -> tuple[dict, str] | None:
    """(parse(text), log path) for the newest log whose LAST bake run was asked for -map=<map_name>, else None.
    report() takes the newest log with ANY bake; the test bake (webship.testbake) needs its own copy's run even when a
    later session baked another map: Serre_GRP01, 2026-12-11: the ship-map bake and the _TestBake bake share one project
    log folder, each editor session rotating the one before to a -backup- file."""
    for path in find_bake_logs(project_dir):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if run_map(text) == map_name:
            p = parse(text, map_name)
            if p["bake_found"]:
                return p, path
    return None


def built_data_size(project_dir: str, map_path: str) -> int | None:
    """Bytes of Content/<map folder>/<Map>_BuiltData.uasset (map_path "/Game/Maps/X" or the "..._BuiltData" package):
    the baked lighting asset that ships with the map (Serre_GRP01, 2026-12-10: 59.8 MB)."""
    if not map_path or not map_path.startswith("/Game/"):
        return None
    pkg = map_path if map_path.endswith("_BuiltData") else map_path + "_BuiltData"
    path = os.path.join(project_dir, "Content", *pkg[len("/Game/"):].split("/")) + ".uasset"
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def _dur(sec: float | None) -> str:
    if sec is None:
        return "unknown"
    sec = int(round(sec))
    return f"{sec // 3600}h {sec % 3600 // 60}m {sec % 60}s" if sec >= 3600 else f"{sec // 60}m {sec % 60:02d}s"


def _mb(n: float | None) -> str:
    return "unknown" if n is None else f"{n:.1f} MB"


def _choice_line(c: dict | None) -> str:
    """The backend choice tm-step recorded (intake.json "bake_backend" "bake", gpu_bake.record_backend): what was asked,
    what was picked and why, and the GPU failure a CPU fallback came from."""
    if not c:
        return "- Backend choice: not recorded (a bake from the editor, or before GPU first)"
    s = f"- Backend choice: requested {c.get('requested', '?')}, chose {str(c.get('chosen', '?')).upper()}"
    s += f" ({c['reason']})" if c.get("reason") else ""
    if c.get("fallback"):
        s += f"; the GPU bake failed ({c['fallback']}), so CPU Lightmass baked it"
    return s


def to_markdown(parsed: dict, built_bytes: int | None = None) -> str:
    p = parsed
    res = {"success": "Success", "failure": "FAILURE", None: "no result line (the editor stopped before the end)"}[p["result"]]
    lines = [f"# Bake report: {p['map'] or 'unknown map'}", "",
             f"**{res}**" + (f": {p['errors']} error(s), {p['warnings']} warning(s)" if p["result"] and p["errors"] is not None
                             else " (GPU Lightmass keeps no error / warning tally)" if p["result"] else ""), "",
             f"- Backend: {'GPU Lightmass' if p.get('backend') == 'gpu' else 'CPU Lightmass'}"
             + (f", quality {p['gpu']['quality']}" if p.get("gpu") and p["gpu"].get("quality") else ""),
             _choice_line(p.get("backend_choice")),
             f"- Lightmass time: {_dur(p['lightmass_seconds'])}" + (f" (from {p['how']})" if p["how"] else ""),
             f"- Lit meshes: {p['meshes_stored'] if p['meshes_stored'] is not None else 'unknown'}"
             + (f" in {p['clusters'] if p['clusters'] is not None else 'unknown'} lightmap resource clusters"
                if p.get("backend") != "gpu" else " (components with a built lightmap after the bake)"),
             (f"- Lightmap texture memory: {_mb(p['lightmap_texture_mb'])} streamed in {p['lightmap_textures']} textures; "
              f"shadowmap {_mb(p['shadowmap_mb'])}") if p.get("backend") != "gpu" else
             "- Lightmap texture memory: not logged by GPU Lightmass (the atlases are listed below)",
             f"- BuiltData asset on disk: {_mb(built_bytes / 2**20) if built_bytes else 'not found'}", "",
             "## Lightmap atlases", ""]
    if p["atlases"]:
        lines += ["| Atlas | Kind | Format | Size |", "| --- | --- | --- | --- |"]
        lines += [f"| {a['name']} | {a['kind']} | {a['format']} | {a['w']}x{a['h']} |"
                  for a in sorted(p["atlases"], key=lambda a: (a["kind"], a["name"]))]
    else:
        lines.append("none logged")
    v = p["volumetric"]
    lines += ["", "## Volumetric lightmap", "",
              (f"{v.get('bricks', '?')} bricks, brick data {v.get('brick_data_mb', '?')} MB, indirection texture "
               f"{v.get('indirection', '?')} ({v.get('indirection_mb', '?')} MB)") if v else "none logged", "",
              "## Lightmap UV warnings", ""]
    # one row per mesh and kind: the worst overlap, and how many other values the engine logged for it
    rows: dict[tuple, dict] = {}
    measured = {w["mesh"] for w in p["uv_warnings"] if w["kind"] == "overlap"}
    for w in p["uv_warnings"]:
        if w["kind"] == "overlapping_uvs" and w["mesh"] in measured:
            continue   # the bare "Object has overlapping UVs" twin of a measured "overlapping by N%" line
        r = rows.setdefault((w["mesh"], w["kind"]), {"w": w, "pcts": []})
        if w["overlap_pct"] is not None:
            r["pcts"].append(w["overlap_pct"])
    if rows:
        lines += ["| Mesh | Kind | Overlap % | Other values |", "| --- | --- | --- | --- |"]
        order = sorted(rows.values(), key=lambda r: (-(max(r["pcts"]) if r["pcts"] else -1), r["w"]["mesh_name"]))
        for r in order:
            w, pcts = r["w"], sorted(r["pcts"], reverse=True)
            lines.append(f"| {w['mesh_name']} | {w['kind']} | {pcts[0] if pcts else '-'} | "
                         f"{', '.join(str(x) for x in pcts[1:]) or '-'} |")
    elif p.get("backend") == "gpu":
        lines.append("n/a: GPU Lightmass logs no lightmap UV overlap warnings (the bake audit's own UV rules still apply)")
    else:
        lines.append("none")
    lines += ["", "## Other lighting results", ""]
    lines += [f"- {o['mesh'].rsplit('.', 1)[-1] + ': ' if o['mesh'] else ''}{o['message']}" for o in p["other_results"]] or ["none"]
    lines += ["", "## What this means", ""]
    worst = max((w["overlap_pct"] for w in p["uv_warnings"] if w["overlap_pct"] is not None), default=None)
    notes = []
    if p.get("backend") == "gpu" and not rows:
        notes.append("GPU Lightmass does not report lightmap UV problems: judge them from the bake audit and the lightmap "
                     "score (bake_quality.md), not from this report.")
    elif rows:
        notes.append(f"{len({k[0] for k in rows})} mesh(es) have lightmap UVs that overlap"
                     + (f" (worst {worst}%)" if worst is not None else "")
                     + ": the overlapped faces share lightmap texels, so they show dark or smeared patches. Fix their "
                       "lightmap UVs (regenerate the lightmap UV channel or lower their lightmap resolution), then bake again.")
    else:
        notes.append("No lightmap UV problems were logged.")
    if any(a["kind"] == "LQ" for a in p["atlases"]):
        notes.append("The bake also produced low-quality (LQ) lightmaps: that is the set mobile and Android builds use, "
                     "so the Quest APK shows simpler lighting than the editor and web build.")
    if p["result"] != "success":
        notes.append("The bake did not finish cleanly: read the editor log before trusting the lighting.")
    elif p["lightmass_seconds"] is not None and p["lightmass_seconds"] > 3600:
        notes.append("This bake took over an hour; lower the quality or the lightmap resolution of big meshes to iterate faster.")
    lines += notes
    return "\n".join(lines) + "\n"


def _intake(project_dir: str) -> dict:
    """intake.json, {} when there is none. utf-8-sig: a file saved by Windows PowerShell 5.1 starts with a BOM
    (Serre_GRP01's did on 2026-12-11), which plain utf-8 json.load rejects. A file that exists but does not parse
    RAISES: report() rewrites intake.json, and reading it as {} would have replaced every step's record with
    bake_last alone."""
    path = os.path.join(project_dir, "WebShip", "intake.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        try:
            return json.load(f)
        except ValueError as e:
            raise ValueError(f"{path} does not parse ({e}): not rewritten, fix it first") from e


# ------------------------------------------------------------------------------------------------ the oracle line
# The engine is the oracle the audit is held against (step 3e, Docs/notes/bake-audit-spike-2026-12-11.md): after a
# bake, every mesh Lightmass warned "overlapping" on that the audit did NOT turn into a fix or a fallback is a miss to
# study in the next audit. Serre_GRP01, 2026-12-11: the four original warnings were gone, and four new ones were all
# misses (DishCabinet01Washer and Cabinet_028 "information" rows, Kitchen_Trolley_MHP under every UV limit, Rock_5's
# untouched LOD1-3), which only a manual read of bake_report.md against bake_audit.md showed.
_NOT_HANDLED = ("information", "none possible (instanced)")


def audit_handled_from_md(text: str) -> set:
    """Mesh names bake_audit.md shows a fix or fallback for: a table row (| Actor | Mesh | Rule | Why | Lightmap texels
    | Action |) whose Action is not "information" / "none possible (instanced)" and whose Rule is not "(fail)" (not
    fixed: fix in the source). The report is the POST-fix one, so a mesh a fix cleared has no row left: prefer intake
    steps.audit.uv_handled (bake_rules.uv_handled), which tm_audit records; this is the fallback for older runs."""
    out = set()
    for line in text.splitlines():
        if not line.startswith("| ") or line.startswith("| Actor |") or line.startswith("| ---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6:
            continue
        mesh, rule, action = cells[1], cells[2], cells[-1]
        if action and action not in _NOT_HANDLED and "(fail)" not in rule:
            out.add(mesh)
    return out


def oracle_left(uv_warnings: list, handled) -> list:
    """[(mesh_name, worst %)] of the engine's lightmap UV warnings (overlap, overlapping / wrapping UVs) on meshes NOT in
    `handled` (mesh names), worst first (None, a bare "Object has overlapping UVs", last)."""
    worst: dict = {}
    for w in uv_warnings:
        if w["kind"] not in ("overlap", "overlapping_uvs", "wrapping_uvs") or w["mesh_name"] in handled:
            continue
        p = w["overlap_pct"]
        cur = worst.get(w["mesh_name"], -1.0)
        worst[w["mesh_name"]] = max(cur, p if p is not None else -1.0)
    return [(m, None if v < 0 else v) for m, v in sorted(worst.items(), key=lambda kv: (-kv[1], kv[0]))]


def audit_handled(project_dir: str, intake: dict) -> tuple:
    """(handled mesh names, where from): intake steps.audit.uv_handled, else reports/bake_audit.md, else nothing."""
    a = (intake.get("steps") or {}).get("audit") or {}
    if isinstance(a.get("uv_handled"), list):
        return set(a["uv_handled"]), "intake steps.audit"
    md = os.path.join(project_dir, "WebShip", "reports", "bake_audit.md")
    if os.path.exists(md):
        with open(md, encoding="utf-8-sig", errors="replace") as f:
            return audit_handled_from_md(f.read()), "reports/bake_audit.md"
    return set(), "no audit"


ORACLE_NA = "oracle: n/a (GPU Lightmass logs no overlap warnings)"


def oracle_text(left: list | None) -> str:
    if left is None:                 # a GPU Lightmass bake: no engine warnings to hold the audit against
        return ORACLE_NA
    names = ", ".join(f"{m} {p}%" if p is not None else m for m, p in left)
    return f"oracle: {len(left)} overlap warnings left" + (f" ({names})" if left else "")


def report(project_dir: str, map_path: str | None = None) -> dict:
    """Newest log that holds a bake -> parse -> <project>/WebShip/reports/bake_report.md + intake.json "bake_last" and
    "steps"."bakereport" (oracle_left: how many meshes the engine warned on that the audit did not handle, oracle_names,
    oracle_source; see oracle_left / audit_handled).
    Same folder and file style as intake.write_report/save_intake, written here because intake.py imports unreal.
    Raises FileNotFoundError when no log holds a bake."""
    project_dir = os.path.normpath(project_dir)
    intake = _intake(project_dir)
    map_path = map_path or intake.get("ship_map") or intake.get("map")
    parsed = log = None
    for path in find_bake_logs(project_dir):
        with open(path, encoding="utf-8", errors="replace") as f:
            p = parse(f.read(), map_path.rsplit("/", 1)[-1] if map_path else None)
        if p["bake_found"]:
            parsed, log = p, path
            break
    if parsed is None:
        raise FileNotFoundError(f"no bake run in the logs under {os.path.join(project_dir, 'Saved', 'Logs')} "
                                "(run the bake step first)")
    # what tm-step chose and what actually baked (gpu_bake.record_backend), when it is this log's backend: a choice
    # recorded for another run (an editor bake since) would explain the wrong bake
    choice = (intake.get("bake_backend") or {}).get("bake")
    parsed["backend_choice"] = choice if choice and choice.get("used") == (parsed.get("backend") or "cpu") else None
    built = built_data_size(project_dir, parsed["built_package"] or map_path or "")
    parsed["built_data_bytes"] = built
    parsed["log"] = log
    folder = os.path.join(project_dir, "WebShip", "reports")
    os.makedirs(folder, exist_ok=True)
    parsed["report"] = os.path.join(folder, "bake_report.md")
    with open(parsed["report"], "w", encoding="utf-8") as f:
        f.write(to_markdown(parsed, built))
    worst = max((w["overlap_pct"] for w in parsed["uv_warnings"] if w["overlap_pct"] is not None), default=None)
    intake["bake_last"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "log": os.path.basename(log),
                           "result": parsed["result"], "errors": parsed["errors"], "warnings": parsed["warnings"],
                           "lightmass_seconds": parsed["lightmass_seconds"], "meshes": parsed["meshes_stored"],
                           "lightmap_mb": parsed["lightmap_texture_mb"], "built_data_bytes": built,
                           "uv_meshes": len({w["mesh"] for w in parsed["uv_warnings"]}), "worst_overlap_pct": worst,
                           "report": parsed["report"], "backend": parsed.get("backend") or "cpu",
                           "backend_choice": parsed["backend_choice"]}
    if parsed.get("backend") == "gpu":
        # no overlap warnings in a GPU Lightmass log at all (not "none found"): the oracle is unavailable, so it is
        # recorded as None / "n/a", never as 0 left (a 0 would read as "the audit caught everything")
        parsed["oracle_left"], parsed["oracle_source"] = None, "n/a"
        intake.setdefault("steps", {})["bakereport"] = {
            "done": time.strftime("%Y-%m-%d %H:%M"), "oracle_left": None, "oracle_names": [], "oracle_source": "n/a"}
    else:
        handled, source = audit_handled(project_dir, intake)
        left = oracle_left(parsed["uv_warnings"], handled)
        parsed["oracle_left"], parsed["oracle_source"] = left, source
        intake.setdefault("steps", {})["bakereport"] = {
            "done": time.strftime("%Y-%m-%d %H:%M"), "oracle_left": len(left), "oracle_names": [m for m, _p in left],
            "oracle_source": source}
    os.makedirs(os.path.join(project_dir, "WebShip"), exist_ok=True)
    with open(os.path.join(project_dir, "WebShip", "intake.json"), "w", encoding="utf-8") as f:
        json.dump(intake, f, indent=2)
        f.write("\n")
    return parsed


def _main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    try:
        r = report(os.path.abspath(argv[0]), argv[1] if len(argv) > 1 else None)
    except Exception as e:  # the tag line is what tm-step.ps1 and a person read
        print(f"WEBSHIP_BAKEREPORT FAIL {e}")
        return 1
    n_mesh = len({w["mesh"] for w in r["uv_warnings"]})
    # the oracle part is for the NEXT audit: the bake is done, so it never turns the line into a FAIL
    print(f"WEBSHIP_BAKEREPORT PASS {r['result'] or 'no result line'}, "
          f"{'GPU ' if r.get('backend') == 'gpu' else ''}Lightmass {_dur(r['lightmass_seconds'])}, "
          f"{r['meshes_stored']} meshes, {len(r['atlases'])} atlases, {n_mesh} mesh(es) with UV warnings; "
          f"{oracle_text(r['oracle_left'])} [audit: {r['oracle_source']}] report: {r['report']}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
