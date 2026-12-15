# -*- coding: utf-8 -*-
"""Live TV and radio in Stremio: the free channels and the user's own M3U playlist (resources/lib/tv.py).

A channel is streamer:tv:<channel id>:<name>, type "tv". Channels of the playlist are identified by
name, so a name that repeats in it is one card with several streams.
"""
from .common import enabled, make_id, memo, parse_id
from resources.lib import tv

PREFIX = "streamer:tv:"
PAGE = 100
FREE = {"tv_free": tv.CHANNELS, "radio_free": tv.RADIO}


def _playlist(cfg):
    url = (cfg.get("tv_m3u") or "").strip()
    return memo(("tv_m3u", url), 1800, lambda: tv.load_playlist(url, timeout=20)) if url else []


def manifest_catalogs(cfg):
    if not enabled(cfg, "tv"):
        return []
    out = [{"id": "tv_free", "type": "tv", "name": "Телевизия на живо",
            "extra": [{"name": "search"}, {"name": "genre", "options": tv.groups(tv.CHANNELS)}]},
           {"id": "radio_free", "type": "tv", "name": "Радио",
            "extra": [{"name": "search"}, {"name": "genre", "options": tv.groups(tv.RADIO)}]}]
    if (cfg.get("tv_m3u") or "").strip():
        out.append({"id": "tv_m3u", "type": "tv", "name": "Моите канали",
                    "extra": [{"name": "search"}, {"name": "skip"}]})
    return out


def _card(c):
    card = {"id": make_id("tv", c["id"], c["name"]), "type": "tv", "name": c["name"],
            "posterShape": "square", "genres": [c["group"]], "description": c["group"]}
    if c["logo"]:
        card.update(poster=c["logo"], logo=c["logo"])
    return card


def catalog(cid, extra, cfg):
    if not enabled(cfg, "tv") or cid not in FREE and cid != "tv_m3u":
        return []
    channels = FREE[cid] if cid in FREE else _playlist(cfg)
    search = (extra.get("search") or "").strip().lower()
    if search:
        channels = [c for c in channels if search in c["name"].lower()]
    if extra.get("genre"):
        channels = [c for c in channels if c["group"] == extra["genre"]]
    channels = list({c["id"]: c for c in reversed(channels)}.values())[::-1]  # the first of each id
    try:
        skip = max(int(extra.get("skip") or 0), 0)
    except ValueError:
        skip = 0
    return [_card(c) for c in channels[skip:skip + PAGE]]


def _find(sid, cfg):
    wanted = parse_id(sid)[1]
    return [c for c in tv.CHANNELS + tv.RADIO if c["id"] == wanted] or \
        [c for c in _playlist(cfg) if c["id"] == wanted]


def meta(sid, cfg):
    found = _find(sid, cfg)
    if found:
        return dict(_card(found[0]), id=sid)
    return {"id": sid, "type": "tv", "name": parse_id(sid)[2], "description": "Каналът вече не е в списъка."}


def streams(sid, cfg):
    out = []
    for c in _find(sid, cfg):
        hints = {"notWebReady": bool(c["headers"]) or not c["url"].lower().startswith("https://")}
        if c["headers"]:
            hints["proxyHeaders"] = {"request": c["headers"]}
        out.append({"name": "Streamer\nНа живо", "description": c["name"], "url": c["url"],
                    "behaviorHints": hints})
    return out
