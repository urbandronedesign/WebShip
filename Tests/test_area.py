"""The best-quality area (webship/area.py), no Unreal: a marker's name, the zones it gives, the lock, the Twinmotion
marker taken out of a stand-in map. Run: python Tests/test_area.py
"""

import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
u = mock.MagicMock(name="unreal")
sys.modules["unreal"] = u
from webship import area, intake  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def raises(fn, *a):
    try:
        fn(*a)
    except (ValueError, RuntimeError) as e:
        return str(e)
    return ""


V = lambda x, y, z: types.SimpleNamespace(x=x, y=y, z=z)  # noqa: E731


class Actor:
    def __init__(self, label, o=(0, 0, 0), e=(0, 0, 0), kids=()):
        self.label, self.o, self.e, self.kids = label, V(*o), V(*e), list(kids)

    def get_actor_label(self): return self.label
    def get_attached_actors(self): return self.kids
    def get_actor_bounds(self, _c): return self.o, self.e


for label, want in {"WebShip_Area_15m": 15, "webship area 15 m": 15, "WebShip_Area": 0, "WebShip_Area_15m_1": 15,
                    "WebShip_Area_1": 0, "WebShip_Area_2.5m": 2.5, "WebShip_Area_2,5m": 2.5, "WebShip_Areas": None,
                    "Area_15m": None, "My WebShip_Area_15m": None, "": None}.items():
    check(f"marker name {label!r}", area.marker_margin(label) == want, str(area.marker_margin(label)))

check("number: blank = default, 'm' and comma accepted", area.number(" ", 15, 500, "M") == 15
      and area.number("7,5 m", 15, 500, "M") == 7.5)
check("number: words and out of range refused", "not a number" in raises(area.number, "abc", 15, 500, "M")
      and "outside" in raises(area.number, "-1", 15, 500, "M") and "outside" in raises(area.number, "nan", 15, 500, "M"))

# the G4 gallery, whose zone was set by hand (2026-12-22): a box around it and 15 m
z = area.zones_from_boxes([((-15, -941, 0), (972, 0, 1200))], 15.0, 50.0, "test")
check("gallery + 15 m = the zone set by hand", z["play"] == {"min": [-1515.0, -2441.0], "max": [2472.0, 1500.0]}
      and z["play_margin_m"] == 15 and z["mid_radius_m"] == 50 and z["floor_z"] == 0, str(z))
check("describe", area.describe(z).startswith("40 x 39 m, margin 15 m") and area.describe(None).startswith("Automatic"))
check("too small refused", "smaller" in raises(area.zones_from_boxes, [((0, 0, 0), (10, 10, 10))], 0, 50, "t"))
check("locked after optimize only", area.locked({"plan": {"applied": "x"}}) and area.locked({"steps": {"prep": {}, "import": {}}})
      is False or area.locked({"steps": {"prep": {"done": 1}}}))
check("not locked after an import or a plan", not area.locked({"steps": {"import": {"done": 1}}, "plan": {"made": 1}}))

destroyed = []
sub = u.get_editor_subsystem.return_value
sub.destroy_actor.side_effect = lambda a: destroyed.append(a.label) or True
mesh = Actor("Cube", (478.5, -470.5, 600), (493.5, 470.5, 600))
marker = Actor("WebShip_Area_15m", kids=[mesh])
u.GameplayStatics.get_all_actors_of_class.return_value = [Actor("wall", (0, 0, 0), (9000, 9000, 100)), marker, mesh]
z = area.take_marker("world")
check("marker (empty parent + mesh): zones", z["play"] == {"min": [-1515.0, -2441.0], "max": [2472.0, 1500.0]}, str(z))
check("marker: child then parent removed, nothing else", destroyed == ["Cube", "WebShip_Area_15m"], str(destroyed))
u.GameplayStatics.get_all_actors_of_class.return_value = [Actor("wall", (0, 0, 0), (9, 9, 9))]
check("no marker: None", area.take_marker("world") is None)
u.GameplayStatics.get_all_actors_of_class.return_value = [Actor("WebShip_Area_15m")]
check("an empty marker is an error, never a guess", "no visible box" in raises(area.take_marker, "world"))

store = {"map": "/Game/Maps/X", "lighting": {"a": 1}}
with mock.patch.object(intake, "load_intake", lambda: dict(store)), \
        mock.patch.object(intake, "save_intake", lambda d: (store.clear(), store.update(d))):
    sub.get_selected_level_actors.return_value = []
    check("nothing selected: said", "Select the building" in raises(area.use_selection, 15, 50))
    sub.get_selected_level_actors.return_value = [mesh]
    area.use_selection(15.0, 50.0)
    check("selection written, other keys kept", store["zones"]["play"]["max"] == [2472.0, 1500.0]
          and store["lighting"] == {"a": 1})
    area.use_automatic()
    check("automatic removes the zone", "zones" not in store and store["map"])
    store["plan"] = {"applied": "2026"}
    check("locked: refused, nothing written", "already prepared" in raises(area.use_selection, 15, 50) and "zones" not in store)

print("PASS" if not FAILS else f"FAIL ({len(FAILS)}): " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
