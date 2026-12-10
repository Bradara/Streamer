# -*- coding: utf-8 -*-
"""Читанка / „Моята библиотека“ (chitanka.info): books in Bulgarian.

Most pages of the site also come as JSON when ".json" is added to the path:
    new/books.json/<page>                 newest books, 50 a page (book_revisions[].book)
    books.json                            the genre tree (categories[].children[])
    books/category/<slug>.json/<page>     books of a genre, 30 a page
    author/<slug>/books.json              books of an author
    search.json?q=                        persons, books (and single works, not offered)
    book/<id>.json                        one book
Downloads are plain HTTP: /book/<id>.epub (or .fb2.zip). Single works (/text/<id>.epub)
redirect to a link behind a browser check, so they are left out.

Item ids:
    book:<id>:<slug>      a book -> its EPUB / FB2 files
    cat:<slug>:<page>     a genre -> its sub-genres (first page) and books
    author:<slug>         the books of an author
"""
import json
import os
import re
import time
import urllib.parse

from .. import net
from .base import BOOK, Provider

DEFAULT_URL = "https://chitanka.info"
TREE_CACHE_SECONDS = 24 * 3600
# the formats the built-in reader opens, best first
FORMATS = (("epub", "EPUB"), ("fb2.zip", "FB2"))

CATEGORIES = [
    ("new", "Нови книги"),
    ("genres", "Жанрове"),
    ("cat:balgarska-literatura", "Българска литература"),
]


def _clean(text):
    """Annotations use the site's own markup: {img:...}, __bold__, _italic_."""
    text = re.sub(r"\{img:[^}]*\}", "", text or "")
    text = re.sub(r"__([^_]+)__|_([^_]+)_", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _names(people):
    return ", ".join(p.get("name", "") for p in people or [] if p.get("name"))


class Chitanka(Provider):
    id = "chitanka"
    name = "Читанка (български книги)"
    kinds = (BOOK,)

    def __init__(self, base_url=None, cache_dir=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base
        self.cache_dir = cache_dir

    def _json(self, path, params=None):
        return net.get_json(self.base + "/" + path.lstrip("/"), params)

    # ---------------------------------------------------------------- catalog

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": BOOK} for c in CATEGORIES]

    def browse(self, cat_id, page=1):
        if cat_id == "new":
            data = self._json("new/books.json/%d" % page)
            books = [r["book"] for r in data.get("book_revisions") or [] if r.get("book")]
            return self._book_items(books), _more(data)
        if cat_id == "genres":
            return [self._category_item(c) for c in self._tree()
                    if c.get("nrOfBooks") and not c.get("name", "").startswith("@")], False
        if cat_id.startswith("cat:"):
            return self._category_page(cat_id[4:], page)
        raise KeyError(cat_id)

    def search(self, query, kind, page=1):
        if kind != BOOK or page > 1:
            return [], False
        res = self._json("search.json", {"q": query.strip()}).get("result") or {}
        items = []
        for p in res.get("persons") or []:
            if p.get("isAuthor"):
                items.append({"id": "author:" + p["slug"], "title": "[Автор] " + p.get("name", ""),
                              "kind": BOOK, "plot": p.get("origName") or "", "thumb": "", "year": ""})
        # books only: single works ("texts") download through a link behind a browser check
        items += self._book_items(res.get("books") or [])
        return items, False

    # ---------------------------------------------------------------- one item

    def files(self, item_id):
        kind, _, rest = item_id.partition(":")
        if kind == "cat":
            slug, _, page = rest.partition(":")
            items, more = self._category_page(slug, int(page or 1), with_children=True)
            return {"items": items, "next": "cat:%s:%d" % (slug, int(page or 1) + 1) if more else None}
        if kind == "author":
            data = self._json("author/%s/books.json" % rest)
            return {"items": self._book_items(data.get("books") or [])}
        num, _, slug = rest.partition(":")
        what = "book"
        data = self._json("%s/%s.json" % (what, num)).get(what) or {}
        slug = data.get("slug") or slug
        title = data.get("title") or slug
        authors = _names(data.get("authors"))
        base_name = ("%s - %s" % (authors, title)) if authors else title
        files = []
        if data.get("removedNotice"):
            plot = _clean(data["removedNotice"])
        else:
            plot = self._plot(data)
            available = data.get("formats") or [f for f, _ in FORMATS]
            for fmt, label in FORMATS:
                if fmt in available:
                    files.append({
                        "name": "%s.%s" % (base_name, fmt),
                        "size": 0,
                        "kind": BOOK,
                        "oindex": None,
                        # /book/<id>.<fmt>, the form that redirects straight to the file
                        "url": "%s/%s/%s.%s" % (self.base, what, num, fmt),
                        "format": label,
                    })
        return {
            "torrent": None,
            "files": files,
            "thumb": self._cover(data),
            "plot": plot,
            "name": base_name,
        }

    # ---------------------------------------------------------------- helpers

    def _book_items(self, books):
        items = []
        for b in books:
            title = b.get("title", "")
            if b.get("titleAuthor"):
                title = "%s — %s" % (title, b["titleAuthor"])
            items.append({
                "id": "book:%s:%s" % (b["id"], b.get("slug", "")),
                "title": title,
                "kind": BOOK,
                "plot": self._plot(b),
                "thumb": self._cover(b),
                "year": str(b.get("year") or "")[:4],
            })
        return items

    def _plot(self, b):
        lines = []
        if b.get("subtitle"):
            lines.append(b["subtitle"])
        if b.get("origTitle"):
            lines.append("Оригинал: %s" % b["origTitle"])
        if b.get("translators"):
            lines.append("Превод: %s" % _names(b["translators"]))
        if b.get("category", {}) and b["category"].get("name"):
            lines.append("Жанр: %s" % b["category"]["name"])
        text = "\n".join(lines)
        if b.get("annotation"):
            text += "\n\n" + _clean(b["annotation"])[:2500]
        return text.strip()

    def _cover(self, b):
        return "%s/%s" % (self.base, b["cover"]) if b.get("hasCover", True) and b.get("cover") else ""

    def _category_item(self, c):
        return {"id": "cat:%s:1" % c["slug"], "title": c.get("name", ""), "kind": BOOK,
                "plot": _clean(c.get("description") or ""), "thumb": "", "year": "",
                "info": "%s книги" % c.get("nrOfBooks", 0)}

    def _category_page(self, slug, page, with_children=False):
        data = self._json("books/category/%s.json/%d" % (urllib.parse.quote(slug), page))
        items = []
        if page == 1:
            # sub-genres first, as folders
            node = _find(self._tree(), slug)
            for c in (node or {}).get("children") or []:
                if c.get("nrOfBooks"):
                    item = self._category_item(c)
                    item["title"] = "[Жанр] " + item["title"]
                    items.append(item)
        return items + self._book_items(data.get("books") or []), _more(data)

    def _tree(self):
        """The genre tree, cached for a day (it is ~150 KB)."""
        path = os.path.join(self.cache_dir, "chitanka_genres.json") if self.cache_dir else None
        if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < TREE_CACHE_SECONDS:
            try:
                with open(path, encoding="utf-8") as fh:
                    return json.load(fh)
            except (OSError, ValueError):
                pass
        tree = self._json("books.json").get("categories") or []
        if path:
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(tree, fh, ensure_ascii=False)
            except OSError:
                pass
        return tree


def _find(nodes, slug):
    for n in nodes or []:
        if n.get("slug") == slug:
            return n
        found = _find(n.get("children"), slug)
        if found:
            return found
    return None


def _more(data):
    pager = data.get("pager") or {}
    return bool(pager.get("nextPage"))
