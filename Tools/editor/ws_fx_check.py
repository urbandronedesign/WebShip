"""Proof that the WebShip Niagara library works through effects.place, on a throwaway map in the project.

Best run as an editor that ticks (it then also reads the compile state of every system), editor closed otherwise:
    UnrealEditor.exe <uproject> -ExecutePythonScript="<WebShip>/Tools/editor/ws_fx_check.py"
        -nullrhi -unattended -nop4 -nosplash -DisablePlugins=Fab -abslog=<log>
As a commandlet (-run=pythonscript -script=...) it runs the same checks except the compile state: a commandlet never
ticks, and the toolset's GetSystemCompileState completes on a tick.

1. fx_library.check() in this fresh process (so: loaded from disk): every system loads as a NiagaraSystem, CPU sims
   only, the four user variables, the spawn ceiling (cap x longest lifetime) under quest.max_particles, the renderer
   material SPEC asks for, one User.Size / User.Speed driven input as SPEC wrote it.
2. A blank map, one synthetic anchor per catalog entry (13 plain types + the fire card), effects.place TWICE: the second
   run must remove exactly what the first placed and place the same counts (idempotence). Every placed system must be
   the PROJECT copy (/Game/WebShip/FX, tag WebShipFXCopy = library version) rendering with a /Game or /Niagara material,
   never /WebShip (not in a packaged build).
3. The map is saved to TEST_MAP, a blank map loaded, TEST_MAP loaded back, and the user values (Colour, SpawnRate, Size,
   Speed) and lights re-read from the RELOADED actors: the per-instance overrides survive a save.
4. Editor only: GetSystemCompileState of every library system and every project copy: no error, no warning, not stale.
5. Clean-up: the test map, and the project copies THIS run created (decision "copy"; never one that was there before).
No particle count is read (no script API for it): the look is checked in a viewport, not here.
    WS_FX_LIBRARY PASS 13 systems ... / WS_FX_LIBRARY FAIL <why>
"""

import json
import os
import shutil
import traceback

import unreal

from webship import effects, fx_library

MAX_TICKS = 3000                # ~ a minute at nullrhi tick rates: a compile that has not settled by then is a FAIL
TEST_DIR = "/Game/WebShipFXCheck"
TEST_MAP = TEST_DIR + "/L_FXCheck"
eal = unreal.EditorAssetLibrary


def _anchors(catalog: dict) -> list:
    out = []
    for i, e in enumerate(catalog["entries"]):
        card = bool(e["match"].get("card"))
        out.append({"label": f"check_{e['id']}", "guid": None, "kind": "particle", "type": e["type"], "name": e["id"],
                    "asset": None, "source": "card" if card else "label", "loc": [i * 500.0, 0.0, 100.0],
                    "rot": [0.0, 0.0, 0.0], "scale": 1.0, "card": card, "entry": e["id"]})
    return out


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-3 * max(1.0, abs(b))


def _get(getter, name: str):
    """NiagaraComponent.get_variable_* returns (value, is_valid) in 5.9: an absent variable reads as not valid, not 0."""
    r = getter(name)
    value, valid = (r[0], r[1]) if isinstance(r, tuple) else (r, True)
    if not valid:
        raise RuntimeError(f"{name} is not set on the component")
    return value


def _fx_actors(world) -> dict:
    return {a.get_actor_label(): a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor)
            if effects.is_fx(a)}


def _read_back(world, catalog: dict, anchors: list, tag: str) -> list:
    """Per anchor: system is the project copy, user values and light as the catalog says. Returns problems."""
    problems, by_label, n_by_type = [], _fx_actors(world), {}
    for a in anchors:
        want = next(x for x in catalog["entries"] if x["id"] == a["entry"])["defaults"]
        n = n_by_type[a["type"]] = n_by_type.get(a["type"], 0) + 1
        fx = by_label.get(f"{effects.FX_PREFIX}{a['type']}_{n}")
        if fx is None:
            problems.append(f"{tag} {a['entry']}: no FX actor")
            continue
        comp = fx.get_editor_property("niagara_component")
        sysp = (comp.get_asset().get_path_name() if comp.get_asset() else "").split(".")[0]
        try:
            size, rate = _get(comp.get_variable_float, "User.Size"), _get(comp.get_variable_float, "User.SpawnRate")
            speed, col = _get(comp.get_variable_float, "User.Speed"), _get(comp.get_variable_color, "User.Colour")
        except RuntimeError as e:
            problems.append(f"{tag} {a['entry']}: {e}")
            continue
        light = by_label.get(f"{effects.FX_PREFIX}{a['type']}_{n}_Light")
        ok = (sysp.startswith(fx_library.PROJECT_DIR + "/") and _close(size, want["size_m"]) and _close(rate, want["rate"])
              and _close(speed, want["speed"]) and _close(col.r, want["colour"][0]) and _close(col.b, want["colour"][2])
              and bool(want.get("light")) == (light is not None))
        unreal.log(f"WS_FX_CHECK {tag} {a['entry']:<10} {'ok ' if ok else 'BAD'} system={sysp} Size={size:.3f} "
                   f"(want {want['size_m']}) SpawnRate={rate:.1f} (want {want['rate']}) Speed={speed:.2f} "
                   f"Colour=({col.r:.2f}, {col.g:.2f}, {col.b:.2f}) light={'yes' if light else 'no'}")
        if not ok:
            problems.append(f"{tag} {a['entry']}: system {sysp}, user values or light not as the catalog says")
    return problems


def _place_check(catalog: dict) -> tuple:
    problems = []
    if eal.does_directory_exist(TEST_DIR):
        eal.delete_directory(TEST_DIR)
    world = unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    if world is None:
        raise RuntimeError("no blank map")
    anchors = _anchors(catalog)
    rep = effects.place(world, anchors, catalog)
    counts1 = (len(_fx_actors(world)), rep["placed"], rep["lights"])
    rep2 = effects.place(world, _anchors(catalog), catalog)
    counts2 = (len(_fx_actors(world)), rep2["placed"], rep2["lights"])
    unreal.log(f"WS_FX_CHECK place 1: placed {rep['placed']}, lights {rep['lights']}, removed {rep['removed']}, "
               f"missing {rep['missing']}, copy_failed {rep['copy_failed']}")
    for dst, c in sorted(rep["copies"].items()):
        tag = eal.get_metadata_tag(eal.load_asset(dst), fx_library.COPY_KEY)
        unreal.log(f"WS_FX_CHECK copy {dst}: system {c['system']}, material {c['material']} -> {c['material_path']}, "
                   f"{fx_library.COPY_KEY}={tag}")
        if c["system"] != "user" and (tag != str(fx_library.LIBRARY_VERSION) or not c["material_path"]
                                      or not c["material_path"].startswith(("/Game/", "/Niagara/"))):
            problems.append(f"copy {dst}: tag {tag!r}, material {c['material_path']}")
    unreal.log(f"WS_FX_CHECK place 2: placed {rep2['placed']}, lights {rep2['lights']}, removed {rep2['removed']}; "
               f"FX actors after 1 / 2: {counts1[0]} / {counts2[0]}")
    if rep["missing"] or rep["copy_failed"]:
        problems.append(f"missing {rep['missing']}, copy failed {rep['copy_failed']}")
    if counts1 != counts2 or rep2["removed"] != counts1[0]:
        problems.append(f"place is not idempotent: {counts1} then {counts2}, second removed {rep2['removed']}")
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, TEST_MAP):
        raise RuntimeError(f"could not save {TEST_MAP}")
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    world = unreal.EditorLoadingAndSavingUtils.load_map(TEST_MAP)
    if world is None:
        raise RuntimeError(f"could not load {TEST_MAP} back")
    problems += _read_back(world, catalog, anchors, "reloaded")
    return rep, problems


def _clean(rep: dict) -> None:
    """The test map, and only the project copies this run created (a copy that was there before stays)."""
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    # The world loaded a moment ago stays referenced until a garbage collection, and the asset delete refuses it then:
    # collect first; if the .umap is still on disk, remove the folder as files (nothing references a test map).
    unreal.SystemLibrary.collect_garbage()
    if eal.does_asset_exist(TEST_MAP):
        eal.delete_asset(TEST_MAP)
    if eal.does_directory_exist(TEST_DIR):
        eal.delete_directory(TEST_DIR)
    folder = os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir()),
                          TEST_DIR.split("/")[-1])
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
    if os.path.isdir(folder):
        unreal.log_warning(f"WS_FX_CHECK could not delete {folder}: remove it by hand")
    made = [d for d, c in rep.get("copies", {}).items() if c["system"] == "copy"]
    for d, c in rep.get("copies", {}).items():
        if c["material"] == "copy" and c["material_path"]:
            made.append(c["material_path"].split(".")[0])
    for d in sorted(set(made)):
        eal.delete_asset(d)
    unreal.log(f"WS_FX_CHECK cleaned {TEST_DIR} and {len(set(made))} project copies made by this run")


def _finish(rows: list, rep: dict, problems: list, compiled: str) -> None:
    bad = [r for r in rows if not r["ok"]]
    problems = [f"{r['type']}: {'; '.join(r['why'])}" for r in bad] + problems
    if problems:
        unreal.log_error(f"WS_FX_LIBRARY FAIL {len(rows) - len(bad)}/{len(rows)} systems ok: {' | '.join(problems)}")
    else:
        unreal.log(f"WS_FX_LIBRARY PASS {len(rows)} systems: all CPU, user parameters, spawn ceilings under the Quest "
                   f"caps, materials and Size/Speed inputs as built; {rep['placed']} placed through effects.place as "
                   f"project copies ({rep['lights']} lights), idempotent, user values survive save + reload; {compiled}")


rep = {}
try:
    rows = fx_library.check()
    for r in rows:
        unreal.log(f"WS_FX_CHECK system {r['type']:<10} {'ok ' if r['ok'] else 'BAD'} template={r['template']} "
                   f"cpu_only={r['cpu_only']} ceiling={r['ceiling']}/{r['max_particles']} material={r.get('material')} "
                   f"{r.get('driven')} {'; '.join(r['why'])}")
    # the menu's guard against a destructive rebuild, exercised: both calls must work here (and find nothing)
    unreal.log(f"WS_FX_CHECK rebuild guard: dirty maps {len(unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages())},"
               f" library referencers {fx_library.library_referencers()}")
    rep, problems = _place_check(effects.load_catalog())
    if "-run=pythonscript" in unreal.SystemLibrary.get_command_line().lower():
        _clean(rep)
        _finish(rows, rep, problems, "compile state not read (commandlet: no tick; run as an editor for it)")
    else:
        systems = [r["path"] for r in rows if r["loads"]] + sorted(rep["copies"])
        pending = {p: unreal.ToolsetRegistry.execute_tool(fx_library.TOOLSET, "GetSystemCompileState",
                                                          json.dumps({"system": {"refPath": fx_library._object_path(p)}}))
                   for p in systems}
        state = {"ticks": 0}

        def _tick(_dt):
            state["ticks"] += 1
            if not all(p.is_complete for p in pending.values()) and state["ticks"] < MAX_TICKS:
                return
            unreal.unregister_slate_post_tick_callback(state["handle"])
            try:
                errs = []
                for path, p in pending.items():
                    if not p.is_complete:
                        errs.append(f"{path}: compile state did not settle in {MAX_TICKS} ticks")
                        continue
                    v = json.loads(json.loads(p.get_value_as_json_string()) or "{}").get("returnValue") or {}
                    unreal.log(f"WS_FX_CHECK compile {path}: {v.get('aggregateStatus')} errors={v.get('bHasErrors')} "
                               f"warnings={v.get('bHasWarnings')} stale={v.get('bIsStale')}")
                    if v.get("bHasErrors") or v.get("bHasWarnings") or v.get("bIsStale") or \
                            v.get("aggregateStatus") != "UpToDate":
                        errs.append(f"{path}: compile {v.get('aggregateStatus')} "
                                    f"{[s.get('errorSummary') for s in v.get('scripts', []) if s.get('errorSummary')]}")
                _clean(rep)
                _finish(rows, rep, problems + errs, f"{len(pending)} systems (library + project copies) compiled "
                                                    "UpToDate, no error or warning")
            except Exception as e:  # noqa: BLE001
                unreal.log_error(f"WS_FX_LIBRARY FAIL {e!r} {traceback.format_exc()!r}")
            unreal.SystemLibrary.quit_editor()

        state["handle"] = unreal.register_slate_post_tick_callback(_tick)
        unreal.EditorPythonScripting.set_keep_python_script_alive(True)     # -ExecutePythonScript would quit at once
except Exception as e:  # noqa: BLE001 - one FAIL line with the traceback
    unreal.log_error(f"WS_FX_LIBRARY FAIL {e!r} {traceback.format_exc()!r}")
    try:
        _clean(rep)
    except Exception:  # noqa: BLE001
        pass
    if "-run=pythonscript" not in unreal.SystemLibrary.get_command_line().lower():
        unreal.SystemLibrary.quit_editor()
