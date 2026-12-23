"""Will this Datasmith export fit in the PC's memory? Asked BEFORE the import: Unreal closes without a word of help when
memory runs out, and the import is lost. Plain Python (no unreal), from the facts of check.check.

Measured on AN-5090-1, 2026-12-23 (G4 gallery, UE 5.9, WebXR template, peak private memory of the editor):
    export               meshes' triangles (estimated)   peak
    no scene             0                               4.9 GB
    32 trees             18.2 M                          21.0 GB   (everything already in the derived data cache)
    24 other trees       20.1 M                          23.1 GB   (cached), 24.8 GB (nothing cached)
    177 trees            126.4 M                         crash, 115 GB in use on the PC out of a 134 GB limit
So about 1 GB for each million triangles, on top of an editor that is already open. What counts is the triangles of the
MESHES, not of the placed copies: Twinmotion writes every tree of a species as its own mesh, but instanced vegetation once.
The Lumen mesh cards (the last allocation in that crash) make no difference: 24.8 GB with r.MeshCardRepresentation 0 too.
Textures are not counted. The triangles come from file sizes (about +-40%), so the answer is "may", never "will".
"""

from __future__ import annotations

import ctypes
import sys

GB_PER_MTRI = 1.0
MARGIN = 0.85          # warn from 85% of the free memory: the estimate is rough and Windows needs some
MIN_NEED_GB = 4.0      # under this no hiding helps: the PC is simply busy
SHOW_GROUPS = 3


def need_gb(facts: dict) -> float:
    return facts.get("mesh_triangles_est", 0) / 1e6 * GB_PER_MTRI


def free_gb() -> float | None:
    """What a program can still get: the smaller of the free RAM and what Windows can still promise (RAM + page file).
    None when it can't be read (not Windows)."""
    if sys.platform != "win32":
        return None

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total_phys", "avail_phys", "total_commit", "avail_commit",
                                              "total_virtual", "avail_virtual", "avail_extended")]
    s = Status()
    s.length = ctypes.sizeof(s)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        return None
    return min(s.avail_phys, s.avail_commit) / 2 ** 30


def warning(facts: dict, free: float | None = None) -> str | None:
    """The text to show before an import that may run out of memory; None when it should fit (or can't be told)."""
    free = free_gb() if free is None else free
    need = need_gb(facts)
    if free is None or need < MIN_NEED_GB or need <= free * MARGIN:
        return None
    groups = [g for g in facts.get("mesh_groups", []) if g["tris_est"] / 1e6 * GB_PER_MTRI >= 0.1 * need][:SHOW_GROUPS]
    text = (f"This scene may be too heavy for this PC. The import needs about {need:.0f} GB of memory (a rough estimate); "
            f"{free:.0f} GB is free now. When memory runs out, Unreal closes and the import is lost.\n\n")
    if groups:
        text += "The heaviest in the scene:\n" + "".join(
            f"- {g['label']}: {g['meshes']} object{'s' if g['meshes'] != 1 else ''}, "
            f"about {g['tris_est'] / 1e6 * GB_PER_MTRI:.0f} GB\n" for g in groups) + "\n"
    return text + ("To make it lighter: in Twinmotion, hide what you can do without (hidden objects are not exported), save, "
                   "export and import again. Closing other programs frees memory too.")
