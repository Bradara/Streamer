#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test maimuna.ru: fresh session per prove, browser-like headers, search, login, magnet.

Run:  python3 maimuna/test_session.py 'username' 'password'
      python3 maimuna/test_session.py              (anonymous)

Quote the password if it contains # or other shell specials.
"""
import sys
import os
import json
import http.cookiejar
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugin.video.streamer"))

from resources.lib.providers.maimuna import CSRF_RE, CHALLENGE_RE, Maimuna

BASE = "https://maimuna.ru"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

PROBE_URLS = [
    "/public/site-check-v55.js",
    "/public/ads/ads.js",
    "/public/site-probe-v35.svg",
    "/public/ads/banners/banner-probe-v35.svg",
    "/public/advertising/banners/display-probe-v35.svg",
    "/public/ads/maimunka-advertise-300x250.png",
]
BANNER_RE = re.compile(r'data-banner-image="([^"]+)"')


def make_session():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return jar, opener


def browser_get(opener, url, referer=None):
    """GET with full browser-like headers."""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8")
    req.add_header("Accept-Language", "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7")
    req.add_header("Accept-Encoding", "identity")
    req.add_header("Sec-Fetch-Dest", "document")
    req.add_header("Sec-Fetch-Mode", "navigate")
    req.add_header("Sec-Fetch-Site", "same-origin" if referer else "none")
    req.add_header("Sec-Fetch-User", "?1")
    req.add_header("Sec-Ch-Ua", '"Chromium";v="131", "Not_A Brand";v="24"')
    req.add_header("Sec-Ch-Ua-Mobile", "?0")
    req.add_header("Sec-Ch-Ua-Platform", '"Windows"')
    req.add_header("Upgrade-Insecure-Requests", "1")
    if referer:
        req.add_header("Referer", referer)
    with opener.open(req, timeout=25) as resp:
        return resp.read().decode("utf-8", "replace")


def resource_get(opener, url, referer):
    """GET for a sub-resource (script/image)."""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", "*/*")
    req.add_header("Accept-Language", "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7")
    req.add_header("Accept-Encoding", "identity")
    req.add_header("Sec-Fetch-Dest", "script")
    req.add_header("Sec-Fetch-Mode", "no-cors")
    req.add_header("Sec-Fetch-Site", "same-origin")
    req.add_header("Referer", referer)
    try:
        with opener.open(req, timeout=10) as resp:
            resp.read()
            return True
    except Exception:
        return False


def xhr_post_json(opener, url, payload, csrf, referer, extra=None):
    """POST JSON (XHR) with browser-like headers."""
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body)
    req.add_header("User-Agent", UA)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json, text/plain, */*")
    req.add_header("Accept-Language", "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7")
    req.add_header("Accept-Encoding", "identity")
    req.add_header("X-CSRF-Token", csrf)
    req.add_header("Sec-Fetch-Dest", "empty")
    req.add_header("Sec-Fetch-Mode", "cors")
    req.add_header("Sec-Fetch-Site", "same-origin")
    req.add_header("Origin", BASE)
    req.add_header("Referer", referer)
    for k, v in (extra or {}).items():
        req.add_header(k, v)
    with opener.open(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def xhr_post_form(opener, url, fields, csrf, referer, extra=None):
    """POST form (XHR) with browser-like headers."""
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=body)
    req.add_header("User-Agent", UA)
    req.add_header("Content-Type", "application/x-www-form-urlencoded;charset=UTF-8")
    req.add_header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
    req.add_header("Accept-Language", "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7")
    req.add_header("Accept-Encoding", "identity")
    req.add_header("Sec-Fetch-Dest", "document")
    req.add_header("Sec-Fetch-Mode", "navigate")
    req.add_header("Sec-Fetch-Site", "same-origin")
    req.add_header("Origin", BASE)
    req.add_header("Referer", referer)
    for k, v in (extra or {}).items():
        req.add_header(k, v)
    with opener.open(req, timeout=25) as resp:
        return resp.read().decode("utf-8", "replace")


def is_gate(html):
    return "Проверка на достъпа" in html or 'data-challenge="' in html


def is_real(html):
    return "mobile-torrent-table" in html or "torrent-detail" in html or "torrent-panel" in html


def dump_cookies(jar, label=""):
    for c in jar:
        print("    %s = %s...  (%s)" % (c.name, c.value[:30], c.domain))


def gate_prove_get(opener, target_url, referer=None):
    """Full gate bypass: GET target -> if gate: load probes + prove -> follow next.
    Returns (html, csrf, page_url)."""
    page = browser_get(opener, target_url, referer)
    csrf_m = CSRF_RE.search(page)
    csrf = csrf_m.group(1) if csrf_m else ""

    if not is_gate(page):
        return page, csrf, target_url

    ch = CHALLENGE_RE.search(page)
    if not ch:
        return page, csrf, target_url

    gate_url = target_url
    print("  Gate detected, loading probes...")
    banner_m = BANNER_RE.search(page)
    all_probes = list(PROBE_URLS)
    if banner_m and banner_m.group(1).startswith("/"):
        all_probes.append(banner_m.group(1))
    for p in all_probes:
        cb = "?v=57&check=%d" % random.randint(100000, 999999)
        ok = resource_get(opener, BASE + p + cb, gate_url)
        print("    %s: %s" % (p.split("/")[-1], "OK" if ok else "FAIL"))

    # Also load the CSS and JS that the page references
    for static in ["/public/styles.css?v=10.84.41-download-pop", "/public/site-support-v38.js?v=10.84.59"]:
        resource_get(opener, BASE + static, gate_url)

    report = {
        "cosmetic": False,
        "hosts": [{"host": "self", "neutral": "ok", "banner": "ok", "advert": "ok"}],
        "scripts": True,
        "bannerImage": True,
    }
    print("  POST /_access/prove...")
    data = xhr_post_json(opener, BASE + "/_access/prove",
                         {"challenge": ch.group(1), "report": report},
                         csrf, gate_url)
    print("  Response:", json.dumps(data)[:200])
    next_url = data.get("next", "")
    if not next_url:
        return page, csrf, target_url

    full_next = BASE + next_url
    print("  GET %s..." % next_url)
    real = browser_get(opener, full_next, gate_url)
    csrf_m = CSRF_RE.search(real)
    if csrf_m:
        csrf = csrf_m.group(1)
    return real, csrf, full_next


def main():
    username = sys.argv[1] if len(sys.argv) > 1 else ""
    password = sys.argv[2] if len(sys.argv) > 2 else ""

    print("=" * 60)
    print("Maimuna test (browser-like headers, fresh session per test)")
    print("Base URL:", BASE)
    print("Username:", username or "(anonymous)")
    print("=" * 60)

    # ==== Test A: Fresh session - prove for homepage, then second GET ====
    print("\n--- Test A: Fresh session -> prove for / -> second GET / ---")
    jar_a, opener_a = make_session()
    page_a, csrf_a, _ = gate_prove_get(opener_a, BASE + "/")
    print("  Result: is_gate=%s is_real=%s" % (is_gate(page_a), is_real(page_a)))
    if is_real(page_a):
        print("  Trying second GET /...")
        page_a2 = browser_get(opener_a, BASE + "/", BASE + "/")
        print("  Second GET: is_gate=%s is_real=%s" % (is_gate(page_a2), is_real(page_a2)))
    dump_cookies(jar_a, "A")
    print()

    # ==== Test B: Fresh session - prove directly for search URL ====
    print("\n--- Test B: Fresh session -> prove for /?q=matrix ---")
    jar_b, opener_b = make_session()
    search_url = BASE + "/?q=matrix&lang=bg&sort=se&dir=desc"
    page_b, csrf_b, _ = gate_prove_get(opener_b, search_url)
    print("  Result: is_gate=%s is_real=%s" % (is_gate(page_b), is_real(page_b)))
    if is_real(page_b):
        m = Maimuna(BASE, username, password)
        from resources.lib.providers.maimuna import MaimunaSession
        dummy_session = MaimunaSession(BASE, "", "")
        m._session = dummy_session
        items, has_more = m._listing(page_b)
        print("  Results: %d | has_more: %s" % (len(items), has_more))
        for it in items[:3]:
            print("    [%s] %s — %s" % (it["id"], it["title"][:55], it["info"]))
    dump_cookies(jar_b, "B")
    print()

    # ==== Test C: Fresh session - prove for / -> login -> prove again -> search ====
    if username:
        print("\n--- Test C: Fresh session -> prove -> login -> prove -> search ---")
        jar_c, opener_c = make_session()

        # Prove for homepage (to get login CSRF)
        page_c, csrf_c, page_url = gate_prove_get(opener_c, BASE + "/")
        print("  Homepage: is_gate=%s is_real=%s" % (is_gate(page_c), is_real(page_c)))

        if is_real(page_c):
            # Login
            print("  POST /login...")
            try:
                resp = xhr_post_form(opener_c, BASE + "/login",
                                     {"_csrf": csrf_c, "username": username, "password": password},
                                     csrf_c, page_url)
                title_m = re.search(r"<title>([^<]+)</title>", resp)
                print("  Login response: %d bytes | title: %s" % (len(resp), title_m.group(1) if title_m else "?"))
                if "Невалиден" in resp:
                    print("  ** Невалиден потребител или парола **")
                elif 'name="username"' in resp:
                    print("  ** Login form returned (login FAILED) **")
                else:
                    print("  Login response is_gate=%s is_real=%s" % (is_gate(resp), is_real(resp)))
                    # After login, try to access a page
                    print("  GET / after login...")
                    page_c2 = browser_get(opener_c, BASE + "/", BASE + "/")
                    print("  After login GET: is_gate=%s is_real=%s" % (is_gate(page_c2), is_real(page_c2)))
                    if is_gate(page_c2):
                        print("  Gate returned after login. Proving again for search...")
                        search_c, csrf_c2, _ = gate_prove_get(opener_c, search_url)
                        print("  Search: is_gate=%s is_real=%s" % (is_gate(search_c), is_real(search_c)))
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                print("  Login HTTP %d: %s" % (e.code, body[:200]))
        dump_cookies(jar_c, "C")

    print("\n" + "=" * 60)
    print("TEST COMPLETE")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
