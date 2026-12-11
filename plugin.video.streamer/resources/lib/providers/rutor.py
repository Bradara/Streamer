# -*- coding: utf-8 -*-
"""rutor.info provider (HTML scraping).

Listing:  /browse/<page0>/<category>/0/<sort>
Search:   /search/<page0>/<category>/000/<sort>/<query>
Details:  /torrent/<id>          (poster, description, magnet)
Torrent:  d.<host>/download/<id> (parsed for the exact file list and indexes)
Sort 0 = newest first, 2 = most seeders first.
"""
import html
import re
import urllib.parse

from .. import net
from ..bencode import torrent_info
from .base import AUDIO, BOOK, VIDEO, Provider, file_kind

DEFAULT_URL = "http://rutor.info"
SORT_NEW, SORT_SEEDS = 0, 2

# id -> (title, kind, rutor category, sort)
CATEGORIES = [
    ("new_foreign", "Чужди филми – нови", VIDEO, 1, SORT_NEW),
    ("top_foreign", "Чужди филми – най-гледани", VIDEO, 1, SORT_SEEDS),
    ("ru_films", "Руски филми", VIDEO, 5, SORT_NEW),
    ("foreign_series", "Чужди сериали", VIDEO, 4, SORT_NEW),
    ("ru_series", "Руски сериали", VIDEO, 16, SORT_NEW),
    ("cartoons", "Анимация", VIDEO, 7, SORT_NEW),
    ("anime", "Аниме", VIDEO, 10, SORT_NEW),
    ("docs", "Документални / научно-популярни", VIDEO, 12, SORT_NEW),
    ("tv", "Телевизия", VIDEO, 6, SORT_NEW),
    ("sport", "Спорт и здраве", VIDEO, 13, SORT_NEW),
    ("humor", "Хумор", VIDEO, 15, SORT_NEW),
    ("music_new", "Музика – нова", AUDIO, 2, SORT_NEW),
    ("music_top", "Музика – най-сваляна", AUDIO, 2, SORT_SEEDS),
    ("books_new", "Книги и аудиокниги – нови", BOOK, 11, SORT_NEW),
    ("books_top", "Книги и аудиокниги – най-свалени", BOOK, 11, SORT_SEEDS),
]
SEARCH_CATEGORY = {AUDIO: 2, BOOK: 11}
# rutor searches one category at a time: video search runs these in parallel
# (foreign films, Russian films, foreign series, Russian series), so games and software stay out
VIDEO_SEARCH_CATEGORIES = (1, 5, 4, 16)

ROW_RE = re.compile(r'<tr class="(?:gai|tum)">(.*?)</tr>', re.S)
LINK_RE = re.compile(r'<a href="/torrent/(\d+)/[^"]*">([^<]+)</a>')
SIZE_RE = re.compile(r'<td align="right">([\d.]+)&nbsp;(\w+)</td>')
SEEDS_RE = re.compile(r'class="green">.*?&nbsp;(\d+)</span>', re.S)
PEERS_RE = re.compile(r'class="red">.*?&nbsp;(\d+)</span>', re.S)


class Rutor(Provider):
    id = "rutor"
    name = "rutor.info"

    def __init__(self, base_url=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "http://" + self.base

    def _get(self, path):
        return net.get(self.base + path).decode("utf-8", "replace")

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": c[2]} for c in CATEGORIES]

    def browse(self, cat_id, page=1):
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        path = "/browse/%d/%d/0/%d" % (page - 1, cat[3], cat[4])
        return self._listing(self._get(path), cat[2], "/browse/%d/" % page)

    def search(self, query, kind, page=1):
        if kind != VIDEO:
            return self._search(query, kind, SEARCH_CATEGORY[kind], page)
        import threading
        found = {}

        def run(cat):
            try:
                found[cat] = self._search(query, kind, cat, page)
            except Exception:
                found[cat] = ([], False)

        threads = [threading.Thread(target=run, args=(cat,)) for cat in VIDEO_SEARCH_CATEGORIES]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        items, seen, has_more = [], set(), False
        for cat in VIDEO_SEARCH_CATEGORIES:
            cat_items, more = found.get(cat, ([], False))
            has_more = has_more or more
            for it in cat_items:
                if it["id"] not in seen:
                    seen.add(it["id"])
                    items.append(it)
        items.sort(key=lambda it: it.get("seeds", 0), reverse=True)
        return items, has_more

    def _search(self, query, kind, category, page):
        path = "/search/%d/%d/000/%d/%s" % (page - 1, category, SORT_SEEDS, urllib.parse.quote(query))
        return self._listing(self._get(path), kind, "/search/%d/" % page)

    def _listing(self, page_html, kind, next_marker):
        items = []
        for m in ROW_RE.finditer(page_html):
            row = m.group(1)
            link = LINK_RE.search(row)
            if not link:
                continue
            title = html.unescape(link.group(2)).strip()
            size = SIZE_RE.findall(row)
            seeds = SEEDS_RE.search(row)
            peers = PEERS_RE.search(row)
            info = []
            if size:
                info.append("%s %s" % size[-1])
            if seeds:
                info.append("S:%s" % seeds.group(1))
            items.append({
                "id": link.group(1),
                "title": title,
                "kind": kind,
                "plot": title,
                "thumb": "",
                "year": "",  # the year is already part of rutor titles
                "info": "  ".join(info),
                "seeds": int(seeds.group(1)) if seeds else 0,
                "leeches": int(peers.group(1)) if peers else 0,
            })
        # pager links point at the next page (0-based index == our 1-based current page)
        has_more = ('href="%s' % next_marker) in page_html
        return items, has_more

    def details(self, item_id):
        """Poster, description and magnet from the torrent page."""
        page = self._get("/torrent/%s" % item_id)
        magnet = re.search(r'href="(magnet:\?[^"]+)"', page)
        imdb = re.search(r"imdb\.com/title/(tt\d+)", page)
        start = page.find('id="details"')
        block = page[page.index(">", start) + 1:start + 20000] if start >= 0 else ""
        poster = re.search(r'<img src="(https?://[^"]+\.(?:jpe?g|png|webp))"', block, re.I)
        text = re.sub(r"<br\s*/?>", "\n", block, flags=re.I)
        text = html.unescape(re.sub(r"<[^>]+>", "", text))
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
        return {
            "magnet": html.unescape(magnet.group(1)) if magnet else None,
            "thumb": poster.group(1) if poster else "",
            "plot": text[:3000],
            "imdb": imdb.group(1) if imdb else "",
        }

    def files(self, item_id):
        det = self.details(item_id)
        dl_host = urllib.parse.urlsplit(self.base)
        torrent_url = "%s://d.%s/download/%s" % (dl_host.scheme, dl_host.netloc, item_id)
        name, entries, multi = torrent_info(net.get(torrent_url))
        files = []
        for index, (path, size) in enumerate(entries):
            kind = file_kind(path)
            if not kind or "/.____padding_file/" in "/" + path:
                continue
            files.append({
                "name": path,
                "size": size,
                "kind": kind,
                "oindex": index,
                "url": None,  # no direct HTTP: everything goes through Elementum
                "path": (name + "/" + path) if multi else name,
                "format": "",
            })
        files.sort(key=lambda x: _natural_key(x["name"]))
        return {
            "torrent": det["magnet"] or torrent_url,
            "files": files,
            "thumb": det["thumb"],
            "plot": det["plot"],
            "imdb": det["imdb"],
            "name": name,
        }


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
