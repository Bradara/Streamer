# -*- coding: utf-8 -*-
"""Bulgarian subtitle sites (HTML scraping). Pure Python, no Kodi imports.

Each source has:
    search(ctx)     -> [candidate, ...]
    entries(cand)   -> [(file_name, fetch), ...]   fetch() -> bytes

candidate = {source, id, title, year, season, episode, imdb, fps, cds, downloads, fmt, info, url}
  season/episode are parsed from the site's title ('Show - 01x05', 'Show - Season 2');
  episode None with a season means a season pack.
"""
import html
import io
import re
import urllib.request
import zipfile

from .. import net
from .release import season_episode

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
SUB_EXT = (".srt", ".sub", ".ass", ".ssa", ".smi", ".vtt")

# function(bytes) -> [(name, fetch)] for RAR archives. Python cannot unpack RAR by itself;
# inside Kodi this is set to an opener that uses Kodi's archive support (vfs.libarchive).
RAR_OPENER = None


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


SOURCES = {SabBz.id: SabBz, Unacs.id: Unacs}
