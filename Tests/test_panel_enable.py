"""The panel's three.js buttons follow the export on disk, no Unreal: with WebShip/three/collision.glb in the project,
collect_files reports three.exported True and refresh_ui enables Preview in browser (BtnThreePreview) and Prepare web
site folder; without it, False and disabled. Also: every ACTIONS key is a widget name the panel spec declares
(panel_spec.NAMES), and _bind keeps each button wrapper with its callable (the fix for clicks lost after a garbage
collection; the real-click proof is Tools/test-ui.ps1). And the Bake card's GPU Lightmass settings on a panel whose
fields hold state: loaded for the quality, kept across a quality switch, saved to intake lighting.gpu, a bad entry
writing nothing, greyed on CPU, Reset. Run with any Python 3.11+:

    python Tests/test_panel_enable.py

panel.py imports unreal at module level, so a stub module stands in; the panel widget is a recording fake.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.modules["unreal"] = mock.MagicMock(name="unreal")
for stale in [m for m in sys.modules if m.startswith("webship")]:
    del sys.modules[stale]

from webship import panel, panel_spec  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class FakeWidget:
    """Any named child: records enabled state; combos answer Shipping; on_clicked records add_callable."""

    def __init__(self, name):
        self.name, self.enabled, self.callables = name, None, []
        self.on_clicked = mock.MagicMock()
        self.on_clicked.add_callable.side_effect = self.callables.append

    def set_is_enabled(self, v): self.enabled = v
    def get_selected_option(self): return "Shipping"
    def __getattr__(self, _name): return lambda *a, **k: None


class FakePanel:
    def __init__(self):
        self.children = {}

    def find_child_widget_by_name(self, name):
        return self.children.setdefault(name, FakeWidget(name))


def project(with_export: bool) -> str:
    d = tempfile.mkdtemp(prefix="ws_panel_enable_")
    Path(d, "Test.uproject").write_text(json.dumps({"Plugins": []}), encoding="utf-8")
    if with_export:
        three = Path(d, "WebShip", "three")
        three.mkdir(parents=True)
        (three / "collision.glb").write_bytes(b"glTF")
    return d


def enabled_after_refresh(project_dir: str) -> dict:
    fake = FakePanel()
    panel._S.update(widget=fake, files=panel.collect_files(project_dir), build=None, doctor=None, quest=None)
    panel.refresh_ui()
    return {n: fake.children[n].enabled for n in ("BtnThreePreview", "BtnThreeSite", "BtnThreeQuest")}


try:
    for exported in (True, False):
        d = project(exported)
        files = panel.collect_files(d)
        check(f"three.exported {exported}", (files.get("three") or {}).get("exported") is exported,
              json.dumps({k: files["three"].get(k) for k in ("exported", "lit", "files")}, default=str))
        en = enabled_after_refresh(d)
        check(f"Preview in browser enabled = {exported}", en["BtnThreePreview"] is exported, str(en))
        check(f"Prepare web site folder enabled = {exported}", en["BtnThreeSite"] is exported, str(en))
        check("three.js on Quest needs the headset too", en["BtnThreeQuest"] is False, str(en))
        shutil.rmtree(d, ignore_errors=True)

    names = set(panel_spec.NAMES)
    check("every ACTIONS key is in panel_spec.NAMES", set(panel.ACTIONS) <= names,
          str(sorted(set(panel.ACTIONS) - names)))
    check("BtnThreePreview -> menu.three_preview", panel.ACTIONS.get("BtnThreePreview") is panel._menu.three_preview)

    # _bind keeps (button wrapper, callable) for every action: a dropped wrapper lets a GC unbind the click
    fake = FakePanel()
    with mock.patch.object(panel, "run_doctor_async"), mock.patch.object(panel, "collect_files", return_value={}), \
            mock.patch.object(panel, "refresh_ui"), mock.patch.object(panel._menu, "_project_dir", return_value="."):
        panel._S["doctor"] = None
        panel._bind(fake)
    bound = panel._S["bound"]
    check("_bind keeps every button", set(bound) == set(panel.ACTIONS), str(sorted(set(panel.ACTIONS) - set(bound))))
    check("kept callable is the bound one", all(fake.children[n].callables == [cb] for n, (b, cb) in bound.items()
                                                 if b is fake.children[n]) and
          all(b is fake.children[n] for n, (b, _cb) in bound.items()))
    for n, (b, cb) in bound.items():
        b.on_clicked.contains_callable.return_value = n != "BtnThreePreview"
    check("_bindings_lost names a lost binding", panel._bindings_lost() == ["BtnThreePreview"], str(panel._bindings_lost()))
    # the Bake card's GPU Lightmass settings, through a panel whose fields hold state (combos and text boxes)
    class Field(FakeWidget):
        def __init__(self, name):
            super().__init__(name)
            self.value = {"BakeRunBackend": "Auto (GPU first)", "BakeRunQuality": "High"}.get(name, "")
        def get_selected_option(self): return self.value
        def set_selected_option(self, v): self.value = v
        def get_text(self): return self.value
        def set_text(self, v): self.value = str(v)

    class FieldPanel(FakePanel):
        def find_child_widget_by_name(self, name):
            return self.children.setdefault(name, Field(name))

    d = tempfile.mkdtemp(prefix="ws_panel_gpu_")
    os.makedirs(os.path.join(d, "WebShip"))
    intake_file = os.path.join(d, "WebShip", "intake.json")
    with open(intake_file, "w", encoding="utf-8") as f:
        json.dump({"map": "/Game/Maps/X", "lighting": {"bake_quality": "High"}}, f)
    unreal_mod = sys.modules["unreal"]
    unreal_mod.Text.side_effect = lambda v: v
    from webship import intake as _intake
    fp = FieldPanel()
    with mock.patch.object(panel._menu, "_project_dir", return_value=d), \
            mock.patch.object(_intake, "_project_dir", return_value=d), mock.patch.object(panel._menu, "_say"):
        panel._S["widget"] = fp
        panel._gpu_init()
        v = lambda n: fp.children[n].value
        check("GPU settings load the High values", v("GpuGiSamples") == "512" and v("GpuIrrCache") == "On"
              and v("GpuDenoiser") == "Intel OIDN", f"{v('GpuGiSamples')} {v('GpuIrrCache')}")
        fp.children["GpuGiSamples"].value = "2048"
        fp.children["GpuIrrCache"].value = "Off"
        fp.children["BakeRunQuality"].value = "Preview"           # the edits belong to High: kept in the draft
        panel._gpu_watch()
        check("quality switch reloads (Preview samples, the flat Off kept)", v("GpuGiSamples") == "64"
              and v("GpuIrrCache") == "Off" and "Pinned (all qualities)" in v("GpuIrrCacheNote"),
              f"{v('GpuGiSamples')} {v('GpuIrrCache')}")
        panel.gpu_save()
        saved = json.load(open(intake_file, encoding="utf-8"))
        check("Save settings writes intake lighting.gpu, other keys kept", saved["lighting"] == {
            "bake_quality": "High", "gpu": {"use_irradiance_caching": False, "quality": {"High": {"gi_samples": 2048}}}}
              and saved["map"] == "/Game/Maps/X", json.dumps(saved["lighting"]))
        fp.children["GpuVlmQuality"].value = "999"
        panel.gpu_save()
        check("a bad field writes nothing", json.load(open(intake_file, encoding="utf-8")) == saved
              and "not saved" in v("GpuText"), v("GpuText"))
        fp.children["BakeRunBackend"].value = "CPU Lightmass"
        fp.children["GpuVlmQuality"].value = "1"
        panel._gpu_watch()
        check("CPU greys the section with a reason", "CPU Lightmass is chosen" in v("GpuText"), v("GpuText"))
        panel.gpu_reset()
        check("Reset to quality clears the pins, keeps the rest",
              json.load(open(intake_file, encoding="utf-8"))["lighting"] == {"bake_quality": "High"}
              and v("GpuGiSamples") == "64" and v("GpuIrrCache") == "On")
    shutil.rmtree(d, ignore_errors=True)
except Exception:
    import traceback
    traceback.print_exc()
    failures.append("exception")

print("PASS" if not failures else "FAIL " + ", ".join(failures))
sys.exit(1 if failures else 0)
