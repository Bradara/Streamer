# -*- coding: utf-8 -*-
"""EZTV provider (TV episodes, JSON API).

api/get-torrents?page=N            newest episode torrents
api/get-torrents?imdb_id=<digits>  all torrents of one show
The API has no search by name: shows are found through IMDb's public title suggestions.
Torrents come as magnets with the video file name; Elementum picks the file (no oindex).

Item ids:
    show:tt1234567        -> seasons (folders)
    season:tt1234567:4    -> episode torrents of season 4
    t:<json>              -> one torrent from the newest list
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse

from .. import net
from ..subtitles.release import season_episode
from .base import VIDEO, Provider

DEFAULT_URL = "https://eztvx.to/api/"
SUGGEST_URL = "https://v2.sg.media-imdb.com/suggestion/%s/%s.json"
PAGE_SIZE = 50
SHOW_PAGE = 100
MAX_SHOW_PAGES = 30
CACHE_SECONDS = 30 * 60


def _tt(imdb_digits):
    try:
        return "tt%07d" % int(imdb_digits)
    except (TypeError, ValueError):
        return ""


class Eztv(Provider):
    id = "eztv"
    name = "EZTV (сериали)"
    kinds = (VIDEO,)

    def __init__(self, base_url=None, cache_dir=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/") + "/"
        if not self.base.startswith("http"):
            self.base = "https://" + self.base
        self.cache_dir = cache_dir

    def categories(self):
        return [{"id": "latest", "title": "Нови епизоди", "kind": VIDEO}]

    def browse(self, cat_id, page=1):
        data = net.get_json(self.base + "get-torrents", {"limit": PAGE_SIZE, "page": page})
        items = []
        for t in data.get("torrents") or []:
            items.append({
                "id": "t:" + json.dumps({k: t.get(k) for k in (
                    "filename", "magnet_url", "size_bytes", "imdb_id", "seeds", "title")}),
                "title": _clean_title(t.get("title", "")),
                "kind": VIDEO,
                "plot": t.get("filename") or "",
                "thumb": _thumb(t),
                "year": "",
                "info": "S:%s" % t.get("seeds", 0),
                "seeds": int(t.get("seeds") or 0),
                "leeches": int(t.get("peers") or 0),
                "imdb": _tt(t.get("imdb_id")),
                "meta_title": False,  # an episode: keep its name, the plot holds the file name
            })
        has_more = page * PAGE_SIZE < (data.get("torrents_count") or 0)
        return items, has_more

    def search(self, query, kind, page=1):
        if kind != VIDEO or page > 1:
            return [], False
        q = re.sub(r"[^\w ]+", " ", query.lower()).strip()
        if not q:
            return [], False
        try:
            data = net.get_json(SUGGEST_URL % (urllib.parse.quote(q[0]), urllib.parse.quote(q.replace(" ", "_"))))
        except urllib.error.HTTPError as e:
            if e.code == 404:  # IMDb answers 404 when nothing matches (e.g. a Cyrillic query)
                return [], False
            raise
        items = []
        for s in data.get("d") or []:
            if s.get("qid") not in ("tvSeries", "tvMiniSeries"):
                continue
            items.append({
                "id": "show:" + s["id"],
                "title": s.get("l", ""),
                "kind": VIDEO,
                "plot": s.get("s", ""),  # main actors
                "thumb": (s.get("i") or {}).get("imageUrl", ""),
                "year": str(s.get("y") or ""),
                "info": "",
                "imdb": s["id"],
            })
        return items, False

    # ---------------------------------------------------------- one show

    def _show_torrents(self, imdb):
        cache = os.path.join(self.cache_dir, "eztv_%s.json" % imdb) if self.cache_dir else None
        if cache and os.path.exists(cache) and time.time() - os.path.getmtime(cache) < CACHE_SECONDS:
            with open(cache, encoding="utf-8") as fh:
                return json.load(fh)
        torrents = []
        for page in range(1, MAX_SHOW_PAGES + 1):
            data = net.get_json(self.base + "get-torrents",
                                {"imdb_id": imdb[2:], "limit": SHOW_PAGE, "page": page})
            batch = data.get("torrents") or []
            torrents.extend(batch)
            if len(batch) < SHOW_PAGE or len(torrents) >= (data.get("torrents_count") or 0):
                break
        if cache:
            if not os.path.isdir(self.cache_dir):
                os.makedirs(self.cache_dir)
            with open(cache, "w", encoding="utf-8") as fh:
                json.dump(torrents, fh)
        return torrents

    def files(self, item_id):
        if item_id.startswith("t:"):
            t = json.loads(item_id[2:])
            return {"torrent": None, "files": [_file(t)], "imdb": _tt(t.get("imdb_id")), "name": ""}

        if item_id.startswith("show:"):
            imdb = item_id[5:]
            seasons = {}
            for t in self._show_torrents(imdb):
                s = _int(t.get("season"))
                seasons[s] = seasons.get(s, 0) + 1
            items = [{
                "id": "season:%s:%d" % (imdb, s),
                "title": ("Сезон %d" % s) if s else "Други",
                "kind": VIDEO, "plot": "", "thumb": "", "year": "",
                "info": "%d торента" % n,
                "imdb": imdb, "meta_title": False,
            } for s, n in sorted(seasons.items(), reverse=True)]
            return {"items": items}

        _, imdb, season = item_id.split(":")
        season = int(season)
        wanted = [t for t in self._show_torrents(imdb) if _int(t.get("season")) == season]
        # by episode (season packs and specials first), then most seeded first
        wanted.sort(key=lambda t: (_int(t.get("episode")), -_int(t.get("seeds"))))
        return {"torrent": None, "files": [_file(t) for t in wanted], "imdb": imdb, "name": ""}


def _file(t):
    # a season pack has no episode in its name (episode 0 alone is also used for specials)
    pack = season_episode(t.get("filename") or t.get("title") or "")[1] is None
    return {
        "name": t.get("filename") or t.get("title") or "",
        "size": _int(t.get("size_bytes")),
        "kind": VIDEO,
        "oindex": None,
        "url": None,
        "torrent": t.get("magnet_url") or "",
        "format": "%sS:%s" % ("пълен сезон  " if pack else "", t.get("seeds", 0)),
    }


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _clean_title(title):
    return re.sub(r"\s+EZTV$", "", title or "").strip()


def _thumb(t):
    url = t.get("small_screenshot") or ""
    return ("https:" + url) if url.startswith("//") else url
