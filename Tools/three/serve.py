"""Serve the WebShip three.js viewer for one project (local only).

  python Tools/three/serve.py --project E:/UE5Projects/ArchvizInteriorvol3 [--port 8960]

/            = Tools/three/viewer (index.html, main.js)
/scene/...   = <project>/WebShip/three/ (collision.glb, collision.json; later the splat)
The viewer loads three.js and three-mesh-bvh from cdn.jsdelivr.net (pinned versions), so the browser needs internet.
"""
import argparse
import json
import re
import functools
import http.server
import os
import sys

VIEWER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer")
# publish_files.json: what the viewer reads (the one list the site, the native app and this server share): the scene
# files that may fall back to another copy (variants.json: the project's WebShip/ copy) and those that may be absent
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "publish_files.json"), encoding="utf-8") as _f:
    _PF = json.load(_f)
FALLBACK = {f["name"]: f["fallback"] for f in _PF["scene"]["files"] if f.get("fallback")}
OPTIONAL = [f["name"] for f in _PF["scene"]["files"] if not f.get("required")] + \
    [f["name"] for f in _PF["page"]["files"]] + ["impostors.json", "layers.json", "audio.json"]


class Handler(http.server.SimpleHTTPRequestHandler):
    scene_dir = ""
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".glb": "model/gltf-binary", ".json": "application/json",
                      ".ply": "application/octet-stream", ".spz": "application/octet-stream",
                      ".gltf": "model/gltf+json", ".bin": "application/octet-stream", ".ktx2": "image/ktx2",
                      ".hdr": "application/octet-stream"}

    def translate_path(self, path):
        p = path.split("?", 1)[0].split("#", 1)[0]
        if p.startswith("/scene/"):
            rel = p[len("/scene/"):]
            parts = [x for x in rel.replace("\\", "/").split("/") if x]
            if any(x in ("..", ".") or ":" in x for x in parts):
                return os.path.join(self.scene_dir, "__refused__")
            p = os.path.join(self.scene_dir, *parts)
            # publish_files.json fallback: the project's variants.json (WebShip/, shared with the Unreal APK) or
            # thumb.jpg unless WebShip/three has its own, as make_site and the native build copy them
            if len(parts) == 1 and parts[0] in FALLBACK and not os.path.isfile(p):
                p = os.path.normpath(os.path.join(self.scene_dir, FALLBACK[parts[0]]))
            return p
        return super().translate_path(path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # Requests the browser makes on its own and that may 404 harmlessly (not part of the viewer).
    HARMLESS_404 = ("/favicon.ico", "/sw.js", "/wasm-cache.json", "/apple-touch-icon", "/.well-known/")
    # optional project files the viewer tolerates the absence of (publish_files.json, as tests/visual/shots.mjs): a 404 is not a problem
    OPTIONAL_404 = re.compile("/(" + "|".join(re.escape(n) for n in OPTIONAL) + ")$")
    verbose = False

    def log_message(self, fmt, *args):
        """Quiet console (UX audit F36): only real problems, in plain words; --verbose for the access log."""
        if self.verbose:
            return super().log_message(fmt, *args)

    def log_request(self, code="-", size="-"):
        code = int(code) if str(code).isdigit() else 0
        path = self.path.split("?", 1)[0]
        if self.verbose:
            return super().log_request(code, size)
        if code == 404 and self.OPTIONAL_404.search(path):
            return
        if code >= 400 and not path.startswith(self.HARMLESS_404):
            what = "missing" if code == 404 else f"error {code}"
            print(f"  problem: {path} {what}" + ("  (the export may be incomplete: export again)" if path.startswith("/scene/") else ""),
                  flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, help="Unreal project folder (with WebShip/three/collision.glb)")
    ap.add_argument("--port", type=int, default=8960)
    ap.add_argument("--verbose", action="store_true", help="print every request (access log)")
    a = ap.parse_args()
    scene = os.path.join(os.path.abspath(a.project), "WebShip", "three")
    if not os.path.isfile(os.path.join(scene, "collision.glb")):
        sys.exit(f"WebShip: nothing exported yet for this project ({scene}). "
                 "In the editor: WebShip > Export for three.js / WebXR.")
    Handler.scene_dir = scene
    Handler.verbose = a.verbose
    try:
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=VIEWER))
    except OSError:
        sys.exit(f"WebShip: port {a.port} is already in use (another preview window still open?). Close it and retry.")
    print(f"WebShip viewer running:  http://127.0.0.1:{a.port}/\n"
          f"  scene: {scene}\n"
          f"  Close this window to stop it. Problems (missing files) are listed below; nothing below = all good.\n",
          flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
