"""Credits from the Sketchfab MetaData (webship/credits.py) on a synthetic .udatasmith, no Unreal. Run with the engine Python:

    python Tests/test_credits.py

The MetaData shape is what Serre_GRP01's survey measured (Docs/TWINMOTION_FIDELITY.md): `name_`, `author_`,
`license-slug_`, a `license-timestamp_tm-meta-<hex>`, and `Tag0` on the props that carry no provenance. The real
export is never read here; authors below are made up.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import credits  # noqa: E402


def kv(k, v):
    return f'<KeyValueProperty name="{k}" type="String" val="{v}"/>'


def block(ref, name=None, author=None, slug=None, extra=""):
    rows = [kv("name_", name) if name else "", kv("author_", author) if author else "",
            kv("license-slug_", slug) if slug else "", kv("license-timestamp_tm-meta-9bd3ed8c", "2020-01-01"), extra]
    return f'<MetaData name="MD_{ref}" reference="Actor.{ref}">{"".join(rows)}</MetaData>'


XML = f"""<?xml version="1.0" encoding="utf-8"?>
<DatasmithUnrealScene>
  <Actor name="A"/>
  {block("T1", "Armchair", "Ada Lovelace", "cc_by")}
  {block("T2", "Armchair", "ada lovelace", "cc_by")}
  {block("T3", "Floor lamp", "Grace Hopper", "cc_by")}
  {block("T4", "Palm &amp; pot", "Alan Turing", "cc_by_sa", kv("viewer-url_", "https://example.com/m/1"))}
  <MetaData name="MD_T5" reference="Actor.T5">{kv("Tag0", "SM_Chair")}</MetaData>
</DatasmithUnrealScene>
"""


def write_xml(d, text=XML):
    p = os.path.join(d, "s.udatasmith")
    open(p, "w", encoding="utf-8").write(text)
    return p


def test_three_props_three_entries():
    """The gate: a .udatasmith with 3 Sketchfab props yields 3 entries."""
    xml = ("<DatasmithUnrealScene>" + block("a", "One", "A", "cc_by") + block("b", "Two", "B", "cc_by")
           + block("c", "Three", "C", "cc_by") + "</DatasmithUnrealScene>")
    with tempfile.TemporaryDirectory() as d:
        items = credits.from_udatasmith(write_xml(d, xml))
    assert [c["name"] for c in items] == ["One", "Three", "Two"] and all(c["count"] == 1 for c in items)


def test_dedupe_licences_urls_and_tag_only_blocks():
    with tempfile.TemporaryDirectory() as d:
        items = credits.from_udatasmith(write_xml(d))
    assert [c["name"] for c in items] == ["Armchair", "Floor lamp", "Palm & pot"]          # sorted; the Tag0 block is no credit
    arm = items[0]
    assert arm["count"] == 2 and arm["author"] == "Ada Lovelace" and arm["licence"] == "CC BY" and "url" not in arm
    assert items[2]["licence"] == "CC BY-SA" and items[2]["url"] == "https://example.com/m/1"   # other licences are listed too


def test_suffixed_keys_and_unknown_slug():
    xml = ('<DatasmithUnrealScene><MetaData name="m" reference="Actor.x">'
           + kv("name_tm-meta-9bd3ed8c-75afb0f2", "Vase") + kv("author_tm-meta-9bd3ed8c-75afb0f2", "Someone")
           + kv("license-slug_tm-meta-9bd3ed8c-75afb0f2", "weird") + "</MetaData></DatasmithUnrealScene>")
    with tempfile.TemporaryDirectory() as d:
        (c,) = credits.from_udatasmith(write_xml(d, xml))
    assert (c["name"], c["author"], c["licence"]) == ("Vase", "Someone", "weird")            # shown as it is, never invented


def test_write_and_no_stale_file():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "WebShip", "credits.json")
        assert credits.write(write_xml(d), out) == 3
        data = json.load(open(out, encoding="utf-8"))
        assert [c["name"] for c in data["credits"]] == ["Armchair", "Floor lamp", "Palm & pot"]
        assert credits.write(write_xml(d, "<DatasmithUnrealScene/>"), out) == 0 and not os.path.exists(out)   # no credits: no file


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
