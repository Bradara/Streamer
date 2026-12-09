# -*- coding: utf-8 -*-
"""Kodi side of the Bulgarian subtitles: remembers what is played, loads subtitles into the player."""
import json
import os
import shutil
import time
import urllib.parse

import xbmc
import xbmcgui
import xbmcvfs

from . import kodi, subtitles
from .subtitles import sources
from .subtitles.release import build_context

CONTEXT_MAX_AGE = 30 * 60  # Elementum may buffer for a long time before playback starts
RAR_ADDONS = ("vfs.libarchive", "vfs.rar")


def _context_file():
    return os.path.join(kodi.ensure_dir(kodi.PROFILE), "now_playing.json")


def _subs_dir():
    return os.path.join(kodi.PROFILE, "subtitles")


def remember(title, file_name, torrent_name, imdb, size):
    """Called when Streamer starts a video: store what we know about it for the subtitle search."""
    ctx = build_context(title, file_name, torrent_name, imdb, size)
    ctx.update({"time": time.time(), "used": False, "item_title": title})
    with open(_context_file(), "w", encoding="utf-8") as fh:
        json.dump(ctx, fh, ensure_ascii=False)
    kodi.log("subtitles context: %s" % json.dumps(ctx, ensure_ascii=False))


def forget():
    try:
        os.remove(_context_file())
    except OSError:
        pass


def last_context():
    try:
        with open(_context_file(), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def take_context(player):
    """The context of the video that just started, if it is ours and not handled yet (marks it used)."""
    ctx = last_context()
    if not ctx or ctx.get("used") or time.time() - ctx.get("time", 0) > CONTEXT_MAX_AGE:
        return None
    try:
        playing = urllib.parse.unquote(player.getPlayingFile())
    except RuntimeError:
        return None
    port = kodi.setting_int("elementum_port", 65220) or 65220
    ours = (ctx["file"] and ctx["file"] in playing) or playing.startswith(
        ("plugin://plugin.video.elementum", "http://127.0.0.1:%d/" % port, "http://localhost:%d/" % port))
    if not ours:
        kodi.log("subtitles: playing %s is not %s" % (playing, ctx["file"]))
        return None
    ctx["used"] = True
    with open(_context_file(), "w", encoding="utf-8") as fh:
        json.dump(ctx, fh, ensure_ascii=False)
    return ctx


def video_fps():
    for _ in range(10):
        value = xbmc.getInfoLabel("Player.Process(VideoFPS)")
        try:
            fps = float(value.replace(",", "."))
            if fps > 1:
                return fps
        except ValueError:
            pass
        xbmc.sleep(500)
    return None


def has_bulgarian(player):
    try:
        streams = player.getAvailableSubtitleStreams()
    except RuntimeError:
        return False
    return any(s.lower() in ("bul", "bg", "bulgarian", "български") for s in streams)


def enabled_sources():
    out = []
    if kodi.setting_bool("subs_sab", True):
        out.append("sab")
    if kodi.setting_bool("subs_unacs", True):
        out.append("unacs")
    return tuple(out)


# ------------------------------------------------------------------ RAR through Kodi's VFS

def _rar_opener(data):
    if not any(kodi.has_addon(a) for a in RAR_ADDONS):
        kodi.log("subtitles: RAR archive skipped, vfs.libarchive is not installed")
        return []
    tmp_dir = kodi.ensure_dir(os.path.join(kodi.PROFILE, "cache", "subs_rar"))
    path = os.path.join(tmp_dir, "%d.rar" % int(time.time() * 1000))
    with open(path, "wb") as fh:
        fh.write(data)
    for scheme in ("archive://", "rar://"):
        found = _walk(scheme + urllib.parse.quote(path, safe="") + "/")
        if found:
            return found
    return []


def _walk(root, depth=0):
    try:
        dirs, files = xbmcvfs.listdir(root)
    except Exception:
        return []
    out = []
    for name in files:
        if name.lower().endswith(sources.SUB_EXT):
            out.append((name, (lambda p=root + name: _read(p))))
    if depth < 2:
        for d in dirs:
            out.extend(_walk(root + d + "/", depth + 1))
    return out


def _read(path):
    f = xbmcvfs.File(path)
    try:
        return bytes(f.readBytes())
    finally:
        f.close()


sources.RAR_OPENER = _rar_opener
subtitles.LOG = kodi.log


# ------------------------------------------------------------------ loading

def _fresh_dir():
    d = _subs_dir()
    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(os.path.join(kodi.PROFILE, "cache", "subs_rar"), ignore_errors=True)
    return d


def _describe(cand):
    info = " ".join(cand.get("info", "").replace("Доп. инфо", "").replace(":", " ", 1).split())
    return "%s %s" % (sources.SOURCES[cand["source"]].name, info[:60])


def _load(player, path):
    player.setSubtitles(path)
    player.showSubtitles(True)


def auto_load(player, ctx):
    """Search, download and load the best subtitles. Runs in the service when playback starts."""
    if not kodi.setting_bool("subs_auto", True):
        return
    if kodi.setting_bool("subs_skip_embedded", True) and has_bulgarian(player):
        kodi.log("subtitles: the video already has Bulgarian subtitles")
        return
    fps = video_fps()
    path, cand = subtitles.best(ctx, fps, _fresh_dir(), enabled_sources())
    if not player.isPlayingVideo():
        return
    if not path:
        if kodi.setting_bool("subs_notify", True):
            kodi.notify("Няма намерени български субтитри")
        return
    _load(player, path)
    if kodi.setting_bool("subs_notify", True):
        kind = "точни" if subtitles.is_exact(cand) else "най-близки"
        kodi.notify("Субтитри (%s): %s" % (kind, _describe(cand)), 6000)


def choose():
    """Manual choice from all matching subtitles of the video being played (or the last one)."""
    ctx = last_context()
    if not ctx:
        kodi.notify("Няма видео, пуснато през Streamer")
        return
    player = xbmc.Player()
    fps = video_fps() if player.isPlayingVideo() else None
    progress = xbmcgui.DialogProgress()
    progress.create(kodi.ADDON_NAME, "Търсене на български субтитри…")
    try:
        ranked = subtitles.search(ctx, fps, enabled_sources())
    finally:
        progress.close()
    if not ranked:
        kodi.notify("Няма намерени български субтитри")
        return
    items = []
    for c in ranked:
        li = xbmcgui.ListItem("%s%s (%s)  [COLOR grey]%s · %s fps · %d т.[/COLOR]" % (
            "[B]✓[/B] " if subtitles.is_exact(c) else "", c["title"], c["year"],
            sources.SOURCES[c["source"]].name, c.get("fps") or "?", c["score"]))
        li.setLabel2(" ".join(c.get("info", "").split())[:200] or "без описание")
        items.append(li)
    index = xbmcgui.Dialog().select("Български субтитри: %s" % ", ".join(ctx["titles"][:1]), items, useDetails=True)
    if index < 0:
        return
    cand = ranked[index]
    try:
        path = subtitles.download(cand, ctx, fps, _fresh_dir())
    except Exception as e:
        kodi.log("subtitles: download failed: %r" % e, error=True)
        path = None
    if not path:
        if not any(kodi.has_addon(a) for a in RAR_ADDONS):
            kodi.notify("Не стана. Ако е RAR архив: инсталирайте vfs.libarchive от настройките")
        else:
            kodi.notify("Тези субтитри не могат да се заредят")
        return
    if player.isPlayingVideo():
        _load(player, path)
        kodi.notify("Субтитрите са заредени")
    else:
        kodi.notify("Свалени: %s" % path)
