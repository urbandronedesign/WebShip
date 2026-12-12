"""matassign: the intake config and the presets (no Unreal)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Plugins", "WebShip", "Content", "Python"))
from webship import matassign as A  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  {info}" if info and not ok else ""))
    fails += 0 if ok else 1


serre = {"assign": {"Silver": "white_aluminium", "Car_paint_Black_Matte_2": "white_aluminium",
                    "Default_material": "white_aluminium"}}
check("config: Serre's frame", A.config(serre) == serre["assign"])
check("config: none", A.config(None) == {} and A.config({}) == {})
check("config: an asset path is accepted", A.config({"assign": {"X": "/Game/My/MI_Frame"}}) == {"X": "/Game/My/MI_Frame"})
for bad in ({"assign": {"Silver": "white_aluminum"}}, {"assign": {"Silver": 3}}, {"assign": ["Silver"]}):
    try:
        A.config(bad)
        check(f"config rejects {bad}", False)
    except ValueError:
        check(f"config rejects {bad}", True)
check("preset names", A.preset_asset_name("white_aluminium") == "MI_WS_WhiteAluminium")
check("painted presets are dielectric, values in range",
      all(0 <= v <= 1 for p in A.PRESETS.values() for k, v in p.items() if k != "TintColor")
      and A.PRESETS["white_aluminium"]["MetallicAmount"] == 0.0)

print("All passed." if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
