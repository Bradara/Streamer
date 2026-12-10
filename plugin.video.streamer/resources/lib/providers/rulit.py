# -*- coding: utf-8 -*-
"""rulit.me provider: its section of books in Bulgarian (HTML scraping).

Listing:  /books/bg/<page>/<sort>               sort: date | popular | rating | name; 10 a page
Genre:    /genre/<slug>/bg/<page>/<sort>
Item ids: <id>:<slug> (a book), genre:<slug>:<page>
Search:   /books/bg/<page>/<sort>?search=<query>
Book:     /books/<slug>-download-<id>.html       details, annotation, formats
Download: /download-books-<id>.html?t=epub|fb2   redirects to the file (FB2 comes zipped)
Some books are only a fragment (sold elsewhere); the listing marks the full ones.
"""
import html
import re
import urllib.parse

from .. import net
from .base import BOOK, Provider

DEFAULT_URL = "https://www.rulit.me"

# id -> (title, path part before /bg/, sort)
CATEGORIES = [
    ("new", "Нови книги", "books", "date"),
    ("popular", "Най-четени", "books", "popular"),
    ("rating", "Най-високо оценени", "books", "rating"),
]
# the site's top genres (slug, name in Bulgarian); each listed with books in Bulgarian only
GENRES = [
    ("science-fiction", "Фантастика и фентъзи"),
    ("detectives", "Криминални"),
    ("thrillers", "Трилъри"),
    ("romance", "Любовни романи"),
    ("prose", "Проза"),
    ("adventures", "Приключения"),
    ("childrens", "Детски"),
    ("non-fiction", "Документални"),
    ("science", "Научни"),
    ("business-books", "Бизнес литература"),
    ("home-family", "Дом и семейство"),
    ("poetry", "Поезия"),
    ("dramaturgy", "Драматургия"),
    ("humor", "Хумор"),
    ("religion-spirituality", "Религия и духовност"),
    ("sci-culture", "Изкуство и култура"),
    ("antique", "Старинна литература"),
    ("folklore", "Фолклор"),
    ("references", "Справочници"),
    ("textbooks", "Учебници и помагала"),
    ("computers", "Компютри и интернет"),
    ("other", "Други"),
]
# the formats the built-in reader opens, best first: (site name, file extension, label)
FORMATS = (("epub", "epub", "EPUB"), ("fb2", "fb2.zip", "FB2"))

ARTICLE_SPLIT = '<article class="single-blog post-list">'
# book links are /books/<slug>-download-<id>.html, in genre lists /genre/<genre>/<slug>-download-<id>.html
BOOK_LINK_RE = re.compile(r'<h4><a href="[^"]*/([^"/]+)-download-(\d+)\.html"><strong>([^<]*)</strong>')
IMG_RE = re.compile(r'<img alt="[^"]*" src="([^"]+)"')
AUTHOR_RE = re.compile(r'Автор: (.*?)</div>', re.S)
LINK_TEXT_RE = re.compile(r'<a [^>]*>([^<]*)')
FIELD_RE = r'%s: <span class="date_value">(?:<font[^>]*><strong>)?([^<]*)'


def _text(fragment):
    t = re.sub(r"<br\s*/?>", "\n", fragment or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def _field(block, name):
    m = re.search(FIELD_RE % name, block)
    return html.unescape(m.group(1)).strip() if m else ""


def _authors(block):
    m = AUTHOR_RE.search(block)
    if not m:
        return ""
    names = [html.unescape(n).strip() for n in LINK_TEXT_RE.findall(m.group(1))]
    return ", ".join(n for n in names if n)


class Rulit(Provider):
    id = "rulit"
    name = "RuLit (български книги)"
    kinds = (BOOK,)

    def __init__(self, base_url=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base

    def _get(self, path, params=None):
        return net.get(self.base + path, params).decode("utf-8", "replace")

    def categories(self):
        return ([{"id": c[0], "title": c[1], "kind": BOOK} for c in CATEGORIES]
                + [{"id": "genres", "title": "Жанрове", "kind": BOOK}])

    def browse(self, cat_id, page=1):
        if cat_id == "genres":
            return [{"id": "genre:%s:1" % g[0], "title": g[1], "kind": BOOK, "plot": "", "thumb": "",
                     "year": ""} for g in GENRES], False
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        return self._listing(self._get("/%s/bg/%d/%s" % (cat[2], page, cat[3])))

    def _genre(self, slug, page):
        """Books of a genre, most read first; ("items", "next") for main.item()."""
        items, more = self._listing(self._get("/genre/%s/bg/%d/popular" % (urllib.parse.quote(slug), page)))
        return {"items": items, "next": "genre:%s:%d" % (slug, page + 1) if more else None}

    def search(self, query, kind, page=1):
        if kind != BOOK:
            return [], False
        return self._listing(self._get("/books/bg/%d/popular" % page, {"search": query.strip()}))

    def _listing(self, page_html):
        items = []
        for block in page_html.split(ARTICLE_SPLIT)[1:]:
            link = BOOK_LINK_RE.search(block)
            if not link:
                continue
            slug, book_id, title = link.group(1), link.group(2), html.unescape(link.group(3)).strip()
            authors = _authors(block)
            img = IMG_RE.search(block)
            genre = re.search(r'class="post-cat">([^<]*)', block)
            contents = re.findall(r'<div class="entry-content">(.*?)</div>\s*(?=<div|$)', block, re.S)
            annotation = _text(contents[1]) if len(contents) > 1 else ""
            info = []
            rating = _field(block, "Рейтинг")
            if rating and rating not in ("0", "0.00"):
                info.append("★ %s" % rating)
            if "полная версия" not in block:
                info.append("откъс")
            plot = "\n".join(x for x in (
                authors, ("Жанр: %s" % html.unescape(genre.group(1))) if genre else "") if x)
            if annotation:
                plot += "\n\n" + annotation
            items.append({
                "id": "%s:%s" % (book_id, slug),
                "title": ("%s — %s" % (title, authors)) if authors else title,
                "kind": BOOK,
                "plot": plot.strip(),
                "thumb": img.group(1) if img else "",
                "year": _field(block, "Год")[:4],
                "info": "  ".join(info),
            })
        has_more = 'title="Следующая страница"' in page_html
        return items, has_more

    def files(self, item_id):
        if item_id.startswith("genre:"):
            _, slug, page = item_id.split(":")
            return self._genre(slug, int(page))
        book_id, _, slug = item_id.partition(":")
        page = self._get("/books/%s-download-%s.html" % (slug, book_id))
        title = re.search(r'<h2 style="margin-top: 10px;">([^<]*)</h2>', page)
        title = html.unescape(title.group(1)).strip() if title else slug
        authors = _authors(page)
        cover = re.search(r'<img src="([^"]+/data/programs/images/[^"]+)"', page)
        annotation = re.search(r'<div class="annotation">\s*<h4>[^<]*</h4>(.*?)</div>', page, re.S)
        fragment = "фрагмент книги" in page and "полную версию" not in page
        translator = re.search(r'Переводчик: (.*?)</div>', page, re.S)
        lines = [x for x in (
            authors,
            ("Превод: %s" % _text(translator.group(1))) if translator else "",
            ("Издател: %s" % _field(page, "Издатель")) if _field(page, "Издатель") else "",
            "Само откъс от книгата" if fragment else "",
        ) if x]
        plot = "\n".join(lines)
        if annotation:
            plot += "\n\n" + _text(annotation.group(1))
        listed = re.findall(r"<strong>([A-Z0-9]+)</strong>&nbsp;\(", page)
        base_name = ("%s - %s" % (authors, title)) if authors else title
        files = []
        for site_fmt, ext, label in FORMATS:
            if listed and label not in listed:
                continue
            files.append({
                "name": "%s.%s" % (base_name, ext),
                "size": 0,  # the page gives only rounded sizes
                "kind": BOOK,
                "oindex": None,
                "url": "%s/download-books-%s.html?t=%s" % (self.base, book_id, site_fmt),
                "format": label + (" (откъс)" if fragment else ""),
            })
        return {
            "torrent": None,
            "files": files,
            "thumb": cover.group(1) if cover else "",
            "plot": plot.strip()[:3000],
            "name": base_name,
        }
