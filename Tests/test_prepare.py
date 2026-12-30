"""The Prepare button without Unreal: prepare.json read and shown, the Start tab's rows (guided.py), start / resume with
a stand-in editor, and the real Tools/prepare.ps1 with a stand-in tm-step.ps1. Run: python Tests/test_prepare.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
u = mock.MagicMock(name="unreal")
sys.modules["unreal"] = u
from webship import guided, intake, menu, prepare  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


# ---- view
now = time.time()
check("view: none", prepare.view(None)["state"] == "none")
check("view: starting, no window yet", prepare.view({"state": "starting", "started_s": now})["state"] == "running")
check("view: never started", prepare.view({"state": "starting", "started_s": now - 999, "from": "plan"})
      ["resume"] == "plan")
check("view: running", prepare.view({"state": "running", "pid": 1, "step": "bake"}, alive=lambda p: True)["state"] == "running")
v = prepare.view({"state": "running", "pid": 1, "step": "bake"}, alive=lambda p: False)
check("view: window closed = failed at its step", v["state"] == "failed" and v["resume"] == "bake" and "interrupted" in v["reason"])
check("pid_alive", prepare.pid_alive(os.getpid()) and not prepare.pid_alive(None) and not prepare.pid_alive(4_000_000))

# ---- guided rows
f0 = guided.facts({}, None, {}, False)
r, b = guided.rows(f0), guided.buttons(f0)
check("empty project: only Import is usable", [k for k, (on, _t) in b.items() if on] == ["BtnStImport"], str(b))
i1 = {"map": "/Game/Maps/G", "name": "G", "imported": "2026", "zones": {"play": {"min": [0, 0], "max": [4000, 3900]},
      "play_margin_m": 15, "mid_radius_m": 50, "source": "the marker X"}}
f1 = guided.facts(i1, None, {}, False)
r, b = guided.rows(f1), guided.buttons(f1)
check("imported: area shown, Prepare on, export off", "40 x 39 m" in r["Area"][1] and b["BtnStPrepare"][0]
      and b["BtnStAreaUse"][0] and not b["BtnStExport"][0] and not b["BtnStResume"][0])
f2 = guided.facts({**i1, "plan": {"applied": 1}}, {"state": "failed", "step": "bake", "reason": "no memory"}, {}, False)
r, b = guided.rows(f2), guided.buttons(f2)
check("failed: reason + Resume, area locked", r["Prepare"] == ("fail", "Stopped at Light bake: no memory") and b["BtnStResume"][0]
      and not b["BtnStAreaUse"][0] and "Locked" in r["Area"][1])
f3 = guided.facts(i1, {"state": "done", "finished": "x", "steps": [{"minutes": 22}, {"minutes": 8}]},
                  {"exported": True, "ok": True}, True)
r, b = guided.rows(f3), guided.buttons(f3)
check("done + exported: every step on", r["Prepare"][1] == "Done x (30 min)." and b["BtnStHeadset"][0] and b["BtnStExport"][0])
r = guided.rows(guided.facts(i1, {"state": "done"}, {"exported": True, "ok": True, "warnings": ["00_start is 86% black."]}, True))
check("an almost black start view: Export asks to look", r["Export"] == ("warn", "Exported, but look at it: 00_start is 86% black."),
      str(r["Export"]))
check("a 0.6.4 project baked by PowerShell counts as prepared", guided.buttons(guided.facts(i1, None, {}, True))["BtnStExport"][0])
from webship import panel_spec  # noqa: E402
check("guided and the panel agree on the names", set(b) == {x[0] for v in panel_spec.START_BUTTONS.values() for x in v}
      and set(r) == {k for k, _t in panel_spec.START_STEPS})

# ---- start / resume
tmp = Path(tempfile.mkdtemp(prefix="ws prepare é "))          # a space and an accent, as in a student's folder
proj = tmp / "Proj"
(proj / "WebShip").mkdir(parents=True)
(proj / "Proj.uproject").write_text("{}", encoding="utf-8")
u.SystemLibrary.is_unattended.return_value = False
opened, said = [], []
with mock.patch.object(menu, "_project_dir", lambda: str(proj)), mock.patch.object(intake, "_project_dir", lambda: str(proj)), \
        mock.patch.object(menu, "_uproject", lambda: str(proj / "Proj.uproject")), \
        mock.patch.object(menu, "_open_console", lambda a, t: opened.append(a)), \
        mock.patch.object(menu, "_say", lambda k, t, x, modal=False: said.append((k, x))), \
        mock.patch.object(menu, "open_panel", lambda: None), \
        mock.patch.object(menu, "_ask", return_value=False) as ask, \
        mock.patch.object(menu, "_save_before_build", return_value=False) as save:
    check("start: refused without a scene", not prepare.start("Preview") and "import" in said[-1][1])
    (proj / "Content" / "Maps").mkdir(parents=True)
    (proj / "Content" / "Maps" / "G.umap").write_bytes(b"x")
    intake.save_intake(i1)
    before = (proj / "WebShip" / "intake.json").read_bytes()
    quit_ = u.SystemLibrary.quit_editor
    check("answer No: nothing", not prepare.start("Preview") and not opened)
    ask.return_value = True
    check("save cancelled: nothing written, editor open", not prepare.start("Preview") and not opened and not quit_.called
          and prepare.read(str(proj)) is None and (proj / "WebShip" / "intake.json").read_bytes() == before)
    save.return_value = True
    check("start: runs, quits", prepare.start("Preview") and opened[-1][0] == "prepare.ps1" and quit_.call_count == 1)
    d = prepare.read(str(proj))
    check("start: state and quality written", d["state"] == "starting" and d["from"] == "plan"
          and intake.load_intake()["lighting"]["bake_quality"] == "Preview")
    check("a second start is refused while it runs", not prepare.start("Preview") and "already running" in said[-1][1])
    prepare.write(str(proj), {"state": "running", "pid": os.getpid(), "step": "bake"})
    u.SystemLibrary.is_unattended.return_value = True
    n = len(said)
    check("the bake's own editor session shows nothing", prepare.on_startup() is False and len(said) == n)
    u.SystemLibrary.is_unattended.return_value = False
    check("editor opened during a run: told to close", prepare.on_startup() and "Close this editor" in said[-1][1])
    prepare.write(str(proj), {"state": "running", "pid": None, "step": "bake", "seen": False})
    check("interrupted run: said once", prepare.on_startup() and "Light bake" in said[-1][1] and not prepare.on_startup())
    check("resume from that step", prepare.resume("Preview") and prepare.read(str(proj))["from"] == "bake")

# ---- the real prepare.ps1, a stand-in tm-step
fake = tmp / "tm-step.ps1"
fake.write_text(r'''param($Project, $Step, $From)
"ARGS $Step $From" | Out-File -Append -Encoding ascii (Join-Path (Split-Path $Project) "args.txt")
if (-not $From) {
Write-Host ""
Write-Host "=== WebShip all: plan ===" -ForegroundColor Cyan
Write-Host "WEBSHIP_PLAN PASS"
Write-Host "WebShip all: vr skipped (no WebShipXR)." }
Write-Host "=== WebShip all: bake ==="
if (Test-Path (Join-Path (Split-Path $Project) "break")) {
  [Console]::Error.WriteLine("a native error line")
  Write-Host "WebShip bake: GPU Lightmass failed (out_of_memory: not enough). Falling"
  if (Test-Path (Join-Path (Split-Path $Project) "traceback")) { Write-Host ("WebShip: intake.json: Traceback (most recent call last):   File 'x.py', line 9, in f " + ("^" * 700) + ' raise ValueError(f"no") ValueError: "backend" is "oops": use "gpu"') }
  Write-Host "something neutral after it"
  Write-Host ""
  Write-Host "WebShip all: stopped at 'bake'. Read its report, fix, then resume with:"
  Write-Host "  C:\x\tm-step.ps1 -Project x -Step all -From bake"
  exit 1 }
Write-Host "bake took 1 min"
exit 0
''', encoding="utf-8")


def run(frm):
    prepare.write(str(proj), {"state": "starting", "map": "/Game/Maps/G", "from": frm, "steps": [], "seen": True})
    p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "Tools" / "prepare.ps1"),
                        "-Project", str(proj / "Proj.uproject"), "-TmStep", str(fake), "-NoOpen"], capture_output=True)
    return p.returncode, prepare.read(str(proj)), p.stdout.decode("mbcs", "replace")


(proj / "break").write_text("")
code, d, out = run("plan")
check("ps1: a failure is recorded with its reason", code == 1 and d and d["state"] == "failed" and d["step"] == "bake"
      and "out_of_memory" in d["reason"], json.dumps(d)[:300] if d else out[-400:])
check("ps1: steps and their states", d and [(s["name"], s["state"]) for s in d["steps"]] ==
      [("plan", "done"), ("vr", "skipped"), ("bake", "failed")], str(d and d["steps"]))
check("ps1: result not seen yet, view offers the step", d and d["seen"] is False and prepare.view(d)["resume"] == "bake")
(proj / "traceback").touch()
code, d, out = run("bake")
check("ps1: a Python traceback is cut down to its message",
      d["reason"] == 'WebShip: intake.json: ValueError: "backend" is "oops": use "gpu"', d["reason"][:300])
(proj / "args.txt").write_text("ARGS all \n")
(proj / "break").unlink()
code, d, out = run("bake")
check("ps1: resume passes -From, ends done", code == 0 and d["state"] == "done" and d["reason"] == ""
      and [s["name"] for s in d["steps"]] == ["bake"], json.dumps(d)[:300] if d else out[-400:])
check("ps1: arguments", (proj / "args.txt").read_text().split("\n")[:2] == ["ARGS all ", "ARGS all bake"],
      repr((proj / "args.txt").read_text()))
check("ps1: the log is kept", "WebShip all: bake" in Path(prepare.log_path(str(proj))).read_text(encoding="utf-8"))
import shutil  # noqa: E402
# without -TmStep it takes the tm-step.ps1 beside it, started with -File or with & (as the panel does): in Windows
# PowerShell 5.1 $PSScriptRoot is empty in a param() default under -File, and the script stopped before its first line
shutil.copy(ROOT / "Tools" / "prepare.ps1", tmp / "prepare.ps1")
for how in (["-File", str(tmp / "prepare.ps1"), "-Project", str(proj / "Proj.uproject"), "-NoOpen"],
            ["-Command", f"& '{tmp / 'prepare.ps1'}' -Project '{proj / 'Proj.uproject'}' -NoOpen; exit $LASTEXITCODE"]):
    prepare.write(str(proj), {"state": "starting", "map": "/Game/Maps/G", "from": "plan", "steps": [], "seen": True})
    p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", *how], capture_output=True)
    check(f"ps1: finds tm-step.ps1 beside it ({how[0]})", p.returncode == 0 and prepare.read(str(proj))["state"] == "done",
          p.stderr.decode("mbcs", "replace")[:300])
shutil.rmtree(tmp, ignore_errors=True)

print("PASS" if not FAILS else f"FAIL ({len(FAILS)}): " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
