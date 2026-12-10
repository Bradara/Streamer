# -*- coding: utf-8 -*-
"""Internet Archive (archive.org) provider.

Catalog comes from the advancedsearch API; every item has an auto-generated
torrent at /download/<id>/<id>_archive.torrent, which we hand to Elementum.
Files are also reachable over plain HTTP, used as fallback and for books.
"""
import re
import urllib.parse

from .. import net
from ..bencode import torrent_file_paths
from .base import AUDIO, BOOK, VIDEO, Provider, file_kind

SEARCH_URL = "https://archive.org/advancedsearch.php"
METADATA_URL = "https://archive.org/metadata/%s"
DOWNLOAD_URL = "https://archive.org/download/%s/%s"
THUMB_URL = "https://archive.org/services/img/%s"
PAGE_SIZE = 40

MEDIATYPE = {
    VIDEO: "mediatype:movies",
    AUDIO: "mediatype:(audio OR etree)",
    BOOK: "mediatype:texts",
}

# id -> (title, kind, query)
CATEGORIES = [
    ("feature_films", "Игрални филми", VIDEO, "collection:feature_films"),
    ("silent_films", "Неми филми", VIDEO, "collection:silent_films"),
    ("film_noir", "Филм ноар", VIDEO, "collection:Film_Noir"),
    ("scifi_horror", "Фантастика и ужаси", VIDEO, "collection:SciFi_Horror"),
    ("animation", "Анимация", VIDEO, "collection:animationandcartoons"),
    ("classic_tv", "Класическа телевизия", VIDEO, "collection:classic_tv"),
    ("etree", "Музика на живо (Live Music Archive)", AUDIO, "collection:etree"),
    ("netlabels", "Netlabels (независима музика)", AUDIO, "collection:netlabels"),
    ("78rpm", "Грамофонни плочи 78 rpm", AUDIO, "collection:georgeblood"),
    ("oldtimeradio", "Старо радио", AUDIO, "collection:oldtimeradio"),
    ("librivox", "Аудиокниги (LibriVox)", AUDIO, "collection:librivoxaudio"),
    ("gutenberg", "Книги (Project Gutenberg)", BOOK, "collection:gutenberg"),
    ("epub_books", "Книги в EPUB", BOOK, "mediatype:texts AND format:EPUB"),
    ("comics", "Комикси", BOOK, "collection:comics"),
]


def _text(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    value = value or ""
    value = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


class ArchiveOrg(Provider):
    id = "archive_org"
    name = "Internet Archive"

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": c[2]} for c in CATEGORIES]

    def _category(self, cat_id):
        for c in CATEGORIES:
            if c[0] == cat_id:
                return c
        raise KeyError(cat_id)

    def _query(self, q, kind, page):
        params = [
            ("q", q),
            ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "year"),
            ("fl[]", "description"), ("fl[]", "creator"),
            ("sort[]", "downloads desc"),
            ("rows", str(PAGE_SIZE)), ("page", str(page)),
            ("output", "json"),
        ]
        resp = net.get_json(SEARCH_URL, params)["response"]
        items = []
        for d in resp.get("docs", []):
            ident = d["identifier"]
            plot = _text(d.get("description"))
            creator = _text(d.get("creator"))
            if creator:
                plot = creator + ("\n\n" + plot if plot else "")
            items.append({
                "id": ident,
                "title": _text(d.get("title")) or ident,
                "kind": kind,
                "plot": plot,
                "thumb": THUMB_URL % ident,
                "year": str(d.get("year") or "")[:4],
            })
        has_more = page * PAGE_SIZE < resp.get("numFound", 0)
        return items, has_more

    def browse(self, cat_id, page=1):
        _, _, kind, q = self._category(cat_id)
        # mediatype filter drops sub-collections and stray items of other types
        return self._query("(%s) AND %s" % (q, MEDIATYPE[kind]), kind, page)

    def search(self, query, kind, page=1):
        # a plain query matches any text (descriptions, reviews), and sorted by downloads the
        # popular but unrelated items win; title/author matches first, full text as a fallback
        words = re.sub(r'[():"\[\]{}^~*?\\/+!-]', " ", query).split()
        if not words:
            return [], False
        terms = " ".join(words)
        fielded = "(title:(%s) OR creator:(%s)) AND %s" % (terms, terms, MEDIATYPE[kind])
        items, more = self._query(fielded, kind, page)
        if items or page > 1:
            return items, more
        return self._query("(%s) AND %s" % (terms, MEDIATYPE[kind]), kind, page)

    def files(self, item_id):
        meta = net.get_json(METADATA_URL % urllib.parse.quote(item_id))
        oindex = self._torrent_index(item_id)
        files = []
        for f in meta.get("files", []):
            name = f.get("name", "")
            kind = file_kind(name)
            if (not kind or ".thumbs/" in name or f.get("source") == "metadata"
                    or f.get("format") == "Metadata" or name.endswith(("_meta.txt", "_meta.xml"))):
                continue
            files.append({
                "name": name,
                "size": int(f.get("size") or 0),
                "kind": kind,
                "oindex": oindex.get(name) if oindex else None,
                "url": DOWNLOAD_URL % (urllib.parse.quote(item_id), urllib.parse.quote(name)),
                "format": f.get("format", ""),
            })
        files.sort(key=lambda x: _natural_key(x["name"]))
        torrent = (DOWNLOAD_URL % (item_id, item_id + "_archive.torrent")) if oindex else None
        return {"torrent": torrent, "files": files}

    def _torrent_index(self, item_id):
        """Map file name -> index in the item's torrent; {} if no usable torrent."""
        url = DOWNLOAD_URL % (urllib.parse.quote(item_id), urllib.parse.quote(item_id + "_archive.torrent"))
        try:
            paths = torrent_file_paths(net.get(url))
        except Exception:
            return {}
        return {p: i for i, p in enumerate(paths)}


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
