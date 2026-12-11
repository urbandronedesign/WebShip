"""Bake audit: which meshes should stay out of the light bake (lit by the volumetric lightmap instead), and why.

A thin facade over bake_rules.py, which holds the rules (each with the problem it encodes and where it was met:
Serre_GRP01, December 2026), the thresholds (scene profile "bake" key, profiles.bake_settings) and the actions.
Kept for its callers: menu.py (Lighting > Bake audit / Apply bake audit advice) and Tools/editor/ws_bake_audit.py.

audit(world, deep=True) -> {"rows": [...], "summary": str, "report": path, "by_severity", "fails"}. Read-only.
select(rows) -> count: the actors of the rows with an action, selected in the level.
apply(world, rows) -> count: the advised change on each row (checked after), one undo step.
"""

from __future__ import annotations

import os

import unreal

from webship import bake_rules
from webship import intake as _intake

MAX_OVERLAP = 0.10        # legacy name, unused: overlap is measured by bake_rules at the real lightmap resolution and judged
                          # against the profile's "overlap_max" (bake_rules.OVERLAP_MAX_DEFAULT, 0.05, without a profile)
CATEGORY_LABEL = bake_rules.CATEGORY_LABEL


def report_path() -> str:
    return os.path.join(_intake._project_dir(), "WebShip", "reports", "bake_audit.md")


def audit(world=None, deep: bool = True) -> dict:
    ctx = bake_rules.collect(world, deep=deep)
    try:
        result = bake_rules.audit(ctx)
    finally:
        ctx.release()                         # the DynamicMesh copies (one per mesh) are not needed any more
    result["report"] = bake_rules.write_report(ctx.world_name, result, report_path())
    return result


def select(rows: list) -> int:
    actors = list({r["label"]: r["actor"] for r in rows if r["action"] and r["actor"] is not None}.values())
    unreal.get_editor_subsystem(unreal.EditorActorSubsystem).set_selected_level_actors(actors)
    return len(actors)


def apply(world, rows: list) -> int:
    return bake_rules.apply_safe(world, rows, "WebShip: apply bake audit")


def not_fixed_note(rows: list) -> str:
    """"" or "N meshes could not be fixed (fix in the source): names" for the rows apply() marked not_fixed (it changes
    the rows in place; the count it returns leaves them out). One mesh has several rows: counted once, by its mesh name (the label when a row has no mesh)."""
    def name(r):
        m = r.get("mesh")
        return m.get_name() if m is not None and hasattr(m, "get_name") else (r.get("label") or "?")
    names = sorted({name(r) for r in rows if r.get("not_fixed")})
    if not names:
        return ""
    return f"{len(names)} meshes could not be fixed (fix in the source): {', '.join(names)}"
