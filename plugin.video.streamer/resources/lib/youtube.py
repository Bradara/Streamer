# -*- coding: utf-8 -*-
"""YouTube channels of TV stations: what is on air now and the newest videos. Pure Python, no API key.

Only lists videos. Playing them is left to the YouTube add-on (Kodi) or YouTube's own player (Stremio).
"""
import re
import xml.etree.ElementTree as ET

from . import net

FEED = "https://www.youtube.com/feeds/videos.xml"
LIVE_PAGE = "https://www.youtube.com/channel/%s/live"
THUMB = "https://i.ytimg.com/vi/%s/hqdefault.jpg"
# SOCS: without it YouTube answers visitors from the EU with its cookie consent page
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/140.0.0.0 Safari/537.36", "Cookie": "SOCS=CAI"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "m": "http://search.yahoo.com/mrss/"}

_AVATAR = "https://yt3.googleusercontent.com/"
# (channel id, name, group, avatar)
_CHANNELS = [
    ("UCuVRmceoeYqL6Dc_lNKIrRA", "България 24", "Българска телевизия",
     "ytc/AIdro_n0OLo0Ntdw0ohdvGq2mYY2BqlE9NshCGP9vKd4L5oi4tM=s400"),
    ("UCU1i6qBMjY9El6q5L2OK8hA", "Euronews Bulgaria", "Българска телевизия",
     "r-XR2aeiO415oo_L3K2yP6IKJfFMlqumlbGn4_uhbAor_K-yKo0CRaGIwTZ2FLrKNkyKIe9Cjg=s400"),
    ("UCTJe8dA3UVlPV96m31A6EmA", "Bloomberg TV Bulgaria", "Българска телевизия",
     "ytc/AIdro_kt4amviyQP1knY2cjjLxuKU0PJpFBWngcVh4KFyE0SLY8=s400"),
    ("UCYRY_SSdXPpeV8oxI96Q51w", "Евроком", "Българска телевизия",
     "ytc/AIdro_mY6t9Ir-ZbMpH7REwaPbJ75BdDkfrHClrt5TdFQw_GYao=s400"),
    ("UCyg7kgIahi8k7zTXEi7aGWw", "Добруджа ТВ", "Българска телевизия",
     "ytc/AIdro_k3JNj859CsHhHnx4uQ4MkHfphtH6V3UqH2UDg3VkCJhQ=s400"),
    ("UC0MMpgDx3m4aHKeYd3ntjdA", "ПОТВ Тракия", "Българска телевизия",
     "Gyx4GNJWTT1OS4CwlXOMtJVgvdCsRKRcmsKJd2jYD0Cp3W-oWc9ZV8QvnJHpJg1RzvMQa7fZhw=s400"),
    ("UCjSSqcrfp99Pv7Ksc89-mEQ", "Телевизия Шумен", "Българска телевизия",
     "NQ9bA58z1oQZ8rRFD0Ni_vGuCBYuhBm25J2QoEfxeLXYsGqShM-4DBm3Q6eaRRb29W04n1t3=s400"),
    ("UCmQg2tGWvZxCbtKC8ZckegA", "Часът на Нови пазар", "Българска телевизия",
     "Rlc7JregCO5Nr3DoSV2cBSMC7mGgR7csvdqnKzozSipUw41YNIQp7ZcxkAUdgraaTYAmIzP4fA=s400"),
    ("UCaHLk0UvJKixmb7crzkg7XQ", "ТВ Стойчев", "Българска телевизия",
     "ytc/AIdro_nuAeR9Te28dbOtzUS62Lvuz5f7HvrYhQIrQES0Ugb-wpQ=s400"),
    ("UCffdZGxiVRy3i9EaZF4m0wA", "Планета (Planeta Official)", "Музика и фолклор",
     "pz4cdB_wPwpSYHRQEXZgUPysvDoCwVp9XjJ1qezL51OtHeiAwZF3ZM4AoGRGJJG9qXGwCi-uUQ=s400"),
    ("UCGhmgKOCc-jH-VFXdZSEmhQ", "Планета ТВ", "Музика и фолклор",
     "NhV4X_NYDKQaWSaLu3A2uCHRk1LHlP2h9n2pgns8wFeUTvdkvJYJm6AWA1WyRmwahpgWN0RUVQ=s400"),
    ("UCw5hh1zZ-payUMXI5vouGOQ", "Планета Фолк", "Музика и фолклор",
     "FKFiiOXnTpGEzpvskrKNsLg54jtf0ZGzLku3jMTzgwCyXS40GO2WK936iWREFS1VQQJmf5h4kH4=s400"),
    ("UCxeMrViqXdLty51nKv3x-bQ", "Фен ТВ", "Музика и фолклор",
     "AztZFsFhAdb1huddZsmpsURumHNLI4itl--yFZ8_yR4VA39ZX-3ei-hqh1y82Ulat0Fh3OzuKw=s400"),
    ("UCptENFbwjv79hmQPymnwKcA", "Фен Фолк ТВ", "Музика и фолклор",
     "QR8DvggPyxr_ik91hD87EU3P7QHXyDXr9WN92DIXIE5oH1YA5oHDRhvMWjWjp4d4z5YN6gBz=s400"),
    ("UCC1denpzBu4767_Et0WMT2w", "Фолклор ТВ", "Музика и фолклор",
     "ytc/AIdro_njz9LaqJOtZiv9ICAcdGwNDL7qFmfMh_w6ql__rwc94jE=s400"),
    ("UCoMdktPbSTixAyNGwb-UYkQ", "Sky News", "Световни новини",
     "dGnkztdrLtXRlzkdqReeL-NES2761xxmNVcJhGKqFpR0vQBoP9XaxnXF95FDpwrjyFr2iJvV8Es=s400"),
    ("UCSrZ3UV4jOidv8ppoVuvW9Q", "Euronews (английски)", "Световни новини",
     "8MyE7rxMBfLZOpYkJVJFm1C8I9jxbceBbOJS9OhrepZMVGxGV-OEJU-UdLOew_qR_l-knETWeu4=s400"),
    ("UCNye-wNBqNL5ZzHSJj3l8Bg", "Al Jazeera (английски)", "Световни новини",
     "XsTga3Nsfc1E6ZgC6HfHfzTG_3zhuZleOnsKxSK2aILMjwkkIm-0vdALFaU-yt0Lw07iLtbSifk=s400"),
    ("UCQfwfsi5VrQ8yKZ-UWmAEFg", "France 24 (английски)", "Световни новини",
     "ytc/AIdro_n_QTJ5-GLGnftQFkb7Kp36W2eBH3H-7ZqTQxzFkkqGrIE=s400"),
    ("UCknLrEdhRCp1aegoMqRaCZg", "DW News (английски)", "Световни новини",
     "NSOdTQTWlqMy8O_j32dx-ftfTCHMOt04Hm7KZ4pfAK6-eQzQSZMWvvss90kG8KQfJ7iNP3phyA=s400"),
    ("UCLA_DiR1FfKNvjuUpBHmylQ", "NASA", "Световни новини",
     "eIf5fNPcIcj9ig-wZBeq4stFy1lgjWTW1nLT5dYlFkHZprZ03QBiMcbpwNMB6XSBjrSFGtAGQg=s400"),
]
CHANNELS = [{"id": c[0], "name": c[1], "group": c[2], "logo": _AVATAR + c[3]} for c in _CHANNELS]
BY_ID = {c["id"]: c for c in CHANNELS}


def live_video(channel_id):
    """Id of the video the channel is broadcasting now, or None."""
    page = net.get(LIVE_PAGE % channel_id, headers=HEADERS, timeout=15).decode("utf-8", "replace")
    # the /live address opens the broadcast; with none on air it is the channel's own page
    m = (re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', page)
         or re.search(r'"currentVideoEndpoint":\{.{0,600}?"watchEndpoint":\{"videoId":"([\w-]{11})"', page))
    if not m or '"status":"LIVE_STREAM_OFFLINE"' in page:  # only announced, not started
        return None
    return m.group(1)


def latest(channel_id):
    """The newest 15 videos: [{'id', 'title', 'published', 'plot', 'thumb'}]."""
    root = ET.fromstring(net.get(FEED, {"channel_id": channel_id}, headers=HEADERS, timeout=15))
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", "", NS)
        if vid:
            out.append({"id": vid, "title": e.findtext("a:title", "", NS),
                        "published": e.findtext("a:published", "", NS),
                        "plot": (e.findtext("m:group/m:description", "", NS) or "").strip(),
                        "thumb": THUMB % vid})
    return out
