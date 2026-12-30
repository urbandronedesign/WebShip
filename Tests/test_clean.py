"""Tools/install/Clean-WebShip.ps1 on a stand-in PC in a temp folder (WEBSHIP_CLEAN_ROOT): what it lists, what it deletes,
and above all what it must never delete. No admin, no Unreal. Run: python Tests/test_clean.py
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "Tools" / "install" / "Clean-WebShip.ps1"
FAILS = []


def check(name, ok, detail=""):
    print((("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else "")).encode("ascii", "replace").decode())
    if not ok:
        FAILS.append(name)


def clean(pc, *args, answer=""):
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args], input=answer,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                       env=dict(os.environ, WEBSHIP_CLEAN_ROOT=str(pc)))
    return r.returncode, r.stdout + r.stderr


def put(f, text="x"):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return f


def junction(link, target):
    link.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def toolkit(d, version):
    put(d / "Plugins/WebShip/WebShip.uplugin", json.dumps({"VersionName": version}))
    put(d / "Tools/webship.ps1")
    return d


def project(d, marker="template.json", body=None):
    put(d / f"{d.name}.uproject", "{}")
    if marker:
        put(d / "WebShip" / marker, json.dumps(body or {"source": "x.udatasmith"}))
    return d


def make_pc(tmp):
    """One PC with everything the script knows. Returns (pc, folder outside every item with a file that must survive)."""
    pc = Path(tmp).resolve() / "pc"
    ue, ue58 = pc / "Program Files/Epic Games/UE_5.9", pc / "Program Files/Epic Games/UE_5.8"
    put(pc / "ProgramData/WebShip/machine.json", json.dumps({"webship_root": str(pc / "WebShip"), "engine_dir": str(ue / "Engine"),
                                                              "projects_root": str(pc / "WebShipProjects"), "data_root": str(pc / "WebShipData")}))
    toolkit(pc / "WebShip", "0.6.11")
    toolkit(pc / "WebShip-0.6.9-20261223-101010", "0.6.9")
    toolkit(pc / "WebShip-0.6.8-20261220-101010", "0.6.8")
    toolkit(pc / "WebShip.new-a1b2c3/WebShip", "0.6.10")
    put(toolkit(pc / "WebShipDev", "0.6.11") / ".git/HEAD")
    put(pc / "WebShipNotes/notes.txt")
    put(pc / "WebShipData/jobs/keep.txt")
    for e in (ue, ue58):
        put(e / "Engine/Plugins/Marketplace/WebShip/WebShip.uplugin", '{"VersionName": "0.6.9"}')
        put(e / "Engine/Plugins/Marketplace/Other/Other.uplugin")
        put(e / "Templates/TP_WebXR_BP/TP_WebXR_BP.uproject")
        put(e / "Templates/TP_Blank/TP_Blank.uproject")
    put(pc / "Program Files/WebShip/tools/ktx.exe")
    bl = pc / "Program Files/Blender Foundation/Blender 5.3"
    put(bl / "blender.exe")
    put(bl / "5.3/extensions/system/webship_export/a.py")
    put(bl / "5.3/extensions/system/other/a.py")
    put(pc / "Users/lea/AppData/Local/WebShip/cert/c.pem")
    put(pc / ("Users/lea/AppData/Local/Temp/webship-get-" + "0" * 32) / "a.zip")
    outside = pc / "Shared"
    put(outside / "sub/precious.txt")
    a = project(pc / "WebShipProjects/GroupA")
    junction(a / "Content/Linked", outside)
    put(a / "Content/ro.uasset").chmod(0o444)
    put(a / "villa.tm")
    put(pc / "WebShipProjects/TwinmotionExports/villa/villa.udatasmith")
    project(pc / "WebShipProjects/Class2/GroupB")
    linked = project(pc / "Users/lea/Documents/Unreal Projects/Own", "intake.json",
                     {"source": str(pc / "WebShipProjects/TwinmotionExports/villa/villa.udatasmith")})
    junction(linked / "Plugins/WebShip", pc / "WebShip-0.6.8-20261220-101010/Plugins/WebShip")
    project(pc / "Users/lea/Documents/Unreal Projects/NotOurs", None)
    put(project(pc / "WebShipProjects/WithGit") / ".git/HEAD")
    return pc, outside


def files(pc):
    return {str(f.relative_to(pc)).replace("\\", "/") for d, ds, fs in os.walk(pc) for f in (Path(d) / x for x in fs)
            if "Linked" not in Path(d).parts}


def gone(before, after):
    """The top of what disappeared, as a set of path starts."""
    return before - after


def number(out, part):
    m = re.search(r"^\s*(\d+)\s.*" + re.escape(part) + r"\s*$", out, re.M)
    return m.group(1) if m else None


ALWAYS = ("WebShipDev/", "WebShipNotes/", "WebShipData/", "Shared/", "WebShipProjects/WithGit/", "Users/lea/Documents/Unreal Projects/NotOurs/",
          "Users/lea/Documents/Unreal Projects/Own/")


def test_script():
    raw = SCRIPT.read_bytes()
    check("ASCII, no private path", all(b < 128 for b in raw) and not re.search(rb"[A-Za-z]:\\(Users|UE5Projects)", raw))


def test_list():
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        before = files(pc)
        code, out = clean(pc, "-ListOnly")
        check("list only: PASS, nothing deleted", code == 0 and "WEBSHIP_CLEAN PASS" in out and files(pc) == before, out[-600:])
        for part in ("WebShip-0.6.9-20261223-101010", "WebShip.new-a1b2c3", r"UE_5.8\Engine\Plugins\Marketplace\WebShip", "GroupA", "GroupB", "Own",
                     r"TwinmotionExports\villa", r"UE_5.9\Engine\Plugins\Marketplace\WebShip", r"lea\AppData\Local\WebShip", r"system\webship_export"):
            check(f"listed: {part}", number(out, part) is not None, out)
        check("not listed: other people's projects, the shared data", not any(number(out, x) for x in ("NotOurs", "WebShipData", "WebShipNotes", "WithGit", "WebShipDev")))
        check("a git checkout is named as kept", "WebShipDev is a git checkout" in out and "WithGit is a git checkout" in out)
        check("a project's Twinmotion file is mentioned", "holds villa.tm" in out)
        check("an export says which project it was imported into", "imported into Own" in out, out)
        year = str(time.localtime().tm_year)
        check("sizes and dates are read right", re.search(r"\d+ KB\s+" + year + r"-\d\d-\d\d\s+project: .*GroupA", out) is not None and " GB" not in out, out)
        code, out = clean(pc, answer="\n")
        check("Enter deletes nothing", code == 0 and files(pc) == before, out[-300:])
        code, out = clean(pc, answer="old\nyes\n")
        check("anything but DELETE deletes nothing", code == 0 and files(pc) == before, out[-300:])
        code, out = clean(pc, answer="1,99\nDELETE\n")
        check("a number that is not in the list deletes nothing", code == 1 and files(pc) == before, out[-300:])
        code, out = clean(pc, "-Yes")
        check("-Yes alone is refused", code == 1 and files(pc) == before)


def test_old():
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        before = files(pc)
        code, out = clean(pc, answer="old\nDELETE\n")
        lost = gone(before, files(pc))
        want = ("WebShip-0.6.9-20261223-101010/", "WebShip.new-a1b2c3/", "Program Files/Epic Games/UE_5.8/Engine/Plugins/Marketplace/WebShip/",
                "Program Files/Epic Games/UE_5.8/Templates/TP_WebXR_BP/", "Users/lea/AppData/Local/Temp/webship-get-")
        check("old: every old install goes", code == 0 and all(any(x.startswith(w) for x in lost) for w in want), out[-900:])
        check("old: and nothing else (a toolkit a project is linked to stays)", all(x.startswith(want) for x in lost), str(sorted(lost)))


def test_projects():
    with tempfile.TemporaryDirectory() as t:
        pc, outside = make_pc(t)
        deep = pc / "WebShipProjects/GroupA/Content"
        for _ in range(8):
            deep = deep / ("d" * 40)
        os.makedirs("\\\\?\\" + str(deep))
        with open("\\\\?\\" + str(deep / "long.uasset"), "w") as f:
            f.write("x")
        before = files(pc)
        code, out = clean(pc, "-Select", "projects,exports", "-OlderThanDays", "3", "-Yes")
        check("-OlderThanDays leaves out recent work", code == 0 and files(pc) == before and "left out" in out, out[-500:])
        code, out = clean(pc, "-Select", "projects,exports", "-Yes")
        lost = gone(before, files(pc))
        want = ("WebShipProjects/GroupA/", "WebShipProjects/Class2/GroupB/", "WebShipProjects/TwinmotionExports/villa/")
        check("projects: read-only files and long paths go too", code == 0 and not any((pc / w).exists() for w in want), out[-900:])
        check("projects: only WebShip's own (an imported-into or foreign one stays)", all(x.startswith(want) for x in lost), str(sorted(lost)))
        check("a link inside a project is never followed", (outside / "sub/precious.txt").read_text() == "x")


def test_number_and_link():
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        _, out = clean(pc, "-ListOnly")
        n = number(out, "Own")
        code, out = clean(pc, answer=f"{n}\nDELETE\n")
        check("by number: the imported-into project goes", code == 0 and not (pc / "Users/lea/Documents/Unreal Projects/Own").exists(), out[-600:])
        check("... and the toolkit its Plugins link points to stays whole", (pc / "WebShip-0.6.8-20261220-101010/Plugins/WebShip/WebShip.uplugin").is_file())


def test_paths_file():
    """What the setup window uses: the list as a file, then exactly the ticked paths."""
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        before, js, pick = files(pc), Path(t) / "list.json", Path(t) / "pick.txt"
        code, out = clean(pc, "-ListOnly", "-Json", str(js))
        data = json.loads(js.read_text(encoding="utf-8")) if js.is_file() else {"items": []}
        rows = {i["path"]: i for i in data["items"]}
        own = str(pc / "Users/lea/Documents/Unreal Projects/Own")
        check("-Json: the whole list", code == 0 and len(rows) == len(re.findall(r"^\s*\d+\s.*\d{4}-\d\d-\d\d", out, re.M)) and rows[own]["bulk"] is False, out[-500:])
        put(pick, f"{own}\n{pc / 'Shared'}\n")
        code, out = clean(pc, "-PathsFile", str(pick), "-Yes")
        check("-PathsFile: a path that is not in the list stops everything", code == 1 and files(pc) == before, out[-400:])
        put(pick, own + "\n")
        code, out = clean(pc, "-PathsFile", str(pick), "-Yes")
        lost = gone(before, files(pc))
        check("-PathsFile: exactly that path goes", code == 0 and lost and all(x.startswith("Users/lea/Documents/Unreal Projects/Own/") for x in lost), out[-400:])


def test_in_use():
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        before = files(pc)
        with open(pc / "WebShipProjects/GroupA/GroupA.uproject"):
            code, out = clean(pc, "-Select", "projects", "-Yes")
        lost = gone(before, files(pc))
        check("a project in use stays whole, the others go, FAIL", code == 1 and "WEBSHIP_CLEAN FAIL" in out
              and not any(x.startswith("WebShipProjects/GroupA/") for x in lost) and any(x.startswith("WebShipProjects/Class2/") for x in lost), out[-700:])


def test_install():
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        before = files(pc)
        code, out = clean(pc, answer="install\nDELETE\n")
        lost = gone(before, files(pc))
        want = ("WebShip/", "ProgramData/WebShip/", "Program Files/WebShip/", "Program Files/Epic Games/UE_5.9/Engine/Plugins/Marketplace/WebShip/",
                "Program Files/Epic Games/UE_5.9/Templates/TP_WebXR_BP/", "Program Files/Blender Foundation/Blender 5.3/5.3/extensions/system/webship_export/",
                "Users/lea/AppData/Local/WebShip/")
        check("install: all of it goes", code == 0 and all(any(x.startswith(w) for x in lost) for w in want), out[-900:])
        check("install: and nothing else", all(x.startswith(want) for x in lost), str(sorted(lost)))
        code, out = clean(pc, "-Select", "old,projects,exports,install", "-Yes")
        left = files(pc)
        check("everything chosen: what must never go is still there", code == 0 and all(any(x.startswith(k) for x in left) for k in ALWAYS), out[-900:])
        code, out = clean(pc, "-ListOnly")
        check("a second run still works without machine.json", code == 0, out[-300:])


def test_cut_short():
    """A clean-up stopped half way (power cut) left renamed folders: the next one still works and takes them too."""
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        left = [pc / "WebShipProjects/GroupA.webship-deleting", pc / "Program Files/Epic Games/UE_5.9/Engine/Plugins/Marketplace/WebShip.webship-deleting"]
        for d in left:
            put(d / "rest.txt")
        code, out = clean(pc, "-Select", "projects", "-Yes")
        check("a leftover of the same name does not stop the next clean-up", code == 0 and not (pc / "WebShipProjects/GroupA").exists(), out[-500:])
        code, out = clean(pc, "-Select", "old", "-Yes")
        check("old: takes what a stopped clean-up left", code == 0 and not any(d.exists() for d in left), out[-900:])


def test_git_root():
    """A developer's PC: the toolkit in use is a git checkout."""
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        put(pc / "WebShip/.git/HEAD")
        code, out = clean(pc, "-Select", "install", "-Yes")
        check("a toolkit that is a git checkout is never deleted", (pc / "WebShip/Tools/webship.ps1").is_file() and code == 0, out[-500:])


def main():
    if sys.platform != "win32":
        print("skipped (Windows only)")
        return 0
    for f in (test_script, test_list, test_old, test_projects, test_number_and_link, test_paths_file, test_in_use, test_install, test_cut_short, test_git_root):
        f()
    print("PASS" if not FAILS else "FAIL: " + ", ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
