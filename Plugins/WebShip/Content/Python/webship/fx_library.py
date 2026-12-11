"""The WebShip Niagara library: one system per catalog type, scripted from the engine's own Niagara templates.

The effect anchors effects.py places (Templates/Particles/catalog.json "unreal"."niagara") need a system on disk. This
module builds them into the PLUGIN content, /WebShip/FX/NS_<Type> (Plugins/WebShip/Content/FX), so every project
junctioned to the plugin has them; a project can override one by saving its own system at /Game/WebShip/FX/NS_<Type>
(effects.system_candidates: project first, plugin second).

How (UE 5.9): NiagaraSystem / NiagaraEmitter expose no UFUNCTION to edit a stack, and NiagaraEmitterHandle hides the
emitter instance, so the plain Python API cannot add an emitter or touch a module input. The engine's experimental
NiagaraToolsets plugin (NiagaraToolsets.NiagaraToolset_System, built on UNiagaraExternalEditUtilities) can, and its
tools are callable from Python as JSON through unreal.ToolsetRegistry.execute_tool (the same door the MCP uses). So:
  1. an empty system (AssetTools + NiagaraSystemFactoryNew);
  2. AddEmitter with the engine's template emitter (/Niagara/DefaultAssets/Templates/Emitters: Fountain,
     HangingParticulates, ConfettiBurst: the ones the "New Niagara System" wizard offers). Every one is CPUSim;
  3. AddUserVariables User.Colour / User.SpawnRate / User.Size / User.Speed, defaults = the catalog's plain entry;
  4. SetStackInputData on the template's own modules: linked to a user variable, or an HLSL expression over them
     (sizes in metres -> cm), or a constant; the spawn rate is min(User.SpawnRate, cap), cap = the catalog's
     quest.max_particles / the longest lifetime, so whatever effects.py sets, the live count stays under the cap;
  5. SetRendererData for the material: the engine's sprite materials only (DefaultSpriteMaterial, additive unlit, for
     fire and candle; two material instances of it / of M_DepthFade_SpriteSimple with the blend mode overridden to
     translucent for everything else; their Opacity is the sphere mask times the particle alpha, so a translucent
     override gives soft round sprites, not squares).
The toolset lives in an editor-only plugin: nothing in the built systems references it (only /Niagara and /WebShip).

The plugin library is the SOURCE, never what a map references: WebShip is enabled with TargetAllowList ["Editor"] in
every project, so /WebShip/ is mounted by the cook commandlet but not in a packaged Quest APK or web build, where a map
pointing at /WebShip/FX/NS_Fire would find nothing. effects.place therefore copies the system it needs, and the
material instance it uses, into the project (ensure_project_copy: /Game/WebShip/FX/NS_<Type>,
/Game/WebShip/FX/Materials/MI_WS_FX_*), re-points the copy's renderer at the project material, and places the copy.
A copy carries the metadata tag COPY_KEY = LIBRARY_VERSION; an asset at that path WITHOUT the tag is the project's own
system (an override) and is never touched.

SPEC is plain data (Tests/test_fx_library.py checks it against the catalog without Unreal); build() and check() need
the editor (Tools/editor/ws_fx_library.py runs them headless, menu "Rebuild Niagara library" in the editor).
"""

from __future__ import annotations

import json
import math

from webship import effects

FX_DIR = "/WebShip/FX"                              # plugin content: Plugins/WebShip/Content/FX
MAT_DIR = FX_DIR + "/Materials"
TOOLSET = "NiagaraToolsets.NiagaraToolset_System"
TOOLSET_PLUGIN = "NiagaraToolsets"
TEMPLATES = "/Niagara/DefaultAssets/Templates/Emitters"
META_KEY = "WebShipFX"                              # asset metadata: "<library version>|<template emitter>"
COPY_KEY = "WebShipFXCopy"                          # on a project copy: "<library version>" = copied by WebShip
PROJECT_DIR = "/Game/WebShip/FX"                    # the runtime home: WebShip is an editor-only plugin (see below)
LIBRARY_VERSION = 1                                 # bump when SPEC changes meaningfully: build() then rebuilds
USER_VARS = ("User.Colour", "User.SpawnRate", "User.Size", "User.Speed")

# the engine's sprite materials (all additive unlit) and the two translucent instances made from them
ENGINE_SPRITE = "/Niagara/DefaultAssets/DefaultSpriteMaterial.DefaultSpriteMaterial"
ENGINE_SOFT = "/Niagara/DefaultAssets/M_DepthFade_SpriteSimple.M_DepthFade_SpriteSimple"
MATERIALS = {
    "additive": {"asset": None, "parent": ENGINE_SPRITE},                       # used as is
    "translucent": {"asset": "MI_WS_FX_Translucent", "parent": ENGINE_SPRITE},  # water, confetti, leaves, dust
    "soft": {"asset": "MI_WS_FX_SoftTranslucent", "parent": ENGINE_SOFT},       # smoke, steam, fog: fades on walls
}

# script stacks as the toolset names them (ENiagaraScriptUsage)
EU, PS, PU = "EmitterUpdateScript", "ParticleSpawnScript", "ParticleUpdateScript"
S_CM = "User.Size * 100.0"                          # the effect's size, metres -> cm
V_CM = "User.Speed * 100.0"                         # its speed, m/s -> cm/s


def _f(x: float) -> dict:
    return {"kind": "float", "v": x}


def _v3(x: float, y: float, z: float) -> dict:
    return {"kind": "vec3", "v": [x, y, z]}


def _h(expr: str) -> dict:
    return {"kind": "hlsl", "v": expr}


def _colour() -> dict:
    return {"kind": "link", "v": "User.Colour", "type": "/Script/CoreUObject.LinearColor"}


def _enum(display: str) -> dict:
    return {"kind": "enum", "v": display}


def _fire_like(life, cone, sphere_k, sprite_k, lift, drag) -> list:
    """Fountain re-aimed upward: a short-lived additive plume rising in a narrow cone, buoyancy instead of gravity."""
    return [
        (PS, "InitializeParticle", "Lifetime Min", _f(life[0])), (PS, "InitializeParticle", "Lifetime Max", _f(life[1])),
        (PS, "InitializeParticle", "Color", _colour()),
        (PS, "InitializeParticle", "Uniform Sprite Size Min", _h(f"{S_CM} * {sprite_k[0]}")),
        (PS, "InitializeParticle", "Uniform Sprite Size Max", _h(f"{S_CM} * {sprite_k[1]}")),
        (PS, "ShapeLocation", "Sphere Radius", _h(f"{S_CM} * {sphere_k}")),
        (PS, "AddVelocity", "Velocity Speed", _h(V_CM)),
        (PS, "AddVelocity", "Cone Axis", _v3(0, 0, 1)), (PS, "AddVelocity", "Cone Angle", _f(cone)),
        (PU, "GravityForce", "Gravity", _v3(0, 0, lift)), (PU, "Drag", "Drag", _f(drag)),
    ]


def _plume(life, sprite_k, lift) -> list:
    """Smoke / steam: slow upward drift that grows over its life (ScaleSpriteSize added to the Fountain's stack)."""
    return [
        (PS, "InitializeParticle", "Lifetime Min", _f(life[0])), (PS, "InitializeParticle", "Lifetime Max", _f(life[1])),
        (PS, "InitializeParticle", "Color", _colour()),
        (PS, "InitializeParticle", "Uniform Sprite Size Min", _h(f"{S_CM} * {sprite_k[0]}")),
        (PS, "InitializeParticle", "Uniform Sprite Size Max", _h(f"{S_CM} * {sprite_k[1]}")),
        (PS, "ShapeLocation", "Sphere Radius", _h(f"{S_CM} * 0.05")),
        (PS, "AddVelocity", "Velocity Speed", _h(V_CM)),
        (PS, "AddVelocity", "Cone Axis", _v3(0, 0, 1)), (PS, "AddVelocity", "Cone Angle", _f(15)),
        (PU, "GravityForce", "Gravity", _v3(0, 0, lift)), (PU, "Drag", "Drag", _f(0.5)),
        # the added module defaults to a curve mode that hides Scale Factor: switch it first, as HangingParticulates has it
        (PU, "ScaleSpriteSize", "Scale Sprite Size Mode", _enum("Non-Uniform")),
        (PU, "ScaleSpriteSize", "Scale Factor", _h("float2(1.0, 1.0) * (1.0 + 2.0 * Particles.NormalizedAge)")),
    ]


def _water(life, axis, cone, sprite_cm) -> list:
    """Fountain kept ballistic (its gravity stays -980): drops launched along `axis` at User.Speed."""
    return [
        (PS, "InitializeParticle", "Lifetime Min", _f(life[0])), (PS, "InitializeParticle", "Lifetime Max", _f(life[1])),
        (PS, "InitializeParticle", "Color", _colour()),
        (PS, "InitializeParticle", "Uniform Sprite Size Min", _f(sprite_cm[0])),
        (PS, "InitializeParticle", "Uniform Sprite Size Max", _f(sprite_cm[1])),
        (PS, "AddVelocity", "Velocity Speed", _h(V_CM)),
        (PS, "AddVelocity", "Cone Axis", _v3(*axis)), (PS, "AddVelocity", "Cone Angle", _f(cone)),
        (PU, "Drag", "Drag", _f(0.1)),
    ]


def _hanging(life, box, wind, sprite) -> list:
    """HangingParticulates: particles born anywhere in a box (sized by User.Size), carried by a wind (User.Speed)."""
    return [
        (PS, "InitializeParticle", "Lifetime Min", _f(life[0])), (PS, "InitializeParticle", "Lifetime Max", _f(life[1])),
        (PS, "InitializeParticle", "Color", _colour()),
        (PS, "InitializeParticle", "Uniform Sprite Size Min", sprite[0]),
        (PS, "InitializeParticle", "Uniform Sprite Size Max", sprite[1]),
        (PS, "ShapeLocation", "Box Size", _h(box)),
        (PU, "WindForce", "Wind Speed", _h(wind)),
    ]


def _flutter(life, sphere_k) -> list:
    """ConfettiBurst made continuous: its burst replaced by a spawn rate, looping forever, tumbling under gravity."""
    return [
        (EU, "EmitterState", "Loop Behavior", _enum("Infinite")),
        (PS, "InitializeParticle", "Lifetime Min", _f(life[0])), (PS, "InitializeParticle", "Lifetime Max", _f(life[1])),
        (PS, "InitializeParticle", "Color", _colour()),
        (PS, "ShapeLocation", "Sphere Radius", _h(f"{S_CM} * {sphere_k}")),
        (PS, "AddVelocity", "Velocity Speed", _h(V_CM)),
    ]


# type -> how to build it. template = the engine emitter; life = (min, max) s as set below (the cap divides by max);
# add / remove = modules added to / removed from a stack before the inputs are set.
SPEC = {
    "fire": {"template": "Fountain", "material": "additive", "life": (0.45, 0.8),
             "inputs": _fire_like((0.45, 0.8), 12, 0.12, (0.3, 0.5), 60, 1.5)},
    "candle": {"template": "Fountain", "material": "additive", "life": (0.25, 0.4),
               "inputs": _fire_like((0.25, 0.4), 4, 0.1, (0.5, 0.8), 20, 2.0)},
    "smoke": {"template": "Fountain", "material": "soft", "life": (4.0, 7.0),
              "add": [(PU, "/Niagara/Modules/Update/Size/ScaleSpriteSize.ScaleSpriteSize")],
              "inputs": _plume((4.0, 7.0), (0.15, 0.3), 15)},
    "steam": {"template": "Fountain", "material": "soft", "life": (1.5, 3.0),
              "add": [(PU, "/Niagara/Modules/Update/Size/ScaleSpriteSize.ScaleSpriteSize")],
              "inputs": _plume((1.5, 3.0), (0.1, 0.2), 25)},
    # 50 degrees above the actor's forward (X), as the viewer's jet (particles.js TYPES.water_jet.pitch)
    "water_jet": {"template": "Fountain", "material": "translucent", "life": (0.9, 1.2),
                  "inputs": _water((0.9, 1.2), (0.643, 0.0, 0.766), 4, (3, 5))},
    "fountain": {"template": "Fountain", "material": "translucent", "life": (1.4, 1.75),
                 "inputs": _water((1.4, 1.75), (0.0, 0.0, 1.0), 10, (3, 5))},
    # a sheet as wide as User.Size along the actor's Y, pushed forward (X) and falling: ~User.Size m in 0.7 s
    "waterfall": {"template": "Fountain", "material": "translucent", "life": (0.7, 0.8),
                  "inputs": [(PS, "ShapeLocation", "Shape Primitive", _enum("Box / Plane")),
                             (PS, "ShapeLocation", "Box Size", _h(f"float3(10.0, {S_CM}, 10.0)")),
                             *_water((0.7, 0.8), (1.0, 0.0, 0.0), 8, (5, 7)),
                             (PS, "AddVelocity", "Velocity Speed", _h(f"{V_CM} * 0.25"))]},
    # scene-wide weather (no anchor: placed by whoever enables it, around the player): straight down at User.Speed
    "rain": {"template": "Fountain", "material": "translucent", "life": (1.2, 1.5),
             "inputs": [(PS, "ShapeLocation", "Shape Primitive", _enum("Box / Plane")),
                        (PS, "ShapeLocation", "Box Size", _h(f"float3({S_CM}, {S_CM}, 10.0)")),
                        *_water((1.2, 1.5), (0.0, 0.0, -1.0), 2, (1, 1.5))]},
    "snow": {"template": "HangingParticulates", "material": "translucent", "life": (6.0, 8.0),
             "inputs": _hanging((6.0, 8.0), f"float3({S_CM}, {S_CM}, 600.0)", f"float3(0.0, 0.0, -{V_CM})",
                                (_f(1.5), _f(3.0)))},
    "fog": {"template": "HangingParticulates", "material": "soft", "life": (10.0, 16.0),
            "inputs": _hanging((10.0, 16.0), f"float3({S_CM}, {S_CM}, {S_CM} * 0.15)", f"float3({V_CM}, 0.0, 0.0)",
                               (_h(f"{S_CM} * 0.35"), _h(f"{S_CM} * 0.5")))},
    "dust": {"template": "HangingParticulates", "material": "translucent", "life": (6.0, 10.0),
             "inputs": _hanging((6.0, 10.0), f"float3({S_CM}, {S_CM}, {S_CM} * 0.6)", f"float3({V_CM}, 0.0, 0.0)",
                                (_f(0.8), _f(1.6)))},
    "confetti": {"template": "ConfettiBurst", "material": "translucent", "life": (4.0, 6.0),
                 "add": [(EU, "/Niagara/Modules/Emitter/SpawnRate.SpawnRate")], "remove": [(EU, "SpawnBurst_Instantaneous")],
                 "inputs": _flutter((4.0, 6.0), 0.5)},
    "leaves": {"template": "ConfettiBurst", "material": "translucent", "life": (6.0, 8.0),
               "add": [(EU, "/Niagara/Modules/Emitter/SpawnRate.SpawnRate")], "remove": [(EU, "SpawnBurst_Instantaneous")],
               "inputs": _flutter((6.0, 8.0), 0.5)},
}


def plan(catalog: dict | None = None) -> list:
    """One row per system to build, from the catalog's plain (non-card) entries: {type, path (plugin), name, template,
    material, defaults, max_particles, cap_rate, emitter}. Pure: the tests hold it against the catalog."""
    catalog = catalog or effects.load_catalog()
    rows, seen = [], set()
    for e in catalog.get("entries", []):
        if e.get("match", {}).get("card"):
            continue                                    # fire_card reuses NS_Fire with its own User.* values
        t = e["type"]
        if t in seen:
            continue
        seen.add(t)
        spec = SPEC[t]
        name = e["unreal"]["niagara"].rsplit("/", 1)[-1]
        mx = int(e["quest"]["max_particles"])
        rows.append({"type": t, "name": name, "path": f"{FX_DIR}/{name}", "template": spec["template"],
                     "material": spec["material"], "defaults": e["defaults"], "max_particles": mx,
                     # floored, not rounded: a rounded-up cap could let rate x lifetime pass the max by a fraction
                     "cap_rate": math.floor(mx / spec["life"][1] * 1000) / 1000, "emitter": _emitter_name(t)})
    return rows


def _emitter_name(type_: str) -> str:
    return "".join(p.capitalize() for p in type_.split("_"))      # water_jet -> WaterJet


def spawn_rate_expr(cap_rate: float) -> str:
    """The SpawnRate input: User.SpawnRate as effects.py sets it, never above the Quest cap."""
    return f"min(User.SpawnRate, {cap_rate:.3f})"


# ------------------------------------------------------------------------------------------------- editor side

class ToolError(RuntimeError):
    pass


def _ref(path: str) -> dict:
    return {"refPath": path}


def tool(name: str, **kw):
    """Run one NiagaraToolset_System tool synchronously. The edit tools complete inside the call (checked: a write
    returns is_complete True at once); the async ones (compile state, stack issues) need an engine tick and are not used.
    Returns the decoded "returnValue"; raises ToolError with the toolset's own message on an error."""
    import unreal
    r = unreal.ToolsetRegistry.execute_tool(TOOLSET, name, json.dumps(kw))
    if not r.is_complete:
        raise ToolError(f"{name}: did not complete synchronously")
    err = str(r.get_editor_property("error") or "")
    if err:
        raise ToolError(f"{name}: {err.splitlines()[0]}")
    v = r.get_value_as_json_string()
    for _ in range(2):                                  # the value comes JSON-encoded inside a JSON string
        if isinstance(v, str) and v:
            v = json.loads(v)
    return v.get("returnValue") if isinstance(v, dict) else v


def toolset_ready() -> str | None:
    """None when the Niagara toolset can be called, else why not (the plugin is enabled by WebShip.uplugin)."""
    import unreal
    if getattr(unreal, "ToolsetRegistry", None) is None or not unreal.ToolsetRegistry.is_available():
        return "the ToolsetRegistry plugin is not loaded"
    if not unreal.ToolsetRegistry.is_toolset_registered(TOOLSET):
        return (f"the {TOOLSET_PLUGIN} plugin is not enabled (WebShip.uplugin enables it: restart the editor once; "
                "headless: add -EnablePlugins=NiagaraToolsets)")
    return None


def _input_value(spec: dict, current: dict | None) -> dict:
    k, v = spec["kind"], spec["v"]
    if k == "float":
        return {"struct": _ref("/Script/Niagara.NiagaraFloat"), "value": {"value": v}}
    if k == "vec3":
        return {"struct": _ref("/Script/CoreUObject.Vector3f"), "value": {"x": v[0], "y": v[1], "z": v[2]}}
    if k == "hlsl":
        return {"struct": _ref("/Script/NiagaraEditor.NiagaraExt_StackInputData_HlslExpression"),
                "value": {"hlslExpression": v}}
    if k == "link":
        return {"struct": _ref("/Script/NiagaraEditor.NiagaraExt_StackInputData_Linked"),
                "value": {"linkedVariable": {"name": v, "type": {"classStructOrEnum": _ref(spec["type"])}}}}
    if k == "enum":
        # current = (the input's value, its schema). The enum type comes from the value; the authored entry name
        # ("ENiagara_LocationShapes::NewEnumerator2") from the schema: the header says a write accepts the display name,
        # but 5.9 refused "Box / Plane" while listing it as an entry, so the display name is mapped here.
        value, schema = current
        enum = ((value or {}).get("value") or {}).get("enum")
        entries = (schema or {}).get("enumEntries") or []
        key = "".join(v.lower().split())
        name = next((e.get("name") for e in entries if "".join(str(e.get("displayName", "")).lower().split()) == key), None)
        if not enum or not name:
            raise ToolError(f"enum entry {v!r} not found (entries: {[e.get('displayName') for e in entries]}, enum {enum})")
        return {"struct": _ref("/Script/NiagaraEditor.NiagaraExt_StackInputData_Enum"),
                "value": {"enum": enum, "enumName": name}}
    raise ValueError(k)


def _user_variables(defaults: dict) -> list:
    c = list(defaults.get("colour") or [1.0, 1.0, 1.0])
    flt = "/Script/Niagara.NiagaraFloat"
    def f(name, x):
        return {"name": name, "type": {"classStructOrEnum": _ref(flt)},
                "defaultValue": {"struct": _ref(flt), "value": {"value": float(x)}}}
    return [{"name": "User.Colour", "type": {"classStructOrEnum": _ref("/Script/CoreUObject.LinearColor")},
             "defaultValue": {"struct": _ref("/Script/CoreUObject.LinearColor"),
                              "value": {"r": c[0], "g": c[1], "b": c[2], "a": 1.0}}},
            f("User.SpawnRate", defaults.get("rate", 10)), f("User.Size", defaults.get("size_m", 1)),
            f("User.Speed", defaults.get("speed", 1))]


def _log(msg: str, warn: bool = False) -> None:
    import unreal
    (unreal.log_warning if warn else unreal.log)(f"WebShip fx_library: {msg}")


def _scan() -> None:
    """A commandlet's asset registry has not scanned plugin content yet: list_assets under /Niagara is empty and
    load_asset returns None until it has."""
    import unreal
    unreal.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous(["/Niagara", FX_DIR], True)


def ensure_materials(force: bool = False) -> dict:
    """The translucent material instances (MATERIALS): parent = an engine sprite material, blend mode overridden.
    Returns {key: material object path}. Re-reads the override after the save (a silent no-op would leave it additive)."""
    import unreal
    eal = unreal.EditorAssetLibrary
    at = unreal.AssetToolsHelpers.get_asset_tools()
    out = {}
    for key, m in MATERIALS.items():
        if not m["asset"]:
            out[key] = m["parent"]
            continue
        pkg = f"{MAT_DIR}/{m['asset']}"
        if force and eal.does_asset_exist(pkg) and not eal.delete_asset(pkg):
            raise RuntimeError(f"could not delete {pkg} to rebuild it")
        mi = eal.load_asset(pkg) if eal.does_asset_exist(pkg) else None
        if mi is None:
            mi = at.create_asset(m["asset"], MAT_DIR, unreal.MaterialInstanceConstant,
                                 unreal.MaterialInstanceConstantFactoryNew())
            if mi is None:
                raise RuntimeError(f"could not create {pkg}")
            unreal.MaterialEditingLibrary.set_material_instance_parent(mi, eal.load_asset(m["parent"]))
            ov = mi.get_editor_property("base_property_overrides")
            ov.set_editor_property("override_blend_mode", True)
            ov.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
            mi.set_editor_property("base_property_overrides", ov)
            unreal.MaterialEditingLibrary.update_material_instance(mi)
            if not eal.save_loaded_asset(mi, False):
                raise RuntimeError(f"could not save {pkg}")
        bp = mi.get_editor_property("base_property_overrides")
        if not bp.get_editor_property("override_blend_mode") or \
                bp.get_editor_property("blend_mode") != unreal.BlendMode.BLEND_TRANSLUCENT:
            raise RuntimeError(f"{pkg}: the translucent blend override did not stick")
        out[key] = mi.get_path_name()
    return out


def _build_one(row: dict, materials: dict) -> dict:
    import unreal
    eal = unreal.EditorAssetLibrary
    at = unreal.AssetToolsHelpers.get_asset_tools()
    spec = SPEC[row["type"]]
    sysobj = at.create_asset(row["name"], FX_DIR, unreal.NiagaraSystem, unreal.NiagaraSystemFactoryNew())
    if sysobj is None:
        raise RuntimeError(f"could not create {row['path']}")
    sp = sysobj.get_path_name()
    em = row["emitter"]
    topo = tool("AddEmitter", system=_ref(sp), templateEmitter=_ref(f"{TEMPLATES}/{row['template']}.{row['template']}"),
                emitterName=em)
    em = (topo or {}).get("emitterName") or em          # the toolset may uniquify the name
    if (topo or {}).get("simTarget") != "CPUSim":
        # ConfettiBurst ships as a GPU sim: Quest-safe means CPU (none of its modules is GPU-only). Set, then re-read.
        tool("SetEmitterData", emitterRef={"system": _ref(sp), "emitterName": em},
             emitterData={"propertyValues": json.dumps({"SimTarget": "CPUSim"})})
        topo = tool("GetEmitterTopology", emitterRef={"system": _ref(sp), "emitterName": em})
        if (topo or {}).get("simTarget") != "CPUSim":
            raise RuntimeError(f"{row['template']} stays {topo and topo.get('simTarget')} after SimTarget=CPUSim")
    tool("AddUserVariables", system=_ref(sp), variablesToAdd=_user_variables(row["defaults"]))
    for script, module_asset in spec.get("add", []):
        tool("AddModule", moduleLocationRef={"system": _ref(sp), "emitterName": em, "scriptName": script},
             moduleAsset=_ref(module_asset))
    for script, module in spec.get("remove", []):
        tool("RemoveModule", moduleRef={"system": _ref(sp), "emitterName": em, "scriptName": script, "moduleName": module})
    inputs = [(EU, "SpawnRate", "SpawnRate", _h(spawn_rate_expr(row["cap_rate"])))] + list(spec["inputs"])
    for script, module, name, value in inputs:
        ref = {"system": _ref(sp), "emitterName": em, "scriptName": script, "moduleName": module, "inputNameStack": [name]}
        current = (tool("GetStackInputData", stackInputRef=ref), tool("GetStackInputSchema", stackInputRef=ref)) \
            if value["kind"] == "enum" else None
        tool("SetStackInputData", stackInputRef=ref, inputData=_input_value(value, current))
    tool("SetRendererData", rendererRef={"system": _ref(sp), "emitterName": em, "rendererIndex": 0},
         rendererData={"propertyValues": json.dumps({"Material": _ref(materials[row["material"]])})})
    eal.set_metadata_tag(sysobj, META_KEY, f"{LIBRARY_VERSION}|{row['template']}")
    if not eal.save_loaded_asset(sysobj, False):       # a Niagara system waits for its script compile in PreSave
        raise RuntimeError(f"could not save {row['path']}")
    return {"type": row["type"], "path": row["path"], "template": row["template"], "emitter": em,
            "inputs": len(inputs), "status": "built"}


def _current(path: str) -> bool:
    """The system on disk was built by this LIBRARY_VERSION (metadata tag), so a plain build() can skip it."""
    import unreal
    eal = unreal.EditorAssetLibrary
    if not eal.does_asset_exist(path):
        return False
    obj = eal.load_asset(path)
    tag = eal.get_metadata_tag(obj, META_KEY) if obj else ""
    return bool(tag) and tag.split("|")[0] == str(LIBRARY_VERSION)


def build(force: bool = False, types: list | None = None) -> dict:
    """Build every system of plan() that is missing (or of an older LIBRARY_VERSION; all of them with force).
    Idempotent. A system that fails is deleted again (never a half-built asset on disk) and reported; the others go on.
    Returns {"built": [...], "kept": [...], "failed": [{type, path, error}], "materials": {...}}."""
    import unreal
    why = toolset_ready()
    if why:
        raise RuntimeError(f"cannot build the Niagara library: {why}")
    _scan()
    eal = unreal.EditorAssetLibrary
    materials = ensure_materials(force)
    out = {"built": [], "kept": [], "failed": [], "materials": materials}
    for row in plan():
        if types and row["type"] not in types:
            continue
        if not force and _current(row["path"]):
            out["kept"].append(row["path"])
            continue
        # delete_asset is a force delete (references are nulled, never refused): callers check library_referencers()
        # first (the menu does). It returns False only when the package cannot be deleted at all (read-only file).
        if eal.does_asset_exist(row["path"]) and not eal.delete_asset(row["path"]):
            out["failed"].append({"type": row["type"], "path": row["path"], "error": "could not delete the old system"})
            continue
        try:
            out["built"].append(_build_one(row, materials))
            _log(f"built {row['path']} from {row['template']}")
        except Exception as e:  # noqa: BLE001 - one system's failure is reported, the rest still builds
            _log(f"{row['path']} FAILED: {e}", True)
            out["failed"].append({"type": row["type"], "path": row["path"], "error": str(e)})
            if eal.does_asset_exist(row["path"]):
                eal.delete_asset(row["path"])
    return out


def copy_decision(exists: bool, copy_tag: str | None, version: int = LIBRARY_VERSION) -> str:
    """What ensure_project_copy does with the project path, from what is there. Pure (Tests/test_fx_library.py).
    "copy": nothing there; "keep": WebShip's copy of this version or newer; "replace": WebShip's copy of an older
    version; "user": an asset without the copy tag, i.e. the project's own override (never overwritten)."""
    if not exists:
        return "copy"
    if not copy_tag:
        return "user"
    try:
        return "keep" if int(str(copy_tag).split("|")[0]) >= version else "replace"
    except ValueError:
        return "replace"                                # a tag we wrote but cannot read: ours, so ours to redo


def project_path(plugin_path: str) -> str:
    """/WebShip/FX/NS_Fire -> /Game/WebShip/FX/NS_Fire, /WebShip/FX/Materials/MI_x -> /Game/WebShip/FX/Materials/MI_x."""
    if not plugin_path.startswith(FX_DIR + "/"):
        raise ValueError(f"{plugin_path} is not in {FX_DIR}")
    return PROJECT_DIR + plugin_path[len(FX_DIR):]


def _object_path(package: str) -> str:
    return f"{package}.{package.rsplit('/', 1)[-1]}"


def _copy_asset(src: str, dst: str) -> str:
    """Copy one plugin asset to its project path per copy_decision. Returns the decision taken."""
    import unreal
    eal = unreal.EditorAssetLibrary
    exists = eal.does_asset_exist(dst)
    tag = eal.get_metadata_tag(eal.load_asset(dst), COPY_KEY) if exists else None
    what = copy_decision(exists, tag)
    if what in ("keep", "user"):
        return what
    if not eal.does_asset_exist(src):
        raise RuntimeError(f"{src} is not in the plugin library (WebShip > Rebuild Niagara library)")
    if what == "replace" and not eal.delete_asset(dst):     # a force delete: place() removed its FX actors first
        raise RuntimeError(f"could not replace the older copy {dst}")
    obj = eal.duplicate_asset(src, dst)
    if obj is None:
        raise RuntimeError(f"could not copy {src} to {dst}")
    eal.set_metadata_tag(obj, COPY_KEY, str(LIBRARY_VERSION))
    if not eal.save_loaded_asset(obj, False):
        raise RuntimeError(f"could not save {dst}")
    return what


def renderer_material(system_object_path: str) -> str | None:
    """The first sprite renderer's material (object path) of a system's first emitter, through the toolset."""
    summary = tool("GetSystemSummary", system=_ref(system_object_path)) or {}
    em = (summary.get("emitters") or [{}])[0].get("emitterName")
    if not em:
        return None
    rd = tool("GetRendererData", rendererRef={"system": _ref(system_object_path), "emitterName": em, "rendererIndex": 0})
    return (json.loads((rd or {}).get("propertyValues") or "{}").get("Material") or {}).get("refPath")


def ensure_project_copy(plugin_system: str) -> dict:
    """The project copy of one plugin system, made or refreshed when needed (copy_decision), with its material
    instance copied too and the copy's renderer re-pointed at the PROJECT material (a duplicated system still points at
    /WebShip/FX/Materials, which a packaged build does not have). Re-reads the material after the save and raises if it
    still points into the plugin. Returns {"path": project system path, "system": decision, "material": decision|None,
    "material_path": what the copy renders with}."""
    import unreal
    eal = unreal.EditorAssetLibrary
    dst = project_path(plugin_system)
    out = {"path": dst, "system": _copy_asset(plugin_system, dst), "material": None, "material_path": None}
    if out["system"] == "user":
        return out                                       # the project's own system: what it renders with is its business
    if toolset_ready() is not None:
        raise RuntimeError(f"cannot re-point {dst} at the project material: {toolset_ready()}")
    mat = renderer_material(_object_path(dst))
    if mat and mat.startswith(FX_DIR + "/"):
        mat_pkg = mat.split(".")[0]
        out["material"] = _copy_asset(mat_pkg, project_path(mat_pkg))
        em = (tool("GetSystemSummary", system=_ref(_object_path(dst))) or {}).get("emitters", [{}])[0]["emitterName"]
        tool("SetRendererData", rendererRef={"system": _ref(_object_path(dst)), "emitterName": em, "rendererIndex": 0},
             rendererData={"propertyValues": json.dumps({"Material": _ref(_object_path(project_path(mat_pkg)))})})
        if not eal.save_loaded_asset(eal.load_asset(dst), False):
            raise RuntimeError(f"could not save {dst}")
        mat = renderer_material(_object_path(dst))
    if mat and mat.startswith(FX_DIR + "/"):
        raise RuntimeError(f"{dst} still renders with the plugin's {mat}: a packaged build would miss it")
    out["material_path"] = mat
    return out


def library_referencers() -> dict:
    """{library asset: [packages outside /WebShip/FX that reference it]}, loading them to confirm. Rebuilding deletes
    every library asset first, and EditorAssetLibrary.delete_asset is a FORCE delete (ObjectTools::ForceDeleteObjects,
    no prompt): it would null those references (placed FX actors with an empty component, a dirty map). So a rebuild
    with any referencer must not start. Placed effects normally reference the project copies, not these."""
    import unreal
    _scan()
    eal = unreal.EditorAssetLibrary
    paths = [r["path"] for r in plan()] + [f"{MAT_DIR}/{m['asset']}" for m in MATERIALS.values() if m["asset"]]
    out = {}
    for p in paths:
        if not eal.does_asset_exist(p):
            continue
        refs = [str(r) for r in eal.find_package_referencers_for_asset(p, True) if not str(r).startswith(FX_DIR + "/")]
        if refs:
            out[p] = refs
    return out


def check() -> list:
    """Per system, read back through the asset (in the same process as a build this is the loaded object, not a fresh
    load from disk; ws_fx_check.py runs in its own process): exists, loads as NiagaraSystem, emitter sim targets (all
    must be CPUSim), user variables present, template (metadata), lifetime max and the SpawnRate expression read back
    from the module inputs and the steady-state particle ceiling they imply (cap rate x longest lifetime, against
    quest.max_particles), the renderer's material (must be the one SPEC asks for) and one Size- or Speed-driven input
    (its HLSL must be SPEC's). Uses the toolset's read tools when it is there; without it only existence / load /
    metadata are checked."""
    import unreal
    _scan()
    eal = unreal.EditorAssetLibrary
    can_read = toolset_ready() is None
    rows = []
    for row in plan():
        r = {"type": row["type"], "path": row["path"], "template": None, "exists": False, "loads": False,
             "cpu_only": None, "user": [], "max_particles": row["max_particles"], "ceiling": None, "ok": False, "why": []}
        rows.append(r)
        if not eal.does_asset_exist(row["path"]):
            r["why"].append("missing")
            continue
        r["exists"] = True
        obj = eal.load_asset(row["path"])
        if not isinstance(obj, unreal.NiagaraSystem):
            r["why"].append(f"loads as {type(obj).__name__}")
            continue
        r["loads"] = True
        tag = eal.get_metadata_tag(obj, META_KEY) or ""
        r["template"] = tag.split("|")[1] if "|" in tag else None
        params = unreal.NiagaraFunctionLibrary.get_all_user_parameters(obj)
        # get_all_user_parameters names them without the namespace ("Colour"): put it back to compare with USER_VARS
        r["user"] = sorted(n if n.startswith("User.") else "User." + n
                           for n in (str(p.get_editor_property("parameter_name")) for p in params))
        if not can_read:
            r["why"].append("toolset not loaded: sim target and counts not read")
        else:
            summary = tool("GetSystemSummary", system=_ref(obj.get_path_name())) or {}
            sims = [e.get("simTarget") for e in summary.get("emitters", [])]
            r["cpu_only"] = bool(sims) and all(s == "CPUSim" for s in sims)
            if not r["cpu_only"]:
                r["why"].append(f"sim targets {sims}")
            em = (summary.get("emitters") or [{}])[0].get("emitterName", row["emitter"])
            def val(script, module, name):
                v = tool("GetStackInputData", stackInputRef={"system": _ref(obj.get_path_name()), "emitterName": em,
                         "scriptName": script, "moduleName": module, "inputNameStack": [name]}) or {}
                return v.get("value") or {}
            life = val(PS, "InitializeParticle", "Lifetime Max").get("value")
            expr = val(EU, "SpawnRate", "SpawnRate").get("hlslExpression", "")
            cap = _cap_from_expr(expr)
            r["spawn_rate"], r["life_max"] = expr, life
            # the material SPEC asks for (an engine material, or the plugin's instance)
            want_mat = MATERIALS[SPEC[row["type"]]["material"]]
            want_mat = want_mat["parent"] if not want_mat["asset"] else _object_path(f"{MAT_DIR}/{want_mat['asset']}")
            r["material"] = renderer_material(obj.get_path_name())
            if r["material"] != want_mat:
                r["why"].append(f"renderer material {r['material']} (want {want_mat})")
            # one input driven by User.Size / User.Speed: the HLSL on disk must be SPEC's
            probe = next(((sc, m, n, v["v"]) for sc, m, n, v in SPEC[row["type"]]["inputs"]
                          if v["kind"] == "hlsl" and ("User.Size" in v["v"] or "User.Speed" in v["v"])), None)
            if probe:
                got = val(probe[0], probe[1], probe[2]).get("hlslExpression")
                r["driven"] = f"{probe[1]}.{probe[2]} = {got}"
                if got != probe[3]:
                    r["why"].append(f"{probe[1]}.{probe[2]} reads {got!r}, SPEC {probe[3]!r}")
            if life and cap is not None:
                r["ceiling"] = round(cap * float(life))
                if r["ceiling"] > row["max_particles"] + 1:
                    r["why"].append(f"ceiling {r['ceiling']} > quest.max_particles {row['max_particles']}")
            else:
                r["why"].append(f"spawn cap not readable (SpawnRate {expr!r}, lifetime max {life!r})")
        missing = [u for u in USER_VARS if u not in r["user"]]
        if missing:
            r["why"].append(f"user variables missing {missing}")
        r["ok"] = not r["why"]
    return rows


def _cap_from_expr(expr: str) -> float | None:
    """min(User.SpawnRate, 150.000) -> 150.0 (the form spawn_rate_expr writes)."""
    try:
        return float(expr.rsplit(",", 1)[1].strip().rstrip(")"))
    except (IndexError, ValueError):
        return None
