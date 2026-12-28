# -*- coding: utf-8 -*-
"""Playwright (headless Chromium) session for maimuna.ru.

Used by the subserver to bypass the site's JavaScript ad-block gate.
Not imported inside Kodi — Kodi's Python cannot run Playwright.

All Playwright calls run on a single dedicated thread (the sync API is
not thread-safe).  Public methods block until the worker completes them.
"""
import atexit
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
            user_agent=USER_AGENT, locale="bg-BG")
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
