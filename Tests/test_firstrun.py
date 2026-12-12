"""First run of a WebXR template project (webship/firstrun.py) and tm_intake.import_into_project (the in-editor import
path). No Unreal: a stub `unreal` gives the project folder; the importer is a stand-in.
Run: python Tests/test_firstrun.py
"""

import json
import shutil
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(ROOT / "Tools"))
FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def main():
    tmp = Path(tempfile.mkdtemp())
    try:
        proj = tmp / "Proj"
        (proj / "WebShip").mkdir(parents=True)
        (proj / "Proj.uproject").write_text("{}", encoding="utf-8")
        u = mock.MagicMock(name="unreal")
        u.Paths.project_dir.return_value = str(proj) + "/"
        u.Paths.get_project_file_path.return_value = str(proj / "Proj.uproject")
        u.Paths.convert_relative_path_to_full.side_effect = lambda p: p
        sys.modules["unreal"] = u
        from webship import firstrun as fr

        check("no marker: not fresh", not fr.is_fresh())
        check("no marker: no welcome", fr.on_startup() is False)
        (proj / "WebShip" / "template.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"fresh": True}).encode())
        check("fresh marker (BOM tolerated)", fr.is_fresh())
        said = []
        fake_menu = types.SimpleNamespace(open_panel=lambda: said.append("panel"),
                                          _say=lambda k, t, x: said.append((k, x)), webship_root=lambda: str(ROOT))
        with mock.patch.dict(sys.modules, {"webship.menu": fake_menu}):
            import webship
            with mock.patch.object(webship, "menu", fake_menu, create=True):
                check("fresh: welcome shown", fr.on_startup() is True and said[0] == "panel" and "Import" in said[1][1])
        fr.mark_done("x.udatasmith")
        m = json.loads((proj / "WebShip" / "template.json").read_text(encoding="utf-8"))
        check("mark_done: fresh false + source", m["fresh"] is False and m["first_import"] == "x.udatasmith")
        check("after first import: no welcome", fr.on_startup() is False)

        # the watch loop: nothing until the result file, then an import of the driver's udatasmith
        res = tmp / "out" / "_driver" / "driver.json"
        fr._W.update(result=str(res), tm="a.tm", out=str(tmp / "out"), started=__import__("time").time(), next=0.0, tick="T")
        calls = []
        with mock.patch.object(fr, "import_datasmith_here", lambda p, tm=None: calls.append((p, tm))), \
             mock.patch.object(fr, "_say", lambda k, t: calls.append((k, t))):
            fr._watch(0.1)
            check("watch: waits for the result", calls == [] and fr._W["tick"] == "T")
            res.parent.mkdir(parents=True)
            res.write_text(json.dumps({"ok": True, "udatasmith": "E:/x/s.udatasmith"}), encoding="utf-8")
            fr._W["next"] = 0.0
            fr._watch(0.1)
            check("watch: imports the export", calls == [("E:/x/s.udatasmith", "a.tm")] and fr._W["tick"] is None)
            calls.clear()
            res.write_text(json.dumps({"ok": False, "reason": "menu not found"}), encoding="utf-8")
            fr._W.update(tick="T", next=0.0)
            fr._watch(0.1)
            check("watch: a failed export is said, not imported", calls and calls[0][0] == "error" and "menu not found" in calls[0][1])

        # tm_intake.import_into_project: an existing project, a stand-in importer
        import tm_intake
        fx = ROOT / "Tests" / "fixtures" / "tm_driver"
        uds = next(fx.rglob("*.udatasmith"))
        seen = []

        def importer(uproject, udatasmith, name):
            seen.append((Path(uproject), Path(udatasmith), name))
            rep = Path(uproject).parent / "WebShip" / "reports" / "import.md"
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text("# import\n", encoding="utf-8")
            return {"map": f"/Game/Maps/{name}", "report": str(rep), "stats": {}, "seconds": 0}

        rc = tm_intake.import_into_project(proj / "Proj.uproject", uds, importer=importer)
        check("import_into_project: returns 0", rc == 0)
        check("importer got the open project", seen and seen[0][0] == proj / "Proj.uproject" and seen[0][1] == uds)
        check("no new project folder made", sorted(p.name for p in tmp.iterdir()) == ["Proj", "out"])
        data = json.loads((proj / "WebShip" / "intake.json").read_text(encoding="utf-8"))
        check("intake facts written (check)", "check" in data and "status" in data["check"])
        check("check report written", (proj / "WebShip" / "reports" / "check.md").is_file())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if not FAILS else f"FAIL ({len(FAILS)})")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
