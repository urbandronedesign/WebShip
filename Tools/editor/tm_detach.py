"""Detach converted Twinmotion materials from /Game/Twinmotion (copy the generic textures they use, repoint them).
Part of the Materials step since 2026-11-12; run on its own for projects converted before. Headless or in-editor.
"""
import importlib

import unreal

import webship.materials as materials

importlib.reload(materials)
try:
    for line in materials.detach_twinmotion():
        unreal.log("WEBSHIP_DETACH " + line)
    unreal.log("WEBSHIP_DETACH PASS")
except Exception as e:
    unreal.log_error(f"WEBSHIP_DETACH FAIL {e!r}")
