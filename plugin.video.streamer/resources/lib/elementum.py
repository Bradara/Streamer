# -*- coding: utf-8 -*-
"""Elementum integration.

Playback:  resolve to plugin://plugin.video.elementum/play?uri=...&oindex=N
Download of a single (non-video) file, e.g. a book:
  1. GET http://127.0.0.1:<port>/play?uri=..&oindex=N&background=true&skip_file_dialog=true
     -> Elementum adds the torrent with file storage, prioritises only file N, does not play it.
        Blocks until torrent metadata arrives.
  2. GET http://127.0.0.1:<port>/files/<root>/<path> -> the file, served piece by piece as it downloads.
"""
import base64
import binascii
import json
import re
import socket
import urllib.parse

from . import net

ADDON_ID = "plugin.video.elementum"
DEFAULT_PORT = 65220


def play_path(uri, oindex):
    params = {"uri": uri}
    if oindex != "" and oindex is not None:
        params["oindex"] = oindex  # without it Elementum chooses the video file itself
    return "plugin://%s/play?%s" % (ADDON_ID, urllib.parse.urlencode(params))


def _base(port):
    return "http://127.0.0.1:%d" % (port or DEFAULT_PORT)


def is_running(port=None):
    try:
        net.get(_base(port) + "/torrents/list", timeout=5)
        return True
    except Exception:
        return False


def reload(port=None):
    """Make the daemon re-read its Kodi settings (e.g. after changing download_path)."""
    import time
    try:
        net.get(_base(port) + "/reload", timeout=30)
    except Exception:
        pass  # Elementum's own settings monitor also triggers a reload
    time.sleep(2)


def infohash_from_uri(uri):
    """Lower-case hex info hash from a magnet link, or None."""
    m = re.search(r"xt=urn:btih:([0-9a-zA-Z]+)", urllib.parse.unquote(uri or ""))
    if not m:
        return None
    h = m.group(1)
    if len(h) == 40:
        return h.lower()
    if len(h) == 32:  # base32 form
        try:
            return binascii.hexlify(base64.b32decode(h.upper())).decode()
        except (binascii.Error, ValueError):
            return None
    return None


def torrent_status(infohash, port=None):
    """Entry of /torrents/list for the torrent (dict with progress, status, seeders...) or None.

    `progress` (0-100) covers only the wanted files, i.e. our single file.
    """
    data = json.loads(net.get(_base(port) + "/torrents/list", timeout=15).decode("utf-8") or "[]")
    for t in data or []:
        if str(t.get("id", "")).lower() == infohash:
            return t
    return None


def start_background(uri, oindex, port=None):
    """Ask Elementum to fetch file `oindex` of the torrent in the background."""
    params = {"uri": uri, "oindex": oindex, "background": "true", "skip_file_dialog": "true"}
    # Returns an empty body; it waits for the torrent metadata (magnet -> peers), so allow time.
    net.get(_base(port) + "/play", params, timeout=180)


def download_file(path_in_torrent, dest_path, progress=None, port=None, stall_timeout=90):
    """Stream the file from Elementum's file server into dest_path.

    progress(done, total) -> False cancels. Raises socket.timeout if nothing arrives
    for stall_timeout seconds (e.g. no seeders).
    """
    quoted = "/".join(urllib.parse.quote(seg) for seg in path_in_torrent.split("/"))
    url = _base(port) + "/files/" + quoted
    return net.download(url, dest_path, progress, timeout=stall_timeout)


StallError = socket.timeout
