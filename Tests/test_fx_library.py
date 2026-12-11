"""The Niagara library's build plan (webship/fx_library.py SPEC + plan), no Unreal. Run with the engine Python:

    python Tests/test_fx_library.py

What the editor build cannot be trusted to catch by itself: a type of the catalog with no recipe, a recipe whose
spawn cap would let the live count pass the catalog's quest.max_particles, an HLSL input reading a user variable the
system never declares (Niagara compiles it to 0 without an error), or a template that is not one of the three the
build was proven on. The build itself is proven headless by Tools/editor/ws_fx_library.py / ws_fx_check.py.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import effects, fx_library  # noqa: E402

CAT = effects.load_catalog()
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


rows = fx_library.plan(CAT)
types = {e["type"] for e in CAT["entries"]}
check("plan: one system per catalog type (13)", len(rows) == 13 and {r["type"] for r in rows} == types,
      sorted(r["type"] for r in rows))
check("plan: the card fire reuses NS_Fire (no 14th system)",
      [r["name"] for r in rows].count("NS_Fire") == 1 and
      next(e for e in CAT["entries"] if e["id"] == "fire_card")["unreal"]["niagara"] == "/WebShip/FX/NS_Fire")
check("plan: every path is the catalog's, in the plugin library",
      all(r["path"] == next(e for e in CAT["entries"] if e["type"] == r["type"] and not e["match"]["card"])["unreal"]["niagara"]
          and r["path"].startswith(fx_library.FX_DIR + "/NS_") for r in rows))
check("plan: defaults are the plain entry's", next(r for r in rows if r["type"] == "fire")["defaults"]["size_m"] == 0.4)
check("spec: templates are the three proven ones",
      {s["template"] for s in fx_library.SPEC.values()} <= {"Fountain", "HangingParticulates", "ConfettiBurst"})
check("spec: materials are known", all(s["material"] in fx_library.MATERIALS for s in fx_library.SPEC.values()))
check("spec: fire and candle additive, nothing else",
      {t for t, s in fx_library.SPEC.items() if s["material"] == "additive"} == {"fire", "candle"})

# the cap: rate never above max / longest lifetime, so rate x lifetime stays under quest.max_particles
over = [(r["type"], r["cap_rate"] * fx_library.SPEC[r["type"]]["life"][1], r["max_particles"]) for r in rows
        if r["cap_rate"] * fx_library.SPEC[r["type"]]["life"][1] > r["max_particles"] + 1e-6]
check("cap: cap_rate x lifetime max <= quest.max_particles", not over, over)
for r in rows:
    life_inputs = {n: v["v"] for _s, m, n, v in fx_library.SPEC[r["type"]]["inputs"] if m == "InitializeParticle"
                   and n.startswith("Lifetime")}
    if tuple(life_inputs.values()) != fx_library.SPEC[r["type"]]["life"]:
        check(f"spec {r['type']}: Lifetime inputs match its life", False, life_inputs)
check("spec: Lifetime Min / Max inputs are what the cap divides by", not [f for f in failures if f.startswith("spec ")])
expr = fx_library.spawn_rate_expr(150)
check("cap: spawn_rate_expr round-trips", expr == "min(User.SpawnRate, 150.000)" and fx_library._cap_from_expr(expr) == 150.0,
      expr)
check("cap: an unreadable expression gives None", fx_library._cap_from_expr("User.SpawnRate") is None)

# every User.* an input reads is one the build declares
used = set()
for s in fx_library.SPEC.values():
    for _s, _m, _n, v in s["inputs"]:
        if v["kind"] in ("hlsl", "link"):
            used |= set(re.findall(r"User\.\w+", v["v"]))
check("spec: inputs read only the declared user variables", used <= set(fx_library.USER_VARS), used)
check("spec: every system reads User.Colour", all(any(v["kind"] == "link" and v["v"] == "User.Colour"
                                                       for _s, _m, _n, v in s["inputs"]) for s in fx_library.SPEC.values()))
uv = fx_library._user_variables({"colour": [1, 0.5, 0.25], "rate": 60, "size_m": 0.4, "speed": 1.2})
check("user variables: the four, with the catalog defaults",
      [u["name"] for u in uv] == list(fx_library.USER_VARS) and uv[0]["defaultValue"]["value"] == {"r": 1, "g": 0.5, "b": 0.25, "a": 1.0}
      and uv[2]["defaultValue"]["value"]["value"] == 0.4, uv)
check("emitter names", fx_library._emitter_name("water_jet") == "WaterJet" and fx_library._emitter_name("fire") == "Fire")

# the runtime home: copies in the project, never over the project's own system
V = fx_library.LIBRARY_VERSION
check("copy: nothing there -> copy", fx_library.copy_decision(False, None) == "copy")
check("copy: an asset without the copy tag is the user's own -> never touched",
      fx_library.copy_decision(True, None) == "user" and fx_library.copy_decision(True, "") == "user")
check("copy: ours of this version -> keep", fx_library.copy_decision(True, str(V)) == "keep")
check("copy: ours of an older version -> replace", fx_library.copy_decision(True, str(V - 1)) == "replace"
      and fx_library.copy_decision(True, "1", version=2) == "replace")
check("copy: ours of a newer version (a newer WebShip was here) -> keep", fx_library.copy_decision(True, str(V + 1)) == "keep")
check("copy: an unreadable tag of ours -> replace", fx_library.copy_decision(True, "x") == "replace")
check("copy: project paths", fx_library.project_path("/WebShip/FX/NS_Fire") == "/Game/WebShip/FX/NS_Fire"
      and fx_library.project_path("/WebShip/FX/Materials/MI_WS_FX_Translucent") == "/Game/WebShip/FX/Materials/MI_WS_FX_Translucent")
try:
    fx_library.project_path("/Game/Other/NS_X")
    check("copy: a path outside the library is refused", False)
except ValueError:
    check("copy: a path outside the library is refused", True)
check("copy: the project dir is the effects lookup's override dir", fx_library.PROJECT_DIR + "/" == effects.PROJECT_FX)

# the web viewer draws the same 13 types (particles.js TYPES): a type there without a system here is a gap
js = (ROOT / "Tools" / "three" / "viewer" / "particles.js").read_text(encoding="utf-8")
block = js[js.index("export const TYPES = {"):js.index("};", js.index("export const TYPES = {"))]
js_types = set(re.findall(r"^\s{2}(\w+):\s+\{ motion", block, re.M))
check("viewer: particles.js TYPES == SPEC types", js_types == set(fx_library.SPEC), js_types ^ set(fx_library.SPEC))

print("\nFAILED: " + ", ".join(failures) if failures else "\nAll passed.")
sys.exit(1 if failures else 0)
