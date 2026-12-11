# -*- coding: utf-8 -*-
"""The Pirate Bay provider (apibay.org JSON API, the one thepiratebay.org itself uses).

q.php?q=<query>&cat=<top category>    search, up to 100 results, no paging
precompiled/data_top100_<cat>.json    top 100 of a category (also _48h_<cat>, _recent)
f.php?id=<id>                         file names and sizes, in torrent order (index == oindex);
                                      old torrents answer "Filelist not found"
t.php?id=<id>                         description and IMDb id
Torrents come as info hashes. When the file list is missing, or the exact paths are needed
(books are downloaded to disk), the .torrent is taken from the itorrents.org cache.
"""
import html
import re
import urllib.parse

from .. import net
from ..bencode import torrent_info
from .base import AUDIO, BOOK, VIDEO, Provider, file_kind

DEFAULT_URL = "https://apibay.org"
TORRENT_CACHE = "https://itorrents.org/torrent/%s.torrent"
TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://open.demonii.com:1337/announce",
)

# id -> (title, kind, precompiled list)
CATEGORIES = [
    ("movies_hd_48h", "Филми HD – най-сваляни за 48 часа", VIDEO, "top100_48h_207"),
    ("movies_hd", "Филми HD – най-сваляни", VIDEO, "top100_207"),
    ("movies_uhd", "Филми 4K – най-сваляни", VIDEO, "top100_211"),
    ("movies", "Филми – най-сваляни", VIDEO, "top100_201"),
    ("tv_hd_48h", "Сериали HD – най-сваляни за 48 часа", VIDEO, "top100_48h_208"),
    ("tv_hd", "Сериали HD – най-сваляни", VIDEO, "top100_208"),
    ("recent", "Най-нови видео качвания", VIDEO, "top100_recent"),
    ("music", "Музика – най-сваляна", AUDIO, "top100_101"),
    ("music_48h", "Музика – най-сваляна за 48 часа", AUDIO, "top100_48h_101"),
    ("audiobooks", "Аудиокниги – най-сваляни", AUDIO, "top100_102"),
    ("ebooks", "Е-книги – най-сваляни", BOOK, "top100_601"),
    ("comics", "Комикси – най-сваляни", BOOK, "top100_602"),
]
# search runs in one top category (subcategories are not accepted as a filter)
SEARCH_CATEGORY = {VIDEO: 200, AUDIO: 100, BOOK: 600}
# which results stay in a search of each kind (porn 5xx, software 3xx, games 4xx stay out)
WANTED = {
    VIDEO: ("201", "202", "205", "207", "208", "209", "211", "212", "299"),
    AUDIO: ("101", "102", "104", "199"),
    BOOK: ("601", "602", "102"),
}


def _kind_of(category):
    c = str(category)
    if c.startswith("1"):
        return AUDIO
    if c in ("601", "602"):
        return BOOK
    return VIDEO


class Tpb(Provider):
    id = "tpb"
    name = "The Pirate Bay"

    def __init__(self, base_url=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": c[2]} for c in CATEGORIES]

    def browse(self, cat_id, page=1):
        if page > 1:
            return [], False
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        data = net.get_json("%s/precompiled/data_%s.json" % (self.base, cat[3]))
        if cat_id == "recent":
            # the newest uploads of every kind: keep the films and series
            data = [t for t in data if str(t.get("category")) in WANTED[VIDEO]]
        return self._items(data, None), False

    def search(self, query, kind, page=1):
        if page > 1:
            return [], False
        # lower case: the same query from different people hits the same cached answer
        params = {"q": query.strip().lower(), "cat": SEARCH_CATEGORY[kind]}
        data = net.get_json(self.base + "/q.php", params)
        if kind == BOOK:
            # audiobooks sit under audio: one more request
            params["cat"] = 100
            data = list(data) + [t for t in net.get_json(self.base + "/q.php", params)
                                 if str(t.get("category")) == "102"]
        data = [t for t in data if str(t.get("category")) in WANTED[kind]]
        data.sort(key=lambda t: int(t.get("seeders") or 0), reverse=True)
        return self._items(data, kind), False

    def _items(self, data, kind):
        items = []
        for t in data:
            if str(t.get("id")) == "0" or not t.get("info_hash"):
                continue  # "No results returned"
            info = []
            if t.get("size"):
                info.append(_size(int(t["size"])))
            info.append("S:%s" % t.get("seeders", 0))
            title = html.unescape(t.get("name") or "").strip()
            items.append({
                # the hash and name ride along, so files() needs no extra lookup
                "id": "%s:%s:%s" % (t["id"], t["info_hash"], t.get("category", "")),
                "title": title,
                "kind": kind or _kind_of(t.get("category")),
                "plot": title,
                "thumb": "",
                "year": "",
                "info": "  ".join(info),
                "seeds": int(t.get("seeders") or 0),
                "leeches": int(t.get("leechers") or 0),
                "imdb": t.get("imdb") or "",
                "meta_title": False,  # keep the release name: there are many releases of one film
            })
        return items

    def files(self, item_id):
        tid, info_hash, category = (item_id.split(":") + ["", ""])[:3]
        details = {}
        try:
            details = net.get_json(self.base + "/t.php", {"id": tid})
        except Exception:
            pass
        name = html.unescape(details.get("name") or "")
        magnet = "magnet:?xt=urn:btih:%s&dn=%s%s" % (
            info_hash, urllib.parse.quote(name),
            "".join("&tr=" + urllib.parse.quote(tr, safe="") for tr in TRACKERS))

        entries, root, multi = None, "", True
        if _kind_of(category) != BOOK:
            entries = self._file_list(tid)
        if entries is None:
            # books need the real paths; old torrents have no list at apibay
            try:
                root, entries, multi = torrent_info(net.get(TORRENT_CACHE % info_hash.upper(), timeout=20))
            except Exception:
                entries = None
        files = []
        if entries is None:
            # nothing known about the files: Elementum picks the video itself
            files.append({"name": name, "size": int(details.get("size") or 0), "kind": _kind_of(category),
                          "oindex": None, "url": None, "format": ""})
        else:
            for index, (path, size) in enumerate(entries):
                kind = file_kind(path)
                if not kind or "/.____padding_file/" in "/" + path or "_____padding_file" in path:
                    continue
                f = {"name": path, "size": size, "kind": kind, "oindex": index, "url": None, "format": ""}
                if root:
                    f["path"] = (root + "/" + path) if multi else root
                files.append(f)
            files.sort(key=lambda x: _natural_key(x["name"]))
        plot = (details.get("descr") or "").replace("\r", "").strip()
        return {
            "torrent": magnet,
            "files": files,
            "thumb": "",
            "plot": plot[:3000],
            "imdb": details.get("imdb") or "",
            "name": root or name,
        }

    def _file_list(self, tid):
        """[(name, size)] in torrent order, or None when apibay has no list."""
        try:
            data = net.get_json(self.base + "/f.php", {"id": tid})
        except Exception:
            return None
        entries = []
        for f in data or []:
            names, sizes = f.get("name"), f.get("size")
            n = names[0] if isinstance(names, list) else (names or {}).get("0")
            s = sizes[0] if isinstance(sizes, list) else (sizes or {}).get("0")
            if not n or n == "Filelist not found":
                return None
            entries.append((n, int(s or 0)))
        return entries or None


def _size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.0f %s" % (n, unit) if unit in ("B", "KB") else "%.2f %s" % (n, unit)
        n /= 1024.0
    return "%.2f TB" % n


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
