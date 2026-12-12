"""Build the WebXR (WebShip) project template: Tools/template/TP_WebXR_BP (text sources) + the starter map, made by a
headless editor run of make_start_map.py. The result is what Install-WebShip.ps1 copies into <Engine>/../Templates.

    python build_template.py [--out <dir>] [--engine <Engine dir>]

The run needs the WebShip plugin: a junction <out>/Plugins/WebShip -> this repo's plugin, removed afterwards (with
`cmd /c rmdir`, never a recursive delete, which would follow the junction). The template ships no Saved/, Intermediate/,
DerivedDataCache/ or Plugins/ (the plugin comes from the engine). Prints WEBSHIP_TEMPLATE PASS|FAIL; exit 0/1.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SRC = HERE / "TP_WebXR_BP"
NAME = SRC.name
sys.path.insert(0, str(REPO / "Plugins" / "WebShip" / "Content" / "Python"))
from webship import machine  # noqa: E402

STRIP = ("Saved", "Intermediate", "DerivedDataCache", "Plugins", "Binaries")


def _junction(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def _unjunction(link: Path) -> None:
    if link.exists() or link.is_symlink():
        subprocess.run(["cmd", "/c", "rmdir", str(link)], check=True, capture_output=True)


def build(out: Path, engine: Path) -> bool:
    dest = out / NAME
    if dest.exists():
        _unjunction(dest / "Plugins" / "WebShip")          # a failed earlier run may have left it
        shutil.rmtree(dest)
    shutil.copytree(SRC, dest)
    link = dest / "Plugins" / "WebShip"
    _junction(link, REPO / "Plugins" / "WebShip")
    log = out / "build_template.log"
    try:
        cmd = [str(engine / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"), str(dest / f"{NAME}.uproject"),
               "-run=pythonscript", f"-script={HERE / 'make_start_map.py'}", "-unattended", "-nosplash", "-stdout",
               "-NoSound", "-AllowCommandletRendering"]   # the sky material is compiled: needs a renderer
        print("Running:", " ".join(cmd), flush=True)
        with open(log, "w", encoding="utf-8", errors="replace") as f:
            subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=1800)
    finally:
        _unjunction(link)
    text = log.read_text(encoding="utf-8", errors="replace")
    passed = "WEBSHIP_TEMPLATE_MAP PASS" in text
    for line in text.splitlines():
        if "WEBSHIP_TEMPLATE_MAP" in line or "WebShip template:" in line or "Traceback" in line:
            print("  " + line.strip()[:300])
    for d in STRIP:
        p = dest / d
        if p.exists():
            shutil.rmtree(p)
    # the project inherits the LIGHTING choice only: the starter map's play zone, step records and report would
    # otherwise look like facts about the user's scene
    intake = dest / "WebShip" / "intake.json"
    if intake.is_file():
        data = json.loads(intake.read_text(encoding="utf-8"))
        intake.write_text(json.dumps({"lighting": data.get("lighting", {})}, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(dest / "WebShip" / "reports", ignore_errors=True)
    umap = dest / "Content" / "Maps" / "Start.umap"
    ok = passed and umap.is_file()
    print(f"WEBSHIP_TEMPLATE {'PASS' if ok else 'FAIL'}: {dest} (map {'present' if umap.is_file() else 'MISSING'}; log {log})")
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(HERE / "out"))
    ap.add_argument("--engine", default=None)
    a = ap.parse_args(argv)
    engine = Path(a.engine or machine.load()["engine_dir"])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    return 0 if build(out, engine) else 1


if __name__ == "__main__":
    sys.exit(main())
