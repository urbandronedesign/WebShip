"""UX audit phase A: every user-facing string of WebShip in one table (Docs/ux/inventory.md).

Run with any Python 3.10+ (the engine one is fine):
  python Tools/ux/inventory.py [--out Docs/ux/inventory.md]

Surfaces (PLAN_UX_AUDIT.md section 2):
  S1 menu (labels, sections, tooltips = docstrings)  S2 panel (widget texts, set_text/set_button)
  S3 dialogs (_say/_ask/show_message)  S4 console (Write-Host/throw/Write-Warning in Tools/**/*.ps1, print in
  Tools/*.py)  S8/S9 three.js viewer (help, HUD, flash, labels)  S10 WebShipXR C++ (TEXT/FText)
Read-only. The string is the source text (f-strings keep their {placeholders}).
"""
from __future__ import annotations

import argparse
import ast
import collections
import os
import re

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
PY_DIR = os.path.join(ROOT, "Plugins", "WebShip", "Content", "Python", "webship")
rows: list[dict] = []


def rel(p: str) -> str:
    return os.path.relpath(p, ROOT).replace("\\", "/")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def add(surface: str, kind: str, path: str, line: int, text: str, extra: str = "") -> None:
    text = norm(text)
    if text and len(text) > 1:
        rows.append({"surface": surface, "kind": kind, "where": f"{rel(path)}:{line}", "text": text, "extra": extra})


# ---------------------------------------------------------------------------------------------- Python (editor)

def _strings(node: ast.AST, src: str) -> str:
    """Readable text of a call argument: string literals joined, f-strings as source, other expressions as {...}."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out = ""
        for v in node.values:
            if isinstance(v, ast.Constant):
                out += str(v.value)
            else:
                out += "{" + (ast.get_source_segment(src, v.value) or "...") + "}"
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _strings(node.left, src) + _strings(node.right, src)
    if isinstance(node, ast.Tuple):
        return " ".join(_strings(e, src) for e in node.elts)
    if isinstance(node, ast.IfExp):
        return f"[{_strings(node.body, src)} | {_strings(node.orelse, src)}]"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join":
        return "{" + (ast.get_source_segment(src, node) or "") + "}"
    seg = ast.get_source_segment(src, node) or ""
    return "{" + seg + "}" if seg else ""


def _call_name(n: ast.Call) -> str:
    f = n.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def scan_python(path: str) -> None:
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    base = os.path.basename(path)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        name = _call_name(n)
        args = n.args
        if name in ("_say", "_ask") and args:
            add("S3 dialog", "ask (Yes/No)" if name == "_ask" else "message", path, n.lineno,
                _strings(args[1], src) if len(args) > 1 else "", "title: " + _strings(args[0], src))
        elif name == "show_message" and len(args) >= 2:
            add("S3 dialog", "message", path, n.lineno, _strings(args[1], src), "title: " + _strings(args[0], src))
        elif base == "panel_build.py" and name in ("button", "text") and len(args) >= 3:
            add("S2 panel", "button" if name == "button" else "text", path, n.lineno, _strings(args[2], src),
                "widget " + _strings(args[0], src))
        elif base == "panel.py" and name == "_set_text" and len(args) >= 2:
            add("S2 panel", "status text", path, n.lineno, _strings(args[1], src), "widget " + _strings(args[0], src))
        elif base == "panel.py" and name == "_set_button" and len(args) >= 3:
            add("S2 panel", "tooltip / disabled reason", path, n.lineno, _strings(args[2], src),
                "widget " + _strings(args[0], src))
        elif name in ("log_warning", "log_error") and args:
            add("S3 dialog", "Output Log " + name.split("_")[1], path, n.lineno, _strings(args[0], src))
        elif name == "RuntimeError" and args:
            add("S3 dialog", "error (shown by _guard)", path, n.lineno, _strings(args[0], src))
    if base == "menu.py":
        funcs = {f.name: ast.get_docstring(f) or "" for f in tree.body if isinstance(f, ast.FunctionDef)}
        for n in tree.body:
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ENTRIES":
                for e in n.value.elts:
                    sec, label, fn = e.elts
                    add("S1 menu", "entry", path, e.lineno, label.value, f"section {sec.value}; tooltip: {norm(funcs.get(fn.id, ''))}")
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SECTION_LABELS":
                for k, v in zip(n.value.keys, n.value.values):
                    add("S1 menu", "section", path, n.lineno, v.value, f"key {k.value}")


# ---------------------------------------------------------------------------------------------- scripts (console)

PS_RE = re.compile(r"""\b(Write-Host|Write-Warning|throw)\s+(?:\(\s*)?(["'])(.*?)\2""", re.I)
PY_PRINT_RE = re.compile(r"""\bprint\(\s*f?(["'])(.*?)\1""")


def scan_ps1(path: str) -> None:
    for i, line in enumerate(open(path, encoding="utf-8-sig", errors="replace"), 1):
        for m in PS_RE.finditer(line):
            add("S4 console", m.group(1).lower(), path, i, m.group(3))


def scan_tool_py(path: str) -> None:
    for i, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        for m in PY_PRINT_RE.finditer(line):
            add("S4 console", "print", path, i, m.group(2))


# ---------------------------------------------------------------------------------------------- viewer + C++

JS_RES = [
    (re.compile(r"""flash\(\s*(['"`])(.*?)\1"""), "flash message"),
    (re.compile(r"""(?:textContent|innerHTML|title)\s*=\s*(['"`])(.*?)\1"""), "HUD / label"),
    (re.compile(r"""(?:label|name|text):\s*(['"`])([^'"`]{3,}?)\1"""), "label"),
    (re.compile(r"""(?:console\.(?:warn|error))\(\s*(['"`])(.*?)\1"""), "console"),
    (re.compile(r"""reason:\s*(['"`])(.+?)\1"""), "teleport refusal"),
    (re.compile(r"""(?:return|=)\s*(['"`])((?:[a-z]+ ){2,}[^'"`]*?)\1"""), "message"),
    (re.compile(r"""\+\s*(['"`])( \([a-z/ ]+\))\1"""), "label suffix"),
]
HUD_RE = re.compile(r"hud\.innerHTML\s*=\s*\n((?:.*\n)*?.*;)")


def scan_js(path: str) -> None:
    surface = "S9 viewer XR" if os.path.basename(path) in ("xr.js", "variants.js", "grab.js") else "S8 viewer desktop"
    src = open(path, encoding="utf-8", errors="replace").read()
    for m in HUD_RE.finditer(src):                       # the multi-line HUD template in main.js
        body = re.sub(r"\$\{[^}]*\}", "{..}", m.group(1))
        parts = [a or b for a, b in re.findall(r"`([^`]*)`|'([^']*)'", body)]
        add(surface, "HUD (every frame)", path, src[:m.start()].count("\n") + 1,
            re.sub(r"<br>", " / ", re.sub(r"<(?!br)[^>]+>", "", "".join(parts))))
    for i, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        if line.strip().startswith("//"):
            continue
        for rx, kind in JS_RES:
            for m in rx.finditer(line):
                add(surface, kind, path, i, m.group(2))


def scan_html(path: str) -> None:
    src = open(path, encoding="utf-8").read()
    m = re.search(r'<div id="help">(.*?)</div>', src, re.S)
    if m:
        line = src[:m.start()].count("\n") + 1
        for j, part in enumerate(re.split(r"<br\s*/?>", m.group(1))):
            add("S8 viewer desktop", "help line", path, line + j, re.sub(r"<[^>]+>", "", part).replace("&nbsp;", " "))
    for m in re.finditer(r'<div id="hud">(.*?)</div>', src, re.S):
        add("S8 viewer desktop", "HUD initial", path, src[:m.start()].count("\n") + 1, m.group(1))


CPP_RE = re.compile(r"""(?:TEXT|INVTEXT|LOCTEXT\([^,]+,)\s*\(?\s*"([^"]{2,})"\s*\)""")


def scan_cpp(path: str) -> None:
    for i, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        if "UE_LOG" in line:
            continue
        for m in CPP_RE.finditer(line):
            s = m.group(1)
            if re.fullmatch(r"[A-Za-z_]+(/[A-Za-z_.]+)*", s) and " " not in s:
                continue                                # identifiers / asset paths, not text
            add("S10 APK (WebShipXR)", "text", path, i, s)


# ---------------------------------------------------------------------------------------------- analysis

CONCEPTS = {
    "VR setup file": [r"\bvariants\.json\b", r"\bVR setup\b", r"\bvariant set\b"],
    "variant (material swap)": [r"\bvariants?\b", r"\bmaterial (sets?|swaps?)\b", r"\boptions?\b"],
    "grab": [r"\bgrabbable\b", r"\bgrab(s|bed)?\b", r"\bpick(s|ed)? up\b"],
    "three.js export": [r"\bthree\.js\b", r"\bWebXR\b", r"\bexport(s|ed)?\b"],
    "web build (Unreal)": [r"\bweb build\b", r"\bweb version\b", r"\bWasm\b", r"\bWebGPU\b"],
    "headset": [r"\bQuest\b", r"\bheadset\b", r"\bdevice\b"],
}
JARGON = [r"\bcook(ed|ing)?\b", r"\bnever-cook\b", r"\badb\b", r"\breverse\b", r"\bstage\b", r"\bDevelopment\b",
          r"\bShipping\b", r"\bNavMesh\b", r"\blightmaps?\b", r"\bglb\b", r"\bJSON\b", r"\bjunction\b", r"\bcommandlet\b",
          r"\bheadless\b", r"\bUAT\b", r"\bDDC\b", r"\bPSO\b"]
FRENCH = re.compile(r"[éèêàçùôî]|\b(le|la|les|des|une|est|pour|avec|dans)\b", re.I)


def analysis() -> list[str]:
    out = []
    by = collections.Counter(r["surface"] for r in rows)
    out += ["## Counts", "", "| Surface | Strings |", "| --- | --- |"]
    out += [f"| {k} | {v} |" for k, v in sorted(by.items())]
    menu = [r for r in rows if r["surface"] == "S1 menu" and r["kind"] == "entry"]
    secs = collections.Counter(re.search(r"section (\w+)", r["extra"]).group(1) for r in menu)
    out += ["", f"Menu: **{len(menu)} entries** in **{len(secs)} sections** ({', '.join(f'{k} {v}' for k, v in secs.items())}).",
            f"Menu tooltip length: median {sorted(len(r['extra']) for r in menu)[len(menu) // 2]} chars, "
            f"max {max(len(r['extra']) for r in menu)}." if menu else ""]
    dialogs = [r for r in rows if r["surface"] == "S3 dialog" and r["kind"] in ("message", "ask (Yes/No)")]
    asks = sum(r["kind"] == "ask (Yes/No)" for r in dialogs)
    out += [f"Dialogs: **{len(dialogs)}** modal ({asks} Yes/No confirmations, {len(dialogs) - asks} OK-only messages)."]
    out += ["", "## Terms: one concept, how many names?", "", "| Concept | Wording used (count) |", "| --- | --- |"]
    alltext = [r["text"] for r in rows]
    for concept, pats in CONCEPTS.items():
        hits = collections.Counter()
        for t in alltext:
            for p in pats:
                for m in re.finditer(p, t, re.I):
                    hits[m.group(0).lower()] += 1
        out.append(f"| {concept} | {', '.join(f'{k} ({v})' for k, v in hits.most_common())} |")
    out += ["", "## Jargon in user-facing text", "", "| Term | Count | Surfaces |", "| --- | --- | --- |"]
    for p in JARGON:
        hit = [r for r in rows if re.search(p, r["text"], re.I)]
        if hit:
            out.append(f"| `{p.replace(chr(92) + 'b', '')}` | {len(hit)} | "
                       f"{', '.join(sorted({r['surface'].split()[0] for r in hit}))} |")
    fr = [r for r in rows if FRENCH.search(r["text"])]
    out += ["", f"## Language", "", f"Strings with French words or accents: **{len(fr)}** of {len(rows)}."]
    out += [f"- `{r['where']}`: {r['text'][:100]}" for r in fr[:15]]
    longest = sorted((r for r in rows if r["surface"] in ("S3 dialog", "S2 panel")), key=lambda r: -len(r["text"]))[:8]
    out += ["", "## Longest dialog / panel texts", ""]
    out += [f"- {len(r['text'])} chars, `{r['where']}` ({r['kind']}): {r['text'][:160]}..." for r in longest]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "Docs", "ux", "inventory.md"))
    a = ap.parse_args()
    for f in sorted(os.listdir(PY_DIR)):
        if f.endswith(".py"):
            scan_python(os.path.join(PY_DIR, f))
    for d, _, fs in os.walk(os.path.join(ROOT, "Tools")):
        if "node_modules" in d:
            continue
        for f in fs:
            p = os.path.join(d, f)
            if f.endswith(".ps1"):
                scan_ps1(p)
            elif f.endswith(".py") and os.path.dirname(p) == os.path.join(ROOT, "Tools"):
                scan_tool_py(p)
    viewer = os.path.join(ROOT, "Tools", "three", "viewer")
    for f in sorted(os.listdir(viewer)):
        if f.endswith(".js"):
            scan_js(os.path.join(viewer, f))
    scan_html(os.path.join(viewer, "index.html"))
    for d, _, fs in os.walk(os.path.join(ROOT, "Plugins", "WebShipXR", "Source")):
        for f in fs:
            if f.endswith((".cpp", ".h")):
                scan_cpp(os.path.join(d, f))

    lines = ["# WebShip UX inventory (phase A)", "",
             "Generated by `Tools/ux/inventory.py`; do not edit by hand. Every user-facing string, by surface "
             "(PLAN_UX_AUDIT.md section 2). f-string placeholders kept as `{...}`.", ""]
    lines += analysis()
    for surface in sorted({r["surface"] for r in rows}):
        lines += ["", f"## {surface}", "", "| Where | Kind | Text | Context |", "| --- | --- | --- | --- |"]
        for r in (r for r in rows if r["surface"] == surface):
            cell = lambda s: s.replace("|", "\\|")
            lines.append(f"| `{r['where']}` | {r['kind']} | {cell(r['text'])} | {cell(r['extra'])} |")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{len(rows)} strings -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
