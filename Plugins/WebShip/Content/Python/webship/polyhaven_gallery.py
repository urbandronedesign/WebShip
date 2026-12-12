"""The Poly Haven gallery: a local page with thumbnails, a search box, a category filter and the resolution (1k / 2k /
4k), served by a tiny HTTP server in a thread of the editor's Python. No `unreal` here (Tests/test_polyhaven.py drives
Gallery without a socket and the server with one on 127.0.0.1); panel.py shows the page and applies the choice.

WHY A LOCAL SERVER, AND WHY THIS SPLIT (the choice, 2026-12-12). The panel already has a WebBrowser widget (the Guide
tab, panel_spec "GuideBrowser"), so the page shows INSIDE the plugin with no new widget, and in the system browser when
the panel is not open (the same URL). A page cannot call editor Python directly (the 5.9 WebBrowser widget's
JavaScript bridge is not reachable from Python), but it can fetch from 127.0.0.1, so the server is the bridge: the page
asks /api/list (the filtering is Python's: polyhaven.filter_assets, tested), posts /api/choose, and polls /api/status.
Everything slow and editor-free runs in a worker thread: the list fetch, /files/<id>, the download and its md5, the
sun analysis (hdri.ensure_sidecar: pure Python, seconds on a 4k file) and the credit. Only the last step touches the
editor (the intake and the lighting run, which must be on the game thread): the worker puts the result on `ready`, and
panel.py's Slate tick takes it from there and reports back with finish(). The server listens on 127.0.0.1 only, on a
free port, and every path carries a random token, so another local page cannot make the editor download or apply.
"""

from __future__ import annotations

import html
import json
import os
import queue
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webship import polyhaven as ph

PAGE_SIZE = 48


class Gallery:
    """The gallery's state and actions, independent of HTTP. project_dir: where the .hdr goes (WebShip/hdri) and the
    credit (WebShip/credits.json); cache_dir: the list's cache. fetch / opener / sidecar are injected for the tests
    (sidecar = hdri.ensure_sidecar in the editor: the HDRI's sun, Tools/hdri_sun.py)."""

    def __init__(self, project_dir: str, cache_dir: str, fetch=ph.fetch_json, opener=ph.open_stream, sidecar=None,
                 now=None):
        self.project_dir, self.cache_dir = project_dir, cache_dir
        self.fetch, self.opener, self.sidecar, self.now = fetch, opener, sidecar, now
        self.token = secrets.token_urlsafe(16)
        self.ready: queue.Queue = queue.Queue()
        self._items, self._note = None, ""
        self._lock = threading.Lock()
        self._job: dict = {"state": "idle", "message": ""}
        self._seq = 0

    # ---- the list
    def items(self, refresh: bool = False) -> tuple:
        with self._lock:
            if self._items is None or refresh:
                kw = {"refresh": refresh} | ({"now": self.now} if self.now else {})
                self._items, self._note = ph.load_list(os.path.join(self.cache_dir, ph.CACHE_NAME), fetch=self.fetch, **kw)
            return self._items, self._note

    def api_list(self, query: str = "", category: str = "", offset: int = 0, limit: int = PAGE_SIZE,
                 refresh: bool = False) -> dict:
        try:
            items, note = self.items(refresh)
        except ph.PolyHavenError as e:
            return {"error": str(e)}
        page, total = ph.filter_assets(items, query, category, offset, limit)
        return {"items": page, "total": total, "offset": offset, "note": note,
                "categories": [{"name": c, "count": n} for c, n in ph.categories(items)],
                "resolutions": list(ph.RESOLUTIONS), "default_res": ph.DEFAULT_RES}

    # ---- the choice
    def status(self) -> dict:
        with self._lock:
            return dict(self._job)

    def _set(self, **kw) -> None:
        with self._lock:
            self._job.update(kw)

    def choose(self, asset_id: str, res: str, wait: bool = False) -> dict:
        """Start the download of one HDRI (one at a time). wait: run it here (the tests), not in a thread."""
        with self._lock:
            if self._job.get("state") in ("downloading", "analysing", "applying"):
                return {"error": "Another HDRI is still being prepared: wait for it."}
            if res not in ph.RESOLUTIONS:
                return {"error": f"Resolution {res!r} is not one of {', '.join(ph.RESOLUTIONS)}."}
            asset = ph.find(self._items or [], asset_id)
            if asset is None:
                return {"error": f"{asset_id!r} is not in the Poly Haven list."}
            self._seq += 1
            self._job = {"state": "downloading", "id": asset_id, "name": asset["name"], "res": res, "done": 0,
                         "total": 0, "message": f"Downloading {asset['name']} ({res})...", "seq": self._seq}
        if wait:
            self._work(asset, res, self._seq)
        else:
            threading.Thread(target=self._work, args=(asset, res, self._seq), daemon=True,
                             name="WebShip Poly Haven download").start()
        return {"ok": True, "seq": self._seq}

    def _work(self, asset: dict, res: str, seq: int) -> None:
        """Everything but the editor: the file listing, the download (size + md5), the sun file, the credit. Then the
        result waits on `ready` for the game thread. Any failure: one message, the intake and the map untouched (a
        verified .hdr may stay in WebShip/hdri: the next choice of it is then instant)."""
        try:
            files = self.fetch(f"{ph.API}/files/{urllib.parse.quote(asset['id'])}")
            plan = ph.download_plan(asset["id"], files, res, os.path.join(self.project_dir, "WebShip", "hdri"))
            self._set(total=plan["size"])
            path = ph.download(plan, opener=self.opener, progress=lambda d, t: self._set(done=d, total=t))
            if self.sidecar is not None:
                self._set(state="analysing", message=f"Finding the sun in {plan['file']}...")
                try:
                    self.sidecar(path)
                except Exception as e:  # noqa: BLE001 - hdri.ensure_sidecar says why in a RuntimeError
                    raise ph.PolyHavenError(f"{e}. Nothing was changed.") from e
            ph.write_credit(os.path.join(self.project_dir, "WebShip", "credits.json"), ph.credit(asset))
            rel = os.path.relpath(path, self.project_dir).replace("\\", "/")
            self._set(state="applying", message=f"Applying {asset['name']} ({plan['res']}) to the lighting..."
                      + (f" ({plan['note']})" if plan["note"] else ""))
            self.ready.put({"seq": seq, "path": path, "rel": rel, "asset": asset, "plan": plan,
                            "record": ph.intake_record(asset, plan, rel)})
        except ph.PolyHavenError as e:
            self._set(state="error", message=str(e))
        except Exception as e:  # noqa: BLE001 - never a silent worker
            self._set(state="error", message=f"Poly Haven: {type(e).__name__}: {e}. Nothing was changed.")

    def finish(self, seq: int, ok: bool, message: str) -> None:
        """The game thread's answer for job `seq` (panel.py, after the lighting run)."""
        with self._lock:
            if self._job.get("seq") == seq:
                self._job.update(state="done" if ok else "error", message=message)


# ------------------------------------------------------------------------------------------------------- HTTP
def _handler(gallery: Gallery):
    base = f"/{gallery.token}"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_a):        # the editor's Python log stays quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):  # noqa: N802
            u = urllib.parse.urlsplit(self.path)
            q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path in (base, base + "/"):
                return self._send(200, page_html(base).encode("utf-8"), "text/html; charset=utf-8")
            if u.path == base + "/api/list":
                try:
                    off, lim = int(q.get("offset", 0)), min(200, int(q.get("limit", PAGE_SIZE)))
                except ValueError:
                    return self._json({"error": "bad offset or limit"}, 400)
                return self._json(gallery.api_list(q.get("q", ""), q.get("category", ""), off, lim,
                                                   q.get("refresh") == "1"))
            if u.path == base + "/api/status":
                return self._json(gallery.status())
            return self._json({"error": "not found"}, 404)

        def do_POST(self):  # noqa: N802
            if urllib.parse.urlsplit(self.path).path != base + "/api/choose":
                return self._json({"error": "not found"}, 404)
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 4096)
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                return self._json({"error": "bad request"}, 400)
            return self._json(gallery.choose(str(body.get("id", "")), str(body.get("res", ph.DEFAULT_RES))))

    return H


class Server:
    """The gallery on http://127.0.0.1:<free port>/<token>/, served from a daemon thread until stop()."""

    def __init__(self, gallery: Gallery, port: int = 0):
        self.gallery = gallery
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(gallery))
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="WebShip Poly Haven gallery")
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{self.gallery.token}/"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ------------------------------------------------------------------------------------------------------- the page
def page_html(base: str) -> str:
    """The gallery page (self-contained: no script or style from elsewhere; thumbnails from Poly Haven's CDN). Colours
    close to the editor's dark theme, typed in: a web page cannot read the editor's style tokens."""
    return _PAGE.replace("__BASE__", html.escape(base, quote=True))


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Poly Haven HDRIs - WebShip</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{margin:0;background:#151515;color:#c0c0c0;font:13px "Segoe UI",Roboto,sans-serif}
 header{position:sticky;top:0;background:#242424;padding:12px 16px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;
        border-bottom:1px solid #0f0f0f;z-index:1}
 header h1{font-size:13px;font-weight:600;margin:0 8px 0 0;color:#fff}
 input,select,button{background:#0f0f0f;color:#c0c0c0;border:1px solid #383838;border-radius:4px;padding:4px 8px;font:inherit}
 input{min-width:200px}
 button{cursor:pointer}button:hover{background:#383838}
 #status{padding:8px 16px;min-height:18px;color:#c0c0c0}
 #status.err{color:#ff4040}#status.ok{color:#1fe44b}
 #grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;padding:0 16px 16px}
 .card{background:#242424;border:1px solid #0f0f0f;border-radius:4px;cursor:pointer;overflow:hidden}
 .card:hover{border-color:#26bbff}
 .card img{width:100%;aspect-ratio:2/1;object-fit:cover;display:block;background:#0f0f0f}
 .card .t{padding:4px 8px 0;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .card .s{padding:0 8px 8px;font-size:11px;color:#808080}
 .badge{color:#ffb800}
 #more{margin:0 16px 16px}
 footer{padding:0 16px 16px;font-size:11px;color:#808080}
</style></head><body>
<header><h1>Poly Haven HDRIs</h1>
 <input id="q" type="search" placeholder="Search: name, tag, author">
 <select id="cat"><option value="">All categories</option></select>
 <label>Resolution <select id="res"></select></label>
 <button id="refresh" title="Fetch the list from Poly Haven again">Refresh list</button>
</header>
<div id="status"></div>
<div id="grid"></div>
<button id="more" hidden>More</button>
<footer>HDRIs by <a style="color:#26bbff" href="https://polyhaven.com/hdris" target="_blank">Poly Haven</a>, CC0.
 Click one to download it into the project (WebShip/hdri) and apply it to the lighting. "Sky only" images have no ground:
 the Backdrop combo's Auto keeps them on a plain dome.</footer>
<script>
const B = '__BASE__', $ = id => document.getElementById(id);
let offset = 0, total = 0, busy = false, filled = false, timer = 0;
function say(t, cls) { $('status').textContent = t || ''; $('status').className = cls || ''; }
function card(a) {
  const d = document.createElement('div'); d.className = 'card'; d.title = a.name + ' (' + a.id + ')';
  const img = document.createElement('img'); img.loading = 'lazy'; img.src = a.thumb; img.alt = a.name;
  const t = document.createElement('div'); t.className = 't'; t.textContent = a.name;
  const s = document.createElement('div'); s.className = 's';
  s.textContent = (a.authors || []).join(', ') + (a.max_res ? ' - up to ' + a.max_res : '');
  if (a.sky_only) { const b = document.createElement('span'); b.className = 'badge'; b.textContent = ' - sky only'; s.appendChild(b); }
  d.append(img, t, s); d.onclick = () => choose(a); return d;
}
async function list(reset, refresh) {
  if (reset) { offset = 0; $('grid').textContent = ''; }
  const p = new URLSearchParams({ q: $('q').value, category: $('cat').value, offset, limit: 48 });
  if (refresh) p.set('refresh', '1');
  let r;
  try { r = await (await fetch(B + '/api/list?' + p)).json(); } catch (e) { say('The editor is not answering: ' + e, 'err'); return; }
  if (r.error) { say(r.error, 'err'); return; }
  if (!filled) {
    filled = true;
    for (const c of r.categories) { const o = document.createElement('option'); o.value = c.name; o.textContent = c.name + ' (' + c.count + ')'; $('cat').appendChild(o); }
    for (const x of r.resolutions) { const o = document.createElement('option'); o.value = o.textContent = x; if (x === r.default_res) o.selected = true; $('res').appendChild(o); }
  }
  r.items.forEach(a => $('grid').appendChild(card(a)));
  offset += r.items.length; total = r.total;
  $('more').hidden = offset >= total;
  if (!busy) say(total + ' HDRIs' + (r.note ? ' - ' + r.note : ''));
}
async function choose(a) {
  if (busy) return;
  const res = $('res').value;
  let r;
  try { r = await (await fetch(B + '/api/choose', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                  body: JSON.stringify({ id: a.id, res }) })).json(); }
  catch (e) { say('The editor is not answering: ' + e, 'err'); return; }
  if (r.error) { say(r.error, 'err'); return; }
  busy = true; poll();
}
async function poll() {
  clearTimeout(timer);
  let s;
  try { s = await (await fetch(B + '/api/status')).json(); } catch (e) { timer = setTimeout(poll, 1000); return; }
  let t = s.message || '';
  if (s.state === 'downloading' && s.total) t += ' ' + Math.round(100 * s.done / s.total) + ' % of ' + (s.total / 1048576).toFixed(1) + ' MB';
  say(t, s.state === 'error' ? 'err' : s.state === 'done' ? 'ok' : '');
  if (s.state === 'done' || s.state === 'error' || s.state === 'idle') { busy = false; return; }
  timer = setTimeout(poll, 500);
}
let typing = 0;
$('q').oninput = () => { clearTimeout(typing); typing = setTimeout(() => list(true), 250); };
$('cat').onchange = () => list(true);
$('more').onclick = () => list(false);
$('refresh').onclick = () => list(true, true);
say('Loading the Poly Haven list...');
list(true);
</script></body></html>
"""
