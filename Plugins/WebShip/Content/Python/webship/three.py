"""three.js / WebXR viewer: status of a project's export, setup checks, and the site folder for GitHub Pages.

Plain Python (no unreal import): used by the menu, the panel, doctor and the tests. The export itself runs headless
through Tools/three/export-all.ps1 (four read-only exporters + compress.mjs). Reference: Docs/THREE_VIEWER.md.

CLI: python three.py status <project> | site <project> [<site dir>] | check <project>
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time

PAGES_FILE_LIMIT = 100 * 2**20                            # GitHub: hard limit per file
PAGES_SITE_LIMIT = 1024 * 2**20                           # GitHub Pages: published site size


def limits(project_dir: str) -> tuple[int, int]:
    """(file, site) limits in bytes: intake.json "web" file_limit_mb / site_limit_mb, never above GitHub's."""
    web = (_json(os.path.join(project_dir, "WebShip", "intake.json")) or {}).get("web") or {}
    return (min(PAGES_FILE_LIMIT, int(float(web.get("file_limit_mb", 100)) * 2**20)),
            min(PAGES_SITE_LIMIT, int(float(web.get("site_limit_mb", 1024)) * 2**20)))


def webship_root() -> str:
    """WebShip folder (Tools/, Docs/): the one this plugin sits in, through the junction; a plugin installed in the
    engine has no Tools/ beside it, so then machine.json's. (Up to 0.6.6 only the first: an engine-installed WebShip
    said `npm ci` was missing and refused to package a site.)"""
    here = os.path.realpath(__file__)                     # <WebShip>/Plugins/WebShip/Content/Python/webship/three.py
    own = os.path.normpath(os.path.join(os.path.dirname(here), *[".."] * 5))
    if os.path.isfile(os.path.join(own, "Tools", "three", "publish_files.json")):
        return own
    try:
        from webship import machine
        return machine.webship_root(plugin_file=__file__)
    except (ImportError, OSError, RuntimeError, ValueError):   # no toolkit on this PC: the plugin must still load
        return own


def tools_dir() -> str:
    return os.path.join(webship_root(), "Tools", "three")


def publish_files() -> dict:
    """Tools/three/publish_files.json: what the viewer reads, so what every package of it carries. The SAME list feeds
    the native Quest app (native/build.mjs), the preview server (serve.py) and the screenshot gate (shots.mjs);
    tests/publish_files.test.mjs fails when the viewer reads a path it doesn't account for."""
    with open(os.path.join(tools_dir(), "publish_files.json"), encoding="utf-8") as f:
        return json.load(f)


def _publish_files_or_empty() -> dict:
    """publish_files() at import, or an empty list when Tools/ is not there (the plugin-only zip: menu.py and panel.py
    import this module when the plugin loads, so a missing file must not take the whole WebShip menu down). Packaging
    a site then fails with the reason (make_site checks PUBLISH_FILES_MISSING)."""
    try:
        return publish_files()
    except OSError:
        return {"scene": {"files": [], "dirs": [], "never": []}, "_missing": True}


_PF = _publish_files_or_empty()
PUBLISH_FILES_MISSING = bool(_PF.get("_missing"))
# (name, fallback relative to WebShip/three/ or None): scene/<name> in the site
SCENE_FILES = tuple((f["name"], f.get("fallback")) for f in _PF["scene"]["files"])
# compress.mjs: scene.gltf + scene_<n>.bin + tex/ (no file near the 100 MB limit); scene_c_hd = the desktop tier (opt-in,
# shares its geometry with scene_c via ../scene_c/ URIs)
SCENE_DIRS = tuple(d["name"] for d in _PF["scene"]["dirs"])
# a folder is published only when its marker file exists (scene_c/scene.gltf; audio/audio.json: the sounds)
SCENE_DIR_MARKERS = {d["name"]: d.get("marker", "scene.gltf") for d in _PF["scene"]["dirs"]}
NEVER_PUBLISH = tuple(_PF["scene"]["never"])            # uncompressed / test files


def out_dir(project_dir: str) -> str:
    return os.path.join(project_dir, "WebShip", "three")


def default_site_dir(project_dir: str) -> str:
    """Outside WebShip (WebShip stays private; the site becomes its own public repo)."""
    return os.path.join(project_dir, "Saved", "WebShip", "Three-Site")


def _json(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def map_saved_time(project_dir: str, map_path: str | None) -> float | None:
    """Last save of a /Game/... map: its .umap or its _BuiltData (a bake), whichever is newer."""
    if not map_path or not map_path.startswith("/Game/"):
        return None
    base = os.path.join(project_dir, "Content", *map_path[len("/Game/"):].split("/"))
    times = [os.path.getmtime(p) for p in (base + ".umap", base + "_BuiltData.uasset") if os.path.exists(p)]
    return max(times) if times else None


def status(project_dir: str) -> dict:
    """What the panel shows: last export (export.json from export-all.ps1, else the files), counts, site folder."""
    out = out_dir(project_dir)
    files = {}
    for f in ("collision.glb", "scene.glb", "scene_c.glb", "probes.json", "lights.json", "effects.json", "tour.json", "credits.json"):
        p = os.path.join(out, f)
        if os.path.exists(p):
            files[f] = {"mb": os.path.getsize(p) / 2**20, "mtime": os.path.getmtime(p)}
    gl = os.path.join(out, "scene_c", "scene.gltf")
    if os.path.isfile(gl):
        size = sum(os.path.getsize(os.path.join(d, n)) for d, _s, ns in os.walk(os.path.join(out, "scene_c")) for n in ns)
        files["scene_c"] = {"mb": size / 2**20, "mtime": os.path.getmtime(gl)}
    report = _json(os.path.join(out, "export.json"))
    steps = (report or {}).get("steps") or {}
    variants = _json(os.path.join(project_dir, "WebShip", "variants.json")) or {}
    site = default_site_dir(project_dir)
    exported_at = max((v["mtime"] for v in files.values()), default=None)
    map_saved = map_saved_time(project_dir, (report or {}).get("map"))
    return {
        "map_saved": map_saved,
        # the map (or its baked lighting) was saved after the export: the preview shows an older version (F15)
        "stale": bool(exported_at and map_saved and map_saved > exported_at + 5),
        "exported": "collision.glb" in files,
        "lit": "scene_c" in files or "scene_c.glb" in files or "scene.glb" in files,
        "compressed": "scene_c" in files or "scene_c.glb" in files,
        "files": files,
        "mtime": max((v["mtime"] for v in files.values()), default=None),
        "map": (report or {}).get("map"),
        "ok": (report or {}).get("ok"),
        "failed": [k for k, v in steps.items() if not v.get("ok")],
        # things to look at in an export that worked (shots: a view that is almost black)
        "warnings": [v["warning"] for v in steps.values() if v.get("warning")],
        "gltf": (steps.get("gltf") or {}).get("result"),
        "grabbable": len(variants.get("grabbable", [])),
        "groups": len(variants.get("groups", [])),
        "site": site if os.path.isfile(os.path.join(site, "index.html")) else None,
    }


def tool_roots() -> list[str]:
    """Where Tools/setup-pc.ps1 puts what it fetches: this account's folder, then the one all accounts of the PC share.
    The same places as Tools/three/tool_paths.mjs."""
    env = os.environ
    own, pf = env.get("LOCALAPPDATA"), env.get("ProgramW6432") or env.get("ProgramFiles")
    shared = env.get("WEBSHIP_SHARED_TOOLS") or (pf and os.path.join(pf, "WebShip", "tools"))
    return [r for r in (own and os.path.join(own, "WebShip"), shared) if r]


def ktx_path() -> str | None:
    """KTX-Software's ktx.exe (compress.mjs): tool_roots(), else PATH."""
    paths = [os.path.join(r, "KTX-Software-4.4.2", "bin", "ktx.exe") for r in tool_roots()]
    return next((p for p in paths if os.path.isfile(p)), None) or shutil.which("ktx")


def oidn_path() -> str | None:
    """Open Image Denoise's command line (denoise_lightmaps.mjs): oidn-*\\bin (newest) in tool_roots(), else PATH."""
    exe = "oidnDenoise.exe" if os.name == "nt" else "oidnDenoise"
    key = lambda d: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", d)]
    for base in tool_roots():
        try:
            dirs = [d for d in os.listdir(base) if d.lower().startswith("oidn-") and d[5:6].isdigit()]
        except OSError:
            continue
        for d in sorted(dirs, key=key, reverse=True):
            p = os.path.join(base, d, "bin", exe)
            if os.path.isfile(p):
                return p
    return shutil.which("oidnDenoise")


def checks(project_dir: str | None = None) -> list[dict]:
    """Doctor rows for the three.js export (warn only: the viewer is optional)."""
    def c(name, ok, detail, bad="warn"):
        return {"name": name, "status": "ok" if ok else bad, "detail": detail}
    rows = []
    node = shutil.which("node")
    rows.append(c("three.js: Node.js", bool(node), node or "not on PATH (https://nodejs.org): needed by compress.mjs"))
    nm = os.path.join(tools_dir(), "node_modules", "@gltf-transform")
    rows.append(c("three.js: packages", os.path.isdir(nm),
                  "Tools/three/node_modules OK" if os.path.isdir(nm) else "not installed yet"))
    ktx = ktx_path()
    rows.append(c("three.js: KTX-Software", bool(ktx), ktx or "KTX-Software 4.4.2 not found"))
    oidn = oidn_path()
    rows.append(c("three.js: Open Image Denoise", bool(oidn), oidn or
                  "not found: the export only dilates the lightmap charts (no denoising). Unzip the Windows x64 release "
                  "(https://github.com/RenderKit/oidn/releases, oidn-<version>.x64.windows.zip) into "
                  "%LOCALAPPDATA%\\WebShip\\ so that oidn-<version>.x64.windows\\bin\\oidnDenoise.exe exists"))
    if project_dir:
        try:
            names = [f for f in os.listdir(project_dir) if f.endswith(".uproject")]
            data = _json(os.path.join(project_dir, names[0])) if names else {}
        except OSError:
            data = {}
        gs = any(p.get("Name") == "GeometryScripting" and p.get("Enabled", True) for p in (data or {}).get("Plugins", []))
        rows.append(c("three.js: GeometryScripting", gs, "enabled" if gs else
                      "not in the .uproject: the collision export needs it (editor-only entry)"))
    return rows


def _half_made_site(site: str) -> bool:
    """A site make_site began and never marked (before 0.6.2 the marker was written last, so a copy that raised left
    one): every entry is scene/, .git or a file of the viewer, and scene/ is there. Anything else is someone's folder."""
    viewer = os.path.join(tools_dir(), "viewer")
    ours = {n for n in os.listdir(viewer) if os.path.isfile(os.path.join(viewer, n))} | {"scene", ".git", "site.json",
                                                                                        ".nojekyll"}
    names = set(os.listdir(site))
    return "scene" in names and names <= ours


def make_site(project_dir: str, site_dir: str | None = None) -> dict:
    """Assemble the static site (viewer + scene/ + .nojekyll) for GitHub Pages. Never copies the uncompressed glb.

    The folder is emptied first (only if it looks like a WebShip site or is empty). Returns sizes and problems."""
    if PUBLISH_FILES_MISSING:
        raise RuntimeError(f"{os.path.join(tools_dir(), 'publish_files.json')} not found: packaging a site needs the "
                           f"WebShip toolkit's Tools folder (Docs/INSTALL.md)")
    site = os.path.normpath(site_dir or default_site_dir(project_dir))
    src = out_dir(project_dir)
    if not os.path.isfile(os.path.join(src, "collision.glb")):
        raise RuntimeError(f"nothing exported yet in {src}: run the three.js export first")
    if not os.path.isfile(os.path.join(src, "scene_c", "scene.gltf")) and not os.path.isfile(os.path.join(src, "scene_c.glb")):
        raise RuntimeError("no compressed scene (scene_c/): the export's compress step must pass "
                           "(scene.glb is too big for GitHub)")
    file_limit, site_limit = limits(project_dir)
    if os.path.isdir(site) and os.listdir(site):
        if not os.path.isfile(os.path.join(site, ".webship-site")) and not _half_made_site(site):
            raise RuntimeError(f"{site} is not empty and wasn't made by WebShip: pick another folder")
        for name in os.listdir(site):
            if name == ".git":
                continue                                  # keep the repo: updating = copy + commit + push
            p = os.path.join(site, name)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    os.makedirs(os.path.join(site, "scene"), exist_ok=True)
    # the ownership marker FIRST: written last, a copy that failed half-way left a folder WebShip no longer recognised,
    # and the batch runner's retry stopped on "is not empty and wasn't made by WebShip" (G4 galerie, 2026-12-22).
    # Rewritten with the date at the end.
    with open(os.path.join(site, ".webship-site"), "w", encoding="utf-8") as f:
        f.write(f"WebShip three.js site of {project_dir} (incomplete until this line is dated)\n")

    viewer = os.path.join(tools_dir(), "viewer")
    for name in os.listdir(viewer):
        if os.path.isfile(os.path.join(viewer, name)):
            shutil.copy2(os.path.join(viewer, name), site)
    copied = []
    # publish_files.json: WebShip/three/<name>, else its fallback (variants.json and thumb.jpg: the project's WebShip/
    # copy, shared with the Unreal APK / made by the operator, ~1200 x 630 px)
    for f, fallback in SCENE_FILES:
        p = os.path.join(src, f)
        if not os.path.isfile(p) and fallback:
            p = os.path.normpath(os.path.join(src, fallback))
        if os.path.isfile(p):
            shutil.copy2(p, os.path.join(site, "scene", f))
            copied.append(f)
    for d in SCENE_DIRS:
        # the folder itself too: probes_blender's marker (../probes_blender.json) exists without the folder when the
        # probes were placed but not baked, and copytree then raised FileNotFoundError (G4 galerie, 7 machines,
        # 2026-12-22)
        if os.path.isdir(os.path.join(src, d)) and os.path.isfile(os.path.join(src, d, SCENE_DIR_MARKERS[d])):
            shutil.copytree(os.path.join(src, d), os.path.join(site, "scene", d))
            copied.append(d + "/")
    # the loading screen (viewer/loading.js): the title (intake.json "name") and the thumbnail when there is one
    # (publish_files.mjs siteInfo writes the same for the native app)
    info = {"title": (_json(os.path.join(project_dir, "WebShip", "intake.json")) or {}).get("name") or
            os.path.basename(os.path.normpath(project_dir))}
    if "thumb.jpg" in copied:
        info["thumb"] = "scene/thumb.jpg"
    with open(os.path.join(site, "site.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
        f.write("\n")
    copied.append("site.json")
    open(os.path.join(site, ".nojekyll"), "w").close()
    with open(os.path.join(site, ".webship-site"), "w", encoding="utf-8") as f:
        f.write(f"WebShip three.js site of {project_dir}, {time.strftime('%Y-%m-%d %H:%M')}\n")

    total, big, problems = 0, [], []
    for dirpath, dirs, names in os.walk(site):
        dirs[:] = [d for d in dirs if d != ".git"]
        for n in names:
            size = os.path.getsize(os.path.join(dirpath, n))
            total += size
            if size > file_limit:
                big.append(f"{n} {size / 2**20:.0f} MB")
            if n in NEVER_PUBLISH:
                problems.append(f"{n} must not be published")
    if big:
        problems.append(f"over the {file_limit / 2**20:.0f} MB file limit: " + ", ".join(big) +
                        " (collision: raise intake.json web collision_tolerance_cm; a texture: lower web texture_cap)")
    if total > site_limit:
        problems.append(f"site {total / 2**20:.0f} MB is over the {site_limit / 2**20:.0f} MB site limit "
                        "(lower web texture_cap / normal_cap, grass_keep or max_tris, then export again)")
    return {"site": site, "files": copied, "mb": total / 2**20, "problems": problems, "ok": not problems}


def _main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("status", "site", "check"):
        print(__doc__)
        return 2
    cmd, project = argv[0], os.path.abspath(argv[1])
    if cmd == "status":
        print(json.dumps(status(project), indent=2))
    elif cmd == "check":
        for r in checks(project):
            print(f"{r['status'].upper():4} {r['name']}: {r['detail']}")
    else:
        r = make_site(project, argv[2] if len(argv) > 2 else None)
        print(json.dumps(r, indent=2))
        return 0 if r["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
