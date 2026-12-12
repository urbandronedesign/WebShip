"""USER_GUIDE.md -> one HTML page for the WebShip panel's Guide tab (the editor's web browser widget).

Handles the Markdown the guide uses: headings, paragraphs, ordered/unordered lists (nested by indentation), tables,
fenced code, **bold**, `code`, [links](...). No dependency (the engine Python has no markdown module).
Relative links (other .md files) become plain text: the panel can't follow them.
"""

from __future__ import annotations

import html
import os
import re

try:
    from webship import style as _style
except ImportError:      # run as a script (preview)
    import style as _style

# Colours come from the editor's active theme (style.color_hex; the engine's Dark defaults when the module is absent),
# so the guide matches the panel around it. Type: the editor's font (Roboto), Normal = 10 pt, and the Starship heading
# sizes of StarshipCoreStyle.cpp (HeadingSmall 21, HeadingExtraSmall 15, Large 14 -> 12 for h3).
_CSS_TEMPLATE = """
:root { color-scheme: dark; }
body { background:@Background; color:@Foreground; font:10pt/1.55 Roboto, "Segoe UI", sans-serif; margin:0; padding:18px 26px 40px; }
h1 { font-size:21pt; color:@ForegroundHover; margin:0 0 12px; }
h2 { font-size:15pt; color:@ForegroundHover; margin:26px 0 8px; padding-bottom:4px; border-bottom:1px solid @Header; }
h3 { font-size:12pt; color:@ForegroundHover; margin:18px 0 6px; }
p, li { max-width:900px; }
a { color:@AccentBlue; }
code { background:@Input; color:@Foreground; padding:1px 5px; border-radius:3px; font:9pt Consolas, monospace; }
pre { background:@Input; border:1px solid @Header; border-radius:4px; padding:10px 12px; overflow-x:auto; max-width:900px; }
pre code { background:none; color:@Foreground; padding:0; }
table { border-collapse:collapse; margin:8px 0 14px; max-width:960px; }
th, td { border:1px solid @Header; padding:5px 9px; text-align:left; vertical-align:top; }
th { background:@Header; color:@ForegroundHover; }
strong { color:@ForegroundHover; }
nav.toc { background:@Panel; border:1px solid @Header; border-radius:4px; padding:8px 14px; margin:0 0 18px; max-width:900px; }
nav.toc b { color:@ForegroundHover; }
nav.toc ul { margin:6px 0 0; padding-left:18px; columns:2; }
nav.toc li { margin:2px 0; }
"""
_CSS_COLORS = ("Background", "Panel", "Header", "Foreground", "ForegroundHover", "AccentBlue", "Input")


def css() -> str:
    """The page CSS with the theme's colours filled in (read when the page is built, so a theme change shows up)."""
    out = _CSS_TEMPLATE
    for name in sorted(_CSS_COLORS, key=len, reverse=True):      # ForegroundHover before Foreground
        out = out.replace("@" + name, _style.color_hex(name))
    return out


def _inline(text: str) -> str:
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append(f"<code>{html.escape(part[1:-1])}</code>")
            continue
        s = html.escape(part, quote=False)

        def link(m: re.Match) -> str:
            label, url = m.group(1), m.group(2)
            if url.startswith(("http://", "https://")):
                return f'<a href="{html.escape(url)}">{label}</a>'
            return label

        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        out.append(s)
    return "".join(out)


def _table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, body = cells[0], [r for r in cells[1:] if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
    out = ["<table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>"]
    out += ["<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body]
    return "".join(out) + "</table>"


def markdown_to_html(md: str, title: str = "WebShip guide", contents: str = "Contents", anchor: str = "s",
                     body_only: bool = False) -> str:
    """The page for one Markdown text. `contents` labels the contents list, `anchor` prefixes the chapter ids (two
    languages on one page need distinct ids), `body_only` returns the body HTML without <html>/<head>."""
    lines = md.splitlines()
    out: list[str] = []
    para: list[str] = []
    lists: list[tuple[int, str]] = []          # open lists: (indent, "ul" | "ol")
    toc: list[tuple[str, str]] = []            # (anchor, title) of each ## section
    i = 0

    def flush_para():
        if para:
            out.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()

    def close_lists(to_indent: int = -1):
        while lists and lists[-1][0] > to_indent:
            out.append(f"</li></{lists.pop()[1]}>")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))

        if stripped.startswith("```"):
            flush_para()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i][indent:] if lines[i][:indent].strip() == "" else lines[i])
                i += 1
            if not lists:
                close_lists()
            out.append(f"<pre><code>{html.escape(chr(10).join(code))}</code></pre>")
            i += 1
            continue

        if stripped.startswith("|"):
            flush_para()
            close_lists()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(_table(rows))
            continue

        m = re.match(r"(#{1,4})\s+(.*)", stripped)
        if m and indent == 0:
            flush_para()
            close_lists()
            level = len(m.group(1))
            if level == 2:                     # anchors for the contents list (UX audit F14)
                toc.append((f"{anchor}{len(toc) + 1}", m.group(2)))
                out.append(f"<h2 id='{toc[-1][0]}'>{_inline(m.group(2))}</h2>")
            else:
                out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue

        m = re.match(r"(\d+\.|[-*])\s+(.*)", stripped)
        if m:
            flush_para()
            kind = "ol" if m.group(1)[0].isdigit() else "ul"
            if lists and indent > lists[-1][0]:
                out.append(f"<{kind}>")
                lists.append((indent, kind))
            else:
                close_lists(indent)
                if lists and lists[-1][0] == indent:
                    out.append("</li>")
                else:
                    out.append(f"<{kind}>")
                    lists.append((indent, kind))
            out.append(f"<li>{_inline(m.group(2))}")
            i += 1
            continue

        if not stripped:
            flush_para()
            # a blank line inside a list keeps it open if the next line continues it (indented or another item)
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            nxt_indent = len(nxt) - len(nxt.lstrip(" "))
            if lists and not (nxt_indent > 0 or re.match(r"\s*(\d+\.|[-*])\s", nxt)):
                close_lists()
            i += 1
            continue

        if lists and indent > 0:
            out.append(" " + _inline(stripped))   # continuation of the current list item
        else:
            close_lists()
            para.append(stripped)
        i += 1

    flush_para()
    close_lists()
    # *italics* last, on the whole page (they may span wrapped lines); never inside <code>, never across tags.
    body = "".join(chunk if chunk.startswith("<code>") else
                   re.sub(r"(?<![\w*])\*([^*\s<][^*<]*?)\*(?![\w*])", r"<em>\1</em>", chunk)
                   for chunk in re.split(r"(<code>.*?</code>)", "".join(out), flags=re.S))
    if len(toc) > 2:                           # contents after the title: jump to a chapter
        links = "".join(f"<li><a href='#{a}'>{_inline(t)}</a></li>" for a, t in toc)
        nav = f"<nav class='toc'><b>{html.escape(contents)}</b><ul>{links}</ul></nav>"
        body = body.replace("</h1>", "</h1>" + nav, 1) if "</h1>" in body else nav + body
    if body_only:
        return body
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<style>{css()}</style></head><body>{body}</body></html>")


# ------------------------------------------------------------------------------------ the bilingual manual

# The manual ships inside the plugin (Content/ is copied by BuildPlugin, a Docs/ folder beside it is not), one file
# per language. English is the reference: a language whose file is missing falls back to it.
LANGS = {"en": ("English", "Contents", "WebShip guide"), "fr": ("Français", "Sommaire", "Guide WebShip")}
MANUAL_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Docs"))

_SWITCH_CSS = """
.langbar { position:sticky; top:0; background:@Background; padding:6px 0 8px; margin:-18px 0 10px; z-index:2;
           border-bottom:1px solid @Header; }
.langbar a { display:inline-block; padding:3px 12px; margin-right:6px; border:1px solid @Header; border-radius:3px;
             color:@Foreground; text-decoration:none; cursor:pointer; }
.langbar a.on { background:@Header; color:@ForegroundHover; }
.lang { display:none; } .lang.on { display:block; }
"""
_SWITCH_JS = """
function wsLang(l){document.querySelectorAll('.lang').forEach(function(d){d.classList.toggle('on',d.id=='lang-'+l)});
document.querySelectorAll('.langbar a').forEach(function(a){a.classList.toggle('on',a.dataset.l==l)});
window.scrollTo(0,0);return false}
"""


def manual_path(lang: str) -> str:
    return os.path.join(MANUAL_DIR, f"manual_{lang}.md")


def read_manuals() -> dict[str, str]:
    """{lang: markdown} for every language whose manual file exists."""
    out = {}
    for lang in LANGS:
        try:
            with open(manual_path(lang), encoding="utf-8") as f:
                out[lang] = f.read()
        except OSError:
            pass
    return out


def editor_language() -> str:
    """'fr' when the editor runs in French, else 'en' (also outside the editor)."""
    try:
        import unreal
        code = str(unreal.KismetInternationalizationLibrary.get_current_language() or "")
    except Exception:  # noqa: BLE001 - no editor, or an engine without the call
        return "en"
    return "fr" if code.lower().startswith("fr") else "en"


def bilingual_html(manuals: dict[str, str], lang: str = "en") -> str:
    """One page holding every language, a switch at the top (English | Français) and `lang` shown first. The switch is
    a few lines of script (the editor's web browser runs it). Python picks the first language: the editor's, or the
    one the menu entry asks for."""
    langs = [l for l in LANGS if l in manuals] or ["en"]
    lang = lang if lang in langs else langs[0]
    bar = "".join(f"<a data-l='{l}' class='{'on' if l == lang else ''}' href='#' onclick=\"return wsLang('{l}')\">"
                  f"{html.escape(LANGS[l][0])}</a>" for l in langs)
    parts = "".join(f"<div class='lang{' on' if l == lang else ''}' id='lang-{l}' lang='{l}'>"
                    + markdown_to_html(manuals.get(l, ""), contents=LANGS[l][1], anchor=f"{l}-s", body_only=True)
                    + "</div>" for l in langs)
    switch_css = _SWITCH_CSS
    for name in sorted(_CSS_COLORS, key=len, reverse=True):
        switch_css = switch_css.replace("@" + name, _style.color_hex(name))
    bar_html = f"<div class='langbar'>{bar}</div>" if len(langs) > 1 else ""
    return (f"<!doctype html><html lang='{lang}'><head><meta charset='utf-8'><title>{html.escape(LANGS[lang][2])}</title>"
            f"<style>{css()}{switch_css}</style><script>{_SWITCH_JS}</script></head><body>{bar_html}{parts}</body></html>")


if __name__ == "__main__":   # preview: python guide_html.py USER_GUIDE.md out.html
    import sys
    with open(sys.argv[1], encoding="utf-8") as f:
        page = markdown_to_html(f.read())
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write(page)
