# -*- coding: utf-8 -*-
"""Kodi subtitle module: the search itself lives in plugin.video.streamer (resources/lib/subs_kodi.py)."""
import sys
import urllib.parse

import xbmcaddon
import xbmcplugin
import xbmcvfs

STREAMER = xbmcaddon.Addon("plugin.video.streamer")
sys.path.insert(0, xbmcvfs.translatePath(STREAMER.getAddonInfo("path")))

from resources.lib import kodi, subs_kodi  # noqa: E402

HANDLE = int(sys.argv[1])
params = dict(urllib.parse.parse_qsl(sys.argv[2][1:] if len(sys.argv) > 2 else ""))
params["_addon"] = xbmcaddon.Addon().getAddonInfo("id")
action = params.get("action")
try:
    if action in ("search", "manualsearch"):
        subs_kodi.dialog_search(HANDLE, params)
    elif action == "download":
        subs_kodi.dialog_download(HANDLE, params)
    else:
        xbmcplugin.endOfDirectory(HANDLE)
except Exception as e:
    import traceback
    kodi.log("subtitle module %s failed: %r\n%s" % (action, e, traceback.format_exc()), error=True)
    kodi.notify("Грешка при търсене на субтитри: %s" % e)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
