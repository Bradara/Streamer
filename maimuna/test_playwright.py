#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test maimuna.ru with Playwright: gate bypass + login + search + magnet."""
import re
import sys
import time
from playwright.sync_api import sync_playwright

BASE = "https://maimuna.ru"


def wait_for_real_page(page, timeout=25000):
    try:
        page.wait_for_selector(
            ".mobile-torrent-table, .torrent-panel, .torrent-detail, "
            "h1, form[action='/login']",
            timeout=timeout)
        return True
    except Exception:
        return False


def main():
    username = sys.argv[1] if len(sys.argv) > 1 else ""
    password = sys.argv[2] if len(sys.argv) > 2 else ""

    print("=" * 60)
    print("Maimuna Playwright test")
    print("Username:", username or "(anonymous)")
    print("=" * 60)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36",
            locale="bg-BG",
        )
        page = context.new_page()

        # Block pulse/revoke — pulse 403 on new session corrupts auth cookie
        page.route("**/_access/pulse", lambda route: route.abort())
        page.route("**/_access/revoke", lambda route: route.abort())

        # --- Step 1: Homepage (gate resolves) ---
        print("\n--- Step 1: Homepage ---")
        t0 = time.time()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        wait_for_real_page(page)
        print("  %.1fs  URL: %s  Title: %s" % (
            time.time() - t0, page.url, page.title()))

        # --- Step 2: Login ---
        if username:
            print("\n--- Step 2: Login ---")
            t0 = time.time()
            page.goto(BASE + "/login", wait_until="domcontentloaded")
            page.wait_for_selector('input[name="identity"]', timeout=30000)
            print("  Login page in %.1fs" % (time.time() - t0))

            page.fill('input[name="identity"]', username)
            page.fill('input[name="password"]', password)
            page.locator('button.gold.big[type="submit"]').click()
            time.sleep(8)
            page.wait_for_load_state("domcontentloaded")
            wait_for_real_page(page)

            html = page.content()
            if "Изход" in html or "logout" in html.lower():
                print("  ** LOGGED IN **  URL: %s" % page.url)
            elif "Невалиден" in html:
                print("  ** LOGIN FAILED: invalid credentials **")
                browser.close()
                return 1
            else:
                print("  Login unclear. URL: %s  len=%d" % (page.url, len(html)))

        # --- Step 3: Homepage content ---
        print("\n--- Step 3: Homepage ---")
        t0 = time.time()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        wait_for_real_page(page)
        html = page.content()
        names = re.findall(r'class="torrent-name"[^>]*>([^<]+)', html)
        print("  %.1fs  Torrents: %d" % (time.time() - t0, len(names)))
        for n in names[:5]:
            print("    -", n.strip()[:70])

        # --- Step 4: Search ---
        print("\n--- Step 4: Search 'matrix' ---")
        t0 = time.time()
        page.goto(BASE + "/?q=matrix&lang=bg&sort=se&dir=desc",
                  wait_until="domcontentloaded")
        wait_for_real_page(page)
        print("  %.1fs  URL: %s" % (time.time() - t0, page.url))
        is_login = "/login" in page.url
        if is_login:
            print("  Redirected to login (search requires auth)")
        else:
            html2 = page.content()
            names2 = re.findall(r'class="torrent-name"[^>]*>([^<]+)', html2)
            print("  Results: %d" % len(names2))
            for n in names2[:5]:
                print("    -", n.strip()[:70])

        # --- Step 5: Torrent detail + magnet ---
        if not is_login:
            html2 = page.content()
            tid = re.search(r'href="/torrent/(\d+)"', html2)
            if tid:
                torrent_id = tid.group(1)
                print("\n--- Step 5: Detail /torrent/%s ---" % torrent_id)
                t0 = time.time()
                page.goto(BASE + "/torrent/%s" % torrent_id,
                          wait_until="domcontentloaded")
                wait_for_real_page(page)
                html3 = page.content()
                h1 = re.search(r"<h1>([^<]+)</h1>", html3)
                intent = re.search(r'data-intent-url="([^"]+)"', html3)
                print("  %.1fs  Title: %s" % (
                    time.time() - t0,
                    h1.group(1).strip() if h1 else "?"))
                print("  Intent URL:", intent.group(1) if intent else "not found")

                if intent:
                    print("\n--- Step 6: Magnet ---")
                    dl_btn = page.query_selector('[data-intent-url]')
                    if dl_btn:
                        dl_btn.click()
                        time.sleep(5)
                    html4 = page.content()
                    magnet = re.search(r'(magnet:\?[^"<\s]+)', html4)
                    if magnet:
                        print("  ** MAGNET: %s... **" % magnet.group(1)[:80])
                    else:
                        mag_el = page.query_selector('[href^="magnet:"]')
                        if mag_el:
                            print("  ** MAGNET: %s... **" %
                                  mag_el.get_attribute("href")[:80])
                        else:
                            print("  Magnet not found in page")

        # --- Cookies ---
        print("\n--- Cookies ---")
        for c in context.cookies():
            if "maimuna" in c.get("domain", ""):
                print("  %s = %s..." % (c["name"], str(c["value"])[:40]))

        browser.close()

    print("\n" + "=" * 60)
    print("TEST COMPLETE")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
