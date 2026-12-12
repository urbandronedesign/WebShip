"""The bilingual manual (Plugins/WebShip/Content/Docs/manual_<lang>.md) and its page in the panel's Guide tab.

No Unreal: guide_html is plain Python. Checks the two languages have the same chapters, render on one page with
distinct ids and a switch, the editor-language fallback, and the menu's guide entries.
Run: python Tests/test_guide_manual.py
"""

import re
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))

# style.py imports unreal; a mock stands in, without the C++ style module (the fallback Dark colours are used).
_u = mock.MagicMock(name="unreal")
del _u.WebShipEditorStyle
sys.modules["unreal"] = _u

FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def main():
    from webship import guide_html as g

    # --- the files ship inside the plugin's Content (BuildPlugin copies it; a Docs/ beside it is not copied)
    check("manual dir is Content/Docs", Path(g.MANUAL_DIR) == ROOT / "Plugins" / "WebShip" / "Content" / "Docs")
    manuals = g.read_manuals()
    check("both manuals present", set(manuals) == {"en", "fr"}, str(sorted(manuals)))

    def h2(md):
        return [l for l in md.splitlines() if l.startswith("## ")]

    if set(manuals) == {"en", "fr"}:
        en, fr = h2(manuals["en"]), h2(manuals["fr"])
        check("same number of chapters", len(en) == len(fr) and len(en) >= 5, f"en {len(en)}, fr {len(fr)}")
        check("one title each", all(sum(l.startswith("# ") for l in m.splitlines()) == 1 for m in manuals.values()))
        private = re.compile(r"[A-Z]:\\\\(Users|UE5Projects|zaki)|\b192\.168\.\d+\.\d+|@gmail\.com", re.I)
        leaks = [f"{lang}: {m.group(0)}" for lang, md in manuals.items() for m in private.finditer(md)]
        check("no private paths, IPs or emails", not leaks, "; ".join(leaks[:5]))

    # --- one page, both languages, a switch, distinct chapter ids
    fake = {"en": "# Guide\n\n## One\n## Two\n## Three\n", "fr": "# Guide\n\n## Un\n## Deux\n## Trois\n"}
    page = g.bilingual_html(fake, "fr")
    ids = re.findall(r"id='([^']+)'", page)
    check("chapter ids unique across languages", len(ids) == len(set(ids)), str(ids))
    check("French shown first", "class='lang on' id='lang-fr'" in page and "class='lang' id='lang-en'" in page)
    check("switch has both languages", "wsLang('en')" in page and "wsLang('fr')" in page and "Français" in page)
    check("French contents label", "Sommaire" in page and "Contents" in page)
    check("html lang follows the choice", "<html lang='fr'>" in page)
    check("unknown language -> English", "class='lang on' id='lang-en'" in g.bilingual_html(fake, "de"))
    one = g.bilingual_html({"en": fake["en"]}, "fr")
    check("one language: no switch, shown", "langbar'>" not in one and "class='lang on' id='lang-en'" in one)
    hexes = set(h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", page))
    check("switch CSS uses theme colours only", hexes <= {g._style.color_hex(n).upper() for n in g._CSS_COLORS},
          str(sorted(hexes)))
    check("single-language page unchanged", g.markdown_to_html(fake["en"]).count("id='s1'") == 1)

    # --- editor language
    check("editor without a language -> en", g.editor_language() == "en")
    for code, want in (("fr", "fr"), ("fr-FR", "fr"), ("en-US", "en"), ("", "en")):
        lib = types.SimpleNamespace(get_current_language=lambda c=code: c)
        with mock.patch.dict(sys.modules, {"unreal": types.SimpleNamespace(KismetInternationalizationLibrary=lib)}):
            check(f"editor language {code!r} -> {want}", g.editor_language() == want)

    # --- the menu's guide entries (menu.py imports unreal: read it as text)
    src = (PY / "webship" / "menu.py").read_text(encoding="utf-8")
    for fn in ("open_guide", "open_guide_fr", "open_guide_browser"):
        check(f"menu entry {fn}", re.search(rf'\("Help", "[^"]+", {fn}\)', src) is not None)
        check(f"icon for {fn}", f'"{fn}":' in src)
    check("guide opens the Guide tab, not tab 1", "_show_page(1)" not in src)

    print("PASS" if not FAILS else f"FAIL ({len(FAILS)})")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
