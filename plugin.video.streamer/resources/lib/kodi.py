# -*- coding: utf-8 -*-
"""Small wrappers around the Kodi API."""
import os

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

# Always Streamer, also when this code runs inside service.subtitles.streamer
ADDON = xbmcaddon.Addon("plugin.video.streamer")
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_NAME = ADDON.getAddonInfo("name")
ADDON_PATH = xbmcvfs.translatePath(ADDON.getAddonInfo("path"))
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))


def log(msg, error=False):
    xbmc.log("[%s] %s" % (ADDON_ID, msg), xbmc.LOGERROR if error else xbmc.LOGINFO)


def notify(msg, time_ms=4000):
    xbmcgui.Dialog().notification(ADDON_NAME, msg, xbmcgui.NOTIFICATION_INFO, time_ms)


def setting(key):
    return ADDON.getSetting(key)


def setting_int(key, default=0):
    try:
        return int(ADDON.getSetting(key))
    except (TypeError, ValueError):
        return default


def setting_bool(key, default=False):
    value = ADDON.getSetting(key)
    return default if value == "" else value == "true"


def ensure_dir(path):
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def db_path():
    return os.path.join(ensure_dir(PROFILE), "progress.db")


def books_dir():
    custom = setting("books_folder")
    if custom:
        custom = xbmcvfs.translatePath(custom)
        # Only real filesystem paths are supported (parsers use zipfile/open)
        if os.path.isdir(custom) or not custom.startswith(("smb://", "nfs://", "ftp://")):
            return ensure_dir(custom)
    return ensure_dir(os.path.join(PROFILE, "books"))


def has_addon(addon_id):
    return xbmc.getCondVisibility("System.HasAddon(%s)" % addon_id)
