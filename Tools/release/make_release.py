"""Build the WebShip release zips (the steps of the 0.2.0 / 0.3.0 releases, made repeatable).

    python Tools/release/make_release.py --out <empty dir> [--engine <Engine dir>] [--skip-build]

1. RunUAT BuildPlugin for Plugins/WebShip and Plugins/WebShipXR (Win64 editor binaries), into <out>/build/.
2. The WebXR project template, built by Tools/template/build_template.py into <out>/build/template/.
3. Three zips in <out>/, named from the plugin's VersionName and the engine version:
   - WebShip-<v>-UE<e>-Toolkit.zip: `git archive HEAD` of the repo under WebShip/, both plugins' compiled
     Binaries/Win64 (the DLL and UnrealEditor.modules only), and Templates/TP_WebXR_BP (what Install-WebShip.ps1
     copies into the engine). Tracked files only: nothing private or uncommitted travels.
   - WebShip-<v>-UE<e>.zip and WebShipXR-<v>-UE<e>.zip: the tracked plugin files + compiled Binaries.
4. The setup window's files (SETUP_FILES) in <out>/. Upload them with the zips: WebShip-Setup.cmd, downloaded alone, fetches the
   other three from the latest release.
5. SHA-256 of each file in <out>/SHA256SUMS.txt; a list of what changed against the previous release's zips is left
   to the person writing the notes.

The working tree must be clean (a release is a commit). BuildPlugin leaves Plugins/WebShip/Config/FilterPlugin.ini:
it is removed again. Prints WEBSHIP_RELEASE PASS|FAIL.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "Plugins" / "WebShip" / "Content" / "Python"))
from webship import machine  # noqa: E402

PLUGINS = ("WebShip", "WebShipXR")
SETUP_FILES = ("WebShip-Setup.cmd", "WebShip-Setup.ps1", "Clean-WebShip.ps1", "Get-WebShip.ps1")      # Tools/install; release assets
BINARIES = ("UnrealEditor.modules",)          # + every *.dll


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=True).stdout


def engine_version(engine: Path) -> str:
    b = json.loads((engine / "Build" / "Build.version").read_text(encoding="utf-8-sig"))
    return f"{b['MajorVersion']}.{b['MinorVersion']}.{b['PatchVersion']}"


def plugin_version() -> str:
    return json.loads((REPO / "Plugins" / "WebShip" / "WebShip.uplugin").read_text(encoding="utf-8-sig"))["VersionName"]


def build_plugins(engine: Path, build: Path) -> None:
    uat = engine / "Build" / "BatchFiles" / "RunUAT.bat"
    for p in PLUGINS:
        dest = build / p
        if dest.exists():
            shutil.rmtree(dest)
        log = build / f"build_{p}.log"
        cmd = [str(uat), "BuildPlugin", f"-Plugin={REPO / 'Plugins' / p / (p + '.uplugin')}", f"-Package={dest}",
               "-HostPlatforms=Win64", "-TargetPlatforms=Win64", "-Rocket"]
        print("Building", p, "(log", log, ")", flush=True)
        with open(log, "w", encoding="utf-8", errors="replace") as f:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
        if rc != 0:
            raise RuntimeError(f"BuildPlugin {p} failed (exit {rc}): see {log}")
    leftover = REPO / "Plugins" / "WebShip" / "Config"
    if leftover.exists() and not git("ls-files", "Plugins/WebShip/Config").strip():
        shutil.rmtree(leftover)                         # BuildPlugin's FilterPlugin.ini, not ours


def binaries(build: Path, plugin: str) -> dict[str, Path]:
    d = build / plugin / "Binaries" / "Win64"
    found = {f"{plugin}/Binaries/Win64/{f.name}": f for f in d.iterdir()
             if f.suffix.lower() == ".dll" or f.name in BINARIES}
    if not any(k.endswith(".dll") for k in found):
        raise RuntimeError(f"no compiled DLL in {d}")
    return found


def private_hits(path: Path) -> list[str]:
    """Entries of a release zip that carry this machine's home folder or Windows user name (names or bytes, UTF-8 or
    UTF-16, any case). The compiled DLLs embed the source paths of the BUILD folder (__FILE__ in checks and logs): a
    0.6.0 build under %TEMP% put C:\\Users\\<user>\\... into both DLLs, caught here by hand. Build under a neutral folder
    (E:\\WebShipData\\release\\<version>, as 0.5.0 was)."""
    needles = []
    for n in {str(Path.home()), os.environ.get("USERNAME", "")}:
        if n and len(n) >= 3:
            for v in {n, n.replace("\\", "/")}:
                needles += [v.lower().encode("utf-8"), v.lower().encode("utf-16-le")]
    hits = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            data = info.filename.lower().encode("utf-8") + b"\n" + (z.read(info) if not info.is_dir() else b"").lower()
            if any(x in data for x in needles):
                hits.append(info.filename)
    return hits


def write_zip(path: Path, entries: dict[str, bytes | Path]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for arc in sorted(entries):
            v = entries[arc]
            if isinstance(v, Path):
                z.write(v, arc)
            else:
                z.writestr(arc, v)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--skip-build", action="store_true", help="reuse <out>/build (plugins and template already built)")
    a = ap.parse_args(argv)
    engine = Path(a.engine or machine.load()["engine_dir"])
    out = Path(a.out)
    build = out / "build"
    build.mkdir(parents=True, exist_ok=True)
    if git("status", "--porcelain").strip():
        print("WEBSHIP_RELEASE FAIL: the working tree has uncommitted changes (a release is a commit)")
        return 1
    v, e = plugin_version(), engine_version(engine)
    tag = f"{v}-UE{e}"
    print(f"Release {tag} from {git('rev-parse', '--short', 'HEAD').decode().strip()}")

    if not a.skip_build:
        build_plugins(engine, build)
        rc = subprocess.run([sys.executable, str(REPO / "Tools" / "template" / "build_template.py"),
                             "--out", str(build / "template"), "--engine", str(engine)]).returncode
        if rc != 0:
            print("WEBSHIP_RELEASE FAIL: template build")
            return 1
    template = build / "template" / "TP_WebXR_BP"
    if not (template / "Content" / "Maps" / "Start.umap").is_file():
        print(f"WEBSHIP_RELEASE FAIL: no built template in {template}")
        return 1

    src = zipfile.ZipFile(io.BytesIO(git("archive", "--format=zip", "--prefix=WebShip/", "HEAD")))
    tracked = {n: src.read(n) for n in src.namelist() if not n.endswith("/")}

    zips = {}
    for p in PLUGINS:                                   # plugin-only zips
        ent: dict = {n[len("WebShip/Plugins/"):]: b for n, b in tracked.items() if n.startswith(f"WebShip/Plugins/{p}/")}
        ent.update(binaries(build, p))
        zips[f"{p}-{tag}.zip"] = ent
    kit: dict = dict(tracked)                           # the toolkit
    for p in PLUGINS:
        kit.update({f"WebShip/Plugins/{k}": f for k, f in binaries(build, p).items()})
    for f in template.rglob("*"):
        if f.is_file():
            kit[f"WebShip/Templates/TP_WebXR_BP/{f.relative_to(template).as_posix()}"] = f
    zips[f"WebShip-{tag}-Toolkit.zip"] = kit

    sums = []
    leaks = []
    for name, ent in zips.items():
        path = out / name
        write_zip(path, ent)
        leaks += [f"{name}: {h}" for h in private_hits(path)]
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        sums.append(f"{h}  {name}")
        print(f"  {name}: {path.stat().st_size / 1e6:.1f} MB, {len(ent)} files, sha256 {h[:16]}")
    for name in SETUP_FILES:                            # Windows line ends: cmd.exe misreads a .cmd without them
        data = tracked[f"WebShip/Tools/install/{name}"].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        (out / name).write_bytes(data)
        sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        print(f"  {name}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    if leaks:
        for line in leaks:
            print(f"  PRIVATE (home folder or user name): {line}")
        print(f"WEBSHIP_RELEASE FAIL: {len(leaks)} file(s) carry this machine's home folder or user name: build with --out "
              "outside the user profile (e.g. E:\\WebShipData\\release\\<version>)")
        return 1
    print(f"WEBSHIP_RELEASE PASS: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
