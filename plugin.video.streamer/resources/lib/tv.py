# -*- coding: utf-8 -*-
"""Live TV: free Bulgarian channels and the user's own M3U playlist. Pure Python (no Kodi imports).

channel = {'id', 'name', 'group', 'logo', 'url', 'headers'}

CHANNELS holds only free channels that the broadcasters stream openly themselves. Anything else
(e.g. the channels of the user's TV subscription) comes from the playlist in the settings.
"""
import hashlib
import re
import urllib.parse

from . import net

IMGUR = "https://i.imgur.com/"
NETERRA = "https://streamer103.neterra.tv/"

# (id, name, group, logo, url)
_FREE = [
    ("tv1", "TV1", "Общи", IMGUR + "YLDp5u3.png", "https://tv1.cloudcdn.bg/temp/livestream.m3u8"),
    ("kanal0", "Канал 0", "Общи", IMGUR + "mycxET5.jpg", "https://old.rn-tv.com/k0/stream.m3u8"),
    ("live7", "Live 7 TV", "Общи", IMGUR + "1VIWMNy.png",
     "https://cdn-eu-west-prod-ingest-infra-dacast-com.akamaized.net/"
     "df7ffb5d-c132-47c2-9bf4-3adaa96fdf5a/index.m3u8"),
    ("tvsb", "ТВ Справедлива България", "Общи", "https://tvsb.bg/theme/images/logo.png",
     "https://tv.tvsb.bg/112.m3u8"),
    ("zagora", "ТВ Загора", "Общи", IMGUR + "DvBboqe.png", "http://zagoratv.ddns.net:8080/tvzagora.m3u8"),
    ("shumen", "ТВ Шумен", "Общи", "", "http://109.104.223.124/hls/stream1.m3u8"),
    ("travel", "Travel TV", "Тематични", IMGUR + "5xllfed.png", NETERRA + "travel/live.m3u8"),
    ("thisisbg", "This is Bulgaria", "Тематични", IMGUR + "062jkXw.png", NETERRA + "thisisbulgaria/live.m3u8"),
    ("agro", "Агро ТВ", "Тематични", IMGUR + "tPMNDtD.png", "https://restr2.bgtv.bg/agro/hls/agro.m3u8"),
    ("codehealth", "Code Health", "Тематични", IMGUR + "NXBMzGV.png",
     "https://cdn2.invivo.bg/codehealth_test/index.m3u8"),
    ("codefashion", "Code Fashion", "Тематични", IMGUR + "mVc2g64.png",
     "https://cdn2.invivo.bg/Codefashion_5500/index.m3u8"),
    ("thevoice", "The Voice", "Музика", IMGUR + "OoJSmoj.png", "https://bss1.neterra.tv/thevoice/thevoice.m3u8"),
    ("magic", "Magic TV", "Музика", IMGUR + "n7bcrrp.png", "https://bss1.neterra.tv/magictv/magictv.m3u8"),
    ("city", "City TV", "Музика", IMGUR + "mFL452f.png", "https://tv.city.bg/play/tshls/citytv/index.m3u8"),
    ("dstv", "DSTV", "Музика", IMGUR + "YMgzzkf.png", "http://46.249.95.140:8081/hls/data.m3u8"),
    ("rmtv", "RMTV", "Музика", "https://rmtv.bg/img/logo.png",
     "https://transcoder1.bitcare.eu/streaming/rimextv/rmtv.m3u8"),
    ("tiankov", "Тянков Фолк", "Музика", IMGUR + "VKY4q64.png", NETERRA + "tiankov-folk/live.m3u8"),
    ("tiankov_orient", "Тянков Ориент Фолк", "Музика", IMGUR + "33LexyP.png", NETERRA + "tiankov-orient/live.m3u8"),
    ("hope", "Hope Channel", "Религия", IMGUR + "bxzeEML.png",
     "https://hc1.hopetv.bg/live/hopetv_all.smil/playlist.m3u8"),
    ("light", "Light Channel", "Религия", IMGUR + "S3Fbf8T.png",
     "https://streamer1.streamhost.org/salive/GMIlcbgM/playlist.m3u8"),
    ("orthodox", "Пловдивска православна ТВ", "Религия", "",
     "http://78.130.149.196:1935/live/pptv.stream/playlist.m3u8"),
]
CHANNELS = [{"id": c[0], "name": c[1], "group": c[2], "logo": c[3], "url": c[4], "headers": {}} for c in _FREE]

NO_GROUP = "Други"
MAX_PLAYLIST = 30 * 1024 * 1024
ATTR = re.compile(r'([\w-]+)="([^"]*)"')
HEADER_NAMES = {"user-agent": "User-Agent", "http-user-agent": "User-Agent",
                "referer": "Referer", "referrer": "Referer", "http-referrer": "Referer",
                "http-referer": "Referer", "origin": "Origin", "http-origin": "Origin"}


def parse_m3u(text):
    """Channels of an extended M3U playlist, in its order."""
    out, name, attrs, headers, group = [], "", {}, {}, ""
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            attrs = {k.lower(): v for k, v in ATTR.findall(line)}
            # the name follows the first comma outside the quoted attributes
            name = re.sub(r'"[^"]*"', "", line).partition(",")[2].strip() or attrs.get("tvg-name", "")
            headers = {HEADER_NAMES[k]: v for k, v in attrs.items() if k in HEADER_NAMES and v}
            group = attrs.get("group-title", "")
        elif line.upper().startswith("#EXTGRP:"):
            group = group or line[8:].strip()
        elif line.upper().startswith("#EXTVLCOPT:"):
            key, _, value = line[11:].partition("=")
            key = HEADER_NAMES.get(key.strip().lower())
            if key and value.strip():
                headers[key] = value.strip()
        elif not line.startswith("#"):
            url, _, tail = line.partition("|")  # Kodi style: url|User-Agent=...&Referer=...
            for part in tail.split("&"):
                key, _, value = part.partition("=")
                key = HEADER_NAMES.get(key.strip().lower())
                if key and value:
                    headers[key] = urllib.parse.unquote(value)
            if re.match(r"(?i)(https?|rtmps?|rtsp|udp|rtp|mms)://", url):
                title = name or url
                out.append({
                    # by name: the addresses in a playlist often carry a token that changes
                    "id": "m" + hashlib.sha1(title.lower().encode("utf-8")).hexdigest()[:14],
                    "name": title, "group": group.split(";")[0].strip() or NO_GROUP,
                    "logo": attrs.get("tvg-logo", ""), "url": url, "headers": headers,
                })
            name, attrs, headers, group = "", {}, {}, ""
    return out


def load_playlist(url, timeout=25):
    """Download and parse a playlist. Only http(s): the address comes from the user's settings."""
    url = (url or "").strip()
    if not re.match(r"(?i)https?://", url):
        raise ValueError("адресът на M3U списъка трябва да започва с http:// или https://")
    with net.open_url(url, timeout=timeout) as resp:
        data = resp.read(MAX_PLAYLIST + 1)
    if len(data) > MAX_PLAYLIST:
        raise ValueError("M3U списъкът е твърде голям")
    return parse_m3u(data.decode("utf-8", "replace"))


def groups(channels):
    """Group names in the order of the list, without repeats."""
    return list(dict.fromkeys(c["group"] for c in channels))
