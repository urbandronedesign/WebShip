"""WebShip's master materials are rebuilt only when something changed (webship/materials.py build_masters), no Unreal.

    python Tests/test_master_cache.py

Rebuilding gives a material a new StateId, so all its shaders compile again (G4 gallery: 346 shader maps).
"""

import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))


class _Any:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, n):
        return _Any()

    def __call__(self, *a, **k):
        return _Any()


class Material:
    def __init__(self):
        self.tags = {}


class Library:
    assets: dict = {}
    does_asset_exist = staticmethod(lambda p: p in Library.assets)
    get_metadata_tag = staticmethod(lambda m, k: m.tags.get(k, ""))
    set_metadata_tag = staticmethod(lambda m, k, v: m.tags.__setitem__(k, v))
    save_loaded_asset = staticmethod(lambda m, only_dirty: True)


class System:
    version = "5.9.0-61469031"
    get_engine_version = staticmethod(lambda: System.version)


_stub = types.ModuleType("unreal")
_stub.__getattr__ = lambda n: _Any
_stub.Material, _stub.EditorAssetLibrary, _stub.SystemLibrary = Material, Library, System
_stub.load_asset = lambda p: Library.assets.get(p)
_stub.log = lambda t: None
sys.modules["unreal"] = _stub
os.environ.pop("WEBSHIP_REBUILD_MASTERS", None)

from webship import materials as M  # noqa: E402

failures = []
built: list = []
broken: set = set()
log = os.path.join(tempfile.mkdtemp(), "Test.log")
Path(log).write_text("", encoding="utf-8")


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def fake_build(name):
    built.append(name)
    mat = Library.assets.setdefault(f"{M.FOLDER}/{name}", Material())
    mat.tags.pop(M.MASTER_KEY, None)
    if name in broken:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"LogMaterial: Warning: X/Content/WebShip/Materials/{name}.uasset: Failed to compile Material\n")
    return mat


def run():
    built.clear()
    try:
        r = M.build_masters()
        return sorted(built), r
    except RuntimeError as e:
        return sorted(built), e


real_build = M._build_master
M._build_master, M._log_path = fake_build, lambda: log
ALL = sorted(M.MASTERS)

b, first = run()
check("new project: every master built", b == ALL, b)
b, again = run()
check("nothing changed: none built, the same masters returned", b == [] and again == first, b)
del Library.assets[f"{M.FOLDER}/M_WS_Glass"]
check("a deleted master: only that one built", run()[0] == ["M_WS_Glass"])
Library.assets[f"{M.FOLDER}/M_WS_Decal"].tags.clear()
check("a master from an older WebShip (no tag): only that one built", run()[0] == ["M_WS_Decal"])
System.version = "5.9.1-1"
check("another engine build: all built", run()[0] == ALL)
M.FEATURE_DEFAULTS["ClothAmount"] = 0.5
check("a changed default: all built", run()[0] == ALL)
os.environ["WEBSHIP_REBUILD_MASTERS"] = "1"
check("WEBSHIP_REBUILD_MASTERS=1: all built", run()[0] == ALL)
del os.environ["WEBSHIP_REBUILD_MASTERS"]
check("then kept again", run()[0] == [])
Library.assets[f"{M.FOLDER}/M_WS_Glass"].tags.clear()
broken.add("M_WS_Glass")
b, r = run()
check("a master that fails to compile: the step fails", b == ["M_WS_Glass"] and isinstance(r, RuntimeError), (b, r))
b, r = run()
check("...and it is not taken for a good one next time", b == ["M_WS_Glass"] and isinstance(r, RuntimeError), (b, r))
broken.clear()
check("once it compiles: built, then kept", run()[0] == ["M_WS_Glass"] and run()[0] == [])
one = M.master_stamp()
M._build_master = real_build
check("the builder's own code is part of the stamp", M.master_stamp() != one)

print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} failure(s)")
sys.exit(1 if failures else 0)
