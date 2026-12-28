#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test maimuna.ru: curl HTTP/2, simulate full browser page load after prove.

Hypothesis: The server expects the real page's sub-resources to be loaded (CSS, JS,
probes) before the next navigation. Without that, the session stays in "probation"
and the next GET re-gates.

Run:  python3 maimuna/test_curl.py
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time

BASE = "https://maimuna.ru"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CSRF_RE = re.compile(r'data-csrf="([^"]+)"')
CHALLENGE_RE = re.compile(r'data-challenge="([^"]+)"')
BANNER_RE = re.compile(r'data-banner-image="([^"]+)"')

PROBE_URLS = [
    "/public/site-check-v55.js",
    "/public/ads/ads.js",
    "/public/site-probe-v35.svg",
    "/public/ads/banners/banner-probe-v35.svg",
    "/public/advertising/banners/display-probe-v35.svg",
    "/public/ads/maimunka-advertise-300x250.png",
]
STATIC_URLS = [
    "/public/styles.css?v=10.84.41-download-pop",
    "/public/site-support-v38.js?v=10.84.59",
]

REPORT = {
    "cosmetic": False,
    "hosts": [{"host": "self", "neutral": "ok", "banner": "ok", "advert": "ok"}],
    "scripts": True,
    "bannerImage": True,
}


def curl(cookie_jar, method, url, headers=None, data=None, silent=True):
    cmd = ["curl", "-s", "--compressed", "--http2", "-b", cookie_jar, "-c", cookie_jar]
    if not silent:
        cmd.append("-v")
    for k, v in (headers or {}).items():
        cmd += ["-H", "%s: %s" % (k, v)]
    if method == "POST" and data is not None:
        cmd += ["-X", "POST", "--data-raw", data if isinstance(data, str) else json.dumps(data)]
    if method == "GET_RESOURCE":
        cmd += ["-o", "/dev/null"]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if not silent:
        for line in r.stderr.split("\n"):
            if line.startswith("< ") or (line.startswith("* ") and "HTTP" in line):
                print("    ", line[:120])
    return r.stdout


def nav_headers(referer=None):
    h = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Sec-Ch-Ua": '"Chromium";v="131", "Not_A Brand";v="24"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        h["Referer"] = referer
        h["Sec-Fetch-Site"] = "same-origin"
    else:
        h["Sec-Fetch-Site"] = "none"
        h["Sec-Fetch-User"] = "?1"
    return h


def res_headers(referer):
    return {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": referer,
        "Sec-Fetch-Dest": "script",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": "same-origin",
    }


def xhr_headers(csrf, referer):
    return {
        "User-Agent": UA,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7",
        "X-CSRF-Token": csrf,
        "Origin": BASE,
        "Referer": referer,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }


def is_gate(html):
    return "Проверка на достъпа" in html or 'data-challenge="' in html


def is_real(html):
    return "mobile-torrent-table" in html or "torrent-detail" in html or "torrent-panel" in html


def load_subresources(cookie_jar, page_html, page_url):
    """Simulate browser loading CSS, JS, probes from the page."""
    rh = res_headers(page_url)
    # CSS + JS from page HTML
    for static in STATIC_URLS:
        curl(cookie_jar, "GET_RESOURCE", BASE + static, rh)
    # Probe resources (site-support JS would load these)
    banner_m = BANNER_RE.search(page_html)
    all_probes = list(PROBE_URLS)
    if banner_m and banner_m.group(1).startswith("/"):
        all_probes.append(banner_m.group(1))
    for p in all_probes:
        cb = "?v=57&check=%d" % random.randint(100000, 999999)
        curl(cookie_jar, "GET_RESOURCE", BASE + p + cb, rh)
    # Favicon
    curl(cookie_jar, "GET_RESOURCE", BASE + "/public/assets/favicon.ico?v=10.17", rh)


def run_test(label, cookie_jar, delays, do_subresources):
    """Run a prove cycle with configurable delays and sub-resource loading."""
    print("\n--- %s ---" % label)
    page_url = BASE + "/"

    # 1. GET gate page
    gate = curl(cookie_jar, "GET", page_url, nav_headers())
    if not is_gate(gate):
        print("  Not a gate page (already proved?)")
        return gate

    csrf = CSRF_RE.search(gate).group(1)
    challenge = CHALLENGE_RE.search(gate).group(1)

    # 2. Load gate page sub-resources
    if do_subresources:
        print("  Loading gate sub-resources...")
        load_subresources(cookie_jar, gate, page_url)

    if delays.get("pre_prove"):
        print("  Waiting %ds before prove..." % delays["pre_prove"])
        time.sleep(delays["pre_prove"])

    # 3. Prove
    print("  POST /_access/prove...")
    resp = curl(cookie_jar, "POST", BASE + "/_access/prove",
                xhr_headers(csrf, page_url),
                json.dumps({"challenge": challenge, "report": REPORT}))
    data = json.loads(resp)
    print("  Prove:", json.dumps(data)[:100])
    next_url = data.get("next", "/")

    if delays.get("post_prove"):
        print("  Waiting %ds after prove..." % delays["post_prove"])
        time.sleep(delays["post_prove"])

    # 4. Follow next
    full_next = BASE + next_url
    real = curl(cookie_jar, "GET", full_next, nav_headers(page_url))
    csrf_m = CSRF_RE.search(real)
    if csrf_m:
        csrf = csrf_m.group(1)
    print("  Follow %s: is_gate=%s is_real=%s" % (next_url, is_gate(real), is_real(real)))

    if not is_real(real):
        print("  FAIL: didn't get real page on follow.")
        return None

    # 5. Load real page sub-resources
    if do_subresources:
        print("  Loading real page sub-resources...")
        load_subresources(cookie_jar, real, full_next)

    if delays.get("post_load"):
        print("  Waiting %ds after page load..." % delays["post_load"])
        time.sleep(delays["post_load"])

    # 6. Second GET (the real test)
    print("  GET / (second request)...")
    page2 = curl(cookie_jar, "GET", BASE + "/", nav_headers(full_next))
    print("  Second GET /: is_gate=%s is_real=%s" % (is_gate(page2), is_real(page2)))

    if is_real(page2):
        print("  ** SUCCESS: Session is permanent! **")
        # Also try search
        print("  GET /?q=matrix...")
        search = curl(cookie_jar, "GET", BASE + "/?q=matrix&lang=bg&sort=se&dir=desc",
                       nav_headers(BASE + "/"))
        print("  Search: is_gate=%s is_real=%s" % (is_gate(search), is_real(search)))
        return page2
    else:
        print("  FAIL: still single-use.")
        return None


def main():
    print("=" * 60)
    print("Maimuna: testing prove persistence with delays + sub-resources")
    print("=" * 60)

    # Test 1: No delays, no sub-resources (baseline)
    jar1 = tempfile.mktemp(suffix=".txt", prefix="mai1_")
    run_test("Test 1: baseline (no delays, no sub-resources)", jar1, {}, False)

    # Test 2: With sub-resources, no delays
    jar2 = tempfile.mktemp(suffix=".txt", prefix="mai2_")
    run_test("Test 2: sub-resources only", jar2, {}, True)

    # Test 3: With sub-resources + 3s delay after page load
    jar3 = tempfile.mktemp(suffix=".txt", prefix="mai3_")
    run_test("Test 3: sub-resources + 3s delay", jar3, {"post_load": 3}, True)

    # Test 4: With sub-resources + 5s delay after page load
    jar4 = tempfile.mktemp(suffix=".txt", prefix="mai4_")
    run_test("Test 4: sub-resources + 5s delay", jar4, {"post_load": 5}, True)

    # Test 5: With all delays (2s pre-prove, 1s post-prove, 5s post-load)
    jar5 = tempfile.mktemp(suffix=".txt", prefix="mai5_")
    run_test("Test 5: full delays (2+1+5s) + sub-resources", jar5,
             {"pre_prove": 2, "post_prove": 1, "post_load": 5}, True)

    # Clean up
    for f in [jar1, jar2, jar3, jar4, jar5]:
        try:
            os.unlink(f)
        except OSError:
            pass

    print("\n" + "=" * 60)
    print("ALL TESTS COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    sys.exit(main())
