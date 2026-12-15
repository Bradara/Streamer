# -*- coding: utf-8 -*-
"""Shared helpers of the Stremio add-on: paths, config, ids, small caches, parallel calls.

The providers, subtitles and TMDB code are the Kodi add-on's own (plugin.video.streamer/resources/lib),
which is pure Python: this folder only puts it on sys.path.
"""
import base64
import json
import os
import re
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, wait

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KODI_ADDON = os.path.join(ROOT, "plugin.video.streamer")
if KODI_ADDON not in sys.path:
    sys.path.insert(0, KODI_ADDON)

from resources.lib import meta  # noqa: E402

VERSION = "0.6.0"
# Vercel lets functions write only to /tmp, and it is emptied when the instance goes away
CACHE_DIR = os.environ.get("STREAMER_CACHE") or os.path.join(tempfile.gettempdir(), "streamer")
LANG = "bg-BG"
ID_PREFIX = "streamer:"
# A film or show with an IMDb id, listed by our catalogs while a TMDB key is set. Stremio takes a
# meta page from the first add-on that offers one for an id, which for tt... is always Cinemeta
# (English); with its own prefix the page comes from us, in Bulgarian. Its videos keep the plain
# tt... ids, so every add-on is still asked for streams and subtitles.
BG_PREFIX = "stbg:"


def plain_id(vid):
    return vid[len(BG_PREFIX):] if vid.startswith(BG_PREFIX) else vid


def log(msg):
    print("[streamer] %s" % msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- base64 (url-safe, no padding)

def b64e(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(text):
    text = text.strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------- user config (in the add-on URL)

PROVIDERS = ("tpb", "yts", "eztv", "rutor", "archive", "tv")
SUB_SOURCES = ("sab", "unacs", "subsbg")
DEFAULTS = {
    "providers": list(PROVIDERS),
    "subs": list(SUB_SOURCES),
    "tmdb": "",
    "os_key": "", "os_user": "", "os_pass": "",
    "ss_key": "",
    "rutor_url": "",
    "lan_subs": "",
    "tv_m3u": "",
}


def parse_config(segment):
    cfg = dict(DEFAULTS)
    if segment:
        try:
            data = json.loads(b64d(segment).decode("utf-8"))
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
        except Exception:
            log("bad config segment")
    return cfg


def enabled(cfg, provider):
    return provider in (cfg.get("providers") or ())


def tmdb(cfg):
    key = (cfg.get("tmdb") or "").strip()
    return meta.Tmdb(key, LANG, CACHE_DIR) if key else None


# ---------------------------------------------------------------- ids of items that have no IMDb id

def make_id(provider, item_id, title=""):
    """streamer:<provider>:<item id>:<title>, both base64. The title rides along for the
    meta page and the subtitle search, so they need no extra lookup."""
    return "%s%s:%s:%s" % (ID_PREFIX, provider, b64e(item_id), b64e((title or "")[:160]))


def parse_id(sid):
    """-> (provider, item_id, title, oindex or None). oindex is the file of a series episode."""
    parts = sid.split(":")
    provider = parts[1]
    item_id = b64d(parts[2]).decode("utf-8")
    title = b64d(parts[3]).decode("utf-8") if len(parts) > 3 and parts[3] else ""
    oindex = int(parts[4]) if len(parts) > 4 and parts[4].lstrip("-").isdigit() else None
    return provider, item_id, title, oindex


def parse_video_id(vid):
    """'tt0903747:2:5' -> ('tt0903747', 2, 5); 'tt0133093' -> ('tt0133093', None, None)."""
    parts = vid.split(":")
    season = int(parts[1]) if len(parts) > 2 else None
    episode = int(parts[2]) if len(parts) > 2 else None
    return parts[0], season, episode


# ---------------------------------------------------------------- caches

_MEMO = {}
_MEMO_LOCK = threading.Lock()
MEMO_MAX = 800


def memo(key, ttl, fn):
    """fn() cached in memory for ttl seconds (lives as long as the warm instance)."""
    now = time.time()
    with _MEMO_LOCK:
        hit = _MEMO.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = fn()
    with _MEMO_LOCK:
        if len(_MEMO) >= MEMO_MAX:
            for k, _ in sorted(_MEMO.items(), key=lambda kv: kv[1][0])[:MEMO_MAX // 4]:
                _MEMO.pop(k, None)
        _MEMO[key] = (now, value)
    return value


# ---------------------------------------------------------------- parallel calls

def parallel(calls, timeout):
    """Run the functions at the same time; their results in order, None for a failure or timeout."""
    if not calls:
        return []
    pool = ThreadPoolExecutor(max_workers=len(calls))
    futures = [pool.submit(fn) for fn in calls]
    done, _ = wait(futures, timeout=timeout)
    out = []
    for fn, f in zip(calls, futures):
        name = getattr(fn, "__name__", "call")
        if f not in done:
            log("%s: timed out" % name)
            out.append(None)
        elif f.exception():
            e = f.exception()
            log("%s failed: %s" % (name, "".join(traceback.format_exception_only(type(e), e)).strip()))
            out.append(None)
        else:
            out.append(f.result())
    pool.shutdown(wait=False)
    return out


def pmap(fn, items, workers=12, timeout=20):
    """[fn(x) for x in items] in parallel; None where it failed."""
    items = list(items)
    if not items:
        return []
    pool = ThreadPoolExecutor(max_workers=min(workers, len(items)))
    futures = [pool.submit(fn, x) for x in items]
    done, _ = wait(futures, timeout=timeout)
    out = [f.result() if f in done and not f.exception() else None for f in futures]
    pool.shutdown(wait=False)
    return out


# ---------------------------------------------------------------- torrents

BTIH = re.compile(r"urn:btih:([0-9a-zA-Z]{32,40})")


def info_hash(magnet_or_hash):
    """Hex info hash (lower case) from a magnet or a hash, base32 ones converted."""
    text = magnet_or_hash or ""
    m = BTIH.search(text)
    h = m.group(1) if m else text.strip()
    if len(h) == 32:
        try:
            return base64.b32decode(h.upper()).hex()
        except Exception:
            return None
    return h.lower() if re.fullmatch(r"[0-9a-fA-F]{40}", h) else None


def magnet_trackers(magnet):
    import urllib.parse
    query = urllib.parse.urlsplit(magnet or "").query
    return [v for k, v in urllib.parse.parse_qsl(query) if k == "tr"]


def human_size(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return ""
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (n, unit)
        n /= 1024
    return "%.1f TB" % n
