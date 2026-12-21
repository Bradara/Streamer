# -*- coding: utf-8 -*-
"""Stremio catalogs (rows on the board, with search) and meta pages of items without an IMDb id.

Items with an IMDb id (YTS, most of The Pirate Bay) are listed as tt... so Stremio opens them
with Cinemeta and every add-on can add streams; our stream handler finds torrents for any tt.
rutor.info, Internet Archive and TPB releases without an IMDb id get streamer:... ids and our
own meta page.
"""
import os
import re
import urllib.parse

from .common import BG_PREFIX, enabled, human_size, log, make_id, memo, parallel, parse_id, pmap, tmdb
from resources.lib import meta as meta_mod, net
from resources.lib.providers import ArchiveOrg, Rutor, Tpb, Yts
from resources.lib.providers import archive_org, rutor as rutor_mod, yts as yts_mod
from resources.lib.providers.base import AUDIO, VIDEO
from resources.lib.subtitles.release import parse_rutor_title, season_episode, title_from_filename

CINEMETA = "https://v3-cinemeta.strem.io/meta/%s/%s.json"
METAHUB_POSTER = "https://images.metahub.space/poster/medium/%s/img"

TPB_MOVIE_CATS = ("201", "202", "207", "209", "211")
TPB_SERIES_CATS = ("205", "208")
RUTOR_PAGE = 100


def _options(categories, wanted):
    """{genre option shown in Stremio: provider category id}"""
    titles = {c[0]: c[1] for c in categories}
    return {titles[c]: c for c in wanted}


YTS_GENRES = {c[1]: c[0] for c in yts_mod.CATEGORIES}
TPB_MOVIE_GENRES = {
    "Най-сваляни за 48 часа (HD)": "movies_hd_48h",
    "Най-сваляни (HD)": "movies_hd",
    "Най-сваляни (4K)": "movies_uhd",
    "Най-сваляни (всички)": "movies",
}
TPB_SERIES_GENRES = {
    "Най-сваляни за 48 часа (HD)": "tv_hd_48h",
    "Най-сваляни (HD)": "tv_hd",
}
RUTOR_MOVIE_GENRES = _options(rutor_mod.CATEGORIES,
                              ("new_foreign", "top_foreign", "ru_films", "cartoons", "anime", "docs"))
RUTOR_SERIES_GENRES = _options(rutor_mod.CATEGORIES, ("foreign_series", "ru_series"))
ARCHIVE_GENRES = _options(archive_org.CATEGORIES, ("feature_films", "silent_films", "film_noir",
                                                   "scifi_horror", "animation", "classic_tv"))

# catalog id -> (provider, type, name, genres, paged)
CATALOGS = {
    "tpb_movies": ("tpb", "movie", "The Pirate Bay: филми", TPB_MOVIE_GENRES, False),
    "tpb_series": ("tpb", "series", "The Pirate Bay: сериали", TPB_SERIES_GENRES, False),
    "yts": ("yts", "movie", "YTS", YTS_GENRES, True),
    "rutor_movies": ("rutor", "movie", "rutor.info: филми", RUTOR_MOVIE_GENRES, True),
    "rutor_series": ("rutor", "series", "rutor.info: сериали", RUTOR_SERIES_GENRES, True),
    "archive": ("archive", "movie", "Internet Archive", ARCHIVE_GENRES, True),
}


# Music, concerts and audiobooks: an album is a "series" whose episodes are its tracks, so Stremio
# plays them one after another. id -> name, genre options (title, provider, category), search sources
TPB_MUSIC_CATS = ("101", "104", "199")
AUDIO_CATALOGS = {
    "music": {
        "name": "Най-сваляна музика",
        "options": [
            ("rutor.info", "rutor", "music_top"),
            ("The Pirate Bay", "tpb", "music"),
            ("The Pirate Bay – за 48 часа", "tpb", "music_48h"),
        ],
        "search": [("rutor", 2), ("tpb", TPB_MUSIC_CATS)],
    },
    "music_new": {
        "name": "Нова музика",
        "options": [("rutor.info", "rutor", "music_new")],
    },
    "music_free": {
        "name": "Свободна музика (Internet Archive)",
        "options": [
            ("Независима музика (Netlabels)", "archive", "collection:netlabels|week"),
            ("Плочи 78 rpm", "archive", "collection:georgeblood|week"),
        ],
    },
    "concerts": {
        "name": "Концерти на живо",
        "options": [
            ("Най-слушани тази седмица", "archive", "collection:etree|week"),
            ("Най-слушани за всички времена", "archive", "collection:etree|all"),
            ("Нови записи", "archive", "collection:etree|new"),
        ],
        "search": [("archive", "collection:etree")],
    },
    "audiobooks": {
        "name": "Аудиокниги",
        "options": [
            ("LibriVox (на английски)", "archive", "librivox"),
            ("The Pirate Bay", "tpb", "audiobooks"),
            ("Старо радио", "archive", "oldtimeradio"),
        ],
        "search": [("archive", "collection:librivoxaudio"), ("tpb", ("102",))],
    },
}
# Internet Archive lists ranked by us: "<query>|<sort>". A few artists (Grateful Dead) fill most
# of every popularity list, so each artist gets at most ARCHIVE_PER_ARTIST places, and recordings
# of the same show (several tapers, the same title) appear once.
ARCHIVE_SORTS = {"week": "week desc", "all": "downloads desc", "new": "publicdate desc"}
ARCHIVE_FETCH = 500
ARCHIVE_PER_ARTIST = 2
AUDIO_PAGE = 40


def manifest_catalogs(cfg):
    out = []
    for cid, (provider, type_, name, genres, paged) in CATALOGS.items():
        if not enabled(cfg, provider):
            continue
        extra = [{"name": "search"}, {"name": "genre", "options": list(genres)}]
        if paged:
            extra.append({"name": "skip"})
        out.append({"id": cid, "type": type_, "name": name, "extra": extra})
    for cid, spec in AUDIO_CATALOGS.items():
        options = [o[0] for o in spec["options"] if enabled(cfg, o[1])]
        if options:
            extra = [{"name": "genre", "options": options}, {"name": "skip"}]
            if spec.get("search"):
                extra.insert(0, {"name": "search"})
            out.append({"id": cid, "type": "series", "name": spec["name"], "extra": extra})
    return out


def provider(name, cfg):
    if name == "yts":
        return Yts()
    if name == "tpb":
        return Tpb()
    if name == "rutor":
        return Rutor(base_url=(cfg.get("rutor_url") or "").strip() or None)
    if name == "archive":
        return ArchiveOrg()
    raise KeyError(name)


# ---------------------------------------------------------------- catalog

def catalog(type_, cid, extra, cfg):
    if cid in AUDIO_CATALOGS:
        return audio_catalog(type_, cid, extra, cfg) if type_ == "series" else []
    if cid not in CATALOGS:
        return []
    prov_name, ctype, _, genres, paged = CATALOGS[cid]
    if ctype != type_ or not enabled(cfg, prov_name):
        return []
    search = (extra.get("search") or "").strip()
    try:
        skip = int(extra.get("skip") or 0)
    except ValueError:
        skip = 0
    category = genres.get(extra.get("genre") or "") or next(iter(genres.values()))
    prov = provider(prov_name, cfg)

    if prov_name == "yts":
        page = skip // yts_mod.PAGE_SIZE + 1
        items, _ = memo(("yts", search, category, page), 1800, lambda: (
            prov.search(search, VIDEO, page) if search else prov.browse(category, page)))
        metas = [_yts_meta(it) for it in items]
    elif prov_name == "tpb":
        if skip:
            return []
        wanted = TPB_MOVIE_CATS if ctype == "movie" else TPB_SERIES_CATS
        items = memo(("tpb", search, None if search else category), 1800, lambda: (
            prov.search(search, VIDEO)[0] if search else prov.browse(category)[0]))
        items = [it for it in items if it["id"].split(":")[-1] in wanted]
        metas = _tpb_metas(items, ctype)
    elif prov_name == "rutor":
        page = skip // RUTOR_PAGE + 1
        if search:
            cats = (1, 5, 7, 10, 12) if ctype == "movie" else (4, 16)
            results = pmap(lambda c: memo(("rutor_s", search, c, page), 1800,
                                          lambda: prov._search(search, VIDEO, c, page)[0]), cats)
            items = sorted((it for r in results if r for it in r), key=lambda it: -it.get("seeds", 0))
        else:
            items, _ = memo(("rutor", category, page), 1800, lambda: prov.browse(category, page))
        metas = [_rutor_meta(it, ctype) for it in items]
    else:  # archive
        page = skip // archive_org.PAGE_SIZE + 1
        items, _ = memo(("archive", search, category, page), 3600, lambda: (
            prov.search(search, VIDEO, page) if search else prov.browse(category, page)))
        metas = [_archive_meta(it) for it in items]

    _enrich(metas, cfg)
    for m in metas:
        m.pop("_title", None)
        m.pop("_year", None)
    return metas


def _yts_meta(it):
    imdb = it.get("imdb") or ""
    return {
        "id": imdb if imdb.startswith("tt") else make_id("yts", it["id"], it["title"]),
        "type": "movie",
        "name": it["title"],
        "poster": it.get("thumb") or (METAHUB_POSTER % imdb if imdb else None),
        "description": it.get("plot") or "",
        "releaseInfo": it.get("year") or "",
    }


def _tpb_metas(items, ctype):
    """One card per film or show: the most seeded release stands for all of one IMDb id."""
    metas, seen = [], set()
    for it in sorted(items, key=lambda it: -it.get("seeds", 0)):
        imdb = it.get("imdb") or ""
        title, year = title_from_filename(it["title"])
        title = re.split(r"\s+(?:4k|uhd|hdr|remux|extended|unrated|imax)\b", title, flags=re.I)[0].strip(" -")
        if ctype == "series":
            title = re.split(r"\s+S\d{1,2}\b", title, flags=re.I)[0]
        if imdb.startswith("tt"):
            if imdb in seen:
                continue
            seen.add(imdb)
            metas.append({"id": imdb, "type": ctype, "name": title or it["title"],
                          "poster": METAHUB_POSTER % imdb,
                          "description": it["title"], "releaseInfo": str(year or "")})
        elif ctype == "movie":
            # no IMDb id: the release itself, with our own meta page
            metas.append({"id": make_id("tpb", it["id"], it["title"]), "type": ctype,
                          "name": it["title"], "posterShape": "regular",
                          "description": "%s\n%s" % (it["title"], it.get("info") or ""),
                          "_title": title, "_year": year})
    return metas


def _rutor_meta(it, ctype):
    parsed = parse_rutor_title(it["title"])
    short = short_rutor_title(it["title"])
    year = parsed["year"]
    return {
        "id": make_id("rutor", it["id"], it["title"]),
        "type": ctype,
        "name": short or it["title"],
        "description": "%s\n%s" % (it["title"], it.get("info") or ""),
        "releaseInfo": str(year or ""),
        "_title": (parsed["titles"] or [short])[0],
        "_year": year,
    }


def short_rutor_title(title):
    """'Стукач / The Hit (1984) BDRip 1080p | P, A' -> 'Стукач / The Hit'"""
    return re.sub(r"\s*\(\d{4}.*$", "", title).strip() or title


def _archive_meta(it):
    return {
        "id": make_id("archive", it["id"], it["title"]),
        "type": "movie",
        "name": it["title"],
        "poster": it.get("thumb") or None,
        "description": it.get("plot") or "",
        "releaseInfo": it.get("year") or "",
    }


# ---------------------------------------------------------------- TMDB: Bulgarian titles and posters

def _enrich(metas, cfg):
    tm = tmdb(cfg)
    if not tm or not metas:
        return
    imdbs = [m["id"] for m in metas if m["id"].startswith("tt")]
    try:
        infos = tm.lookup_many(imdbs) if imdbs else {}
    except meta_mod.AuthError:
        log("TMDB refused the key")
        return
    for m in metas:
        info = infos.get(m["id"])
        if info:
            _apply(m, info)
        if m["id"].startswith("tt"):
            m["id"] = BG_PREFIX + m["id"]  # our Bulgarian meta page (see common.BG_PREFIX)
    # rutor / unknown releases: a TMDB search by the English title and year
    rest = [m for m in metas if not m["id"].startswith("tt") and m.get("_title")]
    found = pmap(lambda m: tmdb_search(tm, m["_title"], m.get("_year"), m["type"] == "series"), rest, 16)
    for m, info in zip(rest, found):
        if info:
            m["poster"] = info["poster"] or m.get("poster")
            if info.get("plot"):
                m["description"] = info["plot"] + "\n\n" + m.get("description", "")


def _apply(m, info):
    m["name"] = info.get("title") or m.get("name")
    m["poster"] = info.get("poster") or m.get("poster")
    if info.get("fanart"):
        m["background"] = info["fanart"]
    m["description"] = info.get("plot") or m.get("description", "")
    if info.get("year"):
        m["releaseInfo"] = str(info["year"])
    if info.get("genres"):
        m["genres"] = info["genres"]
    facts(m, info)


def facts(m, info):
    """Runtime, release date and IMDb rating: Stremio shows them with the genres beside the poster."""
    if info.get("duration"):
        m["runtime"] = "%d мин." % (info["duration"] // 60)
    if len(info.get("premiered") or "") == 10:
        m["released"] = info["premiered"] + "T00:00:00.000Z"
    if info.get("imdb_rating"):
        m["imdbRating"] = "%.1f" % info["imdb_rating"]


def tmdb_search(tm, title, year, tv):
    """First TMDB match of a title (+ year for films): {'title', 'poster', 'fanart', 'plot', 'imdb'?}."""
    title = (title or "").strip()
    if not title:
        return None

    def run():
        params = {"query": title, "language": tm.lang}
        if year and not tv:  # a series' year on rutor is the season's, not the first air date
            params["year"] = year
        data = tm._get("search/tv" if tv else "search/movie", **params) or {}
        results = data.get("results") or []
        if not results:
            return None
        r = results[0]
        return {
            "tmdb": r.get("id"),
            "title": r.get("title") or r.get("name") or "",
            "poster": meta_mod._image(r.get("poster_path"), "w500"),
            "fanart": meta_mod._image(r.get("backdrop_path"), "w1280"),
            "plot": r.get("overview") or "",
        }
    try:
        return memo(("tmdb_search", tm.lang, title.lower(), year, tv), 7 * 86400, run)
    except meta_mod.AuthError:
        return None


def cinemeta(type_, imdb):
    """Cinemeta's name, year and episodes of an IMDb id (English; no key needed)."""
    def run():
        data = net.get_json(CINEMETA % (type_, imdb), timeout=10).get("meta") or {}
        year = re.match(r"\d{4}", str(data.get("year") or data.get("releaseInfo") or ""))
        return {"name": data.get("name") or "", "year": int(year.group(0)) if year else None}
    try:
        return memo(("cinemeta", type_, imdb), 86400, run)
    except Exception as e:
        log("cinemeta %s: %r" % (imdb, e))
        return {"name": "", "year": None}


# ---------------------------------------------------------------- items without an IMDb id

def files(prov_name, item_id, cfg):
    """provider.files() of an item, cached: the meta page and the streams both need it."""
    return memo(("files", prov_name, item_id), 3600, lambda: provider(prov_name, cfg).files(item_id))


def media_files(det, prov_name=None):
    """(VIDEO, video files) when the item has any video, else (AUDIO, audio files)."""
    found = [f for f in det.get("files") or [] if not re.search(r"\bsample\b", f.get("name", ""), re.I)]
    vids = [f for f in found if f.get("kind") == VIDEO]
    if vids:
        return VIDEO, vids
    tracks = [f for f in found if f.get("kind") == AUDIO]
    if prov_name == "archive":
        tracks = _archive_tracks(tracks)
    return AUDIO, tracks


# Internet Archive keeps every track in several formats (flac, mp3, ogg, 64kb mp3): one is enough
ARCHIVE_AUDIO_PREFERENCE = (".mp3", ".m4a", ".ogg", ".opus", ".flac", ".m4b", ".aac", ".wav", ".wma")


def _archive_tracks(tracks):
    exts = {os.path.splitext(f["name"].lower())[1] for f in tracks}
    ext = next((e for e in ARCHIVE_AUDIO_PREFERENCE if e in exts), None)
    if ext:
        tracks = [f for f in tracks if f["name"].lower().endswith(ext)]

    def key(f):
        return re.sub(r"_(64kb|128kb|vbr)$", "", os.path.splitext(f["name"])[0], flags=re.I).lower()
    best = {}
    for f in tracks:
        k = key(f)
        if k not in best or int(f.get("size") or 0) > int(best[k].get("size") or 0):
            best[k] = f
    return [f for f in tracks if best.get(key(f)) is f]


def meta(type_, sid, cfg):
    if sid.startswith(BG_PREFIX):
        return imdb_meta(type_, sid[len(BG_PREFIX):], cfg)
    prov_name, item_id, title, _ = parse_id(sid)
    det = files(prov_name, item_id, cfg)
    kind, vids = media_files(det, prov_name)
    if kind == AUDIO:
        return audio_meta(type_, sid, prov_name, item_id, title, det, vids)
    parsed = parse_rutor_title(title) if prov_name == "rutor" else {"titles": [], "year": None, "season": None}
    m = {
        "id": sid,
        "type": type_,
        "name": (short_rutor_title(title) if prov_name == "rutor" else title) or det.get("name") or item_id,
        "description": "%s\n\n%s" % (title, det.get("plot") or "") if title else det.get("plot") or "",
        "poster": det.get("thumb") or None,
        "releaseInfo": str(parsed["year"] or ""),
    }
    if det.get("thumb"):
        m["background"] = det["thumb"]
    tm = tmdb(cfg)
    if tm:
        try:
            info = tm.lookup(det["imdb"]) if (det.get("imdb") or "").startswith("tt") else None
        except Exception:
            info = None
        if info:
            original = m["name"]
            _apply(m, info)
            m["description"] = "%s\n\n%s" % (m["description"], original)
            m["cast"] = [c["name"] for c in info.get("cast") or []][:10]
            m["director"] = info.get("directors") or []
        elif prov_name == "rutor" and parsed["titles"]:
            found = tmdb_search(tm, parsed["titles"][0], parsed["year"], type_ == "series")
            if found:
                m["poster"] = found["poster"] or m["poster"]
                m["background"] = found["fanart"] or m.get("background")

    if type_ == "series":
        m["videos"] = series_videos(sid, vids, parsed["season"])
    else:
        m["behaviorHints"] = {"defaultVideoId": sid}
    return m


def series_videos(sid, vids, default_season):
    """One Stremio video per file, numbered from the file names ('S02E05', '05. Name')."""
    videos, used = [], set()
    for n, f in enumerate(vids, 1):
        base = os.path.basename(f["name"])
        s, e = season_episode(base)
        if s is None:
            s = season_episode(f["name"])[0] or default_season or 1
        if e is None:
            lead = re.match(r"^(\d{1,3})\b", base)
            e = int(lead.group(1)) if lead else n
        while (s, e) in used:
            e += 1000  # two files with the same number (e.g. two versions): keep both
        used.add((s, e))
        index = f["oindex"] if f.get("oindex") is not None else -n
        videos.append({
            "id": "%s:%d" % (sid, index),
            "title": "%s  (%s)" % (base, human_size(f.get("size"))),
            "season": s,
            "episode": e,
        })
    return videos


# ---------------------------------------------------------------- music, concerts, audiobooks

def audio_catalog(type_, cid, extra, cfg):
    spec = AUDIO_CATALOGS[cid]
    options = [o for o in spec["options"] if enabled(cfg, o[1])]
    if not options:
        return []
    search = (extra.get("search") or "").strip()
    try:
        skip = int(extra.get("skip") or 0)
    except ValueError:
        skip = 0
    if search:
        if skip:
            return []
        sources = [(p, arg) for p, arg in spec.get("search") or () if enabled(cfg, p)]
        results = parallel([(lambda p=p, arg=arg: [(p, it) for it in _audio_search(p, arg, search, cfg)])
                            for p, arg in sources], 25)
        found, seen = [], set()
        for p, it in (x for r in results if r for x in r):
            if p == "archive":  # several recordings of one show share the title
                if it["title"].lower() in seen:
                    continue
                seen.add(it["title"].lower())
            found.append((p, it))
    else:
        _, prov_name, category = next((o for o in options if o[0] == extra.get("genre")), options[0])
        if prov_name == "tpb" and skip:
            return []
        if "|" in category:
            ranked = memo(("archive_ranked", category), 3600, lambda: _archive_ranked(category))
            return [_audio_card("archive", it) for it in ranked[skip:skip + AUDIO_PAGE]]
        page = skip // (RUTOR_PAGE if prov_name == "rutor" else archive_org.PAGE_SIZE) + 1
        prov = provider(prov_name, cfg)
        items = memo(("audio", prov_name, category, page), 1800, lambda: prov.browse(category, page)[0])
        found = [(prov_name, it) for it in items]
    return [_audio_card(p, it) for p, it in found]


def _archive_ranked(spec):
    """'<query>|<week|all|new>' -> items, repeated shows dropped, at most ARCHIVE_PER_ARTIST each."""
    query, sort = spec.split("|", 1)
    params = [("q", "(%s) AND mediatype:(audio OR etree)" % query),
              ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "year"), ("fl[]", "date"),
              ("fl[]", "creator"), ("fl[]", "description"),
              ("sort[]", ARCHIVE_SORTS.get(sort, "downloads desc")),
              ("rows", str(ARCHIVE_FETCH)), ("page", "1"), ("output", "json")]
    docs = net.get_json(archive_org.SEARCH_URL, params, timeout=20)["response"].get("docs") or []
    items, titles, per_artist = [], set(), {}
    for d in docs:
        ident = d["identifier"]
        title = archive_org._text(d.get("title")) or ident
        creator = archive_org._text(d.get("creator"))
        if title.lower() in titles or per_artist.get(creator.lower(), 0) >= ARCHIVE_PER_ARTIST:
            continue
        titles.add(title.lower())
        per_artist[creator.lower()] = per_artist.get(creator.lower(), 0) + 1
        plot = archive_org._text(d.get("description"))
        items.append({
            "id": ident,
            "title": title,
            "plot": (creator + ("\n\n" + plot if plot else "")) if creator else plot,
            "thumb": archive_org.THUMB_URL % ident,
            "year": str(d.get("year") or d.get("date") or "")[:4],
        })
    return items


def _audio_search(prov_name, arg, query, cfg):
    prov = provider(prov_name, cfg)
    if prov_name == "rutor":
        return memo(("rutor_a", query, arg), 1800, lambda: prov._search(query, AUDIO, arg, 1)[0])
    if prov_name == "tpb":
        items = memo(("tpb_a", query), 1800, lambda: prov.search(query, AUDIO)[0])
        return [it for it in items if it["id"].split(":")[-1] in arg]
    words = re.sub(r'[():"\[\]{}^~*?\\/+!-]', " ", query).split()
    if not words:
        return []
    terms = " ".join(words)
    q = "(title:(%s) OR creator:(%s)) AND %s" % (terms, terms, arg)
    return memo(("archive_a", q), 3600, lambda: prov._query(q, AUDIO, 1)[0])


def _audio_card(prov_name, it):
    name = short_rutor_title(it["title"]) if prov_name == "rutor" else it["title"]
    m = {
        "id": make_id(prov_name, it["id"], it["title"]),
        "type": "series",
        "name": name,
        "posterShape": "square",
        "description": "%s\n%s" % (it["title"], it.get("info") or it.get("plot") or ""),
        "releaseInfo": it.get("year") or "",
    }
    if it.get("thumb"):
        m["poster"] = it["thumb"]
    return m


def audio_meta(type_, sid, prov_name, item_id, title, det, tracks):
    """An album, a concert or an audiobook: its tracks are the episodes (CDs / folders the seasons)."""
    names, info = {}, {}
    if prov_name == "archive":
        try:
            data = memo(("archive_meta", item_id), 6 * 3600, lambda: net.get_json(
                archive_org.METADATA_URL % urllib.parse.quote(item_id), timeout=15))
            names = {f.get("name"): f.get("title") for f in data.get("files") or [] if f.get("title")}
            info = data.get("metadata") or {}
        except Exception as e:
            log("archive metadata %s: %r" % (item_id, e))
    m = {
        "id": sid,
        "type": type_,
        "name": (short_rutor_title(title) if prov_name == "rutor" else title) or det.get("name") or item_id,
        "posterShape": "square",
        "description": title,
    }
    poster = det.get("thumb") or (archive_org.THUMB_URL % item_id if prov_name == "archive" else "")
    if poster:
        m["poster"] = m["background"] = poster
    if info:
        creator = archive_org._text(info.get("creator"))
        about = archive_org._text(info.get("description"))
        m["description"] = "\n\n".join(x for x in (creator, about[:1500]) if x) or title
        if info.get("date"):
            m["releaseInfo"] = str(info["date"])[:4]
    elif det.get("plot"):
        m["description"] = "%s\n\n%s" % (title, det["plot"])
    m["videos"] = audio_videos(sid, tracks, names)
    return m


def audio_videos(sid, tracks, names=None):
    names = names or {}
    folders = []
    for f in tracks:
        folder = os.path.dirname(f["name"])
        if folder not in folders:
            folders.append(folder)
    multi = len(folders) > 1
    counters, videos = {}, []
    for n, f in enumerate(tracks, 1):
        season = folders.index(os.path.dirname(f["name"])) + 1 if multi else 1
        counters[season] = counters.get(season, 0) + 1
        base = os.path.basename(f["name"])
        title = names.get(f["name"]) or re.sub(r"_+", " ", os.path.splitext(base)[0]).strip()
        index = f["oindex"] if f.get("oindex") is not None else -n
        videos.append({"id": "%s:%d" % (sid, index), "title": title, "season": season,
                       "episode": counters[season]})
    return videos


# ---------------------------------------------------------------- Bulgarian meta pages of IMDb titles

def imdb_meta(type_, imdb, cfg):
    """Meta page of a film or show from TMDB in Bulgarian; Cinemeta's when TMDB does not know it.

    The id is ours (stbg:tt...), the videos are plain tt... / tt...:season:episode, so Stremio asks
    every add-on for their streams and subtitles, as it does from Cinemeta's page.
    """
    tm = tmdb(cfg)
    info = None
    if tm:
        try:
            info = tm.lookup(imdb)
        except Exception as e:
            log("TMDB %s: %r" % (imdb, e))
    want_tv = type_ == "series"
    if not info or (info["kind"] == "tv") != want_tv:
        return _cinemeta_page(type_, imdb)

    m = {
        "id": BG_PREFIX + imdb,
        "type": type_,
        "name": info["title"],
        "poster": info.get("poster") or METAHUB_POSTER % imdb,
        "background": info.get("fanart") or None,
        "description": info.get("plot") or "",
        "releaseInfo": str(info.get("year") or ""),
        "genres": info.get("genres") or [],
        "cast": [c["name"] for c in info.get("cast") or []][:10],
        "director": info.get("directors") or [],
        "country": ", ".join(info.get("countries") or []),
        "imdb_id": imdb,
        "links": [{"name": "IMDb", "category": "imdb", "url": "https://www.imdb.com/title/%s/" % imdb}],
    }
    if info.get("original_title") and info["original_title"] != info["title"]:
        m["description"] = "%s\n\n%s" % (info["original_title"], m["description"])
    facts(m, info)
    if info.get("tagline"):
        m["description"] = "%s\n\n%s" % (m["description"], info["tagline"])
    if want_tv:
        m["videos"] = tmdb_episodes(tm, info["tmdb"], imdb)
        if not m["videos"]:  # TMDB has no seasons for it: Cinemeta's episode list, Bulgarian page
            m["videos"] = _cinemeta_page(type_, imdb).get("videos") or []
    else:
        m["behaviorHints"] = {"defaultVideoId": imdb}
    return {k: v for k, v in m.items() if v not in (None, "", [])}


def _cinemeta_page(type_, imdb):
    data = memo(("cinemeta_page", type_, imdb), 86400,
                lambda: net.get_json(CINEMETA % (type_, imdb), timeout=10).get("meta") or {})
    m = dict(data)
    m["id"] = BG_PREFIX + imdb
    m["type"] = type_
    if type_ != "series":
        m["behaviorHints"] = dict(m.get("behaviorHints") or {}, defaultVideoId=imdb)
    return m


def tmdb_episodes(tm, tmdb_id, imdb):
    """Stremio videos of every season (specials too), Bulgarian names; English plots where missing."""
    def run():
        show = tm._get("tv/%s" % tmdb_id, language=tm.lang) or {}
        numbers = [s["season_number"] for s in show.get("seasons") or [] if s.get("episode_count")]
        seasons = pmap(lambda n: _season(tm, tmdb_id, n), numbers, workers=8, timeout=20)
        videos = []
        for n, episodes in zip(numbers, seasons):
            for ep in episodes or []:
                e = ep.get("episode_number")
                if e is None:
                    continue
                v = {
                    "id": "%s:%d:%d" % (imdb, n, e),
                    "title": ep.get("name") or "Епизод %d" % e,
                    "season": n,
                    "episode": e,
                    "overview": ep.get("overview") or "",
                    "thumbnail": meta_mod._image(ep.get("still_path"), "w300") or None,
                }
                if ep.get("air_date"):
                    v["released"] = ep["air_date"] + "T00:00:00.000Z"
                videos.append({k: x for k, x in v.items() if x not in (None, "")})
        return videos
    try:
        return memo(("tmdb_episodes", tm.lang, tmdb_id), 6 * 3600, run)
    except Exception as e:
        log("TMDB episodes %s: %r" % (tmdb_id, e))
        return []


def _season(tm, tmdb_id, number):
    episodes = (tm._get("tv/%s/season/%d" % (tmdb_id, number), language=tm.lang) or {}).get("episodes") or []
    if any(not ep.get("overview") for ep in episodes) and not tm.lang.startswith("en"):
        english = (tm._get("tv/%s/season/%d" % (tmdb_id, number), language=meta_mod.FALLBACK_LANG)
                   or {}).get("episodes") or []
        plots = {ep.get("episode_number"): ep.get("overview") for ep in english}
        for ep in episodes:
            if not ep.get("overview"):
                ep["overview"] = plots.get(ep.get("episode_number")) or ""
    return episodes
