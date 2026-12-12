"""The Poly Haven HDRI picker, no Unreal and no network (webship/polyhaven.py, webship/polyhaven_gallery.py): the list from
a recorded /assets?t=hdris answer (fixtures/polyhaven_assets_hdris.json, 8 HDRIs as the API gave them on 2026-12-12),
the search and category filter, the list cache and its time stamp (fresh, stale, offline), the download plan from a
recorded /files/<id> answer (fixtures/polyhaven_files_kloofendal_puresky.json), the download through a .part file with
its size and md5 checked, the credit in credits.json (and credits.write keeping it), the gallery's job and its local
server on 127.0.0.1 with the token. Run with any Python 3.11+:

    python Tests/test_polyhaven.py
"""

import hashlib
import io
import json
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import credits  # noqa: E402
from webship import polyhaven as ph  # noqa: E402
from webship import polyhaven_gallery as phg  # noqa: E402

FIX = ROOT / "Tests" / "fixtures"
RAW = json.loads((FIX / "polyhaven_assets_hdris.json").read_text(encoding="utf-8"))
FILES = json.loads((FIX / "polyhaven_files_kloofendal_puresky.json").read_text(encoding="utf-8"))
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def no_network(url):
    raise AssertionError(f"the test reached for the network: {url}")


def offline(url):
    raise urllib.error.URLError("no route to host")


tmp = Path(tempfile.mkdtemp(prefix="ws_polyhaven_"))
try:
    # ---- the list
    items = ph.normalize({**RAW, "naughty": {**RAW["venice_sunset"], "nsfw": True}, "a_model": {"type": 2, "name": "x"}})
    ids = [a["id"] for a in items]
    check("normalize: every HDRI, not nsfw, not a model", sorted(ids) == sorted(RAW), ids)
    check("normalize: most downloaded first", ids[0] == "kloofendal_48d_partly_cloudy_puresky" and
          ids[-1] == "aarfontein_dawn", ids)
    k = ph.find(items, "kloofendal_48d_partly_cloudy_puresky")
    check("normalize: name, authors, thumbnail, max resolution",
          k["name"] == "Kloofendal 48d Partly Cloudy (Pure Sky)" and k["authors"] == ["Greg Zaal", "Jarod Guest"]
          and k["thumb"].startswith("https://cdn.polyhaven.com/asset_img/thumbs/") and k["max_res"] == "16k", k)
    check("sky only: the pure skies category", k["sky_only"] and ph.find(items, "qwantani_dusk_2_puresky")["sky_only"])
    check("sky only: a sky with a ground is not", not ph.find(items, "kloofendal_48d_partly_cloudy")["sky_only"]
          and not ph.find(items, "venice_sunset")["sky_only"])     # "skies" (a sky in view) is not "pure skies"
    check("sky only: puresky in the id alone", ph.is_sky_only("foo_puresky", []) and not ph.is_sky_only("foo", ["skies"]))
    check("no thumbnail_url: built from the id", ph.normalize({"x y": {"type": 0, "name": "X"}})[0]["thumb"]
          == "https://cdn.polyhaven.com/asset_img/thumbs/x%20y.png?width=256")

    cats = dict(ph.categories(items))
    check("categories: counted", cats["outdoor"] == 7 and cats["indoor"] == 1 and cats["pure skies"] == 2, cats)
    order = [c for c, _n in ph.categories(items)]
    check("categories: collections last", all(c.startswith("collection:") for c in order[order.index(
        next(c for c in order if c.startswith("collection:"))):]), order)

    page, total = ph.filter_assets(items, "venice")
    check("filter: a word in the name", [a["id"] for a in page] == ["venice_sunset"] and total == 1, [a["id"] for a in page])
    page, total = ph.filter_assets(items, "KLOOFENDAL cloudy")
    check("filter: every word, any case", total == 2)
    page, total = ph.filter_assets(items, "majboroda", "indoor")
    check("filter: author + category", [a["id"] for a in page] == ["brown_photostudio_02"], [a["id"] for a in page])
    page, total = ph.filter_assets(items, "", "pure skies")
    check("filter: the pure skies", total == 2 and all(a["sky_only"] for a in page))
    page, total = ph.filter_assets(items, "", "", offset=2, limit=3)
    check("filter: a page", total == 8 and [a["id"] for a in page] == ids[2:5])
    check("filter: nothing", ph.filter_assets(items, "no such thing")[1] == 0)

    # ---- the cache
    cache = str(tmp / "cache" / ph.CACHE_NAME)
    calls = []

    def recorded(url):
        calls.append(url)
        return RAW
    lst, note = ph.load_list(cache, fetch=recorded, now=lambda: 1000.0)
    check("cache: first call fetches the list", calls == ["https://api.polyhaven.com/assets?t=hdris"] and len(lst) == 8
          and "fetched" in note, (calls, note))
    saved = json.loads(Path(cache).read_text(encoding="utf-8"))
    check("cache: written with its time stamp", saved["fetched_at"] == 1000.0 and saved["assets"] == RAW
          and not Path(cache + ".part").exists())
    lst, note = ph.load_list(cache, fetch=no_network, now=lambda: 1000.0 + 3600)
    check("cache: fresh, no request", len(lst) == 8 and "cached 1.0 h ago" in note, note)
    lst, note = ph.load_list(cache, fetch=recorded, now=lambda: 1000.0 + ph.LIST_TTL_S + 1)
    check("cache: stale, fetched again", len(calls) == 2 and "fetched" in note)
    lst, note = ph.load_list(cache, fetch=offline, now=lambda: 1000.0 + 10 * ph.LIST_TTL_S)
    check("cache: stale and offline, the old list with a note", len(lst) == 8 and "unreachable" in note
          and "no route to host" in note, note)
    lst, note = ph.load_list(cache, fetch=recorded, now=lambda: 1000.0 + 60, refresh=True)
    check("cache: refresh asks again even when fresh", len(calls) == 3)
    try:
        ph.load_list(str(tmp / "none" / ph.CACHE_NAME), fetch=offline)
        check("offline with no cache: one clear error", False)
    except ph.PolyHavenError as e:
        check("offline with no cache: one clear error", "unreachable" in str(e) and "Nothing was changed" in str(e), str(e))
    Path(cache).write_text("{broken", encoding="utf-8")
    lst, note = ph.load_list(cache, fetch=recorded, now=lambda: 5.0)
    check("cache: a broken file is fetched again", len(lst) == 8 and len(calls) == 4)

    # ---- the download plan
    dest = str(tmp / "proj" / "WebShip" / "hdri")
    p = ph.download_plan("kloofendal_48d_partly_cloudy_puresky", FILES, "2k", dest)
    check("plan: the 2k .hdr, its size and md5", p["url"].endswith("/hdr/2k/kloofendal_48d_partly_cloudy_puresky_2k.hdr")
          and p["size"] == 5451493 and p["md5"] == "2eba3a4d7eeb23cbfbeca364c97e7980" and p["res"] == "2k"
          and p["file"] == "kloofendal_48d_partly_cloudy_puresky_2k.hdr" and not p["note"], p)
    check("plan: never the .exr", all(ph.download_plan("x", FILES, r, dest)["url"].endswith(".hdr") for r in ph.RESOLUTIONS))
    check("plan: 1k and 4k", ph.download_plan("x", FILES, "1k", dest)["size"] == 1435119
          and ph.download_plan("x", FILES, "4k", dest)["size"] == 20674857)
    no4k = {"hdri": {r: v for r, v in FILES["hdri"].items() if r in ("1k", "2k")}}
    p4 = ph.download_plan("x", no4k, "4k", dest)
    check("plan: a missing 4k falls back to the next lower, with a note", p4["res"] == "2k" and "no 4k" in p4["note"], p4)
    only8 = {"hdri": {"8k": FILES["hdri"]["8k"]}}
    check("plan: nothing lower, the smallest it has", ph.download_plan("x", only8, "1k", dest)["res"] == "8k")
    for bad, label in (({"hdri": {}}, "no .hdr"), ({"tonemapped": {}}, "no hdri key")):
        try:
            ph.download_plan("x", bad, "2k", dest)
            check(f"plan: {label} is an error", False)
        except ph.PolyHavenError as e:
            check(f"plan: {label} is an error", "no .hdr" in str(e), str(e))
    try:
        ph.download_plan("x", FILES, "8k", dest)
        check("plan: only 1k / 2k / 4k", False)
    except ph.PolyHavenError:
        check("plan: only 1k / 2k / 4k", True)

    # ---- the download
    body = b"#?RADIANCE\n" + bytes(range(256)) * 600
    good = {"url": "https://dl.example/x_2k.hdr", "size": len(body), "md5": hashlib.md5(body).hexdigest(), "res": "2k",
            "path": str(Path(dest) / "x_2k.hdr"), "file": "x_2k.hdr", "note": ""}
    seen = []

    def opener_of(data):
        def opener(url):
            seen.append(url)
            return io.BytesIO(data)
        return opener
    prog = []
    path = ph.download(good, opener=opener_of(body), progress=lambda d, t: prog.append((d, t)))
    check("download: written, size and md5 checked", Path(path).read_bytes() == body and not Path(path + ".part").exists()
          and prog[-1] == (len(body), len(body)), prog[-1:])
    ph.download(good, opener=no_network)
    check("download: a verified file already there is not downloaded again", seen == [good["url"]])
    for data, what in ((body[:-10], "short"), (body[:-1] + b"X", "corrupt")):
        bad = dict(good, path=str(Path(dest) / f"{what}.hdr"), file=f"{what}.hdr")
        try:
            ph.download(bad, opener=opener_of(data))
            check(f"download: {what} file refused", False)
        except ph.PolyHavenError as e:
            check(f"download: {what} file refused, nothing left behind", "Nothing was changed" in str(e)
                  and not Path(bad["path"]).exists() and not Path(bad["path"] + ".part").exists(), str(e))

    def cut(url):
        class R(io.BytesIO):
            def read(self, n=-1):
                raise urllib.error.URLError("connection reset")
        return R(b"")
    try:
        ph.download(dict(good, path=str(Path(dest) / "cut.hdr")), opener=cut)
        check("download: a cut connection is one error", False)
    except ph.PolyHavenError as e:
        check("download: a cut connection is one error", "connection reset" in str(e) and
              not Path(dest, "cut.hdr.part").exists(), str(e))

    # ---- the credit and the intake record
    a = ph.find(items, "venice_sunset")
    c = ph.credit(a)
    check("credit: name, authors, CC0, page", c["licence"] == "CC0" and c["url"] == "https://polyhaven.com/a/venice_sunset"
          and c["author"] == ", ".join(a["authors"]) and c["source"] == "polyhaven", c)
    cpath = tmp / "proj" / "WebShip" / "credits.json"
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(json.dumps({"credits": [{"name": "Chair", "author": "Ada", "licence": "CC BY", "count": 2}]}),
                     encoding="utf-8")
    ph.write_credit(str(cpath), c)
    ph.write_credit(str(cpath), ph.credit(ph.find(items, "abandoned_parking")))
    got = json.loads(cpath.read_text(encoding="utf-8"))["credits"]
    check("credit: the Sketchfab entries kept, one Poly Haven sky", [x["name"] for x in got] ==
          ["Chair", "Abandoned Parking (HDRI)"], [x["name"] for x in got])
    uds = tmp / "s.udatasmith"
    uds.write_text('<DatasmithUnrealScene><MetaData reference="Actor.a"><KeyValueProperty name="name_" val="Lamp"/>'
                   '<KeyValueProperty name="author_" val="Bob"/><KeyValueProperty name="license-slug_" val="cc_by"/>'
                   '</MetaData></DatasmithUnrealScene>', encoding="utf-8")
    n = credits.write(uds, cpath)
    got = json.loads(cpath.read_text(encoding="utf-8"))["credits"]
    check("credits.write (the intake's Sketchfab rewrite) keeps the sky's credit", n == 2 and
          [x["name"] for x in got] == ["Lamp", "Abandoned Parking (HDRI)"], [x["name"] for x in got])
    rec = ph.intake_record(a, good, "WebShip/hdri/x_2k.hdr")
    check("intake record", rec == {"id": "venice_sunset", "name": "Venice Sunset", "res": "2k", "sky_only": False,
                                   "url": "https://polyhaven.com/a/venice_sunset", "hdri": "WebShip/hdri/x_2k.hdr"}, rec)

    # ---- the plan's guards: the id becomes a file name and the URL is fetched
    bad_host = {"hdri": {"2k": {"hdr": {"url": "https://evil.example/x_2k.hdr", "size": 1, "md5": ""}}}}
    plain_http = {"hdri": {"2k": {"hdr": {"url": "http://dl.polyhaven.org/x_2k.hdr", "size": 1, "md5": ""}}}}
    ok_host = {"hdri": {"2k": {"hdr": {"url": "https://dl.polyhaven.org/x_2k.hdr", "size": 1, "md5": ""}}}}
    def refused(aid, files):
        try:
            ph.download_plan(aid, files, "2k", dest)
            return False
        except ph.PolyHavenError:
            return True
    check("plan: a file off Poly Haven's hosts is refused", refused("x", bad_host) and refused("x", plain_http))
    check("plan: an id that is not a plain name is refused", refused("../../x", ok_host) and refused("a b", ok_host))
    check("plan: a Poly Haven host is accepted", not refused("x_y-1", ok_host))

    # ---- the gallery (no socket): list, choose, the job, finish
    proj = tmp / "gproj"
    hdr_body = body
    files_for = {"hdri": {"2k": {"hdr": {"url": "https://dl.polyhaven.org/v_2k.hdr", "size": len(hdr_body),
                                         "md5": hashlib.md5(hdr_body).hexdigest()}}}}

    def gfetch(url):
        return RAW if url.endswith("/assets?t=hdris") else files_for
    sides = []
    g = phg.Gallery(str(proj), str(tmp / "gcache"), fetch=gfetch, opener=opener_of(hdr_body), sidecar=sides.append)
    r = g.api_list("venice")
    check("gallery list: filtered, categories, resolutions", r["total"] == 1 and r["items"][0]["id"] == "venice_sunset"
          and r["default_res"] == "2k" and r["resolutions"] == ["1k", "2k", "4k"] and r["categories"], r.get("error"))
    check("gallery: an unknown id is refused", "error" in g.choose("nope", "2k"))
    check("gallery: an unknown resolution is refused", "error" in g.choose("venice_sunset", "16k"))
    r = g.choose("venice_sunset", "4k", wait=True)
    item = g.ready.get_nowait()
    check("gallery: the 4k missing, the 2k downloaded, sun found, credit written",
          r.get("ok") and item["plan"]["res"] == "2k" and Path(item["path"]).is_file() and sides == [item["path"]]
          and item["rel"] == "WebShip/hdri/venice_sunset_2k.hdr" and item["record"]["hdri"] == item["rel"]
          and json.loads((proj / "WebShip" / "credits.json").read_text(encoding="utf-8"))["credits"][0]["source"]
          == "polyhaven", (r, item.get("rel")))
    st = g.status()
    check("gallery: waits for the editor (applying) and says the fallback", st["state"] == "applying" and "no 4k" in
          st["message"], st)
    check("gallery: one job at a time", "error" in g.choose("venice_sunset", "2k"))
    g.finish(item["seq"] + 1, True, "stale")
    check("gallery: a stale answer is ignored", g.status()["state"] == "applying")
    g.finish(item["seq"], True, "applied")
    check("gallery: done", g.status() == {**st, "state": "done", "message": "applied"})

    def bad_side(path):
        raise RuntimeError("cannot find the sun in v.hdr")
    g2 = phg.Gallery(str(tmp / "g2"), str(tmp / "gcache"), fetch=gfetch, opener=opener_of(hdr_body), sidecar=bad_side)
    g2.api_list()
    g2.choose("venice_sunset", "2k", wait=True)
    check("gallery: a file with no sun is one error, nothing queued", g2.status()["state"] == "error"
          and "cannot find the sun" in g2.status()["message"] and g2.ready.empty()
          and not (tmp / "g2" / "WebShip" / "credits.json").exists(), g2.status())
    g3 = phg.Gallery(str(tmp / "g3"), str(tmp / "none3"), fetch=offline)
    check("gallery: offline with no cache, the page gets the message", "unreachable" in g3.api_list().get("error", ""))

    # ---- the server on 127.0.0.1, with the token
    srv = phg.Server(g)
    try:
        def get(path):
            with urllib.request.urlopen(srv.url.rstrip("/") + path, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        code, page = get("/")
        check("server: the page, on 127.0.0.1", code == 200 and srv.url.startswith("http://127.0.0.1:")
              and "Poly Haven HDRIs" in page and f"'/{g.token}'" in page)
        code, body_ = get("/api/list?q=dusk&limit=5")
        check("server: the list", code == 200 and json.loads(body_)["items"][0]["id"] == "qwantani_dusk_2_puresky")
        code, body_ = get("/api/status")
        check("server: the status", json.loads(body_)["state"] == "done")
        req = urllib.request.Request(srv.url + "api/choose", data=json.dumps({"id": "nope", "res": "2k"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            check("server: choose answers in JSON", "error" in json.loads(resp.read().decode("utf-8")))
        base = srv.url.split(g.token)[0]
        try:
            urllib.request.urlopen(base + "wrongtoken/api/status", timeout=5)
            check("server: a path without the token is refused", False)
        except urllib.error.HTTPError as e:
            check("server: a path without the token is refused", e.code == 404)
    finally:
        srv.stop()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("PASS" if not failures else "FAIL " + ", ".join(failures))
sys.exit(1 if failures else 0)
