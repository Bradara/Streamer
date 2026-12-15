# -*- coding: utf-8 -*-
"""YouTube channels of TV stations in Stremio (resources/lib/youtube.py), type "channel".

A channel is streamer:yt:<channel id>; its videos are streamer:yt:<channel id>:<video id>, where the
video id "live" stands for whatever is on air when it is opened. Stremio plays them with YouTube's player.
"""
from .common import enabled, memo, parallel
from resources.lib import youtube

PREFIX = "streamer:yt:"


def manifest_catalogs(cfg):
    if not enabled(cfg, "tv"):
        return []
    groups = list(dict.fromkeys(c["group"] for c in youtube.CHANNELS))
    return [{"id": "yt_tv", "type": "channel", "name": "YouTube канали",
             "extra": [{"name": "search"}, {"name": "genre", "options": groups}]}]


def _card(c):
    return {"id": PREFIX + c["id"], "type": "channel", "name": c["name"], "posterShape": "square",
            "poster": c["logo"], "logo": c["logo"], "genres": [c["group"]], "description": c["group"]}


def catalog(cid, extra, cfg):
    if cid != "yt_tv" or not enabled(cfg, "tv"):
        return []
    search = (extra.get("search") or "").strip().lower()
    genre = extra.get("genre")
    return [_card(c) for c in youtube.CHANNELS
            if search in c["name"].lower() and (not genre or c["group"] == genre)]


def _live(channel):
    return memo(("yt_live", channel), 300, lambda: youtube.live_video(channel))


def meta(sid):
    """The channel's page, or None for a channel that is not in the list."""
    channel = sid[len(PREFIX):].split(":")[0]
    c = youtube.BY_ID.get(channel)
    if not c:
        return None
    live, videos = parallel([lambda: _live(channel),
                             lambda: memo(("yt_new", channel), 900, lambda: youtube.latest(channel))], 20)
    base = PREFIX + channel
    out = [{"id": "%s:%s" % (base, v["id"]), "title": v["title"], "released": v["published"],
            "thumbnail": v["thumb"], "overview": v["plot"][:500]} for v in videos or [] if v["id"] != live]
    if live:
        newest = max([v["released"] for v in out] or ["2026-01-01T00:00:00+00:00"])
        out.insert(0, {"id": base + ":live", "title": "▶ На живо", "released": newest,
                       "thumbnail": youtube.THUMB % live})
    return dict(_card(c), videos=out)


def streams(sid):
    channel, _, video = sid[len(PREFIX):].partition(":")
    if channel not in youtube.BY_ID:
        return []
    on_air = video == "live"
    video = _live(channel) if on_air else video
    if not video:
        return []
    return [{"name": "YouTube\nНа живо" if on_air else "YouTube", "description": youtube.BY_ID[channel]["name"],
             "ytId": video},
            {"name": "YouTube\nприложение", "description": "Отваря видеото в YouTube",
             "externalUrl": "https://www.youtube.com/watch?v=" + video}]
