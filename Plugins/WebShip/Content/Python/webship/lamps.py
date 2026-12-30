"""Twinmotion's lamps at WebShip's light level (lighting.setup calls apply()).

Twinmotion exports lamps in real lumens, beside a sun of 100,000 lux. WebShip's sun is 3.14 lux (sun.py), so a lamp left
at its exported value is far too strong: the G4 gallery's 750 lm spots burned 10 % of the start view to white, and were
turned down by hand to 25 and 17 lm in its two finished projects. The full sun ratio (1 / 31,847) would make every lamp
invisible, as it is beside a real sun; LAMP_SCALE is the hand-set 25 / 750.

intake.json "lighting" "lamp_scale" overrides it (1 = the exported values). A lamp somebody set by hand is never changed:
only one still at the value of the Datasmith export, or at the value this module gave it (kept in an actor tag, so that a
second run doesn't scale twice and another lamp_scale starts from the exported value).
Blender's lamps are not concerned: usd_intake matches them to the sun itself.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET

LAMP_SCALE = 1.0 / 30.0
TAG = "WebShipLamp="              # WebShipLamp=<exported>|<set>
LAMP_KINDS = {"PointLight", "SpotLight", "AreaLight"}


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-3 * max(abs(a), abs(b), 1e-6)


def scale_of(value) -> float:
    """intake "lamp_scale" as a number; absent = LAMP_SCALE. Raises on anything that is not a number >= 0."""
    if value is None:
        return LAMP_SCALE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < float("inf"):
        raise ValueError(f"intake.json lighting.lamp_scale must be a number, 0 or more, not {value!r}")
    return float(value)


def exported(source) -> set | None:
    """The lamp intensities a .udatasmith holds; None when there is no such file to read (another source, moved, broken)."""
    if not source or not str(source).lower().endswith(".udatasmith") or not os.path.isfile(source):
        return None
    out = set()
    try:
        for _, e in ET.iterparse(source):
            if e.tag == "Light" and e.get("type") in LAMP_KINDS and e.find("Intensity") is not None:
                out.add(float(e.find("Intensity").get("value")))
    except (ET.ParseError, TypeError, ValueError, OSError):
        return None
    return out


def read_tag(tags) -> tuple[float, float] | None:
    for t in tags:
        if str(t).startswith(TAG):
            try:
                a, b = str(t)[len(TAG):].split("|")
                return float(a), float(b)
            except ValueError:
                return None
    return None


def plan(current: float, tag, from_export: set | None, scale: float) -> tuple[str, float, float]:
    """(what, exported value, new value) for one lamp; what is "set", "same", "hand" or "unknown" (no export to compare)."""
    if tag:
        original, given = tag
        if not _same(current, given):
            return "hand", original, current
    elif from_export is None:
        return "unknown", current, current
    elif any(_same(current, v) for v in from_export):
        original = current
    else:
        return "hand", current, current
    new = original * scale
    return ("same" if _same(new, current) else "set"), original, new


def apply(world, cfg: dict, source, report: list) -> None:
    import unreal
    from webship import effects
    scale = scale_of(cfg.get("lamp_scale"))
    lamps = [a for cls in (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
             for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls)
             if not effects.is_fx(a) and not a.get_actor_label().startswith("WS_")]
    lamps = list({a.get_path_name(): a for a in lamps}.values())
    if not lamps:
        return
    if source and str(source).lower().endswith((".usd", ".usda", ".usdc", ".usdz")):
        return
    values = exported(source)
    done: dict = {"set": [], "same": [], "hand": [], "unknown": []}
    for a in lamps:
        comp = a.get_component_by_class(unreal.LightComponent)
        now = float(comp.get_editor_property("intensity"))
        what, original, new = plan(now, read_tag(a.tags), values, scale)
        done[what].append((now, new))
        if what != "set":
            continue
        a.modify()
        comp.modify()
        comp.set_editor_property("intensity", new)
        got = float(comp.get_editor_property("intensity"))
        if not _same(got, new):
            raise RuntimeError(f"lamp {a.get_actor_label()}: intensity is {got:g} after setting {new:g}")
        a.set_editor_property("tags", [t for t in a.tags if not str(t).startswith(TAG)]
                              + [unreal.Name(f"{TAG}{original:.6g}|{new:.6g}")])

    def span(rows, i):
        lo, hi = min(r[i] for r in rows), max(r[i] for r in rows)
        return f"{lo:.4g}" if _same(lo, hi) else f"{lo:.4g} to {hi:.4g}"
    if done["set"]:
        report.append(f"{len(done['set'])} Twinmotion lamps matched to WebShip's sun: intensity {span(done['set'], 0)} -> "
                      f"{span(done['set'], 1)} (exported value x {scale:.4g}, lighting.lamp_scale)")
    if done["same"]:
        report.append(f"{len(done['same'])} Twinmotion lamps already at exported value x {scale:.4g} (kept)")
    if done["hand"]:
        report.append(f"{len(done['hand'])} lamps set by hand (kept): intensity {span(done['hand'], 0)}")
    if done["unknown"]:
        report.append(f"WARNING: {len(done['unknown'])} lamps kept at intensity {span(done['unknown'], 0)}: the Datasmith export "
                      f"isn't on disk ({source}), so WebShip can't tell whether they were set by hand. Too bright? Lower them "
                      "in Unreal")
