"""W2: Tools/install/Install-WebShip.ps1, machine.ps1 and the machine report (webship/machine_report.py).
No admin, no network, no winget, no Unreal. Windows PowerShell 5.1 (powershell.exe) is needed for the script tests.
Run: python Tests/test_install.py
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
INSTALL = ROOT / "Tools" / "install"
FAILS = []


def check(name, ok, detail=""):
    print((("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else "")).encode("ascii", "replace").decode())
    if not ok:
        FAILS.append(name)


def ps(args, env=None, timeout=300, cwd=None):
    e = dict(os.environ)
    e.update(env or {})
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass"] + args, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, env=e, cwd=cwd)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def tree(p):
    return sorted(str(x.relative_to(p)) for x in Path(p).rglob("*")) if Path(p).exists() else None


def test_parse():
    for name in ("Install-WebShip.ps1", "machine.ps1", "Get-WebShip.ps1", "Test-WebShipMachine.ps1", "Copy-Twinmotion.ps1"):
        f = INSTALL / name
        check(f"{name} exists", f.is_file())
        code, out = ps(["-Command", "$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                        f"'{f}', [ref]$null, [ref]$e); $e.Count; $e | ForEach-Object {{ $_.Message }}"])
        check(f"{name} parses (PowerShell parser)", out.strip().splitlines()[0:1] == ["0"], out.strip()[:300])
        raw = f.read_bytes()
        check(f"{name} is ASCII (Windows PowerShell 5.1 reads BOM-less files as ANSI)", all(b < 128 for b in raw))
        check(f"{name} has no private path", not re.search(rb"[A-Za-z]:\\(Users|UE5Projects)", raw))


def test_check_only():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        fake_engine = tmp / "fake" / "Engine"                 # an engine that is not there: the FAIL path, no write
        fake_engine.mkdir(parents=True)
        mfile = tmp / "pd" / "machine.json"                  # where a real run would write machine.json
        data, proj = tmp / "data", tmp / "proj"
        before = tree(tmp)
        code, out = ps(["-File", str(INSTALL / "Install-WebShip.ps1"), "-CheckOnly", "-SkipWinget", "-DataRoot", str(data),
                        "-ProjectsRoot", str(proj), "-EngineDir", str(fake_engine)], env={"WEBSHIP_MACHINE": str(mfile)})
        lines = out.splitlines()
        tagged = [l for l in lines if re.match(r"^\[( OK |WARN|FAIL|TODO)\] ", l)]
        check("-CheckOnly prints check lines", len(tagged) >= 10, f"{len(tagged)} lines")
        last = [l for l in lines if l.startswith("WEBSHIP_INSTALL ")]
        check("-CheckOnly prints one WEBSHIP_INSTALL line", len(last) == 1 and last[0] in ("WEBSHIP_INSTALL PASS", "WEBSHIP_INSTALL FAIL"), str(last))
        check("exit code matches the WEBSHIP_INSTALL line", (code == 0) == (last == ["WEBSHIP_INSTALL PASS"]), f"exit {code}")
        check("fake engine without Build.version is a FAIL for Unreal", any(l.startswith("[FAIL] Unreal Engine") for l in lines))
        check("-CheckOnly reports Blender 4.2+ (a winget package, optional: OK or WARN, never FAIL)",
              any(re.match(r"^\[( OK |WARN)\] Blender 4\.2\+", l) for l in lines), "\n".join(l for l in lines if "Blender" in l))
        check("Install-WebShip.ps1 lists the winget id and the add-on install command",
              "BlenderFoundation.Blender" in (INSTALL / "Install-WebShip.ps1").read_text(encoding="ascii")
              and "extension install-file -r user_default" in (INSTALL / "Install-WebShip.ps1").read_text(encoding="ascii"))
        tm_line = [l for l in lines if re.match(r"^\[( OK |FAIL)\] Twinmotion 2027\.1", l)]
        check("step 1 enforces Twinmotion 2027.1 (OK when installed, else FAIL: an older one does not count)",
              len(tm_line) == 1 and (tm_line[0].startswith("[ OK ]") or "required" in tm_line[0]), "\n".join(l for l in lines if "Twinmotion" in l))
        check("-CheckOnly opens no Launcher and runs no installer (step 1 says what to click)", "installing Unreal Engine" not in out
              and "installing EpicGames" not in out)
        check("-CheckOnly changed nothing in the temp tree", tree(tmp) == before, str(tree(tmp)))
        check("-CheckOnly wrote no machine.json", not mfile.exists())
        check("-CheckOnly says what a real run would do", any("would write" in l for l in lines))
        for step in ("0  Machine", "1  Unreal", "2  Tools", "3  Toolkit", "4  Engine", "5  Viewer", "6  GPU", "8  machine.json"):
            check(f"step '{step}' is printed", any(l.startswith("== " + step) for l in lines))
        code2, out2 = ps(["-File", str(INSTALL / "Install-WebShip.ps1"), "-CheckOnly", "-SkipWinget", "-Role", "BuildNode",
                          "-DataRoot", str(data), "-ProjectsRoot", str(proj), "-EngineDir", str(fake_engine)],
                         env={"WEBSHIP_MACHINE": str(mfile)})
        check("BuildNode prints step 7", "== 7  Build node" in out2 and "Auto-logon account" in out2)
        check("BuildNode changed nothing", tree(tmp) == before)


def test_machine_ps1():
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "machine.json"
        cmd = ". '%s'; $m = Get-WebShipMachine; $m.engine_dir; $m.projects_root; $m.data_root; $m.max_editors"
        code, out = ps(["-Command", cmd % (INSTALL / "machine.ps1")], env={"WEBSHIP_MACHINE": str(Path(tmp) / "none.json")})
        d = out.strip().splitlines()
        check("machine.ps1: no file = the machine.py defaults",
              d == [r"C:\Program Files\Epic Games\UE_5.9\Engine", r"C:\WebShipProjects", r"C:\WebShipData", "2"], str(d))
        from webship import machine as m
        check("machine.ps1 knows blender_exe (null by default, as machine.py)", m.DEFAULTS["blender_exe"] is None
              and "blender_exe" in (INSTALL / "machine.ps1").read_text(encoding="ascii"))
        check("machine.ps1 defaults equal machine.py DEFAULTS",
              d[:3] == [m.DEFAULTS["engine_dir"], m.DEFAULTS["projects_root"], m.DEFAULTS["data_root"]])
        # a BOM (what Set-Content -Encoding UTF8 writes) must still load, like machine.load
        f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"projects_root": "D:\\P", "engine_dir": None, "max_editors": 4}).encode())
        code, out = ps(["-Command", cmd % (INSTALL / "machine.ps1")], env={"WEBSHIP_MACHINE": str(f)})
        d = out.strip().splitlines()
        check("machine.ps1 reads the file (BOM ok), null keeps the default", d == [m.DEFAULTS["engine_dir"], "D:\\P", m.DEFAULTS["data_root"], "4"], str(d))
        f.write_text("{ not json", encoding="utf-8")
        code, out = ps(["-Command", cmd % (INSTALL / "machine.ps1")], env={"WEBSHIP_MACHINE": str(f)})
        check("machine.ps1: a broken file throws, not the defaults", "does not parse" in out, out.strip()[:200])


def test_scripts_use_machine_json():
    for name in ("tm-intake.ps1", "tm-step.ps1", "webship.ps1", "install-into-project.ps1", "test-ui.ps1", "three/export-all.ps1"):
        t = (ROOT / "Tools" / name).read_text(encoding="utf-8-sig")
        check(f"{name}: engine default comes from machine.json", 'install\\machine.ps1' in t and "Get-WebShipMachine" in t)
        check(f"{name}: no hard-coded engine folder default", not re.search(r'\$EngineDir\s*=\s*"C:', t))
    for name in ("tm-intake.ps1", "tm-step.ps1", "webship.ps1", "install-into-project.ps1", "tm_intake.py"):
        t = (ROOT / "Tools" / name).read_text(encoding="utf-8-sig")
        check(f"{name}: no E:\\UE5Projects", "E:\\UE5Projects" not in t and "E:/UE5Projects" not in t)
    t = (ROOT / "Tools" / "tm_intake.py").read_text(encoding="utf-8")
    check("tm_intake.py defaults from machine.load()", "machine.load()" in t and 'default=mach["projects_root"]' in t)


def test_versions_and_tile():
    from webship import machine_report as mr
    ps1 = (INSTALL / "Install-WebShip.ps1").read_text(encoding="ascii")
    m = re.search(r'\$SupportedTwinmotion = @\(([^)]*)\)', ps1)
    ps_list = tuple(re.findall(r'"([^"]+)"', m.group(1))) if m else ()
    check("supported Twinmotion: Install-WebShip.ps1 == machine_report.py", ps_list == tuple(mr.SUPPORTED_TWINMOTION), f"{ps_list} vs {mr.SUPPORTED_TWINMOTION}")
    target = re.search(r'\$TwinmotionTarget = "([^"]+)"', ps1)
    check("the Twinmotion the installer installs is supported", target and target.group(1) in ps_list)
    check("machine.json gets the newest Twinmotion WITH a driver profile", "twinmotion_version=$tmVer" in ps1 and "Tools\\twinmotion\\profiles" in ps1)
    check("an installed Blender is kept; -UpgradeBlender upgrades it", "$p.Upgrade -and $UpgradeBlender" in ps1 and "& $winget upgrade --id $p.Id" in ps1)
    check("Twinmotion 2027.1 is enforced: only that version counts as installed",
          ps1.count("Where-Object { $_.Version -eq $TwinmotionTarget })") >= 2 and "$SupportedTwinmotion -contains $_.Version })" not in ps1)
    check("installer target == machine_report REQUIRED_TWINMOTION", target and target.group(1) == mr.REQUIRED_TWINMOTION)
    t = (INSTALL / "Test-WebShipMachine.ps1").read_text(encoding="ascii")
    check("Test-WebShipMachine.ps1 bakes, exports and checks the backdrop", "-Step\", \"bake\"" in t.replace('"', '\\"') or ("\"bake\"" in t and "export-all.ps1" in t and "backdrop" in t))
    check("Unreal offline installer runs silently with Source kept (GPU Lightmass patch)", "/qn" in ps1 and "ENGINE_SOURCE_CHECKED=1" in ps1)
    # the WebShip tile: category in the plugin's Templates folder, the template names its key, the icon is there
    cat = ROOT / "Plugins" / "WebShip" / "Templates" / "TemplateCategories.ini"
    t = cat.read_text(encoding="utf-8-sig") if cat.is_file() else ""
    key = re.search(r'Categories=\(Key="([^"]+)".*Icon="([^"]+)".*IsMajorCategory=true\)', t)
    check("TemplateCategories.ini defines a major category", bool(key), t[:200])
    if key:
        icon = cat.parent / key.group(2)
        ok = icon.is_file() and icon.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        wh = tuple(int.from_bytes(icon.read_bytes()[i:i + 4], "big") for i in (16, 20)) if ok else None
        check("category icon is a 600x200 PNG (Epic's banner size)", wh == (600, 200), str(wh))
        defs = (ROOT / "Tools" / "template" / "TP_WebXR_BP" / "Config" / "TemplateDefs.ini").read_text(encoding="utf-8-sig")
        check("the WebXR template names the WebShip category (and keeps AEC)",
              re.search(r"(?m)^Categories=%s\s*$" % re.escape(key.group(1)), defs) and re.search(r"(?m)^Categories=AEC\s*$", defs))
    for sub in (ROOT / "Plugins" / "WebShip" / "Templates").iterdir():
        if sub.is_dir() and list(sub.glob("*.uproject")):
            check(f"plugin Templates\\{sub.name} is no project template (no TemplateDefs.ini: no tile with a warning)",
                  not (sub / "Config" / "TemplateDefs.ini").exists())
    g = (INSTALL / "Get-WebShip.ps1").read_text(encoding="ascii")
    check("Get-WebShip.ps1 checks SHA-256 and never deletes a toolkit (renames it)", "Get-FileHash" in g and "Move($Dest, $old)" in g
          and "SHA256SUMS.txt" in g and ".git" in g)


def test_update_guards():
    """The update never waits on a plugin DLL an open Unreal holds, and the toolkit has every script the panel starts."""
    src = (INSTALL / "Install-WebShip.ps1").read_text(encoding="utf-8-sig")
    named = re.search(r"\$missing = @\(([^)]*)\)", src)
    names = re.findall(r'"([^"]+)"', named.group(1)) if named else []
    check("the installer checks the scripts the panel's buttons start", "prepare.ps1" in names and "setup-project.ps1" in names and "three\\export-all.ps1" in names, str(names))
    check("and this toolkit has them", names and all((ROOT / "Tools" / n).is_file() for n in names))
    copies = [ln for ln in src.splitlines() if "& robocopy" in ln and "/MIR" in ln and " /L " not in ln]
    check("every robocopy that writes has a retry limit", len(copies) == 3 and all("/R:" in ln and "/W:" in ln for ln in copies), str(copies))
    fn = re.search(r"(?ms)^function Get-OpenEditors \{.*?^\}", src).group(0)
    with tempfile.TemporaryDirectory() as tmp:
        ours, other = Path(tmp) / "UE" / "Engine", Path(tmp) / "UE_old" / "Engine"
        exe = ours / "Binaries" / "Win64" / "UnrealEditor.exe"           # a stand-in editor: ping under its name
        exe.parent.mkdir(parents=True)
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", exe)

        def ask(engine):
            r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"$EngineDir = '{engine}'\n{fn}\n"
                                "'[' + ((Get-OpenEditors) -join ',') + ']'"], capture_output=True, text=True)
            return r.stdout.strip()
        p = subprocess.Popen([str(exe), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            check("an editor open from this engine is found", str(p.pid) in ask(ours), ask(ours))
            check("one from another engine is not", str(p.pid) not in ask(other), ask(other))
        finally:
            p.kill()
            p.wait()
        check("closed: nothing found", ask(ours) == "[]", ask(ours))


def test_copy_twinmotion():
    """Copy-Twinmotion.ps1 on temp folders: publish (no .egstore, share.json), install (checked, adds never deletes,
    marker), a share changed after publishing refused. No admin, no Program Files, no prerequisites, no shortcut."""
    script = INSTALL / "Copy-Twinmotion.ps1"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "Twinmotion2027.1"
        exe = src / "Twinmotion" / "Binaries" / "Win64" / "TwinmotionCookedEditor-Win64-Shipping.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ" + b"x" * 1000)
        (src / "Twinmotion" / "Content").mkdir()
        (src / "Twinmotion" / "Content" / "a.pak").write_bytes(b"p" * 5000)
        (src / ".egstore").mkdir()
        (src / ".egstore" / "x.manifest").write_text("launcher")
        share, dest = tmp / "share", tmp / "dest"
        code, out = ps(["-File", str(script), "-Action", "Publish", "-Folder", str(src), "-Share", str(share), "-Version", "2027.1"])
        check("Copy-Twinmotion Publish PASS", code == 0 and "WEBSHIP_TMCOPY PASS" in out, out[-300:])
        m = json.loads((share / "share.json").read_text(encoding="utf-8")) if (share / "share.json").exists() else {}
        check("publish: share.json counts the program files only", m.get("files") == 2 and m.get("bytes") == 6002 and m.get("version") == "2027.1", str(m))
        check("publish: the Launcher's .egstore is not copied", not (share / ".egstore").exists())
        dest.mkdir()
        (dest / "keep.txt").write_text("mine")
        code, out = ps(["-File", str(script), "-Action", "Install", "-Share", str(share), "-Folder", str(dest), "-Version", "2027.1",
                        "-NoPrereqs", "-NoShortcut"])
        check("Copy-Twinmotion Install PASS", code == 0 and "WEBSHIP_TMCOPY PASS" in out, out[-300:])
        check("install: the program is there, share.json is not", (dest / exe.relative_to(src)).is_file() and not (dest / "share.json").exists())
        check("install: never deletes (a file already in the folder stays)", (dest / "keep.txt").read_text() == "mine")
        mark = json.loads((dest / ".webship-copied").read_text(encoding="utf-8")) if (dest / ".webship-copied").exists() else {}
        check("install: .webship-copied records the share", mark.get("version") == "2027.1" and mark.get("share") == str(share), str(mark))
        code, out = ps(["-File", str(script), "-Action", "Install", "-Share", str(share), "-Folder", str(tmp / "d2"), "-Version", "2026.2",
                        "-NoPrereqs", "-NoShortcut"])
        check("install: another version than asked is refused", code == 1 and "not 2026.2" in out, out[-200:])
        (share / "Twinmotion" / "Content" / "b.pak").write_bytes(b"q")
        code, out = ps(["-File", str(script), "-Action", "Install", "-Share", str(share), "-Folder", str(tmp / "d3"), "-NoPrereqs", "-NoShortcut"])
        check("install: a share changed after publishing is refused", code == 1 and "changed since it was published" in out, out[-200:])
    ps1 = (INSTALL / "Install-WebShip.ps1").read_text(encoding="ascii")
    check("Install-WebShip.ps1 installs a missing 2027.1 from the share, and -ShareTwinmotion publishes",
          "-Action Install -Share $tmShare" in ps1 and "-Action Publish -Share $tmShareDir" in ps1)


def make_toolkit(root, version, build):
    """A stand-in release toolkit: the real install scripts, a fake compiled plugin, a setup-pc.ps1 that only passes."""
    plug = root / "Plugins" / "WebShip"
    (plug / "Binaries" / "Win64").mkdir(parents=True)
    (plug / "WebShip.uplugin").write_text(json.dumps({"VersionName": version}))
    (plug / "Binaries" / "Win64" / "UnrealEditor-WebShipEditor.dll").write_bytes(f"dll {version}".encode())
    (plug / "Binaries" / "Win64" / "UnrealEditor.modules").write_text(json.dumps({"BuildId": build}))
    (root / "Tools" / "three").mkdir(parents=True)
    shutil.copytree(INSTALL, root / "Tools" / "install")
    for n in ("webship.ps1", "tm-step.ps1", "prepare.ps1", "setup-project.ps1", "setup-pc.ps1", "three/export-all.ps1"):
        (root / "Tools" / n).write_text("exit 0\n")
    return root


def make_engine(root, build):
    """A stand-in engine: only what the installer reads (no Python: machine.json is never written)."""
    (root / "Build").mkdir(parents=True)
    (root / "Build" / "Build.version").write_text(json.dumps({"MajorVersion": 5, "MinorVersion": 9, "PatchVersion": 0, "Changelist": int(build)}))
    b = root / "Binaries" / "Win64"
    b.mkdir(parents=True)
    (b / "UnrealEditor.modules").write_text(json.dumps({"BuildId": build}))
    (root / "Plugins").mkdir()
    return root


def line_of(out, what):
    return next((ln for ln in out.splitlines() if re.match(r"^\[( OK |WARN|FAIL|TODO)\] " + re.escape(what), ln)), "")


def test_engine_build():
    """A plugin made for another build of 5.9 is refused, on a first install and on an update, and nothing is copied."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        tk = make_toolkit(tmp / "tk", "0.6.8", "200")
        env = {"WEBSHIP_MACHINE": str(tmp / "machine.json")}

        def run(eng, *more):
            return ps(["-File", str(tk / "Tools" / "install" / "Install-WebShip.ps1"), "-SkipWinget", "-SkipEpic", "-EngineDir", str(eng),
                       "-DataRoot", str(tmp / "data"), "-ProjectsRoot", str(tmp / "proj"), *more], env=env)
        for build, hint in (("100", "update Unreal"), ("300", "release made for your Unreal")):
            eng = make_engine(tmp / build / "Engine", build)
            for more in (["-CheckOnly"], []):
                code, out = run(eng, *more)
                ln = line_of(out, "Engine plugin")
                check(f"engine build {build}, plugin for 200 {more}: refused, says what to do",
                      ln.startswith("[FAIL]") and hint in ln and code == 1 and "WEBSHIP_INSTALL FAIL" in out, ln or out[-300:])
            dst = eng / "Plugins" / "Marketplace" / "WebShip"
            check(f"engine build {build}: nothing copied", not (dst / "WebShip.uplugin").exists())
            dst.mkdir(parents=True, exist_ok=True)
            (dst / ".webship-version").write_text("0.6.6\n")
            (dst / "mine.txt").write_text("the one that works")
            code, out = run(eng, "-Update")
            check(f"engine build {build}: an update does not replace the installed plugin", line_of(out, "Engine plugin").startswith("[FAIL]")
                  and (dst / "mine.txt").exists() and (dst / ".webship-version").read_text().strip() == "0.6.6", line_of(out, "Engine plugin"))
        eng = make_engine(tmp / "200" / "Engine", "200")
        code, out = run(eng)
        dst = eng / "Plugins" / "Marketplace" / "WebShip"
        check("the same build: installed", line_of(out, "Engine plugin").startswith("[ OK ]") and (dst / ".webship-version").read_text().strip() == "0.6.8",
              line_of(out, "Engine plugin") or out[-300:])


def test_interrupted_update():
    """Get-WebShip.ps1 on a stand-in release (no network): an update stopped by an open Unreal is finished by the next run."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        dest = make_toolkit(tmp / "WebShip", "0.6.6", "200")
        eng = make_engine(tmp / "UE" / "Engine", "200")
        dst = eng / "Plugins" / "Marketplace" / "WebShip"
        shutil.copytree(dest / "Plugins" / "WebShip", dst)
        (dst / ".webship-version").write_text("0.6.6\n")
        make_toolkit(tmp / "new" / "WebShip", "0.6.8", "200")
        name = "WebShip-0.6.8-UE5.9.0-Toolkit.zip"
        z = Path(shutil.make_archive(str(tmp / name[:-4]), "zip", tmp / "new", "WebShip"))
        rel = {"tag_name": "v0.6.8", "assets": [{"name": name, "size": z.stat().st_size, "browser_download_url": "local",
                                                 "digest": "sha256:" + hashlib.sha256(z.read_bytes()).hexdigest()}]}
        (tmp / "rel.json").write_text(json.dumps(rel))
        (tmp / "machine.json").write_text(json.dumps({"engine_dir": str(eng)}))
        run = (f"function Invoke-RestMethod {{ Get-Content -Raw '{tmp / 'rel.json'}' | ConvertFrom-Json }}\n"
               f"function Invoke-WebRequest {{ param($Uri, $OutFile, $Headers, [switch]$UseBasicParsing) Copy-Item '{z}' $OutFile }}\n"
               f"& '{INSTALL / 'Get-WebShip.ps1'}' -Dest '{dest}' -DataRoot '{tmp / 'data'}' -ProjectsRoot '{tmp / 'proj'}' -SkipWinget -SkipEpic")
        env = {"WEBSHIP_MACHINE": str(tmp / "machine.json")}
        exe = eng / "Binaries" / "Win64" / "UnrealEditor.exe"           # a stand-in editor: ping under its name
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", exe)
        p = subprocess.Popen([str(exe), "-n", "120", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            code, out = ps(["-Command", run], env=env)
        finally:
            p.kill()
            p.wait()
        ln = line_of(out, "Engine plugin")
        check("update with Unreal open: FAIL, the old plugin stays", ln.startswith("[FAIL]") and "Unreal is open" in ln and code == 1
              and (dst / ".webship-version").read_text().strip() == "0.6.6", ln or out[-400:])
        check("the new toolkit is there, the old one renamed", json.loads((dest / "Plugins/WebShip/WebShip.uplugin").read_text())["VersionName"] == "0.6.8"
              and len(list(tmp.glob("WebShip-0.6.6-*"))) == 1)
        code, out = ps(["-Command", run], env=env)
        ln = line_of(out, "Engine plugin")
        check("run again: toolkit kept, the plugin is updated", "already in" in out and ln.startswith("[ OK ]")
              and (dst / ".webship-version").read_text().strip() == "0.6.8"
              and (dst / "Binaries/Win64/UnrealEditor-WebShipEditor.dll").read_bytes() == b"dll 0.6.8", ln or out[-400:])


def make_release(tmp, version="0.6.8"):
    """A stand-in GitHub release in tmp; returns the PowerShell lines that answer Get-WebShip.ps1's two web calls with it."""
    make_toolkit(tmp / "new" / "WebShip", version, "200")
    name = f"WebShip-{version}-UE5.9.0-Toolkit.zip"
    z = Path(shutil.make_archive(str(tmp / name[:-4]), "zip", tmp / "new", "WebShip"))
    (tmp / "rel.json").write_text(json.dumps({"tag_name": f"v{version}", "assets": [
        {"name": name, "size": z.stat().st_size, "browser_download_url": "local", "digest": "sha256:" + hashlib.sha256(z.read_bytes()).hexdigest()}]}))
    return (f"function Invoke-RestMethod {{ Get-Content -Raw '{tmp / 'rel.json'}' | ConvertFrom-Json }}\n"
            f"function Invoke-WebRequest {{ param($Uri, $OutFile, $Headers, [switch]$UseBasicParsing) Copy-Item '{z}' $OutFile }}\n")


def version_in(d):
    f = Path(d) / "Plugins/WebShip/WebShip.uplugin"
    return json.loads(f.read_text())["VersionName"] if f.is_file() else None


def test_update_swap():
    """The old toolkit leaves its place only once the new one is downloaded, checked and unpacked."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        web = make_release(tmp)
        env = {"WEBSHIP_MACHINE": str(tmp / "none.json")}
        get = f"& '{INSTALL / 'Get-WebShip.ps1'}' -NoInstall -Dest "
        beside = lambda d: sorted(p.name for p in d.parent.iterdir() if p != d)
        broken = {"the download fails": "function Invoke-WebRequest { throw 'no network' }\n",
                  "the download is damaged": "function Invoke-WebRequest { param($Uri, $OutFile, $Headers, [switch]$UseBasicParsing) Set-Content $OutFile 'half a file' }\n"}
        for i, (what, bad) in enumerate(broken.items()):
            dest = make_toolkit(tmp / f"b{i}" / "WebShip", "0.6.6", "200")
            before = tree(dest)
            code, out = ps(["-Command", web + bad + get + f"'{dest}'"], env=env)
            check(f"{what}: FAIL, the toolkit stays as it was", code == 1 and "WEBSHIP_INSTALL FAIL" in out and tree(dest) == before and not beside(dest),
                  f"{code} {beside(dest)} {out[-200:]}")
        dest = make_toolkit(tmp / "in" / "WebShip", "0.6.6", "200")
        code, out = ps(["-Command", web + get + f"'{dest}'"], env=env, cwd=dest / "Tools" / "install")
        check("started from inside the toolkit folder: updated", code == 0 and version_in(dest) == "0.6.8" and len(beside(dest)) == 1
              and beside(dest)[0].startswith("WebShip-0.6.6-"), f"{code} {beside(dest)} {out[-300:]}")
        dest = make_toolkit(tmp / "held" / "WebShip", "0.6.6", "200")
        p = subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE"), "-n", "120", "127.0.0.1"], stdout=subprocess.DEVNULL, cwd=dest / "Tools")
        try:
            code, out = ps(["-Command", web + get + f"'{dest}'"], env=env)
        finally:
            p.kill()
            p.wait()
        check("another program holds the folder: says so, nothing changed", code == 1 and "is in use, so nothing was changed" in out
              and version_in(dest) == "0.6.6" and not beside(dest), f"{code} {beside(dest)} {out[-300:]}")
        dest = make_toolkit(tmp / "back" / "WebShip", "0.6.6", "200")
        before = tree(dest)
        lose = "function Write-Host { param($Object, $ForegroundColor) if (\"$Object\" -match 'is renamed to') { Remove-Item '" + str(dest) + ".new-*' -Recurse -Force }; [Console]::WriteLine($Object) }\n"
        code, out = ps(["-Command", web + lose + get + f"'{dest}'"], env=env)
        check("the new folder cannot be put in place: the old one is put back", code == 1 and "the old one is back in its place" in out
              and tree(dest) == before and not beside(dest), f"{code} {beside(dest)} {out[-300:]}")
        dest = tmp / "fresh" / "sub" / "WebShip"
        code, out = ps(["-Command", web + get + "'.\\sub\\WebShip'"], env=env, cwd=dest.parents[1].mkdir() or dest.parents[1])
        check("a first install, -Dest given as a relative path", code == 0 and version_in(dest) == "0.6.8" and not beside(dest), f"{code} {out[-300:]}")


def test_update_keeps_machine():
    """Without -Dest and -Role an update goes where WebShip is on this PC and leaves the machine's role alone."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        web = make_release(tmp)
        there, own = make_toolkit(tmp / "D" / "Tools3D", "0.6.6", "200"), make_toolkit(tmp / "own" / "WebShip", "0.6.6", "200")
        mfile = tmp / "machine.json"
        env = {"WEBSHIP_MACHINE": str(mfile)}
        mfile.write_text(json.dumps({"webship_root": str(there), "role": "buildnode", "engine_dir": str(tmp / "noengine")}))
        more = f" -SkipWinget -SkipEpic -DataRoot '{tmp / 'data'}' -ProjectsRoot '{tmp / 'proj'}'"
        # -Dest is left out here: a script without the fix would go to C:\\WebShip, so it is only run once it has no such default
        if '[string] $Dest = ' in (INSTALL / "Get-WebShip.ps1").read_text():
            check("Get-WebShip.ps1 without -Dest updates the toolkit in use", False, "the default is a fixed folder")
        else:
            code, out = ps(["-Command", web + f"& '{own / 'Tools/install/Get-WebShip.ps1'}'" + more], env=env)
            check("Get-WebShip.ps1 without -Dest updates the toolkit in use (machine.json)", version_in(there) == "0.6.8" and version_in(own) == "0.6.6", out[:300])
            check("and the installer it starts keeps the build node a build node", "role=BuildNode" in out, out[:600])
            for what, root in (("machine.json names no folder", None), ("machine.json names a folder that is gone", "Q:\\gone\\WebShip")):
                shutil.rmtree(own.parent)         # the toolkit set aside before too: its name holds the time to the second
                make_toolkit(own, "0.6.6", "200")
                mfile.write_text(json.dumps({"webship_root": root}))
                code, out = ps(["-Command", web + f"& '{own / 'Tools/install/Get-WebShip.ps1'}' -NoInstall"], env=env)
                check(f"{what}: the toolkit the script is in", code == 0 and version_in(own) == "0.6.8", out[-300:])
            (there / ".git").mkdir()
            mfile.write_text(json.dumps({"webship_root": str(there)}))
            code, out = ps(["-Command", web + f"& '{own / 'Tools/install/Get-WebShip.ps1'}' -NoInstall"], env=env)
            check("machine.json names a git checkout: stops, says git pull", code == 1 and "git pull" in out, out[-300:])
        for role, args, want in (("buildnode", [], "BuildNode"), ("buildnode", ["-Role", "Workstation"], "Workstation"), (None, [], "Workstation")):
            mfile.write_text(json.dumps({"role": role, "engine_dir": str(tmp / "noengine")}))
            code, out = ps(["-File", str(INSTALL / "Install-WebShip.ps1"), "-CheckOnly", "-SkipWinget", "-DataRoot", str(tmp / "d"), "-ProjectsRoot", str(tmp / "p"), *args], env=env)
            check(f"Install-WebShip.ps1 {args} on a {role or 'new'} machine: {want}", f"role={want} " in out, next((x for x in out.splitlines() if "role=" in x), out[:200]))


def test_tools_for_every_account():
    """What an administrator installs is found from another account: the viewer tools and the Blender add-on."""
    from webship import three
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()                                # PowerShell prints long paths, %TEMP% may be a short one
        pf, admin, student = tmp / "PF", tmp / "admin", tmp / "student"
        shared = pf / "WebShip" / "tools"

        def put(root):
            for f in ("KTX-Software-4.4.2/bin/ktx.exe", "oidn-2.5.1.x64.windows/bin/oidnDenoise.exe"):
                (root / f).parent.mkdir(parents=True)
                (root / f).write_bytes(b"")
        base = {"ProgramFiles": str(pf), "ProgramW6432": str(pf), "WEBSHIP_MACHINE": str(tmp / "none.json"),
                "PATH": os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if not os.path.isfile(os.path.join(p, "ktx.exe")))}
        setup = lambda who, **more: ps(["-File", str(ROOT / "Tools/setup-pc.ps1"), "-CheckOnly"], env={**base, "LOCALAPPDATA": str(who), **more})[1]
        row = lambda out, what: next((x for x in out.splitlines() if x.startswith(what)), "")
        put(admin / "WebShip")
        out = setup(admin, WEBSHIP_SHARED_TOOLS=str(shared))
        for what in ("KTX-Software", "Open Image Denoise"):
            check(f"setup-pc.ps1 for every account: a {what} only the administrator has is not enough", "WARN" in row(out, what) and "only this account" in row(out, what), row(out, what))
        put(shared)
        old = {k: os.environ.get(k) for k in (*base, "LOCALAPPDATA", "WEBSHIP_SHARED_TOOLS")}
        try:
            os.environ.update({**base, "LOCALAPPDATA": str(student)})
            os.environ.pop("WEBSHIP_SHARED_TOOLS", None)
            check("the doctor finds the shared tools from another account", str(three.ktx_path()).startswith(str(shared)) and str(three.oidn_path()).startswith(str(shared)),
                  f"{three.ktx_path()} {three.oidn_path()}")
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        out = setup(student)
        for what in ("KTX-Software", "Open Image Denoise"):
            check(f"setup-pc.ps1 from another account finds the shared {what}", " OK " in row(out, what) and str(shared) in row(out, what), row(out, what))

        # the add-on: only the report here (the stand-in blender.exe cannot run)
        (pf / "Blender Foundation" / "Blender 5.3").mkdir(parents=True)
        (pf / "Blender Foundation" / "Blender 5.3" / "blender.exe").write_bytes(b"")
        ver = re.search(r'(?m)^version = "([^"]+)"', (ROOT / "Tools/blender/webship_export/blender_manifest.toml").read_text(encoding="utf-8")).group(1)
        user = tmp / "bl" / "extensions" / "user_default" / "webship_export"
        every = pf / "Blender Foundation" / "Blender 5.3" / "5.3" / "extensions" / "system" / "webship_export"

        def addon(**more):
            out = ps(["-File", str(INSTALL / "Install-WebShip.ps1"), "-CheckOnly", "-SkipWinget", "-DataRoot", str(tmp / "d"), "-ProjectsRoot", str(tmp / "p"),
                      "-EngineDir", str(tmp / "e")], env={**base, "BLENDER_USER_RESOURCES": str(tmp / "bl"), **more})[1]
            return line_of(out, "WebShip for Blender add-on")
        forall = {"WEBSHIP_SHARED_TOOLS": str(shared)}
        user.mkdir(parents=True)
        (user / "blender_manifest.toml").write_text(f'version = "{ver}"\n')
        ln = addon(**forall)
        check("the add-on in the administrator's Blender only: reported", ln.startswith("[WARN]") and "other accounts" in ln, ln)
        shutil.rmtree(user)
        every.mkdir(parents=True)
        (every / "blender_manifest.toml").write_text(f'version = "{ver}"\n')
        for more in (forall, {}):
            ln = addon(**more)
            check(f"the add-on installed for every account is found {list(more)}", ln.startswith("[ OK ]") and str(every) in ln, ln)
        (every / "blender_manifest.toml").write_text('version = "0.0.1"\n')
        ln = addon(**forall)
        check("an older one is reported", ln.startswith("[WARN]") and "0.0.1" in ln, ln)


def test_node_minimum():
    """One minimum, high enough for every package of the lock file; an older Node is named, not called missing."""
    from webship import machine_report as mr
    want = "%d.%d" % mr.MIN_NODE
    for f in (INSTALL / "Install-WebShip.ps1", ROOT / "Tools" / "setup-pc.ps1"):
        check(f"{f.name}: Node minimum is {want}", f'$MinNode = [version]"{want}"' in f.read_text(encoding="utf-8-sig"))
    need = max((tuple(int(x) for x in m) for v in json.loads((ROOT / "Tools/three/package-lock.json").read_text(encoding="utf-8"))["packages"].values()
                for m in re.findall(r"^>=(\d+)\.(\d+)", (v.get("engines") or {}).get("node", "") if isinstance(v.get("engines"), dict) else "")), default=(0, 0))
    check("the lock file's packages ask for no newer Node", need <= mr.MIN_NODE, str(need))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for ver, ok in (("22.11.0", False), ("22.12.0", True)):
            (tmp / "node.cmd").write_text(f"@echo v{ver}\n")
            env = {"PATH": str(tmp) + os.pathsep + os.environ["PATH"], "WEBSHIP_MACHINE": str(tmp / "none.json")}
            code, out = ps(["-File", str(ROOT / "Tools" / "setup-pc.ps1"), "-CheckOnly"], env=env)
            ln = next((x for x in out.splitlines() if x.startswith("Node.js")), "")
            check(f"setup-pc.ps1: Node {ver}", ("OK" in ln) == ok and (ok or "older than 22.12" in ln), ln)
            code, out = ps(["-File", str(INSTALL / "Install-WebShip.ps1"), "-CheckOnly", "-SkipWinget", "-DataRoot", str(tmp / "d"),
                            "-ProjectsRoot", str(tmp / "p"), "-EngineDir", str(tmp / "e")], env=env)
            ln = line_of(out, "Node.js")
            check(f"Install-WebShip.ps1: Node {ver}", ln.startswith("[ OK ]") if ok else ln.startswith("[FAIL]") and "older than 22.12" in ln, ln)


def fake_run(argv):
    return {"nvidia-smi": "NVIDIA GeForce RTX 4090, 24564, 561.09\n", "node": "v22.12.0\n", "git": "git version 2.45.0\n",
            "docker": "Docker version 27.0.1\n"}.get(argv[0])


def test_report():
    from webship import machine as m
    from webship import machine_report as mr
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        eng = tmp / "UE_5.9" / "Engine"
        (eng / "Build").mkdir(parents=True)
        (eng / "Build" / "Build.version").write_text(json.dumps({"MajorVersion": 5, "MinorVersion": 9, "PatchVersion": 0}))
        py = eng / "Binaries" / "ThirdParty" / "Python3" / "Win64"
        py.mkdir(parents=True)
        (py / "python.exe").write_bytes(b"")
        plug = eng / "Plugins" / "Marketplace" / "WebShip"
        plug.mkdir(parents=True)
        (plug / ".webship-version").write_text("0.2.0\n")
        tm = tmp / "pf" / "Epic Games" / "Twinmotion2026.2" / "Twinmotion" / "Binaries" / "Win64"
        tm.mkdir(parents=True)
        (tm / "TwinmotionCookedEditor-Win64-Shipping.exe").write_bytes(b"")
        s = dict(m.DEFAULTS, engine_dir=str(eng), data_root=str(tmp / "data"), projects_root=str(tmp / "proj"))
        (tmp / "data" / "machines").mkdir(parents=True)

        found = mr.find_twinmotion(None, str(tmp / "nodat.dat"), [str(tmp / "pf")])
        check("find_twinmotion: standard folder, version from the name", found and found["version"] == "2026.2", str(found))
        rep = mr.collect(s, run=fake_run, launcher_dat=str(tmp / "nodat.dat"), program_roots=[str(tmp / "pf")])
        by = {c["name"]: c for c in rep["checks"]}
        check("report: UE 5.9.0", by["Unreal Engine"]["status"] == "ok" and rep["versions"]["unreal"] == "5.9.0")
        check("report: Twinmotion 2026.2", rep["versions"]["twinmotion"] == "2026.2" and by["Twinmotion"]["status"] == "ok")
        check("report: 2027.1 enforced, only 2026.2 installed -> FAIL line", by["Twinmotion 2027.1 (required)"]["status"] == "fail")
        tm27 = tmp / "pf" / "Epic Games" / "Twinmotion2027.1" / "Twinmotion" / "Binaries" / "Win64"
        tm27.mkdir(parents=True)
        (tm27 / "TwinmotionCookedEditor-Win64-Shipping.exe").write_bytes(b"")
        rep27 = mr.collect(s, run=fake_run, launcher_dat=str(tmp / "nodat.dat"), program_roots=[str(tmp / "pf")])
        by27 = {c["name"]: c for c in rep27["checks"]}
        check("report: 2027.1 installed beside 2026.2 -> required line OK", by27["Twinmotion 2027.1 (required)"]["status"] == "ok"
              and len(mr.all_twinmotion(None, str(tmp / "nodat.dat"), [str(tmp / "pf")])) == 2)
        import shutil as _sh
        _sh.rmtree(tmp / "pf" / "Epic Games" / "Twinmotion2027.1")
        # the Launcher updates in place: a folder named 2026.2 holding 2027.1 is 2027.1 (its version file says so)
        vf = tm / "StaticConfig"
        vf.mkdir()
        (vf / "online.cloudpublishing").write_text("2027.1.0")
        inplace = mr.find_twinmotion(None, str(tmp / "nodat.dat"), [str(tmp / "pf")])
        check("find_twinmotion: version file beats the folder name", inplace and inplace["version"] == "2027.1", str(inplace))
        hinted = mr.all_twinmotion(str(tm / "TwinmotionCookedEditor-Win64-Shipping.exe"), str(tmp / "nodat.dat"), [])
        check("all_twinmotion: machine.json exe hint reads the version file too", hinted and hinted[0]["version"] == "2027.1", str(hinted))
        repin = mr.collect(s, run=fake_run, launcher_dat=str(tmp / "nodat.dat"), program_roots=[str(tmp / "pf")])
        byin = {c["name"]: c for c in repin["checks"]}
        check("report: 2027.1 updated in place in a 2026.2 folder -> required line OK", byin["Twinmotion 2027.1 (required)"]["status"] == "ok")
        _sh.rmtree(vf)
        check("report: GPU, driver, VRAM", by["NVIDIA GPU"]["status"] == "ok" and "24564 MB" in by["NVIDIA GPU"]["detail"] and "561.09" in by["NVIDIA GPU"]["detail"])
        check("report: Node 22.12 ok", rep["versions"]["node"] == "22.12.0" and by["Node.js"]["status"] == "ok")
        for nv, want in (("v22.11.0", "fail"), ("v20.19.0", "fail"), ("v22.12.0", "ok"), ("v24.1.0", "ok"), ("junk", "fail")):
            r = mr.collect(s, run=lambda a, nv=nv: nv + "\n" if a[0] == "node" else fake_run(a), launcher_dat=str(tmp / "nodat.dat"), program_roots=[])
            got = {c["name"]: c for c in r["checks"]}["Node.js"]
            check(f"report: Node {nv} -> {want}", got["status"] == want and (want == "ok" or "22.12" in got["detail"]), str(got))
        check("report: engine plugin older than toolkit warns", by["WebShip engine plugin"]["status"] == "warn" and "-Update" in by["WebShip engine plugin"]["detail"])
        check("report: Blender line (OK or WARN: optional)", by["Blender"]["status"] in ("ok", "warn") and "blender" in rep["versions"])
        check("report: free space lines", any(c["name"].startswith("free space") for c in rep["checks"]))
        bad = mr.collect(dict(s, engine_dir=str(tmp / "nope")), run=lambda a: None, launcher_dat=str(tmp / "nodat.dat"), program_roots=[])
        check("report: missing UE / node / GPU -> FAIL overall", bad["ok"] is False and
              {c["name"] for c in bad["checks"] if c["status"] == "fail"} >= {"Unreal Engine", "Node.js"})

        paths = mr.write(dict(rep27, host="PC-A"), tmp / "data" / "machines")
        (tmp / "data" / "machines" / "install-PC-A-2026-12-12.log").write_text("not a report")
        (tmp / "data" / "machines" / "junk.json").write_text("[1,2]")
        mr.write(dict(bad, host="PC-B"), tmp / "data" / "machines")
        d = tmp / "data" / "machines"
        check("report: <host>.json written and valid", json.loads((d / "PC-A.json").read_text())["host"] == "PC-A")
        h = (d / "PC-A.html").read_text(encoding="utf-8")
        check("report: <host>.html has the checks, no external resource",
              "Unreal Engine" in h and "5.9.0" in h and not re.search(r'(src|href)="https?://|@import|<script', h))
        ix = (d / "index.html").read_text(encoding="utf-8")
        check("fleet page lists every <host>.json (and only reports)", "PC-A.html" in ix and "PC-B.html" in ix and "junk" not in ix and "install-PC-A" not in ix)
        check("fleet page marks PASS and FAIL", "PASS" in ix and "FAIL" in ix)
        check("write() returns the three files", all(Path(paths[k]).is_file() for k in ("json", "html", "index")))

        # the doctor CLI mode: pure Python, writes under --data-root, exit code = PASS/FAIL
        env = dict(os.environ, WEBSHIP_MACHINE=str(tmp / "none.json"))
        r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "Plugins/WebShip/Content/Python/webship/doctor.py"),
                            "--machine", "--engine", str(eng), "--data-root", str(tmp / "cli")], capture_output=True, text=True, env=env)
        check("doctor --machine runs and prints WEBSHIP_MACHINE_REPORT", "WEBSHIP_MACHINE_REPORT" in r.stdout, (r.stdout + r.stderr)[-300:])
        check("doctor --machine wrote host json + html + index", len(list((tmp / "cli" / "machines").glob("*"))) == 3)


def test_machine_cli():
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "m.json"
        env = dict(os.environ, WEBSHIP_MACHINE=str(f))
        cli = str(ROOT / "Plugins/WebShip/Content/Python/webship/machine.py")
        r = subprocess.run([sys.executable, "-I", "-B", cli, "set", "role=buildnode", "gpus=2", r"data_root=D:\Data"], capture_output=True, text=True, env=env)
        d = json.loads(f.read_bytes().decode("utf-8")) if f.exists() else {}
        check("machine.py set writes machine.json without a BOM", r.returncode == 0 and not f.read_bytes().startswith(b"\xef\xbb\xbf") and d.get("gpus") == 2 and d.get("role") == "buildnode", r.stdout + r.stderr)
        r = subprocess.run([sys.executable, "-I", "-B", cli, "set", "max_editors=3"], capture_output=True, text=True, env=env)
        d = json.loads(f.read_text())
        check("machine.py set merges (keeps earlier keys)", d["max_editors"] == 3 and d["role"] == "buildnode")
        r = subprocess.run([sys.executable, "-I", "-B", cli, "set", "bogus=1"], capture_output=True, text=True, env=env)
        check("machine.py set refuses an unknown key", r.returncode == 2)


def main():
    for t in (test_parse, test_versions_and_tile, test_update_guards, test_node_minimum, test_engine_build, test_interrupted_update, test_update_swap, test_update_keeps_machine, test_tools_for_every_account, test_copy_twinmotion, test_machine_ps1, test_scripts_use_machine_json, test_report, test_machine_cli, test_check_only):
        t()
    print("PASS" if not FAILS else "FAIL: " + ", ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
