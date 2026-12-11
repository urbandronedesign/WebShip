"""GUI editor test: click EVERY button of the WebShip panel through Slate's real input path and prove each click reaches
its Python callback; then garbage-collect, and close + reopen the tab, and click everything again.

Run by Tools/test-ui.ps1 (a GUI editor: widgets are only laid out and hit-tested when they are painted):
  UnrealEditor.exe <uproject> -nop4 -DisablePlugins=Fab -ExecCmds="py <WebShip>/Tools/editor/ui_click_test.py" -abslog=<log>
Writes <project>/Saved/WebShip/reports/ui_click_test.json and one line WS_UI_CLICK PASS <n> buttons / WS_UI_CLICK FAIL
<what> to the log, then quits the editor (WS_UI_CLICK_KEEP_OPEN=1: stays open, every patch undone, panel bound for real).
PASS needs the JSON written: a failed write is a FAIL.

How a click is made: unreal.WebShipUiTestLibrary.click_widget (C++, WebShipUiTestLibrary.h) sends a mouse move + down +
up through FSlateApplication at the button's centre in desktop coordinates: the window under the point, its hit-test
grid, every widget above the button, SButton's hover + capture rule. The OS cursor does not move. The test asserts on
the effect, never on click_widget's return: an action button's stub recorded exactly one call; a tab button switched
the Pages switcher to its page. A miss names what the hit test found at the centre (widget_at).

Nothing real runs: every ACTIONS target except the tabs is replaced by a recording stub (the menu / panel functions the
entries name, and what the build lambdas call: panel._start_build), panel._set_button is forced to enable every button,
then panel._bind re-binds the delegates to the stubs. The tabs run the REAL panel._show_page (it launches nothing).
Buttons on an inactive page have no geometry, so each button is clicked on its own page (found from the layout,
panel_spec.panel(): the child of "Pages" it lives under), after the real _show_page switched to it.

The rounds (each clicks every ACTIONS widget once):
  bound      right after the (re)bind
  after_gc   after a garbage collection (synchronous "obj gc"): a Python-bound delegate's proxy object
             (UPythonCallableForDelegate) only lives while a Python wrapper of the button exists. Right after the
             collection, before any tick, panel._bindings_lost() must be [], so a pass can't come from the panel's
             tick re-binding (panel._S["rebinds"] must also be 0 at the end).
  reopened   after the tab is closed and spawned again (a new widget instance), re-bound by panel's own tick
  reopened_after_gc
The test itself never keeps a button wrapper across a tick: holding one would keep the proxies alive and hide the bug.
"""

from __future__ import annotations

import json
import os
import time
import traceback

import unreal

LAYOUT_TIMEOUT_S = 60.0
TOTAL_TIMEOUT_S = 420.0
PROBE = "BtnThreePreview"          # the button the owner pressed with no effect (menu.three_preview)
TAG = "WS_UI_CLICK"

UI = getattr(unreal, "WebShipUiTestLibrary", None)


def _log(msg: str) -> None:
    unreal.log(f"{TAG} {msg}")


class Harness:
    def __init__(self) -> None:
        from webship import menu, panel, panel_spec
        self.menu, self.panel, self.spec = menu, panel, panel_spec
        self.calls: list[str] = []
        self.report: dict = {"result": None, "rounds": {}, "gc": {}, "notes": [],
                             "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.t0 = time.time()
        self.handle = None
        self.gen = None
        self.done = False
        self.patches: list[tuple] = []           # (object, attribute, original): undone in finish()
        self.actions_orig = None
        self.page_of = self._pages()

    # ------------------------------------------------------------------------------------------- layout
    def _pages(self) -> dict[str, int]:
        """Widget name -> index of the Pages child it lives under (page i = panel_spec.TABS[i])."""
        nodes = self.spec.panel().nodes
        parent = {n["name"]: n["parent"] for n in nodes}
        roots = [n["name"] for n in nodes if n["parent"] == "Pages"]
        out = {}
        for name in parent:
            p = name
            while p is not None and p not in roots:
                p = parent.get(p)
            if p is not None:
                out[name] = roots.index(p)
        self.page_scroll = roots                 # page i's root (a ScrollBox, except the Guide's browser)
        return out

    # ------------------------------------------------------------------------------------------- stubs
    def _patch(self, obj, attr: str, value) -> None:
        self.patches.append((obj, attr, getattr(obj, attr)))
        setattr(obj, attr, value)

    def _stub(self, label: str):
        def stub(*_a, **_k):
            self.calls.append(label)
        stub.__name__ = f"stub_{label}"
        return stub

    def install_stubs(self) -> dict[str, str]:
        """Patch every ACTIONS target but the tabs to a recorder; return widget name -> the label its click must
        record (tabs: "" = no stub, the effect is the page switch)."""
        panel, menu = self.panel, self.menu
        self.actions_orig = dict(panel.ACTIONS)
        expect: dict[str, str] = {}
        self._patch(panel, "_start_build", lambda target, combo: self.calls.append(f"_start_build({target})"))
        lambdas = {"BtnBuildApk": "_start_build(Quest)", "BtnBuildWeb": "_start_build(Web)"}
        for name, fn in list(panel.ACTIONS.items()):
            if name in self.spec.TAB_BUTTONS:
                expect[name] = ""
                continue
            if name in lambdas:
                expect[name] = lambdas[name]
                continue
            fname = getattr(fn, "__name__", "")
            if fname == "<lambda>":
                raise AssertionError(f"ACTIONS[{name!r}] is a lambda the test does not know: add it to `lambdas`")
            stub = self._stub(fname)
            for mod in (panel, menu):           # the module that owns it (menu functions are _guard-wrapped)
                if getattr(mod, fname, None) is fn:
                    self._patch(mod, fname, stub)
            panel.ACTIONS[name] = stub          # ACTIONS holds the function objects themselves
            expect[name] = fname
        orig = panel._set_button                # every button enabled, also after refresh_ui and the panel's tick
        self._patch(panel, "_set_button", lambda name, enabled, tip: orig(name, True, tip))
        missing = [n for n in expect if n not in self.spec.TAB_BUTTONS and n not in self.page_of]
        if missing:
            raise AssertionError(f"no page found in the layout for {missing}")
        return expect

    def restore(self) -> None:
        """Undo every patch, then bind the open panel to the real actions again."""
        for obj, attr, value in reversed(self.patches):
            setattr(obj, attr, value)
        self.patches.clear()
        if self.actions_orig is not None:
            self.panel.ACTIONS.clear()
            self.panel.ACTIONS.update(self.actions_orig)
        w = self.widget()
        if w is not None:
            self.panel._bind(w)

    # ------------------------------------------------------------------------------------------- widgets
    def widget(self):
        return self.panel._S.get("widget")

    def active_page(self):
        pages = self.panel._w("Pages")
        return pages.get_active_widget_index() if pages is not None else None

    def geometry(self, name: str):
        w = self.widget()
        b = w.find_child_widget_by_name(name) if w is not None else None
        if b is None:
            return None
        g = UI.geometry_of(b)
        return [round(g.x), round(g.y), round(g.z), round(g.w)]

    def scroll_into_view(self, name: str) -> None:
        if name not in self.page_of:
            return
        w = self.widget()
        scroll = w.find_child_widget_by_name(self.page_scroll[self.page_of[name]])
        b = w.find_child_widget_by_name(name)
        if isinstance(scroll, unreal.ScrollBox) and b is not None:
            scroll.scroll_widget_into_view(b, False, unreal.DescendantScrollDestination.INTO_VIEW, 0.0)

    def click(self, name: str) -> dict:
        """One click; the record of what happened. Holds the button wrapper only inside this call."""
        w = self.widget()
        b = w.find_child_widget_by_name(name)
        rec: dict = {"name": name, "page": self.page_of.get(name)}
        if b is None:
            rec["error"] = "no widget"
            return rec
        b.set_is_enabled(True)
        g = UI.geometry_of(b)
        rec["geometry"] = [round(g.x), round(g.y), round(g.z), round(g.w)]
        rec["is_bound"] = bool(b.on_clicked.is_bound())
        before = len(self.calls)
        rec["sent"] = bool(UI.click_widget(b))
        rec["calls"] = self.calls[before:]
        if g.z > 0 and g.w > 0:
            rec["at_centre"] = UI.widget_at(b, unreal.Vector2D(g.x + g.z / 2, g.y + g.w / 2))
        return rec

    # ------------------------------------------------------------------------------------------- the run
    def wait_layout(self, label: str):
        """Show the probe's page (real _show_page), then yield ticks until the probe button has a non-zero geometry;
        raise after LAYOUT_TIMEOUT_S."""
        t = time.time()
        while True:
            if self.widget() is not None and self.active_page() != self.page_of[PROBE]:
                self.panel._show_page(self.page_of[PROBE])
            g = self.geometry(PROBE) if self.widget() is not None else None
            if g and g[2] > 0 and g[3] > 0:
                self.report.setdefault("layout", {})[label] = {"seconds": round(time.time() - t, 1), "probe": g}
                return
            if time.time() - t > LAYOUT_TIMEOUT_S:
                raise AssertionError(f"{label}: {PROBE} never laid out in {LAYOUT_TIMEOUT_S:.0f} s "
                                     f"(geometry {g}, widget {self.widget()})")
            yield

    def _fail_line(self, label: str, rec: dict, want: str) -> None:
        _log(f"{label}: {rec['name']} -> {want}; got calls {rec.get('calls')}, page after {rec.get('active_after', rec.get('page'))}; "
             f"bound {rec.get('is_bound')}; geometry {rec.get('geometry')}; at centre: {rec.get('at_centre')}")

    def click_round(self, label: str, expect: dict[str, str]):
        results = []
        n_pages = len(self.spec.TABS)
        last = 0
        # the action buttons, each on its own page (switched to by the REAL _show_page)
        for p in range(n_pages):
            names = [n for n in expect if self.page_of.get(n) == p and n not in self.spec.TAB_BUTTONS]
            if not names:
                continue
            self.panel._show_page(p)
            last = p
            yield
            for name in names:
                self.scroll_into_view(name)
                yield                           # one paint, so the scrolled geometry and hit-test grid are current
                yield
                rec = self.click(name)
                rec["expect"] = expect[name]
                rec["ok"] = rec.get("calls") == [expect[name]]
                results.append(rec)
                if not rec["ok"]:
                    self._fail_line(label, rec, f"expected calls [{expect[name]}]")
        # the tab buttons: each click must switch the page; start after the current one so every click changes it
        for k in range(n_pages):
            i = (last + 1 + k) % n_pages
            name = self.spec.TAB_BUTTONS[i]
            before = self.active_page()
            yield
            rec = self.click(name)
            yield                               # the switch itself is synchronous; one paint to show it
            rec["active_before"], rec["active_after"] = before, self.active_page()
            rec["expect"] = f"page {i}"
            rec["ok"] = before != i and rec["active_after"] == i and self.panel._S.get("tab") == i \
                and rec.get("calls") == []
            results.append(rec)
            if not rec["ok"]:
                self._fail_line(label, rec, f"expected page {i} (from {before})")
        bad = [r["name"] for r in results if not r["ok"]]
        self.report["rounds"][label] = {"ok": not bad, "failed": bad, "buttons": results}
        _log(f"round {label}: {len(results) - len(bad)}/{len(results)} clicks had their effect"
             + (f"; FAILED {bad}" if bad else ""))

    def gc(self, label: str):
        """A synchronous collection ("obj gc"), proven by an unreferenced canary object that must be gone; then,
        before any tick can let the panel re-bind, every kept binding must still be there."""
        canary = f"WS_UI_CLICK_Canary_{label}"
        obj = unreal.new_object(unreal.Button, None, canary)      # any concrete class; outer None: transient
        path = obj.get_path_name()
        del obj
        rebinds = self.panel._S.get("rebinds", 0)
        unreal.SystemLibrary.execute_console_command(None, "obj gc")
        collected = unreal.find_object(None, path) is None
        lost = self.panel._bindings_lost()
        self.report["gc"][label] = {"canary_collected": collected, "bindings_lost": lost,
                                    "rebinds_before": rebinds}
        _log(f"{label}: canary collected {collected}; bindings_lost right after {lost}")
        if not collected:
            raise AssertionError(f"{label}: the garbage collection did not run (canary {path} still alive)")
        if lost:
            raise AssertionError(f"{label}: bindings lost right after the collection: {lost}")
        for _ in range(3):
            yield

    def run(self):
        panel = self.panel
        if UI is None:
            raise AssertionError("unreal.WebShipUiTestLibrary missing: build the WebShipEditor module (CLAUDE.md Build.bat)")
        panel.open_panel()
        yield from self.wait_layout("open")

        expect = self.install_stubs()
        w = self.widget()
        panel._bind(w)                          # the delegates now point at the stubs (_bind may call some: reset)
        del w
        self.calls.clear()
        self.report["actions"] = len(expect)
        self.report["tabs"] = len(self.spec.TAB_BUTTONS)
        self.report["page_of"] = {n: self.page_of.get(n) for n in expect}
        yield

        yield from self.click_round("bound", expect)
        yield from self.gc("after_gc")
        yield from self.click_round("after_gc", expect)

        # close the tab and spawn it again outside open_panel: the panel's own tick must find and bind the new
        # instance (what happens when the editor layout restores or re-creates the tab)
        sub = unreal.get_editor_subsystem(unreal.EditorUtilitySubsystem)
        bp = panel._S["bp"]
        old = panel._S["widget"]
        old_name = old.get_path_name() if old is not None else None
        del old
        tab = sub.get_tab_id_from_blueprint(bp)
        closed = sub.close_tab_by_id(tab)
        for _ in range(5):
            yield
        sub.spawn_and_register_tab(bp)
        t = time.time()
        while True:
            cur = panel._S["widget"]
            name = cur.get_path_name() if cur is not None else None
            del cur
            if name and name != old_name:
                break
            if time.time() - t > 10:
                raise AssertionError(f"reopen: the panel's tick did not bind the new tab instance in 10 s "
                                     f"(closed={closed}, still {name})")
            yield
        self.report["notes"].append(f"reopened: closed={closed}, new instance {name} (was {old_name})")
        yield from self.wait_layout("reopened")
        self.calls.clear()
        yield from self.click_round("reopened", expect)
        yield from self.gc("reopened_after_gc")
        yield from self.click_round("reopened_after_gc", expect)
        for _ in range(int(panel.LOOK_EVERY_S * 120) + 10):   # > one LOOK_EVERY_S check at any frame rate up to 120
            yield
        self.report["rebinds"] = panel._S.get("rebinds", 0)
        if self.report["rebinds"]:
            raise AssertionError(f"the panel's tick re-bound {self.report['rebinds']} time(s): a pass would hide a "
                                 "lost binding")

    # ------------------------------------------------------------------------------------------- driver
    def tick(self, _dt: float) -> None:
        if self.done:
            return
        try:
            if time.time() - self.t0 > TOTAL_TIMEOUT_S:
                raise AssertionError(f"timed out after {TOTAL_TIMEOUT_S:.0f} s")
            if self.gen is None:
                self.gen = self.run()
            next(self.gen)
        except StopIteration:
            self.finish(None)
        except Exception as e:  # noqa: BLE001 - every failure ends the run with a FAIL line
            self.finish(e)

    def finish(self, error) -> None:
        self.done = True
        if self.handle is not None:
            unreal.unregister_slate_post_tick_callback(self.handle)
        try:
            self.restore()
        except Exception as e:  # noqa: BLE001
            error = error or e
            self.report["notes"].append(f"restore failed: {e!r}")
        self.report.setdefault("rebinds", self.panel._S.get("rebinds", 0))
        rounds = self.report["rounds"]
        clicks = sum(len(r["buttons"]) for r in rounds.values())
        failed = {k: r["failed"] for k, r in rounds.items() if r["failed"]}
        if error is not None:
            self.report["result"] = "FAIL"
            self.report["error"] = "".join(traceback.format_exception(error)) if not isinstance(error, AssertionError) \
                else str(error)
            line = f"FAIL {error}"
        elif failed or len(rounds) != 4:
            self.report["result"] = "FAIL"
            line = "FAIL " + ("; ".join(f"{k}: {', '.join(v)}" for k, v in failed.items()) or f"{len(rounds)} rounds")
        else:
            self.report["result"] = "PASS"
            line = (f"PASS {self.report.get('actions', 0)} buttons ({self.report.get('tabs')} of them tabs; "
                    f"{len(rounds)} rounds, {clicks} clicks, rebinds {self.report['rebinds']})")
        self.report["seconds"] = round(time.time() - self.t0, 1)
        try:
            out = os.path.join(self.menu._project_dir(), "Saved", "WebShip", "reports")
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, "ui_click_test.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(self.report, f, indent=1)
        except OSError as e:                     # no report, no PASS
            line = f"FAIL report not written ({e}); the run said: {line}"
        _log(line.replace("\n", " | "))
        if os.environ.get("WS_UI_CLICK_KEEP_OPEN") != "1":
            unreal.SystemLibrary.quit_editor()


try:
    _H = Harness()
    _H.handle = unreal.register_slate_post_tick_callback(_H.tick)
except Exception:  # noqa: BLE001
    unreal.log_error(f"{TAG} FAIL harness did not start: {traceback.format_exc()}".replace("\n", " | "))
    unreal.SystemLibrary.quit_editor()
