"""WebShip build reports. Plain Python (engine Python is fine).

    python webship_report.py apk <file.apk> [--pak-list <UnrealPak.exe>]
    python webship_report.py web <stage>/Wasm [--pak-list <UnrealPak.exe>] [--never-cook <NeverCook.txt>]

APK: size of each entry (compressed / uncompressed), grouped. With --pak-list, also lists the .utoc/.pak containers
inside the APK by asset folder and type (extracts them to a temp folder and runs UnrealPak -List).

Web: the download (each file counted as its .br when one exists, as the browser gets it), grouped. With --pak-list,
the content by folder and type. With --never-cook too, fails (exit 1) if any never-cook folder (VR content) is in the
web containers.
"""

from __future__ import annotations

import argparse
import collections
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


OBB_IN_APK = re.compile(r"(^|/)main\.obb(\.png)?$")   # bPackageDataInsideApk stores the OBB zip as assets/main.obb.png


def apk_entries(apk: Path) -> list[tuple[str, int, int]]:
    """APK entries; an embedded OBB is expanded into its own entries (prefixed 'obb:')."""
    out = []
    with zipfile.ZipFile(apk) as z:
        for i in z.infolist():
            if OBB_IN_APK.search(i.filename):
                with z.open(i) as f, zipfile.ZipFile(f) as obb:
                    out += [(f"obb:{j.filename}", j.compress_size, j.file_size) for j in obb.infolist()]
            else:
                out.append((i.filename, i.compress_size, i.file_size))
    return out


def _extract_containers(apk: Path, dest: str) -> list[Path]:
    """Extract the .utoc/.ucas/.pak files (from the APK or its embedded OBB) and return the .utoc paths."""
    utocs = []
    with zipfile.ZipFile(apk) as z:
        sources = [z]
        for i in z.infolist():
            if OBB_IN_APK.search(i.filename):
                z.extract(i, dest)
                sources.append(zipfile.ZipFile(Path(dest) / i.filename))
        for src in sources:
            for n in src.namelist():
                if re.search(r"\.(utoc|ucas)$", n):
                    src.extract(n, dest)
                    if n.endswith(".utoc"):
                        utocs.append(Path(dest) / n)
    return utocs


def report_apk(apk: Path) -> str:
    entries = sorted(apk_entries(apk), key=lambda e: e[1], reverse=True)
    total_c = sum(e[1] for e in entries)
    total_u = sum(e[2] for e in entries)
    lines = [f"APK {apk.name}: {total_c / 2**20:.1f} MB in the APK ({total_u / 2**20:.1f} MB uncompressed), "
             f"{len(entries)} entries", "", "Largest entries (MB in APK / uncompressed):"]
    for name, c, u in entries[:15]:
        lines.append(f"  {c / 2**20:8.1f} {u / 2**20:8.1f}  {name}")
    groups: dict[str, int] = collections.Counter()
    for name, c, _u in entries:
        if name.endswith(".so"):
            key = "native code (.so)"
        elif re.search(r"\.(ucas|utoc|pak)$", name):
            key = "game content (pak/ucas)"
        elif "ShaderArchive" in name or name.endswith(".ushaderbytecode"):
            key = "shaders"
        elif name.startswith(("classes", "res/", "resources")) or name.endswith(".dex"):
            key = "java/resources"
        else:
            key = "other"
        groups[key] += c
    lines += ["", "By group (MB in APK):"]
    lines += [f"  {v / 2**20:8.1f}  {k}" for k, v in groups.most_common()]
    return "\n".join(lines)


def report_containers(apk: Path, unrealpak: Path, never_cook: Path | None = None) -> tuple[str, bool]:
    """Per-folder / per-type sizes of the IoStore containers inside the APK (UnrealPak -List); with never_cook,
    also fails if any never-cook folder is inside."""
    with tempfile.TemporaryDirectory() as tmp:
        return _containers_report(_extract_containers(apk, tmp), unrealpak, never_cook)


def web_download(stage: Path) -> list[tuple[str, int, int]]:
    """(path, bytes downloaded, bytes on disk) per served file; a file with a .br beside it is served as the .br."""
    out = []
    for f in stage.rglob("*"):
        if not f.is_file() or f.suffix == ".br":
            continue
        br = f.with_name(f.name + ".br")
        out.append((f.relative_to(stage).as_posix(), (br if br.exists() else f).stat().st_size, f.stat().st_size))
    return out


def report_web(stage: Path) -> str:
    files = sorted(web_download(stage), key=lambda e: e[1], reverse=True)
    total_d = sum(e[1] for e in files)
    total_u = sum(e[2] for e in files)
    lines = [f"Web stage {stage}: {total_d / 2**20:.1f} MB downloaded ({total_u / 2**20:.1f} MB on disk), "
             f"{len(files)} files", "", "Largest files (MB downloaded / on disk):"]
    for name, d, u in files[:12]:
        lines.append(f"  {d / 2**20:8.1f} {u / 2**20:8.1f}  {name}")
    groups: dict[str, int] = collections.Counter()
    for name, d, _u in files:
        if "/Binaries/" in name:
            key = "game code (.wasm/.js)"
        elif re.search(r"\.(ucas|utoc|pak)$", name):
            key = "game content (pak/ucas)"
        elif "ShaderArchive" in name or "ShaderCache" in name:
            key = "shaders"
        else:
            key = "page + other"
        groups[key] += d
    lines += ["", "By group (MB downloaded):"]
    lines += [f"  {v / 2**20:8.1f}  {k}" for k, v in groups.most_common()]
    return "\n".join(lines)


def _list_container(unrealpak: Path, utoc: Path) -> list[tuple[str, int]]:
    out = subprocess.run([str(unrealpak), str(utoc), "-List"], capture_output=True, text=True, errors="replace").stdout
    return [(m.group(1), int(m.group(2))) for m in re.finditer(r'"([^"]+)"\s+offset:\s*\d+,\s*size:\s*(\d+)', out)]


def never_cook_patterns(never_cook: Path) -> list[tuple[str, re.Pattern]]:
    """NeverCook.txt entries -> regexes over container file paths (/Game/X -> <Project>/Content/X/,
    /Plugin -> .../Plugins/.../Plugin/Content/)."""
    pats = []
    for line in never_cook.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.strip("/").split("/")
        if parts[0] == "Game":
            rx = r"^(\.\./)*[^/]+/Content/" + "/".join(map(re.escape, parts[1:])) + "/"
        elif parts[0] == "Engine":
            rx = r"(^|/)Engine/Content/" + "".join(re.escape(p) + "/" for p in parts[1:])
        else:
            rx = r"/Plugins/(.*/)?" + re.escape(parts[0]) + "/Content/" + "".join(re.escape(p) + "/" for p in parts[1:])
        pats.append((line, re.compile(rx, re.IGNORECASE)))
    return pats


def report_web_containers(stage: Path, unrealpak: Path, never_cook: Path | None) -> tuple[str, bool]:
    return _containers_report(list(stage.rglob("*.utoc")), unrealpak, never_cook)


def _containers_report(utocs: list[Path], unrealpak: Path, never_cook: Path | None) -> tuple[str, bool]:
    """Content by folder and type for IoStore containers; with never_cook, (text, False) if a never-cook folder is in."""
    by_folder: dict[str, int] = collections.Counter()
    by_type: dict[str, int] = collections.Counter()
    leaks: dict[str, list[str]] = collections.defaultdict(list)
    pats = never_cook_patterns(never_cook) if never_cook else []
    for utoc in utocs:
        if utoc.name.lower() == "global.utoc":
            continue   # no directory index: UnrealPak -List crashes on it (and its crash handler fills the clipboard)
        for path, size in _list_container(unrealpak, utoc):
            parts = [p for p in path.split("/") if p not in ("", "..", ".")]
            by_folder["/".join(parts[:4]) if len(parts) > 4 else "/".join(parts[:-1]) or "(root)"] += size
            by_type[Path(path).suffix or "(none)"] += size
            for entry, rx in pats:
                if rx.search(path):
                    leaks[entry].append(path)
    lines = ["", "Content by folder (MB, UnrealPak -List, before compression):"]
    lines += [f"  {v / 2**20:8.1f}  {k}" for k, v in by_folder.most_common(20)]
    lines += ["", "Content by file type (MB):"]
    lines += [f"  {v / 2**20:8.1f}  {k}" for k, v in by_type.most_common(10)]
    if never_cook:
        if leaks:
            lines += ["", "FAIL: never-cook content found in the build:"]
            for entry, paths in leaks.items():
                lines.append(f"  {entry}: {len(paths)} files, e.g. {paths[0]}")
        else:
            lines += ["", f"OK: no never-cook content ({len(pats)} folders from {never_cook.name})"]
    return "\n".join(lines), not leaks


XR_UPLUGIN = re.compile(r"/Plugins/[^\"]*?/((?:OpenXR|OculusXR|OculusVR|MetaXR|SteamVR|PICOXR)[A-Za-z]*|XRBase|WebShipXR)\.uplugin")


def report_receipt(receipt: Path) -> tuple[str, bool]:
    """The web game's build receipt (Binaries/Wasm/<Project>.target) lists the plugins linked in: none may be XR."""
    if not receipt.exists():
        return f"\nReceipt {receipt.name}: not found (code check skipped)", True
    xr = sorted(set(XR_UPLUGIN.findall(receipt.read_text(encoding="utf-8", errors="replace"))))
    if xr:
        return (f"\nFAIL: XR plugins linked into the web game ({receipt.name}): {', '.join(xr)}. "
                "Limit them to Win64+Android in the .uproject (project.py restrict-xr)."), False
    return f"\nOK: no XR plugin in the web game code ({receipt.name})", True


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apk")
    a.add_argument("apk", type=Path)
    a.add_argument("--pak-list", type=Path, metavar="UnrealPak.exe")
    a.add_argument("--never-cook", type=Path, metavar="NeverCook.txt", help="needs --pak-list")
    w = sub.add_parser("web")
    w.add_argument("stage", type=Path, help="the served folder (<archive>/Wasm)")
    w.add_argument("--pak-list", type=Path, metavar="UnrealPak.exe")
    w.add_argument("--never-cook", type=Path, metavar="NeverCook.txt", help="needs --pak-list")
    w.add_argument("--receipt", type=Path, metavar="Binaries/Wasm/<Project>.target", help="fail if XR plugins are linked")
    args = ap.parse_args(argv)
    if args.cmd == "apk":
        print(report_apk(args.apk))
        ok = True
        if args.pak_list:
            text, ok = report_containers(args.apk, args.pak_list, args.never_cook)
            print(text)
        return 0 if ok else 1
    print(report_web(args.stage))
    ok = True
    if args.pak_list:
        text, ok = report_web_containers(args.stage, args.pak_list, args.never_cook)
        print(text)
    if args.receipt:
        text, receipt_ok = report_receipt(args.receipt)
        print(text)
        ok = ok and receipt_ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
