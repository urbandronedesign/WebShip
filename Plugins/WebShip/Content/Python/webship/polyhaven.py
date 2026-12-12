"""Poly Haven HDRIs for the Lighting card (owner, 2026-12-12: "I want to be able to select HDRI Haven (Poly Haven) files
inside my plugin"), the pure half: no `unreal`, Tests/test_polyhaven.py runs it on recorded API answers, no network.

Poly Haven's public API (https://api.polyhaven.com): /assets?t=hdris (every HDRI: name, categories, tags, authors,
thumbnail_url, download_count; ~1 MB of JSON for ~1000 HDRIs), /files/<id> (per resolution and format: url, size, md5).
Every asset is CC0. Their terms ask API users for a descriptive User-Agent and to avoid needless load, so:

  the list      fetched at most every LIST_TTL_S (the API itself serves it with max-age 43200) into a cache file with
                its time stamp (load_list); unreachable: the cached list, however old, with a note; no cache: one error.
  the files     /files/<id> only for the HDRI chosen; the .hdr (Radiance, what hdri.import_cube and Tools/hdri_sun.py
                read; never the .exr) at 1k / 2k (default) / 4k into <Project>/WebShip/hdri/<id>_<res>.hdr, written to a
                .part file and renamed only when its size and md5 match the API's listing (download); a file already
                there with the right size and md5 is not downloaded again.
  the credit    credits.json (the viewer's Credits page, credits.py) gets one "polyhaven" entry for the sky: CC0 asks
                for none, but naming the photographer is the decent thing and costs nothing (write_credit).
  the intake    "hdri" = the file (project-relative, as tm_hdri stores its sky: a moved project keeps it) and
                "hdri_polyhaven" = {id, name, res, sky_only, url}: backdrop.decide reads sky_only (Poly Haven's
                "pure skies" category, or "puresky" in the id) to ground-project a photograph with a ground and not a
                sky-only image (intake_record).

The gallery page and its local server are webship/polyhaven_gallery.py; the panel wiring is panel.py.
"""

from __future__ import annotations

import hashlib
import json
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.polyhaven.com"
SITE = "https://polyhaven.com/a/"
THUMB = "https://cdn.polyhaven.com/asset_img/thumbs/{id}.png?width=256"
# generic and descriptive, no person or machine in it (their API terms ask for a unique User-Agent)
USER_AGENT = "WebShip-UE-plugin/1.0 (Unreal Editor HDRI picker)"
RESOLUTIONS = ("1k", "2k", "4k")
DEFAULT_RES = "2k"
LIST_TTL_S = 12 * 3600
TIMEOUT_S = 20.0
CACHE_NAME = "polyhaven_hdris.json"
SKY_ONLY_CATEGORY = "pure skies"
CHUNK = 1 << 16


class PolyHavenError(RuntimeError):
    """One clear sentence for the user; nothing was changed when it is raised."""


# ------------------------------------------------------------------------------------------------------- network
def fetch_json(url: str, timeout: float = TIMEOUT_S):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:       # noqa: S310 - fixed https host
        return json.loads(r.read().decode("utf-8"))


def open_stream(url: str, timeout: float = TIMEOUT_S):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)            # noqa: S310 - a URL from the API's own listing


def _why(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return str(e.reason)
    return f"{type(e).__name__}: {e}"


# ------------------------------------------------------------------------------------------------------- the list
def normalize(raw: dict) -> list[dict]:
    """/assets?t=hdris -> [{"id", "name", "categories", "tags", "authors", "thumb", "downloads", "sky_only", "max_res"}],
    most downloaded first (the gallery's first page is then the well-known ones). Entries that are not HDRIs (type 0) or
    are marked nsfw are left out."""
    out = []
    for aid, a in (raw or {}).items():
        if not isinstance(a, dict) or a.get("type", 0) != 0 or a.get("nsfw"):
            continue
        cats = [str(c) for c in a.get("categories") or []]
        authors = list((a.get("authors") or {}).keys()) if isinstance(a.get("authors"), dict) else []
        mr = a.get("max_resolution") or []
        out.append({"id": aid, "name": str(a.get("name") or aid), "categories": cats,
                    "tags": [str(t) for t in a.get("tags") or []], "authors": authors,
                    "thumb": a.get("thumbnail_url") or THUMB.format(id=urllib.parse.quote(aid)),
                    "downloads": int(a.get("download_count") or 0), "sky_only": is_sky_only(aid, cats),
                    "max_res": f"{int(mr[0]) // 1024}k" if mr else ""})
    out.sort(key=lambda x: (-x["downloads"], x["name"].lower()))
    return out


def is_sky_only(asset_id: str, categories=()) -> bool:
    """Poly Haven files a sky-only image under "pure skies" and names it ..._puresky: no ground in its lower half."""
    return SKY_ONLY_CATEGORY in [c.lower() for c in categories or ()] or "puresky" in str(asset_id).lower()


def categories(items: list[dict]) -> list[tuple]:
    """[(category, count)], most used first; Poly Haven's "collection: ..." groupings last."""
    n: dict = {}
    for a in items:
        for c in a["categories"]:
            n[c] = n.get(c, 0) + 1
    return sorted(n.items(), key=lambda kv: (kv[0].startswith("collection:"), -kv[1], kv[0]))


def filter_assets(items: list[dict], query: str = "", category: str = "", offset: int = 0,
                  limit: int | None = None) -> tuple:
    """(the page, the total match count): every word of `query` in the id, name, tags, categories or authors (any case),
    and `category` among the categories ("" = all). Order kept (most downloaded first)."""
    words = [w for w in str(query or "").lower().split() if w]
    cat = str(category or "").strip().lower()
    hits = []
    for a in items:
        if cat and cat not in (c.lower() for c in a["categories"]):
            continue
        hay = " ".join([a["id"], a["name"], *a["tags"], *a["categories"], *a["authors"]]).lower()
        if all(w in hay for w in words):
            hits.append(a)
    offset = max(0, int(offset or 0))
    return (hits[offset:] if limit is None else hits[offset:offset + int(limit)]), len(hits)


def load_list(cache_path: str, fetch=fetch_json, now=time.time, ttl: float = LIST_TTL_S, refresh: bool = False) -> tuple:
    """(the normalized list, note). The cache file {"fetched_at": epoch s, "assets": the API's answer} is used while it
    is younger than ttl (refresh: not); otherwise the API, cached again. The API unreachable: the cache, however old,
    and the note says from when; no cache either: PolyHavenError."""
    cached = None
    try:
        with open(cache_path, encoding="utf-8") as f:
            cached = json.load(f)
        if not isinstance(cached, dict) or not isinstance(cached.get("assets"), dict):
            cached = None
    except (OSError, ValueError):
        cached = None
    age = None if cached is None else now() - float(cached.get("fetched_at") or 0)
    if cached is not None and not refresh and 0 <= age < ttl:
        return normalize(cached["assets"]), f"Poly Haven list cached {age / 3600:.1f} h ago"
    try:
        raw = fetch(f"{API}/assets?t=hdris")
        if not isinstance(raw, dict) or not raw:
            raise ValueError("not an asset list")
    except Exception as e:  # noqa: BLE001 - any network or format failure: the cache, else one message
        if cached is not None:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(cached.get("fetched_at") or 0)))
            return normalize(cached["assets"]), f"Poly Haven unreachable ({_why(e)}): the list cached on {when}"
        raise PolyHavenError(f"Poly Haven is unreachable ({_why(e)}) and no list is cached yet: check the network "
                             "and try again. Nothing was changed.") from e
    os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
    tmp = cache_path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"fetched_at": now(), "assets": raw}, f)
    os.replace(tmp, cache_path)
    return normalize(raw), "Poly Haven list fetched now"


# ------------------------------------------------------------------------------------------------------- the file
def download_plan(asset_id: str, files: dict, res: str, dest_dir: str) -> dict:
    """/files/<id> -> {"url", "size", "md5", "res", "path", "note"}: the .hdr at `res`, or the nearest LOWER resolution
    the asset has (then the note says so), else the smallest it has. PolyHavenError when it lists no .hdr."""
    if res not in RESOLUTIONS:
        raise PolyHavenError(f"Resolution {res!r} is not one of {', '.join(RESOLUTIONS)}.")
    hdri = (files or {}).get("hdri") if isinstance(files, dict) else None
    avail = {r: v["hdr"] for r, v in (hdri or {}).items()
             if isinstance(v, dict) and isinstance(v.get("hdr"), dict) and v["hdr"].get("url")}
    if not avail:
        raise PolyHavenError(f"Poly Haven lists no .hdr file for {asset_id}. Nothing was changed.")

    def k(r):
        try:
            return int(str(r).rstrip("k"))
        except ValueError:
            return 10 ** 6
    want = k(res)
    lower = sorted((r for r in avail if k(r) <= want), key=k)
    got = lower[-1] if lower else min(avail, key=k)
    f = avail[got]
    # defence in depth: the id becomes a file name and the URL is fetched, so both must look like Poly Haven's own
    # (ids are lower-case words with underscores; files come from its https hosts), whatever the listing says
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,120}", str(asset_id)):
        raise PolyHavenError(f"{asset_id!r} is not a Poly Haven id. Nothing was changed.")
    host = (urllib.parse.urlsplit(f["url"]).hostname or "").lower()
    if not f["url"].startswith("https://") or not (host == "polyhaven.org" or host.endswith(".polyhaven.org")
                                                   or host == "polyhaven.com" or host.endswith(".polyhaven.com")):
        raise PolyHavenError(f"The file for {asset_id} is not on Poly Haven's servers ({host}). Nothing was changed.")
    note = "" if got == res else f"{asset_id} has no {res} .hdr: {got} instead"
    name = f"{asset_id}_{got}.hdr"
    return {"url": f["url"], "size": int(f.get("size") or 0), "md5": str(f.get("md5") or "").lower(), "res": got,
            "path": os.path.join(dest_dir, name), "file": name, "note": note}


def _md5(path: str) -> str:
    h = hashlib.md5()                    # noqa: S324 - the API's checksum, integrity only
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def have(plan: dict) -> bool:
    """The file is already there, with the listed size and md5 (no second download)."""
    p = plan["path"]
    return os.path.isfile(p) and (not plan["size"] or os.path.getsize(p) == plan["size"]) and \
        (not plan["md5"] or _md5(p) == plan["md5"])


def download(plan: dict, opener=open_stream, progress=None) -> str:
    """Download plan["url"] to plan["path"] through a .part file, checking the size and md5 the API listed; the file is
    renamed into place only when both match, so a failed or cut download leaves nothing behind. progress(done, total)
    is called per chunk. Returns the path; PolyHavenError says why it failed."""
    if have(plan):
        return plan["path"]
    os.makedirs(os.path.dirname(plan["path"]) or ".", exist_ok=True)
    part = plan["path"] + ".part"
    h, done = hashlib.md5(), 0           # noqa: S324
    try:
        with opener(plan["url"]) as r, open(part, "wb") as out:
            while True:
                b = r.read(CHUNK)
                if not b:
                    break
                out.write(b)
                h.update(b)
                done += len(b)
                if progress:
                    progress(done, plan["size"])
    except Exception as e:  # noqa: BLE001
        _rm(part)
        raise PolyHavenError(f"The download of {plan['file']} failed ({_why(e)}). Nothing was changed.") from e
    if plan["size"] and done != plan["size"]:
        _rm(part)
        raise PolyHavenError(f"{plan['file']}: {done} bytes received, Poly Haven lists {plan['size']}. Nothing was changed.")
    if plan["md5"] and h.hexdigest() != plan["md5"]:
        _rm(part)
        raise PolyHavenError(f"{plan['file']}: the checksum does not match Poly Haven's listing (md5 {h.hexdigest()} "
                             f"vs {plan['md5']}). Nothing was changed.")
    os.replace(part, plan["path"])
    return plan["path"]


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------------- the record
def find(items: list[dict], asset_id: str) -> dict | None:
    return next((a for a in items if a["id"] == asset_id), None)


def intake_record(asset: dict, plan: dict, rel_path: str) -> dict:
    """intake "lighting" "hdri_polyhaven" (panel_lighting.plan writes it beside "hdri" = rel_path)."""
    return {"id": asset["id"], "name": asset["name"], "res": plan["res"], "sky_only": bool(asset["sky_only"]),
            "url": SITE + asset["id"], "hdri": rel_path}


def credit(asset: dict) -> dict:
    """The credits.json entry (credits.py's shape, plus "source" so a Sketchfab rewrite keeps it)."""
    return {"name": f"{asset['name']} (HDRI)", "author": ", ".join(asset["authors"]) or "Poly Haven",
            "licence": "CC0", "slug": "cc0", "url": SITE + asset["id"], "count": 1, "source": "polyhaven"}


def write_credit(credits_path: str, entry: dict) -> None:
    """Put the sky's credit in credits.json, replacing an earlier Poly Haven sky's (one sky at a time) and keeping
    every other entry (the Sketchfab props)."""
    data = {"credits": []}
    try:
        with open(credits_path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("credits"), list):
            data = {"credits": []}
    except (OSError, ValueError):
        pass
    data["credits"] = [c for c in data["credits"] if not (isinstance(c, dict) and c.get("source") == "polyhaven")]
    data["credits"].append(entry)
    os.makedirs(os.path.dirname(credits_path) or ".", exist_ok=True)
    with open(credits_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
