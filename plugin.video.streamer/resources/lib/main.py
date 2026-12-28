# -*- coding: utf-8 -*-
"""Plugin entry point and router."""
import os
import re
import sys
import time
import urllib.parse

import xbmc
import xbmcgui
import xbmcplugin

from . import elementum, kodi, net
from .books import formats
from .books.progress import Progress
from .providers import BY_ID, PROVIDERS, get_provider
from .providers.base import AUDIO, BOOK, VIDEO, human_size

BASE_URL = sys.argv[0]
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 else -1
CURRENT_PROVIDER = None  # id of the provider the user is browsing (the "p" URL parameter)

KIND_LABEL = {VIDEO: "Видео", AUDIO: "Музика", BOOK: "Книги"}
KIND_CONTENT = {VIDEO: "movies", AUDIO: "songs", BOOK: "files"}
PLAY_ELEMENTUM, PLAY_DIRECT = 0, 1
STALL_SECONDS = 180  # give up a torrent download when progress does not move for this long


def url_for(**params):
    if CURRENT_PROVIDER and "p" not in params:
        params["p"] = CURRENT_PROVIDER
    return BASE_URL + "?" + urllib.parse.urlencode(params)


def add_dir(label, url, thumb=None, plot="", folder=True, playable=False, context=None, info_type="video",
            meta=None, file_name=None, stats=""):
    """stats: torrent name and seeders/leechers, shown above the description."""
    li = xbmcgui.ListItem(label)
    if thumb:
        li.setArt({"thumb": thumb, "icon": thumb, "poster": thumb})
    if meta:
        apply_meta(li, meta, file_name)
    if stats:
        text = (meta and meta_plot(meta)) or plot
        if text and text.strip() == stats.split("\n")[0].strip():
            text = ""  # the plot is only the torrent name, already the first line
        li.getVideoInfoTag().setPlot("[B]%s[/B]" % stats + ("\n\n" + text if text else ""))
    elif plot and not (meta and meta_plot(meta)):
        if info_type == "music":
            li.getMusicInfoTag().setComment(plot)
        else:
            li.getVideoInfoTag().setPlot(plot)
    if playable:
        li.setProperty("IsPlayable", "true")
    if context:
        li.addContextMenuItems(context)
    xbmcplugin.addDirectoryItem(HANDLE, url, li, isFolder=folder)


def end(content="files", cache=True):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=cache)


def enabled_providers():
    on = [cls for cls in PROVIDERS if kodi.setting_bool("prov_" + cls.id, True)]
    return on or [PROVIDERS[0]]


def provider(provider_id=None):
    provider_id = provider_id or CURRENT_PROVIDER or enabled_providers()[0].id
    return get_provider(provider_id, base_url=kodi.setting(provider_id + "_url"),
                        cache_dir=os.path.join(kodi.PROFILE, "cache"),
                        username=kodi.setting(provider_id + "_username"),
                        password=kodi.setting(provider_id + "_password"),
                        server=kodi.setting(provider_id + "_server"))


# ------------------------------------------------------------------ film information (TMDB)

def tmdb():
    """The TMDB client, or None when switched off or there is no key."""
    from . import meta
    key = kodi.setting("tmdb_key").strip()
    if not key or not kodi.setting_bool("tmdb_enabled", True):
        return None
    lang = "en-US" if kodi.setting_int("tmdb_lang", 0) == 1 else "bg-BG"
    return meta.Tmdb(key, lang, cache_dir=os.path.join(kodi.PROFILE, "cache"))


def fetch_meta(imdbs):
    """{imdb: info} for the given IMDb ids; empty when TMDB is off or fails."""
    from . import meta
    client = tmdb()
    if not client:
        return {}
    try:
        return client.lookup_many(imdbs)
    except meta.AuthError:
        kodi.notify("TMDB не приема API ключа, проверете го в настройките")
    except Exception as e:
        kodi.log("TMDB lookup failed: %r" % e, error=True)
    return {}


def meta_summary(m):
    """The main facts for the description panel, one per line: genre, duration, release date, rating."""
    rows = []
    if m["genres"]:
        rows.append(("Жанр", ", ".join(m["genres"][:3])))
    minutes = m["duration"] // 60
    if minutes:
        rows.append(("Времетраене", "%d ч %02d мин" % divmod(minutes, 60) if minutes >= 60 else "%d мин" % minutes))
    date = m["premiered"] or ""
    if len(date) == 10:
        rows.append(("Премиера", "%s.%s.%s" % (date[8:10], date[5:7], date[:4])))
    elif m["year"]:
        rows.append(("Година", str(m["year"])))
    if m.get("imdb_rating"):
        rows.append(("IMDb", "%.1f" % m["imdb_rating"]))
    elif m["rating"]:
        rows.append(("TMDB", "%.1f" % m["rating"]))
    return "\n".join("[COLOR grey]%s:[/COLOR] %s" % row for row in rows)


def meta_plot(m):
    """The description with the main facts above it."""
    summary = meta_summary(m)
    if not summary:
        return m["plot"]
    return summary + ("\n\n" + m["plot"] if m["plot"] else "")


def apply_meta(li, m, file_name=None):
    """Fill a ListItem from TMDB info. file_name: an episode file of a show (season/episode from it)."""
    tag = li.getVideoInfoTag()
    episode = None
    if m["kind"] == "tv":
        from .subtitles.release import season_episode
        episode = season_episode(file_name) if file_name else None
        tag.setTvShowTitle(m["title"])
        if episode and episode[0] is not None:
            tag.setMediaType("episode")
            tag.setSeason(episode[0])
            if episode[1] is not None:
                tag.setEpisode(episode[1])
        else:
            tag.setMediaType("tvshow")
    else:
        tag.setMediaType("movie")
    if not file_name or m["kind"] == "movie":
        tag.setTitle(m["title"])
    tag.setOriginalTitle(m["original_title"])
    plot = meta_plot(m)
    if plot:
        tag.setPlot(plot)
    if m["tagline"]:
        tag.setTagLine(m["tagline"])
    if m["year"]:
        tag.setYear(m["year"])
    if m["premiered"]:
        tag.setPremiered(m["premiered"])
    tag.setGenres(m["genres"])
    tag.setCountries(m["countries"])
    tag.setStudios(m["studios"])
    tag.setDirectors(m["directors"])
    ratings = {}
    if m["rating"]:
        ratings["themoviedb"] = (m["rating"], m["votes"])
    if m.get("imdb_rating"):
        ratings["imdb"] = (m["imdb_rating"], m.get("imdb_votes") or 0)
    if ratings:
        tag.setRatings(ratings, "imdb" if "imdb" in ratings else "themoviedb")
    if m["duration"]:
        tag.setDuration(m["duration"])
    tag.setIMDBNumber(m["imdb"])
    tag.setUniqueIDs({"imdb": m["imdb"], "tmdb": str(m["tmdb"])}, "imdb")
    tag.setCast([xbmc.Actor(c["name"], c["role"], c["order"], c["thumb"]) for c in m["cast"]])
    art = {}
    if m["poster"]:
        art.update({"poster": m["poster"], "thumb": m["poster"], "icon": m["poster"]})
    if m["fanart"]:
        art["fanart"] = m["fanart"]
    if art:
        li.setArt(art)


def elementum_port():
    return kodi.setting_int("elementum_port", elementum.DEFAULT_PORT) or elementum.DEFAULT_PORT


# ------------------------------------------------------------------ views

def root():
    global CURRENT_PROVIDER
    progress = Progress(kodi.db_path())
    last = progress.last()
    progress.close()
    if last and os.path.exists(last[0]):
        add_dir("[B]Продължи четенето:[/B] %s (%d%%)" % (last[1], last[2]),
                url_for(action="open", path=last[0]), folder=False)
    providers = enabled_providers()
    if len(providers) == 1:
        # a single provider: its menu right away, as before
        CURRENT_PROVIDER = providers[0].id
        _provider_entries(provider())
        title = providers[0].name
    else:
        for cls in providers:
            add_dir("[B]%s[/B]" % cls.name, url_for(action="provider", p=cls.id))
        for kind in (VIDEO, AUDIO, BOOK):
            if any(kind in cls.kinds for cls in providers):
                add_dir("[B]Търсене във всички: %s[/B]" % KIND_LABEL[kind], url_for(action="search_menu", kind=kind))
        title = kodi.ADDON_NAME
    if kodi.setting_bool("tv_enabled", True):
        add_dir("[B]Телевизия на живо[/B]", url_for(action="tv", p=""))
        add_dir("[B]YouTube канали[/B]", url_for(action="yt", p=""))
        add_dir("[B]Радио[/B]", url_for(action="tv", source="radio", p=""))
    add_dir("[B]Моите книги[/B]", url_for(action="library", p=""))
    if xbmc.Player().isPlayingVideo():
        add_dir("[B]Български субтитри за текущото видео[/B]", url_for(action="subs", p=""), folder=False)
    add_dir("Настройки", url_for(action="settings", p=""), folder=False)
    xbmcplugin.setPluginCategory(HANDLE, title)
    end(cache=False)


def _provider_entries(prov):
    for cat in prov.categories():
        add_dir("[%s] %s" % (KIND_LABEL[cat["kind"]], cat["title"]),
                url_for(action="browse", cat=cat["id"], kind=cat["kind"], page=1))
    for kind in prov.kinds:
        add_dir("[B]Търсене: %s[/B]" % KIND_LABEL[kind], url_for(action="search_menu", kind=kind))


def provider_menu():
    prov = provider()
    _provider_entries(prov)
    xbmcplugin.setPluginCategory(HANDLE, prov.name)
    end()


def list_items(items, has_more, next_url, kind, finish=True):
    infos = fetch_meta([it.get("imdb") for it in items]) if kind == VIDEO else {}
    use_titles = kodi.setting_bool("tmdb_titles", True)
    for it in items:
        m = infos.get(it.get("imdb"))
        title = it["title"]
        if m and use_titles and it.get("meta_title", True) and m["title"]:
            title = m["title"]
        label = title + (" (%s)" % it["year"] if it.get("year") else "")
        if it.get("info"):
            label += "  [COLOR grey]%s[/COLOR]" % it["info"]
        params = {"action": "item", "id": it["id"], "kind": kind, "title": it["title"], "thumb": it.get("thumb", "")}
        if it.get("p"):
            label = "[COLOR grey][%s][/COLOR] %s" % (BY_ID[it["p"]].name.split(" (")[0], label)
            params["p"] = it["p"]
        stats = ""
        if "seeds" in it:
            stats = "%s\nS: %d, L: %d" % (it["title"], it["seeds"], it.get("leeches", 0))
        add_dir(label, url_for(**params), thumb=it.get("thumb"), plot=it.get("plot", ""), meta=m,
                file_name=None if it.get("meta_title", True) else it.get("plot"), stats=stats)
    if has_more and next_url:
        add_dir("[B]Следваща страница >>[/B]", next_url)
    if finish:
        end(KIND_CONTENT.get(kind, "files"))


def browse(cat, kind, page):
    items, more = provider().browse(cat, page)
    list_items(items, more, url_for(action="browse", cat=cat, kind=kind, page=page + 1), kind)


SEARCH_HISTORY_MAX = 30


def _history_file():
    return os.path.join(kodi.ensure_dir(kodi.PROFILE), "search_history.json")


def _load_history():
    import json
    try:
        with open(_history_file(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_history(data):
    import json
    with open(_history_file(), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def remember_query(kind, query):
    """Put the query at the top of this kind's history (searches are shared by all sites)."""
    data = _load_history()
    queries = [q for q in data.get(kind, []) if q.lower() != query.lower()]
    data[kind] = ([query] + queries)[:SEARCH_HISTORY_MAX]
    _save_history(data)


def search_menu(kind):
    """"New search" and the earlier searches of this kind, newest first."""
    add_dir("[B]Ново търсене...[/B]", url_for(action="search", kind=kind), folder=False)
    queries = _load_history().get(kind, [])
    for q in queries:
        ctx = [("Изтрий от историята", "RunPlugin(%s)" % url_for(action="forget_query", kind=kind, q=q)),
               ("Изчисти историята", "RunPlugin(%s)" % url_for(action="clear_history", kind=kind))]
        add_dir(q, url_for(action="results", kind=kind, q=q, page=1), context=ctx)
    xbmcplugin.setPluginCategory(HANDLE, "Търсене: %s" % KIND_LABEL[kind])
    end(cache=False)


def forget_query(kind, query):
    data = _load_history()
    data[kind] = [q for q in data.get(kind, []) if q != query]
    _save_history(data)
    xbmc.executebuiltin("Container.Refresh")


def clear_history(kind):
    if xbmcgui.Dialog().yesno("Streamer", "Да се изчисти ли историята на търсенията (%s)?" % KIND_LABEL[kind]):
        data = _load_history()
        data.pop(kind, None)
        _save_history(data)
        xbmc.executebuiltin("Container.Refresh")


def search(kind):
    # "New search" is an action, not a folder: Kodi ignores Container.Update while it is
    # still loading a folder ("updating in progress"), so the results would never open.
    query = xbmcgui.Dialog().input("Търсене: %s" % KIND_LABEL[kind])
    if HANDLE >= 0:  # an old folder link (e.g. a favourite) still has to be closed
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    query = (query or "").strip()
    if query:
        remember_query(kind, query)
        # Redirect so "back" from results returns to the search list, not the keyboard
        xbmc.executebuiltin("Container.Update(%s)" % url_for(action="results", kind=kind, q=query, page=1))


def results(kind, query, page):
    if not CURRENT_PROVIDER and len(enabled_providers()) > 1:
        return results_all(kind, query)
    items, more = provider().search(query, kind, page)
    if not items and page == 1:
        kodi.notify("Няма резултати за „%s“" % query)
    list_items(items, more, url_for(action="results", kind=kind, q=query, page=page + 1), kind)


def results_all(kind, query):
    """Search every enabled provider that has this kind, in parallel; first page of each."""
    import threading
    found = {}

    def run(cls):
        try:
            found[cls.id] = provider(cls.id).search(query, kind, 1)
        except Exception as e:
            kodi.log("search in %s failed: %r" % (cls.id, e), error=True)

    providers = [cls for cls in enabled_providers() if kind in cls.kinds]
    if kind == BOOK:
        # book-only libraries (books in Bulgarian) before the general torrent sites
        providers.sort(key=lambda cls: len(cls.kinds) > 1)
    threads = [threading.Thread(target=run, args=(cls,)) for cls in providers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    total = 0
    for cls in providers:
        items, more = found.get(cls.id, ([], False))
        total += len(items)
        list_items([dict(it, p=cls.id) for it in items], False, None, kind, finish=False)
        if more:
            add_dir("[B]Още от %s >>[/B]" % cls.name,
                    url_for(action="results", kind=kind, q=query, page=2, p=cls.id))
    if not total:
        kodi.notify("Няма резултати за „%s“" % query)
    end(KIND_CONTENT.get(kind, "files"))


def item(item_id, kind, title, thumb):
    data = provider().files(item_id)
    if "items" in data:
        # a sub-level, e.g. the seasons of a show; "next" is the id of its next page, if any
        nxt = data.get("next")
        list_items(data["items"], bool(nxt),
                   url_for(action="item", id=nxt, kind=kind, title=title, thumb=thumb) if nxt else None, kind)
        return
    thumb = data.get("thumb") or thumb
    plot = data.get("plot", "")
    m = fetch_meta([data.get("imdb")]).get(data.get("imdb")) if kind == VIDEO else None
    # book categories often hold audiobooks too, so show both there
    wanted = (BOOK, AUDIO) if kind == BOOK else (kind,)
    files = [f for f in data["files"] if f["kind"] in wanted] or data["files"]
    torrent = data["torrent"] or ""
    if not files:
        kodi.notify("Няма поддържани файлове в този запис")
    tracks = [f for f in files if f["kind"] == AUDIO]
    autoplay = kodi.setting_bool("music_autoplay", True) and len(tracks) > 1
    if autoplay:
        key = _save_tracks(item_id, title, thumb, torrent, tracks)
        add_dir("[B]▶ Пусни всички (%d)[/B]" % len(tracks), url_for(action="playlist", key=key, start=0),
                thumb=thumb or None, plot=plot, folder=False)
    track_no = 0
    for f in files:
        oindex = "" if f["oindex"] is None else f["oindex"]
        torrent = f.get("torrent") or data["torrent"] or ""
        label = "%s  [COLOR grey]%s %s[/COLOR]" % (
            os.path.basename(f["name"]), f.get("format", ""), human_size(f["size"]))
        if autoplay and f["kind"] == AUDIO:
            # plays this track and queues the following ones
            add_dir(label, url_for(action="playlist", key=key, start=track_no),
                    thumb=thumb or None, plot=plot, folder=False, info_type="music")
            track_no += 1
        elif f["kind"] in (VIDEO, AUDIO):
            params = {}
            if f["kind"] == VIDEO:
                # what the subtitle search needs to recognise this exact release
                params = {"title": title, "name": f["name"], "tname": data.get("name") or "",
                          "imdb": data.get("imdb") or "", "size": f.get("size") or 0}
            url = url_for(action="play", url=f["url"] or "", torrent=torrent, oindex=oindex, **params)
            add_dir(label, url, thumb=thumb or None, plot=plot, folder=False, playable=True,
                    info_type="music" if f["kind"] == AUDIO else "video",
                    meta=m if f["kind"] == VIDEO else None, file_name=os.path.basename(f["name"]))
        else:
            add_dir(label, url_for(action="getbook", id=item_id, name=f["name"], url=f["url"] or "",
                                   torrent=torrent, oindex=oindex, path=f.get("path", ""),
                                   size=f.get("size") or 0),
                    thumb=thumb or None, plot=plot, folder=False)
    xbmcplugin.setPluginCategory(HANDLE, m["title"] if m and m["title"] else title)
    end(KIND_CONTENT.get(kind, "files"))


def _tracks_file(key):
    return os.path.join(kodi.ensure_dir(os.path.join(kodi.PROFILE, "cache")), "tracks_%s.json" % key)


def _save_tracks(item_id, title, thumb, torrent, tracks):
    """Remember the track list of an item so a click can build the playlist without refetching."""
    import hashlib
    import json
    key = hashlib.md5(("%s|%s" % (provider().id, item_id)).encode("utf-8")).hexdigest()[:16]
    data = {"title": title, "thumb": thumb, "torrent": torrent,
            "tracks": [{"name": t["name"], "url": t["url"] or "",
                        "oindex": "" if t["oindex"] is None else t["oindex"]} for t in tracks]}
    with open(_tracks_file(key), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    return key


def playlist(key, start):
    """Fill Kodi's music playlist with the item's tracks and start at `start`."""
    import json
    with open(_tracks_file(key), encoding="utf-8") as fh:
        data = json.load(fh)
    pl = xbmc.PlayList(getattr(xbmc, "PLAYLIST_MUSIC", 0))
    pl.clear()
    for n, t in enumerate(data["tracks"], 1):
        name = os.path.splitext(os.path.basename(t["name"]))[0]
        li = xbmcgui.ListItem(name)
        li.setProperty("IsPlayable", "true")
        tag = li.getMusicInfoTag()
        tag.setTitle(name)
        tag.setAlbum(data["title"])
        tag.setTrack(n)
        if data["thumb"]:
            li.setArt({"thumb": data["thumb"], "icon": data["thumb"]})
        pl.add(url_for(action="play", url=t["url"], torrent=data["torrent"], oindex=t["oindex"]), li)
    xbmc.Player().play(pl, startpos=min(max(start, 0), len(data["tracks"]) - 1))


def play(url, torrent, oindex, sub_info=None):
    mode = kodi.setting_int("ia_playback", PLAY_ELEMENTUM)
    path = None
    # Elementum is used when chosen, or when there is no direct link at all (torrent-only providers).
    # Without oindex Elementum picks the video itself (single-video torrents of YTS / EZTV).
    if torrent and (oindex != "" or not url) and (mode == PLAY_ELEMENTUM or not url):
        if kodi.has_addon(elementum.ADDON_ID):
            path = elementum.play_path(torrent, oindex)
        elif url:
            kodi.notify("Elementum не е инсталиран, пускам директно")
        else:
            kodi.notify("Нужен е Elementum")
    if not path and url:
        path = url + "|User-Agent=" + urllib.parse.quote(net.USER_AGENT)
    if not path:
        kodi.notify("Няма как да се пусне този файл")
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    kodi.log("play: %s" % path)
    try:
        from . import subs_kodi
        if sub_info:
            subs_kodi.remember(**sub_info)
        else:
            subs_kodi.forget()
    except Exception as e:  # subtitles must never stop playback
        kodi.log("subtitles context failed: %r" % e, error=True)
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=path))


# ------------------------------------------------------------------ live TV

TV_FLAT_MAX = 60  # a longer playlist is shown by groups


def tv_menu(source="", group=""):
    """source "": the free channels, after a folder for the user's playlist if there is one;
    "m3u": that playlist; "radio": the radio stations."""
    from . import tv
    title = "Телевизия на живо"
    if source == "m3u":
        title = "Моят списък"
        channels = tv.load_playlist(kodi.setting("tv_m3u"))
        names = tv.groups(channels)
        if group:
            title = group
            channels = [c for c in channels if c["group"] == group]
        elif len(channels) > TV_FLAT_MAX and len(names) > 1:
            for name in names:
                add_dir(name, url_for(action="tv", source="m3u", group=name))
            channels = []
        elif not channels:
            kodi.notify("Няма канали в M3U списъка")
    elif source == "radio":
        title = "Радио"
        channels = tv.RADIO
    else:
        if kodi.setting("tv_m3u").strip():
            add_dir("[B]Моят списък (M3U)[/B]", url_for(action="tv", source="m3u"))
        channels = tv.CHANNELS
    for c in channels:
        add_dir("%s  [COLOR grey]%s[/COLOR]" % (c["name"], c["group"]) if not group else c["name"],
                url_for(action="tvplay", url=c["url"], name=c["name"], logo=c["logo"],
                        radio="1" if source == "radio" else "", headers=urllib.parse.urlencode(c["headers"])),
                thumb=c["logo"] or None, folder=False, playable=True,
                info_type="music" if source == "radio" else "video")
    xbmcplugin.setPluginCategory(HANDLE, title)
    end("songs" if source == "radio" else "videos")


def tv_play(url, name, logo, headers, radio=False):
    from . import subs_kodi
    subs_kodi.forget()  # no subtitle search for live TV
    li = xbmcgui.ListItem(name, path=url + ("|" + headers if headers else ""))
    (li.getMusicInfoTag() if radio else li.getVideoInfoTag()).setTitle(name)
    if logo:
        li.setArt({"thumb": logo, "icon": logo})
    if urllib.parse.urlsplit(url).path.lower().endswith(".m3u8"):
        li.setMimeType("application/vnd.apple.mpegurl")
        li.setContentLookup(False)
    xbmcplugin.setResolvedUrl(HANDLE, True, li)


YOUTUBE_ADDON = "plugin.video.youtube"


def yt_menu(channel=""):
    """The YouTube channels, or one channel: its live broadcast and newest videos."""
    import threading
    from . import youtube
    if not kodi.has_addon(YOUTUBE_ADDON):
        add_dir("[B]Нужна е добавката YouTube: инсталирай[/B]", url_for(action="yt_install"), folder=False)
    if not channel:
        for c in youtube.CHANNELS:
            add_dir("%s  [COLOR grey]%s[/COLOR]" % (c["name"], c["group"]), url_for(action="yt", channel=c["id"]),
                    thumb=c["logo"])
        xbmcplugin.setPluginCategory(HANDLE, "YouTube канали")
        end("videos")
        return
    c = youtube.BY_ID[channel]
    found = {}

    def run(name, fn):
        try:
            found[name] = fn(channel)
        except Exception as e:
            kodi.log("youtube %s of %s failed: %r" % (name, channel, e), error=True)

    threads = [threading.Thread(target=run, args=a) for a in (("live", youtube.live_video), ("new", youtube.latest))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    play_url = "plugin://%s/play/?video_id=%%s" % YOUTUBE_ADDON
    live = found.get("live")
    if live:
        add_dir("[B]▶ На живо: %s[/B]" % c["name"], play_url % live, thumb=c["logo"], folder=False, playable=True)
    for v in found.get("new") or []:
        if v["id"] != live:
            add_dir("%s  [COLOR grey]%s[/COLOR]" % (v["title"], v["published"][:10]), play_url % v["id"],
                    thumb=v["thumb"], plot=v["plot"], folder=False, playable=True)
    add_dir("[B]Всички видеа >>[/B]", "plugin://%s/channel/%s/" % (YOUTUBE_ADDON, channel), thumb=c["logo"])
    xbmcplugin.setPluginCategory(HANDLE, c["name"])
    end("videos", cache=False)


def _safe(name):
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "book"


def getbook(item_id, name, url, torrent="", oindex="", path="", size=0):
    from .books import reader
    folder = kodi.ensure_dir(os.path.join(kodi.books_dir(), _safe(item_id)))
    dest = os.path.join(folder, _safe(os.path.basename(name)))
    if os.path.exists(dest) and not _complete(dest, size):
        os.remove(dest)  # leftover of a failed download (e.g. an empty file)
    if not os.path.exists(dest):
        if url:
            ok = _download_http(url, name, dest)
        elif torrent and oindex != "" and path:
            ok = _download_elementum(torrent, int(oindex), path, name, dest, size)
        else:
            kodi.notify("Тази книга не може да бъде свалена")
            return
        if ok and not _complete(dest, size):
            kodi.log("downloaded file is incomplete: %s (%d of %d bytes)" % (
                dest, os.path.getsize(dest) if os.path.exists(dest) else -1, size), error=True)
            if os.path.exists(dest):
                os.remove(dest)
            kodi.notify("Файлът не се свали изцяло, опитайте пак")
            return
        if not ok:
            return
    if formats.book_type(dest):
        reader.open_book(dest)


def _complete(path, size):
    """A book file is usable if it is not empty and, when known, has the size from the torrent."""
    if not os.path.isfile(path):
        return False
    actual = os.path.getsize(path)
    return actual > 0 and (not size or actual == size)


def _progress_cb(dialog, name):
    def progress(done, total):
        pct = int(done * 100 / total) if total else 0
        dialog.update(pct, "%s\n%s / %s" % (os.path.basename(name), human_size(done), human_size(total)))
        return not dialog.iscanceled()
    return progress


def _download_http(url, name, dest):
    dialog = xbmcgui.DialogProgress()
    dialog.create("Сваляне", os.path.basename(name))
    try:
        return net.download(url, dest, _progress_cb(dialog, name))
    except Exception as e:
        kodi.log("download failed: %r" % e, error=True)
        kodi.notify("Грешка при свалянето: %s" % e)
        return False
    finally:
        dialog.close()


def _ensure_elementum_download_path(port):
    """Background downloads need Elementum's download folder (unset on a fresh install)."""
    import xbmcaddon
    el = xbmcaddon.Addon(elementum.ADDON_ID)
    if el.getSetting("download_path") not in ("", "."):
        return True
    folder = kodi.ensure_dir(os.path.join(kodi.PROFILE, "elementum"))
    if not xbmcgui.Dialog().yesno(
            "Elementum",
            "В Elementum не е зададена папка за сваляне, а тя е нужна за книгите.\n"
            "Да я задам ли на:\n[COLOR grey]%s[/COLOR]" % folder):
        kodi.notify("Задайте Download path в настройките на Elementum")
        return False
    el.setSetting("download_path", folder)
    elementum.reload(port)
    return True


def _download_elementum(torrent, oindex, path, name, dest, size=0):
    """Let Elementum download file `oindex` in the background, wait for it, then copy it to dest."""
    import shutil
    import threading
    import xbmcaddon
    import xbmcvfs
    port = elementum_port()
    if not kodi.has_addon(elementum.ADDON_ID) or not elementum.is_running(port):
        kodi.notify("Elementum не работи (порт %d)" % port)
        return False
    if not _ensure_elementum_download_path(port):
        return False
    title = os.path.basename(name)
    dialog = xbmcgui.DialogProgress()
    dialog.create("Сваляне през Elementum", "Свързване с пиърите…\n%s" % title)
    monitor = xbmc.Monitor()
    try:
        # Adding the torrent blocks until metadata arrives; do it in a thread so Cancel stays responsive
        result = {}

        def start():
            try:
                elementum.start_background(torrent, oindex, port)
            except Exception as e:
                result["error"] = e

        worker = threading.Thread(target=start)
        worker.daemon = True
        worker.start()
        while worker.is_alive():
            if dialog.iscanceled() or monitor.waitForAbort(0.5):
                return False
        if "error" in result:
            raise result["error"]

        # Wait until Elementum reports the (only wanted) file as downloaded
        infohash = elementum.infohash_from_uri(torrent)
        if infohash:
            last_change, last_progress, seen = time.time(), -1.0, False
            while True:
                if dialog.iscanceled() or monitor.waitForAbort(1):
                    return False
                try:
                    st = elementum.torrent_status(infohash, port)
                except Exception as e:
                    kodi.log("torrent status failed: %r" % e)
                    st = None
                if st is None:
                    if not seen and time.time() - last_change > 30:
                        kodi.log("torrent %s not in /torrents/list, trying the file server" % infohash)
                        break
                    continue
                if not seen:
                    kodi.log("elementum torrent: %s" % st)
                    seen = True
                progress = float(st.get("progress") or 0)
                dialog.update(int(progress), "%s  %.0f%%  (сийдъри: %s)\n%s" % (
                    st.get("status", ""), progress, st.get("seeders", "?"), title))
                if progress >= 100 or str(st.get("status", "")).lower() in ("finished", "seeding"):
                    break
                if progress != last_progress:
                    last_progress, last_change = progress, time.time()
                elif time.time() - last_change > STALL_SECONDS:
                    kodi.notify("Свалянето не напредва (няма сийдъри?)")
                    return False

        # 1) copy straight from Elementum's download folder
        download_path = xbmcaddon.Addon(elementum.ADDON_ID).getSetting("download_path")
        local = os.path.join(xbmcvfs.translatePath(download_path), *path.split("/"))
        kodi.log("book file in elementum folder: %s exists=%s" % (local, os.path.isfile(local)))
        if os.path.isfile(local) and _complete(local, size):
            shutil.copyfile(local, dest)
            return True
        # 2) otherwise through Elementum's HTTP file server
        dialog.update(0, "Прехвърляне…\n%s" % title)
        return elementum.download_file(path, dest, _progress_cb(dialog, name), port)
    except elementum.StallError:
        kodi.notify("Няма данни от торента (няма сийдъри?)")
        return False
    except Exception as e:
        kodi.log("elementum download failed: %r" % e, error=True)
        kodi.notify("Грешка при свалянето: %s" % e)
        return False
    finally:
        dialog.close()


def library():
    progress = Progress(kodi.db_path())
    known = progress.all()
    progress.close()
    books = []
    for dirpath, _, files in os.walk(kodi.books_dir()):
        for f in files:
            path = os.path.join(dirpath, f)
            if formats.book_type(path):
                title, percent, updated = known.get(path, (f, 0.0, 0))
                books.append((updated, path, title or f, percent))
    books.sort(key=lambda b: (-b[0], b[2].lower()))
    if not books:
        kodi.notify("Още няма свалени книги")
    for updated, path, title, percent in books:
        label = "%s  [COLOR grey]%d%%[/COLOR]" % (title, percent) if updated else title
        ctx = [("Изтрий книгата", "RunPlugin(%s)" % url_for(action="delete", path=path))]
        add_dir(label, url_for(action="open", path=path), folder=False, context=ctx)
    end("files", cache=False)


def delete(path):
    if not xbmcgui.Dialog().yesno("Изтриване", "Да изтрия ли\n%s?" % os.path.basename(path)):
        return
    root_dir = os.path.realpath(kodi.books_dir())
    real = os.path.realpath(path)
    if not real.startswith(root_dir + os.sep):
        return
    try:
        os.remove(real)
        parent = os.path.dirname(real)
        if parent != root_dir and not os.listdir(parent):
            os.rmdir(parent)
    except OSError as e:
        kodi.notify("Не успях да изтрия: %s" % e)
    progress = Progress(kodi.db_path())
    progress.delete(path)
    progress.close()
    # extracted illustrations / comic pages of this book
    import hashlib
    import shutil
    digest = hashlib.md5(path.encode("utf-8")).hexdigest()
    for cache in (os.path.join(kodi.PROFILE, "cache", "img_" + digest), os.path.join(kodi.PROFILE, "cache", digest)):
        shutil.rmtree(cache, ignore_errors=True)
    xbmc.executebuiltin("Container.Refresh")


def bgmtts_test():
    """Settings button: is the BGMTTS computer there? Then say a sentence with the chosen voice."""
    from .tts import bgmtts
    server = kodi.setting("bgmtts_server")
    voice = bgmtts.VOICES[min(max(kodi.setting_int("bgmtts_voice", 0), 0), len(bgmtts.VOICES) - 1)]
    try:
        info = bgmtts.ping(server)
        audio = bgmtts.synthesize("Здравейте! Аз съм %s и ще ви чета книгите." % voice[1], server, voice[0],
                                  kodi.setting_int("tts_rate", 0))
    except Exception as e:
        xbmcgui.Dialog().ok("BGMTTS", "Няма връзка с %s\n%s\n\nПуснат ли е BGMTTS сървърът на компютъра?"
                            % (bgmtts.server_url(server), e))
        return
    path = os.path.join(kodi.ensure_dir(os.path.join(kodi.PROFILE, "cache", "tts")), "bgmtts_test.wav")
    with open(path, "wb") as fh:
        fh.write(audio)
    kodi.notify("BGMTTS %s работи" % info.get("version", ""))
    xbmc.Player().play(path)


# ------------------------------------------------------------------ router

def run():
    global CURRENT_PROVIDER
    params = dict(urllib.parse.parse_qsl(sys.argv[2][1:] if len(sys.argv) > 2 else ""))
    action = params.get("action", "root")
    if params.get("p") in BY_ID:
        CURRENT_PROVIDER = params["p"]
    try:
        if action == "root":
            root()
        elif action == "provider":
            provider_menu()
        elif action == "browse":
            browse(params["cat"], params["kind"], int(params.get("page", 1)))
        elif action == "search_menu":
            search_menu(params["kind"])
        elif action == "search":
            search(params["kind"])
        elif action == "forget_query":
            forget_query(params["kind"], params["q"])
        elif action == "clear_history":
            clear_history(params["kind"])
        elif action == "results":
            results(params["kind"], params["q"], int(params.get("page", 1)))
        elif action == "item":
            item(params["id"], params["kind"], params.get("title", ""), params.get("thumb", ""))
        elif action == "playlist":
            playlist(params["key"], int(params.get("start", 0)))
        elif action == "play":
            sub_info = None
            if "name" in params:
                sub_info = {"title": params.get("title", ""), "file_name": params["name"],
                            "torrent_name": params.get("tname", ""), "imdb": params.get("imdb", ""),
                            "size": int(params.get("size") or 0)}
            play(params.get("url", ""), params.get("torrent", ""), params.get("oindex", ""), sub_info)
        elif action == "tv":
            tv_menu(params.get("source", ""), params.get("group", ""))
        elif action == "tvplay":
            tv_play(params["url"], params.get("name", ""), params.get("logo", ""), params.get("headers", ""),
                    params.get("radio") == "1")
        elif action == "yt":
            yt_menu(params.get("channel", ""))
        elif action == "yt_install":
            xbmc.executebuiltin("InstallAddon(%s)" % YOUTUBE_ADDON)
        elif action == "subs":
            from . import subs_kodi
            subs_kodi.choose()
        elif action == "getbook":
            getbook(params["id"], params["name"], params.get("url", ""),
                    params.get("torrent", ""), params.get("oindex", ""), params.get("path", ""),
                    int(params.get("size") or 0))
        elif action == "open":
            from .books import reader
            reader.open_book(params["path"])
        elif action == "library":
            library()
        elif action == "delete":
            delete(params["path"])
        elif action == "bgmtts_test":
            bgmtts_test()
        elif action == "settings":
            kodi.ADDON.openSettings()
    except Exception as e:
        kodi.log("action %s failed: %r" % (action, e), error=True)
        import traceback
        kodi.log(traceback.format_exc(), error=True)
        kodi.notify("Грешка: %s" % e)
        if action in ("root", "provider", "browse", "results", "item", "library", "search_menu", "tv", "yt"):
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
