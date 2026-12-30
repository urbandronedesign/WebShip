"""Tools/install/WebShip-Setup.ps1, the setup window, on the stand-in PC of test_clean.py. The window opens off the screen
(-TestPlan), ticks, answers and starts by itself; Clean-WebShip.ps1 is the real one, Get-WebShip.ps1 a stand-in.
No admin, no Unreal, no download. Run: python Tests/test_setup_window.py  (WEBSHIP_KEEP_SHOTS=<folder> keeps the pictures)
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clean import files, make_pc  # noqa: E402

TOOLS = Path(__file__).resolve().parents[1] / "Tools" / "install"
FAILS = []
GET_OK = """param([int] $WaitForEpic)
Write-Host "== 1  Unreal Engine"
Write-Host "[ OK ] caf$([char]0xE9) wait=$WaitForEpic"
Write-Host "[TODO] Twinmotion: sign in once"
Write-Host "WEBSHIP_INSTALL PASS"
exit 0
"""
GET_FAIL = """param([int] $WaitForEpic)
Write-Host "[FAIL] Unreal Engine: 5.9 not found"
Write-Host "WEBSHIP_INSTALL FAIL"
exit 1
"""
GET_GIT = r"""param([int] $WaitForEpic)
Write-Host "Get-WebShip: D:\my code\WebShip is a git checkout: update it with git pull, then run ..."
Write-Host "WEBSHIP_INSTALL FAIL"
exit 1
"""


def check(name, ok, detail=""):
    print((("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else "")).encode("ascii", "replace").decode())
    if not ok:
        FAILS.append(name)


def window(name, tick=None, install=False, answer=True, get=GET_OK, hold=None):
    """One run of the window on a fresh stand-in PC: (result, files that went, the PC's files after)."""
    with tempfile.TemporaryDirectory() as t:
        pc, _ = make_pc(t)
        scripts, out = Path(t) / "it's here", Path(t) / "out"          # an apostrophe and a space in the path
        scripts.mkdir()
        out.mkdir()
        for f in ("WebShip-Setup.ps1", "Clean-WebShip.ps1"):
            shutil.copy(TOOLS / f, scripts)
        (scripts / "Get-WebShip.ps1").write_text(get, encoding="ascii")
        plan = Path(t) / "plan.json"
        plan.write_text(json.dumps({"tick": tick, "install": install, "answer": answer, "out": str(out)}), encoding="utf-8")
        before = files(pc)
        held = open(pc / hold) if hold else None
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-File", str(scripts / "WebShip-Setup.ps1"),
                                "-TestPlan", str(plan)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150,
                               env=dict(os.environ, WEBSHIP_CLEAN_ROOT=str(pc)))
        finally:
            if held:
                held.close()
        keep = os.environ.get("WEBSHIP_KEEP_SHOTS")
        if keep:
            for f in out.glob("*.png"):
                shutil.copy(f, Path(keep) / f"{name}_{f.name}")
        res = out / "result.json"
        after = files(pc)
        return (json.loads(res.read_text(encoding="utf-8")) if res.is_file() else {"error": r.stdout + r.stderr}), before - after, after


def test_files():
    for f in ("WebShip-Setup.ps1", "WebShip-Setup.cmd"):
        raw = (TOOLS / f).read_bytes()
        check(f"{f}: ASCII, no private path", all(b < 128 for b in raw) and not re.search(rb"[A-Za-z]:\\(Users|UE5Projects)", raw))
    raw = (TOOLS / "WebShip-Setup.cmd").read_bytes()
    check("the .cmd has Windows line ends", raw.count(b"\n") == raw.count(b"\r\n"))
    text = raw.decode()
    names = re.search(r"foreach \(\$f in ([^)]+)\)", text).group(1)
    release = (TOOLS.parent / "release" / "make_release.py").read_text(encoding="utf-8")
    check("every file the .cmd downloads is a release file", all(f'"{n}"' in release for n in re.findall(r"'([^']+)'", names)))


STUB = r"""Add-Type -AssemblyName PresentationFramework
Add-Type -Namespace W -Name U -MemberDefinition '[DllImport("user32")] public static extern bool IsWindowVisible(IntPtr h);'
$w = New-Object Windows.Window; $w.Content = "x"; $w.WindowStartupLocation = "Manual"; $w.Left = -20000; $w.ShowActivated = $false; $w.ShowInTaskbar = $false
$w.Add_ContentRendered({ $h = (New-Object Windows.Interop.WindowInteropHelper $w).Handle
  $all = @(Get-ChildItem -LiteralPath $PSScriptRoot | ForEach-Object { $_.Name + "=" + (Get-Item -LiteralPath $_.FullName).Length }) -join ","
  [IO.File]::WriteAllText("OUT", "visible=" + [W.U]::IsWindowVisible($h) + " " + $all); $w.Close() })
[void]$w.ShowDialog(); Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force
"""


def launch(local):
    """WebShip-Setup.cmd with the administrator question taken out and a dummy window: what it started, and with which files."""
    with tempfile.TemporaryDirectory() as t:
        here, web, out = Path(t) / "it's a (USB) & stick", Path(t) / "web", Path(t) / "seen.txt"
        here.mkdir()
        web.mkdir()
        for d in ((here,) if local else (web,)):
            (d / "WebShip-Setup.ps1").write_text(STUB.replace("OUT", str(out)), encoding="utf-8-sig")
            (d / "Clean-WebShip.ps1").write_text("clean")
            (d / "Get-WebShip.ps1").write_text("get")
        if not local:
            (here / "Clean-WebShip.ps1").write_text("an old one from an earlier download")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Quiet(*a, directory=str(web)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        cmd = (TOOLS / "WebShip-Setup.cmd").read_bytes().decode()
        test = re.sub(r"https://github\.com/[^\"]+", f"http://127.0.0.1:{srv.server_port}", cmd).replace("fltmc >nul 2>&1", "ver >nul")
        (here / "WebShip-Setup.cmd").write_bytes(test.encode())
        r = subprocess.run([str(here / "WebShip-Setup.cmd")], cwd=t, capture_output=True, text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL)
        for _ in range(100):
            if out.is_file() and out.stat().st_size:
                break
            time.sleep(0.2)
        srv.shutdown()
        time.sleep(1)                                  # the dummy closes and removes its folder
        return out.read_text(encoding="utf-8") if out.is_file() else r.stdout + r.stderr


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_cmd():
    for local in (False, True):
        seen = launch(local)
        check(f"the .cmd {'uses the scripts beside it' if local else 'alone downloads its scripts, not an old one beside it'}, and the window shows",
              all(x in seen for x in ("visible=True", "Clean-WebShip.ps1=5", "Get-WebShip.ps1=3", "WebShip-Setup.ps1=")), seen)


def main():
    if sys.platform != "win32":
        print("skipped (Windows only)")
        return 0
    test_files()
    test_cmd()
    runs = {
        "default": dict(install=True),
        "no": dict(tick=["GroupA"], install=True, answer=False),
        "project": dict(tick=["GroupA", "Own"]),
        "nothing": dict(tick=[], install=True, get=GET_FAIL),
        "git": dict(tick=[], install=True, get=GET_GIT),
        "in_use": dict(tick=["GroupA"], install=True, hold="WebShipProjects/GroupA/GroupA.uproject"),
    }
    with ThreadPoolExecutor(3) as ex:
        got = dict(zip(runs, ex.map(lambda k: window(k, **runs[k]), runs)))

    r, lost, after = got["default"]
    check("the window ran", "error" not in r, str(r)[:1500])
    if "error" in r:
        print("FAIL")
        return 1
    check("ticked at the start: old installs only, not the one a project uses", len(r["first"]) == 5 and not any(
        x in p for p in r["first"] for x in ("WebShipProjects", "0.6.8", "UE_5.9", "Unreal Projects")), str(r["first"]))
    check("the button says what it does", r["button"] == "Remove 5 items and install", r["button"])
    check("asked once before removing", len(r["asked"]) == 1 and "for good" in r["asked"][0], str(r["asked"]))
    check("old installs gone, projects and the WebShip in use kept", any(x.startswith("WebShip-0.6.9") for x in lost)
          and any(x.startswith("WebShipProjects/GroupA/") for x in after) and "WebShip/Tools/webship.ps1" in after, str(sorted(lost)))
    check("then installed, waiting for Epic", r["headline"] == "WebShip is ready" and "wait=240" in r["log"], str(r)[:900])
    check("accents survive", "caf\u00e9" in r["log"])
    check("what is left to do is shown", r["problems"] == ["Twinmotion: sign in once"], str(r["problems"]))

    r, lost, _ = got["no"]
    check("No: nothing removed, nothing installed", not lost and r.get("headline") == "" and "the work inside is lost" in r["asked"][0], str(r)[:600])

    r, lost, _ = got["project"]
    check("ticked projects go, and only those", r.get("headline") == "Done" and lost and all(
        x.startswith(("WebShipProjects/GroupA/", "Users/lea/Documents/Unreal Projects/Own/")) for x in lost), str(r)[:900] + str(sorted(lost)))
    check("without the install box nothing is installed", "WEBSHIP_INSTALL" not in r.get("log", ""))

    r, lost, _ = got["nothing"]
    check("nothing ticked: no question, only the install", not lost and r.get("asked") == [] and r["button"] == "Install or update", str(r)[:600])
    check("a failed install says what is missing", r.get("headline") == "WebShip is not ready yet" and r["problems"] == ["Unreal Engine: 5.9 not found"], str(r)[:600])

    r, lost, _ = got["git"]
    check("a development PC is told so, not that something failed", r.get("headline") == "This is a development PC" and r["problems"] == []
          and r"repository D:\my code\WebShip, so" in r["sub"], str(r)[:600])
    check("... from words Get-WebShip.ps1 really writes", 'throw "$Dest is a git checkout' in (TOOLS / "Get-WebShip.ps1").read_text(encoding="utf-8"))

    r, lost, _ = got["in_use"]
    check("a project in use: told, kept whole, not installed over", r.get("headline") == "Not everything could be removed" and not lost
          and "WEBSHIP_INSTALL" not in r["log"] and len(r["problems"]) == 1, str(r)[:900] + str(sorted(lost)))

    print("PASS" if not FAILS else "FAIL: " + ", ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
