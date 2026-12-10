# -*- coding: utf-8 -*-
"""Bulgarian subtitle sites. Pure Python, no Kodi imports.

subs.sab.bz, subsunacs.net: HTML scraping. subsbg.com: its JSON catalog.
OpenSubtitles.com, SubSource.net: REST APIs with the user's own key.

Each source has:
    search(ctx)     -> [candidate, ...]
    entries(cand)   -> [(file_name, fetch), ...]   fetch() -> bytes

candidate = {source, id, title, year, season, episode, imdb, fps, cds, downloads, fmt, info, url,
             hash_match (OpenSubtitles: made for this very file), machine (machine translated)}
  season/episode are parsed from the site's title ('Show - 01x05', 'Show - Season 2');
  episode None with a season means a season pack.
"""
import html
import io
import json
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from .. import net
from .release import season_episode

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
SUB_EXT = (".srt", ".sub", ".ass", ".ssa", ".smi", ".vtt")

# function(bytes) -> [(name, fetch)] for RAR archives. Python cannot unpack RAR by itself;
# inside Kodi this is set to an opener that uses Kodi's archive support (vfs.libarchive).
RAR_OPENER = None

# Filled by the caller (Kodi settings):
#   cache_dir: folder for small caches (subsbg.com catalog, OpenSubtitles login)
#   opensubtitles: {"api_key", "username", "password"}
#   subsource: {"api_key"}
CONFIG = {}


def _get(url, params=None, referer=None, timeout=20):
    headers = {"User-Agent": BROWSER_UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(net.build_url(url, params), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _text(fragment):
    """HTML fragment (possibly escaped twice) -> plain text."""
    t = html.unescape(html.unescape(fragment or ""))
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def _float(s):
    try:
        return float((s or "").strip().replace(",", "."))
    except ValueError:
        return None


def _int(s):
    try:
        return int(re.sub(r"[^\d]", "", s or "") or 0)
    except ValueError:
        return 0


def _season_episode_of_title(title):
    """'Severance - 01x05' -> (1, 5); 'Friends - Season 5' -> (5, None); 'Flatliners' -> (None, None)."""
    return season_episode(title)


def _queries(ctx, title):
    """Search strings for one title. A shorter one is added when the IMDb id can filter the noise:
    sites spell titles differently ('Ali G Indahouse' / 'Ali G In Da House')."""
    if ctx["season"] is not None:
        return _series_queries(ctx, title)
    queries = [title]
    words = title.split()
    if ctx["imdb"] and len(words) > 2:
        queries.append(" ".join(words[:2]))
    return queries


def _series_queries(ctx, title):
    s, e = ctx["season"], ctx["episode"]
    queries = []
    if e is not None:
        queries.append("%s %02dx%02d" % (title, s, e))
    queries.append("%s Season %d" % (title, s))
    return queries


def _unpack(data):
    if data[:2] == b"PK":
        return _unzip(data)
    if data[:4] == b"Rar!" and RAR_OPENER:
        return RAR_OPENER(data)
    return []


def _unzip(data):
    """[(name, fetch)] of the subtitle files inside a zip (nested zips included)."""
    out = []
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return out
    for name in z.namelist():
        low = name.lower()
        if low.endswith(SUB_EXT):
            out.append((name.split("/")[-1], (lambda z=z, n=name: z.read(n))))
        elif low.endswith((".zip", ".rar")):
            out.extend(_unpack(z.read(name)))
    return out


class SabBz(object):
    id = "sab"
    name = "subs.sab.bz"
    BASE = "http://subs.sab.bz/index.php"
    ROW_RE = re.compile(r'<tr class="subs-row">(.*?)</tr>', re.S)
    TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
    LINK_RE = re.compile(r'act=download&(?:amp;)?attach_id=(\d+)".*?ddrivetip\(\'(.*?)\',\'#\w+\'\)[^>]*>([^<]*)</a>\s*\((\d{4})\)', re.S)

    def search(self, ctx):
        found = {}
        if ctx["season"] is None and ctx["imdb"]:
            self._query({"movie": "", "imdb": ctx["imdb"]}, found)
        if not found:
            for title in ctx["titles"][:2]:
                for q in _queries(ctx, title):
                    self._query({"movie": q}, found)
                    if _relevant(found, ctx):
                        break
                if _relevant(found, ctx):
                    break
        return list(found.values())

    def _query(self, params, found, pages=2):
        params = dict(params, act="search")
        params["select-language"] = 2
        for page in range(pages):
            if page:
                params["st"] = 25 * page
            page_html = _get(self.BASE, params, referer="http://subs.sab.bz/").decode("cp1251", "replace")
            rows = self.ROW_RE.findall(page_html)
            for row in rows:
                cand = self._row(row)
                if cand:
                    found[cand["id"]] = cand
            if len(rows) < 25:
                break

    def _row(self, row):
        m = self.LINK_RE.search(row)
        if not m:
            return None
        attach_id, tip, title, year = m.groups()
        tip = tip.replace("\\'", "'")
        tds = [_text(td) for td in self.TD_RE.findall(row)]
        imdb = re.search(r"imdb\.com/title/(tt\d+)", row)
        fmt = re.search(r"<b>Формат</b>:\s*(\w+)", tip)
        info_at = tip.find("Доп. инфо")
        info = _text(tip[info_at:]) if info_at >= 0 else ""
        info = re.sub(r"Забележки от екипа.*$", "", info, flags=re.S)
        season, episode = _season_episode_of_title(title)
        # columns after the title: date, language, CDs, fps, uploader, imdb, downloads, ...
        try:
            i = next(n for n, td in enumerate(tds) if td.startswith(html.unescape(title).strip()))
        except StopIteration:
            i = 3
        col = tds[i + 1:]
        return {
            "source": self.id,
            "id": "sab:" + attach_id,
            "title": html.unescape(title).strip(),
            "year": int(year),
            "season": season,
            "episode": episode,
            "imdb": imdb.group(1) if imdb else None,
            "cds": _int(col[2]) if len(col) > 2 else 1,
            "fps": _float(col[3]) if len(col) > 3 else None,
            "downloads": _int(col[6]) if len(col) > 6 else 0,
            "fmt": (fmt.group(1).lower() if fmt else ""),
            "info": info,
            "url": "%s?act=download&attach_id=%s" % (self.BASE, attach_id),
        }

    def entries(self, cand):
        return _unpack(_get(cand["url"], referer="http://subs.sab.bz/index.php?act=search"))


class Unacs(object):
    id = "unacs"
    name = "subsunacs.net"
    BASE = "https://subsunacs.net"
    ROW_RE = re.compile(r'<td class="tdMovie">(.*?)</tr>', re.S)
    LINK_RE = re.compile(r'<a href="(/subtitles/[^"]*?-(\d+)/)" class="tooltip" title="([^"]*)">([^<]*)</a>'
                         r'<span class="smGray">(?:&nbsp;)?\s*\((\d{4})\)', re.S)
    TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
    ENTRY_RE = re.compile(r'<a href="(/getentry\.php\?id=\d+&(?:amp;)?ei=\d+)">([^<]+)</a>')

    def search(self, ctx):
        found = {}
        for title in ctx["titles"][:2]:
            for q in _queries(ctx, title):
                page_html = _get(self.BASE + "/search.php", {"m": q, "t": "Submit"},
                                 referer=self.BASE + "/search.php").decode("cp1251", "replace")
                for row in self.ROW_RE.findall(page_html):
                    cand = self._row(row)
                    if cand:
                        found[cand["id"]] = cand
                if _relevant(found, ctx):
                    break
            if _relevant(found, ctx):
                break
        return list(found.values())

    def _row(self, row):
        m = self.LINK_RE.search(row)
        if not m:
            return None
        path, sub_id, tip, title, year = m.groups()
        tip_text = html.unescape(tip)
        poster = re.search(r"/ii/big/(\d+)\.jpg", tip_text)
        fmt = re.search(r"Формат:\s*</b>\s*(\w+)", tip_text)
        info_at = tip_text.find("Инфо:")
        info = _text(tip_text[info_at + 5:]) if info_at >= 0 else ""
        tds = [_text(td) for td in self.TD_RE.findall("<td>" + row)]
        season, episode = _season_episode_of_title(title)
        return {
            "source": self.id,
            "id": "unacs:" + sub_id,
            "title": html.unescape(title).strip(),
            "year": int(year),
            "season": season,
            "episode": episode,
            "imdb": ("tt%07d" % int(poster.group(1))) if poster and int(poster.group(1)) else None,
            # columns: movie, CDs, fps, rating, comments, uploader, downloads, ...
            "cds": _int(tds[1]) if len(tds) > 1 else 1,
            "fps": _float(tds[2]) if len(tds) > 2 else None,
            "downloads": _int(tds[6]) if len(tds) > 6 else 0,
            "fmt": fmt.group(1).lower() if fmt else "",
            "info": info,
            "url": self.BASE + path,
        }

    def entries(self, cand):
        data = _get(cand["url"], referer=self.BASE + "/search.php")
        if data[:2] == b"PK" or data[:4] == b"Rar!":
            # coming from the search page, the site sends the archive itself
            return _unpack(data)
        page = data.decode("cp1251", "replace")
        out = []
        for href, name in self.ENTRY_RE.findall(page):
            name = html.unescape(name).strip()
            if name.lower().endswith(SUB_EXT):
                url = self.BASE + html.unescape(href)
                out.append((name, (lambda u=url: _get(u, referer=cand["url"]))))
        return out


def _relevant(found, ctx):
    """Whether the results already hold this movie (by IMDb id when known)."""
    if not ctx["imdb"]:
        return bool(found)
    return any(c["imdb"] == ctx["imdb"] for c in found.values())


def _cache_path(name):
    d = CONFIG.get("cache_dir")
    if not d:
        return None
    if not os.path.isdir(d):
        os.makedirs(d)
    return os.path.join(d, name)


def _cache_read(name, max_age):
    path = _cache_path(name)
    if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return None


def _cache_write(name, data):
    path = _cache_path(name)
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)


class SubsBg(object):
    """subsbg.com: a small, new site whose whole catalog (with IMDb ids and release names) is one JSON."""
    id = "subsbg"
    name = "subsbg.com"
    BASE = "https://subsbg.com/"
    CACHE_SECONDS = 3 * 3600
    _catalog = None  # per process

    def catalog(self):
        if SubsBg._catalog is None:
            data = _cache_read("subsbg_catalog.json", self.CACHE_SECONDS)
            if data is None:
                data = json.loads(_get(self.BASE + "api.php", {"action": "catalog"}, referer=self.BASE).decode("utf-8"))
                _cache_write("subsbg_catalog.json", data)
            SubsBg._catalog = data.get("titles") or []
        return SubsBg._catalog

    def search(self, ctx):
        from .release import norm_title
        wanted = set(norm_title(t) for t in ctx["titles"])
        out = []
        for t in self.catalog():
            if ctx["imdb"] and t.get("imdb"):
                if t["imdb"] != ctx["imdb"]:
                    continue
            elif norm_title(t.get("title")) not in wanted:
                continue
            for r in t.get("releases") or []:
                if r.get("demo") or not r.get("published", True) or r.get("language", "bg") != "bg":
                    continue
                season = r.get("season") or None
                out.append({
                    "source": self.id,
                    "id": "subsbg:%s" % r["rid"],
                    "title": t.get("title", ""),
                    "year": t.get("year"),
                    "season": season,
                    "episode": (r.get("episode") or None) if season else None,
                    "imdb": t.get("imdb"),
                    "cds": 1,
                    "fps": _float(str(r.get("fps") or "")),
                    "downloads": r.get("downloads") or 0,
                    "fmt": (r.get("format") or "").lower(),
                    "info": r.get("name") or "",
                    "file_name": r.get("filename") or "subtitle.srt",
                    "url": self.BASE + (r.get("url") or "api.php?action=download&id=%s" % r["rid"]),
                })
        return out

    def entries(self, cand):
        data = _get(cand["url"], referer=self.BASE)
        if data[:2] == b"PK" or data[:4] == b"Rar!":
            return _unpack(data)
        return [(cand.get("file_name") or "subtitle.srt", lambda: data)]


class OpenSubtitlesError(Exception):
    pass


class OpenSubtitles(object):
    """OpenSubtitles.com REST API. Needs an API key; downloads count against the account's daily quota."""
    id = "opensubtitles"
    name = "OpenSubtitles"
    API = "https://api.opensubtitles.com/api/v1"
    USER_AGENT = "Streamer v0.6.0"
    TOKEN_SECONDS = 12 * 3600

    def __init__(self):
        self.conf = CONFIG.get("opensubtitles") or {}
        if not self.conf.get("api_key"):
            raise OpenSubtitlesError("no API key")

    def _request(self, path, params=None, body=None, token=None, base=None):
        url = (("https://%s/api/v1" % base) if base else self.API) + path
        if params:
            # the API redirects unless parameters are sorted and lower case
            url += "?" + urllib.parse.urlencode(sorted((k, str(v).lower()) for k, v in params.items()))
        headers = {"Api-Key": self.conf["api_key"], "User-Agent": self.USER_AGENT,
                   "Accept": "application/json", "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                message = json.loads(e.read().decode("utf-8")).get("message")
            except Exception:
                message = None
            raise OpenSubtitlesError("%s %s" % (e.code, message or e.reason))

    def _login(self, force=False):
        """(token, base_url) or (None, None) without an account. Cached: the API limits logins."""
        if not self.conf.get("username") or not self.conf.get("password"):
            return None, None
        key = "%s|%s" % (self.conf["username"], self.conf["api_key"])
        cached = None if force else _cache_read("opensubtitles_login.json", self.TOKEN_SECONDS)
        if cached and cached.get("key") == key:
            return cached["token"], cached.get("base_url")
        data = self._request("/login", body={"username": self.conf["username"], "password": self.conf["password"]})
        _cache_write("opensubtitles_login.json", {"key": key, "token": data["token"], "base_url": data.get("base_url")})
        return data["token"], data.get("base_url")

    def search(self, ctx):
        params = {"languages": "bg"}
        imdb = int(ctx["imdb"][2:]) if ctx["imdb"] else None
        if ctx["season"] is not None:
            if imdb:
                params["parent_imdb_id"] = imdb
            else:
                params["query"] = ctx["titles"][0] if ctx["titles"] else ""
            params["season_number"] = ctx["season"]
            if ctx["episode"] is not None:
                params["episode_number"] = ctx["episode"]
        elif imdb:
            params["imdb_id"] = imdb
        elif ctx["titles"]:
            params["query"] = ctx["titles"][0]
            if ctx["year"]:
                params["year"] = ctx["year"]
        else:
            return []
        if ctx.get("hash"):
            params["moviehash"] = ctx["hash"]
        out = []
        for item in self._request("/subtitles", params).get("data") or []:
            a = item.get("attributes") or {}
            files = a.get("files") or []
            if not files or a.get("language") != "bg":
                continue
            f = a.get("feature_details") or {}
            episode_type = (f.get("feature_type") or "").lower() == "episode"
            imdb_of = f.get("parent_imdb_id") if episode_type else f.get("imdb_id")
            out.append({
                "source": self.id,
                "id": "os:%s" % files[0]["file_id"],
                "file_id": files[0]["file_id"],
                "title": (f.get("parent_title") if episode_type else f.get("title")) or f.get("movie_name") or "",
                "year": f.get("year"),
                "season": f.get("season_number") if episode_type else None,
                "episode": f.get("episode_number") if episode_type else None,
                "imdb": ("tt%07d" % imdb_of) if imdb_of else None,
                "cds": len(files),
                "fps": a.get("fps") or None,
                "downloads": a.get("download_count") or 0,
                "fmt": "srt",
                "info": " ".join(x for x in (a.get("release"), files[0].get("file_name")) if x),
                "file_name": files[0].get("file_name") or "subtitle.srt",
                "hash_match": bool(a.get("moviehash_match")),
                "machine": bool(a.get("machine_translated") or a.get("ai_translated")),
                "url": a.get("url") or "",
            })
        return out

    def entries(self, cand):
        token, base = self._login()
        try:
            data = self._request("/download", body={"file_id": cand["file_id"]}, token=token, base=base)
        except OpenSubtitlesError as e:
            if token and str(e).startswith("401"):
                token, base = self._login(force=True)
                data = self._request("/download", body={"file_id": cand["file_id"]}, token=token, base=base)
            else:
                raise
        name = cand.get("file_name") or "subtitle.srt"
        if not name.lower().endswith(SUB_EXT):
            name += ".srt"
        content = _get(data["link"])
        return [(name, lambda: content)]


class SubSourceError(Exception):
    pass


class SubSource(object):
    """SubSource.net API v1 (the successor of Subscene). Free key from the account's API tab."""
    id = "subsource"
    name = "SubSource"
    API = "https://api.subsource.net/api/v1"
    LANGUAGE = "bulgarian"

    def __init__(self):
        self.key = (CONFIG.get("subsource") or {}).get("api_key")
        if not self.key:
            raise SubSourceError("no API key")

    def _request(self, path, params=None, raw=False):
        url = net.build_url(self.API + path, params)
        req = urllib.request.Request(url, headers={"X-API-Key": self.key, "User-Agent": OpenSubtitles.USER_AGENT,
                                                   "Accept": "application/zip" if raw else "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = resp.read()
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode("utf-8"))
                message = body.get("message") or body.get("error")
            except Exception:
                message = None
            raise SubSourceError("%s %s" % (e.code, message or e.reason))
        return data if raw else json.loads(data.decode("utf-8"))

    def _titles(self, ctx):
        """SubSource's own entries (movieId) for the video: by IMDb id, else by title."""
        series = ctx["season"] is not None
        params = {"type": "series" if series else "movie"}
        if series:
            params["season"] = ctx["season"]
        if ctx["imdb"]:
            params.update(searchType="imdb", imdb=ctx["imdb"])
        elif ctx["titles"]:
            params.update(searchType="text", q=ctx["titles"][0])
            if ctx["year"] and not series:
                params["year"] = ctx["year"]
        else:
            return []
        found = self._request("/movies/search", params).get("data") or []
        if series:
            found = [m for m in found if m.get("season") in (None, ctx["season"])]
        if ctx["imdb"]:
            found = [m for m in found if not m.get("imdbId") or m["imdbId"] == ctx["imdb"]] or found
        return found[:2]

    def search(self, ctx):
        out = []
        for movie in self._titles(ctx):
            data = self._request("/subtitles", {"movieId": movie["movieId"], "language": self.LANGUAGE,
                                                "limit": 100, "sort": "popular"})
            for sub in data.get("data") or []:
                if (sub.get("language") or "").lower() != self.LANGUAGE:
                    continue
                releases = [r for r in (sub.get("releaseInfo") or []) if r]
                season = episode = None
                if ctx["season"] is not None:
                    season = movie.get("season") or ctx["season"]
                    episodes = set(season_episode(r)[1] for r in releases) - {None}
                    # one episode named in every release: an episode subtitle; otherwise a season pack
                    episode = episodes.pop() if len(episodes) == 1 else None
                out.append({
                    "source": self.id,
                    "id": "subsource:%s" % sub["subtitleId"],
                    "subtitle_id": sub["subtitleId"],
                    "title": movie.get("title") or "",
                    "year": movie.get("releaseYear"),
                    "season": season,
                    "episode": episode,
                    "imdb": movie.get("imdbId") or None,
                    "cds": 1,  # 'files' counts the files of a season pack, not CDs
                    "fps": _float(str(sub.get("framerate") or "")),
                    "downloads": sub.get("downloads") or 0,
                    "fmt": "",
                    "info": " ".join(releases + [sub.get("commentary") or ""]).strip(),
                    "url": "",
                })
        return out

    def entries(self, cand):
        return _unpack(self._request("/subtitles/%s/download" % cand["subtitle_id"], raw=True))


def opensubtitles_hash(url, size, timeout=20):
    """OpenSubtitles hash of a remote video (needs HTTP Range support, e.g. Elementum's file server)."""
    block = 65536

    if not size:
        req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": BROWSER_UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            m = re.search(r"/(\d+)$", resp.headers.get("Content-Range") or "")
            size = int(m.group(1)) if m else 0
    if not size or size < 2 * block:
        return None
    return hash_from_reader(lambda start: _read_range(url, start, block, timeout), size)


def hash_from_reader(read, size):
    """OpenSubtitles hash: size + 64-bit little-endian sum of the first and last 64 KB."""
    block = 65536
    h = size
    for chunk in (read(0), read(size - block)):
        if len(chunk) != block:
            raise IOError("short read")
        for (q,) in struct.iter_unpack("<Q", chunk):
            h = (h + q) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def _read_range(url, start, block, timeout):
    req = urllib.request.Request(url, headers={"Range": "bytes=%d-%d" % (start, start + block - 1),
                                               "User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 206 and start:
            raise IOError("no range support")
        return resp.read(block)


SOURCES = {SabBz.id: SabBz, Unacs.id: Unacs, SubsBg.id: SubsBg, OpenSubtitles.id: OpenSubtitles,
           SubSource.id: SubSource}
