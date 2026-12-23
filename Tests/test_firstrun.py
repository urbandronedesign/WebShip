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

        # the Twinmotion export from the menu: not beside an open Twinmotion, never into a folder that holds an export
        exports = proj / "WebShip" / "twinmotion_export"
        tm = str(tmp / "My Scene.tm")
        from webship import machine, tmfile
        with mock.patch.dict(sys.modules, {"webship.menu": fake_menu}), \
             mock.patch.object(webship, "menu", fake_menu, create=True), \
             mock.patch.object(machine, "load", lambda *a, **k: {"engine_dir": "E"}), \
             mock.patch.object(machine, "engine_python", lambda d: "python.exe"), \
             mock.patch.object(fr, "pick_file", return_value=tm) as pick, \
             mock.patch.object(fr.subprocess, "Popen") as popen:
            said.clear()
            with mock.patch.object(tmfile, "twinmotion_running", lambda: True):
                check("Twinmotion open: said before the file dialog, nothing started", fr.import_twinmotion_here() is False
                      and said[0][0] == "error" and "close Twinmotion" in said[0][1] and not pick.called and not popen.called)
            outs = []
            with mock.patch.object(tmfile, "twinmotion_running", lambda: False):
                for _ in range(3):
                    check("menu export starts", fr.import_twinmotion_here() is True)
                    out = Path(popen.call_args.args[0][6])
                    outs.append(out.name)
                    (out / "My_Scene.udatasmith").write_text("x", encoding="utf-8")
                    fr._W["tick"] = None
            check("same scene again: a new folder each time", outs == ["My_Scene", "My_Scene_2", "My_Scene_3"], str(outs))
        shutil.rmtree(exports)

        taken = {"/Game/Maps/Gallery", "/Game/Maps/Gallery_2"}
        u.EditorAssetLibrary.does_asset_exist.side_effect = lambda p: p in taken
        fake_intake = mock.MagicMock()
        with mock.patch.object(fr, "_tm_intake", lambda: fake_intake), mock.patch.object(fr, "_say", lambda *a: None), \
             mock.patch.object(fr, "mark_done", lambda s: None):
            fr.import_datasmith_here("E:/x/Gallery.udatasmith")
            fr.import_datasmith_here("E:/x/Other.udatasmith")
        check("a scene imported again gets a new map name", [c.kwargs["name"] for c in
              fake_intake.import_into_project.call_args_list] == ["Gallery_3", "Other"])

        # an export too heavy for the memory: asked before the import; No imports nothing, a session without a user goes on
        from webship import import_memory
        real_check = __import__("webship.check", fromlist=["check"])
        for name, text, unattended, answer, asked, imported in (
                ("fits: no question", None, False, False, 0, True), ("heavy, No: nothing imported", "heavy", False, False, 1, False),
                ("heavy, Yes: imported", "heavy", False, True, 1, True), ("heavy, no user: imported, not asked", "heavy", True, False, 0, True)):
            questions, told, it = [], [], mock.MagicMock()
            ask_menu = types.SimpleNamespace(_ask=lambda t, x: questions.append(x) or answer)
            u.SystemLibrary.is_unattended.return_value = unattended
            with mock.patch.dict(sys.modules, {"webship.menu": ask_menu}), mock.patch.object(webship, "menu", ask_menu, create=True), \
                 mock.patch.object(real_check, "check", lambda p: {}), mock.patch.object(import_memory, "warning", lambda f: text), \
                 mock.patch.object(fr, "_tm_intake", lambda: it), mock.patch.object(fr, "mark_done", lambda s: None), \
                 mock.patch.object(fr, "_say", lambda k, x: told.append((k, x))):
                ok = fr.import_datasmith_here("E:/x/Heavy.udatasmith")
            check(name, ok is imported and len(questions) == asked and it.import_into_project.called is imported
                  and (imported or told == [("info", "Nothing was imported. The export is still there: E:/x/Heavy.udatasmith")]), str(told))

        # the watch loop: nothing until the result file, then an import of the driver's udatasmith
        res = tmp / "out" / "_driver" / "driver.json"
        fr._W.update(result=str(res), tm="a.tm", out=str(tmp / "out"), started=__import__("time").time(), next=0.0, tick="T", proc=None)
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

            # the export's window closed: said at once, and the next import is not refused
            for kind, state, text, said_error in (("twinmotion", None, None, False), ("twinmotion", 1, None, True),
                                                  ("blender", 1, None, True), ("twinmotion", 1, "{half", True)):
                calls.clear()
                res.unlink(missing_ok=True)
                if text:
                    res.write_text(text, encoding="utf-8")
                fr._W.update(tick="T", next=0.0, kind=kind, proc=types.SimpleNamespace(poll=lambda s=state: s))
                fr._watch(0.1)
                check(f"watch: {kind} program {'ended' if state else 'running'}, result {text or 'none'}",
                      (calls != [] and calls[0][0] == "error" and "again" in calls[0][1]) is said_error
                      and (fr._W["tick"] is None) is said_error, str(calls))
            calls.clear()
            res.write_text(json.dumps({"ok": True, "udatasmith": "E:/x/s.udatasmith"}), encoding="utf-8")
            fr._W.update(tick="T", next=0.0, kind="twinmotion", proc=types.SimpleNamespace(poll=lambda: 0))
            fr._watch(0.1)
            check("watch: ended with a result: imported", calls == [("E:/x/s.udatasmith", "a.tm")], str(calls))

        # tm_intake.import_into_project: an existing project, a stand-in importer
        import tm_intake
        src, dst = tmp / "ex" / "Content" / "Twinmotion", tmp / "P2" / "Content" / "Twinmotion"
        for d, same, changed in ((src, "a", "new"), (dst, "a", "old")):
            d.mkdir(parents=True)
            (d / "same.uasset").write_text(same)
            (d / "changed.uasset").write_text(changed)
            (d / "open.uasset").write_text(changed)
        (src / "Sub").mkdir()
        (src / "Sub" / "added.uasset").write_text("x")
        copied, real = [], shutil.copy2

        def copy2(p, q):
            copied.append(Path(q).name)
            if Path(q).name == "open.uasset":
                raise PermissionError(13, "in use")
            return real(p, q)
        with mock.patch.object(shutil, "copy2", copy2):
            tm_intake.copy_twinmotion_assets(tmp / "ex" / "s.udatasmith", tmp / "P2")
        check("shared assets: only new or changed files are copied", sorted(copied) == ["added.uasset", "changed.uasset", "open.uasset"]
              and (dst / "changed.uasset").read_text() == "new" and (dst / "Sub" / "added.uasset").is_file(), str(copied))
        check("shared assets: one Unreal holds open stays, the import goes on", (dst / "open.uasset").read_text() == "old")
        shutil.rmtree(tmp / "ex")
        shutil.rmtree(tmp / "P2")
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
