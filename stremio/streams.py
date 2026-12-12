# -*- coding: utf-8 -*-
"""Stremio streams.

tt... (any film or episode in Stremio):  YTS, The Pirate Bay, rutor.info (films);
                                         EZTV, The Pirate Bay, rutor.info (episodes, also from season packs)
streamer:... (our own catalog items):     the files of that torrent / Internet Archive item

Stremio plays torrents itself: a stream is an info hash plus the file index (fileIdx) when the
torrent holds more than the one video. Without fileIdx Stremio takes the largest file.
"""
import hashlib
import html
import os
import re
import urllib.parse

from .catalogs import cinemeta, files, media_files, provider
from .common import (enabled, human_size, info_hash, log, magnet_trackers, memo, parallel, parse_id,
                     parse_video_id, pmap, CACHE_DIR)
from resources.lib import net
from resources.lib.bencode import torrent_info
from resources.lib.providers import Eztv, Tpb, Yts
from resources.lib.providers import rutor as rutor_mod, tpb as tpb_mod, yts as yts_mod
from resources.lib.providers.base import AUDIO, VIDEO, file_kind
from resources.lib.subtitles.release import (norm_title, parse_rutor_title, resolution, season_episode,
                                             title_from_filename)

TIMEOUT = 25           # all sources together
PACKS_TO_OPEN = 4      # season packs whose file list is fetched to find the episode
MAX_STREAMS = 60
TPB_MOVIE_CATS = ("201", "202", "207", "209", "211")
TPB_SERIES_CATS = ("205", "208")
RUTOR_MOVIE_CATS = (1, 5, 7, 10, 12)
RUTOR_SERIES_CATS = (4, 16)
# several films in one torrent: the largest file is rarely the one asked for
PACK = re.compile(r"\b(pack|collection|trilog\w*|quadrilog\w*|duolog\w*|saga|anthology|complete)\b"
                  r"|\b\d\s*-\s*\d\b|\b(19|20)\d\d\s*-\s*(19|20)\d\d\b|коллекция|трилогия|дилогия", re.I)
MAGNET_RE = re.compile(r'href="(magnet:\?[^"]+)"')


# ---------------------------------------------------------------- one stream

def torrent_stream(source, h, release, size=0, seeds=None, file_idx=None, filename=None,
                   trackers=(), file_size=None):
    res = resolution(release)
    label = {"2160": "4K"}.get(res, (res + "p") if res else "")
    lines = [release]
    if filename and os.path.basename(filename) != release:
        lines.append(os.path.basename(filename))
    stats = []
    if seeds is not None:
        stats.append("👤 %s" % seeds)
    if size:
        stats.append("💾 %s" % human_size(size))
    stats.append("⚙ %s" % source)
    lines.append("  ".join(stats))
    s = {
        "name": "Streamer\n%s" % (label or source),
        # only "description": stremio-core reads "title" as another name for it, and a stream with
        # both is a duplicate field there, which throws away the whole list
        "description": "\n".join(lines),
        "infoHash": h,
        "sources": ["tracker:" + t for t in trackers] + ["dht:" + h],
        "behaviorHints": {
            "bingeGroup": "streamer-%s-%s" % (source.lower(), label or "sd"),
            # Stremio passes it on to subtitle add-ons: the release name drives our matching
            "filename": os.path.basename(filename or release),
        },
        "_seeds": int(seeds or 0),
    }
    if file_idx is not None:
        s["fileIdx"] = file_idx
    if file_size:
        s["behaviorHints"]["videoSize"] = int(file_size)
    return s


def _finish(streams):
    """Drop duplicate torrents (the same file from two sites), most seeded first."""
    seen, out = {}, []
    for s in sorted((s for s in streams if s), key=lambda s: -s.get("_seeds", 0)):
        key = (s.get("infoHash"), s.get("fileIdx"), s.get("url"))
        kept = seen.get(key)
        if kept:
            # YTS and EZTV know the real file name and size: better for the subtitle search
            if s["behaviorHints"].get("videoSize") and not kept["behaviorHints"].get("videoSize"):
                kept["behaviorHints"].update(filename=s["behaviorHints"]["filename"],
                                             videoSize=s["behaviorHints"]["videoSize"])
            continue
        seen[key] = s
        s.pop("_seeds", None)
        out.append(s)
    return out[:MAX_STREAMS]


def pick_episode(entries, season, episode):
    """Index of the episode's video in a torrent's [(path, size)], or None."""
    best = None
    for i, (path, size) in enumerate(entries):
        if file_kind(path) != VIDEO or re.search(r"\bsample\b", path, re.I):
            continue
        base = os.path.basename(path)
        s, e = season_episode(base)
        if e is None:
            lead = re.match(r"^(\d{1,3})\b", base)
            e = int(lead.group(1)) if lead else None
        if s is None:
            s = season_episode(path)[0]  # the season folder
        if e == episode and (s is None or s == season):
            if best is None or size > best[1]:
                best = (i, size, path)
    return best


# ---------------------------------------------------------------- tt... : films

def yts_movie(imdb):
    yts = Yts()
    data = net.get_json(yts.base + "list_movies.json", {"query_term": imdb, "limit": 5}, timeout=15)
    out = []
    for m in (data.get("data") or {}).get("movies") or []:
        if m.get("imdb_code") != imdb:
            continue
        title = m.get("title_english") or m.get("title") or ""
        dotted = ".".join(title.replace(":", "").replace("'", "").split())
        for t in m.get("torrents") or []:
            source = yts_mod.SOURCE_NAME.get(t.get("type", ""), (t.get("type") or "").upper())
            name = "%s.%s.%s.%s.%s-YTS" % (dotted, m.get("year", ""), t.get("quality", ""), source,
                                          t.get("video_codec") or "x264")
            h = info_hash(t.get("hash"))
            if h:
                out.append(torrent_stream("YTS", h, name, t.get("size_bytes"), t.get("seeds"),
                                          filename=name + ".mp4", trackers=yts_mod.TRACKERS,
                                          file_size=t.get("size_bytes")))
    return out


def _tpb_query(q):
    tpb = Tpb()
    data = memo(("apibay", q), 1800, lambda: net.get_json(tpb.base + "/q.php", {"q": q, "cat": 200}, timeout=15))
    return [t for t in data or [] if str(t.get("id")) != "0" and t.get("info_hash")]


def tpb_movie(imdb):
    out = []
    for t in _tpb_query(imdb):
        name = html.unescape(t.get("name") or "")
        if str(t.get("category")) not in TPB_MOVIE_CATS or PACK.search(name):
            continue
        single = str(t.get("num_files")) == "1"
        out.append(torrent_stream("TPB", t["info_hash"].lower(), name, t.get("size"), t.get("seeders"),
                                  trackers=tpb_mod.TRACKERS, file_size=t.get("size") if single else None))
    return out


def _rutor_rows(rutor, query, category):
    """[(id, title, info_hash, seeds)] of a rutor search (most seeded first)."""
    path = "/search/0/%d/000/%d/%s" % (category, rutor_mod.SORT_SEEDS, urllib.parse.quote(query))
    page = memo(("rutor_html", rutor.base, path), 1800, lambda: rutor._get(path))
    rows = []
    for m in rutor_mod.ROW_RE.finditer(page):
        row = m.group(1)
        link = rutor_mod.LINK_RE.search(row)
        magnet = MAGNET_RE.search(row)
        if not link or not magnet:
            continue
        seeds = rutor_mod.SEEDS_RE.search(row)
        size = rutor_mod.SIZE_RE.findall(row)
        rows.append({
            "id": link.group(1),
            "title": html.unescape(link.group(2)).strip(),
            "magnet": html.unescape(magnet.group(1)),
            "seeds": int(seeds.group(1)) if seeds else 0,
            "size": "%s %s" % size[-1] if size else "",
        })
    return rows


def _rutor_size(text):
    m = re.match(r"([\d.]+)\s*(\w+)", text or "")
    if not m:
        return 0
    mult = {"KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}.get(m.group(2).upper(), 1)
    return int(float(m.group(1)) * mult)


def _same_title(rutor_title, wanted):
    want = norm_title(wanted)
    return bool(want) and any(norm_title(t) == want for t in parse_rutor_title(rutor_title)["titles"])


def rutor_movie(cfg, imdb, name, year):
    if not name:
        return []
    rutor = provider("rutor", cfg)
    results = pmap(lambda c: _rutor_rows(rutor, name, c), RUTOR_MOVIE_CATS, timeout=20)
    out = []
    for row in (r for res in results if res for r in res):
        p = parse_rutor_title(row["title"])
        if not _same_title(row["title"], name) or p["season"] is not None or PACK.search(row["title"]):
            continue
        if year and p["year"] and abs(p["year"] - year) > 1:
            continue
        h = info_hash(row["magnet"])
        if h:
            out.append(torrent_stream("rutor", h, row["title"], _rutor_size(row["size"]), row["seeds"],
                                      trackers=magnet_trackers(row["magnet"])))
    return out


# ---------------------------------------------------------------- tt... : episodes

def eztv_episode(imdb, season, episode):
    eztv = Eztv(cache_dir=os.path.join(CACHE_DIR, "eztv"))
    torrents = memo(("eztv", imdb), 1800, lambda: eztv._show_torrents(imdb))
    out = []
    for t in torrents:
        if _int(t.get("season")) != season or _int(t.get("episode")) != episode:
            continue
        h = info_hash(t.get("hash") or t.get("magnet_url"))
        if h:
            name = t.get("filename") or t.get("title") or ""
            out.append(torrent_stream("EZTV", h, re.sub(r"\s+EZTV$", "", t.get("title") or name), t.get("size_bytes"),
                                      t.get("seeds"), filename=name, trackers=magnet_trackers(t.get("magnet_url")),
                                      file_size=t.get("size_bytes")))
    return out


def tpb_episode(imdb, name, season, episode):
    found = {}
    queries = [imdb] + (["%s S%02dE%02d" % (name, season, episode), "%s S%02d" % (name, season)] if name else [])
    for res in pmap(_tpb_query, queries, timeout=15):
        for t in res or []:
            found.setdefault(t["info_hash"], t)
    out, packs = [], []
    for t in found.values():
        title = html.unescape(t.get("name") or "")
        if str(t.get("category")) not in TPB_SERIES_CATS:
            continue
        if t.get("imdb") != imdb and norm_title(re.split(r"\s+S\d", title_from_filename(title)[0], flags=re.I)[0]) \
                != norm_title(name):
            continue
        s, e = season_episode(title)
        if s == season and e == episode:
            single = str(t.get("num_files")) == "1"
            out.append(torrent_stream("TPB", t["info_hash"].lower(), title, t.get("size"), t.get("seeders"),
                                      trackers=tpb_mod.TRACKERS, file_size=t.get("size") if single else None))
        elif s == season and e is None:
            packs.append(t)
    packs.sort(key=lambda t: -_int(t.get("seeders")))
    tpb = Tpb()

    def open_pack(t):
        entries = memo(("tpb_files", t["id"]), 86400, lambda: tpb._file_list(t["id"]))
        hit = pick_episode(entries or [], season, episode)
        if not hit:
            return None
        title = html.unescape(t.get("name") or "")
        return torrent_stream("TPB", t["info_hash"].lower(), title, hit[1], t.get("seeders"), file_idx=hit[0],
                              filename=hit[2], trackers=tpb_mod.TRACKERS, file_size=hit[1])
    out.extend(pmap(open_pack, packs[:PACKS_TO_OPEN], timeout=15))
    return out


def rutor_episode(cfg, imdb, name, season, episode):
    if not name:
        return []
    rutor = provider("rutor", cfg)
    results = pmap(lambda c: _rutor_rows(rutor, name, c), RUTOR_SERIES_CATS, timeout=20)
    rows = [r for res in results if res for r in res]
    rows = [r for r in rows if _same_title(r["title"], name)
            and parse_rutor_title(r["title"])["season"] in (season, None)]
    rows.sort(key=lambda r: -r["seeds"])
    host = urllib.parse.urlsplit(rutor.base)

    def open_torrent(row):
        url = "%s://d.%s/download/%s" % (host.scheme, host.netloc, row["id"])
        _, entries, _ = memo(("rutor_torrent", row["id"]), 3600, lambda: torrent_info(net.get(url, timeout=15)))
        hit = pick_episode(entries, season, episode)
        if not hit:
            return None
        h = info_hash(row["magnet"])
        return h and torrent_stream("rutor", h, row["title"], hit[1], row["seeds"], file_idx=hit[0],
                                    filename=hit[2], trackers=magnet_trackers(row["magnet"]), file_size=hit[1])
    return pmap(open_torrent, rows[:PACKS_TO_OPEN], timeout=20)


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- entry points

def streams(type_, vid, cfg):
    if vid.startswith("tt"):
        return _finish(_imdb_streams(type_, vid, cfg))
    if vid.startswith("streamer:"):
        return _finish(_own_streams(vid, cfg))
    return []


def _imdb_streams(type_, vid, cfg):
    imdb, season, episode = parse_video_id(vid)
    cm = cinemeta("series" if season is not None else "movie", imdb)
    name, year = cm["name"], cm["year"]
    calls = []
    if season is None:
        if enabled(cfg, "yts"):
            calls.append(lambda: yts_movie(imdb))
        if enabled(cfg, "tpb"):
            calls.append(lambda: tpb_movie(imdb))
        if enabled(cfg, "rutor"):
            calls.append(lambda: rutor_movie(cfg, imdb, name, year))
    else:
        if enabled(cfg, "eztv"):
            calls.append(lambda: eztv_episode(imdb, season, episode))
        if enabled(cfg, "tpb"):
            calls.append(lambda: tpb_episode(imdb, name, season, episode))
        if enabled(cfg, "rutor"):
            calls.append(lambda: rutor_episode(cfg, imdb, name, season, episode))
    out = []
    for res in parallel(calls, TIMEOUT):
        out.extend(res or [])
    log("streams %s: %d" % (vid, len(out)))
    return out


NOT_WEB_READY_AUDIO = (".flac", ".wma", ".wav", ".ape")


def _own_streams(sid, cfg):
    prov_name, item_id, title, oindex = parse_id(sid)
    det = files(prov_name, item_id, cfg)
    kind, media = media_files(det, prov_name)
    if oindex is not None:
        media = [f for f in media if f.get("oindex") == oindex] if oindex >= 0 else \
            media[-oindex - 1:-oindex]
    out = []
    source = {"rutor": "rutor", "tpb": "TPB", "archive": "Internet Archive", "yts": "YTS"}.get(prov_name, prov_name)
    # the same group for every file of one torrent / item: Stremio then plays the next episode
    # (the next track of an album) by itself
    group = "streamer-%s" % hashlib.sha1(("%s:%s" % (prov_name, item_id)).encode("utf-8")).hexdigest()[:12]
    for f in media:
        base = os.path.basename(f["name"])
        ext = os.path.splitext(base)[1].lower()
        if f.get("url"):  # Internet Archive: plain HTTP
            if kind == AUDIO:
                label, web_ready, rank = ext.lstrip(".").upper(), ext not in NOT_WEB_READY_AUDIO, 1
            else:  # mp4 first: Stremio plays it everywhere
                label, web_ready, rank = "HTTP", ext in (".mp4", ".webm"), 2 if ext == ".mp4" else 1
            out.append({
                "name": "Streamer\n%s" % label,
                "description": "%s\n💾 %s  ⚙ %s" % (base, human_size(f.get("size")), source),
                "url": f["url"],
                "behaviorHints": {"filename": base, "videoSize": int(f.get("size") or 0),
                                  "notWebReady": not web_ready, "bingeGroup": group},
                "_seeds": rank,
            })
            continue
        magnet = f.get("torrent") or det.get("torrent") or ""
        h = info_hash(magnet)
        if not h:
            continue
        s = torrent_stream(source, h, title or det.get("name") or f["name"], f.get("size"),
                           file_idx=f.get("oindex"), filename=f["name"],
                           trackers=magnet_trackers(magnet), file_size=f.get("size"))
        s["behaviorHints"]["bingeGroup"] = group
        if kind == AUDIO:
            s["name"] = "Streamer\n%s" % ext.lstrip(".").upper()
            s["behaviorHints"]["notWebReady"] = ext in NOT_WEB_READY_AUDIO
        # biggest file first for one film; episodes and tracks are one file each anyway
        s["_seeds"] = int(f.get("size") or 0)
        out.append(s)
    return out
