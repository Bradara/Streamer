# -*- coding: utf-8 -*-
"""Playwright (headless Chromium) session for maimuna.ru.

Used by the subserver to bypass the site's JavaScript ad-block gate.
Not imported inside Kodi — Kodi's Python cannot run Playwright.

All Playwright calls run on a single dedicated thread (the sync API is
not thread-safe).  Public methods block until the worker completes them.
"""
import atexit
import hashlib
import html as html_mod
import queue
import re
import threading
import urllib.parse

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

DEFAULT_URL = "https://maimuna.ru"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
INTENT_URL_RE = re.compile(r'data-intent-url="([^"]+)"')
_REAL_PAGE_SEL = (".mobile-torrent-table, .torrent-panel, .torrent-detail, "
                  "h1, form[action='/login']")

_STOP = object()


def _bdecode_val(data, pos):
    ch = data[pos:pos + 1]
    if ch == b"i":
        end = data.index(b"e", pos + 1)
        return int(data[pos + 1:end]), end + 1
    if ch == b"l":
        pos += 1
        items = []
        while data[pos:pos + 1] != b"e":
            val, pos = _bdecode_val(data, pos)
            items.append(val)
        return items, pos + 1
    if ch == b"d":
        pos += 1
        d = {}
        while data[pos:pos + 1] != b"e":
            key, pos = _bdecode_val(data, pos)
            val, pos = _bdecode_val(data, pos)
            d[key] = val
        return d, pos + 1
    colon = data.index(b":", pos)
    length = int(data[pos:colon])
    start = colon + 1
    return data[start:start + length], start + length


def _magnet_from_torrent(data):
    top, _ = _bdecode_val(data, 0)
    info = top.get(b"info")
    if info is None:
        return None
    info_start = data.index(b"4:info") + 6
    info_end = info_start
    _, info_end = _bdecode_val(data, info_start)
    info_hash = hashlib.sha1(data[info_start:info_end]).hexdigest()
    name = info.get(b"name", b"").decode("utf-8", "replace")
    parts = ["magnet:?xt=urn:btih:" + info_hash]
    if name:
        parts.append("dn=" + urllib.parse.quote(name))
    trackers = top.get(b"announce-list", [])
    if trackers:
        for tier in trackers:
            if isinstance(tier, list):
                for t in tier:
                    parts.append("tr=" + urllib.parse.quote(
                        t.decode("utf-8", "replace") if isinstance(t, bytes) else str(t)))
            elif isinstance(tier, bytes):
                parts.append("tr=" + urllib.parse.quote(tier.decode("utf-8", "replace")))
    elif b"announce" in top:
        parts.append("tr=" + urllib.parse.quote(
            top[b"announce"].decode("utf-8", "replace")))
    return "&".join(parts)


class MaimunaSession:
    def __init__(self, base_url, username="", password=""):
        self.base = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._q = queue.Queue()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def _call(self, method, *args):
        event = threading.Event()
        slot = [None, None]  # [result, exception]
        self._q.put((method, args, slot, event))
        event.wait(timeout=120)
        if slot[1] is not None:
            raise slot[1]
        return slot[0]

    # --- worker thread (all Playwright here) ---

    def _run(self):
        import time
        if sync_playwright is None:
            return
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._context = self._browser.new_context(
            user_agent=USER_AGENT, locale="bg-BG",
            accept_downloads=True)
        self._page = self._context.new_page()
        self._page.route("**/_access/pulse", lambda r: r.abort())
        self._page.route("**/_access/revoke", lambda r: r.abort())
        self._logged_in = False

        # first visit + login
        self._do_navigate(self.base + "/")
        if self.username and self.password:
            self._do_login()

        while True:
            item = self._q.get()
            if item is _STOP:
                break
            method, args, slot, event = item
            try:
                slot[0] = method(*args)
            except Exception as e:
                slot[1] = e
            event.set()

        try:
            self._browser.close()
        except Exception:
            pass
        try:
            self._pw.stop()
        except Exception:
            pass

    def _do_wait_real(self, timeout=30000):
        try:
            self._page.wait_for_selector(_REAL_PAGE_SEL, timeout=timeout)
        except Exception:
            pass

    def _do_navigate(self, url):
        self._page.goto(url, wait_until="domcontentloaded")
        self._do_wait_real()
        return self._page.content()

    def _do_login(self):
        import time
        self._do_navigate(self.base + "/login")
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
        self._do_wait_real()
        if "Невалиден" in self._page.content():
            return False
        self._logged_in = True
        return True

    def _do_get_page(self, path, params):
        url = self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(
                params, doseq=True)
        return self._do_navigate(url)

    def _do_get_magnet(self, torrent_id):
        import time
        html = self._page.content()
        if not INTENT_URL_RE.search(html):
            return None
        btn = self._page.query_selector("[data-intent-url]")
        if not btn:
            return None
        with self._page.expect_download(timeout=30000) as dl_info:
            btn.click()
        dl = dl_info.value
        torrent_bytes = dl.path().read_bytes()
        dl.delete()
        return _magnet_from_torrent(torrent_bytes)

    # --- public API (called from WSGI threads) ---

    def get_page(self, path, params=None):
        return self._call(self._do_get_page, path, params)

    def get_magnet(self, torrent_id):
        return self._call(self._do_get_magnet, torrent_id)

    def close(self):
        self._q.put(_STOP)
        self._worker.join(timeout=10)


_sessions = {}
_sessions_lock = threading.Lock()


def get_session(base_url=DEFAULT_URL, username="", password=""):
    if sync_playwright is None:
        raise RuntimeError("playwright is not installed "
                           "(pip install playwright && playwright install chromium)")
    with _sessions_lock:
        key = (base_url, username)
        s = _sessions.get(key)
        if s is None:
            s = MaimunaSession(base_url, username, password)
            _sessions[key] = s
            atexit.register(s.close)
        return s
