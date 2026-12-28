# -*- coding: utf-8 -*-
"""maimuna.ru provider — Playwright-based (headless Chromium).

The site uses a per-request JavaScript gate that only a real browser
can resolve, so every page load goes through Playwright.
"""
import atexit
import html as html_mod
import re
import threading
import time
import urllib.parse

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

from .base import AUDIO, BOOK, VIDEO, Provider

DEFAULT_URL = "https://maimuna.ru"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
TIMEOUT = 25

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
# categories that exist on the site but we skip in browse
for _extra_cat, _extra_kind in [("Games", VIDEO), ("Software", VIDEO), ("Linux", VIDEO), ("Other", VIDEO)]:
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
PAGER_NEXT_RE = re.compile(r'<a\s+class="pager-arrow\s*"\s+href="[^"]*page=(\d+)"[^>]*aria-label="Next page"')

DETAIL_DESC_RE = re.compile(r'<div\s+class="[^"]*torrent-description[^"]*">(.*?)</div>', re.S)
DETAIL_THUMB_RE = re.compile(r'class="torrent-wallpaper">\s*<img\s+src="([^"]+)"', re.S)
DETAIL_H1_RE = re.compile(r'<h1>([^<]+)</h1>')
INTENT_URL_RE = re.compile(r'data-intent-url="([^"]+)"')


_REAL_PAGE_SEL = (
    ".mobile-torrent-table, .torrent-panel, .torrent-detail, "
    "h1, form[action='/login']"
)


class MaimunaSession:
    """Playwright (headless Chromium) session with gate bypass and login."""

    def __init__(self, base_url, username="", password=""):
        self.base = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._pw = None        # Playwright instance
        self._browser = None
        self._context = None
        self._page = None
        self._logged_in = False
        self._lock = threading.RLock()

    def _ensure_browser(self):
        if self._page is not None:
            return
        if sync_playwright is None:
            raise RuntimeError("playwright is not installed")
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._context = self._browser.new_context(
            user_agent=USER_AGENT, locale="bg-BG",
        )
        self._page = self._context.new_page()
        # Pulse/revoke 403 on a fresh session corrupts the auth cookie
        self._page.route("**/_access/pulse", lambda r: r.abort())
        self._page.route("**/_access/revoke", lambda r: r.abort())

    def _wait_real(self, timeout=30000):
        try:
            self._page.wait_for_selector(_REAL_PAGE_SEL, timeout=timeout)
            return True
        except Exception:
            return False

    def _navigate(self, url):
        self._page.goto(url, wait_until="domcontentloaded")
        self._wait_real()
        return self._page.content()

    def _login(self):
        if not self.username or not self.password:
            return False
        self._navigate(self.base + "/login")
        try:
            self._page.wait_for_selector(
                'input[name="identity"]', timeout=30000)
        except Exception:
            return False
        self._page.fill('input[name="identity"]', self.username)
        self._page.fill('input[name="password"]', self.password)
        self._page.locator('button[type="submit"]').first.click()
        time.sleep(8)
        self._page.wait_for_load_state("domcontentloaded")
        self._wait_real()
        html = self._page.content()
        if "Невалиден" in html:
            return False
        self._logged_in = True
        return True

    def ensure_session(self):
        with self._lock:
            self._ensure_browser()
            if self._logged_in:
                return True
            # First visit — gate resolves automatically
            self._navigate(self.base + "/")
            if self.username:
                return self._login()
            return True

    def get_page(self, path, params=None):
        with self._lock:
            self._ensure_browser()
            if not self._logged_in and self.username:
                self.ensure_session()
            url = self.base + path
            if params:
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode(
                    params, doseq=True)
            return self._navigate(url)

    def get_magnet(self, torrent_id):
        """Click the download button on the torrent page; the site's own JS
        does the two-step intent/token exchange and injects the magnet link."""
        with self._lock:
            html = self._page.content()
            intent = INTENT_URL_RE.search(html)
            if not intent:
                return None
            btn = self._page.query_selector("[data-intent-url]")
            if not btn:
                return None
            btn.click()
            time.sleep(5)
            html2 = self._page.content()
            m = re.search(r'(magnet:\?[^"<\s]+)', html2)
            if m:
                return html_mod.unescape(m.group(1))
            el = self._page.query_selector('[href^="magnet:"]')
            if el:
                return html_mod.unescape(el.get_attribute("href"))
            return None

    def close(self):
        if self._browser:
            try:
                self._browser.close()
            except Exception:
                pass
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
        self._page = self._context = self._browser = self._pw = None
        self._logged_in = False


_sessions = {}
_sessions_lock = threading.Lock()


def _get_session(base_url, username="", password=""):
    with _sessions_lock:
        key = base_url
        s = _sessions.get(key)
        if s is None:
            s = MaimunaSession(base_url, username, password)
            _sessions[key] = s
            atexit.register(s.close)
        return s


class Maimuna(Provider):
    id = "maimuna"
    name = "Маймуна Торент"
    kinds = (VIDEO, AUDIO, BOOK)

    def __init__(self, base_url=None, username=None, password=None, **_):
        self.base = (base_url or DEFAULT_URL).rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base
        self._session = _get_session(self.base, username or "", password or "")

    def categories(self):
        return [{"id": c[0], "title": c[1], "kind": c[2]} for c in CATEGORIES]

    def browse(self, cat_id, page=1):
        cat = next(c for c in CATEGORIES if c[0] == cat_id)
        params = {"category": cat[3], "lang": "bg"}
        if page > 1:
            params["page"] = str(page)
        page_html = self._session.get_page("/", params)
        return self._listing(page_html)

    def search(self, query, kind, page=1):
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
            if ('class="badge">%s</span>' % c_name) in page or ('>%s</a>' % c_name) in page:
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
                if _title.startswith(cat_name) or cat_name == _title.split(" –")[0]:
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
                    thumb = self._session.base + thumb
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
