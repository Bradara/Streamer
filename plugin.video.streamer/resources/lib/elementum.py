# -*- coding: utf-8 -*-
"""Elementum integration.

Playback:  resolve to plugin://plugin.video.elementum/play?uri=...&oindex=N
Download of a single (non-video) file, e.g. a book:
  1. GET http://127.0.0.1:<port>/play?uri=..&oindex=N&background=true&skip_file_dialog=true
     -> Elementum adds the torrent with file storage, prioritises only file N, does not play it.
        Blocks until torrent metadata arrives.
  2. GET http://127.0.0.1:<port>/files/<root>/<path> -> the file, served piece by piece as it downloads.
"""
import socket
import urllib.parse

from . import net

ADDON_ID = "plugin.video.elementum"
DEFAULT_PORT = 65220


def play_path(uri, oindex):
    return "plugin://%s/play?%s" % (ADDON_ID, urllib.parse.urlencode({"uri": uri, "oindex": oindex}))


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
