"""webship/machine.py: this machine's settings file (Docs/PLAN_PIPELINE.md section 3). No Unreal.
Run: python Tests/test_machine.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def raises(fn, *a):
    try:
        fn(*a)
    except (ValueError, RuntimeError) as e:
        return str(e)
    return None


def main():
    from webship import machine as m
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        missing = tmp / "none.json"
        d = m.load(missing)
        check("no file -> defaults", d == m.DEFAULTS)
        check("default data_root is local", d["data_root"] == r"C:\WebShipData")

        f = tmp / "machine.json"
        f.write_text(json.dumps({"role": "buildnode", "gpus": 2, "twinmotion_exe": None}), encoding="utf-8")
        d = m.load(f)
        check("values read, null keeps default", d["role"] == "buildnode" and d["gpus"] == 2 and d["twinmotion_exe"] is None)

        f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"max_editors": 3}).encode())
        check("BOM tolerated", m.load(f)["max_editors"] == 3)

        f.write_text(json.dumps({"gpu": 2}), encoding="utf-8")
        check("unknown key refused", "unknown keys" in (raises(m.load, f) or ""))
        f.write_text(json.dumps({"role": "server"}), encoding="utf-8")
        check("bad role refused", raises(m.load, f) is not None)
        f.write_text(json.dumps({"gpus": 0}), encoding="utf-8")
        check("gpus < 1 refused", raises(m.load, f) is not None)
        f.write_text("{not json", encoding="utf-8")
        check("broken file raises (never silent defaults)", raises_any(m.load, f))

        out = m.save({"role": "buildnode", "data_root": str(tmp / "data")}, tmp / "w" / "machine.json")
        raw = out.read_bytes()
        check("save: no BOM, all keys", not raw.startswith(b"\xef\xbb\xbf") and set(json.loads(raw)) == set(m.DEFAULTS))
        check("data_dir", m.data_dir("jobs", m.load(out)) == tmp / "data" / "jobs")
        check("data_dir unknown refused", raises(m.data_dir, "tmp", m.load(out)) is not None)

        # toolkit root: machine.json wins; else the plugin's own location (this repo)
        kit = tmp / "kit"
        (kit / "Tools").mkdir(parents=True)
        (kit / "Tools" / "webship.ps1").write_text("#", encoding="utf-8")
        check("webship_root from machine.json", m.webship_root({"webship_root": str(kit)}) == str(kit))
        check("webship_root bad path raises", raises(m.webship_root, {"webship_root": str(tmp)}) is not None)
        check("webship_root from plugin location", Path(m.webship_root({"webship_root": None})) == ROOT)
        lone = tmp / "Engine" / "Plugins" / "Marketplace" / "WebShip" / "Content" / "Python" / "webship" / "menu.py"
        msg = raises(m.webship_root, {"webship_root": None}, str(lone)) or ""
        check("engine plugin without machine.json says what to do", "Install-WebShip.ps1" in msg, msg[:80])

        os.environ["WEBSHIP_MACHINE"] = str(out)
        try:
            check("WEBSHIP_MACHINE overrides the path", m.path() == out and m.load()["role"] == "buildnode")
        finally:
            del os.environ["WEBSHIP_MACHINE"]

    # the engine's Python: Python3/Win64 before the 5.9 hotfix (CL 61469031), Python3/<version>/Win64 since
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "Binaries" / "ThirdParty" / "Python3"
        check("engine_python: none -> the old path", m.engine_python(tmp) == base / "Win64" / "python.exe")
        for v in ("3.9", "3.13"):
            (base / v / "Win64").mkdir(parents=True)
            (base / v / "Win64" / "python.exe").write_bytes(b"")
        (base / "Win64" / "Lib").mkdir(parents=True)                  # the hotfix leaves the old folder, without python.exe
        check("engine_python: newest versioned folder", m.engine_python(tmp) == base / "3.13" / "Win64" / "python.exe")
        (base / "Win64" / "python.exe").write_bytes(b"")
        check("engine_python: the old place first", m.engine_python(tmp) == base / "Win64" / "python.exe")
    print("PASS" if not FAILS else f"FAIL ({len(FAILS)})")
    return 0 if not FAILS else 1


def raises_any(fn, *a):
    try:
        fn(*a)
    except Exception:  # noqa: BLE001
        return True
    return False


if __name__ == "__main__":
    sys.exit(main())
