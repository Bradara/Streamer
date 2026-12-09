# -*- coding: utf-8 -*-
"""Parse release names (scene file names, rutor titles) into what subtitle matching needs.

Pure Python, no Kodi imports.
"""
import os
import re

CYRILLIC = re.compile(u"[Ѐ-ӿ]")

# source family -> pattern, checked in order (WEB-DLRip is web, BDRip is bluray, ...)
SOURCES = [
    ("bluray", r"blu-?ray|bd-?rip|br-?rip|bd-?remux|remux|bd25|bd50|\buhd\b|\bbd\b"),
    ("web", r"web-?dl|web-?rip|\bweb\b|amzn|netflix|\bnf\b|hmax|dsnp|atvp|itunes"),
    ("hdtv", r"hdtv|tv-?rip|sat-?rip|\bdvb\b"),
    ("dvd", r"dvd-?rip|dvd5|dvd9|dvdscr|\bdvd\b"),
    ("hdrip", r"hd-?rip"),
    ("cam", r"\bcam\b|hdcam|telesync|\bts\b"),
]
RESOLUTION = re.compile(r"\b(2160|1080|720|576|480)[pi]\b", re.I)
SXXEYY = re.compile(r"\bS(\d{1,2})[ ._-]*E(\d{1,3})\b", re.I)
NXNN = re.compile(r"\b(\d{1,2})x(\d{2,3})\b", re.I)
SEASON_ONLY = re.compile(r"\bS(\d{1,2})\b|\bseason[ ._-]*(\d{1,2})\b|\bсезон[ ._-]*(\d{1,2})\b", re.I)
EPISODE_ONLY = re.compile(r"\b(?:E|EP|Episode|Серия)[ ._-]?(\d{1,3})\b", re.I)
YEAR = re.compile(r"\b(19[2-9]\d|20[0-4]\d)\b")
VIDEO_EXT = re.compile(r"\.(mkv|mp4|avi|m4v|mov|webm|ts|wmv|mpe?g)$", re.I)


def tokens(text):
    return [t for t in re.split(r"[^0-9a-z]+", (text or "").lower()) if t]


def norm_title(text):
    """'The Hit: Part 2!' -> 'the hit part 2'. Leading articles are kept: sites keep them too."""
    text = (text or "").lower().replace("&", " and ")
    return " ".join(tokens(text))


def source_family(text):
    low = (text or "").lower()
    for family, pattern in SOURCES:
        if re.search(pattern, low):
            return family
    return None


def resolution(text):
    m = RESOLUTION.search(text or "")
    return m.group(1) if m else None


def release_group(stem):
    """'Flatliners.1990.720p.BluRay.x264-iLL' -> 'ill'. Only for scene-style names."""
    stem = re.sub(r"\[[^\]]*\]$", "", stem or "").strip()
    m = re.search(r"-([A-Za-z0-9]{2,20})$", stem)
    if not m:
        return None
    group = m.group(1).lower()
    # things that look like a group but are part of the release description
    if group in ("dl", "rip", "hd", "web", "x264", "x265", "h264", "h265", "hevc", "avc", "ac3", "dts", "aac") \
            or RESOLUTION.match(group + " "):
        return None
    return group


def season_episode(text):
    """(season, episode) from a file or release name; either may be None."""
    text = text or ""
    m = SXXEYY.search(text) or NXNN.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    season = episode = None
    m = SEASON_ONLY.search(text)
    if m:
        season = int(next(g for g in m.groups() if g))
    m = EPISODE_ONLY.search(text)
    if m:
        episode = int(m.group(1))
    return season, episode


def parse_rutor_title(title):
    """'Стукач / The Hit (1984) BDRip 1080p | P, A' -> {'titles': ['The Hit'], 'year': 1984, 'season': None}

    Series: 'Друзья / Friends [S05] (1998) ...' or '... [06x01-02 из 10] (2026) ...'.
    All latin-script names are returned, the English one is usually first.
    """
    title = title or ""
    m = re.search(r"\((\d{4})(?:\s*[-–]\s*\d{4})?\)", title)
    year = int(m.group(1)) if m else None
    head = title[:m.start()] if m else title.split("|")[0]
    season = None
    for bracket in re.findall(r"\[([^\]]*)\]", head):
        sm = re.search(r"\bS(\d{1,2})\b", bracket, re.I) or re.search(r"\b(\d{1,2})x\d", bracket) \
            or re.search(r"(?:сезон|season)\s*(\d{1,2})", bracket, re.I) or re.search(r"(\d{1,2})\s*сезон", bracket, re.I)
        if sm:
            season = int(sm.group(1))
    head = re.sub(r"\[[^\]]*\]", " ", head)
    parts = [p.strip(" .,-") for p in head.split("/")]
    latin = [p for p in parts if p and not CYRILLIC.search(p)]
    return {"titles": latin, "year": year, "season": season}


def title_from_filename(stem):
    """'The.Hit.1984.BDRip.1080p' -> ('The Hit', 1984). Cuts at the year or SxxEyy marker."""
    cut = len(stem)
    year = None
    for rx in (SXXEYY, NXNN, RESOLUTION):
        m = rx.search(stem)
        if m:
            cut = min(cut, m.start())
    # the year that comes first after the title (ignore a leading year like '1917.2019...')
    for m in YEAR.finditer(stem):
        if m.start() > 0 and m.start() <= cut:
            year = int(m.group(1))
            cut = m.start()
            break
    name = re.sub(r"[._]+", " ", stem[:cut]).strip(" -[(")
    return name, year


def build_context(item_title="", file_name="", torrent_name="", imdb="", size=0):
    """Everything known about the video being played, as a plain dict (stored as JSON)."""
    base = os.path.basename((file_name or "").replace("\\", "/"))
    stem = VIDEO_EXT.sub("", base)
    rutor = parse_rutor_title(item_title) if item_title else {"titles": [], "year": None, "season": None}
    titles = list(rutor["titles"])
    file_title, file_year = title_from_filename(stem)
    if file_title and not CYRILLIC.search(file_title) and norm_title(file_title) not in [norm_title(t) for t in titles]:
        titles.append(file_title)
    if not titles and item_title and not CYRILLIC.search(item_title):
        titles.append(re.sub(r"\s*\(.*$", "", item_title).strip())

    season, episode = season_episode(stem)
    if season is None and rutor["season"] is not None:
        season = rutor["season"]
    if season is None and episode is not None:
        season = 1
    if season is not None and episode is None:
        # files of a season pack are often just '05. Name.mkv' or 'Show.E05.mkv'
        m = re.match(r"^(\d{1,3})\b", stem)
        if m:
            episode = int(m.group(1))

    release_text = " ".join(x for x in (stem, torrent_name) if x)
    return {
        "titles": titles,
        "year": rutor["year"] or file_year,
        "season": season,
        "episode": episode,
        "imdb": (imdb or "").strip() or None,
        "file": base,
        "stem": stem,
        "torrent": torrent_name or "",
        "group": release_group(stem) or release_group(torrent_name),
        "source": source_family(release_text) or source_family(item_title),
        "resolution": resolution(release_text) or resolution(item_title),
        "size": int(size or 0),
    }
