"""Scene profiles (AutoPrep, M7): budgets, lighting mode, zone sizes and the planner's levers per kind of scene.
Data in Plugins/WebShip/Templates/Profiles/<name>.json; tune a profile there, not in Python. Plain Python."""

from __future__ import annotations

import json
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parents[3] / "Templates" / "Profiles"


def names() -> list[str]:
    return sorted(p.stem for p in PROFILES_DIR.glob("*.json"))


def load(name: str) -> dict:
    path = PROFILES_DIR / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"unknown scene profile '{name}' (have: {', '.join(names())})")
    return json.loads(path.read_text(encoding="utf-8"))


def settings_for(profile: dict, overrides: dict | None = None) -> dict:
    """Prep settings: prep.DEFAULTS-compatible keys from the profile, then the project's overrides."""
    out = dict(profile.get("prep") or {})
    out["mid_radius_m"] = profile["zones"]["mid_radius_m"]
    out["play_margin_m"] = profile["zones"]["play_margin_m"]
    out.update(overrides or {})
    return out
