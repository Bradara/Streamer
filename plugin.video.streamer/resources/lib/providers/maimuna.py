# -*- coding: utf-8 -*-
"""maimuna.ru provider — calls the subserver which runs Playwright.

The site uses a per-request JavaScript gate that only a real browser can
resolve.  Kodi's Python cannot run Playwright, so the addon fetches pages
through the subserver (stremio/subserver.py) which runs headless Chromium.

Subserver endpoints:
    GET /maimuna/page?path=/&category=Movies&user=X&pass=Y  → HTML
    GET /maimuna/magnet?id=4760&user=X&pass=Y               → {"magnet": "..."}
"""
import html as html_mod
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .base import AUDIO, BOOK, VIDEO, Provider

DEFAULT_URL = "https://maimuna.ru"
TIMEOUT = 60

CATEGORIES = [
    ("movies_new", "Филми – нови", VIDEO, "Movies"),
    ("series_new", "Сериали – нови", VIDEO, "Series"),
    ("anime", "Аниме", VIDEO, "Anime"),
    ("animation", "Анимация", VIDEO, "Animation"),
    ("sport", "Спорт", VIDEO, "Sport"),
    ("music", "Музика", AUDIO, "Music"),
    ("books", "Книги", BOOK, "Books"),
    ("education", "Образование", BOOK, "Education"),
]
SEARCH_KIND_CATS = {
    VIDEO: {"Movies", "Series", "Anime", "Animation", "Sport"},
    AUDIO: {"Music"},
    BOOK: {"Books", "Education"},
}
CAT_TO_KIND = {}
for _id, _title, _kind, _cat in CATEGORIES:
    CAT_TO_KIND[_cat] = _kind
for _extra_cat, _extra_kind in [("Games", VIDEO), ("Software", VIDEO),
                                 ("Linux", VIDEO), ("Other", VIDEO)]:
    CAT_TO_KIND[_extra_cat] = _extra_kind

ROW_RE = re.compile(r'<tr\s+data-swarm-id="(\d+)">(.*?)</tr>', re.S)
NAME_RE = re.compile(r'<a\s+class="torrent-name"[^>]*href="/torrent/(\d+)"[^>]*>([^<]+)</a>')
PREVIEW_RE = re.compile(r'data-torrent-preview="([^"]*)"')
CAT_RE = re.compile(r'<a\s+class="cat"[^>]*>\s*([^<]+)</a>')
SIZE_RE = re.compile(r'data-label="Размер">\s*([^<]+)</td>')
SE_RE = re.compile(r'class="seeders"[^>]*>\s*(\d+)\s*</td>', re.S)
LE_RE = re.compile(r'class="leechers"[^>]*>\s*(\d+)\s*</td>', re.S)
BG_SUBS_RE = re.compile(r'bg-subs-badge')
BG_AUDIO_RE = re.compile(r'bg-audio-badge')
QUALITY_RE = re.compile(r'quality-badge quality-(\w+)')
PAGER_NEXT_RE = re.compile(
    r'<a\s+class="pager-arrow\s*"\s+href="[^"]*page=(\d+)"[^>]*aria-label="Next page"')

DETAIL_DESC_RE = re.compile(
    r'<div\s+class="[^"]*torrent-description[^"]*">(.*?)</div>', re.S)
DETAIL_THUMB_RE = re.compile(
    r'class="torrent-wallpaper">\s*<img\s+src="([^"]+)"', re.S)
DETAIL_H1_RE = re.compile(r'<h1>([^<]+)</h1>')


class MaimunaSession:
    """HTTP client that talks to the subserver's /maimuna/* endpoints."""

    def __init__(self, base_url, server_url, username="", password=""):
        self.base = base_url.rstrip("/")
        self.server = server_url.rstrip("/")
        self.username = username
        self.password = password

    def _server_url(self, endpoint, extra_params=None):
        params = {"user": self.username, "pass": self.password,
                  "url": self.base}
        if extra_params:
            params.update(extra_params)
        return "%s/maimuna/%s?%s" % (
            self.server, endpoint, urllib.parse.urlencode(params))

    def get_page(self, path, params=None):
        qp = {"path": path}
        if params:
            qp.update(params)
        url = self._server_url("page", qp)
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read().decode("utf-8", "replace")

    def get_magnet(self, torrent_id):
        url = self._server_url("magnet", {"id": str(torrent_id)})
        try:
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                return data.get("magnet")
        except (urllib.error.HTTPError, json.JSONDecodeError):
            return None


class Maimuna(Provider):
    id = "maimuna"
    name = "Маймуна Торент"
    kinds = (VIDEO, AUDIO, BOOK)

    def __init__(self, base_url=None, username=None, password=None,
                 server=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base
        self._server = (server or "").rstrip("/")
        self._session = None
        if self._server:
            self._session = MaimunaSession(
                self.base, self._server,
                username or "", password or "")

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": c[2]} for c in CATEGORIES]

    def browse(self, cat_id, page=1):
        if not self._session:
            return [], False
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        params = {"category": cat[3], "lang": "bg"}
        if page > 1:
            params["page"] = str(page)
        page_html = self._session.get_page("/", params)
        return self._listing(page_html)

    def search(self, query, kind, page=1):
        if not self._session:
            return [], False
        params = {"q": query.strip(), "lang": "bg", "sort": "se", "dir": "desc"}
        if page > 1:
            params["page"] = str(page)
        page_html = self._session.get_page("/", params)
        items, has_more = self._listing(page_html)
        wanted = SEARCH_KIND_CATS.get(kind, set())
        if wanted:
            items = [it for it in items if it.get("_cat", "") in wanted]
        return items, has_more

    def files(self, item_id):
        if not self._session:
            return {"torrent": None, "files": [], "imdb": "", "name": ""}
        page = self._session.get_page("/torrent/%s" % item_id)
        thumb_m = DETAIL_THUMB_RE.search(page)
        thumb = ""
        if thumb_m:
            thumb = thumb_m.group(1)
            if thumb.startswith("/"):
                thumb = self.base + thumb
        desc_m = DETAIL_DESC_RE.search(page)
        plot = ""
        if desc_m:
            text = re.sub(r"<br\s*/?>", "\n", desc_m.group(1), flags=re.I)
            text = html_mod.unescape(re.sub(r"<[^>]+>", "", text))
            plot = re.sub(r"\n\s*\n+", "\n\n", text).strip()[:3000]
        h1 = DETAIL_H1_RE.search(page)
        name = html_mod.unescape(h1.group(1)).strip() if h1 else ""
        magnet = self._session.get_magnet(item_id)
        kind = VIDEO
        for c_name, c_kind in CAT_TO_KIND.items():
            if ('class="badge">%s</span>' % c_name) in page or \
               ('>%s</a>' % c_name) in page:
                kind = c_kind
                break
        files = []
        if magnet:
            files.append({
                "name": name,
                "size": 0,
                "kind": kind,
                "oindex": None,
                "url": None,
                "format": "",
            })
        return {
            "torrent": magnet,
            "files": files,
            "thumb": thumb,
            "plot": plot,
            "imdb": "",
            "name": name,
        }

    def _listing(self, page_html):
        items = []
        for m in ROW_RE.finditer(page_html):
            swarm_id = m.group(1)
            row = m.group(2)
            name_m = NAME_RE.search(row)
            if not name_m:
                continue
            title = html_mod.unescape(name_m.group(2)).strip()
            cat_m = CAT_RE.search(row)
            cat_name = cat_m.group(1).strip() if cat_m else ""
            cat_en = ""
            for _id, _title, _kind, _cat in CATEGORIES:
                if _title.startswith(cat_name) or \
                   cat_name == _title.split(" –")[0]:
                    cat_en = _cat
                    break
            if not cat_en:
                cat_en = _cat_bg_to_en(cat_name)
            kind = CAT_TO_KIND.get(cat_en, VIDEO)
            size_m = SIZE_RE.search(row)
            se_m = SE_RE.search(row)
            le_m = LE_RE.search(row)
            seeds = int(se_m.group(1)) if se_m else 0
            leeches = int(le_m.group(1)) if le_m else 0
            info_parts = []
            if size_m:
                info_parts.append(size_m.group(1).strip())
            info_parts.append("S:%d" % seeds)
            if BG_SUBS_RE.search(row):
                info_parts.append("BG Sub")
            if BG_AUDIO_RE.search(row):
                info_parts.append("BG Audio")
            q = QUALITY_RE.search(row)
            if q:
                info_parts.append(q.group(1).upper())
            preview = PREVIEW_RE.search(row)
            thumb = ""
            if preview and preview.group(1):
                thumb = preview.group(1)
                if thumb.startswith("/"):
                    thumb = self.base + thumb
            items.append({
                "id": swarm_id,
                "title": title,
                "kind": kind,
                "plot": title,
                "thumb": thumb,
                "year": "",
                "info": "  ".join(info_parts),
                "seeds": seeds,
                "leeches": leeches,
                "meta_title": False,
                "_cat": cat_en,
            })
        has_more = bool(PAGER_NEXT_RE.search(page_html))
        return items, has_more


_BG_CAT = {
    "Филми": "Movies", "Сериали": "Series", "Игри": "Games",
    "Спорт": "Sport", "Софтуер": "Software", "Музика": "Music",
    "Книги": "Books", "Аниме": "Anime", "Анимация": "Animation",
    "Linux": "Linux", "Образование": "Education", "Други": "Other",
    "XXX - За възрастни": "XXX",
}


def _cat_bg_to_en(bg_name):
    return _BG_CAT.get(bg_name, "")
