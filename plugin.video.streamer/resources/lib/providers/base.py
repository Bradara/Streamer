# -*- coding: utf-8 -*-
"""Common provider interface.

Every provider is a class with:
    id, name
    categories()                -> [{'id', 'title', 'kind'}]
    browse(cat_id, page)        -> (items, has_more)
    search(query, kind, page)   -> (items, has_more)
    files(item_id)              -> {'torrent': uri or None, 'files': [file, ...], 'imdb', 'name'}
                                   or {'items': [item, ...]} for a sub-level (e.g. the seasons of a show)
                                   (+ 'next': the item id of its next page, when it has pages)
    kinds                       -> the kinds search() supports

item = {'id', 'title', 'kind', 'plot', 'thumb', 'year'}
       optional: 'info' (grey text after the title), 'imdb' (tt... for TMDB information),
                 'meta_title' (False keeps the provider's title instead of TMDB's)
file = {'name', 'size', 'kind', 'oindex' (index in .torrent or None), 'url' (direct http or None),
        'torrent' (optional: this file's own torrent, when an item has several)}
oindex None with a torrent: Elementum picks the video itself (single-video torrents).
"""

VIDEO = "video"
AUDIO = "audio"
BOOK = "book"

VIDEO_EXT = (".mp4", ".mkv", ".avi", ".m4v", ".mov", ".webm", ".ogv", ".mpeg", ".mpg", ".wmv", ".ts")
AUDIO_EXT = (".mp3", ".flac", ".ogg", ".m4a", ".m4b", ".opus", ".wav", ".aac", ".wma")
# Formats the built-in reader can open. PDF is planned for later.
BOOK_EXT = (".epub", ".fb2", ".fb2.zip", ".txt", ".cbz", ".cbr")


def file_kind(name):
    n = name.lower()
    if n.endswith(VIDEO_EXT):
        return VIDEO
    if n.endswith(AUDIO_EXT):
        return AUDIO
    if n.endswith(BOOK_EXT):
        return BOOK
    return None


def human_size(n):
    if not n:
        return ""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.0f %s" % (n, unit) if unit in ("B", "KB") else "%.1f %s" % (n, unit)
        n /= 1024
    return "%.1f TB" % n


class Provider(object):
    id = ""
    name = ""
    kinds = (VIDEO, AUDIO, BOOK)

    def __init__(self, **options):
        pass

    def categories(self):
        raise NotImplementedError

    def browse(self, cat_id, page=1):
        raise NotImplementedError

    def search(self, query, kind, page=1):
        raise NotImplementedError

    def files(self, item_id):
        raise NotImplementedError
