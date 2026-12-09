# -*- coding: utf-8 -*-
"""HTTP helpers. Pure Python (no Kodi imports) so they can be tested outside Kodi."""
import json
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (Linux; Android 12; Kodi) Streamer/0.1"
TIMEOUT = 25


def build_url(url, params=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    return url


def open_url(url, params=None, headers=None, timeout=TIMEOUT):
    req = urllib.request.Request(build_url(url, params))
    req.add_header("User-Agent", USER_AGENT)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    return urllib.request.urlopen(req, timeout=timeout)


def get(url, params=None, headers=None, timeout=TIMEOUT):
    with open_url(url, params, headers, timeout) as resp:
        return resp.read()


def get_json(url, params=None, headers=None, timeout=TIMEOUT):
    return json.loads(get(url, params, headers, timeout).decode("utf-8"))


def download(url, dest_path, progress=None, chunk=64 * 1024, timeout=60):
    """Download url to dest_path. progress(done_bytes, total_bytes) -> False cancels.

    Writes to a .part file first so an interrupted download never looks complete.
    `timeout` is per socket operation, i.e. how long a stalled transfer may wait.
    Returns True on success, False if cancelled.
    """
    import os
    tmp = dest_path + ".part"
    cancelled = False
    try:
        with open_url(url, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(tmp, "wb") as fh:
                while True:
                    data = resp.read(chunk)
                    if not data:
                        break
                    fh.write(data)
                    done += len(data)
                    if progress and progress(done, total) is False:
                        cancelled = True
                        break
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    if cancelled or done == 0 or (total and done < total):
        os.remove(tmp)
        return False
    os.replace(tmp, dest_path)
    return True
