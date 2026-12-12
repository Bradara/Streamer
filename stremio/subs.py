# -*- coding: utf-8 -*-
"""Bulgarian subtitles for Stremio, with the Kodi add-on's search and matching.

Stremio asks /subtitles/<type>/<id>/videoHash=..&videoSize=..&filename=...json for the video it
plays. The answer lists the best candidates; each url points back at /sub/<token>.srt, where the
token carries the candidate and what is known about the video, so that request needs no new search.
The file is fetched, unpacked, the episode's file chosen and converted to UTF-8 SRT only then.
"""
import hashlib
import json
import os
import shutil
import tempfile
import threading
from urllib.parse import urlencode

from . import rar
from .catalogs import cinemeta
from .common import b64d, b64e, log, memo, parse_id, parse_video_id, pmap, CACHE_DIR
from resources.lib import subtitles
from resources.lib.subtitles import sources
from resources.lib.providers.base import AUDIO_EXT
from resources.lib.subtitles.release import build_context

MAX_RESULTS = 8
CTX_KEEP = ("titles", "year", "season", "episode", "imdb", "file", "stem", "group", "source", "resolution")
CAND_DROP = ("reasons", "score", "exact")
FREE_SOURCES = ("sab", "unacs", "subsbg")

subtitles.LOG = log
sources.RAR_OPENER = rar.opener
# sources.CONFIG is module-wide: one user's keys at a time
_LOCK = threading.Lock()


def _configure(cfg):
    user = hashlib.sha1((cfg.get("os_user") or "").encode("utf-8")).hexdigest()[:12]
    sources.CONFIG.clear()
    sources.CONFIG.update({
        "cache_dir": os.path.join(CACHE_DIR, "subs", user),
        "opensubtitles": {"api_key": (cfg.get("os_key") or "").strip(),
                          "username": (cfg.get("os_user") or "").strip(),
                          "password": cfg.get("os_pass") or ""},
        "subsource": {"api_key": (cfg.get("ss_key") or "").strip()},
    })


def _source_ids(cfg):
    ids = [s for s in cfg.get("subs") or () if s in sources.SOURCES]
    if (cfg.get("os_key") or "").strip():
        ids.append("opensubtitles")
    if (cfg.get("ss_key") or "").strip():
        ids.append("subsource")
    return tuple(ids)


def context(type_, vid, extra):
    filename = extra.get("filename") or ""
    try:
        size = int(extra.get("videoSize") or 0)
    except ValueError:
        size = 0
    if vid.startswith("tt"):
        imdb, season, episode = parse_video_id(vid)
        cm = cinemeta("series" if season is not None else "movie", imdb)
        ctx = build_context("", filename, "", imdb, size)
        if cm["name"]:
            ctx["titles"] = [cm["name"]] + [t for t in ctx["titles"] if t != cm["name"]]
        ctx["year"] = cm["year"] or ctx["year"]
        if season is not None:
            ctx["season"], ctx["episode"] = season, episode
    else:
        prov_name, _, title, _ = parse_id(vid)
        # a rutor title knows the English name and year; other titles are release names
        rutor_title = title if prov_name == "rutor" else ""
        ctx = build_context(rutor_title, filename or title, title if prov_name != "rutor" else "", "", size)
    if extra.get("videoHash"):
        ctx["hash"] = extra["videoHash"]
    return ctx


def search(type_, vid, extra, cfg, base_url):
    """Stremio subtitle entries, best first."""
    if (extra.get("filename") or "").lower().endswith(AUDIO_EXT):
        return []  # an album track
    ctx = context(type_, vid, extra)
    if not ctx["titles"] and not ctx["imdb"]:
        return []
    lan = _lan_entry(ctx, cfg)
    ids = _source_ids(cfg)
    if not ids:
        return lan
    with _LOCK:
        _configure(cfg)
        ranked = subtitles.search(ctx, None, ids)
    small_ctx = {k: ctx.get(k) for k in CTX_KEEP}
    entries = []
    for cand in ranked[:MAX_RESULTS + 4]:
        slim = {k: v for k, v in cand.items() if k not in CAND_DROP}
        token = b64e(json.dumps({"c": slim, "x": small_ctx}, ensure_ascii=False, separators=(",", ":"),
                                default=str))
        entries.append((cand, token))

    # The free sites are fetched right away: an archive without a file for this video (or a RAR,
    # which Python cannot open) is left out instead of failing in the player. The ready text stays
    # in memory for the request that follows. OpenSubtitles counts every download against a daily
    # limit, so its files are fetched only when chosen.
    free = [(c, t) for c, t in entries if c["source"] in FREE_SOURCES]
    ok = dict(zip((t for _, t in free), pmap(lambda e: fetch(e[1], cfg), free, workers=8, timeout=20)))
    out = []
    for cand, token in entries:
        if token in ok and not ok[token]:
            continue
        out.append({
            "id": "streamer-%s" % cand["id"],
            "url": "%s/sub/%s.srt" % (base_url, token),
            "lang": "bul",
        })
    out = lan + out[:MAX_RESULTS]
    log("subtitles %s: %d found, %d offered" % (vid, len(ranked), len(out)))
    return out


def _lan_entry(ctx, cfg):
    """'From the computer': a subtitle server in the user's home network (stremio/subserver.py)
    picks the file when the TV asks for it. Vercel cannot reach it, so it is always offered."""
    base = (cfg.get("lan_subs") or "").strip().rstrip("/")
    if not base:
        return []
    if "://" not in base:
        base = "http://" + base
    query = {"imdb": ctx.get("imdb") or "", "t": "|".join(ctx.get("titles") or ()),
             "y": ctx.get("year") or "", "s": ctx.get("season") if ctx.get("season") is not None else "",
             "e": ctx.get("episode") if ctx.get("episode") is not None else "", "f": ctx.get("stem") or ""}
    url = "%s/match?%s" % (base, urlencode({k: v for k, v in query.items() if v != ""}))
    return [{"id": "streamer-lan", "url": url, "lang": "bul"}]


def fetch(token, cfg):
    """(text, extension) of one candidate, ready to serve; None when it has no usable file."""
    return memo(("sub", token), 3600, lambda: _download(token, cfg))


def _download(token, cfg):
    data = json.loads(b64d(token).decode("utf-8"))
    cand, ctx = data["c"], data["x"]
    ctx.setdefault("stem", os.path.splitext(ctx.get("file") or "")[0])
    tmp = tempfile.mkdtemp(prefix="sub", dir=_tmp_root())
    try:
        if cand["source"] in FREE_SOURCES:
            path = subtitles.download(cand, ctx, cand.get("fps"), tmp)
        else:  # needs the user's keys from sources.CONFIG
            with _LOCK:
                _configure(cfg)
                path = subtitles.download(cand, ctx, cand.get("fps"), tmp)
        if not path:
            return None
        with open(path, encoding="utf-8-sig") as fh:
            return fh.read(), path.rsplit(".", 1)[-1]
    except Exception as e:
        log("subtitle %s: %r" % (cand.get("id"), e))
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _tmp_root():
    d = os.path.join(CACHE_DIR, "tmp")
    os.makedirs(d, exist_ok=True)
    return d
