"""Set up project for Quest (webship/projectsetup.py) and the Setup tab's rows, plain Python, no Unreal:

    python Tests/test_projectsetup.py

Uses this PC's engine for the VR / first-person template content; the compile is a stand-in (the real one is a manual
check: Tools/setup-project.ps1 on a throwaway project).
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))
sys.dont_write_bytecode = True

from webship import config, doctor, machine, project, projectsetup as ps, three  # noqa: E402

ENGINE = machine.load()["engine_dir"]


def make(tmp, name="Demo_1", platforms=("Windows", "Android")):
    root = Path(tmp) / name
    (root / "Config").mkdir(parents=True)
    (root / "Content" / "Maps").mkdir(parents=True)
    (root / "Content" / "Maps" / "a.umap").write_bytes(b"map")
    (root / "Config" / "DefaultEngine.ini").write_text("[/Script/EngineSettings.GameMapsSettings]\nGameDefaultMap=/Game/Maps/a\n")
    d = {"FileVersion": 3, "Plugins": [{"Name": "WebShip", "Enabled": True, "TargetAllowList": ["Editor"]}]}
    if platforms:
        d["TargetPlatforms"] = list(platforms)
    (root / f"{name}.uproject").write_text(json.dumps(d))
    return root


def tree(root):
    return {str(p.relative_to(root)): hashlib.md5(p.read_bytes()).hexdigest()
            for p in Path(root).rglob("*") if p.is_file() and "setup_backup" not in p.parts}


def dirs(root):
    return {p.name for p in Path(root).iterdir()} - {"Saved"}


def test_success_adds_everything():
    with tempfile.TemporaryDirectory() as tmp:
        root = make(tmp)
        seen = []
        ps.run(root, ENGINE, build=lambda u, e: seen.append(u) or 0)
        assert seen and project.has_code_module(root)
        d = project.load_uproject(root)
        assert d["TargetPlatforms"] == ["Windows", "Android", "Wasm"]
        assert not project.unrestricted_xr_plugins(d)
        assert "Demo_1" in (root / "Source" / "Demo_1" / "Demo_1.cpp").read_text()
        assert "__NAME__" not in "".join(p.read_text() for p in (root / "Source").rglob("*") if p.is_file())
        names = {c["name"]: c["status"] for c in doctor.check_project(root)}
        assert set(names.values()) == {"ok"}, names
        before = tree(root)
        assert ps.run(root, ENGINE, build=lambda u, e: 0)["changes"] == []          # again: nothing to do
        assert tree(root) == before
        os.rmdir(root / "Plugins" / "WebShipXR")          # the link, before the temp folder is deleted


def test_failed_compile_puts_everything_back():
    xr = tree(config.xr_plugin_dir() / "Source")
    with tempfile.TemporaryDirectory() as tmp:
        root = make(tmp)
        before, tops = tree(root), dirs(root)
        try:
            ps.run(root, ENGINE, build=lambda u, e: 6)
            raise AssertionError("a failed compile must raise")
        except RuntimeError as e:
            assert "did not compile" in str(e)
        assert tree(root) == before, set(tree(root)) ^ set(before)
        assert dirs(root) == tops, dirs(root)
    assert tree(config.xr_plugin_dir() / "Source") == xr and xr      # the shared plugin behind the link is intact


def test_never_overwrites_a_source_folder():
    with tempfile.TemporaryDirectory() as tmp:
        root = make(tmp)
        f = root / "Source" / "Demo_1" / "Demo_1.cpp"
        f.parent.mkdir(parents=True)
        f.write_text("mine")
        before = tree(root)
        try:
            ps.run(root, ENGINE, build=lambda u, e: 0)
            raise AssertionError("must refuse")
        except RuntimeError as e:
            assert "exists already" in str(e)
        assert tree(root) == before


def test_names_cpp_cannot_use():
    with tempfile.TemporaryDirectory() as tmp:
        assert ps.problem(make(tmp, "Galerie_groupe_n1")) is None
        assert "can't be used" in ps.problem(make(tmp, "Galerie été"))


def _installed_copy(tmp):
    """webship as the engine has it: no Tools/ and no WebShipXR beside it."""
    dst = Path(tmp) / "Marketplace" / "WebShip" / "Content" / "Python" / "webship"
    shutil.copytree(PY / "webship", dst, ignore=shutil.ignore_patterns("__pycache__"))
    return dst.parent


def test_engine_installed_plugin_finds_the_toolkit():
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        py = _installed_copy(tmp)
        mj = Path(tmp) / "machine.json"
        mj.write_text(json.dumps({"schema": 1, "webship_root": str(ROOT)}))
        code = ("import sys;sys.dont_write_bytecode=True;sys.path.insert(0,sys.argv[1]);from webship import three,config;"
                "print(three.webship_root());print(three.PUBLISH_FILES_MISSING);print(config.xr_plugin_dir())")
        run = lambda f: subprocess.run([sys.executable, "-c", code, str(py)], capture_output=True, text=True,
                                       env={**os.environ, "WEBSHIP_MACHINE": str(f)})
        out = run(mj).stdout.split("\n")
        assert Path(out[0]) == ROOT and out[1] == "False" and Path(out[2]) == ROOT / "Plugins" / "WebShipXR", out
        r = run(Path(tmp) / "none.json")                    # no toolkit at all: the module still imports
        assert r.stdout.split("\n")[1] == "True" and "not found" in r.stderr, r


def _panel():
    """panel.py's pure row functions without Unreal."""
    src = (PY / "webship" / "panel.py").read_text(encoding="utf-8")
    ns = {"re": __import__("re")}
    a, b = src.index("def _worst("), src.index("# ====", src.index("def summarize("))
    exec(src[a:b], ns)                                         # noqa: S102 - our own file
    return types.SimpleNamespace(**ns)


def test_rows():
    p = _panel()
    c = lambda n, s="ok", d="": {"name": n, "status": s, "detail": d}
    d = {"android": [c("NDK"), c("Quest (adb)", "warn", "no device")],
         "web": [c("EMSDK"), c("three.js: packages")],
         "project": [c("project"), c("C++ module", "warn", "none"), c("TargetPlatforms Android"),
                     c("TargetPlatforms Wasm", "warn"), c("XR plugins web-safe"), c("WebShip entry")]}
    rows = p.summarize(d, None)
    assert [r[0] for r in rows] == ["ok", "unknown", "unknown", "warn"] and "Optional" in rows[1][1], rows
    assert p.missing_web_tools(d) == []
    d["web"][1]["status"] = "warn"
    assert p.summarize(d, None)[0][0] == "warn" and p.missing_web_tools(d) == ["packages"]
    d["project"][1]["status"], d["android"][0]["status"] = "ok", "fail"        # set up: a broken toolchain is a problem
    rows = p.summarize(d, None)
    assert rows[2][0] == "fail" and rows[2][1].startswith("Blocks builds: NDK") and rows[1][0] == "warn", rows
    assert p.summarize(None, None)[0][0] == "unknown"


if __name__ == "__main__":
    bad = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                bad += 1
                print("FAIL", name, repr(e)[:600])
    print("PROJECTSETUP_TEST", "FAIL" if bad else "PASS")
    sys.exit(bool(bad))
