"""Credits from the Sketchfab provenance Twinmotion keeps on the props it downloaded (plain Python, no Unreal).

Twinmotion's Sketchfab library stamps each downloaded prop with Datasmith MetaData: a <MetaData reference="Actor.x">
block of <KeyValueProperty name="..." val="..."/> with `name_`, `author_`, `license-slug_` (`cc_by`...) and a
`license-timestamp_tm-meta-<hex>`; Serre_GRP01 has 116 such blocks (Docs/TWINMOTION_FIDELITY.md). Most Sketchfab models
are CC-BY, which makes attribution a condition of the licence: a published scene that hides the author is in breach. So
this reads the .udatasmith (XML, no editor) into a list the viewer shows in its menu.

credits.json = {"credits": [{"name", "author", "licence", "slug", "url"?, "count"}]}. One entry per (author, name)
pair, ignoring case (the same chair placed 20 times is one credit, with count 20). EVERY block that names an author, a
model or a licence is kept, whatever the licence: dropping the non-CC-BY ones would hide a different obligation
(CC BY-SA, CC BY-NC) rather than remove it. Keys may carry Twinmotion's `_tm-meta-<hex>` suffix: the same name is
matched with or without it, so a renamed export does not silently lose its credits.

    python webship/credits.py <file.udatasmith> <credits.json>      # standalone: Serre is already imported
"""

from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

FILE_NAME = "credits.json"

# metadata key -> field. The base name is what Twinmotion writes ("name_"); the optional tail is its per-project hash.
_KEY = re.compile(r"^(?P<base>[a-z][a-z0-9-]*?)_(?:tm-meta-[0-9a-f-]+)?$", re.I)
_FIELDS = {"name": "name", "author": "author", "license-slug": "slug", "license": "slug", "license-label": "label",
           "url": "url", "viewer-url": "url", "viewer-uri": "url", "model-url": "url", "source-url": "url"}

# Sketchfab's licence slugs -> the name a visitor knows. Unknown slugs are shown as they are (never invented).
LICENCES = {
    "cc_by": "CC BY", "by": "CC BY", "cc_by_sa": "CC BY-SA", "by-sa": "CC BY-SA", "cc_by_nd": "CC BY-ND",
    "by-nd": "CC BY-ND", "cc_by_nc": "CC BY-NC", "by-nc": "CC BY-NC", "cc_by_nc_sa": "CC BY-NC-SA",
    "by-nc-sa": "CC BY-NC-SA", "cc_by_nc_nd": "CC BY-NC-ND", "by-nc-nd": "CC BY-NC-ND", "cc0": "CC0",
    "st": "Sketchfab Standard", "ed": "Sketchfab Editorial",
}


def licence_label(slug: str) -> str:
    return LICENCES.get((slug or "").strip().lower(), (slug or "").strip())


def _block(md) -> dict:
    """One MetaData element -> {"name", "author", "slug", "label", "url"} (only the keys it has, stripped)."""
    out: dict = {}
    for kv in md.findall("KeyValueProperty"):
        m = _KEY.match(kv.get("name") or "")
        field = _FIELDS.get(m.group("base").lower()) if m else None
        val = (kv.get("val") or "").strip()
        if field and val and field not in out:
            out[field] = val
    return out


def build(root) -> list:
    """The credits of a parsed .udatasmith root: one dict per (author, name), sorted by name then author."""
    found: dict = {}
    for md in root.iter("MetaData"):
        b = _block(md)
        if not (b.get("name") or b.get("author") or b.get("slug")):
            continue                                   # a Tag0-only block: no provenance
        key = ((b.get("author") or "").lower(), (b.get("name") or "").lower())
        e = found.get(key)
        if e is None:
            e = found[key] = {"name": b.get("name") or "Untitled", "author": b.get("author") or "Unknown author",
                              "licence": b.get("label") or licence_label(b.get("slug", "")), "slug": b.get("slug", ""),
                              "count": 0}
        if b.get("url") and "url" not in e:
            e["url"] = b["url"]
        e["count"] += 1
    return sorted(found.values(), key=lambda c: (c["name"].lower(), c["author"].lower()))


def from_udatasmith(path: str | Path) -> list:
    return build(ET.parse(str(path)).getroot())


def _kept(out_path: str) -> list:
    """Entries another part of WebShip put in credits.json ("source": the Poly Haven sky, polyhaven.write_credit): a
    rewrite from the .udatasmith keeps them."""
    try:
        with open(out_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    lst = data.get("credits") if isinstance(data, dict) else None
    return [c for c in lst or [] if isinstance(c, dict) and c.get("source")]


def write(udatasmith: str | Path, out_path: str | Path) -> int:
    """Write credits.json next to the project's other WebShip files; returns the entry count. No credits = no file (and
    no stale one): the viewer shows the Credits page only when the file exists. Entries with a "source" (the Poly Haven
    sky) are kept."""
    out_path = str(out_path)
    items = from_udatasmith(udatasmith) + _kept(out_path)
    if not items:
        if os.path.isfile(out_path):
            os.remove(out_path)
        return 0
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"credits": items}, f, indent=1, ensure_ascii=False)
    return len(items)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(f"{write(sys.argv[1], sys.argv[2])} credits -> {sys.argv[2]}")
