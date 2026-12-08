"""Headless: carry hand-placed lighting actors from a map to another version of it as T3D text (the editor's own
copy/paste format: every property kept). Used when a map is restored from a backup (SUITE_1, 2026-11-13:
un-merging) so the user's lighting isn't lost. Selection doesn't work in a commandlet (EDIT COPY copies nothing),
so the whole level is exported to T3D and only the carried actors' blocks are kept.

  WEBSHIP_CARRY=export WEBSHIP_CARRY_FILE=<file.t3d>: intake "map" -> <file.t3d> (carried actors only) + <file>.json
                (World Settings lightmass settings, actor list)
  WEBSHIP_CARRY=import WEBSHIP_CARRY_FILE=<file.t3d>: deletes the map's own actors of the carried classes, imports
                <file.t3d> into it (LevelFactory), restores the lightmass settings, saves.
  WEBSHIP_CARRY_MAP=<map> overrides intake "map". Log lines tagged WEBSHIP_CARRY.
"""
import json
import os
import re
import traceback
from pathlib import Path

import unreal

from webship import intake

CARRY_CLASSES = ("Light", "SkyLight", "PostProcessVolume", "LightmassImportanceVolume", "ReflectionCapture",
                 "LightmassPortal", "SkyAtmosphere", "VolumetricCloud", "ExponentialHeightFog")


def carried(world):
    out = []
    for name in CARRY_CLASSES:
        cls = getattr(unreal, name, None)
        if cls is not None:
            out += [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls) if a not in out]
    out += [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)
            if a.get_actor_label() == "WS_HDRISky" and a not in out]
    return out


def actor_blocks(t3d: str) -> dict:
    """{actor name: its 'Begin Actor ... End Actor' text} of a level T3D (top-level actors only)."""
    blocks, lines, cur, depth = {}, t3d.splitlines(), None, 0
    for line in lines:
        s = line.strip()
        if cur is None:
            m = re.match(r"Begin Actor .*\bName=([^\s]+)", s)
            if m:
                cur, depth, buf = m.group(1).strip('"'), 1, [line]
            continue
        buf.append(line)
        if s.startswith("Begin Actor"):
            depth += 1
        elif s.startswith("End Actor"):
            depth -= 1
            if depth == 0:
                blocks[cur] = "\n".join(buf)
                cur = None
    return blocks


try:
    mode, path = os.environ["WEBSHIP_CARRY"], Path(os.environ["WEBSHIP_CARRY_FILE"])
    map_path = os.environ.get("WEBSHIP_CARRY_MAP") or intake.load_intake()["map"]
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    ws = world.get_world_settings()
    if mode == "export":
        full = path.with_suffix(".full.t3d")
        task = unreal.AssetExportTask()
        for k, v in (("object", world), ("filename", str(full)), ("selected", False), ("automated", True),
                     ("prompt", False), ("replace_identical", True), ("exporter", unreal.LevelExporterT3D())):
            task.set_editor_property(k, v)
        if not unreal.Exporter.run_asset_export_task(task):
            raise RuntimeError(f"T3D export failed: {task.get_editor_property('errors')}")
        raw = full.read_bytes()        # the T3D exporter writes UTF-16 LE with a BOM
        blocks = actor_blocks(raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig"))
        actors = carried(world)
        names = [a.get_name() for a in actors]
        missing = [n for n in names if n not in blocks]
        if missing:
            raise RuntimeError(f"not found in the T3D: {missing} (T3D has {len(blocks)} actors)")
        text = ("Begin Map\n   Begin Level\n" + "\n".join(blocks[n] for n in names) + "\n   End Level\nEnd Map\n")
        path.write_text(text, encoding="utf-8")
        path.with_suffix(".json").write_text(json.dumps({
            "lightmass_settings": ws.get_editor_property("lightmass_settings").export_text(),
            "actors": [f"{a.get_class().get_name()} {a.get_actor_label()}" for a in actors]}, indent=1), encoding="utf-8")
        unreal.log(f"WEBSHIP_CARRY exported {len(actors)}: {[a.get_actor_label() for a in actors]}")
    else:
        meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        old = carried(world)
        for a in old:
            eas.destroy_actor(a)
        before = set(a.get_name() for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))
        task = unreal.AssetImportTask()
        for k, v in (("filename", str(path)), ("destination_path", "/Game"), ("automated", True), ("save", False),
                     ("replace_existing", True), ("factory", unreal.LevelFactory())):
            task.set_editor_property(k, v)
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        new = [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor) if a.get_name() not in before]
        if len(new) != len(meta["actors"]):
            raise RuntimeError(f"imported {len(new)} actors, expected {len(meta['actors'])}: "
                               f"{[a.get_actor_label() for a in new]}")
        lm = ws.get_editor_property("lightmass_settings")
        lm.import_text(meta["lightmass_settings"])
        ws.set_editor_property("lightmass_settings", lm)
        if os.environ.get("WEBSHIP_CARRY_NOSAVE") != "1":
            unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)
        unreal.log(f"WEBSHIP_CARRY imported {len(new)} (removed {len(old)} of the map's own): "
                   f"{[(a.get_class().get_name(), a.get_actor_label()) for a in new]}")
    unreal.log("WEBSHIP_CARRY PASS")
except Exception:
    unreal.log_error("WEBSHIP_CARRY FAIL " + traceback.format_exc().replace("\n", " | "))
