# -*- coding: utf-8 -*-
"""YTS provider (movies, JSON API).

list_movies.json   catalog, sorting, genres and search (also by IMDb id)
movie_details.json one movie with its torrents (one per quality / source)
Every torrent holds a single video, so Elementum picks the file itself (no oindex).
"""
import urllib.parse

from .. import net
from .base import VIDEO, Provider

DEFAULT_URL = "https://movies-api.accel.li/api/v2/"
PAGE_SIZE = 40
TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://exodus.desync.com:6969/announce",
)

# id -> (title, sort_by, genre)
CATEGORIES = [
    ("new", "Нови", "date_added", None),
    ("popular", "Най-сваляни", "download_count", None),
    ("rating", "Най-високо оценени", "rating", None),
    ("action", "Екшън", "date_added", "action"),
    ("comedy", "Комедия", "date_added", "comedy"),
    ("drama", "Драма", "date_added", "drama"),
    ("thriller", "Трилър", "date_added", "thriller"),
    ("crime", "Криминални", "date_added", "crime"),
    ("horror", "Ужаси", "date_added", "horror"),
    ("sci-fi", "Фантастика", "date_added", "sci-fi"),
    ("fantasy", "Фентъзи", "date_added", "fantasy"),
    ("animation", "Анимация", "date_added", "animation"),
    ("family", "Семейни", "date_added", "family"),
    ("romance", "Романтични", "date_added", "romance"),
    ("documentary", "Документални", "date_added", "documentary"),
]
SOURCE_NAME = {"bluray": "BluRay", "web": "WEBRip"}


class Yts(Provider):
    id = "yts"
    name = "YTS (филми)"
    kinds = (VIDEO,)

    def __init__(self, base_url=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/") + "/"
        if not self.base.startswith("http"):
            self.base = "https://" + self.base

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": VIDEO} for c in CATEGORIES]

    def _list(self, page, **params):
        params.update({"limit": PAGE_SIZE, "page": page})
        data = net.get_json(self.base + "list_movies.json", params).get("data") or {}
        items = []
        for m in data.get("movies") or []:
            qualities = sorted(set(t.get("quality", "") for t in m.get("torrents") or []))
            info = []
            if m.get("rating"):
                info.append("★ %s" % m["rating"])
            if qualities:
                info.append(" ".join(qualities))
            items.append({
                "id": str(m["id"]),
                "title": m.get("title_english") or m.get("title") or "",
                "kind": VIDEO,
                "plot": m.get("summary") or m.get("description_full") or "",
                "thumb": m.get("medium_cover_image") or "",
                "year": str(m.get("year") or ""),
                "info": "  ".join(info),
                "imdb": m.get("imdb_code") or "",
            })
        has_more = page * PAGE_SIZE < (data.get("movie_count") or 0)
        return items, has_more

    def browse(self, cat_id, page=1):
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        params = {"sort_by": cat[2]}
        if cat[3]:
            params["genre"] = cat[3]
        return self._list(page, **params)

    def search(self, query, kind, page=1):
        if kind != VIDEO:
            return [], False
        return self._list(page, query_term=query, sort_by="download_count")

    def files(self, item_id):
        m = net.get_json(self.base + "movie_details.json", {"movie_id": item_id})["data"]["movie"]
        title = m.get("title_english") or m.get("title") or ""
        dotted = ".".join(title.replace(":", "").replace("'", "").split())
        files = []
        for t in sorted(m.get("torrents") or [], key=lambda t: (-int(t.get("size_bytes") or 0))):
            source = SOURCE_NAME.get(t.get("type", ""), t.get("type", "").upper())
            # what YTS calls its files; the subtitle search reads the release from it
            name = "%s.%s.%s.%s.%s-YTS" % (dotted, m.get("year", ""), t.get("quality", ""), source,
                                          t.get("video_codec") or "x264")
            magnet = "magnet:?xt=urn:btih:%s&dn=%s%s" % (
                t["hash"], urllib.parse.quote(name),
                "".join("&tr=" + urllib.parse.quote(tr, safe="") for tr in TRACKERS))
            files.append({
                "name": name,
                "size": int(t.get("size_bytes") or 0),
                "kind": VIDEO,
                "oindex": None,
                "url": None,
                "torrent": magnet,
                "format": "%s %s  S:%s" % (t.get("quality", ""), source, t.get("seeds", 0)),
            })
        return {
            "torrent": None,
            "files": files,
            "imdb": m.get("imdb_code") or "",
            "thumb": m.get("large_cover_image") or m.get("medium_cover_image") or "",
            "plot": m.get("description_full") or "",
            "name": "",
        }
