"""Tools/twinmotion/driver.py (W3, Twinmotion export without a click), with NO Twinmotion and NO real input: profiles,
coordinate math, the known-dialog table, the step engine against a FAKE desktop (windows appear / disappear, menus open on
hover, the Save dialog, the export writes the fixture), PNG writer / reader, the proof.

    python Tests/test_twinmotion_driver.py
"""

import json
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Tools" / "twinmotion"))

import driver  # noqa: E402
import pngio  # noqa: E402

FIXTURE = ROOT / "Tests" / "fixtures" / "tm_driver"
FAILS = []
PID = 4242
EXE = r"C:\Program Files\Epic Games\Twinmotion2025.2\Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe"
MAXIMISED = (-8, -8, 1928, 1088)          # 1920x1080 maximised (spike S1)
INVENTORY = {"oodle": True, "compressed_undecoded": 0,
             "kinds": {"object": 3, "material_standard": 2, "spot_light": 1, "area_light": 1, "viewpoint": 2}}


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------------------------------------ the fake desktop

class Fake:
    """A scripted desktop with a fake Twinmotion. Virtual clock: sleep() advances it and fires due events.
    Options: missing (the missing-images pop-up while loading), home (Home panel over the scene), warning (the
    'root folder' message box after Save), never_open, crash_at (virtual seconds after launch), operator (assisted:
    a simulated person opens the menu and presses Save), user_input_at (tick of the user's last input)."""

    def __init__(self, out_dir=None, **opt):
        self.opt = opt
        self.t = 1000.0
        self.events = []
        self.wins = {}                       # hwnd -> window dict (insertion order = z order, last on top)
        self.next_hwnd = 0x100
        self.running = bool(opt.get("already_running"))
        self.log_text = ""
        self.actions = []                    # what the driver did, in order
        self.stray = []                      # clicks that hit nothing
        self.killed = []
        self.cursor_pos = (500, 500)
        self.user_input = opt.get("user_input_at", -10_000_000)
        self.texts = {}
        self.clipboard = None
        self.notified = []
        self.cmd = None
        self.menu = self.sub = self.home = self.save = None
        self.out_file = None
        self.fg, self.fg_at = 0, 0.0
        self.home_visible = False

    # -- clock
    def now(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.001)
        while True:
            due = sorted((e for e in self.events if e[0] <= self.t), key=lambda e: e[0])
            if not due:
                return
            e = due[0]
            self.events.remove(e)
            e[1]()

    def at(self, dt, fn):
        self.events.append((self.t + dt, fn))

    def tick_ms(self):
        return int(self.t * 1000)

    def last_input_ms(self):
        return self.user_input

    # -- processes
    def running_pids(self, names):
        return [PID] if self.running else []

    def launch(self, cmd):
        self.cmd = cmd
        self.running = True
        self.actions.append(("launch",))
        if self.opt.get("crash_at"):
            self.at(self.opt["crash_at"], self._crash)
        if self.opt.get("never_open"):
            return PID
        self.at(2, lambda: self._add("loading", "Progress dialog (Loading)", (660, 440, 1260, 640)))
        if self.opt.get("missing"):
            self.at(20, lambda: self._add("missing", "Missing image file dialog", (618, 244, 1302, 836)))
        else:
            self.at(30, self._opened)
        return PID

    def _crash(self):
        self.running = False
        self.wins.clear()

    def alive(self, pid):
        return self.running and pid == PID

    def kill(self, pid):
        self.killed.append(pid)
        self.running = False
        self.wins.clear()
        return True

    # -- windows
    def _add(self, key, title, rect, cls="UnrealWindow", pid=PID):
        h = self.next_hwnd
        self.next_hwnd += 0x10
        self.wins[h] = {"hwnd": h, "pid": pid, "cls": cls, "title": title, "rect": rect, "key": key}
        return h

    def _remove(self, key):
        for h in [h for h, w in self.wins.items() if w["key"] == key]:
            del self.wins[h]

    def _has(self, key):
        return any(w["key"] == key for w in self.wins.values())

    def _opened(self):
        copy = self.cmd.split('-OpenProject="', 1)[1].rstrip('"')
        self.log_text += f'[CProjectManager::tryToOpenProject()] Project file successfully opened: "{copy}"\n'
        self._remove("loading")
        self._add("main", "Twinmotion", (100, 100, 1300, 900))
        self.home_visible = bool(self.opt.get("home"))

    def windows(self, pids):
        return [dict(w) for w in self.wins.values() if w["pid"] in pids]

    def exists(self, hwnd):
        return hwnd in self.wins

    def rect(self, hwnd):
        return self.wins[hwnd]["rect"]

    def foreground(self):
        return self.fg

    def window_pid(self, hwnd):
        return self.wins[hwnd]["pid"] if hwnd in self.wins else 1

    def root_at(self, x, y):
        if self.t < self.opt.get("covered_until", 0) or (self.fg and self.t < self.fg_at + self.opt.get("redraw_s", 0)):
            return 0x1                        # another program's window is still drawn there
        for h, w in reversed(list(self.wins.items())):
            l, t, r, b = w["rect"]
            if l <= x < r and t <= y < b:
                return h
        return 0x1                            # the desktop: not Twinmotion

    def set_foreground(self, hwnd):
        if self.opt.get("no_focus"):
            return False
        if self.fg != hwnd:
            self.fg, self.fg_at = hwnd, self.t
        return True

    def maximize(self, hwnd):
        self.actions.append(("maximize", self.wins[hwnd]["key"]))
        self.wins[hwnd]["rect"] = MAXIMISED

    def dpi_scale(self, hwnd):
        return self.opt.get("dpi", 1.0)

    # -- input
    def cursor(self):
        return self.cursor_pos

    def move(self, x, y):
        self.cursor_pos = (x, y)
        self._hover(x, y)

    def _near(self, x, y, px, py, tol=6):
        return abs(x - px) <= tol and abs(y - py) <= tol

    def _inside(self, key, x, y):
        for w in self.wins.values():
            if w["key"] == key:
                l, t, r, b = w["rect"]
                if l <= x < r and t <= y < b:
                    return True
        return False

    def _hover(self, x, y):
        # menus open on hover; leaving every menu (a jump) closes them
        if self._has("menu"):
            if self._inside("menu", x, y) and self._near(x, y, 80, 331, 8) and not self._has("sub"):
                self._add("sub", "", (170, 320, 420, 400))
            elif not (self._inside("menu", x, y) or self._inside("sub", x, y)):
                self._remove("sub")
                self._remove("menu")

    def click(self):
        x, y = self.cursor_pos
        self.user_input = self.tick_ms()      # SendInput counts as input (GetLastInputInfo)
        self.actions.append(("click", x, y))
        if self._has("missing") and self._near(x, y, 618 + 442, 244 + 547):
            self._remove("missing")
            self.at(10, self._opened)
        elif self._has("msgbox"):
            self.stray.append((x, y))
        elif self.home_visible and self._near(x, y, 1859, 93):
            self.home_visible = False
        elif self._has("main") and not self._has("menu") and self._near(x, y, 16, 35):
            self._add("menu", "", (8, 40, 400, 700))
        elif self._has("sub") and self._near(x, y, 247, 356):          # Optimized; Standard is 25 px higher
            self._remove("sub")
            self._remove("menu")
            self.save = self._add("save", "Export to Datasmith", (500, 300, 1300, 900), cls="#32770")
        else:
            self.stray.append((x, y))

    def key(self, vk):
        self.actions.append(("key", vk))

    # -- screen: the colour under a point says what is there (home panel close X = red)
    def grab(self, rect):
        l, t, r, b = (int(v) for v in rect)
        w, h = min(r - l, 64), min(b - t, 64)
        if w <= 0 or h <= 0:
            return None
        if self.fg not in self.wins:
            return w, h, bytes((240, 240, 240)) * (w * h)        # another program's window covers Twinmotion
        cx, cy = (l + r) // 2, (t + b) // 2
        colour = bytes((200, 40, 40)) if self.home_visible and self._near(cx, cy, 1859, 93) else bytes((20, 20, 24))
        return w, h, colour * (w * h)

    # -- the Save dialog, by messages
    def find_child(self, hwnd, cls, parent_cls, ctrl_id):
        w = self.wins.get(hwnd)
        return hwnd + 1 if w and w["cls"] == "#32770" and cls == "Edit" and ctrl_id == 1001 else 0

    def set_text(self, hwnd, text):
        self.texts[hwnd] = text
        self.actions.append(("set_text", text))
        return True

    def get_text(self, hwnd):
        return self.texts.get(hwnd, "")

    def command(self, hwnd, cmd_id):
        self.actions.append(("command", cmd_id))
        if hwnd == self.save and cmd_id == 1:
            self._press_save()
        return True

    def _press_save(self):
        self.out_file = Path(self.texts[self.save + 1])
        self._remove("save")
        if self.opt.get("warning"):
            self._add("msgbox", "Message box dialog", (688, 416, 1232, 664))
            return
        self.log_text += "[Task] CExportToDatasmithFile::synchronize\n"
        self._add("progress", "Progress dialog (Export to Datasmith)", (660, 440, 1260, 640))
        self.at(20, self._write_export)
        self.at(25, lambda: self._remove("progress"))

    def _write_export(self):
        out = self.out_file.parent
        shutil.copy(FIXTURE / "mini.udatasmith", self.out_file)
        shutil.copytree(FIXTURE / "mini_Assets", out / f"{self.out_file.stem}_Assets", dirs_exist_ok=True)
        shutil.copytree(FIXTURE / "Content", out / "Content", dirs_exist_ok=True)

    def read_log(self, path, since):
        return self.log_text

    def set_clipboard(self, text):
        self.clipboard = text
        return True

    def notify(self, title, text):
        self.notified.append(text)
        if self.opt.get("operator"):
            # the person: File > Export > Optimized by hand (no driver input), then presses Save once it is filled
            def open_save():
                self.save = self._add("save", "Export to Datasmith", (500, 300, 1300, 900), cls="#32770")
                self.at(5, lambda: self.texts.get(self.save + 1) and self._press_save())
            self.at(30, open_save)


def run(tmp: Path, fake: Fake, **kw):
    tm = tmp / "mini.tm"
    if not tm.exists():
        tm.write_bytes(b"fake .tm for the driver test")
    out = (tmp / "out").resolve()            # the driver resolves it (a short 8.3 temp path becomes the long one)
    kw.setdefault("version", "2025.2")
    kw.setdefault("unattended", False)
    kw.setdefault("inventory", INVENTORY)
    logs = []
    res = driver.export(str(tm), str(out), kw.pop("timeout_s", 3600), log=logs.append, backend=fake, exe=EXE,
                        work_root=str(tmp), **kw)
    return res, logs, out, tm


def clicks(fake):
    return [a for a in fake.actions if a[0] in ("click", "maximize", "set_text", "command", "key")]


# ------------------------------------------------------------------------------------------------ tests

def test_profiles():
    profs = {}
    for v in ("2025.2", "2026.2", "2027.1"):
        raw = json.loads(driver.profile_path(v).read_text(encoding="utf-8"))
        errs = driver.validate_profile(raw)
        check(f"profile {v} valid", not errs, "; ".join(errs))
        profs[v] = raw
    check("2025.2 and 2027.1 calibrated, 2026.2 not yet", profs["2025.2"]["calibrated"] and profs["2027.1"]["calibrated"]
          and not profs["2026.2"]["calibrated"])
    ids = [s["id"] for s in profs["2025.2"]["steps"]]
    check("same step ids in all", all(ids == [s["id"] for s in p["steps"]] for p in profs.values()))
    p27 = {s["id"]: s for s in profs["2027.1"]["steps"]}
    crops = {}
    for sid in ("close_home", "file_menu", "export_item", "submenu", "optimized"):
        v = p27[sid].get("verify") or {}
        path = driver.PROFILES / str(v.get("crop"))
        if path.is_file():
            crops[sid] = driver.pngio.read(path)
        check(f"2027.1 {sid}: its crop is there, box and tolerance fit it", sid in crops
              and list(crops[sid][:2]) == v["box"] and v["tolerance"] < 13)
    close = [(a, b) for a in crops for b in crops if a < b
             and driver.pngio.mean_abs_diff(crops[a][2], crops[b][2]) <= p27[a]["verify"]["tolerance"]]
    check("2027.1: no crop passes for another", len(crops) == 5 and not close, str(close))
    check("spike sequence in order", ids.index("file_menu") < ids.index("export_item") < ids.index("submenu")
          < ids.index("optimized") < ids.index("save") < ids.index("export_done"))
    bad = json.loads(json.dumps(profs["2025.2"]))
    bad["launch_args"] = "-OpenProject"
    bad["steps"][0]["action"] = "teleport"
    bad["steps"][6]["at"]["anchor"] = "middle"
    bad["steps"][9]["window"] = "nope"
    bad["steps"][9]["on_dialog"] = {"ghost": "x"}
    bad["known_dialogs"][1]["reason"] = ""
    errs = " | ".join(driver.validate_profile(bad))
    for frag in ("{tm}", "teleport", "anchor", "window must name", "ghost", "needs a reason"):
        check(f"validate catches {frag}", frag in errs, errs if frag not in errs else "")
    try:
        driver.load_profile("1999.1")
        check("unknown version refused", False)
    except driver.DriverError as e:
        check("unknown version refused", "no driver profile" in e.reason and "2025.2" in e.reason)


def test_points():
    p = driver.point
    check("spike File (24,43) -> screen (16,35)", p(MAXIMISED, {"anchor": "top_left", "x": 24, "y": 43}) == (16, 35))
    check("spike Home X (1867,101) via top_right", p(MAXIMISED, {"anchor": "top_right", "x": -69, "y": 101})
          == (1867 - 8, 101 - 8))
    dlg = (618, 244, 1302, 836)                # 684 x 592, centred
    check("missing-files OK (442,547) via bottom_right", p(dlg, {"anchor": "bottom_right", "x": -242, "y": -45})
          == (618 + 442, 244 + 547))
    check("DPI 150 %: offsets x1.5", p((0, 0, 2000, 1000), {"anchor": "top_left", "x": 24, "y": 43}, 1.5) == (36, 64))
    check("4K: top_right keeps its offset from the corner",
          p((-8, -8, 3848, 2168), {"anchor": "top_right", "x": -69, "y": 101}) == (3779, 93))
    check("fractions scale with the window", p((100, 100, 1100, 600), {"fx": 0.5, "fy": 0.25}) == (600, 225))
    check("center anchor", p((0, 0, 100, 50), {"anchor": "center", "x": 5, "y": -5}) == (55, 20))
    g = driver.glide_points((88, 339), (255, 339), 6)
    check("glide ends on target, horizontal, <= 6 px apart", g[-1] == (255, 339) and all(y == 339 for _x, y in g)
          and all(abs(g[i + 1][0] - g[i][0]) <= 6 for i in range(len(g) - 1)) and g[0][0] - 88 <= 6, str(len(g)))
    check("glide to the same point is one move", driver.glide_points((5, 5), (5, 5)) == [(5, 5)])


def test_dialog_table():
    prof = driver.load_profile("2025.2")
    save = next(s for s in prof["steps"] if s["id"] == "save")
    w = lambda title, cls="UnrealWindow": {"title": title, "cls": cls}  # noqa: E731
    d = driver.dialog_decision
    check("missing images -> click", d(prof, w("Missing image file dialog"), None)[0] == "click")
    what, reason, _ = d(prof, w("Message box dialog"), None)
    check("message box -> fail", what == "fail" and "message box" in reason)
    what, reason, _ = d(prof, w("Message box dialog"), save)
    check("message box during save -> the root-folder reason", what == "fail" and "Content subfolder" in reason)
    check("main / progress / save are expected", all(d(prof, x, None)[0] == "expected" for x in (
        w("Twinmotion"), w("Progress dialog (Export to Datasmith)"), w("Export to Datasmith", "#32770"))))
    check("Save dialog title in an UnrealWindow is not the Save dialog",
          d(prof, w("Export to Datasmith"), None)[0] == "unknown")
    check("anything else -> unknown", d(prof, w("Sign in to Epic"), None)[0] == "unknown")
    check("on_dialog ignore", d(prof, w("Message box dialog"), {"on_dialog": {"message_box": "ignore"}})[0] == "ignore")


def test_happy_path():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        fake = Fake(missing=True, home=True)
        res, logs, out, tm = run(tmp, fake)
        check("happy: ok", res["ok"], res["reason"])
        check("happy: udatasmith in out", res["udatasmith"] == str(out / "mini.udatasmith"))
        check("happy: not assisted", res["assisted"] is False)
        seq = clicks(fake)
        expect = [("click", 1060, 791), ("maximize", "main"), ("click", 1859, 93), ("click", 16, 35),
                  ("click", 247, 356), ("set_text", str(out / "mini.udatasmith")), ("command", 1)]
        check("happy: actions in the spike's order", seq == expect, str(seq))
        check("happy: no stray click", not fake.stray, str(fake.stray))
        check("happy: Home panel closed", not fake.home_visible)
        check("happy: launched the COPY", 'mini.tm"' in fake.cmd and str(tm) not in fake.cmd
              and fake.cmd.startswith(f'"{EXE}" -OpenProject="'))
        check("happy: work copy removed", not any(p.name.startswith("webship-tm-") for p in tmp.iterdir()))
        check("happy: original untouched", tm.read_bytes() == b"fake .tm for the driver test")
        check("happy: Content created before Save", (out / "Content").is_dir())
        check("happy: killed the pid it started, after the proof", fake.killed == [PID]
              and any("closing Twinmotion pid 4242" in l for l in logs))
        check("happy: cursor restored", fake.cursor_pos == (500, 500))
        shots = res["screenshots"]
        check("happy: screenshots before/after each input step", len(shots) >= 8 and all(
            Path(s).read_bytes()[:8] == pngio.SIG for s in shots), str(len(shots)))
        check("happy: counts", res["counts"].get("actor_meshes") == 3 and res["counts"].get("lights") == 2
              and res["counts"].get("asset_files") == 3, str(res["counts"]))
        check("happy: timings", {"open", "ui_and_export", "proof", "total"} <= set(res["timings"]), str(res["timings"]))
        check("happy: unverified steps logged", res["verified"].get("file_menu") == "unverified")
        check("happy: driver.json + driver.log", (out / "_driver" / "driver.json").is_file()
              and "PASS" in (out / "_driver" / "driver.log").read_text(encoding="utf-8"))


def test_refusals():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        fake = Fake(already_running=True)
        res, *_ = run(tmp, fake)
        check("running Twinmotion -> refused, nothing launched", not res["ok"] and "already running" in res["reason"]
              and fake.cmd is None and not fake.killed, res["reason"])
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "out").mkdir()
        (tmp / "out" / "mini.udatasmith").write_text("old")
        fake = Fake()
        res, *_ = run(tmp, fake)
        check("existing export -> refused", not res["ok"] and "already holds" in res["reason"] and fake.cmd is None)
    with tempfile.TemporaryDirectory() as d:
        fake = Fake()
        res, *_ = run(Path(d), fake, version="2026.2")
        check("exe of another version -> refused", not res["ok"] and "pin machine.json" in res["reason"]
              and fake.cmd is None, res["reason"])


def test_install_version():
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "Twinmotion2026.2" / "Twinmotion" / "Binaries" / "Win64" / "TwinmotionCookedEditor-Win64-Shipping.exe"
        check("version from the folder name without a version file", driver.version_tuple(driver.install_version(exe)) == (2026, 2))
        cfg = exe.parent / "StaticConfig"
        cfg.mkdir(parents=True)
        (cfg / "online.cloudpublishing").write_text("2027.1.0")
        check("an install updated in place: its version file wins", driver.install_version(exe) == "2027.1")


def test_warning_dialog():
    for unattended in (False, True):
        with tempfile.TemporaryDirectory() as d:
            fake = Fake(warning=True, home=True)
            res, logs, *_ = run(Path(d), fake, unattended=unattended)
            check(f"warning after Save -> FAIL with the reason (unattended={unattended})",
                  not res["ok"] and "Content subfolder" in res["reason"], res["reason"])
            check(f"warning: message box clicked? no (unattended={unattended})", not fake.stray)
            check(f"warning: screenshot of the dialog (unattended={unattended})",
                  any("dialog_message_box" in s for s in res["screenshots"]))
            if unattended:
                check("unattended failure kills its Twinmotion", fake.killed == [PID])
            else:
                check("attended failure leaves Twinmotion open", not fake.killed
                      and any("left open" in l for l in logs))


def test_timeouts_and_crash():
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(never_open=True)
        res, *_ = run(Path(d), fake, timeout_s=300)
        check("project never opens -> FAIL 'did not open'", not res["ok"] and "did not open" in res["reason"],
              res["reason"])
        check("timeout: no input at all", not clicks(fake))
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(never_open=True, crash_at=50)
        res, *_ = run(Path(d), fake)
        check("Twinmotion exits -> FAIL 'exited'", not res["ok"] and "exited" in res["reason"], res["reason"])


def test_safety():
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True)
        # the user touches the mouse 0.5 s before the first click (the missing-images pop-up)
        fake.last_input_ms = lambda: fake.tick_ms() - 500
        res, *_ = run(Path(d), fake)
        check("user input in the last 2 s -> abort, no click", not res["ok"] and "user is using" in res["reason"]
              and not [a for a in fake.actions if a[0] == "click"], res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True)
        fake.last_input_ms = lambda: fake.tick_ms() - 500
        res, *_ = run(Path(d), fake, unattended=True)
        check("unattended ignores the user-input guard", res["ok"], res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake()
        orig_move = fake.move

        def move(x, y):
            orig_move(x, y)
            if (x, y) == (16, 35):             # someone moves the mouse right after the File click
                fake.at(0.2, lambda: setattr(fake, "cursor_pos", (900, 900)))
        fake.move = move
        res, *_ = run(Path(d), fake)
        check("mouse moved between steps -> abort", not res["ok"] and "mouse moved" in res["reason"], res["reason"])
        check("cursor put back after the abort", fake.cursor_pos == (500, 500))
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(no_focus=True)
        fake.foreground = lambda: 0x9999
        res, *_ = run(Path(d), fake)
        check("Twinmotion not in front -> abort", not res["ok"] and "front" in res["reason"], res["reason"])


def test_missing_files():
    """The "Missing files" pop-up: G4_methode_A2, 2026-12-23, VS Code covered Twinmotion and the click was refused."""
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, home=True, redraw_s=0.6)
        res, logs, *_ = run(Path(d), fake, fallback_assisted=True)
        check("pop-up drawn a moment after it got the focus: clicked", res["ok"] and not res.get("assisted") and not fake.stray, res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, home=True, covered_until=1050)
        res, logs, *_ = run(Path(d), fake, fallback_assisted=True)
        check("pop-up covered for 30 s: waits, then clicks", res["ok"] and not res.get("assisted") and not fake.stray
              and any("trying again" in x for x in logs), res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, home=True)
        fake.last_input_ms = lambda: fake.tick_ms() - 500 if fake.t < 1040 else fake.user_input
        fake.at(25, lambda: setattr(fake, "cursor_pos", (900, 900)))
        res, *_ = run(Path(d), fake, fallback_assisted=True)
        check("someone at the PC for 20 s: waits, then clicks", res["ok"] and not res.get("assisted") and not fake.stray, res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, home=True)
        real_max = fake.maximize

        def maximize(hwnd):                       # someone uses the mouse for 20 s once the scene is open (2026-12-23)
            real_max(hwnd)
            until = fake.t + 20
            fake.last_input_ms = lambda: fake.tick_ms() - 500 if fake.t < until else max(fake.user_input, int(until * 1000))
            fake.at(5, lambda: setattr(fake, "cursor_pos", (900, 900)))
        fake.maximize = maximize
        res, logs, *_ = run(Path(d), fake, fallback_assisted=True)
        check("mouse used once the scene is open: waits, then clicks", res["ok"] and not res.get("assisted") and not fake.stray
              and any("quiet seconds" in x for x in logs), res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, home=True, covered_until=1050)
        fake.at(30, lambda: (fake._remove("missing"), fake.at(10, fake._opened)))
        res, logs, *_ = run(Path(d), fake, fallback_assisted=True)
        check("the person presses OK first: carries on", res["ok"] and not res.get("assisted")
              and any("closed by someone else" in x for x in logs), res["reason"])
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(missing=True, covered_until=1e9)
        res, *_ = run(Path(d), fake)
        check("covered for good: stops, nothing clicked", not res["ok"] and "not on a Twinmotion window" in res["reason"]
              and not [a for a in fake.actions if a[0] == "click"], res["reason"])
    # the images next to the .tm go with the work copy
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "scene", Path(d) / "work"
        (src / "textures").mkdir(parents=True)
        dst.mkdir()
        (src / "textures" / "plain white.png").write_bytes(b"P")
        (src / "textures" / "béton.png").write_bytes(b"B")
        (Path(d) / "secret.png").write_bytes(b"S")
        tm = src / "s.tm"
        tm.write_bytes(b"\x00\x0a<Project>/textures/plain white.png2\x08\x01<Project>/textures/" + "béton.png".encode() + b"\x12"
                       b"<Project>/textures/gone.png\x00<Project>/../secret.png\x00<Project>/textures/plain white.png\x00")
        n = driver.copy_project_files(tm, dst)
        got = sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file())
        check("project images copied, nothing from outside the folder", n == 2 and got == ["textures/béton.png", "textures/plain white.png"], str(got))
        tm.write_bytes(b"")
        check("an empty .tm copies nothing", driver.copy_project_files(tm, dst) == 0)


def test_assisted():
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(operator=True)
        res, logs, out, _ = run(Path(d), fake, assisted=True)
        check("assisted: ok + assisted flag", res["ok"] and res["assisted"], res["reason"])
        check("assisted: clipboard holds the export path", fake.clipboard == str(out / "mini.udatasmith"))
        check("assisted: operator told what to click", fake.notified and "Export to Datasmith" in fake.notified[0])
        check("assisted: no mouse input from the driver", not [a for a in fake.actions if a[0] in ("click", "maximize")])
        check("assisted: Save dialog filled by messages", ("set_text", str(out / "mini.udatasmith")) in fake.actions)
    with tempfile.TemporaryDirectory() as d:
        fake = Fake(operator=True, missing=False)
        fake.last_input_ms = lambda: fake.tick_ms() - 500       # someone is at the PC: automation stops...
        res, logs, out, _ = run(Path(d), fake, fallback_assisted=True)
        check("fallback: automation failed, a person finished it", res["ok"] and res["assisted"]
              and "user is using" in res.get("fallback_reason", ""), res["reason"])


def test_verify_crops():
    """With a reference crop, close_home clicks only when the Home panel's X is there (optional step)."""
    for home in (True, False):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            prof = json.loads(driver.profile_path("2025.2").read_text(encoding="utf-8"))
            step = next(s for s in prof["steps"] if s["id"] == "close_home")
            step["verify"] = {"crop": "2025.2/close_home.png", "box": [24, 24], "scale": 1.0, "tolerance": 18}
            (tmp / "profiles" / "2025.2").mkdir(parents=True)
            pngio.write(tmp / "profiles" / "2025.2" / "close_home.png", 24, 24, bytes((200, 40, 40)) * 576)
            prof["_path"] = str(tmp / "profiles" / "2025.2.json")
            fake = Fake(home=home)
            res, *_ = run(tmp, fake, profile=prof)
            clicked = ("click", 1859, 93) in fake.actions
            check(f"verify crop: home={home} -> clicked={home}", res["ok"] and clicked == home
                  and res["verified"]["close_home"] == ("ok" if home else "mismatch"), res["reason"])


def test_proof():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        shutil.copytree(FIXTURE, tmp / "x")
        f = tmp / "x" / "mini.udatasmith"
        pr = driver.prove(f, INVENTORY)
        check("proof: fixture vs matching inventory ok", pr["ok"], pr["reason"])
        lost = json.loads(json.dumps(INVENTORY))
        lost["kinds"]["spot_light"] = 9
        pr = driver.prove(f, lost)
        check("proof: lights lost -> FAIL", not pr["ok"] and "lights vs .tm" in pr["reason"], pr["reason"])
        lost["oodle"] = False
        pr = driver.prove(f, lost)
        check("proof: inventory without Oodle only warns", pr["ok"], pr["reason"])
        ref = driver.export_counts(f)
        check("proof: reference equal ok", driver.prove(f, INVENTORY, ref)["ok"])
        ref["actor_meshes"] = 944
        pr = driver.prove(f, INVENTORY, ref)
        check("proof: reference mismatch -> FAIL", not pr["ok"] and "reference actor_meshes" in pr["reason"])
        (tmp / "x" / "mini_Assets" / "wall.udsmesh").unlink()
        pr = driver.prove(f, INVENTORY)
        check("proof: missing asset file -> FAIL", not pr["ok"] and "missing" in pr["reason"], pr["reason"])
        (tmp / "bad.udatasmith").write_text("<not xml")
        pr = driver.prove(tmp / "bad.udatasmith")
        check("proof: unparsable export -> FAIL", not pr["ok"] and "does not parse" in pr["reason"])
        (tmp / "x" / "_driver").mkdir()
        sig = driver.export_signature(tmp / "x")
        (tmp / "x" / "_driver" / "shot.png").write_bytes(b"x" * 100)
        check("export signature ignores _driver/", driver.export_signature(tmp / "x") == sig)


def _png_filtered(w, h, rgb, filters):
    """A PNG whose rows use the given filter types (to test the reader on what other tools write)."""
    stride = w * 3
    raw, prev = b"", bytes(stride)
    for y in range(h):
        line = rgb[y * stride:(y + 1) * stride]
        f = filters[y % len(filters)]
        out = bytearray()
        for x in range(stride):
            a = line[x - 3] if x >= 3 else 0
            b = prev[x]
            c = prev[x - 3] if x >= 3 else 0
            pred = {0: 0, 1: a, 2: b, 3: (a + b) >> 1, 4: pngio._paeth(a, b, c)}[f]
            out.append((line[x] - pred) & 0xFF)
        raw += bytes([f]) + bytes(out)
        prev = line

    def chunk(k, data):
        return struct.pack(">I", len(data)) + k + data + struct.pack(">I", zlib.crc32(k + data))
    return (pngio.SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_png():
    w, h = 13, 7
    rgb = bytes((x * 19 + y * 7 + c * 50) & 0xFF for y in range(h) for x in range(w) for c in range(3))
    check("PNG write/read round trip", pngio.decode(pngio.encode(w, h, rgb)) == (w, h, rgb))
    check("PNG reader: filters 0-4", pngio.decode(_png_filtered(w, h, rgb, [0, 1, 2, 3, 4])) == (w, h, rgb))
    bgra = bytes((10, 20, 30, 255, 40, 50, 60, 255))
    check("BGRA -> RGB", pngio.bgra_to_rgb(bgra) == bytes((30, 20, 10, 60, 50, 40)))
    cw, ch, c = pngio.crop(w, h, rgb, 2, 3, 4, 2)
    check("crop", (cw, ch) == (4, 2) and c[:3] == rgb[(3 * w + 2) * 3:(3 * w + 2) * 3 + 3])
    check("crop clamped", pngio.crop(w, h, rgb, -5, -5, 7, 7)[:2] == (2, 2))
    check("mean abs diff", pngio.mean_abs_diff(b"\x00\x10", b"\x02\x10") == 1.0
          and pngio.mean_abs_diff(b"\x00", b"\x00\x00") == 255.0)
    check("nearest resize", driver.resize_nearest(2, 1, bytes((1, 1, 1, 9, 9, 9)), 4, 2)
          == bytes((1, 1, 1)) * 2 + bytes((9, 9, 9)) * 2 + bytes((1, 1, 1)) * 2 + bytes((9, 9, 9)) * 2)
    try:
        pngio.decode(b"nope")
        check("non-PNG refused", False)
    except ValueError:
        check("non-PNG refused", True)


def test_versions():
    check("version from an exe path", driver.version_tuple(EXE) == (2025, 2))
    check("version order", driver.version_tuple("2026.2") > driver.version_tuple("2025.2"))
    check("no version in a path", driver.version_tuple(r"C:\TM\tm.exe") == ())


def main():
    for t in (test_profiles, test_points, test_dialog_table, test_png, test_versions, test_proof, test_happy_path,
              test_refusals, test_install_version, test_warning_dialog, test_timeouts_and_crash, test_safety, test_missing_files, test_assisted,
              test_verify_crops):
        print(f"-- {t.__name__}")
        try:
            t()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} raised", False, f"{type(e).__name__}: {e}")
    print(f"\n{'FAIL' if FAILS else 'PASS'} test_twinmotion_driver ({len(FAILS)} failure(s))")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
