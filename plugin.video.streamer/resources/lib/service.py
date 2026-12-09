# -*- coding: utf-8 -*-
"""Background service: loads Bulgarian subtitles when a video started from Streamer begins to play."""
import xbmc

from . import kodi


class Player(xbmc.Player):
    def __init__(self):
        super(Player, self).__init__()
        self.started = False

    def onAVStarted(self):
        self.started = True


def run():
    monitor = xbmc.Monitor()
    player = Player()
    kodi.log("service started")
    while not monitor.abortRequested():
        if monitor.waitForAbort(1):
            break
        if not player.started:
            continue
        player.started = False
        try:
            if not player.isPlayingVideo():
                continue
            from . import subs_kodi  # imported lazily: most of the time nothing is played from Streamer
            ctx = subs_kodi.take_context(player)
            if ctx:
                subs_kodi.auto_load(player, ctx)
        except Exception as e:
            import traceback
            kodi.log("subtitles failed: %r\n%s" % (e, traceback.format_exc()), error=True)
